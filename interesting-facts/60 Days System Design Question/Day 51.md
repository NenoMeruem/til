Nodes: [[60 Days System Design Question]]
Tags: #system-design



### You’re building a B2B SaaS product

![Pasted image 20261201163752.png](https://lh3.googleusercontent.com/d/1gRNBCUIcGbs8gcE-qAiUn-gX1lQolsob)



Bạn đang xây dựng một sản phẩm B2B SaaS. Bạn có 50 khách hàng doanh nghiệp (enterprise). Mỗi bên đều yêu cầu phải cô lập dữ liệu (data isolation) riêng biệt. Một số dùng gói miễn phí (free tier). Vài khách hàng trả tới $50.000/năm và đòi hỏi cam kết mức độ dịch vụ (SLA guarantees).

Hệ thống hiện tại của bạn:

→ **Một Database duy nhất. Một Schema duy nhất.** Cột `tenant_id` nằm ở mọi bảng (table).

→ **Một App Server duy nhất** xử lý toàn bộ traffic.

→ Một khách hàng dùng gói miễn phí vừa chạy một câu lệnh bulk export (xuất dữ liệu lớn) được viết kém, làm "sập nguồn" Database của bạn trong suốt 40 giây. Hậu quả: Luồng thanh toán (checkout flow) của một khách hàng doanh nghiệp trả phí bị timeout (quá thời gian chờ).

Các nhà đầu tư (investors) đang nổi giận. Khách hàng enterprise kia cũng vậy.

Bài toán kỹ thuật đặt ra: **Làm sao để cô lập tenant (khách hàng thuê bao) mà không phải viết lại toàn bộ sản phẩm?**

A) **Giữ nguyên Shared DB (DB dùng chung)** — Bổ sung Row-Level Security (Bảo mật cấp dòng) + Query Budget (Hạn mức truy vấn) cho từng tenant để siết chặt giới hạn.

B) **Schema-per-tenant (Mỗi tenant một Schema)** — Mỗi khách hàng sở hữu một schema riêng trong cùng một instance Postgres, việc chạy migration (di trú DB) thực hiện trên từng schema.

C) **Database-per-tenant (Mô hình silo)** — Mỗi khách hàng enterprise có một DB chuyên dụng riêng. Gói miễn phí tiếp tục dùng chung pool.

D) **Middleware bridge (Cầu nối trung gian)** — Định tuyến request đến các cluster DB riêng của từng tenant dựa trên một bảng registry (thanh tra/đăng ký tenant), gói miễn phí ở lại pool chung.

*   Một phương án chỉ là "miếng băng dán vết thương" (tạm bợ).
*   Một phương án sẽ sập toàn hệ thống khi đạt mốc 500 tenants.
*   Và một phương án chính là cách mà Notion, Salesforce, và mọi hệ thống B2B tầm cỡ quy mô lớn đang vận hành thực tế.

**Hãy chọn một — A, B, C, hoặc D — và giải thích tại sao.** Phân tích chi tiết ở phần bình luận (bao gồm cả lỗi "hàng xóm ồn ào" - *noisy neighbor failure mode* mà không ai cảnh báo trước cho bạn).



 **Lý do Mô hình D giành chiến thắng (Cầu nối Middleware — Mô hình lai/Hybrid):**

Đây là design pattern mà Salesforce, HubSpot và mọi nền tảng B2B SaaS trưởng thành cuối cùng đều hướng tới.

**Kiến trúc:**

→ **Tenant miễn phí / quy mô nhỏ (Free/small tenants):** Dùng chung một Pool Database (tối ưu chi phí, mức độ rủi ro chấp nhận được).

→ **Tenant tầm trung (Mid-tier tenants):** Mỗi tenant một Schema riêng (Schema-per-tenant) nằm trong một cụm Postgres chung (Shared Postgres cluster).

→ **Tenant doanh nghiệp lớn (Enterprise tenants):** Cụm Database riêng biệt (Full isolation - cách ly hoàn toàn, đảm bảo được các cam kết SLA).

Một **Tenant registry** (sử dụng Redis hoặc một microservice gọn nhẹ) sẽ làm nhiệm vụ ánh xạ từ `tenant_id` sang `connection config` (cấu hình kết nối) tại thời điểm có request (request time). App server của bạn không cần quan tâm tenant đang dùng mô hình nào — nó chỉ cần hỏi registry và nhận về chuỗi kết nối (connection string).

