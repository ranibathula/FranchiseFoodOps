"""Offers & discount tests.  Run:  python -m pytest backend -q   (uses a temporary database)"""
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
os.environ.setdefault('FRANCHISE_DB_PATH', str(Path(tempfile.mkdtemp()) / 'offers.db'))
os.environ.setdefault('FRANCHISE_SEED_DEMO', '1')

from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402
import outlet_time  # noqa: E402

client = TestClient(main.app)


def login(email):
    r = client.post('/api/auth/login', json={'email': email, 'password': 'demo1234'})
    return {'Authorization': 'Bearer ' + r.json()['token']}


@pytest.fixture(scope='module')
def admin():
    return login('admin@franchiseops.ai')


@pytest.fixture(scope='module')
def owner():
    return login('owner@franchiseops.ai')


@pytest.fixture(scope='module')
def manager():
    return login('manager@franchiseops.ai')


@pytest.fixture(scope='module')
def staff():
    return login('staff@franchiseops.ai')


def day(offset=0):
    return (outlet_time.now_local().date() + timedelta(days=offset)).isoformat()


def body(code, **kw):
    base = {'code': code, 'name': 'Test offer ' + code, 'description': '', 'type': 'Percent', 'value': 10, 'maxDiscount': 0, 'minOrder': 0, 'appliesTo': 'Order', 'targets': [],
            'branches': ['b5'], 'orderTypes': [], 'days': [], 'timeFrom': None, 'timeTo': None, 'startDate': day(-1), 'endDate': day(30), 'usageLimit': 0, 'perCustomerLimit': 0}
    base.update(kw)
    return base


def make(admin, code, **kw):
    r = client.post('/api/offers', json=body(code, **kw), headers=admin)
    assert r.status_code == 200, r.text
    return r.json()


def order(headers, items, code=None, branch='b5', phone='9876500001', otype='Dine-in'):
    payload = {'customer': 'Offer Tester', 'phone': phone, 'branchId': branch, 'type': otype, 'payment': 'Cash', 'lines': [{'itemId': i, 'name': i, 'price': 1, 'qty': q} for i, q in items]}
    if code:
        payload['offerCode'] = code
    return client.post('/api/orders', json=payload, headers=headers)


def price(item_id):
    con = main.db(); p = con.execute('SELECT price FROM menu_items WHERE id=?', (item_id,)).fetchone()[0]; con.close()
    return p


# ------------------------------------------------------------------ discount maths
def test_percent_discount_is_taken_before_gst_and_uses_server_prices(admin, staff):
    make(admin, 'PCT10', value=10)
    p = price('m1'); sub = p * 2
    r = order(staff, [('m1', 2)], 'pct10')            # lower-case code is accepted; the client price of 1 is ignored
    assert r.status_code == 200, r.text
    o = r.json()
    assert o['subtotal'] == sub and o['discount'] == pytest.approx(sub * 0.1) and o['offer_code'] == 'PCT10'
    assert o['tax'] == pytest.approx(round((sub - o['discount']) * 0.05, 2)) and o['total'] == pytest.approx(round((sub - o['discount']) * 1.05, 2))
    saved = next(x for x in client.get('/api/orders', headers=staff).json() if x['id'] == o['id'])
    assert saved['discount'] == o['discount'] and saved['offer_code'] == 'PCT10'


def test_cap_flat_and_discount_never_exceeds_the_bill(admin, staff):
    make(admin, 'CAP5', value=50, maxDiscount=5)
    assert order(staff, [('m1', 2)], 'CAP5').json()['discount'] == 5
    make(admin, 'FLAT9999', type='Flat', value=9999)
    r = order(staff, [('m1', 1)], 'FLAT9999').json()
    assert r['discount'] == price('m1') and r['total'] == 0     # cannot go below zero


