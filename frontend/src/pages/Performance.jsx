import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, ArrowDownRight, ArrowUpRight, Boxes, IndianRupee, MessageSquareWarning, Receipt, RefreshCw, ShoppingBag, Star, Target, TrendingUp } from 'lucide-react';
import { Bar, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { api } from '../api';
import { useAuth } from '../context/AuthContext';
import { useData } from '../context/DataContext';
import { useToast } from '../context/ToastContext';
import { useScope } from '../hooks';
import { fmtINR, fmtShort } from '../utils/format';
import Modal from '../components/ui/Modal';
import StatusBadge from '../components/ui/StatusBadge';
import { CardSkeleton, EmptyState, Field, PageHeader } from '../components/ui/misc';

const PERIODS = [['daily', 'Daily', 'Last 7 days'], ['weekly', 'Weekly', 'Last 8 weeks'], ['monthly', 'Monthly', 'Last 6 months']];
const tip = { borderRadius: 12, border: '1px solid #e5e9e1', fontSize: 12 };
const INK = '#2f6243', SAND = '#bd9144', PLUM = '#7d729d';

function Delta({ value, invert = false, compact = false }) {
  if (value === null || value === undefined) return <span className="text-xs text-slate-400">no prior data</span>;
  const good = invert ? value <= 0 : value >= 0;
  const Icon = value >= 0 ? ArrowUpRight : ArrowDownRight;
  return <span className={`inline-flex items-center gap-0.5 text-xs font-semibold ${good ? 'text-emerald-700' : 'text-red-700'}`}><Icon size={13} />{Math.abs(value)}%{!compact && <span className="ml-1 font-normal text-slate-400">vs previous period</span>}</span>;
}

function Kpi({ icon: Icon, label, value, delta, invert, hint, tone = 'bg-brand-50 text-brand-600' }) {
  return (
    <div className="card p-5">
      <div className="flex items-center gap-3"><span className={`flex h-10 w-10 items-center justify-center rounded-xl ${tone}`}><Icon size={20} /></span><p className="text-sm text-slate-500">{label}</p></div>
      <p className="mt-3 text-2xl font-bold tracking-tight text-slate-900">{value}</p>
      <div className="mt-1 min-h-[1.1rem]">{delta !== undefined ? <Delta value={delta} invert={invert} /> : <span className="text-xs text-slate-400">{hint}</span>}</div>
    </div>
  );
}

function ProgressBar({ value, tone = 'bg-brand-600', marker }) {
  const width = Math.max(0, Math.min(100, value || 0));
  return (
    <div className="relative h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
      <div className={`h-full rounded-full ${tone}`} style={{ width: `${width}%` }} />
      {marker !== undefined && <span className="absolute top-0 h-full w-0.5 bg-slate-500/60" style={{ left: `${Math.min(100, marker)}%` }} title="Expected pace" />}
    </div>
  );
}

function TargetsModal({ open, onClose, branches, month, onSaved }) {
  const toast = useToast();
  const [rows, setRows] = useState({});
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    api(`/targets?month=${month}`).then((list) => {
      const next = {};
      branches.forEach((b) => { const t = list.find((x) => x.branchId === b.id); next[b.id] = { revenueTarget: String(t?.revenueTarget ?? ''), expenseBudget: String(t?.expenseBudget ?? '') }; });
      setRows(next);
    }).catch((e) => toast.error(e.message));
  }, [open, month]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = async () => {
    setBusy(true);
    try {
      for (const b of branches) {
        const row = rows[b.id];
        if (!row || row.revenueTarget === '') continue;
        await api(`/targets/${b.id}/${month}`, { method: 'PUT', body: JSON.stringify({ revenueTarget: Number(row.revenueTarget), expenseBudget: Number(row.expenseBudget || 0) }) });
      }
      toast.success('Monthly targets saved.'); onSaved(); onClose();
    } catch (e) { toast.error(e.message || 'Could not save targets.'); } finally { setBusy(false); }
  };
  return (
    <Modal open={open} onClose={onClose} size="md" title={`Targets for ${month}`} subtitle="Net sales target and expense budget per outlet (₹)"
      footer={<><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save targets'}</button></>}>
      <div className="space-y-3">
        {branches.map((b) => (
          <div key={b.id} className="grid items-end gap-3 sm:grid-cols-[1fr_1fr_1fr]">
            <p className="pb-2 text-sm font-semibold text-slate-800">{b.short || b.name}</p>
            <Field label="Net sales target"><input className="input" type="number" min="0" value={rows[b.id]?.revenueTarget ?? ''} onChange={(e) => setRows({ ...rows, [b.id]: { ...rows[b.id], revenueTarget: e.target.value } })} /></Field>
            <Field label="Expense budget"><input className="input" type="number" min="0" value={rows[b.id]?.expenseBudget ?? ''} onChange={(e) => setRows({ ...rows, [b.id]: { ...rows[b.id], expenseBudget: e.target.value } })} /></Field>
          </div>
        ))}
        <p className="text-xs text-slate-500">Leave the net sales target blank to skip an outlet.</p>
      </div>
    </Modal>
  );
}

export default function Performance() {
  const { roleKey } = useAuth();
  const { refresh } = useData();
  const { scopeBranches } = useScope();
  const toast = useToast();
  const [period, setPeriod] = useState('daily');
  const [branchId, setBranchId] = useState('all');
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [targetsOpen, setTargetsOpen] = useState(false);
  const canSetTargets = roleKey === 'super_admin' || roleKey === 'franchise_owner';

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try { setData(await api(`/analytics/performance?range=${period}${branchId !== 'all' ? `&branchId=${branchId}` : ''}`)); }
    catch (e) { setError(e.message || 'Could not load performance data.'); }
    finally { setLoading(false); }
  }, [period, branchId]);
  useEffect(() => { load(); }, [load]);

  const reload = async () => { await Promise.all([load(), refresh()]); toast.info('Performance data refreshed.'); };
  const k = data?.kpis;
  const periodLabel = PERIODS.find(([key]) => key === period)?.[2];
  const maxSales = useMemo(() => Math.max(1, ...(data?.branches || []).map((b) => b.netSales)), [data]);
  const maxExpense = useMemo(() => Math.max(1, ...(data?.expenseBreakdown || []).map((c) => c.amount)), [data]);
  const maxUnits = useMemo(() => Math.max(1, ...(data?.topItems || []).map((i) => i.units)), [data]);
  const t = data?.targets;
  const expected = useMemo(() => {
    if (!data?.to) return undefined; // same UTC date the server used for pacing
    const [y, m, d] = data.to.split('-').map(Number);
    return Math.round((d / new Date(y, m, 0).getDate()) * 100);
  }, [data]);

  return (
    <>
      <PageHeader title="Performance dashboard" subtitle="Net sales, expenses, profit and targets across your outlets"
        actions={<>
          {scopeBranches.length > 1 && <select aria-label="Outlet" className="input w-auto" value={branchId} onChange={(e) => setBranchId(e.target.value)}><option value="all">All permitted outlets</option>{scopeBranches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>}
          <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5" role="tablist" aria-label="Period">
            {PERIODS.map(([key, label]) => <button key={key} role="tab" aria-selected={period === key} onClick={() => setPeriod(key)} className={`rounded-md px-3 py-1.5 text-sm font-medium transition ${period === key ? 'bg-brand-700 text-white shadow-sm' : 'text-slate-600 hover:bg-slate-50'}`}>{label}</button>)}
          </div>
          <button className="btn-ghost" onClick={reload} disabled={loading}><RefreshCw size={15} className={loading ? 'animate-spin' : ''} /> Refresh</button>
        </>} />

      {error && <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</div>}

      {loading && !data ? <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <CardSkeleton key={i} />)}</div> : data && <>
        <p className="mb-3 text-xs text-slate-500">{periodLabel} · {data.from} to {data.to} · Net sales exclude GST and cancelled orders; expenses include stock purchases once received.{period !== 'monthly' && ' Rent, payroll and utilities are booked on the day they are paid, so profit and margin over short periods can look better or worse than reality. Use Monthly for margins.'}</p>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Kpi icon={IndianRupee} label="Net sales" value={fmtINR(k.netSales)} delta={k.delta.netSales} />
          <Kpi icon={Receipt} tone="bg-amber-50 text-amber-600" label="Expenses" value={fmtINR(k.expenses)} delta={k.delta.expenses} invert />
          <Kpi icon={TrendingUp} tone={k.profit >= 0 ? 'bg-emerald-50 text-emerald-600' : 'bg-red-50 text-red-600'} label={`Profit${k.margin !== null ? ` · ${k.margin}% margin` : ''}`} value={fmtINR(k.profit)} delta={k.delta.profit} />
          <Kpi icon={ShoppingBag} tone="bg-sky-50 text-sky-600" label="Orders" value={k.orders.toLocaleString('en-IN')} delta={k.delta.orders} hint={`Avg order ${fmtINR(k.avgOrderValue)}`} />
        </div>

        {k.discounts > 0 && <p className="mt-3 text-sm text-slate-600">Discounts given in this period: <b className="text-slate-900">{fmtINR(k.discounts)}</b> ({Math.round((k.discounts / (k.netSales + k.discounts)) * 100)}% of sales before discounts). Net sales above are after discounts. <Link to="/offers" className="font-semibold text-brand-700 hover:underline">See offers</Link></p>}
        <div className="mt-6 grid gap-6 xl:grid-cols-3">
          <section className="card xl:col-span-2">
            <div className="border-b border-slate-100 px-5 py-4"><h2 className="font-semibold">Sales, expenses and profit</h2><p className="text-xs text-slate-500">{periodLabel}</p></div>
            <div className="h-80 p-4">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={data.series} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#eef1ec" vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 11, fill: '#64748b' }} axisLine={false} tickLine={false} />
                  <YAxis tickFormatter={fmtShort} tick={{ fontSize: 11, fill: '#64748b' }} axisLine={false} tickLine={false} width={56} />
                  <Tooltip contentStyle={tip} formatter={(v, name) => [fmtINR(v), name]} />
                  <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} />
                  <Bar dataKey="netSales" name="Net sales" fill={INK} radius={[4, 4, 0, 0]} maxBarSize={28} />
                  <Bar dataKey="expenses" name="Expenses" fill={SAND} radius={[4, 4, 0, 0]} maxBarSize={28} />
                  <Line dataKey="profit" name="Profit" stroke={PLUM} strokeWidth={2.5} dot={{ r: 3 }} type="monotone" />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </section>

          <section className="card p-5">
            <div className="flex items-start justify-between gap-2"><div><h2 className="font-semibold">Monthly target</h2><p className="text-xs text-slate-500">{t ? `${t.month} · ${t.branchesWithTargets} outlet${t.branchesWithTargets === 1 ? '' : 's'}` : 'This month'}</p></div>
              {canSetTargets && <button className="btn-ghost px-2.5 py-1.5 text-xs" onClick={() => setTargetsOpen(true)}><Target size={14} /> Set targets</button>}</div>
            {t ? <div className="mt-4">
              <div className="flex items-end justify-between"><p className="text-2xl font-bold">{t.achievement ?? 0}%</p><StatusBadge status={t.pace === 'ahead' ? 'ahead' : 'behind'} /></div>
              <p className="mt-1 text-xs text-slate-500">{fmtINR(t.mtdNetSales)} of {fmtINR(t.revenueTarget)} net sales target</p>
              <div className="mt-3"><ProgressBar value={t.achievement} marker={expected} tone={t.pace === 'ahead' ? 'bg-emerald-500' : 'bg-amber-500'} /></div>
              <p className="mt-2 text-xs text-slate-500">Marker shows where you should be today. Projected month-end: <b className="text-slate-700">{fmtINR(t.projected)}</b> · {t.daysLeft} days left.</p>
              {t.expenseBudget > 0 && <div className="mt-5"><div className="flex justify-between text-xs"><span className="font-medium text-slate-600">Expense budget used</span><span className="text-slate-500">{fmtINR(t.mtdExpenses)} / {fmtINR(t.expenseBudget)}</span></div>
                <div className="mt-1.5"><ProgressBar value={(t.mtdExpenses / t.expenseBudget) * 100} marker={expected} tone={t.mtdExpenses > t.expenseBudget ? 'bg-red-500' : 'bg-sky-500'} /></div></div>}
            </div> : <EmptyState title="No target set" text={canSetTargets ? 'Use “Set targets” to add this month’s goals.' : 'Ask the franchise owner to set this month’s targets.'} />}
            <div className="mt-5 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4">
              <Link to="/supply?tab=feedback" className="rounded-lg bg-slate-50 p-3 hover:bg-slate-100"><p className="flex items-center gap-1.5 text-xs text-slate-500"><Star size={13} /> Avg rating</p><p className="mt-1 text-lg font-bold">{k.avgRating ?? '—'}<span className="text-xs font-normal text-slate-400"> / 5</span></p></Link>
              <Link to="/supply?tab=feedback" className="rounded-lg bg-slate-50 p-3 hover:bg-slate-100"><p className="flex items-center gap-1.5 text-xs text-slate-500"><MessageSquareWarning size={13} /> Open complaints</p><p className={`mt-1 text-lg font-bold ${k.openComplaints ? 'text-red-700' : ''}`}>{k.openComplaints}</p></Link>
            </div>
          </section>
        </div>

        <section className="card mt-6 overflow-hidden">
          <div className="border-b border-slate-100 px-5 py-4"><h2 className="font-semibold">Outlet comparison</h2><p className="text-xs text-slate-500">{periodLabel} · sorted by net sales</p></div>
          {data.branches.length ? <div className="overflow-x-auto"><table className="w-full min-w-[980px]">
            <thead><tr><th className="th">Outlet</th><th className="th">Net sales</th><th className="th" title="Net sales change versus the previous period of equal length">Sales trend</th><th className="th">Expenses</th><th className="th">Profit</th><th className="th">Margin</th><th className="th">Orders</th><th className="th">Avg order</th><th className="th">Rating</th><th className="th">Target (MTD)</th><th className="th">Low stock</th></tr></thead>
            <tbody className="divide-y divide-slate-100">{data.branches.map((b) => <tr key={b.id} className="hover:bg-slate-50/70">
              <td className="td font-semibold text-slate-900">{b.short}</td>
              <td className="td"><div className="min-w-[130px]"><span className="font-medium">{fmtINR(b.netSales)}</span><div className="mt-1 h-1.5 rounded-full bg-slate-100"><div className="h-full rounded-full bg-brand-600" style={{ width: `${(b.netSales / maxSales) * 100}%` }} /></div></div></td>
              <td className="td"><Delta value={b.salesDelta} compact /></td>
              <td className="td">{fmtINR(b.expenses)}</td>
              <td className={`td font-medium ${b.profit < 0 ? 'text-red-700' : 'text-emerald-700'}`}>{fmtINR(b.profit)}</td>
              <td className="td text-slate-600">{b.margin !== null ? `${b.margin}%` : '—'}</td>
              <td className="td">{b.orders}</td><td className="td">{fmtINR(b.avgOrderValue)}</td>
              <td className="td">{b.rating ? `${Number(b.rating).toFixed(1)} ★` : '—'}</td>
              <td className="td">{b.target ? <div className="min-w-[110px]"><div className="flex items-center justify-between text-xs"><span className="font-medium">{b.target.achievement}%</span><StatusBadge status={b.target.pace === 'ahead' ? 'ahead' : 'behind'} /></div><div className="mt-1"><ProgressBar value={b.target.achievement} marker={expected} tone={b.target.pace === 'ahead' ? 'bg-emerald-500' : 'bg-amber-500'} /></div></div> : <span className="text-xs text-slate-400">No target</span>}</td>
              <td className="td">{b.lowStockCount ? <Link to="/inventory" className="rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-800 ring-1 ring-inset ring-amber-200">{b.lowStockCount} item{b.lowStockCount === 1 ? '' : 's'}</Link> : <span className="text-xs text-slate-400">None</span>}</td>
            </tr>)}</tbody></table></div> : <EmptyState title="No outlet data" text="There are no sales or expenses in this period." />}
        </section>

        <div className="mt-6 grid gap-6 lg:grid-cols-3">
          <section className="card">
            <div className="border-b border-slate-100 px-5 py-4"><h2 className="font-semibold">Top-selling items</h2><p className="text-xs text-slate-500">By units sold · {periodLabel}</p></div>
            {data.topItems.length ? <ul className="space-y-3 p-5">{data.topItems.map((item, i) => <li key={item.id}>
              <div className="flex items-center justify-between gap-2 text-sm"><span className="truncate font-medium"><span className="mr-2 text-slate-400">{i + 1}</span>{item.emoji} {item.name}</span><span className="shrink-0 text-xs text-slate-500">{item.units} sold · {fmtShort(item.netSales)}</span></div>
              <div className="mt-1.5"><ProgressBar value={(item.units / maxUnits) * 100} /></div></li>)}</ul> : <EmptyState title="No sales yet" text="Completed orders will appear here." />}
          </section>

          <section className="card">
            <div className="border-b border-slate-100 px-5 py-4"><h2 className="font-semibold">Where the money goes</h2><p className="text-xs text-slate-500">Expenses by category · {periodLabel}</p></div>
            {data.expenseBreakdown.length ? <ul className="space-y-3 p-5">{data.expenseBreakdown.map((c) => <li key={c.category}>
              <div className="flex justify-between text-sm"><span className="font-medium">{c.category}</span><span className="text-xs text-slate-500">{fmtINR(c.amount)} · {k.expenses ? Math.round((c.amount / k.expenses) * 100) : 0}%</span></div>
              <div className="mt-1.5"><ProgressBar value={(c.amount / maxExpense) * 100} tone="bg-amber-500" /></div></li>)}</ul> : <EmptyState title="No expenses" text="Nothing was recorded in this period." />}
          </section>

          <section className="card">
            <div className="flex items-start justify-between border-b border-slate-100 px-5 py-4"><div><h2 className="font-semibold">Low-stock alerts</h2><p className="text-xs text-slate-500">{k.lowStockCount} item{k.lowStockCount === 1 ? '' : 's'} at or below minimum</p></div><Link to="/inventory" className="text-xs font-semibold text-brand-700 hover:underline">Open inventory</Link></div>
            {data.lowStock.length ? <ul className="divide-y divide-slate-100">{data.lowStock.map((i) => <li key={i.id} className="flex items-center justify-between gap-3 px-5 py-3">
              <div className="min-w-0"><p className="flex items-center gap-1.5 truncate text-sm font-medium">{i.status === 'Out of stock' && <AlertTriangle size={14} className="shrink-0 text-red-600" />}{i.name}</p><p className="text-xs text-slate-500">{i.branch} · {i.quantity} / min {i.minimum} {i.unit}</p></div>
              <StatusBadge status={i.status} /></li>)}</ul> : <EmptyState title="Stock levels are healthy" text="Nothing is below its minimum level." />}
            {k.lowStockCount > 0 && <div className="border-t border-slate-100 px-5 py-3"><Link to="/monitoring" className="text-xs font-semibold text-brand-700 hover:underline"><Boxes size={13} className="mr-1 inline" />See reorder suggestions</Link></div>}
          </section>
        </div>
        <section className="card mt-6">
          <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 px-5 py-4"><div><h2 className="font-semibold">Stock risk</h2><p className="text-xs text-slate-500">Expiry in the next 7 days · stock-count shrinkage in {periodLabel?.toLowerCase()}</p></div>
            <Link to="/inventory?tab=expiry" className="text-xs font-semibold text-brand-700 hover:underline">Open expiry list</Link></div>
          <div className="grid gap-4 p-5 lg:grid-cols-3">
            <div className="grid gap-3 sm:grid-cols-3 lg:col-span-1 lg:grid-cols-1">
              <div className={`rounded-lg p-3 ${data.expiry.expiredLots ? 'bg-red-50' : 'bg-slate-50'}`}><p className="text-xs text-slate-600">Expired, still in stock</p><p className={`mt-1 text-lg font-bold ${data.expiry.expiredLots ? 'text-red-700' : ''}`}>{data.expiry.expiredLots} lots <span className="text-xs font-normal text-slate-500">· {fmtINR(data.expiry.expiredValue)}</span></p></div>
              <div className={`rounded-lg p-3 ${data.expiry.expiringLots ? 'bg-amber-50' : 'bg-slate-50'}`}><p className="text-xs text-slate-600">Expiring within 7 days</p><p className={`mt-1 text-lg font-bold ${data.expiry.expiringLots ? 'text-amber-800' : ''}`}>{data.expiry.expiringLots} lots <span className="text-xs font-normal text-slate-500">· {fmtINR(data.expiry.expiringValue)}</span></p></div>
              <Link to="/inventory?tab=count" className="rounded-lg bg-slate-50 p-3 hover:bg-slate-100"><p className="text-xs text-slate-600">Shrinkage found by stock counts</p><p className={`mt-1 text-lg font-bold ${data.stocktake.shrinkValue ? 'text-red-700' : ''}`}>{fmtINR(data.stocktake.shrinkValue)} <span className="text-xs font-normal text-slate-500">· {data.stocktake.counts} count{data.stocktake.counts === 1 ? '' : 's'}</span></p></Link>
            </div>
            <div className="lg:col-span-2">{data.expiry.items.length ? <ul className="divide-y divide-slate-100 rounded-lg border border-slate-100">{data.expiry.items.map((i) => <li key={i.batchId} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
              <div className="min-w-0"><p className="truncate font-medium">{i.itemName}</p><p className="text-xs text-slate-500">{scopeBranches.find((b) => b.id === i.branchId)?.short || i.branchId} · {i.quantity} {i.unit} · {fmtINR(i.value)}</p></div>
              <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${i.status === 'Expired' ? 'bg-red-50 text-red-700 ring-red-200' : 'bg-amber-50 text-amber-800 ring-amber-200'}`}>{i.daysLeft < 0 ? `Expired ${-i.daysLeft}d ago` : i.daysLeft === 0 ? 'Expires today' : `${i.daysLeft}d left`}</span></li>)}</ul> : <EmptyState title="No expiry risk" text="No dated stock expires in the next 7 days." />}</div>
          </div>
        </section>
      </>}
      {canSetTargets && data && <TargetsModal open={targetsOpen} onClose={() => setTargetsOpen(false)} branches={scopeBranches.filter((b) => b.status !== 'Inactive')} month={data.to.slice(0, 7)} onSaved={load} />}
    </>
  );
}
