# src/transform.py
import logging
from typing import Tuple
import pandas as pd

logger = logging.getLogger(__name__)


def clean_ohlcv(
    df: pd.DataFrame, max_ffill_days: int = 3
) -> Tuple[pd.DataFrame, int]:
    """
    Membersihkan data OHLCV mentah:
    1. Hapus baris hari libur (semua OHLC kosong).
    2. Hapus duplikat (ticker, trade_date).
    3. Imputasi aman menggunakan forward-fill (ffill) maksimal N hari + flag is_imputed.
    4. Standarisasi tipe data (DATE, 2 desimal untuk harga, BIGINT untuk volume).
    """
    if df is None or df.empty:
        return pd.DataFrame(), 0

    df = df.copy()
    price_cols = ["open", "high", "low", "close", "adj_close"]

    # 1. Pastikan format tanggal seragam & urutkan berdasarkan ticker + tanggal
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
    df = df.sort_values(by=["ticker", "trade_date"]).reset_index(drop=True)

    # 2. Hapus duplikat jika ada (ambil data terbaru)
    df = df.drop_duplicates(subset=["ticker", "trade_date"], keep="last")

    # 3. Buang baris hari libur (di mana open, high, low, close semuanya NaN)
    df = df.dropna(subset=["open", "high", "low", "close"], how="all")

    # 4. Deteksi baris yang punya missing value parsial SEBELUM imputasi
    missing_mask = df[price_cols].isna().any(axis=1)
    df["is_imputed"] = missing_mask

    # 5. Lakukan forward-fill (ffill) per ticker (DILARANG pakai bfill agar bebas look-ahead bias)
    df[price_cols] = (
        df.groupby("ticker")[price_cols]
        .ffill(limit=max_ffill_days)
    )

    # 6. Jika masih ada baris yang close-nya kosong (mis. suspensi > 3 hari), buang agar tidak merusak DB
    df = df.dropna(subset=["close"]).copy()

    # Hitung berapa baris yang benar-benar terimputasi dan lolos ke tahap akhir
    imputed_count = int(df["is_imputed"].sum())

    # 7. Standarisasi tipe data agar sesuai skema PostgreSQL Neon
    for col in price_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce").round(2)

    df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0).astype("int64")

    logger.info(
        f"[Transform] Selesai: {len(df)} baris bersih, {imputed_count} baris diimputasi (ffill)."
    )
    return df, imputed_count