def test_offer_that_applies_only_to_a_category_or_items(admin, staff):
    con = main.db(); cat = con.execute("SELECT category FROM menu_items WHERE id='m1'").fetchone()[0]
    other = con.execute("SELECT id,price FROM menu_items WHERE category!=? AND available=1 AND branches LIKE '%b5%' LIMIT 1", (cat,)).fetchone(); con.close()
    make(admin, 'CATONLY', value=50, appliesTo='Category', targets=[cat])
    r = order(staff, [('m1', 1), (other['id'], 1)], 'CATONLY').json()
    assert r['discount'] == pytest.approx(price('m1') * 0.5)     # only the qualifying line is discounted
    assert order(staff, [(other['id'], 1)], 'CATONLY').status_code == 422
    make(admin, 'ITEMONLY', type='Flat', value=20, appliesTo='Items', targets=['m1'])
    assert order(staff, [('m1', 3)], 'ITEMONLY').json()['discount'] == 20


# ------------------------------------------------------------------ eligibility rules
@pytest.mark.parametrize('kw,reason', [
    ({'minOrder': 100000}, 'minimum'),
    ({'orderTypes': ['Delivery']}, 'delivery'),
    ({'days': [(outlet_time.now_local().weekday() + 1) % 7]}, 'Only valid on'),
    ({'startDate': day(5), 'endDate': day(9)}, 'starts on'),
    ({'startDate': day(-9), 'endDate': day(-2)}, 'expired'),
    ({'branches': ['b1']}, 'not valid at this outlet'),
])
def test_ineligible_orders_are_rejected_with_a_reason(admin, staff, kw, reason):
    code = 'RULE' + str(abs(hash(str(kw))) % 10**6)
    make(admin, code, **kw)
    r = order(staff, [('m1', 1)], code)
    assert r.status_code == 422 and reason.lower() in r.json()['detail'].lower(), r.text


def test_time_window_uses_outlet_local_time(admin, staff):
    now = outlet_time.now_local()
    inside = (f'{(now - timedelta(minutes=30)).hour:02d}:{(now - timedelta(minutes=30)).minute:02d}', f'{(now + timedelta(minutes=30)).hour:02d}:{(now + timedelta(minutes=30)).minute:02d}')
    if inside[0] < inside[1]:                                      # skip the one run per day that straddles midnight
        make(admin, 'HAPPYNOW', timeFrom=inside[0], timeTo=inside[1])
        assert order(staff, [('m1', 1)], 'HAPPYNOW').status_code == 200
    away = ((now + timedelta(hours=3)).strftime('%H:%M'), (now + timedelta(hours=4)).strftime('%H:%M'))
    if away[0] < away[1]:
        make(admin, 'HAPPYLATER', timeFrom=away[0], timeTo=away[1])
        assert 'between' in order(staff, [('m1', 1)], 'HAPPYLATER').json()['detail']


def test_unknown_paused_code_and_no_code(admin, staff):
    assert order(staff, [('m1', 1)], 'NOSUCHCODE').status_code == 422
    o = make(admin, 'PAUSEME')
    assert client.patch(f"/api/offers/{o['id']}/status", json={'status': 'Paused'}, headers=admin).status_code == 200
    assert 'paused' in order(staff, [('m1', 1)], 'PAUSEME').json()['detail'].lower()
    plain = order(staff, [('m1', 1)]).json()
    assert plain['discount'] == 0 and plain['offer_code'] is None and plain['total'] == pytest.approx(round(plain['subtotal'] * 1.05, 2))


# ------------------------------------------------------------------ limits
def test_usage_limit_and_cancelled_orders_release_the_slot(admin, staff):
    make(admin, 'ONLY2', usageLimit=2)
    first = order(staff, [('m1', 1)], 'ONLY2', phone='9000000011'); second = order(staff, [('m1', 1)], 'ONLY2', phone='9000000012')
    assert first.status_code == second.status_code == 200
    third = order(staff, [('m1', 1)], 'ONLY2', phone='9000000013')
    assert third.status_code == 422 and 'fully redeemed' in third.json()['detail']
    assert client.patch(f"/api/orders/{first.json()['id']}/status", json={'status': 'Cancelled'}, headers=admin).status_code == 200
    assert order(staff, [('m1', 1)], 'ONLY2', phone='9000000014').status_code == 200   # the cancelled use is given back


