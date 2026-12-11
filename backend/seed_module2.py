"""Demo data for Module 2 (inventory, recipes, suppliers, purchases, expenses, feedback, wastage, targets, order history).

Runs once per database (guarded by the ``module2_demo_seed`` flag in ``app_meta``) and only adds rows; it never
overwrites or deletes anything a user saved. Disable with ``FRANCHISE_SEED_DEMO=0``.
"""
import json
import random
from datetime import datetime, timedelta, timezone
from uuid import uuid4

FLAG = 'module2_demo_seed'
ACTIVE_BRANCHES = ['b1', 'b2', 'b3', 'b4', 'b5', 'b6']
# orders per day (weekday average) and cost scale per outlet
VOLUME = {'b1': 9, 'b2': 8, 'b3': 4, 'b4': 5, 'b5': 5, 'b6': 6}
SCALE = {'b1': 1.6, 'b2': 1.4, 'b3': 0.8, 'b4': 1.0, 'b5': 0.85, 'b6': 1.0}

# (name, category, unit, typical stock, minimum, unit cost in INR)
INGREDIENTS = [
    ('Paneer', 'Dairy', 'kg', 12, 5, 320), ('Chicken breast', 'Protein', 'kg', 20, 8, 240), ('Mozzarella', 'Dairy', 'kg', 10, 5, 520),
    ('All-purpose flour', 'Grains', 'kg', 40, 15, 42), ('Pizza sauce', 'Pantry', 'kg', 8, 3, 160), ('Fresh tomatoes', 'Produce', 'kg', 18, 8, 38),
    ('Onions', 'Produce', 'kg', 25, 10, 32), ('Basmati rice', 'Grains', 'kg', 35, 10, 110), ('Cooking oil', 'Pantry', 'L', 30, 10, 140),
    ('Milk', 'Dairy', 'L', 40, 15, 56), ('Coffee powder', 'Beverages', 'kg', 5, 2, 780), ('Potatoes', 'Produce', 'kg', 25, 10, 30),
    ('Burger buns', 'Grains', 'pcs', 150, 60, 9),
]
COST = {(n, u): c for n, _, u, _, _, c in INGREDIENTS}

# menu item id -> [(ingredient, unit, quantity per serving)]
RECIPES = {
    'm1': [('Paneer', 'kg', 0.15), ('Onions', 'kg', 0.03)],
    'm2': [('Chicken breast', 'kg', 0.2), ('Cooking oil', 'L', 0.05)],
    'm5': [('Chicken breast', 'kg', 0.2), ('Fresh tomatoes', 'kg', 0.1), ('Milk', 'L', 0.05)],
    'm7': [('Basmati rice', 'kg', 0.15), ('Onions', 'kg', 0.05), ('Cooking oil', 'L', 0.03)],
    'm9': [('All-purpose flour', 'kg', 0.2), ('Mozzarella', 'kg', 0.12), ('Pizza sauce', 'kg', 0.06)],
    'm12': [('Burger buns', 'pcs', 1), ('Potatoes', 'kg', 0.1), ('Fresh tomatoes', 'kg', 0.03)],
    'm13': [('Burger buns', 'pcs', 1), ('Chicken breast', 'kg', 0.15), ('Cooking oil', 'L', 0.04)],
    'm15': [('Coffee powder', 'kg', 0.015), ('Milk', 'L', 0.15)],
    'm16': [('Milk', 'L', 0.2)],
    'm18': [('Milk', 'L', 0.1), ('Cooking oil', 'L', 0.03)],
}

