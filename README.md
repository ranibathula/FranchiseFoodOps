# FoodOps — Food Business Operations Platform

One platform. Every outlet. Smarter operations.

## Run locally

Open two terminals from the project folder.

Backend (Python 3.10+):

```powershell
python -m pip install -r backend/requirements.txt
python -m uvicorn main:app --reload --app-dir backend --host 127.0.0.1 --port 8765
```

API docs: http://127.0.0.1:8765/docs

Frontend:

```powershell
cd frontend
npm run dev
```

The Vite development server proxies `/api` to the backend. SQLite is created automatically at `backend/franchiseops.db` and seeded with the project's original branches, menu items, users, and sample orders on first run.

Seeded demo accounts all use password `demo1234`:

- `admin@franchiseops.ai`
- `owner@franchiseops.ai`
- `manager@franchiseops.ai`
- `staff@franchiseops.ai`

Changing the database path: set `FRANCHISE_DB_PATH` before starting Uvicorn. SQLite tables are created and seeded automatically on first run. The API uses additive table creation so existing Module 1 databases keep their saved branches, menus, users and orders.

## What is connected

Branches, menus, orders, inventory, recipes, suppliers, purchases, expenses, customer feedback, attendance records, account-scoped alert read/dismiss state, user accounts, authentication, dashboard metrics and supported assistant answers are stored in SQLite and served by the FastAPI backend. Completing an order deducts its configured recipe ingredients in the same database transaction. Profile name, email and phone edits also update the account record. Attendance status and check-in/out times are saved by employee and date; shift definitions and designation metadata remain browser previews. Franchise and notification preferences in Settings remain browser-local. The assistant uses saved data for supported questions and does not call a language model.

## Access control

The API checks session state, user role and branch scope for protected reads and writes. Franchise owners can manage branch manager and staff accounts only within their assigned group. Branch managers and staff are limited to their assigned outlet. Order totals are calculated from the current saved menu prices, and order status changes follow the kitchen workflow. The frontend navigation is only a convenience; backend checks are authoritative.

The seeded accounts and shared `demo1234` password are for local demonstrations only. Change or remove them before any shared deployment. The current project uses SQLite and bearer tokens held by the browser, so deployment beyond a trusted local demo still needs production hosting, secret and credential management, HTTPS, backups, and a deployment-specific security review.

## Milestone status

The attached Milestone 1 deck describes the foundation modules and lists inventory, recipe management, suppliers, purchasing, expenses, customer feedback and broader analytics for Module 2. The project now includes those saved operations flows plus rules-based monitoring for low stock, demand, customer feedback and falling sales. Attendance and alert state are stored in the backend with branch and account scoping. Monitoring recommendations are advisory and do not place purchases or change operations automatically. No external LLM is configured.

## Module 2 — Restaurant operations & performance analytics

**Added in Module 2**

| Roadmap item | Where |
| --- | --- |
| Inventory (create, update, delete, ledger) | *Inventory* page, `/api/inventory`, `/api/stock-movements` |
| Recipes with cost per serving and food-cost % | *Operations & supply → Recipes* (full editor) |
| Automatic stock deduction on order completion | `PATCH /api/orders/{id}/status` (transactional) |
| Suppliers (add, edit, deactivate, delete) | *Operations & supply → Suppliers* |
| Purchases (multi-line drafts, receive, cancel) | *Purchases*. Receiving adds stock **and books one `Supplies` expense** |
| Expenses (add, edit, delete, filters) | *Expenses*. Purchase-created expenses are locked |
| Customer feedback: reviews, complaints, categories, response and resolution | *Customer feedback* |
| Stock transfers between outlets (all-or-nothing) | *Inventory → Transfers* (Super Admin / Franchise Owner) |
| Wastage records, costed at latest purchase price | *Inventory → Wastage* |
| Monthly revenue targets and expense budgets | *Performance → Set targets* |
| Daily / weekly / monthly analytics with outlet comparison | *Performance* page, `GET /api/analytics/performance` |
| Persisted daily metrics (for Module 3 agents) | `performance_metrics` table, `/api/analytics/metrics` |

**Definitions used on the Performance page** (computed in SQL/Python, never by an LLM)

* *Net sales* = order subtotal, excluding 5% GST and cancelled orders.
* *Expenses* = recorded expenses, cash basis (rent/payroll count on the day paid, so use **Monthly** for margins).
* *Profit* = net sales − expenses.

