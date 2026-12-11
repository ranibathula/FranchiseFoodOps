"""Offers & discount management.

How discounts stay safe and auditable:

* Staff never type a discount amount. They choose a predefined offer (by code) that a Super Admin or
  Franchise Owner created, and the **server** works the discount out from database prices.
* The discount is checked again, inside the same transaction that saves the order, so usage limits cannot
  be beaten by two people redeeming at once, and a client cannot send its own price or amount.
* One offer per order (no stacking). GST is charged on the price after discount.
* Every redemption is stored, so each offer reports how often it was used, what it cost and what it sold.
  Cancelled orders do not count towards limits or reports.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field

import outlet_time

CREATORS = ['Super Admin', 'Franchise Owner']
VIEWERS = ['Super Admin', 'Franchise Owner', 'Branch Manager']
CODE_RE = re.compile(r'^[A-Z0-9]{3,20}$')
TIME_RE = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')

SCHEMA = '''
CREATE TABLE IF NOT EXISTS offers(
  id TEXT PRIMARY KEY,code TEXT NOT NULL UNIQUE,name TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',
  type TEXT NOT NULL,value REAL NOT NULL,max_discount REAL NOT NULL DEFAULT 0,min_order REAL NOT NULL DEFAULT 0,
  applies_to TEXT NOT NULL DEFAULT 'Order',targets TEXT NOT NULL DEFAULT '[]',branches TEXT NOT NULL,
  order_types TEXT NOT NULL DEFAULT '[]',days TEXT NOT NULL DEFAULT '[]',time_from TEXT,time_to TEXT,
  start_date TEXT NOT NULL,end_date TEXT NOT NULL,usage_limit INTEGER NOT NULL DEFAULT 0,per_customer_limit INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'Active',created_by TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS offer_redemptions(
  id TEXT PRIMARY KEY,offer_id TEXT NOT NULL,order_id TEXT NOT NULL UNIQUE,branchId TEXT NOT NULL,customer_phone TEXT NOT NULL,
  discount REAL NOT NULL,created_at TEXT NOT NULL,FOREIGN KEY(offer_id) REFERENCES offers(id),FOREIGN KEY(order_id) REFERENCES orders(id));
CREATE INDEX IF NOT EXISTS idx_redemptions_offer ON offer_redemptions(offer_id);
CREATE INDEX IF NOT EXISTS idx_redemptions_phone ON offer_redemptions(offer_id,customer_phone);
'''


class OfferError(Exception):
    """An offer cannot be applied. ``kind`` is 'inactive' (not live here) or 'conditions' (live, but this order does not meet them)."""
    def __init__(self, reason, kind='conditions'):
        super().__init__(reason); self.reason = reason; self.kind = kind


class OfferBody(BaseModel):
    code: str = Field(min_length=3, max_length=20)
    name: str = Field(min_length=3, max_length=80)
    description: str = Field(default='', max_length=240)
    type: Literal['Percent', 'Flat']
    value: float = Field(gt=0, le=100000)
    maxDiscount: float = Field(default=0, ge=0, le=100000)
    minOrder: float = Field(default=0, ge=0, le=1000000)
    appliesTo: Literal['Order', 'Category', 'Items'] = 'Order'
    targets: list[str] = Field(default_factory=list, max_length=100)
    branches: list[str] = Field(min_length=1, max_length=100)
    orderTypes: list[Literal['Dine-in', 'Takeaway', 'Delivery']] = Field(default_factory=list)
    days: list[int] = Field(default_factory=list, max_length=7)
    timeFrom: str | None = None
    timeTo: str | None = None
    startDate: str
    endDate: str
    usageLimit: int = Field(default=0, ge=0, le=1000000)
    perCustomerLimit: int = Field(default=0, ge=0, le=1000)


class StatusBody(BaseModel):
    status: Literal['Active', 'Paused']


class PreviewLine(BaseModel):
    itemId: str
    qty: int = Field(ge=1, le=100)


class PreviewBody(BaseModel):
    branchId: str
    type: Literal['Dine-in', 'Takeaway', 'Delivery'] = 'Dine-in'
    phone: str = Field(default='', max_length=20)
    lines: list[PreviewLine] = Field(default_factory=list, max_length=50)


def normalize_code(code):
    return (code or '').strip().upper()


def digits(phone):
    return re.sub(r'\D', '', phone or '')


def money(v):
    return round(float(v), 2)


def applies_at(branches, branch_id):
    return 'all' in branches or branch_id in branches


def describe(o):
    """Short human description, used in messages."""
    amount = f"{o['value']:g}% off" if o['type'] == 'Percent' else f"₹{o['value']:g} off"
    if o['type'] == 'Percent' and o['max_discount']:
        amount += f" (up to ₹{o['max_discount']:g})"
    return amount


def usage(con, offer_id, phone=None):
    sql = "SELECT COUNT(*) FROM offer_redemptions r JOIN orders o ON o.id=r.order_id WHERE r.offer_id=? AND o.status!='Cancelled'"
    args = [offer_id]
    if phone is not None:
        sql += ' AND r.customer_phone=?'; args.append(phone)
    return con.execute(sql, args).fetchone()[0]


def evaluate(con, offer, branch_id, order_type, lines, phone, when):
    """Work out the discount for ``offer`` on this order, or raise OfferError saying why not.

    ``lines`` are dicts with itemId, price, qty, category (prices come from the database, never the client).
    ``when`` is the outlet-local datetime of the order. Pure rules, no AI.
    """
    if offer['status'] != 'Active':
        raise OfferError('This offer is paused', 'inactive')
    day = when.date().isoformat()
    if day < offer['start_date']:
        raise OfferError(f"This offer starts on {offer['start_date']}", 'inactive')
    if day > offer['end_date']:
        raise OfferError('This offer has expired', 'inactive')
    if not applies_at(json.loads(offer['branches']), branch_id):
        raise OfferError('This offer is not valid at this outlet', 'inactive')
    if offer['usage_limit'] and usage(con, offer['id']) >= offer['usage_limit']:
        raise OfferError('This offer has been fully redeemed', 'inactive')

    types = json.loads(offer['order_types'])
    if types and order_type not in types:
        raise OfferError(f"Only valid for {' / '.join(types).lower()} orders")
    days = json.loads(offer['days'])
    if days and when.weekday() not in days:
        names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
        raise OfferError(f"Only valid on {', '.join(names[i] for i in sorted(days))}")
    hhmm = when.strftime('%H:%M')
    if offer['time_from'] and offer['time_to'] and not (offer['time_from'] <= hhmm < offer['time_to']):
        raise OfferError(f"Only valid between {offer['time_from']} and {offer['time_to']}")

    subtotal = sum(l['price'] * l['qty'] for l in lines)
    targets = set(json.loads(offer['targets']))
    if offer['applies_to'] == 'Category':
        eligible = [l for l in lines if l['category'] in targets]
    elif offer['applies_to'] == 'Items':
        eligible = [l for l in lines if l['itemId'] in targets]
    else:
        eligible = lines
    eligible_total = sum(l['price'] * l['qty'] for l in eligible)
    if eligible_total <= 0:
        raise OfferError('No item in this order qualifies for the offer')
    if offer['min_order'] and subtotal < offer['min_order']:
        raise OfferError(f"Add ₹{offer['min_order'] - subtotal:g} more to reach the ₹{offer['min_order']:g} minimum")

    if offer['per_customer_limit']:
        p = digits(phone)
        if not p:
            raise OfferError('Enter the customer phone number to use this offer')
        if usage(con, offer['id'], p) >= offer['per_customer_limit']:
            raise OfferError('This customer has already used this offer')

    discount = eligible_total * offer['value'] / 100 if offer['type'] == 'Percent' else offer['value']
    if offer['type'] == 'Percent' and offer['max_discount']:
        discount = min(discount, offer['max_discount'])
    discount = money(min(discount, eligible_total))
    return {'discount': discount, 'eligibleTotal': money(eligible_total), 'subtotal': money(subtotal)}


def get_offer(con, code):
    return con.execute('SELECT * FROM offers WHERE code=?', (normalize_code(code),)).fetchone()


def record_redemption(con, offer, order_id, branch_id, phone, discount, created_at):
    con.execute('INSERT INTO offer_redemptions VALUES(?,?,?,?,?,?,?)', ('red-' + uuid4().hex[:12], offer['id'], order_id, branch_id, digits(phone), discount, created_at))


def price_lines(con, branch_id, raw_lines):
    """Turn {itemId, qty} into priced lines using the menu in the database."""
    ids = [l['itemId'] for l in raw_lines]
    if not ids:
        return []
    marks = ','.join('?' for _ in ids)
    menu = {r['id']: r for r in con.execute(f'SELECT id,name,price,category,branches,available FROM menu_items WHERE id IN ({marks})', ids)}
    out = []
    for l in raw_lines:
        m = menu.get(l['itemId'])
        if not m or not m['available'] or branch_id not in json.loads(m['branches']):
            raise HTTPException(422, 'An item in the order is not available at this outlet')
        out.append({'itemId': m['id'], 'name': m['name'], 'price': m['price'], 'qty': l['qty'], 'category': m['category']})
    return out


def state_of(o, redeemed, today):
    if o['status'] == 'Paused':
        return 'Paused'
    if today > o['end_date']:
        return 'Expired'
    if today < o['start_date']:
        return 'Scheduled'
    if o['usage_limit'] and redeemed >= o['usage_limit']:
        return 'Exhausted'
    return 'Live'


def register(app, d):
    def init():
        con = d.db()
        con.executescript(SCHEMA)
        con.commit()
        from seed_offers import seed_offers
        import os
        if os.getenv('FRANCHISE_SEED_DEMO', '1').lower() not in {'0', 'false', 'no'}:
            seed_offers(con)
        con.close()
    init()

    def visible_branch_ids(user):
        return d.allowed_branch_ids(user)

    def editable(user, branches):
        if user['role'] == 'Super Admin':
            return True
        if user['role'] == 'Franchise Owner':
            return 'all' not in branches and set(branches) <= d.allowed_branch_ids(user)
        return False

    def public(con, row, user, stats, today):
        branches = json.loads(row['branches'])
        s = stats.get(row['id'], {'n': 0, 'disc': 0, 'net': 0})
        return {'id': row['id'], 'code': row['code'], 'name': row['name'], 'description': row['description'], 'type': row['type'], 'value': row['value'],
                'maxDiscount': row['max_discount'], 'minOrder': row['min_order'], 'appliesTo': row['applies_to'], 'targets': json.loads(row['targets']),
                'branches': branches, 'orderTypes': json.loads(row['order_types']), 'days': json.loads(row['days']), 'timeFrom': row['time_from'], 'timeTo': row['time_to'],
                'startDate': row['start_date'], 'endDate': row['end_date'], 'usageLimit': row['usage_limit'], 'perCustomerLimit': row['per_customer_limit'],
                'status': row['status'], 'state': state_of(row, s['n'], today), 'summary': describe(row), 'editable': editable(user, branches),
                'stats': {'redemptions': s['n'], 'discountGiven': money(s['disc']), 'netSales': money(s['net']), 'avgOrderValue': money(s['net'] / s['n']) if s['n'] else 0},
                'createdAt': row['created_at'], 'updatedAt': row['updated_at']}

    def all_stats(con):
        out = {}
        for r in con.execute('''SELECT r.offer_id,COUNT(*) n,SUM(r.discount) disc,SUM(o.subtotal-o.discount) net FROM offer_redemptions r
                JOIN orders o ON o.id=r.order_id WHERE o.status!='Cancelled' GROUP BY r.offer_id'''):
            out[r['offer_id']] = {'n': r['n'], 'disc': r['disc'] or 0, 'net': r['net'] or 0}
        return out

    def validate(body, user, con, existing=None):
        code = normalize_code(body.code)
        if not CODE_RE.match(code):
            raise HTTPException(422, 'Code must be 3-20 letters or digits, with no spaces (for example WELCOME10)')
        if body.type == 'Percent' and body.value > 100:
            raise HTTPException(422, 'A percentage discount cannot be more than 100')
        if body.type == 'Flat' and body.maxDiscount:
            raise HTTPException(422, 'A maximum discount only applies to percentage offers')
        for label, v in (('Start date', body.startDate), ('End date', body.endDate)):
            try:
                datetime.strptime(v, '%Y-%m-%d')
            except ValueError:
                raise HTTPException(422, f'{label} must use YYYY-MM-DD format')
        if body.endDate < body.startDate:
            raise HTTPException(422, 'The end date cannot be before the start date')
        if bool(body.timeFrom) != bool(body.timeTo):
            raise HTTPException(422, 'Give both a start and an end time, or neither')
        if body.timeFrom and (not TIME_RE.match(body.timeFrom) or not TIME_RE.match(body.timeTo) or body.timeFrom >= body.timeTo):
            raise HTTPException(422, 'Times must be HH:MM and the end must be after the start')
        if any(x < 0 or x > 6 for x in body.days):
            raise HTTPException(422, 'Days must be 0 (Monday) to 6 (Sunday)')
        known = {r[0] for r in con.execute('SELECT id FROM branches')}
        branches = sorted(set(body.branches))
        if 'all' in branches:
            branches = ['all']
            if user['role'] != 'Super Admin':
                raise HTTPException(403, 'Only a Super Admin can make an offer valid at every outlet')
        else:
            bad = [b for b in branches if b not in known]
            if bad:
                raise HTTPException(422, f"Unknown outlet: {', '.join(bad)}")
            if user['role'] != 'Super Admin' and not set(branches) <= d.allowed_branch_ids(user):
                raise HTTPException(403, 'You can only create offers for your own outlets')
        targets = sorted(set(body.targets))
        if body.appliesTo == 'Order':
            targets = []
        elif not targets:
            raise HTTPException(422, 'Choose which categories or items the offer applies to')
        elif body.appliesTo == 'Category':
            cats = {r[0] for r in con.execute('SELECT DISTINCT category FROM menu_items')}
            if not set(targets) <= cats:
                raise HTTPException(422, 'Unknown menu category')
        else:
            items = {r[0] for r in con.execute('SELECT id FROM menu_items')}
            if not set(targets) <= items:
                raise HTTPException(422, 'Unknown menu item')
        return code, branches, targets

    def write(con, offer_id, body, code, branches, targets, user, creating):
        stamp = datetime.now(timezone.utc).isoformat()
        vals = (code, body.name.strip(), body.description.strip(), body.type, body.value, body.maxDiscount if body.type == 'Percent' else 0, body.minOrder,
                body.appliesTo, json.dumps(targets), json.dumps(branches), json.dumps(sorted(set(body.orderTypes))), json.dumps(sorted(set(body.days))),
                body.timeFrom or None, body.timeTo or None, body.startDate, body.endDate, body.usageLimit, body.perCustomerLimit)
        if creating:
            con.execute('INSERT INTO offers(code,name,description,type,value,max_discount,min_order,applies_to,targets,branches,order_types,days,time_from,time_to,start_date,end_date,usage_limit,per_customer_limit,id,status,created_by,created_at,updated_at) '
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'Active',?,?,?)", (*vals, offer_id, user['id'], stamp, stamp))
        else:
            con.execute('UPDATE offers SET code=?,name=?,description=?,type=?,value=?,max_discount=?,min_order=?,applies_to=?,targets=?,branches=?,order_types=?,days=?,time_from=?,time_to=?,'
                        'start_date=?,end_date=?,usage_limit=?,per_customer_limit=?,updated_at=? WHERE id=?', (*vals, stamp, offer_id))

    @app.get('/api/offers')
    def list_offers(user=Depends(d.current_user)):
        d.require(user, VIEWERS)
        con = d.db(); stats = all_stats(con); today = outlet_time.now_local().date().isoformat()
        allowed = visible_branch_ids(user)
        out = []
        for row in con.execute('SELECT * FROM offers ORDER BY created_at DESC').fetchall():
            branches = json.loads(row['branches'])
            if user['role'] != 'Super Admin' and not ('all' in branches or set(branches) & allowed):
                continue
            out.append(public(con, row, user, stats, today))
        con.close()
        return out

    @app.post('/api/offers')
    def create_offer(body: OfferBody, user=Depends(d.current_user)):
        d.require(user, CREATORS)
        con = d.db(); code, branches, targets = validate(body, user, con)
        if get_offer(con, code):
            con.close(); raise HTTPException(409, f'The code {code} is already in use')
        oid = 'off-' + uuid4().hex[:10]
        write(con, oid, body, code, branches, targets, user, True); con.commit()
        row = con.execute('SELECT * FROM offers WHERE id=?', (oid,)).fetchone()
        out = public(con, row, user, {}, outlet_time.now_local().date().isoformat()); con.close()
        return out

    def load_editable(con, offer_id, user):
        row = con.execute('SELECT * FROM offers WHERE id=?', (offer_id,)).fetchone()
        if not row:
            con.close(); raise HTTPException(404, 'Offer not found')
        if not editable(user, json.loads(row['branches'])):
            con.close(); raise HTTPException(403, 'You can only change offers that apply to your own outlets')
        return row

    @app.put('/api/offers/{offer_id}')
    def update_offer(offer_id: str, body: OfferBody, user=Depends(d.current_user)):
        d.require(user, CREATORS)
        con = d.db(); row = load_editable(con, offer_id, user)
        code, branches, targets = validate(body, user, con, row)
        if code != row['code']:
            if con.execute('SELECT 1 FROM offer_redemptions WHERE offer_id=? LIMIT 1', (offer_id,)).fetchone():
                con.close(); raise HTTPException(409, 'The code cannot change once the offer has been used. Pause it and create a new one.')
            if get_offer(con, code):
                con.close(); raise HTTPException(409, f'The code {code} is already in use')
        write(con, offer_id, body, code, branches, targets, user, False); con.commit()
        row = con.execute('SELECT * FROM offers WHERE id=?', (offer_id,)).fetchone()
        out = public(con, row, user, all_stats(con), outlet_time.now_local().date().isoformat()); con.close()
        return out

    @app.patch('/api/offers/{offer_id}/status')
    def set_status(offer_id: str, body: StatusBody, user=Depends(d.current_user)):
        d.require(user, CREATORS)
        con = d.db(); load_editable(con, offer_id, user)
        con.execute('UPDATE offers SET status=?,updated_at=? WHERE id=?', (body.status, datetime.now(timezone.utc).isoformat(), offer_id)); con.commit(); con.close()
        return {'id': offer_id, 'status': body.status}

    @app.delete('/api/offers/{offer_id}')
    def delete_offer(offer_id: str, user=Depends(d.current_user)):
        d.require(user, CREATORS)
        con = d.db(); load_editable(con, offer_id, user)
        if con.execute('SELECT 1 FROM offer_redemptions WHERE offer_id=? LIMIT 1', (offer_id,)).fetchone():
            con.close(); raise HTTPException(409, 'This offer has been used on orders, so it is kept for the records. Pause it instead.')
        con.execute('DELETE FROM offers WHERE id=?', (offer_id,)); con.commit(); con.close()
        return {'ok': True}

    @app.get('/api/offers/{offer_id}/redemptions')
    def redemptions(offer_id: str, limit: int = Query(default=30, ge=1, le=200), user=Depends(d.current_user)):
        d.require(user, VIEWERS)
        con = d.db(); row = con.execute('SELECT branches FROM offers WHERE id=?', (offer_id,)).fetchone()
        if not row:
            con.close(); raise HTTPException(404, 'Offer not found')
        allowed = visible_branch_ids(user); branches = json.loads(row['branches'])
        if user['role'] != 'Super Admin' and not ('all' in branches or set(branches) & allowed):
            con.close(); raise HTTPException(403, 'This offer does not apply to your outlets')
        found = con.execute('''SELECT r.order_id,r.branchId,r.customer_phone,r.discount,r.created_at,o.total,o.status FROM offer_redemptions r JOIN orders o ON o.id=r.order_id
            WHERE r.offer_id=? ORDER BY r.created_at DESC LIMIT 200''', (offer_id,)).fetchall()
        con.close()
        out = [{'orderId': r['order_id'], 'branchId': r['branchId'], 'customer': '••••' + r['customer_phone'][-4:], 'discount': r['discount'], 'orderTotal': r['total'],
                'orderStatus': r['status'], 'at': r['created_at']} for r in found if user['role'] == 'Super Admin' or r['branchId'] in allowed]
        return out[:limit]

    @app.post('/api/offers/applicable')
    def applicable(body: PreviewBody, user=Depends(d.current_user)):
        """What can this order use? Any role that can take orders may call this; it only reads."""
        d.scope(user, body.branchId)
        con = d.db()
        try:
            lines = price_lines(con, body.branchId, [l.model_dump() for l in body.lines])
            when = outlet_time.now_local()
            subtotal = money(sum(l['price'] * l['qty'] for l in lines))
            usable, near = [], []
            for row in con.execute("SELECT * FROM offers WHERE status='Active' ORDER BY value DESC").fetchall():
                if not lines:
                    break
                try:
                    r = evaluate(con, row, body.branchId, body.type, lines, body.phone, when)
                    usable.append({'code': row['code'], 'name': row['name'], 'summary': describe(row), 'description': row['description'], 'discount': r['discount']})
                except OfferError as e:
                    if e.kind == 'conditions':
                        near.append({'code': row['code'], 'name': row['name'], 'summary': describe(row), 'reason': e.reason})
            usable.sort(key=lambda x: -x['discount'])
            return {'subtotal': subtotal, 'taxRate': 0.05, 'applicable': usable, 'unavailable': near[:5], 'best': usable[0]['code'] if usable else None}
        finally:
            con.close()
