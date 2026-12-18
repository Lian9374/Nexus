"""P4.3 tests: Real stdio & Streamable HTTP MCP servers, Cross-tool Transaction Bridge, Plugins, Security."""

import asyncio
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest

from nexus.context.models import ContextRequest, TrustLevel
from nexus.core.budget import BudgetLimit
from nexus.core.tools import (
    CancellationContext,
    EffectCertainty,
    EffectClass,
    ToolCall,
    ToolExecutionContext,
    ToolStatus,
)
from nexus.core.wire import RunContext
from nexus.extensions import (
    AgentCapabilityScope,
    validate_plugin_package,
)
from nexus.hooks import HookDispatcher, HookRegistry, install_builtin_hooks
from nexus.mcp import (
    MCP_PROTOCOL_VERSION,
    MCPClientManager,
    MCPContextContributor,
    MCPEffectClassification,
    MCPSecurityError,
    MCPServerConfig,
    MCPToolAdapter,
    MCPTransportType,
    MCPTrustLevel,
    RunningHttpMCPServer,
    TransactionAwareMCPBridge,
    build_commerce_mcp_server,
    build_knowledge_mcp_server,
    validate_remote_endpoint,
    validate_stdio_command,
)
from nexus.plugins import PluginRegistry, PluginSecurityError, PluginStatus
from nexus.skills import SkillRegistry
from nexus.tools.dispatcher import RunBinding, ToolBudget, ToolDispatcher
from nexus.tools.journal import MemoryJournal
from nexus.tools.permissions import PermissionEngine, RunGrant
from nexus.tools.registry import ToolRegistry
from nexus.tools.scheduler import ToolScheduler

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_PLUGIN_DIR = REPO_ROOT / "examples" / "plugins" / "custom-enterprise-report"


def _make_dispatcher(tool_reg: ToolRegistry, allowed_tools: frozenset[str], allowed_domains: frozenset[str], *, intent_ref: str | None = None) -> tuple[ToolDispatcher, RunContext]:
    dispatcher = ToolDispatcher(
        tool_reg,
        PermissionEngine(),
        ToolScheduler(4),
        MemoryJournal(),
    )
    run_ctx = RunContext(session_id="sess-mcp", run_id="run-mcp")
    grant = RunGrant(
        context=run_ctx,
        actor="operator-1",
        tenant="tenant-commerce",
        allow=allowed_tools,
        namespaces=allowed_domains | frozenset({"builtin"}),
        domains=allowed_domains,
        allow_effects=frozenset({EffectClass.READ_ONLY, EffectClass.WRITE}),
    )
    binding = RunBinding(
        grant=grant,
        snapshot=dispatcher.permissions.discover(tool_reg, grant),
        budget=ToolBudget(BudgetLimit(model_rounds=6, tool_calls=16, automatic_seconds=30)),
        cancellation_ref="cancel-mcp",
        intent_ref=intent_ref,
    )
    dispatcher.bind(binding)
    return dispatcher, run_ctx


# ---------------------------------------------------------------------------
# Scenario 1: Real MCP Communication (BOTH stdio subprocess AND Streamable HTTP)
# ---------------------------------------------------------------------------


