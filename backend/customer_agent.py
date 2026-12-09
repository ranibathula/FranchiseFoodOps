"""Customer Agent (Module 3): turns ratings, reviews and complaints into evidence-backed recommendations.

Design rules from the project roadmap, and how they are met here:

* The agent never invents figures. Every number comes from SQL/Python over ``customer_feedback``.
  Wording is a fixed template, so the same data always gives the same recommendation.
* No free-form database access for any AI. The agent is a plain function over scoped queries;
  a language model (e.g. Gemini) may later *phrase* a recommendation, but ``narrate`` only receives
  the finished evidence and cannot change a number.
* Every recommendation stores its evidence (counts, averages, feedback ids, sample comments) so a
  person can check it, and every run and every human decision is written to ``ai_action_logs``.
* The agent only *recommends*. A Manager / Owner / Super Admin accepts or dismisses; nothing is
  changed in the business data by the agent itself.
"""
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field

AGENT = 'customer'
ALLOWED = ['Super Admin', 'Franchise Owner', 'Branch Manager']
RECENT_DAYS = 14            # "recent" window for drops and clusters
MIN_RESPONSES = 5           # fewest responses in a window before an average is trusted
CLUSTER_MIN = 3             # complaints in one category, one outlet, within RECENT_DAYS
LOW_RATING_AVG, LOW_RATING_MIN = 3.5, 8
BACKLOG_DAYS, BACKLOG_MIN = 3, 2
COOLDOWN_DAYS = 14          # do not re-raise something a person already accepted or dismissed

SCHEMA = '''
CREATE TABLE IF NOT EXISTS ai_recommendations(
  id TEXT PRIMARY KEY,agent TEXT NOT NULL,branchId TEXT NOT NULL,kind TEXT NOT NULL,category TEXT,severity TEXT NOT NULL,
  title TEXT NOT NULL,summary TEXT NOT NULL,suggested_action TEXT NOT NULL,evidence TEXT NOT NULL,fingerprint TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'New',note TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL,updated_at TEXT NOT NULL,
  acted_by TEXT,acted_at TEXT,FOREIGN KEY(branchId) REFERENCES branches(id));
CREATE INDEX IF NOT EXISTS idx_ai_rec_lookup ON ai_recommendations(agent,branchId,fingerprint,status);
CREATE TABLE IF NOT EXISTS ai_action_logs(
  id TEXT PRIMARY KEY,agent TEXT NOT NULL,action TEXT NOT NULL,scope TEXT NOT NULL DEFAULT '',details TEXT NOT NULL DEFAULT '{}',
  created_by TEXT NOT NULL,created_at TEXT NOT NULL);
'''
REQUIRED_COLUMNS = {
    'ai_recommendations': {'id', 'agent', 'branchId', 'kind', 'category', 'severity', 'title', 'summary', 'suggested_action', 'evidence',
                           'fingerprint', 'status', 'note', 'created_at', 'updated_at', 'acted_by', 'acted_at'},
    'ai_action_logs': {'id', 'agent', 'action', 'scope', 'details', 'created_by', 'created_at'},
}

CATEGORY_ACTIONS = {
    'Delivery': 'Review rider assignment and hand-over times at this outlet, and check delivery packaging keeps food hot.',
    'Service': 'Brief the floor team on order accuracy and acknowledgement, and review staffing at peak hours.',
    'Wait time': 'Look at kitchen ticket times and peak-hour staffing; consider limiting menu items that slow the line.',
    'Food quality': 'Do a quality check on the affected dishes (temperature, freshness, portioning) and review recent supplier batches.',
    'Cleanliness': 'Run a cleanliness walk-through and add a table/restroom check to each shift checklist.',
    'Pricing': 'Review whether portions and prices on the affected items are in line with nearby outlets.',
    'General': 'Read the linked comments and speak with the shift lead about what customers are reporting.',
}
STOPWORDS = set('''the and was were for with that this have had has not but are our you your they them their from very just been when what
which would could should about after before again there then than also into over only more most some such these those while where who whom
its it's wasn't weren't didn't don't food order orders ordered place restaurant outlet got get one two three'''.split())


class StatusIn(BaseModel):
    status: Literal['Accepted', 'Dismissed']
    note: str = Field(default='', max_length=500)


