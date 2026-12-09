"""Customer Agent tests.  Run:  python -m pytest backend -q   (uses a temporary database)"""
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
os.environ.setdefault('FRANCHISE_DB_PATH', str(Path(tempfile.mkdtemp()) / 'agent.db'))
os.environ.setdefault('FRANCHISE_SEED_DEMO', '1')

from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402

client = TestClient(main.app)
SPARE = 'b7'   # an outlet with no seeded feedback, so numbers are exact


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


def when(days_ago, hour=12):
    return (datetime.now(timezone.utc).replace(hour=hour, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)).isoformat()


def add_feedback(branch, rating, comment, days_ago, category='General', kind=None, status='New'):
    con = main.db()
    fid = f'fb-t-{branch}-{abs(hash((comment, days_ago, rating, category))) % 10**8}-{os.urandom(2).hex()}'
    con.execute('INSERT INTO customer_feedback(id,branchId,customer,rating,comment,created_at,status,kind,category) VALUES(?,?,?,?,?,?,?,?,?)',
                (fid, branch, 'Tester', rating, comment, when(days_ago), status, kind or ('Complaint' if rating <= 2 else 'Review'), category))
    con.commit(); con.close()
    return fid


def clear_spare():
    con = main.db()
    con.execute('DELETE FROM customer_feedback WHERE branchId=?', (SPARE,))
    con.execute('DELETE FROM ai_recommendations WHERE branchId=?', (SPARE,))
    con.commit(); con.close()


