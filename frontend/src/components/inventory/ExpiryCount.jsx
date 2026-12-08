import { useCallback, useEffect, useMemo, useState } from 'react';
import { Eye, PlayCircle, Plus, Trash2 } from 'lucide-react';
import { api } from '../../api';
import { useData } from '../../context/DataContext';
import { useToast } from '../../context/ToastContext';
import { usePagination, useScope } from '../../hooks';
import { fmtINR } from '../../utils/format';
import ConfirmDialog from '../ui/ConfirmDialog';
import Modal from '../ui/Modal';
import Pagination from '../ui/Pagination';
import StatusBadge from '../ui/StatusBadge';
import { EmptyState, Field } from '../ui/misc';

const qty = (n) => Number(n).toLocaleString('en-IN', { maximumFractionDigits: 3 });
const stamp = (iso) => iso ? new Date(iso).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '—';
const Banner = ({ message }) => message ? <div role="alert" className="m-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{message}</div> : null;

function useLoad(path) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try { setData(await api(path)); } catch (e) { setError(e.message || 'Could not load data.'); } finally { setLoading(false); }
  }, [path]);
  useEffect(() => { load(); }, [load]);
  return { data, error, loading, load };
}

export function ExpiryPanel({ onChanged }) {
  const { branches, refresh } = useData();
  const { scopeBranches } = useScope();
  const toast = useToast();
  const [days, setDays] = useState(7);
  const [branch, setBranch] = useState('All');
  const { data, error, loading, load } = useLoad(`/expiry?days=${days}${branch !== 'All' ? `&branchId=${branch}` : ''}`);
  const [target, setTarget] = useState(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const items = data?.items || [];
  const page = usePagination(items, 10);
  const branchName = (id) => branches.find((b) => b.id === id)?.short || id;
  const s = data?.summary;

  const writeOff = async () => {
    setBusy(true);
    try {
      const r = await api(`/expiry/${target.batchId}/write-off`, { method: 'POST', body: JSON.stringify({ note }) });
      toast.success(`Wrote off ${qty(r.quantity)} ${target.unit} of ${target.itemName} (${fmtINR(r.cost)}).`);
      setTarget(null); setNote(''); await Promise.all([load(), refresh()]); onChanged?.();
    } catch (e) { toast.error(e.message || 'Could not write off this lot.'); } finally { setBusy(false); }
  };

  return (
    <div className="card">
      <div className="grid gap-3 border-b border-slate-100 p-4 sm:grid-cols-2">
        <div className={`rounded-lg p-3 ${s?.expiredLots ? 'bg-red-50' : 'bg-slate-50'}`}><p className="text-xs text-slate-600">Already expired</p><p className={`mt-1 text-xl font-bold ${s?.expiredLots ? 'text-red-700' : ''}`}>{s?.expiredLots ?? '—'} lots<span className="text-xs font-normal text-slate-500"> · {fmtINR(s?.expiredValue || 0)} at cost</span></p></div>
        <div className={`rounded-lg p-3 ${s?.expiringLots ? 'bg-amber-50' : 'bg-slate-50'}`}><p className="text-xs text-slate-600">Expiring within {days} days</p><p className={`mt-1 text-xl font-bold ${s?.expiringLots ? 'text-amber-800' : ''}`}>{s?.expiringLots ?? '—'} lots<span className="text-xs font-normal text-slate-500"> · {fmtINR(s?.expiringValue || 0)} at cost</span></p></div>
      </div>
      <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 p-4">
        <select aria-label="Look-ahead window" className="input w-auto" value={days} onChange={(e) => setDays(Number(e.target.value))}>{[3, 7, 14, 30].map((n) => <option key={n} value={n}>Next {n} days</option>)}</select>
        <select aria-label="Outlet" className="input w-auto" value={branch} onChange={(e) => setBranch(e.target.value)}><option value="All">All outlets</option>{scopeBranches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
        <p className="text-xs text-slate-500">Only stock with an expiry date is tracked here. Enter the date when you receive a purchase. Stock is used from the earliest-expiring lot first.</p>
      </div>
      <Banner message={error} />
      {items.length ? <div className="overflow-x-auto"><table className="w-full min-w-[820px]">
        <thead><tr><th className="th">Item</th><th className="th">Outlet</th><th className="th">Quantity</th><th className="th">Expires</th><th className="th">Value at cost</th><th className="th">Status</th><th className="th">Action</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{page.slice.map((i) => <tr key={i.batchId} className="hover:bg-slate-50/70">
          <td className="td font-semibold text-slate-900">{i.itemName}</td><td className="td">{branchName(i.branchId)}</td><td className="td">{qty(i.quantity)} {i.unit}</td>
          <td className="td"><span className="whitespace-nowrap">{stamp(i.expiresOn)}</span><p className={`text-xs ${i.daysLeft < 0 ? 'text-red-700' : 'text-slate-500'}`}>{i.daysLeft < 0 ? `${-i.daysLeft} day${i.daysLeft === -1 ? '' : 's'} ago` : i.daysLeft === 0 ? 'today' : `in ${i.daysLeft} day${i.daysLeft === 1 ? '' : 's'}`}</p></td>
          <td className="td font-medium">{fmtINR(i.value)}</td>
          <td className="td"><span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${i.status === 'Expired' ? 'bg-red-50 text-red-700 ring-red-200' : 'bg-amber-50 text-amber-800 ring-amber-200'}`}>{i.status}</span></td>
          <td className="td"><button className="btn-ghost px-2.5 py-1.5 text-xs" onClick={() => { setNote(''); setTarget(i); }}><Trash2 size={13} /> Write off</button></td></tr>)}</tbody></table></div>
        : !loading && <EmptyState title="Nothing is close to expiry" text={`No dated stock expires within ${days} days.`} />}
      <Pagination {...page} onChange={page.setPage} />
      <Modal open={!!target} onClose={() => setTarget(null)} size="sm" title="Write off this lot?" subtitle={target ? `${qty(target.quantity)} ${target.unit} of ${target.itemName} · expires ${stamp(target.expiresOn)}` : ''}
        footer={<><button className="btn-ghost" onClick={() => setTarget(null)}>Cancel</button><button className="btn-primary" disabled={busy} onClick={writeOff}>{busy ? 'Writing off…' : 'Write off lot'}</button></>}>
        <p className="mb-3 text-sm text-slate-600">The whole lot is removed from stock and recorded as wastage ({target ? fmtINR(target.value) : ''} at cost).</p>
        <Field label="Note (optional)"><input className="input" maxLength={240} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Binned after morning check" /></Field>
      </Modal>
    </div>
  );
}

function CountSheet({ id, onClose, onChanged }) {
  const toast = useToast();
  const { data, error, loading, load } = useLoad(`/stock-counts/${id}`);
  const [values, setValues] = useState({});
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState('');
  const [confirm, setConfirm] = useState('');
  useEffect(() => { if (data) setValues(Object.fromEntries(data.lines.map((l) => [l.inventoryId, l.countedQty === null ? '' : String(l.countedQty)]))); }, [data]);
  const draft = data?.status === 'Draft';
  const lines = (data?.lines || []).filter((l) => l.itemName.toLowerCase().includes(query.toLowerCase()));
  const counted = Object.values(values).filter((v) => v !== '').length;
  const invalid = Object.values(values).some((v) => v !== '' && !(Number(v) >= 0));
  const payload = () => ({ lines: (data?.lines || []).map((l) => ({ inventoryId: l.inventoryId, countedQty: values[l.inventoryId] === '' || values[l.inventoryId] === undefined ? null : Number(values[l.inventoryId]) })) });

  const run = async (kind) => {
    if (invalid) return toast.error('Counted quantities must be zero or more.');
    setBusy(kind);
    try {
      if (kind === 'cancel') { await api(`/stock-counts/${id}/cancel`, { method: 'POST' }); toast.success('Stock count cancelled.'); onChanged(); onClose(); return; }
      await api(`/stock-counts/${id}/lines`, { method: 'PUT', body: JSON.stringify(payload()) });
      if (kind === 'save') { toast.success('Progress saved.'); await load(); }
      else {
        const r = await api(`/stock-counts/${id}/submit`, { method: 'POST' });
        toast.success(r.adjusted ? `Count submitted. ${r.adjusted} item${r.adjusted === 1 ? '' : 's'} adjusted.` : 'Count submitted. Everything matched.');
        onChanged(); await load();
      }
    } catch (e) { toast.error(e.message || 'Something went wrong.'); } finally { setBusy(''); setConfirm(''); }
  };

  const footer = draft
    ? <><span className="mr-auto self-center text-sm text-slate-600">{counted} of {data.lines.length} counted</span>
        <button className="btn-ghost" disabled={!!busy} onClick={() => setConfirm('cancel')}>Cancel count</button>
        <button className="btn-ghost" disabled={!!busy} onClick={() => run('save')}>{busy === 'save' ? 'Saving…' : 'Save progress'}</button>
        <button className="btn-primary" disabled={!!busy || !counted} onClick={() => setConfirm('submit')}>Submit count</button></>
    : <button className="btn-primary" onClick={onClose}>Close</button>;

  return (
    <Modal open onClose={onClose} size="lg" title={data ? `Stock count ${data.id}` : 'Stock count'} subtitle={data ? `${data.status}${data.note ? ` · ${data.note}` : ''}${draft ? ' · Count what is on the shelves. Quantities in the system are hidden until you submit.' : ` · submitted ${stamp(data.submittedAt)}`}` : ''} footer={footer}>
      <Banner message={error} />
      {loading && !data && <p className="text-sm text-slate-500">Loading…</p>}
      {data && !draft && data.status === 'Submitted' && <div className="mb-4 grid gap-3 sm:grid-cols-3">
        <div className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-500">Items counted</p><p className="mt-1 text-lg font-bold">{data.itemsCounted}<span className="text-xs font-normal text-slate-400"> · {data.itemsWithVariance} differed</span></p></div>
        <div className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-500">Stock lost (shrinkage)</p><p className={`mt-1 text-lg font-bold ${data.shrinkValue ? 'text-red-700' : ''}`}>{fmtINR(data.shrinkValue || 0)}</p></div>
        <div className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-500">Net variance</p><p className={`mt-1 text-lg font-bold ${data.varianceValue < 0 ? 'text-red-700' : 'text-emerald-700'}`}>{fmtINR(data.varianceValue || 0)}</p></div></div>}
      {data && <>
        {draft && <input className="input mb-3 max-w-xs" placeholder="Find an item" value={query} onChange={(e) => setQuery(e.target.value)} />}
        <div className="overflow-x-auto"><table className="w-full min-w-[520px]">
          <thead><tr><th className="th">Item</th>{!draft && <th className="th">System</th>}<th className="th">Counted</th>{!draft && <><th className="th">Variance</th><th className="th">Value</th></>}</tr></thead>
          <tbody className="divide-y divide-slate-100">{lines.map((l) => <tr key={l.inventoryId}>
            <td className="td font-medium text-slate-900">{l.itemName}</td>
            {!draft && <td className="td text-slate-600">{l.countedQty === null ? '—' : `${qty(l.systemQty)} ${l.unit}`}</td>}
            <td className="td">{draft ? <div className="flex items-center gap-2"><input aria-label={`Counted ${l.itemName}`} className="input w-28" type="number" min="0" step="0.01" inputMode="decimal" value={values[l.inventoryId] ?? ''} onChange={(e) => setValues({ ...values, [l.inventoryId]: e.target.value })} /><span className="text-xs text-slate-500">{l.unit}</span></div> : l.countedQty === null ? <span className="text-xs text-slate-400">Not counted</span> : `${qty(l.countedQty)} ${l.unit}`}</td>
            {!draft && <><td className={`td font-semibold ${l.variance < 0 ? 'text-red-700' : l.variance > 0 ? 'text-emerald-700' : 'text-slate-400'}`}>{l.variance === null ? '—' : `${l.variance > 0 ? '+' : ''}${qty(l.variance)}`}</td><td className={`td ${l.varianceValue < 0 ? 'text-red-700' : ''}`}>{l.varianceValue === null ? '—' : fmtINR(l.varianceValue)}</td></>}</tr>)}</tbody></table></div>
      </>}
      <ConfirmDialog open={confirm === 'submit'} title="Submit this count?" confirmText="Submit count" message={`Stock levels will be set to your ${counted} counted quantities and every difference recorded as a variance. ${data && counted < data.lines.length ? `${data.lines.length - counted} uncounted items stay unchanged. ` : ''}This can’t be undone.`} onConfirm={() => run('submit')} onCancel={() => setConfirm('')} />
      <ConfirmDialog open={confirm === 'cancel'} title="Cancel this count?" confirmText="Cancel count" message="Your entered quantities will be discarded and no stock will change." onConfirm={() => run('cancel')} onCancel={() => setConfirm('')} />
    </Modal>
  );
}

export function StockCountPanel({ onChanged }) {
  const { branches } = useData();
  const { scopeBranches } = useScope();
  const toast = useToast();
  const { data, error, load } = useLoad('/stock-counts');
  const [form, setForm] = useState(null);
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const counts = data || [];
  const page = usePagination(counts, 8);
  const branchName = (id) => branches.find((b) => b.id === id)?.short || id;
  const inProgress = useMemo(() => new Set(counts.filter((c) => c.status === 'Draft').map((c) => c.branchId)), [counts]);

  const start = async () => {
    setBusy(true);
    try { const r = await api('/stock-counts', { method: 'POST', body: JSON.stringify({ branchId: form.branchId, note: form.note }) }); setForm(null); await load(); setOpen(r.id); }
    catch (e) { toast.error(e.message || 'Could not start the count.'); } finally { setBusy(false); }
  };
  const changed = async () => { await load(); onChanged?.(); };

  return (
    <div className="card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-4">
        <p className="max-w-2xl text-sm text-slate-600">Count what is physically on the shelves. When you submit, the system corrects stock and records the difference as a variance, which helps you spot theft, over-portioning and unrecorded waste.</p>
        <button className="btn-primary" onClick={() => setForm({ branchId: scopeBranches.find((b) => !inProgress.has(b.id))?.id || scopeBranches[0]?.id || '', note: '' })}><Plus size={16} /> Start count</button>
      </div>
      <Banner message={error} />
      {counts.length ? <div className="overflow-x-auto"><table className="w-full min-w-[820px]">
        <thead><tr><th className="th">Count</th><th className="th">Outlet</th><th className="th">Started</th><th className="th">Status</th><th className="th">Counted</th><th className="th">Shrinkage</th><th className="th">Net variance</th><th className="th">Action</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{page.slice.map((c) => <tr key={c.id} className="hover:bg-slate-50/70">
          <td className="td"><span className="font-semibold text-slate-900">{c.id}</span>{c.note && <p className="text-xs text-slate-500">{c.note}</p>}</td><td className="td">{branchName(c.branchId)}</td><td className="td whitespace-nowrap text-slate-600">{stamp(c.createdAt)}</td>
          <td className="td"><StatusBadge status={c.status === 'Draft' ? 'In progress' : c.status} /></td><td className="td">{c.itemsCounted} / {c.itemsTotal}</td>
          <td className={`td ${c.shrinkValue ? 'font-medium text-red-700' : 'text-slate-400'}`}>{c.shrinkValue === null ? '—' : fmtINR(c.shrinkValue)}</td>
          <td className={`td ${c.varianceValue < 0 ? 'text-red-700' : ''}`}>{c.varianceValue === null ? '—' : fmtINR(c.varianceValue)}</td>
          <td className="td">{c.status === 'Cancelled' ? <span className="text-xs text-slate-400">—</span> : <button className="btn-ghost px-2.5 py-1.5 text-xs" onClick={() => setOpen(c.id)}>{c.status === 'Draft' ? <><PlayCircle size={13} /> Continue</> : <><Eye size={13} /> View</>}</button>}</td></tr>)}</tbody></table></div>
        : <EmptyState title="No stock counts yet" text="Start a count to compare the shelves with the system." />}
      <Pagination {...page} onChange={page.setPage} />
      <Modal open={!!form} onClose={() => setForm(null)} size="sm" title="Start a stock count" subtitle="Lists every item at the outlet for you to count"
        footer={<><button className="btn-ghost" onClick={() => setForm(null)}>Cancel</button><button className="btn-primary" disabled={busy || !form?.branchId} onClick={start}>{busy ? 'Starting…' : 'Start count'}</button></>}>
        {form && <div className="grid gap-4">
          <Field label="Outlet" error={inProgress.has(form.branchId) ? 'A count is already in progress here. Continue it from the list.' : ''}><select className="input" value={form.branchId} onChange={(e) => setForm({ ...form, branchId: e.target.value })}>{scopeBranches.map((b) => <option key={b.id} value={b.id}>{b.name}{inProgress.has(b.id) ? ' (in progress)' : ''}</option>)}</select></Field>
          <Field label="Note (optional)"><input className="input" maxLength={240} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} placeholder="e.g. Month-end count" /></Field>
        </div>}
      </Modal>
      {open && <CountSheet id={open} onClose={() => setOpen(null)} onChanged={changed} />}
    </div>
  );
}
