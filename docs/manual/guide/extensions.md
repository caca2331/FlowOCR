# 自定义扩展

如果内置的匹配器、输出预设或第 4 步排版特效不够用，你可以直接写一个普通的 Python 文件插进管线（无需修改 FlowOCR 源码），支持三类扩展：

- **自定义匹配器（`--matcher <file.py>`）**：对接你自己的 CSV / TXT / JSON 剧本或对照表。
- **自定义输出预设（`--preset <file.py>`）**：定制 SRT / ASS 或其他导出格式（例如把多行拼成一行、按轨道另存）。
- **自定义排版特效（`--fx <file.py>`）**：在第 4 步为字幕稿添加额外图形或样式标签。

**不想自己从零写代码？** 把你的需求和数据样例直接交给编码 Agent（Claude Code / Codex / Cursor 等），让它照精确契约帮你写好并跑通——Prompt 模板见[让 AI Agent 替你调用 FlowOCR·写自定义匹配器或输出预设](use-with-agent.md#5-让-agent-写一个自定义匹配器或输出预设)。

完整入口签名、4 个可复制模板（`examples/`）、模块级可选声明（`PRESET`、`CONTEXT_KEYS`、`OPTION_KEYS`）与安全/兼容边界见[精确参考·自定义扩展开发契约](../reference/extensions.md)。
