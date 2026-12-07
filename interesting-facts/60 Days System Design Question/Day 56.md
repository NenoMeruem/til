

### Your background job ran for 4 minutes and nobody knows if it finished.


![Pasted image 20261202164048.png](https://lh3.googleusercontent.com/d/1L1HjYBLLzYOjYwVItNixCmsGnOyQoxjW)


### Background job của bạn chạy suốt 4 phút và chẳng ai biết nó đã xong chưa.

Đó không phải là vấn đề của Job Queue (Hàng đợi tác vụ). Đó là vấn đề thiếu thiết kế từ đầu (Missing Design).

Các tác vụ chạy dài (Long-running jobs) phá vỡ mọi giả định mà bạn từng xây dựng cho các Synchronous API (API đồng bộ). Load balancer của bạn sẽ Timeout (quá hạn) sau 30 giây. Mobile client của bạn chẳng biết có nên Retry (thử lại) hay không. Logic Retry của bạn lại chạy lại một job đã hoàn thành được một nửa.

Hãy hình dung một kịch bản thực tế:
Bạn đang xử lý việc upload video. Job mất từ 2 đến 8 phút. Hàng triệu người dùng. Bạn sẽ expose (cung cấp) cơ chế nào cho client?

*   **A) Polling endpoint** — Client liên tục gọi `/jobs/:id/status` mỗi 5 giây cho đến khi xong.
*   **B) Webhook** — Khi hoàn thành, job sẽ bắn một request POST về callback URL của client.
*   **C) SSE / WebSocket** — Server đẩy (push) các cập nhật tiến trình theo thời gian thực (real-time).
*   **D) Synchronous wait** — Giữ kết nối HTTP mở mãi cho đến khi job chạy xong.

Chỉ có **một** phương án có khả năng Scale (mở rộng) lên hàng triệu user mà không bắt cơ sở hạ tầng của bạn phải phụ thuộc vào Uptime (thời gian hoạt động liên tục) của client.

Các phương án còn lại đều tiềm ẩn những điểm chết trong môi trường Production (vận hành thực tế) mà phần lớn các team chỉ phát hiện ra lúc 3 giờ sáng.

Vấn đề sâu xa không nằm ở tầng Transport (truyền tải) — mà nằm ở **4 thứ này** chẳng ai làm đúng ngay từ lần đầu tiên:

*   **Idempotency (Tính bất biến/Idempotempot):** Mọi job phải đảm bảo an toàn khi chạy lại (re-run). Nếu logic Retry của bạn có nguy cơ trừ tiền hai lần, gửi email hai lần, hay xử lý dữ liệu hai lần — thì đó không gọi là retry, đó là bug đang chờ ngày phát nổ.
*   **Progress granularity (Độ chi tiết của tiến trình):** Tiến trình kiểu từ "0% lên 100%" hoàn toàn vô dụng cho một job kéo dài 6 phút. Bạn cần các trạng thái trung gian: `queued` (đã vào hàng đợi), `processing` (đang xử lý), `transcoding` (đang chuyển mã), `uploading` (đang tải lên), `complete` (hoàn thành). Client cần những thứ cụ thể này để hiển thị lên UI cho người dùng.
*   **Timeout vs Failure (Quá thời gian và Lỗi):** Một job ngừng phản hồi không có nghĩa là nó đã Failed (thất bại). Worker chết ngầm, bị OOM kill (hết RAM), hoặc Instance bị thu hồi — hệ thống hàng đợi của bạn cần cơ chế **Heartbeat** (nhịp tim kiểm tra sống chết) hoặc **Visibility Timeout**, chứ không chỉ dựa vào câu lệnh `try/catch`.
*   **Deduplication (Khử trùng lặp):** Client chắc chắn sẽ retry. Queue của bạn chắc chắn sẽ deliver (giao) lại message. Bạn cần một **Dedup key** (khóa chống trùng) gắn với request gốc ban đầu — chứ không phải gắn với lần chạy của job đó.

Hãy chọn một — **A, B, C, hoặc D** — và cho tôi biết lý do tại sao.


**A) Polling (Gửi request định kỳ) — Lựa chọn tối ưu cho đa số trường hợp**

