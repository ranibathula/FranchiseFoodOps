import { useCallback, useEffect, useMemo, useState } from 'react';
import { ArrowRightLeft, Plus, Trash2 } from 'lucide-react';
import { api } from '../../api';
import { useAuth } from '../../context/AuthContext';
import { useData } from '../../context/DataContext';
import { useToast } from '../../context/ToastContext';
import { usePagination, useScope } from '../../hooks';
import { fmtINR } from '../../utils/format';
import Modal from '../ui/Modal';
import Pagination from '../ui/Pagination';
import { EmptyState, Field } from '../ui/misc';

const WASTE_REASONS = ['Expired', 'Spoiled', 'Spilled or dropped', 'Preparation waste', 'Damaged packaging', 'Other'];
const when = (iso) => new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
const qty = (n) => Number(n).toLocaleString('en-IN', { maximumFractionDigits: 2 });

function useRecords(path) {
  const [records, setRecords] = useState([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try { setRecords(await api(path)); } catch (e) { setError(e.message || 'Could not load records.'); } finally { setLoading(false); }
  }, [path]);
  useEffect(() => { load(); }, [load]);
  return { records, error, loading, load };
}

const ErrorBanner = ({ message }) => message ? <div role="alert" className="m-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{message}</div> : null;

export function LedgerPanel() {
  const { branches } = useData();
  const { scopeBranches } = useScope();
  const [branch, setBranch] = useState('All');
  const [query, setQuery] = useState('');
  const { records, error, loading } = useRecords(`/stock-movements?limit=500${branch !== 'All' ? `&branchId=${branch}` : ''}`);
  const filtered = records.filter((m) => `${m.itemName} ${m.reason} ${m.referenceId || ''}`.toLowerCase().includes(query.toLowerCase()));
  const page = usePagination(filtered, 10);
  const branchName = (id) => branches.find((b) => b.id === id)?.short || id;
  return (
    <div className="card">
      <div className="grid gap-3 border-b border-slate-100 p-4 md:grid-cols-3">
        <input className="input" placeholder="Search item, reason or reference" value={query} onChange={(e) => setQuery(e.target.value)} />
        <select className="input" value={branch} onChange={(e) => setBranch(e.target.value)}><option value="All">All outlets</option>{scopeBranches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
        <p className="flex items-center justify-end text-xs text-slate-500">{loading ? 'Loading…' : `${filtered.length} stock movements`}</p>
      </div>
      <ErrorBanner message={error} />
      {filtered.length ? <div className="overflow-x-auto"><table className="w-full min-w-[760px]">
        <thead><tr><th className="th">When</th><th className="th">Item</th><th className="th">Outlet</th><th className="th">Change</th><th className="th">Reason</th><th className="th">Reference</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{page.slice.map((m) => <tr key={m.id} className="hover:bg-slate-50/70">
          <td className="td whitespace-nowrap text-slate-600">{when(m.createdAt)}</td><td className="td font-semibold text-slate-900">{m.itemName}</td><td className="td text-slate-600">{branchName(m.branchId)}</td>
          <td className={`td font-semibold ${m.delta < 0 ? 'text-red-700' : 'text-emerald-700'}`}>{m.delta > 0 ? '+' : ''}{qty(m.delta)} <span className="text-xs font-normal text-slate-500">{m.unit}</span></td>
          <td className="td">{m.reason}</td><td className="td text-xs text-slate-500">{m.referenceId || '—'}</td></tr>)}</tbody></table></div>
        : !loading && <EmptyState title="No stock movements" text="Orders, purchases, wastage and transfers will appear here." />}
      <Pagination {...page} onChange={page.setPage} />
    </div>
  );
}

export function TransfersPanel() {
  const { roleKey } = useAuth();
  const { inventory, refresh } = useData();
  const { scopeBranches, ids } = useScope();
  const toast = useToast();
  const { records, error, load } = useRecords('/stock-transfers');
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const canTransfer = roleKey === 'super_admin' || roleKey === 'franchise_owner';
  const sources = useMemo(() => inventory.filter((i) => ids.includes(i.branchId) && i.quantity > 0).sort((a, b) => a.name.localeCompare(b.name)), [inventory, ids]);
  const source = sources.find((i) => i.id === form?.fromInventoryId);
  const page = usePagination(records, 10);

  const submit = async () => {
    if (!source || !form.toBranchId || !(Number(form.quantity) > 0)) { toast.error('Choose an item, destination outlet and a quantity above zero.'); return; }
    if (Number(form.quantity) > source.quantity) { toast.error(`Only ${source.quantity} ${source.unit} is available.`); return; }
    setBusy(true);
    try {
      await api('/stock-transfers', { method: 'POST', body: JSON.stringify({ fromInventoryId: source.id, toBranchId: form.toBranchId, quantity: Number(form.quantity), note: form.note }) });
      toast.success('Stock transferred.'); setForm(null); await Promise.all([load(), refresh()]);
    } catch (e) { toast.error(e.message || 'Transfer failed.'); } finally { setBusy(false); }
  };
  const open = () => { const first = sources[0]; setForm({ fromInventoryId: first?.id || '', toBranchId: scopeBranches.find((b) => b.id !== first?.branchId)?.id || '', quantity: '1', note: '' }); };

  return (
    <div className="card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-4">
        <p className="text-sm text-slate-600">{canTransfer ? 'Move surplus stock between outlets. Both outlets’ records and the ledger update together.' : 'Transfers between outlets are made by the franchise owner or super admin. You can see transfers involving your outlet.'}</p>
        {canTransfer && <button className="btn-primary" onClick={open} disabled={!sources.length}><ArrowRightLeft size={16} /> New transfer</button>}
      </div>
      <ErrorBanner message={error} />
      {records.length ? <div className="overflow-x-auto"><table className="w-full min-w-[720px]">
        <thead><tr><th className="th">When</th><th className="th">Reference</th><th className="th">Item</th><th className="th">Quantity</th><th className="th">From</th><th className="th">To</th><th className="th">Note</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{page.slice.map((t) => <tr key={t.id}>
          <td className="td whitespace-nowrap text-slate-600">{when(t.createdAt)}</td><td className="td text-xs text-slate-500">{t.id}</td><td className="td font-semibold">{t.itemName}</td>
          <td className="td">{qty(t.quantity)} {t.unit}</td><td className="td">{t.fromName}</td><td className="td">{t.toName}</td><td className="td text-slate-500">{t.note || '—'}</td></tr>)}</tbody></table></div>
        : <EmptyState title="No transfers yet" text="Transfers between outlets will be listed here." />}
      <Pagination {...page} onChange={page.setPage} />
      <Modal open={!!form} onClose={() => setForm(null)} size="md" title="Transfer stock between outlets" subtitle="The transfer is all-or-nothing"
        footer={<><button className="btn-ghost" onClick={() => setForm(null)}>Cancel</button><button className="btn-primary" disabled={busy} onClick={submit}>{busy ? 'Transferring…' : 'Transfer stock'}</button></>}>
        {form && <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Item and source outlet" className="sm:col-span-2"><select className="input" value={form.fromInventoryId} onChange={(e) => { const item = sources.find((i) => i.id === e.target.value); setForm({ ...form, fromInventoryId: e.target.value, toBranchId: form.toBranchId === item?.branchId ? '' : form.toBranchId }); }}>
            {sources.map((i) => <option key={i.id} value={i.id}>{i.name} · {scopeBranches.find((b) => b.id === i.branchId)?.short} ({i.quantity} {i.unit})</option>)}</select></Field>
          <Field label="Destination outlet"><select className="input" value={form.toBranchId} onChange={(e) => setForm({ ...form, toBranchId: e.target.value })}><option value="">Choose outlet</option>{scopeBranches.filter((b) => b.id !== source?.branchId && b.status !== 'Inactive').map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>
          <Field label={`Quantity${source ? ` (${source.unit}, max ${source.quantity})` : ''}`}><input className="input" type="number" min="0" step="0.1" value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} /></Field>
          <Field label="Note (optional)" className="sm:col-span-2"><input className="input" maxLength={240} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} placeholder="e.g. Weekend rush at destination" /></Field>
        </div>}
      </Modal>
    </div>
  );
}

