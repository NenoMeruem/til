Nodes: [[60 Days System Design Question]]
Tags: #system-design

### Your ML team trained a model that hits 94% accuracy in the notebook.


![Pasted image 20261130165348.png](https://lh3.googleusercontent.com/d/1d0BO-LBVjtJ79FtggqrQKgjZq7oDZSBW)



Team Machine Learning (ML) của bạn vừa train xong một mô hình đạt độ chính xác (accuracy) 94% trên môi trường notebook.

Đến lúc deploy (đưa lên production).

Traffic chạm đỉnh (peak traffic): **3.000 inference request/giây (RPS)**.

Độ trễ phân vị thứ 99 (**P99 latency**) vọt lên tận **4.2 giây**.

Mức độ sử dụng GPU (**GPU utilization**): **23%**.

Mô hình chạy rất chuẩn. Chỉ có điều, **tầng serving (serving layer) đang là điểm nghẽn (bottleneck)**.

Cấu hình hiện tại như sau:
* Mô hình **PyTorch**, khoảng **6 tỷ tham số (6B params)**.
* Chạy trên **01 GPU A100 đơn**, dung lượng **80GB VRAM**.
* **FastAPI wrapper** gọi hàm `model.predict()` cho từng request một cách tuần tự (one-request-at-a-time).
* **Không áp dụng batching**, dùng trọng số nguyên thủy **FP32** (32-bit floating point), **không quantization** (lượng tử hóa).

User đang gặp lỗi timeout liên tục. Trong khi đó, GPU phần lớn thời gian đang "ngồi chơi xơi nước" (idle). Hóa đơn hạ tầng (infra bill) thì cứ thế tăng chóng mặt.

**Bạn sẽ xử lý vấn đề gì đầu tiên?**

* **A) Bật dynamic batching (gom batch động):** Gom các request đến lại thành một buffer, nhóm chúng thành các batch và xử lý trong một lần chạy forward pass duy nhất.
* **B) Quantize mô hình về INT8 (Lượng tử hóa):** Giảm độ chính xác của trọng số từ 32-bit xuống 8-bit, qua đó thu gọn memory footprint (dấu chân bộ nhớ) và tăng tốc độ inference.
* **C) Chuyển sang tensor parallelism:** Chia nhỏ mô hình ra nhiều GPU để phân tán khối lượng tính toán.
* **D) Thêm request queue (hàng đợi) kết hợp async workers:** Tách biệt quá trình nhận HTTP request ra khỏi quá trình inference của mô hình, xử lý các job ở dưới nền (background).

Cả 4 phương án trên đều là những design pattern (mẫu thiết kế) rất chuẩn trong production. Tuy nhiên, **chỉ có duy nhất một phương án giải quyết trực tiếp triệt để bài toán: GPU lấp ló dưới thấp (low utilization) + latency cao ngất ngưởng ở mức 3K RPS.**

Hãy chọn một đáp án — **A, B, C, hoặc D** — và giải thích lý do tại sao.



**Tại sao A là đáp án thắng (Dynamic Batching - Gom nhóm động):**

