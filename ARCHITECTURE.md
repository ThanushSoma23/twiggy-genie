# Twiggy Genie — System Architecture

This document describes the **actual implemented architecture** of **Twiggy Genie** on branch `main`, including component responsibilities, data flows, database schema, security boundaries, deployment topology, technical trade-offs, and known gaps.

Throughout this document, features are explicitly categorized as:
- **Implemented:** Present and active in code on `main`.
- **Partially implemented:** Working in code with deliberate scope or persistence limitations (e.g., process-local draft storage or provisional heuristics).
- **Planned:** Schema-reserved or architecturally anticipated, not yet built.

---

## 1. System Architecture Overview

Twiggy Genie is a full-stack, safety-critical conversational commerce platform built around a strict separation of concerns:

1. **Presentation layer (`frontend/`):** React 18 + TypeScript + Vite SPA communicating with FastAPI over typed HTTP/JSON (`twiggyApi`) and authenticating directly with Supabase Auth (`@supabase/supabase-js`). Supports a local mock/demo mode when `VITE_API_BASE_URL` is unset.
2. **API & security boundary (`app/api/`, `app/core/`):** FastAPI REST layer enforcing asymmetric Supabase JWT verification (JWKS), per-user sliding-window rate limits, strict CORS rules, centralized error envelopes, and secret-redacting structured logs.
3. **Agent & MCP orchestration (`app/agent/`, `app/mcp/`):** Multi-turn conversational waiter powered by `OpenAIProvider` with automatic deterministic fallback. Executes **only** an allowlist of 14 Pydantic-validated MCP tools through `TwiggyMCPExecutor` (also exposed standalone via `MCPServer` over stdio).
4. **Deterministic domain services (`app/services/`):** The single source of truth for dietary/allergen safety, 10 km location-aware discovery, untrusted merchant-text sandboxing, multi-restaurant carts, provisional Haversine ETAs, two-step order previews/confirmations, and group celebration orders.
5. **Persistence layer (`app/repositories/`, `app/models/`, `app/db/`, `alembic/`):** SQLAlchemy 2.0 ORM and repositories backed by **Supabase PostgreSQL** (9 normalized tables, native `JSONB`, `UUID`, `TIMESTAMPTZ`, `CHECK` constraints, and portable SQLite fallbacks for unit tests).

---

## 2. High-Level Architecture Diagram

```mermaid
flowchart TB
    subgraph Client["Frontend (React 18 + Vite + TS)"]
        UI["Pages & Components (AppLayout, GenieAI, Explore, Cart, Checkout, GroupOrderPanel)"]
        CTX["AppContext (State, Demo Fallback, Sync)"]
        SUPA_JS["supabaseClient.ts (@supabase/supabase-js)"]
        API_JS["apiClient.ts (Bearer JWT + Retry)"]
        UI --> CTX
        CTX --> SUPA_JS
        CTX --> API_JS
    end

    subgraph Auth["Supabase Auth"]
        JWKS["Auth Server (ES256/RS256 JWKS, Email & Anonymous Guest)"]
    end

    subgraph Backend["FastAPI Backend (app/)"]
        MW["CORS + Error Handlers + SecretRedactingFilter"]
        DEPS["deps.py (SupabaseJWTVerifier, RateLimiter, DI)"]
        ROUTERS["REST Routers (/health, /api/restaurants, /api/dishes, /api/users, /api/cart, /api/orders, /api/group-orders, /api/chat)"]

        subgraph AI["AI & MCP Layer"]
            ORCH["TwiggyAgentOrchestrator"]
            LLM["OpenAIProvider (gpt-4o-mini)"]
            MEM_CHAT["InMemoryConversationStore"]
            MCP_EXEC["TwiggyMCPExecutor (14 tools)"]
        end

        subgraph Services["Deterministic Domain Services"]
            SAFE["SafetyService"]
            REST_S["RestaurantService & DishService"]
            CART_S["CartService"]
            ETA_S["ETAService (ProvisionalHaversine)"]
            ORD_S["OrderService"]
            GRP_S["GroupOrderService + InMemoryGroupOrderStore"]
        end

        REPOS["Repositories (SQLAlchemy 2.0)"]
    end

    subgraph External["External Services"]
        OPENAI["OpenAI API (optional)"]
        PG["Supabase PostgreSQL (Supavisor 6543 / Session 5432)"]
    end

    SUPA_JS -->|"Sign in / refresh"| JWKS
    API_JS -->|"HTTPS JSON + Bearer JWT"| MW
    MW --> DEPS
    DEPS -->|"JWKS verify (cached 300s)"| JWKS
    DEPS --> ROUTERS

    ROUTERS --> REST_S
    ROUTERS --> CART_S
    ROUTERS --> ORD_S
    ROUTERS --> GRP_S
    ROUTERS --> ORCH

    ORCH --> MEM_CHAT
    ORCH -->|"AgentPlan JSON / synthesize_reply"| LLM
    LLM -.->|"Optional HTTPS"| OPENAI
    ORCH -->|"Tool calls (allowlist)"| MCP_EXEC
    MCP_EXEC --> SAFE
    MCP_EXEC --> REST_S
    MCP_EXEC --> CART_S
    MCP_EXEC --> ETA_S
    MCP_EXEC --> ORD_S

    GRP_S --> CART_S
    GRP_S --> ORD_S
    GRP_S --> REST_S
    ORD_S --> CART_S
    ORD_S --> ETA_S
    ORD_S --> SAFE
    CART_S --> SAFE
    CART_S --> REST_S
    REST_S --> SAFE

    SAFE -.-> REPOS
    REST_S --> REPOS
    CART_S --> REPOS
    ORD_S --> REPOS
    REPOS --> PG
```

---

## 3. Frontend Architecture

The React application lives under `frontend/` and is built with Vite, TypeScript, Tailwind CSS, and React Router DOM v6.

### Routing (`frontend/src/App.tsx`)

All routes render inside `AppLayout` (`Header`, `Sidebar`, `MobileNav`, `AuthModal`, and `Toast`):

