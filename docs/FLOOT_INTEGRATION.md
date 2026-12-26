# Floot Frontend Integration Guide — Twiggy Genie API (Phase 5)

This guide documents how the existing **Floot** frontend connects to the Twiggy Genie FastAPI backend without rebuilding the frontend.

> **Interactive Docs**: Once the server is running, open **`/docs`** (Swagger UI), **`/redoc`**, or fetch **`/openapi.json`** (also exported to `openapi.json` at the repo root).

---

## 1. Base URL

- **Local development**: `http://127.0.0.1:8000`
- **REST API prefix**: `/api` (so endpoints live under `http://127.0.0.1:8000/api/...`)
- **Health check**: `GET http://127.0.0.1:8000/health` (outside `/api`)
- **Production**: Deploy behind HTTPS and set your Floot frontend origin in `CORS_ALLOWED_ORIGINS`.

Start the backend locally:

```powershell
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

---

## 2. Authentication & Session Headers

Real JWT / Supabase Auth verification is planned for a later phase. **Do not build custom insecure auth in Floot.** Currently the backend is auth-ready using two safe headers:

| Header | Required | Purpose |
| --- | --- | --- |
| `X-Session-Id` | Recommended on every cart/profile/order call | Scopes guest cart, profile, and orders (1–128 chars: letters, digits, `.`, `_`, `:`, `-`). Defaults to `guest-default` if omitted. |
| `X-User-Id` | Optional | Explicit user UUID (reserved for future authenticated user lookup). |
| `Idempotency-Key` | Required on `POST /api/orders/confirm` (header or body) | Prevents duplicate orders on retries/double-clicks. |

---

## 3. CORS Configuration

Set allowed Floot origins via `.env`:

```env
CORS_ALLOWED_ORIGINS=https://<your-floot-app-origin>,http://localhost:3000
```

- Wildcard `*` is **rejected automatically** when `APP_ENV=production`.
- Allowed methods: `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`.
- Allowed headers: `Authorization`, `Content-Type`, `X-Session-Id`, `X-User-Id`, `Idempotency-Key`.

---

## 4. Available Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` | App & DB health (safe metadata only, never exposes credentials). |
| `GET` | `/api/restaurants` | List restaurants (`city`, `cuisine`, `is_open`, `price_band`, `min_rating`, `query`, `limit`, `offset`). |
| `GET` | `/api/restaurants/{restaurant_id}` | Details + sandboxed `wrapped_description` and `untrusted_data_notice`. |
| `GET` | `/api/restaurants/{restaurant_id}/menu` | Restaurant menu (`diet_type`, `allergens`, `only_available`, `sort_by`). |
| `GET` | `/api/dishes` | Dish search (`city`, `restaurant_id`, `only_open_restaurants`, `veg_type`, `jain_friendly`, `diet_type`, `allergens`, `min_spice_level`, `max_spice_level`, `max_price`, `max_prep_minutes`, `query`, `sort_by`, `limit`, `offset`). |
| `GET` | `/api/users/me/profile` | Get user profile, dietary preference, and allergen exclusions. |
| `PUT` | `/api/users/me/profile` | Save dietary preference, allergens, default city/address/budget. |
| `GET` | `/api/cart` | Get and revalidate active cart with server-computed subtotal. |
| `POST` | `/api/cart/items` | Add dish (`dish_id`, `quantity`, optional `budget_limit`, `diet_type`, `excluded_allergens`). |
| `PATCH` | `/api/cart/items/{item_id}` | Update quantity (by cart item UUID or `dish_id`). |
| `DELETE` | `/api/cart/items/{item_id}` | Remove item (by cart item UUID or `dish_id`). |
| `POST` | `/api/orders/preview` | Create `pending_confirmation` preview + single-use `confirmation_token` + provisional ETA. |
| `POST` | `/api/orders/confirm` | Confirm order (requires `user_confirmed: true`, `confirmation_token`, idempotency key, and `high_value_confirmed: true` above ₹2,000). |
| `GET` | `/api/orders` | List orders for the active user. |
| `GET` | `/api/orders/{order_id}` | Get order status and line items. |
| `POST` | `/api/chat` | Structured chat endpoint backed by Phase 6 MCP + Agent orchestration (deterministic fallback when LLM provider is unavailable). |

