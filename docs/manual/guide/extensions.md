# 自定义扩展

如果内置的匹配器、输出预设或排版特效不够用，你可以直接写一个普通的 Python 文件插进管线，不需要改 FlowOCR 源码。

## 三种可扩展入口

```powershell
# 1. 自定义匹配器（对接自己的剧本或对照表）
flowocr-match out\v\v-tracks.json --matcher D:\mine\matcher.py --opt table=D:\mine\table.json --out out\v\v-matched.json

# 2. 自定义输出预设（自定义 SRT / ASS 或其他导出格式）
flowocr-render out\v\v-matched.json --preset D:\mine\preset.py

# 3. 自定义第 4 步排版特效（给字幕稿添加额外图形或样式标签）
flowocr-typeset out\v\v-default.script.ass --fx D:\mine\fx.py
```

## 可直接复制修改的模板

仓库的 `examples/` 目录下准备了 4 个最小可运行模板（直接通过 `uv tool install` 安装的没有这个目录，可从 [GitHub 上的 examples/](https://github.com/caca2331/FlowOCR/tree/main/examples) 下载）：

| 模板文件 | 类型 | 演示内容 |
| --- | --- | --- |
| `examples/matcher_minimal.py` | 匹配器 | 读取一张「识别文本 → 原文」JSON 对照表替换主轨文本 |
| `examples/preset_minimal.py` | 输出预设 | 遍历所有区域轨，每条轨各写一份带自定义前缀的 SRT |
| `examples/preset_srt_oneline.py` | 输出预设 | 复用 `default_srt` 的筛选逻辑，只改文字拼法（多行拼成一行） |
| `examples/fx_minimal.py` | 排版特效 | 在字幕稿某行 Effect 列的 `fo:` 里加 `;frame`，沿原文框外画一圈边框 |

每个模板的文件头都写明了入口函数签名和可用字段。

## 匹配器可选声明

写自己的匹配器时，可以在模块顶层加上这几个可选变量，体验会和内置匹配器一致：

- `PRESET = "<预设名或 .py 路径>"`（以及可选的 `PRESET_OPTS = {...}`）：为匹配产物指定推荐输出预设。之后跑 `flowocr-render <matched.json>` 不给 `--preset` 时会自动使用它（命令行显式传的 `--opt` 优先）。相对 `.py` 路径按匹配器文件所在目录解析。
- `CONTEXT_KEYS = (...)` / `OPTION_KEYS = (...)`：声明接受哪些 `--ctx` 和 `--opt` 键名。传入未声明的键时会打印警告，帮你抓拼写错误；不写则不校验。
- **自定义显示组**：在返回产物里按 `always` / `on` / `off` 声明各组和填位的默认显示状态，即可直接使用 `--opt show=` / `hide=`（协议细节见[产物格式](../../architecture/artifacts.md#1-一级产物只有一份)）。

> **安全与兼容提醒**：扩展 `.py` 文件会以你当前的用户权限直接执行，不做沙箱隔离，只加载自己写或信得过的文件；第三方扩展所需的额外依赖需自行安装。未写入本节与模板文件头的内部实现不承诺跨版本稳定，升级后扩展失效请查阅 `CHANGELOG.md`。
