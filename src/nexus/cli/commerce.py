"""Trusted human commands and presentation for the synthetic Commerce agent."""

import os
import re
import sys
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

import httpx

from nexus.core.wire import JsonObject, parse_json
from nexus.integrations.commerce_agent import AGENT_ID
from nexus.persistence.sqlite import SQLiteStore

from .render import encode, safe

CASE_ID = re.compile(r"case-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
APPROVAL_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
INTENT_ID = re.compile(r"intent-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
COMMANDS = (
    "/cases · /case ID · /resume-case ID · /approvals · /approve ID · /reject ID · /revoke ID "
    "· /status [RUN] · /history · /usage RUN · /trace RUN · /cancel · /exit"
)


class Cases:
    def __init__(self, origin: str) -> None:
        url = urlsplit(origin)
        if (
            url.scheme != "http"
            or url.hostname != "127.0.0.1"
            or url.username is not None
            or url.path not in {"", "/"}
            or url.query
            or url.fragment
        ):
            raise ValueError("Commerce agent requires a loopback HTTP origin at 127.0.0.1")
        self.origin = origin.rstrip("/") + "/api/v1"
        self.client = httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=10)
        self.agent_token = os.environ.get("NEXUS_TRANSACTION_AGENT_TOKEN")
        self.human_token = os.environ.get("NEXUS_ALICE_TOKEN")

    async def request(
        self, path: str, body: JsonObject | None = None, *, human: bool = False
    ) -> JsonObject:
        token = self.human_token if human else self.agent_token
        if not token:
            raise ValueError(
                "Configure NEXUS_ALICE_TOKEN for human approval"
                if human
                else "Configure NEXUS_TRANSACTION_AGENT_TOKEN for Commerce"
            )
        try:
            response = await self.client.request(
                "GET" if body is None else "POST",
                self.origin + path,
                headers={"Authorization": "Bearer " + token},
                json=body,
            )
        except httpx.HTTPError:
            raise RuntimeError("COMMERCE_UNAVAILABLE") from None
        try:
            result = parse_json(response.content)
        except ValueError:
            raise RuntimeError("INVALID_COMMERCE_RESPONSE") from None
        if not isinstance(result, dict):
            raise RuntimeError("INVALID_COMMERCE_RESPONSE")
        if not response.is_success:
            code = result.get("code")
            raise RuntimeError(
                code
                if isinstance(code, str) and re.fullmatch("[A-Z_]{1,80}", code)
                else "COMMERCE_UNAVAILABLE"
            )
        return result

    async def get(self, identity: str) -> JsonObject:
        if not CASE_ID.fullmatch(identity):
            raise ValueError("提供有效的工单编号")
        return await self.request("/cases/" + identity)

    async def decide(self, approval: str, action: str) -> JsonObject:
        if not APPROVAL_ID.fullmatch(approval):
            raise ValueError("提供有效的审批编号")
        return await self.request(f"/approvals/{approval}/{action}", {}, human=True)


def show_case(case: JsonObject) -> None:
    minor = case.get("amount_minor")
    amount = f"{minor // 100}.{minor % 100:02d}" if type(minor) is int else "?"
    statuses = {
        "AWAITING_APPROVAL": "等待人工审批",
        "AUTHORIZED": "已授权",
        "EXECUTING": "执行中",
        "FINALIZATION_PENDING": "外部已确认，待本地结账",
        "REFUND_COMPLETED": "模拟退款已完成",
        "MANUAL_REVIEW_REQUIRED": "需要人工处理",
        "PROPOSAL_CHANGED": "方案已失效",
        "REJECTED": "已拒绝",
        "REVOKED": "授权已撤销",
        "EXPIRED": "已过期",
        "CANCELLED": "已取消",
        "FAILED": "执行失败",
    }
    status = str(case.get("status"))
    generated = f" 工单 {case.get('id')} · {statuses.get(status, status)} [{status}]"
    print(safe(generated))
    print(
        safe(
            f"订单 {case.get('order_id')} · {case.get('item_name')} · {amount} {case.get('currency')}"
            f" · 原因 {case.get('reason')} · 有效期 {case.get('expires_at')}"
        )
    )
    print(
        safe(
            f"方案 {case.get('proposal_id')} · 审批 {case.get('approval_id')}"
            f" · 支付状态 {case.get('effect_status') or '尚未执行'}"
        )
    )
    if status == "REFUND_COMPLETED":
        print(safe(f"沙箱退款编号 {case.get('external_refund_id')}"))
    print(
        "COMMERCE_CASE",
        encode(
            {
                key: case.get(key)
                for key in (
                    "id",
                    "order_id",
                    "item_id",
                    "status",
                    "approval_id",
                    "proposal_id",
                    "intent_id",
                    "effect_id",
                    "effect_status",
                    "external_refund_id",
                    "amount_minor",
                    "currency",
                )
            }
        ),
    )


async def repl(
    store: SQLiteStore,
    cases: Cases,
    session: str | None,
    converse: Callable[[str | None, str, JsonObject, bool], Awaitable[str]],
) -> int:
    if session:
        saved = store.get(store.tenant, session)
        if saved is None or not any(
            row.session_id == session and row.agent == AGENT_ID for row in store.sessions()
        ):
            raise ValueError("Commerce session unavailable")
    current: JsonObject = {}
    print(COMMANDS)
    while True:
        try:
            line = input(f"commerce[{session or 'new'}]> ").strip()
        except (KeyboardInterrupt, EOFError):
            print()
            return 0
        if not line:
            continue
        command, _, argument = line.partition(" ")
        argument = argument.strip()
        try:
            match command:
                case "/exit":
                    return 0
                case "/help":
                    print(COMMANDS)
                case "/cases" | "/approvals":
                    result = await cases.request("/cases")
                    rows = result.get("cases")
                    if isinstance(rows, list):
                        for row in rows:
                            if isinstance(row, dict) and (
                                command == "/cases" or row.get("status") == "AWAITING_APPROVAL"
                            ):
                                show_case(row)
                case "/case":
                    current = await cases.get(argument)
                    show_case(current)
                case "/resume-case":
                    current = await cases.get(argument)
                    if current.get("status") == "AUTHORIZED":
                        session = await converse(session, "", current, True)
                    current = await cases.get(argument)
                    show_case(current)
                case "/approve" | "/reject" | "/revoke":
                    result = await cases.decide(argument, command[1:])
                    print(
                        "HUMAN_APPROVAL",
                        encode({"id": result.get("id"), "status": result.get("status")}),
                    )
                    if current.get("approval_id") == argument:
                        current = await cases.get(str(current["id"]))
                        show_case(current)
                case "/status" if not argument and current:
                    current = await cases.get(str(current["id"]))
                    show_case(current)
                case "/status" | "/usage":
                    summary = store.inspect(argument)
                    print(encode(summary))
                case "/trace":
                    for event in store.for_run(argument):
                        print(event.model_dump_json())
                case "/history" if session:
                    history = store.get(store.tenant, session)
                    if history:
                        print(history.model_dump_json())
                case "/cancel":
                    current = {}
                    print("已退出当前工单视图。执行中的运行可按 Ctrl+C。")
                case _ if line.startswith("/"):
                    print(COMMANDS)
                case _:
                    if current:
                        current = await cases.get(str(current["id"]))
                    session = await converse(session, line, current, False)
        except (ValueError, KeyError, RuntimeError) as error:
            print(safe(str(error)), file=sys.stderr)
