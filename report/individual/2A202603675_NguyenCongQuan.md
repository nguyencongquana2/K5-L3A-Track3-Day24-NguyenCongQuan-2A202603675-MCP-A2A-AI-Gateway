# Báo cáo Day 24 · Track 3 · Nguyễn Công Quân · 2A202603675

Fork: https://github.com/nguyencongquana2/K5-L3A-Track3-Day24-NguyenCongQuan-2A202603675-MCP-A2A-AI-Gateway

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: `3f97cf3`

| Điều kiện | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---|---|---|
| `fault=0` | `0` | `0` | Không có lỗi 503 được tiêm vào server, mọi trong 431 logical requests thành công ngay ở lần thử đầu tiên nên không cần retry và không có fallback. |
| `fault=0.05` | `20–25` | `0` | Với 431 requests và xác suất lỗi mỗi lần gọi $p = 0.05$, số lần thử lại kỳ vọng là $431 \times (0.05 + 0.05^2) \approx 22.6$. Xác suất cả 3 lần thử (`max_attempts=3`) đều lỗi là $0.05^3 = 0.000125$, kỳ vọng $431 \times 0.000125 \approx 0.054$ case, nên gần như chắc chắn 0 fallback. |
| `fault=0.2` | `95–115` | `2–5` | Với $p = 0.2$ và `max_attempts=3`, số retry kỳ vọng là $431 \times (0.2 + 0.2^2) \approx 103.4$. Xác suất hết 3 lần retry trên một request là $0.2^3 = 0.008$, kỳ vọng $431 \times 0.008 \approx 3.45$ request thất bại hẳn, tương ứng khoảng 2–5 case rơi vào fallback (vì một case có thể dừng sớm ở tool đầu tiên nếu lỗi). |

Sau khi chạy: dự đoán nào sai, sai vì cơ chế gì?

Cả 3 điều kiện đều nằm trong khoảng dự đoán (`fault=0`: 0 retry, 0 fallback; `fault=0.05`: 20 retry, 0 fallback; `fault=0.2`: 96 retry, 2 fallback). Ở `fault=0.2`, tổng `requests` giảm nhẹ từ `431` xuống `427` vì `L3A_MOCK_008` bị lỗi ngay ở `get_order` (bước đầu tiên) và văng `GatewayError`, khiến các agent phía sau (`payment-agent`, `shipment-agent`, `policy-agent`) không được gọi tiếp (tiết kiệm 4 request so với lúc không lỗi).

## 1. Thí nghiệm độ bền

Số lấy từ `results/runs.csv` (cột `note`, `requests`, `server_calls`, `retries`, `failures`,
`fallback_cases`).

| `note` | `workflow_sha` | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---|---|---|---|---|
| `fault=0` | `8a1d961632ed` | `431` | `431` | `0` | `0` | `0` |
| `fault=0.05` | `8a1d961632ed` | `431` | `451` | `20` | `0` | `0` |
| `fault=0.2` | `8a1d961632ed` | `427` | `523` | `96` | `2` | `2` |

Giải thích bằng số (nêu metric và điều kiện cho mọi so sánh):

- Retry che được lỗi tới mức `fault` nào? Với `max_attempts=3` trên 100 case, retry che hoàn toàn 100% lỗi ở `fault=0.05` (`retries=20`, `failures=0`, `fallback_cases=0`). Khi tăng lên `fault=0.2`, tỷ lệ thất bại toàn phần của 1 request ($0.2^3 = 0.8\%$) đủ lớn để xuất hiện `failures=2` và `fallback_cases=2` (`L3A_MOCK_008`, `L3A_MOCK_047`).
- Vì sao `server_calls` lớn hơn `requests` khi có lỗi, và lớn hơn bao nhiêu? Mỗi lần thử lại tạo ra thêm một lượt gọi HTTP tới MCP server trong khi `requests` chỉ đếm số logical call từ agent, nên `server_calls = requests + retries`. Cụ thể: ở `fault=0`, `server_calls - requests = 0` (`431 - 431`); ở `fault=0.05`, `server_calls` lớn hơn `requests` đúng `20` (`451 - 431`, tăng `4.64%`); ở `fault=0.2`, `server_calls` lớn hơn `requests` đúng `96` (`523 - 427`, tăng `22.48%`).
- Case nào bị fallback ở `fault=0.2`, và điều đó ảnh hưởng gì tới kết luận của case? Hai case là `L3A_MOCK_008` (lỗi `503` cả 3 lần ở `get_order`) và `L3A_MOCK_047` (lỗi `503` cả 3 lần ở `get_refunds`). Khi `gateway.call()` ném `GatewayError(transient)`, CLI bắt lỗi và ghi kết luận fallback: `primary_issue="insufficient_evidence"`, `case_status="needs_investigation"`, `confidence=0.2`, `recommended_refund_brl=0.0` (ví dụ `L3A_MOCK_008` thực tế là `payment_mismatch` cần hoàn tiền, nhưng bị hạ cấp an toàn thành cần điều tra thủ công thay vì đoán kết quả).

