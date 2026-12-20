# Millionsight Server

Bare-minimum Offer18/Affise-style tracking API for **Millionsight**.

## Why Python (not Node)?

You asked which to choose with **AI later** in mind.

| | Python (FastAPI) — **chosen** | Node |
| --- | --- | --- |
| Click/postback API | Excellent | Excellent |
| Admin CRUD | Excellent | Excellent |
| Future AI (insights, anomaly, agents) | **Easier** (Python ML/AI ecosystem) | Possible, more glue |
| Your deep-agent / LangChain path | Natural fit | Extra bridge |

## Run

```powershell
cd D:\projects\ai-projects\millionsight-server
.\.venv\Scripts\Activate.ps1   # or: python -m venv .venv && pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8080
```

- Docs: http://127.0.0.1:8080/docs  
- Local bootstrap login: `admin` / `admin123` (hashed on first start; change before any shared deploy)

## Database: SQLite vs PostgreSQL

| | SQLite (default) | PostgreSQL |
| --- | --- | --- |
| Best for | Solo laptop demos | Real / shared / production |
| Concurrent clicks | Weak under load | Correct choice for traffic |
| Setup | Zero | Need a Postgres server + DB |

Switch with `DATABASE_URL` in `.env` (copy from `.env.example`):

```env
# keep using the file DB
DATABASE_URL=sqlite:///./millionsight.db

# or Postgres (create role + database first)
DATABASE_URL=postgresql+psycopg://millionsight:password@127.0.0.1:5432/millionsight
```

```powershell
pip install -r requirements.txt
# create DB once, e.g. in psql:
# CREATE USER millionsight WITH PASSWORD 'password';
# CREATE DATABASE millionsight OWNER millionsight;
uvicorn app.main:app --reload --host 127.0.0.1 --port 8080
```

Tables are created/migrated on startup. Fresh Postgres starts empty — log in as admin (seeded) and recreate advertisers/offers, or keep SQLite for practice.

## MVP features

- Advertisers, affiliates, offers (revenue/payout/cap)
- Tracking link: `/c?o={offer}&a={affiliate}`
- Click store + redirect (appends `clickid`)
- Postback: `/postback?clickid=...`
- Stats summary + per offer/affiliate rows
- Operator register / login with Argon2id hashes and revocable sessions

## End-to-end

1. Create advertiser + affiliate + offer  
2. `GET /api/offers/{id}/tracking-link?affiliate_id=...`  
3. Open tracking URL → click saved  
4. `GET /postback?clickid=...` → conversion (₹100 / ₹80)  
5. `GET /api/stats`