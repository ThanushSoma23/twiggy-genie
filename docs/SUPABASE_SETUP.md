# Supabase PostgreSQL Setup Guide — Twiggy Genie Backend

> [!NOTE] **Project Already Provisioned (`upyfjwanykdghwcsvfii`)**
> A Supabase project has already been created via the Supabase MCP plugin:
> - **Name**: `twiggy-genie` | **Region**: `ap-south-1` (Mumbai) | **Postgres**: `17.12`
> - **Project Ref**: `upyfjwanykdghwcsvfii` | **API URL**: `https://upyfjwanykdghwcsvfii.supabase.co`
> - **Direct DB Host**: `db.upyfjwanykdghwcsvfii.supabase.co` (port `5432`, IPv6)
> - **Schema & Security**: All 9 app tables + `alembic_version` (stamped at `20261222_0001`) are created with **RLS enabled** (default deny for PostgREST; backend `postgres` role bypasses RLS).
> - **Seed Status**: All **120 restaurants** (`R001`–`R120`) are seeded. Run `python -m scripts.import_dataset --use-direct-url` after adding your DB password to `.env` to idempotently upsert all **3,000 dishes** (`D0001`–`D3000`).

This guide walks through setting up **Supabase PostgreSQL** as the primary database for Twiggy Genie, configuring `.env`, running Alembic migrations, and importing the canonical dataset (`R001`–`R120`, `D0001`–`D3000`). No local Docker installation is required.

> **Security rule**: Never commit `.env`, Supabase passwords, or connection strings containing real credentials to Git. Only commit `.env.example` with placeholders.

---

## 1. Create a Supabase Project

