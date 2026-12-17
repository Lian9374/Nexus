# P2.3 业务验收证据

提交的证据来自合成订单、回环服务和独立 Payment PostgreSQL。离线立项使用 Scripted/FakeModel；真实模型结果单独记录。端到端脚本每次创建独立的数据库，业务 Oracle 直接读取测试支付记录，产品 CLI 只调用受控 HTTP 接口。

- [Agent 端到端结果](agent-result.json)
- [旗舰执行轨迹](agent-trace.jsonl)
- [真实模型联调](live-result.json)
- [前置 P2.1 回归](p2-1-regression.json)
- [前置 P2.2 回归](p2-2-regression.json)
- [检查记录](checks.txt)

[验收报告](../../docs/phase-reports/P2_3_FINAL_REPORT.md)
