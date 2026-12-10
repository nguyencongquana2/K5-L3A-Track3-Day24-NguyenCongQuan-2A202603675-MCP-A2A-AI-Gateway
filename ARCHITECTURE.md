# Architecture Record · Day 24 · Track 3

Tài liệu thiết kế hệ thống multi-agent điều tra khiếu nại thương mại điện tử dựa trên `src/student_agent/workflow.py`.

## 1. System overview

Luồng xử lý từ đầu vào đến đầu ra:

```text
inputs/<case_id>.json
   │
   ▼
Coordinator (phân tích ý định khiếu nại bằng rule, điều phối tuần tự theo bằng chứng)
   ├──► Order/Item Agent ──► ResilientGateway ──► MCP: get_order, get_order_items
   ├──► Payment Agent    ──► ResilientGateway ──► MCP: get_payments
   ├──► Refund Agent     ──► ResilientGateway ──► MCP: get_refunds
   ├──► Shipment Agent   ──► ResilientGateway ──► MCP: get_shipment
   └──► Policy Agent     ──► ResilientGateway ──► MCP: get_policy(topic)
   │
   ▼
Verifier (kiểm bất biến trước khi chốt)
   │
   ├──► outputs/<case_id>.json (schema day24-l3a-output-v2)
   └──► traces/<case_id>.jsonl (schema day24-trace-event-v1)
```

Mọi dữ liệu nghiệp vụ đều đi qua `ResilientGateway` tới MCP Evidence Gateway (`day24 mock-server`); không có agent nào đọc trực tiếp `world.json` hay `audit.jsonl`.

## 2. Agent ownership

| Actor | Input | Trách nhiệm | Output/handoff |
| --- | --- | --- | --- |
| Coordinator | `case` (`case_id`, `referenced_order_ids`, `customer_message`, `received_at`) | Phân tích ý định khiếu nại (`_classify_intent`), giao việc qua `task_assigned`, tổng hợp kết quả từ các specialist, phát hiện xung đột nguồn, chuyển nháp cho `verifier`. | Giao việc (`task_assigned`), nhận `handoff`, xuất JSON cuối sau khi `verifier` duyệt. |
| Order/Item | `case_id`, `order_id` | Gọi `get_order` và `get_order_items`; kiểm tra đơn có tồn tại (`found=true/false`), trích xuất `order_status`, danh sách item, `seller_ids`, tổng tiền hàng (`price`) và phí ship (`freight_value`). | `handoff` với `ORDER_FOUND`, `ORDER_NOT_FOUND` hoặc `NO_ORDER_ID`. |
| Payment | `case_id`, `order_id`, tổng tiền đơn | Gọi `get_payments`; lọc các giao dịch `captured`, tính `total_captured`, phát hiện `duplicate_capture` (cùng `authorization_id` và `payment_value`), `payment_mismatch` (thu thừa) hoặc `valid_split_payment`. | `handoff` với `PAYMENTS_CHECKED`. |
| Shipment | `case_id`, `order_id`, `shipping_limit_date` | Gọi `get_shipment`; kiểm tra giao hàng, trích xuất `shipment_id`, `carrier_id`, `handed_to_carrier_at`, `delivered_at`, `estimated_delivery_date`. | `handoff` với `SHIPMENT_CHECKED` hoặc `SHIPMENT_NOT_FOUND`. |
| Refund | `case_id`, `order_id` | Gọi `get_refunds`; kiểm tra danh sách hoàn tiền (`pending` hoặc `failed`), `amount`, `expected_by`. | `handoff` với `REFUNDS_CHECKED`. |
| Policy | `case_id`, `topic` (`refund`, `refund_sla`, `payments`, `late_delivery`, `data_sources`) | Gọi `get_policy(topic)` tương ứng với nhánh nghiệp vụ hoặc xung đột nguồn; áp dụng quy tắc tính hoàn tiền, bên chịu trách nhiệm và nguồn dữ liệu ưu tiên. | `policy_decided` + `handoff` (`POLICY_APPLIED` / `DATA_SOURCE_RESOLVED`). |
| Verifier | Bản nháp output, `consumed_refs` | Không gọi MCP tool. Kiểm tra các bất biến về tổng tiền hoàn, trạng thái/hành động, quyền sở hữu `evidence_refs`, giới hạn `confidence`; hạ cấp về `insufficient_evidence` nếu vi phạm. | `verification_completed` (`PASS` hoặc `DOWNGRADE_*`). |

Phân quyền chặt theo miền: mỗi specialist chỉ gọi tool thuộc miền của mình; `coordinator` và `verifier` không gọi MCP tool.

## 3. Giao tiếp giữa các agent

- **Message envelope & correlation**: Mọi bước giao việc và trả kết quả đều gắn `case_id` và được ghi vào `TraceWriter` dưới dạng sự kiện có cấu trúc (`task_assigned`, `tool_result_consumed`, `handoff`, `policy_decided`, `verification_completed`).
- **Điều kiện handoff**:
  - `order-agent` trả `ORDER_NOT_FOUND` hoặc `NO_ORDER_ID` -> Coordinator dừng điều tra chuyên sâu và chuyển sang nhánh `insufficient_evidence`.
  - `order-agent` trả `ORDER_FOUND` -> Coordinator chỉ kích hoạt các specialist liên quan đến `intents` và `order_status` (tránh gọi tool dư thừa).
  - Sau khi `policy-agent` áp luật xong, Coordinator gửi toàn bộ bản nháp cho `verifier`.