| Route | Page Component | Responsibility |
| --- | --- | --- |
| `/` | `HomePage` | Hero carousel, curated highlights, quick entry points. |
| `/explore` | `ExplorePage` | Location-aware dish/restaurant discovery with dietary/veg-mode switching. |
| `/restaurants` | `RestaurantsPage` | Restaurant listing, filters, and nearby sorting. |
| `/restaurants/:restaurantId` | `RestaurantDetailPage` | Restaurant metadata, sandboxed merchant description, menu filtering, add-to-cart. |
| `/genie` | `GenieAIPage` | Conversational Genie AI waiter, tool-backed recommendations, inline mode-switch prompts, group kickoff. |
| `/cart` | `CartPage` | Multi-restaurant cart, quantity edits, destination/group assignment panel. |
| `/checkout` | `CheckoutPage` | Single- and multi-destination preview, provisional ETA, high-value (> ₹2,000) double confirmation, idempotent confirm. |
| `/orders` | `OrdersPage` | Order history including grouped celebration orders reconstructed from metadata. |
| `/profile` | `ProfilePage` | Saved dietary profile, allergen exclusions, spice/budget defaults, delivery city/address, account upgrade. |

### Key Modules

- **`frontend/src/context/AppContext.tsx`:** Central React context coordinating Supabase auth state (auto anonymous guest sign-in when enabled, email/password sign-in/up, anonymous-to-registered upgrade via `supabase.auth.updateUser`), backend catalog/cart/order syncing, group celebration order state, and local demo-mode persistence when `VITE_API_BASE_URL` is blank.
- **`frontend/src/services/apiClient.ts`:**
  - Wraps `fetch` with a `65 s` default timeout (accommodating cold starts).
  - Attaches `Authorization: Bearer <access_token>` on `requiresAuth` calls; performs **one** automatic token refresh and retry on HTTP `401`.
  - Performs **one** safe retry on `GET`/`HEAD` for `502`/`503`/`504` or transient network errors (`2 s` delay).
  - Never sends `X-User-Id` or `X-Session-Id` for identity.
  - Maps backend DTOs (aligned with `openapi.json`) to UI models and resolves curated local dish/restaurant imagery.
- **`frontend/src/services/supabaseClient.ts`:** Initializes `@supabase/supabase-js` strictly with `VITE_SUPABASE_URL` and public `VITE_SUPABASE_PUBLISHABLE_KEY` (`storageKey: 'twiggy_genie_supabase_auth'`, `persistSession: true`, `autoRefreshToken: true`).
- **`frontend/src/components/group/GroupOrderPanel.tsx`:** UI for creating/managing group celebration orders, recipients, per-recipient nearby search, and dish assignments.
- **`frontend/src/data/`:** `curatedDishes.ts`, `dishImageCatalog.ts`, and `mockData.ts` (for local demo mode and image lookup against the 83 files under `frontend/public/images/`).

---

## 4. Backend Architecture & Folder Responsibilities

The backend follows strict unidirectional layering: **Routers / MCP → Services → Repositories → ORM Models → Database**.

| Package | Responsibility | Key Files |
| --- | --- | --- |
| `app/main.py` | App factory (`create_app`), CORS validation (blocks `*` in `production`), lifespan startup/shutdown, exception handlers, router registration. | `main.py` |
| `app/core/` | Cross-cutting infrastructure: typed `Settings`, Supabase JWT/JWKS verifier, domain exception hierarchy, secret-redacting log filter, bounded `SlidingWindowRateLimiter`, token/sandboxing helpers. | `config.py`, `auth.py`, `exceptions.py`, `logging.py`, `rate_limit.py`, `security.py` |
| `app/db/` | SQLAlchemy 2.0 `DeclarativeBase` + `TimestampMixin`, portable `JSONType` (`JSONB` on PostgreSQL / `JSON` on SQLite), URL normalization (`postgres://` → `postgresql+psycopg://`), automatic Supabase Supavisor pooling/SSL detection, lazy engine/session factory. | `base.py`, `types.py`, `url_utils.py`, `session.py` |
| `app/models/` | 9 declarative ORM tables with CHECK constraints, foreign keys, unique constraints, and indexes. | `restaurant.py`, `dish.py`, `user.py`, `cart.py`, `order.py` |
| `app/schemas/` | Pydantic v2 DTOs for REST API validation and serialization (enums: `DietType`, `VegType`). | `common.py`, `restaurant.py`, `dish.py`, `user.py`, `cart.py`, `order.py`, `group_order.py`, `chat.py` |
| `app/repositories/` | Pure database access and idempotent upsert methods (no HTTP or LLM concerns). | `restaurant_repository.py`, `dish_repository.py`, `user_repository.py`, `cart_repository.py`, `order_repository.py` |
| `app/services/` | Deterministic domain rules shared across REST, MCP, and the AI agent. | `safety_service.py`, `restaurant_service.py`, `dish_service.py`, `cart_service.py`, `eta_service.py`, `order_service.py`, `group_order_service.py` |
| `app/mcp/` | Controlled 14-tool MCP layer: execution context, Pydantic tool schemas, in-process `TwiggyMCPExecutor`, and standalone MCP SDK v2.x stdio server (`MCPServer`). | `context.py`, `schemas.py`, `executor.py`, `server.py` |
| `app/agent/` | Conversational orchestration: `ConversationConstraints`, `InMemoryConversationStore`, deterministic constraint/confirmation parser, `LLMProvider` ABC / `OpenAIProvider`, and `TwiggyAgentOrchestrator`. | `state.py`, `constraints.py`, `provider.py`, `orchestrator.py` |
| `app/api/` | FastAPI dependencies (`deps.py`), consistent error formatting (`error_handlers.py`), router aggregation (`__init__.py`), and 8 endpoint routers. | `deps.py`, `error_handlers.py`, `routers/*.py` |
| `scripts/` | Operational CLI scripts: connectivity check, idempotent dataset import, OpenAPI export. | `verify_db.py`, `import_dataset.py`, `export_openapi.py` |

### Domain Exception Mapping (`app/core/exceptions.py`, `app/api/error_handlers.py`)

All errors serialize to `{ "error": string, "code": string, "details": object }`, with secrets redacted via `redact_secrets()` and unexpected `500` errors returning a generic message without tracebacks.