## 2. Naive so với resilient (`day24 simulate`)

```text
scenario           naive   calls | resilient calls retry dedup llm           detail
-----------------------------------------------------------------------------------
happy_path         OK          4 | OK            4     0     0 -             
transient_timeout  CRASH       2 | OK            3     1     0 -             naive: TimeoutError: MCP tool get_payments timed out
server_503_twice   CRASH       1 | OK            4     2     0 -             naive: RuntimeError: MCP tool get_order failed: 503 service unavailable
hung_call          OK          2 | OK            3     1     0 -             
full_outage        CRASH       2 | FALLBACK      4     2     0 -             transient -> insufficient_evidence
not_found          CRASH       1 | FALLBACK      1     0     0 -             not_found -> insufficient_evidence
bad_response       CRASH       2 | FALLBACK      2     0     0 -             invalid_response -> insufficient_evidence
duplicate_calls    OK          5 | OK            2     0     3 -             
llm_primary_down   CRASH       1 | OK            1     0     0 secondary     naive: LLMError: overloaded
llm_bad_json       CRASH       1 | OK            1     0     0 secondary     naive: ValueError: no JSON object in response
llm_all_down       CRASH       1 | FALLBACK      1     0     0 rule_fallback LLM down -> rule
```

Một kịch bản naive crash hoặc gọi trùng, và cơ chế nào trong `resilience.py` sửa nó: Ở kịch bản `server_503_twice`, client `naive` bị `CRASH` ngay ở lần gọi thứ nhất (`calls=1`) với `RuntimeError: 503 service unavailable`. Trong `resilience.py`, hàm `classify()` phân loại lỗi `503` là `ErrorKind.TRANSIENT`, từ đó `_call_with_retry()` thực hiện thử lại tối đa `max_attempts=3` lần với độ trễ tăng theo hàm mũ có jitter (`RetryPolicy.delay()`), giúp kịch bản `resilient` vượt qua 2 lần lỗi 503 (`retry=2`, `calls=4`) và trả kết quả `OK`. Tương tự, ở `duplicate_calls`, `ResilientGateway.call()` dùng `idempotency_key(case_id, tool_name, arguments)` để cache kết quả, giảm `server_calls` từ `5` xuống `2` (`dedup=3`).

## 3. Phân tích 3 case

### 3.1 Một case `insufficient_evidence`

- **Case**: `L3A_MOCK_007` (đơn `17730abfa8d9d28e57620c6e99043790`).
- **Lời khách**: *"I paid for order 17730abfa8d9d28e57620c6e99043790 and never heard back. What happened?"*
- **Luồng agent & tool**: `coordinator` giao `order-agent` gọi `get_order(order_id="17730abfa8d9d28e57620c6e99043790")`. Server trả về `data.found = false` kèm `evidence_ref: ev_MOCK_xZuH4_rZF2S8_k6LE2IJyR7yZIu8_7YL`. `order-agent` xác định đây là bằng chứng vắng mặt và bàn giao `ORDER_NOT_FOUND` về `coordinator`, dừng gọi các specialist khác.
- **Kết luận**: `primary_issue="insufficient_evidence"`, `case_status="needs_investigation"`, `confidence=0.25`, `recommended_refund_brl=0.0`, `resolution_actions=["ESCALATE_TO_MANUAL_REVIEW"]`, trích dẫn chính `evidence_ref` ở trên.

### 3.2 Một case có `data_conflicts`

- **Case**: `L3A_MOCK_021` (đơn `be8e82214fcaada34c6b645f54e20737`).
- **Lời khách**: *"Order be8e82214fcaada34c6b645f54e20737 arrived 22 days late. I want compensation."*
- **Luồng agent & tool**:
  - `order-agent` gọi `get_order` (`ev_MOCK_EqO_ekwtJUqQveK3m4IsO39g0MIWsDEX`) và `get_order_items` (`ev_MOCK_HTwPWF1QZeo-8QXXGnYfCiAPtW97tSz_`).
  - `shipment-agent` gọi `get_shipment` (`ev_MOCK_n0_6QdKKe_-UKYEX0r1COM8vSsGJVlw9`), phát hiện ngày giao `order_delivered_customer_date` ở `order` khác ngày lịch với `delivered_at` ở `shipment`.
  - `policy-agent` gọi `get_policy(topic="data_sources")` (`ev_MOCK_TSCK0Zjdb64aEAhmX7teEajcbid6uHTR`) xác nhận nguồn `shipment` (carrier tracking) là chuẩn mực, ghi nhận `data_conflicts` (`field="delivered_at"`, `selected_source="shipment"`, `resolution_code="PREFER_CARRIER_TRACKING"`). Sau đó gọi `get_policy(topic="late_delivery")` (`ev_MOCK_BVVAroCMgFUZhyTAVNxAM1z55sHadX9X`) xác định seller bàn giao đúng hạn nên lỗi thuộc `carrier_loggi`.
