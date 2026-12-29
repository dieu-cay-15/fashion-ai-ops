# Fashion AI-Ops (v3 Omnichannel & Production Scale) — Chatbot LLM Đa Kênh, Pancake UI & Kho Vận GHTK

Nền tảng quản trị bán hàng quần áo online đa kênh chuẩn Production: **Đa Fanpage Facebook, Zalo OA, Shopee, TikTok Shop**, **OpenAI `gpt-4o-mini` (Chat + Tool Calling + Vision)**, **GHTK + GHN/VNPost**, **Alembic Migrations + Redis Async Worker + Dead-Letter Queue** và **Trung tâm Cảnh báo Telegram**.

## Tài khoản đăng nhập mặc định (JWT RBAC 3 nhóm quyền)
| Vai trò | Tài khoản | Mật khẩu | Phạm vi truy cập |
| :--- | :--- | :--- | :--- |
| **Chủ shop (Admin)** | `admin` | `admin123` | Toàn quyền: Giá vốn, P&L Đa kênh, BI Bot #3, `/monitoring` (DLQ/Telegram/Audit/Budget), Quản lý Đa Kênh, CRUD Nhân sự, Admin Audit QA |
| **Nhân viên QA / Sale** | `gia` | `qa123` | Livechat Đa kênh (FB Pages & Zalo OA), duyệt Hybrid/Co-pilot, Rà soát QA AI, Tạo đơn (giữ chỗ), Chấm công & Lương cá nhân *(ẩn Giá vốn & P&L)* |
| **Nhân viên Kho vận** | `hang` | `kho123` | Tồn kho (giữ chỗ/Safety Stock), Đồng bộ tồn Shopee/TikTok, Sổ kho, Toa xưởng, GHTK/GHN/VNPost, Chatbot #2 & Lương cá nhân *(ẩn Giá vốn & P&L)* |

## Các tính năng nổi bật (v1 → Pilot v2 → Scale v3)
1. **Hợp nhất Đa Kênh (`sales_channels`):** Quản lý nhiều Fanpage Facebook, Zalo OA, Shopee và TikTok Shop trên 1 màn hình; **chia hội thoại xoay vòng Round-Robin** giống Pancake.vn (ưu tiên nhân viên đang có ca trực hôm nay).
2. **Đồng bộ Tồn kho Đa kênh + Tồn đệm an toàn (Safety Stock Buffer):** Chung 1 kho duy nhất; Facebook/Zalo thấy tồn khả dụng thực (`current - reserved`), còn khi đẩy tồn lên Shopee/TikTok tự động trừ `safety_stock_buffer` (3–5 sp) chống quá bán.
3. **P&L Đa kênh & Chatbot #3 BI Analyst:** Theo dõi doanh thu, giá vốn, ship, `CP QC` và **Phí sàn (`platform_fee_vnd`)**; so sánh lãi ròng giữa các Fanpage & sàn TMĐT trên `/analytics`.
4. **Độ tin cậy Production (Alembic + Redis Worker + Idempotency + DLQ):** Khóa trùng lặp `webhook_events.event_uid`, lưu lỗi vào Dead-Letter Queue có nút **Retry 1-click** trên `/monitoring`.
5. **Trung tâm Cảnh báo Telegram & Hạn mức OpenAI (`/monitoring`):** Cảnh báo tức thời khi lỗi Webhook/DLQ, sắp hết/hết hàng, GHTK delay/hoàn, chạm 80%/100% trần ngân sách OpenAI ngày (tự hạ về Co-pilot), cộng **báo cáo tổng kết P&L lúc 21:00 hàng tối**.
6. **Quản trị Nhân sự (Staff CRUD) & System Audit Log:** Tạo/khóa/đổi quyền/reset mật khẩu nhân viên ngay trên `/settings` và ghi vết mọi thay đổi nhạy cảm.

## Khởi chạy cục bộ (Demo/Local)
```powershell
cd c:\Users\Administrator\gia\fashion-ai-ops\backend
.\.venv\Scripts\alembic.exe upgrade head
cd ..
.\start_demo.ps1
```
Truy cập **http://localhost:3000** (tự động chuyển sang `/login`).

## Triển khai Production (PostgreSQL + Redis + Worker + Cloudflare Tunnel HTTPS)
1. Sao chép `backend/.env.example` sang `.env` và điền `OPENAI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `FB_PAGE_ACCESS_TOKEN`, `GHTK_API_TOKEN`, `JWT_SECRET`, `CLOUDFLARE_TUNNEL_TOKEN`.
2. Chạy toàn bộ hệ thống (Backend tự chạy `alembic upgrade head` trước khi mở API + Worker chạy hàng đợi Redis & lịch báo cáo 21:00):
   ```powershell
   docker compose --profile tunnel up -d --build
   ```
3. Đăng ký backup PostgreSQL tự động 02:00 sáng hàng ngày:
   ```powershell
   schtasks /create /tn "FashionAIOps_DailyBackup" /tr "powershell -ExecutionPolicy Bypass -File c:\Users\Administrator\gia\fashion-ai-ops\scripts\backup_pg.ps1" /sc daily /st 02:00
   ```
