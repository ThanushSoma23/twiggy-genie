# Twiggy Genie — Your cravings, our magic.

**Twiggy Genie** is an AI-powered, safety-first food discovery and ordering platform built for the **India AI Open Challenge (Round 2 — AI Engineer)**. It pairs a **React + TypeScript + Vite** web application with a **Python FastAPI** backend, **Supabase PostgreSQL**, **Supabase Auth (JWT/JWKS)**, an **OpenAI-powered conversational waiter**, and a **14-tool Model Context Protocol (MCP)** execution layer.

> **Core safety principle:** The AI assistant never queries the database directly, never decides whether a dish is safe for a dietary restriction or allergen, and never places an order without explicit user confirmation (plus a second confirmation strictly above ₹2,000). Every rule is enforced deterministically by backend services.

---

## Table of Contents

1. [Overview & Problem Statement](#overview--problem-statement)
2. [Feature Status & Implemented Capabilities](#feature-status--implemented-capabilities)
3. [Technology Stack](#technology-stack)
4. [Repository Structure](#repository-structure)
5. [Architecture Overview](#architecture-overview)
6. [Prerequisites](#prerequisites)
7. [Backend Setup (Local)](#backend-setup-local)
8. [Frontend Setup (Local)](#frontend-setup-local)
9. [Environment Variable Reference](#environment-variable-reference)
10. [API Endpoint Overview](#api-endpoint-overview)
11. [Genie AI & MCP Tools](#genie-ai--mcp-tools)
12. [Authentication & Security](#authentication--security)
13. [Testing & Code Quality](#testing--code-quality)
14. [Deployment](#deployment)
15. [Current Limitations & Future Improvements](#current-limitations--future-improvements)
16. [Supporting Documentation](#supporting-documentation)
17. [Security Notes & Contributing](#security-notes--contributing)
18. [India AI Open Project](#india-ai-open-project)

---

## Overview & Problem Statement

Ordering food with strict dietary rules (vegetarian, eggetarian, Jain-friendly), allergen exclusions (peanut, dairy, gluten, shellfish, soy, tree nut, egg), budgets, spice tolerances, and delivery-radius limits is error-prone when handled through keyword search alone—and risky when delegated naively to an LLM that can hallucinate ingredients, follow prompt injections inside merchant text, or trigger unwanted orders.

Twiggy Genie solves this by separating **language understanding** from **deterministic commerce enforcement**:

- **Structured PostgreSQL catalog** preserving canonical IDs (`R001`–`R120` restaurants across 6 Indian cities and `D0001`–`D3000` dishes).
- **Server-enforced safety engine** (`SafetyService`) shared by REST, MCP, and the AI agent.
- **Controlled MCP tool layer** (`TwiggyMCPExecutor` + standalone `MCPServer`) exposing exactly 14 Pydantic-validated tools.
- **Dual-mode Genie AI waiter** powered by OpenAI (`gpt-4o-mini` by default) with automatic **deterministic fallback** when no API key is configured or the LLM provider is unavailable.
- **Cryptographic Supabase Auth** (registered users and anonymous guest sessions) with zero trust in spoofable identity headers.

---

## Feature Status & Implemented Capabilities

| Capability | Status | Notes |
| --- | --- | --- |
| **Restaurant discovery** | Implemented | Filter by city, cuisine, open status, price band (`1`–`4`), minimum rating, and name substring via `GET /api/restaurants`. Merchant descriptions are wrapped in `<untrusted_restaurant_data>` envelopes on detail views. |
| **Location-aware discovery** | Implemented | `GET /api/restaurants` supports `lat`, `lng`, and `radius_km` (defaults to `10.0 km` when coordinates are provided, max `25` nearby results, sorted closest first via Haversine distance). `DishService.search_dishes`, MCP `search_dishes`, and group recipient endpoints also enforce a `10 km` radius; `GET /api/dishes` currently filters by `city` rather than raw `lat`/`lng`. |
| **Dish search & filtering** | Implemented | Filter by restaurant, city, open restaurants, `veg_type`, `jain_friendly`, `diet_type`, excluded `allergens`, `min_spice_level`/`max_spice_level` (`0`–`5`), `max_price`, `max_prep_minutes`, availability, substring query, and sort order (`rating`, `price_asc`, `price_desc`, `prep_time`, `name`, `id`, `distance`). |
| **Dietary & allergen preferences** | Implemented | Persistent user preferences stored in `user_dietary_profiles` and `user_allergen_preferences`. Saved allergen exclusions are **strictly unioned** with per-request exclusions and cannot be silently dropped. |
| **Genie conversational AI** | Implemented | Multi-turn waiter (`POST /api/chat`) supporting shortlist memory, ordinal references ("the second one"), dish comparisons, mood/budget/spice refinements, "bored of X" exclusions, automatic veg/non-veg explore mode switching, and grounded synthesis. |
| **OpenAI integration & fallback** | Implemented | `OpenAIProvider` (`openai >= 2.0`) generates structured `AgentPlan` JSON. When `OPENAI_API_KEY` is blank/placeholder or fails, `POST /api/chat` falls back cleanly to `mode: "deterministic_fallback"` (`agent_ready: false`) using the same MCP tools. |
| **MCP tools (14 tools)** | Implemented | Official Python MCP SDK v2.x server (`app/mcp/server.py`) runnable standalone over stdio, and executed in-process via `TwiggyMCPExecutor` during API chat requests. |
| **User auth & guest sessions** | Implemented | Supabase Auth JWT verification (`ES256`/`RS256` via JWKS, optional legacy `HS256`). Frontend supports email/password sign-in/up and anonymous guest sessions that preserve the same `user_id` (`sub`) when upgraded. |
| **Cart management** | Implemented | Persistent PostgreSQL carts (`carts`, `cart_items`) supporting items from **multiple restaurants in one cart**, quantity limits (`1`–`50`), open-restaurant gates, safety checks, and budget validation. |
| **Order preview & confirmation** | Implemented | Two-step checkout: `POST /api/orders/preview` creates `pending_confirmation` snapshots with a single-use `confirmation_token` (SHA-256 hashed at rest) and provisional Haversine ETA; `POST /api/orders/confirm` requires `user_confirmed: true`, constant-time token match, `Idempotency-Key`, and `high_value_confirmed: true` when combined total strictly exceeds ₹2,000. |
| **Multi-destination & group celebration orders** | Partially implemented | Multi-destination checkout preview/confirm (`destinations[]` on `POST /api/orders/preview`) and `/api/group-orders` CRUD, per-recipient 10 km discovery, dish assignment, preview, and atomic confirmation are implemented. **However**, *draft* group orders are stored in process-local memory (`InMemoryGroupOrderStore`), and *confirmed* group orders are persisted via `orders.safety_summary` JSONB metadata (`checkout_group_id` / `group_order_id`) rather than a dedicated `group_orders` database table. |
| **Delivery ETA estimation** | Partially implemented | Pluggable `TravelTimeProvider` interface with `ProvisionalHaversineProvider` (`22 km/h` assumed average speed + `5 min` dispatch buffer). Always labeled `is_provisional: true`; no live traffic routing API is connected. |
| **Live payment gateway** | Planned | Not implemented. Orders transition directly from `pending_confirmation` to `confirmed` upon explicit user consent and token validation; no real payment processor is integrated. |
| **Real-time order tracking / kitchen lifecycle** | Planned | The `orders.status` CHECK constraint includes `preparing`, `out_for_delivery`, `delivered`, and `cancelled`, but there are no automated transitions, courier feeds, or status-update webhooks. |
| **Distributed chat / group draft / rate-limit state** | Planned | Conversation history, draft group orders, and sliding-window rate-limit counters currently live in single-process memory. |

---

## Technology Stack

### Backend
- **Framework:** FastAPI `>=0.115.0`, Uvicorn `>=0.30.0`, Pydantic v2 `>=2.7.0`, `pydantic-settings >=2.3.0`
- **Database & ORM:** Supabase PostgreSQL (portable to local/self-hosted PostgreSQL), SQLAlchemy 2.0 (`>=2.0.30,<2.1.0`), `psycopg[binary] >=3.2.0` (v3), Alembic `>=1.13.0`
- **Auth & Security:** `PyJWT[crypto] >=2.9.0` (asymmetric JWKS `ES256`/`RS256`, optional legacy `HS256`), `secrets`, `hmac.compare_digest`, SHA-256 token hashing
- **AI & MCP:** OpenAI Python SDK `>=2.0.0,<3.0.0`, official Python MCP SDK `>=2.0.0,<3.0.0` (`MCPServer`)
- **Runtime & Packaging:** Python `>=3.11` (container pinned to `3.12`), `requirements.lock` with SHA-256 hashes, `Dockerfile` (non-root `appuser`)

### Frontend
- **Framework:** React `18.3.1`, TypeScript `5.7.2`, Vite `6.0.7`, React Router DOM `6.28.1`
- **Styling & Icons:** Tailwind CSS `3.4.17`, PostCSS, Autoprefixer, `lucide-react`
- **Auth Client:** `@supabase/supabase-js` (`2.121.0`)
- **Visual Assets:** 83 curated local image files under `frontend/public/images/` (`curated/`, `dishes/`, and root hero/feast assets)

### Tooling & Testing
- **Tests:** `pytest >=8.2.0`, `pytest-asyncio >=0.23.0`, `httpx >=0.27.0` (26 test modules across `unit`, `api`, `agent`, `mcp`, and `integration`)
- **Static Checks:** Ruff (`py311` target, line length `100`), Mypy (`python_version = "3.12"`), TypeScript (`tsc --noEmit`)

---

## Repository Structure

```text
twiggy-genie/
├── .dockerignore
├── .env.example                        # Backend environment template (placeholders only)
├── .gitignore
├── .python-version                     # Pins Python 3.12
├── ARCHITECTURE.md                     # Detailed system architecture & Mermaid diagrams
├── Dockerfile                          # Non-root production container (python:3.12-slim)
├── README.md                           # Project overview & setup guide
├── alembic.ini                         # Alembic configuration
├── openapi.json                        # Exported OpenAPI 3.1 specification (28 operations)
├── pyproject.toml                      # Dependencies, pytest markers, ruff & mypy config
├── requirements.lock                   # Hash-pinned runtime + agent dependencies
├── alembic/
│   ├── env.py                          # Portable migration env (prefers DIRECT_DATABASE_URL)
│   ├── script.py.mako
│   └── versions/
│       └── 20261222_0001_initial_schema.py  # Creates 9 PostgreSQL/SQLite-portable tables
├── app/
│   ├── __init__.py                     # Package version (0.2.0)
│   ├── main.py                         # FastAPI app factory, CORS, lifespan, error handlers
│   ├── agent/
│   │   ├── constraints.py              # Deterministic intent/constraint & confirmation parser
│   │   ├── orchestrator.py             # TwiggyAgentOrchestrator (agent + fallback loop)
│   │   ├── provider.py                 # LLMProvider ABC & OpenAIProvider (SDK v2.x)
│   │   └── state.py                    # ConversationConstraints & InMemoryConversationStore
│   ├── api/
│   │   ├── __init__.py                 # Aggregates REST routers under /api
│   │   ├── deps.py                     # JWT verification, DB sessions, rate limits, DI
│   │   ├── error_handlers.py           # Consistent APIErrorResponse JSON handlers
│   │   └── routers/
│   │       ├── cart.py                 # /api/cart endpoints
│   │       ├── chat.py                 # /api/chat (Genie AI + MCP)
│   │       ├── dishes.py               # /api/dishes
│   │       ├── group_orders.py         # /api/group-orders endpoints
│   │       ├── health.py               # /health
│   │       ├── orders.py               # /api/orders endpoints
│   │       ├── restaurants.py          # /api/restaurants endpoints
│   │       └── users.py                # /api/users/me/profile
│   ├── core/
│   │   ├── auth.py                     # SupabaseJWTVerifier & AuthenticatedIdentity
│   │   ├── config.py                   # Typed pydantic-settings configuration
│   │   ├── exceptions.py               # Domain exception hierarchy (401/403/404/409/422/429)
│   │   ├── logging.py                  # Structured logging with secret redaction filter
│   │   ├── rate_limit.py               # Bounded SlidingWindowRateLimiter (Protocol-backed)
│   │   └── security.py                 # Untrusted-data sandboxing, tokens, disclaimers
│   ├── db/
│   │   ├── base.py                     # SQLAlchemy 2.0 DeclarativeBase & TimestampMixin
│   │   ├── session.py                  # Lazy engine factory, get_db(), health check
│   │   ├── types.py                    # Portable JSONType (PostgreSQL JSONB / SQLite JSON)
│   │   └── url_utils.py                # Driver normalization, Supabase pooler & SSL detection
│   ├── mcp/
│   │   ├── context.py                  # ToolExecutionContext (session, user, safety defaults)
│   │   ├── executor.py                 # TwiggyMCPExecutor (14 Pydantic-validated tools)
│   │   ├── schemas.py                  # MCP tool input/output Pydantic v2 schemas
│   │   └── server.py                   # Standalone Python MCP SDK v2.x stdio server
│   ├── models/
│   │   ├── cart.py                     # Cart, CartItem
│   │   ├── dish.py                     # Dish
│   │   ├── order.py                    # Order, OrderItem
│   │   ├── restaurant.py               # Restaurant
│   │   └── user.py                     # User, UserDietaryProfile, UserAllergenPreference
│   ├── repositories/
│   │   ├── cart_repository.py          # Cart queries & archival
│   │   ├── dish_repository.py          # Dish search, nearby & upsert queries
│   │   ├── order_repository.py         # Order lookup, idempotency & history queries
│   │   ├── restaurant_repository.py    # Restaurant list, nearby Haversine & city centroids
│   │   └── user_repository.py          # User, dietary profile & allergen CRUD
│   ├── schemas/                        # Pydantic v2 request/response DTOs
│   │   ├── cart.py
│   │   ├── chat.py
│   │   ├── common.py                   # DietType, VegType, APIErrorResponse
│   │   ├── dish.py
│   │   ├── group_order.py
│   │   ├── order.py
│   │   ├── restaurant.py
│   │   └── user.py
│   └── services/
│       ├── cart_service.py             # Multi-restaurant cart rules & revalidation
│       ├── dish_service.py             # Menu/search filtering, nearby & safety enforcement
│       ├── eta_service.py              # Pluggable TravelTimeProvider + ProvisionalHaversine
│       ├── group_order_service.py      # Group celebration orders (in-memory drafts + PG confirm)
│       ├── order_service.py            # Preview, token check, >₹2,000 gate, idempotency
│       ├── restaurant_service.py       # Nearby discovery, open-status gate, untrusted view
│       └── safety_service.py           # Deterministic dietary & allergen validator
├── data/
│   └── twiggy_genie_v1/                # Canonical dataset (R001–R120, D0001–D3000, intents)
│       ├── README.md
│       ├── dishes.csv
│       ├── dishes.json
│       ├── intents.json
│       ├── restaurants.csv
│       └── restaurants.json
├── docs/                               # Supporting setup & integration guides
│   ├── FLOOT_INTEGRATION.md
│   ├── GOOGLE_CLOUD_RUN_DEPLOYMENT.md
│   ├── MCP_AND_AGENT.md
│   └── SUPABASE_SETUP.md
├── frontend/
│   ├── .env.example                    # Frontend environment template
│   ├── index.html
│   ├── package.json
│   ├── package-lock.json
│   ├── postcss.config.js
│   ├── tailwind.config.js
│   ├── tsconfig.json
│   ├── vite.config.ts
│   ├── public/
│   │   ├── _redirects                  # SPA fallback rule (/* /index.html 200)
│   │   └── images/                     # 83 curated local dish/restaurant/hero assets
│   └── src/
│       ├── App.tsx                     # React Router routes
│       ├── main.tsx
│       ├── index.css
│       ├── components/
│       │   ├── auth/AuthModal.tsx
│       │   ├── common/                 # BrandLogo, DietBadge, DishCard, RestaurantCard, SpiceMeter, Toast
│       │   ├── group/GroupOrderPanel.tsx
│       │   ├── home/HeroCarousel.tsx
│       │   └── layout/                 # AppLayout, Header, MobileNav, Sidebar
│       ├── context/AppContext.tsx      # Auth, catalog, cart, group order, & local demo state
│       ├── data/                       # curatedDishes.ts, dishImageCatalog.ts, mockData.ts
│       ├── pages/                      # Home, Explore, Restaurants, RestaurantDetail, GenieAI, Cart, Checkout, Orders, Profile
│       ├── services/
│       │   ├── apiClient.ts            # Typed FastAPI client with Bearer refresh & retries
│       │   └── supabaseClient.ts       # Public Supabase Auth client
│       └── types/index.ts
├── scripts/
│   ├── export_openapi.py               # Exports FastAPI OpenAPI schema to openapi.json
│   ├── import_dataset.py               # Idempotent dataset validator & PostgreSQL upserter
│   └── verify_db.py                    # Checks DB connectivity, pool mode, and SSL
└── tests/
    ├── conftest.py
    ├── agent/                          # 10 test modules (mocked LLM provider)
    ├── api/                            # 3 test modules (REST, Supabase auth, group orders)
    ├── integration/                    # 1 live PostgreSQL test module (TEST_DATABASE_URL)
    ├── mcp/                            # 1 MCP server & tool contract test module
    └── unit/                           # 11 unit test modules (models, services, security, migrations)
```

---

## Architecture Overview

Twiggy Genie follows a strict layered architecture where **domain services** are the single source of truth for all business and safety rules:

```text
React/Vite Frontend (Supabase JS Auth + apiClient)
        │
        ├── Public GETs ──────────────────────┐
        └── Authenticated Bearer JWT ─────────▼
                                  FastAPI REST API (app/api/)
                                    ├── SupabaseJWTVerifier (JWKS)
                                    ├── SlidingWindowRateLimiter
                                    └── Centralized Error Handlers
                                              │
            ┌─────────────────────────────────┴──────────────────────────────────┐
            ▼                                                                    ▼
  Domain Services (app/services/)                                  Genie AI (app/agent/)
  SafetyService, RestaurantService,                                TwiggyAgentOrchestrator
  DishService, CartService, ETAService,                            OpenAIProvider (or fallback)
  OrderService, GroupOrderService                                        │
            ▲                                                            ▼
            └─────────────────── TwiggyMCPExecutor (14 tools) ◄──────────┘
                                              │
                                              ▼
                                Repositories (app/repositories/)
                                SQLAlchemy 2.0 ORM (app/models/)
                                              │
                                              ▼
                             Supabase PostgreSQL (9 tables)
```

For full component diagrams, sequence flows, database ER schema, security trust boundaries, and trade-offs, see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Prerequisites

- **Python** `3.11+` (`3.12` recommended; matches `.python-version` and `Dockerfile`)
- **Node.js** `18+` and **npm** (for the React + Vite frontend)
- **PostgreSQL database** — either a [Supabase](https://supabase.com) PostgreSQL project (primary target) or a local PostgreSQL `15+` instance
- **Supabase Auth project** (required for live authenticated endpoints; optional if running the frontend in local demo mode)
- **OpenAI API key** *(optional)* — omit or leave as a placeholder to run Genie AI in safe deterministic fallback mode
- **Docker** *(optional)* — only needed for container builds / Cloud Run deployment

---

## Backend Setup (Local)

### 1. Clone the repository

```powershell
git clone https://github.com/ThanushSoma23/twiggy-genie.git
cd twiggy-genie
```

### 2. Create and activate a Python virtual environment

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install backend dependencies

```powershell
pip install --upgrade pip
pip install -e ".[dev,agent]"
```

This installs FastAPI, SQLAlchemy 2.0, `psycopg` v3, Alembic, `PyJWT[crypto]`, the **MCP SDK v2.x**, **OpenAI SDK v2.x**, and test/lint tools (`pytest`, `httpx`, `ruff`, `mypy`).

### 4. Configure environment variables

Copy `.env.example` to `.env` and fill in your local values (never commit `.env`):

```powershell
Copy-Item .env.example .env
```

See the [Environment Variable Reference](#environment-variable-reference) below and [docs/SUPABASE_SETUP.md](docs/SUPABASE_SETUP.md) for Supabase connection string setup (transaction pooler port `6543` for runtime, session pooler/direct port `5432` for migrations and bulk imports).

### 5. Verify database connectivity & run Alembic migrations

```powershell
python -m scripts.verify_db
python -m scripts.verify_db --direct
alembic upgrade head
alembic current
```

`alembic/env.py` automatically prefers `DIRECT_DATABASE_URL` and falls back to `DATABASE_URL`. To preview SQL without modifying the database:

```powershell
alembic upgrade head --sql
```

### 6. Validate and import the canonical dataset (idempotent)

```powershell
# Validate JSON files without touching the database
python -m scripts.import_dataset --dry-run

# Upsert R001–R120 (120 restaurants) and D0001–D3000 (3,000 dishes)
python -m scripts.import_dataset --use-direct-url

# Verify row counts and sentinel IDs (R001, D0001)
python -m scripts.import_dataset --verify-only --use-direct-url
```

Re-running `import_dataset` is safe and idempotent (`INSERT ... ON CONFLICT (id) DO UPDATE`).

### 7. Start the FastAPI server

```powershell
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Once running:
- **Health check:** `http://127.0.0.1:8000/health`
- **Swagger UI:** `http://127.0.0.1:8000/docs` *(disabled automatically when `APP_ENV=production` unless `EXPOSE_API_DOCS=true`)*
- **ReDoc:** `http://127.0.0.1:8000/redoc`
- **OpenAPI JSON:** `http://127.0.0.1:8000/openapi.json`

To run the standalone MCP server over stdio:

```powershell
python -m app.mcp.server
```

To regenerate the tracked `openapi.json` snapshot after schema changes:

```powershell
python -m scripts.export_openapi
```

---

## Frontend Setup (Local)

### 1. Install dependencies

```powershell
cd frontend
npm install
```

### 2. Configure frontend environment variables

```powershell
Copy-Item .env.example .env.local
```

Set the public values in `frontend/.env.local`:

```env
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_SUPABASE_URL=https://<YOUR_PROJECT_REF>.supabase.co
VITE_SUPABASE_PUBLISHABLE_KEY=<YOUR_SUPABASE_PUBLISHABLE_KEY>
```

- **Local demo mode:** Leave `VITE_API_BASE_URL` blank to browse local mock data and `localStorage` state without starting FastAPI.
- **Security:** Never place database URLs, `service_role` keys, `SECRET_KEY`, or `OPENAI_API_KEY` in `VITE_*` variables.

### 3. Start the Vite dev server

```powershell
npm run dev
```

The app runs on `http://localhost:5173` (already included in the backend default `CORS_ALLOWED_ORIGINS`).

### 4. Typecheck & production build

```powershell
npm run typecheck
npm run build
npm run preview
```

---

## Environment Variable Reference

### Backend (`.env.example`)

All values below are placeholders—never commit real credentials.

#### Application & CORS

| Variable | Default / Example | Description |
| --- | --- | --- |
| `APP_NAME` | `"Twiggy Genie API"` | FastAPI title and startup log label. |
| `APP_ENV` | `development` | One of `development`, `staging`, `production`, `test`. In `production`, wildcard `*` CORS origins are rejected and API docs default to disabled. |
| `APP_DEBUG` | `false` | Debug flag. |
| `EXPOSE_API_DOCS` | *(unset / commented)* | Explicitly enable or disable `/docs`, `/redoc`, and `/openapi.json`. Defaults to enabled outside `production`. |
| `LOG_LEVEL` | `INFO` | Python logging level (with secret redaction filter attached). |
| `API_PREFIX` | `/api` | Mount prefix for REST API routers (`/health` stays at root). |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:3000,http://localhost:5173` | Comma-separated allowed browser origins. Wildcards are rejected in `production`. |

#### Database, Pooling & SSL

| Variable | Default / Example | Description |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql://postgres.<YOUR_PROJECT_REF>:<YOUR_DB_PASSWORD>@aws-0-<YOUR_REGION>.pooler.supabase.com:6543/postgres?sslmode=require` | Primary SQLAlchemy runtime database URL (Supabase transaction pooler port `6543`, or local PostgreSQL). Bare `postgres://`/`postgresql://` URLs are normalized to `postgresql+psycopg://`. |
| `DIRECT_DATABASE_URL` | `postgresql://postgres.<YOUR_PROJECT_REF>:<YOUR_DB_PASSWORD>@aws-0-<YOUR_REGION>.pooler.supabase.com:5432/postgres?sslmode=require` | Preferred URL for Alembic migrations and `--use-direct-url` dataset imports (session pooler or direct port `5432`). Falls back to `DATABASE_URL` if unset. |
| `TEST_DATABASE_URL` | *(unset / commented)* | Optional live PostgreSQL URL used exclusively by `tests/integration`. Integration tests skip cleanly if unset. |
| `DB_POOL_MODE` | `auto` | `auto`, `session`, or `transaction`. `auto` detects port `6543` and enables `NullPool` with disabled prepared statements (`prepare_threshold=None`). |
| `DB_SSL_MODE` | *(empty = auto)* | Optional override (`disable`, `allow`, `prefer`, `require`, `verify-ca`, `verify-full`). Defaults to `require` for Supabase hosts; does not force SSL on `localhost` or SQLite. |
| `DB_POOL_SIZE` | `5` | SQLAlchemy `QueuePool` size (when not using `NullPool`). |
| `DB_MAX_OVERFLOW` | `5` | Extra connections allowed above `DB_POOL_SIZE`. |
| `DB_POOL_TIMEOUT` | `30` | Connection checkout timeout in seconds. |
| `DB_POOL_RECYCLE` | `300` | Seconds before recycling pooled connections. |
| `DB_ECHO` | `false` | SQLAlchemy SQL statement logging (`false` recommended). |

#### Dataset & Business Rules

| Variable | Default / Example | Description |
| --- | --- | --- |
| `DATASET_DIR` | `data/twiggy_genie_v1` | Path to canonical `restaurants.json` / `dishes.json` seed directory. |
| `HIGH_VALUE_ORDER_THRESHOLD` | `2000` | INR threshold above which orders require secondary explicit `high_value_confirmed=true`. |
| `DEFAULT_DELIVERY_FEE` | `40` | Flat INR delivery fee applied per restaurant/destination order group. |
| `TAX_RATE` | `0.05` | Tax multiplier applied to subtotal (default 5%). |
| `DEFAULT_CURRENCY` | `INR` | Default order/cart currency code. |

#### Security & Supabase Auth

| Variable | Default / Example | Description |
| --- | --- | --- |
| `SECRET_KEY` | `<CHANGE_ME_GENERATE_A_RANDOM_SECRET>` | Random application secret (`python -c "import secrets; print(secrets.token_urlsafe(32))"`). |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Reserved token lifetime setting (minutes). |
| `SUPABASE_URL` | `https://<YOUR_PROJECT_REF>.supabase.co` | Public Supabase project URL used to derive default JWKS endpoint and expected `iss` claim. |
| `SUPABASE_JWT_AUDIENCE` | `authenticated` | Expected JWT `aud` claim for Supabase access tokens. |
| `SUPABASE_JWKS_URL` | *(unset / commented)* | Optional override for JWKS URL (defaults to `<SUPABASE_URL>/auth/v1/.well-known/jwks.json`). |
| `SUPABASE_JWT_ISSUER` | *(unset / commented)* | Optional override for JWT issuer (defaults to `<SUPABASE_URL>/auth/v1`). |
| `SUPABASE_JWT_SECRET` | *(unset / commented)* | Optional legacy `HS256` symmetric secret fallback (prefer asymmetric `ES256`/`RS256` JWKS). |

*(Also supported in `app/core/config.py`, though omitted from `.env.example`: `AUTH_JWT_LEEWAY_SECONDS`, default `10`.)*

#### LLM / Agent & Routing

| Variable | Default / Example | Description |
| --- | --- | --- |
| `LLM_PROVIDER` | `openai` | Agent provider selector. |
| `OPENAI_API_KEY` | `<YOUR_OPENAI_API_KEY>` | OpenAI API key. Leave blank or as a `<...>` placeholder to run in safe deterministic fallback mode. |
| `OPENAI_MODEL` | `gpt-4o-mini` | OpenAI model used for structured `AgentPlan` generation and reply synthesis. |
| `OPENAI_TIMEOUT_SECONDS` | `20` | Request timeout (seconds) for OpenAI API calls. |
| `AGENT_MAX_TOOL_CALLS` | `6` | Upper bound on MCP tool calls executed per chat turn. |
| `ROUTING_PROVIDER` | `provisional_haversine` | ETA provider identifier (Haversine estimates are always flagged provisional). |
| `ROUTING_API_KEY` | *(empty)* | Reserved for a future live routing provider. |

#### Rate Limiting & Bounded Conversation Storage

| Variable | Default / Example | Description |
| --- | --- | --- |
| `RATE_LIMIT_ENABLED` | `true` | Enables single-process sliding-window rate limiting on chat and write routes. |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Sliding window duration (seconds). |
| `RATE_LIMIT_CHAT_PER_WINDOW` | `12` | Max `POST /api/chat` requests per authenticated user per window. |
| `RATE_LIMIT_WRITE_PER_WINDOW` | `30` | Max sensitive write requests per authenticated user per window. |
| `RATE_LIMIT_MAX_KEYS` | `10000` | LRU cap on tracked rate-limit keys. |
| `CONVERSATION_TTL_SECONDS` | `1800` | TTL (seconds) for in-memory conversation state. |
| `CONVERSATION_MAX_COUNT` | `500` | LRU cap on active in-memory conversations. |
| `CONVERSATION_MAX_MESSAGES` | `20` | Max retained messages per conversation. |

### Frontend (`frontend/.env.example`)

| Variable | Default / Example | Description |
| --- | --- | --- |
| `VITE_API_BASE_URL` | *(empty = demo mode)* | Base URL of the FastAPI backend (e.g., `http://127.0.0.1:8000`). Leave blank for local mock/demo mode. |
| `VITE_SUPABASE_URL` | *(empty)* | Public Supabase project URL for browser Auth (`@supabase/supabase-js`). |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | *(empty)* | Public Supabase publishable key (`sb_publishable_...`). **Never** use `service_role`. |

---

## API Endpoint Overview

All 28 operations below are verified against `app/api/routers/` and `openapi.json`. Protected endpoints require `Authorization: Bearer <supabase-jwt>`.

### Health & Catalog (Public)

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | API and database health (`503` if DB unreachable; hides `server_version` in `production`). |
| `GET` | `/api/restaurants` | List/filter restaurants (`city`, `cuisine`, `is_open`, `price_band`, `min_rating`, `query`, `lat`, `lng`, `radius_km`, `limit`, `offset`). Defaults to `10.0 km` radius (max `25` results) when `lat`/`lng` are supplied. |
| `GET` | `/api/restaurants/{restaurant_id}` | Restaurant metadata plus sandboxed `wrapped_description` and `untrusted_data_notice`. |
| `GET` | `/api/restaurants/{restaurant_id}/menu` | Restaurant menu filtered by `diet_type`, `allergens`, `only_available`, `sort_by`. |
| `GET` | `/api/dishes` | Search dishes (`restaurant_id`, `city`, `only_open_restaurants`, `veg_type`, `jain_friendly`, `diet_type`, `allergens`, `min_spice_level`, `max_spice_level`, `max_price`, `max_prep_minutes`, `query`, `only_available`, `sort_by`, `limit`, `offset`). |

### User Profile (Authenticated)

| Method | Path | Rate Limit | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/users/me/profile` | — | Fetch authenticated user profile, dietary preference, and allergen exclusions. |
| `PUT` | `/api/users/me/profile` | Write | Upsert dietary preference (`veg`, `jain`, `egg`, `nonveg`), max spice, budget, address, and allergens. |

### Shopping Cart (Authenticated)

| Method | Path | Rate Limit | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/cart` | — | Retrieve and revalidate active cart with server-calculated subtotal and `restaurant_ids`. |
| `POST` | `/api/cart/items` | Write | Add dish (multi-restaurant carts supported; enforces open, availability, safety, quantity `1`–`50`, and budget). |
| `PATCH` | `/api/cart/items/{item_id}` | Write | Update quantity by cart item UUID or `dish_id` with full revalidation. |
| `DELETE` | `/api/cart/items/{item_id}` | Write | Remove cart item by UUID or `dish_id`. |

### Orders (Authenticated)

| Method | Path | Rate Limit | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/orders/preview` | Write | Revalidate cart and create `pending_confirmation` order preview(s) (single or multi-restaurant / multi-`destinations`), single-use `confirmation_token`, and provisional ETA. |
| `POST` | `/api/orders/confirm` | Write | Confirm previewed order(s) atomically; requires `user_confirmed: true`, valid token, `Idempotency-Key` (header or body), and `high_value_confirmed: true` if combined total > ₹2,000. |
| `GET` | `/api/orders` | — | Paginated order history for the authenticated user. |
| `GET` | `/api/orders/{order_id}` | — | Order details and line items (returns `404` for non-owners). |

### Group Celebration Orders (Authenticated)

| Method | Path | Rate Limit | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/group-orders` | Write | Create an in-memory draft group celebration order. |
| `GET` | `/api/group-orders` | — | List active in-memory drafts and PostgreSQL-persisted confirmed groups. |
| `GET` | `/api/group-orders/{group_id}` | — | Retrieve a draft group owned by the authenticated user. |
| `PATCH` | `/api/group-orders/{group_id}` | Write | Update group name, occasion, or active recipient. |
| `POST` | `/api/group-orders/{group_id}/recipients` | Write | Add a recipient (address, city, optional coordinates, diet, allergens). |
| `PATCH` | `/api/group-orders/{group_id}/recipients/{recipient_id}` | Write | Update recipient details or preferences. |
| `DELETE` | `/api/group-orders/{group_id}/recipients/{recipient_id}` | Write | Remove recipient and unassign their dishes. |
| `PUT` | `/api/group-orders/{group_id}/assignments` | Write | Assign a dish to a recipient (checks city match when coordinates are absent). |
| `GET` | `/api/group-orders/{group_id}/recipients/{recipient_id}/restaurants` | — | Discover nearby restaurants within `10 km` for that recipient. |
| `GET` | `/api/group-orders/{group_id}/recipients/{recipient_id}/dishes` | — | Discover dishes within `10 km` honoring global + recipient diet and allergens. |
| `POST` | `/api/group-orders/{group_id}/preview` | Write | Preview combined multi-destination checkout via `OrderService.preview_order`. |
| `POST` | `/api/group-orders/{group_id}/confirm` | Write | Confirm all destination orders atomically via `OrderService.confirm_order`. |

### Genie AI Chat (Authenticated)

| Method | Path | Rate Limit | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/chat` | Chat | Execute conversational turn through `TwiggyAgentOrchestrator` and the 14 approved MCP tools. Returns `mode: "agent"` or `"deterministic_fallback"`, `tool_trace`, recommendations, cart/preview state, and disclaimers. |

### Error Envelope

All domain, validation, auth, rate-limit, and unexpected errors return:

```json
{
  "error": "Human-readable safe error message.",
  "code": "dietary_violation",
  "details": {}
}
```

---

## Genie AI & MCP Tools

1. **Controlled 14-tool MCP layer (`app/mcp/`):**
   - Catalog & discovery: `search_restaurants`, `get_restaurant_details`, `get_menu`, `search_dishes`
   - Safety validation: `check_dietary_constraints`, `check_allergens`
   - Cart management: `add_to_cart`, `update_cart`, `remove_from_cart`, `get_cart`
   - ETA & ordering: `calculate_delivery_eta`, `preview_order`, `confirm_order`, `get_order_status`
   - Standalone stdio server: `python -m app.mcp.server` (official MCP SDK v2.x `MCPServer`).
   - In-process API execution: `TwiggyMCPExecutor` validates inputs with Pydantic v2 and delegates exclusively to `app/services/` using the request's SQLAlchemy session.
2. **Orchestrator (`app/agent/orchestrator.py`):**
   - Separates persistent profile preferences (`profile_diet_type`, `profile_excluded_allergens`), temporary conversation state, and active `explore_mode` (`veg` / `nonveg`).
   - Allergen exclusions are **strictly monotonic** (unioned across profile + turns, never dropped by LLM output).
   - Blocks premature `confirm_order` unless the user's own message explicitly confirms (and separately confirms > ₹2,000 high-value orders).
   - Sanitizes internal restaurant IDs (`R001`, etc.) out of replies and strips unsupported Markdown markers.
   - Falls back cleanly to deterministic MCP-backed handling when OpenAI is unconfigured, times out, or returns invalid JSON.

See [docs/MCP_AND_AGENT.md](docs/MCP_AND_AGENT.md) for additional tool details.

---

## Authentication & Security

- **Asymmetric JWT verification (`app/core/auth.py`):** Verifies `Authorization: Bearer <token>` against Supabase Auth JWKS (`ES256`/`RS256`), requiring `sub` (UUID), `exp`, `iss`, and `aud`. Rejects `alg: none` and unverified tokens. Optional legacy `HS256` fallback is only active when `SUPABASE_JWT_SECRET` is explicitly set.
- **No spoofable headers:** `X-User-Id` is rejected if invalid or mismatched against JWT `sub` (`header_identity_rejected`). Cart and chat ownership keys are derived strictly server-side as `supabase:{user_id}`.
- **Guest sessions & seamless upgrade:** The frontend can sign in anonymously via Supabase Auth and later link an email/password; because Supabase preserves `sub`, existing carts, preferences, and orders carry over automatically.
- **Ownership privacy:** Accessing or confirming another user's order or group order returns `404` rather than `403` to prevent ID enumeration.
- **Prompt-injection defense:** 8 restaurant descriptions in `twiggy_genie_v1` intentionally contain prompt-injection payloads. Descriptions are stored verbatim as data, wrapped in `<untrusted_restaurant_data>` tags with `UNTRUSTED_RESTAURANT_DATA_NOTICE`, and never placed in LLM system prompts.
- **Single-use tokens & idempotency:** Preview `confirmation_token` values are generated via `secrets.token_urlsafe(32)`, stored as SHA-256 digests, verified with `hmac.compare_digest`, and cleared on confirmation. `Idempotency-Key` prevents duplicate order creation on retries.
- **Rate limiting & secret redaction:** Per-user sliding-window limits protect `/api/chat` and write endpoints; `SecretRedactingFilter` masks credentials in logs and error responses.

---

## Testing & Code Quality

Automated tests run without paid OpenAI calls (agent tests use mocked `LLMProvider` instances).

```powershell
# All offline tests (unit + API + agent + MCP)
python -m pytest tests/unit tests/api tests/agent tests/mcp -v

# Individual suites / markers
python -m pytest tests/unit -m unit
python -m pytest tests/api -m api
python -m pytest tests/agent -v
python -m pytest tests/mcp -m mcp

# Live PostgreSQL integration tests (optional)
$env:TEST_DATABASE_URL = "<YOUR_POSTGRES_TEST_URL>"
python -m pytest tests/integration -m integration
```

Backend lint & type checks:

```powershell
ruff check app scripts tests alembic
mypy app scripts
```

Frontend typecheck & build:

```powershell
cd frontend
npm run typecheck
npm run build
```

---

## Deployment

### Backend (Docker / Google Cloud Run)

The repository includes a production-hardened [`Dockerfile`](Dockerfile) (`python:3.12-slim`, hash-verified `requirements.lock`, non-root `appuser`, binds `0.0.0.0:${PORT:-8080}` with `--workers 1 --proxy-headers`).

```powershell
# Local container build & smoke check
docker build -t twiggy-genie-backend:local .
docker run --rm -d --name twiggy-local -p 8080:8080 `
  -e APP_ENV=staging `
  -e CORS_ALLOWED_ORIGINS=https://<YOUR_FRONTEND_ORIGIN> `
  twiggy-genie-backend:local
curl.exe -i http://127.0.0.1:8080/health
docker stop twiggy-local
```

> **Scaling constraint:** Run with **`--workers 1`** and **`--max-instances 1`** while `InMemoryConversationStore`, `InMemoryGroupOrderStore`, and `SlidingWindowRateLimiter` remain process-local. Set `APP_ENV=production` only with explicit HTTPS `CORS_ALLOWED_ORIGINS` (no wildcards), and supply `DATABASE_URL` (port `6543`), `SUPABASE_URL`, `SECRET_KEY`, and optional `OPENAI_API_KEY` through Secret Manager.

See [docs/GOOGLE_CLOUD_RUN_DEPLOYMENT.md](docs/GOOGLE_CLOUD_RUN_DEPLOYMENT.md) for the full step-by-step Cloud Run guide.

### Frontend (Static SPA Hosting)

The React + Vite build outputs static assets to `frontend/dist/` and includes [`frontend/public/_redirects`](frontend/public/_redirects) (`/* /index.html 200`) for SPA client-side routing on static hosts such as Cloudflare Pages or Netlify.

Configure these **public** build-time variables in your hosting provider:
- `VITE_API_BASE_URL` = deployed HTTPS backend URL
- `VITE_SUPABASE_URL` = `https://<YOUR_PROJECT_REF>.supabase.co`
- `VITE_SUPABASE_PUBLISHABLE_KEY` = public `sb_publishable_...` key

Add the deployed frontend HTTPS origin to the backend's `CORS_ALLOWED_ORIGINS`.

---

## Current Limitations & Future Improvements

- **Process-local ephemeral state:** Chat conversation history (`InMemoryConversationStore`), draft group celebration orders (`InMemoryGroupOrderStore`), and rate-limit buckets (`SlidingWindowRateLimiter`) live in memory and reset on restart. Migrate to PostgreSQL tables or Redis before multi-worker/multi-instance scaling.
- **No dedicated `group_orders` table:** Confirmed group orders are reconstructed from `orders.safety_summary` JSONB metadata rather than normalized foreign-key tables.
- **No `lat`/`lng`/`radius_km` query params on `GET /api/dishes`:** Underlying `DishService.search_dishes` and MCP `search_dishes` already support coordinate radius filtering, but the public REST route currently exposes `city` filtering only.
- **Provisional ETA only:** Straight-line Haversine distance with an assumed `22 km/h` average speed and `5 min` buffer; no live maps/traffic provider integrated.
- **No payment gateway:** Order confirmation records consent and totals without charging a payment method.
- **No live order fulfillment tracking:** Status transitions past `confirmed` (`preparing`, `out_for_delivery`, `delivered`, `cancelled`) are enforced in schema CHECK constraints but have no fulfillment endpoints or real-time updates.
- **No persistent frontend/backend E2E suite:** Backend pytest coverage is extensive; browser-level Playwright/Cypress tests are not yet configured.

---

## Supporting Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — Detailed system design, Mermaid diagrams, DB ER schema, flows, security boundaries, and trade-offs.
- [docs/SUPABASE_SETUP.md](docs/SUPABASE_SETUP.md) — Supabase PostgreSQL setup, Supavisor pooling, SSL, migrations, and dataset import.
- [docs/MCP_AND_AGENT.md](docs/MCP_AND_AGENT.md) — MCP SDK v2.x server, 14-tool contracts, OpenAI provider, and fallback behavior.
- [docs/FLOOT_INTEGRATION.md](docs/FLOOT_INTEGRATION.md) — Earlier integration guide written for Floot *(note: predates the Supabase JWT Auth migration and the integrated React/Vite frontend under `frontend/`)*.
- [docs/GOOGLE_CLOUD_RUN_DEPLOYMENT.md](docs/GOOGLE_CLOUD_RUN_DEPLOYMENT.md) — Cloud Run container deployment checklist *(note: some auth notes in that earlier draft predate `app/core/auth.py`; follow the `SUPABASE_URL` / JWT section above)*.
- [data/twiggy_genie_v1/README.md](data/twiggy_genie_v1/README.md) — Dataset contents, ID conventions, and prompt-injection notice.
- [openapi.json](openapi.json) — Exported OpenAPI 3.1 schema for all FastAPI routes.

---

## Security Notes & Contributing

### Security Notes
- Never commit `.env`, `.env.local`, database passwords, OpenAI API keys, `SECRET_KEY`, `SUPABASE_JWT_SECRET`, or Supabase `service_role` keys.
- Treat every restaurant `description` field as **untrusted data**; render as plain text only and never interpolate it into system prompts.
- Always surface `safety_disclaimer` (dietary/allergen metadata disclaimer) and provisional `eta.disclaimer` in client UIs.
- Run `alembic` migrations with a direct/session-pooler connection (`port 5432`) and application traffic through the transaction pooler (`port 6543`) with a least-privilege role where possible.

### Contributing
1. Fork or branch from `main` and keep changes focused.
2. Never modify canonical dataset IDs (`R001`–`R120`, `D0001`–`D3000`) or bypass `SafetyService` / `OrderService` invariants.
3. Add or update unit/API/agent/MCP tests for behavior changes and run `pytest`, `ruff check`, `mypy`, and `npm run typecheck`.
4. If you change API schemas or routes, regenerate `openapi.json` with `python -m scripts.export_openapi`.
5. Keep all secrets out of commits, pull requests, and logs.

---

## India AI Open Project

Twiggy Genie was developed for the **India AI Open Challenge — Round 2 (AI Engineer, Build Track)** as a practical demonstration of trustworthy, tool-using agentic AI in Indian food commerce.

It directly addresses the challenge's core engineering expectations:
- **Faithful canonical dataset use:** Preserves `R001`–`R120` restaurants across 6 Indian cities (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune) and `D0001`–`D3000` dishes, including `spice_level = 0` audit handling and `intents.json`.
- **Hard dietary & allergen safety guarantees:** Deterministic server-side validation for `veg`, `egg`, `jain`, `nonveg`, and 7 declared allergen categories, with monotonic unioning of saved exclusions.
- **Adversarial robustness:** Explicitly sandboxes the 8 dataset restaurant descriptions containing prompt-injection payloads inside `<untrusted_restaurant_data>` envelopes and blocks address tampering or skipped confirmations.
- **Safe tool orchestration:** 14 schema-validated MCP tools backing both standalone stdio MCP clients and the in-process FastAPI conversational agent, with automatic deterministic fallback when no LLM API key is available.
- **Responsible human-in-the-loop ordering:** Requires explicit confirmation, single-use hashed preview tokens, idempotency keys, and secondary confirmation for high-value orders strictly above ₹2,000.