class RunIn(BaseModel):
    branchId: str | None = None


def now():
    return datetime.now(timezone.utc)


def day(offset=0):
    return (now().date() - timedelta(days=offset)).isoformat()


def narrate(rec):
    """Single place where wording is produced. Swap in an LLM here if wanted; it only receives the
    finished recommendation and its evidence, and the numbers in ``rec`` stay authoritative."""
    return rec['summary']


def avg(values):
    return round(sum(values) / len(values), 2) if values else None


def find_issues(con, branch_ids, branches):
    """Return the list of findings for the given outlets. Pure reads, deterministic."""
    findings = []
    if not branch_ids:
        return findings
    marks = ','.join('?' for _ in branch_ids)
    recent_from, prior_from = day(RECENT_DAYS - 1), day(2 * RECENT_DAYS - 1)
    month_from = day(29)
    rows = [dict(r) for r in con.execute(
        f'''SELECT id,branchId,rating,comment,kind,category,status,created_at,substr(created_at,1,10) d FROM customer_feedback
            WHERE branchId IN ({marks}) AND substr(created_at,1,10)>=? ORDER BY created_at DESC''', [*branch_ids, min(prior_from, month_from)])]
    backlog_rows = [dict(r) for r in con.execute(
        f"SELECT id,branchId,rating,comment,category,created_at FROM customer_feedback WHERE branchId IN ({marks}) AND kind='Complaint' AND status='New'", branch_ids)]

    for bid in branch_ids:
        name = branches.get(bid, bid)
        mine = [r for r in rows if r['branchId'] == bid]
        recent = [r for r in mine if r['d'] >= recent_from]
        prior = [r for r in mine if prior_from <= r['d'] < recent_from]
        month = [r for r in mine if r['d'] >= month_from]

        # 1. rating drop: last 14 days vs the 14 before
        if len(recent) >= MIN_RESPONSES and len(prior) >= MIN_RESPONSES:
            now_avg, before_avg = avg([r['rating'] for r in recent]), avg([r['rating'] for r in prior])
            drop = round(before_avg - now_avg, 2)
            if drop >= 0.5:
                ev = {'recentAverage': now_avg, 'priorAverage': before_avg, 'drop': drop, 'recentResponses': len(recent), 'priorResponses': len(prior),
                      'recentFrom': recent_from, 'priorFrom': prior_from, 'feedbackIds': [r['id'] for r in recent if r['rating'] <= 2][:10]}
                findings.append({'kind': 'rating_drop', 'category': None, 'branchId': bid, 'severity': 'high' if drop >= 1.0 else 'medium', 'evidence': ev,
                                 'title': f'Ratings fell at {name}',
                                 'summary': f'Average rating at {name} fell from {before_avg} to {now_avg} (down {drop}) over the last {RECENT_DAYS} days, '
                                            f'compared with the {RECENT_DAYS} days before ({len(recent)} vs {len(prior)} responses).',
                                 'suggested_action': 'Read the recent low-rated comments, find the common theme, and speak with the outlet manager this week.'})

        # 2. recurring complaint theme: same category, same outlet, recent window
        by_cat = {}
        for r in recent:
            if r['kind'] == 'Complaint':
                by_cat.setdefault(r['category'] or 'General', []).append(r)
        total_recent_complaints = sum(len(v) for v in by_cat.values())
        for cat, items in by_cat.items():
            if len(items) < CLUSTER_MIN:
                continue
            words = Counter(w for r in items for w in set(re.findall(r"[a-z']{4,}", r['comment'].lower())) if w not in STOPWORDS)
            themes = [{'word': w, 'mentions': n} for w, n in words.most_common(5) if n >= 2]
            ev = {'category': cat, 'complaints': len(items), 'windowDays': RECENT_DAYS, 'shareOfOutletComplaints': round(len(items) / total_recent_complaints * 100),
                  'averageRating': avg([r['rating'] for r in items]), 'feedbackIds': [r['id'] for r in items][:10], 'themes': themes,
                  'sampleComments': [r['comment'] for r in items[:3]], 'firstSeen': min(r['d'] for r in items), 'lastSeen': max(r['d'] for r in items)}
            findings.append({'kind': 'recurring_complaint', 'category': cat, 'branchId': bid, 'severity': 'high' if len(items) >= 5 else 'medium', 'evidence': ev,
                             'title': f'Repeated {cat.lower()} complaints at {name}',
                             'summary': f'{len(items)} complaints about {cat.lower()} at {name} in the last {RECENT_DAYS} days '
                                        f'({ev["shareOfOutletComplaints"]}% of its complaints), average rating {ev["averageRating"]}.',
                             'suggested_action': CATEGORY_ACTIONS.get(cat, CATEGORY_ACTIONS['General'])})

        # 3. consistently low rating over 30 days
        if len(month) >= LOW_RATING_MIN:
            m_avg = avg([r['rating'] for r in month])
            if m_avg < LOW_RATING_AVG:
                dist = {str(s): sum(1 for r in month if r['rating'] == s) for s in (1, 2, 3, 4, 5)}
                findings.append({'kind': 'low_rating', 'category': None, 'branchId': bid, 'severity': 'high' if m_avg < 3.0 else 'medium',
                                 'evidence': {'averageRating': m_avg, 'responses': len(month), 'windowDays': 30, 'distribution': dist,
                                              'feedbackIds': [r['id'] for r in month if r['rating'] <= 2][:10]},
                                 'title': f'{name} is rated below {LOW_RATING_AVG}',
                                 'summary': f'{name} averaged {m_avg} from {len(month)} responses in the last 30 days ({dist["1"] + dist["2"]} were 1-2 stars).',
                                 'suggested_action': 'Treat this outlet as a priority: review its complaints by category and agree a short improvement plan with the manager.'})

        # 4. complaints waiting for a response
        waiting = [r for r in backlog_rows if r['branchId'] == bid and r['created_at'][:10] <= day(BACKLOG_DAYS)]
        if len(waiting) >= BACKLOG_MIN:
            oldest = min(r['created_at'][:10] for r in waiting)
            age = (now().date() - datetime.strptime(oldest, '%Y-%m-%d').date()).days
            findings.append({'kind': 'complaint_backlog', 'category': None, 'branchId': bid, 'severity': 'high' if len(waiting) >= 5 else 'medium',
                             'evidence': {'unansweredComplaints': len(waiting), 'olderThanDays': BACKLOG_DAYS, 'oldestDays': age, 'feedbackIds': [r['id'] for r in waiting][:10]},
                             'title': f'{len(waiting)} complaints at {name} have had no response',
                             'summary': f'{len(waiting)} complaints at {name} are still marked New after {BACKLOG_DAYS}+ days; the oldest is {age} days old.',
                             'suggested_action': 'Respond to each complaint in Operations → Customer feedback and mark it Resolved with a note on what was done.'})
    return findings