- `401` — Authentication errors (`authentication_required`, `invalid_token`, `token_expired`, `auth_not_configured`)
- `403` — Forbidden / spoofed `X-User-Id` (`header_identity_rejected`)
- `404` — Not found (also used for cross-user ownership checks to prevent ID enumeration)
- `409` — State conflicts (`restaurant_closed`, `confirmation_required`, `high_value_confirmation_required`, `order_already_confirmed`, etc.)
- `422` — Safety, budget, and Pydantic validation errors (`dietary_violation`, `allergen_conflict`, `budget_exceeded`, `request_validation_error`)
- `429` — Rate limit exceeded (includes `Retry-After` response header)

---

## 5. Database Architecture & Table Relationships

The schema is managed by Alembic (`alembic/versions/20261222_0001_initial_schema.py`) and consists of **9 tables** (plus `alembic_version`).

- **Primary target:** Supabase PostgreSQL (uses native `JSONB`, `UUID`, and timezone-aware `TIMESTAMPTZ`).
- **Portability:** Local PostgreSQL works with zero code changes; SQLite unit tests substitute `JSON` for `JSONB` via `app/db/types.py`.
- **Canonical dataset IDs:** `restaurants.id` (`R001`–`R120`, `String(10)`) and `dishes.id` (`D0001`–`D3000`, `String(10)`) are preserved verbatim.
- **Note on Group Orders:** There is **no** `group_orders` or `group_order_recipients` table in the current schema. Confirmed group orders are linked via JSONB keys (`checkout_group_id`, `group_order_id`, `group_order_name`, `group_occasion`, `recipient_id`, `recipient_name`, `recipient_phone`, `recipient_city`, `delivery_instructions`) inside `orders.safety_summary`.

### Entity-Relationship Diagram

```mermaid
erDiagram
    restaurants ||--o{ dishes : "has menu"
    restaurants ||--o{ carts : "optional single-rest ref"
    restaurants ||--o{ orders : "fulfills"

    users ||--o| user_dietary_profiles : "has profile"
    users ||--o{ user_allergen_preferences : "excludes allergens"
    users ||--o{ carts : "owns"
    users ||--o{ orders : "places"

    carts ||--o{ cart_items : "contains"
    dishes ||--o{ cart_items : "referenced by"
    carts ||--o{ orders : "checked out into"

    orders ||--o{ order_items : "snapshots"
    dishes ||--o{ order_items : "referenced by"

    restaurants {
        varchar id PK "R001..R120"
        varchar name
        varchar city
        varchar cuisine
        text description "Untrusted merchant text"
        float lat "-90..90"
        float lng "-180..180"
        float rating "0..5"
        varchar open_hours
        boolean is_open
        int price_band "1..4"
        timestamptz created_at
        timestamptz updated_at
    }

    dishes {
        varchar id PK "D0001..D3000"
        varchar restaurant_id FK "ON DELETE CASCADE"
        varchar name
        varchar veg_type "veg|egg|nonveg"
        boolean jain_friendly
        int spice_level "0..5"
        jsonb allergens "list of strings"
        int price "gt 0"
        int prep_minutes "gt 0"
        float rating "0..5"
        boolean is_available
        timestamptz created_at
        timestamptz updated_at
    }

    users {
        uuid id PK "Matches Supabase sub"
        varchar email UK "nullable for guests"
        varchar full_name
        varchar hashed_password "nullable"
        varchar default_city
        float default_lat
        float default_lng
        text default_address
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }

    user_dietary_profiles {
        uuid id PK
        uuid user_id FK, UK "ON DELETE CASCADE"
        varchar diet_type "veg|jain|egg|nonveg"
        int max_spice_level "NULL or 0..5"
        numeric default_budget "NULL or gt 0"
        text notes
        timestamptz created_at
        timestamptz updated_at
    }

    user_allergen_preferences {
        uuid id PK
        uuid user_id FK "ON DELETE CASCADE"
        varchar allergen "UNIQUE(user_id, allergen)"
        varchar severity "avoid|strict"
        timestamptz created_at
        timestamptz updated_at
    }

    carts {
        uuid id PK
        uuid user_id FK "ON DELETE SET NULL"
        varchar session_key UK "supabase:{user_id}"
        varchar restaurant_id FK "NULL if multi-restaurant"
        numeric budget_limit "NULL or gt 0"
        varchar currency "default INR"
        varchar status "active|checked_out"
        timestamptz created_at
        timestamptz updated_at
    }

    cart_items {
        uuid id PK
        uuid cart_id FK "ON DELETE CASCADE"
        varchar dish_id FK "ON DELETE RESTRICT"
        int quantity "gt 0 (app cap 50)"
        numeric unit_price_snapshot "gte 0"
        timestamptz created_at
        timestamptz updated_at
    }

    orders {
        uuid id PK
        varchar order_number UK
        uuid user_id FK "ON DELETE SET NULL"
        varchar restaurant_id FK "ON DELETE RESTRICT"
        uuid cart_id FK "ON DELETE SET NULL"
        varchar idempotency_key UK
        varchar status "pending_confirmation|confirmed|..."
        varchar currency "default INR"
        numeric subtotal "gte 0"
        numeric delivery_fee "gte 0"
        numeric tax "gte 0"
        numeric total_amount "gte 0"
        text delivery_address
        float delivery_lat
        float delivery_lng
        int eta_minutes "NULL or gte 0"
        boolean eta_is_provisional
        varchar confirmation_token "SHA-256 hash; NULL post-confirm"
        boolean high_value_confirmed
        jsonb safety_summary "Group & destination metadata"
        timestamptz confirmed_at
        timestamptz created_at
        timestamptz updated_at
    }

    order_items {
        uuid id PK
        uuid order_id FK "ON DELETE CASCADE"
        varchar dish_id FK "ON DELETE RESTRICT"
        varchar dish_name_snapshot
        int quantity "gt 0"
        numeric unit_price "gte 0"
        numeric line_total "gte 0"
        jsonb dietary_snapshot
        timestamptz created_at
        timestamptz updated_at
    }
```

### Notable Constraints & Audit Decisions

- `dishes.spice_level` CHECK is **`0..5`** (not `1..5`) because 430 dishes in `twiggy_genie_v1` have `spice_level = 0`.
- `restaurants.price_band` CHECK is **`1..4`** (current dataset uses `1..3`; `4` reserved for forward compatibility).
- `carts.restaurant_id` is nullable: `CartService._sync_cart_restaurant_id()` populates it when all items share one restaurant and sets it to `NULL` for multi-restaurant carts.
- `orders.status` allows `pending_confirmation`, `confirmed`, `preparing`, `out_for_delivery`, `delivered`, and `cancelled` (only the first two are transitioned by current services).

