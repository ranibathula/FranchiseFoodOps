"""Demo offers, plus redemptions on a sample of past orders (using the same rules engine as live billing).

Runs once per database (flag ``offers_demo_seed`` in app_meta). Disable with FRANCHISE_SEED_DEMO=0.
"""
import json
import random
from datetime import datetime, timedelta, timezone

import offers as offers_mod
import outlet_time

FLAG = 'offers_demo_seed'


def seed_offers(con):
    if con.execute('SELECT 1 FROM app_meta WHERE key=?', (FLAG,)).fetchone():
        return False
    today = outlet_time.now_local().date()
    iso = lambda offset: (today + timedelta(days=offset)).isoformat()
    stamp = datetime.now(timezone.utc).isoformat()
    cats = [r[0] for r in con.execute('SELECT DISTINCT category FROM menu_items ORDER BY category')]
    burger = next((c for c in cats if 'urger' in c), cats[0] if cats else None)

    # code, name, description, type, value, max, min, applies_to, targets, order_types, days(0=Mon), from, to, start, end, usage_limit, per_customer, status
    defs = [
        ('WELCOME10', 'Welcome offer', '10% off your first order with us', 'Percent', 10, 150, 300, 'Order', [], [], [], None, None, -90, 60, 0, 1, 'Active'),
        ('WEEKEND20', 'Weekend dine-in treat', '20% off dine-in on Saturday and Sunday', 'Percent', 20, 300, 500, 'Order', [], ['Dine-in'], [5, 6], None, None, -90, 60, 0, 0, 'Active'),
        ('LUNCH50', 'Weekday lunch deal', 'Flat ₹50 off between 12:00 and 15:00, Monday to Friday', 'Flat', 50, 0, 250, 'Order', [], [], [0, 1, 2, 3, 4], '12:00', '15:00', -90, 60, 0, 0, 'Active'),
        ('FIRST100', 'Big basket', 'Flat ₹100 off orders above ₹600, limited to the first 400 uses', 'Flat', 100, 0, 600, 'Order', [], [], [], None, None, -90, 60, 400, 0, 'Active'),
        ('FESTIVE25', 'Festive season', '25% off, season now over', 'Percent', 25, 200, 400, 'Order', [], [], [], None, None, -60, -10, 0, 0, 'Active'),
        ('NEWYEAR30', 'New Year special', '30% off, starts soon', 'Percent', 30, 400, 800, 'Order', [], [], [], None, None, 20, 40, 0, 0, 'Active'),
        ('STUDENT10', 'Student discount', '10% off for students (paused while we review it)', 'Percent', 10, 100, 200, 'Order', [], [], [], None, None, -90, 60, 0, 0, 'Paused'),
    ]
    if burger:
        defs.insert(3, ('BURGER15', 'Burger Fridays', f'15% off everything in {burger}', 'Percent', 15, 120, 0, 'Category', [burger], [], [], None, None, -90, 60, 0, 0, 'Active'))
    for code, name, desc, typ, val, mx, mn, applies, targets, otypes, days, tf, tt, start, end, limit, per, status in defs:
        con.execute('INSERT OR IGNORE INTO offers(id,code,name,description,type,value,max_discount,min_order,applies_to,targets,branches,order_types,days,time_from,time_to,'
                    'start_date,end_date,usage_limit,per_customer_limit,status,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    ('off-' + code.lower(), code, name, desc, typ, val, mx, mn, applies, json.dumps(targets), json.dumps(['all']), json.dumps(otypes), json.dumps(days),
                     tf, tt, iso(start), iso(end), limit, per, status, 'u1', stamp, stamp))

    # use some offers on past completed orders, oldest first so per-customer and usage limits behave as they would have
    rng = random.Random(11)
    codes = ['WELCOME10', 'WEEKEND20', 'LUNCH50', 'FIRST100', 'FESTIVE25'] + (['BURGER15'] if burger else [])
    chosen = {c: con.execute('SELECT * FROM offers WHERE code=?', (c,)).fetchone() for c in codes}
    for o in con.execute("SELECT id,phone,branchId,type,subtotal,date FROM orders WHERE status='Completed' AND discount=0 AND CAST(substr(id,9) AS INTEGER)>=2000 ORDER BY date").fetchall():
        if rng.random() > 0.17:
            continue
        offer = chosen[rng.choice(codes)]
        lines = [{'itemId': r['itemId'], 'price': r['price'], 'qty': r['qty'], 'category': r['category']} for r in con.execute(
            'SELECT oi.itemId,oi.price,oi.qty,m.category FROM order_items oi JOIN menu_items m ON m.id=oi.itemId WHERE oi.order_id=?', (o['id'],))]
        try:
            result = offers_mod.evaluate(con, offer, o['branchId'], o['type'], lines, o['phone'], outlet_time.to_local(o['date']))
        except offers_mod.OfferError:
            continue
        taxable = round(o['subtotal'] - result['discount'], 2)
        tax = round(taxable * 0.05, 2)
        con.execute('UPDATE orders SET discount=?,tax=?,total=?,offer_id=?,offer_code=? WHERE id=?', (result['discount'], tax, round(taxable + tax, 2), offer['id'], offer['code'], o['id']))
        offers_mod.record_redemption(con, offer, o['id'], o['branchId'], o['phone'], result['discount'], o['date'])
    con.execute('INSERT OR REPLACE INTO app_meta VALUES(?,?)', (FLAG, stamp))
    con.commit()
    return True
