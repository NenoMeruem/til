Nodes: [[60 Days System Design Question]]
Tags: #system-design


### Your migration ran fine in staging.


![Pasted image 20261202160810.png](https://lh3.googleusercontent.com/d/1knqrAw05_GXQsAso1sGfJuQoMJsRIwFw)




Migration của bạn chạy mượt mà ở môi trường **staging**. Nhưng khi bạn **run migration** đó trên **production**...

Ứng dụng **sập (down)**. Không phải vì câu lệnh SQL bị lỗi. Mà là vì bạn chạy nó trực tiếp trên một **live table** chứa 40 triệu **rows** (bản ghi), trong khi có tới 8 **services** đang **active write** (ghi dữ liệu liên tục) vào đó.

**Bài toán của bạn:**

→ **PostgreSQL**. Bảng `users`. 40 triệu **rows**. 8 **microservices** đang ghi dữ liệu đồng thời.

→ **Yêu cầu sản phẩm**: Tách trường `full_name` thành `first_name` + `last_name`.

→ Bạn có một **maintenance window** (khung giờ bảo trì) dài 2 tiếng vào tối nay.

**Câu hỏi kỹ thuật đặt ra:** Làm thế nào để **deploy** tính năng này mà không gây **downtime** (gián đoạn hệ thống)?

*   **A)** Chạy `ALTER TABLE` để xóa `full_name` và thêm `first_name` + `last_name` trong một **single migration** duy nhất ngay trong khung giờ bảo trì.
*   **B)** Thêm `first_name` + `last_name` dưới dạng **nullable columns** trước → Chạy **backfill** dữ liệu cũ → Cập nhật toàn bộ các **services** ghi dữ liệu vào cả 2 cột mới → Chỉ xóa cột `full_name` sau khi mọi thứ đã hoàn tất **migration**.
*   **C)** Tạo một bảng mới `users_v2` với **schema** đích → **Dual-write** (ghi song song) vào cả hai bảng → **Switch** (đảo chiều) **read pointer** (con trỏ đọc) → Xử lý nốt dữ liệu tồn đọng ở bảng cũ (**drain**).
*   **D)** Tạo một **DB View** ảo hóa `full_name` thành `first_name || ' ' || last_name` → Cho phép từng **service** tự chuyển đổi theo tiến độ riêng của mình.

Hãy chọn một đáp án — **A, B, C, hoặc D** — và giải thích lý do tại sao. Xem phân tích chi tiết ở phần bình luận!



 **Tại sao Phương án B là chính xác?**

![Pasted image 20261202161420.png](https://lh3.googleusercontent.com/d/1xwR_aSadv1c6VOVHKJUBeS-2iJNkX_Vv)

Quy trình gồm 2 pha (Two phases):
*   **Pha 1 — Mở rộng (Expand):** Thêm hai cột `first_name` và `last_name` ở trạng thái cho phép `NULL` (nullable). Trên PostgreSQL, việc thêm một cột `nullable` và không có giá trị mặc định (`no default`) chỉ là một thao tác cập nhật metadata (siêu dữ liệu) — diễn ra gần như tức thì và **không hề gây lock** (khóa bảng). 
    *   Tiến hành backfill dữ liệu (đổ dữ liệu cũ vào cột mới) theo từng batch nhỏ (có giới hạn tốc độ - *rate-limited*, tránh việc leo thang khóa hàng - *row lock escalation*).
    *   Cập nhật các microservices để ghi dữ liệu song song vào cả hai cột cũ và mới.
*   **Pha 2 — Thu hẹp (Contract):** Khi tất cả các service đã ghi dữ liệu vào cột mới và luồng đọc (reads) đã được migration hoàn toàn, tiến hành `DROP` cột `full_name`. Lúc này, bạn là người làm chủ thời gian thực hiện.
**Đặc tính cốt lõi:** Mọi bước đều có thể **rollback (hoàn tác) một cách độc lập**. Nếu có sự cố xảy ra sau Pha 1, bạn chỉ cần dừng lại — cột cũ vẫn còn đó, các service cũ vẫn chạy bình thường.

*Chậm hơn Phương án A?* Đúng vậy.
*Bị gọi điện đánh thức lúc 3 giờ sáng (paged)?* Bằng không (Zero).


**Tại sao Phương án A sẽ khiến bạn bị gọi điện lúc nửa đêm?**

Lệnh `ALTER TABLE` trên một bảng đang hoạt động (live table) sẽ chiếm quyền khóa độc quyền (`ACCESS EXCLUSIVE lock`) trong PostgreSQL. Nó sẽ chặn toàn bộ các câu lệnh `SELECT`, `INSERT`, `UPDATE` (đọc và ghi) trong suốt thời gian thực thi. 

Trên một bảng có 40 triệu bản ghi (row) đang có lượng traffic lớn, cái khóa đó có thể giữ đến vài phút — chứ không phải vài giây. Toàn bộ 8 service của bạn sẽ bị timeout. Hàng đợi (queue) bị ùn ứ. Các cảnh báo (alerts) bắt đầu kêu inh ỏi.

Từ khóa `CONCURRENTLY` chỉ hữu ích khi tạo index (chỉ mục), chứ không giúp ích gì khi bạn xóa (`DROP`) hoặc đổi tên (`RENAME`) cột. Việc chọn khung giờ bảo trì (maintenance window) cũng chẳng cứu vạn được gì — **bản thân cái lock mới là vấn đề**, chứ không nằm ở thời điểm bạn thực hiện.


 **Tại sao Phương án C lại là "vẽ vời" quá mức (overkill)?**

Dùng **Shadow table** (bảng bóng/bảng song song) kết hợp **dual-write** (ghi song song) thì vẫn chạy được thôi. Nhưng nó đòi hỏi bạn phải code thêm một tầng dual-write ở mọi service, phải thao tác đổi con trỏ đọc (read-pointer flip) một cách atomic (nguyên tử), và thêm một pha dọn dẹp/xả dữ liệu (drain/cleanup) cho bảng cũ.

Phương án này chỉ đáng để đầu tư khi bạn thực hiện **refactor cấu trúc tận gốc** — ví dụ: đổi khóa chính (primary key), re-partitioning (phân vùng lại bảng), hoặc đổi storage engine (cỗ máy lưu trữ). Còn chỉ để tách một cột (`column split`) trên một bảng đơn lẻ ư? Đó là bài toán mất 3 tuần engineering cho một việc vốn chỉ giải quyết trong 3 ngày.


**Tại sao Phương án D chỉ là "đá bóng tránh trách nhiệm" (defers the problem)?**

Việc tạo một **View** trỏ alias tới `full_name` giúp bạn câu giờ. Nó rất hữu ích nếu dùng như một tầng chuyển đổi nằm bên trong Phương án B. 

Tuy nhiên, các view cho phép ghi xuyên thấu (write-through views) trong PostgreSQL chỉ hoạt động trên các view đơn giản từ một bảng duy nhất, không có `JOIN` hay các hàm `AGGREGATE`. Cuối cùng, sớm muộn gì bạn vẫn phải backfill dữ liệu vào các cột thật.

Nó chỉ giúp **trì hoãn** quá trình migration chứ không hề giải quyết triệt để vấn đề.