"""Scripted fixture for CLI acceptance; the live provider supplies its own plan."""

import re

from nexus.core.messages import Role, TextBlock
from nexus.core.model import ModelRequest
from nexus.core.tools import ToolStatus
from nexus.runtime.commerce_fixture import commerce_http_plan
from nexus.runtime.demo import Script, calls_reply, feedback, text_reply
from nexus.runtime.transaction_fixture import transaction_plan


def commerce_agent_plan(request: ModelRequest) -> Script:
    user_text = " ".join(
        block.text
        for message in request.messages
        if message.role is Role.USER and message.run_id == request.context.run_id
        for block in message.blocks[:1]
        if isinstance(block, TextBlock)
    )
    results = feedback(request)
    tools = {tool.name for tool in request.tools}
    if user_text.startswith("/execute ") and "execute_refund" in tools:
        return transaction_plan(request)
    order = re.search(r"\bORD-[A-Z0-9-]{1,64}\b", user_text)
    if order is None:
        if not results:
            return calls_reply(("orders", "list_customer_orders", {}))
        return text_reply("有多张合成订单，请先确认要办理的订单编号。")
    for row in results:
        if row.tool_name == "create_refund_proposal":
            if row.status is ToolStatus.SUCCESS:
                return text_reply("方案已保存。请通过独立审批入口确认。尚未退款。")
            return text_reply("当前无法生成退款方案，请查看业务状态。尚未退款。")
    if (
        "create_refund_proposal" in tools
        and "办理退款" in user_text
        and any(
            row.tool_name == "calculate_refund"
            and row.status is ToolStatus.SUCCESS
            and row.content.get("eligible") is True
            for row in results
        )
    ):
        return calls_reply(
            ("proposal", "create_refund_proposal", {"orderId": order.group(), "sku": "headphones"})
        )
    return commerce_http_plan(request)
