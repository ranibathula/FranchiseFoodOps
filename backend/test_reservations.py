"""Table reservation tests.  Run:  python -m pytest backend -q   (uses a temporary database)"""
import os
import sys
import tempfile
import threading
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
os.environ.setdefault('FRANCHISE_DB_PATH', str(Path(tempfile.mkdtemp()) / 'res.db'))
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
    return login('manager@franchiseops.ai')   # Hubballi (b5)


@pytest.fixture(scope='module')
def staff():
    return login('staff@franchiseops.ai')     # Hubballi (b5)


def day(n):
    return (outlet_time.now_local().date() + timedelta(days=n)).isoformat()


_phone = iter(range(9100000000, 9199999999))


def book(headers, time='19:00', date=None, party=2, branch='b1', **kw):
    payload = {'branchId': branch, 'customer': 'Guest Name', 'phone': str(next(_phone)), 'partySize': party, 'date': date or day(12), 'time': time}
    payload.update(kw)
    return client.post('/api/reservations', json=payload, headers=headers)


def tables(headers, branch):
    return {t['id']: t for t in client.get(f'/api/dining-tables?branchId={branch}', headers=headers).json()}


# ------------------------------------------------------------------ table choice
def test_smallest_fitting_table_is_assigned(admin):
    t = tables(admin, 'b1')
    two = book(admin, '12:00', day(13), party=2).json()
    assert t[two['tableId']]['capacity'] == 2
    three = book(admin, '12:00', day(13), party=3).json()
    assert t[three['tableId']]['capacity'] == 4          # no 3-seater, so the next size up
    nine = book(admin, '12:00', day(13), party=9).json()
    assert t[nine['tableId']]['capacity'] == 10
    assert two['status'] == 'Confirmed' and two['endTime'] == '13:30'   # the outlet's default booking length is 90 minutes
    assert two['tableName'] and two['phone'].isdigit()


def test_party_larger_than_any_table_or_the_limit_is_refused(admin):
    r = book(admin, '12:00', day(13), party=13)
    assert r.status_code == 422 and 'largest party' in r.json()['detail']
    r = book(admin, '12:00', day(13), party=9, branch='b4')   # b4's biggest table seats 4
    assert r.status_code == 422 and 'largest table seats 4' in r.json()['detail']


# ------------------------------------------------------------------ the no-double-booking guarantee
def test_a_table_cannot_be_booked_twice_and_the_error_suggests_other_times(admin):
    only_ten = tables(admin, 'b1')
    ten = next(t for t in only_ten.values() if t['capacity'] == 10)
    first = book(admin, '19:00', day(14), party=9)
    assert first.status_code == 200 and first.json()['tableId'] == ten['id']
    clash = book(admin, '19:30', day(14), party=9)                # overlaps the first booking on the only 10-seater
    assert clash.status_code == 409 and 'Free times' in clash.json()['detail']
    assert book(admin, '20:30', day(14), party=9).status_code == 200      # starts exactly when the first ends
    assert book(admin, '17:30', day(14), party=9).status_code == 200      # ends exactly when the first starts
    forced = book(admin, '19:15', day(14), party=4, tableId=ten['id'])
    assert forced.status_code == 409 and 'already booked' in forced.json()['detail']


