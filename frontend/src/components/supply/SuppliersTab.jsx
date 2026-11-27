import { useState } from 'react';
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { api } from '../../api';
import { useToast } from '../../context/ToastContext';
import { useScope, usePagination } from '../../hooks';
import ConfirmDialog from '../ui/ConfirmDialog';
import Modal from '../ui/Modal';
import Pagination from '../ui/Pagination';
import StatusBadge from '../ui/StatusBadge';
import { EmptyState, Field } from '../ui/misc';

export default function SuppliersTab({ records, branchName, reload }) {
  const { scopeBranches, ids } = useScope();
  const toast = useToast();
  const [form, setForm] = useState(null);
  const [removing, setRemoving] = useState(null);
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState('');
  const rows = records.filter((s) => ids.includes(s.branchId) && `${s.name} ${s.contact} ${s.email}`.toLowerCase().includes(query.toLowerCase()));
  const page = usePagination(rows, 8);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });

  const save = async () => {
    if (form.name.trim().length < 2 || form.contact.trim().length < 2) return toast.error('Enter the supplier and contact names.');
    if (form.phone.trim().length < 7) return toast.error('Enter a valid phone number.');
    if (form.email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email)) return toast.error('Enter a valid email address.');
    setBusy(true);
    try {
      const { id, ...body } = form;
      await api(id ? `/suppliers/${id}` : '/suppliers', { method: id ? 'PUT' : 'POST', body: JSON.stringify(body) });
      toast.success(id ? 'Supplier updated.' : 'Supplier added.'); setForm(null); await reload();
    } catch (e) { toast.error(e.message || 'Could not save supplier.'); } finally { setBusy(false); }
  };
  const remove = async () => {
    try { await api(`/suppliers/${removing.id}`, { method: 'DELETE' }); toast.success('Supplier deleted.'); await reload(); }
    catch (e) { toast.error(e.message || 'Could not delete supplier.'); } finally { setRemoving(null); }
  };

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-4">
        <input className="input max-w-xs" placeholder="Search suppliers" value={query} onChange={(e) => setQuery(e.target.value)} />
        <button className="btn-primary" onClick={() => setForm({ name: '', contact: '', phone: '', email: '', branchId: scopeBranches[0]?.id || '', status: 'Active' })}><Plus size={16} /> Add supplier</button>
      </div>
      {rows.length ? <div className="overflow-x-auto"><table className="w-full min-w-[800px]">
        <thead><tr><th className="th">Supplier</th><th className="th">Contact</th><th className="th">Phone</th><th className="th">Email</th><th className="th">Outlet</th><th className="th">Status</th><th className="th">Action</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{page.slice.map((s) => <tr key={s.id} className="hover:bg-slate-50/70">
          <td className="td font-semibold text-slate-900">{s.name}</td><td className="td">{s.contact}</td><td className="td">{s.phone}</td><td className="td text-slate-600">{s.email || '—'}</td><td className="td">{branchName(s.branchId)}</td><td className="td"><StatusBadge status={s.status} /></td>
          <td className="td"><div className="flex gap-1"><button className="btn-ghost px-2.5 py-1.5 text-xs" onClick={() => setForm({ ...s })}><Pencil size={13} /> Edit</button><button className="icon-btn" aria-label={`Delete ${s.name}`} onClick={() => setRemoving(s)}><Trash2 size={15} /></button></div></td></tr>)}</tbody></table></div>
        : <EmptyState title="No suppliers yet" text="Add suppliers to prepare purchase orders." />}
      <Pagination {...page} onChange={page.setPage} />
      <ConfirmDialog open={!!removing} title="Delete supplier?" message={`Delete ${removing?.name || 'this supplier'}? Suppliers with purchase history can’t be deleted; mark them Inactive instead.`} onConfirm={remove} onCancel={() => setRemoving(null)} />
      <Modal open={!!form} onClose={() => setForm(null)} size="md" title={form?.id ? 'Edit supplier' : 'Add supplier'} subtitle="Inactive suppliers can’t be used on new purchases"
        footer={<><button className="btn-ghost" onClick={() => setForm(null)}>Cancel</button><button className="btn-primary" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save supplier'}</button></>}>
        {form && <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Supplier name"><input className="input" value={form.name} onChange={set('name')} /></Field>
          <Field label="Contact person"><input className="input" value={form.contact} onChange={set('contact')} /></Field>
          <Field label="Phone"><input className="input" value={form.phone} onChange={set('phone')} /></Field>
          <Field label="Email"><input className="input" type="email" value={form.email} onChange={set('email')} /></Field>
          <Field label="Outlet"><select className="input" value={form.branchId} onChange={set('branchId')}>{scopeBranches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>
          <Field label="Status"><select className="input" value={form.status} onChange={set('status')}><option>Active</option><option>Inactive</option></select></Field>
        </div>}
      </Modal>
    </>
  );
}
