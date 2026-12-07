
### Your write traffic just hit 50k writes/sec. Reads are 10x that.


![Pasted image 20261202164654.png](https://lh3.googleusercontent.com/d/1MvDzYT7HowQJWQS5vkMhufPdD9aSmdFu)



Lưu lượng ghi (write traffic) của bạn vừa chạm mốc **50.000 writes/giây**. Lưu lượng đọc (reads) cao gấp 10 lần con số đó.

Bạn chia nhỏ database Postgres thành: một **Primary** (Node chính) cộng với hai **Replicas** (Node bản sao). Các tác vụ đọc được điều hướng (route) sang replicas. Giờ đây, bạn đang release một luồng xử lý xác nhận thanh toán (payment confirmation flow) — và một replica trả về **stale data** (dữ liệu cũ/chưa đồng bộ) sau khi dữ liệu vừa được ghi 200ms. Người dùng thấy trạng thái *"Đang xử lý thanh toán"* trong khi thực chất nó đã thành công.

Cấu hình hiện tại của bạn:

→ **Primary:** Xử lý toàn bộ các thao tác ghi (writes).
→ **Hai Read Replicas:** Sử dụng **async replication** (nhân bản bất đồng bộ).
→ **Payment confirmation:** Đọc dữ liệu từ replica.
→ **Replication lag** (Độ trễ nhân bản): 80–300ms dưới tải cao.

Bạn cần đảm bảo tính nhất quán **read-after-write consistency** (đọc sau khi ghi) cho các luồng thanh toán mà không làm sập **write throughput** (thông lượng ghi). Bạn sẽ làm gì?

A) Chuyển sang **synchronous replication** (nhân bản đồng bộ) — Primary phải đợi ít nhất một replica xác nhận rồi mới trả về `ACK` (phản hồi thành công) cho client.

B) Sử dụng **semi-sync replication** (nhân bản bán đồng bộ) — Primary đợi đúng một replica ghi vào **relay log** của nó, nhưng không bắt buộc phải **flush to disk** (ghi xuống ổ đĩa).

C) Điều hướng các request đọc xác nhận thanh toán quay trở lại **Primary**, giữ nguyên mọi thứ khác trên replicas.

D) Thêm một khoảng sleep ngắn (500ms) sau mỗi thao tác ghi thanh toán trước khi đọc — để "câu giờ" cho hết độ trễ.

**Hãy chọn một đáp án — A, B, C, hoặc D — và giải thích tại sao.**


**Tại sao phương án A rất hấp dẫn nhưng lại là một đánh đổi sai lầm (replication đồng bộ - synchronous replication):**

Cấu hình `synchronous_commit = on` trong Postgres — Primary (node chính) sẽ đợi Replica (node phụ) xác nhận đã ghi dữ liệu xong rồi mới trả về kết quả (ACK) cho client. Độ trễ (lag) bằng 0. Read (đọc) luôn nhất quán (consistent).

Cái giá phải trả: Mọi lệnh Write (ghi) giờ đây sẽ mất thời gian bằng `thời gian ghi của primary + thời gian truyền tải mạng khứ hồi (network roundtrip) tới replica`. Bình thường là 1–5ms. Nhưng dưới tải cao và gặp một replica chập chờn (flaky)? Độ trễ ghi của bạn sẽ bị cầm tù bởi replica chậm nhất.

Nếu replica đồng bộ đó sập $\rightarrow$ bạn buộc phải chọn giữa việc dừng nhận write hoặc chuyển về async (bất đồng bộ) và phá vỡ cam kết consistency của mình. Quyết định đó thường phải đưa ra lúc 3 giờ sáng trong tình trạng áp lực cao.

Replication đồng bộ là một cam kết kiến trúc nặng đô cho toàn bộ Database. Trong khi đó, việc điều hướng các request đọc liên quan đến thanh toán (payment reads) về thẳng Primary sẽ giải quyết triệt để vấn đề một cách rất "ngoại khoa" (surgical).


