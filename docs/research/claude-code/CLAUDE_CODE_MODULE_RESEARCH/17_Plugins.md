# 17 Plugins
| 研究维度 | 记录 |
|---|---|
| 目的与工程问题 | 记录签名、权限上限及升级差异 |
| 来源／版本及证据 | Claude Code 在线文档，2026-12-15，DOCUMENTED；CLI 内部源码版本 UNKNOWN |
| 公开事实 | 插件可组织技能、代理、hooks、MCP 等组件 |
| 入口／调用链 | 识别清单 →固定版本 →展开注册表 →按授权加载（Nexus 草案，INFERRED） |
| 函数与数据结构 | PluginRegistry.load(pinnedManifest)；PluginManifest / Digest（Nexus 草案） |
| 与整体交互／开源对应 | Restate examples 显示其自用插件配置；参考上游审计文档；对应实现仍独立验证 |
| 并发、异常、状态生命周期 | 插件失效或安装失败回退到旧快照 |
| 设计模式、收益与代价 | 按接口隔离 PluginManifest / Digest，使策略独立验证，代价是协议版本与适配需要维护 |
| 吸收／优先级 | 记录签名、权限上限及升级差异；P3 |
| 暂缓内容 | 延后插件市场和热更新 |
| 验证方法 | 固定受测版本和测试数据，运行下述合同/行为用例，记录调用事件、退出状态、恢复轨迹及失败样本。此用例仍待运行，CLI 验证与 Nexus 验证分别记录。 |
| 对应测试 | CC-17-T01：插件失效或安装失败回退到旧快照 |
| 待验证推断／未决 | 依赖解算细节。无法从公开入口推出实际内部数据结构或文件。 |

```mermaid
flowchart LR
  S0["识别清单"] --> S1["固定版本"] --> S2["展开注册表"] --> S3["按授权加载"]
```

[CC-17 官方文档](https://code.claude.com/docs/en/plugins/overview)
