import { useCallback, useEffect, useMemo, useState } from 'react';
import { BadgePercent, Clock, Lock, Pause, Pencil, Play, Plus, Receipt, Search, Trash2, Users } from 'lucide-react';
import { api } from '../api';
import { useAuth } from '../context/AuthContext';
import { useData } from '../context/DataContext';
import { useToast } from '../context/ToastContext';
import { fmtINR } from '../utils/format';
import ConfirmDialog from '../components/ui/ConfirmDialog';
import Modal from '../components/ui/Modal';
import OfferFormModal, { DAYS } from '../components/offers/OfferFormModal';
import { CardSkeleton, EmptyState, PageHeader } from '../components/ui/misc';

const FILTERS = ['All', 'Live', 'Scheduled', 'Paused', 'Expired'];
const STATE_STYLE = {
  Live: 'bg-emerald-50 text-emerald-700 ring-emerald-200', Scheduled: 'bg-sky-50 text-sky-700 ring-sky-200', Paused: 'bg-amber-50 text-amber-800 ring-amber-200',
  Expired: 'bg-slate-100 text-slate-600 ring-slate-200', Exhausted: 'bg-red-50 text-red-700 ring-red-200',
};
const dateText = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
const when = (iso) => new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });

function headline(o) {
  const main = o.type === 'Percent' ? `${o.value}% off` : `₹${o.value} off`;
  const extra = [o.type === 'Percent' && o.maxDiscount ? `up to ₹${o.maxDiscount}` : '', o.minOrder ? `min order ₹${o.minOrder}` : ''].filter(Boolean).join(' · ');
  return { main, extra };
}

function conditions(o) {
  const out = [];
  if (o.appliesTo === 'Category') out.push(`Only: ${o.targets.join(', ')}`);
  if (o.appliesTo === 'Items') out.push(`${o.targets.length} specific item${o.targets.length === 1 ? '' : 's'}`);
  if (o.orderTypes.length) out.push(o.orderTypes.join(' / '));
  if (o.days.length) out.push(o.days.length === 7 ? 'Every day' : [...o.days].sort().map((d) => DAYS[d]).join(', '));
  if (o.timeFrom) out.push(`${o.timeFrom}–${o.timeTo}`);
  if (o.perCustomerLimit) out.push(`${o.perCustomerLimit} per customer`);
  return out;
}

function Stat({ icon: Icon, label, value, sub, tone = 'bg-brand-50 text-brand-600' }) {
  return <div className="card p-5"><div className="flex items-center gap-3"><span className={`flex h-10 w-10 items-center justify-center rounded-xl ${tone}`}><Icon size={20} /></span><p className="text-sm text-slate-500">{label}</p></div><p className="mt-3 text-2xl font-bold tracking-tight text-slate-900">{value}</p><p className="mt-1 text-xs text-slate-500">{sub}</p></div>;
}

function Uses({ offer, onClose }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const { branches } = useData();
  useEffect(() => { if (offer) { setRows(null); setError(''); api(`/offers/${offer.id}/redemptions`).then(setRows).catch((e) => setError(e.message)); } }, [offer]);
  return (
    <Modal open={!!offer} onClose={onClose} size="md" title={`Recent uses of ${offer?.code || ''}`} subtitle="Customer phone numbers are masked" footer={<button className="btn-primary" onClick={onClose}>Close</button>}>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {!rows && !error && <p className="text-sm text-slate-500">Loading…</p>}
      {rows && (rows.length ? <div className="overflow-x-auto"><table className="w-full min-w-[480px]"><thead><tr><th className="th">Order</th><th className="th">Outlet</th><th className="th">Customer</th><th className="th">Discount</th><th className="th">When</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{rows.map((r) => <tr key={r.orderId} className={r.orderStatus === 'Cancelled' ? 'opacity-50' : ''}><td className="td font-medium">{r.orderId}{r.orderStatus === 'Cancelled' && <span className="ml-1 text-xs text-red-600">cancelled</span>}</td><td className="td">{branches.find((b) => b.id === r.branchId)?.short || r.branchId}</td><td className="td text-slate-600">{r.customer}</td><td className="td font-medium text-emerald-700">-{fmtINR(r.discount)}</td><td className="td whitespace-nowrap text-slate-500">{when(r.at)}</td></tr>)}</tbody></table></div>
        : <EmptyState title="Not used yet" text="Orders that use this offer will be listed here." />)}
    </Modal>
  );
}

