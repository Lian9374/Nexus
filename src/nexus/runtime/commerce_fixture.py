"""Deterministic offline planning against real Commerce HTTP results."""

import re

from nexus.core.messages import Role, TextBlock
from nexus.core.model import ModelRequest
from nexus.core.tools import ToolStatus
from nexus.core.wire import JsonObject
from nexus.runtime.demo import Script, calls_reply, feedback, text_reply


def commerce_http_plan(request: ModelRequest) -> Script:
    prompt = " ".join(
        b.text
        for m in request.messages
        if m.role is Role.USER and m.run_id == request.context.run_id
        for b in m.blocks
        if isinstance(b, TextBlock)
    )
    matched = re.search(r"\bORD-[A-Z0-9-]{1,64}\b", prompt)
    if matched is None:
        return text_reply("请提供需要调查的合成订单编号。")
    order_id = matched.group()
    results = feedback(request)
    if any(r.status is not ToolStatus.SUCCESS for r in results):
        return text_reply("无法取得授权的订单或证据，未执行退款。")
    by_name: dict[str | None, JsonObject] = {
        r.tool_name: r.model_dump(mode="json")["content"] for r in results
    }
    order: JsonObject = {"order_id": order_id}
    pending = [
        (name, name, args)
        for name, args in (
            ("query_order", order),
            ("query_return_request", order),
            ("get_return_policy", {**order, "sku": "headphones"}),
        )
        if name not in by_name
    ]
    if pending:
        return calls_reply(*pending)
    if "query_warehouse_receipt" not in by_name:
        returns = by_name["query_return_request"].get("returns")
        if isinstance(returns, list):
            match = next(
                (r for r in returns if isinstance(r, dict) and r.get("warehouse_receipt_id")), None
            )
            if match is not None:
                return calls_reply(
                    (
                        "receipt",
                        "query_warehouse_receipt",
                        {"receipt_id": str(match["warehouse_receipt_id"])},
                    )
                )
        return text_reply("没有仓库验收记录，未执行退款。")
    if "calculate_refund" not in by_name:
        return calls_reply(("quote", "calculate_refund", {**order, "sku": "headphones"}))
    quote = by_name["calculate_refund"]
    if quote.get("eligible") is not True:
        return text_reply(f"不满足模拟退款条件：{quote.get('reasons')}。未执行退款。")
    amount = quote.get("refund_amount_minor")
    if type(amount) is not int:
        return text_reply("退款报价缺少合法金额。未执行退款。")
    return text_reply(
        f"{order_id} 耳机已验收，政策 {quote.get('policy_version')}，"
        f"可申请退款 {quote.get('currency')} {amount // 100}.{amount % 100:02d}。尚未退款。"
    )
