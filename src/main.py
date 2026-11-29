# src/main.py
import argparse
import logging
import time
from datetime import date, timedelta

import pandas as pd

from src.config import get_settings, get_active_universes, get_unique_tickers
from src.extract import fetch_ohlcv_batch, fetch_fundamentals_and_metadata
from src.transform import clean_ohlcv
from src.validator import validate_ohlcv
from src.load import (
    get_engine,
    get_existing_ohlcv_tickers,
    sync_universes_and_tickers,
    upsert_ohlcv,
    upsert_fundamentals,
    insert_audit_log,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)


def run_pipeline(mode: str, universe: str, years: int):
    start_time = time.time()
    settings = get_settings()
    lookback_days = settings.get("daily_lookback_days", 5)
    max_ffill_days = settings.get("max_ffill_days", 3)
    anomaly_threshold = settings.get("anomaly_threshold_pct", 0.35)

    universes_dict = get_active_universes(universe)
    all_tickers = get_unique_tickers(universes_dict)
    logger.info(
        f"=== MEMULAI ETL | Mode: {mode.upper()} | Universe: {universe} | Total Tickers: {len(all_tickers)} ==="
    )

    engine = get_engine()
    today = date.today()
    end_date_str = (today + timedelta(days=1)).isoformat()  # yfinance end_date bersifat eksklusif

    # 1. Tarik & Sinkronkan Metadata + Fundamental (harus masuk duluan karena Foreign Key)
    meta_df, fund_df = fetch_fundamentals_and_metadata(all_tickers)
    sync_universes_and_tickers(engine, universes_dict, meta_df)
    upsert_fundamentals(engine, fund_df)

    # 2. Tentukan daftar saham untuk Backfill vs Incremental (Smart Auto-Backfill)
    existing_tickers = get_existing_ohlcv_tickers(engine)
    if mode == "backfill":
        backfill_tickers = all_tickers
        daily_tickers = []
    else:
        backfill_tickers = [t for t in all_tickers if t not in existing_tickers]
        daily_tickers = [t for t in all_tickers if t in existing_tickers]
        if backfill_tickers:
            logger.info(
                f"[Smart Auto-Backfill] Terdeteksi {len(backfill_tickers)} ticker baru! "
                f"Otomatis tarik {years} tahun: {backfill_tickers[:5]}..."
            )

    frames = []
    failed_tickers = []

    # 3A. Extract Backfill (3 tahun)
    if backfill_tickers:
        bf_start = (today - timedelta(days=365 * years)).isoformat()
        df_bf, fail_bf = fetch_ohlcv_batch(backfill_tickers, bf_start, end_date_str)
        if not df_bf.empty:
            frames.append(df_bf)
        failed_tickers.extend(fail_bf)

    # 3B. Extract Daily Incremental (Lookback 5 hari untuk self-healing)
    if daily_tickers:
        daily_start = (today - timedelta(days=lookback_days)).isoformat()
        df_daily, fail_daily = fetch_ohlcv_batch(daily_tickers, daily_start, end_date_str)
        if not df_daily.empty:
            frames.append(df_daily)
        failed_tickers.extend(fail_daily)

    raw_ohlcv = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    # 4. Transform & Validate (3 Lapis QA)
    clean_df, imputed_count = clean_ohlcv(raw_ohlcv, max_ffill_days=max_ffill_days)
    valid_df, qa_report = validate_ohlcv(clean_df, anomaly_threshold_pct=anomaly_threshold)

    # 5. Load ke Neon PostgreSQL
    rows_upserted = upsert_ohlcv(engine, valid_df)
    loaded_tickers_count = valid_df["ticker"].nunique() if not valid_df.empty else 0

    # 6. Tentukan Status & Simpan Audit Log
    elapsed = round(time.time() - start_time, 2)
    if loaded_tickers_count == len(all_tickers) and qa_report["sanity_check_passed"]:
        status = "SUCCESS"
    elif loaded_tickers_count > 0:
        status = "PARTIAL_SUCCESS"
    else:
        status = "FAILED"

    errors_list = qa_report["errors"] + (
        [f"Failed tickers: {failed_tickers}"] if failed_tickers else []
    )

    audit_data = {
        "run_mode": mode.upper(),
        "universe_scope": universe,
        "tickers_expected": len(all_tickers),
        "tickers_loaded": loaded_tickers_count,
        "rows_upserted": rows_upserted,
        "missing_values_imputed": imputed_count,
        "anomalies_detected": qa_report["anomalies_detected"],
        "sanity_check_passed": qa_report["sanity_check_passed"],
        "execution_time_sec": elapsed,
        "status": status,
        "error_summary": "; ".join(errors_list) if errors_list else None,
    }
    insert_audit_log(engine, audit_data)
    logger.info(f"=== ETL SELESAI | Status: {status} | Durasi: {elapsed}s ===")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="IDX Quant Market Data ETL Pipeline")
    parser.add_argument("--mode", choices=["backfill", "daily"], default="daily")
    parser.add_argument("--universe", default="all", help="Nama universe di universes.yaml atau 'all'")
    parser.add_argument("--years", type=int, default=3, help="Jumlah tahun untuk backfill")
    args = parser.parse_args()

    run_pipeline(mode=args.mode, universe=args.universe, years=args.years)