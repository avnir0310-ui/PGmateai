# PGmate AI — Intelligent Property & PG Management

PGmate AI is a full-stack Python + Streamlit + SQLite property and PG management web application with an integrated **Google Gemini AI Assistant** backed by verified SQLite tool calls, role-based access control, and write-confirmation guardrails.

---

## Features

1. **Overview Dashboard** — Live KPIs, Plotly occupancy & rent collection charts, dynamic operational alerts, and recent inquiry/complaint/maintenance feeds calculated directly from SQLite.
2. **AI Assistant (Google Gemini)** — Plain-English chat backed strictly by SQLite function calls (no fabricated numbers), role-aware access control (`Admin`, `Property Manager`, `Tenant`), and mandatory user confirmation before any database write.
3. **Properties** — Add, search, filter, edit, and safely delete PG buildings (blocks deletion if rooms/tenants exist).
4. **Rooms & Availability** — Add and edit rooms, enforce unique room numbers per property, track live occupied/vacant beds, and change statuses (`Available`, `Occupied`, `Partially Occupied`, `Full`, `Maintenance`).
5. **Tenants** — Register tenants with ID proof & deposit details, prevent double-booking full/maintenance rooms, transfer rooms, and check-out/vacate with automatic bed release and full history.
6. **Rental Inquiries** — Capture leads, track pipeline stages (`New`, `Contacted`, `Visit Scheduled`, `Interested`, `Converted`, `Lost`), schedule visits, and **Convert to Tenant** in one click.
7. **Rent & Payments** — Generate monthly rent records for active tenants, apply configurable due dates and late fee rules, record full/partial/advance verified payments, view history, and download receipts.
8. **Maintenance** — Raise tickets by room/category/priority, assign vendors, update status (`Open` → `In Progress` → `Resolved`), and track resolution dates.
9. **Complaints** — Log tenant complaints, record admin responses, and require explicit confirmation before closing.
10. **Reports** — Occupancy, rent collection vs. pending, defaulters list, tenant roster, property performance, maintenance, complaints, and inquiry conversion with property/date filters and **CSV export**.
11. **Settings** — Role switcher & user management, rent due day & late fee rules, safe `.env` API key storage, one-click **Load Sample Data** / **Clear Sample Data**, and live database diagnostics.

---

## Quick Start (Windows)

```powershell
cd "C:\Users\avnir\.gemini\antigravity\scratch\PGmateAI"
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Open `http://localhost:8501` in your browser.

> **Windows Note:** Always use `python -m streamlit run app.py` if the bare `streamlit` command is not on your Windows PATH.

---

## Configuring Your Google Gemini API Key

1. Copy `.env.example` to `.env` (already created locally), or open **Settings → AI & API Key** inside the app.
2. Set your key in `.env` with no quotes or spaces:
   ```env
   LLM_API_KEY=your-real-gemini-api-key
   LLM_PROVIDER=gemini
   LLM_MODEL=gemini-3.5-flash
   DATABASE_PATH=data/pgmate.db
   CURRENCY_SYMBOL=₹
   ```
3. Never commit or upload `.env` to GitHub (`.gitignore` excludes it automatically).
4. All non-AI property management pages continue working normally even if no API key is configured.

---

## Project Structure

```text
PGmateAI/
├── app.py                   # Streamlit entry point & sidebar navigation
├── config.py                # Safe .env & Streamlit secrets configuration
├── database.py              # SQLite schema, parameterized helpers & migrations
├── requirements.txt
├── .env / .env.example
├── agent/                   # Gemini AI agent, SQLite tools, prompts & guardrails
├── modules/                 # Business logic & SQLite service modules
├── pages/                   # 11 functional Streamlit pages
├── utils/                   # Shared UI components, validation, helpers & session
└── data/                    # SQLite database storage (git-ignored)
```

---

## Cloud Deployment

See [DEPLOYMENT.md](DEPLOYMENT.md) for instructions on deploying to **Streamlit Community Cloud**, **Render** (`render.yaml`), or **Docker** (`Dockerfile`).
