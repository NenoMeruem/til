

### It’s 2am. Your LLM agent is on fire and every log says HTTP 200


![Pasted image 20261202170419.png](https://lh3.googleusercontent.com/d/1KiW3yfdEo_BrVDjccBU-PvJUXbEenBDU)




Đã 2 giờ sáng. Con LLM agent của bạn đang “toang” nặng, nhưng mọi dòng log đều báo **HTTP 200**.

Bạn đã deploy một AI support agent cách đây 6 tuần. Nó gọi các tool (công cụ), chain (chuỗi) từ 4-5 prompt cho mỗi request, query vector search và gọi ngược lại (callback) API của bạn. Người dùng bắt đầu phàn nàn. Câu trả lời sai lệch. Tiền token thì tăng gấp 3 lần so với tuần trước.

Bạn mở log lên. Mọi thứ vẫn xanh rờn (green). Bạn mở trace lên. Bạn chỉ thấy một span duy nhất mang tên `POST /chat` mất tận 14 giây. Hết. Đó là toàn bộ khả năng observability (khả năng quan sát hệ thống) mà bạn có.

Hệ thống hiện tại của bạn gồm:
*   NestJS API → OpenAI (GPT-4o + GPT-4o-mini) + Anthropic (Claude Sonnet làm fallback)
*   Khoảng 8.000 lượt chạy agent/ngày, mỗi lượt chain 3-7 lần gọi LLM + 2-4 lần gọi tool.
*   Chi phí token nhảy vọt từ $180/ngày lên $540/ngày trong tuần này, hoàn toàn mù tịt không biết flow nào gây ra.
*   Bộ Eval suite (kiểm thử) đạt 94% trong CI, nhưng user trên production lại gặp lỗi hallucination (ảo giác) mà bạn không tài nào reproduce (tái hiện) được.
*   Kỹ sư trực on-call bất lực không thể trả lời câu hỏi: *"Tại sao run này lại chậm / đắt / trả lời sai?"*

Bạn chỉ có đúng một sprint để giải quyết bài toán observability này trước thảm họa tiếp theo. Bạn sẽ instrument (gắn mã theo dõi) cái gì đầu tiên?

**A)** Triển khai Structured Trace ID xuyên suốt mọi LLM call + tool call, tính token ở cấp độ span (span-level), đo latency từng hop — dùng LangSmith, Helicone, hoặc Arize làm xương sống (backbone).

**B)** Xây dựng pipeline LLM-as-judge eval chạy trên một tập mẫu traffic production — dùng các assertion-based check (kiểm tra dựa trên khẳng định), các metric của ragas để bắt lỗi quality regression (suy giảm chất lượng) trước khi user kịp nhận ra.

**C)** Dựng dashboard quản lý chi phí (cost dashboard) theo model/agent/user kèm các cảnh báo ngân sách nghiêm ngặt (hard budget alert) — chặn đứng việc chảy máu token trước, mọi thứ khác tính sau.

**D)** Viết custom middleware để log toàn bộ prompt vào/ra, model, latency, số lượng token vào datastore riêng của bạn — tự chủ dữ liệu, không sợ vendor lock-in, muốn query kiểu gì cũng được.

Hãy chọn một — **A, B, C, hoặc D** — và giải thích tại sao.



**Tại sao phương án B là cái bẫy dành cho Senior Engineer:**

Evals (Đánh giá định lượng) trả lời cho một câu hỏi khác: *chất lượng đang tăng hay giảm theo thời gian?* Chúng không phải là công cụ debug (gỡ lỗi). Khi hệ thống production đang "toang", câu trả lời kiểu như "78% độ chính xác trên 200 mẫu gần nhất" chẳng giúp ích gì cho việc tìm ra request nào đã làm sập hệ thống. Tệ hơn nữa — nếu dùng evals mà không có tracing (truy vết), kết quả đó là vô căn cứ và không thể kiểm chứng (unfalsifiable). Khi điểm số giảm, bạn hoàn toàn mù tịt, không có cách nàoọc sâu vào các mẫu bị lỗi để xem *lý do tại sao*. Evals là Bước 2. Nó phải được xây dựng dựa trên nền tảng của tracing.

