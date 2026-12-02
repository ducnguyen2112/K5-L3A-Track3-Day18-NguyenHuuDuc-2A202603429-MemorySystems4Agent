# Bằng chứng chạy bài — Day18 Track3

Các file dưới đây được tạo từ code hiện tại trong phiên kiểm tra ngày 02/12/2026. Log pytest và benchmark được lưu trực tiếp từ output chương trình, không sửa tay.

| File | Nội dung |
| --- | --- |
| [frozen.txt](frozen.txt) | 39/39 file khóa khớp manifest |
| [pytest-smoke.txt](pytest-smoke.txt) | 20 test hạ tầng/smoke pass |
| [pytest-core.txt](pytest-core.txt) | 27 test autograder pass |
| [pytest-student.txt](pytest-student.txt) | 52 case cá nhân pass, gồm bonus và các test tham số hóa |
| [pytest-bonus.txt](pytest-bonus.txt) | 30 case bonus pass; các test live dùng model giả |
| [pytest-all.txt](pytest-all.txt) | Toàn bộ 99 test pass |
| [benchmark.txt](benchmark.txt) | Standard và Long-Context Stress, hai agent, đủ 6 chỉ số |
| [benchmark-repeat.txt](benchmark-repeat.txt) | Lần chạy benchmark thứ hai với state sạch |
| [benchmark-repeat-check.json](benchmark-repeat-check.json) | So sánh output và SHA-256 của hai lần chạy |
| [bonus-memory.json](bonus-memory.json) | Kết quả đối chứng confidence và decay chạy từ code |
| [bonus-memory.txt](bonus-memory.txt) | Output trực tiếp của demo B1/B2 |
| [bonus-memory-repeat.json](bonus-memory-repeat.json) | Lần chạy B1/B2 thứ hai |
| [bonus-repeat-check.json](bonus-repeat-check.json) | So sánh SHA-256 của hai lần chạy B1/B2 |
| [BONUS_GUIDE.md](BONUS_GUIDE.md) | Cấu hình, lệnh chạy và giới hạn của ba bonus |
| [live-sdk-smoke.json](live-sdk-smoke.json) | Khởi tạo SDK khi chặn mạng; không phải bằng chứng gọi model thật |
| [live-pip-check.txt](live-pip-check.txt) | Kiểm tra dependency môi trường live |
| [bonus-live.json](bonus-live.json) | Trạng thái lần chạy live gần nhất; hiện chờ cấu hình credentials |
| [bonus-live.txt](bonus-live.txt) | Output trực tiếp của lệnh live |
| [live-run-metadata.json](live-run-metadata.json) | Lệnh và mã thoát của lần chạy live |
| [run-metadata.json](run-metadata.json) | Môi trường, lệnh chạy, mã thoát, base commit và SHA-256 code |
| [ai-assistance.md](ai-assistance.md) | Phạm vi AI đã hỗ trợ trong phiên làm bài |

Cách chạy lại nằm trong [báo cáo cá nhân](../../report/individual/2A202603429_NguyenHuuDuc.md). Các thư mục tạm dùng để kiểm tra nằm dưới `.venv` hoặc được `TemporaryDirectory` tự dọn; không đưa profile runtime, môi trường ảo hay secret vào bài nộp.

Code và test đã được chốt ở commit `948bf24cbbc713240c14bdaa9dbae99bf2595919`; báo cáo và bằng chứng nằm trong commit tài liệu tiếp theo. Metadata ghi riêng commit code, mốc đề ban đầu và hash của code đã chạy. Người học tự nộp link repo trên LMS.

Git lưu file văn bản theo LF như cấu hình đề bài. Trong metadata, `artifact_sha256` dùng nội dung đã chuẩn hóa của Git; `artifact_capture_sha256` giữ checksum byte gốc của log khi chạy trên Windows. Hai file kiểm tra chạy lặp lại cũng ghi riêng checksum bản capture và bản LF để đối chiếu sau khi clone.