export function WastagePanel() {
  const { branches, inventory, refresh } = useData();
  const { scopeBranches, ids } = useScope();
  const toast = useToast();
  const { records, error, load } = useRecords('/wastage');
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const items = useMemo(() => inventory.filter((i) => ids.includes(i.branchId) && i.quantity > 0).sort((a, b) => a.name.localeCompare(b.name)), [inventory, ids]);
  const item = items.find((i) => i.id === form?.inventoryId);
  const page = usePagination(records, 10);
  const total = records.reduce((sum, r) => sum + r.cost, 0);
  const branchName = (id) => branches.find((b) => b.id === id)?.short || id;

  const submit = async () => {
    if (!item || !(Number(form.quantity) > 0)) { toast.error('Choose an item and a quantity above zero.'); return; }
    if (Number(form.quantity) > item.quantity) { toast.error(`Only ${item.quantity} ${item.unit} is in stock.`); return; }
    setBusy(true);
    try {
      const result = await api('/wastage', { method: 'POST', body: JSON.stringify({ inventoryId: item.id, quantity: Number(form.quantity), reason: form.reason, note: form.note }) });
      toast.success(`Wastage recorded${result.cost ? ` (${fmtINR(result.cost)} at latest purchase cost)` : ''}.`); setForm(null); await Promise.all([load(), refresh()]);
    } catch (e) { toast.error(e.message || 'Could not record wastage.'); } finally { setBusy(false); }
  };

  return (
    <div className="card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-4">
        <p className="text-sm text-slate-600">Recorded wastage: <b className="text-slate-900">{fmtINR(total)}</b> across {records.length} entries, valued at the latest purchase price.</p>
        <button className="btn-primary" disabled={!items.length} onClick={() => setForm({ inventoryId: items[0]?.id || '', quantity: '1', reason: 'Spoiled', note: '' })}><Plus size={16} /> Record wastage</button>
      </div>
      <ErrorBanner message={error} />
      {records.length ? <div className="overflow-x-auto"><table className="w-full min-w-[760px]">
        <thead><tr><th className="th">When</th><th className="th">Item</th><th className="th">Outlet</th><th className="th">Quantity</th><th className="th">Reason</th><th className="th">Cost</th><th className="th">Recorded by</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{page.slice.map((w) => <tr key={w.id}>
          <td className="td whitespace-nowrap text-slate-600">{when(w.createdAt)}</td><td className="td font-semibold">{w.itemName}</td><td className="td">{branchName(w.branchId)}</td>
          <td className="td">{qty(w.quantity)} {w.unit}</td><td className="td"><span className="inline-flex items-center gap-1.5"><Trash2 size={13} className="text-slate-400" />{w.reason}</span>{w.note && <p className="text-xs text-slate-500">{w.note}</p>}</td>
          <td className="td font-medium">{fmtINR(w.cost)}</td><td className="td text-slate-600">{w.recordedBy || '—'}</td></tr>)}</tbody></table></div>
        : <EmptyState title="No wastage recorded" text="Record expired, spoiled or dropped stock so cost and stock stay accurate." />}
      <Pagination {...page} onChange={page.setPage} />
      <Modal open={!!form} onClose={() => setForm(null)} size="md" title="Record wastage" subtitle="Stock is deducted immediately and the loss is added to the ledger"
        footer={<><button className="btn-ghost" onClick={() => setForm(null)}>Cancel</button><button className="btn-primary" disabled={busy} onClick={submit}>{busy ? 'Saving…' : 'Record wastage'}</button></>}>
        {form && <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Item" className="sm:col-span-2"><select className="input" value={form.inventoryId} onChange={(e) => setForm({ ...form, inventoryId: e.target.value })}>
            {items.map((i) => <option key={i.id} value={i.id}>{i.name} · {scopeBranches.find((b) => b.id === i.branchId)?.short} ({i.quantity} {i.unit})</option>)}</select></Field>
          <Field label={`Quantity${item ? ` (${item.unit})` : ''}`}><input className="input" type="number" min="0" step="0.1" value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} /></Field>
          <Field label="Reason"><select className="input" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })}>{WASTE_REASONS.map((r) => <option key={r}>{r}</option>)}</select></Field>
          <Field label="Note (optional)" className="sm:col-span-2"><input className="input" maxLength={240} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></Field>
        </div>}
      </Modal>
    </div>
  );
}
