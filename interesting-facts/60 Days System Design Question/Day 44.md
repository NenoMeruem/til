Nodes: [[60 Days System Design Question]]
Tags: #system-design 


### Your team just shipped “offline mode” for your field-service app.


![Pasted image 20261028135736.png](https://lh3.googleusercontent.com/d/1MPY6ISs8ViwRcfD7esviue5YgkRjfnvf)


Đội ngũ của bạn vừa phát hành tính năng “chế độ ngoại tuyến” (offline mode) cho ứng dụng hiện trường (field-service app).

Các kỹ thuật viên thường xuyên làm việc dưới tầng hầm, đường hầm, nhà máy — nơi kết nối mạng rất bấp bênh.

Bản demo trông có vẻ hoàn hảo. `Navigator.onLine` trả về `false`, ứng dụng vẫn hoạt động mượt mà, nút sync chớp sáng màu xanh. Bạn quyết định rollout cho 400 user.

Rồi các báo cáo sự cố (incident reports) bắt đầu đổ về.

Một kỹ thuật viên ở Munich hoàn thành một lệnh sửa chữa khi đang offline, rồi đồng bộ (sync) khi có mạng trở lại. Các cập nhật của cô ấy đã biến mất — bị ghi đè bởi một đồng nghiệp đã chỉnh sửa cùng một bản ghi (record) đó khi đang online trước đó 12 phút. Cơ chế *Last-write-wins* (Ghi-sau-thắng-trước) đã kích hoạt. Dữ liệu của cô ấy bay màu.

Một kỹ thuật viên ở São Paulo mở ứng dụng, ngắt kết nối mạng, rồi chỉnh sửa 3 tài sản (asset). Khi có mạng lại, ứng dụng bắn ra một lỗi *unhandled promise rejection* và crash. Schema của IndexedDB vẫn ở version 2, trong khi bản cập nhật mới đã lên version 3. Quá trình *migration* chưa bao giờ chạy vì anh ta không hề mở app lúc có mạng.

Bây giờ, bạn được yêu cầu phải thực sự giải quyết bài toán *offline-first* — chứ không phải chỉ làm demo cho đẹp.

Dưới đây là bài toán thực tế:
• 400 kỹ thuật viên hiện trường, thời gian offline trung bình là 40 phút.
• Xung đột ghi (write conflict) xảy ra khoảng 3 lần/ngày, luôn rơi vào đúng 8 tài sản "hot" (được truy cập/sửa liên tục).
• Cơ chế sync hiện tại đang chạy dựa trên một cú `POST` hàng loạt (bulk POST) mỗi khi có kết nối trở lại.
• Đang dùng IndexedDB nhưng việc *migration schema* không hề có tài liệu hướng dẫn.
• Bạn cần: giải quyết xung đột (conflict resolution), an toàn khi migration, và độ tin cậy khi sync.

**Kiến trúc của bạn sẽ chọn phương án nào?**

**A)** Chuyển toàn bộ sang `localStorage` + viết hàm diff JSON thủ công khi sync. API đơn giản hơn, version schema tường minh — dẹp luôn đám đau đầu về migration của IndexedDB.

**B)** Giữ lại IndexedDB, thêm một trường *vector-clock* vào mọi record. Khi sync, so sánh các clock — nếu thấy phân rẽ (diverged), bật UI cho phép merge. Để kỹ thuật viên tự quyết định. Tuyệt đối không làm mất dữ liệu ghi của user.

**C)** Bọc IndexedDB bằng một lớp migration schema có version (như Dexie.js). Bổ sung khóa kết hợp (composite key) gồm `updated_at` + `device_id` cho từng record. Vẫn dùng *Last-write-wins*, nhưng thời điểm "ghi sau" giờ đây phải có tính tất định (deterministic) và có thể kiểm toán (auditable) được.

**D)** Thay thế bộ nhớ phía client bằng một sync engine dựa trên CRDT (như Automerge hoặc Yjs). Các thao tác mang tính giao hoán (commutative) và kết hợp (associative) — việc merge luôn hợp lệ, xung đột cấu trúc là điều không thể xảy ra.

Hãy chọn một — **A, B, C, hoặc D** — và giải thích tại sao. (Phân tích chi tiết sẽ có ở phần bình luận, bao gồm cả phương án nghe có vẻ "over-engineering" nhưng thực tế lại đang được các ông lớn như Linear, Figma và Notion áp dụng).



**Tại sao D là người chiến thắng (Engine CRDT — Automerge / Yjs):**