def test_per_customer_limit_needs_and_tracks_the_phone_number(admin, staff):
    make(admin, 'ONCEEACH', perCustomerLimit=1)
    assert order(staff, [('m1', 1)], 'ONCEEACH', phone='9111111111').status_code == 200
    again = order(staff, [('m1', 1)], 'ONCEEACH', phone='9111111111')
    assert again.status_code == 422 and 'already used' in again.json()['detail']
    assert order(staff, [('m1', 1)], 'ONCEEACH', phone='9222222222').status_code == 200


# ------------------------------------------------------------------ applicable list
def test_applicable_lists_best_offer_first_and_explains_near_misses(admin, staff):
    make(admin, 'SMALLOFF', value=5); make(admin, 'BIGOFF', value=30); make(admin, 'NEEDMORE', value=40, minOrder=100000)
    r = client.post('/api/offers/applicable', json={'branchId': 'b5', 'type': 'Dine-in', 'phone': '9333333333', 'lines': [{'itemId': 'm1', 'qty': 1}]}, headers=staff).json()
    codes = [o['code'] for o in r['applicable']]
    assert codes.index('BIGOFF') < codes.index('SMALLOFF') and r['best'] == r['applicable'][0]['code']
    assert all(r['applicable'][i]['discount'] >= r['applicable'][i + 1]['discount'] for i in range(len(codes) - 1))
    assert any(u['code'] == 'NEEDMORE' and 'minimum' in u['reason'] for u in r['unavailable'])
    assert 'FESTIVE25' not in codes and 'NEWYEAR30' not in codes and 'STUDENT10' not in codes   # expired / scheduled / paused never offered
    assert client.post('/api/offers/applicable', json={'branchId': 'b1', 'lines': [{'itemId': 'm1', 'qty': 1}]}, headers=staff).status_code == 403


# ------------------------------------------------------------------ who may manage offers
def test_permissions_for_creating_and_editing(admin, owner, manager, staff):
    assert client.post('/api/offers', json=body('MGRTRY'), headers=manager).status_code == 403
    assert client.post('/api/offers', json=body('STFTRY'), headers=staff).status_code == 403
    assert client.get('/api/offers', headers=staff).status_code == 403
    assert client.post('/api/offers', json=body('OWNALL', branches=['all']), headers=owner).status_code == 403           # franchise-wide is admin-only
    assert client.post('/api/offers', json=body('OWNB5', branches=['b5']), headers=owner).status_code == 403             # b5 is not an owner outlet
    mine = client.post('/api/offers', json=body('OWNB1', branches=['b1', 'b2']), headers=owner)
    assert mine.status_code == 200 and mine.json()['editable'] is True
    wide = next(o for o in client.get('/api/offers', headers=owner).json() if o['code'] == 'WELCOME10')
    assert wide['editable'] is False                                                                                       # owners may see, not change, franchise-wide offers
    assert client.put(f"/api/offers/{wide['id']}", json=body('WELCOME10', branches=['b1']), headers=owner).status_code == 403
    assert client.delete(f"/api/offers/{wide['id']}", headers=owner).status_code == 403
    seen = {o['code'] for o in client.get('/api/offers', headers=manager).json()}
    assert 'OWNB1' not in seen and 'WELCOME10' in seen                                                                     # a manager sees only offers valid at their outlet
    assert all(not o['editable'] for o in client.get('/api/offers', headers=manager).json())


def test_validation(admin):
    for bad, status in [({'code': 'has space'}, 422), ({'code': 'ab'}, 422), ({'value': 150}, 422), ({'type': 'Flat', 'value': 10, 'maxDiscount': 5}, 422),
                        ({'startDate': day(5), 'endDate': day(1)}, 422), ({'timeFrom': '10:00'}, 422), ({'timeFrom': '15:00', 'timeTo': '12:00'}, 422),
                        ({'days': [7]}, 422), ({'appliesTo': 'Category', 'targets': []}, 422), ({'appliesTo': 'Category', 'targets': ['Nonexistent']}, 422),
                        ({'branches': ['zz']}, 422), ({'startDate': 'tomorrow'}, 422)]:
        r = client.post('/api/offers', json={**body('BADONE'), **bad}, headers=admin)
        assert r.status_code == status, (bad, r.text)
    make(admin, 'DUPCODE')
    assert client.post('/api/offers', json=body('dupcode'), headers=admin).status_code == 409


