# Vyapar Saarthi AI — Smart Kirana POS & Voice Assistant

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Flask 3.0](https://img.shields.io/badge/framework-Flask%203.0-green.svg)](https://flask.palletsprojects.com/)
[![License: MIT](https://img.shields.io/badge/license-MIT-purple.svg)](LICENSE)
[![Status: Active](https://img.shields.io/badge/status-active-brightgreen.svg)]()

> **Voice-First AI Kirana POS & Smart Inventory Assistant for Indian Micro-Retailers.**

Vyapar Saarthi AI is a lightweight, voice-enabled Point-of-Sale (POS), inventory management, and Khata ledger platform tailored specifically for Indian Kirana store owners. It combines speech-to-text processing, phonetic catalog matching (Hinglish), real-time stock tracking, and automated customer credit management into a simple web application.

---

## 🌟 Key Features

* 🎙️ **Voice-First Billing (3-Checkpoint Pipeline)**:
  - **Checkpoint 1 (STT Reliability)**: Zero audio uploaded in default legacy mode (`VOICE_PIPELINE_MODE=legacy`) using browser Web Speech API with automatic retry prompts on low-confidence transcripts.
  - **Checkpoint 2 (Product Clarification & Learning)**: Real-time phonetic and fuzzy disambiguation with candidate selection chips, voice prompts, and merchant feedback learning (`POST /api/v1/voice/feedback`).
  - **Checkpoint 3 (Pre-Checkout Read-Back Modal)**: Automated spoken read-back of line items and bill total with prompt user confirmation before stock deduction.
* 🧾 **Digital Billing & WhatsApp Receipts**: Instant thermal-style printable invoices and one-click WhatsApp digital bill dispatch (`wa.me`) with structured receipt breakdowns.
* 🧠 **"Ask Anything" Text-to-SQL Engine (Brain)**:
  - **Natural Language Retail Analytics**: Shop owners ask analytical questions by voice or text in Marathi, Hindi, Hinglish, or English (e.g., *"Last 3 days madhe konte products kami vikle?"*, *"Is mahine ka profit kitna hua?"*, *"Kis customer ka sabse zyada udhaar baki hai?"*).
  - **7 Store-Scoped Logical Views**: Strict store isolation via CTEs (`v_sales`, `v_sale_items`, `v_products`, `v_stock_moves`, `v_customers`, `v_khata_entries`, `v_price_changes`) supporting dual dialects (SQLite & PostgreSQL) and automatic Indian Standard Time (IST) parameter calculation.
  - **`sqlglot` AST Security Validator**: Deny-by-default parser blocking all non-SELECT statements, base table queries, user CTEs, and window functions; enforces join limits ($\le$ 5) and clamps row limits ($\le$ 200).
  - **Dual-Dialect Defense-in-Depth Executor**: Enforces `PRAGMA query_only = ON` with guaranteed reset on SQLite, `SET TRANSACTION READ ONLY` on PostgreSQL, and statement execution timeouts.
  - **Privacy by Architecture**: Gemini generates SQL from schema only; query result records are never sent to external LLMs. Summaries are computed 100% locally in Python with Indian currency formatting.
  - **Interactive Analytics UI**: Accessible at `/brain/ask` with Web Speech API voice capture, dynamic Chart.js bar/line graphs, CSV export, and SQL query inspector.
* 📦 **Real-Time Inventory Engine**: Automated stock deduction on bill completion, stock movement audit logging, and low-stock alerts.
* 🏬 **Multi-Store Management**: Register, switch, and delete multiple store outlets with isolated inventories, products, and customer ledgers per store.
* 📕 **Khata Ledger**: Manage customer credit/debit balances with transaction history and settlement tracking.
* 🤖 **Chotu AI — Action Chatbot & Kirana Assistant**:
  - **Instant SQL Queries (<5ms)**: Top store reference options (*Today's sales?*, *Yesterday's sales?*, *Bill count?*, *Top products?*, *Low stock?*, *Customer udhaar?*) execute direct SQL queries with zero LLM hallucination and zero Gemini latency.
  - **Wake Word & Conversational State**: Hands-free voice trigger (*"Hey Chotu"*, *"Chotu"*, *"Saarthi"*, Devanagari *"छोटू"*), 8-second awake listening window, ~700ms post-TTS grace period, and acoustic echo cancellation.
  - **Google Gemini Intelligence**: Custom, open-ended business questions and complex instructions are interpreted by active Gemini models (`gemini-3-flash-preview` / `gemini-3.1-flash-lite`) with token-bucket rate limiting (`GeminiLimiter`).
  - **23 Structured Business Tools**: 9 Read Tools + 14 Write Tools covering cart management, inventory adjustments, price updates, khata ledger entries, and invoice generation.
  - **2-Step Confirmation & Undo Engine**: High-risk operations (stock modification, price change, manual khata debt) require explicit confirmation cards; high-risk voice confirm strictly requires wake phrase (*"Hey Chotu haan"*) or UI button click. Reversible cart edits support multi-step undo via `draft_bill_undo_logs`.
  - **Sarvam AI Text-to-Speech (TTS)**: Authentic Indian accent voice synthesis (`aayan` persona via `bulbul:v4-flash`) with LRU caching, configurable pace (`SARVAM_TTS_PACE`), **1.25x speed pace** for bill read-back and product clarifications, and resilient browser SpeechSynthesis fallback.
* 🔒 **Role-Based Security**: Owner vs. Helper role-based access control (RBAC), session cookie encryption, and multi-tenant store isolation.
* 🧪 **Comprehensive Test Suite**: 263 automated test cases (255 Python pytest cases [141 baseline + 114 Brain suite] + 8 Node.js JavaScript cases) covering text-to-SQL validation, execution safety, golden queries, action chatbot execution, wake grammar, voice pipeline, TTS pace, undo engine, and RBAC enforcement.

---

## 📚 Documentation Index

For in-depth technical details, architecture, and specifications, explore our complete documentation suite:

| Document | Description |
| :--- | :--- |
| 📋 **[PROJECT_OVERVIEW.md](file:///d:/projectss/Vypaar%20sarthi/PROJECT_OVERVIEW.md)** | Core business vision, problem statement, and user personas |
| 🏗️ **[ARCHITECTURE.md](file:///d:/projectss/Vypaar%20sarthi/ARCHITECTURE.md)** | End-to-end system design, voice processing pipeline & data flow |
| 🗄️ **[DATABASE_SCHEMA.md](file:///d:/projectss/Vypaar%20sarthi/DATABASE_SCHEMA.md)** | Complete database model reference, entity relations & indexes |
| 📡 **[API_SPECIFICATION.md](file:///d:/projectss/Vypaar%20sarthi/API_SPECIFICATION.md)** | Complete REST API endpoint documentation with JSON schemas |
| 🎙️ **[AI_AND_VOICE_ENGINE.md](file:///d:/projectss/Vypaar%20sarthi/AI_AND_VOICE_ENGINE.md)** | Voice processing, STT integration, and phonetic matching specs |
| 💻 **[DEVELOPER_GUIDE.md](file:///d:/projectss/Vypaar%20sarthi/DEVELOPER_GUIDE.md)** | Local setup, testing instructions, seed loading, and deployment |
| 🛠️ **[TECH_STACK.md](file:///d:/projectss/Vypaar%20sarthi/TECH_STACK.md)** | Detailed breakdown of every technology, package, and library used |
| 🎨 **[DESIGN.md](file:///d:/projectss/Vypaar%20sarthi/DESIGN.md)** | Frontend design system, typography, color tokens, and responsive layout |
| 🚀 **[DEPLOYMENT_GUIDE.md](file:///d:/projectss/Vypaar%20sarthi/DEPLOYMENT_GUIDE.md)** | Step-by-step production cloud deployment guide (Render.com + Supabase) |

---

## 🚀 Quick Start Guide

### Prerequisites
- **Python 3.10+** installed
- **Git** installed

### 1. Clone & Navigate
```bash
git clone https://github.com/Dipesh562/vyapar-saarthi-ai.git
cd vyapar-saarthi-ai
```

### 2. Set Up Virtual Environment
```bash
python -m venv venv
# On Windows:
.\venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure Environment
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```
*(Optionally configure API keys for Speech-to-Text and AI providers in `.env`)*

### 5. Load Seed Data & Run Server
```bash
# Seed database with initial products & demo store
python seed/load_seed.py

# Run development server
python run.py
```
Open **[http://127.0.0.1:5000](http://127.0.0.1:5000)** in your web browser.

---

## 📁 Project Structure

```
vyapar-saarthi-ai/
├── app/                            # Main Application Package
│   ├── brain/                      # "Ask Anything" Text-to-SQL Engine
│   │   ├── registry.py             # 7 Store-Scoped Logical Views (Dual Dialect)
│   │   ├── validator.py            # sqlglot AST Security Validator
│   │   ├── executor.py             # Dual-Dialect Defense-in-Depth SQL Executor
│   │   ├── generator.py            # Gemini Text-to-SQL + Repair Loop
│   │   ├── summarizer.py           # Multilingual Zero-LLM Python Summarizer
│   │   ├── entity_hints.py         # Pre-LLM Product/Customer Disambiguation
│   │   ├── models.py               # BrainQueryLog Audit Model
│   │   └── routes.py               # REST API & Web UI Routes (/brain/ask)
│   ├── models/                     # SQLAlchemy ORM Models (Product, Store, Customer, etc.)
│   ├── routes/                     # Flask Blueprints (Billing, Inventory, Voice, Chat, etc.)
│   ├── services/                   # Business Logic (Billing, Product Matching, Chotu AI, Sarvam TTS)
│   ├── templates/                  # Frontend Interfaces (index.html, brain/ask.html)
│   └── utils/                      # Helper Decorators & Utilities
├── eval/                           # Golden Evaluation Datasets
│   └── brain_sql_golden.yaml       # 47 Golden Queries (37 Valid + 10 Security Attacks)
├── scripts/                        # Developer & Diagnostic Utilities
│   ├── dev_brain_cli.py            # Interactive Text-to-SQL Terminal Debugger
│   └── eval_brain_sql.py           # Automated Golden SQL Evaluation Harness
├── static/                         # Frontend Assets (brain.css, brain.js, chotu.js)
├── seed/                           # Sample Inventory CSV & Load Scripts
├── tests/                          # 263 Automated Tests (255 Pytest + 8 Node.js)
│   ├── brain/                      # 114 Text-to-SQL Security & Execution Tests
│   └── js/                         # Node.js Controller Tests
├── config.py                       # Application Configuration Settings
├── DEPLOYMENT_GUIDE.md             # Production Cloud Deployment Guide
├── Procfile                        # Gunicorn Production Server Process Spec
├── requirements.txt                # Python Dependencies
├── run.py                          # Server Application Entry Point
└── start.bat                       # One-Click Launch Script (Windows)
```

---

## 🧪 Running Tests & Evaluation
 
Execute all 263 automated test cases and run the Golden SQL Evaluation Harness:

```bash
# Run full Python pytest suite (255 tests: 141 baseline + 114 brain)
pytest

# Run Brain Text-to-SQL test suite only (114 tests)
pytest tests/brain/

# Run Golden Text-to-SQL Evaluation Harness (47 golden test queries)
python scripts/eval_brain_sql.py

# Run Interactive Developer CLI for Text-to-SQL
python scripts/dev_brain_cli.py --interactive

# Run JavaScript Node.js test suite (8 tests)
node --test tests/js/test_chotu_controller.test.js
```

---

## 📄 License

Distributed under the **MIT License**. See `LICENSE` for details.
