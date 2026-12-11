import { useEffect, useState } from 'react';
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { api } from '../../api';
import { useToast } from '../../context/ToastContext';
import ConfirmDialog from '../ui/ConfirmDialog';
import Modal from '../ui/Modal';
import StatusBadge from '../ui/StatusBadge';
import { EmptyState, Field } from '../ui/misc';

const AREAS = ['Indoor', 'Outdoor', 'Window', 'Private', 'Bar'];

function SettingsCard({ branchId, settings, onSaved }) {
  const toast = useToast();
  const [f, setF] = useState(settings);
  const [busy, setBusy] = useState(false);
  useEffect(() => setF(settings), [settings]);
  const set = (k, num) => (e) => setF({ ...f, [k]: num ? Number(e.target.value) : e.target.value });
  const save = async () => {
    setBusy(true);
    try { await api(`/reservation-settings/${branchId}`, { method: 'PUT', body: JSON.stringify(f) }); toast.success('Reservation settings saved.'); await onSaved(); }
    catch (e) { toast.error(e.message || 'Could not save settings.'); } finally { setBusy(false); }
  };
  return (
    <section className="card p-5">
      <h2 className="font-semibold">Opening hours and booking rules</h2><p className="text-xs text-slate-500">These control which times can be booked.</p>
      <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Opens"><input className="input" type="time" value={f.openTime} onChange={set('openTime')} /></Field>
        <Field label="Last seating ends by (closing)"><input className="input" type="time" value={f.closeTime} onChange={set('closeTime')} /></Field>
        <Field label="Time slots every"><select className="input" value={f.slotMinutes} onChange={set('slotMinutes', true)}>{[15, 30, 60].map((m) => <option key={m} value={m}>{m} minutes</option>)}</select></Field>
        <Field label="Default stay (minutes)"><input className="input" type="number" min="30" max="240" step="15" value={f.defaultDuration} onChange={set('defaultDuration', true)} /></Field>
        <Field label="Largest party"><input className="input" type="number" min="1" max="50" value={f.maxParty} onChange={set('maxParty', true)} /></Field>
        <Field label="Bookable days ahead"><input className="input" type="number" min="1" max="180" value={f.advanceDays} onChange={set('advanceDays', true)} /></Field>
      </div>
      <div className="mt-4 flex justify-end"><button className="btn-primary" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save settings'}</button></div>
    </section>
  );
}

export default function TablesPanel({ branchId, tables, settings, reload }) {
  const toast = useToast();
  const [form, setForm] = useState(null);
  const [removing, setRemoving] = useState(null);
  const [busy, setBusy] = useState(false);
  const [er, setEr] = useState('');

  const save = async () => {
    setEr('');
    if (!form.name.trim()) return setEr('Give the table a name or number.');
    if (!(Number(form.capacity) >= 1)) return setEr('Enter how many people it seats.');
    setBusy(true);
    try {
      const body = { branchId, name: form.name.trim(), capacity: Number(form.capacity), area: form.area, status: form.status };
      await api(form.id ? `/dining-tables/${form.id}` : '/dining-tables', { method: form.id ? 'PUT' : 'POST', body: JSON.stringify(body) });
      toast.success(form.id ? 'Table updated.' : 'Table added.'); setForm(null); await reload();
    } catch (e) { setEr(e.message || 'Could not save the table.'); } finally { setBusy(false); }
  };
  const remove = async () => {
    try { await api(`/dining-tables/${removing.id}`, { method: 'DELETE' }); toast.success('Table deleted.'); await reload(); }
    catch (e) { toast.error(e.message || 'Could not delete the table.'); } finally { setRemoving(null); }
  };
  const seats = tables.filter((t) => t.status === 'Active').reduce((n, t) => n + t.capacity, 0);

  return (
    <div className="space-y-6">
      <SettingsCard branchId={branchId} settings={settings} onSaved={reload} />
      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4"><div><h2 className="font-semibold">Tables</h2><p className="text-xs text-slate-500">{tables.filter((t) => t.status === 'Active').length} in service · {seats} seats</p></div>
          <button className="btn-primary" onClick={() => { setEr(''); setForm({ name: '', capacity: '4', area: 'Indoor', status: 'Active' }); }}><Plus size={16} /> Add table</button></div>
        {tables.length ? <div className="overflow-x-auto"><table className="w-full min-w-[560px]"><thead><tr><th className="th">Table</th><th className="th">Seats</th><th className="th">Area</th><th className="th">Status</th><th className="th">Action</th></tr></thead>
          <tbody className="divide-y divide-slate-100">{tables.map((t) => <tr key={t.id} className="hover:bg-slate-50/70"><td className="td font-semibold text-slate-900">{t.name}</td><td className="td">{t.capacity}</td><td className="td">{t.area}</td><td className="td"><StatusBadge status={t.status === 'Active' ? 'Active' : 'Inactive'} /></td>
            <td className="td"><div className="flex gap-1"><button className="btn-ghost px-2.5 py-1.5 text-xs" onClick={() => { setEr(''); setForm({ ...t }); }}><Pencil size={13} /> Edit</button><button className="icon-btn" aria-label={`Delete table ${t.name}`} onClick={() => setRemoving(t)}><Trash2 size={15} /></button></div></td></tr>)}</tbody></table></div>
          : <EmptyState title="No tables yet" text="Add your tables so bookings can be assigned to them." />}
      </section>
      <ConfirmDialog open={!!removing} title="Delete table?" confirmText="Delete" message={`Delete table ${removing?.name || ''}? Tables with booking history can’t be deleted; mark them Inactive instead.`} onConfirm={remove} onCancel={() => setRemoving(null)} />
      <Modal open={!!form} onClose={() => setForm(null)} size="sm" title={form?.id ? 'Edit table' : 'Add table'} subtitle="A table is never double-booked"
        footer={<><button className="btn-ghost" onClick={() => setForm(null)}>Cancel</button><button className="btn-primary" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save table'}</button></>}>
        {form && <div className="grid gap-4 sm:grid-cols-2">
          {er && <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800 sm:col-span-2">{er}</div>}
          <Field label="Name or number *"><input className="input" maxLength={20} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="T12" /></Field>
          <Field label="Seats *"><input className="input" type="number" min="1" max="50" value={form.capacity} onChange={(e) => setForm({ ...form, capacity: e.target.value })} /></Field>
          <Field label="Area"><select className="input" value={form.area} onChange={(e) => setForm({ ...form, area: e.target.value })}>{AREAS.map((a) => <option key={a}>{a}</option>)}</select></Field>
          <Field label="Status"><select className="input" value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })}><option>Active</option><option>Inactive</option></select></Field>
        </div>}
      </Modal>
    </div>
  );
}