export default function Offers() {
  const { roleKey } = useAuth();
  const { branches } = useData();
  const toast = useToast();
  const canCreate = roleKey === 'super_admin' || roleKey === 'franchise_owner';
  const [offers, setOffers] = useState(null);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState('All');
  const [q, setQ] = useState('');
  const [form, setForm] = useState({ open: false, offer: null });
  const [removing, setRemoving] = useState(null);
  const [uses, setUses] = useState(null);

  const load = useCallback(async () => { setError(''); try { setOffers(await api('/offers')); } catch (e) { setError(e.message || 'Could not load offers.'); setOffers([]); } }, []);
  useEffect(() => { load(); }, [load]);

  const counts = useMemo(() => Object.fromEntries(FILTERS.map((f) => [f, f === 'All' ? (offers || []).length : (offers || []).filter((o) => o.state === f).length])), [offers]);
  const shown = (offers || []).filter((o) => (filter === 'All' || o.state === filter) && `${o.code} ${o.name}`.toLowerCase().includes(q.toLowerCase()));
  const totals = useMemo(() => (offers || []).reduce((t, o) => ({ n: t.n + o.stats.redemptions, disc: t.disc + o.stats.discountGiven, net: t.net + o.stats.netSales }), { n: 0, disc: 0, net: 0 }), [offers]);
  const outletNames = (o) => o.branches.includes('all') ? 'All outlets' : o.branches.map((id) => branches.find((b) => b.id === id)?.short || id).join(', ');

  const togglePause = async (o) => {
    try { await api(`/offers/${o.id}/status`, { method: 'PATCH', body: JSON.stringify({ status: o.status === 'Paused' ? 'Active' : 'Paused' }) }); toast.success(o.status === 'Paused' ? `${o.code} resumed.` : `${o.code} paused. It can’t be used on new orders.`); await load(); }
    catch (e) { toast.error(e.message || 'Could not change the offer.'); }
  };
  const remove = async () => {
    try { await api(`/offers/${removing.id}`, { method: 'DELETE' }); toast.success(`${removing.code} deleted.`); await load(); }
    catch (e) { toast.error(e.message || 'Could not delete the offer.'); } finally { setRemoving(null); }
  };

  return (
    <>
      <PageHeader title="Offers & discounts" subtitle={canCreate ? 'Create promotions that staff apply at billing. The server calculates every discount.' : 'Offers valid at your outlet. Only owners and admins can create or change them.'}
        actions={canCreate && <button className="btn-primary" onClick={() => setForm({ open: true, offer: null })}><Plus size={16} /> New offer</button>} />
      {error && <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</div>}

      {!offers ? <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <CardSkeleton key={i} />)}</div> : <>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Stat icon={BadgePercent} label="Live offers" value={counts.Live} sub={`${counts.Scheduled} scheduled · ${counts.Paused} paused`} />
          <Stat icon={Users} tone="bg-sky-50 text-sky-600" label="Redemptions" value={totals.n.toLocaleString('en-IN')} sub="Cancelled orders excluded" />
          <Stat icon={Receipt} tone="bg-amber-50 text-amber-600" label="Discount given" value={fmtINR(totals.disc)} sub="Before GST" />
          <Stat icon={Clock} tone="bg-emerald-50 text-emerald-600" label="Sales from offer orders" value={fmtINR(totals.net)} sub={totals.n ? `Average ${fmtINR(totals.net / totals.n)} per order` : 'No redemptions yet'} />
        </div>

        <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex flex-wrap rounded-lg border border-slate-200 bg-white p-0.5" role="tablist" aria-label="Offer status">{FILTERS.map((f) => <button key={f} role="tab" aria-selected={filter === f} onClick={() => setFilter(f)} className={`rounded-md px-3 py-1.5 text-sm font-medium ${filter === f ? 'bg-brand-700 text-white shadow-sm' : 'text-slate-600 hover:bg-slate-50'}`}>{f} <span className={filter === f ? 'text-white/80' : 'text-slate-400'}>{counts[f]}</span></button>)}</div>
          <div className="relative"><Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" /><input aria-label="Search offers" className="input w-64 pl-9" placeholder="Search code or name" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        </div>

        {shown.length ? <div className="mt-4 grid gap-4 xl:grid-cols-2">{shown.map((o) => {
          const h = headline(o); const conds = conditions(o); const limited = o.usageLimit > 0;
          return (
            <article key={o.id} className={`card p-5 ${o.state === 'Expired' || o.state === 'Paused' ? 'opacity-90' : ''}`}>
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-md bg-slate-900 px-2 py-1 font-mono text-xs font-bold tracking-wide text-white">{o.code}</span>
                <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${STATE_STYLE[o.state]}`}>{o.state}</span>
                {!o.editable && <span className="ml-auto inline-flex items-center gap-1 text-xs text-slate-400" title="Only the creator’s role can change this offer"><Lock size={12} /> View only</span>}
              </div>
              <h3 className="mt-3 font-semibold text-slate-900">{o.name}</h3>
              <p className="mt-1 text-2xl font-bold tracking-tight text-brand-700">{h.main}{h.extra && <span className="ml-2 text-sm font-medium text-slate-500">{h.extra}</span>}</p>
              {o.description && <p className="mt-1 text-sm text-slate-600">{o.description}</p>}
              {conds.length > 0 && <div className="mt-3 flex flex-wrap gap-1.5">{conds.map((c) => <span key={c} className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-700">{c}</span>)}</div>}
              <p className="mt-3 text-xs text-slate-500">{dateText(o.startDate)} → {dateText(o.endDate)} · {outletNames(o)}</p>
              {limited && <div className="mt-3"><div className="flex justify-between text-xs text-slate-500"><span>Used {o.stats.redemptions} of {o.usageLimit}</span><span>{Math.min(100, Math.round((o.stats.redemptions / o.usageLimit) * 100))}%</span></div><div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100"><div className={`h-full rounded-full ${o.state === 'Exhausted' ? 'bg-red-500' : 'bg-brand-600'}`} style={{ width: `${Math.min(100, (o.stats.redemptions / o.usageLimit) * 100)}%` }} /></div></div>}
              <div className="mt-4 grid grid-cols-3 gap-3 rounded-lg bg-slate-50 p-3 text-center">
                <div><p className="text-lg font-bold">{o.stats.redemptions}</p><p className="text-xs text-slate-500">Uses</p></div>
                <div><p className="text-lg font-bold text-amber-700">{fmtINR(o.stats.discountGiven)}</p><p className="text-xs text-slate-500">Discount given</p></div>
                <div><p className="text-lg font-bold">{fmtINR(o.stats.netSales)}</p><p className="text-xs text-slate-500">Sales</p></div>
              </div>
              <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
                <button className="btn-ghost px-3 py-1.5 text-sm" onClick={() => setUses(o)}>Recent uses</button>
                {o.editable && <><button className="btn-ghost px-3 py-1.5 text-sm" onClick={() => setForm({ open: true, offer: o })}><Pencil size={14} /> Edit</button>
                  <button className="btn-ghost px-3 py-1.5 text-sm" onClick={() => togglePause(o)}>{o.status === 'Paused' ? <><Play size={14} /> Resume</> : <><Pause size={14} /> Pause</>}</button>
                  {o.stats.redemptions === 0 && <button className="icon-btn ml-auto hover:!text-red-600" aria-label={`Delete ${o.code}`} title="Delete (only possible before first use)" onClick={() => setRemoving(o)}><Trash2 size={16} /></button>}</>}
              </div>
            </article>
          );
        })}</div> : <div className="card mt-4"><EmptyState title={offers.length ? 'No offers match' : 'No offers yet'} text={offers.length ? 'Try another status or search.' : canCreate ? 'Create your first offer with “New offer”.' : 'There are no offers for your outlet right now.'} /></div>}
      </>}

      <OfferFormModal open={form.open} offer={form.offer} onClose={() => setForm({ open: false, offer: null })} onSaved={load} />
      <Uses offer={uses} onClose={() => setUses(null)} />
      <ConfirmDialog open={!!removing} title="Delete offer?" confirmText="Delete" message={`Delete ${removing?.code || ''}? Offers that have been used can’t be deleted; pause them instead.`} onConfirm={remove} onCancel={() => setRemoving(null)} />
    </>
  );
}
