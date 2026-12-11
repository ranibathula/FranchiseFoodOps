"""Demo tables, opening hours and a month of bookings.  Runs once (flag ``reservations_demo_seed``); FRANCHISE_SEED_DEMO=0 skips it.

Bookings are placed with the same table-finding code the live system uses, so the demo data obeys the no-double-booking rule.
"""
import random
from datetime import datetime, timedelta, timezone

import outlet_time
import reservations as rv

FLAG = 'reservations_demo_seed'
LIVE = ['b1', 'b2', 'b3', 'b4', 'b5', 'b6']
VOLUME = {'b1': 10, 'b2': 9, 'b3': 4, 'b4': 6, 'b5': 5, 'b6': 6}
LAYOUT = {'b1': 16, 'b2': 14, 'b3': 8, 'b4': 10, 'b5': 9, 'b6': 11}     # number of tables
CAPS = [2, 2, 2, 2, 4, 4, 4, 4, 4, 4, 6, 6, 6, 8, 8, 10]                 # capacity pattern, cut to the table count
NAMES = ['Aarav Patil', 'Sneha Hegde', 'Kiran Naik', 'Divya Bhat', 'Rahul Joshi', 'Pooja Shenoy', 'Anjali Desai', 'Karthik Murthy', 'Meera Iyer', 'Rohit Kulkarni',
         'Farah Khan', 'Naveen Rao', 'Lata Bhandari', 'Imran Shaikh', 'Chitra Menon', 'Vivek Tandon']
NOTES = ['', '', '', '', 'Birthday celebration', 'Window seat please', 'High chair needed', 'Vegetarian group', 'Anniversary dinner', 'Prefers a quiet corner']


def seed_reservations(con):
    if con.execute('SELECT 1 FROM app_meta WHERE key=?', (FLAG,)).fetchone():
        return False
    live = [r['id'] for r in con.execute('SELECT id FROM branches') if r['id'] in LIVE]
    if not live:
        return False
    rng = random.Random(23)
    now = outlet_time.now_local()
    today = now.date()
    clock = now.hour * 60 + now.minute
    stamp = datetime.now(timezone.utc).isoformat()

    for b in live:
        for i in range(LAYOUT[b]):
            cap = CAPS[i % len(CAPS)]
            area = 'Private' if cap >= 8 else 'Window' if (cap == 2 and i % 2 == 0) else 'Outdoor' if (cap == 4 and i % 5 == 0) else 'Indoor'
            con.execute('INSERT OR IGNORE INTO dining_tables VALUES(?,?,?,?,?,?)', (f'tbl-{b}-{i + 1}', b, f'T{i + 1}', cap, area, 'Active'))
        o, c = ('10:00', '22:00') if b == 'b3' else ('11:00', '23:00')
        con.execute('INSERT OR IGNORE INTO reservation_settings VALUES(?,?,?,?,?,?,?,?,?)', (b, o, c, 30, 90, 12, 30, 'u1', stamp))

    weekend = {4: 1.3, 5: 1.6, 6: 1.5}
    seq = 0
    for offset in range(-30, 4):
        day = today + timedelta(days=offset)
        for b in live:
            s = rv.get_settings(con, b)
            lunch, dinner = rv.mins('12:30'), rv.mins('19:00')
            for _ in range(max(1, round(VOLUME[b] * weekend.get(day.weekday(), 1.0) * rng.uniform(0.7, 1.2) * (0.8 if offset > 0 else 1.0)))):
                party = rng.choices([1, 2, 3, 4, 5, 6, 8, 10], [1, 30, 12, 24, 9, 12, 5, 2])[0]
                dur = 60 if party <= 2 else 90 if party <= 5 else 120
                base = rng.choice([lunch, lunch, dinner, dinner, dinner, dinner + 60, dinner + 120])
                start = base + rng.choice([-30, 0, 0, 30, 60])
                start = max(rv.mins(s['open_time']), min(start, rv.mins(s['close_time']) - dur))
                start -= start % 30
                st, en = rv.hhmm(start), rv.hhmm(start + dur)
                # historic bookings may share a table slot only if the earlier one was cancelled / no-show, so block on every kept status
                fits = rv.free_tables(con, b, day.isoformat(), st, en, party, blocking=('Confirmed', 'Seated', 'Completed'))
                if not fits:
                    continue
                if offset < 0:
                    status = rng.choices(['Completed', 'No-show', 'Cancelled'], [78, 9, 13])[0]
                elif offset == 0:
                    status = 'Completed' if start + dur <= clock else ('Seated' if start <= clock else 'Confirmed')
                    if status == 'Completed' and rng.random() < 0.08:
                        status = 'No-show'
                else:
                    status = 'Cancelled' if rng.random() < 0.07 else 'Confirmed'
                if status in ('Cancelled', 'No-show'):
                    fits = fits  # table still chosen above; it simply does not block later bookings
                seq += 1
                created = (datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc) - timedelta(days=rng.randint(0, 3), hours=rng.randint(1, 20))).isoformat()
                rid = f'RSV-{day:%y%m}-S{seq:04d}'
                seated = completed = None
                if status in ('Completed', 'Seated'):
                    seated = created
                if status == 'Completed':
                    completed = created
                con.execute('INSERT INTO reservations(id,branchId,table_id,customer,phone,party_size,res_date,start_time,end_time,status,source,notes,cancel_reason,created_by,created_at,updated_at,seated_at,completed_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (rid, b, fits[0]['id'], rng.choice(NAMES), f'9{rng.randrange(100000000, 999999999)}', party, day.isoformat(), st, en, status,
                             rng.choices(['Phone', 'Walk-in', 'Online'], [55, 20, 25])[0], rng.choice(NOTES), 'Customer cancelled' if status == 'Cancelled' else '', 'u1', created, created, seated, completed))
    con.execute('INSERT OR REPLACE INTO app_meta VALUES(?,?)', (FLAG, stamp))
    con.commit()
    return True
