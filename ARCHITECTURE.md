# Millionsight Server architecture

Millionsight is an Offer18 / Affise–style **affiliate tracking network**. It sits between advertisers (brands) and publishers (affiliates). It issues tracking links, records clicks, accepts conversion postbacks, and settles money.

This repo is the **FastAPI backend**. The operator and publisher panel lives in `millionsight-app`.

Companion UI: [millionsight-app](https://github.com/shivanshuy/millionsight-app)  
API repo: [millionsight-server](https://github.com/shivanshuy/millionsight-server)  
Start / stop: [README.md](./README.md)  
UI architecture: that repo’s `ARCHITECTURE.md`

---

## How to read this document

| Reader | Read first | Then |
| --- | --- | --- |
| New developer | §§1–5, README start/stop, first tracking loop | §8 API catalog for the route you will change |
| Architect | §§1–2, 6–7, 9–11, 14 | ERD, click decision tree, money states |
| Ops / demo | README + §7 tracking flow | `/docs` on a running API |

There is **no automated test suite** in this repo. Verify changes with `/docs`, `/api/health`, and the first tracking loop.

### Contents

1. [System purpose](#1-system-purpose)
2. [High-level topology](#2-high-level-topology)
3. [Repositories and layout](#3-repositories-and-layout)
4. [Tooling](#4-tooling)
5. [Runtime startup](#5-runtime-startup)
6. [Database](#6-database)
7. [Tracking flow](#7-tracking-flow)
8. [HTTP API](#8-http-api)
9. [Security model](#9-security-model)
10. [Intelligence](#10-intelligence-optional-llm)
11. [Configuration](#11-configuration)
12. [Local process map](#12-local-process-map)
13. [What this system is not](#13-what-this-system-is-not)
14. [Developer map](#14-developer-map)
15. [Known limits](#15-known-limits)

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

```mermaid
flowchart LR
  subgraph people [People]
    Pub[Publisher / ads]
    Adv[Advertiser site]
    Ops[Operator browser]
  end

  subgraph api [millionsight-server :8080]
    C["GET /c"]
    PB["GET /postback"]
    JSON["/api JSON"]
  end

  UI["millionsight-app :5173"]
  DB[("SQLite or PostgreSQL")]

  Pub --> C
  Adv --> PB
  Ops --> UI
  UI -->|"Bearer JSON"| JSON
  C --> DB
  PB --> DB
  JSON --> DB
```

Money never moves inside Millionsight. The API **records** revenue and payout. Humans (or a later finance tool) pay invoices and publishers.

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
  ai/
    scan.py            Refresh insights + fraud if stale (10 min) or forced
    insights.py        Offer window comparison
    fraud.py           Publisher risk scores
    copilot.py         Question → tools → answer
    tools.py           Fact queries for copilot
    reconcile.py       Advertiser CSV vs recorded conversions
    llm.py             Optional OpenAI-compatible chat
    narrate.py         LLM text or deterministic fallback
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
| Uploads | **python-multipart** | Reconciliation CSV (`multipart/form-data`) |
| Postgres driver | **psycopg 3** | `postgresql+psycopg://...` |
| UI | **React 19**, **TypeScript**, **Vite 6** | Admin and publisher panel |
| Local DB | **SQLite** file `millionsight.db` | Zero-setup demos |
| Shared / prod DB | **PostgreSQL** | Concurrent clicks and real ops |
| DB UI (Windows) | **pgAdmin 4** | Create DB, inspect tables |
| API docs | FastAPI Swagger | `/docs` |

Python was chosen because tracking ops later need AI (insights, fraud, copilot) and the rest of this workspace is already Python-heavy.

---

## 5. Runtime startup

```mermaid
sequenceDiagram
  participant U as Uvicorn
  participant M as app.main
  participant DB as Database
  U->>M: import app.main:app
  M->>DB: create_all missing tables
  M->>DB: migrate additive columns
  M->>DB: seed admin if users empty
  M->>U: FastAPI ready
```

When Uvicorn loads `app.main:app`:

1. `Base.metadata.create_all` creates missing tables.
2. `migrate()` adds missing columns on existing SQLite/Postgres tables.
3. `seed_admin()` creates the bootstrap admin **only if** `users` is empty.

There is no Alembic. To add a column:

1. Add it on the SQLAlchemy model in `app/models.py`.
2. Add `(column_name, "SQL TYPE")` under that table in `app/migrate.py` `COLUMNS`.
3. Restart the API. Existing databases receive `ALTER TABLE … ADD COLUMN`.

`create_all` does **not** add columns to tables that already exist. Skipping step 2 breaks old SQLite/Postgres files.

Migrations currently cover: `users.affiliate_id`, `affiliates.user_id`, offer targeting/CPC columns, click geo/device fields, conversion payout/invoice fields. Postgres maps `DATETIME` to `TIMESTAMP`.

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

### 6.2 Entity diagram

```mermaid
erDiagram
  USERS ||--o{ AUTH_SESSIONS : opens
  USERS ||--o{ PASSWORD_RESETS : requests
  USERS ||--o{ AI_MESSAGES : asks
  ADVERTISERS ||--o{ OFFERS : owns
  ADVERTISERS ||--o{ INVOICES : billed
  ADVERTISERS ||--o{ ADVERTISER_REPORTS : uploads
  AFFILIATES ||--o{ CLICKS : sends
  AFFILIATES ||--o{ PAYOUTS : paid
  OFFERS ||--o{ CLICKS : receives
  CLICKS ||--o| CONVERSIONS : converts
  OFFERS ||--o{ CONVERSIONS : books
  ADVERTISER_REPORTS ||--o{ ADVERTISER_REPORT_ROWS : contains
  ADVERTISER_REPORTS ||--o{ RECONCILIATION_RUNS : compared
  OFFERS ||--o{ CAMPAIGN_INSIGHTS : scored
  AFFILIATES ||--o{ FRAUD_ALERTS : flagged
```

`users.affiliate_id` is a real foreign key to `affiliates.id`. `affiliates.user_id` is an integer pointer (no SQLAlchemy FK). Creating an affiliate with a password writes both sides.

### 6.3 Tables and columns

**`users`**

| Column | Notes |
| --- | --- |
| `id` | PK |
| `username`, `email` | Unique. Login accepts either |
| `name` | Display name |
| `password_hash` | Argon2id. Never returned by the API |
| `role` | `admin` \| `operator` \| `publisher` |
| `status` | `pending` \| `active` \| `disabled` |
| `affiliate_id` | Set for publisher logins |
| `failed_login_count`, `locked_until` | Lockout |
| `last_login_at`, `created_at` | Audit |

**`auth_sessions`** — `user_id`, `token_hash` (HMAC, unique), `expires_at`, `revoked_at`  
**`password_resets`** — `user_id`, `token_hash`, `expires_at`, `used_at`

**`advertisers`** — `name` unique, `contact_email`, `status` (`active` / `paused`), `created_at`  
**`affiliates`** — `name`, `company`, `email` unique, `status`, `user_id`, `created_at`  
**`offers`** — see §6.4

**`clicks`**

| Column | Notes |
| --- | --- |
| `click_id` | Unique 32-hex token. This is the public `clickid` |
| `offer_id`, `affiliate_id` | Who ran the click |
| `ip`, `user_agent` | Stored, **not** returned in `ClickOut` |
| `country`, `device`, `os`, `source` | Targeting inputs |
| `created_at` | UTC naive |

**`conversions`**

| Column | Notes |
| --- | --- |
| `click_id` | Unique. One conversion per click |
| `revenue`, `payout` | Copied from the offer at conversion time |
| `status` | `pending` \| `approved` \| `rejected` |
| `payout_status` | `unpaid` \| `paid` |
| `invoice_status` | `unbilled` \| `billed` \| `paid` |
| `payout_id`, `invoice_id` | Set when settled |
| `reviewed_at` | Approve / reject / CPC auto-approve time |

**`payouts`** — `affiliate_id`, `amount`, `status` (created as `paid`), `note`  
**`invoices`** — `advertiser_id`, `amount`, `status` (`issued` then `paid`), `note`

**Intelligence tables** store `facts_json` text. The API parses that into `facts` objects.

| Table | Purpose |
| --- | --- |
| `campaign_insights` | Offer health notes after a scan |
| `fraud_alerts` | Publisher risk scores |
| `ai_messages` | Copilot Q&A per operator |
| `ai_scan_state` | Single row `id=1`, `last_scan_at` |
| `advertiser_reports` / `advertiser_report_rows` | Uploaded CSV |
| `reconciliation_runs` | Diff + draft email |

### 6.4 Offer fields

Stored on `offers`:

- `name`, `advertiser_id`, `destination_url`
- `pricing_model` (`cpa` \| `cpc`)
- `revenue`, `payout`, `currency` (default INR)
- `geo`, `devices`, `os_allow`, `sources`, `trafficback_url`
- `daily_cap` (conversions), `daily_click_cap`
- `status` (`active` / paused)

CPC offers must have a daily click cap or daily conversion cap. Payout cannot exceed revenue.

### 6.5 Conversion money states

```mermaid
stateDiagram-v2
  [*] --> Pending: CPA postback
  [*] --> Approved: CPC valid click
  Pending --> Approved: ops approve
  Pending --> Rejected: ops reject
  Approved --> UnpaidUnbilled: settlement flags
  UnpaidUnbilled --> Paid: POST /api/payouts
  UnpaidUnbilled --> Billed: POST /api/invoices
  Billed --> InvoicePaid: POST /api/invoices/id/paid
  Rejected --> [*]
```

CPA: postback → **pending** → approve → unpaid/unbilled → payout + invoice → paid/billed.  
CPC: valid click → **approved** conversion, then the same settlement path.

Rejected CPA conversions do not enter settlements. Approve/reject only works on `pending` rows.

---

## 7. Tracking flow

```mermaid
sequenceDiagram
  participant Ops as Operator UI
  participant API as FastAPI
  participant User as End user
  participant Land as Advertiser / demo landing

  Ops->>API: create advertiser, affiliate, offer
  Ops->>API: GET tracking-link
  API-->>Ops: /c?o=&a= and postback template
  User->>API: GET /c?o=&a=
  API->>API: active? caps? targeting?
  API->>API: save click, clickid
  alt CPC
    API->>API: write approved conversion
  end
  API-->>User: 302 destination?clickid=
  User->>Land: open landing
  Land->>API: GET /postback?clickid=
  alt CPA
    API->>API: conversion pending
    Ops->>API: approve or reject
  else CPC
    API-->>Land: already billable
  end
```

### 7.1 Click decision tree

```mermaid
flowchart TD
  A["GET /c?o=&a="] --> B{Offer, affiliate, advertiser active?}
  B -->|no| N404[404]
  B -->|yes| C{Daily conversion cap hit?}
  C -->|yes| T{trafficback_url?}
  C -->|no| D{Daily click cap hit?}
  D -->|yes| T
  D -->|no| E{Geo / device / OS / source ok?}
  E -->|no| T
  E -->|yes| F[Save click]
  F --> G{pricing_model cpc?}
  G -->|yes| H[Write approved conversion]
  G -->|no| I[Click only]
  H --> R[302 destination + clickid]
  I --> R
  T -->|yes| TB[302 trafficback]
  T -->|no| F403[403 reason]
```

Local / private IPs become country `LOCAL` and **skip** geo blocking. Device and OS still apply.

Targeting allow-lists are comma-separated. Empty, `ALL`, or `*` means no filter. Source comes from query `src`, `source`, or `utm_source`.

URLs:

| URL | Who defines it |
| --- | --- |
| Tracking link `/c?o=&a=` | Built at Get link from `PUBLIC_BASE_URL` + offer id + affiliate id |
| Advertiser landing | Offer **Destination URL** |
| Postback | `{PUBLIC_BASE_URL}/postback?clickid={clickid}` |
| Local stand-in landing | `/demo/landing` (shows clickid + Fire postback) |

Country is read from `cf-ipcountry` / `x-country` / `x-appengine-country`. Local IPs become `LOCAL`.

---

## 8. HTTP API

Base URL (local): `http://127.0.0.1:8080`  
Interactive OpenAPI: `GET /docs`, `GET /redoc`, schema `GET /openapi.json`

Every JSON error uses FastAPI’s shape:

```json
{ "detail": "Offer not found" }
```

Validation errors return **422** with a `detail` array. Auth failures are **401**. Wrong role is **403**. Missing rows are **404**. Conflicts (duplicate name/email) are **409**. Lockout and auth rate limits are **429**.

### 8.1 Conventions

| Item | Rule |
| --- | --- |
| Content-Type | `application/json` except CSV upload (`multipart/form-data`) and public HTML/CSV/redirects |
| Auth header | `Authorization: Bearer <access_token>` on every `/api/*` route except `/api/health` and `/api/auth/register`, `/login`, `/forgot-password`, `/reset-password` |
| Operator routes | `/api/*` admin catalog, stats, money, intelligence: role `admin` **or** `operator` |
| Admin-only | `/api/users*` : role `admin` |
| Publisher routes | `/api/publisher/*` : role `publisher` with `affiliate_id` |
| Dates | Query `date_from` / `date_to` as `YYYY-MM-DD` or ISO datetime. Invalid format → 400 `Use dates as YYYY-MM-DD` |
| Money | Floats in INR |
| Timestamps | Naive UTC ISO strings in JSON |

**Password policy** (register, password change, reset, affiliate login password): 10–128 characters, not a common password, must not contain the username or email local-part. Bootstrap admin `admin123` is seed-only and is allowed at login.

**New-password routes revoke other sessions** and, on change-password, issue a fresh token.

Shared response objects used below:

**UserOut**

```json
{
  "id": 1,
  "username": "admin",
  "email": "admin@millionsight.local",
  "name": "Millionsight admin",
  "role": "admin",
  "status": "active",
  "affiliate_id": null,
  "last_login_at": "2026-12-20T07:00:00",
  "created_at": "2026-12-20T06:00:00"
}
```

**AdvertiserOut** — `id`, `name`, `contact_email`, `status`, `created_at`

**AffiliateOut** — `id`, `name`, `company`, `email`, `status`, `user_id`, `created_at` (password is never returned)

**OfferOut** — all OfferIn fields plus `id`, `created_at`, `advertiser_name`

**ClickOut**

```json
{
  "id": 12,
  "click_id": "a1b2…32 hex chars",
  "offer_id": 3,
  "affiliate_id": 2,
  "country": "LOCAL",
  "device": "desktop",
  "os": "windows",
  "source": "instagram",
  "created_at": "2026-12-20T07:10:00"
}
```

**ConversionOut**

```json
{
  "id": 8,
  "click_id": "a1b2…",
  "offer_id": 3,
  "affiliate_id": 2,
  "revenue": 100.0,
  "payout": 80.0,
  "status": "pending",
  "payout_status": "unpaid",
  "invoice_status": "unbilled",
  "created_at": "2026-12-20T07:12:00"
}
```

`status`: `pending` \| `approved` \| `rejected`  
`payout_status`: `unpaid` \| `paid`  
`invoice_status`: `unbilled` \| `billed` \| `paid`

---

### 8.2 Public and tracking (no login)

#### `GET /`

Product hint.

**Input:** none  
**Output 200:**

```json
{
  "product": "Millionsight",
  "tagline": "See every click. Sync every conversion.",
  "docs": "/docs",
  "click": "/c?o={offer_id}&a={affiliate_id}",
  "postback": "/postback?clickid={clickid}",
  "demo_landing": "/demo/landing"
}
```

#### `GET /api/health`

Liveness check. No token.

**Input:** none  
**Output 200:** `{ "ok": true, "product": "Millionsight" }`

#### `GET /c?o={offer_id}&a={affiliate_id}`

Records a click and redirects. Extra query keys `src`, `source`, or `utm_source` set traffic source.

**Query**

| Name | Type | Required | Meaning |
| --- | --- | --- | --- |
| `o` | int | yes | Offer id |
| `a` | int | yes | Affiliate id |
| `src` / `source` / `utm_source` | string | no | Source, first match wins, max 80 chars |

**Headers used:** `User-Agent` (device/OS), `cf-ipcountry` / `x-country` / `x-appengine-country` (geo). Client IP from the connection.

**Success 302:** `Location: {destination_url}` with `clickid` appended.  
Example: `http://127.0.0.1:8080/demo/landing?clickid=…`

**CPC side effect:** a valid click also writes an **approved** conversion (unpaid / unbilled).

**Blocked click:** if `trafficback_url` is set → **302** to that URL. Else **403** with the reason (`Offer daily conversion cap reached`, `Offer daily click cap reached`, geo/device/OS/source messages).

**404:** offer, affiliate, or advertiser missing or inactive.

#### `GET /postback?clickid={clickid}`  
#### `GET /postback/?clickid={clickid}`

Records a conversion for an existing click. Idempotent.

**Query**

| Name | Type | Required | Meaning |
| --- | --- | --- | --- |
| `clickid` | string, min 8 | yes | Click id from the landing URL |

**Output 200 (`PostbackOut`):**

```json
{
  "ok": true,
  "message": "Conversion recorded",
  "conversion": { }
}
```

| Case | `message` | Conversion status |
| --- | --- | --- |
| First CPA postback | `Conversion recorded` | `pending` |
| First CPC postback | `CPC click already billable; conversion confirmed` | `approved` (usually already created on click) |
| Repeat postback | `Already converted` | existing row returned |

**404:** unknown `clickid`, or offer missing for that click.

#### `GET /demo/landing?clickid={clickid}`

HTML stand-in for an advertiser page.

**Query:** optional `clickid`  
**Output 200:** `text/html` showing the click id and a **Fire postback** link to `/postback?clickid=…`

---

### 8.3 Auth — `/api/auth`

Auth routes except `me` / `logout` / `password` are rate-limited: **20 requests / 60 seconds / IP / bucket**.

#### `POST /api/auth/register`

Creates a **pending operator**. No token required.

**Body (`RegisterIn`):**

```json
{ "name": "Priya Ops", "email": "priya@example.com", "password": "LongEnough1" }
```

| Field | Rules |
| --- | --- |
| `name` | trimmed length 2–200 |
| `email` | valid email, unique, stored lowercase |
| `password` | password policy |

Username is derived from the email local-part.

**Output 200 (`RegisterOut`):**

```json
{
  "ok": true,
  "message": "Account created. An admin must approve it before you can sign in.",
  "user": { }
}
```

`user.role` = `operator`, `user.status` = `pending`.  
**409** if the email already exists.

#### `POST /api/auth/login`

**Body (`LoginIn`):** `identifier` **or** `username`, plus `password`. Identifier matches username or email.

```json
{ "identifier": "admin", "password": "admin123" }
```

**Output 200 (`TokenOut`):**

```json
{
  "access_token": "…",
  "token_type": "bearer",
  "user": { }
}
```

| Status | When |
| --- | --- |
| 401 | Bad identifier/password, or password empty / longer than 128 |
| 403 | `pending` (“waiting for admin approval”) or not `active` (“disabled”) |
| 429 | Account locked after `LOCKOUT_FAILURES` (default 5) for `LOCKOUT_MINUTES` (default 15), or auth rate limit |

Session lifetime: `SESSION_HOURS` (default 12).

#### `POST /api/auth/logout`

**Auth:** Bearer. Revokes the current session.  
**Input:** none  
**Output 200:** `{ "ok": true }`

#### `GET /api/auth/me`

**Auth:** Bearer, any active user.  
**Input:** none  
**Output 200:** `UserOut`

#### `POST /api/auth/password`

**Auth:** Bearer.

**Body:**

```json
{ "current_password": "old-secret", "new_password": "NewSecret99" }
```

**Output 200:** new `TokenOut` (old sessions revoked).  
**401** if current password is wrong. **400** if the new password fails policy or equals the current one.

#### `POST /api/auth/forgot-password`

Always returns the same generic message so emails are not enumerated.

**Body:** `{ "email": "priya@example.com" }`

**Output 200:**

```json
{
  "ok": true,
  "message": "If that email belongs to an active account, check your inbox. If mail is not set up, ask an admin for a reset link."
}
```

A reset email is sent only when the account is active **and** SMTP is configured. Reset URL: `{APP_ORIGIN}/#/reset/{token}`. Token TTL: `RESET_MINUTES` (default 30).

#### `POST /api/auth/reset-password`

**Body:** `{ "token": "…", "new_password": "NewSecret99" }`  
**Output 200:** `{ "ok": true, "message": "Password updated. Sign in with the new password." }`  
**400** if the token is missing, used, expired, or the account is not active. All sessions for that user are revoked.

---

### 8.4 Advertisers — operator token

#### `GET /api/advertisers`

**Input:** none  
**Output 200:** `AdvertiserOut[]`, newest id first

#### `POST /api/advertisers`

**Body (`AdvertiserIn`):**

```json
{ "name": "FinSave", "contact_email": "ads@finsave.example", "status": "active" }
```

`contact_email` optional. `status` default `active`.  
**Output 200:** `AdvertiserOut`  
**409** if the name already exists.

#### `GET /api/advertisers/{advertiser_id}`

**Output 200:** `AdvertiserOut` · **404** if missing

#### `PUT /api/advertisers/{advertiser_id}`

**Body:** same `AdvertiserIn` as create (full replace of name, email, status).  
**Output 200:** `AdvertiserOut` · **404** / **409**

#### `GET /api/advertisers/{advertiser_id}/dashboard`

Totals use **all-time** clicks and **approved** conversions (no date filter).

**Output 200:**

```json
{
  "advertiser_id": 1,
  "clicks": 40,
  "conversions": 12,
  "cr_percent": 30.0,
  "revenue": 1200.0,
  "offers": [
    {
      "offer_id": 3,
      "offer_name": "FinSave India Android CPI",
      "clicks": 40,
      "conversions": 12,
      "cr_percent": 30.0,
      "revenue": 1200.0,
      "daily_cap": 80,
      "conversions_today": 4,
      "cap_used_percent": 5.0,
      "status": "active"
    }
  ]
}
```

`conversions_today` counts non-rejected conversions since UTC midnight. `cap_used_percent` is null when `daily_cap` is empty.

---

### 8.5 Affiliates — operator token

#### `GET /api/affiliates`

**Output 200:** `AffiliateOut[]`, newest first

#### `POST /api/affiliates`

**Body (`AffiliateIn`):**

```json
{
  "name": "Rohan Media",
  "company": "Rohan Media Pvt Ltd",
  "email": "rohan@example.com",
  "status": "active",
  "password": "PublisherPass1"
}
```

Create **requires** `password` (the schema marks it optional; the handler rejects a blank password). That password creates an **active publisher** login linked to the affiliate.

**Output 200:** `AffiliateOut` (`user_id` set). Password is not returned.  
**400** invalid email or weak password. **409** duplicate affiliate email or existing user email.

#### `GET /api/affiliates/{affiliate_id}`

**Output 200:** `AffiliateOut` · **404**

#### `PUT /api/affiliates/{affiliate_id}`

**Body:** `AffiliateIn`. `password` optional on update: if present, the publisher login password is set/reset; if omitted, the linked user’s email/name/status follow the affiliate (`active` stays active, otherwise the user is disabled).

**Output 200:** `AffiliateOut`

#### `GET /api/affiliates/{affiliate_id}/dashboard`

Offers this affiliate has clicked or converted on. Money uses approved conversions, all-time.

**Output 200:**

```json
{
  "affiliate_id": 2,
  "clicks": 40,
  "conversions": 12,
  "cr_percent": 30.0,
  "payout": 960.0,
  "offers": [
    {
      "offer_id": 3,
      "offer_name": "FinSave India Android CPI",
      "clicks": 40,
      "conversions": 12,
      "cr_percent": 30.0,
      "payout": 960.0,
      "tracking_url": "http://127.0.0.1:8080/c?o=3&a=2",
      "status": "active"
    }
  ]
}
```

---

### 8.6 Offers — operator token

#### `GET /api/offers`

**Output 200:** `OfferOut[]` including `advertiser_name`, newest first

#### `POST /api/offers`

**Body (`OfferIn`):**

```json
{
  "name": "FinSave India Android CPI",
  "advertiser_id": 1,
  "destination_url": "http://127.0.0.1:8080/demo/landing",
  "pricing_model": "cpa",
  "revenue": 100,
  "payout": 80,
  "currency": "INR",
  "geo": "IN",
  "devices": "mobile,desktop",
  "os_allow": "android",
  "sources": "instagram,youtube",
  "trafficback_url": null,
  "daily_cap": 80,
  "daily_click_cap": null,
  "status": "active"
}
```

| Field | Default / rule |
| --- | --- |
| `pricing_model` | `cpa` or `cpc` |
| `revenue` / `payout` | ≥ 0, payout ≤ revenue. Defaults 100 / 80 |
| `currency` | `INR` |
| `geo` | default `IN`. `ALL` or `*` means no geo filter |
| `devices` | `mobile`, `desktop`, `tablet`, or `ALL` |
| `os_allow` | `android`, `ios`, `windows`, `macos`, `linux`, `other`, or `ALL` |
| `sources` | comma list, or `ALL`. Empty source on the click fails if sources are restricted |
| `daily_cap` | conversion cap, default 80, `null` allowed |
| `daily_click_cap` | click cap. **CPC must have** `daily_click_cap` or `daily_cap` |
| `status` | default `active` |

**Output 200:** `OfferOut` · **404** if advertiser missing · **422** if validators fail

#### `GET /api/offers/{offer_id}`

**Output 200:** `OfferOut` · **404**

#### `PUT /api/offers/{offer_id}`

**Body:** full `OfferIn`  
**Output 200:** `OfferOut` · **404** if offer or advertiser missing

#### `GET /api/offers/{offer_id}/tracking-link?affiliate_id={id}`

**Query:** `affiliate_id` (int, required)

Offer, affiliate, and advertiser must all be **active**.

**Output 200:**

```json
{
  "offer_id": 3,
  "affiliate_id": 2,
  "tracking_url": "http://127.0.0.1:8080/c?o=3&a=2",
  "postback_url_template": "http://127.0.0.1:8080/postback?clickid={clickid}"
}
```

Host comes from `PUBLIC_BASE_URL`.  
**400** if any party is inactive. **404** if offer or affiliate is missing.

---

### 8.7 Stats, clicks, conversions — operator token

Date query params on these four GETs: optional `date_from`, `date_to`.

#### `GET /api/stats/summary`

Entity counts are **not** date-filtered. Clicks, approved conversions, pending conversions, and money **are**.

**Output 200:**

```json
{
  "advertisers": 2,
  "affiliates": 3,
  "offers": 4,
  "live_offers": 3,
  "live_affiliates": 2,
  "clicks": 40,
  "conversions": 12,
  "pending_conversions": 1,
  "revenue": 1200.0,
  "payout": 960.0,
  "cost": 960.0,
  "margin": 240.0
}
```

`conversions` counts **approved** only. `cost` equals `payout`. `margin` = revenue − payout.

#### `GET /api/stats`

One row per offer × affiliate that has clicks or approved conversions in range.

**Output 200:** array of

```json
{
  "offer_id": 3,
  "offer_name": "FinSave India Android CPI",
  "affiliate_id": 2,
  "affiliate_name": "Rohan Media",
  "clicks": 40,
  "conversions": 12,
  "cr_percent": 30.0,
  "revenue": 1200.0,
  "payout": 960.0,
  "cost": 960.0,
  "margin": 240.0
}
```

#### `GET /api/clicks`

**Output 200:** `ClickOut[]`, newest first, **max 300**

#### `GET /api/conversions`

**Query:** `date_from`, `date_to`, optional `status` (`pending` / `approved` / `rejected`)  
**Output 200:** `ConversionOut[]`, newest first, **max 300**

#### `POST /api/conversions/{conversion_id}/approve`  
#### `POST /api/conversions/{conversion_id}/reject`

**Input:** path id only. No body.  
Only **pending** rows can be reviewed.

**Output 200:** updated `ConversionOut` (`approved` or `rejected`)  
**400** if not pending. **404** if missing.

CPC conversions are already approved, so these endpoints are for CPA review.

---

### 8.8 Settlements — operator token

#### `GET /api/balances`

**Output 200:**

```json
{
  "affiliate_unpaid": 960.0,
  "advertiser_unbilled": 1200.0,
  "publisher_paid": 0.0,
  "advertiser_billed": 0.0
}
```

Unpaid / unbilled sums use approved conversions. Paid / billed sums use payout and invoice amounts.

#### `GET /api/payouts`

**Output 200:** array of `{ id, affiliate_id, amount, status, note, created_at }`, newest first. Created payouts have `status: "paid"`.

#### `POST /api/payouts`

Pays **all** unpaid approved conversions for one affiliate.

**Body:** `{ "party_id": 2, "note": "Week 51" }`  
`party_id` = affiliate id. `note` optional.

**Output 200:** `PayoutOut`  
**400** if nothing unpaid. **404** if affiliate missing. Those conversions become `payout_status: paid`.

#### `GET /api/invoices`

**Output 200:** array of `{ id, advertiser_id, amount, status, note, created_at }`. New invoices are `issued`.

#### `POST /api/invoices`

Bills **all** unbilled approved conversions on that advertiser’s offers.

**Body:** `{ "party_id": 1, "note": "December" }`  
`party_id` = advertiser id.

**Output 200:** `InvoiceOut` (`status: "issued"`)  
**400** if the advertiser has no offers or nothing unbilled. **404** if missing. Conversions become `invoice_status: billed`.

#### `POST /api/invoices/{invoice_id}/paid`

**Input:** path id. No body.  
**Output 200:** `InvoiceOut` with `status: "paid"`. Linked conversions become `invoice_status: paid`. Idempotent if already paid. **404** if missing.

---

### 8.9 Users — admin token only

Operators receive **403** `Admin access required`.

#### `GET /api/users`

**Output 200:** `UserOut[]`, newest first

#### `POST /api/users/{user_id}/approve`

Sets `status` to `active` and clears lockout.  
**Output 200:** `UserOut`  
**400** if targeting yourself. **404** if missing.

#### `POST /api/users/{user_id}/disable`

Sets `status` to `disabled` and revokes that user’s open sessions.  
**400** if targeting yourself, or if this would remove the last active admin.

#### `POST /api/users/{user_id}/role`

**Body:** `{ "role": "admin" }` or `{ "role": "operator" }`  
Publisher role cannot be set here.  
**400** if role is invalid, targeting yourself, or demoting the last active admin.

#### `POST /api/users/{user_id}/reset-link`

**Input:** path id. Account must be `active`.  
**Output 200:**

```json
{
  "reset_url": "http://127.0.0.1:5173/#/reset/…",
  "expires_at": "2026-12-20T07:40:00"
}
```

Previous unused reset tokens for that user are marked used.

---

### 8.10 Publisher — publisher token

Scoped to `user.affiliate_id`. No date filters.

#### `GET /api/publisher/dashboard`

Same shape as affiliate dashboard. Includes every **active** offer, plus inactive offers this publisher already clicked.

Each offer row includes `tracking_url` for this publisher.

#### `GET /api/publisher/clicks`

**Output 200:** `ClickOut[]` for this affiliate, newest first, **max 200**

#### `GET /api/publisher/conversions`

**Output 200:** `ConversionOut[]` for this affiliate, newest first, **max 200** (includes pending CPA rows)

#### `GET /api/publisher/payouts`

**Output 200:** `PayoutOut[]` for this affiliate

---

### 8.11 Intelligence — operator token

Listing insights/fraud runs a scan if the last scan is stale. `POST /scan` forces a rescan. Scans rewrite insight and fraud tables; they do not change conversion status.

#### `GET /api/ai/status`

**Output 200:**

```json
{
  "llm_configured": false,
  "model": "gpt-4o-mini",
  "narrator": "deterministic-fallback"
}
```

`narrator` is `hosted-llm` when `LLM_API_KEY` is set.

#### `POST /api/ai/scan`

**Input:** none  
**Output 200:**

```json
{ "insights": 2, "fraud_alerts": 1, "scanned_at": "2026-12-20T07:20:00" }
```

Counts are current table sizes after the forced scan.

#### `GET /api/ai/insights`

**Output 200:** array of

```json
{
  "id": 1,
  "offer_id": 3,
  "severity": "watch",
  "title": "…",
  "explanation": "…",
  "facts": {
    "offer_id": 3,
    "offer_name": "…",
    "window": "7 days",
    "previous_label": "Previous 7 days",
    "latest_label": "Latest 7 days",
    "previous_7_days": {},
    "latest_7_days": {},
    "signals": [],
    "previous_publishers": [],
    "latest_publishers": [],
    "recommendation": "Compare publisher conversion and approval rates between the two periods."
  },
  "created_at": "…"
}
```

Facts keys can vary with the comparison window (`7 days` or `2 days`).

#### `GET /api/ai/fraud`

**Output 200:** array of

```json
{
  "id": 1,
  "affiliate_id": 2,
  "offer_id": 3,
  "score": 40,
  "risk": "watch",
  "explanation": "…",
  "facts": {
    "affiliate_id": 2,
    "affiliate_name": "Rohan Media",
    "offer_id": 3,
    "offer_name": "…",
    "score": 40,
    "risk": "watch",
    "reasons": ["…"],
    "today_clicks": 20,
    "today_conversions": 8,
    "recommendation": "Review the traffic and conversion records before approving pending commissions."
  },
  "created_at": "…"
}
```

`risk`: `high` (score ≥ 50), `watch` (≥ 25), `low`. Alerts below score 25 are not stored. Ordered by score descending.

#### `POST /api/ai/copilot`

**Body:** `{ "question": "How is my network performing today?" }`  
Question required, max 1000 characters after trim.

**Output 200:**

```json
{
  "answer": "…",
  "facts": { "today_summary": {} },
  "tools": ["today_summary"]
}
```

`tools` is the list of fact keys used for that answer. The Q&A is stored for this user.

**400** if the question is empty or too long.

#### `GET /api/ai/copilot/history`

**Output 200:** last **20** messages for the logged-in operator:

```json
[{ "id": 9, "question": "…", "answer": "…", "created_at": "…" }]
```

#### `GET /api/ai/reconcile/sample.csv`

**Output 200:** `text/csv`

```csv
clickid,transaction_id,status,reason
replace-with-real-clickid,txn-1001,approved,
missing-clickid-example,txn-1002,approved,
replace-with-real-clickid,txn-1001,approved,duplicate example
```

#### `POST /api/ai/reconcile/upload`

**Content-Type:** `multipart/form-data`

| Field | Type | Required |
| --- | --- | --- |
| `advertiser_id` | int | yes |
| `file` | CSV file | yes |

CSV rules: UTF-8, ≤ 1 MB, ≤ 5000 rows, header required, must include `clickid` or `click_id`. Optional columns: `status`, `transaction_id` / `txn_id`, `reason`.

**Output 200 (`ReconciliationOut`):**

```json
{
  "id": 1,
  "advertiser_id": 1,
  "report_id": 1,
  "recorded": 12,
  "advertiser_approved": 10,
  "missing_count": 1,
  "rejected_count": 0,
  "mismatch_count": 1,
  "duplicate_count": 1,
  "extra_count": 1,
  "disputed_revenue": 100.0,
  "summary": "…",
  "draft_email": "…",
  "facts": {
    "advertiser_id": 1,
    "advertiser_name": "FinSave",
    "recorded": 12,
    "advertiser_rows": 11,
    "advertiser_approved": 10,
    "missing": [],
    "rejected": [],
    "mismatch": [],
    "duplicates": [],
    "extra": [],
    "disputed_revenue": 100.0
  },
  "created_at": "…"
}
```

**404** unknown advertiser. **400** bad CSV.

#### `GET /api/ai/reconcile`

**Output 200:** last **20** `ReconciliationOut` rows, newest first

#### `GET /api/ai/reconcile/{run_id}`

**Output 200:** one `ReconciliationOut` · **404** if missing

---

### 8.12 Endpoint index

| Method | URL | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/` | none | Product hint |
| GET | `/docs` | none | Swagger UI |
| GET | `/redoc` | none | ReDoc |
| GET | `/openapi.json` | none | OpenAPI schema |
| GET | `/api/health` | none | Health |
| GET | `/c` | none | Click + redirect |
| GET | `/postback` | none | Conversion postback |
| GET | `/demo/landing` | none | Demo advertiser page |
| POST | `/api/auth/register` | none | Pending operator signup |
| POST | `/api/auth/login` | none | Issue bearer token |
| POST | `/api/auth/logout` | user | Revoke session |
| GET | `/api/auth/me` | user | Current user |
| POST | `/api/auth/password` | user | Change password |
| POST | `/api/auth/forgot-password` | none | Start reset |
| POST | `/api/auth/reset-password` | none | Finish reset |
| GET/POST | `/api/advertisers` | operator | List / create |
| GET/PUT | `/api/advertisers/{id}` | operator | Get / update |
| GET | `/api/advertisers/{id}/dashboard` | operator | Advertiser dashboard |
| GET/POST | `/api/affiliates` | operator | List / create |
| GET/PUT | `/api/affiliates/{id}` | operator | Get / update |
| GET | `/api/affiliates/{id}/dashboard` | operator | Affiliate dashboard |
| GET/POST | `/api/offers` | operator | List / create |
| GET/PUT | `/api/offers/{id}` | operator | Get / update |
| GET | `/api/offers/{id}/tracking-link` | operator | Tracking + postback URLs |
| GET | `/api/stats/summary` | operator | Network totals |
| GET | `/api/stats` | operator | Offer × affiliate stats |
| GET | `/api/clicks` | operator | Click log |
| GET | `/api/conversions` | operator | Conversion log |
| POST | `/api/conversions/{id}/approve` | operator | Approve pending CPA |
| POST | `/api/conversions/{id}/reject` | operator | Reject pending CPA |
| GET | `/api/balances` | operator | Settlement balances |
| GET/POST | `/api/payouts` | operator | List / pay affiliate |
| GET/POST | `/api/invoices` | operator | List / bill advertiser |
| POST | `/api/invoices/{id}/paid` | operator | Mark invoice paid |
| GET | `/api/users` | admin | List users |
| POST | `/api/users/{id}/approve` | admin | Approve user |
| POST | `/api/users/{id}/disable` | admin | Disable user |
| POST | `/api/users/{id}/role` | admin | Set admin/operator |
| POST | `/api/users/{id}/reset-link` | admin | Issue reset URL |
| GET | `/api/publisher/dashboard` | publisher | Own dashboard |
| GET | `/api/publisher/clicks` | publisher | Own clicks |
| GET | `/api/publisher/conversions` | publisher | Own conversions |
| GET | `/api/publisher/payouts` | publisher | Own payouts |
| GET | `/api/ai/status` | operator | LLM status |
| POST | `/api/ai/scan` | operator | Force insight/fraud scan |
| GET | `/api/ai/insights` | operator | Campaign insights |
| GET | `/api/ai/fraud` | operator | Traffic alerts |
| POST | `/api/ai/copilot` | operator | Ask copilot |
| GET | `/api/ai/copilot/history` | operator | Own copilot history |
| GET | `/api/ai/reconcile/sample.csv` | operator | Sample recon CSV |
| POST | `/api/ai/reconcile/upload` | operator | Upload advertiser CSV |
| GET | `/api/ai/reconcile` | operator | List recon runs |
| GET | `/api/ai/reconcile/{id}` | operator | One recon run |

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

```mermaid
flowchart LR
  UI[Intelligence UI] --> Scan["POST /api/ai/scan"]
  UI --> List["GET insights / fraud"]
  Scan --> Ins[insights.py]
  Scan --> Fr[fraud.py]
  List --> Ensure["ensure_scan if older than 10 min"]
  Ensure --> Ins
  Ensure --> Fr
  UI --> Cop["POST /copilot"]
  Cop --> Tools[tools.py facts]
  Tools --> Narr[narrate.py]
  Narr --> LLM{LLM_API_KEY set?}
  LLM -->|yes| Host[OpenAI-compatible chat]
  LLM -->|no| Det[Deterministic fallback text]
```

If `LLM_API_KEY` is empty, insights / fraud / copilot still run on **local facts**. If the key is set, narration calls `{LLM_BASE_URL}/chat/completions` with model `LLM_MODEL`, temperature 0.2.

The system prompt forbids inventing metrics, approving payments, or banning publishers. Scans rewrite insight and fraud tables. They do not change conversion status.

**Scan freshness:** listing insights or fraud rescans when `last_scan_at` is missing or older than **10 minutes**. `POST /api/ai/scan` forces a rescan.

**Insight rules** compare two windows (7 days, else 2 days) and emit a card when margin drops ≥ 25%, CR drops ≥ 20%, clicks rise while conversions fall, approval rate drops, or the daily cap is ≥ 80% used.

**Fraud rules** score a publisher for the current UTC day: CR spike, median click-to-conversion under 5 seconds, IP concentration, click spike vs 7-day average, country shift, high reject rate. Score &lt; 25 is discarded. `watch` ≥ 25, `high` ≥ 50.

**Copilot** picks up to 3 tools from the question (`today_summary`, `yesterday_summary`, `top_publishers`, `weak_publishers`, `campaign_profit`, `losing_campaigns`, `focus_campaigns`, `unpaid_advertisers`, plus latest insights/fraud/recon). Default tools: today summary, campaign profit, top publishers.

**Reconcile CSV:** header required; `clickid` or `click_id`; optional `status`, `transaction_id`/`txn_id`, `reason`. Max 1 MB and 5000 rows.

---

## 11. Configuration

Loaded from environment and `.env`:

Pydantic maps env names case-insensitively (`ADMIN_USER` → `admin_user`).

| Variable | Default | Meaning |
| --- | --- | --- |
| `ADMIN_USER` / `ADMIN_PASSWORD` / `ADMIN_EMAIL` | admin / admin123 / admin@millionsight.local | Bootstrap admin (empty DB only) |
| `SESSION_PEPPER` | `millionsight-dev-pepper` | HMAC key for session and reset token hashes |
| `SESSION_HOURS` | 12 | Session lifetime |
| `LOCKOUT_FAILURES` | 5 | Failed logins before lock |
| `LOCKOUT_MINUTES` | 15 | Lock duration |
| `AUTH_RATE_LIMIT` | 20 | Auth hits per IP per window |
| `AUTH_RATE_WINDOW_SECONDS` | 60 | Rate-limit window |
| `PUBLIC_BASE_URL` | `http://127.0.0.1:8080` | Tracking and postback host |
| `APP_ORIGIN` | `http://127.0.0.1:5173` | Reset-link origin (`/#/reset/{token}`) |
| `RESET_MINUTES` | 30 | Reset token TTL |
| `DATABASE_URL` | `sqlite:///./millionsight.db` | SQLite or Postgres |
| `SMTP_HOST` | empty | If empty, forgot-password does not email |
| `SMTP_PORT` | 587 | SMTP port |
| `SMTP_USER` / `SMTP_PASSWORD` | empty | Optional SMTP login |
| `SMTP_FROM` | Millionsight noreply | From header |
| `SMTP_STARTTLS` | true | STARTTLS |
| `LLM_API_KEY` | empty | Optional narrator |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | Chat completions host |
| `LLM_MODEL` | `gpt-4o-mini` | Model name |

`.env.example` lists the common keys. Lockout, rate limit, SMTP, `APP_ORIGIN`, and `RESET_MINUTES` use code defaults until you add them to `.env`.

Without SMTP, an admin issues a reset link from **Users**. The public forgot-password response stays generic.

---

## 12. Local process map

```mermaid
flowchart TB
  PG["PostgreSQL :5432 optional"]
  API["Uvicorn API :8080 required"]
  UI["Vite UI :5173 required for panel"]
  PG --> API
  API --> UI
```

Start order: database (if Postgres) → API → UI.  
Stop order: UI → API. Postgres can stay running as a Windows service.

See `README.md` for exact start and stop commands.

---

## 13. What this system is not

- It does not buy ads or host advertiser sites.
- It does not sync with Offer18 / Affise. Millionsight **is** the system of record for its own clicks and conversions.
- Demo landing `/demo/landing` is only a local stand-in for a real advertiser postback.

---

## 14. Developer map

| You want to… | Start here |
| --- | --- |
| Add or change a JSON route | `app/routers/*.py` + `app/schemas.py` |
| Change click / postback rules | `app/routers/tracking.py`, `app/targeting.py` |
| Change login / roles | `app/routers/auth.py`, `app/auth.py`, `app/credentials.py` |
| Add a DB column | `app/models.py` **and** `app/migrate.py` |
| Switch SQLite ↔ Postgres | `.env` `DATABASE_URL`, restart API |
| Change CORS origins | `app/main.py` `allow_origins` **and** the UI host |
| Change insight / fraud / copilot | `app/ai/*` |
| See live contracts | http://127.0.0.1:8080/docs |

CORS is hardcoded to `http://127.0.0.1:5173` and `http://localhost:5173`. A new UI origin needs a code change.

Auth dependency cheat sheet:

| Dependency | Allows |
| --- | --- |
| `require_user` | Any active logged-in user |
| `require_admin` | `admin` or `operator` |
| `require_admin_role` | `admin` only |
| `require_publisher` | `publisher` with `affiliate_id` |

---

## 15. Known limits

- No automated tests in-repo.
- Click and conversion list endpoints cap at 300 rows (publisher lists: 200).
- Rate limit state is in-process memory. Multiple Uvicorn workers do not share it.
- SQLite is a single file. Concurrent writers will contend.
- Stats `GET /api/stats` walks every offer × affiliate pair in Python. Fine for demos, not for large networks.
- IP and user-agent are stored on clicks and omitted from list APIs.
- Invoice “billed” totals sum **all** invoice amounts, including unpaid issued invoices.
- The UI must be rebuilt if `VITE_API_URL` changes. The API tracking host is `PUBLIC_BASE_URL`.
- Bootstrap admin is created only on an empty `users` table. Changing `ADMIN_PASSWORD` later does not update the existing admin.
