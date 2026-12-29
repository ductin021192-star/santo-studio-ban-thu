# Video AI Manager

Hệ thống Agent sản xuất video dọc 9:16 chạy trong Claude Code. Đạo diễn chỉ nói chuyện với Agent tổng.

**Bắt đầu:** mở phiên Claude Code mới trong thư mục này rồi gõ, ví dụ:
`/edit-video Dựng video 45 giây từ thư mục D:\Footage\can-ho-A, chia sẻ kinh nghiệm xem nhà, phong cách gon-sang`

| Thành phần | Ở đâu |
|---|---|
| Agent tổng | `.claude/skills/video-manager` (lệnh tắt `/edit-video`) |
| 8 AI chuyên môn | `.claude/agents/video-*.md` |
| Sổ điều phối, cổng duyệt, công cụ dựng | `video_ai/vam.py`, `video_ai/lib/` |
| Bộ nhớ chung (phong cách, từ điển) | `video_ai/memory/` |
| Bộ nhớ riêng (bài học, lịch sử) | `video_ai/memory/rieng/`, không vào git |
| Dự án video | `video_ai/projects/<tên>/`, không vào git |

**Quy trình:** nhập → phiên âm và xem footage (song song) → kịch bản → **đạo diễn duyệt** → dựng → âm thanh → đồ họa → kiểm định (lỗi thì giao lại đúng bộ phận, tối đa 3 vòng) → **đạo diễn duyệt** → đóng gói.

**Cài đặt:** cần FFmpeg và Python 3.10+, rồi `python video_ai/setup.py` (tải khoảng 3 GB model Whisper). Kiểm tra: `python video_ai/vam.py check`. Kiểm thử: `python video_ai/tests/test_core.py`.

Biến tùy chọn: `VAM_GPU=1` dùng card NVIDIA; `VAM_WHISPER_MODEL=medium` cho máy yếu.

**Máy nghe (tùy chọn):** `python video_ai/nghe.py <bản gốc> <bản mới>` so độ tự nhiên, tiếng tách, méo tiếng bằng [claude-ears](https://github.com/Fahad-Sajeem/claude-ears) (MIT), chạy tại chỗ, không gửi file đi đâu. Cần khoảng 6 GB đĩa. Cài (Linux):
```
git clone https://github.com/Fahad-Sajeem/claude-ears && cd claude-ears && git checkout 5ba7f51
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python torch==2.5.1 torchaudio==2.5.1 "numpy<2" scipy soundfile pyloudnorm silero-vad librosa pyphen torchlibrosa
uv pip install --python .venv/bin/python --no-deps -e .
```
rồi đặt biến `CLAUDE_EARS_DIR` tới thư mục đó. Không cài phần nhận diện cảm xúc vì giấy phép riêng. Điểm tự nhiên học từ tiếng Anh, chỉ dùng để so hai bản.

**Giới hạn:** không tự đăng bài; agent đo được âm thanh nhưng không nghe được; phụ đề tiếng Việt cần người xem lại tên riêng. Vùng an toàn TikTok/Reels là ước lượng.

Font: JetBrains Mono, Be Vietnam Pro (giấy phép OFL, kèm trong `resources/fonts`). Model khuôn mặt: YuNet từ OpenCV Zoo (giấy phép MIT).
