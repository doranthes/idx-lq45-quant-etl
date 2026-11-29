# IDX LQ45 Quantitative Market Data ETL Pipeline

![Python](https://img.shields.io/badge/Python-3.12-blue?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon%20Serverless-336791?logo=postgresql&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/CI%2FCD-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)
![Pytest](https://img.shields.io/badge/QA%20Gate-pytest%203%2F3%20passed-brightgreen?logo=pytest&logoColor=white)

An automated, cloud-native **Python ETL pipeline** engineered to ingest, validate, and store daily historical OHLCV and core fundamental data for Indonesia Stock Exchange (IDX) equities—covering the **LQ45 index**, **IHSG (`^JKSE`)** benchmark, and custom swing watchlists—into **Neon Serverless PostgreSQL**.

---

## System Architecture

```text
Yahoo Finance (yfinance)
        │  (Batched Extraction + Retry)
        ▼
Python Transform & 3-Layer QA Gate
  ├─ Layer 1: Schema, Null PK & Duplicate Check
  ├─ Layer 2: Financial Logic (Low <= Open/Close <= High, Price > 0, Volume >= 0)
  └─ Layer 3: IDX ARA/ARB Anomaly Detection (> ±35% daily move) & Safe ffill (max 3d)
        │  (Idempotent UPSERT via SQLAlchemy + psycopg2)
        ▼
Neon Serverless PostgreSQL (6-Table Relational Schema + Audit Trail)
        ▲
        │  (Scheduled Mon–Fri at 17:00 WIB / 10:00 UTC)
GitHub Actions CI/CD (Automated pytest QA Gate + Daily Execution)
```

---

## Key Engineering Features

* **Config-Driven Multi-Universe Architecture (`config/universes.yaml`):** Scale seamlessly from LQ45 to IDX80 or personal swing watchlists by editing YAML—zero Python code changes required.
* **Smart Auto-Backfill:** Automatically detects newly added tickers in `universes.yaml` that lack historical records in Neon and triggers a 3-year backfill, while running a 5-day self-healing incremental load for existing tickers.
* **Zero Look-Ahead Bias Imputation:** Partial missing prices are forward-filled (`ffill`) up to a maximum of 3 trading days and explicitly flagged (`is_imputed = TRUE`); backward-fill (`bfill`) is strictly prohibited.
* **Idempotent Upserts & Full Observability:** Uses PostgreSQL `ON CONFLICT DO UPDATE` to guarantee duplicate-free reruns, with every execution logged to `etl_audit_logs`.
* **Automated CI/CD QA Gate:** Runs `pytest` unit tests (validating OHLC quarantine logic and ±35% ARA/ARB anomaly flags) before every scheduled cloud ingestion.

---

## Database Schema (Neon PostgreSQL)

| Table | Type | Description |
| :--- | :--- | :--- |
| `dim_tickers` | Dimension | Master equity metadata (`ticker`, `company_name`, `sector`, `is_benchmark`) |
| `dim_universes` | Dimension | Universe definitions (`benchmark`, `lq45`, `my_swing_watchlist`, `idx80_expansion`) |
| `map_ticker_universe` | Bridge | Many-to-many mapping between tickers and active universes |
| `fact_daily_ohlcv` | Fact | Daily OHLCV time-series with composite PK `(ticker, trade_date)`, `is_imputed`, and `has_anomaly` flags |
| `fact_fundamentals` | Fact | Point-in-time core valuation & profitability snapshots (Market Cap, P/E, P/B, ROE, D/E, Dividend Yield) |
| `etl_audit_logs` | Audit | Pipeline observability: run mode, tickers expected/loaded, rows upserted, anomalies, QA status, and latency |

---

## Production Verification Snapshot

Verified against live **Neon Serverless PostgreSQL** and **GitHub Actions**:

| Run Mode | Trigger | Tickers Loaded | Rows Upserted | Imputed | Anomalies | QA Passed | Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `BACKFILL` (3Y) | Local CLI | 48 / 48 | 34,080 | 0 | 0 | `TRUE` | `SUCCESS` |
| `DAILY` (5D Lookback) | GitHub Actions | 48 / 48 | 192 | 0 | 0 | `TRUE` | `SUCCESS` |

---

## Project Structure

```text
idx-lq45-quant-etl/
├── .github/workflows/
│   └── daily_etl.yml         # Automated Mon-Fri 17:00 WIB scheduler + manual dispatch
├── config/
│   └── universes.yaml        # Multi-universe ticker configuration & QA thresholds
├── src/
│   ├── config.py             # Environment & YAML config loader
│   ├── extract.py            # Batched yfinance OHLCV & fundamentals extractor
│   ├── transform.py          # Holiday filtering & zero look-ahead bias ffill
│   ├── validator.py          # 3-layer financial QA gate & anomaly detector
│   ├── load.py               # SQLAlchemy/psycopg2 idempotent upserts & audit logger
│   └── main.py               # CLI entry point with Smart Auto-Backfill
├── tests/
│   └── test_validator.py     # Unit tests for OHLC quarantine & ARA/ARB detection
├── pytest.ini
├── requirements.txt
└── README.md
```

---

## Quickstart (Local Development)

```bash
# 1. Clone repository & activate virtual environment
git clone [https://github.com/doranthes/idx-lq45-quant-etl.git](https://github.com/doranthes/idx-lq45-quant-etl.git)
cd idx-lq45-quant-etl
python -m venv .venv
.venv\Scripts\activate   # Windows

# 2. Install dependencies
pip install -r requirements.txt

# 3. Set environment variable
# Create a .env file in the project root:
# DATABASE_URL=postgresql://user:password@host/neondb?sslmode=require

# 4. Run unit tests (QA Gate)
python -m pytest -v

# 5. Execute 3-year historical backfill or daily incremental update
python -m src.main --mode backfill --universe all --years 3
python -m src.main --mode daily --universe all
```
