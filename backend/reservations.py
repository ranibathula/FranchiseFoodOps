"""Table reservation management.

Rules the engine enforces (all in the backend, inside one database transaction per booking):

* A table can never hold two active bookings that overlap in time. Overlap is checked at write time under
  ``BEGIN IMMEDIATE``, so two staff booking the last table at the same moment cannot both succeed.
* If no table is chosen, the **smallest table that fits** the party is assigned, keeping big tables free.
* Bookings must fall inside the outlet's opening hours, inside the booking window, and not in the past.
  "Now" is the outlet's local time (see outlet_time.py), not the server's UTC clock.
* A booking moves one way only: Confirmed -> Seated -> Completed, or Confirmed -> Cancelled / No-show.
  Completing early frees the table for the rest of the evening.
"""
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field

import outlet_time

MANAGERS = ['Super Admin', 'Franchise Owner', 'Branch Manager']
BLOCKING = ('Confirmed', 'Seated')          # statuses that hold a table
NO_SHOW_GRACE = 15                          # minutes after the booked time before a no-show can be recorded
SEAT_EARLY = 30                             # a party may be seated up to this many minutes early
PAST_GRACE = 15                             # walk-ins may be entered up to this many minutes after their time
DEFAULTS = {'open_time': '11:00', 'close_time': '23:00', 'slot_minutes': 30, 'default_duration': 90, 'max_party': 12, 'advance_days': 30}
TIME_RE = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')

SCHEMA = '''
CREATE TABLE IF NOT EXISTS dining_tables(
  id TEXT PRIMARY KEY,branchId TEXT NOT NULL,name TEXT NOT NULL,capacity INTEGER NOT NULL,area TEXT NOT NULL DEFAULT 'Indoor',
  status TEXT NOT NULL DEFAULT 'Active',UNIQUE(branchId,name),FOREIGN KEY(branchId) REFERENCES branches(id));
CREATE TABLE IF NOT EXISTS reservation_settings(
  branchId TEXT PRIMARY KEY,open_time TEXT NOT NULL,close_time TEXT NOT NULL,slot_minutes INTEGER NOT NULL,default_duration INTEGER NOT NULL,
  max_party INTEGER NOT NULL,advance_days INTEGER NOT NULL,updated_by TEXT,updated_at TEXT,FOREIGN KEY(branchId) REFERENCES branches(id));
CREATE TABLE IF NOT EXISTS reservations(
  id TEXT PRIMARY KEY,branchId TEXT NOT NULL,table_id TEXT NOT NULL,customer TEXT NOT NULL,phone TEXT NOT NULL,party_size INTEGER NOT NULL,
  res_date TEXT NOT NULL,start_time TEXT NOT NULL,end_time TEXT NOT NULL,status TEXT NOT NULL,source TEXT NOT NULL DEFAULT 'Phone',
  notes TEXT NOT NULL DEFAULT '',cancel_reason TEXT NOT NULL DEFAULT '',created_by TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,
  seated_at TEXT,completed_at TEXT,FOREIGN KEY(branchId) REFERENCES branches(id),FOREIGN KEY(table_id) REFERENCES dining_tables(id));
CREATE INDEX IF NOT EXISTS idx_res_branch_date ON reservations(branchId,res_date);
CREATE INDEX IF NOT EXISTS idx_res_table_date ON reservations(table_id,res_date);
'''


class ReservationIn(BaseModel):
    branchId: str
    customer: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=7, max_length=20)
    partySize: int = Field(ge=1, le=50)
    date: str
    time: str
    durationMin: int | None = Field(default=None, ge=15, le=360)
    tableId: str | None = None
    notes: str = Field(default='', max_length=240)
    source: Literal['Phone', 'Walk-in', 'Online', 'Other'] = 'Phone'


class StatusIn(BaseModel):
    status: Literal['Seated', 'Completed', 'Cancelled', 'No-show']
    reason: str = Field(default='', max_length=240)


class TableIn(BaseModel):
    branchId: str
    name: str = Field(min_length=1, max_length=20)
    capacity: int = Field(ge=1, le=50)
    area: Literal['Indoor', 'Outdoor', 'Window', 'Private', 'Bar'] = 'Indoor'
    status: Literal['Active', 'Inactive'] = 'Active'


