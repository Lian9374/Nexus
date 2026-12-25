"""Unit tests for Section 14 Six-Level Prompt Priority Orchestration & Proactive Mode branch."""

from nexus.runtime.context import (
    PromptCompositionSpec,
    PromptPrioritySource,
    PromptRegistry,
)


def test_prompt_priority_hierarchy_override_to_default() -> None:
    reg = PromptRegistry()

    # 1. Override wins over EVERYTHING and skips Append
    r1 = reg.compose(
        PromptCompositionSpec(
            override_prompt="INTERNAL_SUMMARIZER_ONLY",
            coordinator_mode=True,
            coordinator_prompt="COORDINATOR",
            agent_prompt="AGENT_ROLE",
            custom_prompt="CUSTOM_USER",
            default_prompt="DEFAULT_CORE",
            append_prompts=("PROJECT_RULE",),
        )
    )
    assert r1.selected_base is PromptPrioritySource.OVERRIDE
    assert r1.effective_prompt == "INTERNAL_SUMMARIZER_ONLY"
    assert r1.applied_append_count == 0
    assert "PROJECT_RULE" not in r1.effective_prompt

    # 2. Coordinator wins when coordinator_mode=True (does not concatenate Agent/Custom/Default) + Append
    r2 = reg.compose(
        PromptCompositionSpec(
            coordinator_mode=True,
            coordinator_prompt="COORDINATOR_BASE",
            agent_prompt="AGENT_ROLE",
            custom_prompt="CUSTOM_USER",
            default_prompt="DEFAULT_CORE",
            append_prompts=("APPEND_A", "APPEND_B"),
        )
    )
    assert r2.selected_base is PromptPrioritySource.COORDINATOR
    assert r2.segments == ("COORDINATOR_BASE", "APPEND_A", "APPEND_B")
    assert "AGENT_ROLE" not in r2.effective_prompt
    assert "DEFAULT_CORE" not in r2.effective_prompt

    # 3. Agent beats Custom and Default + Append
    r3 = reg.compose(
        PromptCompositionSpec(
            coordinator_mode=False,
            coordinator_prompt="COORDINATOR_BASE",
            agent_prompt="FINANCE_SPECIALIST",
            custom_prompt="CUSTOM_USER",
            default_prompt="DEFAULT_CORE",
            append_prompts=("TENANT_RULE",),
        )
    )
    assert r3.selected_base is PromptPrioritySource.AGENT
    assert r3.segments == ("FINANCE_SPECIALIST", "TENANT_RULE")
    assert "CUSTOM_USER" not in r3.effective_prompt

    # 4. Custom beats Default + Append
    r4 = reg.compose(
        PromptCompositionSpec(
            custom_prompt="SDK_CUSTOM_BASE",
            default_prompt="DEFAULT_CORE",
            append_prompts=("EXTRA_CONSTRAINT",),
        )
    )
    assert r4.selected_base is PromptPrioritySource.CUSTOM
    assert r4.segments == ("SDK_CUSTOM_BASE", "EXTRA_CONSTRAINT")
    assert "DEFAULT_CORE" not in r4.effective_prompt

    # 5. Default fallback + Append
    r5 = reg.compose(
        PromptCompositionSpec(
            append_prompts=("DOMAIN_APPENDIX",),
        )
    )
    assert r5.selected_base is PromptPrioritySource.DEFAULT
    assert r5.applied_append_count == 1
    assert "DOMAIN_APPENDIX" in r5.effective_prompt


def test_proactive_mode_retains_default_and_appends_agent() -> None:
    reg = PromptRegistry()
    res = reg.compose(
        PromptCompositionSpec(
            proactive_mode=True,
            agent_prompt="PROACTIVE_WATCHER_ROLE",
            default_prompt="DEFAULT_CORE",
            append_prompts=("MONITOR_POLICY",),
        )
    )
    assert res.proactive_branch_used is True
    assert res.selected_base is PromptPrioritySource.DEFAULT
    assert res.segments == ("DEFAULT_CORE", "PROACTIVE_WATCHER_ROLE", "MONITOR_POLICY")
    assert res.applied_append_count == 2
