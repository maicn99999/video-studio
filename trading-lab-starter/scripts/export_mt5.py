"""
Xuất dữ liệu nến lịch sử từ MetaTrader 5 ra CSV (chạy trên máy Windows có MT5).

Cài đặt (1 lần):
    pip install MetaTrader5 pandas

Cách dùng:
    1. Mở MT5 và đăng nhập tài khoản (demo hoặc thật — script CHỈ ĐỌC dữ liệu giá, không đặt lệnh).
    2. python export_mt5.py
    3. File CSV nằm trong thư mục data/ -> commit & push lên repo trading-lab.

Muốn tự động: dùng Windows Task Scheduler chạy script này + "git add data && git commit -m data && git push" mỗi ngày.
"""
from datetime import datetime, timezone
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

# ====== CHỈNH Ở ĐÂY ======
SYMBOLS = ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY"]   # đổi theo tên symbol của broker (vd. "XAUUSDm")
TIMEFRAMES = {"M5": mt5.TIMEFRAME_M5, "M15": mt5.TIMEFRAME_M15, "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4, "D1": mt5.TIMEFRAME_D1}
DATE_FROM = datetime(2018, 1, 1, tzinfo=timezone.utc)
OUT_DIR = Path(__file__).resolve().parent.parent / "data"
# =========================


def main() -> None:
    if not mt5.initialize():
        raise SystemExit(f"Không kết nối được MT5: {mt5.last_error()} — hãy mở MT5 và đăng nhập trước.")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    date_to = datetime.now(timezone.utc)
    info = mt5.account_info()
    print(f"Broker: {info.company if info else '?'} | server: {info.server if info else '?'}")

    for sym in SYMBOLS:
        if not mt5.symbol_select(sym, True):
            print(f"[bỏ qua] {sym}: không có symbol này ở broker")
            continue
        si = mt5.symbol_info(sym)
        for tf_name, tf in TIMEFRAMES.items():
            rates = mt5.copy_rates_range(sym, tf, DATE_FROM, date_to)
            if rates is None or len(rates) == 0:
                print(f"[trống] {sym} {tf_name}: {mt5.last_error()} (thử tăng 'Max bars in chart' trong Tools > Options > Charts)")
                continue
            df = pd.DataFrame(rates)
            df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)  # giờ server broker, lưu dạng UTC-naive của MT5
            df = df.rename(columns={"tick_volume": "volume"})[["time", "open", "high", "low", "close", "volume", "spread", "real_volume"]]
            out = OUT_DIR / f"{sym}_{tf_name}.csv"
            df.to_csv(out, index=False)
            print(f"[ok] {out.name}: {len(df):,} nến, {df['time'].iloc[0]} → {df['time'].iloc[-1]}")
        # metadata symbol để backtest tính đúng pip/point, hợp đồng
        meta = {"symbol": sym, "digits": si.digits, "point": si.point, "contract_size": si.trade_contract_size,
                "spread_points_now": si.spread, "currency_profit": si.currency_profit}
        pd.DataFrame([meta]).to_csv(OUT_DIR / f"{sym}_meta.csv", index=False)

    mt5.shutdown()
    print("Xong. Lưu ý: dữ liệu M1/M5 nhiều năm có thể lớn — GitHub giới hạn 100 MB/file.")


if __name__ == "__main__":
    main()
