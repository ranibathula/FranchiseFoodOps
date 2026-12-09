import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDownRight, ArrowUpRight, Bot, Check, ChevronDown, ChevronUp, Play, RefreshCw, X } from 'lucide-react';
import { api } from '../api';
import { useAuth } from '../context/AuthContext';
import { useData } from '../context/DataContext';
import { useToast } from '../context/ToastContext';
import { useScope } from '../hooks';
import Modal from '../components/ui/Modal';
import StatusBadge from '../components/ui/StatusBadge';
import { CardSkeleton, EmptyState, Field, PageHeader } from '../components/ui/misc';

const KINDS = { rating_drop: 'Rating drop', recurring_complaint: 'Recurring complaint', low_rating: 'Low rating', complaint_backlog: 'Unanswered complaints' };
const FILTERS = ['New', 'Accepted', 'Dismissed', 'Cleared', 'All'];
const when = (iso) => iso ? new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '';

function Delta({ now, before, higherIsBetter = true }) {
  if (now === null || before === null || now === undefined || before === undefined) return <span className="text-xs text-slate-400">no earlier period</span>;
  const diff = Math.round((now - before) * 100) / 100;
  if (!diff) return <span className="text-xs text-slate-400">unchanged vs previous</span>;
  const good = higherIsBetter ? diff > 0 : diff < 0;
  const Icon = diff > 0 ? ArrowUpRight : ArrowDownRight;
  return <span className={`inline-flex items-center gap-0.5 text-xs font-semibold ${good ? 'text-emerald-700' : 'text-red-700'}`}><Icon size={13} />{Math.abs(diff)}<span className="ml-1 font-normal text-slate-400">vs previous period</span></span>;
}

function Stat({ label, value, sub, tone = '' }) {
  return <div className="card p-5"><p className="text-sm text-slate-500">{label}</p><p className={`mt-2 text-2xl font-bold tracking-tight ${tone || 'text-slate-900'}`}>{value}</p><div className="mt-1 min-h-[1.1rem] text-xs text-slate-500">{sub}</div></div>;
}

const Chip = ({ children }) => <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-700">{children}</span>;

function Evidence({ rec }) {
  const e = rec.evidence;
  const facts = [];
  if (rec.kind === 'rating_drop') facts.push(['Last ' + 14 + ' days', `${e.recentAverage} avg · ${e.recentResponses} responses`], ['Previous 14 days', `${e.priorAverage} avg · ${e.priorResponses} responses`], ['Change', `-${e.drop}`]);
  if (rec.kind === 'recurring_complaint') facts.push(['Category', e.category], ['Complaints', `${e.complaints} in ${e.windowDays} days`], ['Share of outlet complaints', `${e.shareOfOutletComplaints}%`], ['Average rating', e.averageRating], ['First / last seen', `${e.firstSeen} → ${e.lastSeen}`]);
  if (rec.kind === 'low_rating') facts.push(['30-day average', e.averageRating], ['Responses', e.responses], ['1 / 2 / 3 / 4 / 5 stars', ['1', '2', '3', '4', '5'].map((s) => e.distribution[s]).join(' / ')]);
  if (rec.kind === 'complaint_backlog') facts.push(['Unanswered', e.unansweredComplaints], ['Waiting more than', `${e.olderThanDays} days`], ['Oldest', `${e.oldestDays} days`]);
  return (
    <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50/70 p-4 text-sm">
      <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Evidence (calculated from your feedback data, not generated)</p>
      <dl className="grid gap-x-6 gap-y-1.5 sm:grid-cols-2">{facts.map(([k, v]) => <div key={k} className="flex justify-between gap-3 border-b border-slate-200/70 py-1"><dt className="text-slate-500">{k}</dt><dd className="font-medium text-slate-900">{v}</dd></div>)}</dl>
      {e.themes?.length > 0 && <div className="mt-3"><p className="mb-1.5 text-xs text-slate-500">Words that keep appearing</p><div className="flex flex-wrap gap-1.5">{e.themes.map((t) => <Chip key={t.word}>{t.word} · {t.mentions}</Chip>)}</div></div>}
      {e.sampleComments?.length > 0 && <div className="mt-3"><p className="mb-1.5 text-xs text-slate-500">Sample comments</p><ul className="space-y-1.5">{e.sampleComments.map((c, i) => <li key={i} className="rounded-md bg-white px-3 py-2 text-slate-700 ring-1 ring-slate-200">“{c}”</li>)}</ul></div>}
      {e.feedbackIds?.length > 0 && <p className="mt-3 text-xs text-slate-500">Based on {e.feedbackIds.length} linked feedback record{e.feedbackIds.length === 1 ? '' : 's'}. <Link className="font-semibold text-brand-700 hover:underline" to="/supply?tab=feedback">Open customer feedback</Link></p>}
    </div>
  );
}