1. Sign in or create a free account at [https://supabase.com](https://supabase.com).
2. Click **New project** in your dashboard.
3. Choose your organization and enter:
   - **Name**: e.g., `twiggy-genie`
   - **Database Password**: generate a strong random password and store it in a password manager (you will need it for `DATABASE_URL`).
   - **Region**: pick the closest region (e.g., **South Asia (Mumbai) — `ap-south-1`**).
4. Click **Create new project** and wait ~1–2 minutes until provisioning completes.

---

## 2. Obtain Your PostgreSQL Connection Strings

1. Open your project in the Supabase Dashboard.
2. Click **Connect** (top toolbar) or navigate to **Project Settings → Database → Connection string → URI**.
3. Copy **both** of the following URI formats (keep your password secret):

| Purpose | Supabase Mode | Port | Why |
| --- | --- | --- | --- |
| **App runtime (`DATABASE_URL`)** | **Transaction pooler** (Supavisor) | `6543` | IPv4-compatible, scales cleanly for API servers and serverless/free-tier limits. |
| **Migrations & bulk seed (`DIRECT_DATABASE_URL`)** | **Session pooler** (Supavisor) | `5432` | IPv4-compatible and supports full DDL / prepared statements for Alembic migrations. |
| *Alternative for migrations* | **Direct connection** | `5432` | Connects directly to `db.<ref>.supabase.co:5432` (requires IPv6 or Supabase IPv4 add-on). |

Example placeholders:

```text
# Transaction pooler (runtime)
postgresql://postgres.<YOUR_PROJECT_REF>:<YOUR_DB_PASSWORD>@aws-0-<YOUR_REGION>.pooler.supabase.com:6543/postgres?sslmode=require

# Session pooler (Alembic migrations)
postgresql://postgres.<YOUR_PROJECT_REF>:<YOUR_DB_PASSWORD>@aws-0-<YOUR_REGION>.pooler.supabase.com:5432/postgres?sslmode=require
```

> **Special characters in password**: If your database password contains `@`, `:`, `/`, `#`, `?`, `%`, or spaces, URL-encode them (for example, `@` → `%40`). You can encode safely in Python without printing it to shell history:
> ```powershell
> python -c "import getpass, urllib.parse; print(urllib.parse.quote(getpass.getpass('DB password: '), safe=''))"
> ```

---

## 3. Configure Environment Variables

Copy `.env.example` to `.env`:

```powershell
Copy-Item .env.example .env
```

Edit `.env` and fill in your real values:

```env
DATABASE_URL=postgresql://postgres.<YOUR_PROJECT_REF>:<YOUR_DB_PASSWORD>@aws-0-<YOUR_REGION>.pooler.supabase.com:6543/postgres?sslmode=require
DIRECT_DATABASE_URL=postgresql://postgres.<YOUR_PROJECT_REF>:<YOUR_DB_PASSWORD>@aws-0-<YOUR_REGION>.pooler.supabase.com:5432/postgres?sslmode=require

# Automatic pooling & SSL handling (recommended defaults)
DB_POOL_MODE=auto
DB_SSL_MODE=
```

### How the backend handles Supabase pooling & SSL automatically

- **Driver normalization**: Bare `postgres://` or `postgresql://` URLs are automatically mapped to SQLAlchemy 2.0 + `psycopg` v3 (`postgresql+psycopg://`). Explicit drivers (`postgresql+psycopg2://`, `postgresql+asyncpg://`) are preserved.
- **SSL**: Any `*.supabase.co` or `*.pooler.supabase.com` host automatically enforces `sslmode=require` unless explicitly overridden via `DB_SSL_MODE` or URL query string. `localhost` is never forced to use SSL.
- **Transaction pooler (port `6543`)**: Automatically enables `NullPool` (preventing double-pooling on top of Supavisor) and disables server-side prepared statements (`prepare_threshold=None` for `psycopg` v3; `statement_cache_size=0` for `asyncpg`).
- **Session / Direct connection (port `5432`)**: Uses SQLAlchemy `QueuePool` with `pool_pre_ping=True` and configurable `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT`, `DB_POOL_RECYCLE`.
- **No password leakage**: Database passwords are redacted in logs and error messages.

---

## 4. Verify Connectivity

```powershell
python -m scripts.verify_db
python -m scripts.verify_db --direct
```

Expected output (with password hidden):

```json
{
  "ok": true,
  "dialect": "postgresql",
  "server_version": "15.x ...",
  "target": "postgresql+psycopg://postgres.<ref>:***@aws-0-<region>.pooler.supabase.com:6543/postgres?sslmode=require",
  "driver": "postgresql+psycopg",
  "is_supabase": true,
  "pool_mode": "transaction",
  "use_null_pool": true,
  "ssl_mode": "require"
}
```

---

## 5. Run Alembic Migrations

Alembic automatically prefers `DIRECT_DATABASE_URL` and falls back to `DATABASE_URL`:

```powershell
# Preview generated PostgreSQL SQL without touching the database:
alembic upgrade head --sql

# Apply migrations to Supabase PostgreSQL:
alembic upgrade head

# Check current revision:
alembic current
```

This creates all 9 tables with native PostgreSQL `JSONB`, `UUID`, `TIMESTAMPTZ`, `CHECK` constraints, foreign keys, and indexes:
`restaurants`, `dishes`, `users`, `user_dietary_profiles`, `user_allergen_preferences`, `carts`, `cart_items`, `orders`, `order_items`.

---

## 6. Import the Dataset (Idempotent)

First validate the canonical JSON files without touching the database:

```powershell
python -m scripts.import_dataset --dry-run
```

Then import into Supabase PostgreSQL (use `--use-direct-url` when `DATABASE_URL` points to port `6543`):

```powershell
python -m scripts.import_dataset --use-direct-url
```

Verify counts and sentinel IDs (`R001`, `D0001`):

```powershell
python -m scripts.import_dataset --verify-only --use-direct-url
```

Re-running `import_dataset` is completely safe and **idempotent**: it executes atomic PostgreSQL `INSERT ... ON CONFLICT (id) DO UPDATE` upserts, preserves all IDs (`R001`–`R120`, `D0001`–`D3000`), and never creates duplicates.

---

## 7. Run Live PostgreSQL Integration Tests

Unit tests use SQLite in-memory **only** for fast, dialect-compatible checks and never replace PostgreSQL testing. To run live PostgreSQL integration tests:

```powershell
$env:TEST_DATABASE_URL = "<YOUR_SESSION_POOLER_OR_LOCAL_PG_TEST_URL>"
pytest tests/integration -m integration
```

> Use a dedicated test/staging project or database for integration tests whenever possible.

---

## 8. Switching Back to Local PostgreSQL Later

The database layer is completely portable. To switch to local PostgreSQL, simply update `.env`:

```env
DATABASE_URL=postgresql://postgres:<LOCAL_PASSWORD>@localhost:5432/twiggy_genie
DIRECT_DATABASE_URL=postgresql://postgres:<LOCAL_PASSWORD>@localhost:5432/twiggy_genie
DB_POOL_MODE=auto
DB_SSL_MODE=
```

No code or migration changes are required.

---

## 9. Troubleshooting

- **`Network is unreachable` on `db.<ref>.supabase.co:5432`**: Your network is IPv4-only. Use the **Session pooler** URI (`*.pooler.supabase.com:5432`) for `DIRECT_DATABASE_URL` instead of the direct host.
- **`DuplicatePreparedStatement` / prepared statement errors on port `6543`**: Ensure `DB_POOL_MODE=auto` (or `transaction`) so `prepare_threshold=None` is applied for `psycopg` v3.
- **`password authentication failed`**: Verify special characters in the password are URL-encoded, and remember pooler usernames include the project ref (`postgres.<PROJECT_REF>`).
- **Supabase SSL errors**: Ensure `sslmode=require` (default for Supabase hosts) and that `certifi` / system CA certificates are up to date.
- **Note on Supabase Row Level Security (RLS)**: Since this backend connects directly using the PostgreSQL `postgres` role (not the public anon REST API), SQLAlchemy works normally. Avoid exposing these tables publicly via Supabase PostgREST unless you explicitly configure RLS policies.
