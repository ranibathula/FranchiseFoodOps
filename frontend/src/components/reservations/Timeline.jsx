import { useEffect, useMemo, useRef } from 'react';

const mins = (t) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
const hhmm = (m) => `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
const LABEL_W = 132;
const BLOCK = {
  Confirmed: 'bg-sky-100 text-sky-900 ring-sky-300 hover:bg-sky-200',
  Seated: 'bg-emerald-500 text-white ring-emerald-600 hover:bg-emerald-600',
  Completed: 'bg-slate-200 text-slate-600 ring-slate-300 hover:bg-slate-300',
  'No-show': 'bg-red-100 text-red-800 ring-red-300 hover:bg-red-200',
  Cancelled: 'bg-white text-slate-400 ring-slate-200 line-through hover:bg-slate-50',
};

/** Floor timeline: one row per table, time running left to right. Click a booking to open it, or an empty stretch to start a new one. */
export default function Timeline({ tables, reservations, settings, date, nowMinutes, onOpen, onNew, showCancelled }) {
  const open = mins(settings.openTime), close = mins(settings.closeTime), span = close - open;
  const hourMarks = useMemo(() => { const out = []; for (let m = Math.ceil(open / 60) * 60; m < close; m += 60) out.push(m); return out; }, [open, close]);
  const byTable = useMemo(() => { const map = {}; reservations.forEach((r) => { if (showCancelled || (r.status !== 'Cancelled')) (map[r.tableId] ||= []).push(r); }); return map; }, [reservations, showCancelled]);
  const pct = (m) => `${((m - open) / span) * 100}%`;
  const nowLine = nowMinutes !== null && nowMinutes >= open && nowMinutes <= close;
  const minWidth = Math.max(720, (span / 60) * 84);

  // open the view where the action is: the current time today, otherwise the first booking of the day
  const scroller = useRef(null);
  const firstStart = useMemo(() => reservations.length ? Math.min(...reservations.map((r) => mins(r.time))) : open, [reservations, open]);
  useEffect(() => {
    if (!scroller.current) return;
    const anchor = nowMinutes !== null ? nowMinutes : firstStart;
    scroller.current.scrollLeft = Math.max(0, ((anchor - open) / span) * minWidth - 120);
  }, [date, nowMinutes === null, tables.length, open, close]); // eslint-disable-line react-hooks/exhaustive-deps

  const clickRow = (e, table) => {
    if (e.target !== e.currentTarget) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const raw = open + ((e.clientX - rect.left) / rect.width) * span;
    const step = settings.slotMinutes || 30;
    onNew({ tableId: table.id, time: hhmm(Math.max(open, Math.min(close - step, Math.floor(raw / step) * step))) });
  };

  if (!tables.length) return null;
  return (
    <div ref={scroller} className="overflow-x-auto" role="region" aria-label="Table timeline">
      <div style={{ minWidth: minWidth + LABEL_W }}>
        <div className="flex border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
          <div className="sticky left-0 z-20 shrink-0 border-r border-slate-200 bg-slate-50 px-3 py-2 font-semibold" style={{ width: LABEL_W }}>Table</div>
          <div className="relative h-8 flex-1">{hourMarks.map((m) => <span key={m} className="absolute top-2 -translate-x-1/2" style={{ left: pct(m) }}>{hhmm(m)}</span>)}</div>
        </div>
        {tables.map((t) => (
          <div key={t.id} className={`flex border-b border-slate-100 ${t.status === 'Inactive' ? 'opacity-50' : ''}`}>
            <div className="sticky left-0 z-10 flex shrink-0 flex-col justify-center border-r border-slate-200 bg-white px-3 py-1.5" style={{ width: LABEL_W }}>
              <span className="text-sm font-semibold text-slate-800">{t.name} <span className="font-normal text-slate-400">· {t.capacity} seats</span></span>
              <span className="text-[11px] text-slate-500">{t.area}{t.status === 'Inactive' ? ' · out of service' : ''}</span>
            </div>
            <div className="relative h-14 flex-1 cursor-pointer hover:bg-slate-50/60" onClick={(e) => t.status === 'Active' && clickRow(e, t)} title={t.status === 'Active' ? 'Click an empty stretch to add a booking' : ''}>
              {hourMarks.map((m) => <span key={m} className="pointer-events-none absolute top-0 h-full border-l border-slate-100" style={{ left: pct(m) }} />)}
              {nowLine && <span className="pointer-events-none absolute top-0 z-10 h-full w-px bg-red-500" style={{ left: pct(nowMinutes) }} />}
              {(byTable[t.id] || []).map((r) => (
                <button key={r.id} type="button" onClick={() => onOpen(r)} title={`${r.customer} · party of ${r.partySize} · ${r.time}–${r.endTime} · ${r.status}`}
                  className={`absolute top-1.5 h-11 overflow-hidden rounded-md px-2 text-left text-xs shadow-sm ring-1 ring-inset transition ${BLOCK[r.status] || BLOCK.Confirmed}`}
                  style={{ left: pct(mins(r.time)), width: `${Math.max(((mins(r.endTime) - mins(r.time)) / span) * 100, 2.5)}%` }}>
                  <span className="block truncate font-semibold">{r.customer}</span>
                  <span className="block truncate opacity-80">{r.partySize} guests · {r.time}</span>
                </button>))}
            </div>
          </div>))}
      </div>
    </div>
  );
}
export { mins, hhmm };
