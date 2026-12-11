"""Module 2 — restaurant operations & performance analytics.

Registered from main.py via ``module2.register(app, deps)`` so it can reuse the
authentication, branch-scope and database helpers without a circular import.

Design rules (from the project roadmap):
* Permissions and branch scope are enforced here in the backend.
* Every stock-changing write runs inside one database transaction.
* All financial figures are computed deterministically in Python/SQL. No
  figure on the performance dashboard comes from a language model.
"""
import calendar
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field

MANAGERS = ['Super Admin', 'Franchise Owner', 'Branch Manager']
ADMINS = ['Super Admin', 'Franchise Owner']
WASTE_REASONS = ['Expired', 'Spoiled', 'Spilled or dropped', 'Preparation waste', 'Damaged packaging', 'Other']
FEEDBACK_KINDS = ['Review', 'Complaint']
FEEDBACK_CATEGORIES = ['General', 'Food quality', 'Service', 'Delivery', 'Cleanliness', 'Pricing', 'Wait time']
MONTH_RE = re.compile(r'^\d{4}-(0[1-9]|1[0-2])$')

SCHEMA = '''
CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS stock_transfers(
  id TEXT PRIMARY KEY,item_name TEXT NOT NULL,unit TEXT NOT NULL,quantity REAL NOT NULL,
  from_inventory_id TEXT NOT NULL,to_inventory_id TEXT NOT NULL,from_branch TEXT NOT NULL,to_branch TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',created_by TEXT NOT NULL,created_at TEXT NOT NULL,
  FOREIGN KEY(from_branch) REFERENCES branches(id),FOREIGN KEY(to_branch) REFERENCES branches(id));
CREATE TABLE IF NOT EXISTS wastage_records(
  id TEXT PRIMARY KEY,inventory_id TEXT NOT NULL,branchId TEXT NOT NULL,item_name TEXT NOT NULL,unit TEXT NOT NULL,
  quantity REAL NOT NULL,reason TEXT NOT NULL,note TEXT NOT NULL DEFAULT '',cost REAL NOT NULL DEFAULT 0,
  recorded_by TEXT NOT NULL,created_at TEXT NOT NULL,
  FOREIGN KEY(inventory_id) REFERENCES inventory_items(id),FOREIGN KEY(branchId) REFERENCES branches(id));
CREATE TABLE IF NOT EXISTS performance_targets(
  branchId TEXT NOT NULL,month TEXT NOT NULL,revenue_target REAL NOT NULL DEFAULT 0,expense_budget REAL NOT NULL DEFAULT 0,
  updated_by TEXT,updated_at TEXT NOT NULL,PRIMARY KEY(branchId,month),FOREIGN KEY(branchId) REFERENCES branches(id));
CREATE TABLE IF NOT EXISTS performance_metrics(
  branchId TEXT NOT NULL,metric_date TEXT NOT NULL,net_sales REAL NOT NULL DEFAULT 0,orders INTEGER NOT NULL DEFAULT 0,
  expenses REAL NOT NULL DEFAULT 0,profit REAL NOT NULL DEFAULT 0,wastage_cost REAL NOT NULL DEFAULT 0,
  feedback_count INTEGER NOT NULL DEFAULT 0,avg_rating REAL,complaints INTEGER NOT NULL DEFAULT 0,computed_at TEXT NOT NULL,
  PRIMARY KEY(branchId,metric_date),FOREIGN KEY(branchId) REFERENCES branches(id));
CREATE TABLE IF NOT EXISTS owner_branches(
  user_id TEXT NOT NULL,branch_id TEXT NOT NULL,PRIMARY KEY(user_id,branch_id),
  FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,FOREIGN KEY(branch_id) REFERENCES branches(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS stock_batches(
  id TEXT PRIMARY KEY,inventory_id TEXT NOT NULL,quantity REAL NOT NULL,received_qty REAL NOT NULL,unit_cost REAL NOT NULL DEFAULT 0,
  expires_on TEXT,source TEXT NOT NULL,reference_id TEXT,received_at TEXT NOT NULL,FOREIGN KEY(inventory_id) REFERENCES inventory_items(id));
CREATE INDEX IF NOT EXISTS idx_batches_inventory ON stock_batches(inventory_id,expires_on);
CREATE TABLE IF NOT EXISTS stock_counts(
  id TEXT PRIMARY KEY,branchId TEXT NOT NULL,status TEXT NOT NULL,note TEXT NOT NULL DEFAULT '',created_by TEXT NOT NULL,created_at TEXT NOT NULL,
  submitted_by TEXT,submitted_at TEXT,FOREIGN KEY(branchId) REFERENCES branches(id));
CREATE TABLE IF NOT EXISTS stock_count_lines(
  count_id TEXT NOT NULL,inventory_id TEXT NOT NULL,item_name TEXT NOT NULL,unit TEXT NOT NULL,system_qty REAL NOT NULL,counted_qty REAL,
  variance REAL,unit_cost REAL NOT NULL DEFAULT 0,variance_value REAL,PRIMARY KEY(count_id,inventory_id),
  FOREIGN KEY(count_id) REFERENCES stock_counts(id) ON DELETE CASCADE,FOREIGN KEY(inventory_id) REFERENCES inventory_items(id));
CREATE INDEX IF NOT EXISTS idx_orders_branch_date ON orders(branchId,date);
CREATE INDEX IF NOT EXISTS idx_expenses_branch_date ON expenses(branchId,spent_on);
CREATE INDEX IF NOT EXISTS idx_movements_inventory ON stock_movements(inventory_id,created_at);
'''


def add_column(con, table, column, ddl):
    """Additive migration. Returns True when the column was created."""
    existing = {row[1] for row in con.execute(f'PRAGMA table_info({table})')}
    if column in existing:
        return False
    con.execute(f'ALTER TABLE {table} ADD COLUMN {column} {ddl}')
    return True


def now():
    return datetime.now(timezone.utc).isoformat()


def today_utc():
    return datetime.now(timezone.utc).date()


def unit_cost(con, branch_id, name, unit):
    """Latest received purchase price for an ingredient, preferring the same outlet."""
    sql = '''SELECT pi.unit_cost FROM purchase_items pi JOIN purchases p ON p.id=pi.purchase_id
             JOIN inventory_items i ON i.id=pi.inventory_id
             WHERE p.status='Received' AND lower(i.name)=lower(?) AND lower(i.unit)=lower(?) {extra}
             ORDER BY p.received_at DESC LIMIT 1'''
    row = con.execute(sql.format(extra='AND p.branchId=?'), (name, unit, branch_id)).fetchone()
    if not row:
        row = con.execute(sql.format(extra=''), (name, unit)).fetchone()
    return float(row[0]) if row else 0.0


def check_expiry_date(value):
    if value in (None, ''):
        return
    valid_day(value, 'Expiry date')
    if value < today_utc().isoformat():
        raise HTTPException(422, 'Expiry date is in the past; do not receive stock that has already expired')


