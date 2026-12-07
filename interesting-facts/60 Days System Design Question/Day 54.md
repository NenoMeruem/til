Nodes: [[60 Days System Design Question]]
Tags: #system-design

### You built a RAG pipeline. Works great in dev.


![Pasted image 20261202161639.png](https://lh3.googleusercontent.com/d/15Bk2x2FYWSXIzphO4ggYyh4kWWWNHk4t)




Bạn vừa dựng xong một **RAG pipeline** (Đường ống RAG). Chạy mượt mà ở môi trường **dev**.

6 tháng sau, user bắt đầu phàn nàn: *"Kết quả search toàn rác."*

Bạn chưa hề sửa một dòng **code** nào.

Đây là điều đã xảy ra:

**Product** (Sản phẩm) của bạn đã tiến hóa. Tính năng mới, **doc** (tài liệu) mới, **support ticket** (yêu cầu hỗ trợ) mới. **Data** (Dữ liệu) đã bị **drift** (lệch pha) — nhưng **embedding index** (chỉ mục embedding) của bạn thì không.

Giờ thì bạn đang phục vụ một **FAISS index** nặng 400GB mà lần **rebuild** (xây dựng lại) cuối cùng là từ tháng Giêng. Các **chunk** (khúc dữ liệu) của bạn đã bị **stale** (cũ kỹ). Kết quả **nearest-neighbor** (láng giềng gần nhất) trỏ tới những **doc** đã bị **deprecated** (lỗi thời/ngưng hỗ trợ). **LLM** của bạn đang tự tin **hallucinate** (ảo giác) dựa trên **context** (ngữ cảnh) lỗi thời.

Bạn buộc phải fix lỗi này. 4 lập trình viên đưa ra 4 phương án:

**A) Scheduled full rebuild (Lên lịch rebuild toàn bộ)**
Cứ Chủ Nhật hàng tuần, **re-embed** (nhúng lại) toàn bộ **corpus** (tập dữ liệu) từ đầu. Thay thế **index** theo kiểu **atomic** (nguyên tử - không gián đoạn). Chạy chậm (trên 4 tiếng ở quy mô lớn), tốn kém, nhưng dữ liệu lúc nào cũng **fresh** (mới).

**B) Incremental upserts + soft delete (Cập nhật gia tăng + xóa mềm)**
Mỗi khi **document** thay đổi, chỉ **re-embed** những **chunk** bị ảnh hưởng. Đánh dấu các **chunk** bị xóa là **tombstone** (bản ghi đánh dấu xóa). Lưu một **version field** (trường phiên bản) trên mỗi **vector**. Kích thước **index** sẽ phình to theo thời gian; tiến hành **compact** (nén/dọn dẹp) theo quý.

**C) Embedding version registry + hot swap (Quản lý phiên bản embedding + tráo đổi nóng)**
Theo dõi xem **embedding model version** (phiên bản mô hình embedding) nào đã tạo ra **vector** nào. Khi mô hình bị **drift** (do fine-tune hoặc nâng cấp), **invalidate** (vô hiệu hóa) các **vector** không khớp và chỉ **rebuild** những phần đó. Chạy song song 2 **index** trong quá trình **migration** (di chuyển). **Route traffic** (điều hướng lưu lượng) theo phiên bản mô hình.

**D) Approximate staleness detection (Phát hiện độ cũ xấp xỉ)**
Chạy một **job** vào ban đêm để **sample** (lấy mẫu) 1% **corpus**, **re-embed** nó, và đo **cosine distance** (khoảng cách cô-sin) so với **vector** đang được lưu trữ. Nếu độ **drift** vượt quá **threshold** (ngưỡng cho phép), kích hoạt **full rebuild**. Ngược lại, bỏ qua. Giám sát chi phí thấp, **rebuild** theo kiểu phản ứng (**reactive**).

**Ràng buộc thực tế:** **corpus** của bạn có **50 triệu chunk**. **Full rebuild** tốn = 4 tiếng + khoảng $800 tiền **embedding API cost**. Bạn **deploy** các bản cập nhật mô hình mỗi 6 tuần.

Chọn một phương án — **A, B, C, hoặc D** — và giải thích tại sao.


Dưới đây là bản dịch sang tiếng Việt, được tối ưu hóa bằng các thuật ngữ chuyên ngành lập trình và kỹ thuật hệ thống (DevOps/Data Engineering) để giúp anh em lập trình viên dễ tiếp cận và nắm bắt vấn đề ngay lập tức:


 **Đáp án chuẩn là C — Tích hợp Version Registry kết hợp Hot Swap (Hoán đổi nóng)**

