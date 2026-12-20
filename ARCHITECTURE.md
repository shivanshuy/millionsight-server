# Millionsight architecture

Millionsight is an Offer18 / Affise–style **affiliate tracking network**. It sits between advertisers (brands) and publishers (affiliates). It issues tracking links, records clicks, accepts conversion postbacks, and settles money.

This document describes the running system: components, request flow, data model, security, and the tools used to build and operate it.

Companion UI: [millionsight-app](https://github.com/shivanshuy/millionsight-app)  
API repo: [millionsight-server](https://github.com/shivanshuy/millionsight-server)

---

## 1. System purpose

| Role | What they do in Millionsight |
| --- | --- |
| Advertiser | Brand that pays for results (signup, install, lead, sale) |
| Network (ops) | Creates offers, hands out links, approves conversions, invoices and pays |
| Publisher | Sends traffic using a unique tracking link and earns payout |

Money model (demo numbers):

- **Revenue** — advertiser → network (example ₹100)
- **Payout** — network → publisher (example ₹80)
- **Margin** — what the network keeps (example ₹20)

Pricing models:

| Model | When money is recorded |
| --- | --- |
| `cpa` (also used for CPI / CPL style deals) | After a valid postback. Conversion starts **pending**. Ops approve or reject. |
| `cpc` | On each **valid click**. Conversion is **auto-approved**. Postback is optional / idempotent. |

---

## 2. High-level topology

```text
  Publisher browser / ads          Advertiser site / MMP
           |                              |
           |  GET /c?o=&a=                |  GET /postback?clickid=
           v                              v
                 FastAPI  (127.0.0.1:8080)
                    |  SQLAlchemy
                    v
            SQLite  or  PostgreSQL
                    ^
                    |  JSON + Bearer token
                    |
           React admin / publisher UI
              (127.0.0.1:5173)
```

Local default ports:

| Process | Port | URL |
| --- | --- | --- |
| API (Uvicorn) | 8080 | http://127.0.0.1:8080 |
| UI (Vite) | 5173 | http://127.0.0.1:5173 |
| PostgreSQL (optional) | 5432 | 127.0.0.1:5432 |
| OpenAPI docs | 8080 | http://127.0.0.1:8080/docs |

The UI talks to the API with `VITE_API_URL` (default `http://127.0.0.1:8080`). CORS allows `http://127.0.0.1:5173` and `http://localhost:5173`.

---

## 3. Repositories and layout

### `millionsight-server`

```text
app/
  main.py              FastAPI app, CORS, startup (create tables, migrate, seed admin)
  config.py            Settings from environment / .env
  db.py                Engine + session (SQLite or Postgres)
  models.py            SQLAlchemy tables
  schemas.py           Pydantic request/response models
  migrate.py           Additive column migrations on startup
  seed.py              Create bootstrap admin if users table is empty
  auth.py              Bearer session checks and role gates
  credentials.py       Argon2id hashes, session tokens, lockout helpers
  mailer.py            Optional SMTP for password reset
  rate_limit.py        Auth endpoint rate limit
  targeting.py         Geo / device / OS / source checks
  routers/
    auth.py            Register, login, logout, password reset
    admin.py           CRUD, stats, conversions, settlements, users
    publisher.py       Publisher-scoped dashboard and reports
    tracking.py        Click redirect, postback, demo landing
    intelligence.py    Insights, fraud, copilot, reconciliation
  ai/                  Rule + optional LLM helpers
requirements.txt
.env.example
```

### `millionsight-app`

```text
src/
  App.tsx              Hash-routed admin / publisher UI
  api.ts               Fetch client, session token in sessionStorage
  Help.tsx             Affiliate knowledge base
  Intelligence.tsx     Insights / fraud / reconcile screens
  CopilotDock.tsx      Floating network copilot
  themes.css           White Dwarf / Black Hole themes
```

---

## 4. Tooling

| Layer | Tool | Why it is here |
| --- | --- | --- |
| API | **Python 3.12**, **FastAPI 0.115** | Click/postback + admin JSON API, OpenAPI docs |
| ASGI server | **Uvicorn** | Local `--reload` and production process |
| ORM | **SQLAlchemy 2.0** | Models, sessions, dialect switch |
| Validation | **Pydantic 2** + **pydantic-settings** | Request bodies and `.env` config |
| Passwords | **argon2-cffi** (Argon2id) | Password hashes |
| HTTP client | **httpx** | Optional LLM calls |
| Postgres driver | **psycopg 3** | `postgresql+psycopg://...` |
| UI | **React 19**, **TypeScript**, **Vite 6** | Admin and publisher panel |
| Local DB | **SQLite** file `millionsight.db` | Zero-setup demos |
| Shared / prod DB | **PostgreSQL** | Concurrent clicks and real ops |
| DB UI (Windows) | **pgAdmin 4** | Create DB, inspect tables |
| API docs | FastAPI Swagger | `/docs` |

Python was chosen because tracking ops later need AI (insights, fraud, copilot) and the rest of this workspace is already Python-heavy.

---

## 5. Runtime startup

When Uvicorn loads `app.main:app`:

1. `Base.metadata.create_all` creates missing tables.
2. `migrate()` adds missing columns on existing SQLite/Postgres tables.
3. `seed_admin()` creates the bootstrap admin **only if** `users` is empty.

There is no separate Alembic step. Schema changes that add columns are listed in `app/migrate.py`.

---

## 6. Database

### 6.1 Connection

Configured by `DATABASE_URL` (see `.env.example`).

| Mode | URL | File / server |
| --- | --- | --- |
| SQLite (default) | `sqlite:///./millionsight.db` | `millionsight-server/millionsight.db` |
| PostgreSQL | `postgresql+psycopg://millionsight:PASSWORD@127.0.0.1:5432/millionsight` | local Postgres 18, port 5432 |

`app/db.py` normalizes `postgres://` and `postgresql://` to `postgresql+psycopg://`.  
SQLite uses `check_same_thread=False`. Postgres uses `pool_pre_ping`, pool size 5, overflow 10.

**SQLite** is fine for a solo laptop. **PostgreSQL** is the right store once more than one process or real click volume is involved.

Suggested local Postgres objects:

| Item | Value |
| --- | --- |
| Database | `millionsight` |
| Role | `millionsight` |
| Host / port | `127.0.0.1` / `5432` |

SQLite data does **not** auto-copy into Postgres. A fresh Postgres DB starts empty; admin is seeded on first boot.

### 6.2 Tables

**Identity**

| Table | Purpose |
| --- | --- |
| `users` | Login accounts. Roles: `admin`, `operator`, `publisher`. Status: `pending` / `active` / disabled. |
| `auth_sessions` | Hashed bearer tokens, expiry, revoke time. |
| `password_resets` | One-time reset tokens. |

**Network entities**

| Table | Purpose |
| --- | --- |
| `advertisers` | Brands |
| `affiliates` | Publishers. Optional `user_id` links a publisher login. |
| `offers` | Deal: destination URL, pricing model, revenue, payout, targeting, caps, status |

**Tracking**

| Table | Purpose |
| --- | --- |
| `clicks` | One row per valid click. Unique `click_id`. IP, UA, country, device, OS, source. |
| `conversions` | One per click. Status pending/approved/rejected. Payout and invoice flags. |

**Money**

| Table | Purpose |
| --- | --- |
| `payouts` | Publisher payout batches |
| `invoices` | Advertiser invoices |

**Intelligence**

| Table | Purpose |
| --- | --- |
| `campaign_insights` | Offer health notes |
| `fraud_alerts` | Publisher risk scores |
| `ai_messages` | Copilot Q&A history |
| `ai_scan_state` | Last scan timestamp |
| `advertiser_reports` / `advertiser_report_rows` | Uploaded recon CSV |
| `reconciliation_runs` | Diff of recorded vs advertiser-approved conversions |

### 6.3 Offer fields

Stored on `offers`:

- `name`, `advertiser_id`, `destination_url`
- `pricing_model` (`cpa` \| `cpc`)
- `revenue`, `payout`, `currency` (default INR)
- `geo`, `devices`, `os_allow`, `sources`, `trafficback_url`
- `daily_cap` (conversions), `daily_click_cap`
- `status` (`active` / paused)

CPC offers must have a daily click cap or daily conversion cap. Payout cannot exceed revenue.

### 6.4 Conversion money states

```text
CPA:  postback → pending → approve → unpaid/unbilled → payout + invoice → paid/billed
CPC:  valid click → approved conversion (same settlement path)
```

Rejected CPA conversions do not enter settlements.

---

## 7. Tracking flow

```text
1. Ops create advertiser, affiliate, offer
2. Get link  →  {PUBLIC_BASE_URL}/c?o={offer_id}&a={affiliate_id}
3. User clicks that URL (publisher never shares the raw advertiser URL)
4. Millionsight:
     - checks offer / affiliate / advertiser are active
     - checks daily conversion cap and daily click cap
     - checks geo, device, OS, source
     - on block: trafficback URL or 403
     - saves click, creates clickid
     - if CPC: writes an approved conversion
     - 302 redirect to destination_url?clickid=...
5. Advertiser (or demo landing) later calls
     {PUBLIC_BASE_URL}/postback?clickid=...
6. CPA conversion is pending until ops approve
```

URLs:

| URL | Who defines it |
| --- | --- |
| Tracking link `/c?o=&a=` | Built at Get link from `PUBLIC_BASE_URL` + offer id + affiliate id |
| Advertiser landing | Offer **Destination URL** |
| Postback | `{PUBLIC_BASE_URL}/postback?clickid={clickid}` |
| Local stand-in landing | `/demo/landing` (shows clickid + Fire postback) |

Country is read from `cf-ipcountry` / `x-country` / `x-appengine-country`. Local IPs become `LOCAL`.

---

## 8. HTTP surface

### Public tracking (no login)

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/` | Product hint |
| GET | `/c?o=&a=` | Record click, redirect |
| GET | `/postback?clickid=` | Record conversion |
| GET | `/demo/landing` | Local advertiser page |
| GET | `/docs` | OpenAPI |

### Auth — `/api/auth`

Register, login, logout, me, change password, forgot/reset password.

### Admin / operator — `/api`

Health, advertisers, affiliates, offers, tracking-link, stats, clicks, conversions approve/reject, balances, payouts, invoices, users (admin only).

Date filters `date_from` / `date_to` apply on list/stat endpoints that support them.

### Publisher — `/api/publisher`

Dashboard, clicks, conversions, payouts for the logged-in affiliate only.

### Intelligence — `/api/ai`

Status, scan, insights, fraud, copilot + history, reconcile CSV upload.

---

## 9. Security model

- Passwords hashed with **Argon2id**.
- Sessions are random bearer tokens; only a **hash** is stored (`SESSION_PEPPER`).
- Token lives in the browser `sessionStorage` (`ms_token`).
- Failed logins lock the account (`LOCKOUT_FAILURES` / `LOCKOUT_MINUTES`).
- Auth routes are rate-limited.
- New self-registered operators start **pending** until an admin approves.
- Publishers see only their affiliate’s rows.
- Change `ADMIN_PASSWORD` and `SESSION_PEPPER` before any shared deploy.
- `.env`, `millionsight.db`, and `.venv` are gitignored.

Roles:

| Role | Access |
| --- | --- |
| `admin` | Everything, including Users |
| `operator` | Tracking ops after approval |
| `publisher` | Own dashboard after affiliate login is created |

---

## 10. Intelligence (optional LLM)

If `LLM_API_KEY` is empty, insights / fraud / copilot still run on **local facts** from the database. If the key is set, narration can call an OpenAI-compatible `/chat/completions` endpoint (`LLM_BASE_URL`, `LLM_MODEL`).

The copilot is instructed not to invent metrics or approve payments. Scans write insight and fraud rows; they do not change conversion status.

---

## 11. Configuration

Loaded from environment and `.env`:

| Variable | Default | Meaning |
| --- | --- | --- |
| `ADMIN_USER` / `ADMIN_PASSWORD` / `ADMIN_EMAIL` | admin / admin123 / admin@millionsight.local | Bootstrap admin (empty DB only) |
| `SESSION_PEPPER` | dev pepper | Token hashing |
| `SESSION_HOURS` | 12 | Session lifetime |
| `PUBLIC_BASE_URL` | `http://127.0.0.1:8080` | Tracking and postback host |
| `APP_ORIGIN` | `http://127.0.0.1:5173` | Reset-link origin |
| `DATABASE_URL` | SQLite file | SQLite or Postgres |
| `SMTP_*` | empty | Password-reset mail; without SMTP the reset URL is returned in API/admin UI |
| `LLM_*` | empty key | Optional narration |

---

## 12. Local process map

```text
[Postgres service]     optional, port 5432
        ^
[Uvicorn API]          required, port 8080   ← millionsight-server
        ^
[Vite dev server]      required for UI, port 5173  ← millionsight-app
```

Start order: database (if Postgres) → API → UI.  
Stop order: UI → API. Postgres can stay running as a Windows service.

See `README.md` for exact start and stop commands.

---

## 13. What this system is not

- It does not buy ads or host advertiser sites.
- It does not sync with Offer18 / Affise. Millionsight **is** the system of record for its own clicks and conversions.
- Demo landing `/demo/landing` is only a local stand-in for a real advertiser postback.
