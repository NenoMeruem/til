Nodes: [[60 Days System Design Question]]
Tags: #system-design

### Your AI agent just got a user message: _“Book me a flight to Dubai next Friday.”_


![Pasted image 20261130162401.png](https://lh3.googleusercontent.com/d/1z84wckQohLUHlX1jgKAAbvAyLW7hzd1E)



AI Agent của bạn vừa nhận được một user message (tin nhắn từ người dùng): *"Book cho tôi một chuyến bay đi Dubai vào thứ Sáu tới."*

LLM đang có sẵn quyền truy cập vào 12 tools (công cụ): `search_flights`, `get_user_preferences`, `check_calendar`, `book_flight`, `send_confirmation`, `get_weather`…

Làm sao để agent quyết định nên gọi tool nào, theo thứ tự nào, và khi nào thì dừng lại?

*   **A) Vòng lặp ReAct (ReAct loop)** — Model suy luận từng bước (step-by-step), xuất ra một "thought" (suy nghĩ) rồi chọn từng tool một, quan sát output (đầu ra), lặp lại quá trình này cho đến khi nó tự quyết định là đã hoàn thành.
*   **B) Gọi tool song song (Parallel tool calling)** — Model xuất ra TẤT CẢ các tool call cần thiết chỉ trong một response duy nhất, thực thi chúng một cách đồng thời (concurrently), rồi nạp ngược tất cả kết quả về lại trong một lần update context.
*   **C) Schema hàm bắt buộc (Forced function schema)** — Bạn khóa model vào một JSON schema cực kỳ nghiêm ngặt cho mỗi lượt (turn); nó không được sinh ra text tự do (free text), mà chỉ được trả về các cấu trúc tool call do bạn định nghĩa sẵn.
*   **D) Phân tách Planner-executor (Planner-executor split)** — Một lightweight planner LLM (model lập kế hoạch hạng nhẹ) sẽ tạo sẵn một DAG (Directed Acyclic Graph - đồ thị có hướng không có chu trình) chứa các tool call, một executor riêng biệt sẽ chạy đồ thị đó, và kết quả chỉ được trả ngược về cho planner tại các điểm checkpoint (điểm kiểm tra).

**Hãy chọn một phương án — A, B, C, hoặc D — và giải thích lý do tại sao bạn lại chọn nó cho môi trường production.**


 **A — Vòng lặp ReAct: Lựa chọn tối ưu cho đa số trường hợp**
 
