Nodes: [[60 Days System Design Question]]
Tags: #system-design


### You built an agent. It works.


![Pasted image 20261202162735.png](https://lh3.googleusercontent.com/d/1Hqy96CwI8oJydTt0K720aJo4qR0WM70x)



Bạn vừa build xong một AI agent. Nó chạy rất mượt.

Nhưng giờ bạn cần scale hệ thống lên: chạy song song 5 agent, share state (chia sẻ trạng thái) với nhau, và hand-off (bàn giao) tác vụ qua lại lẫn nhau.

Ngay lập tức, pipeline của bạn lăn ra chết ở workload (tải công việc) thực tế đầu tiên.

Scenarios bài toán như sau:

Bạn đang xây dựng một hệ thống research agent (agent chuyên nghiên cứu). User đưa ra một câu hỏi phức tạp. Hệ thống cần xử lý:

• **Fan-out** (phân rã/gửi đồng thời) sang 3 sub-agent chuyên biệt cùng một lúc.

• Một trong số các agent đó có thể **spawn** (khởi tạo/sinh ra) thêm 2 agent nữa dựa trên kết quả nó tìm được.

• Tất cả cùng **write back** (ghi ngược lại) dữ liệu vào một **shared context** ( ngữ cảnh chung).

• Một agent cuối cùng sẽ **synthesize** (tổng hợp) toàn bộ kết quả.

Đây là bài toán kinh điển về **multi-agent orchestration** (điều phối đa agent). Bạn có 4 option (phương án) để các agent coordinate (phối hợp) với nhau:

**A) Centralized Orchestrator (Bộ điều phối tập trung)** — Một agent đóng vai trò controller (bộ điều khiển trung tâm) sẽ dispatch (phân phối) task, thu thập kết quả và quản lý shared state. Lúc này, các agent khác chỉ là các worker "đần" (chỉ biết làm theo lệnh).

**B) Decentralized Peer Handoff (Bàn giao ngang hàng phi tập trung)** — Tự mỗi agent sẽ tự quyết định xem agent nào sẽ nhận task tiếp theo. Không có controller trung tâm. Các agent giao tiếp trực tiếp với nhau (peer-to-peer).

**C) Shared Message Queue + Blackboard (Hàng đợi tin nhắn kết hợp bảng thông tin chung)** — Tất cả agent cùng đọc và ghi dữ liệu lên một **blackboard** (vùng nhớ/bảng dữ liệu chung). Việc coordination (phối hợp) diễn ra thông qua state thay vì gọi hàm trực tiếp (direct calls).

**D) Hierarchical Nesting (Phân cấp lồng nhau)** — Orchestrator gốc sẽ spawn ra các sub-orchestrator (bộ điều phối cấp con). Mỗi nhánh cây (sub-tree) sẽ tự phối hợp nội bộ. Đây là mô hình chia để trị (recursive decomposition) cho bài toán.

Bạn sẽ chọn phương án nào — A, B, C hay D — và tại sao? Xem phân tích chi tiết dưới phần bình luận.

**Đáp án: A — Centralized Orchestrator (Bộ điều phối tập trung)**

