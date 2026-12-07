

### Your payment service charged a customer twice.


![Pasted image 20261202173817.png](https://lh3.googleusercontent.com/d/1pAsqBtDmbCXKhQ1NgpzaYckwzdUX2Cpa)



**Cùng một request. Khác response code. Client retry (thử lại). Hệ thống của bạn không có logic dedup (khử trùng lặp).**

Đó không phải là **race condition** (điều kiện tranh chấp). Đó là một thiết kế bị thiếu sót.

Và vấn đề cốt lõi không phải là có nên dùng **idempotency key** (khóa bất biến) hay không, mà là *bạn tạo ra chúng bằng cách nào*.

Hãy hình dung kịch bản sau:

API của bạn xử lý thanh toán. Client chắc chắn sẽ retry khi mạng lỗi. Các lời gọi **downstream** (tới hệ thống phía sau như Stripe, đẩy message vào Kafka, hoặc cộng tiền ví) một khi đã kích hoạt thì không thể **rollback** (hoàn tác). Từ góc nhìn của client, một lỗi `500 Internal Server Error` hoặc **timeout** trông y hệt như một lời nhắc: *"hãy thử lại đi"*.

Vậy bạn sẽ chọn chiến lược **idempotency** nào?

### A) Client-generated keys (Client tự sinh khóa)
Client gửi kèm một UUID trong mọi request (Header dạng: `Idempotency-Key: <uuid>`). Server của bạn lưu ánh xạ `key -> response` vào Redis với **TTL** (thời gian sống) là 24 giờ. Gửi trùng request ư? Trả về luôn **cached response** (phản hồi đã lưu cache), không xử lý lại gì cả.

### B) Server-generated keys (Server sinh khóa)
Client gọi endpoint `POST /payments/init` trước. Server trả về một **one-time key** (khóa dùng một lần). Client dùng khóa này để gọi API thanh toán thực tế. Server sẽ kiểm soát toàn bộ vòng đời của khóa — từ việc **rotation** (xoay vòng), **expiry** (hết hạn), cho đến **scope** (phạm vi sử dụng).

### C) Deterministic key từ business fields (Khóa tất định từ nghiệp vụ)
Không cần UUID. Bạn tạo **hash** từ các trường xác định tính duy nhất: `sha256(customer_id + order_id + amount + currency)`. Cùng một ý đồ nghiệp vụ = cùng một key. Chẳng cần phối hợp gì với client cả.

### D) Outbox + Idempotent Consumer (Mô hình Outbox kết hợp xử lý khử trùng lặp)
Quên chuyện lưu key đi. Hãy ghi **payment intent** (ý định thanh toán) vào một bảng **outbox table** nằm chung **DB transaction** với giao dịch nghiệp vụ của bạn. Một background worker sẽ xử lý nó theo cơ chế **exactly-once** (đúng một lần) bằng cách dùng **record ID** làm **dedup token**. Các **



**A) Client-generated keys (Key do Client tự sinh) — ✅ TIÊU CHUẨN VÀNG (GOLD STANDARD) CHO CÁC API NGOÀI (EXTERNAL APIs)**

![Pasted image 20261202173941.png](https://lh3.googleusercontent.com/d/1ke-Bs2YAzPjFnmm0QtAJFgwhDaFWj9Sp)

Đây là cách Stripe và Braintree đang làm. Lý do: **Client là bên sở hữu `intent` (ý định giao dịch), nên Client sẽ sở hữu key (Idempotency Key).**

Flow chuẩn chỉnh hoạt động hiệu quả trong môi trường production:

1. Ghi key vào database với trạng thái `pending` trước khi xử lý (sử dụng lệnh `Redis SET NX`).
2. Tiến hành xử lý thanh toán (charge).
3. Update key thành trạng thái `completed` kèm theo toàn bộ response body.

**Phải ghi key trước, không được ghi sau.** Nếu hệ thống bị crash (sập) ở khoảng thời gian giữa lúc thanh toán thành công và lúc ghi key — bạn sẽ vừa trừ tiền thẻ của khách mà không có bản ghi `dedup` (chống trùng lặp) nào cả. Khi client retry (gọi lại request), hệ thống sẽ bị charge tiền lần nữa.

**Phạm vi của Key (Key scoping) rất quan trọng:** Phải scope theo `(customer_id, key)` chứ không được dùng global (toàn cục). 
* **TTL (Time-To-Live):** Mức chuẩn là 24 giờ, hoặc 72 giờ đối với các client hay retry liên tục. 
* Sau khi hết hạn, nếu dùng lại chính UUID đó thì hệ thống sẽ coi là **request mới** — hãy tài liệu hóa (document) điểm này rõ ràng.


**B) Server-generated keys (Key do Server sinh) — ✅ LỰA CHỌN ĐÚNG KHI KHÔNG TIN TƯỞNG CLIENT**

