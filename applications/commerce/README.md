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
