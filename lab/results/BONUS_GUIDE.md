# Chạy và kiểm chứng bonus Day18

## B1 — Confidence threshold

Chạy từ thư mục gốc repo:

```powershell
.\.venv\Scripts\python.exe lab/src/benchmark.py --bonus --output lab/results/bonus-memory.json
```

Lệnh này thực thi cả B1 và B2 trong các thư mục state tạm. Nó kiểm tra kết quả bằng assertion rồi mới trả mã 0. Confidence có ba mức quy ước: câu khẳng định rõ 0,95; câu đính chính rõ 0,99; câu có dấu hiệu thiếu chắc chắn như “có lẽ”, “hình như” 0,4. Đây là heuristic, không phải xác suất đã được hiệu chuẩn. Câu hỏi, giả định và nhiễu bị loại trước bước chấm confidence.

`LabConfig.confidence_threshold` đã có sẵn được dùng khi ghi profile và tạo fact trong summary. Biến môi trường tương ứng là `PROFILE_CONFIDENCE_THRESHOLD`, mặc định 0,7. Đối chứng dùng cùng input nhưng hai state riêng: ngưỡng 0,3 nhận fact 0,4; ngưỡng 0,7 từ chối fact đó. Một correction rõ sau đó vẫn cập nhật được hồ sơ ở ngưỡng 0,7.

## B2 — Memory decay

Decay là lựa chọn bật riêng trên Advanced agent; core mặc định không áp dụng:

```python
from memory_store import MemoryDecayPolicy

agent.configure_decay(MemoryDecayPolicy(half_life_days=7, minimum_strength=0.3))
```

Mỗi fact được nhận có metadata trong `User.meta.json` cạnh `User.md`, gồm giá trị, confidence, thời điểm xác nhận và số lần xác nhận. Độ mạnh khi truy xuất được tính bằng:

```text
strength = confidence * 0.5 ** (elapsed_days / half_life_days)
```

Fact dưới ngưỡng bị bỏ khỏi hồ sơ đưa vào prompt và kết quả recall. Summary/recent cũng được xử lý để không khôi phục lại fact hết hạn. File gốc vẫn giữ giá trị để người dùng có thể xác nhận lại. Chỉ một khẳng định mới được nhận mới cập nhật thời điểm xác nhận; hỏi lại không làm mới thời hạn. Field `name` được bảo vệ mặc định; các field khác chịu decay.

Demo dùng đồng hồ giả được truyền bằng `configure_decay(policy, clock=...)`. Các mốc 0, 7, 14 ngày là thời gian mô phỏng, không phải lịch sử người dùng thật. Với confidence 0,95, độ mạnh lần lượt là 0,95; 0,475; 0,2375. Ngưỡng 0,3 làm fact bị ngừng sử dụng ở mốc 14 ngày. Xác nhận lại khôi phục recall. Test còn so một user xác nhận lại ở ngày 7 với một user không xác nhận lại.

`memory_file_size()` giữ hợp đồng core, chỉ đo `User.md`. Chi phí file metadata được ghi riêng bằng `profile_store.metadata_size(user_id)`. Decay không giải phóng dung lượng đĩa và có thể làm agent quên thông tin vẫn đúng; đây là đánh đổi của chính sách này.

## B3 — Live mode

Live chạy bằng môi trường riêng `.venv/live`. Cách dựng lại môi trường nếu cần:

```powershell
.\.venv\Scripts\python.exe -m venv .venv/live
.\.venv\live\Scripts\python.exe -m pip install -r lab/config/requirements-live.txt
```

Tạo `.env` nếu chưa có; không ghi đè file đã cấu hình:

```powershell
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath lab/config/env.example -Destination .env
}
```

Với OpenAI, đặt các biến sau trong `.env` và thay phần trong dấu ngoặc bằng giá trị trên máy của bạn:

```dotenv
LAB_FORCE_OFFLINE=0
LLM_PROVIDER=openai
LLM_MODEL=<model bạn có quyền sử dụng>
OPENAI_API_KEY=<key đặt trực tiếp trên máy>
```

Có thể đổi provider theo các biến được mô tả trong `lab/src/config.py`. Không dán key vào chat hoặc đưa `.env` vào Git. Tên model phải là model tài khoản thực sự truy cập được. Đặt thêm `LLM_TEMPERATURE` nếu model/provider yêu cầu cấu hình phù hợp.

Chạy đối chứng:

```powershell
$env:PYTHONUTF8 = '1'
$env:LAB_FORCE_OFFLINE = '0'
.\.venv\live\Scripts\python.exe lab/src/benchmark.py --live-demo --output lab/results/bonus-live.json
$LASTEXITCODE
```

Demo có 3 lượt dạy thông tin và 2 câu recall ở thread mới, dùng dữ liệu giả. Nó chạy Baseline/Advanced ở cả offline/live, tổng 10 lần gọi model ở tầng ứng dụng. SDK có thể tự thử lại khi lỗi. JSON ghi câu hỏi, câu trả lời, các chỉ số ước lượng, thời gian và token do provider báo nếu có. Thiếu usage được ghi `null`, không coi là 0 token hay miễn phí. Không suy ra số tiền hóa đơn khi chưa có đơn giá và thông tin billing thực tế.

Mã thoát 0 và `live_verified: true` xác nhận toàn bộ đối chứng đã chạy xong. Thiếu cấu hình hoặc lỗi gọi model trả mã 2 và `live_verified: false`; không chuyển sang offline rồi coi như đã chạy live. Lỗi được ghi bằng loại lỗi và thông báo chung để tránh đưa chi tiết request hoặc key vào log. Nếu tạo câu trả lời live thất bại, history/counter không cộng lượt lỗi; những khẳng định đã được nhận từ người dùng vẫn được giữ trong profile.

Phần live dùng `build_chat_model()` của đề và giao diện `model.invoke(messages)`. Xem tài liệu chính thức [Models](https://docs.langchain.com/oss/python/langchain/models) và [Messages](https://docs.langchain.com/oss/python/langchain/messages) của LangChain. Trong live, system prompt và các nhãn profile/summary cũng được tính vào prompt ước lượng. Token provider được lưu riêng để không trộn hai phép đo.

## Test và bằng chứng

```powershell
.\.venv\Scripts\python.exe lab/tools/test_lab.py lab/tests/student/test_bonus.py -q
.\.venv\Scripts\python.exe lab/tools/test_lab.py -q
.\.venv\Scripts\python.exe lab/tools/check_frozen.py
```

Các test live dùng model giả để kiểm tra routing, payload, token accounting và xử lý lỗi. Chúng không tạo bằng chứng gọi provider thật và không tự tạo quyền nhận điểm B3. B1/B2 cần log demo thật từ code; B3 cần kết quả `--live-demo` hoàn tất bằng provider thật. Điểm tự đánh giá phải cập nhật theo bằng chứng thực tế.
