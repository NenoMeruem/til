

### You’re designing the architecture for a new SaaS platform from scratch.


![Pasted image 20261202173957.png](https://lh3.googleusercontent.com/d/1tGX1LL9nzgZWW9K7qSUhMENn5aLum_Tc)




Bạn đang thiết kế kiến trúc từ con số không (from scratch) cho một nền tảng SaaS hoàn toàn mới.

Yêu cầu bài toán: Gánh được 50.000 requests/giây ngay khi launch, hệ thống đa giá trị (multi-tenant), xử lý real-time, user toàn cầu, và tích hợp sẵn AI inference.

CTO cho bạn 3 tháng và một tờ giấy trắng (blank slate).

Bạn đã trằn trọc suy nghĩ cả tuần nay. Cuối cùng, bạn cũng ngồi xuống và vẽ hộp (box) đầu tiên lên bảng trắng.

Và đây là những gì các kỹ sư thực sự tranh luận trong phòng họp đó:

**A) Chơi lớn với Microservices phân tán** — Tách bạch ngay từ ngày đầu các service riêng biệt như: Auth (xác thực), Billing (thanh toán), Inference (chạy AI), và Core Domain (nghiệp vụ chính). Scale độc lập từng service.

**B) Bắt đầu với Modular Monolith** — Gom thành một deployment unit duy nhất nhưng phân rã rõ ràng các module bên trong. Chỉ tách service (extract services) khi có một ranh giới nghiệp vụ thực sự chứng minh được sự cần thiết phải tách.

**C) Chạy Serverless toàn tập** — Dùng Lambda/Cloud Functions cho mọi endpoint, DynamoDB lưu state, SQS xử lý bất đồng bộ (async). Không cần quản lý infra, scale về 0 khi hết traffic đột biến (burst).

**D) Kiến trúc hướng sự kiện (Event-Driven Architecture)** — Lấy Kafka làm xương sống (backbone), mọi service giao tiếp qua event, tuyệt đối không gọi API trực tiếp giữa các service ngay từ ngày đầu.

Còn 60 ngày. 60 bài toán đánh đổi (tradeoffs). Và đây là quyết định cuối cùng.

Chọn đi — **A, B, C hay D** — và đưa ra lý do cho tôi biết. Phân tích chi tiết (full breakdown) ở phần bình luận.



**A) Dùng Microservices ngay từ ngày đầu — Sai lầm**

Nghe mức tải 50.000 RPS (Request Per Second - Yêu cầu mỗi giây), bạn có thể nghĩ ngay đến việc phải dùng kiến trúc **microservices**. Nhưng thực tế không phải vậy.

Đó chỉ là bài toán cân bằng tải (load balancing) đã có sẵn lời giải, chứ chưa phải là bài toán phân rã hệ thống (distribution problem).

Những gì bạn thực sự nhận được khi áp dụng microservices từ ngày đầu là:
• Hơn 6 services được deploy độc lập trước cả khi bạn xác định được **domain boundaries** (ranh giới nghiệp vụ) thực sự của mình.
• Các **distributed transactions** (giao dịch phân tán) phức tạp trải dài từ auth (xác thực), billing (thanh toán), inference (chạy mô hình AI), cho đến core domain (nghiệp vụ cốt lõi).
• **Network hops** (độ trễ do nhảy mạng) xuất hiện trên mọi request — thứ vốn trước đây chỉ là các lời gọi hàm nội bộ (in-process calls).
• Tốn 3 tháng chỉ để làm **infra** (hạ tầng) thay vì tập trung phát triển **product** (sản phẩm).

Quy tắc “team hai chiếc pizza” nổi tiếng của Amazon vốn dành cho các **existing services** (service đã tồn tại) với các ranh giới nghiệp vụ đã rõ ràng. Nó không dành cho các **new domains** (lĩnh vực mới) nơi bạn vẫn đang loay hoay tìm xem ranh giới đó nằm ở đâu.

Việc xác định **domain boundary** mới là phần khó nhất. Và hiện tại, bạn còn chưa biết nó là gì.

**C) Dùng Serverless — Sai lầm (cái bẫy của Senior Engineer)**

Tính năng “scales to zero” (co giãn về 0 khi không có tải) nghe rất hấp dẫn... cho đến khi bạn tính tiền chi phí duy trì mức 50k RPS liên tục trên AWS Lambda.

