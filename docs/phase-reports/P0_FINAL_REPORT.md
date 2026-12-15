# Nexus Phase 0 阶段报告
**结论 PARTIAL。** GATE-04 的最小实验与 GATE-06 的设计阶段条件满足。真实需求确认、正式 PRD 对齐、Claude Code 深层确认、生产选型及 P1 授权仍未完成。

| 项 | 实际结论 |
|---|---|
| 项目立项 | Shopify 和客服 Agent 公开资料证明机会场景存在，无法从公开能力判断目标商家痛点频率、真实成本和试用意愿。画像仅是假设，真实访谈与工单观察均为 0。 |
| Claude Code | 归纳公开启动、Agent Loop、工具授权、上下文与压缩、钩子与扩展、会话与文件回退、任务与调度等 25 个模块。Claude Code 2.1.336 本地可启动打印模式，本次单轮模型试探报告 init 和重试，最终 is_error=true。内部私有实现待证。 |
| 开源参照 | OpenCode、Codex、OpenHands Software Agent SDK、OpenAI Agents SDK、Restate Agent；可靠执行扩展比较 LangGraph 与 Temporal。源码 commit、研究路径、许可及实验配置见对照文档。 |
| 商业产品 | Gorgias、Intercom Fin、Shopify、Zendesk AI、Ada。已有业务动作与生态集成，端到端资金审批、跨入口去重及并发保护多为 UNKNOWN。 |
| 研究假设 | 可用权威账本验证同授权、防超额和独立第二笔的差别。Cordon、LIMBO 及 Idempotency Is Not Recovery 已有直接相关研究。项目价值假设缩小到跨工具审批身份、共享额度预留、支付合同与工作流的组合及真实业务收益。 |
| 技术决策 | 保留薄 Harness、确定性业务意图层和成熟执行运行时作为候选。实验 Python + SQLite；产品候选 Python Harness / Java Transaction Engine / PostgreSQL。生产选型均 PROVISIONAL。 |
| 评测与审计 | 60/120 数据设计，五类代表用例和 30 条模型协议规范。资金审计独立于运行时 trace，指标同时报告安全、完成及接管。 |
| PRD 建议 | 核对正式原文后明确定义 UNKNOWN、第三方幂等保留期与状态权威性。将通用事务创新表述收缩为可证伪的业务层增量。将真实需求条件、成熟基线配置、绝对成功率和故障边界纳入可签署验收。 |
| 环境 | Python 3.12.10、Git 2.52、Node v26.4、Java 21.0.9。Docker CLI 29.1.3 存在但 daemon 不可达。Temporal 使用无 Docker 本地 CLI。Shell 默认 Git DNS 失败，经授权使用公开源码接口和依赖下载。 |
| Git | Nexus 作为独立本地仓库，分支 codex/nexus-phase-0。Git commit 以本地 git log 为准，无远程推送。 |

## 实验结果
2,400 次主矩阵及 2 个探针。候选在 400 次实验中无重复、无超额，318 次业务与任务均获确认。B2 与 B3 采用相同 stable-key 合同，各完成 160/400；差异不能归因为框架本身。议题分别为 E01 外部提交后失去确认、E02 动态换工具、E03 并发同意图和额度争用。原始数据库、轨迹及明细见末尾链接。

## 阻塞及移交
- 项目负责人提供指定 PRD、附录及模型配置访问，安排 5–8 位真实受访者与至少 3 个流程观察。
- 等真实业务约束和强对照证据形成后，评审是否沿用成熟运行时及停止候选条件；P1 详细计划在独立文档，当前未进入正式开发。
- 核心未验证边界包括提供商人工写通道、多租户部署压力、账务全链路、真实模型规划与恢复、带同等领域保护的成熟框架对照，以及厂商历史缺陷逐版本复现。

## 交付导航
- [执行计划](P0_EXECUTION_PLAN.md) · [P0 验收矩阵](P0_EXIT_GATE_CHECKLIST.md) · [P1 草案](P1_IMPLEMENTATION_PLAN.md) · [PRD 核查](../prd/PRD_STATUS.md)
- [产品立项](../research/product/PRODUCT_DISCOVERY.md) · [访谈计划](../research/product/USER_RESEARCH_PLAN.md) · [访谈模板](../research/product/USER_INTERVIEW_TEMPLATE.md) · [业务流程](../research/product/BUSINESS_PROCESS_ANALYSIS.md) · [产品竞品](../research/competitors/PRODUCT_COMPETITOR_ANALYSIS.md) · [需求矩阵](../prd/REQUIREMENT_TRACEABILITY_MATRIX.csv)
- [Claude Code 主报告](../research/claude-code/CLAUDE_CODE_ARCHITECTURE_MASTER.md) · [25 模块](../research/claude-code/CLAUDE_CODE_MODULE_RESEARCH/) · [开源对照](../research/open-source-harness/OPEN_SOURCE_HARNESS_COMPARISON.md) · [映射矩阵](../architecture/ARCHITECTURE_MAPPING_MATRIX.csv) · [总体架构](../architecture/NEXUS_ARCHITECTURE_DRAFT.md) · [ADR](../adr/ADR_INDEX.md)
- [一致性研究](../research/consistency/EXTERNAL_EFFECT_CONSISTENCY_RESEARCH.md) · [研究差距](../research/consistency/RELATED_WORK_AND_RESEARCH_GAPS.md) · [失败目录](../research/consistency/BAD_CASE_CATALOG.md) · [实验设计](../evaluation/BASELINE_EXPERIMENT_DESIGN.md) · [实测报告](../evaluation/BASELINE_EXPERIMENT_REPORT.md)
- [模型预研](../evaluation/MODEL_SELECTION_REPORT.md) · [Prompt](../evaluation/PROMPT_ENGINEERING_DESIGN.md) · [Benchmark](../evaluation/BENCHMARK_DESIGN.md) · [指标](../evaluation/METRICS_DICTIONARY.md) · [观测](../observability/OBSERVABILITY_DESIGN.md) · [威胁](../security/THREAT_MODEL.md) · [发布策略](../security/TEST_AND_RELEASE_STRATEGY.md)
- [结果 CSV](../../bench/baseline-results/BASELINE_RESULTS.csv) · [原始证据](../../evidence/experiments/P0_RAW_EVIDENCE.zip) · [证据登记](../../evidence/EVIDENCE_REGISTRY.csv)