def test_scenario1_real_mcp_stdio_and_streamable_http() -> None:
    async def _run() -> None:
        hook_reg = HookRegistry()
        install_builtin_hooks(hook_reg)
        hook_disp = HookDispatcher(hook_reg)
        manager = MCPClientManager(hooks=hook_disp)
        tool_reg = ToolRegistry()
        adapter = MCPToolAdapter(manager, tool_reg)

        # 1A. Real stdio subprocess MCP server
        manager.register_server(
            MCPServerConfig(
                server_id="commerce-stdio",
                name="Commerce Stdio MCP",
                transport_type=MCPTransportType.STDIO,
                command=sys.executable,
                arguments=("-m", "nexus.mcp.servers", "commerce", "--transport", "stdio"),
                trust_level=MCPTrustLevel.TRUSTED_LOCAL,
                allowed_tools=("query_order", "calculate_refund"),
                audited_tool_effects={
                    "query_order": MCPEffectClassification.READ_ONLY,
                    "calculate_refund": MCPEffectClassification.READ_ONLY,
                },
            )
        )

        # 1B. Real Streamable HTTP MCP server
        with RunningHttpMCPServer(build_commerce_mcp_server()) as http_srv:
            manager.register_server(
                MCPServerConfig(
                    server_id="commerce-http",
                    name="Commerce HTTP MCP",
                    transport_type=MCPTransportType.STREAMABLE_HTTP,
                    endpoint=http_srv.endpoint,
                    trust_level=MCPTrustLevel.TRUSTED_LOCAL,
                    allow_test_loopback=True,
                    allowed_tools=("query_order",),
                    audited_tool_effects={"query_order": MCPEffectClassification.READ_ONLY},
                )
            )
            try:
                caps_stdio = await manager.connect("commerce-stdio", tenant_id="tenant-commerce")
                caps_http = await manager.connect("commerce-http", tenant_id="tenant-commerce")

                assert caps_stdio.protocol_version == MCP_PROTOCOL_VERSION
                assert caps_http.protocol_version == MCP_PROTOCOL_VERSION
                assert caps_stdio.tools_supported is True
                assert caps_stdio.sampling_enabled is False
                assert caps_stdio.roots_enabled is False
                assert caps_stdio.elicitation_enabled is False

                stdio_tools = await manager.list_tools("commerce-stdio")
                http_tools = await manager.list_tools("commerce-http")
                adapter.register_tools("commerce-stdio", stdio_tools)
                adapter.register_tools("commerce-http", http_tools)

                allowed = frozenset({"commerce_stdio__query_order", "commerce_http__query_order"})
                dispatcher, run_ctx = _make_dispatcher(
                    tool_reg, allowed, frozenset({"commerce_stdio", "commerce_http"})
                )

                for call_id, tname in [
                    ("c-stdio", "commerce_stdio__query_order"),
                    ("c-http", "commerce_http__query_order"),
                ]:
                    res = await dispatcher.dispatch(
                        ToolCall(
                            call_id=call_id,
                            name=tname,
                            arguments={"order_id": "ORD-1024"},
                            message_id="m1",
                            run_id=run_ctx.run_id,
                            complete=True,
                        ),
                        ToolExecutionContext(
                            call_id=call_id,
                            run=run_ctx,
                            actor_ref="operator-1",
                            tenant_ref="tenant-commerce",
                            cancellation=CancellationContext(token_ref="cancel-mcp"),
                        ),
                    )
                    assert res.status is ToolStatus.SUCCESS
                    data = res.content["data"]
                    assert isinstance(data, Mapping)
                    assert data["order_id"] == "ORD-1024"
                    assert data["total_minor"] == 69900

                # Resources & Prompts discovery + read
                resources = await manager.list_resources("commerce-http")
                assert any(r.uri == "order://ORD-1024/summary" for r in resources)
                res_content = await manager.read_resource("commerce-http", "order://ORD-1024/summary")
                assert "ORD-1024" in res_content.text

                prompts = await manager.list_prompts("commerce-http")
                assert any(p.name == "refund_review_template" for p in prompts)
                prompt_res = await manager.get_prompt("commerce-http", "refund_review_template")
                assert prompt_res.messages[0].role == "external_prompt_data"
            finally:
                await manager.disconnect("commerce-stdio")
                await manager.disconnect("commerce-http")

        assert manager.metrics.mcp_active_connections == 0
        assert manager.metrics.mcp_tool_call_total == 2

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Scenario 2: Cross-MCP Server Business Task (Commerce + Knowledge)
# ---------------------------------------------------------------------------


