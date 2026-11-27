"""Module 2 backend tests.  Run from the repo root:  python -m pytest backend -q

Each run uses a throw-away SQLite file, so your real franchiseops.db is never touched.
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
_tmp = tempfile.mkdtemp()
os.environ['FRANCHISE_DB_PATH'] = str(Path(_tmp) / 'test.db')
os.environ['FRANCHISE_SEED_DEMO'] = '1'

from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402

client = TestClient(main.app)


def login(email):
    r = client.post('/api/auth/login', json={'email': email, 'password': 'demo1234'})
    assert r.status_code == 200, r.text
    return {'Authorization': 'Bearer ' + r.json()['token']}


@pytest.fixture(scope='module')
def admin():
    return login('admin@franchiseops.ai')


@pytest.fixture(scope='module')
def owner():
    return login('owner@franchiseops.ai')


@pytest.fixture(scope='module')
def manager():  # Hubballi (b5)
    return login('manager@franchiseops.ai')


@pytest.fixture(scope='module')
def staff():
    return login('staff@franchiseops.ai')


def inv_item(headers, branch, name):
    return next(i for i in client.get('/api/inventory', headers=headers).json() if i['branchId'] == branch and i['name'] == name)


# ------------------------------------------------------------------ seed / schema
def test_seed_is_idempotent():
    con = main.db()
    before = con.execute('SELECT COUNT(*) FROM orders').fetchone()[0]
    con.close()
    from seed_module2 import seed_module2
    con = main.db()
    assert seed_module2(con) is False
    assert con.execute('SELECT COUNT(*) FROM orders').fetchone()[0] == before
    con.close()


def test_every_live_branch_stocks_every_recipe_ingredient(admin):
    stock = {(i['branchId'], i['name'].lower(), i['unit'].lower()) for i in client.get('/api/inventory', headers=admin).json()}
    for recipe in client.get('/api/recipes', headers=admin).json():
        for line in recipe['ingredients']:
            assert (recipe['branchId'], line['ingredientName'].lower(), line['unit'].lower()) in stock


# ------------------------------------------------------------------ access control
def test_staff_cannot_reach_operations_data(staff):
    for path in ['/api/analytics/performance', '/api/wastage', '/api/stock-movements', '/api/stock-transfers', '/api/targets']:
        assert client.get(path, headers=staff).status_code == 403, path
    assert client.get('/api/analytics/performance').status_code == 401


def test_manager_is_limited_to_own_branch(manager):
    data = client.get('/api/analytics/performance?range=weekly', headers=manager).json()
    assert data['scope'] == ['b5'] and [b['id'] for b in data['branches']] == ['b5']
    assert client.get('/api/analytics/performance?branchId=b1', headers=manager).status_code == 403
    assert client.get('/api/stock-movements?branchId=b1', headers=manager).status_code == 403
    assert client.get('/api/wastage?branchId=b2', headers=manager).status_code == 403
    others = [t for t in client.get('/api/targets', headers=manager).json() if t['branchId'] != 'b5']
    assert others == []


def test_owner_cannot_see_branch_outside_group(owner):
    data = client.get('/api/analytics/performance', headers=owner).json()
    assert set(data['scope']) == {'b1', 'b2', 'b3', 'b4'}
    assert client.get('/api/analytics/performance?branchId=b5', headers=owner).status_code == 403


def test_only_admins_set_targets_and_transfer(manager, owner, admin):
    body = {'revenueTarget': 500000, 'expenseBudget': 300000}
    assert client.put('/api/targets/b5/2026-11', json=body, headers=manager).status_code == 403
    assert client.put('/api/targets/b5/2026-11', json=body, headers=owner).status_code == 403  # b5 outside the owner's group
    assert client.put('/api/targets/b1/2026-11', json=body, headers=owner).status_code == 200
    assert client.put('/api/targets/b1/not-a-month', json=body, headers=admin).status_code == 422
    mozz = inv_item(admin, 'b1', 'Mozzarella')
    assert client.post('/api/stock-transfers', json={'fromInventoryId': mozz['id'], 'toBranchId': 'b2', 'quantity': 1}, headers=manager).status_code == 403


# ------------------------------------------------------------------ analytics
def test_performance_numbers_reconcile_with_raw_data(admin):
    for period in ['daily', 'weekly', 'monthly']:
        data = client.get(f'/api/analytics/performance?range={period}', headers=admin).json()
        k = data['kpis']
        assert round(sum(s['netSales'] for s in data['series']), 2) == pytest.approx(k['netSales'], abs=0.05)
        assert round(sum(s['expenses'] for s in data['series']), 2) == pytest.approx(k['expenses'], abs=0.05)
        assert k['profit'] == pytest.approx(k['netSales'] - k['expenses'], abs=0.05)
        assert sum(b['netSales'] for b in data['branches']) == pytest.approx(k['netSales'], abs=0.1)
        assert sum(b['orders'] for b in data['branches']) == k['orders']
    assert client.get('/api/analytics/performance?range=yearly', headers=admin).status_code == 400


def test_net_sales_exclude_gst_and_cancelled(admin):
    data = client.get('/api/analytics/performance?range=daily&branchId=b1', headers=admin).json()
    con = main.db()
    from datetime import timedelta
    start = (main.module2.today_utc() - timedelta(days=6)).isoformat()
    expected = con.execute("SELECT COALESCE(SUM(subtotal),0) FROM orders WHERE branchId='b1' AND status!='Cancelled' AND substr(date,1,10)>=?", (start,)).fetchone()[0]
    con.close()
    assert data['kpis']['netSales'] == pytest.approx(expected, abs=0.05)
    assert data['kpis']['grossSales'] > data['kpis']['netSales']


def test_targets_pace_and_low_stock_are_reported(admin):
    data = client.get('/api/analytics/performance?range=monthly', headers=admin).json()
    assert data['targets']['revenueTarget'] > 0 and data['targets']['pace'] in {'ahead', 'behind'}
    assert any(s['status'] == 'Out of stock' for s in data['lowStock'])
    assert data['topItems'] and data['expenseBreakdown']


def test_snapshot_persists_daily_metrics(admin):
    assert client.post('/api/analytics/snapshot', headers=admin).json()['rowsWritten'] > 0
    rows = client.get('/api/analytics/metrics?days=7&branchId=b1', headers=admin).json()
    assert rows and all(r['branchId'] == 'b1' for r in rows)


# ------------------------------------------------------------------ purchases -> stock -> expense
def test_receiving_a_purchase_adds_stock_and_books_one_expense(admin):
    flour = inv_item(admin, 'b4', 'All-purpose flour')
    supplier = next(s for s in client.get('/api/suppliers', headers=admin).json() if s['branchId'] == 'b4')
    po = client.post('/api/purchases', headers=admin, json={'supplierId': supplier['id'], 'branchId': 'b4', 'lines': [
        {'inventoryId': flour['id'], 'quantity': 10, 'unitCost': 45}, {'inventoryId': inv_item(admin, 'b4', 'Onions')['id'], 'quantity': 5, 'unitCost': 30}]}).json()
    listed = next(p for p in client.get('/api/purchases', headers=admin).json() if p['id'] == po['id'])
    assert listed['total'] == 600
    assert client.post(f"/api/purchases/{po['id']}/receive", headers=admin).json()['total'] == 600
    assert client.post(f"/api/purchases/{po['id']}/receive", headers=admin).status_code == 409  # no double receipt
    assert inv_item(admin, 'b4', 'All-purpose flour')['quantity'] == flour['quantity'] + 10
    expense = [e for e in client.get('/api/expenses', headers=admin).json() if e.get('reference_id') == po['id']]
    assert len(expense) == 1 and expense[0]['amount'] == 600 and expense[0]['category'] == 'Supplies'
    assert client.put(f"/api/expenses/{expense[0]['id']}", headers=admin, json={'branchId': 'b4', 'category': 'Supplies', 'description': 'x edit', 'amount': 1, 'spentOn': '2026-11-01'}).status_code == 409
    assert client.delete(f"/api/expenses/{expense[0]['id']}", headers=admin).status_code == 409


def test_cancel_only_draft_and_inactive_suppliers_blocked(admin):
    flour = inv_item(admin, 'b2', 'All-purpose flour')
    sup = client.post('/api/suppliers', headers=admin, json={'name': 'Test Supplier', 'contact': 'Tester', 'phone': '9000000001', 'email': '', 'branchId': 'b2', 'status': 'Active'}).json()
    po = client.post('/api/purchases', headers=admin, json={'supplierId': sup['id'], 'branchId': 'b2', 'lines': [{'inventoryId': flour['id'], 'quantity': 1, 'unitCost': 1}]}).json()
    assert client.post(f"/api/purchases/{po['id']}/cancel", headers=admin).json()['status'] == 'Cancelled'
    assert client.post(f"/api/purchases/{po['id']}/receive", headers=admin).status_code == 409
    assert client.post(f"/api/purchases/{po['id']}/cancel", headers=admin).status_code == 409
    # supplier with history cannot be deleted; becomes inactive and then cannot be used
    assert client.delete(f"/api/suppliers/{sup['id']}", headers=admin).status_code == 409
    client.put(f"/api/suppliers/{sup['id']}", headers=admin, json={'name': 'Test Supplier', 'contact': 'Tester', 'phone': '9000000001', 'email': '', 'branchId': 'b2', 'status': 'Inactive'})
    assert client.post('/api/purchases', headers=admin, json={'supplierId': sup['id'], 'branchId': 'b2', 'lines': [{'inventoryId': flour['id'], 'quantity': 1, 'unitCost': 1}]}).status_code == 422
    fresh = client.post('/api/suppliers', headers=admin, json={'name': 'Never Used', 'contact': 'Tester', 'phone': '9000000002', 'email': '', 'branchId': 'b2', 'status': 'Active'}).json()
    assert client.delete(f"/api/suppliers/{fresh['id']}", headers=admin).status_code == 200


# ------------------------------------------------------------------ wastage / transfers / ledger
def test_wastage_deducts_stock_costs_it_and_rolls_back_on_overdraw(admin):
    item = inv_item(admin, 'b1', 'Potatoes')
    r = client.post('/api/wastage', headers=admin, json={'inventoryId': item['id'], 'quantity': 2, 'reason': 'Spoiled'})
    assert r.status_code == 200 and r.json()['cost'] > 0
    assert inv_item(admin, 'b1', 'Potatoes')['quantity'] == pytest.approx(item['quantity'] - 2)
    too_much = client.post('/api/wastage', headers=admin, json={'inventoryId': item['id'], 'quantity': 99999, 'reason': 'Expired'})
    assert too_much.status_code == 409
    assert inv_item(admin, 'b1', 'Potatoes')['quantity'] == pytest.approx(item['quantity'] - 2)
    ledger = client.get(f"/api/stock-movements?inventoryId={item['id']}", headers=admin).json()
    assert ledger[0]['reason'] == 'Wastage: Spoiled' and ledger[0]['delta'] == -2


def test_transfer_moves_stock_atomically_and_creates_destination_record(admin):
    # an ingredient that only exists at the source outlet, so the destination record must be created
    src = client.post('/api/inventory', headers=admin, json={'name': 'Saffron', 'category': 'Pantry', 'quantity': 50, 'unit': 'g', 'minimum': 5, 'branchId': 'b1'}).json()
    r = client.post('/api/stock-transfers', headers=admin, json={'fromInventoryId': src['id'], 'toBranchId': 'b3', 'quantity': 20, 'note': 'weekend rush'})
    assert r.status_code == 200, r.text
    assert inv_item(admin, 'b1', 'Saffron')['quantity'] == 30
    assert inv_item(admin, 'b3', 'Saffron')['quantity'] == 20
    # same outlet and overdraw are rejected, and a rejected transfer leaves both sides untouched
    assert client.post('/api/stock-transfers', headers=admin, json={'fromInventoryId': src['id'], 'toBranchId': 'b1', 'quantity': 1}).status_code == 422
    assert client.post('/api/stock-transfers', headers=admin, json={'fromInventoryId': src['id'], 'toBranchId': 'b3', 'quantity': 31}).status_code == 409
    assert inv_item(admin, 'b1', 'Saffron')['quantity'] == 30 and inv_item(admin, 'b3', 'Saffron')['quantity'] == 20
    # second transfer reuses the destination record instead of creating another
    assert client.post('/api/stock-transfers', headers=admin, json={'fromInventoryId': src['id'], 'toBranchId': 'b3', 'quantity': 5}).status_code == 200
    assert inv_item(admin, 'b3', 'Saffron')['quantity'] == 25
    assert sum(1 for i in client.get('/api/inventory', headers=admin).json() if i['branchId'] == 'b3' and i['name'] == 'Saffron') == 1
    assert any(t['id'] == r.json()['id'] for t in client.get('/api/stock-transfers', headers=admin).json())
    ledger = client.get(f"/api/stock-movements?inventoryId={src['id']}", headers=admin).json()
    assert [m['reason'] for m in ledger][:2] == ['Transfer out', 'Transfer out']


def test_inventory_delete_guard(admin):
    new = client.post('/api/inventory', headers=admin, json={'name': 'Test spice', 'category': 'Pantry', 'quantity': 3, 'unit': 'kg', 'minimum': 1, 'branchId': 'b1'}).json()
    assert client.delete(f"/api/inventory/{new['id']}", headers=admin).status_code == 200
    used = inv_item(admin, 'b1', 'Potatoes')
    assert client.delete(f"/api/inventory/{used['id']}", headers=admin).status_code == 409


# ------------------------------------------------------------------ order completion still deducts stock
def test_completing_an_order_deducts_recipe_stock(admin):
    before = inv_item(admin, 'b6', 'Mozzarella')['quantity'], inv_item(admin, 'b6', 'All-purpose flour')['quantity']
    order = client.post('/api/orders', headers=admin, json={'customer': 'Test Guest', 'phone': '9876543210', 'branchId': 'b6', 'type': 'Dine-in', 'payment': 'Cash',
                                                           'lines': [{'itemId': 'm9', 'name': 'Margherita Pizza', 'price': 1, 'qty': 2}]}).json()
    for status in ['Preparing', 'Ready', 'Completed']:
        assert client.patch(f"/api/orders/{order['id']}/status", headers=admin, json={'status': status}).status_code == 200
    assert inv_item(admin, 'b6', 'Mozzarella')['quantity'] == pytest.approx(before[0] - 0.24)
    assert inv_item(admin, 'b6', 'All-purpose flour')['quantity'] == pytest.approx(before[1] - 0.4)


# ------------------------------------------------------------------ feedback
def test_feedback_resolution_workflow(admin, manager, staff):
    r = client.post('/api/feedback', headers=staff, json={'branchId': 'b5', 'customer': 'Walk-in', 'rating': 1, 'comment': 'Cold food and slow service', 'category': 'Service'})
    assert r.status_code == 200
    fid = r.json()['id']
    row = next(f for f in client.get('/api/feedback', headers=manager).json() if f['id'] == fid)
    assert row['kind'] == 'Complaint' and row['category'] == 'Service' and row['status'] == 'New'
    assert client.put(f'/api/feedback/{fid}', headers=manager, json={'status': 'Resolved', 'response': ''}).status_code == 422
    assert client.put(f'/api/feedback/{fid}', headers=staff, json={'status': 'Reviewed'}).status_code == 403
    assert client.put(f'/api/feedback/{fid}', headers=manager, json={'status': 'Resolved', 'response': 'Called the guest and refunded.'}).status_code == 200
    row = next(f for f in client.get('/api/feedback', headers=manager).json() if f['id'] == fid)
    assert row['status'] == 'Resolved' and row['response'].startswith('Called')
    assert client.put(f'/api/feedback/{fid}', headers=admin, json={'status': 'Reviewed'}).status_code == 200
    other = next(f for f in client.get('/api/feedback', headers=admin).json() if f['branchId'] == 'b1')
    assert client.put(f"/api/feedback/{other['id']}", headers=manager, json={'status': 'Reviewed'}).status_code == 403


def test_expense_crud_and_validation(admin, manager):
    r = client.post('/api/expenses', headers=manager, json={'branchId': 'b5', 'category': 'Repairs', 'description': 'Fix fryer', 'amount': 4200, 'spentOn': '2026-11-20'})
    assert r.status_code == 200
    eid = r.json()['id']
    assert client.post('/api/expenses', headers=manager, json={'branchId': 'b5', 'category': 'Repairs', 'description': 'Bad date', 'amount': 1, 'spentOn': 'yesterday'}).status_code == 422
    assert client.post('/api/expenses', headers=manager, json={'branchId': 'b1', 'category': 'Repairs', 'description': 'Other outlet', 'amount': 1, 'spentOn': '2026-11-20'}).status_code == 403
    assert client.put(f'/api/expenses/{eid}', headers=manager, json={'branchId': 'b5', 'category': 'Repairs', 'description': 'Fix fryer', 'amount': 5000, 'spentOn': '2026-11-20'}).status_code == 200
    assert next(e for e in client.get('/api/expenses', headers=manager).json() if e['id'] == eid)['amount'] == 5000
    assert client.delete(f'/api/expenses/{eid}', headers=admin).status_code == 200


def test_recipes_report_cost_per_serving(admin):
    recipe = next(r for r in client.get('/api/recipes', headers=admin).json() if r['menuItemId'] == 'm9' and r['branchId'] == 'b1')
    assert recipe['costPerServing'] > 0 and recipe['menuPrice'] == 249