Bài toán chi phí:
• 50.000 req/s × thời gian xử lý trung bình 100ms = 5.000 tiến trình Lambda chạy đồng thời (concurrent executions).
• Ở quy mô đó, tiền bạn trả còn đắt hơn việc thuê một cụm **reserved EC2 cluster** (máy chủ ảo EC2 đặt trước).
• **Cold starts** (hiện tượng khởi động lạnh) là có thật, trong khi bạn đã lỡ hứa với khách hàng là hệ thống chạy “real-time” (thời gian thực).
• Đưa AI inference vào Lambda = cold start + giới hạn RAM + hard timeout 15 phút = cực hình.

Serverless chỉ thực sự tối ưu cho các tác vụ dạng **bursty** (bùng nổ lưu lượng bất ngờ) và sự kiện không đoán trước. Một ứng dụng SaaS có tải ổn định và yêu cầu real-time chắc chắn không nằm trong số đó.


**D) Dùng Event-driven ngay từ ngày đầu — Sai lầm**

Điểm này thường làm khó các lập trình viên vừa đọc xong các bài viết về cách Kafka đang vận hành tại Netflix hay Uber.

Kiến trúc **Event-driven** (hướng sự kiện) là đáp án đúng — *nhưng là dành cho* Netflix và Uber, sau khi họ đã vẽ xong bản đồ nghiệp vụ của mình.

Việc khởi đầu với Kafka trước cả khi bạn có một hệ thống chạy ổn định đồng nghĩa với việc:
• Mọi tính năng đều đòi hỏi phải có một **event schema** (lược đồ sự kiện), một **producer** (bên phát sự kiện) và một **consumer** (bên tiêu thụ sự kiện) thì mới chạy được.
• Mất thời gian debug kiểu *"tại sao cái event này lại không được xử lý"* ngay trong tuần thứ 2 của dự án.
• Phải dùng **eventual consistency** (tính nhất quán cuối cùng) làm mặc định, trong khi bạn còn chưa biết rõ thao tác nào thực sự cần **strong consistency** (tính nhất quán mạnh).
• Gánh thêm **operational overhead** (chi phí vận hành) của Kafka trước khi kịp validate (kiểm chứng) xem sản phẩm có sống được không.

Event-driven là một dạng **optimization** (tối ưu hóa) cho một hệ thống đã ổn định. Nó không phải là nền tảng khởi đầu cho một hệ thống còn đang mơ hồ.

 **B) Modular Monolith — Lựa chọn chính xác**


![Pasted image 20261202174114.png](https://lh3.googleusercontent.com/d/1Vnd4AOTCc1Ur9g8-ebNOZf_fvFkk-d2T)

Rào cản lớn nhất lúc này không phải là **scale** (khả năng mở rộng), mà là quỹ thời gian 3 tháng ngắn ngủi cùng sự mơ hồ về ranh giới nghiệp vụ.

Một kiến trúc **Modular Monolith** (Khối nguyên khối dạng mô-đun) sẽ mang lại cho bạn:
• **Fast iteration** (vòng lặp phát triển nhanh) — không bị gánh nặng bởi **network serialization overhead** (chi phí tuần tự hóa dữ liệu qua mạng), không cần quản lý version cho các **cross-service API contracts** (giao diện API giữa các service).
• Các **module boundaries** thực sự được ép buộc ngay trong code (auth, billing, inference, core domain — không dùng chung bảng database, không gọi trực tiếp chéo giữa các module).
• **Single deploy** (một lần deploy duy nhất), **single observability surface** (một bề mặt giám sát duy nhất), **single transaction boundary** (một ranh giới giao dịch duy nhất).
• **Khả năng bóc tách service sau này** — khi bạn đã biết chính xác đâu là ranh giới thực sự.

Khi phần tính năng billing (thanh toán) đạt mức 10k RPS một cách độc lập và cần scale riêng biệt, bạn tiến hành **extract** (bóc tách) nó ra. Lúc này, ranh giới đã rất sạch sẽ. Quá trình **migration** (di chuyển hệ thống) lúc này chỉ là một pha **refactor** (tái cấu trúc code), chứ không phải viết lại từ đầu (rewrite).

Riêng đối với phần **AI inference**: độ trễ (latency) chủ yếu nằm ở phần I/O của model (mất từ 50–500ms), chứ không phải do code ứng dụng của bạn. Đó là lý do bạn nên đặt nó đằng sau một **internal interface** (giao diện nội bộ) sạch sẽ — chứ không phải biến nó thành một service độc lập ngay từ ngày đầu tiên.