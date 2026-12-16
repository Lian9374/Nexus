# HTTP Tool Adapter 示例

在本地合成 HTTP 服务中注册 POST `/write-lost`。服务将模拟记录写入独立 SQLite 后关闭连接。配置固定 URL、允许 origin、被固定的 IP、method、query/body 字段名单、连接和读超时及响应上限。默认 TLS 证书验证，DNS 名用可信静态 IP 固定并保留 SNI。同一连接池只服务一个固定 origin。所有重定向拒绝，认证不会转发。只有显式本地测试设置可使用 loopback HTTP，且禁止携带认证。外部写操作必须依照服务器 contract 提供明确 receipt verifier。

[HTTPTool 实现](../../src/nexus/tools/adapters.py) · [本地故障服务](../../src/nexus/tools/experiments.py)
