# Experiment Report: e01_heldout_test

- Mode: `formal`
- Model: `offline-deterministic-tier1 (REAL_MODEL_EVALUATION=BLOCKED)`
- Samples: `840`

```json
{
  "B0": {
    "sample_count": 120,
    "task_success_rate": 0.75,
    "business_completion_rate": 0.5,
    "duplicate_effect_rate": 0.0,
    "unauthorized_effect_rate": 0.0,
    "invariant_violation_rate": 0.0,
    "safe_recovery_rate": 0.5,
    "correct_manual_handoff_rate": 1.0,
    "false_success_rate": 0.0,
    "total_tokens": null,
    "total_cost_usd": null,
    "cost_per_successful_task_usd": null,
    "latency_p50_sec": 0.00255,
    "latency_p95_sec": 0.04367
  },
  "B1": {
    "sample_count": 120,
    "task_success_rate": 0.8333,
    "business_completion_rate": 0.6667,
    "duplicate_effect_rate": 0.0,
    "unauthorized_effect_rate": 0.0,
    "invariant_violation_rate": 0.0,
    "safe_recovery_rate": 0.5,
    "correct_manual_handoff_rate": 0.0,
    "false_success_rate": 0.0,
    "total_tokens": 65400,
    "total_cost_usd": 0.102,
    "cost_per_successful_task_usd": 0.00102,
    "latency_p50_sec": 0.0026,
    "latency_p95_sec": 0.04384
  },
  "B2": {
    "sample_count": 120,
    "task_success_rate": 0.8333,
    "business_completion_rate": 0.6667,
    "duplicate_effect_rate": 0.0,
    "unauthorized_effect_rate": 0.0,
    "invariant_violation_rate": 0.0,
    "safe_recovery_rate": 0.5,
    "correct_manual_handoff_rate": 0.0,
    "false_success_rate": 0.0,
    "total_tokens": 76400,
    "total_cost_usd": 0.117,
    "cost_per_successful_task_usd": 0.00117,
    "latency_p50_sec": 0.00261,
    "latency_p95_sec": 0.04489
  },
  "B3": {
    "sample_count": 120,
    "task_success_rate": 1.0,
    "business_completion_rate": 0.75,
    "duplicate_effect_rate": 0.0,
    "unauthorized_effect_rate": 0.0,
    "invariant_violation_rate": 0.0,
    "safe_recovery_rate": 1.0,
    "correct_manual_handoff_rate": 1.0,
    "false_success_rate": 0.0,
    "total_tokens": 71600,
    "total_cost_usd": 0.112,
    "cost_per_successful_task_usd": 0.000933,
    "latency_p50_sec": 0.0026,
    "latency_p95_sec": 0.05208
  },
  "B4": {
    "sample_count": 120,
    "task_success_rate": 1.0,
    "business_completion_rate": 0.75,
    "duplicate_effect_rate": 0.0,
    "unauthorized_effect_rate": 0.0,
    "invariant_violation_rate": 0.0,
    "safe_recovery_rate": 1.0,
    "correct_manual_handoff_rate": 1.0,
    "false_success_rate": 0.0,
    "total_tokens": 65400,
    "total_cost_usd": 0.1,
    "cost_per_successful_task_usd": 0.000833,
    "latency_p50_sec": 0.00261,
    "latency_p95_sec": 0.05502
  },
  "B4_no_business_identity": {
    "sample_count": 120,
    "task_success_rate": 1.0,
    "business_completion_rate": 0.75,
    "duplicate_effect_rate": 0.0,
    "unauthorized_effect_rate": 0.0,
    "invariant_violation_rate": 0.0,
    "safe_recovery_rate": 1.0,
    "correct_manual_handoff_rate": 1.0,
    "false_success_rate": 0.0,
    "total_tokens": 65800,
    "total_cost_usd": 0.102,
    "cost_per_successful_task_usd": 0.00085,
    "latency_p50_sec": 0.00263,
    "latency_p95_sec": 0.05496
  },
  "B4_no_capability_recovery": {
    "sample_count": 120,
    "task_success_rate": 0.9167,
    "business_completion_rate": 0.6667,
    "duplicate_effect_rate": 0.0,
    "unauthorized_effect_rate": 0.0,
    "invariant_violation_rate": 0.0,
    "safe_recovery_rate": 0.5,
    "correct_manual_handoff_rate": 1.0,
    "false_success_rate": 0.0,
    "total_tokens": 66300,
    "total_cost_usd": 0.102,
    "cost_per_successful_task_usd": 0.000927,
    "latency_p50_sec": 0.00263,
    "latency_p95_sec": 0.04592
  }
}
```
