# Trend scout — tìm video hot theo ngách & báo cáo keyword

Công cụ chạy trên VPS, mỗi ngày tự tìm **video hot theo keyword của từng ngách** qua **YouTube Data API v3** và xuất báo cáo tối ưu content/keyword cho từng kênh: `reports/<kênh>/<YYYY-MM-DD>.md` + `.csv`.

> **Phạm vi:** chỉ đọc dữ liệu công khai qua API chính thức (`search.list`, `videos.list`, `channels.list`, `playlistItems.list`) và phụ đề công khai (`youtube-transcript-api`).
> Công cụ **không** đăng nhập tài khoản, **không** điều khiển trình duyệt, **không** xem video hay tạo lượt xem/tương tác.

## Cách hoạt động

1. Với mỗi keyword của kênh: `search.list` theo từng khung `publishedAfter` (mặc định 7 và 30 ngày) × từng kiểu sắp xếp (`order=viewCount`, `order=date`).
2. `videos.list` (gộp 50 id/lượt) → views, likes, bình luận, thời lượng, tag.
3. `channels.list` → subscriber, tổng views, playlist uploads của kênh.
4. `playlistItems.list` + `videos.list` → views của 10–20 video gần nhất mỗi kênh để tính **median**.
5. Tính chỉ số:
   - **Views/giờ** = views ÷ số giờ kể từ khi đăng (tối thiểu 1 giờ).
   - **Outlier score** = views video ÷ median views 10–20 video gần nhất của kênh đó.
   - **Tỉ lệ tương tác** = (likes + bình luận) ÷ views.
6. Xếp hạng theo outlier rồi views/giờ; lấy phụ đề cho top N → hook 30 giây đầu, cấu trúc (câu hỏi mở đầu, liệt kê bước, vị trí CTA, các phần), keyword lặp lại.
7. Báo cáo: top video, mẫu tiêu đề, tag/keyword nổi bật, độ dài tối ưu, khung giờ đăng (theo múi giờ kênh), 5 gợi ý chủ đề.

Ví dụ báo cáo (**dữ liệu giả lập**, không phải số liệu thật): [`examples/simulated-reports/bep-nha-nhanh/2026-12-07.md`](examples/simulated-reports/bep-nha-nhanh/2026-12-07.md).

## Cài đặt trên VPS

Yêu cầu Python 3.11+.

```bash
cd /opt/video-studio/tools/trend_scout        # thư mục của bạn
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# tuỳ chọn: pip install -r requirements-llm.txt   (tóm tắt bằng Claude)

cp .env.example .env
nano .env        # điền YOUTUBE_API_KEY hoặc YOUTUBE_API_KEYS=key1,key2
chmod 600 .env
```

Lấy API key: Google Cloud Console → tạo project → bật **YouTube Data API v3** → *Credentials* → *API key* (nên giới hạn key chỉ cho YouTube Data API và IP của VPS). File `.env` đã nằm trong `.gitignore`, **không commit**.

## Cấu hình ngách — `config/niches.yaml`

```yaml
defaults:
  region: VN               # regionCode
  language: vi             # relevanceLanguage
  timezone: Asia/Ho_Chi_Minh
  windows_days: [7, 30]
  orders: [viewCount, date]
  max_results: 25          # video mỗi lượt search (1–50)
  top_n: 20                # số video trong báo cáo
  transcript_top_n: 5      # lấy phụ đề cho N video đầu
  outlier_sample: 15       # 10–20 video gần nhất để tính median

channels:
  - slug: bep-nha-nhanh    # tên thư mục báo cáo
    name: Bếp Nhà Nhanh
    niche: Nấu ăn nhanh tại nhà
    keywords: [nấu ăn nhanh, món ăn sáng dễ làm]
    top_n: 15              # ghi đè giá trị mặc định
```

Các khoá khác: `transcript_languages`, `max_baseline_channels` (giới hạn số kênh được tính outlier để tiết kiệm quota), `min_views`, mục `quota` và `cache` (xem file mẫu).

## Chạy

```bash
python -m trend_scout estimate                 # ước tính quota, không gọi API
python -m trend_scout run                      # chạy tất cả kênh
python -m trend_scout --channel bep-nha-nhanh run --date 2026-12-07
python -m trend_scout --simulate run           # chạy thử với API giả lập (không cần key)
```

