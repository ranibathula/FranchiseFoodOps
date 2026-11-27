import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ClipboardList, MessageSquareText, Receipt, Truck, Utensils } from 'lucide-react';
import { api } from '../api';
import { useData } from '../context/DataContext';
import RecipesTab from '../components/supply/RecipesTab';
import SuppliersTab from '../components/supply/SuppliersTab';
import PurchasesTab from '../components/supply/PurchasesTab';
import ExpensesTab from '../components/supply/ExpensesTab';
import FeedbackTab from '../components/supply/FeedbackTab';
import { PageHeader } from '../components/ui/misc';

const TABS = [['recipes', 'Recipes', Utensils], ['suppliers', 'Suppliers', Truck], ['purchases', 'Purchases', ClipboardList], ['expenses', 'Expenses', Receipt], ['feedback', 'Customer feedback', MessageSquareText]];

export default function Supply() {
  const { branches } = useData();
  const [searchParams, setSearchParams] = useSearchParams();
  const requested = searchParams.get('tab');
  const tab = TABS.some(([key]) => key === requested) ? requested : 'recipes';
  const [records, setRecords] = useState({ recipes: [], suppliers: [], purchases: [], expenses: [], feedback: [] });
  const [loadError, setLoadError] = useState('');
  const [loading, setLoading] = useState(true);

  const reload = useCallback(async () => {
    setLoadError('');
    try {
      const [recipes, suppliers, purchases, expenses, feedback] = await Promise.all([api('/recipes'), api('/suppliers'), api('/purchases'), api('/expenses'), api('/feedback')]);
      setRecords({ recipes, suppliers, purchases, expenses, feedback });
    } catch (error) { setLoadError(error.message || 'Could not load operations data.'); } finally { setLoading(false); }
  }, []);
  useEffect(() => { reload(); }, [reload]);

  const branchName = (id) => branches.find((b) => b.id === id)?.short || branches.find((b) => b.id === id)?.name || 'Unknown outlet';
  const shared = { branchName, reload };
  return <>
    <PageHeader title="Operations & supply" subtitle="Recipes, suppliers, purchasing, expenses and customer feedback" />
    <div className="mb-5 flex flex-wrap gap-2" role="tablist" aria-label="Operations sections">{TABS.map(([key, label, Icon]) => <button key={key} role="tab" aria-selected={tab === key} onClick={() => setSearchParams({ tab: key })} className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-sm font-medium ${tab === key ? 'border-brand-300 bg-brand-50 text-brand-800' : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'}`}><Icon size={15} />{label}</button>)}</div>
    {loadError && <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{loadError}</div>}
    <section className="card overflow-hidden">
      {loading ? <div className="p-8 text-center text-sm text-slate-500">Loading operations data…</div> : <>
        {tab === 'recipes' && <RecipesTab records={records.recipes} {...shared} />}
        {tab === 'suppliers' && <SuppliersTab records={records.suppliers} {...shared} />}
        {tab === 'purchases' && <PurchasesTab records={records.purchases} suppliers={records.suppliers} {...shared} />}
        {tab === 'expenses' && <ExpensesTab records={records.expenses} {...shared} />}
        {tab === 'feedback' && <FeedbackTab records={records.feedback} {...shared} />}
      </>}
    </section>
  </>;
}