![Pasted image 20261130170437.png](https://lh3.googleusercontent.com/d/1zFSmpLZUitn5t6LKXHXbGcWhzFIP4SWG)

Bằng chứng thuyết phục (smoking gun) nằm ở bộ thông số: 3K RPS (số request mỗi giây), P99 = 4.2s, GPU utilization = 23%.

Mức sử dụng GPU 23% cho thấy GPU đang bị "đói" (starving). Nó không hề bị quá tải — mà là đang... rảnh rỗi. Các request đến lần lượt từng cái một (sequential), mỗi cái đều phải gánh overhead (chi phí vận hành) khi khởi tạo GPU kernel, sau đó GPU lại phải idle (chờ) trong lúc request tiếp theo lững thững đi vào. Bản chất của GPU sinh ra là để xử lý song song (parallelism). Chúng muốn ngốn 256 input cùng một lúc, chứ không phải là 1.

**Dynamic Batching** sẽ đệm (buffer) các request trong vài mili-giây (ví dụ: 50ms), gom đủ từ 32 đến 128 request lại, rồi mới bắn một lệnh `forward pass` duy nhất. Chính chiếc GPU đang lẹt đẹt ở mức 23% kia có thể vọt lên 85–90% utilization. Độ trễ (latency) cải thiện rõ rệt vì throughput (thông lượng) của việc xử lý batch vượt trội hoàn toàn so với việc gọi tuần tự từng request đơn lẻ, dù cho chúng ta có mất một chút thời gian chờ ở bộ đệm.

Đây chính xác là cơ chế hoạt động mặc định của các công cụ như NVIDIA Triton Inference Server, TorchServe và vLLM (dành cho LLM). Batching luôn là "vũ khí" đầu tiên bạn phải nghĩ tới khi GPU util thấp mà RPS lại cao.


**Tại sao B là cái bẫy (INT8 Quantization - Lượng tử hóa INT8):**

Quantization là một kỹ thuật hợp pháp và rất có giá trị — nhưng nó giải quyết một *vấn đề khác*. Nó giúp giảm kích thước model (nhỏ đi khoảng 4 lần) và tăng tốc từng câu lệnh `forward pass` đơn lẻ. Nếu hệ thống của bạn đang gặp nút thắt về memory (thiếu VRAM) hoặc model quá lớn không tài nào load nổi vào GPU, thì Quantization là tối quan trọng. Nhưng ở đây, model đang nằm thoải mái trong VRAM 80GB và GPU thì chưa hề bị bão hòa (saturated).

Hơn nữa, lượng tử hóa INT8 còn làm giảm độ chính xác (precision loss) mà bạn sẽ phải mất công kiểm định rất kỹ. Chưa kể, mức tăng tốc trên một con GPU hiện đại như A100 cho một model 6 tỷ tham số (6B param) khi chạy đơn lẻ là khá khiêm tốn — chỉ khoảng 1.5–2x. Nó hoàn toàn không giải quyết được bài toán 3K RPS mà lại đi xử lý tuần tự. Bạn sẽ vẫn bị tình trạng execution tuần tự (sequential execution), chỉ là mỗi lần gọi nó nhanh hơn một tí mà thôi.

Thứ tự ưu tiên đúng là: Batch trước, Quantize sau (dành cho bài toán tối ưu memory hoặc chi phí, chứ không phải cứu hoả độ trễ).


**Tại sao C sai trong trường hợp này (Tensor Parallelism - Song song Tensor):**

Tensor Parallelism thực hiện việc chia nhỏ các layer (tầng) của model ra nhiều GPU thông qua cáp NVLink hoặc các bus kết nối tốc độ cao. Nó giúp giảm latency cho từng request đối với các model *cực kỳ lớn* mà một thiết bị không thể chứa nổi, hoặc khi bạn cần hạ độ trễ xuống dưới 100ms cho một model khổng lồ.

Nhưng đây chỉ là một model 6B param chạy trên một con A100 80GB — nó hoàn toàn vừa vặn. Dùng Tensor Parallelism lúc này chỉ tổ chuốc thêm overhead về đồng bộ (coordination overhead) và độ phức tạp, trong khi chẳng giúp ích gì khi nút thắt cổ chai lại nằm ở việc xử lý request tuần tự. Hơn nữa, bạn sẽ phải tốn từ 2 GPU trở lên, làm đội chi phí lên trời trong khi chưa thèm thử giải pháp tối ưu giá rẻ trước.


**Tại sao D sai (Async Queue + Workers - Hàng đợi bất đồng bộ):**

Một async queue (hàng đợi bất đồng bộ) giúp tách biệt tầng HTTP khỏi tiến trình inference (suy luận AI) và ngăn chặn lỗi timeout — đây là một điểm cộng về mặt **độ tin cậy (reliability)**. Nhưng nó không hề cải thiện hiệu suất GPU hay throughput thực tế. Bạn vẫn đang xử lý từng request một, chỉ là làm việc đó theo kiểu bất đồng bộ (async) mà thôi. Người dùng lúc này nhận được job ID thay vì lỗi timeout, nhưng thời gian thực tế họ phải cắm mặt chờ đợi (wall-clock wait) vẫn giữ nguyên hoặc thậm chí tệ hơn.

Việc dựng một hàng đợi mà không kèm theo batching chẳng khác nào mở một phòng chờ cho một... nhà hàng phục vụ siêu chậm. Nó chỉ giúp che giấu tình trạng tắc nghẽn (congestion) chứ hoàn toàn không giải quyết được vấn đề.