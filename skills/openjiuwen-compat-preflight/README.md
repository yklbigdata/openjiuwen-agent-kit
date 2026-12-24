# 兼容性预检

在目标解释器下执行，启动器仅用标准库。每个行为探测使用独立子进程、临时工作目录和 60 秒超时。缺少依赖时仍输出诊断。

```sh
python compat_preflight.py
python compat_preflight.py --json
python compat_preflight.py --strict
```

默认输出 Markdown，JSON 数组每项含 name、status、evidence、related_issue、remediation。存在 fail 时返回 1，只有 ok 或 warn 时返回 0。严格模式下 warn 也返回 1。

- 列出 Python、openjiuwen 和 opentelemetry-sdk 的版本。
- #4193 / #4366 实际导入 openjiuwen.rsi，区分缺少 opentelemetry.exporter 和其他导入错误。
- #4382 检查日志导出模块是否提供 LogExportResult。1.46.x 缺少该符号时，仍依赖它的观测模块可能无法导入。
- #4367 用内存 KV、向量与嵌入桩分别写入 24 和 34 字符 ID，比较 SimpleMemoryIndex.list_memories 回读数。
- #4368 检查 ToolCallInputs.rewrite_tool_result，并让真实 ReActAgent 仅改写 tool_result，比较第二轮本地模型收到的消息。
- 对未注册变量调用 update_variables 并回读。若 VariableManager 无此入口，通过 LongTermMemory 调用底层管理器。

编号沿用社区问题编号。warn 反映兼容性差异，fail 表示依赖不可用、探测出错或无法验证基线行为。所有数据仅在本地生成。
