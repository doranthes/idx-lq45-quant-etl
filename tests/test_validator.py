import pandas as pd
from datetime import date
from src.validator import validate_ohlcv


def test_valid_data_passes():
    df = pd.DataFrame([
        {
            "ticker": "BBCA.JK", "trade_date": date(2026, 11, 20),
            "open": 5600.0, "high": 5700.0, "low": 5500.0,
            "close": 5650.0, "adj_close": 5650.0, "volume": 1000000,
            "is_imputed": False,
        }
    ])
    val_df, qa = validate_ohlcv(df)
    assert qa["sanity_check_passed"] is True
    assert qa["invalid_ohlc_rows"] == 0
    assert len(val_df) == 1


def test_invalid_ohlc_is_quarantined():
    df = pd.DataFrame([
        {
            "ticker": "BBCA.JK", "trade_date": date(2026, 11, 20),
            "open": 5600.0, "high": 5000.0, "low": 5500.0,
            "close": 5650.0, "adj_close": 5650.0, "volume": 1000000,
            "is_imputed": False,
        }
    ])
    val_df, qa = validate_ohlcv(df)
    assert qa["sanity_check_passed"] is False
    assert qa["invalid_ohlc_rows"] == 1
    assert len(val_df) == 0


def test_ara_arb_anomaly_detected():
    df = pd.DataFrame([
        {
            "ticker": "BUMI.JK", "trade_date": date(2026, 11, 20),
            "open": 100.0, "high": 105.0, "low": 95.0,
            "close": 100.0, "adj_close": 100.0, "volume": 500000,
            "is_imputed": False,
        },
        {
            "ticker": "BUMI.JK", "trade_date": date(2026, 11, 23),
            "open": 150.0, "high": 155.0, "low": 145.0,
            "close": 150.0, "adj_close": 150.0, "volume": 500000,
            "is_imputed": False,
        },
    ])
    val_df, qa = validate_ohlcv(df, anomaly_threshold_pct=0.35)
    assert qa["anomalies_detected"] == 1
    assert bool(val_df.iloc[1]["has_anomaly"]) is True