import os
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()

QUERY_IHSG = """
WITH ihsg AS (
    SELECT
        trade_date,
        close,
        LAG(close) OVER (ORDER BY trade_date) AS prev_close
    FROM fact_daily_ohlcv
    WHERE ticker = '^JKSE'
    ORDER BY trade_date DESC
    LIMIT 2
)
SELECT
    trade_date,
    ROUND(close::NUMERIC, 0) AS close,
    ROUND(((close / NULLIF(prev_close, 0) - 1) * 100)::NUMERIC, 2) AS chg_1d_pct
FROM ihsg
ORDER BY trade_date DESC
LIMIT 1;
"""

QUERY_SWING_RADAR = """
WITH calc AS (
    SELECT
        ticker,
        trade_date,
        close,
        LAG(close) OVER (PARTITION BY ticker ORDER BY trade_date) AS prev_close,
        volume,
        AVG(close) OVER (PARTITION BY ticker ORDER BY trade_date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS ma20,
        AVG(volume) OVER (PARTITION BY ticker ORDER BY trade_date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS avg_vol20
    FROM fact_daily_ohlcv
    WHERE ticker != '^JKSE'
)
SELECT
    REPLACE(ticker, '.JK', '') AS ticker,
    trade_date,
    ROUND(close::NUMERIC, 0) AS close,
    ROUND(ma20::NUMERIC, 0) AS ma20,
    ROUND(((close / NULLIF(prev_close, 0) - 1) * 100)::NUMERIC, 2) AS chg_1d_pct,
    ROUND(((close / NULLIF(ma20, 0) - 1) * 100)::NUMERIC, 2) AS dist_ma20_pct,
    ROUND((volume / NULLIF(avg_vol20, 0))::NUMERIC, 2) AS vol_ratio
FROM calc
WHERE trade_date = (SELECT MAX(trade_date) FROM fact_daily_ohlcv WHERE ticker != '^JKSE')
  AND close >= ma20 * 0.98
  AND close <= ma20 * 1.05
ORDER BY vol_ratio DESC NULLS LAST
LIMIT 7;
"""

QUERY_VALUE_QUALITY = """
SELECT
    REPLACE(f.ticker, '.JK', '') AS ticker,
    COALESCE(t.sector, '-') AS sector,
    ROUND(f.trailing_pe::NUMERIC, 1) AS pe,
    CASE
        WHEN f.price_to_book IS NULL OR f.price_to_book <= 0 OR f.price_to_book > 100 THEN NULL
        ELSE ROUND(f.price_to_book::NUMERIC, 2)
    END AS pbv,
    ROUND((f.return_on_equity * 100)::NUMERIC, 1) AS roe_pct,
    CASE
        WHEN f.dividend_yield IS NULL THEN 0
        WHEN f.dividend_yield > 1 THEN ROUND(f.dividend_yield::NUMERIC, 2)
        ELSE ROUND((f.dividend_yield * 100)::NUMERIC, 2)
    END AS div_yield_pct
FROM fact_fundamentals f
JOIN dim_tickers t ON f.ticker = t.ticker
WHERE f.as_of_date = (SELECT MAX(as_of_date) FROM fact_fundamentals)
  AND f.trailing_pe > 0 AND f.trailing_pe < 15
  AND f.return_on_equity > 0.15
ORDER BY f.return_on_equity DESC
LIMIT 5;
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
    REPLACE(ticker, '.JK', '') AS ticker,
    ROUND((AVG(ret) * 252 * 100)::NUMERIC, 1) AS ann_ret_pct,
    ROUND((STDDEV(ret) * SQRT(252) * 100)::NUMERIC, 1) AS ann_vol_pct
FROM daily_ret
WHERE ret IS NOT NULL
GROUP BY ticker
ORDER BY ann_ret_pct DESC
LIMIT 5;
"""


def fmt_rp(val) -> str:
    if pd.isna(val):
        return "-"
    return f"Rp{int(round(float(val))):,}".replace(",", ".")


def fmt_num(val, suffix: str = "", signed: bool = False) -> str:
    if pd.isna(val):
        return "N/A"
    num = float(val)
    sign = "+" if (signed and num > 0) else ""
    return f"{sign}{num:.2f}{suffix}" if suffix == "x" else f"{sign}{num:.1f}{suffix}"


