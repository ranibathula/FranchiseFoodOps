import { useEffect, useMemo, useState } from 'react';
import { BadgePercent, Check, Minus, Plus, Trash2 } from 'lucide-react';
import Modal from '../ui/Modal';
import { Field, Spinner } from '../ui/misc';
import { api } from '../../api';
import { useData } from '../../context/DataContext';
import { useScope } from '../../hooks';
import { TAX_RATE, calcTotals, fmtINR } from '../../utils/format';

const EMPTY = { customer: '', phone: '', branchId: '', type: 'Dine-in', payment: 'UPI', lines: [] };

export default function OrderFormModal({ open, onClose, onSave }) {
  const { menu, hasLiveData } = useData();
  const { scopeBranches } = useScope();
  const branches = scopeBranches.filter((b) => b.status === 'Active');
  const [f, setF] = useState(EMPTY);
  const [er, setEr] = useState({});
  const [saving, setSaving] = useState(false);
  const [offerCode, setOfferCode] = useState('');
  const [preview, setPreview] = useState(null);
  const [manual, setManual] = useState('');
  const [manualMsg, setManualMsg] = useState('');
  useEffect(() => { if (open) { setF({ ...EMPTY, branchId: branches[0]?.id || '', lines: [{ itemId: '', qty: 1 }] }); setEr({}); setSaving(false); setOfferCode(''); setPreview(null); setManual(''); setManualMsg(''); } }, [open]); // eslint-disable-line

  const options = useMemo(() => menu.filter((m) => m.available && m.branches.includes(f.branchId)), [menu, f.branchId]);
  const resolved = f.lines.filter((l) => l.itemId).map((l) => { const m = menu.find((x) => x.id === l.itemId); return { itemId: m.id, name: m.name, price: m.price, qty: l.qty }; });
  const setLine = (i, patch) => setF({ ...f, lines: f.lines.map((l, j) => (j === i ? { ...l, ...patch } : l)) });

  // Ask the server which offers this order can use. It prices the items from the database and applies every rule.
  const signature = JSON.stringify([f.branchId, f.type, f.phone.length === 10 ? f.phone : '', resolved.map((l) => [l.itemId, l.qty])]);
  useEffect(() => {
    if (!open || !hasLiveData || !f.branchId || resolved.length === 0) { setPreview(null); return undefined; }
    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const result = await api('/offers/applicable', { method: 'POST', body: JSON.stringify({ branchId: f.branchId, type: f.type, phone: f.phone.length === 10 ? f.phone : '', lines: resolved.map((l) => ({ itemId: l.itemId, qty: l.qty })) }) });
        if (!cancelled) setPreview(result);
      } catch { if (!cancelled) setPreview(null); }
    }, 300);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [signature, open, hasLiveData]); // eslint-disable-line

  const chosen = preview?.applicable.find((o) => o.code === offerCode);
  useEffect(() => { if (offerCode && preview && !chosen) { setOfferCode(''); setManualMsg('That offer no longer applies to this order.'); } }, [preview]); // eslint-disable-line

  const base = calcTotals(resolved);
  const discount = chosen ? chosen.discount : 0;
  const taxable = Math.round((base.subtotal - discount) * 100) / 100;
  const totals = { subtotal: base.subtotal, discount, tax: Math.round(taxable * TAX_RATE * 100) / 100, total: Math.round(taxable * (1 + TAX_RATE) * 100) / 100 };

  const applyManual = () => {
    const code = manual.trim().toUpperCase();
    if (!code) return;
    const ok = preview?.applicable.find((o) => o.code === code);
    if (ok) { setOfferCode(code); setManual(''); setManualMsg(''); return; }
    const near = preview?.unavailable.find((o) => o.code === code);
    setManualMsg(near ? near.reason : preview ? 'That code cannot be used on this order (it may be expired, paused or for another outlet).' : 'Add an item first so the code can be checked.');
  };

  const submit = async () => {
    const e = {};
    if (!f.customer.trim()) e.customer = 'Customer name is required';
    if (!/^\d{10}$/.test(f.phone)) e.phone = 'Enter a 10-digit phone number';
    if (!f.branchId) e.branchId = 'Select a branch';
    if (resolved.length === 0) e.lines = 'Add at least one food item';
    setEr(e);
    if (Object.keys(e).length) return;
    setSaving(true);
    try { await onSave({ customer: f.customer.trim(), phone: f.phone, branchId: f.branchId, type: f.type, payment: f.payment, lines: resolved, ...(offerCode ? { offerCode } : {}) }); }
    catch (error) { setEr({ form: error.message || 'The order could not be placed.' }); setSaving(false); }
  };

  return (
    <Modal open={open} onClose={onClose} size="lg" title="Create new order" subtitle="Order ID is generated automatically"
      footer={<><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={saving} onClick={submit}>{saving && <Spinner />}Place order · {fmtINR(totals.total)}</button></>}>
      {er.form && <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{er.form}</div>}
      <div className="grid gap-6 lg:grid-cols-5">
        <div className="space-y-4 lg:col-span-3">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Customer name *" error={er.customer}><input className="input" value={f.customer} onChange={(e) => setF({ ...f, customer: e.target.value })} placeholder="Customer full name" /></Field>
            <Field label="Phone *" error={er.phone}><input className="input" inputMode="numeric" maxLength={10} value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value.replace(/\D/g, '') })} placeholder="10-digit mobile" /></Field>
            <Field label="Branch *" error={er.branchId}><select className="input" value={f.branchId} onChange={(e) => { setOfferCode(''); setF({ ...f, branchId: e.target.value, lines: [{ itemId: '', qty: 1 }] }); }}>{branches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Order type"><select className="input" value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })}>{['Dine-in', 'Takeaway', 'Delivery'].map((t) => <option key={t}>{t}</option>)}</select></Field>
              <Field label="Payment"><select className="input" value={f.payment} onChange={(e) => setF({ ...f, payment: e.target.value })}>{['UPI', 'Card', 'Cash'].map((t) => <option key={t}>{t}</option>)}</select></Field>
            </div>
          </div>
          <div>
            <div className="mb-2 flex items-center justify-between"><p className="label !mb-0">Food items *</p><button type="button" className="flex items-center gap-1 text-xs font-semibold text-brand-600" onClick={() => setF({ ...f, lines: [...f.lines, { itemId: '', qty: 1 }] })}><Plus size={14} /> Add item</button></div>
            <div className="space-y-2">{f.lines.map((l, i) => (
              <div key={i} className="flex items-center gap-2">
                <select className="input flex-1" value={l.itemId} onChange={(e) => setLine(i, { itemId: e.target.value })}>
                  <option value="">Select item…</option>{options.map((m) => <option key={m.id} value={m.id}>{m.emoji} {m.name} — {fmtINR(m.price)}</option>)}
                </select>
                <div className="flex items-center rounded-lg border border-slate-200">
                  <button type="button" className="icon-btn" onClick={() => setLine(i, { qty: Math.max(1, l.qty - 1) })}><Minus size={14} /></button>
                  <span className="w-7 text-center text-sm font-semibold">{l.qty}</span>
                  <button type="button" className="icon-btn" onClick={() => setLine(i, { qty: Math.min(20, l.qty + 1) })}><Plus size={14} /></button>
                </div>
                <button type="button" className="icon-btn hover:!text-red-600" disabled={f.lines.length === 1} onClick={() => setF({ ...f, lines: f.lines.filter((_, j) => j !== i) })}><Trash2 size={15} /></button>
              </div>))}</div>
            {er.lines && <p className="mt-1 text-xs text-red-600">{er.lines}</p>}
          </div>

          {hasLiveData && resolved.length > 0 && (
            <div>
              <p className="label flex items-center gap-1.5"><BadgePercent size={14} className="text-brand-700" /> Offers</p>
              {preview && preview.applicable.length > 0 ? (
                <div className="space-y-2" role="radiogroup" aria-label="Offers">
                  <button type="button" role="radio" aria-checked={!offerCode} onClick={() => setOfferCode('')} className={`flex w-full items-center justify-between rounded-lg border px-3 py-2 text-left text-sm ${!offerCode ? 'border-brand-300 bg-brand-50' : 'border-slate-200 hover:bg-slate-50'}`}><span className="text-slate-700">No offer</span>{!offerCode && <Check size={15} className="text-brand-700" />}</button>
                  {preview.applicable.map((o) => (
                    <button key={o.code} type="button" role="radio" aria-checked={offerCode === o.code} onClick={() => { setOfferCode(o.code); setManualMsg(''); }} className={`flex w-full items-center justify-between gap-3 rounded-lg border px-3 py-2 text-left text-sm ${offerCode === o.code ? 'border-brand-300 bg-brand-50' : 'border-slate-200 hover:bg-slate-50'}`}>
                      <span className="min-w-0"><span className="flex flex-wrap items-center gap-2"><span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs font-semibold">{o.code}</span><span className="font-medium text-slate-800">{o.name}</span>{o.code === preview.best && <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold uppercase text-emerald-800">Best saving</span>}</span><span className="block truncate text-xs text-slate-500">{o.summary}{o.description ? ` · ${o.description}` : ''}</span></span>
                      <span className="shrink-0 font-semibold text-emerald-700">-{fmtINR(o.discount)}</span>
                    </button>))}
                </div>
              ) : <p className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-500">{preview ? 'No offer applies to this order yet.' : 'Checking offers…'}</p>}
              {preview?.unavailable.length > 0 && <ul className="mt-2 space-y-0.5 text-xs text-slate-500">{preview.unavailable.slice(0, 3).map((o) => <li key={o.code}><span className="font-mono font-semibold">{o.code}</span>: {o.reason}</li>)}</ul>}
              <div className="mt-3 flex gap-2"><input className="input flex-1 font-mono uppercase" placeholder="Have a code?" value={manual} maxLength={20} onChange={(e) => { setManual(e.target.value.toUpperCase()); setManualMsg(''); }} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); applyManual(); } }} /><button type="button" className="btn-ghost" onClick={applyManual}>Apply</button></div>
              {manualMsg && <p className="mt-1 text-xs text-amber-700">{manualMsg}</p>}
            </div>
          )}
        </div>
        <div className="h-fit rounded-xl bg-slate-50 p-4 lg:col-span-2">
          <h4 className="text-sm font-semibold">Order summary</h4>
          <ul className="mt-3 space-y-2 text-sm">{resolved.length === 0 && <li className="text-slate-400">No items added yet.</li>}{resolved.map((l) => <li key={l.itemId} className="flex justify-between gap-2"><span className="text-slate-600">{l.qty}× {l.name}</span><span className="font-medium">{fmtINR(l.qty * l.price)}</span></li>)}</ul>
          <div className="mt-4 space-y-1.5 border-t border-dashed border-slate-300 pt-3 text-sm">
            <p className="flex justify-between text-slate-600"><span>Subtotal</span><span>{fmtINR(totals.subtotal)}</span></p>
            {discount > 0 && <p className="flex justify-between text-emerald-700"><span>Discount ({offerCode})</span><span>-{fmtINR(discount)}</span></p>}
            <p className="flex justify-between text-slate-600"><span>GST ({TAX_RATE * 100}%)</span><span>{fmtINR(totals.tax)}</span></p>
            <p className="flex justify-between border-t border-slate-200 pt-2 text-base font-bold"><span>Total</span><span className="text-brand-700">{fmtINR(totals.total)}</span></p>
            {discount > 0 && <p className="text-xs text-emerald-700">GST is charged after the discount. The final amount is confirmed by the server.</p>}
          </div>
        </div>
      </div>
    </Modal>
  );
}
