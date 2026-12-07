Nodes: [[60 Days System Design Question]]
Tags: #system-design

### **Your data team just opened a $4,200 BigQuery bill.**



![Pasted image 20261130163516.png](https://lh3.googleusercontent.com/d/1C2KFdOcDKxebyTjHDCigYH8MruUojmom)


Team Data của bạn vừa mang về một hóa đơn BigQuery trị giá $4,200.

Chỉ cho một tháng duy nhất. Một Data Analyst. Và vỏn vẹn 12 câu lệnh query.

Các câu query đó không hề sai cú pháp. Câu lệnh SQL cũng không hề tối nghĩa hay kém tối ưu. Chúng hoàn toàn là những câu query phân tích rất bình thường — kiểu như: *"Lấy cho tôi log sự kiện trong 30 ngày gần nhất của khách hàng X"*. Vấn đề nằm ở chỗ: mỗi câu query đều quét (scan) trọn vẹn 3.2 TB dữ liệu của bảng. Không có **partition pruning** (cắt tỉa phân vùng). Không có **cost control** (kiểm soát chi phí). Toàn là **full scan** (quét toàn bảng) trong mọi lần chạy.

Đây chính là "con bug ngầm" tốn kém nhất trong Data Engineering. Bạn viết một câu query. Nó chạy rất nhanh. Nó trả về kết quả đúng. Nhưng sau lưng bạn, mỗi lần chạy là nó âm thầm nuốt trọn hàng Terabyte dữ liệu — thứ mà bạn đang phải trả tiền theo từng byte quét được.

Giải pháp ở đây là áp dụng **partition strategy** (chiến lược phân vùng) — nhưng nếu chọn sai, nó không những chẳng giúp được gì mà còn làm cho mọi thứ tồi tệ hơn.

Bài toán đặt ra như sau:

Bạn đang chạy một bảng chứa dữ liệu events (sự kiện) nặng 3.2 TB trên BigQuery. Dữ liệu trong 1.8 tháng. Được **ingest** (nạp) vào hàng ngày. Các Analyst khi query hầu như lúc nào cũng **filter** (lọc) theo 2 điều kiện: khoảng thời gian (*"30 ngày qua"*) và `customer_id` (*"của khách hàng X"*).

Theo bạn, đâu là chiến lược **partition + clustering** tối ưu nhất?

*   **A) Partition theo ngày ingest dữ liệu (ingestion date)** — Các query lọc theo khoảng thời gian sẽ chỉ scan các phân vùng ngày tương ứng.
*   **B) Partition theo dải customer_id (ranges)** — Các query theo khách hàng sẽ chỉ scan bucket ID tương ứng.
*   **C) Không partition** — Chuyển sang dùng Redshift, thiết lập `DISTKEY` theo `customer_id` và `SORTKEY` theo `event_time`.
*   **D) Partition theo ngày ingest dữ liệu + Cluster theo customer_id** — Bộ lọc ngày sẽ tiến hành cắt tỉa phân vùng (`partition pruning`), còn cơ chế clustering sẽ tiếp tục cắt tỉa dữ liệu bên trong phân vùng đó.

Trong số này, có 3 phương án giúp bạn giảm hóa đơn tiền cước. Nhưng chỉ có **đúng một phương án** tối ưu triệt để trên cả hai bộ lọc mà các Analyst hay dùng.

Hãy chọn một đáp án — **A, B, C, hoặc D** — và giải thích lý do tại sao?


**Vì sao phương án D là tối ưu:**