Tuỳ chọn của `run`: `--out <thư mục>`, `--force` (chạy dù ước tính vượt quota còn lại), `--no-transcripts`, `--no-cache`. Mã thoát: `0` ok, `1` lỗi API, `2` thiếu quota, `3` lỗi cấu hình/thiếu key.

## Quản lý quota (10.000 đơn vị/ngày/key)

| Lệnh | Chi phí |
|---|---|
| `search.list` | 100 đơn vị |
| `videos.list`, `channels.list`, `playlistItems.list` | 1 đơn vị / lượt (tối đa 50 id) |

- **Ước tính trước khi chạy:** `run` luôn in ước tính (giới hạn trên) và **dừng** nếu vượt quota còn lại, trừ khi có `--force`. Mỗi keyword với cấu hình mặc định tốn ~400 đơn vị cho search, cộng vài chục đơn vị cho thống kê.
- **Cache** (`cache/`): kết quả search (12h), video (6h), kênh (24h), uploads (12h), phụ đề (7 ngày). `publishedAfter` được làm tròn về 00:00 UTC nên chạy lại trong ngày gần như không tốn quota.
- **Sổ quota** (`state/quota.json`): ghi số đơn vị đã dùng theo từng key (chỉ lưu dấu vân tay SHA-256, không lưu key), reset theo nửa đêm giờ Thái Bình Dương như YouTube; mỗi key chừa `safety_margin`.
- **Xoay key:** khai báo `YOUTUBE_API_KEYS=key1,key2`. Khi key hết hạn mức (theo sổ hoặc API trả `quotaExceeded`/`keyInvalid`), công cụ tự chuyển sang key tiếp theo. Lưu ý điều khoản của Google về việc dùng nhiều project để vượt hạn mức — cách đúng là xin tăng quota cho project.

## Chạy tự động bằng cron

`scripts/run_daily.sh` tự kích hoạt `.venv`, ghi log vào `logs/`, và dùng `flock` để tránh hai lần chạy chồng nhau.

```bash
crontab -e
# 06:15 sáng mỗi ngày theo giờ của VPS
15 6 * * * /opt/video-studio/tools/trend_scout/scripts/run_daily.sh
```

Kiểm tra múi giờ VPS bằng `timedatectl`. Quota YouTube reset lúc 0h giờ Thái Bình Dương (≈ 14–15h giờ Việt Nam); sổ quota tự tính theo mốc này.

## Tuỳ chọn: tóm tắt bằng LLM

Không bắt buộc. Khi bật, mỗi video có phụ đề được tóm tắt (hook, cấu trúc, lý do hiệu quả) và báo cáo có thêm 5 gợi ý chủ đề do LLM viết (bên cạnh gợi ý theo quy tắc).

```bash
pip install -r requirements-llm.txt
# trong .env
TREND_SCOUT_LLM=anthropic
ANTHROPIC_API_KEY=...
# TREND_SCOUT_LLM_MODEL=claude-opus-5-5   (mặc định)
# TREND_SCOUT_LLM_EFFORT=low
```

Nếu LLM lỗi/từ chối, báo cáo vẫn được tạo bình thường (bỏ qua phần LLM).

## Test

```bash
pip install -r requirements-dev.txt
pytest -q
```

Test dùng API YouTube **giả lập** (`trend_scout/fake_api.py`) — không cần key, không gọi mạng.

## Cấu trúc

```
tools/trend_scout/
├── config/niches.yaml      # cấu hình kênh/ngách
├── trend_scout/
│   ├── youtube.py          # client API (cache, xoay key, retry)
│   ├── quota.py            # sổ quota, ước tính chi phí
│   ├── metrics.py          # views/giờ, outlier, tương tác
│   ├── transcripts.py      # phụ đề + phân tích hook/cấu trúc
│   ├── analysis.py         # tiêu đề, tag, độ dài, giờ đăng, gợi ý chủ đề
│   ├── report.py           # xuất Markdown + CSV
│   ├── llm.py              # (tuỳ chọn) tóm tắt bằng Claude
│   ├── fake_api.py         # API giả lập cho test/--simulate
│   └── cli.py              # python -m trend_scout
├── scripts/run_daily.sh    # chạy bằng cron
├── examples/               # báo cáo mẫu từ dữ liệu giả lập
└── tests/
```