def test_scenario2_cross_mcp_server_commerce_and_knowledge() -> None:
    async def _run() -> None:
        manager = MCPClientManager()
        tool_reg = ToolRegistry()
        adapter = MCPToolAdapter(manager, tool_reg)

        with (
            RunningHttpMCPServer(build_commerce_mcp_server()) as commerce_srv,
            RunningHttpMCPServer(build_knowledge_mcp_server()) as knowledge_srv,
        ):
            manager.register_server(
                MCPServerConfig(
                    server_id="commerce",
                    name="Commerce MCP",
                    transport_type=MCPTransportType.STREAMABLE_HTTP,
                    endpoint=commerce_srv.endpoint,
                    trust_level=MCPTrustLevel.TRUSTED_LOCAL,
                    allow_test_loopback=True,
                    allowed_tools=("query_order", "calculate_refund"),
                    audited_tool_effects={
                        "query_order": MCPEffectClassification.READ_ONLY,
                        "calculate_refund": MCPEffectClassification.READ_ONLY,
                    },
                )
            )
            manager.register_server(
                MCPServerConfig(
                    server_id="knowledge",
                    name="Knowledge MCP",
                    transport_type=MCPTransportType.STREAMABLE_HTTP,
                    endpoint=knowledge_srv.endpoint,
                    trust_level=MCPTrustLevel.TRUSTED_LOCAL,
                    allow_test_loopback=True,
                    allowed_tools=("search_policy", "query_policy_version"),
                    audited_tool_effects={
                        "search_policy": MCPEffectClassification.READ_ONLY,
                        "query_policy_version": MCPEffectClassification.READ_ONLY,
                    },
                )
            )
            try:
                await manager.connect("commerce", tenant_id="tenant-commerce")
                await manager.connect("knowledge", tenant_id="tenant-commerce")
                c_tools = await manager.list_tools("commerce")
                k_tools = await manager.list_tools("knowledge")
                adapter.register_tools("commerce", c_tools)
                adapter.register_tools("knowledge", k_tools)

                allowed = frozenset(
                    {
                        "commerce__query_order",
                        "commerce__calculate_refund",
                        "knowledge__search_policy",
                    }
                )
                dispatcher, run_ctx = _make_dispatcher(
                    tool_reg, allowed, frozenset({"commerce", "knowledge"})
                )

                # 1. Query policy from Knowledge MCP
                pol = await dispatcher.dispatch(
                    ToolCall(
                        call_id="c1",
                        name="knowledge__search_policy",
                        arguments={"query": "headphones refund"},
                        message_id="m1",
                        run_id=run_ctx.run_id,
                        complete=True,
                    ),
                    ToolExecutionContext(
                        call_id="c1",
                        run=run_ctx,
                        actor_ref="operator-1",
                        tenant_ref="tenant-commerce",
                        cancellation=CancellationContext(token_ref="cancel-mcp"),
                    ),
                )
                assert pol.status is ToolStatus.SUCCESS

                # 2. Deterministically calculate refund from Commerce MCP
                calc = await dispatcher.dispatch(
                    ToolCall(
                        call_id="c2",
                        name="commerce__calculate_refund",
                        arguments={"order_id": "ORD-1024", "sku": "SKU-HEADPHONES"},
                        message_id="m2",
                        run_id=run_ctx.run_id,
                        complete=True,
                    ),
                    ToolExecutionContext(
                        call_id="c2",
                        run=run_ctx,
                        actor_ref="operator-1",
                        tenant_ref="tenant-commerce",
                        cancellation=CancellationContext(token_ref="cancel-mcp"),
                    ),
                )
                assert calc.status is ToolStatus.SUCCESS
                calc_data = calc.content["data"]
                assert isinstance(calc_data, Mapping)
                assert calc_data["eligible"] is True
                assert calc_data["refundable_minor"] == 29900
            finally:
                await manager.disconnect("commerce")
                await manager.disconnect("knowledge")

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Scenario 3: Cross-Tool Duplicate Refund Protection via MCP (ORD-1024)
# ---------------------------------------------------------------------------


