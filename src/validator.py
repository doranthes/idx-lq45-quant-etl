# src/validator.py
import logging
from typing import Tuple, Dict, Any
import pandas as pd

logger = logging.getLogger(__name__)


def validate_ohlcv(
    df: pd.DataFrame, anomaly_threshold_pct: float = 0.35
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Menjalankan 3 lapis pengecekan kualitas data (Data Quality Assurance):
    - Lapis 1: Schema & Structural (Null PK & Duplikat)
    - Lapis 2: Financial Logic (Low <= Open, Close <= High, Harga > 0, Volume >= 0)
    - Lapis 3: BEI Market Rule Anomaly (Perubahan harian > +/- 35%)
    """
    qa_report = {
        "sanity_check_passed": True,
        "invalid_ohlc_rows": 0,
        "anomalies_detected": 0,
        "errors": [],
    }

    if df is None or df.empty:
        qa_report["sanity_check_passed"] = False
        qa_report["errors"].append("DataFrame kosong setelah proses transform.")
        return pd.DataFrame(), qa_report

    df = df.copy()

    # --- LAPIS 1: SCHEMA & STRUCTURAL CHECK ---
    required_cols = [
        "ticker", "trade_date", "open", "high", "low", "close", "adj_close", "volume", "is_imputed"
    ]
    missing_cols = [c for c in required_cols if c not in df.columns]
    if missing_cols:
        qa_report["sanity_check_passed"] = False
        qa_report["errors"].append(f"Kolom wajib hilang: {missing_cols}")
        return df, qa_report

    if df[["ticker", "trade_date", "close"]].isna().any().any():
        qa_report["sanity_check_passed"] = False
        qa_report["errors"].append("Ditemukan nilai NULL pada Primary Key atau Close.")

    if df.duplicated(subset=["ticker", "trade_date"]).any():
        qa_report["sanity_check_passed"] = False
        qa_report["errors"].append("Ditemukan duplikat pada (ticker, trade_date).")

    # --- LAPIS 2: FINANCIAL LOGIC (OHLC SANITY CHECK) ---
    invalid_ohlc_mask = (
        (df["low"] > df["high"])
        | (df["low"] > df["open"])
        | (df["low"] > df["close"])
        | (df["high"] < df["open"])
        | (df["high"] < df["close"])
        | (df["close"] <= 0)
        | (df["volume"] < 0)
    )
    invalid_count = int(invalid_ohlc_mask.sum())
    qa_report["invalid_ohlc_rows"] = invalid_count

    if invalid_count > 0:
        qa_report["sanity_check_passed"] = False
        qa_report["errors"].append(
            f"Ditemukan {invalid_count} baris melanggar hukum matematika OHLC."
        )
        logger.warning(f"[Validator] {invalid_count} baris melanggar logika OHLC dan akan dikarantina.")
        # Karantina baris rusak agar tidak mencemari database
        df = df[~invalid_ohlc_mask].copy()

    # --- LAPIS 3: STATISTICAL & BEI ARA/ARB ANOMALY DETECTION ---
    df = df.sort_values(by=["ticker", "trade_date"]).reset_index(drop=True)
    daily_return = df.groupby("ticker")["close"].pct_change().abs()
    df["has_anomaly"] = (daily_return > anomaly_threshold_pct).fillna(False)

    anomalies_count = int(df["has_anomaly"].sum())
    qa_report["anomalies_detected"] = anomalies_count

    if anomalies_count > 0:
        logger.warning(
            f"[Validator] Terdeteksi {anomalies_count} anomali pergerakan harian > {anomaly_threshold_pct*100:.0f}%."
        )

    logger.info(
        f"[Validator] QA Selesai | Passed: {qa_report['sanity_check_passed']} | "
        f"Anomali: {anomalies_count} | Invalid OHLC: {invalid_count}"
    )
    return df, qa_report