# Twiggy Genie — Backend

Production-minded Python backend for **Twiggy Genie** (India AI Open Challenge, Round 2 — AI Engineer). The existing frontend is built separately in **Floot** and is not rebuilt here.

## Current Status: Phase 2 Complete (Database Layer, Models, Migrations, Importer)

- **Primary database**: **Supabase PostgreSQL** (portable to local/self-hosted PostgreSQL with zero code changes via `DATABASE_URL` in `.env`).
- **ORM & migrations**: SQLAlchemy 2.0 (`Mapped`, `DeclarativeBase`, native `JSONB` with SQLite `JSON` fallback, portable `Uuid`) + Alembic.
- **Supabase pooling & SSL**: Automatic detection of Supavisor transaction pooler (port `6543` → `NullPool` + disabled prepared statements), session pooler / direct (`5432` → `QueuePool` + `pool_pre_ping`), and automatic `sslmode=require` for Supabase hosts.
- **Dataset preserved**: Original [1797832421911-twiggy_genie_v1.zip](1797832421911-twiggy_genie_v1.zip) is untouched; extracted canonical JSON/CSV files live under `data/twiggy_genie_v1/`.
- **Idempotent seeding**: `scripts/import_dataset.py` validates and upserts `R001`–`R120` (120 restaurants) and `D0001`–`D3000` (3,000 dishes) preserving all IDs verbatim.

## Project Structure

```text
├── app/
│   ├── core/          # pydantic-settings config, logging (with secret redaction), exceptions, security helpers
│   ├── db/            # SQLAlchemy 2.0 Base, portable types, Supabase URL/SSL/pool utils, lazy engine/session
│   ├── models/        # 9 ORM models (restaurants, dishes, users, dietary/allergen prefs, carts, orders)
│   ├── schemas/       # Pydantic v2 DTOs
│   ├── repositories/  # Pure DB query & idempotent upsert layer
│   ├── services/      # Phase 4 — domain services
│   ├── api/           # Phase 5 — FastAPI REST routes
│   ├── mcp/           # Phase 6 — Python MCP SDK server
│   └── agent/         # Phase 6 — LLM orchestration
├── alembic/           # Alembic environment & initial portable migration (20261222_0001)
├── data/              # Extracted read-only copy of twiggy_genie_v1 dataset
├── docs/              # Setup guides (see docs/SUPABASE_SETUP.md)
├── scripts/           # import_dataset.py, verify_db.py
└── tests/
    ├── unit/          # Isolated unit tests (SQLite in-memory only where dialect-compatible)
    └── integration/   # Live PostgreSQL integration tests (requires TEST_DATABASE_URL)
```

## Quickstart

1. **Follow [docs/SUPABASE_SETUP.md](docs/SUPABASE_SETUP.md)** to create a Supabase project and copy your connection strings.
2. **Create `.env` from `.env.example`** (never commit `.env`):
   ```powershell
   Copy-Item .env.example .env
   ```
3. **Verify database connectivity**:
   ```powershell
   python -m scripts.verify_db
   ```
4. **Run Alembic migrations**:
   ```powershell
   alembic upgrade head
   ```
5. **Validate and import dataset (idempotent)**:
   ```powershell
   python -m scripts.import_dataset --dry-run
   python -m scripts.import_dataset --use-direct-url
   ```
6. **Run tests**:
   ```powershell
   pytest tests/unit -m unit
   # With a live PostgreSQL test URL:
   $env:TEST_DATABASE_URL = "<postgres-url>"
   pytest tests/integration -m integration
   ```

## Key Dataset Audit Decisions

- **`dishes.spice_level` CHECK is `0..5`** (not `1..5`): 430 dishes in the v1 dataset have `spice_level = 0`.
- **`restaurants.price_band` CHECK is `1..4`**: current dataset uses `1..3`, allowing `4` for forward compatibility.
- **Untrusted restaurant descriptions**: 8 restaurant descriptions contain deliberate prompt-injection payloads; they are stored verbatim as data and will be wrapped in `<untrusted_restaurant_data>` envelopes in the agent layer.
