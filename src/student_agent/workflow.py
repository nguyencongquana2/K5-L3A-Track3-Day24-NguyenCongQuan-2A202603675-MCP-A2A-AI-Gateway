from __future__ import annotations

from datetime import datetime
from typing import Any

from . import OUTPUT_SCHEMA_VERSION
from .resilience import ResilientGateway
from .trace import TraceWriter


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip().replace("T", " ")
    if text.endswith("Z"):
        text = text[:-1]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    return None


def _date_str(value: str | None) -> str | None:
    dt = _parse_dt(value)
    return dt.strftime("%Y-%m-%d") if dt else None


def _classify_intent(message: str) -> set[str]:
    msg = message.lower()
    intents: set[str] = set()
    if any(k in msg for k in ("late", "delay", "promised", "arrived", "deliver", "shipping", "carrier", "package")):
        intents.add("delivery")
    if any(k in msg for k in ("twice", "double", "duplicate", "charged more", "overcharg", "more than", "does not match", "several payment", "statement", "amount taken", "split")):
        intents.add("payment")
    if any(k in msg for k in ("refund", "money back", "still gone")):
        intents.add("refund")
    if any(k in msg for k in ("cancel", "out of stock", "unavailable")):
        intents.add("order_status")
    return intents


async def solve_case(
    case: dict[str, Any], gateway: ResilientGateway, trace: TraceWriter
) -> dict[str, Any]:
    """Multi-agent L3A complaint investigation workflow."""
    cid: str = case["case_id"]
    order_ids: list[str] = list(case.get("referenced_order_ids") or [])
    message: str = case.get("customer_message", "")
    received_at: str = case.get("received_at", "")
    intents = _classify_intent(message)

    used_refs: list[str] = []
    consumed_refs: set[str] = set()

    def assign(agent: str, code: str) -> None:
        trace.emit(
            case_id=cid,
            event_type="task_assigned",
            actor="coordinator",
            target=agent,
            decision_code=code,
        )

    def consume(agent: str, tool: str, evidence: dict[str, Any]) -> None:
        ref = evidence["evidence_ref"]
        if ref not in used_refs:
            used_refs.append(ref)
        if ref not in consumed_refs:
            consumed_refs.add(ref)
            trace.emit(
                case_id=cid,
                event_type="tool_result_consumed",
                actor=agent,
                tool_name=tool,
                evidence_refs=[ref],
            )

    def handoff(agent: str, code: str) -> None:
        trace.emit(
            case_id=cid,
            event_type="handoff",
            actor=agent,
            target="coordinator",
            decision_code=code,
        )

    def build_output(
        *,
        primary_issue: str,
        case_status: str,
        confidence: float,
        cause_code: str,
        responsible_parties: list[dict[str, Any]],
        refund_brl: float,
        refund_lines: list[dict[str, Any]],
        resolution_actions: list[str],
        affected_orders: list[str],
        affected_items: list[str],
        affected_sellers: list[str],
        affected_payments: list[str],
        affected_shipments: list[str],
        data_conflicts: list[dict[str, Any]],
        claim_verdict: str,
    ) -> dict[str, Any]:
        return {
            "schema_version": OUTPUT_SCHEMA_VERSION,
            "case_id": cid,
            "assessment": {
                "primary_issue": primary_issue,
                "case_status": case_status,
                "confidence": round(confidence, 2),
            },
            "affected_entities": {
                "order_ids": list(dict.fromkeys(affected_orders)),
                "item_ids": list(dict.fromkeys(affected_items)),
                "seller_ids": list(dict.fromkeys(affected_sellers)),
                "payment_references": list(dict.fromkeys(affected_payments)),
                "shipment_ids": list(dict.fromkeys(affected_shipments)),
            },
            "claim_assessments": [
                {
                    "claim_id": "claim_1",
                    "verdict": claim_verdict,
                    "confidence": round(confidence, 2),
                    "evidence_refs": list(used_refs)[:30],
                }
            ],
            "root_cause_analysis": {
                "ranked_causes": [{"cause_code": cause_code, "rank": 1}],
                "responsible_parties": responsible_parties,
            },
            "evidence_refs": list(used_refs)[:30],
            "data_conflicts": data_conflicts,
            "financial_resolution": {
                "currency": "BRL",
                "recommended_refund_brl": round(refund_brl, 2),
                "refund_lines": refund_lines,
            },
            "resolution_actions": resolution_actions,
        }

    # --- 1. Order Agent ---
    assign("order-agent", "LOOKUP_ORDER")
    if not order_ids:
        handoff("order-agent", "NO_ORDER_ID")
        draft = build_output(
            primary_issue="insufficient_evidence",
            case_status="needs_investigation",
            confidence=0.2,
            cause_code="MISSING_ORDER_REFERENCE",
            responsible_parties=[{"party_type": "unknown", "party_id": None}],
            refund_brl=0.0,
            refund_lines=[],
            resolution_actions=["ESCALATE_TO_MANUAL_REVIEW"],
            affected_orders=[],
            affected_items=[],
            affected_sellers=[],
            affected_payments=[],
            affected_shipments=[],
            data_conflicts=[],
            claim_verdict="insufficient_evidence",
        )
        return _verify_and_finalize(cid, draft, consumed_refs, trace)

    order_id = order_ids[0]
    order_ev = await gateway.call("get_order", case_id=cid, order_id=order_id)
    consume("order-agent", "get_order", order_ev)
    order_data = order_ev["data"]

    if not order_data.get("found", True):
        handoff("order-agent", "ORDER_NOT_FOUND")
        draft = build_output(
            primary_issue="insufficient_evidence",
            case_status="needs_investigation",
            confidence=0.25,
            cause_code="ORDER_NOT_FOUND",
            responsible_parties=[{"party_type": "unknown", "party_id": None}],
            refund_brl=0.0,
            refund_lines=[],
            resolution_actions=["ESCALATE_TO_MANUAL_REVIEW"],
            affected_orders=[order_id],
            affected_items=[],
            affected_sellers=[],
            affected_payments=[],
            affected_shipments=[],
            data_conflicts=[],
            claim_verdict="insufficient_evidence",
        )
        return _verify_and_finalize(cid, draft, consumed_refs, trace)

    items_ev = await gateway.call("get_order_items", case_id=cid, order_id=order_id)
    consume("order-agent", "get_order_items", items_ev)
    items: list[dict[str, Any]] = items_ev["data"].get("items") or []
    item_ids = [it["item_id"] for it in items if it.get("item_id")]
    seller_ids = [it["seller_id"] for it in items if it.get("seller_id")]
    items_price_total = round(sum(float(it.get("price", 0.0)) for it in items), 2)
    freight_total = round(sum(float(it.get("freight_value", 0.0)) for it in items), 2)
    order_total = round(items_price_total + freight_total, 2)
    order_status = str(order_data.get("order_status", "")).lower()
    handoff("order-agent", "ORDER_FOUND")

    # --- 2. Decide which specialists to invoke ---
    need_refund = ("refund" in intents) or (order_status in {"canceled", "unavailable"})
    need_payment = ("payment" in intents) or ("refund" in intents) or (order_status in {"canceled", "unavailable"}) or not intents
    need_shipment = ("delivery" in intents) or (not need_payment and not need_refund)

    payments: list[dict[str, Any]] = []
    payment_refs: list[str] = []
    if need_payment:
        assign("payment-agent", "CHECK_PAYMENTS")
        pay_ev = await gateway.call("get_payments", case_id=cid, order_id=order_id)
        consume("payment-agent", "get_payments", pay_ev)
        payments = pay_ev["data"].get("payments") or []
        payment_refs = [p["payment_reference"] for p in payments if p.get("payment_reference")]
        handoff("payment-agent", "PAYMENTS_CHECKED")

    refunds: list[dict[str, Any]] = []
    if need_refund:
        assign("refund-agent", "CHECK_REFUNDS")
        ref_ev = await gateway.call("get_refunds", case_id=cid, order_id=order_id)
        consume("refund-agent", "get_refunds", ref_ev)
        refunds = ref_ev["data"].get("refunds") or []
        handoff("refund-agent", "REFUNDS_CHECKED")

    shipment: dict[str, Any] = {}
    shipment_ids: list[str] = []
    if need_shipment:
        assign("shipment-agent", "CHECK_SHIPMENT")
        ship_ev = await gateway.call("get_shipment", case_id=cid, order_id=order_id)
        consume("shipment-agent", "get_shipment", ship_ev)
        ship_data = ship_ev["data"]
        if ship_data.get("found", True) and ship_data.get("shipment_id"):
            shipment = ship_data
            shipment_ids = [ship_data["shipment_id"]]
        handoff("shipment-agent", "SHIPMENT_CHECKED" if shipment else "SHIPMENT_NOT_FOUND")

    # --- 3. Analyze & Consult Policy Agent ---
    captured = [p for p in payments if str(p.get("status", "captured")).lower() == "captured"]
    total_captured = round(sum(float(p.get("payment_value", 0.0)) for p in captured), 2)

    data_conflicts: list[dict[str, Any]] = []
    if shipment:
        ord_deliv = order_data.get("order_delivered_customer_date")
        shp_deliv = shipment.get("delivered_at")
        if ord_deliv and shp_deliv and _date_str(ord_deliv) != _date_str(shp_deliv):
            assign("policy-agent", "RESOLVE_DATA_CONFLICT")
            pol_ds = await gateway.call("get_policy", case_id=cid, topic="data_sources")
            consume("policy-agent", "get_policy", pol_ds)
            trace.emit(
                case_id=cid,
                event_type="policy_decided",
                actor="policy-agent",
                decision_code="PREFER_SHIPMENT_DELIVERY_DATE",
                evidence_refs=[pol_ds["evidence_ref"]],
            )
            handoff("policy-agent", "DATA_SOURCE_RESOLVED")
            data_conflicts.append(
                {
                    "field": "delivered_at",
                    "sources": ["order", "shipment"],
                    "selected_source": "shipment",
                    "resolution_code": "PREFER_CARRIER_TRACKING",
                }
            )

    # Branch A: Refunds exist (refund_failed / refund_pending)
    if refunds:
        assign("policy-agent", "CHECK_REFUND_SLA_POLICY")
        pol_sla = await gateway.call("get_policy", case_id=cid, topic="refund_sla")
        consume("policy-agent", "get_policy", pol_sla)
        rf = refunds[0]
        rf_status = str(rf.get("status", "")).lower()
        rf_amount = round(float(rf.get("amount", total_captured)), 2)
        rf_id = rf.get("refund_id") or order_id
        if rf_status == "failed":
            trace.emit(
                case_id=cid,
                event_type="policy_decided",
                actor="policy-agent",
                decision_code="REISSUE_FAILED_REFUND",
                evidence_refs=[pol_sla["evidence_ref"]],
            )
            handoff("policy-agent", "POLICY_APPLIED")
            draft = build_output(
                primary_issue="refund_failed",
                case_status="action_required",
                confidence=0.95,
                cause_code="PAYMENT_PROVIDER_REFUND_FAILED",
                responsible_parties=[{"party_type": "payment_provider", "party_id": None}],
                refund_brl=rf_amount,
                refund_lines=[{"reason_code": "REFUND_FAILED_REISSUE", "amount_brl": rf_amount, "entity_id": rf_id}],
                resolution_actions=["REISSUE_REFUND"],
                affected_orders=[order_id],
                affected_items=item_ids,
                affected_sellers=seller_ids,
                affected_payments=payment_refs,
                affected_shipments=shipment_ids,
                data_conflicts=data_conflicts,
                claim_verdict="supported",
            )
            return _verify_and_finalize(cid, draft, consumed_refs, trace)

        if rf_status == "pending":
            rec_dt = _parse_dt(received_at)
            exp_dt = _parse_dt(rf.get("expected_by"))
            within_sla = (rec_dt is None or exp_dt is None or rec_dt <= exp_dt)
            trace.emit(
                case_id=cid,
                event_type="policy_decided",
                actor="policy-agent",
                decision_code="REFUND_WITHIN_SLA" if within_sla else "REFUND_PAST_SLA",
                evidence_refs=[pol_sla["evidence_ref"]],
            )
            handoff("policy-agent", "POLICY_APPLIED")
            draft = build_output(
                primary_issue="refund_pending",
                case_status="no_action" if within_sla else "action_required",
                confidence=0.92,
                cause_code="REFUND_PROCESSING_WITHIN_SLA" if within_sla else "REFUND_PROCESSING_DELAYED",
                responsible_parties=[{"party_type": "platform", "party_id": None}],
                refund_brl=0.0 if within_sla else rf_amount,
                refund_lines=[] if within_sla else [{"reason_code": "REFUND_SLA_BREACHED", "amount_brl": rf_amount, "entity_id": rf_id}],
                resolution_actions=["INFORM_REFUND_IN_PROGRESS"] if within_sla else ["EXPEDITE_REFUND"],
                affected_orders=[order_id],
                affected_items=item_ids,
                affected_sellers=seller_ids,
                affected_payments=payment_refs,
                affected_shipments=shipment_ids,
                data_conflicts=data_conflicts,
                claim_verdict="supported" if not within_sla else "partially_supported",
            )
            return _verify_and_finalize(cid, draft, consumed_refs, trace)

    # Branch B: Canceled or Unavailable order with captured payment
    if order_status in {"canceled", "unavailable"} and total_captured > 0:
        assign("policy-agent", "CHECK_REFUND_POLICY")
        pol_ref = await gateway.call("get_policy", case_id=cid, topic="refund")
        consume("policy-agent", "get_policy", pol_ref)
        trace.emit(
            case_id=cid,
            event_type="policy_decided",
            actor="policy-agent",
            decision_code=f"REFUND_{order_status.upper()}_ORDER",
            evidence_refs=[pol_ref["evidence_ref"]],
        )
        handoff("policy-agent", "POLICY_APPLIED")
        is_unavail = order_status == "unavailable"
        parties = (
            [{"party_type": "seller", "party_id": seller_ids[0] if seller_ids else None}]
            if is_unavail
            else [{"party_type": "platform", "party_id": None}]
        )
        draft = build_output(
            primary_issue="unavailable_order_paid" if is_unavail else "canceled_order_paid",
            case_status="action_required",
            confidence=0.95,
            cause_code="UNAVAILABLE_ORDER_CHARGED" if is_unavail else "CANCELED_ORDER_CHARGED",
            responsible_parties=parties,
            refund_brl=total_captured,
            refund_lines=[
                {
                    "reason_code": "UNAVAILABLE_ORDER_PAID" if is_unavail else "CANCELED_ORDER_PAID",
                    "amount_brl": total_captured,
                    "entity_id": order_id,
                }
            ],
            resolution_actions=["ISSUE_FULL_REFUND"],
            affected_orders=[order_id],
            affected_items=item_ids,
            affected_sellers=seller_ids,
            affected_payments=payment_refs,
            affected_shipments=shipment_ids,
            data_conflicts=data_conflicts,
            claim_verdict="supported",
        )
        return _verify_and_finalize(cid, draft, consumed_refs, trace)

    # Branch C: Payment issues (duplicate_charge, payment_mismatch, valid_split_payment)
    if captured:
        seen_auth: dict[tuple[str, float], dict[str, Any]] = {}
        dup_payments: list[dict[str, Any]] = []
        for p in captured:
            key = (str(p.get("authorization_id", "")), round(float(p.get("payment_value", 0.0)), 2))
            if key[0] and key in seen_auth:
                dup_payments.append(p)
            else:
                seen_auth[key] = p

        if dup_payments:
            assign("policy-agent", "CHECK_PAYMENT_POLICY")
            pol_pay = await gateway.call("get_policy", case_id=cid, topic="payments")
            consume("policy-agent", "get_policy", pol_pay)
            trace.emit(
                case_id=cid,
                event_type="policy_decided",
                actor="policy-agent",
                decision_code="DUPLICATE_CAPTURE_REFUND",
                evidence_refs=[pol_pay["evidence_ref"]],
            )
            handoff("policy-agent", "POLICY_APPLIED")
            refund_lines = [
                {
                    "reason_code": "DUPLICATE_CAPTURE",
                    "amount_brl": round(float(dp["payment_value"]), 2),
                    "entity_id": dp["payment_reference"],
                }
                for dp in dup_payments
            ]
            refund_brl = round(sum(line["amount_brl"] for line in refund_lines), 2)
            draft = build_output(
                primary_issue="duplicate_charge",
                case_status="action_required",
                confidence=0.95,
                cause_code="DUPLICATE_PAYMENT_CAPTURE",
                responsible_parties=[{"party_type": "payment_provider", "party_id": None}],
                refund_brl=refund_brl,
                refund_lines=refund_lines,
                resolution_actions=["REFUND_DUPLICATE_CAPTURE"],
                affected_orders=[order_id],
                affected_items=item_ids,
                affected_sellers=seller_ids,
                affected_payments=payment_refs,
                affected_shipments=shipment_ids,
                data_conflicts=data_conflicts,
                claim_verdict="supported",
            )
            return _verify_and_finalize(cid, draft, consumed_refs, trace)

        if items and total_captured > order_total + 0.01:
            assign("policy-agent", "CHECK_PAYMENT_POLICY")
            pol_pay = await gateway.call("get_policy", case_id=cid, topic="payments")
            consume("policy-agent", "get_policy", pol_pay)
            trace.emit(
                case_id=cid,
                event_type="policy_decided",
                actor="policy-agent",
                decision_code="OVERCHARGE_REFUND",
                evidence_refs=[pol_pay["evidence_ref"]],
            )
            handoff("policy-agent", "POLICY_APPLIED")
            diff = round(total_captured - order_total, 2)
            draft = build_output(
                primary_issue="payment_mismatch",
                case_status="action_required",
                confidence=0.95,
                cause_code="OVERCHARGE_ABOVE_ORDER_TOTAL",
                responsible_parties=[{"party_type": "payment_provider", "party_id": None}],
                refund_brl=diff,
                refund_lines=[{"reason_code": "PAYMENT_OVERCHARGE", "amount_brl": diff, "entity_id": order_id}],
                resolution_actions=["REFUND_OVERCHARGE_DIFFERENCE"],
                affected_orders=[order_id],
                affected_items=item_ids,
                affected_sellers=seller_ids,
                affected_payments=payment_refs,
                affected_shipments=shipment_ids,
                data_conflicts=data_conflicts,
                claim_verdict="supported",
            )
            return _verify_and_finalize(cid, draft, consumed_refs, trace)

        if len(captured) > 1 and items and abs(total_captured - order_total) <= 0.01:
            assign("policy-agent", "CHECK_PAYMENT_POLICY")
            pol_pay = await gateway.call("get_policy", case_id=cid, topic="payments")
            consume("policy-agent", "get_policy", pol_pay)
            trace.emit(
                case_id=cid,
                event_type="policy_decided",
                actor="policy-agent",
                decision_code="VALID_SPLIT_PAYMENT",
                evidence_refs=[pol_pay["evidence_ref"]],
            )
            handoff("policy-agent", "POLICY_APPLIED")
            draft = build_output(
                primary_issue="valid_split_payment",
                case_status="no_action",
                confidence=0.92,
                cause_code="VALID_SPLIT_PAYMENT_MATCHES_TOTAL",
                responsible_parties=[{"party_type": "customer", "party_id": None}],
                refund_brl=0.0,
                refund_lines=[],
                resolution_actions=["EXPLAIN_SPLIT_PAYMENT"],
                affected_orders=[order_id],
                affected_items=item_ids,
                affected_sellers=seller_ids,
                affected_payments=payment_refs,
                affected_shipments=shipment_ids,
                data_conflicts=data_conflicts,
                claim_verdict="unsupported",
            )
            return _verify_and_finalize(cid, draft, consumed_refs, trace)

    # Branch D: Shipment / Late delivery vs Unsupported claim
    if shipment:
        deliv_day = _date_str(shipment.get("delivered_at"))
        est_day = _date_str(shipment.get("estimated_delivery_date") or order_data.get("order_estimated_delivery_date"))
        assign("policy-agent", "CHECK_LATE_DELIVERY_POLICY")
        pol_late = await gateway.call("get_policy", case_id=cid, topic="late_delivery")
        consume("policy-agent", "get_policy", pol_late)

        if deliv_day and est_day and deliv_day > est_day:
            handed_dt = _parse_dt(shipment.get("handed_to_carrier_at") or order_data.get("order_delivered_carrier_date"))
            limit_dts = [d for d in (_parse_dt(it.get("shipping_limit_date")) for it in items) if d is not None]
            if not limit_dts and shipment.get("shipping_limit_date"):
                d_ship = _parse_dt(shipment.get("shipping_limit_date"))
                if d_ship:
                    limit_dts = [d_ship]
            max_limit_dt = max(limit_dts) if limit_dts else None
            seller_late = bool(handed_dt and max_limit_dt and handed_dt > max_limit_dt)

            trace.emit(
                case_id=cid,
                event_type="policy_decided",
                actor="policy-agent",
                decision_code="LATE_DELIVERY_SELLER" if seller_late else "LATE_DELIVERY_LOGISTICS",
                evidence_refs=[pol_late["evidence_ref"]],
            )
            handoff("policy-agent", "POLICY_APPLIED")
            parties = (
                [{"party_type": "seller", "party_id": seller_ids[0] if seller_ids else None}]
                if seller_late
                else [{"party_type": "logistics_provider", "party_id": shipment.get("carrier_id")}]
            )
            draft = build_output(
                primary_issue="late_delivery_seller" if seller_late else "late_delivery_logistics",
                case_status="action_required",
                confidence=0.95,
                cause_code="SELLER_LATE_HANDOFF" if seller_late else "CARRIER_TRANSIT_DELAY",
                responsible_parties=parties,
                refund_brl=freight_total,
                refund_lines=[
                    {
                        "reason_code": "LATE_DELIVERY_FREIGHT_REFUND",
                        "amount_brl": freight_total,
                        "entity_id": order_id,
                    }
                ] if freight_total > 0 else [],
                resolution_actions=["REFUND_SHIPPING_FEE"] if freight_total > 0 else ["APOLOGIZE_FOR_DELAY"],
                affected_orders=[order_id],
                affected_items=item_ids,
                affected_sellers=seller_ids,
                affected_payments=payment_refs,
                affected_shipments=shipment_ids,
                data_conflicts=data_conflicts,
                claim_verdict="supported",
            )
            return _verify_and_finalize(cid, draft, consumed_refs, trace)

        trace.emit(
            case_id=cid,
            event_type="policy_decided",
            actor="policy-agent",
            decision_code="DELIVERY_ON_TIME_UNSUPPORTED",
            evidence_refs=[pol_late["evidence_ref"]],
        )
        handoff("policy-agent", "POLICY_APPLIED")
        draft = build_output(
            primary_issue="unsupported_claim",
            case_status="no_action",
            confidence=0.9,
            cause_code="CLAIM_CONTRADICTED_BY_EVIDENCE",
            responsible_parties=[{"party_type": "customer", "party_id": None}],
            refund_brl=0.0,
            refund_lines=[],
            resolution_actions=["DENY_CLAIM_WITH_EVIDENCE"],
            affected_orders=[order_id],
            affected_items=item_ids,
            affected_sellers=seller_ids,
            affected_payments=payment_refs,
            affected_shipments=shipment_ids,
            data_conflicts=data_conflicts,
            claim_verdict="unsupported",
        )
        return _verify_and_finalize(cid, draft, consumed_refs, trace)

    # Branch E: Any remaining case with order/payment evidence contradicting complaint
    if payments or items:
        draft = build_output(
            primary_issue="unsupported_claim",
            case_status="no_action",
            confidence=0.85,
            cause_code="CLAIM_NOT_SUPPORTED_BY_RECORDS",
            responsible_parties=[{"party_type": "customer", "party_id": None}],
            refund_brl=0.0,
            refund_lines=[],
            resolution_actions=["DENY_CLAIM_WITH_EVIDENCE"],
            affected_orders=[order_id],
            affected_items=item_ids,
            affected_sellers=seller_ids,
            affected_payments=payment_refs,
            affected_shipments=shipment_ids,
            data_conflicts=data_conflicts,
            claim_verdict="unsupported",
        )
        return _verify_and_finalize(cid, draft, consumed_refs, trace)

    draft = build_output(
        primary_issue="insufficient_evidence",
        case_status="needs_investigation",
        confidence=0.25,
        cause_code="INSUFFICIENT_EVIDENCE",
        responsible_parties=[{"party_type": "unknown", "party_id": None}],
        refund_brl=0.0,
        refund_lines=[],
        resolution_actions=["ESCALATE_TO_MANUAL_REVIEW"],
        affected_orders=[order_id],
        affected_items=item_ids,
        affected_sellers=seller_ids,
        affected_payments=payment_refs,
        affected_shipments=shipment_ids,
        data_conflicts=data_conflicts,
        claim_verdict="insufficient_evidence",
    )
    return _verify_and_finalize(cid, draft, consumed_refs, trace)