**Tại sao phương án B là một đáp án sai lầm đầy tinh vi (replication bán đồng bộ - semi-sync replication):**

Semi-sync (`rpl_semi_sync` trong MySQL) — Primary đợi một replica ghi dữ liệu vào relay log của nó. Nghe có vẻ là một giải pháp trung dung hoàn hảo. Nhưng không phải vậy.

Replica chỉ mới xác nhận là đã nhận được các byte dữ liệu — chứ không có nghĩa là dữ liệu đã được apply (thực thi) và có thể đọc được. Relay log chỉ là _hàng đợi đầu vào (incoming queue)_, chứ không phải trạng thái dữ liệu đã được apply. Bạn vẫn có thể đọc phải dữ liệu cũ (stale data) ngay sau khi vừa ghi xong.

Semi-sync bảo vệ bạn khỏi **mất mát dữ liệu khi Primary chết**. Nó KHÔNG bảo vệ bạn khỏi độ trễ replication (replication lag) khi đọc. Đây là hai vấn đề hoàn toàn khác nhau.

Nhiều Senior Engineer hay đánh đồng khái niệm "replica đã có dữ liệu" với "replica đã apply dữ liệu". Chúng hoàn toàn không giống nhau.


**Tại sao phương án D sẽ bóp nát hệ thống của bạn ở Industrial Scale (bù đắp độ trễ bằng lệnh sleep - sleep-based lag compensation):**

Nghe có vẻ thực tế. Nhưng chỉ hoạt động được khoảng 2 tuần.

Replication lag không phải là một hằng số cố định. Lúc này nó là 50ms, nhưng có thể lên tới 300ms khi traffic write bị spike (tăng vọt), và vọt lên 2s khi DB đang chạy vacuum (dọn dẹp dữ liệu rác). Nếu bạn hardcode một khoảng thời gian sleep, bạn đang xây dựng một hệ thống hoặc là quá chậm (thời gian sleep > lag thực tế), hoặc là vẫn lỗi (lag thực tế > thời gian sleep).

Mọi luồng xác nhận thanh toán giờ đây bị chậm đi một cách nhân tạo thêm 500ms. Và khi khoảng thời gian sleep đó vẫn không đủ trong một đợt traffic spike — bạn lại quay trở lại cái bug ban đầu, kèm theo độ trễ tồi tệ hơn.

Tính nhất quán dựa trên việc sleep (sleep-based consistency) luôn là một "code smell" (dấu hiệu của thiết kế tồi).


**Tại sao phương án C là kẻ chiến thắng (đọc từ Primary cho các luồng critical path - đường đi trọng yếu):**

![Pasted image 20261202164848.png](https://lh3.googleusercontent.com/d/1RMuhAMxRuF_VjYy25sfGEnMcKjondfBS)

Các xác nhận thanh toán chỉ chiếm một lát cắt cực kỳ nhỏ trong tổng lượng traffic đọc (read traffic) của bạn. Bạn không hề điều hướng TẤT CẢ các lệnh đọc về Primary — mà chỉ định tuyến những lệnh đọc nào mà việc dữ liệu bị cũ (stale data) gây hại trực tiếp cho người dùng.

Pattern này được gọi là **read-your-writes consistency** (nhất quán kiểu đọc được dữ liệu chính mình vừa ghi). Stripe, Shopify, và mọi công ty fintech nghiêm túc đều làm thế này. Bạn chỉ cần thêm một flag hoặc một middleware: *"nếu đây là luồng nhạy cảm về độ nhất quán, hãy đọc từ Primary"*. Mọi thứ còn lại tiếp tục trỏ vào Replica.

Traffic đọc trên Primary tăng lên một chút — nhưng một luồng kiểu "vừa xác nhận thanh toán xong" thường chỉ chiếm khoảng 0.1% tổng số lượng read của bạn. Không đáng kể. Không cần thay đổi topology (kiến trúc mạng lưới DB), không sinh ra các điểm lỗi mới (failure modes), chuẩn xác như giải phẫu ngoại khoa.