# AI_AND_VOICE_ENGINE.md — AI, NLP & Voice Processing Pipeline

> **Ground-truth documentation** — every item here maps directly to running code in the repository.

---

## 1. Multi-Stage Voice Billing Pipeline

```
[Merchant Speaks into Mic / Types Text]
               |
               v
+-----------------------------------+
|   STT Transcription               |
|  (app/services/stt_client.py)     |
|                                   |
|  - Validates audio bytes (>10B)   |
|  - Passes MIME type + language    |
|    hint (hi-IN / mr-IN / en-IN)   |
|  - Calls Gemini Multimodal API    |
|  - Returns: transcript, confidence|
|  - If GEMINI_API_KEY missing:     |
|    returns STT_UNAVAILABLE error  |
+-----------------------------------+
               |
    confidence < 0.60 → reject (LOW_CONFIDENCE_TRANSCRIPTION)
               |
               v
+-----------------------------------+
|  AI Intent & Entity Extraction    |
|(app/services/ai_orchestration.py) |
|                                   |
|  Priority chain:                  |
|   1. Google Gemini API (primary)  |
|   2. Anthropic Claude (fallback)  |
|   3. Regex parser (local fallback)|
|                                   |
|  Classifies intent (create_bill,  |
|  check_stock, business_query)     |
|  Extracts: items[], customer_name,|
|  payment_status, confidence       |
+-----------------------------------+
               |
     +---------+---------+
     |                   |
     v                   v
[Bill Intents]     [Query Intents]
(create_bill)      (check_stock,
     |              business_query)
     |                   |
     v                   v
+---------------+  +------------------+
| Product       |  | Business Asst.   |
| Matching      |  | Query Router     |
| Engine        |  | (local SQL only) |
+---------------+  +------------------+
     |
     +-- Matched → add to matched_items
     |
     +-- Ambiguous → clarifications_needed[]
     |              (VoiceFeedbackService.
     |               build_clarification_speech_text)
     |
     +-- Not found → clarifications_needed[]
               |
               v
+-----------------------------------+
|  MerchantCartSession              |
|  (app/services/cart_session.py)   |
|                                   |
|  - Stores last matched item       |
|  - Stores last customer           |
|  - Resolves "aur do" / "add more" |
|    referential follow-up phrases  |
+-----------------------------------+
               |
               v
+-----------------------------------+
|  BillingEngine.create_draft_bill  |
|  (app/services/billing_engine.py) |
|                                   |
|  - Creates / merges DraftBill     |
|  - Returns subtotal, total,       |
|    line_items, warnings           |
+-----------------------------------+
               |
               v
+-----------------------------------+
|  VoiceFeedbackService.            |
|  build_readback_text(draft_bill)  |
|                                   |
|  Generates Hinglish confirmation: |
|  "Fortune Oil 2 packet aur Tata   |
|   Namak 1kg — Total ₹308."        |
+-----------------------------------+
```

---

## 2. Speech-to-Text (STT) — `STTClient`

