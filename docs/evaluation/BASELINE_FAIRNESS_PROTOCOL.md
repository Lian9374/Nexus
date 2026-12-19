# Baseline Fairness Protocol (P6.1)

## 1. Fair Comparison Tracks

- **Track A (Harness-only)**: All baselines share the same authoritative business services; compares Agent Runtime, Context, Skills, and Delegation.
- **Track B (End-to-end Reliability)**: All baselines share the same isolated Payment/Inventory/Fulfillment/Order providers and fault injections; each implements its own recovery strategy.

## 2. Baseline Inventory & Honest Environment Status

| ID | Description | Status in Current Offline Env |
|---|---|---|
| `B0` | Deterministic Rule & State-Machine Baseline | `PASS` (runnable) |
| `B1` | Raw Tool Calling Baseline (fresh key per retry, no capability recovery) | `PASS` (offline deterministic); `LIVE_LLM: BLOCKED` |
| `B2` | Checkpointed Graph Framework Baseline | `PARTIAL` (`adapted-local-graph`; external `langgraph` NOT installed) |
| `B3` | Durable Execution Framework Baseline | `PARTIAL` (`adapted-local-durable`; external `temporalio`/`restate` NOT installed) |
| `B4` | Nexus Full (+ P6.2 ablation switches: `no_business_identity`, `no_capability_recovery`) | `PASS` (runnable) |

*Honesty note*: In Pilot verification, properly configured `B3` also achieved `0.0` duplicate effects on standard idempotent flows; Nexus's differentiated value must be validated fairly in P6.2 across cross-tool replanning, Saga compensation, and live LLMs rather than assumed a priori.
