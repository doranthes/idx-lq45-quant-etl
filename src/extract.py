# src/extract.py
import time
import logging
from datetime import date
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Tuple, Dict, Any

import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)


def _chunk_list(items: List[str], chunk_size: int) -> List[List[str]]:
    """Memecah list panjang menjadi beberapa batch kecil."""
    return [items[i : i + chunk_size] for i in range(0, len(items), chunk_size)]


def fetch_ohlcv_batch(
    tickers: List[str],
    start_date: str,
    end_date: str,
    batch_size: int = 25,
    max_retries: int = 3,
) -> Tuple[pd.DataFrame, List[str]]:
    """
    Mengunduh data harian OHLCV + Adj Close dalam format long DataFrame.
    Mengembalikan: (DataFrame gabungan, list ticker yang gagal ditarik).
    """
    all_frames = []
    failed_tickers = []
    batches = _chunk_list(tickers, batch_size)

    for idx, batch in enumerate(batches, start=1):
        logger.info(f"[Extract OHLCV] Batch {idx}/{len(batches)} ({len(batch)} tickers)...")
        raw_df = None

        for attempt in range(1, max_retries + 1):
            try:
                raw_df = yf.download(
                    tickers=batch,
                    start=start_date,
                    end=end_date,
                    interval="1d",
                    group_by="ticker",
                    auto_adjust=False,  # Penting: agar kita dapat Close & Adj Close terpisah
                    progress=False,
                    threads=True,
                )
                break
            except Exception as e:
                wait_sec = 2 ** attempt
                logger.warning(f"Percobaan {attempt} gagal ({e}). Retry dalam {wait_sec}s...")
                time.sleep(wait_sec)

        if raw_df is None or raw_df.empty:
            failed_tickers.extend(batch)
            continue

        # Normalisasi output yfinance (struktur kolom berbeda jika 1 ticker vs >1 ticker)
        for ticker in batch:
            try:
                if len(batch) == 1:
                    t_df = raw_df.copy()
                else:
                    if ticker not in raw_df.columns.get_level_values(0):
                        failed_tickers.append(ticker)
                        continue
                    t_df = raw_df[ticker].copy()

                t_df = t_df.reset_index()
                t_df.columns = [str(c).lower().replace(" ", "_") for c in t_df.columns]

                if "date" not in t_df.columns or t_df.empty:
                    failed_tickers.append(ticker)
                    continue

                t_df["ticker"] = ticker
                t_df = t_df.rename(columns={"date": "trade_date"})

                expected_cols = [
                    "ticker", "trade_date", "open", "high", "low", "close", "adj_close", "volume"
                ]
                for col in expected_cols:
                    if col not in t_df.columns:
                        t_df[col] = None

                all_frames.append(t_df[expected_cols])
            except Exception as e:
                logger.error(f"Gagal memproses ticker {ticker}: {e}")
                failed_tickers.append(ticker)

        # Jeda sopan antar batch untuk menghindari HTTP 429 Too Many Requests
        if idx < len(batches):
            time.sleep(1.5)

    if not all_frames:
        return pd.DataFrame(), failed_tickers

    result_df = pd.concat(all_frames, ignore_index=True)
    return result_df, sorted(list(set(failed_tickers)))


def _fetch_single_fundamental(ticker: str) -> Dict[str, Any]:
    """Worker untuk menarik metadata & fundamental 1 saham (Sugesti 1 MVP)."""
    today_str = date.today().isoformat()
    # Benchmark (^JKSE) tidak memiliki rasio fundamental perusahaan
    if ticker.startswith("^"):
        return {
            "ticker": ticker,
            "company_name": "Indeks Harga Saham Gabungan (IHSG)",
            "sector": "Benchmark Index",
            "is_benchmark": True,
            "has_fundamental": False,
        }

    try:
        info = yf.Ticker(ticker).info or {}
        return {
            "ticker": ticker,
            "company_name": info.get("longName") or info.get("shortName") or ticker,
            "sector": info.get("sector") or "Unknown",
            "is_benchmark": False,
            "has_fundamental": True,
            "as_of_date": today_str,
            "market_cap": info.get("marketCap"),
            "trailing_pe": info.get("trailingPE"),
            "price_to_book": info.get("priceToBook"),
            "return_on_equity": info.get("returnOnEquity"),
            "debt_to_equity": info.get("debtToEquity"),
            "dividend_yield": info.get("dividendYield"),
        }
    except Exception as e:
        logger.warning(f"Gagal menarik fundamental untuk {ticker}: {e}")
        return {
            "ticker": ticker,
            "company_name": ticker,
            "sector": "Unknown",
            "is_benchmark": False,
            "has_fundamental": False,
        }


def fetch_fundamentals_and_metadata(
    tickers: List[str], max_workers: int = 4
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Menarik metadata perusahaan (untuk dim_tickers) dan snapshot fundamental
    (untuk fact_fundamentals) secara paralel yang terkendali.
    """
    logger.info(f"[Extract Fundamentals] Menarik data untuk {len(tickers)} tickers...")
    records = []

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_fetch_single_fundamental, t): t for t in tickers}
        for future in as_completed(futures):
            records.append(future.result())

    meta_df = pd.DataFrame(records)[["ticker", "company_name", "sector", "is_benchmark"]]

    fund_records = [r for r in records if r.get("has_fundamental")]
    if fund_records:
        fund_cols = [
            "ticker", "as_of_date", "market_cap", "trailing_pe",
            "price_to_book", "return_on_equity", "debt_to_equity", "dividend_yield"
        ]
        fund_df = pd.DataFrame(fund_records)[fund_cols]
    else:
        fund_df = pd.DataFrame()

    return meta_df, fund_df