
Nodes: [[60 Days System Design Question]]
Tags: #system-design 

### Your production LLM agent just returned this JSON to your order processing service

![Pasted image 20261130144422.png](https://lh3.googleusercontent.com/d/1NLoTb3ygGBZFqQdrLn_IlXN_rAYjN1Lk)



Con LLM agent (tác nhân AI) trên môi trường **production** của bạn vừa trả về cục JSON này cho service xử lý đơn hàng:

```json
{
  "action": "refund",
  "amount": "fifty dollars",
  "order_id": null,
  "confidence": "pretty high"
}
```

Service **downstream** của bạn lăn đùng ra **crash**. Cơ chế **retry** gọi lại đúng mô hình đó. Vẫn trả về output lỗi y chang. Tiền hoàn không được xử lý — nhưng người dùng thì đã nhận được email xác nhận.

Bạn cần agent của mình phải trả về **structured output** (output có cấu trúc) hợp lệ, đúng **type** (kiểu dữ liệu) — trong mọi trường hợp. Bạn sẽ làm gì?

*   **A) Prompt-engineer cật lực hơn** — thêm câu *"Luôn trả về JSON hợp lệ với các trường chính xác như sau"* vào **system prompt** và viết mô tả schema trực tiếp trong đó.
*   **B) Sử dụng Structured Outputs / Function Calling** (tính năng của OpenAI, Bedrock tool use, Gemini response schema) — ép ràng buộc mô hình ngay tại **API level** để bắt buộc trả về đúng schema đã được định kiểu.
*   **C) Post-process bằng một validation layer** — parse output, chạy kiểm tra qua **JSON Schema** hoặc **Pydantic**, rồi **retry** kèm theo ngữ cảnh sửa lỗi nếu validation thất bại (tối đa 2 lần retry).
*   **D) Thêm một LLM thứ hai đóng vai trò judge (thẩm định)** — chuyển output của mô hình đầu tiên sang một mô hình nhỏ hơn, nhanh hơn để chấm điểm và cờ đỏ (flag) các response không hợp lệ trước khi chúng chạm tới service của bạn.

Ba trong số này là các **design pattern** thực thụ được dùng trong các hệ thống AI chạy production. Một cái chỉ là ảo tưởng màu hồng (wishful thinking).

Hãy chọn một — **A, B, C, hoặc D** — và cho tôi biết lý do. Tôi sẽ thả toàn bộ bài phân tích chi tiết ở phần bình luận, bao gồm cả pattern trông có vẻ an toàn (defensive) nhưng thực lại làm tình trạng **hallucination** (ảo giác) tồi tệ hơn khi hệ thống chịu tải cao (**under load**).

Nếu team của bạn đang đưa các agent lên production, hãy chia sẻ bài viết này — chọn sai hướng ở đây sẽ dẫn đến **silent data corruption** (lỗi hỏng dữ liệu ngầm), chứ không chỉ là những cú crash ầm ĩ.


**Lý do B là phương án tối ưu (Structured outputs / API-level schema enforcement - Ép buộc schema ở tầng API):**