def test_simultaneous_requests_for_the_last_table_only_one_wins(admin, monkeypatch):
    """Slow the 'is it free?' check down so every request is mid-booking at the same time; only the database lock keeps them apart."""
    import time
    import reservations
    real = reservations.free_tables

    def slow(*args, **kwargs):
        found = real(*args, **kwargs)
        time.sleep(0.15)
        return found
    monkeypatch.setattr(reservations, 'free_tables', slow)
    monkeypatch.setattr(reservations, 'slots_for', lambda *args, **kwargs: [])      # keep the losing requests quick: no 'free times' search
    day_n = day(15); results = []
    threads = [threading.Thread(target=lambda: results.append(book(admin, '19:00', day_n, party=10).status_code)) for _ in range(4)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert sorted(results) == [200, 409, 409, 409]
    con = main.db()
    assert con.execute("SELECT COUNT(*) FROM reservations WHERE res_date=? AND branchId='b1' AND party_size=10 AND status='Confirmed'", (day_n,)).fetchone()[0] == 1
    con.close()


def test_cancelled_booking_frees_the_table(admin):
    a = book(admin, '19:00', day(16), party=10).json()
    assert book(admin, '19:00', day(16), party=10).status_code == 409
    assert client.post(f"/api/reservations/{a['id']}/status", json={'status': 'Cancelled', 'reason': 'Changed plans'}, headers=admin).json()['status'] == 'Cancelled'
    assert book(admin, '19:00', day(16), party=10).status_code == 200


def test_same_phone_cannot_double_book_overlapping_times(admin):
    r = book(admin, '13:00', day(17), party=2, phone='9444400001')
    assert r.status_code == 200
    again = book(admin, '13:30', day(17), party=2, phone='9444400001')
    assert again.status_code == 409 and 'already has a booking' in again.json()['detail']
    assert book(admin, '15:00', day(17), party=2, phone='9444400001').status_code == 200


# ------------------------------------------------------------------ hours and window
@pytest.mark.parametrize('kw,fragment', [
    ({'time': '10:00'}, 'opening hours'), ({'time': '22:30'}, 'opening hours'), ({'time': '9pm'}, 'HH:MM'),
    ({'date': 'next week'}, 'YYYY-MM-DD'), ({'date': day(45)}, '30 days ahead'), ({'date': day(-2)}, 'passed'),
])
def test_bookings_outside_the_rules_are_refused(admin, kw, fragment):
    r = book(admin, **{'time': '19:00', 'date': day(12), **kw})
    assert r.status_code == 422 and fragment in r.json()['detail'], r.text


def test_field_validation(admin):
    assert book(admin, party=0).status_code == 422
    assert book(admin, phone='12ab').status_code == 422
    assert book(admin, customer='x').status_code == 422
    assert book(admin, durationMin=5).status_code == 422
    assert book(admin, tableId='nope').status_code == 422


def test_explicit_table_must_be_big_enough_and_active(admin):
    t = tables(admin, 'b1')
    small = next(x for x in t.values() if x['capacity'] == 2)
    r = book(admin, '12:00', day(18), party=4, tableId=small['id'])
    assert r.status_code == 422 and 'too small' in r.json()['detail']
    other_outlet = next(iter(tables(admin, 'b2').values()))
    assert book(admin, '12:00', day(18), party=2, tableId=other_outlet['id']).status_code == 422


# ------------------------------------------------------------------ availability
def test_availability_reflects_bookings(admin):
    date = day(19)
    ten = book(admin, '19:00', date, party=9).json()          # takes the only 10-seater from 19:00 to 20:30
    slots = {s['time'] for s in client.get(f'/api/reservations/availability?branchId=b1&date={date}&partySize=9', headers=admin).json()['slots']}
    assert {'17:30', '20:30'} <= slots and not ({'18:00', '18:30', '19:00', '19:30', '20:00'} & slots)
    small = client.get(f'/api/reservations/availability?branchId=b1&date={date}&partySize=2', headers=admin).json()['slots']
    assert small[0]['time'] == '11:00' and small[0]['tables'] > 1 and ten['id']
    assert client.get(f'/api/reservations/availability?branchId=b1&date={date}&partySize=13', headers=admin).json()['slots'] == []
    assert client.get('/api/reservations/availability?branchId=b1&date=oops&partySize=2', headers=admin).status_code == 422


# ------------------------------------------------------------------ lifecycle (needs "now"; b2 is opened round the clock for these)
@pytest.fixture()
def all_day_b2(admin):
    original = client.get('/api/reservation-settings/b2', headers=admin).json()
    client.put('/api/reservation-settings/b2', json={**original, 'openTime': '00:00', 'closeTime': '23:59'}, headers=admin)
    yield
    con = main.db()                                           # leave no bookings behind for the next test (seed ids contain "-S")
    con.execute("DELETE FROM reservations WHERE branchId='b2' AND id NOT LIKE 'RSV-%-S%'"); con.commit(); con.close()
    client.put('/api/reservation-settings/b2', json=original, headers=admin)


def clock(offset=0):
    n = outlet_time.now_local() + timedelta(minutes=offset)
    return n.strftime('%H:%M'), n.date().isoformat()


def need_room(minutes):
    n = outlet_time.now_local()
    if n.hour * 60 + n.minute + minutes > 23 * 60 + 30:
        pytest.skip('too close to midnight for a same-day booking test')


def test_seat_complete_and_early_finish_frees_the_table(admin, all_day_b2):
    need_room(120)
    t, d = clock(0)
    r = book(admin, t, d, party=2, branch='b2', durationMin=90, source='Walk-in')
    assert r.status_code == 200, r.text
    rid, table = r.json()['id'], r.json()['tableId']
    seated = client.post(f'/api/reservations/{rid}/status', json={'status': 'Seated'}, headers=admin)
    assert seated.status_code == 200 and seated.json()['seatedAt']
    assert client.post(f'/api/reservations/{rid}/status', json={'status': 'Seated'}, headers=admin).status_code == 409
    assert client.post(f'/api/reservations/{rid}/status', json={'status': 'Cancelled'}, headers=admin).status_code == 409    # seated guests cannot be cancelled
    t2, _ = clock(45)
    assert book(admin, t2, d, party=2, branch='b2', tableId=table).status_code == 409        # still held for 90 minutes
    done = client.post(f'/api/reservations/{rid}/status', json={'status': 'Completed'}, headers=admin).json()
    assert done['status'] == 'Completed' and done['endTime'] < r.json()['endTime'] and done['completedAt']   # finished early, so the booked end moved up
    assert book(admin, t2, d, party=2, branch='b2', tableId=table).status_code == 200        # table is free again
    assert client.post(f'/api/reservations/{rid}/status', json={'status': 'Cancelled'}, headers=admin).status_code == 409


def test_cannot_seat_too_early_or_on_another_day_or_onto_an_occupied_table(admin, all_day_b2):
    need_room(240)
    t, d = clock(0)
    first = book(admin, t, d, party=2, branch='b2', durationMin=30).json()
    later_t, _ = clock(30)
    second = book(admin, later_t, d, party=2, branch='b2', durationMin=30, tableId=first['tableId'])
    assert second.status_code == 200                                                          # back-to-back on one table is allowed
    client.post(f"/api/reservations/{first['id']}/status", json={'status': 'Seated'}, headers=admin)
    blocked = client.post(f"/api/reservations/{second.json()['id']}/status", json={'status': 'Seated'}, headers=admin)
    assert blocked.status_code == 409 and 'occupied' in blocked.json()['detail']
    far_t, _ = clock(180)
    far = book(admin, far_t, d, party=2, branch='b2', durationMin=30).json()
    early = client.post(f"/api/reservations/{far['id']}/status", json={'status': 'Seated'}, headers=admin)
    assert early.status_code == 409 and 'Too early' in early.json()['detail']
    tomorrow = book(admin, '12:00', day(2), party=2, branch='b2').json()
    assert client.post(f"/api/reservations/{tomorrow['id']}/status", json={'status': 'Seated'}, headers=admin).status_code == 409


def test_no_show_rules(admin, all_day_b2):
    need_room(60)
    future = book(admin, '12:00', day(3), party=2, branch='b2').json()
    assert client.post(f"/api/reservations/{future['id']}/status", json={'status': 'No-show'}, headers=admin).status_code == 409
    t, d = clock(0)
    now_booking = book(admin, t, d, party=2, branch='b2', durationMin=30).json()
    grace = client.post(f"/api/reservations/{now_booking['id']}/status", json={'status': 'No-show'}, headers=admin)
    assert grace.status_code == 409 and 'grace period' in grace.json()['detail']
    con = main.db()                                                                           # a booking from yesterday that nobody closed
    con.execute("UPDATE reservations SET res_date=? WHERE id=?", (day(-1), now_booking['id'])); con.commit(); con.close()
    r = client.post(f"/api/reservations/{now_booking['id']}/status", json={'status': 'No-show'}, headers=admin)
    assert r.status_code == 200 and r.json()['status'] == 'No-show'
    assert client.post(f"/api/reservations/{now_booking['id']}/status", json={'status': 'Completed'}, headers=admin).status_code == 409


# ------------------------------------------------------------------ editing
def test_edit_moves_time_keeps_table_and_respects_clashes(admin):
    date = day(20)
    a = book(admin, '19:00', date, party=9).json()                    # the only 10-seater
    b = book(admin, '12:00', date, party=2).json()
    body = {'branchId': 'b1', 'customer': 'Guest Name', 'phone': b['phone'], 'partySize': 2, 'date': date, 'time': '13:00', 'tableId': None, 'notes': 'Window please', 'source': 'Phone'}
    moved = client.put(f"/api/reservations/{b['id']}", json=body, headers=admin)
    assert moved.status_code == 200 and moved.json()['time'] == '13:00' and moved.json()['tableId'] == b['tableId'] and moved.json()['notes'] == 'Window please'
    bigger = client.put(f"/api/reservations/{b['id']}", json={**body, 'partySize': 9, 'time': '19:30'}, headers=admin)
    assert bigger.status_code == 409                                  # the 10-seater is taken by booking a
    same_self = client.put(f"/api/reservations/{a['id']}", json={**body, 'phone': a['phone'], 'partySize': 9, 'time': '19:15'}, headers=admin)
    assert same_self.status_code == 200                               # a booking never clashes with itself
    client.post(f"/api/reservations/{b['id']}/status", json={'status': 'Cancelled'}, headers=admin)
    assert client.put(f"/api/reservations/{b['id']}", json=body, headers=admin).status_code == 409


# ------------------------------------------------------------------ tables and settings
def test_table_management_rules(admin, manager, staff):
    new = client.post('/api/dining-tables', json={'branchId': 'b5', 'name': 'x1', 'capacity': 4, 'area': 'Outdoor', 'status': 'Active'}, headers=manager)
    assert new.status_code == 200 and new.json()['name'] == 'X1'
    assert client.post('/api/dining-tables', json={'branchId': 'b5', 'name': 'X1', 'capacity': 4}, headers=manager).status_code == 409
    assert client.post('/api/dining-tables', json={'branchId': 'b1', 'name': 'X9', 'capacity': 4}, headers=manager).status_code == 403
    assert client.post('/api/dining-tables', json={'branchId': 'b5', 'name': 'X9', 'capacity': 4}, headers=staff).status_code == 403
    assert client.post('/api/dining-tables', json={'branchId': 'b5', 'name': 'X9', 'capacity': 0}, headers=manager).status_code == 422
    tid = new.json()['id']
    held = client.post('/api/reservations', json={'branchId': 'b5', 'customer': 'Table Holder', 'phone': '9555500001', 'partySize': 4, 'date': day(21), 'time': '19:00', 'tableId': tid}, headers=staff)
    assert held.status_code == 200
    assert client.put(f'/api/dining-tables/{tid}', json={'branchId': 'b5', 'name': 'X1', 'capacity': 4, 'area': 'Outdoor', 'status': 'Inactive'}, headers=manager).status_code == 409
    assert client.put(f'/api/dining-tables/{tid}', json={'branchId': 'b5', 'name': 'X1', 'capacity': 2, 'area': 'Outdoor', 'status': 'Active'}, headers=manager).status_code == 409
    assert client.delete(f'/api/dining-tables/{tid}', headers=manager).status_code == 409
    client.post(f"/api/reservations/{held.json()['id']}/status", json={'status': 'Cancelled'}, headers=manager)
    assert client.put(f'/api/dining-tables/{tid}', json={'branchId': 'b5', 'name': 'X1', 'capacity': 4, 'area': 'Outdoor', 'status': 'Inactive'}, headers=manager).status_code == 200
    spare = client.post('/api/dining-tables', json={'branchId': 'b5', 'name': 'Z1', 'capacity': 2}, headers=manager).json()
    assert client.delete(f"/api/dining-tables/{spare['id']}", headers=manager).status_code == 200


def test_inactive_table_is_never_assigned(admin):
    odd = client.post('/api/dining-tables', json={'branchId': 'b4', 'name': 'BIG7', 'capacity': 7}, headers=admin).json()    # the only table that seats 7
    assert book(admin, '19:00', day(22), party=7, branch='b4').json()['tableId'] == odd['id']
    client.post(f"/api/reservations/{book(admin, '19:00', day(22), party=7, branch='b4').json().get('id', 'x')}/status", json={'status': 'Cancelled'}, headers=admin)
    con = main.db(); con.execute("DELETE FROM reservations WHERE table_id=?", (odd['id'],)); con.commit(); con.close()
    assert client.put(f"/api/dining-tables/{odd['id']}", json={'branchId': 'b4', 'name': 'BIG7', 'capacity': 7, 'area': 'Indoor', 'status': 'Inactive'}, headers=admin).status_code == 200
    r = book(admin, '19:00', day(22), party=7, branch='b4')
    assert r.status_code == 422 and 'largest table seats 4' in r.json()['detail']


def test_settings_change_the_rules(admin, manager, staff):
    cur = client.get('/api/reservation-settings/b5', headers=staff).json()                   # staff may read
    assert cur['openTime'] == '11:00'
    tight = {**cur, 'openTime': '12:00', 'closeTime': '15:00', 'maxParty': 3}
    assert client.put('/api/reservation-settings/b5', json=tight, headers=staff).status_code == 403
    assert client.put('/api/reservation-settings/b1', json=tight, headers=manager).status_code == 403
    assert client.put('/api/reservation-settings/b5', json={**tight, 'closeTime': '11:30'}, headers=manager).status_code == 422
    assert client.put('/api/reservation-settings/b5', json=tight, headers=manager).status_code == 200
    assert book(manager, '19:00', day(23), branch='b5').status_code == 422
    assert book(manager, '13:00', day(23), branch='b5', party=4).status_code == 422
    assert book(manager, '13:00', day(23), branch='b5', party=3).status_code == 200
    client.put('/api/reservation-settings/b5', json=cur, headers=manager)


# ------------------------------------------------------------------ access control
def test_scope_and_roles(admin, owner, manager, staff):
    assert book(staff, '19:00', day(24), branch='b5').status_code == 200                      # staff run the reservation desk at their own outlet
    assert book(staff, '19:00', day(24), branch='b1').status_code == 403
    assert book(owner, '19:00', day(24), branch='b5').status_code == 403                      # b5 is outside the owner's outlets
    assert client.get('/api/reservations?branchId=b1', headers=manager).status_code == 403
    assert client.get('/api/dining-tables?branchId=b1', headers=staff).status_code == 403
    mine = client.get(f'/api/reservations?date={day(24)}', headers=manager).json()
    assert mine and {r['branchId'] for r in mine} == {'b5'}
    other = book(admin, '12:00', day(24), branch='b1').json()
    assert client.post(f"/api/reservations/{other['id']}/status", json={'status': 'Cancelled'}, headers=manager).status_code == 403
    assert client.get('/api/reservations').status_code == 401


# ------------------------------------------------------------------ reporting
def test_summary_reconciles_with_the_list(admin):
    date = day(1)
    rows = client.get(f'/api/reservations?branchId=b1&date={date}', headers=admin).json()
    s = client.get(f'/api/reservations/summary?branchId=b1&date={date}', headers=admin).json()
    assert s['total'] == len(rows) and sum(s['byStatus'].values()) == len(rows)
    assert s['covers'] == sum(r['partySize'] for r in rows if r['status'] in ('Confirmed', 'Seated', 'Completed'))
    assert 0 <= s['utilisation'] <= 100 and s['tables'] == 16
    assert all(u['status'] == 'Confirmed' for u in s['upcoming']) and len(s['upcoming']) <= 5
    assert s['noShowRate'] is not None and 0 <= s['noShowRate'] <= 100 and s['peakHours']


def test_no_overlapping_active_bookings_anywhere():
    con = main.db()
    clash = con.execute("""SELECT COUNT(*) FROM reservations a JOIN reservations b ON a.table_id=b.table_id AND a.res_date=b.res_date AND a.id<b.id
        AND a.start_time<b.end_time AND a.end_time>b.start_time WHERE a.status IN ('Confirmed','Seated') AND b.status IN ('Confirmed','Seated')""").fetchone()[0]
    too_big = con.execute('SELECT COUNT(*) FROM reservations r JOIN dining_tables t ON t.id=r.table_id WHERE r.party_size>t.capacity').fetchone()[0]
    wrong_outlet = con.execute('SELECT COUNT(*) FROM reservations r JOIN dining_tables t ON t.id=r.table_id WHERE t.branchId!=r.branchId').fetchone()[0]
    con.close()
    assert clash == 0 and too_big == 0 and wrong_outlet == 0


def test_settings_tell_the_page_the_outlets_today_and_now(staff):
    s = client.get('/api/reservation-settings/b5', headers=staff).json()
    now = outlet_time.now_local()
    assert s['today'] == now.date().isoformat() and abs(s['nowMinutes'] - (now.hour * 60 + now.minute)) <= 1      # the server, not the browser, decides what "today" is