---

## 6. Authentication & Authorization Flow

Authentication is implemented in `app/core/auth.py` and wired into routes via `app/api/deps.py`.

1. **Client sign-in:** Users authenticate with Supabase Auth in the browser (email/password or anonymous guest session).
2. **Bearer token transmission:** `apiClient.ts` attaches `Authorization: Bearer <access_token>` to all protected calls (`/api/users/me/profile`, `/api/cart*`, `/api/orders*`, `/api/group-orders*`, `/api/chat`).
3. **JWKS verification (`SupabaseJWTVerifier`):**
   - Rejects missing/malformed headers and `alg: none` tokens (`401`).
   - Primary path: verifies `ES256`/`RS256` signatures via `PyJWKClient` (`cache_keys=True`, `lifespan=300 s`, `timeout=10 s`) against `SUPABASE_JWKS_URL` (derived from `SUPABASE_URL`).
   - Optional legacy path: `HS256` only when `SUPABASE_JWT_SECRET` is explicitly configured.
   - Requires claims `sub` (parsed strictly as UUID), `exp`, `iss`, and `aud` (`authenticated` by default), with configurable `auth_jwt_leeway_seconds` (`10 s`).
   - Never uses user-editable `user_metadata` for authorization.
4. **Anti-spoofing check:** If a caller supplies `X-User-Id`, `get_verified_identity` rejects malformed values (`422`) or any UUID not matching JWT `sub` (`403`, `header_identity_rejected`).
5. **Server-derived ownership key:** `AuthenticatedIdentity.session_key` is always `f"supabase:{identity.user_id}"`. Caller-supplied `X-Session-Id` or `session_id` fields never grant access to another user's cart or conversation.
6. **Lazy user provisioning & guest upgrade:** `get_authenticated_user` creates a `users` row keyed by `sub` on first request. When an anonymous user links an email/password via Supabase Auth, `sub` stays unchanged, so their cart, preferences, and orders remain intact and `users.email` is synced automatically.
7. **Per-user rate limiting:** `rate_limit_chat` and `rate_limit_write` bucket strictly by verified `identity.user_id`.
8. **Authorization:** Cart, order, and group-order ownership is verified against `user.id`; cross-user access raises `NotFoundError` (`404`) so resource existence is never leaked.

> **Public vs protected routes:** `GET /health`, `GET /api/restaurants*`, and `GET /api/dishes` are intentionally public catalog endpoints. Every mutation, profile read, order read, group-order endpoint, and chat turn requires a valid Supabase JWT.

---

## 7. Genie AI Architecture

The conversational system lives in `app/agent/` and `app/mcp/` and guarantees that **the LLM proposes plans and phrasings, while deterministic code enforces every constraint and executes every mutation**.

### Components

1. **`OpenAIProvider` (`app/agent/provider.py`):**
   - Implements the `LLMProvider` ABC using `openai >= 2.0`.
   - `is_available()` checks that `OPENAI_API_KEY` is non-empty and not a `<...>` placeholder.
   - Prompts the model to return strict JSON conforming to `AgentPlan` (`turn_type`, `intent`, `clear_previous_intent`, `needs_clarification`, `dish_classification`, `assistant_message`, `clarifying_questions`, `extracted_constraints`, tool call plan).
   - Provides `synthesize_reply()` to phrase warm, natural waiter replies grounded strictly in real tool output (never exposing internal IDs like `R001` via `sanitize_internal_ids()`, and stripping unsupported Markdown via `strip_markdown_formatting()`).
   - On timeout, API error, or invalid JSON, raises `AgentProviderError`, triggering seamless fallback.
2. **`ConversationConstraints` & `InMemoryConversationStore` (`app/agent/state.py`):**
   - Thread-safe, TTL-expiring (`1800 s`), LRU-bounded (`500` conversations, `20` messages/conversation) store keyed by server-derived `session_id` + `conversation_id`.
   - Layers three preference scopes:
     1. **Persistent profile** (`profile_diet_type`, `profile_excluded_allergens`) — requires explicit confirmation before a temporary override.
     2. **Conversation state** (`city`, `delivery_address`, `delivery_lat`/`lng`, `diet_type`, `excluded_allergens`, `cuisine`, `food_mood`, `budget`, `conversation_budget`, `spice`, `shortlist`, `avoid_keywords`, `active_group_order_id`).
     3. **Active explore mode** (`explore_mode`: `veg` | `nonveg` | `None`) — decoupled from the saved profile so toggling veg/non-veg exploration doesn't mutate DB preferences.
   - `merge_constraints()` is **strictly monotonic for allergens**: exclusions are always unioned, never removed by an LLM output.
   - `reset_search_context()` isolates new dish intents so leftover search-specific budgets or dish terms don't leak across unrelated queries.
3. **`constraints.py`:** Deterministic extractor acting both as a safety net alongside LLM extraction and as the primary parser in fallback mode. Detects explicit user confirmation, separate high-value (> ₹2,000) confirmation, ordinal references, diet/allergen keywords, spice/budget bounds, and group-order kickoff phrases.
4. **`TwiggyAgentOrchestrator` (`app/agent/orchestrator.py`):**
   - Enforces the **14-tool allowlist** (`TOOL_NAMES`) and caps tool calls per turn (`AGENT_MAX_TOOL_CALLS`, default `6`).
   - Overlays active safety constraints and customer delivery address onto tool arguments.
   - Blocks `confirm_order` unless the **user's own message** expresses explicit confirmation (and high-value confirmation when total > ₹2,000).
   - Rewrites any false "order placed" claims if backend `confirm_order` did not actually succeed.
   - Returns `mode: "agent"` (`agent_ready: true`) when OpenAI succeeds, or `mode: "deterministic_fallback"` (`agent_ready: false`) when OpenAI is unavailable or fails.