- **Tránh vòng lặp & timeout**: Luồng thực thi là DAG một chiều (`Coordinator -> Specialists -> Policy -> Verifier`), không có vòng lặp gọi lại giữa các specialist. Mỗi lời gọi MCP chịu giới hạn `call_timeout = 60s` và `max_attempts = 3` trong `ResilientGateway`. Không ghi prompt hay chain-of-thought vào trace.

## 4. Evidence lifecycle

1. **Xác thực MCP response**: `EvidenceGateway.call` kiểm tra mọi phản hồi từ server theo schema `mcp-evidence-response-v1` (`Contracts.validate_evidence`).
2. **Lưu và theo dõi `evidence_ref`**: Khi một agent nhận kết quả từ `gateway.call()`, hàm `consume(agent, tool, evidence)` ghi nhận `evidence_ref` vào `used_refs` (theo thứ tự xuất hiện, khử trùng, tối đa 30 ref) và `consumed_refs`, đồng thời phát sự kiện `tool_result_consumed` với `tool_name` và `evidence_refs`.
3. **Liên kết output**: Mọi ref trong `output["evidence_refs"]` và `claim_assessments[].evidence_refs` đều lấy từ `used_refs` của chính case đó; bằng chứng vắng mặt (`found=false`) vẫn được giữ và trích dẫn cho `insufficient_evidence`.
4. **Cách ly giữa các case**: `idempotency_key` bao gồm `case_id`, và CLI gọi `gateway.forget_case(case_id)` sau mỗi case nên evidence không bao giờ bị tái sử dụng chéo case.

## 5. Failure policy

| Failure | Retry? | Fallback | Trace event/code |
| --- | --- | --- | --- |
| MCP timeout / 5xx / 429 | Có: tối đa 3 lần, exponential backoff + jitter, `call_timeout` 60s (`resilience.py`) | Hết lần retry thì `GatewayError(transient)`, CLI ghi `insufficient_evidence` (`fallback.py`) | `verification_completed`, `FALLBACK_TRANSIENT` |
| Not found | Không: cache âm theo idempotency key (`GatewayError(not_found)`); riêng `data.found=false` là response hợp lệ | Với `data.found=false`, `order-agent` kết luận `insufficient_evidence` và trích dẫn chính ref đó | `handoff` (`ORDER_NOT_FOUND`), `verification_completed` (`PASS`) |
| Response sai evidence contract | Không | Fallback, không dùng dữ liệu đó | `verification_completed`, `FALLBACK_INVALID_RESPONSE` |
| LLM lỗi / timeout / JSON hỏng | Failover qua provider kế tiếp, circuit breaker (`llm_gateway.py`) | Hệ thống dùng bộ luật rule-based (`_classify_intent`), không phụ thuộc LLM | Không trace prompt |
| Source conflict | Không | Gọi `get_policy(topic="data_sources")`, chọn `shipment` làm nguồn chuẩn cho `delivered_at`, ghi vào `data_conflicts` | `policy_decided` (`PREFER_SHIPMENT_DELIVERY_DATE`), `handoff` (`DATA_SOURCE_RESOLVED`) |
| Invalid specialist result | Không | `_verify_and_finalize` phát hiện vi phạm bất biến và hạ cấp toàn bộ output về `insufficient_evidence` (`needs_investigation`, confidence `0.25`, hoàn `0.0`) | `verification_completed` (`DOWNGRADE_*`) |

Kiểm thử offline: `day24 simulate` và `pytest -q` (xem `docs/resilience.md`).

## 6. Verification invariants

Trước khi finalize, `_verify_and_finalize` kiểm tra các bất biến sau:

1. **Schema & Bounds**: `confidence` nằm trong `[0.0, 1.0]`, làm tròn 2 chữ số; output tuân thủ `l3a-output-v2.schema.json` (được `day24 validate` kiểm lại).
2. **Money Totals**: Tổng `amount_brl` trong `financial_resolution.refund_lines` phải khớp `recommended_refund_brl` (sai số `<= 0.01`).
3. **Status / Action Consistency**: `case_status == "no_action"` thì `recommended_refund_brl == 0`; `case_status == "action_required"` thì `resolution_actions` không được rỗng.
4. **Evidence Ownership & Claim Linkage**: Mọi `evidence_ref` trong `output["evidence_refs"]` phải nằm trong `consumed_refs` (được agent thực sự tiêu thụ và ghi `tool_result_consumed` trong chính case hiện tại).
5. **Entity Scope**: `affected_entities` chỉ lấy từ dữ liệu trả về bởi các MCP tool của case hiện tại (ví dụ `unavailable_order_paid` khi `items=[]` thì `seller_ids=[]`).
6. **Insufficient Evidence Guard**: Khi `primary_issue == "insufficient_evidence"`, `confidence <= 0.3`, `recommended_refund_brl == 0.0`, `refund_lines == []`.

## 7. Reproducibility

- **Chế độ suy luận**: Rule-based thuần túy (`LLM_PROVIDER=` rỗng trong `.env`), không có tính ngẫu nhiên trong `workflow.py`.
- **Phiên bản & phụ thuộc**: Python 3.14.3 (yêu cầu `>=3.11`), các gói cài từ `pyproject.toml` (`pip install -e ".[dev]"`).
- **Cấu hình Gateway**: `RetryPolicy(max_attempts=3, base_delay=0.5, max_delay=8.0, jitter=0.25, call_timeout=60.0)`, thực thi tuần tự từng case qua CLI `day24 run`.
- **Lệnh tái lập kết quả**:
  - `pytest -q`
  - `day24 mock-server` (terminal 1, `fault_rate=0.0`)
  - `day24 run --note "final"` && `day24 validate`
  - `day24 package` && `day24 verify --mssv 2A202603675`
