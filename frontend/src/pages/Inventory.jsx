import { useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api';
import { ArrowRightLeft, BookOpen, Boxes, CalendarClock, ClipboardCheck, Building2, CircleAlert, PackageCheck, Pencil, Plus, Search, Trash2 } from 'lucide-react';
import { useData } from '../context/DataContext';
import { useToast } from '../context/ToastContext';
import { usePagination, useScope } from '../hooks';
import { stockStatus } from '../data/operations';
import StatCard from '../components/ui/StatCard';
import StatusBadge from '../components/ui/StatusBadge';
import Modal from '../components/ui/Modal';
import ConfirmDialog from '../components/ui/ConfirmDialog';
import { LedgerPanel, TransfersPanel, WastagePanel } from '../components/inventory/StockOps';
import { ExpiryPanel, StockCountPanel } from '../components/inventory/ExpiryCount';
import Pagination from '../components/ui/Pagination';
import { EmptyState, Field, PageHeader } from '../components/ui/misc';

const EMPTY_ITEM = { name: '', category: 'Produce', quantity: '0', unit: 'kg', minimum: '5', branchId: '' };
const CATEGORIES = ['Produce', 'Dairy', 'Protein', 'Grains', 'Pantry', 'Beverages', 'Packaging'];
const TABS = [['levels', 'Stock levels', Boxes], ['expiry', 'Expiry', CalendarClock], ['count', 'Stock count', ClipboardCheck], ['ledger', 'Stock ledger', BookOpen], ['transfers', 'Transfers', ArrowRightLeft], ['wastage', 'Wastage', Trash2]];

export default function Inventory() {
  const { branches, inventory: items, addInventoryItem, updateInventoryItem, deleteInventoryItem, hasLiveData } = useData();
  const { scopeBranches, ids } = useScope();
  const toast = useToast();
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('All');
  const [branch, setBranch] = useState('All');
  const [form, setForm] = useState(null);
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedTab = searchParams.get('tab');
  const tab = TABS.some(([key]) => key === requestedTab) ? requestedTab : 'levels';
  const setTab = (key) => setSearchParams(key === 'levels' ? {} : { tab: key });
  const [expiryCount, setExpiryCount] = useState(0);
  const loadExpiryCount = () => api('/expiry?days=3').then((r) => setExpiryCount(r.summary.expiredLots + r.summary.expiringLots)).catch(() => setExpiryCount(0));
  useEffect(() => { loadExpiryCount(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const [removing, setRemoving] = useState(null);

  const scopedItems = useMemo(() => items.filter((item) => ids.includes(item.branchId)), [items, ids]);
  const categories = [...new Set(scopedItems.map((item) => item.category))];
  const filtered = scopedItems.filter((item) => (
    (category === 'All' || item.category === category)
    && (branch === 'All' || item.branchId === branch)
    && `${item.name} ${item.category} ${item.unit}`.toLowerCase().includes(query.toLowerCase())
  ));
  const page = usePagination(filtered, 8);
  const low = scopedItems.filter((item) => stockStatus(item) === 'Low stock');
  const out = scopedItems.filter((item) => stockStatus(item) === 'Out of stock');
  const branchName = (id) => branches.find((item) => item.id === id)?.name || '—';

  const saveItem = async () => {
    if (!form?.name.trim() || !form.unit.trim() || Number(form.quantity) < 0 || Number(form.minimum) < 0 || !form.branchId) {
      toast.error('Enter an item, valid quantities, unit and branch.');
      return;
    }
    try {
      const saved = { ...form, quantity: Number(form.quantity), minimum: Number(form.minimum) };
      if (form.id) await updateInventoryItem(form.id, saved);
      else await addInventoryItem(saved);
      toast.success(form.id ? 'Inventory item updated.' : 'Inventory item added.');
      setForm(null);
    } catch (error) { toast.error(error.message || 'Could not save inventory item.'); }
  };

  const removeItem = async () => {
    try { await deleteInventoryItem(removing.id); toast.success(`${removing.name} removed.`); }
    catch (error) { toast.error(error.message || 'Could not remove this item.'); }
    finally { setRemoving(null); }
  };

  return (
    <>
      <PageHeader title="Inventory" subtitle="Track ingredient and supply levels by outlet"
        actions={<button className="btn-primary" onClick={() => setForm({ ...EMPTY_ITEM, branchId: scopeBranches[0]?.id || '' })}><Plus size={16} /> Add inventory item</button>} />

      {!hasLiveData && <div className="mb-5 rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3 text-sm text-amber-900">Showing sample inventory because the backend could not be reached. Changes will fail until the API reconnects.</div>}

      <div className="mb-5 flex flex-wrap gap-2" role="tablist" aria-label="Inventory sections">{TABS.map(([key, label, Icon]) => <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)} className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-sm font-medium ${tab === key ? 'border-brand-300 bg-brand-50 text-brand-800' : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'}`}><Icon size={15} />{label}{key === 'expiry' && expiryCount > 0 && <span className="rounded-full bg-red-600 px-1.5 text-[11px] font-bold leading-5 text-white" title="Lots expired or expiring within 3 days">{expiryCount}</span>}</button>)}</div>
      {tab === 'expiry' && <ExpiryPanel onChanged={loadExpiryCount} />}
      {tab === 'count' && <StockCountPanel onChanged={loadExpiryCount} />}
      {tab === 'ledger' && <LedgerPanel />}
      {tab === 'transfers' && <TransfersPanel />}
      {tab === 'wastage' && <WastagePanel />}
      {tab === 'levels' && <>
      {(low.length > 0 || out.length > 0) && <div className="mb-5 flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3">
        <CircleAlert size={18} className="mt-0.5 shrink-0 text-amber-700" />
        <div><p className="text-sm font-semibold text-amber-900">Stock needs attention</p><p className="mt-0.5 text-xs text-amber-800">{out.length ? `${out.length} out of stock` : ''}{out.length && low.length ? ' · ' : ''}{low.length ? `${low.length} below minimum` : ''}{(out.length || low.length) ? ` across ${new Set([...out, ...low].map((item) => item.branchId)).size} outlet(s)` : ''}.</p></div>
      </div>}

      <div className="mb-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard icon={Boxes} label="Items tracked" value={scopedItems.length} tone="brand" />
        <StatCard icon={PackageCheck} label="In stock" value={scopedItems.length - low.length - out.length} tone="emerald" />
        <StatCard icon={CircleAlert} label="Low stock" value={low.length} tone="amber" />
        <StatCard icon={Building2} label="Out of stock" value={out.length} tone="sky" />
      </div>

      <div className="card">
        <div className="grid gap-3 border-b border-slate-100 p-4 md:grid-cols-2 xl:grid-cols-4">
          <div className="relative"><Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" /><input className="input pl-9" placeholder="Search inventory items" value={query} onChange={(event) => setQuery(event.target.value)} /></div>
          <select className="input" value={category} onChange={(event) => setCategory(event.target.value)}><option value="All">All categories</option>{categories.map((name) => <option key={name}>{name}</option>)}</select>
          <select className="input" value={branch} onChange={(event) => setBranch(event.target.value)}><option value="All">All branches</option>{scopeBranches.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
          <div className="flex items-center justify-end text-xs text-slate-500">{filtered.length} inventory items</div>
        </div>
        {filtered.length ? <div className="overflow-x-auto"><table className="w-full min-w-[880px]"><thead><tr><th className="th">Item</th><th className="th">Category</th><th className="th">Available</th><th className="th">Minimum level</th><th className="th">Stock status</th><th className="th">Branch</th><th className="th">Action</th></tr></thead>
          <tbody className="divide-y divide-slate-100">{page.slice.map((item) => <tr key={item.id} className="hover:bg-slate-50/70">
            <td className="td font-semibold text-slate-900">{item.name}</td><td className="td"><span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-700">{item.category}</span></td>
            <td className="td font-medium">{item.quantity} <span className="text-xs font-normal text-slate-500">{item.unit}</span></td>
            <td className="td text-slate-600">{item.minimum} {item.unit}</td><td className="td"><StatusBadge status={stockStatus(item)} /></td><td className="td text-slate-600">{branchName(item.branchId)}</td>
            <td className="td"><button className="btn-ghost px-2.5 py-1.5 text-xs" onClick={() => setForm({ ...item, quantity: String(item.quantity), minimum: String(item.minimum) })}><Pencil size={14} /> Update stock</button> <button className="icon-btn" aria-label={`Remove ${item.name}`} title="Remove item" onClick={() => setRemoving(item)}><Trash2 size={15} /></button></td>
          </tr>)}</tbody></table></div> : <EmptyState title="No inventory items found" text="Try changing your search or filters." />}
        <Pagination {...page} onChange={page.setPage} />
      </div>
      </>}

      <ConfirmDialog open={!!removing} title="Remove inventory item?" message={`Remove ${removing?.name || 'this item'} from this outlet? Items with purchase, order or transfer history cannot be removed; set their quantity to zero instead.`} confirmText="Remove" onConfirm={removeItem} onCancel={() => setRemoving(null)} />

      <Modal open={!!form} onClose={() => setForm(null)} size="md" title={form?.id ? 'Update inventory item' : 'Add inventory item'} subtitle="Changes are saved to the franchise database"
        footer={<><button className="btn-ghost" onClick={() => setForm(null)}>Cancel</button><button className="btn-primary" onClick={saveItem}>{form?.id ? 'Save stock update' : 'Add item'}</button></>}>
        {form && <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Item name"><input className="input" value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="e.g. Fresh coriander" /></Field>
          <Field label="Category"><select className="input" value={form.category} onChange={(event) => setForm({ ...form, category: event.target.value })}>{CATEGORIES.map((name) => <option key={name}>{name}</option>)}</select></Field>
          <Field label="Available quantity"><input className="input" type="number" min="0" step="0.1" value={form.quantity} onChange={(event) => setForm({ ...form, quantity: event.target.value })} /></Field>
          <Field label="Unit"><input className="input" value={form.unit} onChange={(event) => setForm({ ...form, unit: event.target.value })} placeholder="kg, L, pcs" /></Field>
          <Field label="Minimum stock level"><input className="input" type="number" min="0" step="0.1" value={form.minimum} onChange={(event) => setForm({ ...form, minimum: event.target.value })} /></Field>
          <Field label="Branch"><select className="input" value={form.branchId} onChange={(event) => setForm({ ...form, branchId: event.target.value })}>{scopeBranches.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field>
        </div>}
      </Modal>
    </>
  );
}