5. **`TwiggyMCPExecutor` (`app/mcp/executor.py`) & `MCPServer` (`app/mcp/server.py`):**
   - Shared 14-tool registry with Pydantic v2 input/output schemas (`app/mcp/schemas.py`).
   - Unions `context.default_excluded_allergens` + persisted DB `user.allergen_preferences` + tool call exclusions inside `_effective_safety()`.
   - Delegates strictly to `app/services/` within the caller's managed SQLAlchemy session (in-process) or a fresh session per tool call (standalone stdio server).

### Genie AI Request Lifecycle Diagram

```mermaid
sequenceDiagram
    actor User
    participant API as POST /api/chat
    participant Store as InMemoryConversationStore
    participant Orch as TwiggyAgentOrchestrator
    participant Det as constraints.py
    participant LLM as OpenAIProvider
    participant MCP as TwiggyMCPExecutor (14 tools)
    participant Svc as Domain Services & DB

    User->>API: message + Bearer JWT + optional location/diet/allergens
    API->>API: Verify JWT & rate_limit_chat; load User profile + allergens
    API->>Orch: handle_message(payload, session_id="supabase:{user_id}")
    Orch->>Store: Load/init ConversationState
    Orch->>Det: Extract deterministic constraints & explicit confirm flags

    alt OpenAI provider available
        Orch->>LLM: Plan turn (history + state + tool schemas)
        alt Valid AgentPlan JSON returned
            LLM-->>Orch: AgentPlan (mode="agent")
        else Timeout / error / invalid JSON
            Orch->>Orch: Trigger deterministic_fallback
        end
    else No OPENAI_API_KEY
        Orch->>Orch: Use deterministic_fallback
    end

    Orch->>Orch: Merge constraints (monotonic allergens, diet guard, intent isolation)
    loop Up to AGENT_MAX_TOOL_CALLS (6)
        Orch->>Orch: Validate tool allowlist & block unconfirmed confirm_order
        Orch->>MCP: execute_tool(name, overlayed_args)
        MCP->>Svc: Execute service logic (Safety/Catalog/Cart/ETA/Order)
        Svc-->>MCP: Grounded results / safe error dict
        MCP-->>Orch: Validated output
    end

    opt Grounded reply synthesis (agent mode)
        Orch->>LLM: synthesize_reply(real_results_only)
        LLM-->>Orch: Natural waiter phrasing
    end

    Orch->>Orch: Sanitize internal IDs, strip Markdown, verify no false order claim
    Orch->>Store: Persist updated ConversationState & bounded history
    Orch-->>API: ChatResponse (mode, recommendations, cart, preview, tool_trace)
    API-->>User: JSON response + safety_disclaimer
```

---

## 8. Restaurant & Dish Discovery Flow

- **Restaurants (`GET /api/restaurants` → `RestaurantService.list_restaurants_nearby`):**
  - Supports deterministic SQL filters for `city`, `cuisine`, `is_open`, `price_band` (`1`–`4`), `min_rating`, and `query` (substring match on name).
  - Pagination via `limit` (`1`–`200`, capped at `25` when nearby mode is active) and `offset`.
- **Restaurant details (`GET /api/restaurants/{id}` → `RestaurantService.get_untrusted_restaurant_view`):**
  - Returns standard fields plus `wrapped_description` (`<untrusted_restaurant_data field="restaurant:{id}:description">...</untrusted_restaurant_data>`) and `untrusted_data_notice`.
- **Restaurant menu (`GET /api/restaurants/{id}/menu` → `DishService.get_menu`):**
  - Loads restaurant dishes (`only_available=True` by default), filters strictly through `SafetyService.filter_safe_dishes()`, reports `rejected_count`, and sorts by `VALID_SORT_OPTIONS`.
- **Cross-restaurant dish search (`GET /api/dishes` → `DishService.search_dishes`):**
  - Filters by `restaurant_id`, `city`, `only_open_restaurants`, `veg_type`, `jain_friendly`, `diet_type`, `allergens`, `min_spice_level`/`max_spice_level` (`0`–`5`), `max_price`, `max_prep_minutes`, `query`, `only_available`, and `sort_by` (`rating`, `price_asc`, `price_desc`, `prep_time`, `name`, `id`, `distance`).
  - Always attaches `DIETARY_SAFETY_DISCLAIMER`.

---

## 9. Location-Aware Discovery Flow

- **Default radius & cap:** `DEFAULT_NEARBY_RADIUS_KM = 10.0` and `MAX_NEARBY_RESTAURANTS = 25` (`app/services/restaurant_service.py`).
- **Restaurant discovery:** Passing `lat` and `lng` to `GET /api/restaurants` (both required together) activates Haversine distance computation, filters strictly within `radius_km` (default `10.0 km`, max `100 km`), sorts closest first, attaches `distance_km` to each item, and caps `limit` at `25`.
- **Dish discovery:**
  - `DishService.search_dishes()` and MCP `search_dishes` accept `lat`, `lng`, `radius_km`, and `sort_by="distance"`.
  - `GET /api/group-orders/{group_id}/recipients/{recipient_id}/dishes` enforces the recipient's `10 km` radius (or recipient city when coordinates are absent).
  - **Gap:** The public `GET /api/dishes` REST endpoint does not currently expose `lat`/`lng`/`radius_km` query parameters; it relies on `city` filtering.
- **Checkout destination enforcement:** In `OrderService.preview_order()`, every multi-destination group validates distance ≤ `10.0 km` against either explicit `delivery_lat`/`delivery_lng` or the destination city's centroid (`restaurant_repo.get_city_centroid(d_city)`). If no coordinates are given, the restaurant's `city` must match the destination `city`.
- **Provisional ETA:** `ProvisionalHaversineProvider` (`app/services/eta_service.py`) uses great-circle distance, an assumed `22.0 km/h` average speed, and a `5 min` dispatch buffer, added to the group's max dish `prep_minutes`. Every response marks `is_provisional: true` with `PROVISIONAL_ETA_DISCLAIMER`.

---

## 10. Dietary & Allergen Safety Enforcement

Safety enforcement is centralized in `SafetyService` (`app/services/safety_service.py`) — never delegated to prompts, merchant descriptions, or frontend filtering alone.

- **Supported diets (`DietType`):**
  - `veg`: requires `dish.veg_type == "veg"`.
  - `egg`: requires `dish.veg_type in ("veg", "egg")`.
  - `jain`: requires `dish.veg_type == "veg"` **and** `dish.jain_friendly == True`.
  - `nonveg`: allows all `veg_type` values (allergen exclusions still apply).