def add_batch(con, inventory_id, qty, cost, expires_on, source, reference_id=None, received_at=None):
    """Track a lot of stock. Lots exist so expiry and first-expiring-first-out work per delivery."""
    con.execute('INSERT INTO stock_batches VALUES(?,?,?,?,?,?,?,?,?)',
                ('bt-' + uuid4().hex[:12], inventory_id, round(qty, 6), round(qty, 6), cost or 0, expires_on or None, source, reference_id, received_at or now()))


def consume_batches(con, inventory_id, qty):
    """Take stock from the lots that expire first (lots with no expiry last). Returns the lots used."""
    taken, need = [], qty
    lots = con.execute('SELECT * FROM stock_batches WHERE inventory_id=? AND quantity>0 ORDER BY expires_on IS NULL,expires_on,received_at', (inventory_id,)).fetchall()
    for lot in lots:
        if need <= 1e-9:
            break
        use = min(lot['quantity'], need)
        con.execute('UPDATE stock_batches SET quantity=? WHERE id=?', (round(lot['quantity'] - use, 6), lot['id']))
        taken.append({'expires_on': lot['expires_on'], 'quantity': use, 'unit_cost': lot['unit_cost']})
        need -= use
    return taken


def backfill_batches(con):
    """Give every stocked item that has never had a lot an undated opening lot (idempotent)."""
    for r in con.execute('SELECT id,quantity FROM inventory_items i WHERE quantity>0 AND NOT EXISTS(SELECT 1 FROM stock_batches WHERE inventory_id=i.id)').fetchall():
        add_batch(con, r['id'], r['quantity'], 0, None, 'Opening')


def expiry_rows(con, branch_ids, days=7):
    if not branch_ids:
        return []
    marks = ','.join('?' for _ in branch_ids)
    limit = (today_utc() + timedelta(days=days)).isoformat(); today = today_utc()
    out = []
    for r in con.execute(f'''SELECT b.*,i.name,i.unit,i.branchId FROM stock_batches b JOIN inventory_items i ON i.id=b.inventory_id
            WHERE i.branchId IN ({marks}) AND b.quantity>0 AND b.expires_on IS NOT NULL AND b.expires_on<=? ORDER BY b.expires_on,i.name''', [*branch_ids, limit]):
        cost = r['unit_cost'] or unit_cost(con, r['branchId'], r['name'], r['unit'])
        left = (date.fromisoformat(r['expires_on']) - today).days
        out.append({'batchId': r['id'], 'inventoryId': r['inventory_id'], 'itemName': r['name'], 'unit': r['unit'], 'branchId': r['branchId'],
                    'quantity': r['quantity'], 'unitCost': round(cost, 2), 'value': round(cost * r['quantity'], 2), 'expiresOn': r['expires_on'],
                    'daysLeft': left, 'status': 'Expired' if left < 0 else 'Expiring soon', 'source': r['source']})
    return out


def expiry_summary(rows):
    expired = [r for r in rows if r['status'] == 'Expired']; soon = [r for r in rows if r['status'] != 'Expired']
    return {'expiredLots': len(expired), 'expiredValue': money(sum(r['value'] for r in expired)),
            'expiringLots': len(soon), 'expiringValue': money(sum(r['value'] for r in soon))}


def apply_wastage(con, item, qty, reason, note, user_id, batch=None):
    """Deduct stock, drain the right lot(s), log the movement and the costed wastage record. Caller owns the transaction."""
    stamp = now(); wid = 'wst-' + uuid4().hex[:10]
    if batch is not None:
        con.execute('UPDATE stock_batches SET quantity=? WHERE id=?', (round(batch['quantity'] - qty, 6), batch['id']))
        cost_each = batch['unit_cost'] or unit_cost(con, item['branchId'], item['name'], item['unit'])
    else:
        taken = consume_batches(con, item['id'], qty)
        cost_each = unit_cost(con, item['branchId'], item['name'], item['unit'])
        priced = [t for t in taken if t['unit_cost']]
        if priced and len(priced) == len(taken):
            cost_each = sum(t['quantity'] * t['unit_cost'] for t in taken) / sum(t['quantity'] for t in taken)
    cost = round(cost_each * qty, 2)
    con.execute('UPDATE inventory_items SET quantity=quantity-?,updated_at=? WHERE id=?', (qty, stamp, item['id']))
    con.execute('INSERT INTO stock_movements VALUES(?,?,?,?,?,?)', (uuid4().hex, item['id'], -qty, 'Wastage: ' + reason, wid, stamp))
    con.execute('INSERT INTO wastage_records VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (wid, item['id'], item['branchId'], item['name'], item['unit'], qty, reason, note, cost, user_id, stamp))
    return wid, cost


def pct(current, previous):
    return None if not previous else round((current - previous) / previous * 100, 1)


def valid_day(value, label='Date'):
    try:
        datetime.strptime(value, '%Y-%m-%d')
    except (TypeError, ValueError):
        raise HTTPException(422, f'{label} must use YYYY-MM-DD format')


# ---------------------------------------------------------------- request bodies
class SupplierBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    contact: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=7, max_length=20)
    email: str = Field(default='', max_length=160)
    branchId: str
    status: Literal['Active', 'Inactive'] = 'Active'


class ExpenseBody(BaseModel):
    branchId: str
    category: str = Field(min_length=2, max_length=80)
    description: str = Field(min_length=2, max_length=240)
    amount: float = Field(gt=0, le=100000000)
    spentOn: str


class FeedbackUpdate(BaseModel):
    status: Literal['New', 'Reviewed', 'Resolved']
    response: str = Field(default='', max_length=1000)


class TransferIn(BaseModel):
    fromInventoryId: str
    toBranchId: str
    quantity: float = Field(gt=0, le=1000000)
    note: str = Field(default='', max_length=240)


class WastageIn(BaseModel):
    inventoryId: str
    quantity: float = Field(gt=0, le=1000000)
    reason: Literal['Expired', 'Spoiled', 'Spilled or dropped', 'Preparation waste', 'Damaged packaging', 'Other']
    note: str = Field(default='', max_length=240)


class TargetIn(BaseModel):
    revenueTarget: float = Field(ge=0, le=1000000000)
    expenseBudget: float = Field(default=0, ge=0, le=1000000000)


class OwnerBranchesIn(BaseModel):
    branchIds: list[str] = Field(max_length=100)


class WriteOffIn(BaseModel):
    note: str = Field(default='', max_length=240)


class CountCreate(BaseModel):
    branchId: str
    note: str = Field(default='', max_length=240)


class CountLine(BaseModel):
    inventoryId: str
    countedQty: float | None = Field(default=None, ge=0, le=10000000)


class CountLines(BaseModel):
    lines: list[CountLine] = Field(max_length=2000)


