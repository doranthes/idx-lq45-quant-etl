# IDX LQ45 Quantitative ETL Pipeline & Daily Watchlist Engine

An automated, cloud-native end-to-end ETL pipeline and quantitative screening engine for Indonesia Stock Exchange (IDX) LQ45 equities and custom swing-trading watchlists. Built with **Python**, **PostgreSQL (Neon Serverless)**, **Pytest**, and **GitHub Actions**, the system ingests daily market and fundamental data, enforces data quality checks, and delivers an HTML quantitative watchlist report to email every trading day at **17:00 WIB**.

---

## Architecture

```text
Yahoo Finance (yfinance)
        │
        ▼
GitHub Actions (Cron: Mon–Fri 17:00 WIB / Manual Dispatch)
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