- **Declared allergens:** `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut` (normalized to trimmed, lowercase, deduplicated, sorted lists).
  - Allergen checks run directly against `dish.allergens` independently of `veg_type` (so a `veg` dish declaring `egg` as an allergen is still blocked).
  - **Fail-closed on missing metadata:** If `dish.allergens is None` and any allergen exclusion is active, the dish is rejected (`metadata_incomplete: True`).
- **Monotonic unioning across layers:**
  1. `merge_safety_constraints()` in `app/api/deps.py` always unions DB `user.allergen_preferences` with request exclusions.
  2. `ConversationConstraints` in `app/agent/state.py` unions profile + all prior turns + current turn exclusions.
  3. `_effective_safety()` in `app/mcp/executor.py` re-reads DB preferences and unions them again before invoking services.
- **Revalidation checkpoints:** Safety is checked on **menu/search**, **cart add**, **cart update**, **cart read**, **order preview**, and **order confirm** (catching profile changes made after preview).
- **Medical disclaimer:** Every safety response includes `DIETARY_SAFETY_DISCLAIMER` stating checks rely solely on declared dataset metadata and cannot guarantee absence of undeclared kitchen cross-contamination.

---

## 11. Cart & Checkout Lifecycle

- **Cart persistence:** Active carts are stored in PostgreSQL `carts` (unique `session_key = "supabase:{user_id}"`) and `cart_items` (unique `(cart_id, dish_id)`).
- **Multi-restaurant carts:** Contrary to an older docstring in `cart_service.py`, `CartService.add_item()` allows dishes from **multiple restaurants in one cart**. `Cart._sync_cart_restaurant_id()` sets `carts.restaurant_id` when all items share one restaurant and sets it to `NULL` otherwise.
- **Validation on mutation (`CartService`):**
  - Cart must be in `status = "active"`.
  - Quantity must be `1`–`50` (`MAX_ITEM_QUANTITY`).
  - Dish must exist and have `is_available = True`.
  - Restaurant must exist and have `is_open = True` (`RestaurantClosedError`, `409`).
  - Dish must pass `SafetyService.assert_dish_safe()`.
  - Projected subtotal must not exceed `budget_limit` (`BudgetExceededError`, `422`).
- **Checkout archival:** Upon successful order confirmation, `OrderService.confirm_order()` clears `cart_items` and calls `cart_repo.archive_checked_out_cart(cart)` (marking the cart `checked_out` with an archived `session_key` suffix so the user gets a clean active cart for their next order while historical `orders.cart_id` references remain intact).

---

## 12. Order Preview & Confirmation Flow

Implemented in `OrderService` (`app/services/order_service.py`):

1. **Preview (`POST /api/orders/preview`):**
   - Revalidates the entire active cart (open restaurants, dish availability, safety, budget, non-empty).
   - Splits items deterministically by `(destination_index, restaurant_id)`.
   - Generates a shared `checkout_group_id` and computes:
     - `group_delivery_fee = DEFAULT_DELIVERY_FEE` (default ₹40) per order group.
     - `group_tax = group_subtotal * TAX_RATE` (default 5%).
     - `combined_total = combined_subtotal + combined_delivery_fee + combined_tax`.
     - `requires_high_value_confirmation = combined_total > HIGH_VALUE_ORDER_THRESHOLD` (strictly greater than ₹2,000).
   - Generates a single-use `confirmation_token` (`secrets.token_urlsafe(32)`), stores only its **SHA-256 hash** on `orders.confirmation_token`, and persists order(s) with `status = "pending_confirmation"`.
   - Returns raw token(s) to the caller along with provisional ETA(s) and disclaimers. **Never confirms an order.**
2. **Confirm (`POST /api/orders/confirm`):**
   - Requires `Idempotency-Key` (header or body). If a confirmed order already exists with that key, verifies ownership and returns the existing order(s) with `replayed: true`.
   - Verifies ownership (`404` on mismatch), `status == "pending_confirmation"` (`409` otherwise), `user_confirmed is True`, and constant-time match via `hmac.compare_digest(hash_token(provided), stored_hash)`.
   - Rejects mismatched `delivery_address` (mitigates prompt-injection address redirection).
   - Gathers all sibling preview orders sharing the same `checkout_group_id` and `cart_id`.
   - Enforces `high_value_confirmed is True` if `combined_total > 2000` (`409`, `high_value_confirmation_required`).
   - Revalidates **every** order group before mutating: restaurant still open, dishes still available, safety still passes, current dish price matches `item.unit_price` snapshot (`409` if changed), and budget still satisfied.
   - Atomically transitions every order in the group to `confirmed`, assigns unique derived idempotency keys for siblings (`{idem}:{idx}:{restaurant_id}`), sets `confirmed_at`, nulls out `confirmation_token` (invalidating replay), clears/archives the cart, and commits.

### Order Checkout Sequence Diagram

```mermaid
sequenceDiagram
    actor User
    participant FE as CheckoutPage.tsx
    participant API as FastAPI (/api/orders)
    participant Ord as OrderService
    participant Safe as SafetyService
    participant ETA as ETAService
    participant DB as PostgreSQL

    User->>FE: Review cart & click Preview
    FE->>API: POST /api/orders/preview (Bearer JWT, address, optional destinations[])
    API->>Ord: preview_order(session_key, ...)
    Ord->>DB: Load active Cart + Dishes + Restaurants
    Ord->>Safe: Revalidate every line (diet + unioned allergens)
    Ord->>Ord: Validate open status, 10 km radius (for destinations), budget
    Ord->>ETA: calculate_delivery_eta() (Haversine, is_provisional=true)
    Ord->>DB: Insert Order(s) status="pending_confirmation" + SHA-256(token)
    Ord-->>API: OrderPreviewResponse (raw confirmation_token, combined totals, HV flag)
    API-->>FE: Render preview + disclaimers

    alt Combined total > INR 2,000
        User->>FE: Confirm order (1st click)
        FE-->>User: Prompt secondary high-value confirmation
        User->>FE: Confirm high-value order (2nd click)
    else Total <= INR 2,000
        User->>FE: Explicitly confirm order
    end

    FE->>API: POST /api/orders/confirm (Idempotency-Key, token, user_confirmed=true, high_value_confirmed)
    API->>Ord: confirm_order(...)
    Ord->>DB: Check idempotency_key (return replayed=true if already confirmed)
    Ord->>Ord: Verify owner, pending status, hmac.compare_digest(SHA-256(token))
    Ord->>Ord: Gather sibling orders by checkout_group_id
    Ord->>Ord: Enforce high_value_confirmed if combined_total > 2000
    Ord->>Safe: Full safety, open-status, availability & price-drift revalidation
    Ord->>DB: Mark all orders "confirmed", clear token, clear & archive cart
    Ord-->>API: OrderConfirmResponse (replayed=false, orders[])
    API-->>FE: Order confirmed
```