function RecommendationCard({ rec, branchName, onDecide }) {
  const [open, setOpen] = useState(false);
  return (
    <article className="card p-5">
      <div className="flex flex-wrap items-center gap-2"><StatusBadge status={rec.severity} /><span className="text-xs font-semibold uppercase tracking-wide text-slate-500">{KINDS[rec.kind] || rec.kind}</span><span className="text-xs text-slate-400">· {branchName(rec.branchId)}</span><span className="ml-auto"><StatusBadge status={rec.status} /></span></div>
      <h3 className="mt-2 font-semibold text-slate-900">{rec.title}</h3>
      <p className="mt-1 text-sm text-slate-700">{rec.narrative}</p>
      <div className="mt-3 rounded-lg bg-brand-50/60 p-3 text-sm text-slate-800"><span className="font-semibold text-brand-800">Suggested action: </span>{rec.suggested_action}</div>
      <button className="mt-3 inline-flex items-center gap-1 text-sm font-semibold text-brand-700 hover:underline" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? <ChevronUp size={15} /> : <ChevronDown size={15} />}{open ? 'Hide evidence' : 'Show evidence'}</button>
      {open && <Evidence rec={rec} />}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
        <p className="text-xs text-slate-500">Raised {when(rec.created_at)}{rec.updated_at !== rec.created_at && ` · refreshed ${when(rec.updated_at)}`}{rec.status !== 'New' && rec.note ? ` · Note: ${rec.note}` : ''}</p>
        {rec.status === 'New' && <div className="flex gap-2"><button className="btn-ghost px-3 py-1.5 text-sm" onClick={() => onDecide(rec, 'Dismissed')}><X size={14} /> Dismiss</button><button className="btn-primary px-3 py-1.5 text-sm" onClick={() => onDecide(rec, 'Accepted')}><Check size={14} /> Accept</button></div>}
      </div>
    </article>
  );
}