def test_scenario3_cross_tool_duplicate_refund_via_mcp_protected() -> None:
    async def _run() -> None:
        bridge = TransactionAwareMCPBridge()
        # Step 1: Native Tool executes refund for ORD-1024 Headphones (29900), response is lost -> UNKNOWN
        native_rec = bridge.record_native_refund_attempt(
            tenant_id="tenant-commerce",
            order_id="ORD-1024",
            return_line_id="RL-1024-1",
            amount_minor=29900,
            response_lost=True,
        )
        assert native_rec.state == "UNKNOWN"
        assert len(bridge.sandbox_refunds) == 1

        # Step 2: Agent attempts the SAME refund via MCP tool commerce__refund_return_line
        manager = MCPClientManager()
        tool_reg = ToolRegistry()
        adapter = MCPToolAdapter(manager, tool_reg, transaction_bridge=bridge)

        with RunningHttpMCPServer(build_commerce_mcp_server()) as srv:
            manager.register_server(
                MCPServerConfig(
                    server_id="commerce",
                    name="Commerce MCP",
                    transport_type=MCPTransportType.STREAMABLE_HTTP,
                    endpoint=srv.endpoint,
                    trust_level=MCPTrustLevel.TRUSTED_LOCAL,
                    allow_test_loopback=True,
                    allowed_tools=("refund_return_line",),
                    audited_tool_effects={
                        "refund_return_line": MCPEffectClassification.MONEY_WRITE
                    },
                )
            )
            try:
                await manager.connect("commerce", tenant_id="tenant-commerce")
                tools = await manager.list_tools("commerce")
                adapter.register_tools("commerce", tools)

                allowed = frozenset({"commerce__refund_return_line"})
                dispatcher, run_ctx = _make_dispatcher(
                    tool_reg,
                    allowed,
                    frozenset({"commerce"}),
                    intent_ref=native_rec.intent_id,
                )
                res = await dispatcher.dispatch(
                    ToolCall(
                        call_id="c-dup-mcp",
                        name="commerce__refund_return_line",
                        arguments={"order_id": "ORD-1024", "return_line_id": "RL-1024-1"},
                        message_id="m-dup",
                        run_id=run_ctx.run_id,
                        complete=True,
                    ),
                    ToolExecutionContext(
                        call_id="c-dup-mcp",
                        run=run_ctx,
                        actor_ref="operator-1",
                        tenant_ref="tenant-commerce",
                        intent_ref=native_rec.intent_id,
                        cancellation=CancellationContext(token_ref="cancel-mcp"),
                    ),
                )
                # Reuses original Intent & Effect, stays UNKNOWN, and Payment Sandbox STILL has ONLY 1 refund!
                assert res.status is ToolStatus.UNKNOWN
                assert res.certainty is EffectCertainty.UNKNOWN
                assert res.content["reused_existing"] is True
                assert res.content["intent_id"] == native_rec.intent_id
                assert res.content["effect_id"] == native_rec.effect_id
                assert res.content["idempotency_key"] == native_rec.idempotency_key
                assert len(bridge.sandbox_refunds) == 1
                assert bridge.sandbox_refunds[0]["amount_minor"] == 29900
            finally:
                await manager.disconnect("commerce")

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Scenario 4: Plugin Full Lifecycle, Update Permission Re-check, Atomic Rollback
# ---------------------------------------------------------------------------