def test_delete_only_when_unused_and_code_locks_after_use(admin, staff):
    fresh = make(admin, 'DELME')
    assert client.delete(f"/api/offers/{fresh['id']}", headers=admin).status_code == 200
    used = make(admin, 'USEDONE')
    assert order(staff, [('m1', 1)], 'USEDONE').status_code == 200
    assert client.delete(f"/api/offers/{used['id']}", headers=admin).status_code == 409
    assert client.put(f"/api/offers/{used['id']}", json=body('RENAMED'), headers=admin).status_code == 409
    assert client.put(f"/api/offers/{used['id']}", json=body('USEDONE', value=15), headers=admin).status_code == 200


# ------------------------------------------------------------------ reporting and analytics
def test_offer_stats_reconcile_with_orders(admin, staff):
    make(admin, 'STATSCHK', value=20)
    totals = [order(staff, [('m1', n)], 'STATSCHK', phone=f'90000000{n}1').json() for n in (1, 2, 3)]
    row = next(o for o in client.get('/api/offers', headers=admin).json() if o['code'] == 'STATSCHK')
    assert row['stats']['redemptions'] == 3 and row['state'] == 'Live'
    assert row['stats']['discountGiven'] == pytest.approx(sum(t['discount'] for t in totals), abs=0.01)
    assert row['stats']['netSales'] == pytest.approx(sum(t['subtotal'] - t['discount'] for t in totals), abs=0.01)
    uses = client.get(f"/api/offers/{row['id']}/redemptions", headers=admin).json()
    assert len(uses) == 3 and all(u['customer'].startswith('••••') for u in uses)       # phone numbers are masked
    client.patch(f"/api/orders/{totals[0]['id']}/status", json={'status': 'Cancelled'}, headers=admin)
    again = next(o for o in client.get('/api/offers', headers=admin).json() if o['code'] == 'STATSCHK')
    assert again['stats']['redemptions'] == 2                                            # cancelled orders drop out of the numbers


def test_states_are_derived_correctly(admin):
    states = {o['code']: o['state'] for o in client.get('/api/offers', headers=admin).json()}
    assert states['WELCOME10'] == 'Live' and states['FESTIVE25'] == 'Expired' and states['NEWYEAR30'] == 'Scheduled' and states['STUDENT10'] == 'Paused'


def test_performance_counts_discounts_and_net_sales_after_discount(admin):
    perf = client.get('/api/analytics/performance?range=monthly', headers=admin).json()['kpis']
    con = main.db()
    first = outlet_time.now_local().date().replace(day=1).isoformat()
    row = con.execute("SELECT COALESCE(SUM(discount),0),COALESCE(SUM(subtotal-discount),0) FROM orders WHERE status!='Cancelled' AND substr(date,1,10)>=?", (first,)).fetchone()
    con.close()
    assert perf['discounts'] > 0 and perf['grossSales'] > perf['netSales']
    assert perf['netSales'] <= perf['grossSales'] - perf['discounts'] + 1                # net is after discount and before GST


def test_database_has_no_orphan_discounts():
    con = main.db()
    bad = con.execute("SELECT COUNT(*) FROM orders WHERE (offer_id IS NULL AND discount!=0) OR (offer_id IS NOT NULL AND discount<=0 AND status!='Cancelled' AND total>0)").fetchone()[0]
    mismatch = con.execute("SELECT COUNT(*) FROM orders WHERE ABS(total-ROUND((subtotal-discount)+ROUND((subtotal-discount)*0.05,2),2))>0.011").fetchone()[0]
    dup = con.execute('SELECT COUNT(*) FROM (SELECT order_id FROM offer_redemptions GROUP BY order_id HAVING COUNT(*)>1)').fetchone()[0]
    con.close()
    assert bad == 0 and mismatch == 0 and dup == 0