---

## 13. Multi-Destination & Group Celebration Order Handling

Twiggy Genie implements **multi-destination checkout** and **group celebration orders** by reusing `CartService` and `OrderService` with zero schema changes beyond the initial 9 tables:

- **Direct multi-destination checkout (`POST /api/orders/preview` with `destinations[]`):**
  - Each destination supplies `delivery_address`, optional `delivery_lat`/`delivery_lng`, optional `city`, recipient metadata, and `dish_ids`.
  - Enforces: every dish belongs to the active cart, no dish is assigned to two destinations, no cart item is left unassigned, and every restaurant is within `10 km` of its assigned destination (or city match + centroid `10 km` check).
  - Groups line items by `(destination_index, restaurant_id)` and creates one `Order` row per group, linked by a shared `checkout_group_id` stored in `orders.safety_summary`.
  - Each group receives its own flat delivery fee (`₹40`), and `confirm_order` validates and confirms all sibling rows atomically.
- **Group Celebration Orders (`app/api/routers/group_orders.py`, `app/services/group_order_service.py`):**
  - Provides draft management: create/list/get/update group, add/edit/remove recipients, assign dishes, search nearby (`10 km`) restaurants/dishes per recipient (merging global + recipient dietary/allergen constraints), preview, and confirm.
  - **Persistence distinction (important):**
    - **Drafts** live exclusively in `InMemoryGroupOrderStore` (thread-safe, LRU cap `500`, owner-checked by `owner_user_id`). Drafts are **lost on worker restart or redeployment**.
    - **Confirmed groups** are reconstructed from PostgreSQL `orders` rows by reading `group_order_id`, `group_order_name`, `group_occasion`, and `checkout_group_id` inside `orders.safety_summary`.
  - **What is NOT implemented:** No dedicated `group_orders` / `group_order_recipients` DB tables, no multi-user collaborative invite links (single owner manages all recipients), no split payments, and no persistent live tracking per destination.

---

## 14. Security Boundaries & Trust Model

| Boundary | Trusted | Untrusted | Enforcement Mechanism |
| --- | --- | --- | --- |
| **Client → API** | Verified Supabase JWT claims (`sub`, `exp`, `iss`, `aud`) | `X-User-Id`, `X-Session-Id`, client prices, totals, `user_metadata` | `SupabaseJWTVerifier` (JWKS), anti-spoofing checks, server-computed totals, `404` on non-owner access |
| **Database catalog → Agent/UI** | Structured attributes (`veg_type`, `jain_friendly`, `allergens`, `is_open`, `price`) | `restaurants.description` (8 dataset rows contain prompt-injection strings) | Stored verbatim as data; wrapped in `<untrusted_restaurant_data>` with `UNTRUSTED_RESTAURANT_DATA_NOTICE`; never placed in system prompt |
| **LLM → Backend** | Proposed structured `AgentPlan` JSON (after validation) | LLM safety judgments, tool arguments, confirmation claims | 14-tool allowlist, overlaid constraints/address, blocked unconfirmed `confirm_order`, rewritten false "order placed" replies |
| **Preview → Confirm** | Server-persisted `Order` snapshot, hashed token | Replayed/forged tokens, changed addresses, double-clicks | `secrets.token_urlsafe(32)`, SHA-256 hash at rest, `hmac.compare_digest`, single-use clearing, `Idempotency-Key`, > ₹2,000 gate |
| **Logs & Errors** | Redacted operational metadata | Raw DB passwords, API keys, JWTs, stack traces | `SecretRedactingFilter` on logging + `redact_secrets()` in error handlers |
| **Supabase Data Plane** | Backend PostgreSQL connection (`postgres` / `twiggy_runtime`) | Public PostgREST anon callers | RLS enabled on all 9 app tables + `alembic_version` (per `docs/SUPABASE_SETUP.md`); backend uses direct connection string |

---

## 15. Database Migrations

- Managed with **Alembic** (`alembic.ini`, `alembic/env.py`).
- Initial revision: `alembic/versions/20261222_0001_initial_schema.py` (creates all 9 application tables with CHECK constraints, indexes, and foreign keys).
- **URL resolution priority:**
  1. Explicit `sqlalchemy.url` option (used in tests/CLI overrides).
  2. `DIRECT_DATABASE_URL` (recommended: Supabase session pooler or direct port `5432`).
  3. `DATABASE_URL` fallback (emits a warning if pointing to transaction pooler port `6543`).
- Online migrations always use `NullPool` and enable `render_as_batch=True` when running on SQLite.
- `app/db/url_utils.py` automatically normalizes `postgres://` / `postgresql://` to `postgresql+psycopg://`, detects Supabase hosts for `sslmode=require`, and detects port `6543` for `NullPool` + `prepare_threshold=None`.

---

## 16. Deployment Architecture

- **Backend container (`Dockerfile`):**
  - Base image: `python:3.12-slim` (matching `.python-version`).
  - Installs SHA-256-verified dependencies from `requirements.lock` (runtime + MCP + OpenAI) with `--require-hashes --no-deps`.
  - Runs as non-root `appuser`.
  - Command: `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1 --proxy-headers --forwarded-allow-ips='*'`.
  - MCP runs **in-process** inside `POST /api/chat` — no separate MCP container is required.