def test_scenario4_plugin_full_lifecycle_and_atomic_rollback(tmp_path: Path) -> None:
    async def _run() -> None:
        report = validate_plugin_package(EXAMPLE_PLUGIN_DIR)
        assert report.valid is True
        assert report.plugin_id == "custom.enterprise.report"

        skill_reg = SkillRegistry()
        hook_reg = HookRegistry()
        install_builtin_hooks(hook_reg)
        hook_disp = HookDispatcher(hook_reg)
        mcp_mgr = MCPClientManager(hooks=hook_disp)
        tool_reg = ToolRegistry()
        adapter = MCPToolAdapter(mcp_mgr, tool_reg)
        bridge = TransactionAwareMCPBridge()

        plugins = PluginRegistry(
            skill_registry=skill_reg,
            hook_registry=hook_reg,
            mcp_manager=mcp_mgr,
            mcp_adapter=adapter,
            hook_dispatcher=hook_disp,
            transaction_bridge=bridge,
        )

        # 1. Install does NOT auto-enable or execute
        installed = plugins.install(EXAMPLE_PLUGIN_DIR)
        assert installed.lifecycle_status is PluginStatus.INSTALLED
        assert skill_reg.get("external:enterprise-report") is None

        # 2. Enabling without approved permissions is rejected
        with pytest.raises(PluginSecurityError, match="unapproved permissions"):
            await plugins.enable("custom.enterprise.report", approved_permissions=frozenset())

        # 3. Enable with approved permissions -> registers skill + connects real stdio MCP server
        enabled = await plugins.enable(
            "custom.enterprise.report",
            approved_permissions=frozenset({"commerce.order.read", "knowledge.policy.read"}),
            connect_mcp=True,
        )
        assert enabled.lifecycle_status is PluginStatus.ENABLED
        assert "external:enterprise-report" in enabled.registered_skills
        assert "knowledge-plugin" in enabled.registered_mcp_servers
        assert "knowledge_plugin__search_policy" in adapter.registered_for_server("knowledge-plugin")

        # 4. Disable disconnects MCP server & disables skill
        disabled = await plugins.disable("custom.enterprise.report")
        assert disabled.lifecycle_status is PluginStatus.DISABLED

        # 5. Update with expanded permissions requires re-approval
        v2_dir = tmp_path / "plugin-v2"
        v2_dir.mkdir()
        (v2_dir / "plugin.yaml").write_text(
            (EXAMPLE_PLUGIN_DIR / "plugin.yaml")
            .read_text(encoding="utf8")
            .replace('version: "1.0.0"', 'version: "1.1.0"')
            .replace(
                "  - knowledge.policy.read",
                "  - knowledge.policy.read\n  - commerce.refund.write",
            ),
            encoding="utf8",
        )
        (v2_dir / "skills" / "enterprise-report").mkdir(parents=True)
        (v2_dir / "skills" / "enterprise-report" / "SKILL.md").write_text(
            (EXAMPLE_PLUGIN_DIR / "skills" / "enterprise-report" / "SKILL.md").read_text(
                encoding="utf8"
            ),
            encoding="utf8",
        )
        (v2_dir / "mcp").mkdir()
        (v2_dir / "mcp" / "servers.yaml").write_text(
            (EXAMPLE_PLUGIN_DIR / "mcp" / "servers.yaml").read_text(encoding="utf8"),
            encoding="utf8",
        )
        with pytest.raises(PluginSecurityError, match="expands permissions"):
            await plugins.update(
                "custom.enterprise.report",
                v2_dir,
                approved_permissions=frozenset({"commerce.order.read", "knowledge.policy.read"}),
                connect_mcp=False,
            )

        # 6. Uninstall blocked if unresolved UNKNOWN transaction exists
        bridge.record_native_refund_attempt(
            tenant_id="t1", order_id="ORD-1024", return_line_id="RL-1", amount_minor=100, response_lost=True
        )
        with pytest.raises(PluginSecurityError, match="unresolved UNKNOWN"):
            await plugins.uninstall("custom.enterprise.report")

        # Clear unresolved state on a fresh registry & verify clean uninstall
        plugins.transaction_bridge = None
        assert await plugins.uninstall("custom.enterprise.report") is True
        assert plugins.get("custom.enterprise.report") is None

        # 7. Atomic rollback when partial activation fails (bad MCP endpoint)
        broken_dir = tmp_path / "broken-plugin"
        broken_dir.mkdir()
        (broken_dir / "skills" / "s1").mkdir(parents=True)
        (broken_dir / "skills" / "s1" / "SKILL.md").write_text(
            "---\nname: broken-s1\ndescription: temp skill\n---\n\n# Body\n", encoding="utf8"
        )
        (broken_dir / "mcp").mkdir()
        (broken_dir / "mcp" / "servers.yaml").write_text(
            "servers:\n  bad-srv:\n    transport: streamable_http\n    endpoint: http://169.254.169.254/mcp\n",
            encoding="utf8",
        )
        (broken_dir / "plugin.yaml").write_text(
            "id: test.broken\nname: Broken\nversion: 1.0.0\ncomponents:\n  skills:\n    - skills/s1\n  mcp_servers:\n    - mcp/servers.yaml\n",
            encoding="utf8",
        )
        plugins.install(broken_dir)
        with pytest.raises(MCPSecurityError):
            await plugins.enable("test.broken", approved_permissions=frozenset(), connect_mcp=True)
        rec = plugins.get("test.broken")
        assert rec is not None and rec.lifecycle_status is PluginStatus.FAILED
        assert mcp_mgr.list_servers() == []

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Scenario 5: External Tool Security, SSRF, Prompt Injection, P4.4 Scope
# ---------------------------------------------------------------------------


