import os
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()

QUERY_SWING_RADAR = """
WITH calc AS (
    SELECT
        ticker,
        trade_date,
        close,
        volume,
        AVG(close) OVER (PARTITION BY ticker ORDER BY trade_date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS ma20,
        AVG(volume) OVER (PARTITION BY ticker ORDER BY trade_date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS avg_vol20
    FROM fact_daily_ohlcv
    WHERE ticker != '^JKSE'
)
SELECT
    ticker AS "Ticker",
    trade_date AS "Date",
    ROUND(close::NUMERIC, 0) AS "Close",
    ROUND(ma20::NUMERIC, 0) AS "MA-20",
    ROUND(((close / NULLIF(ma20, 0) - 1) * 100)::NUMERIC, 2) AS "Dist MA20 (%)",
    ROUND((volume / NULLIF(avg_vol20, 0))::NUMERIC, 2) AS "Vol Ratio (x)"
FROM calc
WHERE trade_date = (SELECT MAX(trade_date) FROM fact_daily_ohlcv)
  AND close >= ma20 * 0.98
  AND close <= ma20 * 1.05
ORDER BY "Vol Ratio (x)" DESC NULLS LAST
LIMIT 10;
"""

QUERY_VALUE_QUALITY = """
SELECT
    f.ticker AS "Ticker",
    t.sector AS "Sector",
    ROUND(f.trailing_pe::NUMERIC, 2) AS "P/E",
    CASE
        WHEN f.price_to_book > 100 THEN NULL
        ELSE ROUND(f.price_to_book::NUMERIC, 2)
    END AS "P/BV",
    ROUND((f.return_on_equity * 100)::NUMERIC, 2) AS "ROE (%)",
    ROUND(COALESCE(f.dividend_yield, 0)::NUMERIC, 2) AS "Div Yield (%)"
FROM fact_fundamentals f
JOIN dim_tickers t ON f.ticker = t.ticker
WHERE f.as_of_date = (SELECT MAX(as_of_date) FROM fact_fundamentals)
  AND f.trailing_pe > 0 AND f.trailing_pe < 15
  AND f.return_on_equity > 0.15
ORDER BY f.return_on_equity DESC
LIMIT 10;
"""

QUERY_MOMENTUM_RISK = """
WITH daily_ret AS (
    SELECT
        ticker,
        trade_date,
        (adj_close / NULLIF(LAG(adj_close) OVER (PARTITION BY ticker ORDER BY trade_date), 0) - 1) AS ret
    FROM fact_daily_ohlcv
    WHERE trade_date >= CURRENT_DATE - INTERVAL '90 days'
      AND is_imputed = FALSE
      AND ticker != '^JKSE'
)
SELECT
    ticker AS "Ticker",
    ROUND((AVG(ret) * 252 * 100)::NUMERIC, 2) AS "Ann Return 90D (%)",
    ROUND((STDDEV(ret) * SQRT(252) * 100)::NUMERIC, 2) AS "Ann Vol 90D (%)"
FROM daily_ret
WHERE ret IS NOT NULL
GROUP BY ticker
ORDER BY "Ann Return 90D (%)" DESC
LIMIT 10;
"""


def df_to_html_table(df: pd.DataFrame, empty_msg: str) -> str:
    if df.empty:
        return f"<p style='color:#666;'><i>{empty_msg}</i></p>"
    return df.to_html(index=False, border=0, classes="quant-table", na_rep="N/A")


def build_email_html(swing_df: pd.DataFrame, val_df: pd.DataFrame, mom_df: pd.DataFrame) -> str:
    today_str = datetime.now().strftime("%d %b %Y")
    return f"""
    <html>
    <head>
      <style>
        body {{ font-family: Arial, sans-serif; color: #222; line-height: 1.5; }}
        h2 {{ color: #1a365d; border-bottom: 2px solid #e2e8f0; padding-bottom: 6px; }}
        h3 {{ color: #2b6cb0; margin-top: 24px; }}
        .quant-table {{ border-collapse: collapse; width: 100%; font-size: 13px; margin-top: 8px; }}
        .quant-table th {{ background-color: #1a365d; color: #ffffff; padding: 8px; text-align: left; }}
        .quant-table td {{ border-bottom: 1px solid #e2e8f0; padding: 7px 8px; }}
        .quant-table tr:nth-child(even) {{ background-color: #f7fafc; }}
        .note {{ font-size: 12px; color: #718096; margin-top: 24px; }}
      </style>
    </head>
    <body>
      <h2>IDX LQ45 Daily Quant Watchlist — {today_str}</h2>
      <p>Ringkasan otomatis hasil screening harian dari database Neon PostgreSQL Anda.</p>

      <h3>1. Radar Swing: Dekat Area MA-20 (-2% s/d +5%) &amp; Volume Tertinggi</h3>
      <p style="font-size:12px;color:#4a5568;">Kandidat pantulan sehat di sekitar support MA-20. Perhatikan <b>Vol Ratio &gt; 1.2x</b> sebagai konfirmasi minat beli.</p>
      {df_to_html_table(swing_df, "Tidak ada saham di rentang -2% s/d +5% dari MA-20 hari ini.")}

      <h3>2. Screener Value + Quality (P/E &lt; 15 &amp; ROE &gt; 15%)</h3>
      <p style="font-size:12px;color:#4a5568;">Kandidat emiten bervaluasi wajar dengan profitabilitas kuat untuk rotasi modal.</p>
      {df_to_html_table(val_df, "Tidak ada data fundamental yang memenuhi kriteria.")}

      <h3>3. Top 10 Momentum Return &amp; Risiko Volatilitas (90 Hari)</h3>
      <p style="font-size:12px;color:#4a5568;">Gunakan kolom <b>Ann Vol 90D (%)</b> untuk menyesuaikan jarak stop-loss dan ukuran lot.</p>
      {df_to_html_table(mom_df, "Data return 90 hari belum tersedia.")}

      <p class="note">Dikirim otomatis oleh IDX LQ45 Quant ETL Pipeline (GitHub Actions + Neon PostgreSQL). Bersifat screening data kuantitatif, bukan rekomendasi mutlak beli/jual.</p>
    </body>
    </html>
    """


def send_daily_report() -> None:
    db_url = os.getenv("DATABASE_URL")
    sender = os.getenv("EMAIL_SENDER")
    password = os.getenv("EMAIL_APP_PASSWORD")
    receiver = os.getenv("EMAIL_RECEIVER")

    if not all([db_url, sender, password, receiver]):
        raise ValueError("Pastikan DATABASE_URL, EMAIL_SENDER, EMAIL_APP_PASSWORD, dan EMAIL_RECEIVER sudah diatur.")

    engine = create_engine(db_url)
    with engine.connect() as conn:
        swing_df = pd.read_sql(text(QUERY_SWING_RADAR), conn)
        val_df = pd.read_sql(text(QUERY_VALUE_QUALITY), conn)
        mom_df = pd.read_sql(text(QUERY_MOMENTUM_RISK), conn)

    html_body = build_email_html(swing_df, val_df, mom_df)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"[IDX Quant Radar] Daily Watchlist Insight - {datetime.now().strftime('%Y-%m-%d')}"
    msg["From"] = sender
    msg["To"] = receiver
    msg.attach(MIMEText(html_body, "html"))
    
    sender = sender.strip()
    password = password.replace(" ", "").strip()
    receiver = receiver.strip()
    
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as server:
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(sender, password)
        server.sendmail(sender, [receiver], msg.as_string())

    print(f"Email insight harian berhasil dikirim ke {receiver}.")


if __name__ == "__main__":
    send_daily_report()