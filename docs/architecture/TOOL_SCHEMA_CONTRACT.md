# JSON Schema 契约

服务端使用 jsonschema 4.26.0 的 Draft 2020-12 进行参数与选配输出校验。支持对象、数组、整数/数字、字符串、布尔、空值、枚举、范围、长度、additionalProperties 和有限组合。未知参数是否允许由已注册 schema 决定。验证不填默认值、不转换字符串为数值。已通过 v1 ToolCall 的结构验证只表示参数是对象，仍需走本层。

模型参数默认限制 16,384 UTF-8 字节、12 层结构、2,048 节点、每容器 256 项、每字符串 10,000 字符。schema 也受预算限制。外部或递归引用、正则 pattern、patternProperties 和自定义格式属于当前拒绝子集。Schema 只由可信注册方提供，模型请求不带入自定义 validator。输出 schema 在可疑结构/大小初检之后验证，写操作发生后出现的 schema 失败保持 UNKNOWN。金额 fixture 使用 CNY 最小货币单位整数。成本控制使用结构边界，未提供硬实时 JSON Schema 执行上界。

[jsonschema Draft Validator](https://python-jsonschema.readthedocs.io/en/stable/validate/)
