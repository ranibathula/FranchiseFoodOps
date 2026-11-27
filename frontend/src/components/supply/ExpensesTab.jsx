import { useState } from 'react';
import { Link2, Pencil, Plus, Trash2 } from 'lucide-react';
import { api } from '../../api';
import { useData } from '../../context/DataContext';
import { useToast } from '../../context/ToastContext';
import { useScope, usePagination } from '../../hooks';
import { fmtINR } from '../../utils/format';
import ConfirmDialog from '../ui/ConfirmDialog';
import Modal from '../ui/Modal';
import Pagination from '../ui/Pagination';
import { EmptyState, Field } from '../ui/misc';

const CATEGORIES = ['Rent', 'Utilities', 'Payroll', 'Supplies', 'Repairs', 'Marketing', 'Other'];
const today = () => new Date().toISOString().slice(0, 10);

export default function ExpensesTab({ records, branchName, reload }) {
  const { refresh } = useData();
  const { scopeBranches, ids } = useScope();
  const toast = useToast();
  const [category, setCategory] = useState('All');
  const [month, setMonth] = useState(today().slice(0, 7));
  const [form, setForm] = useState(null);
  const [removing, setRemoving] = useState(null);
  const [busy, setBusy] = useState(false);
  const scoped = records.filter((e) => ids.includes(e.branchId));
  const rows = scoped.filter((e) => (category === 'All' || e.category === category) && (!month || e.spent_on.startsWith(month)));
  const page = usePagination(rows, 10);
  const total = rows.reduce((sum, e) => sum + Number(e.amount), 0);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });

  const save = async () => {
    if (form.description.trim().length < 2) return toast.error('Describe the expense.');
    if (!(Number(form.amount) > 0)) return toast.error('Enter an amount above zero.');
    if (!/^\d{4}-\d{2}-\d{2}$/.test(form.spentOn)) return toast.error('Choose the date of the expense.');
    setBusy(true);
    try {
      const { id, ...rest } = form;
      await api(id ? `/expenses/${id}` : '/expenses', { method: id ? 'PUT' : 'POST', body: JSON.stringify({ branchId: rest.branchId, category: rest.category, description: rest.description, amount: Number(rest.amount), spentOn: rest.spentOn }) });
      toast.success(id ? 'Expense updated.' : 'Expense saved.'); setForm(null); await Promise.all([reload(), refresh()]);
    } catch (e) { toast.error(e.message || 'Could not save expense.'); } finally { setBusy(false); }
  };
  const remove = async () => {
    try { await api(`/expenses/${removing.id}`, { method: 'DELETE' }); toast.success('Expense deleted.'); await Promise.all([reload(), refresh()]); }
    catch (e) { toast.error(e.message || 'Could not delete expense.'); } finally { setRemoving(null); }
  };

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-4">
        <div className="flex flex-wrap items-center gap-2">
          <input aria-label="Month" className="input w-auto" type="month" value={month} onChange={(e) => setMonth(e.target.value)} />
          <select aria-label="Category" className="input w-auto" value={category} onChange={(e) => setCategory(e.target.value)}><option value="All">All categories</option>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select>
          <span className="text-sm text-slate-600">{rows.length} records · <b className="text-slate-900">{fmtINR(total)}</b></span>
        </div>
        <button className="btn-primary" onClick={() => setForm({ branchId: scopeBranches[0]?.id || '', category: 'Utilities', description: '', amount: '', spentOn: today() })}><Plus size={16} /> Add expense</button>
      </div>
      {rows.length ? <div className="overflow-x-auto"><table className="w-full min-w-[760px]">
        <thead><tr><th className="th">Date</th><th className="th">Outlet</th><th className="th">Category</th><th className="th">Description</th><th className="th">Amount</th><th className="th">Action</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{page.slice.map((e) => <tr key={e.id} className="hover:bg-slate-50/70">
          <td className="td whitespace-nowrap">{e.spent_on}</td><td className="td">{branchName(e.branchId)}</td><td className="td"><span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-700">{e.category}</span></td><td className="td text-slate-700">{e.description}</td><td className="td font-semibold">{fmtINR(e.amount)}</td>
          <td className="td">{e.reference_id ? <span className="inline-flex items-center gap-1 text-xs text-slate-500" title={`Created automatically by ${e.reference_id}`}><Link2 size={13} /> From purchase</span> : <div className="flex gap-1"><button className="btn-ghost px-2.5 py-1.5 text-xs" onClick={() => setForm({ ...e, spentOn: e.spent_on, amount: String(e.amount) })}><Pencil size={13} /> Edit</button><button className="icon-btn" aria-label={`Delete expense ${e.description}`} onClick={() => setRemoving(e)}><Trash2 size={15} /></button></div>}</td></tr>)}</tbody></table></div>
        : <EmptyState title="No expenses found" text="Try another month or category, or add an expense." />}
      <Pagination {...page} onChange={page.setPage} />
      <ConfirmDialog open={!!removing} title="Delete expense?" message={`Delete “${removing?.description || ''}” (${fmtINR(removing?.amount || 0)})? Profit figures will change.`} onConfirm={remove} onCancel={() => setRemoving(null)} />
      <Modal open={!!form} onClose={() => setForm(null)} size="md" title={form?.id ? 'Edit expense' : 'Add expense'} subtitle="Stock purchases are added automatically when received"
        footer={<><button className="btn-ghost" onClick={() => setForm(null)}>Cancel</button><button className="btn-primary" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save expense'}</button></>}>
        {form && <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Outlet"><select className="input" value={form.branchId} onChange={set('branchId')}>{scopeBranches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>
          <Field label="Category"><select className="input" value={form.category} onChange={set('category')}>{[...new Set([...CATEGORIES, form.category])].map((c) => <option key={c}>{c}</option>)}</select></Field>
          <Field label="Description" className="sm:col-span-2"><input className="input" value={form.description} onChange={set('description')} placeholder="e.g. October electricity bill" /></Field>
          <Field label="Amount (₹)"><input className="input" type="number" min="0" step="0.01" value={form.amount} onChange={set('amount')} /></Field>
          <Field label="Date"><input className="input" type="date" max={today()} value={form.spentOn} onChange={set('spentOn')} /></Field>
        </div>}
      </Modal>
    </>
  );
}