def run(headers, branch=None):
    r = client.post('/api/agents/customer/run', json={'branchId': branch}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def recs(headers, branch=None, status=None):
    q = '&'.join(x for x in [f'branchId={branch}' if branch else '', f'status={status}' if status else '', 'agent=customer'] if x)
    return client.get(f'/api/recommendations?{q}', headers=headers).json()


# ---------------------------------------------------------------- real seeded patterns
def test_seeded_delivery_cluster_is_found_with_checkable_evidence(admin):
    result = run(admin)
    assert result['findings'] > 0 and result['created'] > 0
    delivery = [r for r in recs(admin, 'b6') if r['kind'] == 'recurring_complaint' and r['category'] == 'Delivery']
    assert delivery, 'seeded late-delivery cluster at b6 should be flagged'
    ev = delivery[0]['evidence']
    con = main.db()
    since = (datetime.now(timezone.utc).date() - timedelta(days=13)).isoformat()
    raw = con.execute("SELECT COUNT(*) FROM customer_feedback WHERE branchId='b6' AND kind='Complaint' AND category='Delivery' AND substr(created_at,1,10)>=?", (since,)).fetchone()[0]
    ids_ok = all(con.execute('SELECT 1 FROM customer_feedback WHERE id=? AND branchId=?', (i, 'b6')).fetchone() for i in ev['feedbackIds'])
    con.close()
    assert ev['complaints'] == raw >= 3 and ids_ok            # every number and every cited comment exists
    assert str(raw) in delivery[0]['summary'] and delivery[0]['suggested_action']


def test_second_run_updates_instead_of_duplicating(admin):
    before = len(recs(admin))
    again = run(admin)
    assert again['created'] == 0 and again['updated'] > 0
    assert len(recs(admin)) == before


# ---------------------------------------------------------------- exact rules on a controlled outlet
def test_rating_drop_uses_exact_averages(admin):
    clear_spare()
    for _ in range(5):
        add_feedback(SPARE, 5, 'Lovely meal', 20)             # prior window: 5.0
    for stars in (2, 3, 3, 4, 3):
        add_feedback(SPARE, stars, 'Slower than before', 4)   # recent window: 3.0
    run(admin, SPARE)
    drop = next(r for r in recs(admin, SPARE) if r['kind'] == 'rating_drop')
    assert drop['evidence']['priorAverage'] == 5.0 and drop['evidence']['recentAverage'] == 3.0 and drop['evidence']['drop'] == 2.0
    assert drop['severity'] == 'high' and '5.0 to 3.0' in drop['summary']


def test_small_samples_do_not_trigger_a_drop(admin):
    clear_spare()
    for _ in range(4):
        add_feedback(SPARE, 5, 'Great', 20)
    for _ in range(4):
        add_feedback(SPARE, 1, 'Awful', 3)
    run(admin, SPARE)
    assert not [r for r in recs(admin, SPARE) if r['kind'] == 'rating_drop']   # only 4 responses per window


def test_recurring_category_needs_three_complaints_and_finds_theme(admin):
    clear_spare()
    add_feedback(SPARE, 1, 'Cold fries and stale bun', 2, 'Food quality')
    add_feedback(SPARE, 2, 'Stale bread again', 3, 'Food quality')
    run(admin, SPARE)
    assert not recs(admin, SPARE)                              # two is not a pattern
    add_feedback(SPARE, 2, 'Cold and stale, third time', 1, 'Food quality')
    run(admin, SPARE)
    rec = next(r for r in recs(admin, SPARE) if r['kind'] == 'recurring_complaint')
    assert rec['evidence']['complaints'] == 3 and rec['severity'] == 'medium'
    assert {t['word'] for t in rec['evidence']['themes']} >= {'stale'} and len(rec['evidence']['sampleComments']) == 3


def test_old_complaints_outside_the_window_are_ignored(admin):
    clear_spare()
    for _ in range(4):
        add_feedback(SPARE, 1, 'Slow service', 25, 'Service')
    run(admin, SPARE)
    assert not [r for r in recs(admin, SPARE) if r['kind'] == 'recurring_complaint']


def test_backlog_counts_only_unanswered_complaints_older_than_three_days(admin):
    clear_spare()
    for _ in range(3):
        add_feedback(SPARE, 1, 'Nobody replied', 6, 'Service')                    # old and unanswered
    add_feedback(SPARE, 1, 'Fixed already', 7, 'Service', status='Resolved')      # old but resolved
    add_feedback(SPARE, 1, 'Just happened', 1, 'Service')                         # unanswered but recent
    run(admin, SPARE)
    rec = next(r for r in recs(admin, SPARE) if r['kind'] == 'complaint_backlog')
    assert rec['evidence']['unansweredComplaints'] == 3 and rec['evidence']['oldestDays'] == 6


def test_low_rating_over_thirty_days(admin):
    clear_spare()
    for stars in (1, 2, 2, 3, 3, 3, 4, 2):
        add_feedback(SPARE, stars, 'Average at best', 10)
    run(admin, SPARE)
    rec = next(r for r in recs(admin, SPARE) if r['kind'] == 'low_rating')
    assert rec['evidence']['averageRating'] == 2.5 and rec['evidence']['responses'] == 8 and rec['severity'] == 'high'


# ---------------------------------------------------------------- human decisions and lifecycle
def test_accept_dismiss_cooldown_and_clearing(admin, manager):
    clear_spare()
    for _ in range(3):
        add_feedback(SPARE, 1, 'Waited ages for food', 2, 'Wait time')
    run(admin, SPARE)
    rec = next(r for r in recs(admin, SPARE) if r['kind'] == 'recurring_complaint')
    assert client.put(f"/api/recommendations/{rec['id']}", json={'status': 'Dismissed', 'note': 'known issue'}, headers=manager).status_code == 403   # other outlet
    assert client.put(f"/api/recommendations/{rec['id']}", json={'status': 'Maybe'}, headers=admin).status_code == 422
    assert client.put(f"/api/recommendations/{rec['id']}", json={'status': 'Dismissed', 'note': 'known issue'}, headers=admin).json()['status'] == 'Dismissed'
    assert client.put(f"/api/recommendations/{rec['id']}", json={'status': 'Accepted'}, headers=admin).status_code == 409                        # already decided
    again = run(admin, SPARE)
    assert again['created'] == 0 and again['skipped'] == 1                                                                                       # cooldown, no nagging
    assert not recs(admin, SPARE, 'New')

    clear_spare()
    for _ in range(3):
        add_feedback(SPARE, 1, 'Waited ages for food', 2, 'Wait time')
    run(admin, SPARE)
    assert recs(admin, SPARE, 'New')
    con = main.db(); con.execute('DELETE FROM customer_feedback WHERE branchId=?', (SPARE,)); con.commit(); con.close()   # the problem goes away
    cleared = run(admin, SPARE)
    assert cleared['cleared'] >= 1 and not recs(admin, SPARE, 'New')
    assert any(r['status'] == 'Cleared' for r in recs(admin, SPARE))


# ---------------------------------------------------------------- access control and audit
def test_manager_only_sees_and_runs_own_outlet(manager, staff, owner):
    assert client.post('/api/agents/customer/run', json={'branchId': 'b1'}, headers=manager).status_code == 403
    assert client.get('/api/recommendations?branchId=b1', headers=manager).status_code == 403
    run(manager)
    assert {r['branchId'] for r in recs(manager)} <= {'b5'}
    for path in ('/api/recommendations', '/api/agents/customer/summary', '/api/agents/logs'):
        assert client.get(path, headers=staff).status_code == 403
    assert client.post('/api/agents/customer/run', json={}, headers=staff).status_code == 403
    assert client.get('/api/agents/logs', headers=manager).status_code == 403            # monitoring is for owners and admins
    assert {r['branchId'] for r in recs(owner)} <= {'b1', 'b2', 'b3', 'b4'}


def test_runs_and_decisions_are_logged(admin):
    logs = client.get('/api/agents/logs?agent=customer', headers=admin).json()
    actions = {entry['action'] for entry in logs}
    assert {'run', 'dismissed'} <= actions
    run_entry = next(e for e in logs if e['action'] == 'run')
    assert set(run_entry['details']) >= {'created', 'updated', 'skipped', 'cleared'} and run_entry['by']


def test_summary_reconciles_with_raw_feedback(admin):
    s = client.get('/api/agents/customer/summary?days=30&branchId=b6', headers=admin).json()
    con = main.db()
    since = (datetime.now(timezone.utc).date() - timedelta(days=29)).isoformat()
    n, a = con.execute("SELECT COUNT(*),AVG(rating) FROM customer_feedback WHERE branchId='b6' AND substr(created_at,1,10)>=?", (since,)).fetchone()
    con.close()
    row = s['branches'][0]
    assert row['responses'] == n and row['averageRating'] == pytest.approx(a, abs=0.01)
    assert s['totals']['responses'] == n


def test_agent_changes_no_business_data(admin):
    con = main.db()
    before = [con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in ('customer_feedback', 'orders', 'inventory_items', 'expenses')]
    con.close()
    run(admin)
    con = main.db()
    after = [con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in ('customer_feedback', 'orders', 'inventory_items', 'expenses')]
    con.close()
    assert before == after