# ------------------------------------------------------------------- analytics
def collect_daily(con, branch_ids, start, end):
    """Per-branch, per-day building blocks used by every analytics view."""
    data = {}
    if not branch_ids:
        return data
    marks = ','.join('?' for _ in branch_ids)
    args = [*branch_ids, start.isoformat(), end.isoformat()]

    def cell(branch, day):
        return data.setdefault((branch, day), {'orders': 0, 'net': 0.0, 'gross': 0.0, 'disc': 0.0, 'expenses': 0.0, 'waste': 0.0,
                                               'fb_n': 0, 'fb_sum': 0, 'complaints': 0})
    for r in con.execute(f'''SELECT branchId,substr(date,1,10) d,COUNT(*) n,SUM(subtotal-discount) s,SUM(total) g,SUM(discount) x FROM orders
            WHERE branchId IN ({marks}) AND status!='Cancelled' AND substr(date,1,10) BETWEEN ? AND ? GROUP BY branchId,d''', args):
        c = cell(r['branchId'], r['d']); c['orders'] += r['n']; c['net'] += r['s'] or 0; c['gross'] += r['g'] or 0; c['disc'] += r['x'] or 0
    for r in con.execute(f'''SELECT branchId,spent_on d,SUM(amount) a FROM expenses
            WHERE branchId IN ({marks}) AND spent_on BETWEEN ? AND ? GROUP BY branchId,d''', args):
        cell(r['branchId'], r['d'])['expenses'] += r['a'] or 0
    for r in con.execute(f'''SELECT branchId,substr(created_at,1,10) d,SUM(cost) a FROM wastage_records
            WHERE branchId IN ({marks}) AND substr(created_at,1,10) BETWEEN ? AND ? GROUP BY branchId,d''', args):
        cell(r['branchId'], r['d'])['waste'] += r['a'] or 0
    for r in con.execute(f'''SELECT branchId,substr(created_at,1,10) d,COUNT(*) n,SUM(rating) s,SUM(kind='Complaint') c FROM customer_feedback
            WHERE branchId IN ({marks}) AND substr(created_at,1,10) BETWEEN ? AND ? GROUP BY branchId,d''', args):
        c = cell(r['branchId'], r['d']); c['fb_n'] += r['n']; c['fb_sum'] += r['s'] or 0; c['complaints'] += r['c'] or 0
    return data


def aggregate(data, branch_ids, first, last):
    total = {'orders': 0, 'net': 0.0, 'gross': 0.0, 'disc': 0.0, 'expenses': 0.0, 'waste': 0.0, 'fb_n': 0, 'fb_sum': 0, 'complaints': 0}
    ids = set(branch_ids)
    first_key, last_key = first.isoformat(), last.isoformat()
    for (branch, day), c in data.items():
        if branch in ids and first_key <= day <= last_key:
            for k in total:
                total[k] += c[k]
    return total


def money(value):
    return round(float(value), 2)


def summarize(total):
    profit = total['net'] - total['expenses']
    return {
        'netSales': money(total['net']), 'grossSales': money(total['gross']), 'discounts': money(total['disc']), 'expenses': money(total['expenses']),
        'profit': money(profit), 'margin': round(profit / total['net'] * 100, 1) if total['net'] else None,
        'orders': total['orders'], 'avgOrderValue': money(total['net'] / total['orders']) if total['orders'] else 0,
        'wastageCost': money(total['waste']),
        'avgRating': round(total['fb_sum'] / total['fb_n'], 2) if total['fb_n'] else None,
        'feedbackCount': total['fb_n'], 'complaints': total['complaints'],
    }


def build_window(period, today):
    if period == 'daily':
        start = today - timedelta(days=6)
        buckets = [{'start': start + timedelta(days=i), 'end': start + timedelta(days=i), 'label': (start + timedelta(days=i)).strftime('%a %d')} for i in range(7)]
    elif period == 'weekly':
        start = today - timedelta(days=55)
        buckets = []
        for i in range(8):
            b0 = start + timedelta(days=7 * i)
            buckets.append({'start': b0, 'end': b0 + timedelta(days=6), 'label': b0.strftime('%d %b')})
    else:
        year, month = today.year, today.month - 5
        while month <= 0:
            month += 12; year -= 1
        start = date(year, month, 1)
        buckets = []
        y, m = year, month
        for _ in range(6):
            last_day = calendar.monthrange(y, m)[1]
            buckets.append({'start': date(y, m, 1), 'end': min(date(y, m, last_day), today), 'label': date(y, m, 1).strftime('%b %Y')})
            m += 1
            if m > 12:
                m = 1; y += 1
    return start, buckets


def target_status(mtd, target, today):
    """Pace is deterministic: elapsed share of the month versus share of target achieved."""
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    elapsed = today.day / days_in_month
    achievement = round(mtd / target * 100, 1) if target else None
    projected = money(mtd / elapsed) if elapsed else 0
    pace = None
    if target:
        pace = 'ahead' if mtd >= target * elapsed else 'behind'
    return {'achievement': achievement, 'projected': projected, 'pace': pace, 'daysLeft': days_in_month - today.day}


def refresh_metrics(con, branch_ids, days=90):
    """Persist deterministic daily metrics so later modules can read trends without recomputing."""
    end = today_utc(); start = end - timedelta(days=days - 1)
    data = collect_daily(con, branch_ids, start, end)
    stamp = now(); rows = []
    for branch in branch_ids:
        for offset in range(days):
            day = (start + timedelta(days=offset)).isoformat()
            c = data.get((branch, day))
            if not c:
                continue
            rows.append((branch, day, money(c['net']), c['orders'], money(c['expenses']), money(c['net'] - c['expenses']), money(c['waste']),
                         c['fb_n'], round(c['fb_sum'] / c['fb_n'], 2) if c['fb_n'] else None, c['complaints'], stamp))
    con.executemany('''INSERT INTO performance_metrics(branchId,metric_date,net_sales,orders,expenses,profit,wastage_cost,feedback_count,avg_rating,complaints,computed_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(branchId,metric_date) DO UPDATE SET net_sales=excluded.net_sales,orders=excluded.orders,
        expenses=excluded.expenses,profit=excluded.profit,wastage_cost=excluded.wastage_cost,feedback_count=excluded.feedback_count,
        avg_rating=excluded.avg_rating,complaints=excluded.complaints,computed_at=excluded.computed_at''', rows)
    return len(rows)


