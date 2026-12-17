# 自定义扩展开发契约

本页说明如何编写普通 Python 文件扩展 FlowOCR 的匹配器、输出预设或第 4 步排版特效，无需修改 FlowOCR 源码。概念简介见[自定义扩展](../guide/extensions.md)。

## 三种可扩展入口

内置扩展与用户扩展走同一条加载路径（支持内置名、已安装点分模块名或本地 `.py` 文件路径）：

```powershell
# 1. 自定义匹配器（对接自有剧本或对照表）
flowocr-match out\v\v-tracks.json --matcher D:\mine\matcher.py --opt table=D:\mine\table.json --out out\v\v-matched.json

# 2. 自定义输出预设（自定义 SRT / ASS 或其他导出格式）
flowocr-render out\v\v-matched.json --preset D:\mine\preset.py

# 3. 自定义第 4 步排版特效（给字幕稿添加额外图形或样式标签）
flowocr-typeset out\v\v.script.ass --fx D:\mine\fx.py
```

## 入口函数签名与模块级声明

缺少必需入口时加载器会直接报 `TypeError` 并列出缺的名字：

| 扩展类型 | 必需入口 | 可选入口 / 模块级声明 |
| --- | --- | --- |
| 匹配器（`--matcher`） | `match(document: dict, context: dict, options: dict \| None) -> dict`（输入 `*-tracks.json` dict，返回任意 dict；内置匹配器返回内置匹配产物 schema） | `cluster_patch(context: dict, options: dict \| None) -> dict`（返回 `build_tracks` 参数覆盖，如 `region_time_gate`）；`PRESET` / `PRESET_OPTS`；`CONTEXT_KEYS` / `OPTION_KEYS` |
| 输出预设（`--preset`） | `render(document: dict, output_dir: Path \| str, options: dict \| None) -> list[Path]`（输入分析或匹配产物 dict，写文件并返回路径列表） | `ACCEPTS = ("<schema>", ...)`（声明接受的产物 `schema`；内置预设只接受内置轨道或匹配产物 schema，自定义 schema 的匹配产物须配自定义预设） |
| 排版特效（`--fx`） | `NAME`（对应字幕稿 `fo:` 中的参数名）+ `elements(line, value)` 与 `tags(line, value, element)` **至少实现一个** | 另一个挂点函数 |

### 匹配器可选声明说明

- **`PRESET = "<预设名或 .py 路径>"`** 与可选 **`PRESET_OPTS = {...}`**：为匹配产物声明推荐输出预设（写入产物 `provenance.recommend`）。之后 `flowocr-render <matched.json>` 不给 `--preset` 时自动采用，命令行显式传的 `--opt` 优先。相对 `.py` 路径按匹配器文件所在目录解析。
- **`CONTEXT_KEYS = (...)`** / **`OPTION_KEYS = (...)`**：声明接受的 `--ctx`（建轨 `--matcher-ctx` 同样校验这份）和 `--opt` 键名元组。传入未声明键时打印警告；不声明则不校验。
- **自定义显示组**：在返回产物里按 `always` / `on` / `off` 声明各组与填位（`fill`）默认状态，即可直接支持 `--opt show=` / `hide=`（协议细则见[一级产物与导出契约](../../architecture/artifacts.md#1-一级产物只有一份)）。
- **`game` 上下文透传**：建轨时传 `--matcher-ctx game=<名>` 会记入 `*-tracks.json`，匹配同一匹配器时未显式给 `--ctx game=` 会自动带入 `context`。

## 可直接复制修改的模板

仓库 `examples/` 目录提供 4 个最小可运行模板（`uv tool install` 安装版不含此目录，可从 [GitHub 上的 examples/](https://github.com/caca2331/FlowOCR/tree/main/examples) 下载；每个模板文件头均写明签名与可用字段）：

| 模板文件 | 类型 | 演示内容 |
| --- | --- | --- |
| [`examples/matcher_minimal.py`](https://github.com/caca2331/FlowOCR/blob/main/examples/matcher_minimal.py) | 匹配器 | 读取「识别文本 → 原文」JSON 对照表替换主轨文本 |
| [`examples/preset_minimal.py`](https://github.com/caca2331/FlowOCR/blob/main/examples/preset_minimal.py) | 输出预设 | 遍历所有区域轨，每条轨各写一份带自定义前缀的 SRT |
| [`examples/preset_srt_oneline.py`](https://github.com/caca2331/FlowOCR/blob/main/examples/preset_srt_oneline.py) | 输出预设 | 复用 `default_srt` 筛选逻辑，把多行拼成一行输出 |
| [`examples/fx_minimal.py`](https://github.com/caca2331/FlowOCR/blob/main/examples/fx_minimal.py) | 排版特效 | 在字幕稿 Effect 列 `fo:` 加 `;frame`，沿原文框外画边框 |

## 安全与兼容边界

- 扩展 `.py` 文件以当前用户权限直接执行，不做沙箱隔离，只加载自己编写或信任的文件；第三方扩展所需额外依赖需自行安装。
- 除本页、模板文件头与 `src/flowocr/extensions.py` 声明的接口外，内部实现不承诺跨版本稳定；升级后扩展失效请查阅 [CHANGELOG.md](https://github.com/caca2331/FlowOCR/blob/main/CHANGELOG.md)。
