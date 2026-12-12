# Keyword để tìm & xuất dữ liệu ngách nhạc không lời (12/2026)

Mục đích: bạn tự tìm trên YouTube / vidIQ / công cụ của bạn, xuất dữ liệu kênh + video, rồi gửi lại để chạy cuộc thảo luận tiếp theo với số liệu đầy đủ (đặc biệt **ngày tạo kênh** và **lịch sử đăng video**).

## A. 7 ngách ưu tiên (Top 5 + 2 dự bị của báo cáo 12/12/2026)

| # | Ngách | Keyword chính | Keyword nhánh con / long-tail |
|---|---|---|---|
| 1 | Nhạc ngủ không lời | `sleep music`, `deep sleep music` | `relaxing sleep music`, `sleep music no ads`, `dark screen sleep music`, `fall asleep fast music`, `8 hours sleep music`, `sleep music for deep sleep` |
| 2 | Lofi có nhận diện riêng | `lofi hip hop`, `lofi beats` | `rainy night lofi`, `lofi rain`, `violin lofi`, `cello lofi`, `violin hip hop`, `japanese lofi`, `city pop lofi`, `late night lofi` |
| 3 | Café jazz / vintage noir | `coffee shop jazz`, `relaxing jazz` | `cafe jazz music`, `vintage jazz`, `noir jazz`, `smooth jazz saxophone`, `bossa nova cafe`, `jazz for study`, `fireplace jazz`, `kissaten jazz` |
| 4 | Fantasy / ancient ambience & tavern | `fantasy ambience`, `medieval music` | `tavern music`, `celtic fantasy music`, `skyrim ambience`, `desert ambient music`, `viking music`, `dnd tavern music`, `elven music` |
| 5 | Synthwave 80s night drive | `synthwave mix`, `retrowave` | `80s night drive music`, `chillwave`, `vaporwave mix`, `cyberpunk music`, `outrun music`, `darksynth` |
| 6 | Neo-classical / dark academia (dự bị) | `dark academia music`, `neoclassical piano` | `dark academia playlist`, `adagio cello piano`, `classical music for studying`, `melancholic piano`, `rachmaninoff style` |
| 7 | Japanese zen (dự bị) | `japanese zen music`, `japanese ambient music` | `shakuhachi flute music`, `koto music`, `samurai meditation music`, `zen garden music`, `japanese tea house music` |

## B. Ngách đã loại (chỉ quét nếu muốn đối chiếu)

| Ngách | Keyword |
|---|---|
| Tần số chữa lành | `432hz`, `528hz`, `solfeggio frequencies`, `healing frequency music` |
| Guitar | `relaxing guitar music`, `acoustic guitar instrumental`, `fingerstyle guitar` |
| Epic / cinematic | `epic music`, `cinematic orchestral music`, `epic battle music` |
| Spa / yoga | `spa music`, `yoga music`, `massage music` |
| Piano chung | `relaxing piano music`, `piano for sleep`, `soft piano` |
| Ambient / focus | `ambient music`, `space ambient`, `focus music`, `deep focus music` |

## C. Mẫu dữ liệu cần xuất (CSV / Excel / Google Sheet đều được)

**Bảng 1 — Video** (mỗi keyword lấy 20–50 video dài, sắp theo lượt xem, đăng trong 12 tháng gần nhất):

```
keyword, video_title, video_id_or_url, channel_name, channel_id, published_date, views, duration, vph(nếu có)
```

**Bảng 2 — Kênh** (mỗi kênh xuất hiện trong Bảng 1):

```
channel_name, channel_id, channel_created_date, first_video_date, subscribers, total_videos, videos_last_30d, videos_last_90d, views_last_30d, views_last_365d, median_views_last_15_videos, uses_ai_disclosed(có/không)
```

Ghi chú:
- `channel_created_date` và `first_video_date` là quan trọng nhất: kênh tạo lâu nhưng mới đăng video gần đây là "kênh cũ đổi hướng", không tính là kênh lâu năm.
- `median_views_last_15_videos` cho biết view có đều không (tránh kênh chỉ có 1 video ăn may).
- Không cần đủ mọi cột; cột nào công cụ của bạn không có thì để trống.
