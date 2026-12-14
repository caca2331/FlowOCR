"""三个叠加预设（`default` / `default_all` / `dev`）的共同实现：阶段 3 写字幕稿、阶段 4 接着生成最终 ASS，两份都留下。

| 预设 | 阶段 3（留哪些：tracks / matched） | 阶段 4（长什么样） |
| --- | --- | --- |
| `default` | `keep=main`：主轨 + 名牌轨 / 匹配器声明的默认可见组（显示协议） | `default`：近黑底板，不透明度 94%（α 0x0F；底板选项见 `flowocr.typeset.core.look_of`） |
| `default_all` | `keep=all`：全部区域轨 / `show=all`：全部组加填位（含 `unmatched` / `unfed` 的 OCR 原文） | `default` |
| `dev` | 同 `default_all`，另写 `why` | `dev`：底板 α 0x80、UI 黄字、非主轨浅蓝、区域号 |

options 按键分给两个阶段：`keep` `show` `hide` `why` `lang` `layers` `tracks` `style` `ruby` 给阶段 3（`flowocr.output.script.render_script`；
`layers` 只为了传过去报错：匹配产物上它和 `keep` 都已去掉，改用 `show` / `hide`），
阶段 4 的键（`flowocr.typeset.core.LOOK_OPTIONS`，底板的 `plate_*`、`flow`、`unknown` 等）给阶段 4，`typewriter` `fade` 两边都给
（阶段 3 的 off 是不判、不写，阶段 4 的 off 是不画；`typewriter=off` 时阶段 3 照原来的规矩改判淡入）。
匹配产物上 `default_all` / `dev` 等于 `show=all`，用户另给的 `show` / `hide` 照样生效（`hide` 关掉 `on` 档的组或填位）。
`name` 是最终 ASS 的文件名，字幕稿在它旁边、`.ass` 换成 `.script.ass`。
阶段 3 量好的字宽直接交给阶段 4，不再起一遍 ffmpeg。返回 `[最终 ASS, 字幕稿]`（`dev_tools/preview.py`、`scriptmatch --ass` 靠这个顺序和后缀）。
"""
from __future__ import annotations

from pathlib import Path

from flowocr.artifacts import matchedio
from flowocr.output import script
from flowocr.typeset import core

PRESETS = {"default": ("main", "off", "default", "off"), "default_all": ("all", "off", "default", "on"), "dev": ("all", "on", "dev", "on")}
"""预设 → (保留范围, why, 阶段 4 的样子, tw_half)。保留范围 `all` 在 tracks 上是 `keep=all`、在 matched 上是 `show=all`。
`tw_half`（`script.needs_half`）只在画主轨外的字的两个预设里打开，用户给的不收：`default`（含 matched 默认可见组退回画的 OCR 原文）照旧。"""
STAGE3 = ("keep", "show", "hide", "why", "lang", "layers", "tracks", "style", "ruby", "typewriter", "fade")
STAGE4 = core.LOOK_OPTIONS


def render(document: dict, output_dir, options: dict | None, preset: str) -> list[Path]:
    o = dict(options or {})
    span, why, look, half = PRESETS[preset]
    o3 = {"why": why, **{k: v for k, v in o.items() if k in STAGE3}, "tw_half": half}
    if document.get("schema") == matchedio.SCHEMA:
        if span == "all":
            o3["show"] = ",".join(["all", *matchedio.names(o3.get("show"))])
    else:
        o3.setdefault("keep", span)
    o4 = {k: v for k, v in o.items() if k in STAGE4}
    core.look_of(look, o4)                          # 选项写错了在写字幕稿之前就报
    final = None
    if o.get("name"):
        name = str(o["name"])
        o3["name"] = (name[:-4] if name.endswith(".ass") else name) + ".script.ass"
        final = Path(output_dir) / name             # 最终文件就叫给的名字（不以 .ass 结尾也不改）
    draft, _n, _items, widths = script.render_script(document, output_dir, o3, suffix=preset)
    final, _ts = core.typeset_file(draft, final, look, o4, widths=widths)
    return [final, draft]
