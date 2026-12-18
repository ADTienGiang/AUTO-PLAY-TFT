# TFT-TOOL-V2

Ứng dụng hỗ trợ ĐTCL (TFT Season 19) thuần **Computer Vision (OpenCV)** + **PySide6 UI/Overlay** + **Win32 SendInput**. Không can thiệp memory game.

## Tính năng chính
- **Auto Mua Tướng (`F2`)**: Quét 5 ô cửa hàng theo mẫu tướng mục tiêu và tự động click mua, có chống mua trùng và kiểm tra focus cửa sổ game.
- **Xả Tiền / Roll-Down (`F3`)**: Tự mua tướng mục tiêu + nhấn `D` roll liên tục cho đến khi vàng chạm ngưỡng dừng (mặc định `2g`).
- **Slow Roll (`F4`)**: Tự mua tướng mục tiêu + chỉ nhấn `D` khi vàng `>= ngưỡng giữ + 2` (mặc định giữ mốc `50g` lợi tức).
- **Quét Shop & Gợi ý Đội Hình (`F5`)**: Quét toàn bộ 94 mẫu tướng trong shop + đọc vàng + xếp hạng đội hình meta phù hợp nhất từ `cache_meta_comps_s19.json`.
- **Cắt Mẫu Tướng Mới (`F6`)**: Kéo khung trên màn hình để thêm/ghi đè mẫu tướng mới trực tiếp vào `data/data_tuong/Mua_19/1920x1080/`.
- **Định Vị Vùng Cửa Hàng (`F7`) & Vùng Vàng (`F8`)**: Kéo chọn vùng trực quan (có vạch chia 5 ô cửa hàng và test OCR số vàng ngay khi kéo).
- **Overlay Trong Game (`F9`)**:
  - HUD nổi gọn nhẹ (kéo thả được) hiển thị trạng thái bot, vàng, đội hình + đồ chuẩn.
  - Lớp phủ xuyên chuột (`click-through`) tự vẽ khung highlight quanh tướng mục tiêu trong shop và tùy chọn vẽ lưới bàn cờ 4×7.
- **Xếp Bài & Đảo Bài 4×7 (`F10` / `F11`)**: Chỉnh sơ đồ `vitri_tuong.json` trên lưới hex 4×7, định vị bàn cờ (`F11`), tự kéo đảo vị trí trái ↔ phải (`F10`).
- **Tra Cứu Meta & Lõi Nâng Cấp**: Toàn bộ dữ liệu đội hình, trang bị chuẩn và lõi nâng cấp Mùa 19 có sẵn trong `data/`.

## Chạy nhanh
- Nhấn đúp `run.bat`, hoặc chạy qua PowerShell:
```powershell
cd D:\TOOL\TFT-TOOL-V2
$env:PYTHONPATH = "D:\TOOL\TFT-TOOL-V2\src"
.\.venv\Scripts\python.exe -m tft_tool.main
```

## Chạy bộ kiểm thử tự động
```powershell
cd D:\TOOL\TFT-TOOL-V2
.\.venv\Scripts\pytest.exe -v
```
