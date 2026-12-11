import { useEffect, useMemo, useState } from 'react';
import { api } from '../../api';
import { useAuth } from '../../context/AuthContext';
import { useData } from '../../context/DataContext';
import { useToast } from '../../context/ToastContext';
import { useScope } from '../../hooks';
import Modal from '../ui/Modal';
import { Field } from '../ui/misc';

export const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const TYPES = ['Dine-in', 'Takeaway', 'Delivery'];
const today = () => new Date().toISOString().slice(0, 10);
const plus = (n) => new Date(Date.now() + n * 86400000).toISOString().slice(0, 10);
const BLANK = { code: '', name: '', description: '', type: 'Percent', value: '10', maxDiscount: '', minOrder: '', appliesTo: 'Order', targets: [], allOutlets: false, branches: [],
  orderTypes: [], days: [], timeFrom: '', timeTo: '', startDate: today(), endDate: plus(30), usageLimit: '', perCustomerLimit: '' };

export function sentence(f) {
  const v = Number(f.value) || 0;
  const what = f.appliesTo === 'Order' ? 'your order' : f.appliesTo === 'Category' ? (f.targets.join(' & ') || 'selected categories') : (f.targets.length ? `${f.targets.length} selected item${f.targets.length === 1 ? '' : 's'}` : 'selected items');
  const head = f.type === 'Percent' ? `${v}% off ${what}` : `₹${v} off ${what}`;
  return [head, f.type === 'Percent' && Number(f.maxDiscount) ? `up to ₹${Number(f.maxDiscount)}` : '', Number(f.minOrder) ? `on orders of ₹${Number(f.minOrder)} or more` : ''].filter(Boolean).join(', ');
}

const toggle = (list, item) => (list.includes(item) ? list.filter((x) => x !== item) : [...list, item]);
const Chip = ({ on, onClick, children }) => <button type="button" aria-pressed={on} onClick={onClick} className={`rounded-full border px-3 py-1 text-xs font-medium ${on ? 'border-brand-300 bg-brand-50 text-brand-800' : 'border-slate-200 text-slate-600 hover:bg-slate-50'}`}>{children}</button>;

