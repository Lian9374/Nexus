# Custom Enterprise Report Plugin

A standalone third-party declarative Nexus Plugin example that integrates without modifying Nexus core:
- Bundles the `enterprise-report` Skill.
- Declares a local `knowledge-plugin` MCP server configuration.
- Requests only read-only permissions (`commerce.order.read`, `knowledge.policy.read`).
