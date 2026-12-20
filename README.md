# Millionsight Server

Millionsight is an affiliate **tracking and settlement API**, in the same family as Offer18 / Affise. Brands pay for results. Publishers send clicks. This service records the click, waits for a postback (CPA) or bills the click (CPC), then supports approve / invoice / payout.

The panel lives in **millionsight-app**. This repo is the FastAPI backend and the system of record.

| Doc | Use it for |
| --- | --- |
| This README | Install, start, stop, first tracking loop, troubleshooting |
| [ARCHITECTURE.md](./ARCHITECTURE.md) | Schema, diagrams, every API, security, config, developer map |
| UI [README](https://github.com/shivanshuy/millionsight-app/blob/master/README.md) | Panel start/stop |
| UI [ARCHITECTURE](https://github.com/shivanshuy/millionsight-app/blob/master/ARCHITECTURE.md) | Which page calls which API |

---

## Contents

- [What you get](#what-you-get)
- [Prerequisites](#prerequisites)
- [First-time setup](#first-time-setup)
- [Start](#start)
- [Stop](#stop)
- [Database](#database)
- [First tracking loop](#first-tracking-loop)
- [Troubleshooting](#troubleshooting)
- [Useful URLs](#useful-urls)
- [New developer path](#new-developer-path)
- [Git](#git)

---

## What you get

- Advertisers, affiliates, offers (CPA and CPC)
- Tracking link `/c?o={offer}&a={affiliate}` → save click → redirect to advertiser URL + `clickid`
- Postback `/postback?clickid=...`
- Pending conversions, approve / reject
- Stats, balances, invoices, payouts
- Publisher login with a limited dashboard
- Optional Intelligence (insights, fraud, copilot, CSV reconcile)
- SQLite by default; PostgreSQL via `DATABASE_URL`

```mermaid
flowchart LR
  Offer[Create offer] --> Link[Get tracking link]
  Link --> Click["GET /c"]
  Click --> Land[Advertiser landing + clickid]
  Land --> PB["GET /postback"]
  PB --> Review[Approve CPA]
  Review --> Money[Invoice + payout]
```

---

## Prerequisites

- Python 3.12+
- Node.js 20+ if you also run the UI
- Optional: PostgreSQL 18 + pgAdmin

Repos:

- API: https://github.com/shivanshuy/millionsight-server
- UI: https://github.com/shivanshuy/millionsight-app

---

## First-time setup

```powershell
cd D:\projects\ai-projects\millionsight-server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Edit `.env` if you want Postgres, a custom admin password, SMTP, or an LLM key. Full variable list: `ARCHITECTURE.md` §11.

UI (second repo):

```powershell
cd D:\projects\ai-projects\millionsight-app
npm install
copy .env.example .env
```

---

## Start

```mermaid
sequenceDiagram
  participant Dev as Developer
  participant API as Uvicorn :8080
  participant UI as Vite :5173
  Dev->>API: start API first
  API-->>Dev: /api/health ok
  Dev->>UI: npm run dev
  UI-->>Dev: http://127.0.0.1:5173
```

Use **two** PowerShell windows. Start the API first, then the UI. Leave both windows open.

### 1. Start the API

```powershell
cd D:\projects\ai-projects\millionsight-server
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --host 127.0.0.1 --port 8080
```

You should see `Uvicorn running on http://127.0.0.1:8080`.

Checks:

- Health: http://127.0.0.1:8080/api/health → `{"ok":true,"product":"Millionsight"}`
- Docs: http://127.0.0.1:8080/docs

On startup the API creates tables, runs light migrations, and seeds the admin **only if no users exist**.

### 2. Start the UI

```powershell
cd D:\projects\ai-projects\millionsight-app
npm run dev
```

Open http://127.0.0.1:5173

### Login

| | |
| --- | --- |
| Bootstrap admin | `admin` / `admin123` |
| After first start | Change the password. New operators register and wait for admin approval. |
| Publisher | Email + password set when the affiliate was created |

---

## Stop

### Stop API or UI

In the terminal that is running the process, press **Ctrl+C**. Type `Y` if PowerShell asks to terminate the batch job.

### If a port is stuck (Windows)

```powershell
# API
Get-NetTCPConnection -LocalPort 8080 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }

# UI
Get-NetTCPConnection -LocalPort 5173 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
```

Confirm they are down:

```powershell
Get-NetTCPConnection -LocalPort 8080,5173 -State Listen -ErrorAction SilentlyContinue
```

No output means both ports are free.

### Start again later

Activate the venv, then the same Uvicorn command. Recreate `.venv` only if it was deleted.

### PostgreSQL service (optional)

Postgres can stay running. To stop or start it:

```powershell
Stop-Service postgresql-x64-18
Start-Service postgresql-x64-18
```

---

## Database

| Mode | When | `DATABASE_URL` |
| --- | --- | --- |
| SQLite | Solo demos | `sqlite:///./millionsight.db` |
| PostgreSQL | Shared / real traffic | `postgresql+psycopg://millionsight:PASSWORD@127.0.0.1:5432/millionsight` |

Create the Postgres role and database once (pgAdmin or `psql`):

```sql
CREATE USER millionsight WITH PASSWORD 'millionsight';
CREATE DATABASE millionsight OWNER millionsight;
```

Then set `.env` and **restart the API**. Tables are created on boot. SQLite rows are not copied automatically.

pgAdmin: Start menu → **PostgreSQL 18** → **pgAdmin 4**.

To confirm the API is on Postgres, check the process environment / `.env` and that new rows appear in the `millionsight` database, not only in `millionsight.db`.

---

## First tracking loop

1. Start API, then UI. Log in as admin.
2. Create an **advertiser** (status active).
3. Create an **affiliate** and set a login password (required).
4. Create an **offer**. Destination on this laptop: `http://127.0.0.1:8080/demo/landing`.
5. Open the offer → pick the affiliate → **Get link**.
6. Open the tracking URL. You should land on the destination with `clickid`.
7. CPA: fire the postback (demo page button, or `GET /postback?clickid=...`), then **Approve** under Conversions.
8. CPC: a valid click is already billable.
9. Settlements: create invoice and payout. Mark the invoice paid.

curl smoke test (API only, after creating ids in `/docs`):

```powershell
# after login in the UI or via POST /api/auth/login
curl "http://127.0.0.1:8080/api/health"
curl "http://127.0.0.1:8080/c?o=1&a=1"
```

`/c` returns a redirect. Follow it in a browser to see `clickid`.

---

## Troubleshooting

| Symptom | Likely cause | What to do |
| --- | --- | --- |
| UI “Failed to fetch” | API down or wrong `VITE_API_URL` | Start Uvicorn on 8080. Open UI at `http://127.0.0.1:5173` |
| CORS error in browser | UI not on allowed origin | Use `127.0.0.1:5173` or `localhost:5173` |
| Login 403 pending | Operator not approved | Admin → Users → Approve |
| Login 401 | Wrong password or unknown user | Bootstrap is `admin` / `admin123` only on a fresh DB |
| Login 429 | Lockout or auth rate limit | Wait 15 minutes, or wait out the 60s window |
| `/c` 404 | Offer, affiliate, or advertiser inactive / wrong id | Check status and ids |
| `/c` 403 | Cap or targeting block, no trafficback | Raise cap, set geo `ALL` for local tests, or set trafficback |
| Tracking link host wrong | `PUBLIC_BASE_URL` | Fix `.env`, restart API, Get link again |
| Still on SQLite after Postgres edit | API not restarted, or `.env` not loaded | Restart Uvicorn from the server folder |
| Password reset email missing | SMTP empty | Admin → Users → Reset link |
| Port 8080 in use | Old Uvicorn still running | Stop with Ctrl+C or the port command above |

---

## Useful URLs

| What | URL |
| --- | --- |
| UI | http://127.0.0.1:5173 |
| API | http://127.0.0.1:8080 |
| Swagger | http://127.0.0.1:8080/docs |
| ReDoc | http://127.0.0.1:8080/redoc |
| Health | http://127.0.0.1:8080/api/health |
| Demo landing | http://127.0.0.1:8080/demo/landing |

Tracking host comes from `PUBLIC_BASE_URL` in `.env` (default `http://127.0.0.1:8080`).

---

## New developer path

1. Read this README and start both processes.
2. Run the first tracking loop once as admin, once as publisher.
3. Read `ARCHITECTURE.md` §§1–7 (purpose, topology, schema, click flow).
4. Keep §8 open while editing a route. Live schema is also at `/docs`.
5. Read UI `ARCHITECTURE.md` §9 before changing a panel page.
6. Before a shared deploy: change `ADMIN_PASSWORD` and `SESSION_PEPPER`, use Postgres, set `PUBLIC_BASE_URL`.

There is no pytest suite. A change is not done until `/docs` and the first loop still work.

---

## Git

```powershell
git clone https://github.com/shivanshuy/millionsight-server.git
git clone https://github.com/shivanshuy/millionsight-app.git
```

Default branch: `master`. Do not commit `.env`, `.venv`, or `millionsight.db`.