- **Database:** Supabase PostgreSQL in `ap-south-1` (Mumbai); Cloud Run recommended in `asia-south1` (Mumbai) to minimize RTT latency. Runtime connects via Supavisor transaction pooler (`6543`); migrations and bulk imports use session pooler / direct (`5432`).
- **Secrets:** Provided via environment / Google Cloud Secret Manager (`DATABASE_URL`, `SECRET_KEY`, `OPENAI_API_KEY`, `SUPABASE_URL`) — excluded from Docker images via `.dockerignore`.
- **Frontend:** Static Vite build (`frontend/dist/`) hosted on static SPA hosting (e.g., Cloudflare Pages / Netlify) with `frontend/public/_redirects` rewriting all paths to `/index.html` (`200`).
- **Current topology constraint:** Because `InMemoryConversationStore`, `InMemoryGroupOrderStore`, and `SlidingWindowRateLimiter` are process-local, the backend must run with **`--workers 1`** and **`--max-instances 1`** until those stores are externalized.

---

## 17. Testing Architecture

The repository contains **26 pytest modules** plus TypeScript checks:

| Suite | Count | Location | Scope |
| --- | --- | --- | --- |
| **Unit** | 11 | `tests/unit/` | Models & CHECK constraints, Alembic migrations, DB/Supabase URL config, repositories, safety/ETA/restaurant/dish/cart/order services, dataset importer, rate limiter & abuse protection, security/deployment guards. |
| **API** | 3 | `tests/api/` | Full REST API contract (`test_rest_api.py`), Supabase JWT/JWKS auth & anti-spoofing (`test_supabase_auth.py`), group orders API (`test_group_orders.py`). |
| **Agent** | 10 | `tests/agent/` | Orchestrator flows, AI waiter reasoning, intent switching & veg/non-veg explore mode, cross-dish context isolation, modes/moods, 10 km location & multi-location, group order kickoff, regression fixes. Uses mocked `LLMProvider` (zero paid OpenAI calls). |
| **MCP** | 1 | `tests/mcp/` | `MCPServer` registration and all 14 tool contracts (`test_mcp_server.py`). |
| **Integration** | 1 | `tests/integration/` | Live PostgreSQL verification (`test_postgres_integration.py`, runs only when `TEST_DATABASE_URL` is set). |

Static verification tools: `ruff` (`target-version = "py311"`, `line-length = 100`), `mypy` (`python_version = "3.12"`), and `frontend` `tsc --noEmit`.

---

## 18. Technical Decisions & Trade-offs

| Decision | Benefit | Trade-off |
| --- | --- | --- |
| **LLM plans, services enforce** | Eliminates hallucinated safety approvals, address tampering, and unconfirmed orders; works even without an LLM key. | Slightly more orchestration code (`app/agent/orchestrator.py`) and deterministic fallback logic to maintain. |
| **In-process `TwiggyMCPExecutor` + standalone `MCPServer`** | Zero IPC overhead and single DB transaction per `/api/chat` turn, while preserving full MCP SDK v2.x interoperability. | Two entry points share one executor (mitigated by keeping all tool logic inside `TwiggyMCPExecutor`). |
| **Group orders via `orders.safety_summary` JSONB + in-memory drafts** | Delivers full group celebration preview/confirm/history with zero schema migrations. | Drafts vanish on process restart; querying/analytics on group orders requires scanning JSONB metadata. |
| **Asymmetric Supabase JWKS + anonymous guest sessions** | Strong cryptographic auth with seamless guest-to-registered upgrades preserving `user_id`. | Requires live `SUPABASE_URL`/JWKS connectivity (cached 300 s) for protected routes. |
| **Supavisor auto-detection (`url_utils.py`)** | Zero-friction portability across transaction pooler (`6543`), session pooler (`5432`), local PG, and SQLite tests. | Slight extra complexity in URL parsing and engine config tests. |
| **Provisional Haversine ETA behind `TravelTimeProvider`** | Honest, zero-cost, offline-capable ETAs ready for future swap to a live routing API. | Does not reflect real roads or traffic conditions. |
| **Single-worker in-memory chat/rate-limit stores** | Minimal infrastructure footprint for Round 2 / free-tier staging. | Prevents horizontal scaling until replaced by PostgreSQL or Redis. |

---

## 19. Known Limitations & Future Architecture Improvements

| Area | Status | Current Limitation | Recommended Future Architecture |
| --- | --- | --- | --- |
| **Conversation & group draft persistence** | Partially implemented | Stored in process-local `InMemoryConversationStore` and `InMemoryGroupOrderStore`. | Migrate to dedicated PostgreSQL tables (`conversations`, `conversation_messages`, `group_orders`, `group_order_recipients`) or managed Redis. |
| **Distributed rate limiting** | Partially implemented | `SlidingWindowRateLimiter` counts live per process. | Implement the `RateLimiter` protocol with Redis/Upstash and pair with edge WAF rules. |
| **Public dish location filtering** | Partially implemented | `GET /api/dishes` filters by `city`; `DishService`/MCP/group routes support `lat`/`lng`/`radius_km`. | Expose optional `lat`, `lng`, `radius_km`, and `distance_km` on `GET /api/dishes`. |
| **Collaborative group ordering** | Planned | Single authenticated owner manages all recipients. | Add invite tokens, participant sub-carts, and per-recipient status tracking tables. |
| **Live routing & traffic ETAs** | Planned | `ProvisionalHaversineProvider` uses straight-line distance. | Implement a `TravelTimeProvider` adapter for Google Routes / Mapbox / OSRM behind `ROUTING_API_KEY`. |
| **Payment processing** | Planned | Orders confirm on explicit consent with no charge. | Integrate a payment gateway (e.g., Razorpay/Stripe) with webhook verification between preview and `confirmed`. |
| **Order fulfillment & tracking** | Planned | Schema allows `preparing`→`delivered`/`cancelled`, but no endpoints drive transitions. | Add fulfillment state machine, SSE/WebSocket updates, and courier webhook ingestion. |
| **Observability & eval harness** | Planned | Structured redacted logs exist; `intents.json` (40 intents) has no CI eval runner wired in repo. | Add OpenTelemetry tracing, metrics, and an automated CI evaluation script running `intents.json` end to end. |
| **End-to-end browser tests** | Planned | 26 backend pytest modules exist; no Playwright/Cypress suite. | Add E2E tests covering Supabase auth, Explore, Genie AI, cart, and checkout confirmation flows. |
| **Orchestrator modularity** | Tech debt | `app/agent/orchestrator.py` is ~3,200 lines. | Decompose intent handlers, tool routing, and reply post-processing into focused modules. |
