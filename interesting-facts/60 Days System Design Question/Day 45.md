Nodes: [[60 Days System Design Question]]
Tags: #system-design 


### Your search box returns results in 80ms.

![Pasted image 20261130143451.png](https://lh3.googleusercontent.com/d/11wwIGBeJHDkEVPu4vrRfDx7UsIJexKFy)


Hộp tìm kiếm của bạn trả về kết quả trong 80ms.

Sau đó, bạn nhồi thêm 50 triệu document (tài liệu/bản ghi) nữa. Bây giờ thời gian nhảy lên 4 giây.

DBA (Quản trị cơ sở dữ liệu) của bạn bảo: *"Thêm index (chỉ mục) vào."* 
Search Engineer (Kỹ sư tìm kiếm) của bạn bảo: *"Làm thế không chạy được thế đâu."*

Cả hai đều đúng — nhưng ở các góc nhìn khác nhau.

**Bài toán cụ thể:**

*   **Platform:** Sản phẩm SaaS, 100 triệu document.
*   **Các trường tìm kiếm (Search fields):** tiêu đề (title), mô tả (description), thẻ (tags), cụm từ một phần (partial phrases).
*   **Tech stack hiện tại:** PostgreSQL Full-Text Search.
*   **Performance hiện tại:** $p_{95} = 4.2s$ (95% request hoàn thành dưới 4.2 giây).
*   **Target (Mục tiêu):** Dưới 200ms ở mức $p_{99}$.

Sếp đang réo gọi. Bạn sẽ làm gì?

*   **A) Migrate sang Elasticsearch:** Dùng inverted index (chỉ mục đảo ngược), thiết kế chuyên dụng cho full-text search, đạt độ trễ dưới 100ms ở scale lớn.
*   **B) Thêm GIN index vào các cột `tsvector` trong PostgreSQL:** Không cần dựng hạ tầng mới, cải thiện performance đáng kể.
*   **C) Cache 1,000 query phổ biến nhất vào Redis:** Tối ưu dễ ăn (free win) cho phần lớn lượng traffic.
*   **D) Chuyển sang Typesense hoặc Meilisearch:** Vận hành đơn giản hơn Elasticsearch, sinh ra là để làm search.

Ba trong số các phương án trên giải quyết được một vấn đề thực tế nào đó. Chỉ có **một** phương án giải quyết đúng cái vấn đề mà bạn đang gặp phải.

Hãy chọn một — **A, B, C, hoặc D** — và giải thích tại sao. Tôi sẽ thả toàn bộ bài phân tích chi tiết ở phần bình luận (bao gồm cả lý do tại sao hai đáp án "suýt đúng" chỉ đưa bạn đi được nửa đường rồi đâm đầu vào tường).


**Lý do A chiến thắng (Elasticsearch):**


