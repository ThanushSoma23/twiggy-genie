# MCP Server & AI Agent Guide — Twiggy Genie (Phase 6)

This document describes the controlled MCP server (`app/mcp/`), AI agent orchestration (`app/agent/`), OpenAI configuration, deterministic fallback mode, and security guarantees.

---

## 1. OpenAI Provider Configuration

Configure in your local `.env` (never commit `.env` or share real keys):

```env
LLM_PROVIDER=openai
OPENAI_API_KEY=<YOUR_OPENAI_API_KEY>
OPENAI_MODEL=gpt-4o-mini
OPENAI_TIMEOUT_SECONDS=20
AGENT_MAX_TOOL_CALLS=6
```

- When `OPENAI_API_KEY` is blank or left as a `<...>` placeholder, `OpenAIProvider.is_available()` returns `false` and `POST /api/chat` runs safely in **deterministic fallback mode** (`mode: "deterministic_fallback"`, `agent_ready: false`).
- When `OPENAI_API_KEY` is configured and the provider returns a valid structured `AgentPlan`, `POST /api/chat` runs in **agent mode** (`mode: "agent"`, `agent_ready: true`).
- If OpenAI times out, errors, or returns invalid JSON, the orchestrator automatically falls back to deterministic MCP-backed handling without leaking credentials or crashing.

---

## 2. MCP Server (`app/mcp/`)

Built on the official Python **MCP SDK v2.x** (`mcp >= 2.0.0`, `from mcp.server.mcpserver import MCPServer`).

Run standalone over stdio:

```powershell
python -m app.mcp.server
```

All **14 registered tools** validate inputs/outputs with Pydantic v2 and delegate strictly to Phase 4 services inside managed SQLAlchemy sessions (no direct database access for models):

| Tool | Delegates To | Purpose |
| --- | --- | --- |
| `search_restaurants` | `RestaurantService.list_restaurants` | Discover restaurants with untrusted-data notice. |
| `get_restaurant_details` | `RestaurantService.get_untrusted_restaurant_view` | Metadata + sandboxed `wrapped_description`. |
| `get_menu` | `DishService.get_menu` | Menu filtered by effective diet & allergens. |
| `search_dishes` | `DishService.search_dishes` | Dish search across open restaurants with safety filters. |
| `check_dietary_constraints` | `SafetyService.check_dietary_constraints` | Authoritative `veg`/`egg`/`jain`/`nonveg` check. |
| `check_allergens` | `SafetyService.check_allergens` | Authoritative allergen check (unions saved exclusions). |
| `add_to_cart` | `CartService.add_item` | Add dish enforcing open, single-restaurant, safety, budget. |
| `update_cart` | `CartService.update_item` | Update quantity with full revalidation. |
| `remove_from_cart` | `CartService.remove_item` | Remove dish from cart. |
| `get_cart` | `CartService.get_cart` + `revalidate_cart` | Retrieve and revalidate session cart. |
| `calculate_delivery_eta` | `ETAService.calculate_delivery_eta` | Provisional Haversine ETA (not guaranteed). |
| `preview_order` | `OrderService.preview_order` | `pending_confirmation` snapshot + single-use token. |
| `confirm_order` | `OrderService.confirm_order` | Explicit consent, token, >₹2,000 gate, idempotency. |
| `get_order_status` | `OrderService.get_order_status` | Scoped order lookup (owner-checked when `user_id` set). |

---

## 3. Agent Architecture (`app/agent/`)

- **`state.py`**: `ConversationConstraints` preserves `city`, `delivery_address`, `diet_type`, `excluded_allergens`, `cuisine`, spice bounds, `budget`, `quantity`, selected IDs, and confirmation status across turns. `merge_constraints()` is **monotonic** for safety — allergies are always unioned, and stricter diets cannot be silently downgraded by follow-up turns or LLM output.
- **`constraints.py`**: Deterministic extractor acting both as fallback parser and safety net alongside LLM extraction, plus strict explicit confirmation parsing (`"looks good"` is NOT confirmation; orders > ₹2,000 require explicit high-value confirmation).
- **`provider.py`**: `LLMProvider` ABC + `OpenAIProvider` (`openai >= 2.0`, JSON output mode, validated `AgentPlan`, timeout handling, secret redaction).
- **`orchestrator.py`**: `TwiggyAgentOrchestrator` enforces the 14-tool allowlist, overlays active safety constraints and customer delivery address onto every tool call, blocks premature `confirm_order`, rewrites false `"order placed"` claims if `confirm_order` did not succeed, and executes cleanly through `TwiggyMCPExecutor`.

---

## 4. Local Testing (No Paid API Calls)

```powershell
python -m pytest tests/mcp -v
python -m pytest tests/agent -v
python -m pytest tests/api -v
python -m pytest tests/unit -v
```

All agent tests use mocked `LLMProvider` instances — zero paid OpenAI calls occur during automated tests.
