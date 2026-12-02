# Ghi nhận sử dụng AI — Day18

Trong bài Day18, tôi sử dụng Codex để hỗ trợ đọc đề, làm rõ yêu cầu của từng checkpoint và triển khai bài trong repo. Codex hỗ trợ viết, Baseline, Advanced và benchmark, đồng thời hoàn thiện test cá nhân.

Trong quá trình kiểm tra, Codex chạy test và benchmark trên máy local, phân tích lỗi rồi bổ sung các trường hợp kiểm tra. Hai lỗi đáng chú ý là yêu cầu nhắc lại thiếu dấu hỏi bị ghi thành fact mới, và địa điểm làm việc bị hiểu thành nơi ở. Các test bổ sung kiểm tra lại những tình huống này, cùng việc tách user, cập nhật correction và giữ thông tin qua nhiều lần compact.

Ở phần live, code và môi trường đã được chuẩn bị, SDK đã khởi tạo được trong kiểm tra chặn mạng. Theo [log live gần nhất](bonus-live.json), đối chứng với provider thật còn chờ cấu hình truy cập. Các test dùng model giả kiểm tra luồng gọi, payload và cách xử lý lỗi. Việc xác nhận B3 cần kết quả chạy hoàn tất bằng provider thật.

Codex cũng hỗ trợ sắp xếp báo cáo, diễn đạt phần phân tích và đối chiếu các bảng với log đã chạy. Số liệu trong báo cáo lấy từ output của chương trình. Những giới hạn về trích fact bằng quy tắc, mất thông tin khi compact và quên fact do decay được giữ lại để thể hiện đúng phạm vi kết quả.
