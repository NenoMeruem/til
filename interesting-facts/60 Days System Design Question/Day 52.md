Nodes: [[60 Days System Design Question]]
Tags: #system-design

### Your API just shipped a breaking change.

![Pasted image 20261202155138.png](https://lh3.googleusercontent.com/d/1UiSJXhyi0ZWHKewJfVeSikFTZzxVlqdL)



### API của bạn vừa "gây vỡ" hệ thống (Breaking Change)

Endpoint `/users` giờ đây trả về `fullName` thay vì `first_name + last_name`. Kết quả là 3 mobile client lăn ra chết, 1 bên đối tác (partner integration) sập nguồn, và kỹ sư trực on-call (trực sự cố) của bạn đang muốn bốc hỏa.

Bạn vốn dĩ có một **chiến lược versioning (quản lý phiên bản)**. Chỉ là nó chưa đúng thôi.

Có 4 cách để versioning một API. Dưới đây là những gì thực tế sẽ xảy ra khi bạn đưa từng cách lên môi trường **production**:

 **A — URL Path Versioning (`/v1/users`, `/v2/users`)**
* **Cách hoạt động:** Đưa version thẳng vào đường dẫn URL.
* **Thực tế:** Đơn giản, rõ ràng (explicit). Mọi request đều làm cho version lộ diện rõ ràng trong **log** và **cache**. Nhưng giờ đây bạn đang phải bảo trì tới 2 **route tree (cây định tuyến)** hoàn chỉnh. Một bản vá bug (bugfix) ở tầng **business logic** phải được apply (patch) cho cả hai bên. Các team cứ thế lặng lẽ để `/v1` mục nát theo thời gian.

**B — Header Versioning (`API-Version: 2`)**
* **Cách hoạt động:** Đưa version vào HTTP Header.
* **Thực tế:** URL cực kỳ sạch sẽ (clean). Việc thương lượng version (**version negotiation**) nằm ở tầng **transport layer** chứ không nằm trên đường dẫn. Rất khó test trực tiếp trên trình duyệt, tàng hình trong các file log trừ khi bạn chủ động **instrument** (đo lường/ghi log) cho nó. Và các client hay quên gửi header — khiến hệ thống phải fallback về cái gọi là "latest" (mới nhất) do server tự quyết định.

**C — Query Param Versioning (`/users?version=2`)**
* **Cách hoạt động:** Dùng query parameter trên URL.
* **Thực tế:** Implement cực nhanh. Không cần đổi gì ở **client SDK**. Tuy nhiên, nó cực kỳ "kị" **cache** — mọi tầng **CDN** đều coi `?version=1` và `?version=2` là hai **cache key** hoàn toàn khác nhau. Cách này chỉ ổn cho đến khi bạn có 40 endpoint và tình trạng lệch version (**version drift**) trở nên bất khả kiểm soát.

**D — Content Negotiation (`Accept: application/vnd.api.v2+json`)**
* **Cách hoạt động:** Sử dụng Header `Accept` theo chuẩn REST thuần túy.
* **Thực tế:** Đây là cách tiếp cận của các **REST-purist** (tín đồ REST chân chính). Về mặt ngữ nghĩa là hoàn toàn chuẩn xác — bạn đang yêu cầu một **representation (định dạng hiển thị)** chứ không phải một đường dẫn route. Nhưng thực tế hầu như chẳng ai implement đúng cả. Hỗ trợ từ các **client library** thì không đồng nhất. Chỉ cần lệch một chữ cái trong header `Accept` là nhận ngay lỗi `406 Not Acceptable`.

Team của bạn đang dùng chiến lược versioning nào?



 **A — URL path versioning: Giải pháp thực dụng mặc định (Không sai, nhưng phải đánh đổi)**

Đây là cách mà Stripe, Twilio và GitHub đang dùng. Không phải vì nó chuẩn chỉnh về mặt lý thuyết — thực ra là không — mà vì nó quá rõ ràng và dễ vận hành trong thực tế.

Mọi con `proxy`, hệ thống gom log (`log aggregator`) và `CDN` đều hiểu nó ngay lập tức mà không cần cấu hình gì thêm. Các tiền tố `/v1/` hay `/v2/` hiển thị rõ mồn một ở mọi nơi mà không cần chèn thêm mã đo đạc (`instrumentation`).

Nhưng cái giá phải trả là có thật: bạn đang phải vận hành các `route tree` (cây định tuyến) chạy song song, và technical debt (nợ kỹ thuật) trong việc duy trì bản v1 sẽ phình to rất nhanh. Một `bugfix` (sửa lỗi) ở tầng business logic chung sẽ phải được vá (patch) ở cả hai phiên bản. Cách giải quyết của Stripe là gắn chặt (`pin`) client với một phiên bản cụ thể ngay tại cấp độ `API key` và tiến hành `deprecate` (khai tử) rất chậm trong nhiều năm. Hầu hết các team không đủ kỷ âm và sự kiên nhẫn đó — thế là bản v1 cứ thế mục rữa dần trong im lặng, trong khi mọi sự chú ý lại dồn hết cho v2.


 **B — Header versioning: Lý thuyết đẹp, thực tế nhiều góc cạnh sắc nhọn**

Kiến trúc sạch (`Clean architecture`). URL đại diện cho tài nguyên (`resource`), còn header đại diện cho cơ chế đàm phán (`negotiation`). Đây là cách mà các microservices nội bộ thường dùng để version — khi bạn kiểm soát được cả client lẫn server, mô hình này phát huy tác dụng rất tốt.

Vấn đề nằm ở chỗ: nó vô hình trên tab trình duyệt, gần như bất khả thi nếu muốn chia sẻ một câu lệnh `curl` mà không kèm thêm các cờ (`flag`) phức tạp. Ngoài ra, cơ chế “mặc định lấy bản mới nhất” (`default to latest`) khi thiếu header chính là một cú sút vào chân mình (`footgun`). Sang đến năm thứ hai, một client đời cũ vô tình làm mất header này khi gửi request. Server của bạn tự động hiểu ngầm đó là v2. Client lập tức sập nguồn (`break`). Không ai hiểu chuyện gì đang xảy ra — vì nó không nằm trên URL, cũng chẳng hiện trong log trừ khi bạn viết riêng code để log lại.


**C — Query params: Miếng vá nhanh nhưng dính lại mãi mãi**

Triển khai cực nhanh. Không cần thay đổi gì ở `client SDK`. Hoạt động được ngay lập tức.
Tuy nhiên, việc `cache invalidation` (xóa/làm mới cache) sẽ trở nên cực kỳ rối rắm khi hệ thống scale lớn — mọi tầng `CDN` đều coi `?version=1` và `?version=2` là hai `cache key` hoàn toàn độc lập, khiến `cache hit rate` (tỷ lệ cache trúng) của bạn lao dốc thảm hại. Vấn đề lớn hơn là hiện tượng lệch phiên bản (`version drift`): do không có cơ chế ép buộc nào, các client sẽ phân tán rải rác ở v1, v2, v3 mà không có áp lực nào buộc họ phải nâng cấp (`deprecation pressure`). Mô hình này tốt cho các internal tool (công cụ nội bộ) nơi bạn kiểm soát toàn bộ client, nhưng sẽ trở nên cực kỳ tốn kém nếu làm Public API.

**D — Content negotiation: Chuẩn spec, sai thực tế**

![Pasted image 20261202155822.png](https://lh3.googleusercontent.com/d/1ISOPNxNJ3rHjpdVjNICmng_cyL5YeNTN)

Dùng `Accept: application/vnd.api.v2+json` là đúng với thiết kế ban đầu của HTTP spec. Bạn đang yêu cầu một `representation` (sự thể hiện) cụ thể của tài nguyên, chứ không phải đổi sang một route khác. Về mặt ngữ nghĩa (`semantic`), đây là cách chuẩn xác nhất.
Nhưng trong thực tế: Việc parse `Accept header` ở các thư viện client rất thiếu đồng bộ. Các `middleware` đôi khi tự ý lọc bỏ header một cách âm thầm. Một client cấu hình sai sẽ nhận lại mã lỗi `406 Not Acceptable` mà chẳng có một thông báo lỗi rõ ràng nào trỏ đến trường version cả. Ngay cả GitHub hồi đầu cũng thử dùng content negotiation cho API của họ, rồi cuối cùng cũng phải quay xe sang dùng URL versioning. Điều đó đủ để nói lên tất cả.