**Tại sao phương án C chỉ là giải pháp chữa phần ngọn (trị triệu chứng):**

"Chi phí tăng gấp 3" là thông tin mà bạn vốn đã thấy rõ trên hóa đơn rồi. Việc đo lường chi phí tổng hợp (aggregate cost) mà không có sự quy nạp đến từng span (khoảng thời gian thực thi của một tác vụ con) cũng giống như việc bạn biết căn phòng đang cháy nhưng lại không biết bức tường nào đang bén lửa. Bạn không thể tính toán chi phí theo từng agent hay từng user nếu trước đó chưa instrument (gắn mã đo lường) các span. Cảnh báo ngân sách ư? Có chứ, cứ deploy nó đi. Nhưng nếu coi đó là khoản đầu tư ưu tiên số một: bạn đang đi giải quyết bài toán cho Giám đốc Tài chính (CFO), chứ không phải cho kỹ sư trực chiến (on-call engineer).

**Tại sao phương án D thực ra lại thiếu tính thực tế (pragmatic):**

"Tự chủ dữ liệu, không bị phụ thuộc vào bên thứ ba (vendor lock-in)" là câu nói đã ngốn của nhiều team nhiều tháng trời hơn bất kỳ lý do nào khác. Để tự làm, bạn sẽ cần: schema (lược đồ dữ liệu) cho các chuỗi agent chạy lồng nhau, trình trực quan hóa cây trace (trace tree visualizer), correlation ID (mã định danh tương quan) cho các lời gọi async tool, logic sampling (lấy mẫu), chính sách lưu trữ (retention), ẩn danh hóa thông tin cá nhân (PII redaction), và tổng hợp chi phí. Bạn vừaíay hì hục tự dựng lại một phiên bản Langfuse tồi tệ trong thời gian rảnh, trong khi sự cố (incident) vẫn còn nguyên ở đó. Mọi công cụ LLM observability (khả năng quan sát) nghiêm túc hiện nay đều xuất ra các span tương thích với OpenTelemetry — bạn hoàn toàn có thể đổi vendor trong vòng một tuần nếu cần. Cứ xài dịch vụ của bên thứ ba trước đi, việc tự host (self-hosting) hãy để tính sau khi hệ thống của bạn thực sự lớn đến mức cần bài toán đó.

**Tại sao phương án A giành chiến thắng:**

![Pasted image 20261202172832.png](https://lh3.googleusercontent.com/d/1o1toFYUifLbLsXTsNvaSlKE3H53dwVGI)

Mọi vấn đề trong kịch bản này đều bắt nguồn từ một root cause (nguyên nhân gốc rễ) duy nhất — bạn không thể nhìn thấy hình thù của một chuỗi agent thực thi (agent run) trông như thế nào.

Chạy chậm? $\rightarrow$ Biết ngay trong 7 lần gọi LLM đó, lần nào chậm.
Đắt đỏ? $\rightarrow$ Biết ngay model nào ở bước nào đã đốt token của bạn.
Kết quả sai? $\rightarrow$ Biết ngay bước retrieval (truy xuất dữ liệu) nào trả về rác khiến prompt tiếp theo bị nhiễm độc.

Không có trace thì không có câu trả lời nào cho những câu hỏi trên. Và trace của LLM không giống như HTTP trace thông thường — bạn cần các span-level attributes (thuộc tính ở mức span): tên model, prompt token, completion token, chi phí, tên tool, ID tài liệu truy xuất, và payload (dữ liệu) thực tế của prompt/response. Đó là những gì mà LangSmith, Helicone, Arize, và Langfuse cung cấp cho bạn ngay khi "đập hộp" (out of the box).

Ngay khi bạn có nó trong tay: span 14 giây sẽ bung ra thành 7 sub-span (span con). Bạn sẽ thấy span mất 9 giây thực chất là do cơ chế fallback sang Claude bị kích hoạt vì dính rate limit (giới hạn tần suất). Vết đột biến tốn $540/ngày hóa ra là do một user đang spam một con agent tự gọi lại chính nó (recursive). Các lỗi hallucination (ảo giác của AI) tương quan hoàn toàn với các lần retrieval trả về 0 chunk dữ liệu.