![Pasted image 20261130145149.png](https://lh3.googleusercontent.com/d/1x5iNTFXspGoXHEEkJC1d7Q-m2pYEI-Mf)

Đây là lựa chọn duy nhất triệt tiêu được gốc rễ vấn đề. Khi bạn dùng `response_format: { type: “json_schema” }` của OpenAI, tính năng tool use / converse API của Bedrock, hay `response_schema` của Gemini, quá trình *token sampling* (lấy mẫu token) của model sẽ bị *giới hạn (constraint)* — nó không thể sinh ra output vi phạm schema. Không có chuyện “ít có khả năng sai hơn đâu”. Mà là **tuyệt đối không thể**.

Bên dưới tầng thấp (under the hood), các API này sử dụng kỹ thuật *constrained decoding* (giải mã có giới hạn): phân phối xác suất output của model sẽ được *mask* (che/lọc) lại, sao cho các token không hợp lệ bị gán về 0 ở mỗi bước. Kết quả là đảm bảo 100% tuân thủ schema trong mọi lời gọi (call). Không cần retry (thử lại). Không cần parse (phân tích cú pháp). Không có chuyện “chạy ổn 98% số lần”.

Trong môi trường *production*: hãy dùng Pydantic (Python) hoặc Zod (TypeScript) để define (định nghĩa) schema của bạn, truyền nó vào API, rồi *deserialize* (giải tuần tự hóa) trực tiếp thành các *typed model* (mô hình có kiểu dữ liệu rõ ràng). Downstream service (dịch vụ hạ nguồn) của bạn sẽ không bao giờ gặp tình trạng nhận được một chuỗi string trong khi đang chờ kiểu int.

**Lý do A chỉ là sự ảo tưởng (Prompt engineering):**

Câu lệnh “Luôn trả về JSON hợp lệ” không phải là một *contract* (giao ước/ràng buộc). Nó chỉ là một lời gợi ý.

Các LLM thực chất là các *probabilistic text predictors* (bộ dự đoán văn bản dựa trên xác suất). Khi chịu tải cao (under load), gặp các *edge-case prompt* (prompt trường hợp biên), hoặc cách diễn đạt khác đi một chút, chúng sẽ bị *drift* (lệch chuẩn). Bạn sẽ nhận được JSON chuẩn trong 97% trường hợp, và 3% còn lại sẽ lòi ra một khối markdown code block. Với 10.000 request/ngày, tức là có 300 lần lỗi. Lên 100.000 request thì con số là 3.000.

Prompt engineering chỉ là bước đầu khi bạn làm *prototyping* (làm bản mẫu). Nó hoàn toàn không phải là một *output validation strategy* (chiến lược kiểm tra đầu ra) dành cho production. Những team phụ thuộc vào cách này cuối cùng sẽ phải viết những system prompt dài tới 50 dòng để cố gắng liệt kê mọi *failure mode* (trường hợp lỗi). Và model vẫn sẽ lách luật thành công.

**Lý do C đúng nhưng chưa đủ (Post-process + retry loop - Xử lý hậu kỳ + vòng lặp thử lại):**

Tầng validation (kiểm thử) kết hợp retry kèm theo *corrective context* (ngữ cảnh sửa lỗi) là một *pattern* hợp pháp và được dùng rất rộng rãi — đặc biệt là khi bạn không thể dùng structured outputs (ví dụ: dùng các open-source model như Llama, Mistral, hoặc tự fine-tune qua Ollama/vLLM).

Cách implement (triển khai): parse → validate bằng Pydantic/JSON Schema → nếu fail, tiêm lại (re-inject) prompt gốc + output bị lỗi + hướng dẫn sửa lỗi (“Output trước của bạn bị các lỗi sau: [liệt kê]. Thử lại đi.”) → retry tối đa 2 lần → fail hard (bắn lỗi dừng chương trình) và đẩy cho human review (người kiểm duyệt).

Nhưng: đây chỉ là *fallback* (phương án dự phòng), không phải là phương án chính. Mỗi lần retry đồng nghĩa với việc gánh thêm *latency* (độ trễ) và *cost* (chi phí). Dưới tải cao, các *retry storm* (bão retry) có thể làm chi phí API của bạn tăng vọt gấp 3–4 lần. Hơn nữa, corrective context cũng vô dụng khi model hoàn toàn không có khả năng tạo ra thứ bạn muốn — bạn chỉ đang retry để rồi nhận lại đúng một kết quả lỗi y hệt.

Hãy dùng C khi không có B. Hãy dùng B khi có thể…

**Lý do D là một cái bẫy (LLM-as-judge cho việc validation):**

LLM-as-judge (dùng LLM làm giám khảo) là một *eval pattern* (mẫu đánh giá) thực tế — nó thường dùng để chấm điểm về *quality* (chất lượng), *tone* (văn phong), *safety* (độ an toàn) và tính chính xác trong các *offline evaluation pipeline* (đường ống đánh giá ngoại tuyến) và kiểm thử đối kháng (red-teaming).

Nhưng dùng nó cho việc *structural output validation* (kiểm tra cấu trúc đầu ra) nằm ở *hot path* (đường chạy chính của request)? Vừa đắt đỏ, vừa chậm (~chèn thêm 200–500ms mỗi request), lại vừa không đáng tin cậy trong việc ép buộc schema. Một model đóng vai trò giám khảo có thể bảo bạn rằng “response này có vẻ sai đấy” — nhưng nó không thể đảm bảo trả về một *typed object* hợp lệ. Bạn vừa ôm thêm độ trễ và tốn tiền mà thực ra chẳng giải quyết được vấn đề gì.

LLM-as-judge chỉ thuộc về *eval harness* (bộ khung đánh giá của bạn — chạy vào ban đêm, chạy trong CI) — chứ không nằm trong vòng lặp request/response để đảm bảo tính toàn vẹn của dữ liệu (*data integrity*).

Kịch bản lỗi tồi tệ nhất là: các team gắn thêm một con judge *để bù đắp cho* những cấu trúc prompt tồi, cảm thấy an toàn hơn và đem đi deploy. Cả hai model đều có thể *hallucinate* (ảo giác) đồng bộ với nhau. Con judge gật đầu công nhận cái output hỏng kia là trông ổn đấy. Thế là *silent corruption* (lỗi ngầm) được đưa thẳng lên production.