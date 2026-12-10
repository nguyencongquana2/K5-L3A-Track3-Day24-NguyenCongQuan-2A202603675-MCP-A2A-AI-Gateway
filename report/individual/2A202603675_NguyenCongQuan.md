# Báo cáo Day 24 · Track 3 · Nguyễn Công Quân · 2A202603675

Fork: https://github.com/nguyencongquana2/K5-L3A-Track3-Day24-NguyenCongQuan-2A202603675-MCP-A2A-AI-Gateway

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: (cập nhật hash sau khi commit)

| Điều kiện | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---|---|---|
| `fault=0` | `0` | `0` | Không có lỗi 503 được tiêm vào server, mọi trong 431 logical requests thành công ngay ở lần thử đầu tiên nên không cần retry và không có fallback. |
| `fault=0.05` | `20–25` | `0` | Với 431 requests và xác suất lỗi mỗi lần gọi $p = 0.05$, số lần thử lại kỳ vọng là $431 \times (0.05 + 0.05^2) \approx 22.6$. Xác suất cả 3 lần thử (`max_attempts=3`) đều lỗi là $0.05^3 = 0.000125$, kỳ vọng $431 \times 0.000125 \approx 0.054$ case, nên gần như chắc chắn 0 fallback. |
| `fault=0.2` | `95–115` | `2–5` | Với $p = 0.2$ và `max_attempts=3`, số retry kỳ vọng là $431 \times (0.2 + 0.2^2) \approx 103.4$. Xác suất hết 3 lần retry trên một request là $0.2^3 = 0.008$, kỳ vọng $431 \times 0.008 \approx 3.45$ request thất bại hẳn, tương ứng khoảng 2–5 case rơi vào fallback (vì một case có thể dừng sớm ở tool đầu tiên nếu lỗi). |

Sau khi chạy: dự đoán nào sai, sai vì cơ chế gì?

<điền đối chiếu>

## 1. Thí nghiệm độ bền

Số lấy từ `results/runs.csv` (cột `note`, `requests`, `server_calls`, `retries`, `failures`,
`fallback_cases`).

| `note` | `workflow_sha` | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---|---|---|---|---|
| `fault=0` | <điền> | <điền> | <điền> | <điền> | <điền> | <điền> |
| `fault=0.05` | <điền> | <điền> | <điền> | <điền> | <điền> | <điền> |
| `fault=0.2` | <điền> | <điền> | <điền> | <điền> | <điền> | <điền> |

Giải thích bằng số (nêu metric và điều kiện cho mọi so sánh):

- Retry che được lỗi tới mức `fault` nào? <điền>
- Vì sao `server_calls` lớn hơn `requests` khi có lỗi, và lớn hơn bao nhiêu? <điền>
- Case nào bị fallback ở `fault=0.2`, và điều đó ảnh hưởng gì tới kết luận của case? <điền>

## 2. Naive so với resilient (`day24 simulate`)

<điền bảng kết quả `day24 simulate`>

Một kịch bản naive crash hoặc gọi trùng, và cơ chế nào trong `resilience.py` sửa nó: <điền>

## 3. Phân tích 3 case

Mỗi case: lời khách nói gì, agent nào gọi tool nào, `evidence_ref` nào, kết luận và confidence.

### 3.1 Một case `insufficient_evidence`

<điền case_id và phân tích>

### 3.2 Một case có `data_conflicts`

<điền case_id và phân tích>

### 3.3 Một case bạn làm sai hoặc không chắc

<điền case_id, vì sao sai hoặc không chắc, sẽ sửa thế nào>

## 4. Giới hạn

Bài là **mô phỏng**. Với mỗi phần, nêu một hệ quả cụ thể cho kết luận của bạn:

| Phần mô phỏng | Hệ quả cho kết luận |
|---|---|
| Dữ liệu theo cấu trúc Olist, có tình huống được tiêm thêm | <điền> |
| Lời khiếu nại sinh từ mẫu câu | <điền> |
| Gateway chạy local, lỗi tiêm ngẫu nhiên theo `--fault-rate` | <điền> |
| Chấm bằng scorer so với đáp án có sẵn | <điền> |

## 5. Ghi nhận hỗ trợ

AI đã dùng (công cụ, cho phần nào), tài liệu đã đọc, người đã trao đổi:

<điền>

## 6. Bonus (nếu làm)

<điền: bài nào, thư mục `advanced/...`, cách chạy, ảnh chụp hoặc GIF, test>