def register(app, d):
    def init():
        con = d.db()
        con.executescript(SCHEMA)
        for table, needed in REQUIRED_COLUMNS.items():
            have = {r[1] for r in con.execute(f'PRAGMA table_info({table})')}
            if not needed <= have:
                con.close()
                raise RuntimeError(f"Table {table} already exists with different columns (missing {sorted(needed - have)}). "
                                   f"Rename or migrate it before enabling the Customer Agent.")
        con.commit(); con.close()
    init()

    def scope_ids(user, branch_id):
        allowed = d.allowed_branch_ids(user)
        if branch_id and branch_id != 'all':
            d.scope(user, branch_id)
            return [branch_id]
        return sorted(allowed)

    def log(con, user, action, scope, details):
        con.execute('INSERT INTO ai_action_logs VALUES(?,?,?,?,?,?,?)', ('log-' + uuid4().hex[:12], AGENT, action, scope, json.dumps(details), user['id'], now().isoformat()))

    def public(row):
        out = dict(row)
        out['evidence'] = json.loads(out['evidence'])
        out['narrative'] = narrate(out)
        return out

    @app.post('/api/agents/customer/run')
    def run_agent(body: RunIn, user=Depends(d.current_user)):
        d.require(user, ALLOWED)
        ids = scope_ids(user, body.branchId)
        con = d.db()
        names = {r['id']: r['name'] for r in con.execute('SELECT id,name FROM branches')}
        findings = find_issues(con, ids, names)
        con.execute('BEGIN IMMEDIATE')
        stamp = now().isoformat(); created = updated = skipped = 0
        seen = set()
        for f in findings:
            fp = f"{f['kind']}:{f['branchId']}:{f['category'] or '-'}"
            seen.add(fp)
            existing = con.execute("SELECT id FROM ai_recommendations WHERE agent=? AND fingerprint=? AND status='New'", (AGENT, fp)).fetchone()
            if existing:   # refresh the open recommendation instead of duplicating it
                con.execute('UPDATE ai_recommendations SET severity=?,title=?,summary=?,suggested_action=?,evidence=?,updated_at=? WHERE id=?',
                            (f['severity'], f['title'], f['summary'], f['suggested_action'], json.dumps(f['evidence']), stamp, existing['id']))
                updated += 1; continue
            cooling = con.execute("SELECT 1 FROM ai_recommendations WHERE agent=? AND fingerprint=? AND status IN ('Accepted','Dismissed') AND acted_at>=?",
                                  (AGENT, fp, (now() - timedelta(days=COOLDOWN_DAYS)).isoformat())).fetchone()
            if cooling:    # someone already decided on this recently; do not nag
                skipped += 1; continue
            con.execute('INSERT INTO ai_recommendations(id,agent,branchId,kind,category,severity,title,summary,suggested_action,evidence,fingerprint,status,created_at,updated_at) '
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,'New',?,?)",
                        ('rec-' + uuid4().hex[:12], AGENT, f['branchId'], f['kind'], f['category'], f['severity'], f['title'], f['summary'], f['suggested_action'],
                         json.dumps(f['evidence']), fp, stamp, stamp))
            created += 1
        # open recommendations whose condition no longer holds are cleared, so the list stays honest
        cleared = 0
        marks = ','.join('?' for _ in ids) or "''"
        for r in con.execute(f"SELECT id,fingerprint FROM ai_recommendations WHERE agent=? AND status='New' AND branchId IN ({marks})", [AGENT, *ids]).fetchall():
            if r['fingerprint'] not in seen:
                con.execute("UPDATE ai_recommendations SET status='Cleared',note='Condition no longer met at the latest run',updated_at=? WHERE id=?", (stamp, r['id'])); cleared += 1
        result = {'created': created, 'updated': updated, 'skipped': skipped, 'cleared': cleared, 'findings': len(findings), 'outlets': len(ids)}
        log(con, user, 'run', ','.join(ids), result)
        con.commit(); con.close()
        return {**result, 'ranAt': stamp}

    @app.get('/api/recommendations')
    def list_recommendations(agent: str | None = Query(default=None), status: str | None = Query(default=None), branchId: str | None = Query(default=None),
                             user=Depends(d.current_user)):
        d.require(user, ALLOWED)
        ids = scope_ids(user, branchId)
        if not ids:
            return []
        marks = ','.join('?' for _ in ids)
        sql, args = f'SELECT * FROM ai_recommendations WHERE branchId IN ({marks})', [*ids]
        if agent:
            sql += ' AND agent=?'; args.append(agent)
        if status:
            sql += ' AND status=?'; args.append(status)
        sql += " ORDER BY CASE status WHEN 'New' THEN 0 ELSE 1 END, CASE severity WHEN 'high' THEN 0 ELSE 1 END, updated_at DESC LIMIT 200"
        con = d.db(); out = [public(r) for r in con.execute(sql, args).fetchall()]; con.close()
        return out

    @app.put('/api/recommendations/{rec_id}')
    def decide(rec_id: str, body: StatusIn, user=Depends(d.current_user)):
        d.require(user, ALLOWED)
        con = d.db(); row = con.execute('SELECT * FROM ai_recommendations WHERE id=?', (rec_id,)).fetchone()
        if not row:
            con.close(); raise HTTPException(404, 'Recommendation not found')
        d.scope(user, row['branchId'])
        con.execute('BEGIN IMMEDIATE')
        if con.execute('SELECT status FROM ai_recommendations WHERE id=?', (rec_id,)).fetchone()['status'] != 'New':
            con.rollback(); con.close(); raise HTTPException(409, 'This recommendation has already been decided or cleared')
        stamp = now().isoformat()
        con.execute('UPDATE ai_recommendations SET status=?,note=?,acted_by=?,acted_at=?,updated_at=? WHERE id=?', (body.status, body.note.strip(), user['id'], stamp, stamp, rec_id))
        log(con, user, body.status.lower(), row['branchId'], {'recommendation': rec_id, 'kind': row['kind'], 'note': body.note.strip()})
        con.commit(); con.close()
        return {'id': rec_id, 'status': body.status}

    @app.get('/api/agents/customer/summary')
    def summary(days: int = Query(default=30, ge=7, le=90), branchId: str | None = Query(default=None), user=Depends(d.current_user)):
        d.require(user, ALLOWED)
        ids = scope_ids(user, branchId)
        con = d.db()
        names = {r['id']: dict(r) for r in con.execute('SELECT id,name,short FROM branches')}
        out = {'days': days, 'from': day(days - 1), 'to': day(), 'branches': [], 'totals': None}
        if ids:
            marks = ','.join('?' for _ in ids)
            since, before = day(days - 1), day(2 * days - 1)
            rows = [dict(r) for r in con.execute(f'''SELECT branchId,rating,comment,kind,category,status,substr(created_at,1,10) d FROM customer_feedback
                WHERE branchId IN ({marks}) AND substr(created_at,1,10)>=?''', [*ids, before])]
            for bid in ids:
                cur = [r for r in rows if r['branchId'] == bid and r['d'] >= since]; prev = [r for r in rows if r['branchId'] == bid and r['d'] < since]
                complaints = [r for r in cur if r['kind'] == 'Complaint']
                cats = Counter(r['category'] or 'General' for r in complaints)
                words = Counter(w for r in complaints for w in set(re.findall(r"[a-z']{4,}", r['comment'].lower())) if w not in STOPWORDS)
                if not cur and not prev:
                    continue   # nothing to report for this outlet yet
                out['branches'].append({'branchId': bid, 'name': (names.get(bid) or {}).get('short') or bid, 'responses': len(cur), 'averageRating': avg([r['rating'] for r in cur]),
                    'priorAverage': avg([r['rating'] for r in prev]), 'complaints': len(complaints), 'complaintRate': round(len(complaints) / len(cur) * 100) if cur else None,
                    'openComplaints': sum(1 for r in complaints if r['status'] != 'Resolved'), 'topCategory': cats.most_common(1)[0][0] if cats else None,
                    'categories': [{'category': c, 'complaints': n} for c, n in cats.most_common(4)], 'themes': [{'word': w, 'mentions': n} for w, n in words.most_common(4) if n >= 2]})
            cur_all = [r for r in rows if r['d'] >= since]; prev_all = [r for r in rows if r['d'] < since]
            comp_all = [r for r in cur_all if r['kind'] == 'Complaint']
            out['totals'] = {'responses': len(cur_all), 'averageRating': avg([r['rating'] for r in cur_all]), 'priorAverage': avg([r['rating'] for r in prev_all]),
                             'complaints': len(comp_all), 'openComplaints': sum(1 for r in comp_all if r['status'] != 'Resolved'),
                             'resolvedShare': round(sum(1 for r in comp_all if r['status'] == 'Resolved') / len(comp_all) * 100) if comp_all else None}
            out['branches'].sort(key=lambda b: (b['averageRating'] is None, b['averageRating'] or 0))
        con.close()
        return out

    @app.get('/api/agents/logs')
    def agent_logs(agent: str | None = Query(default=None), limit: int = Query(default=20, ge=1, le=100), user=Depends(d.current_user)):
        d.require(user, ['Super Admin', 'Franchise Owner'])
        allowed = d.allowed_branch_ids(user)
        con = d.db()
        sql, args = 'SELECT l.*,u.name AS userName FROM ai_action_logs l LEFT JOIN users u ON u.id=l.created_by', []
        if agent:
            sql += ' WHERE l.agent=?'; args.append(agent)
        found = con.execute(sql + ' ORDER BY l.created_at DESC LIMIT 200', args).fetchall(); con.close()
        out = []
        for r in found:
            scope_list = [s for s in r['scope'].split(',') if s]
            if user['role'] != 'Super Admin' and not (scope_list and all(s in allowed for s in scope_list)):
                continue   # owners only see runs whose scope sits inside their outlets
            out.append({'id': r['id'], 'agent': r['agent'], 'action': r['action'], 'scope': scope_list, 'details': json.loads(r['details']), 'by': r['userName'], 'at': r['created_at']})
        return out[:limit]