**Lợi ích đạt được:**

→ **Cô lập hiện tượng "Neigbor ồn ào" (Noisy neighbor):** Một tiến trình export dữ liệu bị lỗi lơ lửng ở tầng Free chỉ có thể ảnh hưởng đến các tenant Free khác.

→ **Khách hàng Enterprise được bảo vệ tuyệt đối:** Họ không thể tác động chéo lẫn nhau. Chấm hết.

→ **Dễ dàng upgrade tenant:** Bạn có thể chuyển tenant lên mức độ cách ly cao hơn khi họ phát triển lớn mạnh — mà không cần sửa đổi một dòng code ứng dụng nào.

→ **Tuân thủ GDPR dễ dàng:** Việc xóa dữ liệu theo chuẩn GDPR đối với khách hàng Enterprise chỉ là một lệnh `DROP DATABASE`, thay vì phải chạy chuỗi lệnh cascade delete phức tạp trên các bảng dữ liệu dùng chung (shared tables).


**Lý do Mô hình A thất bại (Row-level security + Query budgets):**

RLS (Bảo mật cấp dòng) hoạt động tốt. Query budgets (giới hạn truy vấn) cũng vậy. Nhưng tất cả chúng lại chung một tiến trình DB (DB process). Một tenant mở 500 kết nối đồng thời, gây ra table lock (khóa bảng), hoặc làm đầy thanh ghi WAL — sự cố đó sẽ lan ra và làm ảnh hưởng đến mọi tenant khác trên cùng instance. Bạn có thể throttle (bóp băng thông/CPU), nhưng bạn không thể kiểm soát được vụ nổ I/O (I/O blast radius) một khi nó đã lọt vào vùng đệm buffer pool.

Đây chỉ là giải pháp "vá víu" (band-aid). Dùng ổn với 5 tenant, nhưng sẽ sụp đổ ở con số 50.


**Lý do Mô hình B tiềm ẩn rủi ro (Schema-per-tenant):**

Mô hình Schema-per-tenant thoạt nghe có vẻ rất sạch sẽ (clean). Đúng là như vậy, cho đến khi:

→ **Ác mộng Migration:** 300 tenant cần chạy migration database. Đồng nghĩa với 300 câu lệnh DDL chạy tuần tự trên một instance Postgres. Cửa sổ bảo trì (Migration window) biến thành một rủi ro kéo dài hàng giờ đồng hồ.

→ **Cạn kiệt Connection Pool:** Khi đạt mốc 500 tenant, bạn sẽ ngốn các connection slot nhanh hơn cả cách bạn dùng PgBouncer để cứu vãn.

→ **Tranh chấp khóa (Locks):** Một câu query chạy dài (long-running query) ở `schema_tenant_247` vẫn có thể giữ lock trên các bảng hệ thống chung (shared system tables). Vấn đề noisy neighbor không hề biến mất — bạn chỉ là nhìn nó không rõ bằng mắt thường mà thôi.

Schema-per-tenant chỉ là một cực đại cục bộ (local maximum). Bạn sẽ đâm đầu vào bức tường giới hạn scale của Postgres trước khi nhận được mấy lợi ích mà mô hình này mang lại.

**Lý do Mô hình C quá đắt đỏ khi triển khai quá sớm (Full silo):**

Mô hình silo (cô lập toàn phần) là mô hình cách ly chuẩn xác nhất cho khách hàng Enterprise. Tuy nhiên, nếu áp dụng nó cho *tất cả* mọi tenant — bao gồm cả tier miễn phí với 1.000 tài khoản — đồng nghĩa với việc bạn phải dựng 1.000 instance Postgres. Chi phí cứ thế độI lên tới $40.000/tháng tiền cước AWS RDS trước khi bạn kiếm được dù chỉ một đô-la đầu tiên.

Full silo cho tất cả mọi người là đích đến cuối cùng (endgame) hoàn hảo cho top 5% tệp khách hàng của bạn. Nhưng áp dụng nó tràn lan thì lại là **overengineering** (thiết kế quá đà, phức tạp hóa vấn đề).