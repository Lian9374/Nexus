# Nexus Commerce 本地启动

依赖 Java 21、Maven 及 PostgreSQL 16。Spring Boot MVC 与 JDBC 负责 API 和事务，Flyway 为两套数据库分别创建 Schema 和合成数据。一个构建产物以 commerce 或 payment 模式独立部署。

## Docker Compose

将 [commerce.env.example](../../commerce.env.example) 复制到 `.env.commerce-local`，生成互不相同的本地随机 Token 并填入。账户与角色由服务端环境绑定。Harness 进程的 `NEXUS_COMMERCE_TOKEN` 使用同一个只读服务 Token。

```powershell
docker compose --env-file .env.commerce-local -f compose.commerce.yml up -d --build
docker compose --env-file .env.commerce-local -f compose.commerce.yml ps
docker compose --env-file .env.commerce-local -f compose.commerce.yml logs commerce-backend payment-sandbox
docker compose --env-file .env.commerce-local -f compose.commerce.yml down
```

两个 API 只映射到宿主机回环的 18080、18081。数据库各有独立内部网络和卷。普通关闭保留卷，数据初始化由 Flyway 每库执行一次。

## Windows 独立进程验收

```powershell
mvn -B -f applications/commerce/pom.xml package
.venv-foundation/Scripts/python.exe applications/commerce/smoke.py --postgres-bin 'C:/Program Files/PostgreSQL/16/bin' --output .venv-foundation/p21-run
```

每次使用新输出目录。脚本启动独立的本地 PostgreSQL 临时集群、两套数据库和两个 Java 进程，完成后关闭。验收进程生成隔离 Token。可选 `--live` 使用已经配置的 Anthropic-compatible 端点做一次只读验证。

服务已启动时，在当前 PowerShell 设置只读 Token 后运行：

```powershell
.venv-foundation/Scripts/python.exe -m nexus.cli --db .venv-foundation/commerce-cli.sqlite --provider scripted --commerce-url http://127.0.0.1:18080 run "查询 ORD-1024 耳机退款资格" --json
```

[API 契约](../../docs/contracts/COMMERCE_API_CONTRACT.md) · [架构](../../docs/architecture/COMMERCE_ARCHITECTURE.md)

## P2.2 模拟事务

Compose 模式下将 `NEXUS_TRANSACTION_PAYMENT_ORIGIN` 指向 `http://payment-sandbox:8080`。配置独立的 `NEXUS_TRANSACTION_AGENT_TOKEN` 和 `NEXUS_TRANSACTION_PAYMENT_TOKEN`；支付 Token 仅注入 Java 服务。

```powershell
.venv-foundation/Scripts/python.exe applications/commerce/smoke.py --postgres-bin 'C:/Program Files/PostgreSQL/16/bin' --output .venv-foundation/p22-run --transactions
```

也可在现有沙箱中，使用统一 CLI 入口及 `--commerce-url http://127.0.0.1:18080 --transactions`。首先执行 `run "/propose ORD-1024"`。通过独立的人工身份调用 `POST /api/v1/approvals/APPROVAL_ID/approve` 后，运行 `run "/intent PROPOSAL_ID"`。最后执行 `run "/execute INTENT_ID" --execute-intent INTENT_ID --json`。

[Transaction API](../../docs/contracts/TRANSACTION_API_CONTRACT.md) · [P2.3 交接](../../docs/phase-reports/P2_3_HANDOFF.md)

## P2.3 Commerce Agent 与人工审批

按前面的 Compose 步骤启动服务。设置用于 Compose 的回环支付地址和事务 Token，并将 `NEXUS_COMMERCE_TOKEN`、`NEXUS_TRANSACTION_AGENT_TOKEN`、`NEXUS_ALICE_TOKEN` 通过安全环境变量注入 CLI。支付 Token 仅由后端持有。检查 `Invoke-RestMethod http://127.0.0.1:18080/health` 和 `Invoke-RestMethod http://127.0.0.1:18081/health`。

```powershell
.venv-foundation/Scripts/python.exe -m nexus.cli --db .venv-foundation/commerce-agent.sqlite --provider scripted --commerce-url http://127.0.0.1:18080 commerce
```

1. 输入「帮我看看 ORD-1024 中的耳机能不能退款，如果可以，帮我办理退款。」从工单输出记下 Case ID 与 Approval ID。
2. 输入 `/approve APPROVAL_ID` 或 `/reject APPROVAL_ID`。审批命令使用独立的客户身份。使用 `/approvals` 查看待审批项。
3. 输入 `/resume-case CASE_ID`。也可关闭后重开，选用 `commerce --session SESSION_ID` 保留同一 SQLite 会话。按工单继续将重新读取后端并启动新 Run。
4. 查看回执、工单状态及 `/trace RUN_ID`。执行中按 Ctrl+C 会请求当前 Run 取消；若外部结果未知，使用 `/case CASE_ID` 或后端 timeline 检查。