class SettingsIn(BaseModel):
    openTime: str
    closeTime: str
    slotMinutes: Literal[15, 30, 60] = 30
    defaultDuration: int = Field(ge=30, le=240)
    maxParty: int = Field(ge=1, le=50)
    advanceDays: int = Field(ge=1, le=180)


def mins(hhmm):
    h, m = hhmm.split(':')
    return int(h) * 60 + int(m)


def hhmm(total):
    return f'{total // 60:02d}:{total % 60:02d}'


def natkey(name):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r'(\d+)', name)]


def digits(phone):
    return re.sub(r'\D', '', phone or '')


def get_settings(con, branch_id):
    row = con.execute('SELECT * FROM reservation_settings WHERE branchId=?', (branch_id,)).fetchone()
    return dict(row) if row else {'branchId': branch_id, **DEFAULTS}


def free_tables(con, branch_id, date, start, end, party, exclude_id=None, blocking=BLOCKING):
    """Active tables that fit ``party`` and have no overlapping booking, best fit (smallest) first."""
    marks = ','.join('?' for _ in blocking)
    busy = {r[0] for r in con.execute(
        f'SELECT DISTINCT table_id FROM reservations WHERE branchId=? AND res_date=? AND status IN ({marks}) AND start_time<? AND end_time>? AND id!=?',
        [branch_id, date, *blocking, end, start, exclude_id or ''])}
    tables = [t for t in con.execute("SELECT * FROM dining_tables WHERE branchId=? AND status='Active' AND capacity>=?", (branch_id, party)) if t['id'] not in busy]
    return sorted(tables, key=lambda t: (t['capacity'], natkey(t['name'])))


def check_window(settings, date, start, duration, now):
    """Raise 422 if the booking is outside opening hours, outside the booking window, or in the past."""
    try:
        day = datetime.strptime(date, '%Y-%m-%d').date()
    except ValueError:
        raise HTTPException(422, 'Date must use YYYY-MM-DD format')
    if not TIME_RE.match(start):
        raise HTTPException(422, 'Time must use HH:MM (24-hour) format')
    s, e = mins(start), mins(start) + duration
    if s < mins(settings['open_time']) or e > mins(settings['close_time']):
        raise HTTPException(422, f"Bookings must fall within opening hours ({settings['open_time']}-{settings['close_time']}) and end by closing time")
    when = datetime.combine(day, datetime.min.time()).replace(tzinfo=now.tzinfo) + timedelta(minutes=s)
    if when < now - timedelta(minutes=PAST_GRACE):
        raise HTTPException(422, 'That time has already passed')
    if day > now.date() + timedelta(days=settings['advance_days']):
        raise HTTPException(422, f"Bookings can be made up to {settings['advance_days']} days ahead")
    return hhmm(e)


def slots_for(con, branch_id, date, party, duration, now, settings=None):
    settings = settings or get_settings(con, branch_id)
    out = []
    step = settings['slot_minutes']
    t = mins(settings['open_time'])
    last = mins(settings['close_time']) - duration
    day = datetime.strptime(date, '%Y-%m-%d').date()
    while t <= last:
        start = hhmm(t)
        when = datetime.combine(day, datetime.min.time()).replace(tzinfo=now.tzinfo) + timedelta(minutes=t)
        if when >= now - timedelta(minutes=PAST_GRACE):
            fits = free_tables(con, branch_id, date, start, hhmm(t + duration), party)
            if fits:
                out.append({'time': start, 'tables': len(fits), 'best': fits[0]['name'], 'bestCapacity': fits[0]['capacity']})
        t += step
    return out


