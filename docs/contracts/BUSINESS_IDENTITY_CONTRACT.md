# Business Identity & Cross-tool Resolution Contract (P3.3)

所有业务身份均由后端基于权威订单、商品、退货明细与支付映射重新构建，普通 Agent 不得直接伪造或覆盖 Canonical Business Identity。

## 核心端点

| HTTP | 权限 | 行为 |
| --- | --- | --- |
| `POST /api/v1/intents/resolve` | 客户 / 事务服务 / ADMIN | 按 `intent_id`、`proposal_id`、`return_line_id` 或 `order_id + item_id/sku` 解析权威业务身份与当前状态 |
| `POST /api/v1/transaction-tools/refund_order_item` | 事务服务 | 跨工具受控入口（按订单 + 商品/SKU，经 IntentResolver 与 Dynamic Replanning Guard 路由） |
| `POST /api/v1/transaction-tools/refund_return_line` | 事务服务 | 跨工具受控入口（按退货明细编号，经 IntentResolver 与 Dynamic Replanning Guard 路由） |

## 参数标准化规则（`SemanticNormalizer`）

- 标识规范化：去除首尾空白并统一规范大小写（如 `ord-1024` → `ORD-1024`，`ret-ord-1024` → `RET-ORD-1024`）。
- 金额标准化：支持 `amount_minor`（如 `29900`）与带明确币种的主单位表达式（如 `"299 CNY"`、`"299.00 CNY"`）；缺少币种的模糊金额（`"299.00"`）、精度超过 2 位小数或主/辅单位冲突一律拒绝（`AMBIGUOUS_AMOUNT_*` / `CONFLICTING_AMOUNT_REPRESENTATIONS`）。

## 解析结果分类（`resolution_type`）

- `EXISTING_INTENT`：命中已有意图（已完成返回原回执；待本地结账触发幂等结账；待执行进入授权检查）。
- `NEW_AUTHORIZED_INTENT`：无已有活动意图且存在有效已审批方案，原子登记新 Intent。
- `UNRESOLVED_EXISTING_EFFECT`：命中未终结 Effect（`UNKNOWN` / `EXECUTING` / `MANUAL_REVIEW_REQUIRED`），阻断新写入并路由至 P3.2 核对或人工接管。
- `INTENT_CONFLICT`：同一业务义务但金额或币种冲突，阻断写入。
- `AMBIGUOUS_RESOURCE`：多商品或多退货明细未指明，拒绝猜测并要求澄清。
- `APPROVAL_REQUIRED` / `INVALID_OPERATION`：缺少有效审批或退货未验收。