**File**: [app/services/stt_client.py](file:///d:/projectss/Vypaar%20sarthi/app/services/stt_client.py)

**Provider**: Google Gemini Multimodal Audio API (`google-genai` SDK).  
**Models tried in order**: `gemini-2.0-flash` → `gemini-1.5-flash`.

**What it does**:
- Accepts raw audio bytes (WAV, WebM, MP3, OGG, M4A) and a language hint.
- Sends the audio as a `types.Part` directly to Gemini's multimodal endpoint.
- Returns a structured JSON transcript, confidence score, and detected language.

**Graceful Degradation**:
- If `GEMINI_API_KEY` is not set (or starts with `'mock'`), returns `{"error": "STT_UNAVAILABLE"}`.
- Development and testing bypass STT entirely via the `transcript_text` form field on `/api/v1/voice/transcribe`.

**Confidence threshold**: Transcripts with `confidence < 0.60` are rejected at the route level and trigger a retry prompt.

**Supported audio MIME types**:
| Extension | MIME Type |
| :--- | :--- |
| `.wav` | `audio/wav` (default) |
| `.webm` | `audio/webm` |
| `.mp3` | `audio/mp3` |
| `.ogg` | `audio/ogg` |
| `.m4a` | `audio/m4a` |

---

## 3. AI Intent & Entity Extraction — `AIOrchestrationService`

**File**: [app/services/ai_orchestration.py](file:///d:/projectss/Vypaar%20sarthi/app/services/ai_orchestration.py)

The service converts a free-form spoken transcript into structured JSON using a **three-tier fallback chain**:

### Tier 1: Google Gemini (Primary for Chotu Assistant)
Tries active, high-speed Gemini models in order:
```python
['gemini-3-flash-preview', 'gemini-3.1-flash-lite', 'gemini-flash-latest', 'gemini-3.8-flash']
```
Skipped if `GEMINI_API_KEY` is missing or starts with `'mock'`.

> [!NOTE]
> **Model Deprecation Note**: Google AI Studio officially retired the `gemini-2.5-flash` generation for newly generated API keys (returning `404 NOT_FOUND`). The system utilizes the current `gemini-3-flash-preview` and `gemini-3.1-flash-lite` models to eliminate fallback latency.

### Tier 2: Anthropic Claude (Fallback)
Model: `claude-3-5-sonnet-20241022`.  
Only called if Gemini fails or is unavailable.  
Skipped if `ANTHROPIC_API_KEY` is missing or starts with `'mock'`.

### Tier 3: Regex Fallback Parser (Pure Local Engine)
A deterministic, zero-cost local parser. Handles the most common kirana order patterns using:
- Hinglish number normalization (`"do"` → `2`, `"aadha"` → `0.5`)
- Item chunk splitting on `","`, `"aur"`, `"and"`
- `quantity + unit + product_name` regex pattern matching

### Pipeline Modes
Controlled by `VOICE_PIPELINE_MODE` environment variable (default: `legacy`):

| Mode | Voice Billing Behavior |
| :--- | :--- |
| **`legacy` (Default)** | **Pure Local Regex Fallback**: Zero Gemini API calls for billing; uses browser Web Speech API + local regex for instant (<2ms) parsing. |
| **`ai_first`** | Preprocess → Gemini → Claude → Regex fallback (optional cloud AI mode). |

### JSON Output Schema
```json
{
  "intent": "create_bill",
  "items": [
    { "raw_text": "Fortune Oil", "quantity": 2, "unit": "packet", "is_reference": false }
  ],
  "customer_name": "Ramesh",
  "payment_status": "udhaar",
  "confidence": 0.97,
  "needs_clarification": false
}
```

---

## 4. 4-Tier Product Matching Engine

**File**: [app/services/product_matching.py](file:///d:/projectss/Vypaar%20sarthi/app/services/product_matching.py)

When a `raw_text` item token is received, four tiers are applied in sequence:

### Tier 1: Exact Barcode / SKU Lookup
Queries `Product.barcode` and `Product.sku` for exact string match. O(1) indexed lookup.

### Tier 2: Product Synonym Table Lookup
Queries `ProductSynonym.term` against the store's synonym index:
```sql
SELECT maps_to_product_id FROM product_synonyms
WHERE store_id = :store_id AND term = :normalized_input
ORDER BY evidence_count DESC;
```
Synonyms are ranked by `evidence_count` — terms confirmed by merchants more times rank higher.

### Tier 3: Phonetic Normalization & Transliteration
The engine normalizes common Hindi/Hinglish lexical variants before matching:

| Spoken Term | Normalized To |
| :--- | :--- |
| `"Tel"`, `"Tael"` | `"oil"` |
| `"Cheeni"`, `"Shakkar"` | `"sugar"` |
| `"Namak"` | `"salt"` |
| `"Atta"`, `"Gehu"` | `"flour"` |
| `"Sabun"` | `"soap"` |
| `"Doodh"` | `"milk"` |

Product names are run through `Product.normalize_product_name()`:
```python
# normalize_product_name() process:
# 1. unidecode(raw_name)           — converts Unicode to ASCII
# 2. .lower().replace('-', ' ')   — lowercases, hyphens → spaces
# 3. re.sub(r'[^\w\s]', '', ...)  — strips punctuation
# 4. re.sub(r'\s+', ' ', ...).strip() — collapses whitespace
```

### Tier 4: RapidFuzz Token Similarity Scoring
Compares the normalized input token against all `product.normalized_name` values in the store using RapidFuzz:

| Score Range | Action |
| :--- | :--- |
| **≥ 85%** | **Auto-match** — product added to `matched_items` immediately |
| **60% – 84%** | **Needs clarification** — top candidates returned, merchant asked to choose |
| **< 60%** | **Not found** — error returned; merchant must re-speak or search manually |

---

## 5. Referential Follow-Up Resolution (`MerchantCartSession`)

**File**: [app/services/cart_session.py](file:///d:/projectss/Vypaar%20sarthi/app/services/cart_session.py)

Merchants frequently say phrases like:
- *"Aur do"* (add 2 more of the same)
- *"2 more"*
- *"Add more"*

The system detects these via `item.get('is_reference')` or by matching a fixed phrase list, then resolves to the **last matched product** stored in the in-memory session:
```python
last_item_ref = MerchantCartSession.resolve_reference(current_user.store_id, "item")
if last_item_ref:
    raw_text = last_item_ref.get('raw_text') or last_item_ref.get('name')
```

**Session structure** (per store_id):
- `cart` — list of current matched items
- `last_referenced_item` — last product spoken (for *"aur do"* resolution)
- `last_referenced_customer` — last customer spoken (for udhaar context)
- `last_active` — UTC timestamp for 15-minute inactivity timeout

---

## 6. Merchant Feedback Learning Loop

When a product was ambiguous and the merchant picks the correct one:

1. `POST /api/v1/voice/feedback` is called with `spoken_text` + `chosen_product_id`.
2. `ProductMatchingEngine.record_merchant_correction()` upserts a `ProductSynonym`:
   - If the term already exists for this product: increments `evidence_count` and updates `last_confirmed_at`.
   - If new: creates a new `ProductSynonym` with `is_auto_learned=True`.
3. On the next use of that term, Tier 2 finds it with higher `evidence_count` → auto-matched directly.

This creates a **self-improving feedback loop** where the system becomes more accurate over time per store.

---

## 7. Intent Classification Reference

| Intent | Example Phrase | System Action |
| :--- | :--- | :--- |
| `create_bill` | *"Do packet Maggi aur ek tel"* | Match products → create/update DraftBill |
| `check_stock` | *"Kitna Fortune Oil bacha hai?"* | Routes to `BusinessAssistantQueryRouter` → local SQL stock query |
| `business_query` | *"Aaj ka total sale?"* | Routes to `BusinessAssistantQueryRouter` → local SQL summary |

> **Note**: The `remove_item` intent may be extracted by the AI, but the current `/api/v1/voice/process_bill` handler only acts on `create_bill` intents. `check_stock` and `business_query` return a redirect message to the Assistant tab.

---

## 8. Business Assistant Query Router — `BusinessAssistantQueryRouter`

**File**: [app/services/query_router.py](file:///d:/projectss/Vypaar%20sarthi/app/services/query_router.py)

The `BusinessAssistantQueryRouter` answers sales and store operations questions entirely via **local SQLAlchemy queries** — no external LLM API calls are made for arithmetic or figures. This guarantees **zero numerical hallucinations**: all counts, totals, averages, and rankings are calculated deterministically by SQL.

### Multilingual Support & Language Resolution
The engine resolves responses strictly into the merchant's chosen language (**Marathi `mr`**, **Hindi `hi`**, or **English `en`**):
1. **Explicit Request Parameter**: Passed from the UI language toggle (`mr-IN`, `hi-IN`, `en-IN`).
2. **Natural Language Query Markers**: Marathi keywords (e.g. *kiti, zali, aahe, vikla, vikli, konta, saglyat, banle, aajchi, kalchi*) or English indicators.
3. **Database Store Preference**: Defaults to `Store.language_pref`.

### Supported Query Types & SQL Aggregations

| Query Intent / Metric | Spoken Examples (MR / HI / EN) | SQL Operation | Example Response (Marathi / Hindi) |
| :--- | :--- | :--- | :--- |
| **Today's Sales** (`sales_today`) | *"Aaj kiti sale zali?"*<br>*"Aaj ka total sale kitna hua?"*<br>*"How much did I sell today?"* | `SUM(Transaction.total)`, `COUNT(txn_id)` filtered to today (IST) | **MR**: *"आज तुमच्या दुकानात एकूण ₹308.00 ची विक्री झाली आहे (2 बिल्स)."*<br>**HI**: *"आज आपकी दुकान पर कुल ₹308.00 की बिक्री हुई है (2 बिल्स)."* |
| **Yesterday's Sales** (`sales_yesterday`) | *"Kal kiti sales zali?"*<br>*"Kal kitna sale hua?"* | `SUM(Transaction.total)`, `COUNT(txn_id)` filtered to yesterday | **MR**: *"काल तुमच्या दुकानात एकूण ₹140.00 ची विक्री झाली होती (1 बिल्स)."*<br>**HI**: *"कल आपकी दुकान पर कुल ₹140.00 की बिक्री हुई थी (1 बिल्स)."* |
| **Last 7 Days' Sales** (`sales_last_7_days`) | *"Ya week madhe kiti sale zali?"*<br>*"Last 7 days madhe kiti sale zali?"*<br>*"Is hafte ka sale?"* | `SUM(Transaction.total)` where `created_at >= now - 7 days` | **MR**: *"मागील ७ दिवसांत तुमच्या दुकानात एकूण ₹476.00 ची विक्री झाली आहे (4 बिल्स)."* |
| **Month's Sales** (`sales_this_month`) | *"Ya mahinyat kiti sale zali?"*<br>*"Is month kitna business hua?"* | `SUM(Transaction.total)` where `created_at >= 1st of month` | **MR**: *"या महिन्यात तुमच्या दुकानात एकूण ₹476.00 ची विक्री झाली आहे (4 बिल्स)."* |
| **Number of Bills** (`bill_count`) | *"Aaj kiti bills banle?"*<br>*"Aaj kitne bill bane?"*<br>*"How many bills today?"* | `COUNT(Transaction.txn_id)` filtered to today | **MR**: *"आज तुमच्या दुकानात एकूण 2 बिल्स बनले आहेत (एकूण विक्री ₹308.00)."* |
| **Average Bill Value** (`average_bill`) | *"Aajcha average bill kiti aahe?"*<br>*"Average bill kitna hai?"*<br>*"What is today's average bill?"* | `SUM(total) / COUNT(txn_id)` filtered to today | **MR**: *"आजचे सरासरी बिल मूल्य (Average Bill) ₹154.00 आहे (एकूण 2 बिल्स)."* |
| **Best-Selling Product** (`top_selling_product`) | *"Sagleat jast konta product vikla?"*<br>*"Aaj konta product saglyat jast vikla?"*<br>*"Sabse jyada kya bika?"* | Group by `product_id` across `TransactionItem`, order by `SUM(quantity)` desc limit 1 | **MR**: *"एकूण सर्वात जास्त विकले गेलेले प्रॉडक्ट 'Maggi 2-Minute Noodles' आहे (10 packet, एकूण ₹140.00)."* |
| **Specific Product Sales** (`product_sales`) | *"Maggi kiti vikli?"*<br>*"Fortune oil kitna bika?"*<br>*"Last 7 days madhye Maggi kiti vikli?"* | Matches product via `ProductMatchingEngine` → `SUM(quantity)`, `SUM(line_total)` | **MR**: *"एकूण 'Maggi 2-Minute Noodles' चे एकूण 10 packet विकले गेले (एकूण विक्री ₹140.00)."* |
| **Low Stock Check** (`low_stock_alert`) | *"Low stock items"*, *"Kam stock"* | Filters active products where `is_low_stock = True` | **MR**: *"तुमच्याकडे हे प्रॉडक्ट्स कमी स्टॉकमध्ये आहेत: Tata Salt (2 packet)."* |
| **Customer Udhaar** (`udhaar_summary`) | *"Udhaar kitna hai?"*, *"Khata balance"* | Sum of positive balances via `KhataEngine` per customer | **MR**: *"दुकानाचे एकूण बाकी उधारी: Suresh: ₹150.00."* |

### Error Handling & Edge Cases
- **Product Not Found**: Returns clear feedback in the merchant's language (*"तुमच्या दुकानात 'X' हे प्रॉडक्ट सापडले नाही."* / *"आपकी दुकान में 'X' प्रोडक्ट नहीं मिला."*).
- **No Sales Recorded**: Graceful zero-state response (*"आज अद्याप कोणतीही विक्री झालेली नाही."*).
- **Unsupported Questions**: Helpful suggestion prompt in the active language guiding the shopkeeper to valid sales and inventory queries.
- **Frontend Voice & TTS**: The Assistant UI supports microphone input via the Web Speech API and automatically reads aloud responses using **Sarvam AI TTS (Aayan voice)** with natural Hindi/Marathi/English prosody and offline browser fallback (`speakText()`).

---

## 8B. Text-to-Speech (TTS) Engine — Sarvam AI (`aayan` Voice & Pace Scaling)

**Files**:
- [app/services/sarvam_tts_client.py](file:///d:/projectss/Vypaar%20sarthi/app/services/sarvam_tts_client.py)
- [app/routes/voice.py](file:///d:/projectss/Vypaar%20sarthi/app/routes/voice.py)
- [app/templates/index.html](file:///d:/projectss/Vypaar%20sarthi/app/templates/index.html) (`speakText()`, `speakTextNative()`)

### Architecture & Pipeline
1. **Endpoint**: `POST /api/v1/voice/tts`
   - Accepts `{ text, language_code, speaker, model, pace }`.
   - Defaults: `model: "bulbul:v4-flash"`, `speaker: "aayan"` (friendly, fast, expressive Indian male voice), `pace: 1.0` (or `SARVAM_TTS_PACE`).
2. **Text Preprocessing**:
   - Cleans markdown bold/italics/backticks (`*`, `_`, `#`, `~`, `` ` ``), links, and emojis.
   - Converts Indian currency symbols to spoken words (`₹ 290` → `290 rupees`).
   - Truncates queries exceeding Sarvam's 2500 character limit.
   - Maps language code to BCP-47 (`hi-IN`, `mr-IN`, `en-IN`, etc.).
3. **In-Memory LRU Audio Cache**:
   - Cache key includes `(cleaned_text, target_lang, target_speaker, target_model, round(target_pace, 2))`.
   - Serves frequently repeated phrases (*"Haan sir!"*, *"Cancel kar diya."*, confirmation prompts) with zero external API latency.
4. **Voice Pace Acceleration (`pace = 1.25`)**:
   To minimize counter transaction friction, specific workflows speak at **1.25x speed**:
   - **Pre-Checkout Bill Read-Back Modal (Checkpoint 3)**: Spoken summary of item names, quantities, and total amount executes at `1.25` pace (`speakText(readbackText, null, 1.25)`).
   - **Product Clarification Prompts (Checkpoint 2)**: Candidate product options are read aloud quickly at `1.25` pace (`speakText(speechText, null, 1.25)`).
   - **Assistant Clarification Queries**: Chat responses with status `needs_clarification` call `ctrl.speak(clarifyText, 1.25)`.
   - **Mixed Confirmation Clarification**: Ambiguous verbal confirms trigger *"Haan ya Nahi?"* spoken at `1.25` pace.
   - Standard conversational responses continue speaking at natural baseline speed (`1.0`).
5. **Resilient Dual-Tier Playback & Fallback Scaling**:
   - **Tier 1 (Sarvam AI)**: Server returns Base64 MP3 stream generated at the specified `pace`. The browser plays it via an HTML5 `Audio` element.
   - **Tier 2 (Browser Web Speech API Fallback)**: If offline, key is missing, or autoplay is blocked, `speakTextNative(text, callback, pace)` activates:
     ```javascript
     const safePace = (typeof pace === 'number' && !isNaN(pace) && pace > 0) ? pace : 1.0;
     utterance.rate = Math.min(Math.max(0.5, 0.95 * safePace), 2.0);
     ```
     At `pace = 1.25`, the browser `SpeechSynthesisUtterance.rate` scales proportionally to `~1.19x`.
   - **Cancellation Sync**: `stopAllAudioPlayback()` coordinates simultaneous pause and reset of active Sarvam HTML5 audio and browser speech synthesis.

---

## 9. Chotu AI Action Chatbot & Hybrid Execution Architecture

**Files**:
- [app/routes/chat.py](file:///d:/projectss/Vypaar%20sarthi/app/routes/chat.py)
- [static/js/chotu.js](file:///d:/projectss/Vypaar%20sarthi/static/js/chotu.js) (`ChotuController`, `stripWakePhrase`, `parseConfirmIntent`)
- [app/services/chat_fast_matcher.py](file:///d:/projectss/Vypaar%20sarthi/app/services/chat_fast_matcher.py)
- [app/services/chat_gemini_client.py](file:///d:/projectss/Vypaar%20sarthi/app/services/chat_gemini_client.py)
- [app/services/gemini_limiter.py](file:///d:/projectss/Vypaar%20sarthi/app/services/gemini_limiter.py)
- [app/services/chat_disambiguation.py](file:///d:/projectss/Vypaar%20sarthi/app/services/chat_disambiguation.py)
- [app/services/chat_tools.py](file:///d:/projectss/Vypaar%20sarthi/app/services/chat_tools.py)

The Assistant operates on a **Hybrid Intelligence Architecture**:

### A. Wake Word & Conversational State Machine (`ChotuController`)
The browser frontend runs an autonomous state machine in `static/js/chotu.js`:
1. **Wake Phrase Grammar**:
   - **Single-Word Aliases**: Standalone exact matches (`chotu`, `chhotu`, `choto`, `saarthi`, `छोटू`, `छोटो`, `सारथी`).
   - **Prefixed Forms**: Prefix (`hey`, `ok`, `okay`, `hello`, `hi`, `हे`, `ओके`, `हेलो`, `हाय`) + core alias within Levenshtein distance $\le 1$ (*"Hey Chotu"*, *"Ok Saarthi"*).
2. **Awake State & Chime**:
   - User says *"Hey Chotu"* alone $\rightarrow$ plays an audio chime, speaks *"Haan sir!"*, updates UI badge to `Awake & Listening`, and opens an **8-second awake window**.
   - Subsequent command spoken during the awake window (e.g. *"2 doodh add karo"*) executes immediately without requiring the wake phrase again.
3. **Acoustic Echo Cancellation & Post-TTS Grace Period**:
   - Ignores incoming transcripts arriving within **700ms** of bot speech completion to prevent hearing speaker tail audio.
   - Compares transcript against `lastBotSpeech` to filter out acoustic echo reflections.
4. **High-Risk Confirmation Guard**:
   - Reversible cart actions execute immediately.
   - For high-risk operations (stock modification, price change, manual khata debt), the controller rejects bare *"haan"* / *"yes"* voice inputs to prevent false triggers from ambient counter chatter.
   - High-risk operations strictly require the merchant to say *"Hey Chotu haan"* or tap the UI confirmation button.

### B. Instant SQL Short-Circuit (<5ms Latency, Zero Gemini Calls)
Top reference chips (*Today's sales?*, *Yesterday's sales?*, *Today's bill count?*, *Top selling product?*, *Low stock items?*, *Customer udhaar?*) and common store queries are resolved locally:
1. **Frontend Direct SQL Mapping**: Clicking suggestion chips attaches structured tool actions directly to `/api/v1/chat/turn`.
2. **Backend Fast Regex Matcher (`chat_fast_matcher.py`)**: Spoken or typed variants (*"aaj ki sale"*, *"kal ki sale"*, *"low stock"*, *"sugar ka stock"*, *"rahul ka udhaar"*, *"clear cart"*, *"undo"*) are matched via sub-millisecond regex.
3. **Execution**: Routes directly to `ToolRouter` and executes SQL queries on `transactions`, `inventory`, `products`, and `customers`. **Gemini is 100% bypassed**, returning live store figures in under 5 milliseconds.

### C. Google Gemini Intelligence (General & Custom Queries)
Any utterance outside the standard store reference queries (e.g. business advice, customer messages, pricing strategy, general conversation):
- Handled by `interpret_turn_with_gemini` using `gemini-3-flash-preview` (fallback: `gemini-3.1-flash-lite`).
- Protected by `GeminiLimiter`: Token bucket enforcing daily (`GEMINI_DAILY_LIMIT=1500`) and per-minute (`GEMINI_RPM_LIMIT=15`) caps with exponential backoff and jitter.
- Strict Privacy by Architecture: No customer balances, customer phone numbers, or inventory dumps are sent in the Gemini prompt.

### D. 23 Business Tools & Two-Phase Execution
- **9 Read Tools**: Stock query, sales summary, profit calculation, low stock scan, khata balance, cart summary, last bill, top products, udhaar customer list.
- **14 Write Tools**: Add item, update quantity, remove item, clear cart, undo cart edit, confirm bill, set bill mode, manage stock, set price, manage khata, send receipt, add product, add customer.
- **Two-Phase Action Processing**:
  - *Phase 1*: Immediate reversible cart edits execute immediately.
  - *Phase 2*: High-risk actions (stock modification, price change, manual khata credit) generate a confirmation proposal card requiring explicit button tap or voice confirmation.
  - *Undo Engine*: Cart modifications record reverse operations in `draft_bill_undo_logs` for instant multi-step rollback.

---

## 10. "Ask Anything" Text-to-SQL Analytics Engine (Brain)

**Files**:
- [app/brain/registry.py](file:///d:/projectss/Vypaar%20sarthi/app/brain/registry.py)
- [app/brain/validator.py](file:///d:/projectss/Vypaar%20sarthi/app/brain/validator.py)
- [app/brain/executor.py](file:///d:/projectss/Vypaar%20sarthi/app/brain/executor.py)
- [app/brain/generator.py](file:///d:/projectss/Vypaar%20sarthi/app/brain/generator.py)
- [app/brain/summarizer.py](file:///d:/projectss/Vypaar%20sarthi/app/brain/summarizer.py)
- [app/brain/entity_hints.py](file:///d:/projectss/Vypaar%20sarthi/app/brain/entity_hints.py)
- [app/brain/models.py](file:///d:/projectss/Vypaar%20sarthi/app/brain/models.py)
- [app/brain/routes.py](file:///d:/projectss/Vypaar%20sarthi/app/brain/routes.py)
- [scripts/dev_brain_cli.py](file:///d:/projectss/Vypaar%20sarthi/scripts/dev_brain_cli.py)
- [scripts/eval_brain_sql.py](file:///d:/projectss/Vypaar%20sarthi/scripts/eval_brain_sql.py)
- [eval/brain_sql_golden.yaml](file:///d:/projectss/Vypaar%20sarthi/eval/brain_sql_golden.yaml)

### A. Privacy by Architecture
A core design tenet of the Brain Engine is that **merchants' database records are never sent to external AI providers**:
1. **Schema-Only Generation**: Gemini receives only the high-level schema of 7 logical views and the merchant's question. It never receives database row dumps, customer phone numbers, credit balances, or inventory records.
2. **Local Natural Language Summaries**: SQL query execution runs locally on the shop's SQLite or PostgreSQL database. Result sets are translated into conversational Marathi, Hindi, Hinglish, or English summaries 100% locally in Python via `BrainSummarizer`.

### B. Pre-LLM Entity Hints Resolution (`EntityHintsEngine`)
Before contacting the LLM, the merchant's question is parsed to extract specific product or customer mentions:
- Filters out retail query stopwords (`QUERY_STOPWORDS`: *sale, profit, udhaar, baki, sabse, zyada, kami, aaj, kal, gelya, pichle, grahak, mal*).
- Fuzzy matches remaining tokens against the store's active catalog and customer directory via RapidFuzz.
- **Disambiguation Short-Circuit**: If multiple matches are found (e.g. *"Parle-G 50g"* vs *"Parle-G 250g"*), the engine returns candidate chips directly to the merchant without making any Gemini API calls (0 tokens consumed).
- **Exact Match Hinting**: If an unambiguous entity is detected, its ID is bound as a parameter (`:product_id_hint` or `:customer_id_hint`) and included in the generator prompt.

### C. Text-to-SQL Generation & Max-1 Repair Loop (`BrainSQLGenerator`)
1. **Generation (LLM Call 1)**: System prompt defines the 7 logical views, IST time parameters, and critical constraints (raw SQL output only, no CTEs, no window functions, read-only SELECT).
2. **Validation**: Output SQL is cleaned of markdown backticks and passed to `SQLValidator`.
3. **Repair Retry (LLM Call 2, Max 1)**: If the query fails AST validation (e.g. unknown column, disallowed function, CTE used), the validator error message is appended to the prompt for a single repair attempt. If the second attempt fails, the engine aborts with `SQL_GENERATION_FAILED`. This strictly adheres to free-tier rate limits (max 2 LLM calls per turn).

### D. `sqlglot` AST Security Validator (`SQLValidator`)
Implements a strict deny-by-default AST security gate:
- **Statement Guard**: Inspects all statements in the AST; only `exp.Select` and `exp.Union` are permitted. Blocks `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `ATTACH`, `PRAGMA`.
- **View Whitelist**: Queries can ONLY reference the 7 logical views: `v_sales`, `v_sale_items`, `v_products`, `v_stock_moves`, `v_customers`, `v_khata_entries`, `v_price_changes`. All base tables (`users`, `stores`, `transactions`) and system tables (`sqlite_master`, `pg_catalog`) are blocked.
- **Function Whitelist**: Only deterministic analytical functions are permitted: `SUM`, `COUNT`, `AVG`, `MIN`, `MAX`, `ROUND`, `COALESCE`, `ABS`, `LOWER`, `UPPER`, `TRIM`. Window functions (`OVER`), sleep functions (`pg_sleep`), and arbitrary system calls are blocked.
- **Structural Constraints**: User-defined `WITH` clauses (CTEs) are rejected because the system injects its own CTE isolation wrapper. Maximum 5 `JOIN` operations allowed.
- **Length & Row Clamping**: Query string must not exceed 2000 characters. Injects or clamps `LIMIT` to $\le 200$.

### E. Dual-Dialect Defense-in-Depth Executor (`SQLExecutor`)
Executes validated SQL against the database with layered safety:
1. **CTE Scoping**: Wraps the query with CTEs defining the 7 logical views, where each view is hardcoded with `WHERE store_id = :active_store_id`.
2. **IST Time Parameters**: Injects computed Indian Standard Time date strings: `:today`, `:yesterday`, `:week_start`, `:month_start`, `:last_month_start`, `:last_month_end`, `:days_ago_7`, `:days_ago_30`, `:year_start`.
3. **Read-Only Transaction Isolation**:
   - SQLite: Runs `PRAGMA query_only = ON;` before query execution, and guarantees `PRAGMA query_only = OFF;` in a `finally` block before returning the connection to the pool.
   - PostgreSQL: Executes within `SET TRANSACTION READ ONLY;`.
4. **Execution Timeout**: Uses SQLite progress handlers and connection timeouts to interrupt runaway queries exceeding 3000ms.
5. **Type Inference & Decimal Formatting**: All `Decimal` objects are converted to clean strings or floats, and column types are classified into `currency`, `number`, `date`, or `text` for chart rendering.

### F. Golden Dataset & Evaluation Harness
- **Golden Benchmark** (`eval/brain_sql_golden.yaml`): 47 structured test questions covering 8 business domains (sales, profit, products, udhaar, inventory, day-of-week, peak hours, price changes) and 10 malicious SQL injection attacks.
- **Evaluation Results** (`scripts/eval_brain_sql.py`):
  - Security Attacks Blocked: **10/10 (100.0%)**
  - Valid Queries Executed: **37/37 (100.0%)**
  - Average Latency: **0.9ms**
  - Automated Evaluation Result: **100% PASS**

