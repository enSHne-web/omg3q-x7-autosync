# Hướng Dẫn Bật Server Tự Cập Nhật Miễn Phí Trên GitHub Actions

Thư mục này chứa toàn bộ mã nguồn để chạy server tự động kiểm tra bản cập nhật nóng (hot-update) của **OMG 3Q X7** mỗi 2 tiếng, tự động Việt hóa và đẩy lên Hugging Face (`hoang213/X7-OMG3Q-VietSub`).

## Các bước cài đặt (chỉ làm 1 lần)

1. **Lấy Token Hugging Face (có quyền ghi):**
   - Vào https://huggingface.co/settings/tokens -> bấm **Create new token** -> chọn loại **Write** -> đặt tên (ví dụ `github-sync`) -> copy mã token (`hf_...`).

2. **Tạo Repository trên GitHub:**
   - Vào https://github.com/new -> tạo 1 repo mới (nên chọn **Public** để được chạy GitHub Actions miễn phí không giới hạn phút).
   - Đẩy toàn bộ các file trong thư mục `github_autosync` này lên repo vừa tạo (bao gồm cả thư mục ẩn `.github/workflows/auto_sync_hf.yml`).

3. **Thêm `HF_TOKEN` vào GitHub Secrets:**
   - Trong repo GitHub vừa tạo -> vào tab **Settings** -> **Secrets and variables** -> **Actions** -> bấm **New repository secret**.
   - **Name:** `HF_TOKEN`
   - **Secret:** dán mã `hf_...` vừa tạo ở bước 1 -> bấm **Add secret**.

4. **Chạy thử lần đầu:**
   - Vào tab **Actions** trên GitHub -> chọn **Auto Sync X7 OMG3Q HotUpdate to HuggingFace** -> bấm **Run workflow**.
   - Từ đó trở đi, cứ mỗi 2 tiếng GitHub sẽ tự động kiểm tra X7game; nếu có hot-update mới, gói tài nguyên Việt hóa sẽ tự động được đẩy lên Hugging Face và người tải mới dùng **APK v7** sẽ nhận luôn bản mới nhất.
