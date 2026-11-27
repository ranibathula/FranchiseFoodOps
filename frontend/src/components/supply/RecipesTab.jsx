import { useMemo, useState } from 'react';
import { Pencil, Plus, Trash2, X } from 'lucide-react';
import { api } from '../../api';
import { useData } from '../../context/DataContext';
import { useToast } from '../../context/ToastContext';
import { useScope, usePagination } from '../../hooks';
import { fmtINR } from '../../utils/format';
import ConfirmDialog from '../ui/ConfirmDialog';
import Modal from '../ui/Modal';
import Pagination from '../ui/Pagination';
import { EmptyState, Field } from '../ui/misc';

const blankLine = (inv) => ({ key: inv ? `${inv.name}|${inv.unit}` : '', quantityPerServing: '0.1' });

export default function RecipesTab({ records, branchName, reload }) {
  const { menu, inventory, ready } = useData();
  const { scopeBranches, ids } = useScope();
  const toast = useToast();
  const [editor, setEditor] = useState(null);
  const [removing, setRemoving] = useState(null);
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState('');
  const rows = records.filter((r) => ids.includes(r.branchId) && `${r.menuName} ${r.branchName}`.toLowerCase().includes(query.toLowerCase()));
  const page = usePagination(rows, 8);
  const branchStock = (branchId) => inventory.filter((i) => i.branchId === branchId);
  const menuAt = (branchId) => menu.filter((m) => m.branches.includes(branchId));
  const withoutRecipe = useMemo(() => (branchId) => menuAt(branchId).filter((m) => !records.some((r) => r.menuItemId === m.id && r.branchId === branchId)), [menu, records]); // eslint-disable-line react-hooks/exhaustive-deps

  const openNew = () => {
    const branchId = scopeBranches[0]?.id || '';
    const free = withoutRecipe(branchId);
    setEditor({ isNew: true, branchId, menuItemId: free[0]?.id || menuAt(branchId)[0]?.id || '', lines: [blankLine(branchStock(branchId)[0])] });
  };
  const openEdit = (r) => setEditor({ isNew: false, branchId: r.branchId, menuItemId: r.menuItemId, lines: r.ingredients.map((l) => ({ key: `${l.ingredientName}|${l.unit}`, quantityPerServing: String(l.quantityPerServing) })) });

  const optionsFor = (branchId, lines) => {
    const known = branchStock(branchId).map((i) => `${i.name}|${i.unit}`);
    return [...new Set([...known, ...lines.map((l) => l.key).filter(Boolean)])];
  };
  const save = async () => {
    const lines = editor.lines.filter((l) => l.key);
    const keys = lines.map((l) => l.key.toLowerCase());
    if (!editor.menuItemId) return toast.error('Choose a menu item.');
    if (!lines.length) return toast.error('Add at least one ingredient.');
    if (new Set(keys).size !== keys.length) return toast.error('Each ingredient can only appear once.');
    if (lines.some((l) => !(Number(l.quantityPerServing) > 0))) return toast.error('Quantities per serving must be above zero.');
    setBusy(true);
    try {
      const ingredients = lines.map((l) => { const [ingredientName, unit] = l.key.split('|'); return { ingredientName, unit, quantityPerServing: Number(l.quantityPerServing) }; });
      await api(`/recipes/${editor.menuItemId}/${editor.branchId}`, { method: 'PUT', body: JSON.stringify({ menuItemId: editor.menuItemId, ingredients }) });
      toast.success('Recipe saved.'); setEditor(null); await reload();
    } catch (e) { toast.error(e.message || 'Could not save recipe.'); } finally { setBusy(false); }
  };
  const remove = async () => {
    try { await api(`/recipes/${removing.menuItemId}/${removing.branchId}`, { method: 'DELETE' }); toast.success('Recipe removed. Orders for this item will no longer deduct stock.'); await reload(); }
    catch (e) { toast.error(e.message || 'Could not remove recipe.'); } finally { setRemoving(null); }
  };
  const missingStock = editor ? editor.lines.filter((l) => l.key && !branchStock(editor.branchId).some((i) => `${i.name}|${i.unit}` === l.key)) : [];

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-4">
        <input className="input max-w-xs" placeholder="Search menu item or outlet" value={query} onChange={(e) => setQuery(e.target.value)} />
        <button className="btn-primary" onClick={openNew}><Plus size={16} /> Add recipe</button>
      </div>
      {rows.length ? <div className="overflow-x-auto"><table className="w-full min-w-[860px]">
        <thead><tr><th className="th">Menu item</th><th className="th">Outlet</th><th className="th">Ingredients per serving</th><th className="th">Cost / serving</th><th className="th">Food cost</th><th className="th">Action</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{page.slice.map((r) => {
          const foodCost = r.menuPrice ? Math.round((r.costPerServing / r.menuPrice) * 100) : null;
          return <tr key={`${r.menuItemId}:${r.branchId}`} className="hover:bg-slate-50/70">
            <td className="td font-semibold text-slate-900">{r.menuName}<p className="text-xs font-normal text-slate-500">Price {fmtINR(r.menuPrice)}</p></td><td className="td">{r.branchName}</td>
            <td className="td text-slate-700">{r.ingredients.map((l) => `${l.ingredientName}: ${l.quantityPerServing} ${l.unit}`).join(' · ')}</td>
            <td className="td font-medium">{r.costPerServing ? `₹${r.costPerServing.toFixed(2)}` : <span className="text-xs font-normal text-slate-400">No purchases yet</span>}</td>
            <td className="td">{foodCost !== null && r.costPerServing ? <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${foodCost > 40 ? 'bg-red-50 text-red-700 ring-red-200' : foodCost > 30 ? 'bg-amber-50 text-amber-800 ring-amber-200' : 'bg-emerald-50 text-emerald-700 ring-emerald-200'}`}>{foodCost}%</span> : '—'}</td>
            <td className="td"><div className="flex gap-1"><button className="btn-ghost px-2.5 py-1.5 text-xs" onClick={() => openEdit(r)}><Pencil size={13} /> Edit</button><button className="icon-btn" aria-label={`Delete recipe for ${r.menuName}`} onClick={() => setRemoving(r)}><Trash2 size={15} /></button></div></td></tr>;
        })}</tbody></table></div> : <EmptyState title="No recipes configured" text="Add recipes so completing an order deducts the right ingredients from stock." />}
      <Pagination {...page} onChange={page.setPage} />

      <ConfirmDialog open={!!removing} title="Delete recipe?" message={`Delete the ${removing?.menuName || ''} recipe at ${removing?.branchName || 'this outlet'}? Completed orders will stop deducting its ingredients.`} onConfirm={remove} onCancel={() => setRemoving(null)} />
      <Modal open={!!editor} onClose={() => setEditor(null)} size="md" title={editor?.isNew ? 'Add recipe' : 'Edit recipe'} subtitle="Quantities are per serving and are deducted from this outlet when an order is completed"
        footer={<><button className="btn-ghost" onClick={() => setEditor(null)}>Cancel</button><button className="btn-primary" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save recipe'}</button></>}>
        {editor && <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Outlet"><select className="input" disabled={!editor.isNew} value={editor.branchId} onChange={(e) => { const branchId = e.target.value; setEditor({ ...editor, branchId, menuItemId: (withoutRecipe(branchId)[0] || menuAt(branchId)[0])?.id || '', lines: [blankLine(branchStock(branchId)[0])] }); }}>{scopeBranches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>
            <Field label="Menu item"><select className="input" disabled={!editor.isNew} value={editor.menuItemId} onChange={(e) => setEditor({ ...editor, menuItemId: e.target.value })}>{(editor.isNew ? menuAt(editor.branchId) : menu).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></Field>
          </div>
          <div>
            <p className="label">Ingredients per serving</p>
            <div className="space-y-2">{editor.lines.map((line, i) => <div key={i} className="grid grid-cols-[1fr_7rem_2.25rem] items-center gap-2">
              <select aria-label="Ingredient" className="input" value={line.key} onChange={(e) => setEditor({ ...editor, lines: editor.lines.map((l, j) => j === i ? { ...l, key: e.target.value } : l) })}>
                <option value="">Choose ingredient</option>{optionsFor(editor.branchId, editor.lines).map((k) => <option key={k} value={k}>{k.replace('|', ' · ')}</option>)}</select>
              <input aria-label="Quantity per serving" className="input" type="number" min="0" step="0.01" value={line.quantityPerServing} onChange={(e) => setEditor({ ...editor, lines: editor.lines.map((l, j) => j === i ? { ...l, quantityPerServing: e.target.value } : l) })} />
              <button className="icon-btn" aria-label="Remove ingredient" onClick={() => setEditor({ ...editor, lines: editor.lines.filter((_, j) => j !== i) })}><X size={16} /></button></div>)}</div>
            <button className="btn-ghost mt-3 px-3 py-1.5 text-xs" onClick={() => setEditor({ ...editor, lines: [...editor.lines, blankLine()] })}><Plus size={13} /> Add ingredient</button>
            {ready && missingStock.length > 0 && <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-900">{missingStock.map((l) => l.key.split('|')[0]).join(', ')} {missingStock.length === 1 ? 'has' : 'have'} no stock record at this outlet, so completing orders will be blocked until you add {missingStock.length === 1 ? 'it' : 'them'} in Inventory.</p>}
          </div>
        </div>}
      </Modal>
    </>
  );
}
