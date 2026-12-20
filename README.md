# Millionsight Server

Millionsight is an affiliate **tracking and settlement API**, in the same family as Offer18 / Affise. Brands (advertisers) pay for results. Publishers send clicks. Millionsight records the click, waits for a postback (CPA) or bills the click (CPC), then supports approve / invoice / payout.

The admin and publisher UI live in **millionsight-app** (React + Vite). This repo is the FastAPI backend.

Architecture, schema, and tooling: [ARCHITECTURE.md](./ARCHITECTURE.md)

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

---

## Prerequisites

- Python 3.12+
- Node.js 20+ (only if you also run the UI)
- Optional: PostgreSQL 18 + pgAdmin (already typical on this machine)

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

Edit `.env` if you want Postgres or a custom admin password.

UI:

```powershell
cd D:\projects\ai-projects\millionsight-app
npm install
```

---

## Start

Use **two** PowerShell windows. Start the API first, then the UI.

### 1. Start the API

```powershell
cd D:\projects\ai-projects\millionsight-server
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --host 127.0.0.1 --port 8080
```

Leave this window open. You should see `Uvicorn running on http://127.0.0.1:8080`.

Checks:

- Health: http://127.0.0.1:8080/api/health
- Docs: http://127.0.0.1:8080/docs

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

On startup the API creates tables, runs light migrations, and seeds the admin **only if no users exist**.

---

## Stop

### Stop API or UI

In the terminal that is running the process, press **Ctrl+C**.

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

---

## First tracking loop

1. Log in as admin.
2. Create an **advertiser** (status active).
3. Create an **affiliate** and set a login password if they should sign in.
4. Create an **offer**. Destination can be `http://127.0.0.1:8080/demo/landing` on this laptop.
5. Open the offer → pick the affiliate → **Get link**.
6. Open the tracking URL. You should land on the destination with `clickid`.
7. CPA: fire the postback (demo page button, or `GET /postback?clickid=...`), then **Approve** under Conversions.
8. CPC: a valid click is already billable.
9. Check Overview, Stats, Settlements.

---

## Useful URLs

| What | URL |
| --- | --- |
| UI | http://127.0.0.1:5173 |
| API | http://127.0.0.1:8080 |
| Swagger | http://127.0.0.1:8080/docs |
| Health | http://127.0.0.1:8080/api/health |
| Demo landing | http://127.0.0.1:8080/demo/landing |

Tracking host comes from `PUBLIC_BASE_URL` in `.env` (default `http://127.0.0.1:8080`).

---

## Git

```powershell
git clone https://github.com/shivanshuy/millionsight-server.git
git clone https://github.com/shivanshuy/millionsight-app.git
```

Default branch: `master`. Do not commit `.env`, `.venv`, or `millionsight.db`.