export default function CustomerAgent() {
  const { roleKey } = useAuth();
  const { branches } = useData();
  const { scopeBranches } = useScope();
  const toast = useToast();
  const [branchId, setBranchId] = useState('all');
  const [days, setDays] = useState(30);
  const [filter, setFilter] = useState('New');
  const [summary, setSummary] = useState(null);
  const [recs, setRecs] = useState([]);
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const [decision, setDecision] = useState(null);
  const [busy, setBusy] = useState(false);
  const canSeeLogs = roleKey === 'super_admin' || roleKey === 'franchise_owner';
  const q = branchId === 'all' ? '' : `&branchId=${branchId}`;
  const branchName = (id) => branches.find((b) => b.id === id)?.short || branches.find((b) => b.id === id)?.name || id;

  const load = useCallback(async () => {
    setError('');
    try {
      const [s, r, l] = await Promise.all([api(`/agents/customer/summary?days=${days}${q}`), api(`/recommendations?agent=customer${q}`), canSeeLogs ? api('/agents/logs?agent=customer&limit=6') : Promise.resolve([])]);
      setSummary(s); setRecs(r); setLogs(l);
    } catch (e) { setError(e.message || 'Could not load the Customer Agent.'); } finally { setLoading(false); }
  }, [days, q, canSeeLogs]);
  useEffect(() => { setLoading(true); load(); }, [load]);

  const run = async () => {
    setRunning(true);
    try {
      const r = await api('/agents/customer/run', { method: 'POST', body: JSON.stringify({ branchId: branchId === 'all' ? null : branchId }) });
      toast.success(r.findings ? `Analysis complete: ${r.created} new, ${r.updated} refreshed, ${r.cleared} cleared.` : `No issues found across ${r.outlets} outlet${r.outlets === 1 ? '' : 's'}.${r.cleared ? ` ${r.cleared} earlier item${r.cleared === 1 ? '' : 's'} cleared.` : ''}`);
      setFilter('New'); await load();
    } catch (e) { toast.error(e.message || 'The analysis could not run.'); } finally { setRunning(false); }
  };
  const decide = async () => {
    setBusy(true);
    try { await api(`/recommendations/${decision.rec.id}`, { method: 'PUT', body: JSON.stringify({ status: decision.status, note: decision.note }) }); toast.success(decision.status === 'Accepted' ? 'Marked as accepted.' : 'Dismissed.'); setDecision(null); await load(); }
    catch (e) { toast.error(e.message || 'Could not save your decision.'); await load(); setDecision(null); } finally { setBusy(false); }
  };

  const shown = useMemo(() => recs.filter((r) => filter === 'All' || r.status === filter), [recs, filter]);
  const counts = useMemo(() => Object.fromEntries(FILTERS.map((f) => [f, f === 'All' ? recs.length : recs.filter((r) => r.status === f).length])), [recs]);
  const t = summary?.totals;

  return (
    <>
      <PageHeader title="Customer Agent" subtitle="Finds patterns in ratings and complaints. Every suggestion shows its evidence and waits for a person to accept or dismiss it."
        actions={<>
          {scopeBranches.length > 1 && <select aria-label="Outlet" className="input w-auto" value={branchId} onChange={(e) => setBranchId(e.target.value)}><option value="all">All permitted outlets</option>{scopeBranches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>}
          <select aria-label="Period" className="input w-auto" value={days} onChange={(e) => setDays(Number(e.target.value))}>{[7, 30, 60].map((n) => <option key={n} value={n}>Last {n} days</option>)}</select>
          <button className="btn-primary" onClick={run} disabled={running}>{running ? <RefreshCw size={15} className="animate-spin" /> : <Play size={15} />}{running ? 'Analysing…' : 'Run analysis'}</button>
        </>} />
      {error && <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</div>}

      {loading && !summary ? <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <CardSkeleton key={i} />)}</div> : summary && <>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Stat label="Average rating" value={t?.averageRating ?? '—'} sub={<Delta now={t?.averageRating} before={t?.priorAverage} />} />
          <Stat label="Responses" value={t?.responses ?? 0} sub={`Last ${days} days`} />
          <Stat label="Complaints" value={t?.complaints ?? 0} sub={`${t?.openComplaints ?? 0} still open`} tone={t?.openComplaints ? 'text-red-700' : ''} />
          <Stat label="Complaints resolved" value={t?.resolvedShare === null || t?.resolvedShare === undefined ? '—' : `${t.resolvedShare}%`} sub="Marked Resolved with a note" />
        </div>

        <section className="mt-6">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <h2 className="flex items-center gap-2 font-semibold"><Bot size={18} className="text-brand-700" /> Recommendations</h2>
            <div className="inline-flex flex-wrap rounded-lg border border-slate-200 bg-white p-0.5" role="tablist" aria-label="Status">{FILTERS.map((f) => <button key={f} role="tab" aria-selected={filter === f} onClick={() => setFilter(f)} className={`rounded-md px-3 py-1.5 text-sm font-medium ${filter === f ? 'bg-brand-700 text-white shadow-sm' : 'text-slate-600 hover:bg-slate-50'}`}>{f} <span className={filter === f ? 'text-white/80' : 'text-slate-400'}>{counts[f]}</span></button>)}</div>
          </div>
          {shown.length ? <div className="grid gap-4 xl:grid-cols-2">{shown.map((r) => <RecommendationCard key={r.id} rec={r} branchName={branchName} onDecide={(rec, status) => setDecision({ rec, status, note: '' })} />)}</div>
            : <div className="card"><EmptyState title={filter === 'New' ? 'Nothing needs attention' : `No ${filter.toLowerCase()} recommendations`} text={filter === 'New' ? 'Press “Run analysis” to check the latest feedback. If everything looks healthy, nothing will be raised.' : 'Items you decide on will be listed here.'} /></div>}
        </section>

        <section className="card mt-6 overflow-hidden">
          <div className="border-b border-slate-100 px-5 py-4"><h2 className="font-semibold">Outlet feedback overview</h2><p className="text-xs text-slate-500">Last {days} days, lowest rated first</p></div>
          {summary.branches.length ? <div className="overflow-x-auto"><table className="w-full min-w-[820px]">
            <thead><tr><th className="th">Outlet</th><th className="th">Responses</th><th className="th">Avg rating</th><th className="th">Complaints</th><th className="th">Open</th><th className="th">Most common</th><th className="th">Recurring words</th></tr></thead>
            <tbody className="divide-y divide-slate-100">{summary.branches.map((b) => <tr key={b.branchId} className="hover:bg-slate-50/70">
              <td className="td font-semibold text-slate-900">{b.name}</td><td className="td">{b.responses}</td>
              <td className="td"><span className={`font-semibold ${b.averageRating !== null && b.averageRating < 3.5 ? 'text-red-700' : ''}`}>{b.averageRating ?? '—'}</span> <Delta now={b.averageRating} before={b.priorAverage} /></td>
              <td className="td">{b.complaints}{b.complaintRate !== null && <span className="text-xs text-slate-400"> · {b.complaintRate}%</span>}</td><td className={`td ${b.openComplaints ? 'font-semibold text-red-700' : 'text-slate-400'}`}>{b.openComplaints}</td>
              <td className="td">{b.topCategory || <span className="text-slate-400">—</span>}</td>
              <td className="td"><div className="flex flex-wrap gap-1">{b.themes.length ? b.themes.map((w) => <Chip key={w.word}>{w.word} · {w.mentions}</Chip>) : <span className="text-xs text-slate-400">—</span>}</div></td></tr>)}</tbody></table></div>
            : <EmptyState title="No feedback in this period" text="Customer reviews and complaints will appear here." />}
        </section>

        {canSeeLogs && <section className="card mt-6">
          <div className="border-b border-slate-100 px-5 py-4"><h2 className="font-semibold">Recent agent activity</h2><p className="text-xs text-slate-500">Every run and every decision is recorded</p></div>
          {logs.length ? <ul className="divide-y divide-slate-100">{logs.map((l) => <li key={l.id} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 text-sm">
            <span><span className="font-medium capitalize">{l.action}</span> <span className="text-slate-500">by {l.by || 'unknown'}</span></span>
            <span className="text-xs text-slate-500">{l.action === 'run' ? `${l.details.created} new · ${l.details.updated} refreshed · ${l.details.skipped} skipped · ${l.details.cleared} cleared` : l.details.note || l.details.kind} · {when(l.at)}</span></li>)}</ul>
            : <EmptyState title="No activity yet" text="Run the analysis to see it logged here." />}
        </section>}
      </>}

      <Modal open={!!decision} onClose={() => setDecision(null)} size="sm" title={decision?.status === 'Accepted' ? 'Accept this recommendation?' : 'Dismiss this recommendation?'} subtitle={decision?.rec.title}
        footer={<><button className="btn-ghost" onClick={() => setDecision(null)}>Cancel</button><button className="btn-primary" disabled={busy} onClick={decide}>{busy ? 'Saving…' : decision?.status === 'Accepted' ? 'Accept' : 'Dismiss'}</button></>}>
        {decision && <div className="grid gap-3">
          <p className="text-sm text-slate-600">{decision.status === 'Accepted' ? 'This records that you will act on it. The agent never changes your data itself.' : 'The agent will not raise this same item again for 14 days.'}</p>
          <Field label="Note (optional)"><textarea className="input min-h-20" maxLength={500} value={decision.note} onChange={(e) => setDecision({ ...decision, note: e.target.value })} placeholder={decision.status === 'Accepted' ? 'e.g. Spoke to the manager; checking rider rota' : 'e.g. One-off, already handled'} /></Field>
        </div>}
      </Modal>
    </>
  );
}
