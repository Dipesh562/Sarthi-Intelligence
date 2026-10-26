# Vyapar Saarthi AI — Design System & Frontend Architecture (DESIGN.md)

> **Current Working Condition**: Single-Page Server-Rendered Application ([app/templates/index.html](file:///d:/projectss/Vypaar%20sarthi/app/templates/index.html))  
> **Target Audience**: Indian Kirana & Small Retail Merchants (Multilingual, Non-technical, High-sunlight counters)  
> **Brand Identity**: Warm, trustworthy, voice-first Indian business companion. Devanagari wordmark: **व्यापार सारथी**.

---

## 1. Design Principles & UX Goals

1. **Kirana-First Accessibility**: Clean, high-contrast light theme (`#F7F8FA` page background with pure `#FFFFFF` elevated cards) designed for bright ambient light at retail shop counters.
2. **Zero-Typing Voice Priority**: Large, prominent voice billing action button and microphone interactions with instant Hinglish visual and audio confirmation.
3. **Intuitive Dual Layout**:
   - **Desktop (POS View)**: Fixed 240px navigation sidebar, sticky top header with multi-store switcher, 4 KPI cards, full product tables, and instant billing cart.
   - **Mobile (Counter View)**: Sticky store selector header, quick-action tiles, large voice billing banner, and a persistent 5-tab bottom navigation bar (`Home`, `Inventory`, `Billing FAB`, `Khata`, `Sales History`, `AI Assistant`).
4. **Instant Semantic Recognition**: Predictable color coding across inventory stock levels, payment badges, and transaction alerts.
5. **Multilingual Typography**: Native support for Devanagari script (Hindi/Marathi) alongside English numerals and Indian Rupee (`₹`) formatting.

---

## 2. Color Palette & CSS Variables

The core color system is defined in `:root` of [app/templates/index.html](file:///d:/projectss/Vypaar%20sarthi/app/templates/index.html):

| Token | Value | Semantic Role |
| :--- | :--- | :--- |
| `--primary` | `#1A6FFF` | Primary brand blue, sidebar icons, primary submit buttons, active states |
| `--primary-dark` | `#1558CC` | Hover and active states for primary blue controls |
| `--primary-light`| `#EFF6FF` | Soft blue tint for active navigation items and highlights |
| `--orange` | `#FF6B00` | Signature energy orange, Voice Billing hero banner, microphone action button |
| `--orange-dark` | `#E05A00` | Active/hover state for voice billing buttons |
| `--green` | `#00B96B` | Paid transactions, positive revenue, in-stock inventory indicators |
| `--green-light` | `#DCFCE7` | Background tint for Paid status pills and in-stock badges |
| `--amber` | `#F59E0B` | Pending Udhaar credit, low-stock warnings, clarification alerts |
| `--amber-light` | `#FEF3C7` | Background tint for Pending Khata and low-stock pills |
| `--red` | `#EF4444` | Out-of-stock items, voided transactions, destructive actions |
| `--red-light` | `#FEE2E2` | Background tint for Out-of-Stock and critical alert pills |
| `--bg` | `#F7F8FA` | Neutral soft gray canvas background |
| `--surface` | `#FFFFFF` | Cards, modals, drawers, sidebar, and navbar containers |
| `--surface2` | `#F0F2F6` | Secondary input fill and subtler card containers |
| `--border` | `#E2E8F0` | Dividers, card outlines, table borders, and input borders |
| `--text` | `#111827` | Primary dark headings, body text, and numeric values |
| `--text-secondary`| `#6B7280` | Subtitles, helper text, units, and timestamps |
| `--text-muted` | `#9CA3AF` | Placeholders, inactive state icons |

---

## 3. Typography Hierarchy

- **Headlines & Display**: `'Plus Jakarta Sans'`, sans-serif (Weights: 600, 700, 800)
- **Body & Multilingual Text**: `'Noto Sans'`, sans-serif (Weights: 400, 500, 600)
- **Tabular Data & Numbers**: `'Inter'`, sans-serif (Weights: 400, 500, 600)

### UI Font Weights & Sizing:
- **Dashboard Metric Numbers**: `24px – 28px` / Bold 700 / Tabular Numerals
- **Section Headers**: `20px – 22px` / SemiBold 700
- **Card Titles & Item Names**: `15px – 16px` / SemiBold 600
- **Body & Table Cells**: `13px – 14px` / Regular 400 or Medium 500
- **Badges, Pills & Captions**: `11px – 12px` / Medium 500 or SemiBold 600

---

## 4. Layout Architecture

### A. Desktop Viewport (≥ 992px)
- **Sidebar (`.sidebar`)**: Fixed left position, width `240px`, contains brand logo, store name indicator, and navigation links:
  - 🏠 Dashboard
  - 🎙️ Voice Billing
  - 📦 Inventory
  - 👥 Customers / Khata
  - 🏪 My Stores / Outlets
  - 📜 Sales History
  - 🤖 AI Assistant
- **Header (`.main-header`)**: Displays greeting (`Good morning, Ramesh! 👏`), store selector dropdown with `+ Add Store`, and quick `Refresh` action.
- **Content Area**: Dynamic views switched via `showSection(...)` without full-page reloads.

### B. Mobile Viewport (< 992px)
- **Top Bar**: Sticky store name, outlet switcher dropdown, and sync button.
- **Voice Billing Hero**: Prominent saffron orange card with microphone CTA (*"Start Voice Billing — Speak in Hindi, English, or Marathi"*).
- **Quick Action Grid**: 4 touch-friendly cards (`Add Product`, `Inventory`, `Khata`, `Ask AI`).
- **Bottom Navigation Bar (`.bottom-nav`)**: Fixed at bottom, height `68px`, with 5 touch tabs:
  - `Home` (`#section-dashboard`)
  - `Inventory` (`#section-inventory`)
  - `Billing FAB` (Center elevated orange microphone button for voice billing)
  - `Khata` (`#section-khata`)
  - `History` (`#section-sales`)
  - `AI` (`#section-assistant`)

---

## 5. Key UI Components & Interactions

1. **Dashboard KPI Grid**:
   - **Today's Revenue**: Live aggregate in `₹` with trend indicator.
   - **Bills Today**: Count of confirmed transactions.
   - **Pending Khata**: Outstanding Udhaar sum across all customers.
   - **Low Stock Alerts**: Count of items at or below reorder threshold.
2. **Voice Billing Screen & 3-Checkpoint Flow**:
   - **Dual-Engine Speech Input**: Browser Web Speech API (zero-config local transcription) with server-side Gemini audio transcription fallback.
   - **Real-Time Animated Mic Visualizer**: Animated audio visualizer with distinct pulsing states: *Idle*, *Listening*, *Processing*, *Item Matched*.
   - **Checkpoint 1 (STT Reliability)**: Displays visual error badge (`⚠️ speech error`) and automatically triggers mic restart when transcript confidence is low.
   - **Checkpoint 2 (Clarification Box)**: Displays `#clarification-box` with candidate buttons (`.clarify-btn`) for ambiguous matches and vocalizes options at accelerated **1.25x voice pace**.
   - **Checkpoint 3 (Pre-Checkout Read-Back Modal)**: Opens `#modalReadbackConfirm` showing line-item summary, large total display (`₹total`), and speaks complete bill read-back at **1.25x voice pace** for rapid checkout confirmation.
   - **Live Bill Cart**: Quantity steppers (`+` / `-`), unit price displays, subtotal, and tax/discount calculations.
   - **Payment Toggle**: Single-tap switch between `Cash / Paid` and `Udhaar (Credit)`.
3. **Modals & Drawers**:
   - **Add / Edit Product Modal**: Full form with barcode/SKU, categories, selling price, cost price, and stock levels.
   - **Khata Customer Drawer**: Customer ledger history, statement breakdown, and WhatsApp payment reminder generator.
   - **Pre-Checkout Read-Back Modal**: Dedicated confirmation modal with audible verification and one-click checkout.
   - **Digital Receipt Viewer Modal (`#modalReceiptViewer`)**: Embedded iframe preview of thermal-style invoice (`/api/v1/receipts/<txn_id>/view`), print button, and direct green WhatsApp share button (`wa.me`).
   - **CSV Bulk Import**: 2-step modal with format validation preview before database commit.
4. **AI Assistant (Chotu AI) Action Chatbot Card**:
   - **Unified Always-Active Interface**: Directly integrated in `#section-assistant` with live wake state indicator (`Wake Word Mode` vs `Awake & Listening 🟢`), text input, and microphone button.
   - **Hands-Free Wake Word Mode**: User says *"Hey Chotu"* $\rightarrow$ chimes, triggers green listening badge, and accepts subsequent queries for 8 seconds without wake word repetition.
   - **Direct SQL Quick Chips**: Top horizontally scrollable suggestion chips (*Today's sales?*, *Yesterday's sales?*, *Today's bill count?*, *Top selling product?*, *Low stock items?*, *Customer udhaar?*). Tapping any chip short-circuits directly to parameterized SQLAlchemy queries, bypassing Gemini and returning store metrics in <5ms.
   - **Two-Phase Action Proposals**: Cart additions execute immediately, updating the POS bill cart dynamically. High-impact operations (product price change, manual stock edit, voiding a draft bill) display an interactive proposal card with `Preview`, `Confirm (Apply)`, and `Cancel` actions. Voice confirmation strictly demands *"Hey Chotu haan"* or button tap.
   - **Undo Toast & Action Badges**: Every reversible draft bill modification provides an `Undo` trigger linked to the `draft_bill_undo_logs` stack.
   - **Sarvam AI Audio Feedback with Pace Scaling**: Spoken responses use Sarvam AI's Indian `aayan` voice persona. General replies play at `1.0` pace, while clarification prompts and bill read-backs speak briskly at `1.25` pace. Seamless fallback to browser Web Speech API with dynamic rate scaling.

---

## 6. "Ask Anything" Text-to-SQL Analytics Console (`/brain/ask`)

The dedicated analytics dashboard ([templates/brain/ask.html](file:///d:/projectss/Vypaar%20sarthi/templates/brain/ask.html), [static/brain/brain.css](file:///d:/projectss/Vypaar%20sarthi/static/brain/brain.css), [static/brain/brain.js](file:///d:/projectss/Vypaar%20sarthi/static/brain/brain.js)) features a sleek, high-tech dark theme tailored for store owners:

### A. Dark / Emerald Color System
| Token | Value | Semantic Role |
| :--- | :--- | :--- |
| Canvas Background | `#0f172a` | Deep slate-900 canvas providing low glare during night shifts |
| Card Surface | `#1e293b` | Elevated slate-800 card surfaces with subtle borders (`#334155`) |
| Emerald Accent | `#10b981` | Primary CTA buttons, table headers, success badges, and chart fills |
| Cyan Highlight | `#06b6d4` | KPI cards, time parameters, and query execution metrics |
| Amber Warning | `#f59e0b` | Entity disambiguation chips and warning toasts |
| Rose Destructive | `#f43f5e` | Query error alerts and blocked operation badges |

### B. UI Components & Micro-Interactions
1. **Interactive Query Bar & Voice Pulsing**:
   - Integrated text input with real-time Web Speech API microphone toggle.
   - Microphone activates glowing `@keyframes pulse-ring` animation while listening in Hindi (`hi-IN`), Marathi (`mr-IN`), or English (`en-IN`).
2. **Multilingual Quick Query Chips**:
   - Horizontally scrollable chip row containing pre-tested Kirana analytical questions in Marathi, Hindi, and Hinglish.
3. **Disambiguation Chips**:
   - If an entity is ambiguous (e.g. multiple varieties of Parle-G), the UI renders selectable candidate chips to resolve the ID with zero LLM latency.
4. **Natural Language Summary Card**:
   - High-contrast response card rendering the 1-line local summary with Indian currency formatting (`₹1,23,456.00`).
5. **Interactive Chart.js Visualizer**:
   - Automatically detects data shape and renders emerald gradient line graphs for time-series data or bar charts for product/category rankings.
6. **Data Table & CSV Export**:
   - Scrollable tabular results with right-aligned numeric data, hover row highlights, and one-click `"Export CSV"` button.
7. **SQL Accordion Inspector**:
   - Collapsible developer inspector displaying the exact sanitized SQL query and IST date parameters (`:today`, `:month_start`, etc.) used during execution for full transparency and merchant trust.