![Pasted image 20261202161935.png](https://lh3.googleusercontent.com/d/1DwbUbp-l9cG7taE_QS_hsjBOOSHsq4vy)

Đây là giải pháp duy nhất giải quyết được *bài toán gốc rễ*: **Mô hình Embedding của bạn đã thay đổi**. Khi bạn fine-tune hoặc upgrade model, phương án A và B vẫn sẽ phục vụ một cái index bị "nhiễu" (mixed index) — nghĩa là có chứa cả vector từ model v1 lẫn v2. Lúc này, toán tử tính độ tương tự Cosine (Cosine Similarity) sẽ tạch, bởi vì bạn đang đem so sánh các vector đến từ những không gian vector (embedding spaces) khác nhau. Chúng hoàn toàn không tương thích. 

Chỉ có phương án C mới theo dõi được *model nào đã sinh ra vector nào*, từ đó định tuyến (route) các truy vấn (queries) đến đúng phiên bản index trong suốt quá trình migration (chuyển đổi dữ liệu). Việc duy trì chạy song song hai index trong giai đoạn chuyển giao đồng nghĩa với: **zero downtime** (không sập hệ thống) và **zero mixed-space comparisons** (không có chuyện so sánh lệch không gian vector).

**Lợi ích khi đưa vào Production:** Bạn có thể migrate 10% traffic sang index mới, tiến hành validate (kiểm định) chất lượng truy xuất (retrieval quality), rồi mới chính thức cut-over (chuyển làn toàn bộ). Không có kiểu "Big Bang" (thả phát ăn ngay rủi ro cao). Cũng chẳng còn cảnh mất toi 4 tiếng Chủ Nhật để rebuild hệ thống khiến cả team phải nín thở.

 **B: Cái bẫy dành cho Senior Engineer**

Cơ chế Incremental upsert (Cập nhật gia tăng) nghe thì có vẻ thông minh đấy — bạn chỉ phải re-embed những dữ liệu nào thay đổi. Nhưng đây mới là sát thủ thầm lặng: **Model Drift (Sự trôi dạt mô hình)**. 

Cứ mỗi 6 tuần là bạn lại update model embedding một lần. Giờ thì cái index của bạn đang chứa vector từ tận 4 phiên bản model khác nhau. Chunk A được embed bằng `text-embedding-ada-002`. Chunk B lại dùng bản v2 đã fine-tune. Thuật toán tìm kiếm Nearest Neighbor (láng giềng gần nhất) quét qua một cái index "lai tạp" như vậy sẽ trả về toàn rác — không phải vì dữ liệu bị cũ, mà vì *hình học không gian vector (geometry)* đã không còn đồng nhất. 

Phương án B chỉ xử lý được *Data Drift* (Dữ liệu bị trôi), chứ **không** xử lý được *Model Drift*. Với chu kỳ update 6 tuần/lần, Model Drift mới chính là vấn đề đau đầu thực sự của bạn.

 **A: Brute-force và gánh nặng Ops Debt (Nợ vận hành)**

Đốt sạch $800 vào mỗi Chủ Nhật, dù bạn có cần rebuild hay không. Với chu kỳ update model 6 tuần, đa phần các đợt rebuild này là lãng phí tiền bạc cho những dữ liệu vốn chẳng có thay đổi gì đáng kể. 

Nó vẫn chạy được đấy chứ? Có. Nhưng cách làm này vừa đắt đỏ vừa "cục súc". Chấp nhận được nếu bạn là startup với 1 triệu chunks. Nhưng sẽ là cực hình khi chạm mốc 50 triệu chunks.

 **D: Chỉ là Monitoring (Giám sát), không phải Fix (Giải pháp khắc phục)**

Tính năng phát hiện độ cũ của dữ liệu (Staleness detection) thực sự rất hữu ích — nhưng nó chỉ nên đóng vai trò là một tín hiệu (signal), chứ không phải là chiến lược cốt lõi. 

Việc lấy mẫu 1% (1% sample) chỉ cho bạn biết *là* hệ thống đang bị drift, chứ nó không chỉ ra *vector nào* bị ảnh hưởng hay *tại sao* lại thế. Rốt cuộc thì bạn vẫn phải cần đến một chiến lược rebuild. D chỉ là một cái trigger (bộ kích hoạt), không phải là kiến trúc hệ thống (architecture). Hãy kết hợp D với C để tạo thành một hệ thống hoàn chỉnh.