![Pasted image 20261130162652.png](https://lh3.googleusercontent.com/d/1-Dv845A4REkAtmyeC5JeGdXDMij6BEFN)

ReAct (Reason + Act: Suy luận + Hành động) đang là design pattern (mẫu thiết kế) thống trị trong môi trường production (thực tế) có lý do của nó.

Model (mô hình) sẽ xuất ra một đoạn `Thought:` giải thích những gì nó đang làm, tiếp theo là một `Action:` gọi một tool (công cụ) đơn lẻ, sau đó observe (quan sát) kết quả trả về trước khi quyết định bước tiếp theo.

**Tại sao nó hiệu quả:**
*   Mỗi step (bước) đều có thể **observable** (quan sát được) và **debuggable** (dễ gỡ lỗi).
*   Model có thể **bail out** (thoát sớm), **retry** (thử lại) hoặc **change direction** (đổi hướng) sau mỗi kết quả từ tool.
*   Hoạt động tốt ngay cả với các tool có **side-effect** (tác dụng phụ) — bạn có thể **gate** (chặn/kiểm soát) các lời gọi nguy hiểm.
*   Được hỗ trợ **natively** (nguyên bản) bởi OpenAI, Anthropic, LangChain, LlamaIndex ngay khi 'out-of-the-box' (mở hộp).

**Cạm bẫy:** ReAct mang tính **sequential** (tuần tự). Nếu bạn cần gọi `get_user_preferences` VÀ `check_calendar` VÀ `search_flights` trước khi gọi `book_flight`, bạn đang mất tới 3 **round-trip** (lượt gửi-nhận request) trong khi lẽ ra chỉ cần 1.

 **B — Gọi tool song song (Parallel Tool Calling): Dùng khi có thể độc lập dữ liệu**

Các LLM hiện đại (GPT-4o, Claude 3.5+) có khả năng emit (sinh ra) nhiều lệnh gọi tool trong cùng một response (phản hồi).
Nếu các tool độc lập nhau — hãy chạy chúng **song song (in parallel)**. Cải thiện **latency** (độ trễ) cực kỳ lớn.
*Ví dụ:* `get_user_preferences` và `check_calendar` không phụ thuộc gì vào nhau. Hãy gọi cả hai cùng lúc. Sau đó, feed (truyền) cả hai kết quả ngược lại model trước khi gọi `search_flights`.
**Cạm bẫy:** Không phải tool nào cũng độc lập. Nếu Tool B cần output (đầu ra) của Tool A mà bạn lại gọi song song, luồng **context** (ngữ cảnh) sẽ bị phá vỡ. Model sẽ không "hiểu" được tại sao B lỗi (vì A chưa chạy xong) — nó chỉ nhận về một bad result (kết quả tệ) và rất dễ xảy ra hiện tượng **hallucinate** (ảo giác) để tìm cách sửa lỗi.
**Production pattern:** Dùng parallel calling cho pha **fan-out** (phân tán tác vụ), và dùng ReAct cho pha ra quyết định tuần tự

 **C — Ép buộc Schema hàm (Forced Function Schema): Cạm bẫy của Senior Engineer**

Trông có vẻ như bạn đang kiểm soát được hệ thống. Nhưng thực tế nó lại đang giới hạn bạn.
Khi bạn ép buộc chế độ strict JSON schema (ràng buộc schema nghiêm ngặt), bạn đã tước đi khả năng **reason** (suy luận) trước khi gọi tool của model.
Điều này sẽ hỏng rất nhanh khi:
*   **Intent** (ý định) của user mơ hồ (liệu agent nên gọi `search_flights` hay gọi `clarify_intent` để hỏi lại?).
*   Một tool bị lỗi và model cần phải tự quyết định xem nên retry hay give up (bỏ cuộc).
*   Bạn cần **conditional logic** (logic điều kiện) giữa các bước.
Hãy dùng schema enforcement để **output validation** (kiểm định đầu ra), chứ không phải để **tool dispatch** (điều phối tool). Hãy validate những gì trả về từ model — đừng cùm tay cùm chân model ngay từ đầu vào...


 **D — Chia tách Planner-Executor 🏗️ Đúng bài toán quy mô lớn, nhưng quá thừa thãi cho phần lớn trường hợp**

Đây là kiến trúc đằng sau các production agentic pipeline như Devin, các hệ thống kiểu AutoGPT, và các enterprise agent framework (khung agent doanh nghiệp).
**Planner** (bộ lập kế hoạch) sẽ xây dựng sẵn một **DAG** (Đồ thị có hướng không có chu trình) gồm các lệnh gọi tool ngay từ đầu. **Executor** (bộ thực thi) sẽ chạy nó. Planner chỉ nhảy vào can thiệp lại tại các **checkpoint** (điểm dừng kiểm tra) hoặc khi có lỗi xảy ra.
**Lợi ích:**
*   **Parallelism by default** (Mặc định chạy song song vì DAG đã có sẵn các dependency edge - cạnh phụ thuộc rõ ràng).
*   **Cost-efficient** (Hiệu quả về chi phí — model planner mạnh mẽ ít phải chạy hơn).
*   **Auditable** (Có thể kiểm toán — bạn có thể kiểm tra kế hoạch trước khi cho chạy).
**Cạm bẫy:** Planner bắt buộc phải lên được plan chính xác 100% trước khi quá trình execution bắt đầu. Nếu thế giới thay đổi giữa chừng (API trả về dữ liệu bất ngờ, user đổi ý định), bạn sẽ phải làm **replanning** (lên kế hoạch lại). Đó lại là một bài toán phức tạp khác.
Hầu hết các team thường áp dụng mô hình này quá sớm. Hãy bắt đầu với ReAct. Thêm parallel tool calling khi độ trễ bắt đầu làm khó bạn. Chỉ khi nào bạn xây dựng các multi-step workflow (quy trình nhiều bước) phức tạp với hơn 10 tool và có nhu cầu parallelism thực sự, lúc đó hãy nghĩ đến Planner-Executor...