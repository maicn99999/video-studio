# trading-lab

Nghiên cứu & backtest chiến lược trên dữ liệu MT5. Claude xử lý tự động qua hàng đợi Notion "Việc cho Claude".

- `scripts/export_mt5.py` — chạy trên máy Windows có MT5 để xuất CSV vào `data/`.
- `data/` — CSV nến: `<SYMBOL>_<TF>.csv` (time, open, high, low, close, volume, spread, real_volume) + `<SYMBOL>_meta.csv`.
- `strategies/`, `reports/` — Claude tạo trên nhánh `claude/<mã-việc>`.

Chỉ nghiên cứu/backtest. Không kết nối tài khoản, không đặt lệnh thật.
