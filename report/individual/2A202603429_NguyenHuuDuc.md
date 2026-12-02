# Báo cáo cá nhân — Day18 Track3: Memory Systems for AI Agent

## Thông tin và cách tái hiện

- Họ và tên: Nguyễn Hữu Đức
- MSSV: 2A202603429
- Repo: [K5-L3A-Track3-Day18-NguyenHuuDuc-2A202603429-MemorySystems4Agent](https://github.com/ducnguyen2112/K5-L3A-Track3-Day18-NguyenHuuDuc-2A202603429-MemorySystems4Agent)
- Môi trường đã chạy: Windows 10, Python 3.12.7, pytest 8.4.2, python-dotenv 1.0.1, tabulate 0.9.0.
- Phần core: offline; ngưỡng compact 600 token ước lượng, giữ 4 message gần nhất; confidence threshold 0,7; decay tắt mặc định. Live có lệnh đối chứng riêng.
- Commit code và test đã kiểm chứng: [`948bf24cbbc713240c14bdaa9dbae99bf2595919`](https://github.com/ducnguyen2112/K5-L3A-Track3-Day18-NguyenHuuDuc-2A202603429-MemorySystems4Agent/commit/948bf24cbbc713240c14bdaa9dbae99bf2595919). Báo cáo và log được lưu trong commit tài liệu tiếp theo. [run-metadata.json](../../lab/results/run-metadata.json) lưu SHA-256 của các file Python đã kiểm tra, phiên bản môi trường, lệnh chạy và mã thoát; mốc đề ban đầu là `fab9df1fdb1654067011e421e7fe56078792d5dc`.

Từ thư mục gốc repo, có thể tạo lại môi trường bằng Python 3.11 trở lên:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r lab/config/requirements.txt
$env:PYTHONUTF8 = '1'
$env:LAB_FORCE_OFFLINE = '1'
.\.venv\Scripts\python.exe lab/tools/check_frozen.py
.\.venv\Scripts\python.exe lab/tools/test_lab.py --smoke -q
.\.venv\Scripts\python.exe lab/tools/test_lab.py lab/tests/autograder -q
.\.venv\Scripts\python.exe lab/tools/test_lab.py lab/tests/student -q
.\.venv\Scripts\python.exe lab/tools/test_lab.py -q
.\.venv\Scripts\python.exe lab/src/benchmark.py
.\.venv\Scripts\python.exe lab/src/benchmark.py
```

Trong lần tạo bằng chứng, các lượt pytest dùng thêm `--basetemp` trỏ vào những thư mục riêng dưới `.venv`; đường dẫn cụ thể nằm trong metadata. Biến `LAB_STATE_DIR` trỏ vào `.venv/evidence-runtime`. Bản thân benchmark vẫn tạo state tạm riêng cho từng agent và từng bộ dữ liệu.

## Thiết kế CP1–CP3

Bài dùng ba lớp nhớ với phạm vi khác nhau. Baseline giữ nguyên lịch sử trên RAM theo cặp user/thread. Advanced có cửa sổ message gần nhất và summary riêng cho từng cặp user/thread, đồng thời lưu những thông tin ổn định của mỗi người vào `User.md`. Khi tạo lại Advanced instance, lịch sử và summary cũ không còn trên RAM, nhưng hồ sơ vẫn đọc lại được từ đĩa.

Trong [memory_store.py](../../lab/src/memory_store.py), `estimate_tokens()` chuẩn hóa Unicode NFC, bỏ khoảng trắng ở hai đầu rồi lấy `ceil(số ký tự / 4)`. Chuỗi rỗng được tính là 0. Hai agent dùng cùng hàm này để số liệu có thể đối chiếu được. Đây là quy ước đo của bài, không phải tokenizer của một model cụ thể.

`UserProfileStore` lưu hồ sơ dạng Markdown với các dòng như `- location: Huế`. Mỗi user có thư mục riêng được tạo từ SHA-256 của toàn bộ user ID. Cách này tránh việc hai ID chỉ khác chữ hoa/chữ thường dùng chung đường dẫn trên Windows. ID chứa dấu phân cách đường dẫn, dấu hai chấm, ký tự điều khiển hoặc giá trị rỗng bị từ chối; đường dẫn sau khi resolve cũng phải nằm dưới thư mục profile. `edit_text()` chỉ thay lần xuất hiện đầu tiên và trả `False` nếu không tìm thấy chuỗi.

Phần trích fact dùng quy tắc tiếng Việt cho tên, nơi ở, nghề, cách trả lời, mối quan tâm, đồ uống, món ăn và thú cưng. Nó bỏ câu hỏi, kể cả câu yêu cầu nhắc lại không có dấu hỏi. Với câu đính chính, giá trị mới ghi đè đúng field cũ thay vì nối thêm hai giá trị mâu thuẫn. Câu nói về chuyến đi họp, câu đùa hoặc địa điểm làm việc tạm thời không tự động trở thành nơi ở hay nghề nghiệp. Đây vẫn là một bộ quy tắc có phạm vi hữu hạn; câu diễn đạt quá khác có thể không được nhận diện.

`CompactMemoryManager` tính cả summary và các message đang giữ để quyết định lúc nén. Khi vượt ngưỡng và có lịch sử cũ để nén, manager giữ nguyên các message gần nhất, chuyển phần còn lại vào summary và tăng counter của đúng thread đó. Summary giữ các fact có cấu trúc từ lần nén trước rồi cập nhật bằng fact mới. Ngoài fact, nó giữ tối đa 6 đoạn ghi chú gần đây, mỗi đoạn trích tối đa 110 ký tự nội dung. Ghi chú có thể đến từ cả user và assistant. Cách làm này giảm văn bản lặp lại, nhưng không bảo toàn nguyên vẹn diễn giải dài hoặc mọi số liệu.

Hai agent dùng chung `offline_answer()` để việc so sánh tập trung vào phạm vi nhớ. [Baseline](../../lab/src/agent_baseline.py) chỉ lấy fact từ các user message của thread hiện tại, không đọc hay tạo `User.md`. [Advanced](../../lab/src/agent_advanced.py) xử lý theo thứ tự: trích fact, cập nhật hồ sơ, append user message, đo prompt, trả lời, append assistant message, cộng counter. Nó kết hợp summary, recent messages và hồ sơ; hồ sơ được ưu tiên khi có correction từ thread khác. Một tên thread giống nhau ở hai user vẫn có hai lịch sử riêng.

## Hai bảng benchmark CP4

Dưới đây là bảng lấy từ [benchmark.txt](../../lab/results/benchmark.txt), không phải số liệu mẫu của đề.

**Standard — 10 conversation, 101 lượt huấn luyện, 14 câu recall**

| Agent    | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
| -------- | ----------------- | ----------------------- | -------------------- | ---------------- | --------------------- | ----------- |
| Baseline | 2663              | 11624                   | 0.0000               | 0.0000           | 0                     | 0           |
| Advanced | 2785              | 18832                   | 1.0000               | 5.0000           | 329                   | 0           |

**Long-Context Stress — 1 conversation, 16 lượt huấn luyện, 3 câu recall**

| Agent    | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
| -------- | ----------------- | ----------------------- | -------------------- | ---------------- | --------------------- | ----------- |
| Baseline | 2649              | 22104                   | 0.0000               | 0.0000           | 0                     | 0           |
| Advanced | 2679              | 8800                    | 1.0000               | 5.0000           | 247                   | 12          |

Trong [benchmark.py](../../lab/src/benchmark.py), hai agent nhận cùng input và cùng thứ tự conversation. Sau mỗi conversation, từng câu recall được hỏi ngay trong một thread mới riêng. Hồ sơ Advanced được giữ giữa các conversation của cùng suite. Mỗi agent/suite dùng một `TemporaryDirectory`, vì vậy kết quả không dựa vào hồ sơ đã học từ lần chạy trước. Không xóa thư mục runtime của người dùng để làm sạch benchmark. Agent chỉ nhận user ID, thread ID và message; `expected_contains` chỉ được dùng ở phần chấm điểm.

Recall chuẩn hóa NFC và `casefold()` trước khi so khớp. Đủ mọi chuỗi kỳ vọng được 1 điểm, có một phần được 0,5, không có được 0; danh sách kỳ vọng rỗng cũng được 0. Điểm của suite là trung bình trên các câu recall.

Quality được định nghĩa như sau: `coverage = số chuỗi kỳ vọng tìm thấy / tổng số chuỗi kỳ vọng`; `quality = 4 × coverage + concise`. `concise` bằng 1 khi có ít nhất một fact khớp và câu trả lời không quá 600 ký tự, còn lại bằng 0. Nếu danh sách kỳ vọng rỗng thì quality bằng 0. Quality của suite là trung bình trên các câu recall. Công thức nằm trong khoảng 0–5, nhưng chỉ phản ánh mức khớp chuỗi và độ gọn theo ngưỡng đã chọn; nó không đánh giá đầy đủ ý nghĩa hoặc độ tự nhiên.

`Agent tokens only` cộng ước lượng token của user và assistant đúng một lần ở mỗi lượt. `Prompt tokens processed` cộng lại context thực sự dùng trước từng câu trả lời. Baseline dùng toàn bộ lịch sử đến user message hiện tại. Advanced dùng profile, summary và recent messages; user message hiện tại đã nằm trong recent nên không cộng riêng lần nữa. Bài không thêm system prompt, không tính overhead role/serialization, và không tính công sức CPU dùng để trích fact hoặc tạo summary.

Mọi counter đều tính cả các lượt recall: Standard có tổng 115 lần gọi `reply`, Stress có 19 lần. Memory growth là tổng kích thước file `User.md` của toàn bộ user sau suite trừ trước suite, đo theo byte UTF-8. Chỉ số core này không bao gồm RAM của lịch sử, summary, log hoặc `User.meta.json` được thêm cho bonus; dung lượng metadata được ghi riêng. Số compaction cũng cộng trên toàn bộ training/recall threads.

Hai lần chạy từ state sạch cho output giống hệt nhau theo byte. Có thể đối chiếu [benchmark-repeat.txt](../../lab/results/benchmark-repeat.txt) và [kết quả kiểm tra SHA-256](../../lab/results/benchmark-repeat-check.json).

## Phân tích và test CP5

Ở Standard, Advanced xử lý 18.832 token prompt, cao hơn 11.624 của Baseline khoảng 62,0%. Không có lần compact nào trong suite này. Mỗi conversation tương đối ngắn nên phần tiết kiệm lịch sử chưa xuất hiện, trong khi hồ sơ vẫn được đưa vào từng lượt và tăng dần khi học thêm fact. Đổi lại, Advanced trả lời đủ các câu recall ở thread mới. Baseline đạt recall 0 là đúng với thiết kế đối chứng: nó không được mang lịch sử sang thread khác.

Ở Stress, Advanced xử lý 8.800 token prompt thay vì 22.104, giảm khoảng 60,2%, với 12 lần compact. Tổng token user/assistant của hai agent khá gần nhau: 2.679 so với 2.649. Như vậy, khác biệt lớn nằm ở lượng lịch sử phải xử lý lặp lại, chứ không phải vì Advanced nhận ít input hơn. Test riêng bật/tắt compact trên cùng loại Advanced agent cũng kiểm tra việc giảm prompt trong khi vẫn nhớ tên và nơi ở sau correction.

Profile cuối suite Standard tăng 329 byte; Stress tăng 247 byte. Số byte không tỷ lệ với số lượt vì profile chỉ giữ giá trị hiện tại của các field đã nhận diện. Tuy nhiên, việc field có thể thay thế giá trị cũ cũng tạo rủi ro: một lần trích sai có thể làm mất fact đúng. Bộ nhớ nhỏ không tự nó chứng minh rằng bộ nhớ tốt.

Một lỗi được tìm thấy trong quá trình triển khai là câu “Bạn thử nhớ lại xem đồ uống yêu thích của mình là gì.” bị hiểu thành khẳng định và ghi giá trị “gì” vào hồ sơ. Một lỗi khác là nơi làm việc ở quán có thể bị ghi thành nơi ở. Sau khi sửa, test kiểm tra hồ sơ không đổi khi gặp yêu cầu recall không có dấu hỏi, đồng thời phân biệt địa điểm làm việc với một lần chuyển chỗ ở trong thời gian dài. Các case bổ sung dùng tên và địa danh ngoài dataset, như Mỹ Hạnh, Bảo Trâm, Pleiku và Sa Đéc.

Bốn test được yêu cầu đã hoàn thiện trong [test_agents.py](../../lab/tests/student/test_agents.py):

1. Đọc/ghi/sửa Markdown, thay đúng một lần và đọc lại qua store mới.
2. Kích hoạt compact, giữ đúng recent messages và giữ tên qua nhiều lần nén.
3. Nhớ qua Advanced instance mới, Baseline quên ở thread mới, hai user không lẫn nhau.
4. So sánh prompt load ở thread dài giữa Baseline và Advanced.

Các case bổ sung kiểm tra ID không an toàn, Unicode tổ hợp, cùng tên thread ở hai user, correction nơi ở/nghề, prompt không đếm đôi message hiện tại, compact bật/tắt, câu hỏi thiếu dấu hỏi, địa điểm làm việc, fact mới qua nhiều lần nén và lịch sử chỉ có assistant message.

| Nhóm kiểm tra                                            | Kết quả   | Bằng chứng                                              |
| ---------------------------------------------------------- | ----------- | --------------------------------------------------------- |
| Smoke và hạ tầng                                        | 20 passed   | [pytest-smoke.txt](../../lab/results/pytest-smoke.txt)     |
| Autograder                                                 | 27 passed   | [pytest-core.txt](../../lab/results/pytest-core.txt)       |
| Test cá nhân, gồm cả bonus và các case tham số hóa | 52 passed   | [pytest-student.txt](../../lab/results/pytest-student.txt) |
| Test bonus riêng                                          | 30 passed   | [pytest-bonus.txt](../../lab/results/pytest-bonus.txt)     |
| Toàn bộ suite                                            | 99 passed   | [pytest-all.txt](../../lab/results/pytest-all.txt)         |
| File khóa                                                 | 39/39 khớp | [frozen.txt](../../lab/results/frozen.txt)                 |

Giới hạn lớn nhất là đây là mô phỏng offline bằng quy tắc. Recall 100% trên 17 câu của đề không chứng minh rằng hệ thống hiểu tiếng Việt nói chung. Quality 5/5 cũng không phải đánh giá từ một model thật. Những câu trả lời chứa cả fact đúng và fact sai có thể vẫn đạt điểm khớp chuỗi, vì thế các test correction còn kiểm tra giá trị cũ không xuất hiện. Riêng stress test chủ yếu hỏi profile; kết quả này chưa chứng minh summary nhớ đầy đủ bốn mẩu tin dài, số năm hoặc xác suất trong từng mẩu tin. Cách trích đoạn 110 ký tự có thể bỏ mất ý quan trọng ở cuối câu.

## Bonus và tự đánh giá

Đã triển khai confidence threshold, memory decay và nhánh live cho cả hai agent. Bằng chứng chạy B1/B2 nằm trong [bonus-memory.json](../../lab/results/bonus-memory.json) và [log demo](../../lab/results/bonus-memory.txt). Hai lần chạy demo cho kết quả giống nhau; xem [bonus-repeat-check.json](../../lab/results/bonus-repeat-check.json). Cách tái hiện nằm trong [BONUS_GUIDE](../../lab/results/BONUS_GUIDE.md).

**B1 — Confidence threshold: tự đánh giá 3/3.** `extract_profile_candidates()` tạo ứng viên theo từng câu: khẳng định rõ có confidence 0,95; đính chính rõ 0,99; có dấu hiệu thiếu chắc chắn như “có lẽ”, “hình như” là 0,4. Đây là heuristic, không phải xác suất được hiệu chuẩn. Agent dùng `config.confidence_threshold` khi ghi hồ sơ; summary cũng dùng cùng ngưỡng. Câu hỏi, giả định và nhiễu vẫn bị loại trước bước chấm.

Đối chứng thực tế dạy nơi ở Pleiku rồi đưa câu “Có lẽ mình đang sống ở Sa Đéc.”. Ngưỡng 0,3 nhận fact 0,4 và instance mới trả lời Sa Đéc. Ngưỡng 0,7 từ chối fact đó và instance mới vẫn trả lời Pleiku. Sau đó, một correction rõ nhận confidence 0,99 và cập nhật được hồ sơ ở ngưỡng 0,7. Test còn kiểm tra fact bị từ chối không quay lại qua summary. Ngưỡng cao giúp giảm ghi nhầm, nhưng có thể bỏ sót một thông tin đúng được nói thiếu chắc chắn.

**B2 — Memory decay: tự đánh giá 3/3.** Fact được nhận có metadata trong `User.meta.json`, gồm giá trị, confidence, thời điểm và số lần xác nhận. Chính sách bật riêng bằng `agent.configure_decay(MemoryDecayPolicy(...))`, không sửa `LabConfig` của đề. Công thức là `strength = confidence × 0.5 ** (elapsed_days / half_life_days)`. Mặc định chu kỳ bán rã 7 ngày, ngưỡng sử dụng 0,3; field tên được bảo vệ.

| Mốc thời gian mô phỏng  | Strength của đồ uống yêu thích            | Kết quả recall                                            |
| --------------------------- | ----------------------------------------------- | ----------------------------------------------------------- |
| Ngày 0                     | 0,95                                            | Nhớ trà sen                                               |
| Ngày 7                     | 0,475                                           | Nhớ trà sen                                               |
| Ngày 14                    | 0,2375                                          | Không dùng fact đồ uống đã hết hạn; vẫn nhớ tên |
| Xác nhận lại ở ngày 14 | Đặt lại theo confidence của câu xác nhận | Nhớ trà sen trở lại                                     |

Demo dùng đồng hồ giả, không sửa thời gian máy. Câu hỏi recall không làm mới thời hạn; một user xác nhận lại ở ngày 7 vẫn nhớ ở ngày 14, còn user không xác nhận lại thì không. Fact hết hạn được loại khỏi hồ sơ đưa vào prompt và bị che trong summary/recent. File gốc vẫn giữ giá trị; tắt decay hoặc xác nhận lại có thể khôi phục recall. Profile cũ chưa có metadata được giữ nguyên thay vì tự đoán tuổi fact. Trong demo, `User.md` là 62 byte và metadata là 306 byte. Decay ở đây điều chỉnh truy xuất, không giảm dung lượng đĩa, và có thể làm agent quên thông tin còn đúng.

**B3 — Live mode: code đã triển khai, đang chờ bằng chứng provider thật.** Hai agent dùng `build_chat_model(config.model)` khi live được bật và không bị ép offline. Baseline gửi lịch sử thread; Advanced gửi hồ sơ, summary và recent messages. System prompt và nhãn hồ sơ/summary được tính vào prompt ước lượng của live. `provider_usage` được lưu riêng; thiếu usage được ghi `null`. Lỗi gọi model không tự chuyển sang offline và không làm nhân đôi history/counter. Những fact hợp lệ đã nhận từ người dùng vẫn được giữ nếu bước sinh câu trả lời thất bại.

Lệnh `benchmark.py --live-demo` dùng 3 lượt dạy và 2 câu recall ở thread mới, chạy cả hai agent ở offline/live, tổng 10 lượt gọi model ở tầng ứng dụng. SDK có thể tự thử lại khi lỗi. JSON lưu câu trả lời, recall, quality, token, thời gian và dung lượng metadata. Demo dùng dữ liệu giả; lỗi chỉ ghi loại lỗi và thông báo chung để tránh đưa key hoặc chi tiết request vào log. Token ước lượng không phải hóa đơn; chi phí thực tế phụ thuộc model, đơn giá, cache và request lỗi/thử lại. Thiếu usage không có nghĩa là miễn phí.

Các test trong [test_bonus.py](../../lab/tests/student/test_bonus.py) kiểm tra đối chứng confidence, decay qua instance mới, xác nhận lại theo thời gian, payload live, usage, ưu tiên force_offline và rollback history/counter khi lỗi. Test live dùng model giả để kiểm tra luồng code; chúng không thay thế lần gọi provider thật. Bonus hiện tự đánh giá **6/10** từ B1/B2. Chỉ cập nhật B3 sau khi có log `--live-demo` với `live_verified: true` từ provider đã cấu hình. Core vẫn chạy offline mà không cần API key.

Môi trường live riêng `.venv/live` đã cài đủ dependency; [pip check](../../lab/results/live-pip-check.txt) không phát hiện lỗi. [Kiểm tra SDK](../../lab/results/live-sdk-smoke.json) khởi tạo được `ChatOpenAI` bằng cấu hình thử nghiệm khi socket bị chặn, nên chỉ xác nhận khả năng khởi tạo, chưa xác nhận quyền truy cập model. Lần chạy CLI live được lưu ở [bonus-live.json](../../lab/results/bonus-live.json) và [metadata lệnh chạy](../../lab/results/live-run-metadata.json): mã thoát 2, trạng thái `configuration_required`, `live_verified: false`. Bản `.env` mẫu đã được tạo ở máy local với key trống và được Git bỏ qua; cần cấu hình provider/model/key rồi chạy lại lệnh live để hoàn tất bằng chứng B3.

Tự đánh giá tạm thời phần bắt buộc: **96/100**. Bảng này là đối chiếu bằng chứng, không suy điểm trực tiếp từ số test pass.

| Tiêu chí                        | Tự đánh giá | Căn cứ và phần còn hạn chế                                                      |
| --------------------------------- | --------------- | -------------------------------------------------------------------------------------- |
| C1 — estimator                   | 5/5             | Dùng chung, xác định, chuỗi rỗng bằng 0                                         |
| C2 — CRUD và đường dẫn      | 10/10           | Edit một lần, tách user, chặn đường dẫn không an toàn                        |
| C3 — compact                     | 14/15           | Giữ recent/fact qua nhiều lần nén và giảm prompt; ghi chú vẫn có thể mất ý |
| C4 — Baseline                    | 10/10           | Nhớ cùng thread, quên thread mới, counter có bằng chứng                         |
| C5 — persistent recall           | 15/15           | Đọc lại qua instance mới, prompt có profile/summary/recent                        |
| C6 — correction và nhiễu       | 9/10            | Các case đã kiểm tra đạt; chưa bao phủ mọi cách diễn đạt                  |
| C7 — chỉ số                    | 10/10           | Đủ 6 chỉ số, có công thức và phạm vi đo                                      |
| C8 — giao thức                  | 10/10           | Recall ngay sau conversation, thread mới, state sạch, chạy lặp lại                |
| C9 — test cá nhân              | 5/5             | Đủ 4 test bắt buộc và các case bổ sung có assertion                            |
| C10 — báo cáo và bằng chứng | 8/10            | Có báo cáo/log; còn đối chiếu tên repo và bước nộp cá nhân         |

Commit code đã được ghi ở đầu báo cáo để tái hiện kết quả. Tên repo hiện tại dùng `L3A`; mẫu trong đề dùng `L34` và `DAY18`, nên cần đối chiếu và điều chỉnh tên repo bài nộp theo hướng dẫn của lớp. Link LMS và ngày học cụ thể lấy từ coach/LMS. Người học tự nộp bằng tài khoản cá nhân.

## AI, tài liệu tham khảo và khó khăn

Trong bài này, tôi sử dụng Codex để hỗ trợ đọc đề, triển khai và chỉnh sửa code, viết test, chạy kiểm tra và hoàn thiện báo cáo. Chi tiết được ghi trong [AI log](../../lab/results/ai-assistance.md); các bảng kết quả được đối chiếu với log chạy chương trình.

Điểm khó của bài là xác định thông tin nào nên trở thành memory. Câu có địa danh có thể chỉ nói về một buổi họp; câu yêu cầu nhắc lại vẫn là câu hỏi dù thiếu dấu hỏi. Vì vậy, việc kiểm tra cần đi cùng nội dung hồ sơ và câu trả lời sau correction. Tương tự, token giảm sau compact cần được xem cùng khả năng giữ fact, còn decay cần xét cả nguy cơ làm mất thông tin vẫn đúng.
