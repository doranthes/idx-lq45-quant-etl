# src/load.py
import logging
from typing import Dict, Any, Set
import pandas as pd
from sqlalchemy import create_engine, text
from psycopg2.extras import execute_values

from src.config import DATABASE_URL

logger = logging.getLogger(__name__)


def get_engine():
    """Membuat koneksi SQLAlchemy ke Neon PostgreSQL dengan timeout aman."""
    db_url = DATABASE_URL
    if db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+psycopg2://", 1)

    return create_engine(
        db_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 30},
    )


def _clean_val(val):
    """Mengubah Pandas NaN/NaT menjadi None agar dibaca sebagai NULL oleh PostgreSQL."""
    if pd.isna(val):
        return None
    return val


def get_existing_ohlcv_tickers(engine) -> Set[str]:
    """
    Fitur Smart Auto-Backfill:
    Mengecek ticker mana saja yang SUDAH memiliki data historis di fact_daily_ohlcv.
    Ticker yang belum ada di sini akan otomatis di-backfill 3 tahun.
    """
    with engine.connect() as conn:
        result = conn.execute(text("SELECT DISTINCT ticker FROM fact_daily_ohlcv;"))
        return {row[0] for row in result}


def sync_universes_and_tickers(
    engine, universes_dict: Dict[str, Dict[str, Any]], meta_df: pd.DataFrame
):
    """Menyinkronkan dim_tickers, dim_universes, dan relasi map_ticker_universe."""
    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cur:
            # 1. Upsert dim_tickers
            if not meta_df.empty:
                ticker_rows = [
                    (
                        row["ticker"],
                        _clean_val(row["company_name"]),
                        _clean_val(row["sector"]),
                        bool(row["is_benchmark"]),
                    )
                    for _, row in meta_df.iterrows()
                ]
                execute_values(
                    cur,
                    """
                    INSERT INTO dim_tickers (ticker, company_name, sector, is_benchmark)
                    VALUES %s
                    ON CONFLICT (ticker) DO UPDATE SET
                        company_name = EXCLUDED.company_name,
                        sector = EXCLUDED.sector,
                        is_benchmark = EXCLUDED.is_benchmark,
                        updated_at = NOW();
                    """,
                    ticker_rows,
                )

            # 2. Upsert dim_universes & map_ticker_universe
            for u_name, u_data in universes_dict.items():
                cur.execute(
                    """
                    INSERT INTO dim_universes (universe_name, description)
                    VALUES (%s, %s)
                    ON CONFLICT (universe_name) DO UPDATE SET
                        description = EXCLUDED.description
                    RETURNING universe_id;
                    """,
                    (u_name, u_data.get("description", "")),
                )
                universe_id = cur.fetchone()[0]

                map_rows = [
                    (t, universe_id, bool(u_data.get("active", True)))
                    for t in u_data.get("tickers", [])
                ]
                if map_rows:
                    execute_values(
                        cur,
                        """
                        INSERT INTO map_ticker_universe (ticker, universe_id, is_active)
                        VALUES %s
                        ON CONFLICT (ticker, universe_id) DO UPDATE SET
                            is_active = EXCLUDED.is_active;
                        """,
                        map_rows,
                    )
        raw_conn.commit()
        logger.info("[Load] Master tickers & universes berhasil disinkronkan.")
    finally:
        raw_conn.close()


def upsert_ohlcv(engine, df: pd.DataFrame) -> int:
    """Idempotent Upsert data harian OHLCV ke fact_daily_ohlcv."""
    if df is None or df.empty:
        return 0

    rows = [
        (
            row["ticker"],
            row["trade_date"],
            _clean_val(row["open"]),
            _clean_val(row["high"]),
            _clean_val(row["low"]),
            _clean_val(row["close"]),
            _clean_val(row["adj_close"]),
            int(row["volume"]) if not pd.isna(row["volume"]) else 0,
            bool(row["is_imputed"]),
            bool(row["has_anomaly"]),
        )
        for _, row in df.iterrows()
    ]

    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cur:
            execute_values(
                cur,
                """
                INSERT INTO fact_daily_ohlcv (
                    ticker, trade_date, open, high, low, close, adj_close,
                    volume, is_imputed, has_anomaly
                )
                VALUES %s
                ON CONFLICT (ticker, trade_date) DO UPDATE SET
                    open = EXCLUDED.open,
                    high = EXCLUDED.high,
                    low = EXCLUDED.low,
                    close = EXCLUDED.close,
                    adj_close = EXCLUDED.adj_close,
                    volume = EXCLUDED.volume,
                    is_imputed = EXCLUDED.is_imputed,
                    has_anomaly = EXCLUDED.has_anomaly,
                    ingested_at = NOW();
                """,
                rows,
                page_size=1000,
            )
        raw_conn.commit()
        logger.info(f"[Load] Berhasil UPSERT {len(rows)} baris ke fact_daily_ohlcv.")
        return len(rows)
    finally:
        raw_conn.close()


def upsert_fundamentals(engine, df: pd.DataFrame) -> int:
    """Idempotent Upsert snapshot fundamental ke fact_fundamentals."""
    if df is None or df.empty:
        return 0

    rows = [
        (
            row["ticker"],
            row["as_of_date"],
            int(row["market_cap"]) if not pd.isna(row["market_cap"]) else None,
            _clean_val(row["trailing_pe"]),
            _clean_val(row["price_to_book"]),
            _clean_val(row["return_on_equity"]),
            _clean_val(row["debt_to_equity"]),
            _clean_val(row["dividend_yield"]),
        )
        for _, row in df.iterrows()
    ]

    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cur:
            execute_values(
                cur,
                """
                INSERT INTO fact_fundamentals (
                    ticker, as_of_date, market_cap, trailing_pe, price_to_book,
                    return_on_equity, debt_to_equity, dividend_yield
                )
                VALUES %s
                ON CONFLICT (ticker, as_of_date) DO UPDATE SET
                    market_cap = EXCLUDED.market_cap,
                    trailing_pe = EXCLUDED.trailing_pe,
                    price_to_book = EXCLUDED.price_to_book,
                    return_on_equity = EXCLUDED.return_on_equity,
                    debt_to_equity = EXCLUDED.debt_to_equity,
                    dividend_yield = EXCLUDED.dividend_yield,
                    ingested_at = NOW();
                """,
                rows,
            )
        raw_conn.commit()
        logger.info(f"[Load] Berhasil UPSERT {len(rows)} baris ke fact_fundamentals.")
        return len(rows)
    finally:
        raw_conn.close()


def insert_audit_log(engine, audit_data: Dict[str, Any]):
    """Mencatat bukti eksekusi & validitas data ke etl_audit_logs."""
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO etl_audit_logs (
                    run_mode, universe_scope, tickers_expected, tickers_loaded,
                    rows_upserted, missing_values_imputed, anomalies_detected,
                    sanity_check_passed, execution_time_sec, status, error_summary
                ) VALUES (
                    :run_mode, :universe_scope, :tickers_expected, :tickers_loaded,
                    :rows_upserted, :missing_values_imputed, :anomalies_detected,
                    :sanity_check_passed, :execution_time_sec, :status, :error_summary
                );
                """
            ),
            audit_data,
        )
    logger.info(f"[Audit] Log tersimpan dengan status: {audit_data['status']}")