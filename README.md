# IDX LQ45 Quantitative ETL Pipeline & Daily Watchlist Engine

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon%20Serverless-4169E1?logo=postgresql&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/CI%2FCD-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)
![Pytest](https://img.shields.io/badge/QA%20Gate-Pytest-0A9EDC?logo=pytest&logoColor=white)

An automated, cloud-native end-to-end ETL pipeline and quantitative screening engine for Indonesia Stock Exchange (IDX) LQ45 equities and custom swing-trading watchlists. Built with **Python**, **Neon Serverless PostgreSQL**, **SQLAlchemy**, **Pytest**, and **GitHub Actions**, the pipeline ingests daily market and fundamental data, enforces automated quality checks, and delivers a mobile-friendly HTML quantitative watchlist report to email every trading day at **17:00 WIB**.

---

## System Architecture

```text
Yahoo Finance (yfinance)
        │
        ▼
GitHub Actions (Cron: Mon–Fri 17:00 WIB / 10:00 UTC + Manual Dispatch)
  ├── 1. QA Gate (pytest unit tests)
  ├── 2. Python ETL (src/main.py) ──► Data Cleaning, Imputation & Anomaly Flags
  │                                          │
  │                                          ▼
  │                                 Neon PostgreSQL (Serverless)
  │                                 ├── dim_tickers / dim_universes / map_ticker_universe
  │                                 ├── fact_daily_ohlcv (3-Year History, 34,000+ rows)
  │                                 ├── fact_fundamentals (Valuation & Profitability)
  │                                 └── etl_audit_logs (Pipeline Observability)
  │                                          │
  └── 3. Quant Screener & Emailer (src/report.py)
                │
                ▼
       Gmail SMTP (STARTTLS 587) ──► Daily HTML Quant Watchlist Report
```

---

## Key Features

* **Automated Cloud Orchestration:** Scheduled via GitHub Actions (`.github/workflows/daily_etl.yml`) every Monday–Friday at **17:00 WIB** (post-IDX market close), with manual `workflow_dispatch` support for `daily` or 3-year `backfill` runs across selectable universes (`all`, `lq45`, `my_swing_watchlist`).
* **CI/CD Data Quality Gate:** Runs `pytest` automatically prior to every pipeline execution. Tracks missing trading days (`is_imputed`), abnormal price spikes (`has_anomaly`), and execution audit metadata (`etl_audit_logs`).
* **Sub-Second Quantitative Screening (PostgreSQL Window Functions):**
  1. **MA-20 Swing Radar:** Screens equities trading near their 20-day Moving Average (`-2%` to `+5%`) ranked by relative volume surge (`Vol Ratio >= 1.2x` vs. 20-day average) alongside daily price direction (`1D Change`) to distinguish bullish accumulation from selling pressure.
  2. **Value + Quality Screener:** Filters undervalued, high-profitability issuers (`P/E < 15` and `ROE > 15%`) for capital rotation research.
  3. **90-Day Momentum & Risk Matrix:** Computes annualized return and annualized volatility with risk character labels (`Low / Medium / High`) to calibrate position sizing and stop-loss thresholds per ticker.
* **Zero-Cost Serverless Footprint:** Relational schema stores 3 years of history across 48 tickers in **~40–55 MB** (~8–12 MB/year growth), capable of running **80+ years** within Neon's 1 GB Free Tier while consuming **<1%** of monthly compute and network transfer quotas.

---

## Sample Output

> *[Optional: Upload your email screenshot to `docs/sample_email_report.png` and uncomment the line below]*
> `![Daily Quant Watchlist Email](docs/sample_email_report.png)`

Every trading afternoon, the automated inline-CSS HTML email report delivers a mobile-friendly summary:
* **Executive Summary Cards:** Latest **IHSG (`^JKSE`)** closing level, daily percentage change, and total **Priority Candidates** (`1D Change >= 0%` and `Vol Ratio >= 1.2x`).
* **Table 1 — MA-20 Swing Radar:** Top 7 candidates near MA-20 sorted by 20-day relative volume ratio with automated signal badges (`Prioritas`, `Tekanan Jual`, `Pantau`).
* **Table 2 — Value + Quality Screener:** Top 5 equities ranked by ROE with guarded P/BV ratios and normalized dividend yields.
* **Table 3 — 90-Day Momentum & Volatility:** Top 5 annualized return performers alongside annualized volatility and risk classification badges.

---

## Engineering Lessons Learned

Working with real-world Indonesian equity data from unofficial financial APIs required several defensive engineering safeguards:

1. **USD vs. IDR Currency Mismatch in Fundamentals:** Several IDX commodity issuers report financial statements in USD while trading in IDR, causing `yfinance` to compute distorted P/BV ratios (e.g., `> 20,000x` on `AMMN.JK` and `ADMR.JK`). Mitigated via a SQL guard (`CASE WHEN price_to_book > 100 THEN NULL`) rendered cleanly as `N/A` in HTML reports.
2. **Dividend Yield Scale Normalization:** `yfinance` returns `returnOnEquity` as a decimal (`0.21`) while `dividendYield` is returned directly in percentage points (`5.95`). Normalized in the SQL reporting layer to prevent 100x scaling distortions.
3. **SMTP Resilience Across Cloud & Local Environments:** Migrated Gmail SMTP delivery from port `465` (`SMTP_SSL`) to port `587` (`STARTTLS`) with credential whitespace sanitization to ensure reliable execution on GitHub-hosted Ubuntu runners.
4. **Operational Awareness:** Documented non-storage operational constraints, including GitHub Actions' 60-day inactivity auto-pause on scheduled workflows and quarterly/semi-annual IDX LQ45 rebalancing in `config/universes.yaml`.

---

## Project Structure

```text
idx-lq45-quant-etl/
├── .github/
│   └── workflows/
│       └── daily_etl.yml    # Scheduled CI/CD ETL, QA Gate & Email Reporting workflow
├── config/
│   └── universes.yaml       # Ticker universe definitions (LQ45, benchmark ^JKSE, watchlist)
├── sql/
│   └── 01_schema.sql        # PostgreSQL DDL for 6 tables & time-series index
├── src/
│   ├── main.py              # Core ETL pipeline entry point
│   └── report.py            # SQL quant screener & mobile-friendly HTML email dispatcher
├── tests/                   # Pytest unit tests (QA Gate)
├── .env.example             # Environment variable template (safe to commit)
├── .gitignore
├── pytest.ini
├── requirements.txt
└── README.md
```

---

## Quickstart (Clone & Run in < 10 Minutes)

### 1. Clone & Install Dependencies
```bash
git clone [https://github.com/doranthes/idx-lq45-quant-etl.git](https://github.com/doranthes/idx-lq45-quant-etl.git)
cd idx-lq45-quant-etl
python -m venv .venv

# Activate virtual environment
.venv\Scripts\activate      # Windows (CMD)
# source .venv/bin/activate # macOS / Linux

pip install -r requirements.txt
```

### 2. Initialize PostgreSQL Database
1. Create a free serverless PostgreSQL database on [Neon](https://neon.tech) (or use local PostgreSQL).
2. Open the **SQL Editor** and run the entire script in `sql/01_schema.sql` to create the 6 required tables and time-series index.

### 3. Configure Environment Variables
Copy `.env.example` to `.env` (excluded from Git via `.gitignore`) and fill in your credentials:
```bash
cp .env.example .env   # Windows CMD: copy .env.example .env
```

```env
DATABASE_URL=postgresql://user:password@your-neon-host.aws.neon.tech/neondb?sslmode=require
EMAIL_SENDER=your_email@gmail.com
EMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx
EMAIL_RECEIVER=recipient_email@gmail.com
```

### 4. Run QA Tests, Backfill & Daily Report
```bash
# 1. Run unit tests (QA Gate)
python -m pytest -v

# 2. Initial 3-year historical backfill (run once)
python -m src.main --mode backfill --universe all --years 3

# 3. Incremental daily update
python -m src.main --mode daily --universe all

# 4. Send daily HTML quant watchlist email (optional)
python -m src.report
```

### Cloud Automation (Fork + GitHub Actions)
To run this pipeline automatically every Monday–Friday at **17:00 WIB** for free:
1. **Fork** this repository.
2. Go to **Settings → Secrets and variables → Actions → Repository secrets** and add:
   * `DATABASE_URL`
   * `EMAIL_SENDER`, `EMAIL_APP_PASSWORD`, `EMAIL_RECEIVER`
3. Open the **Actions** tab, enable workflows, and trigger **IDX Quant Daily ETL Pipeline** manually once with `mode: backfill`.

---

## Tech Stack

* **Language:** Python 3.12 (`pandas`, `yfinance`, `SQLAlchemy`, `psycopg[binary]`, `python-dotenv`)
* **Database:** Neon Serverless PostgreSQL
* **Testing & CI/CD:** Pytest, GitHub Actions
* **Reporting:** Python `smtplib` (Gmail SMTP `STARTTLS`), responsive inline-CSS HTML templating

---

## Disclaimer

This repository is built strictly for quantitative data engineering, automated ETL orchestration, and market screening purposes. Automated watchlist outputs do not constitute financial advice or buy/sell recommendations.