export default function OfferFormModal({ offer, open, onClose, onSaved }) {
  const { roleKey } = useAuth();
  const { menu } = useData();
  const { scopeBranches } = useScope();
  const toast = useToast();
  const [f, setF] = useState(BLANK);
  const [er, setEr] = useState('');
  const [busy, setBusy] = useState(false);
  const isAdmin = roleKey === 'super_admin';
  const outlets = scopeBranches.filter((b) => b.status !== 'Inactive');
  const categories = useMemo(() => [...new Set(menu.map((m) => m.category))].sort(), [menu]);

  useEffect(() => {
    if (!open) return;
    setEr(''); setBusy(false);
    if (!offer) { setF({ ...BLANK, startDate: today(), endDate: plus(30), branches: isAdmin ? [] : outlets.map((b) => b.id) }); return; }
    setF({ code: offer.code, name: offer.name, description: offer.description, type: offer.type, value: String(offer.value), maxDiscount: offer.maxDiscount ? String(offer.maxDiscount) : '', minOrder: offer.minOrder ? String(offer.minOrder) : '',
      appliesTo: offer.appliesTo, targets: offer.targets, allOutlets: offer.branches.includes('all'), branches: offer.branches.filter((b) => b !== 'all'), orderTypes: offer.orderTypes, days: offer.days,
      timeFrom: offer.timeFrom || '', timeTo: offer.timeTo || '', startDate: offer.startDate, endDate: offer.endDate, usageLimit: offer.usageLimit ? String(offer.usageLimit) : '', perCustomerLimit: offer.perCustomerLimit ? String(offer.perCustomerLimit) : '' });
  }, [open, offer]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    setEr('');
    if (f.code.trim().length < 3) return setEr('Enter a code of at least 3 letters or digits.');
    if (f.name.trim().length < 3) return setEr('Give the offer a name.');
    if (!(Number(f.value) > 0)) return setEr('Enter the discount amount.');
    if (f.type === 'Percent' && Number(f.value) > 100) return setEr('A percentage cannot be more than 100.');
    if (f.appliesTo !== 'Order' && f.targets.length === 0) return setEr(`Choose which ${f.appliesTo === 'Category' ? 'categories' : 'items'} the offer applies to.`);
    if (!f.allOutlets && f.branches.length === 0) return setEr('Choose at least one outlet.');
    if (!!f.timeFrom !== !!f.timeTo) return setEr('Give both a start and an end time for the time window, or leave both empty.');
    setBusy(true);
    const body = { code: f.code.trim().toUpperCase(), name: f.name.trim(), description: f.description.trim(), type: f.type, value: Number(f.value), maxDiscount: f.type === 'Percent' ? Number(f.maxDiscount || 0) : 0,
      minOrder: Number(f.minOrder || 0), appliesTo: f.appliesTo, targets: f.appliesTo === 'Order' ? [] : f.targets, branches: f.allOutlets ? ['all'] : f.branches, orderTypes: f.orderTypes, days: f.days,
      timeFrom: f.timeFrom || null, timeTo: f.timeTo || null, startDate: f.startDate, endDate: f.endDate, usageLimit: Number(f.usageLimit || 0), perCustomerLimit: Number(f.perCustomerLimit || 0) };
    try { await api(offer ? `/offers/${offer.id}` : '/offers', { method: offer ? 'PUT' : 'POST', body: JSON.stringify(body) }); toast.success(offer ? 'Offer updated.' : 'Offer created.'); onSaved(); onClose(); }
    catch (e) { setEr(e.message || 'Could not save the offer.'); setBusy(false); }
  };

  return (
    <Modal open={open} onClose={onClose} size="lg" title={offer ? `Edit ${offer.code}` : 'New offer'} subtitle="Staff pick this offer at billing. The server works out the discount, so it can’t be changed at the till."
      footer={<><span className="mr-auto hidden text-xs text-slate-500 sm:inline">{sentence(f)}</span><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy} onClick={save}>{busy ? 'Saving…' : offer ? 'Save changes' : 'Create offer'}</button></>}>
      {er && <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{er}</div>}
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Code *"><input className="input font-mono uppercase" maxLength={20} value={f.code} disabled={!!offer && offer.stats.redemptions > 0} onChange={(e) => setF({ ...f, code: e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, '') })} placeholder="WELCOME10" />{offer && offer.stats.redemptions > 0 && <p className="mt-1 text-xs text-slate-500">The code is locked because the offer has been used.</p>}</Field>
        <Field label="Name *"><input className="input" maxLength={80} value={f.name} onChange={set('name')} placeholder="Welcome offer" /></Field>
        <Field label="Description (shown to staff)" className="sm:col-span-2"><input className="input" maxLength={240} value={f.description} onChange={set('description')} placeholder="10% off your first order with us" /></Field>

        <Field label="Discount type"><select className="input" value={f.type} onChange={set('type')}><option value="Percent">Percentage off</option><option value="Flat">Flat amount off (₹)</option></select></Field>
        <Field label={f.type === 'Percent' ? 'Percentage (%) *' : 'Amount (₹) *'}><input className="input" type="number" min="0" max={f.type === 'Percent' ? 100 : undefined} value={f.value} onChange={set('value')} /></Field>
        {f.type === 'Percent' && <Field label="Maximum discount (₹, optional)"><input className="input" type="number" min="0" value={f.maxDiscount} onChange={set('maxDiscount')} placeholder="No cap" /></Field>}
        <Field label="Minimum order (₹, optional)"><input className="input" type="number" min="0" value={f.minOrder} onChange={set('minOrder')} placeholder="None" /></Field>

        <div className="sm:col-span-2">
          <p className="label">Applies to</p>
          <div className="flex flex-wrap gap-2">{[['Order', 'Whole order'], ['Category', 'Menu categories'], ['Items', 'Specific items']].map(([k, label]) => <Chip key={k} on={f.appliesTo === k} onClick={() => setF({ ...f, appliesTo: k, targets: [] })}>{label}</Chip>)}</div>
          {f.appliesTo === 'Category' && <div className="mt-3 flex flex-wrap gap-2">{categories.map((c) => <Chip key={c} on={f.targets.includes(c)} onClick={() => setF({ ...f, targets: toggle(f.targets, c) })}>{c}</Chip>)}</div>}
          {f.appliesTo === 'Items' && <div className="mt-3 grid max-h-40 gap-1 overflow-y-auto rounded-lg border border-slate-200 p-2 sm:grid-cols-2">{menu.map((m) => <label key={m.id} className="flex items-center gap-2 text-sm"><input type="checkbox" className="accent-brand-700" checked={f.targets.includes(m.id)} onChange={() => setF({ ...f, targets: toggle(f.targets, m.id) })} />{m.emoji} {m.name}</label>)}</div>}
        </div>

        <div className="sm:col-span-2">
          <p className="label">Outlets *</p>
          {isAdmin && <label className="mb-2 flex items-center gap-2 text-sm"><input type="checkbox" className="accent-brand-700" checked={f.allOutlets} onChange={(e) => setF({ ...f, allOutlets: e.target.checked })} />All outlets, including ones added later</label>}
          {!f.allOutlets && <><div className="flex flex-wrap gap-2">{outlets.map((b) => <Chip key={b.id} on={f.branches.includes(b.id)} onClick={() => setF({ ...f, branches: toggle(f.branches, b.id) })}>{b.short || b.name}</Chip>)}</div>
            <button type="button" className="mt-2 text-xs font-semibold text-brand-700 hover:underline" onClick={() => setF({ ...f, branches: f.branches.length === outlets.length ? [] : outlets.map((b) => b.id) })}>{f.branches.length === outlets.length ? 'Clear all' : 'Select all'}</button></>}
        </div>

        <Field label="Valid from *"><input className="input" type="date" value={f.startDate} onChange={set('startDate')} /></Field>
        <Field label="Valid until *"><input className="input" type="date" min={f.startDate} value={f.endDate} onChange={set('endDate')} /></Field>

        <div className="sm:col-span-2">
          <p className="label">Only on these order types <span className="font-normal text-slate-400">(none selected means all)</span></p>
          <div className="flex flex-wrap gap-2">{TYPES.map((t) => <Chip key={t} on={f.orderTypes.includes(t)} onClick={() => setF({ ...f, orderTypes: toggle(f.orderTypes, t) })}>{t}</Chip>)}</div>
        </div>
        <div className="sm:col-span-2">
          <p className="label">Only on these days <span className="font-normal text-slate-400">(none selected means every day)</span></p>
          <div className="flex flex-wrap gap-2">{DAYS.map((d, i) => <Chip key={d} on={f.days.includes(i)} onClick={() => setF({ ...f, days: toggle(f.days, i) })}>{d}</Chip>)}</div>
        </div>
        <Field label="Time window from (optional)"><input className="input" type="time" value={f.timeFrom} onChange={set('timeFrom')} /></Field>
        <Field label="Time window until"><input className="input" type="time" value={f.timeTo} onChange={set('timeTo')} /></Field>
        <Field label="Total uses allowed (0 = unlimited)"><input className="input" type="number" min="0" value={f.usageLimit} onChange={set('usageLimit')} placeholder="Unlimited" /></Field>
        <Field label="Uses per customer (0 = unlimited)"><input className="input" type="number" min="0" value={f.perCustomerLimit} onChange={set('perCustomerLimit')} placeholder="Unlimited" /></Field>
      </div>
    </Modal>
  );
}
