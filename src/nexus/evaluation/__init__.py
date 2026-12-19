"""Nexus P6.1 Evaluation Infrastructure: NexusBench, Oracles, Fair Baselines, Runner, Stats."""

from .baselines import (
    B0RuleBasedBaseline,
    B1RawToolCallingBaseline,
    B2FrameworkBaseline,
    B3DurableBaseline,
    B4NexusFullBaseline,
    BenchmarkAgentAdapter,
)
from .datasets import NexusBenchDataset, ScriptedUserSimulator
from .models import (
    AgentExecutionResult,
    BenchmarkTask,
    DatasetSplit,
    ExperimentManifest,
    ExperimentMode,
    FailureClass,
    FaultScenario,
    OracleVerdict,
    TaskCategory,
    TaskDifficulty,
)
from .oracle import IndependentBusinessOracle, IsolatedExperimentEnvironment
from .runner import (
    BenchmarkRunner,
    RunRecord,
    compute_baseline_metrics,
    paired_bootstrap_ci,
    percentile,
)

__all__ = [
    "AgentExecutionResult",
    "B0RuleBasedBaseline",
    "B1RawToolCallingBaseline",
    "B2FrameworkBaseline",
    "B3DurableBaseline",
    "B4NexusFullBaseline",
    "BenchmarkAgentAdapter",
    "BenchmarkRunner",
    "BenchmarkTask",
    "DatasetSplit",
    "ExperimentManifest",
    "ExperimentMode",
    "FailureClass",
    "FaultScenario",
    "IndependentBusinessOracle",
    "IsolatedExperimentEnvironment",
    "NexusBenchDataset",
    "OracleVerdict",
    "RunRecord",
    "ScriptedUserSimulator",
    "TaskCategory",
    "TaskDifficulty",
    "compute_baseline_metrics",
    "paired_bootstrap_ci",
    "percentile",
]