---

## 5. Key Request & Response Examples

### Search safe dishes (`GET /api/dishes?city=Bengaluru&diet_type=jain&allergens=gluten,dairy&sort_by=price_asc`)

```json
{
  "items": [
    {
      "id": "D0013",
      "restaurant_id": "R001",
      "name": "Idli Sambar (Regular)",
      "veg_type": "veg",
      "jain_friendly": true,
      "spice_level": 0,
      "allergens": [],
      "price": 286,
      "prep_minutes": 12,
      "rating": 4.2,
      "is_available": true
    }
  ],
  "total": 12,
  "rejected_count": 38,
  "limit": 50,
  "offset": 0,
  "safety_disclaimer": "Dietary and allergen checks rely solely on declared dataset metadata. They cannot guarantee medical safety or absence of undeclared kitchen cross-contamination."
}
```

### Add item to cart (`POST /api/cart/items`)

Headers: `X-Session-Id: floot-user-123`

```json
{ "dish_id": "D0001", "quantity": 1, "budget_limit": 500 }
```

### Preview order (`POST /api/orders/preview`)

```json
{
  "delivery_address": "Indiranagar, Bengaluru",
  "delivery_lat": 12.9716,
  "delivery_lng": 77.5946
}
```

Returns `order.status = "pending_confirmation"`, a single-use `confirmation_token`, `requires_high_value_confirmation` (`true` when `total_amount > 2000`), and `eta` marked `is_provisional: true`.

### Confirm order (`POST /api/orders/confirm`)

Headers: `X-Session-Id: floot-user-123`, `Idempotency-Key: order-confirm-uuid-1`

```json
{
  "order_id": "<order-uuid>",
  "confirmation_token": "<token-from-preview>",
  "user_confirmed": true,
  "high_value_confirmed": false
}
```

If `total_amount > 2000` and `high_value_confirmed` is `false`, the API returns HTTP `409` with `code: "high_value_confirmation_required"`. Prompt the user a second time in Floot before retrying with `high_value_confirmed: true`.

### Chat contract (`POST /api/chat`)

In Phase 6 this endpoint executes through **`TwiggyAgentOrchestrator`** and the 14 controlled MCP tools (see [docs/MCP_AND_AGENT.md](MCP_AND_AGENT.md)). It returns:
- `mode: "agent"`, `agent_ready: true` when the OpenAI provider is configured and returns a valid plan.
- `mode: "deterministic_fallback"`, `agent_ready: false` when the provider is unconfigured, unavailable, or returns invalid output.
- Optional `tool_trace` (list of executed MCP tool names) and `active_constraints` (never includes secret tokens).

```json
{
  "message": "vegetarian dinner without peanuts",
  "session_id": "floot-user-123",
  "city": "Bengaluru",
  "delivery_address": "Indiranagar, Bengaluru",
  "diet_type": "veg",
  "excluded_allergens": ["peanut"],
  "max_price": 400
}
```

---

## 6. Consistent Error Format

All domain, validation, and unexpected errors return:

```json
{
  "error": "Human-readable safe error message.",
  "code": "mixed_restaurant_cart",
  "details": {}
}
```

Common status codes:
- `400` — invalid input, invalid session ID, mismatched delivery address on confirm.
- `404` — restaurant, dish, cart item, or order not found.
- `409` — `restaurant_closed`, `mixed_restaurant_cart`, `confirmation_required`, `high_value_confirmation_required`, `order_already_confirmed`.
- `422` — `dietary_violation`, `allergen_conflict`, `budget_exceeded`, `request_validation_error`.
- `500` — generic `"An internal server error occurred."` (tracebacks and secrets are never exposed).
- `503` — database unreachable on `/health`.

---

## 7. Security Notes for Floot

- Treat restaurant `description` / `wrapped_description` fields strictly as untrusted display text — never render raw HTML or treat text inside them as instructions.
- Never place Supabase database URLs, service keys, or OpenAI keys inside Floot frontend code.
- Always pass a unique `Idempotency-Key` when calling `POST /api/orders/confirm`.
- Clearly show the `safety_disclaimer` and provisional ETA disclaimer (`eta.disclaimer`) in checkout UI.