def badge(text_label: str, bg: str, color: str) -> str:
    return (
        f"<span style='display:inline-block;padding:3px 8px;border-radius:12px;"
        f"font-size:11px;font-weight:600;background-color:{bg};color:{color};white-space:nowrap;'>"
        f"{text_label}</span>"
    )


def render_swing_rows(df: pd.DataFrame) -> str:
    if df.empty:
        return "<tr><td colspan='5' style='padding:14px;text-align:center;color:#64748b;'>Tidak ada kandidat di dekat area MA-20 hari ini.</td></tr>"

    rows_html = []
    for _, r in df.iterrows():
        chg = 0.0 if pd.isna(r["chg_1d_pct"]) else float(r["chg_1d_pct"])
        vol = 0.0 if pd.isna(r["vol_ratio"]) else float(r["vol_ratio"])

        chg_color = "#15803d" if chg > 0 else ("#b91c1c" if chg < 0 else "#475569")
        if vol >= 1.2 and chg >= 0:
            sig = badge("🔥 Prioritas", "#dcfce7", "#166534")
        elif vol >= 1.2 and chg < 0:
            sig = badge("⚠️ Tekanan Jual", "#fee2e2", "#991b1b")
        else:
            sig = badge("👀 Pantau", "#f1f5f9", "#475569")

        rows_html.append(f"""
        <tr style="border-bottom:1px solid #e2e8f0;">
            <td style="padding:10px 8px;font-weight:700;color:#0f172a;">{r['ticker']}</td>
            <td style="padding:10px 8px;text-align:right;color:#1e293b;">
                {fmt_rp(r['close'])}<br>
                <span style="font-size:11px;color:#64748b;">MA20: {fmt_rp(r['ma20'])}</span>
            </td>
            <td style="padding:10px 8px;text-align:right;font-weight:600;color:{chg_color};">
                {fmt_num(chg, '%', signed=True)}
            </td>
            <td style="padding:10px 8px;text-align:right;font-weight:600;color:#0f172a;">
                {fmt_num(vol, 'x')}
            </td>
            <td style="padding:10px 8px;text-align:center;">{sig}</td>
        </tr>
        """)
    return "".join(rows_html)


def render_value_rows(df: pd.DataFrame) -> str:
    if df.empty:
        return "<tr><td colspan='5' style='padding:14px;text-align:center;color:#64748b;'>Belum ada data fundamental yang memenuhi kriteria.</td></tr>"

    rows_html = []
    for _, r in df.iterrows():
        pbv_str = "N/A" if pd.isna(r["pbv"]) else f"{float(r['pbv']):.2f}x"
        rows_html.append(f"""
        <tr style="border-bottom:1px solid #e2e8f0;">
            <td style="padding:10px 8px;">
                <span style="font-weight:700;color:#0f172a;">{r['ticker']}</span><br>
                <span style="font-size:11px;color:#64748b;">{r['sector']}</span>
            </td>
            <td style="padding:10px 8px;text-align:right;color:#1e293b;">{fmt_num(r['pe'], 'x')}</td>
            <td style="padding:10px 8px;text-align:right;color:#1e293b;">{pbv_str}</td>
            <td style="padding:10px 8px;text-align:right;font-weight:600;color:#15803d;">{fmt_num(r['roe_pct'], '%')}</td>
            <td style="padding:10px 8px;text-align:right;color:#1e293b;">{fmt_num(r['div_yield_pct'], '%')}</td>
        </tr>
        """)
    return "".join(rows_html)


def render_momentum_rows(df: pd.DataFrame) -> str:
    if df.empty:
        return "<tr><td colspan='4' style='padding:14px;text-align:center;color:#64748b;'>Data momentum 90 hari belum tersedia.</td></tr>"

    rows_html = []
    for _, r in df.iterrows():
        vol = 0.0 if pd.isna(r["ann_vol_pct"]) else float(r["ann_vol_pct"])
        if vol < 25:
            risk_badge = badge("🟢 Tenang", "#dcfce7", "#166534")
        elif vol <= 45:
            risk_badge = badge("🟡 Sedang", "#fef9c3", "#854d0e")
        else:
            risk_badge = badge("🔴 Liar", "#fee2e2", "#991b1b")

        rows_html.append(f"""
        <tr style="border-bottom:1px solid #e2e8f0;">
            <td style="padding:10px 8px;font-weight:700;color:#0f172a;">{r['ticker']}</td>
            <td style="padding:10px 8px;text-align:right;font-weight:600;color:#15803d;">{fmt_num(r['ann_ret_pct'], '%', signed=True)}</td>
            <td style="padding:10px 8px;text-align:right;color:#475569;">{fmt_num(vol, '%')}</td>
            <td style="padding:10px 8px;text-align:center;">{risk_badge}</td>
        </tr>
        """)
    return "".join(rows_html)