- **Kết luận**: `primary_issue="late_delivery_logistics"`, `case_status="action_required"`, `confidence=0.95`, `recommended_refund_brl=14.1` (hoàn phí ship), `responsible_parties=[{"party_type": "logistics_provider", "party_id": "carrier_loggi"}]`.

### 3.3 Một case bạn làm sai hoặc không chắc

- **Case**: `L3A_MOCK_004` (đơn `cdcdab9c657011a188471120c6c6accf`).
- **Lời khách**: *"My order cdcdab9c657011a188471120c6c6accf was canceled and I still haven't received my refund."* (`received_at: 2017-09-24T20:50:12Z`).
- **Luồng agent & tool**: `order-agent` gọi `get_order` (`ev_MOCK_yBAGWFU7Z7v0VX80q2DGsal966zlaFGP`) và `get_order_items` (`ev_MOCK_EajYVccMbp0gZlcGg1QxtPhUWibK-yZM`); `payment-agent` gọi `get_payments` (`ev_MOCK_s-SVC2M-jdj_wZxv5OKo8TyaCItzR5Wj`); `refund-agent` gọi `get_refunds` (`ev_MOCK_lidMFpch6JSbSWSK8Qaz_v7DL0Tilm-x`) thấy có refund `rf_ae86a1be1a1e77d0` đang `pending` với `expected_by: 2017-10-02 20:50:12`; `policy-agent` gọi `get_policy(topic="refund_sla")` (`ev_MOCK_o0pkQKiRmFntIzbWNh3ypc3LteugNkzj`).
- **Điểm không chắc & cách sửa**: Ở bản đầu, hệ thống có thể nhầm case này thành `canceled_order_paid` nếu chỉ kiểm tra `order_status == "canceled"` và `total_captured > 0` mà không kiểm tra `get_refunds` trước. Ngoài ra, ở `claim_assessments`, việc gán `verdict="partially_supported"` (vì khách đúng là chưa nhận được tiền nhưng vẫn trong hạn SLA 15 ngày) có thể khác với cách hiểu `unsupported` nếu scorer chỉ xét việc có cần hành động hoàn tiền mới hay không. Cách khắc phục là luôn ưu tiên kiểm tra nhánh `refunds` trước nhánh `canceled_order_paid` và đối chiếu kỹ ngày `received_at <= expected_by`.

## 4. Giới hạn

Bài là **mô phỏng**. Với mỗi phần, nêu một hệ quả cụ thể cho kết luận của bạn:

| Phần mô phỏng | Hệ quả cho kết luận |
|---|---|
| Dữ liệu theo cấu trúc Olist, có tình huống được tiêm thêm | Các quy tắc phát hiện `duplicate_charge`, `refund_failed` hay xung đột nguồn hoạt động chính xác trên dữ liệu bổ sung có cấu trúc sạch, nhưng chưa phản ánh hết dữ liệu nhiễu hoặc hoàn tiền một phần phức tạp ngoài thực tế. |
| Lời khiếu nại sinh từ mẫu câu | Bộ phân loại ý định bằng từ khóa (`_classify_intent`) đạt độ phủ tốt trên tiếng Anh mẫu, nhưng sẽ dễ định tuyến thiếu agent nếu gặp ngôn ngữ tự nhiên đa dạng, tiếng Việt hoặc câu khiếu nại mơ hồ. |
| Gateway chạy local, lỗi tiêm ngẫu nhiên theo `--fault-rate` | Lỗi 503 phân bố độc lập giúp `RetryPolicy` che được tới `fault=0.05` (`0` fallback), nhưng ngoài thực tế lỗi thường xảy ra theo cụm (correlated outage) làm tỷ lệ fallback tăng cao hơn nhiều so với mô hình độc lập. |
| Chấm bằng scorer so với đáp án có sẵn | Kết luận được tối ưu theo đúng bộ 11 nhãn và quy tắc policy tĩnh; các hành động như `INFORM_REFUND_IN_PROGRESS` hay `ESCALATE_TO_MANUAL_REVIEW` chưa được kiểm chứng bởi nhân viên CSKH thực tế về mức độ hài lòng của khách hàng. |

## 5. Ghi nhận hỗ trợ

- **Tài liệu đã đọc**: `README.md`, `docs/GUIDE.md`, `docs/mock-server.md`, `docs/resilience.md`, `CHECKPOINTS.md`, `RUBRIC.md`, `contracts/schemas/l3a-output-v2.schema.json`, `contracts/scoring/scoring-policy-v2.json`.
- **Công cụ AI đã dùng**: Trợ lý lập trình AI hỗ trợ kiểm tra schema, cấu trúc code `src/student_agent/workflow.py`, chạy thí nghiệm và tổng hợp số liệu từ `results/runs.csv`.

## 6. Bonus (nếu làm)

Không thực hiện phần bonus.