def register(app, d):
    def init():
        con = d.db()
        con.executescript(SCHEMA)
        con.commit()
        import os
        if os.getenv('FRANCHISE_SEED_DEMO', '1').lower() not in {'0', 'false', 'no'}:
            from seed_reservations import seed_reservations
            seed_reservations(con)
        con.close()
    init()

    def branch_ids(user, branch_id):
        allowed = d.allowed_branch_ids(user)
        if branch_id and branch_id != 'all':
            d.scope(user, branch_id)
            return [branch_id]
        return sorted(allowed)

    def public(r):
        keys = r.keys()
        return {'id': r['id'], 'branchId': r['branchId'], 'tableId': r['table_id'], 'tableName': r['tableName'] if 'tableName' in keys else None,
                'tableCapacity': r['tableCapacity'] if 'tableCapacity' in keys else None, 'customer': r['customer'], 'phone': r['phone'], 'partySize': r['party_size'],
                'date': r['res_date'], 'time': r['start_time'], 'endTime': r['end_time'], 'status': r['status'], 'source': r['source'], 'notes': r['notes'],
                'cancelReason': r['cancel_reason'], 'seatedAt': r['seated_at'], 'completedAt': r['completed_at'], 'createdAt': r['created_at']}

    LIST_SQL = '''SELECT r.*,t.name AS tableName,t.capacity AS tableCapacity FROM reservations r JOIN dining_tables t ON t.id=r.table_id'''

    # ---- tables ---------------------------------------------------------
    @app.get('/api/dining-tables')
    def list_tables(branchId: str | None = Query(default=None), user=Depends(d.current_user)):
        ids = branch_ids(user, branchId)
        if not ids:
            return []
        con = d.db()
        rows = [dict(r) for r in con.execute(f"SELECT * FROM dining_tables WHERE branchId IN ({','.join('?' for _ in ids)})", ids)]
        con.close()
        rows.sort(key=lambda t: (t['branchId'], natkey(t['name'])))
        return [{'id': t['id'], 'branchId': t['branchId'], 'name': t['name'], 'capacity': t['capacity'], 'area': t['area'], 'status': t['status']} for t in rows]

    def upcoming(con, table_id, today, from_time=None):
        return con.execute("SELECT * FROM reservations WHERE table_id=? AND status='Confirmed' AND (res_date>? OR (res_date=? AND end_time>?))",
                           (table_id, today, today, from_time or '00:00')).fetchall()

    @app.post('/api/dining-tables')
    def create_table(body: TableIn, user=Depends(d.current_user)):
        d.require(user, MANAGERS); d.scope(user, body.branchId)
        con = d.db()
        if not con.execute('SELECT 1 FROM branches WHERE id=?', (body.branchId,)).fetchone():
            con.close(); raise HTTPException(404, 'Branch not found')
        name = body.name.strip().upper()
        if con.execute('SELECT 1 FROM dining_tables WHERE branchId=? AND name=?', (body.branchId, name)).fetchone():
            con.close(); raise HTTPException(409, f'A table named {name} already exists at this outlet')
        tid = 'tbl-' + uuid4().hex[:10]
        con.execute('INSERT INTO dining_tables VALUES(?,?,?,?,?,?)', (tid, body.branchId, name, body.capacity, body.area, body.status)); con.commit(); con.close()
        return {'id': tid, 'branchId': body.branchId, 'name': name, 'capacity': body.capacity, 'area': body.area, 'status': body.status}

    @app.put('/api/dining-tables/{table_id}')
    def update_table(table_id: str, body: TableIn, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); row = con.execute('SELECT * FROM dining_tables WHERE id=?', (table_id,)).fetchone()
        if not row:
            con.close(); raise HTTPException(404, 'Table not found')
        d.scope(user, row['branchId'])
        if body.branchId != row['branchId']:
            con.close(); raise HTTPException(422, 'A table cannot move to another outlet')
        name = body.name.strip().upper()
        if name != row['name'] and con.execute('SELECT 1 FROM dining_tables WHERE branchId=? AND name=?', (row['branchId'], name)).fetchone():
            con.close(); raise HTTPException(409, f'A table named {name} already exists at this outlet')
        today = outlet_time.now_local().date().isoformat()
        future = upcoming(con, table_id, today, outlet_time.now_local().strftime('%H:%M'))
        if body.status == 'Inactive' and future:
            con.close(); raise HTTPException(409, f'This table has {len(future)} upcoming reservation(s). Move or cancel them before taking it out of service.')
        too_big = [r for r in future if r['party_size'] > body.capacity]
        if too_big:
            con.close(); raise HTTPException(409, f'A reservation for {too_big[0]["party_size"]} is booked here, so the capacity cannot drop to {body.capacity}')
        con.execute('UPDATE dining_tables SET name=?,capacity=?,area=?,status=? WHERE id=?', (name, body.capacity, body.area, body.status, table_id)); con.commit(); con.close()
        return {'id': table_id, 'branchId': row['branchId'], 'name': name, 'capacity': body.capacity, 'area': body.area, 'status': body.status}

    @app.delete('/api/dining-tables/{table_id}')
    def delete_table(table_id: str, user=Depends(d.current_user)):
        d.require(user, MANAGERS)
        con = d.db(); row = con.execute('SELECT * FROM dining_tables WHERE id=?', (table_id,)).fetchone()
        if not row:
            con.close(); raise HTTPException(404, 'Table not found')
        d.scope(user, row['branchId'])
        if con.execute('SELECT 1 FROM reservations WHERE table_id=? LIMIT 1', (table_id,)).fetchone():
            con.close(); raise HTTPException(409, 'This table has booking history, so it is kept for the records. Mark it Inactive instead.')
        con.execute('DELETE FROM dining_tables WHERE id=?', (table_id,)); con.commit(); con.close()
        return {'ok': True}

    # ---- settings -------------------------------------------------------
    def settings_public(s):
        return {'branchId': s['branchId'], 'openTime': s['open_time'], 'closeTime': s['close_time'], 'slotMinutes': s['slot_minutes'],
                'defaultDuration': s['default_duration'], 'maxParty': s['max_party'], 'advanceDays': s['advance_days'],
                'today': outlet_time.now_local().date().isoformat(), 'nowMinutes': outlet_time.now_local().hour * 60 + outlet_time.now_local().minute}

    @app.get('/api/reservation-settings/{branch_id}')
    def read_settings(branch_id: str, user=Depends(d.current_user)):
        d.scope(user, branch_id)
        con = d.db(); s = get_settings(con, branch_id); con.close()
        return settings_public(s)

    @app.put('/api/reservation-settings/{branch_id}')
    def write_settings(branch_id: str, body: SettingsIn, user=Depends(d.current_user)):
        d.require(user, MANAGERS); d.scope(user, branch_id)
        if not TIME_RE.match(body.openTime) or not TIME_RE.match(body.closeTime) or mins(body.openTime) >= mins(body.closeTime):
            raise HTTPException(422, 'Opening and closing times must be HH:MM, with closing after opening')
        if mins(body.closeTime) - mins(body.openTime) < body.defaultDuration:
            raise HTTPException(422, 'The default booking length is longer than the opening hours')
        con = d.db()
        if not con.execute('SELECT 1 FROM branches WHERE id=?', (branch_id,)).fetchone():
            con.close(); raise HTTPException(404, 'Branch not found')
        con.execute('''INSERT INTO reservation_settings VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(branchId) DO UPDATE SET open_time=excluded.open_time,close_time=excluded.close_time,
            slot_minutes=excluded.slot_minutes,default_duration=excluded.default_duration,max_party=excluded.max_party,advance_days=excluded.advance_days,
            updated_by=excluded.updated_by,updated_at=excluded.updated_at''',
                    (branch_id, body.openTime, body.closeTime, body.slotMinutes, body.defaultDuration, body.maxParty, body.advanceDays, user['id'], datetime.now(timezone.utc).isoformat()))
        con.commit(); s = get_settings(con, branch_id); con.close()
        return settings_public(s)

    # ---- reservations ---------------------------------------------------
    @app.get('/api/reservations/availability')
    def availability(branchId: str, date: str, partySize: int = Query(ge=1, le=50), durationMin: int | None = Query(default=None, ge=15, le=360), user=Depends(d.current_user)):
        d.scope(user, branchId)
        try:
            datetime.strptime(date, '%Y-%m-%d')
        except ValueError:
            raise HTTPException(422, 'Date must use YYYY-MM-DD format')
        con = d.db(); s = get_settings(con, branchId); dur = durationMin or s['default_duration']
        now = outlet_time.now_local()
        out = {'branchId': branchId, 'date': date, 'partySize': partySize, 'durationMin': dur, 'openTime': s['open_time'], 'closeTime': s['close_time'], 'slots': []}
        if partySize <= s['max_party'] and now.date() <= datetime.strptime(date, '%Y-%m-%d').date() <= now.date() + timedelta(days=s['advance_days']):
            out['slots'] = slots_for(con, branchId, date, partySize, dur, now, s)
        con.close()
        return out

    @app.get('/api/reservations/summary')
    def summary(branchId: str | None = Query(default=None), date: str | None = Query(default=None), user=Depends(d.current_user)):
        ids = branch_ids(user, branchId)
        now = outlet_time.now_local(); date = date or now.date().isoformat()
        out = {'date': date, 'total': 0, 'byStatus': {}, 'covers': 0, 'tables': 0, 'seatedNow': 0, 'utilisation': None, 'upcoming': [], 'noShowRate': None, 'cancellationRate': None, 'peakHours': []}
        if not ids:
            return out
        marks = ','.join('?' for _ in ids)
        con = d.db()
        rows = con.execute(f'{LIST_SQL} WHERE r.branchId IN ({marks}) AND r.res_date=? ORDER BY r.start_time', [*ids, date]).fetchall()
        by = {}
        for r in rows:
            by[r['status']] = by.get(r['status'], 0) + 1
        active = [r for r in rows if r['status'] in ('Confirmed', 'Seated', 'Completed')]
        tables = con.execute(f"SELECT COUNT(*) FROM dining_tables WHERE branchId IN ({marks}) AND status='Active'", ids).fetchone()[0]
        open_minutes = sum((mins(get_settings(con, b)['close_time']) - mins(get_settings(con, b)['open_time'])) * con.execute("SELECT COUNT(*) FROM dining_tables WHERE branchId=? AND status='Active'", (b,)).fetchone()[0] for b in ids)
        booked = sum(mins(r['end_time']) - mins(r['start_time']) for r in active)
        out.update({'total': len(rows), 'byStatus': by, 'covers': sum(r['party_size'] for r in active), 'tables': tables, 'seatedNow': by.get('Seated', 0),
                    'utilisation': round(booked / open_minutes * 100) if open_minutes else None})
        cutoff = hhmm(now.hour * 60 + now.minute) if date == now.date().isoformat() else ('00:00' if date > now.date().isoformat() else '24:00')
        out['upcoming'] = [public(r) for r in rows if r['status'] == 'Confirmed' and r['start_time'] >= cutoff][:5]
        since = (now.date() - timedelta(days=30)).isoformat()
        hist = con.execute(f'SELECT status,start_time FROM reservations WHERE branchId IN ({marks}) AND res_date>=? AND res_date<?', [*ids, since, now.date().isoformat()]).fetchall()
        done = sum(1 for h in hist if h['status'] in ('Completed', 'No-show')); noshow = sum(1 for h in hist if h['status'] == 'No-show')
        if done >= 10:
            out['noShowRate'] = round(noshow / done * 100, 1)
        if len(hist) >= 10:
            out['cancellationRate'] = round(sum(1 for h in hist if h['status'] == 'Cancelled') / len(hist) * 100, 1)
        hours = {}
        for h in hist:
            if h['status'] != 'Cancelled':
                hours[int(h['start_time'][:2])] = hours.get(int(h['start_time'][:2]), 0) + 1
        out['peakHours'] = [{'hour': k, 'bookings': v} for k, v in sorted(hours.items())]
        con.close()
        return out

    @app.get('/api/reservations')
    def list_reservations(branchId: str | None = Query(default=None), date: str | None = Query(default=None), user=Depends(d.current_user)):
        ids = branch_ids(user, branchId)
        date = date or outlet_time.now_local().date().isoformat()
        try:
            datetime.strptime(date, '%Y-%m-%d')
        except ValueError:
            raise HTTPException(422, 'Date must use YYYY-MM-DD format')
        if not ids:
            return []
        con = d.db()
        rows = con.execute(f"{LIST_SQL} WHERE r.branchId IN ({','.join('?' for _ in ids)}) AND r.res_date=? ORDER BY r.start_time,t.name", [*ids, date]).fetchall()
        out = [public(r) for r in rows]; con.close()
        return out

    def check_duplicate(con, body_phone, branch_id, date, start, end, exclude_id=None):
        clash = con.execute('''SELECT customer,start_time FROM reservations WHERE branchId=? AND res_date=? AND status IN ('Confirmed','Seated') AND start_time<? AND end_time>?
            AND id!=? AND REPLACE(REPLACE(phone,' ',''),'-','') LIKE ?''', (branch_id, date, end, start, exclude_id or '', '%' + digits(body_phone)[-10:])).fetchone()
        if clash:
            raise HTTPException(409, f"This phone number already has a booking at {clash['start_time']} that overlaps this one")

    def pick_table(con, body, settings, start, end, exclude_id=None):
        if body.partySize > settings['max_party']:
            raise HTTPException(422, f"The largest party we take is {settings['max_party']}. For bigger groups, speak to the manager.")
        if body.tableId:
            table = con.execute('SELECT * FROM dining_tables WHERE id=?', (body.tableId,)).fetchone()
            if not table or table['branchId'] != body.branchId:
                raise HTTPException(422, 'Choose a table at this outlet')
            if table['status'] != 'Active':
                raise HTTPException(422, f"Table {table['name']} is out of service")
            if table['capacity'] < body.partySize:
                raise HTTPException(422, f"Table {table['name']} seats {table['capacity']}, so it is too small for {body.partySize}")
            if table['id'] not in {t['id'] for t in free_tables(con, body.branchId, body.date, start, end, body.partySize, exclude_id)}:
                raise HTTPException(409, f"Table {table['name']} is already booked at that time")
            return table
        fits = free_tables(con, body.branchId, body.date, start, end, body.partySize, exclude_id)
        if fits:
            return fits[0]
        biggest = con.execute("SELECT MAX(capacity) FROM dining_tables WHERE branchId=? AND status='Active'", (body.branchId,)).fetchone()[0]
        if not biggest:
            raise HTTPException(422, 'This outlet has no tables set up yet')
        if biggest < body.partySize:
            raise HTTPException(422, f'No table seats {body.partySize}. The largest table seats {biggest}.')
        dur = mins(end) - mins(start)
        alt = [s['time'] for s in slots_for(con, body.branchId, body.date, body.partySize, dur, outlet_time.now_local(), settings)]
        near = sorted(alt, key=lambda t: abs(mins(t) - mins(start)))[:4]
        hint = f" Free times that day: {', '.join(sorted(near))}." if near else ' There is no free table for that party on that day.'
        raise HTTPException(409, f'No table is free at {start}.' + hint)

    @app.post('/api/reservations')
    def create_reservation(body: ReservationIn, user=Depends(d.current_user)):
        d.scope(user, body.branchId)
        if len(digits(body.phone)) < 7:
            raise HTTPException(422, 'Enter a valid phone number')
        con = d.db(); s = get_settings(con, body.branchId)
        dur = body.durationMin or s['default_duration']
        end = check_window(s, body.date, body.time, dur, outlet_time.now_local())
        try:
            con.execute('BEGIN IMMEDIATE')
        except sqlite3.OperationalError:
            con.close(); raise HTTPException(503, 'The booking system is busy. Please try again in a moment.')
        try:
            check_duplicate(con, body.phone, body.branchId, body.date, body.time, end)
            table = pick_table(con, body, s, body.time, end)
            rid = 'RSV-' + datetime.now().strftime('%y%m') + '-' + uuid4().hex[:5].upper(); stamp = datetime.now(timezone.utc).isoformat()
            con.execute('INSERT INTO reservations(id,branchId,table_id,customer,phone,party_size,res_date,start_time,end_time,status,source,notes,created_by,created_at,updated_at) '
                        "VALUES(?,?,?,?,?,?,?,?,?,'Confirmed',?,?,?,?,?)", (rid, body.branchId, table['id'], body.customer.strip(), digits(body.phone), body.partySize, body.date, body.time, end,
                                                                          body.source, body.notes.strip(), user['id'], stamp, stamp))
            con.commit()
        except HTTPException:
            con.rollback(); con.close(); raise
        row = con.execute(f'{LIST_SQL} WHERE r.id=?', (rid,)).fetchone(); out = public(row); con.close()
        return out

    def load(con, rid, user):
        row = con.execute(f'{LIST_SQL} WHERE r.id=?', (rid,)).fetchone()
        if not row:
            con.close(); raise HTTPException(404, 'Reservation not found')
        d.scope(user, row['branchId'])
        return row

    @app.put('/api/reservations/{rid}')
    def update_reservation(rid: str, body: ReservationIn, user=Depends(d.current_user)):
        con = d.db(); row = load(con, rid, user)
        if body.branchId != row['branchId']:
            con.close(); raise HTTPException(422, 'A reservation cannot move to another outlet. Cancel it and book again.')
        if row['status'] != 'Confirmed':
            con.close(); raise HTTPException(409, f"A {row['status'].lower()} reservation can no longer be edited")
        if len(digits(body.phone)) < 7:
            con.close(); raise HTTPException(422, 'Enter a valid phone number')
        s = get_settings(con, body.branchId); dur = body.durationMin or s['default_duration']
        end = check_window(s, body.date, body.time, dur, outlet_time.now_local()) if (body.date, body.time) != (row['res_date'], row['start_time']) else hhmm(mins(body.time) + dur)
        if mins(end) > mins(s['close_time']):
            con.close(); raise HTTPException(422, 'The booking would end after closing time')
        con.execute('BEGIN IMMEDIATE')
        try:
            check_duplicate(con, body.phone, body.branchId, body.date, body.time, end, rid)
            keep = body.tableId or (row['table_id'] if row['table_id'] in {t['id'] for t in free_tables(con, body.branchId, body.date, body.time, end, body.partySize, rid)} else None)
            body.tableId = keep
            table = pick_table(con, body, s, body.time, end, rid)
            con.execute('UPDATE reservations SET table_id=?,customer=?,phone=?,party_size=?,res_date=?,start_time=?,end_time=?,notes=?,updated_at=? WHERE id=?',
                        (table['id'], body.customer.strip(), digits(body.phone), body.partySize, body.date, body.time, end, body.notes.strip(), datetime.now(timezone.utc).isoformat(), rid))
            con.commit()
        except HTTPException:
            con.rollback(); con.close(); raise
        out = public(con.execute(f'{LIST_SQL} WHERE r.id=?', (rid,)).fetchone()); con.close()
        return out

    @app.post('/api/reservations/{rid}/status')
    def change_status(rid: str, body: StatusIn, user=Depends(d.current_user)):
        con = d.db(); row = load(con, rid, user)
        now = outlet_time.now_local(); today = now.date().isoformat(); clock = hhmm(now.hour * 60 + now.minute)
        con.execute('BEGIN IMMEDIATE')
        cur = con.execute('SELECT * FROM reservations WHERE id=?', (rid,)).fetchone()
        stamp = datetime.now(timezone.utc).isoformat()

        def refuse(code, message):
            con.rollback(); con.close(); raise HTTPException(code, message)
        want = body.status
        if cur['status'] == 'Confirmed' and want in ('Seated', 'Cancelled', 'No-show'):
            pass
        elif cur['status'] == 'Seated' and want == 'Completed':
            pass
        else:
            refuse(409, f"A {cur['status'].lower()} reservation cannot be marked {want.lower()}")
        if want == 'Seated':
            if cur['res_date'] != today:
                refuse(409, 'Only today’s reservations can be seated')
            if mins(clock) < mins(cur['start_time']) - SEAT_EARLY:
                refuse(409, f"Too early to seat this party. The booking is for {cur['start_time']}.")
            if con.execute("SELECT 1 FROM reservations WHERE table_id=? AND res_date=? AND status='Seated' AND id!=?", (cur['table_id'], today, rid)).fetchone():
                refuse(409, f"Table {row['tableName']} is still occupied. Complete the current party first.")
            con.execute("UPDATE reservations SET status='Seated',seated_at=?,updated_at=? WHERE id=?", (stamp, stamp, rid))
        elif want == 'Completed':
            end = cur['end_time']
            early = hhmm(max(mins(clock), mins(cur['start_time']) + 15))     # at least a 15-minute turnover, then the table is free again
            if cur['res_date'] == today and mins(early) < mins(end) and mins(clock) >= mins(cur['start_time']):
                end = early
            con.execute("UPDATE reservations SET status='Completed',completed_at=?,end_time=?,updated_at=? WHERE id=?", (stamp, end, stamp, rid))
        elif want == 'No-show':
            if cur['res_date'] > today or (cur['res_date'] == today and mins(clock) < mins(cur['start_time']) + NO_SHOW_GRACE):
                refuse(409, f"Wait until {hhmm(mins(cur['start_time']) + NO_SHOW_GRACE)} (a {NO_SHOW_GRACE}-minute grace period) before recording a no-show")
            con.execute("UPDATE reservations SET status='No-show',cancel_reason=?,updated_at=? WHERE id=?", (body.reason.strip(), stamp, rid))
        else:
            con.execute("UPDATE reservations SET status='Cancelled',cancel_reason=?,updated_at=? WHERE id=?", (body.reason.strip(), stamp, rid))
        con.commit()
        out = public(con.execute(f'{LIST_SQL} WHERE r.id=?', (rid,)).fetchone()); con.close()
        return out
