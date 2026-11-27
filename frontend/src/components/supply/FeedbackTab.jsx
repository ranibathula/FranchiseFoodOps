import { useState } from 'react';
import { MessageSquareReply, Plus, Star } from 'lucide-react';
import { api } from '../../api';
import { useData } from '../../context/DataContext';
import { useToast } from '../../context/ToastContext';
import { useScope, usePagination } from '../../hooks';
import Modal from '../ui/Modal';
import Pagination from '../ui/Pagination';
import StatusBadge from '../ui/StatusBadge';
import { EmptyState, Field } from '../ui/misc';

const CATEGORIES = ['General', 'Food quality', 'Service', 'Delivery', 'Cleanliness', 'Pricing', 'Wait time'];
const Stars = ({ n }) => <span className="inline-flex items-center gap-0.5 whitespace-nowrap" aria-label={`${n} out of 5`}>{[1, 2, 3, 4, 5].map((i) => <Star key={i} size={13} className={i <= n ? 'fill-amber-400 text-amber-400' : 'text-slate-300'} />)}</span>;

export default function FeedbackTab({ records, branchName, reload }) {
  const { refresh } = useData();
  const { scopeBranches, ids } = useScope();
  const toast = useToast();
  const [status, setStatus] = useState('All');
  const [kind, setKind] = useState('All');
  const [form, setForm] = useState(null);
  const [respond, setRespond] = useState(null);
  const [busy, setBusy] = useState(false);
  const scoped = records.filter((f) => ids.includes(f.branchId));
  const rows = scoped.filter((f) => (status === 'All' || f.status === status) && (kind === 'All' || f.kind === kind));
  const page = usePagination(rows, 8);
  const avg = scoped.length ? (scoped.reduce((s, f) => s + f.rating, 0) / scoped.length).toFixed(1) : '—';
  const openComplaints = scoped.filter((f) => f.kind === 'Complaint' && f.status !== 'Resolved').length;
  const topCategory = Object.entries(scoped.filter((f) => f.kind === 'Complaint').reduce((m, f) => ({ ...m, [f.category]: (m[f.category] || 0) + 1 }), {})).sort((a, b) => b[1] - a[1])[0];

  const create = async () => {
    if (form.customer.trim().length < 2 || form.comment.trim().length < 2) return toast.error('Enter the customer name and their comment.');
    setBusy(true);
    try {
      await api('/feedback', { method: 'POST', body: JSON.stringify({ branchId: form.branchId, customer: form.customer, rating: Number(form.rating), comment: form.comment, category: form.category, kind: form.kind === 'Auto' ? undefined : form.kind }) });
      toast.success('Feedback recorded.'); setForm(null); await Promise.all([reload(), refresh()]);
    } catch (e) { toast.error(e.message || 'Could not save feedback.'); } finally { setBusy(false); }
  };
  const saveResponse = async () => {
    if (respond.status === 'Resolved' && respond.kind === 'Complaint' && !respond.response.trim()) return toast.error('Record how the complaint was resolved.');
    setBusy(true);
    try { await api(`/feedback/${respond.id}`, { method: 'PUT', body: JSON.stringify({ status: respond.status, response: respond.response }) }); toast.success('Feedback updated.'); setRespond(null); await reload(); }
    catch (e) { toast.error(e.message || 'Could not update feedback.'); } finally { setBusy(false); }
  };

  return (
    <>
      <div className="grid gap-3 border-b border-slate-100 p-4 sm:grid-cols-3">
        <div className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-500">Average rating</p><p className="mt-1 text-xl font-bold">{avg}<span className="text-xs font-normal text-slate-400"> / 5 · {scoped.length} responses</span></p></div>
        <div className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-500">Open complaints</p><p className={`mt-1 text-xl font-bold ${openComplaints ? 'text-red-700' : ''}`}>{openComplaints}</p></div>
        <div className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-500">Most common complaint</p><p className="mt-1 text-xl font-bold">{topCategory ? topCategory[0] : '—'}{topCategory && <span className="text-xs font-normal text-slate-400"> · {topCategory[1]} reports</span>}</p></div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-4">
        <div className="flex gap-2">
          <select aria-label="Status" className="input w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>{['All', 'New', 'Reviewed', 'Resolved'].map((s) => <option key={s} value={s}>{s === 'All' ? 'All statuses' : s}</option>)}</select>
          <select aria-label="Type" className="input w-auto" value={kind} onChange={(e) => setKind(e.target.value)}>{['All', 'Complaint', 'Review'].map((s) => <option key={s} value={s}>{s === 'All' ? 'Complaints & reviews' : s}</option>)}</select>
        </div>
        <button className="btn-primary" onClick={() => setForm({ branchId: scopeBranches[0]?.id || '', customer: '', rating: '5', comment: '', category: 'General', kind: 'Auto' })}><Plus size={16} /> Add feedback</button>
      </div>
      {rows.length ? <div className="overflow-x-auto"><table className="w-full min-w-[860px]">
        <thead><tr><th className="th">Date</th><th className="th">Outlet</th><th className="th">Customer</th><th className="th">Rating</th><th className="th">Feedback</th><th className="th">Status</th><th className="th">Action</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{page.slice.map((f) => <tr key={f.id} className="align-top hover:bg-slate-50/70">
          <td className="td whitespace-nowrap">{new Date(f.created_at).toLocaleDateString('en-IN')}</td><td className="td">{branchName(f.branchId)}</td><td className="td">{f.customer}</td><td className="td"><Stars n={f.rating} /></td>
          <td className="td max-w-md"><div className="mb-1 flex flex-wrap gap-1.5"><StatusBadge status={f.kind} /><span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs text-slate-600">{f.category}</span></div><p className="text-slate-800">{f.comment}</p>{f.response && <p className="mt-1.5 rounded-md bg-emerald-50/70 px-2.5 py-1.5 text-xs text-emerald-900"><b>Response:</b> {f.response}</p>}</td>
          <td className="td"><StatusBadge status={f.status} /></td>
          <td className="td"><button className="btn-ghost px-2.5 py-1.5 text-xs" onClick={() => setRespond({ id: f.id, kind: f.kind, comment: f.comment, status: f.status === 'New' ? 'Reviewed' : f.status, response: f.response || '' })}><MessageSquareReply size={13} /> Respond</button></td></tr>)}</tbody></table></div>
        : <EmptyState title="No feedback found" text="Customer reviews and complaints will appear here." />}
      <Pagination {...page} onChange={page.setPage} />
      <Modal open={!!form} onClose={() => setForm(null)} size="md" title="Add customer feedback" subtitle="Ratings of 2 or below are logged as complaints unless you choose otherwise"
        footer={<><button className="btn-ghost" onClick={() => setForm(null)}>Cancel</button><button className="btn-primary" disabled={busy} onClick={create}>{busy ? 'Saving…' : 'Save feedback'}</button></>}>
        {form && <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Outlet"><select className="input" value={form.branchId} onChange={(e) => setForm({ ...form, branchId: e.target.value })}>{scopeBranches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>
          <Field label="Customer"><input className="input" value={form.customer} onChange={(e) => setForm({ ...form, customer: e.target.value })} /></Field>
          <Field label="Rating"><select className="input" value={form.rating} onChange={(e) => setForm({ ...form, rating: e.target.value })}>{[5, 4, 3, 2, 1].map((n) => <option key={n} value={n}>{n} / 5</option>)}</select></Field>
          <Field label="Category"><select className="input" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select></Field>
          <Field label="Type"><select className="input" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}><option value="Auto">Automatic (from rating)</option><option>Review</option><option>Complaint</option></select></Field>
          <Field label="Comment" className="sm:col-span-2"><textarea className="input min-h-24" maxLength={1000} value={form.comment} onChange={(e) => setForm({ ...form, comment: e.target.value })} /></Field>
        </div>}
      </Modal>
      <Modal open={!!respond} onClose={() => setRespond(null)} size="md" title="Respond to feedback" subtitle={respond?.comment}
        footer={<><button className="btn-ghost" onClick={() => setRespond(null)}>Cancel</button><button className="btn-primary" disabled={busy} onClick={saveResponse}>{busy ? 'Saving…' : 'Save'}</button></>}>
        {respond && <div className="grid gap-4">
          <Field label="Status"><select className="input" value={respond.status} onChange={(e) => setRespond({ ...respond, status: e.target.value })}><option>New</option><option>Reviewed</option><option>Resolved</option></select></Field>
          <Field label={respond.kind === 'Complaint' && respond.status === 'Resolved' ? 'How was it resolved? (required)' : 'Response or internal note'}><textarea className="input min-h-28" maxLength={1000} value={respond.response} onChange={(e) => setRespond({ ...respond, response: e.target.value })} placeholder="e.g. Called the customer, apologised and issued a refund." /></Field>
        </div>}
      </Modal>
    </>
  );
}