![Pasted image 20261130144339.png](https://lh3.googleusercontent.com/d/1aSyJQFu7pJTuqWYv-YqjpzsykXiNO64m)

Elasticsearch được xây dựng dựa trên cấu trúc **inverted index** (chỉ mục đảo ngược). Khi bạn index một document, Elasticsearch sẽ tiến hành **tokenize** (phân tách văn bản thành các token) và ghi ra các **posting list** (danh sách bài đăng/vị trí): từ “database” → `[doc_1, doc_5, doc_23…]`, từ “index” → `[doc_2, doc_5, doc_18…]`. Khi có một query tìm kiếm “database index”, hệ thống sẽ thực hiện phép **posting-list intersection** (giao các posting list) với tốc độ cực nhanh — hoàn toàn không phải thực hiện **table scan** (quét toàn bộ bảng).

Ở quy mô 100 triệu documents, phép giao này vẫn chạy xong trong vòng vài mili-giây. Lý do là vì các posting list được lưu trữ dưới dạng **delta-compressed** (nén độ lệch) và đã được **sorted** (sắp xếp), các **Lucene segment** có tính chất **immutable** (bất biến — không cần **row locking** hay chi phí **MVCC overhead**), tính năng **horizontal sharding** (phân mảnh ngang) được hỗ trợ **native** (từ lõi — các query được **fan out** song song), và thuật toán tính điểm **BM25 scoring** được thực hiện ngay trong quá trình **retrieval** (truy xuất) chứ không phải sau đó.

**Kết quả:** Độ trễ **sub-100ms** ở mức **p99**, ngay cả với hơn 100 triệu documents, miễn là bạn **sizing shard** (cấu hình kích thước phân mảnh) hợp lý. Netflix, Uber và GitHub đều đang vận hành kiến trúc dạng này ở tầng tìm kiếm của họ.

**Các đánh đổi (tradeoffs) bạn phải chấp nhận:** Phải vận hành thêm hạ tầng mới (quản lý **index lifecycle**, **shard rebalancing**), hiện tượng **write amplification** (khuếch đại ghi) do quá trình **segment merging** (gộp segment), và tính **eventual consistency** (nhất quán cuối cùng) — theo mặc định, các document mới được index sẽ chưa thể tìm kiếm được ngay trong khoảng ~1 giây đầu tiên.

**Lý do B là một "cái bẫy" (GIN index trên PostgreSQL):**

Các **GIN index** (Generalized Inverted Index) trên kiểu dữ liệu `tsvector` thực sự rất tốt. Với quy mô từ 1 triệu đến 5 triệu documents, đây là một lựa chọn đúng đắn — không phát sinh hạ tầng mới, không gánh nặng vận hành, và mang lại cải thiện hiệu năng thực tế.

Tuy nhiên, ở quy mô 100 triệu documents, bạn sẽ đụng phải ba bức tường: **Index size** phình to (GIN rất tốn dung lượng — dễ dàng chiếm 40–80GB), tính năng **full-text search** của PostgreSQL không hỗ trợ **native horizontal read scaling** (mở rộng quy mô đọc theo chiều ngang từ gốc), và thuật toán xếp hạng độ liên quan **BM25** chỉ được **bolted on** (gắn chắp vá vào) chứ không phải là tính năng cốt lõi. Thời gian thực thi giảm từ 4.2 giây xuống còn khoảng 500ms. Nhưng bạn cần là 200ms. Gần đạt yêu cầu, nhưng đây là công cụ sai cho quy mô này.

GIN là thứ bạn dùng *trước khi* cần đến một **search engine** (công cụ tìm kiếm) chuyên dụng, chứ không phải để *thay thế* nó.

**Lý do C lệch trọng tâm (Redis cache):**

Việc **caching** (lưu đệm) các top query là một kỹ thuật tối ưu thực tế — nhưng nó không phải là **search architecture** (kiến trúc tìm kiếm). 1.000 query hàng đầu của bạn có thể chiếm 40% lượng traffic. Nhưng 60% traffic còn lại vẫn phải đi qua **slow path** (đường dẫn chậm). Tệ hơn nữa: mỗi khi có một document được update (cập nhật), toàn bộ logic **cache invalidation** (vô hiệu hóa cache) của bạn sẽ bị ảnh hưởng. Bạn vừa gộp thêm độ phức tạp vào hệ thống mà vẫn không giải quyết được bài toán **tail latency** (độ trễ đuôi) mà sản phẩm đang thực sự phàn nàn.

C chỉ là một giải pháp tình thế (**band-aid**). Vấn đề **p99** vẫn nguyên vẹn ngay khi có bất kỳ user nào gõ một từ khóa không nằm trong cache.


**Lý do D rất cám dỗ nhưng bị giới hạn (Typesense / Meilisearch):**

Typesense và Meilisearch rất tuyệt vời — vận hành đơn giản hơn Elasticsearch, **developer experience** (trải nghiệm lập trình viên) tốt, có sẵn tính năng **typo tolerance** (chịu lỗi chính tả). Đối với quy mô 10M–30M documents, D là một đáp án hợp lý và ghi điểm nhờ sự đơn giản.

Nhưng ở quy mô 100M documents, với các yêu cầu nghiêm ngặt về **p99 SLA** và cần **complex relevance tuning** (tinh chỉnh độ liên quan phức tạp), bạn sẽ bắt đầu chạm đến giới hạn của chúng: tính năng **distributed indexing** (index phân tán) chưa thực sự trưởng thành, việc tùy chỉnh **fine-grained scoring** (chấm điểm chi tiết) bị hạn chế, và **operational tooling** (công cụ vận hành) ở quy mô lớn kém phong phú hơn hệ sinh thái của Elasticsearch. Đối với các sản phẩm nhỏ hơn, D là lựa chọn đúng. Nhưng ở mức 100M documents kèm một **p99 SLA** khắt khe, Elasticsearch mới là đích đến cuối cùng của bạn.