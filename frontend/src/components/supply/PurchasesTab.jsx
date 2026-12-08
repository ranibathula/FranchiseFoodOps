import { useMemo, useState } from 'react';
import { PackageCheck, Plus, X, XCircle } from 'lucide-react';
import { api } from '../../api';
import { useData } from '../../context/DataContext';
import { useToast } from '../../context/ToastContext';
import { useScope, usePagination } from '../../hooks';
import { fmtINR } from '../../utils/format';
import ConfirmDialog from '../ui/ConfirmDialog';
import Modal from '../ui/Modal';
import Pagination from '../ui/Pagination';
import StatusBadge from '../ui/StatusBadge';
import { EmptyState, Field } from '../ui/misc';

export default function PurchasesTab({ records, suppliers, branchName, reload }) {
  const { inventory, refresh } = useData();
  const { scopeBranches, ids } = useScope();
  const toast = useToast();
  const [status, setStatus] = useState('All');
  const [form, setForm] = useState(null);
  const [cancelling, setCancelling] = useState(null);
  const [busy, setBusy] = useState(false);
  const rows = records.filter((p) => ids.includes(p.branchId) && (status === 'All' || p.status === status));
  const page = usePagination(rows, 8);
  const activeSuppliers = (branchId) => suppliers.filter((s) => s.branchId === branchId && s.status === 'Active');
  const stockAt = (branchId) => inventory.filter((i) => i.branchId === branchId);
  const total = useMemo(() => (form?.lines || []).reduce((sum, l) => sum + (Number(l.quantity) || 0) * (Number(l.unitCost) || 0), 0), [form]);
  const blank = (branchId) => ({ inventoryId: stockAt(branchId)[0]?.id || '', quantity: '1', unitCost: '', expiresOn: '' });
  const todayIso = new Date().toISOString().slice(0, 10);
  const startNew = () => { const branchId = scopeBranches[0]?.id || ''; setForm({ branchId, supplierId: activeSuppliers(branchId)[0]?.id || '', lines: [blank(branchId)] }); };
  const changeBranch = (branchId) => setForm({ branchId, supplierId: activeSuppliers(branchId)[0]?.id || '', lines: [blank(branchId)] });
  const setLine = (i, patch) => setForm({ ...form, lines: form.lines.map((l, j) => j === i ? { ...l, ...patch } : l) });

  const save = async () => {
    if (!form.supplierId) return toast.error('Choose an active supplier for this outlet.');
    if (!form.lines.length || form.lines.some((l) => !l.inventoryId || !(Number(l.quantity) > 0) || l.unitCost === '' || Number(l.unitCost) < 0)) return toast.error('Every line needs an item, a quantity above zero and a unit cost.');
    if (new Set(form.lines.map((l) => l.inventoryId)).size !== form.lines.length) return toast.error('Each item can only appear once on a purchase.');
    setBusy(true);
    try {
      await api('/purchases', { method: 'POST', body: JSON.stringify({ supplierId: form.supplierId, branchId: form.branchId, lines: form.lines.map((l) => ({ inventoryId: l.inventoryId, quantity: Number(l.quantity), unitCost: Number(l.unitCost), expiresOn: l.expiresOn || null })) }) });
      toast.success('Draft purchase created.'); setForm(null); await reload();
    } catch (e) { toast.error(e.message || 'Could not create purchase.'); } finally { setBusy(false); }
  };
  const receive = async (p) => {
    try { await api(`/purchases/${p.id}/receive`, { method: 'POST' }); await Promise.all([reload(), refresh()]); toast.success(`Stock received. ${fmtINR(p.total)} was added to expenses.`); }
    catch (e) { toast.error(e.message || 'Could not receive this purchase.'); }
  };
  const cancel = async () => {
    try { await api(`/purchases/${cancelling.id}/cancel`, { method: 'POST' }); toast.success('Purchase cancelled.'); await reload(); }
    catch (e) { toast.error(e.message || 'Could not cancel this purchase.'); } finally { setCancelling(null); }
  };

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-4">
        <select aria-label="Filter by status" className="input w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>{['All', 'Draft', 'Received', 'Cancelled'].map((s) => <option key={s}>{s}</option>)}</select>
        <button className="btn-primary" onClick={startNew}><Plus size={16} /> New purchase</button>
      </div>
      {rows.length ? <div className="overflow-x-auto"><table className="w-full min-w-[900px]">
        <thead><tr><th className="th">Purchase</th><th className="th">Date</th><th className="th">Supplier</th><th className="th">Outlet</th><th className="th">Items</th><th className="th">Total</th><th className="th">Status</th><th className="th">Action</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{page.slice.map((p) => <tr key={p.id} className="hover:bg-slate-50/70">
          <td className="td font-semibold text-slate-900">{p.id}</td><td className="td whitespace-nowrap text-slate-600">{new Date(p.created_at).toLocaleDateString('en-IN')}</td><td className="td">{p.supplierName}</td><td className="td">{branchName(p.branchId)}</td>
          <td className="td text-slate-700">{p.lines.map((l) => `${l.itemName}: ${l.quantity} ${l.unit}`).join(' · ')}</td><td className="td font-semibold">{fmtINR(p.total)}</td><td className="td"><StatusBadge status={p.status} /></td>
          <td className="td">{p.status === 'Draft' && <div className="flex gap-1"><button className="btn-primary px-3 py-1.5 text-xs" onClick={() => receive(p)}><PackageCheck size={13} /> Receive</button><button className="icon-btn" aria-label={`Cancel ${p.id}`} title="Cancel purchase" onClick={() => setCancelling(p)}><XCircle size={16} /></button></div>}</td></tr>)}</tbody></table></div>
        : <EmptyState title="No purchase orders" text="Create a draft purchase, then receive it to add stock and book the cost." />}
      <Pagination {...page} onChange={page.setPage} />
      <ConfirmDialog open={!!cancelling} title="Cancel purchase?" confirmText="Cancel purchase" message={`Cancel draft ${cancelling?.id || ''}? No stock or expense is recorded for a cancelled purchase.`} onConfirm={cancel} onCancel={() => setCancelling(null)} />
      <Modal open={!!form} onClose={() => setForm(null)} size="md" title="New purchase" subtitle="Saved as a draft. Receiving it adds stock and records the cost as an expense."
        footer={<><span className="mr-auto self-center text-sm text-slate-600">Total <b className="text-slate-900">{fmtINR(total)}</b></span><button className="btn-ghost" onClick={() => setForm(null)}>Cancel</button><button className="btn-primary" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Create draft'}</button></>}>
        {form && <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Outlet"><select className="input" value={form.branchId} onChange={(e) => changeBranch(e.target.value)}>{scopeBranches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>
            <Field label="Supplier" error={!activeSuppliers(form.branchId).length ? 'No active supplier at this outlet. Add one first.' : ''}><select className="input" value={form.supplierId} onChange={(e) => setForm({ ...form, supplierId: e.target.value })}>{activeSuppliers(form.branchId).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
          </div>
          <div>
            <div className="mb-1 hidden grid-cols-[1fr_5rem_6rem_8.5rem_2.25rem] gap-2 text-xs font-semibold text-slate-600 sm:grid"><span>Item</span><span>Quantity</span><span>Unit cost (₹)</span><span>Expires (optional)</span><span /></div>
            <div className="space-y-2">{form.lines.map((l, i) => { const item = stockAt(form.branchId).find((x) => x.id === l.inventoryId); return <div key={i} className="grid grid-cols-[1fr_5rem_6rem_2.25rem] items-center gap-2 sm:grid-cols-[1fr_5rem_6rem_8.5rem_2.25rem]">
              <select aria-label="Item" className="input" value={l.inventoryId} onChange={(e) => setLine(i, { inventoryId: e.target.value })}>{stockAt(form.branchId).map((x) => <option key={x.id} value={x.id}>{x.name} ({x.unit})</option>)}</select>
              <input aria-label={`Quantity${item ? ` in ${item.unit}` : ''}`} className="input" type="number" min="0" step="0.1" value={l.quantity} onChange={(e) => setLine(i, { quantity: e.target.value })} />
              <input aria-label="Unit cost" className="input" type="number" min="0" step="0.01" placeholder="0.00" value={l.unitCost} onChange={(e) => setLine(i, { unitCost: e.target.value })} />
              <input aria-label="Expiry date" className="input order-5 col-span-4 sm:order-none sm:col-span-1" type="date" min={todayIso} value={l.expiresOn} onChange={(e) => setLine(i, { expiresOn: e.target.value })} />
              <button className="icon-btn order-4 sm:order-none" aria-label="Remove line" disabled={form.lines.length === 1} onClick={() => setForm({ ...form, lines: form.lines.filter((_, j) => j !== i) })}><X size={16} /></button></div>; })}</div>
            <button className="btn-ghost mt-3 px-3 py-1.5 text-xs" onClick={() => setForm({ ...form, lines: [...form.lines, blank(form.branchId)] })}><Plus size={13} /> Add item</button>
          </div>
        </div>}
      </Modal>
    </>
  );
}
