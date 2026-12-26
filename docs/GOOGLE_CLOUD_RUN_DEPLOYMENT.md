# Google Cloud Run Deployment Guide — Twiggy Genie Backend

> **Status**: Preparation only. Follow the clearly marked sections below when you are approved to create Google Cloud resources and deploy.
>
> This guide deploys the existing **Python FastAPI + MCP (in-process) + OpenAI agent + SQLAlchemy + Supabase PostgreSQL** backend. Do **not** rebuild the project in Google AI Studio Build mode and do **not** replace OpenAI with Gemini unless explicitly decided in a later phase.

---

## 1. Prerequisites & Recommended Region

- A **Google Cloud project** with billing enabled (required by Cloud Run and Artifact Registry; review Google Cloud's current free-tier quotas and pricing before enabling billing).
- **Google Cloud CLI (`gcloud`)** installed and authenticated (`gcloud auth login`).
- **Docker** installed locally (for local build & smoke testing).
- Existing **Supabase PostgreSQL** project in **Mumbai (`ap-south-1`)** already migrated and seeded.
  - **Recommended Cloud Run & Artifact Registry region**: **`asia-south1` (Mumbai)** to minimize database round-trip latency and cross-region egress with Supabase `ap-south-1`.
- **Exact Floot HTTPS origin(s)** (never use wildcard `*` in staging or production).

Set shell variables (placeholders — no secrets here):

```powershell
$PROJECT_ID = "<YOUR_GCP_PROJECT_ID>"
$REGION = "asia-south1"
$REPO = "twiggy-genie"
$SERVICE = "twiggy-genie-api-staging"
$SA_NAME = "twiggy-genie-api-sa"
$SA_EMAIL = "$SA_NAME@$PROJECT_ID.iam.gserviceaccount.com"
$IMAGE = "$REGION-docker.pkg.dev/$PROJECT_ID/$REPO/backend:v0.2.0"
```

---

## 2. Container Runtime Architecture & Files

Files prepared in the repository root:

- [`.python-version`](../.python-version): Pins **`3.12`** (matches `pyproject.toml` `>=3.11` and mypy `3.12`).
- [`Dockerfile`](../Dockerfile): Uses `python:3.12-slim`, installs `.[agent]` (includes FastAPI, SQLAlchemy, `psycopg` v3, **MCP SDK**, and **OpenAI SDK**), runs as non-root `appuser`, binds `0.0.0.0:${PORT:-8080}` with **1 worker**, no `--reload`, and `--proxy-headers`.
- [`.dockerignore`](../.dockerignore): Excludes `.env`, `.env.*`, certificates/keys, `.git`, `.venv`, `tests`, `data`, `*.zip`, `docs`, caches, and local DB files.

> **MCP server note**: The standalone stdio server (`python -m app.mcp.server`) does **not** need to run as a separate Cloud Run service. `POST /api/chat` executes all 14 MCP tools in-process through `TwiggyMCPExecutor`.

---

## 3. Environment Variables & Secret Manager

**Never** store secrets in `Dockerfile`, source code, Git, `.dockerignore`-bypassed files, or Floot frontend config.

### Non-Secret Environment Variables (Cloud Run `--set-env-vars`)

| Variable | Staging Value / Guidance |
| --- | --- |
| `APP_ENV` | `staging` (use `production` when hardening live traffic; note wildcard CORS `*` is rejected automatically in `production`) |
| `CORS_ALLOWED_ORIGINS` | Exact Floot HTTPS origin(s), comma-separated (e.g., `https://<your-floot-app>.example.com`) — **never `*`** |
| `OPENAI_MODEL` | `gpt-4o-mini` (or approved OpenAI model) |
| `OPENAI_TIMEOUT_SECONDS` | `20` |
| `AGENT_MAX_TOOL_CALLS` | `6` |
| `DB_POOL_MODE` | `auto` (detects Supabase port `6543` → `NullPool` + disabled prepared statements) |
| `DB_SSL_MODE` | Leave unset/empty (auto-applies `sslmode=require` for Supabase hosts) |
| `LOG_LEVEL` | `INFO` |
| `APP_DEBUG` | `false` |

### Sensitive Variables (Google Cloud Secret Manager via `--set-secrets`)

| Variable | Secret Purpose |
| --- | --- |
| `DATABASE_URL` | Supabase **Supavisor Transaction Pooler** connection string (**port `6543`**, IPv4, `sslmode=require`, URL-encode special characters in password) |
| `SECRET_KEY` | Random secret (`python -c "import secrets; print(secrets.token_urlsafe(32))"`) reserved for future auth |
| `OPENAI_API_KEY` | OpenAI API key for live agent mode (omit or leave unset to run cleanly in `deterministic_fallback` mode) |

### Optional Runtime Variables

- `APP_NAME`, `API_PREFIX` (`/api`), `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT`, `DB_POOL_RECYCLE`, `DB_ECHO` (`false`)
- `HIGH_VALUE_ORDER_THRESHOLD` (`2000`), `DEFAULT_DELIVERY_FEE` (`40`), `TAX_RATE` (`0.05`), `DEFAULT_CURRENCY` (`INR`)
- `LLM_PROVIDER` (`openai`), `ROUTING_PROVIDER` (`provisional_haversine`), `ROUTING_API_KEY`
- **Migrations only (run locally or via one-off Job, NOT stored in web service runtime)**: `DIRECT_DATABASE_URL` (Supabase session pooler or direct connection, port `5432`)

---

## 4. Conversation State & Scaling Limitation

> **Important**: [`app/api/deps.py`](../app/api/deps.py) currently uses process-local `InMemoryConversationStore`.

- Run Cloud Run with **`--max-instances 1`** (staging) and **`--workers 1`** (already set in `Dockerfile`).
- Multi-turn chat state (`conversation_id`, active constraints, pending preview confirmation context) is **lost** on instance restart, redeployment, or scale-to-zero.
- Persistent entities (**users, dietary profiles, allergies, carts, orders**) are stored in **Supabase PostgreSQL** and survive restarts.
- **Before multi-instance production deployment**, migrate conversation state to persistent shared storage (e.g., PostgreSQL table or managed Redis). Do **not** add Redis in Phase 7.2.

---

## 5. Authentication & Staging Access Control Limitation

> **Security Limitation**: Real JWT / Supabase Auth verification is **not** implemented yet. Endpoints currently scope data using client-supplied `X-Session-Id` (and optional `X-User-Id`). Order confirmation now enforces user/session ownership (`404` on cross-user/cross-session confirm or replay), but header-based identity is **not** strong authentication.

**Staging recommendation**:
- Deploy with **`--no-allow-unauthenticated`** so only authorized callers (IAM identity token / approved staging gateway) can invoke the staging service while integrating and testing.
- **Do NOT** enable unrestricted public access (`--allow-unauthenticated`) until either:
  1. Real JWT / Supabase Auth verification is implemented in FastAPI, **or**
  2. An explicitly approved staging access-control mechanism (e.g., Cloud Armor / Identity-Aware Proxy / API gateway with rate limiting) is approved and configured.

---

## 6. Local Build & Verification (No Cloud Resources Created)

Run these commands **locally only** — they do not create cloud resources or incur charges:

```powershell
# Build the container image locally
docker build -t twiggy-genie-backend:local .

# Optional: inspect container runs and responds (no DB => /health returns 503 degraded cleanly)
docker run --rm -d --name twiggy-local -p 8080:8080 -e APP_ENV=staging -e CORS_ALLOWED_ORIGINS=https://app.floot.example twiggy-genie-backend:local
curl.exe -i http://127.0.0.1:8080/health
curl.exe -i http://127.0.0.1:8080/openapi.json | Select-Object -First 5
docker stop twiggy-local
```

Verify the container **never** prints secrets or contains `.env`:

```powershell
docker run --rm --entrypoint sh twiggy-genie-backend:local -c "ls -la /app"
```

---

## 7. Cloud Setup & Deployment (CREATES CLOUD RESOURCES — Run Only After Approval)

### 7.1 Enable Required APIs

```powershell
gcloud config set project $PROJECT_ID
gcloud services enable run.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
```

### 7.2 Create Artifact Registry Repository

```powershell
gcloud artifacts repositories create $REPO `
  --repository-format=docker `
  --location=$REGION `
  --description="Twiggy Genie backend container images"
```

### 7.3 Create Dedicated Least-Privilege Service Account

```powershell
gcloud iam service-accounts create $SA_NAME `
  --display-name="Twiggy Genie API Cloud Run Runtime"
```

Grant access **only** to the specific secrets this service needs (never grant `roles/owner` or project-wide `secretmanager.secretAccessor`).

### 7.4 Create Secrets in Secret Manager (Never Pass Values in Git/Chat)

Create secrets interactively (or from stdin/file kept outside the repo, then deleted):

```powershell
gcloud secrets create twiggy-database-url --replication-policy="automatic"
gcloud secrets create twiggy-secret-key --replication-policy="automatic"
gcloud secrets create twiggy-openai-api-key --replication-policy="automatic"

# Grant runtime service account read access per secret
foreach ($s in "twiggy-database-url", "twiggy-secret-key", "twiggy-openai-api-key") {
  gcloud secrets add-iam-policy-binding $s `
    --member="serviceAccount:$SA_EMAIL" `
    --role="roles/secretmanager.secretAccessor"
}
```

Add secret versions directly in the Google Cloud Console **Secret Manager UI** or via `gcloud secrets versions add <secret-name> --data-file=-`.

### 7.5 Build & Push Image to Artifact Registry

```powershell
gcloud auth configure-docker "$REGION-docker.pkg.dev"
docker build -t $IMAGE .
docker push $IMAGE
```

### 7.6 Deploy to Cloud Run (Restricted Staging Default)

```powershell
gcloud run deploy $SERVICE `
  --image=$IMAGE `
  --region=$REGION `
  --service-account=$SA_EMAIL `
  --no-allow-unauthenticated `
  --port=8080 `
  --cpu=1 `
  --memory=512Mi `
  --min-instances=0 `
  --max-instances=1 `
  --concurrency=20 `
  --timeout=60 `
  --set-env-vars="APP_ENV=staging,APP_DEBUG=false,LOG_LEVEL=INFO,CORS_ALLOWED_ORIGINS=https://<YOUR_FLOOT_ORIGIN>,OPENAI_MODEL=gpt-4o-mini,OPENAI_TIMEOUT_SECONDS=20,AGENT_MAX_TOOL_CALLS=6,DB_POOL_MODE=auto" `
  --set-secrets="DATABASE_URL=twiggy-database-url:latest,SECRET_KEY=twiggy-secret-key:latest,OPENAI_API_KEY=twiggy-openai-api-key:latest"
```

---

## 8. Health Check & API Smoke Tests

For a restricted (`--no-allow-unauthenticated`) staging service, attach an identity token:

```powershell
$URL = (gcloud run services describe $SERVICE --region=$REGION --format="value(status.url)")
$TOKEN = (gcloud auth print-identity-token)

# 1. Health check (expect HTTP 200 and database.ok=true)
curl.exe -i -H "Authorization: Bearer $TOKEN" "$URL/health"

# 2. CORS preflight for exact Floot origin (expect Access-Control-Allow-Origin echoed)
curl.exe -i -X OPTIONS `
  -H "Authorization: Bearer $TOKEN" `
  -H "Origin: https://<YOUR_FLOOT_ORIGIN>" `
  -H "Access-Control-Request-Method: GET" `
  "$URL/api/restaurants"

# 3. Disallowed origin must NOT be echoed
curl.exe -i -X OPTIONS `
  -H "Authorization: Bearer $TOKEN" `
  -H "Origin: https://evil.example" `
  -H "Access-Control-Request-Method: GET" `
  "$URL/api/restaurants"

# 4. Read-only restaurant & dish checks
curl.exe -s -H "Authorization: Bearer $TOKEN" "$URL/api/restaurants?limit=3"
curl.exe -s -H "Authorization: Bearer $TOKEN" "$URL/api/dishes?city=Bengaluru&diet_type=veg&limit=3"
```

---

## 9. Update & Redeploy

1. Tag a new immutable image version (e.g. `:v0.2.1`), build, and push:
   ```powershell
   $NEW_IMAGE = "$REGION-docker.pkg.dev/$PROJECT_ID/$REPO/backend:v0.2.1"
   docker build -t $NEW_IMAGE .
   docker push $NEW_IMAGE
   ```
2. Update the Cloud Run service (preserves existing env vars & secrets):
   ```powershell
   gcloud run deploy $SERVICE --image=$NEW_IMAGE --region=$REGION
   ```
3. Re-run health and smoke tests from Section 8.

---

## 10. Rollback

List revisions and shift 100% traffic back to the last known healthy revision:

```powershell
gcloud run revisions list --service=$SERVICE --region=$REGION
gcloud run services update-traffic $SERVICE `
  --region=$REGION `
  --to-revisions="<PREVIOUS_HEALTHY_REVISION>=100"
```

---

## 11. Cleanup / Delete Staging Service (Avoid Charges)

```powershell
# Delete Cloud Run service
gcloud run services delete $SERVICE --region=$REGION

# Delete Artifact Registry repository (and stored images)
gcloud artifacts repositories delete $REPO --location=$REGION

# Optional: delete secrets created for staging
foreach ($s in "twiggy-database-url", "twiggy-secret-key", "twiggy-openai-api-key") {
  gcloud secrets delete $s
}

# Optional: delete dedicated runtime service account
gcloud iam service-accounts delete $SA_EMAIL
```