**Demo data.** On first start (or on upgrade) a deterministic seeder adds ingredients for every live outlet, recipes, suppliers, 8 weeks of purchases, three months of expenses, 60 days of order history, feedback, wastage and targets. It never overwrites existing rows and runs once. Disable with `FRANCHISE_SEED_DEMO=0`.

**Tests**

```bash
pip install pytest httpx
python -m pytest backend -q   # uses a temporary database
```

Note: storage is SQLite, as in Module 1. The roadmap suggests MySQL; the SQL is portable but the connection code is not yet abstracted.

### Module 2 follow-ups: expiry & lots, stock counts, owner outlets

**Expiry dates and stock lots.** Every delivery, opening balance, transfer and adjustment is tracked as a *lot*. Enter an optional expiry date on each purchase line; receiving the purchase creates a dated lot at that cost.
* Stock is always used from the **earliest-expiring lot first** (orders, wastage, transfers, manual decreases and stock counts). Undated lots are used last.
* *Inventory → Expiry* lists expired and soon-to-expire lots with value at cost, and **Write off** records the lot as costed wastage in one step. A red badge on the tab shows lots expired or expiring within 3 days.
* Transfers carry each lot's expiry and cost to the destination outlet.
* The Performance page has a *Stock risk* section. `GET /api/expiry` serves the same data to Module 3's Inventory Agent.
* Invariant (covered by tests): the lots of an item always add up to its stock quantity.

**Stock counts (stocktake).** *Inventory → Stock count*: start a count for an outlet (one in progress per outlet), enter what is on the shelves (the system quantity is hidden until you submit), save progress, then submit. Submitting sets stock to the counted quantity, logs a `Stocktake adjustment` in the ledger and stores the variance and its value at purchase cost. Items you did not count are left alone. Submitted counts feed *shrinkage* on the Performance page.

**Franchise Owner → outlets.** Owners are no longer hard-wired to four outlets. A Super Admin picks each owner's outlets under *Staff Management → User accounts → (building icon)*. The change applies on the owner's very next request. New owners start with no outlets, and existing owners keep their original four on upgrade. API: `GET/PUT /api/users/{id}/branches` (Super Admin only).

Upgrading an existing database is automatic: new tables and columns are added, lots are created from current stock, and the owner mapping is back-filled. Demo expiry dates and two past stock counts are seeded once (same `FRANCHISE_SEED_DEMO=0` switch).

## Module 3 (started): Customer Agent

A rule-based agent that reads ratings, reviews and complaints and raises **recommendations with evidence**. Open it from *Insights → Customer Agent* and press **Run analysis**.

| Rule | Raised when |
| --- | --- |
| Rating drop | Average of the last 14 days is at least 0.5 below the 14 days before (needs 5+ responses in each) |
| Recurring complaint | 3+ complaints in the same category at the same outlet within 14 days |
| Low rating | 30-day average below 3.5 from 8+ responses |
| Unanswered complaints | 2+ complaints still `New` after 3 days |

How it follows the roadmap's safety rules:
* **No invented numbers.** Every figure is computed in SQL/Python. The wording is a fixed template (`narrate()` in `backend/customer_agent.py`), so the same data gives the same text. If you later add Gemini, call it from `narrate()`: it receives only the finished recommendation and cannot change a figure.
* **Evidence is stored** with each recommendation (counts, averages, date range, feedback ids, sample comments, recurring words) and shown on the card.
* **The agent only recommends.** A Branch Manager (own outlet), Franchise Owner (own outlets) or Super Admin accepts or dismisses; it never edits business data.
* **No nagging.** Re-running refreshes an open item instead of duplicating it, skips anything decided in the last 14 days, and marks items `Cleared` when the problem is gone.
* **Audit trail.** Every run and every decision is written to `ai_action_logs` (visible to owners and admins on the page).

API: `POST /api/agents/customer/run`, `GET /api/recommendations`, `PUT /api/recommendations/{id}`, `GET /api/agents/customer/summary`, `GET /api/agents/logs`. Tables: `ai_recommendations`, `ai_action_logs` (the same tables the other Module 3 agents will share). If a table with one of these names already exists with different columns, startup stops with a clear message instead of failing later.

