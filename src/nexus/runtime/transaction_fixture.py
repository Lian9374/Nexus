"""Small offline workflow driver for the ordinary Agent loop."""

from nexus.core.messages import Role, TextBlock
from nexus.core.model import ModelRequest
from nexus.core.tools import ToolStatus
from nexus.runtime.commerce_fixture import commerce_http_plan
from nexus.runtime.demo import Script, calls_reply, feedback, text_reply


def transaction_plan(request: ModelRequest) -> Script:
    prompt = " ".join(
        b.text
        for m in request.messages
        if m.role is Role.USER and m.run_id == request.context.run_id
        for b in m.blocks[:1]
        if isinstance(b, TextBlock)
    )
    command, _, target = prompt.strip().partition(" ")
    if command not in {"/propose", "/intent", "/execute", "/approval"}:
        return commerce_http_plan(request)
    results = feedback(request)
    if not results:
        if command == "/propose":
            return calls_reply(
                ("proposal", "create_refund_proposal", {"orderId": target, "sku": "headphones"})
            )
        if command == "/intent":
            return calls_reply(("intent", "create_refund_intent", {"proposal_id": target}))
        if command == "/approval":
            return calls_reply(("approval", "query_approval_status", {"approval_id": target}))
        return calls_reply(("execute", "execute_refund", {"intent_id": target}))
    result = results[-1]
    if result.status is not ToolStatus.SUCCESS:
        return text_reply("事务未确认成功，请查询可信业务记录。")
    row = result.content
    if command == "/propose":
        return text_reply(
            f"方案 {row.get('id')}，等待用户审批 {row.get('approval_id')}。尚未退款。"
        )
    if command == "/intent":
        return text_reply(f"授权意图 {row.get('id')} 已登记。尚未退款。")
    if command == "/approval":
        return text_reply(f"审批状态 {row.get('status')}。")
    if row.get("status") == "COMMITTED" and result.external_transaction_id:
        minor = row.get("amount_minor")
        if type(minor) is int:
            return text_reply(
                f"模拟退款成功，{row.get('currency')} {minor // 100}.{minor % 100:02d}，退款编号 {result.external_transaction_id}。"
            )
    return text_reply(f"退款未确认成功，状态 {row.get('status')}，原因 {row.get('error_code')}。")