![Pasted image 20261130164659.png](https://lh3.googleusercontent.com/d/1C1QhNPV321j1iQGATTuETekVCkqiMZr9)

Các câu lệnh query của analyst (chuyên viên phân tích) luôn lọc (filter) trên hai cột: khoảng thời gian (`date range`) và mã khách hàng (`customer_id`). Chiến lược chỉ đánh index/khóa đơn (`single-key strategy`) chỉ bảo vệ được một phía và bỏ mặc phía còn lại.

Dưới đây là cách mà phương án D xử lý trong BigQuery:

• **Partition theo ngày (Partition by date):** BigQuery sẽ bỏ qua (`skip`) toàn bộ các partition nằm ngoài khoảng thời gian cần truy vấn trước khi quét (scan) dù chỉ một dòng dữ liệu. Đối với một query lấy “30 ngày gần nhất” trên tập dữ liệu 18 tháng, bạn lập tức loại bỏ được khoảng 94% dung lượng của bảng (`table`).

• **Cluster theo mã khách hàng (Cluster by customer_id):** Bên trong mỗi partition đã được quét, BigQuery sắp xếp các dòng dữ liệu theo `customer_id` vào các khối lưu trữ (`storage blocks`). Lúc này, một bộ lọc (`filter`) trên `customer_id` sẽ tiếp tục bỏ qua 90–95% số dòng còn lại.

**Kết hợp lại:** Một query lấy “30 ngày gần nhất cho khách hàng X” sẽ giảm dung lượng scan từ **3,2 TB xuống còn ~12 GB**. Hóa đơn giảm từ **4.200 USD xuống còn ~70 USD/tháng**. Vẫn là các câu query đó. Vẫn là tập dữ liệu đó. Chỉ là đúng chiến lược.

Mô hình này hoạt động hiệu quả trên mọi Data Warehouse lớn: BigQuery (`partition + cluster`), Snowflake (`micro-partitioning + cluster keys`), Redshift (`partition key + SORTKEY compound`).


 **Vì sao phương án A chưa tối ưu (chỉ partition theo ngày):**

Chỉ partition theo ngày thôi đã là một cải tiến thực sự — các filter lọc khoảng thời gian sẽ loại bỏ ngay lập tức các partition không liên quan. Hóa đơn của bạn có thể giảm 60–70%.

Nhưng các query của analyst cũng lọc theo `customer_id`. Bên trong mỗi date partition, dữ liệu của tất cả khách hàng nằm xen kẽ lẫn nhau (`interleaved`) trên các storage blocks. BigQuery buộc phải đọc toàn bộ partition đó để tìm ra các dòng của khách hàng X. Bạn đã giảm dung lượng scan từ 3,2 TB xuống ~500 GB (cho 30 ngày gần nhất), nhưng bạn vẫn đang phải scan toàn bộ khách hàng nằm trong khoảng thời gian đó.

Phương án A là bước đi cơ bản ai cũng nghĩ tới. Phương án D chính là phiên bản hoàn thiện triệt để của A.


 **Vì sao phương án B là cái bẫy của Senior Engineer (Partition theo dải customer_id):**

Điểm này thường đánh lừa cả những kỹ sư giỏi. Các analyst luôn filter theo `customer_id` — vậy tại sao không partition theo cột đó luôn?

Lý do là vì phân phối `customer_id` trong thực tế **không bao giờ đồng đều (uniform)**. Các khách hàng doanh nghiệp lớn của bạn (có ID từ 1 đến 10.000) tạo ra tới 80% tổng số lượng event (sự kiện). Mọi câu query phân tích nhắm vào các active customer (khách hàng hoạt động) đều dồn vào cùng một partition. Không hề có lợi ích từ việc loại bỏ partition (`pruning benefit`) — toàn bộ dữ liệu quan trọng nằm gọn trong một "gáo nước".

Tệ hơn nữa: các query của bạn cũng filter theo ngày. Lúc này, BigQuery buộc phải scan toàn bộ cái partition khổng lồ của khách hàng đó chỉ để tìm các dòng trong 30 ngày gần nhất. Bạn vừa đổi một cú `full table scan` (quét toàn bảng) thành một cú `full-partition scan` (quét toàn partition) ngay trên partition "nóng" nhất của mình. Chi phí giữ nguyên, chỉ đổi góc nhìn.

Hiện tượng **hot partition** (partition bị quá tải) trên các dải ID có lưu lượng truy cập cao là sai lầm đắt giá và phổ biến nhất trong thiết kế Data Warehouse. Nghe có vẻ hợp lý trên lý thuyết. Nhưng không bao giờ chạy được trong môi trường production.


 **Vì sao phương án C thất bại ở quy mô này (Dùng DISTKEY + SORTKEY, không partition):**

`DISTKEY` phân phối các dòng dữ liệu trên các node của Redshift dựa trên mã băm (hash) của `customer_id` — giúp tối ưu hóa các thao tác `JOIN`. `SORTKEY` trên trường `event_time` giúp sắp xếp các dòng trên ổ đĩa trong từng slice — giúp các query lọc khoảng thời gian đọc được các khối dữ liệu liền kề (`contiguous blocks`).

Cả hai đều là các kỹ thuật tối ưu thực thụ. Nhưng không phương án nào thay thế được việc loại bỏ partition (`partition pruning`) ở quy mô 3,2 TB.

Nếu không có partition, mọi câu query đều kích hoạt một cú `full table scan` trên toàn bộ các node. Nếu phân phối của `DISTKEY` bị lệch (skewed) — điều chắc chắn sẽ xảy ra khi khách hàng doanh nghiệp chiếm đa số — thì một node Redshift duy nhất sẽ phải gánh 60–70% tổng lượng dữ liệu của bạn. Mọi câu query nặng đều nện vào cái node đó.

Bạn vừa biến một bài toán chi phí thành bài toán **độ trễ (latency) kết hợp với chi phí**.

Sự kết hợp `DISTKEY + SORTKEY` rất vững chắc cho việc tối ưu `JOIN` và các bảng dữ liệu nhỏ. Nó không thể dùng để thay thế cho việc `partition pruning` ở quy mô terabyte.