`scripted` 明确使用离线测试模型。真实配置沿用 [.env.example](../../.env.example)，用 `--provider anthropic` 或 `--provider chat` 选择现有适配器。设置 `NEXUS_MODEL_NATIVE_ID`、`NEXUS_MODEL_BASE_URL`、`NEXUS_MODEL_API_KEY` 或相应的 Provider 变量，密钥由安全环境注入。连接失败会显式报告；模型切换继续使用同一业务数据库和 Effect 状态。

每次使用新的输出目录执行可重复验收。脚本启动本地独立数据库和两个 Java 服务，保存报告及业务轨迹。已有 Anthropic-compatible 配置时可以加 `--live`。只运行真实模型场景时，使用 `--agent --live-only`。

```powershell
mvn -B -f applications/commerce/pom.xml package
.venv-foundation/Scripts/python.exe applications/commerce/smoke.py --postgres-bin 'C:/Program Files/PostgreSQL/16/bin' --output .venv-foundation/p23-agent-run --agent
```

[工单接口](../../docs/contracts/COMMERCE_CASE_CONTRACT.md) · [Commerce Agent 架构](../../docs/architecture/COMMERCE_AGENT_V0_1.md)

## P3.1 Durable Transaction Execution 与崩溃恢复验证

验证持久化事务状态机、Execution Attempt、Execution Ownership、Resource Reservation、Provider Capability Contract 及 Scenario A / B 真实 JVM 崩溃重启恢复：

```powershell
mvn -B -f applications/commerce/pom.xml package
.venv-foundation/Scripts/python.exe applications/commerce/smoke.py --postgres-bin 'C:/Program Files/PostgreSQL/16/bin' --output .venv-foundation/p31-durable-run --durable
```

新增受控检查与恢复端点：
- `GET /api/v1/effects/{id}/attempts`：查询 Effect 的执行尝试记录。
- `GET /api/v1/effects/{id}/inspection`：返回 Recovery Classification 与允许的下一步动作。
- `GET /api/v1/recovery/effects`：列出租户下所有未终结 Effect。
- `POST /api/v1/effects/{id}/recover`：执行受控恢复（`EXTERNAL_CONFIRMED`/`FINALIZATION_PENDING` 走幂等本地结账；`EXECUTING` 保守转为 `UNKNOWN`，绝不自动重试支付）。
- `GET /api/v1/orders/{id}/balance`：查询订单与商品的已付、已退、预留与可用退款余额。
- `GET /api/v1/providers/{id}/capabilities`：查询外部支付供应商能力契约。

[持久化事务架构](../../docs/architecture/DURABLE_TRANSACTION_EXECUTION.md) · [供应商能力契约](../../docs/contracts/PROVIDER_CAPABILITY_CONTRACT.md)

## P3.2 Capability-aware Reconciliation & Autonomous Recovery 验证

验证 Payment Sandbox 四级真实能力模式（Level A–D）、外部核对证据校验、确定性恢复策略、安全幂等重试、可见性延迟等待、持久化 Recovery Worker、Webhook 去重/冲突拦截及人工接管：

```powershell
mvn -B -f applications/commerce/pom.xml package
.venv-foundation/Scripts/python.exe applications/commerce/smoke.py --postgres-bin 'C:/Program Files/PostgreSQL/16/bin' --output .venv-foundation/p32-recon-run --reconciliation
```

[能力感知恢复架构](../../docs/architecture/CAPABILITY_AWARE_RECOVERY.md) · [核对恢复接口契约](../../docs/contracts/RECONCILIATION_CONTRACT.md)

## P3.3 Cross-tool Semantic Idempotency & Intent Resolution 验证

验证旗舰动态重规划跨工具去重（`execute_refund` → `UNKNOWN` → `refund_return_line` 触发核对收敛 → 跨会话 `refund_order_item` 复用）、同单不同商品合法新操作、修改金额冲突检测、跨租户隔离与歧义资源拒绝：

```powershell
mvn -B -f applications/commerce/pom.xml package
.venv-foundation/Scripts/python.exe applications/commerce/smoke.py --postgres-bin 'C:/Program Files/PostgreSQL/16/bin' --output .venv-foundation/p33-idemp-run --idempotency
```

[跨工具幂等架构](../../docs/architecture/CROSS_TOOL_IDEMPOTENCY.md) · [业务身份契约](../../docs/contracts/BUSINESS_IDENTITY_CONTRACT.md)

## P3.4 Multi-Agent Coordination & Transaction Engine v1.0 验证

验证三独立执行者并发退款、共享订单余额争抢与独立订单并行、真实 JVM 崩溃后的 Lease 过期接管与 Fencing Token、Transactional Outbox 崩溃重投 + Inbox 去重及 Compensation Contract 边界：

```powershell
mvn -B -f applications/commerce/pom.xml package
.venv-foundation/Scripts/python.exe applications/commerce/smoke.py --postgres-bin 'C:/Program Files/PostgreSQL/16/bin' --output .venv-foundation/p34-coord-run --coordination
```

[多智能体协调架构](../../docs/architecture/MULTI_AGENT_TRANSACTION_COORDINATION.md) · [Transaction Engine v1.0](../../docs/architecture/NEXUS_TRANSACTION_ENGINE_V1.md)
