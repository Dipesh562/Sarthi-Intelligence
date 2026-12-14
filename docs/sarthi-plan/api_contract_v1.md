# Vyapar Saarthi — Canonical API Contract Map (`/api/v1/*`)

**Decision Reference:** ADR-C3 (`/api/v1/*` is the single canonical API prefix across existing and planned endpoints)  
**Verified Against:** Live `app.url_map` (18 Blueprints)  
**Correlation Header:** All responses include `X-Request-ID` (`app/middleware/logging_middleware.py`)

---

## 1. Existing Live Routes (All 18 Blueprints)

| Blueprint | Endpoint | Method(s) | Path | Current Auth / Role | P0B Target Role & Guard | Idempotency | Notes / Known Gaps |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `main` | `main.index` | `GET` | `/` | Public | Public | N/A | Serves PWA `templates/index.html` |
| `main` | `main.manifest` | `GET` | `/manifest.json` | Public | Public | N/A | PWA manifest |
| `main` | `main.service_worker` | `GET` | `/sw.js` | Public | Public | N/A | `P8-1`: serves static `static/sw.js` precaching shell + `offline_catalog.js` + `offline_queue.js` |
| `health` | `health.health_check` | `GET` | `/health` | Public | Public | N/A | Liveness probe |
| `health` | `health.health_metrics` | `GET` | `/api/v1/health/metrics` | `owner` | `owner` + `@tenant_required` | N/A | `P8-4`: Store-scoped voice/LLM/forecast/reconciliation telemetry |
| `auth` | `auth.register_owner` | `POST` | `/api/v1/auth/register_owner` | Public | Public + rate limit | N/A | Creates store + owner |
| `auth` | `auth.login` | `POST` | `/api/v1/auth/login` | Public | Public + DB rate limit (5/min, 20/hr) | N/A | `P0B-7`: DB `rate_limit_entries`, checks `Store.is_active` |
| `auth` | `auth.csrf` | `GET` | `/api/v1/auth/csrf` | Public | Public | N/A | `P0B-7`: returns session `csrf_token` (`ENABLE_CSRF`) |
| `auth` | `auth.logout` | `POST` | `/api/v1/auth/logout` | `@login_required` | `@login_required` | N/A | Clears session |
| `auth` | `auth.get_me` | `GET` | `/api/v1/auth/me` | `@login_required` | `@tenant_required` | N/A | Uses `get_active_store_id()` |
| `auth` | `auth.add_store` | `POST` | `/api/v1/auth/add_store` | `owner` | `owner` (frozen C4) | N/A | Multi-store frozen per C4 |
| `auth` | `auth.switch_store` | `POST` | `/api/v1/auth/switch_store` | `owner` | `owner` (frozen C4) | N/A | Validates `OwnerStore` & `is_active` |
| `auth` | `auth.my_stores` | `GET` | `/api/v1/auth/my_stores` | `owner` | `owner` (`get_active_store_id` + `is_active`) | N/A | `P0B-7`: uses `get_active_store_id()` and filters `is_active` |
| `auth` | `auth.register_helper` | `POST` | `/api/v1/auth/register_helper` | `owner` | `owner` | N/A | Returns `501 NOT_IMPLEMENTED` |
| `stores` | `stores.list_stores` | `GET` | `/api/v1/stores` | `owner` | `owner` (`is_active`) | N/A | Multi-store frozen per C4 |
| `stores` | `stores.create_store` | `POST` | `/api/v1/stores` | `owner` | `owner` | N/A | Multi-store frozen per C4 |
| `stores` | `stores.get_store` | `GET` | `/api/v1/stores/<int:store_id>` | `owner` | `owner` (`_assert_owns_store`) | N/A | Path `store_id` ownership checked |
| `stores` | `stores.update_store` | `PATCH` | `/api/v1/stores/<int:store_id>` | `owner` | `owner` (`_assert_owns_store`) | N/A | Path `store_id` ownership checked |
| `stores` | `stores.delete_store` | `DELETE` | `/api/v1/stores/<int:store_id>` | `owner` | `owner` (`_assert_owns_store`) | N/A | Soft-delete (`is_active=False`) |
| `stores` | `stores.switch_to_store` | `POST` | `/api/v1/stores/<int:store_id>/switch` | `owner` | `owner` (`_assert_owns_store`) | N/A | Alias `/api/v1/stores/switch/<int:store_id>` |
| `stores` | `stores.switch_to_store` | `POST` | `/api/v1/stores/switch/<int:store_id>` | `owner` | `owner` (`_assert_owns_store`) | N/A | Legacy alias |
| `products` | `products.list_products` | `GET` | `/api/v1/products` | `@login_required` | `@tenant_required` | N/A | `P0B-7`: redacts `cost_price` for `helper` |
| `products` | `products.create_product` | `POST` | `/api/v1/products` | `owner` | `owner` + `@tenant_required` | N/A | `P0B-9`: writes opening `STOCK_IN` `InventoryMovement` |
| `products` | `products.update_product` | `PATCH` | `/api/v1/products/<int:product_id>` | `owner` | `owner` + `@tenant_required` | N/A | P2-5 adds `PriceChangeLog` |
| `products` | `products.delete_product` | `DELETE` | `/api/v1/products/<int:product_id>` | `owner` | `owner` + `@tenant_required` | N/A | Soft-delete |
| `products` | `products.get_inventory_stats` | `GET` | `/api/v1/products/stats` | `@login_required` | `@tenant_required` | N/A | Store-scoped stats |
| `products` | `products.search_products` | `GET` | `/api/v1/products/search` | `@login_required` | `@tenant_required` | N/A | `P0B-7`: redacts `cost_price` for `helper` |
| `inventory_csv` | `inventory_csv.preview_csv_import` | `POST` | `/api/v1/products/import/preview` | `owner` | `owner` + 5MB cap + sanitized `400` | N/A | `P0B-7`: rejects non-UTF8/empty CSV with `INVALID_CSV` |
| `inventory_csv` | `inventory_csv.confirm_csv_import` | `POST` | `/api/v1/products/import/confirm` | `owner` | `owner` + `Decimal` | Optional | P0B converts float parse to `Decimal` |
| `inventory` | `inventory.get_inventory` | `GET` | `/api/v1/inventory` | `@login_required` | `@tenant_required` | N/A | Helper allowed |
| `inventory` | `inventory.adjust_inventory` | `PATCH` | `/api/v1/inventory/<int:product_id>` | `owner` | `owner` + `with_for_update` | N/A | P0B adds row lock |
| `inventory` | `inventory.get_inventory_history` | `GET` | `/api/v1/inventory/<int:product_id>/history` | `@login_required` | `@tenant_required` | N/A | Movement ledger history |
| `inventory` | `inventory.stock_in` | `POST` | `/api/v1/inventory/stock-in` | `owner` | `owner` + `@tenant_required` | `X-Idempotency-Key` (`409` conflict) | `P2-1`: Atomic Maal Aaya stock-in, `unit_cost_price`, `PriceChangeLog`, `MarginAlert`, canonical `{success,data,error,meta}` envelope |
| `inventory` | `inventory.stock_in_ocr_draft` | `POST` | `/api/v1/inventory/stock-in/ocr-draft` | `owner` | `owner` + 5MB cap | N/A | `P2-2`: X4 bill OCR `DRAFT`-only (`ENABLE_BILL_OCR=false`) |
| `inventory` | `inventory.log_lost_sale` | `POST` | `/api/v1/inventory/lost-sale` | `owner`, `helper` | `@tenant_required` | Optional `X-Idempotency-Key` | `P2-3`: Nahi Tha lost-sale capture in `Decimal` |
| `inventory` | `inventory.get_adoption_metrics` | `GET` | `/api/v1/inventory/adoption-metrics` | `owner` | `owner` + `@tenant_required` | N/A | `P2-4`: Daily stock-ins, lost-sales, voice adoption pct |
| `customers` | `customers.list_customers` | `GET` | `/api/v1/customers` | `@login_required` | `@tenant_required` | N/A | Store-scoped; emits `X-Total-Outstanding` header |
| `customers` | `customers.create_customer` | `POST` | `/api/v1/customers` | `@login_required` | `@tenant_required` | N/A | Store-scoped |
| `customers` | `customers.get_customer_khata` | `GET` | `/api/v1/customers/<int:customer_id>/khata` | `owner` (`P0B-7`) | `owner` | N/A | `P0B-7`: aligned with `ToolRouter` (`403` helper) |
| `payments` | `payments.record_payment` | `POST` | `/api/v1/payments` | `@login_required` | `@tenant_required` | `X-Idempotency-Key` (`409` conflict) | `P0B-4`: DB `idempotency_keys` replaces RAM cache |
| `billing` | `billing.create_draft_bill` | `POST` | `/api/v1/billing/create` | `@login_required` | `@tenant_required` | N/A | `0-HF`: enforces `Customer.store_id` (`404`); `P1-6`: attaches FIFO `credit_warning` |
| `billing` | `billing.confirm_bill` | `POST` | `/api/v1/billing/confirm` | `@login_required` | `@tenant_required` | `X-Idempotency-Key` (`409` conflict) | `0-HF`: `Customer.store_id` (`404`); `P0B-4/5`: DB `idempotency_keys`, sorted locks, atomic IST seq |
| `billing` | `billing.void_draft_bill` | `DELETE` | `/api/v1/billing/<draft_bill_id>` | `@login_required` | `@tenant_required` | N/A | Store-scoped draft delete |
| `receipts` | `receipts.generate_receipt` | `POST` | `/api/v1/receipts/generate` | `@login_required` | `@tenant_required` | N/A | `0-HF`: adds `Config.TWILIO_*` env attributes |
| `receipts` | `receipts.view_receipt` | `GET` | `/api/v1/receipts/<int:txn_id>/view` | `@login_required` | `@tenant_required` | N/A | HTML receipt view |
| `sales` | `sales.sales_summary` | `GET` | `/api/v1/sales/summary` | `owner` | `owner` + `@tenant_required` | N/A | Store-scoped summary |
| `sales` | `sales.sales_history` | `GET` | `/api/v1/sales/history` | `@login_required` + `owner` | `owner` + `@tenant_required` | N/A | `0-HF`: `@login_required` + `@require_role('owner')` applied |
| `voice` | `voice.transcribe` | `POST` | `/api/v1/voice/transcribe` | `@login_required` | `@tenant_required` + 5MB cap | N/A | `P1-3/5`: passes `filename` & top-50 `vocabulary`, returns `stt_latency_ms` & `stt_provider` |
| `voice` | `voice.process_voice_bill` | `POST` | `/api/v1/voice/process_bill` | `@login_required` | `@tenant_required` | Optional | `P0B-6`: persists `disambiguation_state`; `P1`: returns `credit_warning` & `telemetry` (`llm_provider_used`, `fallback_triggered`, `match_tier`) |
| `voice` | `voice.voice_feedback` | `POST` | `/api/v1/voice/feedback` | `@login_required` | `@tenant_required` | N/A | `0-HF`: checks `chosen_product_id` `Product.store_id` (`404`) |
| `voice` | `voice.text_to_speech` | `POST` | `/api/v1/voice/tts` | `@login_required` | `@tenant_required` | N/A | Sarvam TTS + native fallback |
| `ai` | `ai.understand` | `POST` | `/api/v1/ai/understand` | `@login_required` | `@tenant_required` | N/A | Stateless NLP parse |
| `assistant` | `assistant.query_assistant` | `POST` | `/api/v1/assistant/query` | `@login_required` + `owner` financial | `owner` (financial intents) | N/A | `P0B-7`: restricts sales/profit/udhaar to `owner` (`403`) |
| `alerts` | `alerts.get_dashboard_alerts` | `GET` | `/api/v1/alerts` | `@login_required` | `owner` (udhaar+margin) / `helper` (stock) | N/A | `P0B-7`: redacts `udhaar_alerts` for `helper`; `P1-6`: includes `oldest_unpaid_days`, `avg_repayment_days`, `risk_level`; `P2-1`: includes `margin_alerts` |
| `chat` | `chat.chat_turn` | `POST` | `/api/v1/chat/turn` | `@login_required` | `@tenant_required` | N/A | ToolRouter enforces per-tool role |
| `chat` | `chat.chat_confirm` | `POST` | `/api/v1/chat/confirm` | `@login_required` | `@tenant_required` | `ChatActionLog` + CAS | Executes pending confirm card |
| `chat` | `chat.chat_cancel` | `POST` | `/api/v1/chat/cancel` | `@login_required` | `@tenant_required` | N/A | Cancels pending confirm |
| `chat` | `chat.chat_session` | `GET`, `POST` | `/api/v1/chat/session` | `@login_required` | `@tenant_required` | N/A | Active `ChatSession` |
| `chat` | `chat.chat_history` | `GET` | `/api/v1/chat/history` | `@login_required` | `@tenant_required` | N/A | Turn history |
| `intelligence` | `intelligence.get_data_maturity` | `GET` | `/api/v1/intelligence/data-maturity` | `owner` | `owner` + `@tenant_required` | N/A | `P3-3`: Canonical C6 data maturity tier & DCS |
| `intelligence` | `intelligence.refresh_daily_state` | `POST` | `/api/v1/intelligence/state/refresh` | `owner` | `owner` + `@tenant_required` | `X-Idempotency-Key` | `P3-2`/`P4-3`: Materializes IST `daily_sku_states` & computes velocity/stockout forecasts |
| `intelligence` | `intelligence.get_store_forecasts` | `GET` | `/api/v1/intelligence/forecasts` | `owner` | `owner` + `@tenant_required` | N/A | `P4-3`: Censored demand velocity, days-until-stockout (`?filter=critical|all&page=1`), & C9 accuracy summary |
| `intelligence` | `intelligence.get_morning_briefing` | `GET` | `/api/v1/intelligence/briefing` | `owner` | `owner` + `@tenant_required` | N/A | `P5-4`: Morning Copilot Briefing (`?lang=hi|mr|en|hinglish`), deterministic XAI, `copilot_recommendations`, & <30s TTS audio/fallback |
| `intelligence` | `intelligence.get_accuracy` | `GET` | `/api/v1/intelligence/accuracy` | `owner` | `owner` + `@tenant_required` | N/A | `P7-2`: C9 forecast calibration (`MAE`, `WAPE`, `MASE`, over/under-forecasted SKUs, acceptance stats) |
| `intelligence` | `intelligence.act_on_recommendation` | `POST` | `/api/v1/intelligence/recommendations/<int:rec_id>/action` | `owner` | `owner` + `@tenant_required` | N/A | `P7-3`: Recommendation acceptance tracking (`ACCEPTED`/`MODIFIED`/`DISMISSED`, cross-store `404`) |
| `procurement` | `procurement.list_suppliers` | `GET` | `/api/v1/procurement/suppliers` | `owner` | `owner` + `@tenant_required` | N/A | `P6-1`: Store-scoped active supplier list |
| `procurement` | `procurement.create_supplier` | `POST` | `/api/v1/procurement/suppliers` | `owner` | `owner` + `@tenant_required` | N/A | `P6-1`: Create store supplier |
| `procurement` | `procurement.upsert_supplier_product` | `POST` | `/api/v1/procurement/suppliers/<int:supplier_id>/products` | `owner` | `owner` + `@tenant_required` | N/A | `P6-1`: Link SKU quote/MOQ/pack/lead-time |
| `procurement` | `procurement.run_smart_buy` | `POST` | `/api/v1/procurement/smart-buy` | `owner` | `owner` + `@tenant_required` | N/A | `P6-2`: Budget-constrained Smart Buy plan (`Decimal <= budget`) |
| `procurement` | `procurement.list_orders` | `GET` | `/api/v1/procurement/orders` | `owner` | `owner` + `@tenant_required` | N/A | `P6-4`: List Purchase Orders |
| `procurement` | `procurement.create_order` | `POST` | `/api/v1/procurement/orders` | `owner` | `owner` + `@tenant_required` | `X-Idempotency-Key` | `P6-4`: Create `DRAFT` Purchase Order |
| `procurement` | `procurement.approve_order` | `POST` | `/api/v1/procurement/orders/<int:po_id>/approve` | `owner` | `owner` + `@tenant_required` | `X-Idempotency-Key` | `P6-4`/`P6-5`: `OWNER` PO approval (`DRAFT -> APPROVED`), WhatsApp `wa.me` link & offline ONDC stub |
| `procurement` | `procurement.mark_order_dispatched` | `POST` | `/api/v1/procurement/orders/<int:po_id>/mark-dispatched` | `owner` | `owner` + `@tenant_required` | `X-Idempotency-Key` | `P6-4`: `APPROVED -> DISPATCHED` (`409` if unapproved) |
| `procurement` | `procurement.receive_order` | `POST` | `/api/v1/procurement/orders/<int:po_id>/receive` | `owner` | `owner` + `@tenant_required` | `X-Idempotency-Key` | `P7-1`: Atomic PO receipt -> `StockInService`, `PriceChangeLog`, `MarginAlert`, & EWMA reliability |
| `brain` | `brain.ask_brain_sql` | `POST` | `/api/v1/brain/sql/ask` | `owner` (`BRAIN_ENABLED`) | `owner` + `sarthi_brain_ro` + RLS | N/A | `0-HF`: fixed `routes.py` `Tuple` import; P3 adds `sarthi_brain_ro` |
| `brain` | `brain.get_brain_history` | `GET` | `/api/v1/brain/sql/history` | `owner` (`BRAIN_ENABLED`) | `owner` + `@tenant_required` | N/A | Query log |
| `brain` | `brain.ask_brain_ui` | `GET` | `/brain/ask` | `owner` (`BRAIN_ENABLED`) | `owner` | N/A | HTML Brain console |

---

## 2. Planned Phase 8+ Additions

- None (all Phase 0A–8 planned API endpoints are live under `/api/v1/*`).