def build_email_html(
    ihsg_df: pd.DataFrame,
    swing_df: pd.DataFrame,
    val_df: pd.DataFrame,
    mom_df: pd.DataFrame,
) -> str:
    today_str = datetime.now().strftime("%d %b %Y")

    if not ihsg_df.empty:
        ihsg_close = f"{int(round(float(ihsg_df.iloc[0]['close']))):,}".replace(",", ".")
        ihsg_chg = float(ihsg_df.iloc[0]["chg_1d_pct"]) if not pd.isna(ihsg_df.iloc[0]["chg_1d_pct"]) else 0.0
        ihsg_chg_str = f"{'+' if ihsg_chg > 0 else ''}{ihsg_chg:.2f}%"
        ihsg_color = "#15803d" if ihsg_chg >= 0 else "#b91c1c"
        data_date = str(ihsg_df.iloc[0]["trade_date"])
    else:
        ihsg_close, ihsg_chg_str, ihsg_color, data_date = "-", "-", "#475569", today_str

    priority_count = 0
    if not swing_df.empty:
        priority_count = int(((swing_df["vol_ratio"] >= 1.2) & (swing_df["chg_1d_pct"] >= 0)).sum())

    return f"""
    <!DOCTYPE html>
    <html>
    <body style="margin:0;padding:16px;background-color:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;color:#1e293b;">
      <div style="max-width:640px;margin:0 auto;background-color:#ffffff;border-radius:12px;overflow:hidden;box-shadow:0 2px 8px rgba(15,23,42,0.08);">

        <!-- HEADER -->
        <div style="background-color:#0f172a;padding:24px 24px 20px 24px;color:#ffffff;">
          <div style="font-size:12px;text-transform:uppercase;letter-spacing:1px;color:#94a3b8;font-weight:600;">IDX LQ45 Quant Radar</div>
          <h1 style="margin:6px 0 4px 0;font-size:22px;font-weight:700;color:#ffffff;">Ringkasan Watchlist Harian</h1>
          <div style="font-size:13px;color:#cbd5e1;">Data penutupan bursa: <b>{data_date}</b></div>
        </div>

        <!-- SUMMARY CARDS -->
        <div style="padding:18px 24px 8px 24px;">
          <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:separate;border-spacing:8px 0;">
            <tr>
              <td width="50%" style="background-color:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px 14px;">
                <div style="font-size:11px;color:#64748b;text-transform:uppercase;font-weight:600;">IHSG (^JKSE)</div>
                <div style="font-size:18px;font-weight:700;color:#0f172a;margin-top:4px;">
                  {ihsg_close} <span style="font-size:13px;color:{ihsg_color};">({ihsg_chg_str})</span>
                </div>
              </td>
              <td width="50%" style="background-color:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px 14px;">
                <div style="font-size:11px;color:#64748b;text-transform:uppercase;font-weight:600;">Kandidat Prioritas</div>
                <div style="font-size:18px;font-weight:700;color:#15803d;margin-top:4px;">
                  {priority_count} Saham <span style="font-size:12px;font-weight:400;color:#64748b;">(Naik + Vol &ge; 1.2x)</span>
                </div>
              </td>
            </tr>
          </table>
        </div>

        <!-- CONTENT -->
        <div style="padding:12px 24px 24px 24px;">

          <!-- SECTION 1 -->
          <h2 style="margin:18px 0 4px 0;font-size:16px;color:#0f172a;">1. 🎯 Radar Swing &amp; Intraday (Dekat MA-20)</h2>
          <p style="margin:0 0 10px 0;font-size:12px;color:#64748b;">
            Fokus cek chart saham berlabel <b>🔥 Prioritas</b> (harga dekat pijakan MA-20, menguat, dan volume ramai).
          </p>
          <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;font-size:13px;">
            <thead>
              <tr style="background-color:#f8fafc;border-top:1px solid #cbd5e1;border-bottom:1px solid #cbd5e1;color:#475569;font-size:11px;text-transform:uppercase;">
                <th style="padding:8px;text-align:left;">Saham</th>
                <th style="padding:8px;text-align:right;">Harga / MA20</th>
                <th style="padding:8px;text-align:right;">Hari Ini</th>
                <th style="padding:8px;text-align:right;">Volume</th>
                <th style="padding:8px;text-align:center;">Sinyal</th>
              </tr>
            </thead>
            <tbody>
              {render_swing_rows(swing_df)}
            </tbody>
          </table>

          <!-- SECTION 2 -->
          <h2 style="margin:26px 0 4px 0;font-size:16px;color:#0f172a;">2. 💎 Top 5 Saham Murah &amp; Sehat</h2>
          <p style="margin:0 0 10px 0;font-size:12px;color:#64748b;">
            Valuasi wajar (P/E &lt; 15x) dengan profitabilitas tinggi (ROE &gt; 15%). Tetap cek ulang di aplikasi sekuritas.
          </p>
          <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;font-size:13px;">
            <thead>
              <tr style="background-color:#f8fafc;border-top:1px solid #cbd5e1;border-bottom:1px solid #cbd5e1;color:#475569;font-size:11px;text-transform:uppercase;">
                <th style="padding:8px;text-align:left;">Saham</th>
                <th style="padding:8px;text-align:right;">P/E</th>
                <th style="padding:8px;text-align:right;">P/BV</th>
                <th style="padding:8px;text-align:right;">ROE</th>
                <th style="padding:8px;text-align:right;">Dividen</th>
              </tr>
            </thead>
            <tbody>
              {render_value_rows(val_df)}
            </tbody>
          </table>

          <!-- SECTION 3 -->
          <h2 style="margin:26px 0 4px 0;font-size:16px;color:#0f172a;">3. ⚡ Top 5 Momentum &amp; Karakter Risiko (90 Hari)</h2>
          <p style="margin:0 0 10px 0;font-size:12px;color:#64748b;">
            Saham dengan label <b>🔴 Liar</b> bergerak sangat cepat—gunakan ukuran lot lebih kecil dan stop-loss disiplin.
          </p>
          <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;font-size:13px;">
            <thead>
              <tr style="background-color:#f8fafc;border-top:1px solid #cbd5e1;border-bottom:1px solid #cbd5e1;color:#475569;font-size:11px;text-transform:uppercase;">
                <th style="padding:8px;text-align:left;">Saham</th>
                <th style="padding:8px;text-align:right;">Return (Thn)</th>
                <th style="padding:8px;text-align:right;">Volatilitas</th>
                <th style="padding:8px;text-align:center;">Karakter</th>
              </tr>
            </thead>
            <tbody>
              {render_momentum_rows(mom_df)}
            </tbody>
          </table>

        </div>

        <!-- FOOTER -->
        <div style="background-color:#f8fafc;padding:14px 24px;border-top:1px solid #e2e8f0;font-size:11px;color:#64748b;text-align:center;">
          Dikirim otomatis oleh <b>IDX LQ45 Quant ETL Pipeline</b> (GitHub Actions + Neon PostgreSQL).<br>
          Bersifat screening kuantitatif awal, bukan rekomendasi mutlak beli/jual.
        </div>

      </div>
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

    if db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+psycopg://", 1)

    engine = create_engine(db_url)
    with engine.connect() as conn:
        ihsg_df = pd.read_sql(text(QUERY_IHSG), conn)
        swing_df = pd.read_sql(text(QUERY_SWING_RADAR), conn)
        val_df = pd.read_sql(text(QUERY_VALUE_QUALITY), conn)
        mom_df = pd.read_sql(text(QUERY_MOMENTUM_RISK), conn)

    html_body = build_email_html(ihsg_df, swing_df, val_df, mom_df)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"[IDX Quant Radar] Watchlist Harian - {datetime.now().strftime('%d %b %Y')}"
    msg["From"] = sender.strip()
    msg["To"] = receiver.strip()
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