SUPPLIER_NAMES = [('Fresh Farm Produce', 'Anand Kumar'), ('Metro Dairy & Meats', 'Savita Hegde')]
RENT = {'b1': 180000, 'b2': 165000, 'b3': 70000, 'b4': 95000, 'b5': 60000, 'b6': 85000}
FEEDBACK_TEXT = {
    5: [('Food quality', 'Excellent food and quick service. Will come again.'), ('Service', 'Staff were warm and the order was perfect.'), ('Food quality', 'Best butter chicken in the area.')],
    4: [('Food quality', 'Tasty food, portions could be slightly bigger.'), ('Service', 'Good experience overall, a little crowded.'), ('Cleanliness', 'Clean place and friendly team.')],
    3: [('Wait time', 'Food was fine but we waited a while for the bill.'), ('Pricing', 'Decent meal, a bit pricey for the portion.')],
    2: [('Delivery', 'Delivery arrived late and the food was lukewarm.'), ('Service', 'Order was missing an item and nobody apologised.'), ('Wait time', 'Waited over 40 minutes for a simple order.')],
    1: [('Food quality', 'Burger was undercooked and the fries were stale.'), ('Cleanliness', 'Tables were dirty and not cleaned during our visit.')],
}


def seed_module2(con):
    if con.execute('SELECT 1 FROM app_meta WHERE key=?', (FLAG,)).fetchone():
        return False
    branches = {r['id'] for r in con.execute('SELECT id FROM branches')}
    live = [b for b in ACTIVE_BRANCHES if b in branches]
    if not live:
        return False
    rng = random.Random(42)
    now = datetime.now(timezone.utc)
    today = now.date()
    stamp = now.isoformat()

    # ---- inventory: every live outlet stocks every ingredient so recipe deduction always has a record
    inv = {}
    for row in con.execute('SELECT id,branchId,name,unit FROM inventory_items'):
        inv[(row['branchId'], row['name'].lower(), row['unit'].lower())] = row['id']
    low_cases = {('b6', 'Mozzarella'): 1.5, ('b3', 'Chicken breast'): 0, ('b2', 'Cooking oil'): 7, ('b1', 'Coffee powder'): 2.5, ('b4', 'Paneer'): 4}
    for b in live:
        for name, category, unit, typical, minimum, _ in INGREDIENTS:
            key = (b, name.lower(), unit.lower())
            if key in inv:
                continue
            qty = low_cases.get((b, name), round(typical * SCALE[b] * rng.uniform(0.7, 1.3), 1))
            iid = f'inv-{b}-{name.lower().replace(" ", "-")}'
            con.execute('INSERT INTO inventory_items VALUES(?,?,?,?,?,?,?,?)', (iid, name, category, qty, unit, round(minimum * SCALE[b], 1), b, stamp))
            con.execute('INSERT INTO stock_movements VALUES(?,?,?,?,?,?)', (uuid4().hex, iid, qty, 'Opening stock', None, stamp))
            inv[key] = iid

    # ---- recipes for each outlet that sells the item
    menu = {r['id']: json.loads(r['branches']) for r in con.execute('SELECT id,branches FROM menu_items')}
    for menu_id, lines in RECIPES.items():
        for b in live:
            if menu_id not in menu or b not in menu[menu_id]:
                continue
            for ingredient, unit, qty in lines:
                con.execute('INSERT OR IGNORE INTO branch_recipes VALUES(?,?,?,?,?,?)', (f'recipe-{b}-{menu_id}-{ingredient.lower().replace(" ", "-")}', menu_id, b, ingredient, qty, unit))

    # ---- suppliers
    suppliers = {}
    for b in live:
        existing = [r['id'] for r in con.execute("SELECT id FROM suppliers WHERE branchId=? AND status='Active'", (b,))]
        for i, (name, contact) in enumerate(SUPPLIER_NAMES):
            sid = f'sup-{b}-{i + 1}'
            con.execute('INSERT OR IGNORE INTO suppliers VALUES(?,?,?,?,?,?,?)', (sid, f'{name}', contact, f'90000{rng.randrange(10000, 99999)}', f'orders+{b}{i + 1}@supplier.invalid', b, 'Active'))
        suppliers[b] = existing + [f'sup-{b}-1', f'sup-{b}-2']

    # ---- historical purchases (received) -> they also create the matching expense, as the live flow does
    fresh = ['Fresh tomatoes', 'Onions', 'Potatoes', 'Milk']
    dry = ['All-purpose flour', 'Basmati rice', 'Cooking oil', 'Coffee powder', 'Burger buns']
    meat = ['Chicken breast', 'Paneer', 'Mozzarella', 'Pizza sauce']
    for b in live:
        for week in range(8, 0, -1):
            when = datetime.combine(today - timedelta(days=week * 7 - rng.randrange(0, 3)), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=11)
            group = rng.choice([fresh, dry, meat])
            sid = suppliers[b][-1 if group is meat else -2]
            pid = f'PO-{when:%y%m}-{b.upper()}W{week}'
            con.execute('INSERT OR IGNORE INTO purchases VALUES(?,?,?,?,?,?)', (pid, sid, b, 'Received', when.isoformat(), when.isoformat()))
            total = 0
            for name in group:
                unit = next(u for n, _, u, _, _, _ in INGREDIENTS if n == name)
                qty = round(rng.uniform(6, 22) * SCALE[b], 1) if unit != 'pcs' else round(rng.uniform(80, 200) * SCALE[b])
                cost = round(COST[(name, unit)] * rng.uniform(0.94, 1.08), 2)
                con.execute('INSERT OR IGNORE INTO purchase_items(id,purchase_id,inventory_id,quantity,unit_cost) VALUES(?,?,?,?,?)', (f'{pid}-{name[:4].lower()}', pid, inv[(b, name.lower(), unit.lower())], qty, cost))
                total += qty * cost
            con.execute('INSERT OR IGNORE INTO expenses(id,branchId,category,description,amount,spent_on,created_by,reference_id) VALUES(?,?,?,?,?,?,?,?)',
                        (f'exp-{pid}', b, 'Supplies', f'Stock purchase {pid}', round(total, 2), when.date().isoformat(), 'u1', pid))
        # one open draft so the purchase workflow has something to receive
        if b in ('b5', 'b6'):
            pid = f'PO-{today:%y%m}-{b.upper()}DRAFT'
            con.execute('INSERT OR IGNORE INTO purchases VALUES(?,?,?,?,?,?)', (pid, suppliers[b][-1], b, 'Draft', stamp, None))
            con.execute('INSERT OR IGNORE INTO purchase_items(id,purchase_id,inventory_id,quantity,unit_cost) VALUES(?,?,?,?,?)', (f'{pid}-1', pid, inv[(b, 'mozzarella', 'kg')], 10, COST[('Mozzarella', 'kg')]))

    # ---- recurring expenses for the current and two previous months
    first = today.replace(day=1)
    months = [first]
    for _ in range(2):
        months.append((months[-1] - timedelta(days=1)).replace(day=1))
    for b in live:
        for m in months:
            plan = [('Rent', 'Monthly outlet rent', RENT[b], 1), ('Utilities', 'Electricity and water', round(RENT[b] * rng.uniform(0.09, 0.13)), 8),
                    ('Payroll', 'Kitchen and counter salaries', round(RENT[b] * rng.uniform(1.5, 1.9)), 27)]
            if rng.random() < 0.5:
                plan.append(('Marketing', 'Local promotions', round(RENT[b] * 0.06), 15))
            if rng.random() < 0.3:
                plan.append(('Repairs', 'Equipment maintenance', round(RENT[b] * 0.04), 18))
            for category, description, amount, day in plan:
                spent = m.replace(day=min(day, 28))
                if spent <= today:
                    con.execute('INSERT OR IGNORE INTO expenses(id,branchId,category,description,amount,spent_on,created_by) VALUES(?,?,?,?,?,?,?)',
                                (f'exp-{b}-{m:%Y%m}-{category.lower()}', b, category, description, amount, spent.isoformat(), 'u1'))

    # ---- order history (completed / cancelled) for the last 60 days; ids start at 2000 so live ids keep counting upward
    menu_rows = [dict(r) for r in con.execute('SELECT id,name,price,branches,available FROM menu_items')]
    seq = 2000
    weekday_mult = [0.85, 0.85, 0.9, 0.95, 1.15, 1.45, 1.35]
    for offset in range(60, 0, -1):
        day = today - timedelta(days=offset)
        for b in live:
            pool = [m for m in menu_rows if b in json.loads(m['branches']) and m['available']]
            trend = 1 + (0.18 if b == 'b4' else -0.22 if b == 'b3' else 0) * (60 - offset) / 60  # b4 growing, b3 declining
            count = max(1, round(VOLUME[b] * weekday_mult[day.weekday()] * trend * rng.uniform(0.8, 1.2)))
            for _ in range(count):
                picked = {}
                for _ in range(rng.randint(1, 4)):
                    m = rng.choice(pool)
                    picked[m['id']] = picked.get(m['id'], 0) + rng.randint(1, 3)
                lines = [(mid, next(x['name'] for x in menu_rows if x['id'] == mid), next(x['price'] for x in menu_rows if x['id'] == mid), q) for mid, q in picked.items()]
                subtotal = sum(p * q for _, _, p, q in lines); tax = round(subtotal * 0.05, 2)
                when = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=rng.randint(6, 16), minutes=rng.randint(0, 59))
                seq += 1
                oid = f'FO-{day:%y%m}-{seq}'
                status = 'Cancelled' if rng.random() < 0.04 else 'Completed'
                con.execute('INSERT OR IGNORE INTO orders(id,customer,phone,branchId,type,payment,status,subtotal,tax,total,date) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                            (oid, rng.choice(['Aarav Patil', 'Sneha Hegde', 'Kiran Naik', 'Divya Bhat', 'Rahul Joshi', 'Pooja Shenoy', 'Anjali Desai', 'Karthik Murthy']),
                             f'98{rng.randrange(10000000, 99999999)}', b, rng.choice(['Dine-in', 'Takeaway', 'Delivery']), rng.choice(['UPI', 'Card', 'Cash']),
                             status, subtotal, tax, round(subtotal + tax, 2), when.isoformat()))
                con.executemany('INSERT INTO order_items(order_id,itemId,name,price,qty) VALUES(?,?,?,?,?)', [(oid, *line) for line in lines])

    # ---- customer feedback over the last 45 days
    for b in live:
        for i in range(10):
            bad = (b == 'b6' and i < 4) or (b == 'b3' and i < 3)  # recent complaint clusters worth investigating
            rating = rng.choice([1, 2, 2, 3]) if bad else rng.choices([5, 4, 3, 2, 1], [45, 30, 14, 8, 3])[0]
            category, comment = rng.choice(FEEDBACK_TEXT[rating])
            if b == 'b6' and bad:
                category, comment = 'Delivery', rng.choice(['Delivery arrived late and cold again.', 'Rider took over an hour, food was cold.', 'Late delivery for the third time this month.'])
            created = (now - timedelta(days=rng.randint(0, 5) if bad else rng.randint(0, 45), hours=rng.randint(0, 20))).isoformat()
            kind = 'Complaint' if rating <= 2 else 'Review'
            resolved = kind == 'Complaint' and not bad and rng.random() < 0.6
            con.execute('INSERT OR IGNORE INTO customer_feedback(id,branchId,customer,rating,comment,created_at,status,kind,category,response,responded_by,responded_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                        (f'fb-{b}-{i}', b, rng.choice(['Meera S', 'Arjun P', 'Fatima K', 'Naveen R', 'Lata B', 'Imran D', 'Chitra M', 'Vivek T']), rating, comment, created,
                         'Resolved' if resolved else ('Reviewed' if rating >= 4 and rng.random() < 0.3 else 'New'), kind, category,
                         'Apologised to the customer and offered a replacement on the next visit.' if resolved else '', 'u1' if resolved else None, created if resolved else None))

    # ---- wastage over the last 30 days (also deducts nothing now: the seeded stock already reflects it)
    reasons = ['Expired', 'Spoiled', 'Spilled or dropped', 'Preparation waste']
    for b in live:
        for _ in range(rng.randint(3, 6)):
            name, _, unit, _, _, cost = rng.choice(INGREDIENTS)
            qty = round(rng.uniform(0.5, 3), 1) if unit != 'pcs' else rng.randint(5, 20)
            when = (now - timedelta(days=rng.randint(1, 30), hours=rng.randint(0, 12))).isoformat()
            wid = f'wst-{uuid4().hex[:10]}'
            con.execute('INSERT INTO wastage_records VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (wid, inv[(b, name.lower(), unit.lower())], b, name, unit, qty, rng.choice(reasons), '', round(qty * cost, 2), 'u1', when))

    # ---- monthly targets: last month's actual plus 5-8% growth for the current month
    prev_month = months[1].strftime('%Y-%m'); this_month = first.strftime('%Y-%m')
    for b in live:
        actual = con.execute("SELECT COALESCE(SUM(subtotal),0) FROM orders WHERE branchId=? AND status!='Cancelled' AND substr(date,1,7)=?", (b, prev_month)).fetchone()[0]
        spend = con.execute('SELECT COALESCE(SUM(amount),0) FROM expenses WHERE branchId=? AND substr(spent_on,1,7)=?', (b, prev_month)).fetchone()[0]
        base = actual or VOLUME[b] * 30 * 600
        for month, growth in ((prev_month, 1.0), (this_month, rng.uniform(1.05, 1.08))):
            con.execute('INSERT OR IGNORE INTO performance_targets VALUES(?,?,?,?,?,?)', (b, month, round(base * growth / 1000) * 1000, round((spend or RENT[b] * 4) * 1.02 / 1000) * 1000, 'u1', stamp))

    con.execute('INSERT OR REPLACE INTO app_meta VALUES(?,?)', (FLAG, stamp))
    con.commit()
    return True


EXTRAS_FLAG = 'module2_extras_seed'


def seed_module2_extras(con):
    """Expiry dates on perishable lots and two past stock counts, so the expiry and stocktake screens have data."""
    if con.execute('SELECT 1 FROM app_meta WHERE key=?', (EXTRAS_FLAG,)).fetchone():
        return False
    live = [r['id'] for r in con.execute('SELECT id FROM branches') if r['id'] in ACTIVE_BRANCHES]
    if not live:
        return False
    rng = random.Random(7)
    now = datetime.now(timezone.utc)
    today = now.date()
    marks = ','.join('?' for _ in live)
    offsets = [-2, 1, 2, 3, 5, 9, 14, 21, 30, 30]
    for lot in con.execute(f"""SELECT b.id FROM stock_batches b JOIN inventory_items i ON i.id=b.inventory_id
            WHERE b.expires_on IS NULL AND b.quantity>0 AND i.category IN ('Produce','Dairy','Protein') AND i.branchId IN ({marks})""", live).fetchall():
        con.execute('UPDATE stock_batches SET expires_on=? WHERE id=?', ((today + timedelta(days=rng.choice(offsets))).isoformat(), lot['id']))
    for branch, shrink in (('b1', {'Paneer': 0.8, 'Chicken breast': 1.2, 'Cooking oil': 1.5}), ('b6', {'Mozzarella': 0.6, 'Milk': 2.0, 'Burger buns': 12})):
        if branch not in live:
            continue
        cid = f'SC-{(now - timedelta(days=6)):%y%m}-{branch.upper()}H'
        when = (now - timedelta(days=6)).isoformat()
        con.execute("INSERT OR IGNORE INTO stock_counts VALUES(?,?,?,?,?,?,?,?)", (cid, branch, 'Submitted', 'Weekly count', 'u1', when, 'u1', when))
        for item in con.execute('SELECT * FROM inventory_items WHERE branchId=? ORDER BY name LIMIT 10', (branch,)).fetchall():
            loss = shrink.get(item['name'], 0)
            cost = COST.get((item['name'], item['unit']), 0)
            counted = item['quantity']
            con.execute('INSERT OR IGNORE INTO stock_count_lines VALUES(?,?,?,?,?,?,?,?,?)',
                        (cid, item['id'], item['name'], item['unit'], round(counted + loss, 2), counted, -loss, cost, round(-loss * cost, 2)))
    con.execute('INSERT OR REPLACE INTO app_meta VALUES(?,?)', (EXTRAS_FLAG, now.isoformat()))
    con.commit()
    return True
