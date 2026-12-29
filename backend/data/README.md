# Thư mục Dữ liệu Excel của Shop (Không commit lên Git)

Để bảo vệ thông tin cá nhân khách hàng (SĐT, địa chỉ thật trong bảng đơn hàng), các file `.xlsx` gốc được loại trừ qua `.gitignore`.

Khi chạy cục bộ hoặc build Docker với dữ liệu thực của shop, hãy đặt 3 file Excel (export từ Google Sheets) vào đúng thư mục này:
- `ton_kho_07_2024.xlsx` (Bảng tồn kho `TỔNG KHO` + sổ chi tiết)
- `thang_5.xlsx` (Bảng tổng hợp đơn hàng tháng + sheet `dtdk`)
- `bang_lam_viec.xlsx` (Bảng chấm công ca trực theo khung giờ)

Nếu không đặt các file Excel này, hệ thống vẫn khởi chạy bình thường với dữ liệu mặc định (nhân viên, 5 kênh bán hàng, bảng size, mẫu trả lời nhanh, tri thức RAG và các dữ liệu giám sát).
