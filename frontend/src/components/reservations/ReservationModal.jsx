import { useEffect, useState } from 'react';
import { api } from '../../api';
import { useToast } from '../../context/ToastContext';
import Modal from '../ui/Modal';
import { Field } from '../ui/misc';

const DURATIONS = [60, 90, 120, 150, 180];
const SOURCES = ['Phone', 'Walk-in', 'Online', 'Other'];

/** New or edited booking. Free times come from the server, which knows every table, so staff can't pick a time that will fail. */
export default function ReservationModal({ open, onClose, onSaved, branchId, settings, tables, date, existing, preset }) {
  const toast = useToast();
  const editing = !!existing;
  const [f, setF] = useState(null);
  const [slots, setSlots] = useState(null);
  const [er, setEr] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setEr(''); setBusy(false); setSlots(null);
    if (existing) setF({ customer: existing.customer, phone: existing.phone, partySize: String(existing.partySize), date: existing.date, time: existing.time, durationMin: String(mins(existing.endTime) - mins(existing.time)), tableId: existing.tableId, notes: existing.notes, source: existing.source });
    else setF({ customer: '', phone: '', partySize: '2', date, time: preset?.time || '', durationMin: String(settings.defaultDuration), tableId: preset?.tableId || '', notes: '', source: 'Phone' });
  }, [open, existing, date, preset, settings.defaultDuration]); // eslint-disable-line react-hooks/exhaustive-deps

  const party = Number(f?.partySize) || 0;
  useEffect(() => {
    if (!open || !f || party < 1 || party > settings.maxParty || !f.date) { setSlots(null); return undefined; }
    let stop = false;
    const timer = setTimeout(() => {
      api(`/reservations/availability?branchId=${branchId}&date=${f.date}&partySize=${party}&durationMin=${f.durationMin}`).then((r) => { if (!stop) setSlots(r.slots); }).catch(() => { if (!stop) setSlots([]); });
    }, 250);
    return () => { stop = true; clearTimeout(timer); };
  }, [open, branchId, f?.date, party, f?.durationMin, settings.maxParty]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!f) return null;
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const fits = tables.filter((t) => t.status === 'Active' && t.capacity >= party);
  const saved = slots && f.time && slots.some((s) => s.time === f.time);

  const save = async () => {
    setEr('');
    if (f.customer.trim().length < 2) return setEr('Enter the guest’s name.');
    if (!/^\d{10}$/.test(f.phone.replace(/\D/g, ''))) return setEr('Enter a 10-digit phone number.');
    if (party < 1) return setEr('Enter how many guests.');
    if (party > settings.maxParty) return setEr(`The largest party we take online is ${settings.maxParty}. Speak to the manager for bigger groups.`);
    if (!f.time) return setEr('Choose a time.');
    setBusy(true);
    const body = { branchId, customer: f.customer.trim(), phone: f.phone.replace(/\D/g, ''), partySize: party, date: f.date, time: f.time, durationMin: Number(f.durationMin), tableId: f.tableId || null, notes: f.notes.trim(), source: f.source };
    try { await api(editing ? `/reservations/${existing.id}` : '/reservations', { method: editing ? 'PUT' : 'POST', body: JSON.stringify(body) }); toast.success(editing ? 'Reservation updated.' : 'Table reserved.'); onSaved(f.date); onClose(); }
    catch (e) { setEr(e.message || 'Could not save the reservation.'); setBusy(false); }
  };

  return (
    <Modal open={open} onClose={onClose} size="lg" title={editing ? `Edit reservation ${existing.id}` : 'New reservation'} subtitle={`Open ${settings.openTime}–${settings.closeTime} · up to ${settings.maxParty} guests · bookable ${settings.advanceDays} days ahead`}
      footer={<><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy} onClick={save}>{busy ? 'Saving…' : editing ? 'Save changes' : 'Reserve table'}</button></>}>
      {er && <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{er}</div>}
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Guest name *"><input className="input" value={f.customer} onChange={set('customer')} placeholder="Full name" /></Field>
        <Field label="Phone *"><input className="input" inputMode="numeric" maxLength={10} value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value.replace(/\D/g, '') })} placeholder="10-digit mobile" /></Field>
        <Field label="Guests *"><input className="input" type="number" min="1" max={settings.maxParty} value={f.partySize} onChange={set('partySize')} /></Field>
        <Field label="Date *"><input className="input" type="date" value={f.date} min={settings.today} onChange={set('date')} /></Field>
        <Field label="Length of stay"><select className="input" value={f.durationMin} onChange={set('durationMin')}>{[...new Set([...DURATIONS, Number(f.durationMin)])].sort((a, b) => a - b).map((m) => <option key={m} value={m}>{m} minutes</option>)}</select></Field>
        <Field label="Booked via"><select className="input" value={f.source} onChange={set('source')}>{SOURCES.map((s) => <option key={s}>{s}</option>)}</select></Field>

        <div className="sm:col-span-2">
          <p className="label">Time * <span className="font-normal text-slate-400">(only times with a free table are shown)</span></p>
          {slots === null ? <p className="text-sm text-slate-500">{party > settings.maxParty ? `Parties over ${settings.maxParty} need the manager.` : 'Checking tables…'}</p>
            : slots.length ? <div className="flex flex-wrap gap-2">{slots.map((s) => <button key={s.time} type="button" aria-pressed={f.time === s.time} onClick={() => setF({ ...f, time: s.time })} title={`${s.tables} table${s.tables === 1 ? '' : 's'} free · best fit ${s.best} (${s.bestCapacity} seats)`}
              className={`rounded-lg border px-3 py-1.5 text-sm font-medium ${f.time === s.time ? 'border-brand-600 bg-brand-700 text-white' : 'border-slate-200 text-slate-700 hover:bg-slate-50'}`}>{s.time}</button>)}</div>
              : <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">No table is free for {party} guests on this date. Try another date, fewer guests or a shorter stay.</p>}
          {editing && f.time && slots && !saved && <p className="mt-2 text-xs text-slate-500">Current time {f.time} is kept unless you pick another. It may not appear above because this booking already holds the table.</p>}
        </div>

        <Field label="Table"><select className="input" value={f.tableId} onChange={set('tableId')}><option value="">Auto: best-fitting table</option>{fits.map((t) => <option key={t.id} value={t.id}>{t.name} · {t.capacity} seats · {t.area}</option>)}</select></Field>
        <Field label="Notes"><input className="input" maxLength={240} value={f.notes} onChange={set('notes')} placeholder="Birthday, high chair, window seat…" /></Field>
      </div>
    </Modal>
  );
}

function mins(t) { return Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5)); }
