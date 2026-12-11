import { useEffect, useState } from 'react';
import { CalendarClock, Check, Pencil, Phone, StickyNote, UserX, Users, X } from 'lucide-react';
import { api } from '../../api';
import { useToast } from '../../context/ToastContext';
import Modal from '../ui/Modal';
import StatusBadge from '../ui/StatusBadge';
import { Field } from '../ui/misc';

const ACTIONS = { Seated: 'Seat guests', Completed: 'Mark completed', Cancelled: 'Cancel booking', 'No-show': 'Record no-show' };

export default function ReservationDetail({ reservation, onClose, onChanged, onEdit }) {
  const toast = useToast();
  const [pending, setPending] = useState(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [er, setEr] = useState('');
  useEffect(() => { setPending(null); setReason(''); setEr(''); setBusy(false); }, [reservation]);
  if (!reservation) return null;
  const r = reservation;

  const run = async (status) => {
    setBusy(true); setEr('');
    try { await api(`/reservations/${r.id}/status`, { method: 'POST', body: JSON.stringify({ status, reason }) }); toast.success(status === 'Seated' ? `${r.customer}’s party is seated.` : `Marked ${status.toLowerCase()}.`); await onChanged(); onClose(); }
    catch (e) { setEr(e.message || 'That change is not allowed.'); setBusy(false); }
  };
  const needsReason = pending === 'Cancelled' || pending === 'No-show';

  return (
    <Modal open onClose={onClose} size="md" title={r.customer} subtitle={`${r.id} · ${r.tableName} (${r.tableCapacity} seats)`}
      footer={r.status === 'Confirmed' || r.status === 'Seated' ? (
        pending ? <><button className="btn-ghost" onClick={() => { setPending(null); setEr(''); }}>Back</button><button className={pending === 'Cancelled' || pending === 'No-show' ? 'btn-primary !bg-red-600 hover:!bg-red-700' : 'btn-primary'} disabled={busy} onClick={() => run(pending)}>{busy ? 'Saving…' : ACTIONS[pending]}</button></>
          : <>{r.status === 'Confirmed' && <><button className="btn-ghost" onClick={() => onEdit(r)}><Pencil size={14} /> Edit</button><button className="btn-ghost" onClick={() => setPending('No-show')}><UserX size={14} /> No-show</button><button className="btn-ghost" onClick={() => setPending('Cancelled')}><X size={14} /> Cancel</button><button className="btn-primary" disabled={busy} onClick={() => run('Seated')}><Check size={14} /> Seat now</button></>}
            {r.status === 'Seated' && <button className="btn-primary" disabled={busy} onClick={() => run('Completed')}><Check size={14} /> Mark completed</button>}</>
      ) : <button className="btn-primary" onClick={onClose}>Close</button>}>
      {er && <div role="alert" className="mb-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{er}</div>}
      <div className="flex items-center gap-2"><StatusBadge status={r.status} /><span className="text-xs text-slate-500">Booked via {r.source}</span></div>
      <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">
        <div className="flex items-center gap-2"><CalendarClock size={16} className="text-slate-400" /><span><b>{r.time}–{r.endTime}</b> · {new Date(`${r.date}T00:00:00`).toLocaleDateString('en-IN', { weekday: 'short', day: '2-digit', month: 'short' })}</span></div>
        <div className="flex items-center gap-2"><Users size={16} className="text-slate-400" /><span><b>{r.partySize}</b> guest{r.partySize === 1 ? '' : 's'}</span></div>
        <div className="flex items-center gap-2"><Phone size={16} className="text-slate-400" /><a className="font-medium text-brand-700 hover:underline" href={`tel:${r.phone}`}>{r.phone}</a></div>
        {r.notes && <div className="flex items-start gap-2 sm:col-span-2"><StickyNote size={16} className="mt-0.5 text-slate-400" /><span>{r.notes}</span></div>}
        {r.cancelReason && <p className="text-slate-600 sm:col-span-2"><b>Reason:</b> {r.cancelReason}</p>}
      </dl>
      {r.status === 'Seated' && <p className="mt-4 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-900">Seated. When the party leaves, mark it completed so the table can be booked again.</p>}
      {needsReason && <div className="mt-4"><Field label={pending === 'Cancelled' ? 'Reason for cancelling (optional)' : 'Note (optional)'}><input className="input" maxLength={240} value={reason} onChange={(e) => setReason(e.target.value)} placeholder={pending === 'Cancelled' ? 'e.g. Guest called to cancel' : 'e.g. Phone went unanswered'} /></Field></div>}
    </Modal>
  );
}
