
Nodes: [[60 Days System Design Question]]
Tags: #system-design 

### Your monolith is 6 years old.


![Pasted image 20261130145425.png](https://lh3.googleusercontent.com/d/1NDewqhD4_RzW2WoRo5MzpYoucfelLuj6)


### Ứng dụng Monolith của bạn đã 6 tuổi.

500.000 dòng code (LOC). Ba tuần mới có một đợt deploy. Chỉ một câu lệnh migration lỗi là sập toàn bộ hệ thống.

Cấp trên (Leadership) ra chỉ thị: *"Viết lại đi (Rewrite)."* Bạn thừa hiểu hậu quả khi làm vậy: 18 tháng trời, vượt ngân sách (budget overruns), một nửa số tính năng cũ biến mất vĩnh viễn. Hệ thống mới ra mắt và chẳng ai dám tin tưởng nó.

Vẫn có một con đường tốt hơn. Bạn không viết lại từ đầu — bạn bóc tách theo kiểu "siết cổ" (strangle).

**Hãy hình dung hệ thống của bạn:**

• `OrderService` (kiến trúc **Monolith**) đang ôm đồm: tạo đơn hàng (order creation), xử lý giao hàng (fulfillment), xuất hóa đơn (invoicing), và xử lý đổi trả hàng (returns).

• 40 kỹ sư, chia làm 3 squad (team), tất cả cùng commit code lên một **codebase** duy nhất.

• Luồng xử lý đổi trả hàng (`Returns`) đang là **bottleneck** (nút cổ chai). Nghiệp vụ (business) muốn tách module này ra đầu tiên.

• Bạn **không thể** đóng băng việc phát triển tính năng mới (feature freeze) trong suốt quá trình migration.

Bạn cần tách `Returns` thành một **standalone service** (dịch vụ độc lập) mà không cần phải thực hiện một cú "đập đi xây lại" (big-bang rewrite).

**Chiến lược migration của bạn là gì?**

*   **A) Strangler Fig Pattern (Mô hình cây siết cổ):** Định tuyến traffic (lưu lượng truy cập) của `/returns` sang một service mới thông qua một **proxy/facade**. Giữ nguyên monolith cho đến khi service mới chứng minh được độ ổn định. Sau đó, **deprecate** (gỡ bỏ) phần code cũ trong monolith.
*   **B) Branch by Abstraction:** Tạo một **interface** bên trong monolith, xây dựng **implementation** (thực thi) mới nằm đằng sau interface đó, "lật công tắc" (flip the switch) khi sẵn sàng, rồi cuối cùng mới bóc tách nó ra thành service riêng.
*   **C) Big Bang Rewrite:** Đóng băng monolith, xây dựng lại toàn bộ dưới dạng **microservices** song song, và **cut-over** (chuyển đổi toàn bộ) một lần khi hoàn tất.
*   **D) Database-First Migration:** Tách các bảng dữ liệu (tables) của `Returns` sang một **schema** riêng trước, xây dựng service xoay quanh nó, sau đó mới đổi hướng traffic.

Đáp án nào cho phép bạn migration **live** (khi hệ thống vẫn đang chạy), không cần **freeze period** (thời gian đóng băng), và có cơ chế **rollback** rõ ràng ở mọi bước?


**Tại sao A là phương án chiến thắng (Mô hình Strangler Fig):**

![Pasted image 20261130162244.png](https://lh3.googleusercontent.com/d/1tAgRIh0P7QompwBt7sV6fHtPEeVkmbUk)

Bạn đặt một **routing proxy** (proxy định tuyến) đứng trước hệ thống **monolith** (khối nguyên khối). Traffic (lưu lượng truy cập) liên quan đến tính năng mới sẽ được route (điều hướng) sang service mới, trong khi monolith vẫn xử lý các phần còn lại. Bạn chạy song song cả hai hệ thống — không có cảnh đóng băng code, không có cú **big-bang** rủi ro cao. Bạn tiến hành **migrate** (di chuyển) từng **endpoint** một, và mỗi bước đều có thể **rollback** (hoàn tác) độc lập. Bạn chỉ **deprecate** (khai tử) code cũ trên monolith sau khi service mới đã chứng minh được độ ổn định dưới **real load** (tải thực tế). Netflix và Amazon đều đã áp dụng các phiên bản của mô hình này ở **scale** (quy mô) lớn.

**Tại sao B rất gần nhưng lại khác (Branch by Abstraction):**

Đây là một **design pattern** (mẫu thiết kế) thực tế — nhưng nó nằm *bên trong* **codebase**. Bạn bọc logic cũ đằng sau một **interface**, viết **implementation** (thực thi) mới đằng sau một **feature flag** (cờ tính năng), rồi sau đó bật/tắt nó. Đây là một công cụ **refactoring** (tái cấu trúc code), không phải là **deployment strategy** (chiến lược triển khai hệ thống). Nó thường được dùng *bên trong* một đợt di chuyển Strangler Fig để chuẩn bị cấu trúc nội bộ. Nhưng nếu đứng độc lập, nó không giúp bạn tách ra thành một **independently deployed service** (service độc lập về mặt triển khai).

**Tại sao C là sai lầm (Big Bang Rewrite - Viết lại toàn bộ):**

Hệ thống monolith không đứng yên trong lúc bạn đang viết lại từ đầu. Đội ngũ kinh doanh vẫn liên tục **ship** (đưa ra mắt) các **feature** (tính năng) mới. Bản viết lại chạy song song của bạn sẽ ngay lập tức **diverge** (lệch pha) so với thực tế. Khái niệm “Hoàn thành” cứ thế dịch chuyển liên tục. Thời điểm **cutover** (chuyển đổi hệ thống) trở thành một canh bạc rủi ro cực lớn mà không hề có bước **incremental validation** (kiểm tra xác thực từng phần). Joel Spolsky từng gọi đây là *"sai lầm chiến lược tồi tệ nhất mà một công ty phần mềm có thể mắc phải"* — bởi vì mọi dòng code "chữa cháy" (hack) trong codebase cũ thực ra chính là các bản vá lỗi thực tế mà giờ đây bạn đã quên bén mất.

**Tại sao D nguy hiểm hơn vẻ bề ngoài của nó (Database-First - Tách DB trước):**

Việc tách các bảng database trước nghe có vẻ logic, nhưng nó làm **break** (hỏng) hệ thống **ORM** của monolith ngay lập tức. Bạn đang tự tạo ra một bài toán **distributed data** (dữ liệu phân tán) *trước khi* kịp xây dựng một hệ thống phân tán để giải quyết nó. **Data migration** (di chuyển dữ liệu) phải luôn là bước *cuối cùng* — hãy tách **service logic** (logic nghiệp vụ) trước, tạm thời giữ dữ liệu nằm chung chỗ (co-located), sau đó mới migrate dữ liệu bằng cơ chế **dual-write** (ghi song song). Làm ngược lại chỉ tổ nhân đôi rủi ro ở mọi công đoạn.