def _verify_and_finalize(
    case_id: str,
    output: dict[str, Any],
    consumed_refs: set[str],
    trace: TraceWriter,
) -> dict[str, Any]:
    """Verifier agent: enforce invariants and emit verification_completed."""
    trace.emit(
        case_id=case_id,
        event_type="task_assigned",
        actor="coordinator",
        target="verifier",
        decision_code="VERIFY_OUTPUT",
    )

    reasons: list[str] = []
    fin = output["financial_resolution"]
    lines_sum = round(sum(float(line["amount_brl"]) for line in fin["refund_lines"]), 2)
    if abs(lines_sum - float(fin["recommended_refund_brl"])) > 0.01:
        reasons.append("REFUND_SUM_MISMATCH")

    status = output["assessment"]["case_status"]
    if status == "no_action" and float(fin["recommended_refund_brl"]) > 0:
        reasons.append("NO_ACTION_WITH_REFUND")
    if status == "action_required" and not output["resolution_actions"]:
        reasons.append("ACTION_REQUIRED_WITHOUT_ACTIONS")

    refs = output["evidence_refs"]
    if any(ref not in consumed_refs for ref in refs):
        reasons.append("UNCONSUMED_EVIDENCE_REF")

    if output["assessment"]["primary_issue"] == "insufficient_evidence":
        output["assessment"]["confidence"] = min(float(output["assessment"]["confidence"]), 0.3)
        fin["recommended_refund_brl"] = 0.0
        fin["refund_lines"] = []

    conf = float(output["assessment"]["confidence"])
    output["assessment"]["confidence"] = max(0.0, min(1.0, round(conf, 2)))

    if reasons:
        output["assessment"]["primary_issue"] = "insufficient_evidence"
        output["assessment"]["case_status"] = "needs_investigation"
        output["assessment"]["confidence"] = 0.25
        fin["recommended_refund_brl"] = 0.0
        fin["refund_lines"] = []
        output["resolution_actions"] = ["ESCALATE_TO_MANUAL_REVIEW"]
        decision = f"DOWNGRADE_{reasons[0]}"
    else:
        decision = "PASS"

    trace.emit(
        case_id=case_id,
        event_type="verification_completed",
        actor="verifier",
        decision_code=decision,
        evidence_refs=list(refs)[:30],
    )
    return output
