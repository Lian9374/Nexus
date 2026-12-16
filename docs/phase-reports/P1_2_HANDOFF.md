# P1.2 接续条件

P1.2 在获得阶段授权后用 ModelProvider 实现供应商适配。锁定 P1.1 v1 样本，以 StreamEvent 标准化供应商帧并复用 StreamAssembler。先覆盖交错工具、请求关联、输出限制、认证与限流错误、超时取消和缺失 token 数据。沿用 P0 的 30 条模型通信测试规格，给真实执行附配置与模型证据。在工程接入前明确供应商 API、额度、凭据来源和实际超时行为。真实模型协议测试和后续联调分别记录。

[P1.1 Model Provider Contract](../architecture/MODEL_PROVIDER_CONTRACT.md) · [模型测试规格](../evaluation/MODEL_PROTOCOL_CASES.csv) · [机构内复用的合成流样本](../../evidence/p1-1/P1_1_STREAM_FIXTURE.jsonl)
