import { useCallback, useEffect, useMemo, useState } from 'react';
import { CalendarDays, ChevronLeft, ChevronRight, ListChecks, Plus, Settings2, Users } from 'lucide-react';
import { api } from '../api';
import { useAuth } from '../context/AuthContext';
import { useData } from '../context/DataContext';
import { useScope } from '../hooks';
import ReservationDetail from '../components/reservations/ReservationDetail';
import ReservationModal from '../components/reservations/ReservationModal';
import TablesPanel from '../components/reservations/TablesPanel';
import Timeline from '../components/reservations/Timeline';
import StatusBadge from '../components/ui/StatusBadge';
import { CardSkeleton, EmptyState, PageHeader } from '../components/ui/misc';

const shift = (iso, n) => new Date(new Date(`${iso}T12:00:00Z`).getTime() + n * 86400000).toISOString().slice(0, 10);
const pretty = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString('en-IN', { weekday: 'long', day: '2-digit', month: 'long' });
const LEGEND = [['Confirmed', 'bg-sky-200'], ['Seated', 'bg-emerald-500'], ['Completed', 'bg-slate-300'], ['No-show', 'bg-red-300']];

function Stat({ label, value, sub, tone = '' }) {
  return <div className="card p-5"><p className="text-sm text-slate-500">{label}</p><p className={`mt-2 text-2xl font-bold tracking-tight ${tone || 'text-slate-900'}`}>{value}</p><p className="mt-1 min-h-[1rem] text-xs text-slate-500">{sub}</p></div>;
}