![Pasted image 20261202164533.png](https://lh3.googleusercontent.com/d/1XOkVVgDhK2EypI2mkY9CaqTTTtW9-EvM)

Cơ chế này do **client** kiểm soát, mang tính **stateless** (không lưu trạng thái phía client) và dễ dàng **scale** (mở rộng) độc lập. Server không cần bận tâm việc client ngắt kết nối, retry (thử lại) hay crash — job cứ chạy và endpoint trả về status cứ thế phục vụ các truy vấn. 

Với một job mất 2–8 phút để hoàn thành, việc đặt khoảng thời gian **polling interval** là 5 giây tiêu tốn tài nguyên cực kỳ ít (trivially cheap). 

**Các quy tắc cốt lõi:** 
* Làm cho **job ID** có tính **stable** (ổn định) và **idempotent** (có gọi lại nhiều lần cũng chỉ ra một kết quả).
* Set **TTL** (Time-To-Live: thời gian sống) cho các bản ghi job để tránh việc tích tụ state (trạng thái) phình to mãi mãi.
* Sử dụng **exponential backoff** (chiến thuật tăng dần thời gian chờ khi retry) thay vì khoảng thời gian cố định. 

LinkedIn, YouTube và tính năng upload file dung lượng lớn (multipart upload) của S3 đều đang dùng Polling để theo dõi trạng thái các **async job** (job xử lý bất đồng bộ).


 **B) Webhook — Ý tưởng hay nhưng sai lầm nếu dùng làm mặc định**

Webhook cực kỳ phù hợp cho luồng giao tiếp **server-to-server** (máy chủ với máy chủ) nơi bên nhận sở hữu một **HTTPS endpoint** ổn định. 

Tuy nhiên, mô hình này sẽ phá sản khi áp dụng cho **mobile client** (do không có public URL), trong môi trường bị chặn bởi **NAT/firewall**, hoặc khi bên nhận bị sập (down) đúng thời điểm gửi dữ liệu. Lúc này, bạn sẽ phải xây dựng thêm **retry queue** (hàng đợi thử lại), đảm bảo **delivery guarantees** (cơ chế đảm bảo giao nhận) và **signature verification** (xác thực chữ ký) chỉ để hệ thống chạy ổn định. 

Webhook chỉ nên dùng như một cơ chế **supplementary** (bổ trợ) cho các **platform integrations** (tích hợp nền tảng) — chứ không nên dùng làm luồng thông báo chính cho **end-user** (người dùng cuối).

**C) SSE / WebSocket — Quá tốn kém cho bài toán này**

**Real-time push** (đẩy dữ liệu thời gian thực) là giải pháp tuyệt vời cho ứng dụng chat, **live dashboard** (bảng điều khiển trực quan) và công cụ soạn thảo cộng tác. 

Nhưng với một job mất 2–8 phút và chỉ trigger (kích hoạt) đúng một lần? Việc duy trì một **open connection** (kết nối mở), tốn một **file descriptor** (bộ mô tả tệp) chỉ để đổi lấy khoảng 3 lần thay đổi trạng thái có ý nghĩa là sự lãng phí và làm tăng độ phức tạp trong việc quản lý kết nối. 

**SSE** (Server-Sent Events) chỉ hợp lý khi bạn thực sự cần **sub-second updates** (cập nhật dưới một giây) hoặc **continuous streaming** (stream dữ liệu liên tục). Còn với tiến trình job bất đồng bộ, **polling** vừa rẻ vừa đơn giản hơn nhiều.

 **D) Synchronous wait (Chờ đồng bộ) — Một Production Antipattern (Phản mẫu trong môi trường Production)**

Việc giữ kết nối HTTP mở liên tục trong 2–8 phút sẽ bóp nghẹt **load balancer** của bạn (hầu hết đều có timeout mặc định từ 30–60 giây), chiếm dụng một **server thread** (luồng) hoặc **process** (tiến trình) của server, và khiến client hoàn toàn bế tắc nếu kết nối rớt giữa chừng. 

Đây chính là nguyên nhân khiến hệ thống rơi vào trạng thái "treo": job thì chạy xong xuôi nhưng client chẳng bao giờ nhận được kết quả vì rớt mạng ở phút thứ 3. 

**Tuyệt đối không bao giờ block** (chặn luồng) ở các tác vụ chạy dài hạn (**long-running work**). Hãy luôn **return immediately** (trả về ngay lập tức) kèm theo một **job ID**.