![Pasted image 20261202163141.png](https://lh3.googleusercontent.com/d/1kBfuguRvQbHruRZgaNtSuhcCyQfVDInv)

Dưới đây là phân tích chi tiết từng phương án và ngữ cảnh áp dụng thực tế của chúng:

**Tại sao A là phương án tối ưu (Centralized Orchestrator):**

Chỉ có duy nhất một agent nắm quyền sở hữu execution plan (kế hoạch thực thi). Agent này chịu trách nhiệm điều phối (dispatch), thu thập kết quả, retry (thử lại) và tổng hợp (synthesize). Các sub-agent (agent con) được thiết kế có chủ ý theo dạng stateless (không có trạng thái) và "ngu ngốc": nhận task (tác vụ), trả về kết quả là xong.

Đây không phải là điểm yếu, mà là một **tính năng (feature)**.

Khi có lỗi xảy ra, bạn biết chính xác cần phải debug ở đâu: bộ điều phối. Nó là nơi lưu trữ logic retry, timeout budget (ngân sách thời gian chờ) và các fallback path (đường dẫn dự phòng). Các sub-agent có thể crash (sập) và restart (khởi động lại) thoải mái mà không làm corrupt (hỏng) global state (trạng thái toàn cục), bởi vì bộ điều phối là thực thể duy nhất duy trì trạng thái đó.

LangGraph, CrewAI và mọi framework lập trình agent cấp độ production (sản phẩm thực tế) đều mặc định dùng mô hình này có lý do cả. Nó rất dễ debug, dễ observe (quan sát/giám sát) và có tính deterministic (xác định - chạy cùng một đầu vào luôn ra cùng một đầu ra). Bạn có thể replay (chạy lại) một tiến trình của orchestrator dựa trên state log (nhật ký trạng thái) của nó. Hãy thử làm điều đó với mô hình bàn giao ngang hàng (peer-to-peer) xem có được không.

**Tại sao B là chiếc bẫy (Decentralized Peer Handoff - Bàn giao phi tập trung):**

Nghe thì có vẻ rất "nghệ" về mặt lý thuyết. Các agent tự tổ chức với nhau, không bị nghẽn cổ chai ở tầng trên cùng.

Vấn đề nằm ở chỗ: ai là người giải quyết conflict (xung đột)? Nếu Agent A bàn giao việc cho Agent B, rồi Agent B lại thấy task này thuộc về Agent C, xong Agent C lại chuyền ngược lại cho Agent A — bạn sẽ dính một vòng lặp vô tận (cycle) mà không có circuit breaker (cơ chế ngắt mạch).

Mô hình peer handoff chỉ hoạt động tốt trong các pipeline đóng và được định nghĩa rõ ràng (giống như chuỗi Git commit hook). Nó sẽ "gãy" ngay lập tức khi bạn đụng đến conditional routing (điều hướng có điều kiện), error recovery (phục hồi lỗi) hoặc parallel fan-out (rẽ nhánh song song).


**Tại sao C chỉ được điểm rưỡi (Shared Blackboard - Bảng đen chia sẻ):**

Shared blackboard là một khái niệm có thật và rất hữu ích — nhưng đóng vai trò là một **data layer (tầng dữ liệu)**, chứ không phải là một coordination mechanism (cơ chế điều phối).

Việc các agent cùng đọc và ghi vào một shared state (trạng thái chung) rất phù hợp để truyền tải context ( ngữ cảnh). Thứ mà nó không thể làm tốt là orchestrate xem ai sẽ chạy tiếp theo, chạy khi nào và với input (đầu vào) nào. Cuối cùng, bạn sẽ lại phải tự dựng lên một orchestrator ẩn thông qua kỹ thuật polling (thăm dò liên tục) — bản chất vẫn thế, nhưng lại chẳng có tí visibility (khả năng quan sát) nào.

Hãy dùng blackboard để share state. Hãy dùng orchestrator để routing task. Chúng bổ trợ cho nhau chứ không thay thế cho nhau.


**Tại sao D chỉ giải quyết một bài toán cụ thể (Hierarchical Nesting - Phân cấp lồng nhau):**

Hierarchical orchestration là mô hình chính xác khi bản thân bài toán có tính chất phân cấp rõ ràng — chẳng hạn như một pipeline "tóm tắt các bài báo AI" được chia nhỏ thành 10 sub-task, và mỗi sub-task lại tiếp tục rẽ nhánh sâu hơn nữa.

Hạn chế ở đây là: tính đệ quy (recursion) làm tăng độ trễ (latency) và độ phức tạp khi debug ở mỗi tầng. Nếu bài toán của bạn không tự nhiên tách thành các sub-tree (cây con) gọn gàng, thì bạn đang cố thêm lớp indirection (gián tiếp) một cách vô ích. 

Hãy luôn mặc định ưu tiên dùng **flat centralized orchestration** (điều phối tập trung phẳng) trước. Chỉ khi nào bài toán bắt buộc phải dùng đến thì mới với tới mô hình phân cấp.

