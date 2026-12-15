# 本机运行证据
- Python 3.12.10；Git 2.52.0.windows.1；Node v26.4.0；Java 21.0.9。
- Docker CLI 29.1.3，Linux engine named pipe 不可达。
- Claude Code 2.1.336。原地 auth status 报告 OAuth 已登录。使用合成文本和禁用工具的 stream-json 探测报告 init、api_retry 与终态 is_error=true。未记录凭据、用户身份和模型输出内容。
- LangGraph 1.0.10 / langgraph-checkpoint-sqlite 3.0.3，Temporal Python 1.20.0 / CLI 1.5.0 / Server 1.29.0。依赖锁定版本见 research-lab/requirements.lock.txt。
- Temporal Server 1.29.0 报告不支持 SDK worker heartbeat。当前依赖是测试运行，不涵盖 worker heartbeat 及服务集群失效。
- 主矩阵支付崩溃为真实子进程 os._exit(19)，生产网络由合成故障行为代替；单独探针用受控屏障在 caller timeout 之后付款，并测试 Temporal Activity retry。
