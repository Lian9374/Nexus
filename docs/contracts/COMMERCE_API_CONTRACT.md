# Commerce REST 与 Harness 工具契约

API 前缀为 `/api/v1`。固定地址和完整路径见 [OpenAPI 3.1](../../contracts/commerce/openapi.json)。本地默认 Commerce 端口 18080，Payment Sandbox 端口 18081。服务端 Bearer Token 映射租户、主体、角色和服务范围。

| 接口组 | 行为 |
| --- | --- |
| orders、items、refunds | 订单、行项目、付款状态、历史与可退款余额；默认按当前客户查询 |
| returns、warehouse | 申请、查询、管理状态转换和并发版本检查；验收证据由受控管理员写入 |
| policies | 查询分类适用版本；管理员可创建新版本 |
| refunds/quote | 服务端确定性计算，不写支付；结果含 eligible、refund_amount_minor、政策、计算版本、原因及证据 |
| refund-proposals、approvals | 建案、替换、审批查询、批准、拒绝与撤销；校验有效期与指纹 |
| Payment Sandbox | 原始支付、退款和商户引用查询；独立服务令牌控制模拟写入；Idempotency-Key 必填 |
| tools | 固定 GET 路径和字段白名单，只提供九种查询及报价能力 |

```json
{"orderId":"ORD-1024","sku":"headphones"}
```

以以上 JSON 调用 `POST /api/v1/refunds/quote`，合成旗舰订单返回 `eligible: true`、`refund_amount_minor: 29900`、`currency: CNY`、`policy_version: POLICY-V1`、`executed_refund: false`。

401 表示凭据缺失或无效，403 表示身份已知但无权限，404 表示当前租户不可见或资源不存在，409 表示状态或幂等冲突，422 表示业务约束，400 表示请求形状错误。报价的业务不满足通过 eligible 和 reasons 表达。错误体含 code、retryable、授权或人工处理提示及请求 ID。

Harness 注册使用 [工具实现](../../src/nexus/tools/commerce.py)，通过可信配置绑定 demo/alice 服务主体，通过固定目的地传递有限 trace/run 标识。模型参数没有身份、审批或目标地址。明文携带合成凭据仅限显式回环测试配置。跨机器集成使用已固定网络目标的 TLS。