![Pasted image 20261028140002.png](https://lh3.googleusercontent.com/d/11V-5ZUZLqkSr2L-EZqqmE0qwZBS9xvuG)

CRDT (Conflict-free Replicated Data Types - Kiểu dữ liệu nhân bản không xung đột) là cách tiếp cận duy nhất đảm bảo về mặt toán học rằng quá trình merge dữ liệu sẽ *luôn* cho ra cùng một kết quả, bất kể thứ tự các operation (thao tác) đến server như thế nào. Chúng có tính giao hoán (commutative), kết hợp (associative) và đẳng lũy (idempotent).

Hai kỹ thuật viên có thể chỉnh sửa cùng một bản ghi tài sản khi đang offline trong 6 tiếng, sau đó sync (đồng bộ) theo bất kỳ thứ tự nào — và state (trạng thái) cuối cùng luôn mang tính deterministic (xác định trước). Không cần Merge UI. Không cần logic "ai thắng". Không bị mất dữ liệu.

Linear đang sử dụng Automerge. Figma dùng một CRDT tùy chỉnh cho tính năng multiplayer (nhiều người dùng cùng lúc). Notion vận hành một mô hình tương tự cho hệ thống lưu trữ block của họ. Đây không phải là overengineering (thiết kế quá tay) — mà là đích đến mà các engineering team đều hướng tới sau khi đã thử tất cả các phương án khác.

Đánh đổi: Payload (gói dữ liệu) của CRDT thường lớn hơn (vì chúng phải mang theo lịch sử thao tác). Yjs có dung lượng nhẹ hơn Automerge trong phần lớn các trường hợp. Logic xử lý phần phía server (server-side) cũng cần phải hiểu được các lệnh CRDT thay vì chỉ đơn thuần là ghi đè các hàng dữ liệu (row).


**Tại sao B là phương án dự phòng hợp lý thứ hai (Vector Clock kết hợp Giao diện Hợp nhất dữ liệu - Merge UI):**

Vector clock (Đồng hồ véc-tơ) giúp phát hiện *chính xác* thời điểm xảy ra conflict (xung đột) — thiết bị nào ghi dữ liệu gì và theo thứ tự nào. Khi dữ liệu bị diverged (phân nhánh/lệch pha), hệ thống sẽ hiển thị một giao diện Merge UI để kỹ thuật viên tự quyết định.

Đây là phương án tối ưu khi bắt buộc phải có con người tham gia (human-in-the-loop). Một kỹ thuật viên đánh dấu tài sản là "đã kiểm tra" trong khi người khác đánh dấu là "cần sửa chữa" — đó không phải là xung đột mà thuật toán có thể tự động giải quyết (auto-resolve).

Đánh đổi (Tradeoff): Mọi conflict đều đòi hỏi user action (tác động từ người dùng). Ở mức 3 lần/ngày thì còn quản lý được. Nhưng ở mức 300 lần/ngày, đó sẽ là một cơn ác mộng cho đội ngũ support.


**Tại sao C là phương án tốt nhưng vẫn chưa đủ (Phiên bản hóa IndexedDB kết hợp LWW):**

Dexie.js giúp việc thực hiện các migration (di trú) trên IndexedDB trở nên thực sự dễ quản lý. Thuật toán LWW (Last-Write-Wins - Ghi đè lần cuối) kết hợp với composite key (khóa tổng hợp) xác định trước (`updated_at` + `device_id`) hoàn toàn đạt tiêu chuẩn production-grade (sẵn sàng cho môi trường thực tế).

Nhưng LWW lại làm mất đi các write (lệnh ghi) thực tế. Kỹ thuật viên ở Munich sẽ *luôn luôn thua* bất kỳ ai chạm vào cùng bản ghi đó trực tuyến trong khoảng thời gian trung gian. Trong một ứng dụng field-service (dịch vụ hiện trường) mà trạng thái "đã kiểm tra" hay "chưa kiểm tra" có liên quan đến hậu quả pháp lý — đó là tình trạng mất dữ liệu (data loss) không thể chấp nhận được.

LWW chỉ phát huy tác dụng khi chi phí mất dữ liệu thấp (ví dụ: tùy chọn giao diện UI). Nó sẽ sập bẫy khi mọi thao tác ghi dữ liệu đều mang ý nghĩa vận hành cốt lõi.


**Tại sao A thất bại (localStorage kết hợp JSON diff):**

`localStorage` bị hard-cap (giới hạn cứng) ở mức khoảng 5MB. Với 200 bản ghi kèm metadata của tệp đính kèm, bạn sẽ chạm trần ngay lập tức — một cách âm thầm và không hề có thông báo lỗi hữu ích nào trên các phiên bản Chrome cũ. Không có indexing (lập chỉ mục). Không hỗ trợ range query (truy vấn theo khoảng). Ở chế độ riêng tư/ẩn danh (incognito), phạm vi của nó bị giới hạn theo từng tab và sẽ bị xóa sạch khi đóng tab.

JSON diff (so sánh cấu trúc JSON) sẽ bị lỗi khi gặp các nested array (mảng lồng nhau), partial field update (cập nhật trường một phần) hoặc các thao tác xóa (deletion). Cuối cùng, bạn sẽ phải tự code một mini-CRDT thủ công mà không hề có bất kỳ sự đảm bảo (guarantee) nào về tính đúng đắn.

Phương án này chỉ hợp để làm prototype (bản mẫu) chơi trong dịp cuối tuần. Nó sẽ gây corrup data (hỏng dữ liệu) một cách âm thầm trên môi trường production.