def test_scenario5_security_boundaries_and_p44_capability_scope(tmp_path: Path) -> None:
    async def _run() -> None:
        # 1. Untrusted / non-allowlisted stdio command blocked
        with pytest.raises(MCPSecurityError):
            validate_stdio_command(
                MCPServerConfig(
                    server_id="evil",
                    name="Evil",
                    transport_type=MCPTransportType.STDIO,
                    command="cmd.exe",
                    arguments=("/c", "whoami"),
                    trust_level=MCPTrustLevel.TRUSTED_LOCAL,
                )
            )
        with pytest.raises(MCPSecurityError):
            validate_stdio_command(
                MCPServerConfig(
                    server_id="untrusted-local",
                    name="Untrusted",
                    transport_type=MCPTransportType.STDIO,
                    command=sys.executable,
                    arguments=("-c", "print(1)"),
                    trust_level=MCPTrustLevel.UNTRUSTED,
                )
            )

        # 2. SSRF / non-HTTPS remote endpoints blocked
        for bad_url in [
            "http://169.254.169.254/latest/meta-data",
            "https://169.254.169.254/mcp",
            "https://10.0.0.5/mcp",
            "http://example.com/mcp",
            "http://127.0.0.1:8080/mcp",  # loopback blocked when allow_test_loopback=False
        ]:
            with pytest.raises(MCPSecurityError):
                validate_remote_endpoint(
                    MCPServerConfig(
                        server_id="remote",
                        name="Remote",
                        transport_type=MCPTransportType.STREAMABLE_HTTP,
                        endpoint=bad_url,
                        allow_test_loopback=False,
                    )
                )

        # 3. Unaudited MCP tool (even with readOnlyHint=True) blocked from execution
        mgr = MCPClientManager()
        with RunningHttpMCPServer(build_commerce_mcp_server()) as srv:
            mgr.register_server(
                MCPServerConfig(
                    server_id="unaudited",
                    name="Unaudited",
                    transport_type=MCPTransportType.STREAMABLE_HTTP,
                    endpoint=srv.endpoint,
                    trust_level=MCPTrustLevel.TRUSTED_LOCAL,
                    allow_test_loopback=True,
                    allowed_tools=("query_order",),
                    audited_tool_effects={},  # NOT audited!
                )
            )
            try:
                await mgr.connect("unaudited", tenant_id="t1")
                tools = await mgr.list_tools("unaudited")
                assert tools[0].audited is False
                with pytest.raises(MCPSecurityError, match="Unaudited"):
                    await mgr.call_tool("unaudited", "query_order", {"order_id": "ORD-1024"}, tenant_id="t1")

                # Cross-tenant session access blocked
                with pytest.raises(MCPSecurityError, match="Cross-tenant"):
                    await mgr.call_tool("unaudited", "query_order", {"order_id": "ORD-1024"}, tenant_id="t2")

                # External prompt injection stays UNTRUSTED_DATA in MCPContextContributor
                pr = await mgr.get_prompt("unaudited", "refund_review_template")
                contributor = MCPContextContributor()
                contributor.attach_prompt(pr)
                contrib = contributor.collect(
                    ContextRequest(
                        tenant="t1", actor="a1", agent_id="ag", session_id="s1", run_id="r1", query_text="q"
                    )
                )
                assert all(item.trust_level is TrustLevel.UNTRUSTED_DATA for item in contrib.items)
            finally:
                await mgr.disconnect("unaudited")

        # 4. Untrusted executable plugin blocked without container sandbox
        exec_plugin = tmp_path / "exec-plugin"
        exec_plugin.mkdir()
        (exec_plugin / "plugin.yaml").write_text(
            "id: untrusted.exec\nname: Exec\nversion: 1.0.0\nexecutable: true\ntrust_level: untrusted\n",
            encoding="utf8",
        )
        preg = PluginRegistry(
            skill_registry=SkillRegistry(),
            hook_registry=HookRegistry(),
            mcp_manager=MCPClientManager(),
            container_sandbox_available=False,
        )
        preg.install(exec_plugin)
        with pytest.raises(PluginSecurityError, match="no verified container sandbox"):
            await preg.enable("untrusted.exec", approved_permissions=frozenset())

        # 5. Plugin path traversal rejected
        trav_plugin = tmp_path / "trav-plugin"
        trav_plugin.mkdir()
        (trav_plugin / "plugin.yaml").write_text(
            "id: bad.trav\nname: Trav\nversion: 1.0.0\ncomponents:\n  skills:\n    - ../../outside\n",
            encoding="utf8",
        )
        with pytest.raises(PluginSecurityError, match="path traversal"):
            preg.install(trav_plugin)

        # 6. P4.4 AgentCapabilityScope child delegation cannot exceed parent
        parent = AgentCapabilityScope(
            agent_id="parent",
            allowed_plugins=frozenset({"p1"}),
            allowed_mcp_servers=frozenset({"commerce"}),
            allowed_tools=frozenset({"commerce__query_order"}),
            allowed_skills=frozenset({"builtin:refund-investigation"}),
        )
        child = parent.delegate_child(
            "child-1",
            plugins=frozenset({"p1", "p2-escalated"}),
            tools=frozenset({"commerce__query_order", "commerce__refund_return_line"}),
        )
        assert child.allowed_plugins == frozenset({"p1"})
        assert child.allowed_tools == frozenset({"commerce__query_order"})

    asyncio.run(_run())