Việc chia làm 2 bước (two-step) thoạt nhìn có vẻ rườm rà (overhead), nhưng thực chất đó lại là một tính năng (feature).

Lời gọi khởi tạo (`init call`) sẽ mang lại cho bạn những lợi ích sau: 
* Pre-validation (tiền kiểm tra) trước khi tiền được chuyển đi.
* Có `audit trail` (dấu vết kiểm toán) tại thời điểm cấp key.
* Chống lại việc client gửi lên các UUID rác (như v1 timestamps, ID tuần tự tăng dần, hoặc các giá trị không duy nhất).
* Kiểm soát hoàn toàn `lifecycle` (vòng đời) của key từ phía server.

**Điểm sáng:** Phù hợp với các API giao tiếp nội bộ giữa các service với nhau (`service-to-service APIs`), môi trường bị quản 

lý nghiêm ngặt (regulated environments), hoặc bất cứ nơi nào mà việc trùng lặp key (`key collision`) là vấn đề vi phạm compliance (tuân thủ quy định).

**Điểm hạn chế:** Các ứng dụng mobile hoạt động trên mạng kém (flaky networks) giờ đây phải thực hiện 2 lần gọi API, và cả hai lần này đều có thể thất bại độc lập nhau. Độ phức tạp khi xử lý retry sẽ tăng lên chứ không giảm đi.


**C) Deterministic key (Key tất định / sinh dựa trên thuật toán băm) — ✅ CÁI BẪY CỦA SENIOR ENGINEER**

Trông thì rất sạch sẽ và gọn gàng, nhưng lại sụp đổ ngay khi gặp các request retry hợp lệ.

Cùng một khách hàng, cùng số tiền, cùng một mặt hàng — nhưng đây là một **đơn hàng hoàn toàn mới** được tạo ra ngay sau một giao dịch hoàn tiền (refund). Lúc này, mã hash của bạn sẽ trùng khớp với một request cũ đã `completed`. Kết quả là hệ thống trả về kết quả `success` (được cache) cho một khoản thanh toán hoàn toàn mới đáng lẽ phải được xử lý.

**Điểm lỗi thứ hai:** Sự dịch chuyển trong việc serialize dữ liệu (field serialization drift) giữa các phiên bản SDK khác nhau. SDK v1 sắp xếp các field khác với SDK v2, dẫn đến mã hash khác nhau. Cửa sổ chống trùng lặp (`dedup window`) của bạn sẽ biến mất trong âm thầm.

**Khi nào nên dùng:** Chỉ dùng deterministic key cho việc chống trùng lặp các job nội bộ — ví dụ như cron task, batch pipeline — nơi mà business intent (nghiệp vụ) thực sự là duy nhất. **Tuyệt đối không dùng cho luồng thanh toán hướng về phía khách hàng (customer-facing payment flows).**


 **D) Outbox + idempotent consumer — ✅ MẠNH MẼ NHẤT CHO HỆ THỐNG PHÂN TÁN (DISTRIBUTED SYSTEMS)**

Đây là giải pháp duy nhất giúp bản ghi thanh toán (payment record) và sự kiện ở tầng hạ lưu (downstream event) đạt tính nguyên tử (`atomic`).

**Điểm yếu của các mô hình A / B / C:** Việc ghi Redis key, ghi Database, và gọi API sang bên thứ ba (như Stripe) là **ba thao tác hoàn toàn tách biệt**. Nếu hệ thống crash ở khoảng giữa bất kỳ hai thao tác nào = trạng thái hệ thống sẽ bị không nhất quán (`inconsistent state`).

**Mô hình Outbox giải quyết vấn đề này bằng cách:**
1. Ghi bản ghi thanh toán + sự kiện outbox vào **cùng một transaction** của Database.
2. Worker xử lý các tiến trình ở hạ lưu (như gọi Stripe, đẩy message lên Kafka) bằng cách dùng ID của hàng dữ liệu (row ID) làm `dedup token`.
3. Các consumer ở hạ lưu sẽ dựa vào ID sự kiện để thực hiện deduplicate (chống trùng lặp).

**Lợi ích:** Không cần kho lưu trữ key riêng biệt, không phụ thuộc vào Redis. Cơ chế `exactly-once` (xử lý đúng một lần) được ép buộc ngay tại tầng Database.

**Cái giá phải trả:** Cần bảng `outbox` + worker chạy ổn định + consumer phải idempotent. Đây là hạ tầng thực thụ (real infrastructure). Sẽ là "vít dao mổ trâu đi cắt tiết gà" nếu dùng cho hệ thống chỉ có 100 giao dịch/ngày. Nhưng đây lại là **kiến trúc duy nhất có thể biện minh được** khi hệ thống đạt ngưỡng 10K TPS (giao dịch mỗi giây) đi kèm các yêu cầu khắt khe về pháp lý.