export default function Reservations() {
  const { roleKey } = useAuth();
  const { branches } = useData();
  const { scopeBranches } = useScope();
  const canManage = roleKey !== 'staff';
  const [branchId, setBranchId] = useState('');
  const [date, setDate] = useState('');   // the outlet's own "today" is fetched from the server, so the browser's timezone never matters
  const [tab, setTab] = useState('timeline');
  const [tables, setTables] = useState([]);
  const [settings, setSettings] = useState(null);
  const [rows, setRows] = useState([]);
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [showCancelled, setShowCancelled] = useState(false);
  const [form, setForm] = useState({ open: false, existing: null, preset: null });
  const [detail, setDetail] = useState(null);

  useEffect(() => { if (!branchId && scopeBranches.length) setBranchId(scopeBranches.find((b) => b.status === 'Active')?.id || scopeBranches[0].id); }, [scopeBranches, branchId]);
  useEffect(() => { if (branchId) api(`/reservation-settings/${branchId}`).then((s) => setDate((d) => d || s.today)).catch((e) => setError(e.message)); }, [branchId]);

  const load = useCallback(async () => {
    if (!branchId || !date) return;
    setError('');
    try {
      const [t, s, r, sum] = await Promise.all([api(`/dining-tables?branchId=${branchId}`), api(`/reservation-settings/${branchId}`), api(`/reservations?branchId=${branchId}&date=${date}`), api(`/reservations/summary?branchId=${branchId}&date=${date}`)]);
      setTables(t); setSettings(s); setRows(r); setSummary(sum);
    } catch (e) { setError(e.message || 'Could not load reservations.'); } finally { setLoading(false); }
  }, [branchId, date]);
  useEffect(() => { setLoading(true); load(); }, [load]);
  useEffect(() => { const t = setInterval(load, 60000); return () => clearInterval(t); }, [load]); // keep the floor view fresh for the next shift

  const isToday = !!settings && date === settings.today;
  const names = (id) => branches.find((b) => b.id === id)?.name || '';
  const activeRows = useMemo(() => rows.filter((r) => r.status !== 'Cancelled'), [rows]);
  const peak = useMemo(() => { const hours = summary?.peakHours || []; const max = Math.max(1, ...hours.map((h) => h.bookings)); return { hours, max }; }, [summary]);
  const openNew = (preset = null) => setForm({ open: true, existing: null, preset });
  const afterSave = async (savedDate) => { if (savedDate && savedDate !== date) setDate(savedDate); else await load(); };
  const count = (s) => summary?.byStatus?.[s] || 0;

  return (
    <>
      <PageHeader title="Table reservations" subtitle={branchId ? `${names(branchId)} · ${pretty(date)}` : 'Book and manage tables'}
        actions={<>
          {scopeBranches.length > 1 && <select aria-label="Outlet" className="input w-auto" value={branchId} onChange={(e) => { setBranchId(e.target.value); setDate(''); setSummary(null); setLoading(true); }}>{scopeBranches.filter((b) => b.status === 'Active').map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>}
          <button className="btn-primary" disabled={!settings || !tables.length} onClick={() => openNew()}><Plus size={16} /> New reservation</button>
        </>} />
      {error && <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</div>}

      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="inline-flex items-center rounded-lg border border-slate-200 bg-white">
          <button className="icon-btn" aria-label="Previous day" onClick={() => setDate(shift(date, -1))}><ChevronLeft size={18} /></button>
          <input aria-label="Date" type="date" className="border-x border-slate-200 bg-transparent px-3 py-1.5 text-sm" value={date} onChange={(e) => e.target.value && setDate(e.target.value)} />
          <button className="icon-btn" aria-label="Next day" onClick={() => setDate(shift(date, 1))}><ChevronRight size={18} /></button>
        </div>
        {settings && !isToday && <button className="btn-ghost" onClick={() => setDate(settings.today)}>Today</button>}
        <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5" role="tablist" aria-label="View">
          {[['timeline', 'Floor timeline', CalendarDays], ['list', 'List', ListChecks], ...(canManage ? [['tables', 'Tables & hours', Settings2]] : [])].map(([k, label, Icon]) => <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium ${tab === k ? 'bg-brand-700 text-white shadow-sm' : 'text-slate-600 hover:bg-slate-50'}`}><Icon size={14} />{label}</button>)}
        </div>
      </div>

      {loading && !summary ? <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <CardSkeleton key={i} />)}</div> : summary && settings && <>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Stat label="Bookings" value={count('Confirmed') + count('Seated') + count('Completed')} sub={`${count('Confirmed')} to come · ${count('Seated')} seated · ${count('Completed')} done${count('Cancelled') ? ` · ${count('Cancelled')} cancelled` : ''}`} />
          <Stat label="Guests expected" value={summary.covers} sub="Confirmed, seated and completed" />
          <Stat label="Table utilisation" value={summary.utilisation === null ? '—' : `${summary.utilisation}%`} sub={`${summary.tables} tables · booked hours ÷ open hours`} />
          <Stat label="No-show rate" value={summary.noShowRate === null ? '—' : `${summary.noShowRate}%`} tone={summary.noShowRate > 10 ? 'text-red-700' : ''} sub={summary.cancellationRate === null ? 'Needs more history' : `Last 30 days · ${summary.cancellationRate}% cancelled`} />
        </div>

        {tab === 'timeline' && <div className="mt-6 grid gap-6 xl:grid-cols-4">
          <section className="card overflow-hidden xl:col-span-3">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3">
              <div className="flex flex-wrap items-center gap-3 text-xs text-slate-600">{LEGEND.map(([s, c]) => <span key={s} className="inline-flex items-center gap-1.5"><span className={`h-3 w-3 rounded ${c}`} />{s}</span>)}{isToday && <span className="inline-flex items-center gap-1.5"><span className="h-3 w-px bg-red-500" />Now</span>}</div>
              <label className="flex items-center gap-2 text-xs text-slate-600"><input type="checkbox" className="accent-brand-700" checked={showCancelled} onChange={(e) => setShowCancelled(e.target.checked)} />Show cancelled</label>
            </div>
            {tables.length ? <Timeline tables={tables} reservations={rows} settings={settings} date={date} nowMinutes={isToday ? settings.nowMinutes : null} showCancelled={showCancelled} onOpen={setDetail} onNew={openNew} />
              : <EmptyState title="No tables set up" text={canManage ? 'Open “Tables & hours” to add this outlet’s tables.' : 'Ask your manager to set up the tables.'} />}
          </section>
          <aside className="space-y-6">
            <section className="card">
              <div className="border-b border-slate-100 px-5 py-3"><h2 className="font-semibold">Next arrivals</h2></div>
              {summary.upcoming.length ? <ul className="divide-y divide-slate-100">{summary.upcoming.map((r) => <li key={r.id}><button className="flex w-full items-center justify-between gap-3 px-5 py-3 text-left hover:bg-slate-50" onClick={() => setDetail(r)}><span className="min-w-0"><span className="block truncate text-sm font-medium">{r.customer}</span><span className="block text-xs text-slate-500">{r.partySize} guests · {r.tableName}</span></span><span className="shrink-0 text-sm font-semibold text-brand-700">{r.time}</span></button></li>)}</ul>
                : <EmptyState title="No more arrivals" text={isToday ? 'Nothing else is booked for the rest of today.' : 'No confirmed bookings for this day.'} />}
            </section>
            <section className="card p-5">
              <h2 className="font-semibold">Busiest hours</h2><p className="text-xs text-slate-500">Bookings by start hour, last 30 days</p>
              {peak.hours.length ? <div className="mt-4 flex h-28 items-end gap-1" role="img" aria-label="Bookings by hour">{peak.hours.map((h) => <div key={h.hour} className="flex h-full flex-1 flex-col items-center justify-end gap-1" title={`${h.hour}:00 · ${h.bookings} bookings`}><div className="w-full rounded-t bg-brand-600/80" style={{ height: `calc(${(h.bookings / peak.max) * 100}% - 18px)`, minHeight: 2 }} /><span className="h-4 text-[10px] leading-4 text-slate-500">{h.hour}</span></div>)}</div> : <p className="mt-3 text-sm text-slate-500">Not enough history yet.</p>}
            </section>
          </aside>
        </div>}

        {tab === 'list' && <section className="card mt-6 overflow-hidden">
          {rows.length ? <div className="overflow-x-auto"><table className="w-full min-w-[820px]"><thead><tr><th className="th">Time</th><th className="th">Guest</th><th className="th">Party</th><th className="th">Table</th><th className="th">Phone</th><th className="th">Via</th><th className="th">Status</th><th className="th">Notes</th></tr></thead>
            <tbody className="divide-y divide-slate-100">{rows.map((r) => <tr key={r.id} className={`cursor-pointer hover:bg-slate-50/70 ${r.status === 'Cancelled' ? 'opacity-50' : ''}`} onClick={() => setDetail(r)}>
              <td className="td whitespace-nowrap font-semibold">{r.time}–{r.endTime}</td><td className="td font-medium text-slate-900">{r.customer}</td><td className="td"><span className="inline-flex items-center gap-1"><Users size={13} className="text-slate-400" />{r.partySize}</span></td>
              <td className="td">{r.tableName} <span className="text-xs text-slate-400">({r.tableCapacity})</span></td><td className="td text-slate-600">{r.phone}</td><td className="td text-slate-600">{r.source}</td><td className="td"><StatusBadge status={r.status} /></td><td className="td max-w-[200px] truncate text-slate-500">{r.notes || '—'}</td></tr>)}</tbody></table></div>
            : <EmptyState title="No reservations this day" text="Use “New reservation” to book a table." />}
        </section>}

        {tab === 'tables' && canManage && <div className="mt-6"><TablesPanel branchId={branchId} tables={tables} settings={settings} reload={load} /></div>}
      </>}

      {settings && <ReservationModal open={form.open} existing={form.existing} preset={form.preset} onClose={() => setForm({ open: false, existing: null, preset: null })} onSaved={afterSave} branchId={branchId} settings={settings} tables={tables} date={date} />}
      <ReservationDetail reservation={detail} onClose={() => setDetail(null)} onChanged={load} onEdit={(r) => { setDetail(null); setForm({ open: true, existing: r, preset: null }); }} />
    </>
  );
}
