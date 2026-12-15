# 模型候选与协议验证
价格查询日期 2026-12-15，美元／百万文本 token。按短上下文标准速率列样例。实际账单还受缓存写入、工具、版本及峰谷影响。无公开模型实验对照结果。
| 候选 | 文档确认版本或接口 ID | 输入 / 缓存读取 / 输出 | 初筛 |
|---|---|---|---|
| Anthropic | Claude Sonnet 5.5 | $2 / $0.10 / $10 | Messages API，SSE content blocks，独立 cache 写入；与模型列表核验 API 账号访问 |
| OpenAI | gpt-6.2-sol | $2 / $0.10 / $10 | Responses 流，工具参数 schema 和缓存 usage 待实测 |
| DeepSeek | deepseek-flash → DeepSeek-V4.1-Flash-1214 | 峰时 $0.30 / $0.006 / $1.20，谷时 $0.15 / $0.003 / $0.60 | 文档含 JSON 输出、工具调用和 1M context，别名可能随版本变化 |
| Scripted Model | Nexus lab 脚本 | 无模型 API 费用 | 固定调用、seed 和故障可复现；评估业务执行，不能评估中文或规划质量 |
协议矩阵 30 条见 [MODEL_PROTOCOL_CASES.csv](MODEL_PROTOCOL_CASES.csv)。供应商 adapter 需按版本核查 tool call、schema、SSE、并行、长上下文、中文、规划、故障、用量、cache、延迟、限流、数据驻留与版本稳定；策略默认窗口以测试合同为准。真实调用需要项目 API 账户的访问/预算和测试授权。现有 shell 未出现三个供应商的常规 API Key 环境变量。默认模型 PROVISIONAL。
[Anthropic Pricing](https://platform.claude.com/docs/en/about-claude/pricing) · [OpenAI API Pricing](https://developers.openai.com/api/docs/pricing) · [DeepSeek Pricing](https://api-docs.deepseek.com/quick_start/pricing/)