# --------------------------------------------------------------------- routes
def register(app, d):
    """``d`` carries the shared helpers from main.py (db, require, scope, ...)."""

    def init():
        con = d.db()
        con.executescript(SCHEMA)
        if add_column(con, 'customer_feedback', 'kind', "TEXT NOT NULL DEFAULT 'Review'"):
            con.execute("UPDATE customer_feedback SET kind='Complaint' WHERE rating<=2")
        add_column(con, 'customer_feedback', 'category', "TEXT NOT NULL DEFAULT 'General'")
        add_column(con, 'customer_feedback', 'response', "TEXT NOT NULL DEFAULT ''")
        add_column(con, 'customer_feedback', 'responded_by', 'TEXT')
        add_column(con, 'customer_feedback', 'responded_at', 'TEXT')
        add_column(con, 'expenses', 'reference_id', 'TEXT')
        add_column(con, 'purchase_items', 'expires_on', 'TEXT')
        con.commit()
        # one-off: owners keep the four outlets they previously had hard-coded access to
        if not con.execute("SELECT 1 FROM app_meta WHERE key='owner_branches_backfill'").fetchone():
            for owner in con.execute("SELECT id FROM users WHERE role='Franchise Owner'").fetchall():
                for bid in ('b1', 'b2', 'b3', 'b4'):
                    con.execute('INSERT OR IGNORE INTO owner_branches SELECT ?,id FROM branches WHERE id=?', (owner['id'], bid))
            con.execute("INSERT OR REPLACE INTO app_meta VALUES('owner_branches_backfill',?)", (now(),))
        backfill_batches(con)
        con.commit()
        if os.getenv('FRANCHISE_SEED_DEMO', '1').lower() not in {'0', 'false', 'no'}:
            from seed_module2 import seed_module2
            seed_module2(con)
            backfill_batches(con)
            from seed_module2 import seed_module2_extras
            seed_module2_extras(con)
        ids = [r['id'] for r in con.execute('SELECT id FROM branches')]
        refresh_metrics(con, ids)
        con.commit(); con.close()
    init()

    def branch_filter(user, branch_id):
        allowed = d.allowed_branch_ids(user)
        if branch_id and branch_id != 'all':
            d.scope(user, branch_id)
            return [branch_id]
        return sorted(allowed)

    # ---- suppliers -------------------------------------------------------
    @app.put('/api/suppliers/{supplier_id}')
    def update_supplier(supplier_id: str, body: SupplierBody, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); old = con.execute('SELECT * FROM suppliers WHERE id=?', (supplier_id,)).fetchone()
        if not old:
            con.close(); raise HTTPException(404, 'Supplier not found')
        d.scope(user, old['branchId'])
        if body.branchId != old['branchId']:
            if con.execute('SELECT 1 FROM purchases WHERE supplier_id=? LIMIT 1', (supplier_id,)).fetchone():
                con.close(); raise HTTPException(409, 'This supplier has purchase history; create a new supplier for the other outlet')
            d.scope(user, body.branchId)
        con.execute('UPDATE suppliers SET name=?,contact=?,phone=?,email=?,branchId=?,status=? WHERE id=?',
                    (body.name.strip(), body.contact.strip(), body.phone, body.email.strip().lower(), body.branchId, body.status, supplier_id))
        con.commit(); con.close()
        return {'id': supplier_id, **d.model_data(body)}

    @app.delete('/api/suppliers/{supplier_id}')
    def delete_supplier(supplier_id: str, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); old = con.execute('SELECT branchId FROM suppliers WHERE id=?', (supplier_id,)).fetchone()
        if not old:
            con.close(); raise HTTPException(404, 'Supplier not found')
        d.scope(user, old['branchId'])
        if con.execute('SELECT 1 FROM purchases WHERE supplier_id=? LIMIT 1', (supplier_id,)).fetchone():
            con.close(); raise HTTPException(409, 'This supplier has purchase history. Mark it Inactive instead of deleting it.')
        con.execute('DELETE FROM suppliers WHERE id=?', (supplier_id,)); con.commit(); con.close()
        return {'ok': True}

    # ---- purchases -------------------------------------------------------
    @app.post('/api/purchases/{purchase_id}/cancel')
    def cancel_purchase(purchase_id: str, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); row = con.execute('SELECT branchId FROM purchases WHERE id=?', (purchase_id,)).fetchone()
        if not row:
            con.close(); raise HTTPException(404, 'Purchase not found')
        d.scope(user, row['branchId'])
        con.execute('BEGIN IMMEDIATE')
        status = con.execute('SELECT status FROM purchases WHERE id=?', (purchase_id,)).fetchone()['status']
        if status != 'Draft':
            con.rollback(); con.close(); raise HTTPException(409, 'Only draft purchases can be cancelled')
        con.execute("UPDATE purchases SET status='Cancelled' WHERE id=?", (purchase_id,)); con.commit(); con.close()
        return {'id': purchase_id, 'status': 'Cancelled'}

    # ---- expenses --------------------------------------------------------
    def load_expense(con, expense_id, user):
        row = con.execute('SELECT * FROM expenses WHERE id=?', (expense_id,)).fetchone()
        if not row:
            con.close(); raise HTTPException(404, 'Expense not found')
        d.scope(user, row['branchId'])
        if row['reference_id']:
            con.close(); raise HTTPException(409, f"This expense was created automatically by purchase {row['reference_id']} and cannot be edited here")
        return row

    @app.put('/api/expenses/{expense_id}')
    def update_expense(expense_id: str, body: ExpenseBody, user=Depends(d.current_user)):
        d.require(user, MANAGERS); valid_day(body.spentOn, 'Expense date')
        con = d.db(); row = load_expense(con, expense_id, user)
        if body.branchId != row['branchId']:
            d.scope(user, body.branchId)
        con.execute('UPDATE expenses SET branchId=?,category=?,description=?,amount=?,spent_on=? WHERE id=?',
                    (body.branchId, body.category, body.description.strip(), body.amount, body.spentOn, expense_id))
        con.commit(); con.close()
        return {'id': expense_id, **d.model_data(body)}

    @app.delete('/api/expenses/{expense_id}')
    def delete_expense(expense_id: str, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); load_expense(con, expense_id, user)
        con.execute('DELETE FROM expenses WHERE id=?', (expense_id,)); con.commit(); con.close()
        return {'ok': True}

    # ---- customer feedback ----------------------------------------------
    @app.put('/api/feedback/{feedback_id}')
    def update_feedback(feedback_id: str, body: FeedbackUpdate, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); row = con.execute('SELECT * FROM customer_feedback WHERE id=?', (feedback_id,)).fetchone()
        if not row:
            con.close(); raise HTTPException(404, 'Feedback not found')
        d.scope(user, row['branchId'])
        response = body.response.strip()
        if body.status == 'Resolved' and row['kind'] == 'Complaint' and not response:
            con.close(); raise HTTPException(422, 'Record how the complaint was resolved before marking it Resolved')
        con.execute('UPDATE customer_feedback SET status=?,response=?,responded_by=?,responded_at=? WHERE id=?',
                    (body.status, response, user['id'], now(), feedback_id))
        con.commit(); con.close()
        return {'id': feedback_id, 'status': body.status, 'response': response}

    # ---- inventory -------------------------------------------------------
    @app.delete('/api/inventory/{item_id}')
    def delete_inventory(item_id: str, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); row = con.execute('SELECT * FROM inventory_items WHERE id=?', (item_id,)).fetchone()
        if not row:
            con.close(); raise HTTPException(404, 'Inventory item not found')
        d.scope(user, row['branchId'])
        used = (con.execute('SELECT 1 FROM purchase_items WHERE inventory_id=? LIMIT 1', (item_id,)).fetchone()
                or con.execute('SELECT 1 FROM stock_transfers WHERE from_inventory_id=? OR to_inventory_id=? LIMIT 1', (item_id, item_id)).fetchone()
                or con.execute('SELECT 1 FROM wastage_records WHERE inventory_id=? LIMIT 1', (item_id,)).fetchone()
                or con.execute('SELECT 1 FROM stock_count_lines WHERE inventory_id=? LIMIT 1', (item_id,)).fetchone()
                or con.execute("SELECT 1 FROM stock_movements WHERE inventory_id=? AND reason NOT IN ('Opening stock','Manual adjustment') LIMIT 1", (item_id,)).fetchone())
        if used:
            con.close(); raise HTTPException(409, 'This item has purchase, order or transfer history. Set its quantity and minimum to zero instead of deleting it.')
        con.execute('BEGIN IMMEDIATE')
        con.execute('DELETE FROM stock_movements WHERE inventory_id=?', (item_id,))
        con.execute('DELETE FROM stock_batches WHERE inventory_id=?', (item_id,))
        con.execute('DELETE FROM inventory_items WHERE id=?', (item_id,)); con.commit(); con.close()
        return {'ok': True}

    @app.get('/api/stock-movements')
    def stock_movements(branchId: str | None = Query(default=None), inventoryId: str | None = Query(default=None),
                        limit: int = Query(default=200, ge=1, le=1000), user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        ids = branch_filter(user, branchId)
        if not ids:
            return []
        marks = ','.join('?' for _ in ids); args = [*ids]
        extra = ''
        if inventoryId:
            extra = ' AND m.inventory_id=?'; args.append(inventoryId)
        args.append(limit)
        return d.rows(f'''SELECT m.id,m.inventory_id AS inventoryId,i.name AS itemName,i.unit,i.branchId,m.delta,m.reason,
            m.reference_id AS referenceId,m.created_at AS createdAt FROM stock_movements m JOIN inventory_items i ON i.id=m.inventory_id
            WHERE i.branchId IN ({marks}){extra} ORDER BY m.created_at DESC LIMIT ?''', args)

    # ---- stock transfers -------------------------------------------------
    @app.get('/api/stock-transfers')
    def list_transfers(user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        allowed = d.allowed_branch_ids(user)
        found = d.rows('''SELECT t.*,fb.name AS fromName,tb.name AS toName FROM stock_transfers t
            JOIN branches fb ON fb.id=t.from_branch JOIN branches tb ON tb.id=t.to_branch ORDER BY t.created_at DESC LIMIT 300''')
        return [{'id': t['id'], 'itemName': t['item_name'], 'unit': t['unit'], 'quantity': t['quantity'], 'fromBranch': t['from_branch'],
                 'toBranch': t['to_branch'], 'fromName': t['fromName'], 'toName': t['toName'], 'note': t['note'], 'createdAt': t['created_at']}
                for t in found if t['from_branch'] in allowed or t['to_branch'] in allowed]

    @app.post('/api/stock-transfers')
    def create_transfer(body: TransferIn, user=Depends(d.current_user)):
        d.require(user, ADMINS)  # moving stock between outlets needs authority over both outlets
        con = d.db()
        src = con.execute('SELECT * FROM inventory_items WHERE id=?', (body.fromInventoryId,)).fetchone()
        if not src:
            con.close(); raise HTTPException(404, 'Source inventory item not found')
        d.scope(user, src['branchId']); d.scope(user, body.toBranchId)
        if src['branchId'] == body.toBranchId:
            con.close(); raise HTTPException(422, 'Choose a different destination outlet')
        if not con.execute('SELECT 1 FROM branches WHERE id=?', (body.toBranchId,)).fetchone():
            con.close(); raise HTTPException(422, 'Destination outlet does not exist')
        con.execute('BEGIN IMMEDIATE')
        src = con.execute('SELECT * FROM inventory_items WHERE id=?', (body.fromInventoryId,)).fetchone()
        if src['quantity'] < body.quantity:
            con.rollback(); con.close(); raise HTTPException(409, f"Only {src['quantity']:g} {src['unit']} of {src['name']} is available to transfer")
        dest = con.execute('SELECT * FROM inventory_items WHERE branchId=? AND lower(name)=lower(?) AND lower(unit)=lower(?)',
                           (body.toBranchId, src['name'], src['unit'])).fetchone()
        stamp = now()
        if dest:
            dest_id = dest['id']
        else:
            dest_id = 'inv-' + uuid4().hex[:10]
            con.execute('INSERT INTO inventory_items VALUES(?,?,?,?,?,?,?,?)', (dest_id, src['name'], src['category'], 0, src['unit'], 0, body.toBranchId, stamp))
        transfer_id = 'TR-' + datetime.now().strftime('%y%m') + '-' + uuid4().hex[:6].upper()
        con.execute('UPDATE inventory_items SET quantity=quantity-?,updated_at=? WHERE id=?', (body.quantity, stamp, src['id']))
        con.execute('UPDATE inventory_items SET quantity=quantity+?,updated_at=? WHERE id=?', (body.quantity, stamp, dest_id))
        moved = 0
        for lot in consume_batches(con, src['id'], body.quantity):  # the destination receives the same expiry dates
            add_batch(con, dest_id, lot['quantity'], lot['unit_cost'], lot['expires_on'], 'Transfer', transfer_id); moved += lot['quantity']
        if body.quantity - moved > 1e-9:
            add_batch(con, dest_id, round(body.quantity - moved, 6), 0, None, 'Transfer', transfer_id)
        con.execute('INSERT INTO stock_movements VALUES(?,?,?,?,?,?)', (uuid4().hex, src['id'], -body.quantity, 'Transfer out', transfer_id, stamp))
        con.execute('INSERT INTO stock_movements VALUES(?,?,?,?,?,?)', (uuid4().hex, dest_id, body.quantity, 'Transfer in', transfer_id, stamp))
        con.execute('INSERT INTO stock_transfers VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                    (transfer_id, src['name'], src['unit'], body.quantity, src['id'], dest_id, src['branchId'], body.toBranchId, body.note.strip(), user['id'], stamp))
        con.commit(); con.close()
        return {'id': transfer_id, 'fromInventoryId': src['id'], 'toInventoryId': dest_id, 'quantity': body.quantity}

    # ---- wastage ---------------------------------------------------------
    @app.get('/api/wastage')
    def list_wastage(branchId: str | None = Query(default=None), user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        ids = branch_filter(user, branchId)
        if not ids:
            return []
        marks = ','.join('?' for _ in ids)
        return d.rows(f'''SELECT w.id,w.inventory_id AS inventoryId,w.branchId,w.item_name AS itemName,w.unit,w.quantity,w.reason,w.note,w.cost,
            w.created_at AS createdAt,u.name AS recordedBy FROM wastage_records w LEFT JOIN users u ON u.id=w.recorded_by
            WHERE w.branchId IN ({marks}) ORDER BY w.created_at DESC LIMIT 300''', ids)

    @app.post('/api/wastage')
    def record_wastage(body: WastageIn, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); item = con.execute('SELECT * FROM inventory_items WHERE id=?', (body.inventoryId,)).fetchone()
        if not item:
            con.close(); raise HTTPException(404, 'Inventory item not found')
        d.scope(user, item['branchId'])
        con.execute('BEGIN IMMEDIATE')
        item = con.execute('SELECT * FROM inventory_items WHERE id=?', (body.inventoryId,)).fetchone()
        if item['quantity'] < body.quantity:
            con.rollback(); con.close(); raise HTTPException(409, f"Only {item['quantity']:g} {item['unit']} of {item['name']} is in stock")
        wid, cost = apply_wastage(con, item, body.quantity, body.reason, body.note.strip(), user['id'])
        con.commit(); con.close()
        return {'id': wid, 'cost': cost}

    # ---- targets ---------------------------------------------------------
    @app.get('/api/targets')
    def get_targets(month: str | None = Query(default=None), user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        month = month or today_utc().strftime('%Y-%m')
        if not MONTH_RE.match(month):
            raise HTTPException(422, 'Month must use YYYY-MM format')
        allowed = d.allowed_branch_ids(user)
        found = d.rows('SELECT branchId,month,revenue_target,expense_budget FROM performance_targets WHERE month=?', (month,))
        return [{'branchId': r['branchId'], 'month': r['month'], 'revenueTarget': r['revenue_target'], 'expenseBudget': r['expense_budget']}
                for r in found if r['branchId'] in allowed]

    @app.put('/api/targets/{branch_id}/{month}')
    def set_target(branch_id: str, month: str, body: TargetIn, user=Depends(d.current_user)):
        d.require(user, ADMINS); d.scope(user, branch_id)
        if not MONTH_RE.match(month):
            raise HTTPException(422, 'Month must use YYYY-MM format')
        con = d.db()
        if not con.execute('SELECT 1 FROM branches WHERE id=?', (branch_id,)).fetchone():
            con.close(); raise HTTPException(404, 'Branch not found')
        con.execute('''INSERT INTO performance_targets(branchId,month,revenue_target,expense_budget,updated_by,updated_at) VALUES(?,?,?,?,?,?)
            ON CONFLICT(branchId,month) DO UPDATE SET revenue_target=excluded.revenue_target,expense_budget=excluded.expense_budget,
            updated_by=excluded.updated_by,updated_at=excluded.updated_at''', (branch_id, month, body.revenueTarget, body.expenseBudget, user['id'], now()))
        con.commit(); con.close()
        return {'branchId': branch_id, 'month': month, 'revenueTarget': body.revenueTarget, 'expenseBudget': body.expenseBudget}

    # ---- performance analytics ------------------------------------------
    @app.get('/api/analytics/performance')
    def performance(period: str = Query(default='daily', alias='range'), branchId: str | None = Query(default=None), user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        if period not in {'daily', 'weekly', 'monthly'}:
            raise HTTPException(400, 'Invalid analytics range')
        ids = branch_filter(user, branchId)
        today = today_utc()
        start, buckets = build_window(period, today)
        span = (today - start).days + 1
        prior_end = start - timedelta(days=1); prior_start = prior_end - timedelta(days=span - 1)
        con = d.db()
        branches = {r['id']: dict(r) for r in con.execute('SELECT id,name,short,status,rating FROM branches')}
        # reach back to the start of last month too so month-to-date and target pacing always have data
        data_start = min(prior_start, today.replace(day=1))
        data = collect_daily(con, ids, data_start, today)

        current = summarize(aggregate(data, ids, start, today))
        prior = summarize(aggregate(data, ids, prior_start, prior_end))
        kpis = {**current, 'prior': {k: prior[k] for k in ('netSales', 'expenses', 'profit', 'orders')},
                'delta': {k: pct(current[k], prior[k]) for k in ('netSales', 'expenses', 'profit', 'orders')}}

        series = []
        for b in buckets:
            t = aggregate(data, ids, b['start'], b['end'])
            series.append({'label': b['label'], 'netSales': money(t['net']), 'expenses': money(t['expenses']),
                           'profit': money(t['net'] - t['expenses']), 'orders': t['orders']})

        month_key = today.strftime('%Y-%m'); month_first = today.replace(day=1)
        targets = {r['branchId']: r for r in con.execute('SELECT * FROM performance_targets WHERE month=?', (month_key,))}
        marks = ','.join('?' for _ in ids) or "''"
        low_rows = con.execute(f'''SELECT * FROM inventory_items WHERE branchId IN ({marks}) AND quantity<=minimum AND minimum>0
            ORDER BY CASE WHEN quantity<=0 THEN 0 ELSE 1 END, quantity*1.0/minimum LIMIT 200''', ids).fetchall()
        low_by_branch = {}
        for r in low_rows:
            low_by_branch[r['branchId']] = low_by_branch.get(r['branchId'], 0) + 1

        comparison = []
        for bid in ids:
            info = branches.get(bid)
            if not info:
                continue
            cur = summarize(aggregate(data, [bid], start, today)); prev = summarize(aggregate(data, [bid], prior_start, prior_end))
            mtd = summarize(aggregate(data, [bid], month_first, today))
            if info['status'] == 'Inactive' and not cur['orders'] and not cur['expenses']:
                continue
            target = targets.get(bid)
            tgt = None
            if target:
                tgt = {'month': month_key, 'revenueTarget': target['revenue_target'], 'expenseBudget': target['expense_budget'],
                       'mtdNetSales': mtd['netSales'], 'mtdExpenses': mtd['expenses'],
                       **target_status(mtd['netSales'], target['revenue_target'], today),
                       'budgetUsed': round(mtd['expenses'] / target['expense_budget'] * 100, 1) if target['expense_budget'] else None}
            comparison.append({'id': bid, 'name': info['name'], 'short': info['short'] or info['name'], 'status': info['status'],
                               **cur, 'rating': cur['avgRating'] if cur['avgRating'] is not None else (info['rating'] or None),
                               'salesDelta': pct(cur['netSales'], prev['netSales']), 'lowStockCount': low_by_branch.get(bid, 0), 'target': tgt})
        comparison.sort(key=lambda r: r['netSales'], reverse=True)

        scoped_targets = [r for r in comparison if r['target']]
        t_sum = sum(r['target']['revenueTarget'] for r in scoped_targets)
        t_mtd = sum(r['target']['mtdNetSales'] for r in scoped_targets)
        b_sum = sum(r['target']['expenseBudget'] for r in scoped_targets)
        b_used = sum(r['target']['mtdExpenses'] for r in scoped_targets)
        target_summary = {'month': month_key, 'branchesWithTargets': len(scoped_targets), 'revenueTarget': money(t_sum), 'mtdNetSales': money(t_mtd),
                          'expenseBudget': money(b_sum), 'mtdExpenses': money(b_used), **target_status(t_mtd, t_sum, today)} if scoped_targets else None

        top = []
        if ids:
            args = [*ids, start.isoformat(), today.isoformat()]
            menu = {r['id']: dict(r) for r in con.execute('SELECT id,name,emoji FROM menu_items')}
            for r in con.execute(f'''SELECT oi.itemId,SUM(oi.qty) units,SUM(oi.price*oi.qty) net FROM order_items oi JOIN orders o ON o.id=oi.order_id
                WHERE o.branchId IN ({marks}) AND o.status!='Cancelled' AND substr(o.date,1,10) BETWEEN ? AND ? GROUP BY oi.itemId
                ORDER BY units DESC LIMIT 6''', args):
                m = menu.get(r['itemId'], {})
                top.append({'id': r['itemId'], 'name': m.get('name', r['itemId']), 'emoji': m.get('emoji', '🍽️'), 'units': r['units'], 'netSales': money(r['net'])})
            categories = [{'category': r['category'], 'amount': money(r['a'])} for r in con.execute(
                f'''SELECT category,SUM(amount) a FROM expenses WHERE branchId IN ({marks}) AND spent_on BETWEEN ? AND ?
                    GROUP BY category ORDER BY a DESC''', args)]
            open_complaints = con.execute(f"SELECT COUNT(*) FROM customer_feedback WHERE branchId IN ({marks}) AND kind='Complaint' AND status!='Resolved'", ids).fetchone()[0]
        else:
            categories = []; open_complaints = 0

        low_stock = [{'id': r['id'], 'name': r['name'], 'branchId': r['branchId'], 'branch': (branches.get(r['branchId']) or {}).get('short') or r['branchId'],
                      'quantity': r['quantity'], 'minimum': r['minimum'], 'unit': r['unit'], 'status': 'Out of stock' if r['quantity'] <= 0 else 'Low stock'}
                     for r in low_rows[:10]]
        exp_rows = expiry_rows(con, ids, 7)
        stocktake = {'counts': 0, 'netVarianceValue': 0.0, 'shrinkValue': 0.0}
        if ids:
            r = con.execute(f'''SELECT COUNT(DISTINCT c.id) n,COALESCE(SUM(l.variance_value),0) net,COALESCE(SUM(CASE WHEN l.variance_value<0 THEN l.variance_value END),0) shrink
                FROM stock_count_lines l JOIN stock_counts c ON c.id=l.count_id WHERE c.status='Submitted' AND c.branchId IN ({marks})
                AND substr(c.submitted_at,1,10) BETWEEN ? AND ?''', [*ids, start.isoformat(), today.isoformat()]).fetchone()
            stocktake = {'counts': r['n'], 'netVarianceValue': money(r['net']), 'shrinkValue': money(-r['shrink'])}
        con.close()
        return {'range': period, 'expiry': {**expiry_summary(exp_rows), 'items': exp_rows[:8]}, 'stocktake': stocktake, 'from': start.isoformat(), 'to': today.isoformat(), 'generatedAt': now(), 'scope': ids,
                'definitions': {'netSales': 'Order subtotal after discounts, excluding GST, cancelled orders removed', 'profit': 'Net sales minus recorded expenses (purchases are expensed when stock is received)'},
                'kpis': {**kpis, 'openComplaints': open_complaints, 'lowStockCount': len(low_rows)}, 'series': series, 'branches': comparison,
                'topItems': top, 'expenseBreakdown': categories, 'lowStock': low_stock, 'targets': target_summary}

    @app.post('/api/analytics/snapshot')
    def snapshot(user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); count = refresh_metrics(con, sorted(d.allowed_branch_ids(user))); con.commit(); con.close()
        return {'rowsWritten': count}

    @app.get('/api/analytics/metrics')
    def metrics(days: int = Query(default=30, ge=1, le=365), branchId: str | None = Query(default=None), user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        ids = branch_filter(user, branchId)
        if not ids:
            return []
        marks = ','.join('?' for _ in ids)
        since = (today_utc() - timedelta(days=days - 1)).isoformat()
        return d.rows(f'''SELECT branchId,metric_date AS date,net_sales AS netSales,orders,expenses,profit,wastage_cost AS wastageCost,
            feedback_count AS feedbackCount,avg_rating AS avgRating,complaints FROM performance_metrics
            WHERE branchId IN ({marks}) AND metric_date>=? ORDER BY metric_date,branchId''', [*ids, since])

    # ---- franchise owner -> outlets -------------------------------------
    def owner_or_404(con, user_id):
        row = con.execute('SELECT id,name,role FROM users WHERE id=?', (user_id,)).fetchone()
        if not row:
            con.close(); raise HTTPException(404, 'User not found')
        if row['role'] != 'Franchise Owner':
            con.close(); raise HTTPException(422, 'Outlet assignment only applies to Franchise Owner accounts')
        return row

    @app.get('/api/users/{user_id}/branches')
    def get_owner_branches(user_id: str, user=Depends(d.current_user)):
        d.require(user, ['Super Admin'])
        con = d.db(); owner_or_404(con, user_id)
        ids = [r[0] for r in con.execute('SELECT branch_id FROM owner_branches WHERE user_id=? ORDER BY branch_id', (user_id,))]
        con.close()
        return {'userId': user_id, 'branchIds': ids}

    @app.put('/api/users/{user_id}/branches')
    def set_owner_branches(user_id: str, body: OwnerBranchesIn, user=Depends(d.current_user)):
        d.require(user, ['Super Admin'])
        wanted = sorted(set(body.branchIds))
        con = d.db(); owner_or_404(con, user_id)
        known = {r[0] for r in con.execute('SELECT id FROM branches')}
        unknown = [b for b in wanted if b not in known]
        if unknown:
            con.close(); raise HTTPException(422, f"Unknown outlet: {', '.join(unknown)}")
        con.execute('BEGIN IMMEDIATE')
        con.execute('DELETE FROM owner_branches WHERE user_id=?', (user_id,))
        con.executemany('INSERT INTO owner_branches VALUES(?,?)', [(user_id, b) for b in wanted])
        con.commit(); con.close()
        return {'userId': user_id, 'branchIds': wanted}

    # ---- expiry ----------------------------------------------------------
    @app.get('/api/expiry')
    def expiry(days: int = Query(default=7, ge=0, le=90), branchId: str | None = Query(default=None), user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        ids = branch_filter(user, branchId)
        con = d.db(); items = expiry_rows(con, ids, days); con.close()
        return {'days': days, 'summary': expiry_summary(items), 'items': items}

    @app.post('/api/expiry/{batch_id}/write-off')
    def write_off(batch_id: str, body: WriteOffIn, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db()
        row = con.execute('SELECT b.id,i.branchId FROM stock_batches b JOIN inventory_items i ON i.id=b.inventory_id WHERE b.id=?', (batch_id,)).fetchone()
        if not row:
            con.close(); raise HTTPException(404, 'Stock lot not found')
        d.scope(user, row['branchId'])
        con.execute('BEGIN IMMEDIATE')
        lot = con.execute('SELECT * FROM stock_batches WHERE id=?', (batch_id,)).fetchone()
        item = con.execute('SELECT * FROM inventory_items WHERE id=?', (lot['inventory_id'],)).fetchone()
        qty = min(lot['quantity'], item['quantity'])
        if qty <= 0:
            con.rollback(); con.close(); raise HTTPException(409, 'This lot has no stock left to write off')
        expired = bool(lot['expires_on']) and lot['expires_on'] < today_utc().isoformat()
        wid, cost = apply_wastage(con, item, qty, 'Expired' if expired else 'Spoiled', body.note.strip() or 'Written off from expiry list', user['id'], batch=lot)
        con.commit(); con.close()
        return {'id': wid, 'quantity': qty, 'cost': cost}

    # ---- stock counts (stocktake) ---------------------------------------
    def count_summary(con, c):
        lines = con.execute('SELECT * FROM stock_count_lines WHERE count_id=?', (c['id'],)).fetchall()
        counted = [l for l in lines if l['counted_qty'] is not None]
        done = c['status'] == 'Submitted'
        return {'id': c['id'], 'branchId': c['branchId'], 'status': c['status'], 'note': c['note'], 'createdAt': c['created_at'], 'submittedAt': c['submitted_at'],
                'itemsTotal': len(lines), 'itemsCounted': len(counted),
                'itemsWithVariance': sum(1 for l in counted if done and l['variance']),
                'varianceValue': money(sum(l['variance_value'] or 0 for l in counted)) if done else None,
                'shrinkValue': money(-sum(l['variance_value'] for l in counted if (l['variance_value'] or 0) < 0)) if done else None}

    def load_count(con, count_id, user):
        c = con.execute('SELECT * FROM stock_counts WHERE id=?', (count_id,)).fetchone()
        if not c:
            con.close(); raise HTTPException(404, 'Stock count not found')
        d.scope(user, c['branchId'])
        return c

    @app.get('/api/stock-counts')
    def list_counts(branchId: str | None = Query(default=None), user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        ids = branch_filter(user, branchId)
        if not ids:
            return []
        con = d.db()
        found = con.execute(f"SELECT * FROM stock_counts WHERE branchId IN ({','.join('?' for _ in ids)}) ORDER BY created_at DESC LIMIT 100", ids).fetchall()
        out = [count_summary(con, c) for c in found]; con.close()
        return out

    @app.post('/api/stock-counts')
    def create_count(body: CountCreate, user=Depends(d.current_user)):
        d.require(user, MANAGERS); d.scope(user, body.branchId)
        con = d.db()
        if not con.execute('SELECT 1 FROM branches WHERE id=?', (body.branchId,)).fetchone():
            con.close(); raise HTTPException(404, 'Branch not found')
        con.execute('BEGIN IMMEDIATE')
        if con.execute("SELECT 1 FROM stock_counts WHERE branchId=? AND status='Draft'", (body.branchId,)).fetchone():
            con.rollback(); con.close(); raise HTTPException(409, 'This outlet already has a stock count in progress. Finish or cancel it first.')
        items = con.execute('SELECT * FROM inventory_items WHERE branchId=? ORDER BY category,name', (body.branchId,)).fetchall()
        if not items:
            con.rollback(); con.close(); raise HTTPException(422, 'This outlet has no inventory items to count')
        cid = 'SC-' + datetime.now().strftime('%y%m') + '-' + uuid4().hex[:5].upper()
        con.execute('INSERT INTO stock_counts(id,branchId,status,note,created_by,created_at) VALUES(?,?,?,?,?,?)', (cid, body.branchId, 'Draft', body.note.strip(), user['id'], now()))
        for it in items:
            con.execute('INSERT INTO stock_count_lines(count_id,inventory_id,item_name,unit,system_qty,unit_cost) VALUES(?,?,?,?,?,?)',
                        (cid, it['id'], it['name'], it['unit'], it['quantity'], unit_cost(con, it['branchId'], it['name'], it['unit'])))
        con.commit(); con.close()
        return {'id': cid}

    @app.get('/api/stock-counts/{count_id}')
    def get_count(count_id: str, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); c = load_count(con, count_id, user)
        blind = c['status'] == 'Draft'  # counters should not see the system figure until they submit
        lines = [{'inventoryId': l['inventory_id'], 'itemName': l['item_name'], 'unit': l['unit'], 'countedQty': l['counted_qty'],
                  'systemQty': None if blind else l['system_qty'], 'variance': None if blind else l['variance'], 'unitCost': l['unit_cost'],
                  'varianceValue': None if blind else l['variance_value']}
                 for l in con.execute('SELECT l.*,i.category FROM stock_count_lines l JOIN inventory_items i ON i.id=l.inventory_id WHERE l.count_id=? ORDER BY i.category,l.item_name', (count_id,))]
        out = {**count_summary(con, c), 'lines': lines}; con.close()
        return out

    @app.put('/api/stock-counts/{count_id}/lines')
    def save_count(count_id: str, body: CountLines, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); c = load_count(con, count_id, user)
        if c['status'] != 'Draft':
            con.close(); raise HTTPException(409, 'Only a count in progress can be edited')
        valid = {r[0] for r in con.execute('SELECT inventory_id FROM stock_count_lines WHERE count_id=?', (count_id,))}
        if any(l.inventoryId not in valid for l in body.lines):
            con.close(); raise HTTPException(422, 'A line does not belong to this count')
        con.execute('BEGIN IMMEDIATE')
        con.executemany('UPDATE stock_count_lines SET counted_qty=? WHERE count_id=? AND inventory_id=?', [(l.countedQty, count_id, l.inventoryId) for l in body.lines])
        con.commit(); con.close()
        return {'saved': len(body.lines)}

    @app.post('/api/stock-counts/{count_id}/submit')
    def submit_count(count_id: str, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); c = load_count(con, count_id, user)
        con.execute('BEGIN IMMEDIATE')
        if con.execute('SELECT status FROM stock_counts WHERE id=?', (count_id,)).fetchone()['status'] != 'Draft':
            con.rollback(); con.close(); raise HTTPException(409, 'This count was already submitted or cancelled')
        lines = con.execute('SELECT * FROM stock_count_lines WHERE count_id=? AND counted_qty IS NOT NULL', (count_id,)).fetchall()
        if not lines:
            con.rollback(); con.close(); raise HTTPException(422, 'Count at least one item before submitting')
        stamp = now(); adjusted = 0
        for l in lines:
            item = con.execute('SELECT quantity FROM inventory_items WHERE id=?', (l['inventory_id'],)).fetchone()
            variance = round(l['counted_qty'] - item['quantity'], 6)
            con.execute('UPDATE stock_count_lines SET system_qty=?,variance=?,variance_value=? WHERE count_id=? AND inventory_id=?',
                        (item['quantity'], variance, round(variance * l['unit_cost'], 2), count_id, l['inventory_id']))
            if abs(variance) < 1e-9:
                continue
            adjusted += 1
            con.execute('UPDATE inventory_items SET quantity=?,updated_at=? WHERE id=?', (l['counted_qty'], stamp, l['inventory_id']))
            con.execute('INSERT INTO stock_movements VALUES(?,?,?,?,?,?)', (uuid4().hex, l['inventory_id'], variance, 'Stocktake adjustment', count_id, stamp))
            if variance < 0:
                consume_batches(con, l['inventory_id'], -variance)
            else:
                add_batch(con, l['inventory_id'], variance, l['unit_cost'], None, 'Stocktake', count_id)
        con.execute("UPDATE stock_counts SET status='Submitted',submitted_by=?,submitted_at=? WHERE id=?", (user['id'], stamp, count_id))
        con.commit()
        out = count_summary(con, con.execute('SELECT * FROM stock_counts WHERE id=?', (count_id,)).fetchone()); con.close()
        return {**out, 'adjusted': adjusted}

    @app.post('/api/stock-counts/{count_id}/cancel')
    def cancel_count(count_id: str, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); load_count(con, count_id, user)
        con.execute('BEGIN IMMEDIATE')
        if con.execute('SELECT status FROM stock_counts WHERE id=?', (count_id,)).fetchone()['status'] != 'Draft':
            con.rollback(); con.close(); raise HTTPException(409, 'Only a count in progress can be cancelled')
        con.execute("UPDATE stock_counts SET status='Cancelled' WHERE id=?", (count_id,)); con.commit(); con.close()
        return {'id': count_id, 'status': 'Cancelled'}
