"""阶段 3（导出、叠加、扩展）的守卫。"""
from __future__ import annotations

import importlib  # noqa: F401
import inspect  # noqa: F401
import subprocess  # noqa: F401
import sys  # noqa: F401
import tempfile  # noqa: F401
from pathlib import Path  # noqa: F401

import math  # noqa: E402,F401
import re  # noqa: E402,F401
from guards._common import *  # noqa: F401,F403

A_DEF = "\\1a&H%02X&" % __import__("flowocr.typeset.core", fromlist=["LOOKS"]).LOOKS["default"].alpha
"""默认底板的 α tag（守卫按它切出底板的 clip，不写死数）。"""

def _erase_twin(what: str, make) -> None:
    """抹原文的擦除标记和旧 `plate=src` 的底板等价：`make(**look)` 出一份阶段 4 的 ASS，按 `plate="src"` 和抹原文（`plate="none", erase=True`）各出一份。
    擦除标记（`Comment:`、`fo-fx|erase`）要和 src 的底板（`fo-fx|plate`）逐字段相同（去掉行类型、Effect、颜色与 α），其余各行相同（`FlowOCR Typeset` 除外）。"""
    a, b = make(plate="src"), make(plate="none", erase=True)

    def norm(ln: str) -> str:
        ln = re.sub(r"^(Dialogue|Comment):", "X:", ln).replace("fo-fx|erase", "E").replace("fo-fx|plate", "E")
        return re.sub(r"\\1c&H[0-9A-F]{6}&\\1a&H[0-9A-F]{2}&", "", ln)
    pa = [norm(x) for x in a.splitlines() if ",fo-fx|plate," in x]
    pb = [norm(x) for x in b.splitlines() if ",fo-fx|erase," in x]
    ra = [x for x in a.splitlines() if ",fo-fx|plate," not in x and not x.startswith("FlowOCR Typeset")]
    rb = [x for x in b.splitlines() if ",fo-fx|erase," not in x and not x.startswith("FlowOCR Typeset")]
    bad = [k for k, v in (("标记", pa != pb), ("其余行", ra != rb), ("没有标记", not pb),
                          ("画了底板", any(",fo-fx|plate," in x for x in b.splitlines())),
                          ("标记不是 Comment", any(x.startswith("Dialogue:") and ",fo-fx|erase," in x for x in b.splitlines()))) if v]
    check(f"抹原文（{what}）：擦除标记和旧 plate=src 的底板逐字段相同、其余各行相同、不画底板", not bad, (len(pb), bad))


def _gen(ln: str) -> bool:
    """阶段 4 的生成行（Effect `fo-fx`，底板 `fo-fx|plate`）。"""
    return ",fo-fx," in ln or ",fo-fx|plate," in ln


def _disp(fill: str = "on", **tiers: str) -> dict:
    """匹配产物夹具的 `display`（显示协议）：`组名=档位`；两个保留组没给就是 `off`。"""
    tiers = {"unmatched": "off", "unfed": "off", **tiers}
    return {"groups": {g: {"tier": t, "label": g} for g, t in tiers.items()}, "fill": {"tier": fill}}


def t_extensions() -> None:
    """用户代码扩展（project-structure §6）：加载 / 核入口 / 匹配器补丁只有一份表 / 内置预设与 build_tracks 逐字节同款。"""
    print("扩展入口")
    import json

    from flowocr import extensions as X
    from flowocr.analyze.matchers import gametext
    from flowocr.output import render as R
    from flowocr.analyze import build_tracks as BT
    from flowocr.analyze import scriptmatch as SM_mod
    from flowocr.artifacts import srtio
    from flowocr.artifacts import tracksio

    check("内置预设 / 匹配器按名字加载，入口是可调用的",
          callable(X.load("default_srt", "preset").render) and callable(X.load("gametext", "matcher").match)
          and callable(X.load("gametext", "matcher").cluster_patch))
    check("内置名单列得出来", "default_srt" in X.builtin_names("preset") and "srt_main" not in X.builtin_names("preset")
          and "gametext" in X.builtin_names("matcher"))
    ex_p, ex_m = ROOT / "examples" / "preset_minimal.py", ROOT / "examples" / "matcher_minimal.py"
    check("examples 里的两个例子按文件路径加载得到", callable(X.load(str(ex_p), "preset").render)
          and callable(X.load(str(ex_m), "matcher").match) and callable(X.load(str(ex_m), "matcher").cluster_patch))
    import contextlib
    import io
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        gm = X.load("gametext", "matcher")
        w = (X.warn_unknown_keys(gm, "gametext", "--ctx", {"ref", "lang"}), X.warn_unknown_keys(gm, "gametext", "--opt", {"fuzzy"}),
             X.warn_unknown_keys(gm, "gametext", "--opt", {"layout"}), X.warn_unknown_keys(X.load(str(ex_m), "matcher"), "m", "--ctx", {"x"}),
             X.warn_unknown_keys(X.load("default_srt", "preset"), "p", "--opt", {"x"}))
    check("匹配器声明了认哪些 --ctx / --opt 键时，别的键打警告、不退出；写错边的指出该写哪边；没声明的不查",
          w == (["lang"], [], ["layout"], ["x"], []) and "layout 要写在 --ctx" in err.getvalue() and err.getvalue().count("⚠") == 3,
          (w, err.getvalue()))
    read = {}
    for name in ("gametext", "naninovel"):
        src = (ROOT / "src" / "flowocr" / "analyze" / "matchers" / f"{name}.py").read_text(encoding="utf-8")
        ctx_read = set(re.findall(r'context(?:\.get\(|\[)"(\w+)"', src)) - {"tracks_path", "argv"}
        opt_read = set(re.findall(r'\bo(?:\.get\(|\[)"(\w+)"', src))
        m = X.load(name, "matcher")
        read[name] = (ctx_read - set(m.CONTEXT_KEYS), opt_read - set(m.OPTION_KEYS), bool(ctx_read), bool(opt_read))
    check("内置匹配器代码里读的 context / options 键都在它声明的 CONTEXT_KEYS / OPTION_KEYS 里（多读一个键忘了加会被当成不认得）",
          all(r == (set(), set(), True, True) for r in read.values()), read)
    check("点分模块名和内置名加载到同一个模块",
          X.load("flowocr.output.presets.default_srt", "preset") is X.load("default_srt", "preset"))
    check("没有的内置名报 LookupError（列出有的）", raises(lambda: X.load("nope", "preset"), LookupError))
    check("种类打错报 ValueError", raises(lambda: X.load("default_srt", "presets"), ValueError))
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "bad.py").write_text("x = 1\n", encoding="utf-8")
        check("缺入口的模块报 TypeError，不冒充成功", raises(lambda: X.load(str(d / "bad.py"), "preset"), TypeError))
        check("不存在的文件报 FileNotFoundError", raises(lambda: X.load(str(d / "no.py"), "preset"), FileNotFoundError))

        # 匹配器补丁：表只在 gametext 里，build_tracks --matcher 把它套成**默认值**（计划 §5 的生效顺序）
        check("cluster_patch 的表：星铁开时间门、原神 / 绝区零 / 认不出的不开",
              gametext.cluster_patch({"tag": "hsr-s1"}) == {"region_time_gate": 2}
              and gametext.cluster_patch({"game": "starrail"}) == {"region_time_gate": 2}
              and gametext.cluster_patch({"game": "genshin"}) == {} and gametext.cluster_patch({}) == {})
        base = ["o", "--outdir", "d", "--matcher", "gametext", "--tag"]
        a_hsr = BT.apply_matcher_patch(BT.make_parser(), base + ["hsr-s1"])
        a_gi = BT.apply_matcher_patch(BT.make_parser(), base + ["gi-s1"])
        a_user = BT.apply_matcher_patch(BT.make_parser(), base + ["hsr-s1", "--region-time-gate", "0"])
        a_none = BT.apply_matcher_patch(BT.make_parser(), ["o", "--outdir", "d", "--tag", "hsr-s1"])
        a_nani = BT.apply_matcher_patch(BT.make_parser(), ["o", "--outdir", "d", "--matcher", "naninovel", "--matcher-ctx", "game=mocai"])
        a_gs = BT.apply_matcher_patch(BT.make_parser(), ["o", "--outdir", "d", "--tag", "x", "--matcher", "gametext", "--matcher-ctx", "game=starrail"])
        from flowocr.analyze import match as MA
        tdoc = {"provenance": {"matcher": {"spec": "naninovel", "ctx": {"game": "mocai", "script": "~/s", "tracks_path": "bad"}}}}
        tp = Path("x/v-tracks.json")
        c_inh, c_over = MA.context_of(tdoc, tp, [], {}, "naninovel"), MA.context_of(tdoc, tp, [], {"game": "other"}, "naninovel")
        got_ctx = (c_inh.get("game"), "script" in c_inh, c_inh["tracks_path"], c_over["game"],
                   "game" in MA.context_of(tdoc, tp, [], {}, "gametext"), "game" in MA.context_of({}, tp, [], {}, "naninovel"))
        check("建轨时给匹配器的 --matcher-ctx 记进 args（打了聚类补丁、重解析过也在）；同一个匹配器匹配、没给 --ctx game= 时只继承 game，"
              "给了以它为准；别的键（路径）不继承、盖不掉自动带的；换了匹配器、旧轨没记的不继承",
              a_nani.matcher_context == {"game": "mocai"} and a_nani.matcher_patch == {}
              and a_gs.matcher_context == {"game": "starrail"} and a_gs.matcher_patch == {"region_time_gate": 2}
              and a_none.matcher_context == {} and got_ctx == ("mocai", False, str(tp), "other", False, False), (a_nani.matcher_context, got_ctx))
        a_notag = BT.apply_matcher_patch(BT.make_parser(), ["x/hsr-s2.jsonl", "--outdir", "d", "--matcher", "gametext"])
        a_tag = BT.apply_matcher_patch(BT.make_parser(), ["x/hsr-s2.jsonl", "--outdir", "d", "--matcher", "gametext",
                                                          "--tag", "hsr-s2"])
        check("不写 --tag 和显式写同名 --tag 行为一致：补丁按生效标签（obs 文件名）认游戏（Codex 复审 P2）",
              a_notag.region_time_gate == a_tag.region_time_gate == 2
              and a_notag.matcher_patch == a_tag.matcher_patch == {"region_time_gate": 2}
              and BT.effective_tag(a_notag) == BT.effective_tag(a_tag) == "hsr-s2")
        check("生效顺序：默认 -> 匹配器补丁 -> 命令行显式覆盖（覆盖了什么记在 provenance）",
              (a_hsr.region_time_gate, a_gi.region_time_gate, a_user.region_time_gate, a_none.region_time_gate)
              == (2, 0, 0, 0)
              and a_hsr.matcher_patch == {"region_time_gate": 2} and a_hsr.matcher_overridden == {}
              and a_user.matcher_overridden == {"region_time_gate": 0} and a_none.matcher_patch == {})
        check("补丁给了解析器不认的参数名就当场报错（不静默失效）",
              raises(lambda: BT.apply_matcher_patch(BT.make_parser(), ["o", "--outdir", "d", "--matcher",
                                                                       str(ROOT / "tests" / "_badpatch.py")]),
                     SystemExit))
        check("补丁返回的是副本（调用方改了不污染下次）",
              gametext.cluster_patch({"game": "starrail"}) is not gametext.PATCHES["starrail"])
        nn = X.load("naninovel", "matcher")
        a_nn = BT.apply_matcher_patch(BT.make_parser(), ["o", "--outdir", "d", "--tag", "f1", "--matcher", "naninovel",
                                                          "--matcher-ctx", "game=mocai"])
        a_nn0 = BT.apply_matcher_patch(BT.make_parser(), ["o", "--outdir", "d", "--tag", "f1", "--matcher", "naninovel"])
        check("naninovel 没有聚类补丁（《魔裁》的按窗并带随 --main-band-unit 删了，main-runs 计划）：给不给 game=mocai 建轨参数都是默认",
              (not hasattr(nn, "cluster_patch") or nn.cluster_patch({"game": "mocai"}) == {})
              and a_nn.matcher_patch == a_nn0.matcher_patch == {}
              and {k: v for k, v in vars(a_nn).items() if not k.startswith("matcher")}
              == {k: v for k, v in vars(a_nn0).items() if not k.startswith("matcher")})

        # 最小的一份 tracks 产物：一条区域轨、两条事件（一条是这条轨判的常驻 UI）
        doc = with_main({"meta": {}, "frame_us": 500_000, "size": [1920, 1080],
               "provenance": {"main_track": "r00"},
               "regions": [{"index": 0}],
               "events": [{"id": 0, "region": 0, "t_start": 0, "t_end": 1_000_000, "text": "台词", "flags": [], "box": [100, 900, 300, 940]},
                          {"id": 1, "region": 0, "t_start": 0, "t_end": 1_000_000, "text": "UI", "flags": [], "box": [1500, 50, 1600, 80]}],
               "tracks": [{"id": "r00", "kind": "region", "region": 0, "label": "subtitle",
                           "srt": "t-region00-subtitle.srt", "ui_lines": ["UI"],
                           "cues": [{"id": "c0", "t_start": 0, "t_end": 1_000_000, "events": [0, 1]}]}]})
        tp = d / "t-tracks.json"
        doc = tracksio.dump(tp, doc)
        want = d / "want.srt"
        srtio.write_srt_blocks(want, [(0, 1_000_000, ["台词"])])
        got = X.load("default_srt", "preset").render(doc, d / "p1", {})
        check("default_srt：主轨、UI 行剔掉；默认文件名和 `flowocr-export --main` 的主轨 SRT 不同（渲到建轨目录不会把它换掉）；没有对齐判定的产物照常出",
              [p.name for p in got] == ["tracks.srt"] and got[0].name != tracksio.main_track(doc)["srt"]
              and got[0].read_bytes() == want.read_bytes(), [p.name for p in got])
        got2 = X.load("default_srt", "preset").render(doc, d / "p2", {"name": "m.srt"})
        got2b = X.load("default_srt", "preset").render(doc, d / "p2b", {"name": "m", "keep": "all"})
        check("default_srt 的 name 选项是 stem：给 m.srt 或 m 都写 m.srt，keep=all 也不另接 -all",
              [p.name for p in got2] == ["m.srt"] and got2[0].read_bytes() == want.read_bytes() and [p.name for p in got2b] == ["m.srt"])
        check("没有主轨的产物 default_srt 明确报错，不静默写空文件；不认识的选项报错",
              raises(lambda: X.load("default_srt", "preset").render({**doc, "provenance": {}}, d / "p3", {}), ValueError)
              and raises(lambda: X.load("default_srt", "preset").render(doc, d / "p3", {"srt": "on"}), ValueError))
        ex_s = ROOT / "examples" / "preset_srt_oneline.py"
        got3 = X.load(str(ex_s), "preset").render(doc, d / "p7", {})
        check("examples/preset_srt_oneline.py：换 srt_blocks 的 text 规则（一条 cue 拼成一行）",
              got3 and got3[0].read_text(encoding="utf-8").count("台词") == 1)
        rc = R.main([str(tp), "--preset", str(ex_p), "--outdir", str(d / "p4"), "--opt", "prefix=x-"])
        check("render 入口：跑文件路径给的预设、--opt 原样交给它",
              rc == 0 and (d / "p4" / "x-r00-subtitle.srt").read_bytes() == want.read_bytes())
        (d / "table.json").write_text(json.dumps({"台词": "原文"}, ensure_ascii=False), encoding="utf-8")
        m = X.load(str(ex_m), "matcher").match(doc, {}, {"table": str(d / "table.json")})
        check("示例匹配器：主轨 cue 查表换原文", m["stats"] == {"cues": 1, "hit": 1} and m["cues"][0]["ref"] == "原文")

        # ---- 用户匹配器**一路贯通到输出预设**（Codex 审计 P2：原来只证明了"模块加载得到"）----
        from flowocr.analyze import match as M
        mp = d / "m.json"
        rc = M.main([str(tp), "--matcher", str(ex_m), "--out", str(mp), "--opt", f"table={d / 'table.json'}"])
        up = d / "mypreset.py"
        up.write_text('''ACCEPTS = ("example-matched/1",)


def render(document, output_dir, options=None):
    from pathlib import Path
    p = Path(output_dir)
    p.mkdir(parents=True, exist_ok=True)
    f = p / "user.txt"
    f.write_text(chr(10).join(c["ref"] or c["raw"] for c in document["cues"]), encoding="utf-8")
    return [f]
''', encoding="utf-8")
        rc2 = R.main([str(mp), "--preset", str(up), "--outdir", str(d / "p5")])
        check("阶段 2 匹配入口 -> 阶段 3 预设：用户匹配器的产物喂得进用户预设（内置和它走同一条路）",
              rc == 0 and rc2 == 0 and json.loads(mp.read_text(encoding="utf-8"))["schema"] == "example-matched/1"
              and (d / "p5" / "user.txt").read_text(encoding="utf-8") == "原文")
        # 匹配器推荐预设（owner 2026-10-06，matcher-next 计划方案 A）：声明了就写进产物，render 不给 --preset 时照用
        rm = d / "recmatcher.py"
        rm.write_text(f"from importlib import util as _u\n_s = _u.spec_from_file_location('mm', {str(ex_m)!r})\n"
                      "_m = _u.module_from_spec(_s); _s.loader.exec_module(_m)\nmatch = _m.match\n"
                      f"PRESET = {str(up)!r}\nPRESET_OPTS = {{'k': 'v'}}\n", encoding="utf-8")
        mp2 = d / "m2.json"
        rc3 = M.main([str(tp), "--matcher", str(rm), "--out", str(mp2), "--opt", f"table={d / 'table.json'}"])
        from flowocr.provenance import portable as _portable
        rec = json.loads(mp2.read_text(encoding="utf-8")).get("provenance", {}).get("recommend")
        rc4 = R.main([str(mp2), "--outdir", str(d / "p8")])
        check("匹配器声明了 PRESET：产物 provenance.recommend 记下预设、选项和匹配器；render 不给 --preset 就用它；没声明的不记",
              rc3 == 0 and rec == {"preset": _portable(str(up.resolve())), "opts": {"k": "v"}, "by": _portable(str(rm.resolve()))}
              and rc4 == 0 and (d / "p8" / "user.txt").read_text(encoding="utf-8") == "原文"
              and "recommend" not in (json.loads(mp.read_text(encoding="utf-8")).get("provenance") or {}))
        check("显式给的 --preset 优先于推荐（推荐的预设只收 example-matched/1，显式给 matched_srt 就按 matched_srt 核 schema）",
              raises(lambda: R.main([str(mp2), "--preset", "matched_srt", "--outdir", str(d / "p9")]), SystemExit))
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            up2 = d / "mypreset2.py"
            up2.write_text(up.read_text(encoding="utf-8"), encoding="utf-8")
            R.main([str(mp2), "--preset", str(up2), "--outdir", str(d / "p10")])
        check("显式给了别的预设：照用，只提示一句匹配器推荐的是哪个（owner 2026-10-06）", "推荐的是预设" in buf.getvalue(), buf.getvalue())
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            R.main([str(mp2), "--preset", str(up), "--outdir", str(d / "p12")])
        check("显式给的就是推荐的那个（绝对路径写法）：不提示", "推荐的是预设" not in buf2.getvalue(), buf2.getvalue())
        po = d / "optpreset.py"
        po.write_text('ACCEPTS = ("example-matched/1",)\n\n\ndef render(document, output_dir, options=None):\n'
                      '    import json\n    from pathlib import Path\n    p = Path(output_dir)\n    p.mkdir(parents=True, exist_ok=True)\n'
                      '    f = p / "opts.json"\n    f.write_text(json.dumps(options, sort_keys=True), encoding="utf-8")\n    return [f]\n', encoding="utf-8")
        rm2 = d / "recmatcher2.py"
        rm2.write_text(rm.read_text(encoding="utf-8").replace(repr(str(up)), repr(str(po))).replace("{'k': 'v'}", "{'k': 'v', 'j': '1'}"),
                       encoding="utf-8")
        mp3 = d / "m3.json"
        M.main([str(tp), "--matcher", str(rm2), "--out", str(mp3), "--opt", f"table={d / 'table.json'}"])
        R.main([str(mp3), "--outdir", str(d / "p11"), "--opt", "k=w"])
        sub = d / "sub"
        sub.mkdir()
        (sub / "relmatcher.py").write_text("def match(document, context, options=None):\n    return {}\nPRESET = 'mypreset.py'\n", encoding="utf-8")
        (sub / "mypreset.py").write_text(up.read_text(encoding="utf-8"), encoding="utf-8")
        rrec = X.recommendation(X.load(str(sub / "relmatcher.py"), "matcher"), str(sub / "relmatcher.py"))
        check("推荐的预设写成相对 .py：按匹配器文件所在目录解析成固定路径再记（不随渲染时的 cwd 漂）",
              rrec["preset"] == _portable(str((sub / "mypreset.py").resolve())), rrec)
        import os
        from flowocr import paths as _paths
        cwd0 = os.getcwd()
        decoy = d / "decoy"
        (decoy / "plugins").mkdir(parents=True)
        (decoy / "plugins" / "p.py").write_text("x = 1\n", encoding="utf-8")
        try:
            os.chdir(decoy)
            rp = R.recommended_path("plugins/p.py")
        finally:
            os.chdir(cwd0)
        check("推荐里相对数据根的 .py 按数据根解析，不看 cwd（cwd 下有同名文件也不加载它）",
              rp == _paths.data_root() / "plugins" / "p.py" and R.recommended_path("~/x/p.py") == Path.home() / "x" / "p.py", rp)
        check("推荐的选项和命令行 --opt 同名时命令行的优先，其余推荐的选项照给",
              json.loads((d / "p11" / "opts.json").read_text(encoding="utf-8")) == {"j": "1", "k": "w"})
        check("内置推荐：naninovel 推荐 default + lang=cn（owner 2026-12-16）；gametext 不声明（不给 --preset 也是 default）",
              X.recommendation(X.load("naninovel", "matcher"), "naninovel") == {"preset": "default", "opts": {"lang": "cn"}, "by": "naninovel"}
              and X.recommendation(X.load("gametext", "matcher"), "gametext") is None)
        check("预设声明了 ACCEPTS 就核 schema：喂错产物当场报错，不在预设内部炸成 KeyError",
              raises(lambda: R.main([str(tp), "--preset", str(up), "--outdir", str(d / "p6")]), SystemExit)
              and raises(lambda: R.main([str(tp), "--preset", "matched_srt", "--outdir", str(d / "p6")]), SystemExit))
        from flowocr.artifacts import matchedio as MI
        check("matched 的格式只有一份实现（scriptmatch re-export artifacts 那份）",
              SM_mod.SCHEMA is MI.SCHEMA and SM_mod.load_matched is MI.load and SM_mod.body is MI.body)
        check("matched_srt 吃 matched、三个叠加预设、default 和 default_srt 两种都吃（ACCEPTS 写清楚）",
              X.load("matched_srt", "preset").ACCEPTS == (MI.SCHEMA,)
              and all(X.load(p, "preset").ACCEPTS == (tracksio.SCHEMA, MI.SCHEMA)
                      for p in ("dev", "default_all", "default_main", "default", "default_srt")))
        check("matched 校验版本：schema 不对就抛，不当成能读",
              raises(lambda: MI.validate({"schema": "flowocr-matched/1", "provenance": {}, "stats": {}, "cues": []}),
                     MI.MatchedSchemaError)
              and raises(lambda: MI.validate({"schema": MI.SCHEMA, "cues": []}), MI.MatchedSchemaError))
        no_ov = {"schema": MI.SCHEMA, "provenance": {}, "stats": {}, "cues": [], "display": _disp(dialogue="always")}
        check("叠加 ASS 的预设：产物里没有 overlay.items 就明确报错（--no-overlay 产的）；没有它的产物照常能读",
              raises(lambda: MI.validate(no_ov, need_overlay=True), MI.MatchedSchemaError) and not raises(lambda: MI.validate(no_ov)))


def t_rich_json() -> None:
    """富信息 JSON 与导出器（docs/architecture/artifacts.md）。

    要钉住的是**"一级产物只有一份、导出器只投影"**这件事本身：
    ①产物自己说得清（校验会响）；②SRT 走导出器**逐字节相同**；
    ③过滤是打标不是删——用途 1 拿得到被剔的事件。
    """
    print("tracksio / export")
    import json
    from unittest.mock import patch

    from flowocr.analyze import build_tracks as bt
    from flowocr.output import export
    from flowocr.artifacts import tracksio

    good = with_main({"tag": "t", "meta": {}, "frame_us": 500_000, "size": [100, 100],
            "provenance": {"main_track": "r00"},
            "regions": [{"index": 0, "label": "subtitle"}],
            "tracks": [{"id": "r00", "kind": "region", "region": 0, "srt": "t.srt",
                        "ui_lines": ["Auto"],
                        "cues": [{"id": "r00c0", "t_start": 0, "t_end": 1, "events": [0, 1]}]}],
            "events": [{"id": 0, "region": 0, "t_start": 0, "t_full": None, "t_end": 1,
                        "box": [0, 0, 10, 10], "text": "台詞", "conf": .9, "n_obs": 1,
                        "n_independent": 1, "flags": []},
                       {"id": 1, "region": 0, "t_start": 0, "t_full": None, "t_end": 1,
                        "box": [0, 0, 10, 10], "text": "Auto", "conf": .9, "n_obs": 1,
                        "n_independent": 1, "flags": ["ui_filtered"]}]})
    tracksio.validate({"schema": tracksio.SCHEMA, **good})
    check("正常产物过校验", True)

    def broken(mut):
        d = json.loads(json.dumps({"schema": tracksio.SCHEMA, **good}))
        mut(d)
        return raises(lambda: tracksio.validate(d), tracksio.SchemaError)

    check("**旧 schema 直接抛**，不做兼容", broken(lambda d: d.update(schema="old")))
    check("事件 id 必须就是下标", broken(lambda d: d["events"][1].update(id=7)))
    check("cue 指向不存在的事件要响", broken(lambda d: d["tracks"][0]["cues"][0]
                                            ["events"].append(9)))
    check("空 cue 要响", broken(lambda d: d["tracks"][0]["cues"][0].update(events=[])))
    check("事件的区域必须存在", broken(lambda d: d["events"][0].update(region=3)))
    check("t_full 落在 [t_start, t_end] 外要响",
          broken(lambda d: d["events"][0].update(t_full=99)))
    check("轨 id 不许重复",
          broken(lambda d: d["tracks"].append(dict(d["tracks"][0]))))

    doc = {"schema": tracksio.SCHEMA, **good}
    tr = tracksio.track(doc, "r00")
    check("SRT 投影按这条轨的 ui_lines 剔",
          [e["text"] for e in tracksio.cue_lines(doc, tr, tr["cues"][0])] == ["台詞"])
    check("**审计投影一条都不剔**（要看删了什么）",
          len(tracksio.cue_lines(doc, tr, tr["cues"][0], drop_filtered=False)) == 2)
    check("主轨由 provenance 指定，不 glob 猜", tracksio.main_track(doc)["id"] == "main" and tracksio.main_track(doc)["seed"] == 0)

    # ---- `--srt-mode body`：只有正文行切 cue（hsr 5591 s 那一段的真实事件布局，owner 2026-09-12 看预览指出）----
    S = 1_000_000

    def R(box, text, t0, t1):
        return bt.Run(box, text, int(t0 * S), int(t1 * S), 2, .9, [text])
    hsr = [R([916, 796, 1002, 844], "火花", 5583.5, 5591.0),
           R([528, 860, 1370, 887], "あいつなら、こないだゴッサム市で暴れて、CEOが牢屋にぶち込んだよ。", 5583.5, 5591.0),
           R([900, 798, 1018, 842], "不死途", 5591.0, 5596.0),
           R([776, 860, 804, 889], "知", 5591.0, 5591.5),
           R([774, 860, 1128, 887], "知ってる、捕まえたのは僕だ。", 5591.5, 5596.0),
           R([1072, 921, 1096, 951], "回", 5591.5, 5592.0), R([1074, 927, 1092, 947], "A", 5592.5, 5593.0),
           R([1075, 925, 1108, 957], "回", 5594.0, 5594.5), R([1074, 937, 1092, 957], "A", 5595.0, 5595.5),
           R([900, 798, 1020, 842], "不死途", 5597.0, 5613.0),
           R([324, 856, 1548, 889], "そう、僕が1番気になってるのが彼だ。物語のパターンは何通りもあった", 5597.0, 5608.0),
           R([680, 856, 1232, 891], "「未着」はなんらかの方法で「貪慾」に勝った。", 5608.0, 5613.0)]
    bsegs = bt.cue_segments(hsr, mode="body")
    check("**body：名牌 / 1 字首帧 / 闪烁的 ▼ 提示都不切 cue**——四句台词四条 cue（segment 档切成九条）",
          [(s / S, e / S) for s, e, _ in bsegs] == [(5583.5, 5591.0), (5591.0, 5596.0), (5597.0, 5608.0), (5608.0, 5613.0)]
          and len(bt.cue_segments(hsr, mode="segment")) > 4,
          ([(s / S, e / S) for s, e, _ in bsegs], len(bt.cue_segments(hsr, mode="segment"))))
    check("body：行按 (cy, cx) 排、名牌在正文上面；横跨两句的名牌两条 cue 都有；"
          "**只盖住这条 cue 一小段的 1–2 字碎片不挂进来**（闪烁的 ▼ 和打字机首帧 `知`）",
          [r.text for r in bsegs[1][2]] == ["不死途", "知ってる、捕まえたのは僕だ。"]
          and bsegs[2][2][0].text == bsegs[3][2][0].text == "不死途",
          [[r.text for r in seg[2]] for seg in bsegs])
    two_line = [R([0, 800, 1000, 830], "第一行のせりふです", 0, 5), R([0, 840, 1000, 870], "第二行が後から出る", 1, 5)]
    check("body：两行正文打字机（上一行先出）是一条 cue，起点是首字出现",
          [(s / S, e / S) for s, e, _ in bt.cue_segments(two_line, mode="body")] == [(0.0, 5.0)])
    check("body：没有名牌的纯标点台词自己成条（不会因为不是锚就消失）",
          [(s / S, e / S) for s, e, _ in bt.cue_segments([R([400, 850, 500, 880], "……", 0, 2)], mode="body")] == [(0.0, 2.0)])
    uid = [R([0, 1040, 140, 1070], "UID:800076807", 0, 20)] + [R([300, 850, 1500, 880], f"台詞その{k}です", 2 + 5 * k, 6 + 5 * k) for k in range(3)]
    check("body：角落里 x 不重叠的水印不算『在正文上方』，正文照样各自成条",
          len([seg for seg in bt.cue_segments(uid, mode="body") if any(r.text.startswith("台詞") for r in seg[2])]) == 3)
    short_reply = [R([900, 800, 1000, 840], "カチーナ", 0, 10),
                   R([850, 860, 950, 890], "はあ…", 0, 3.5),
                   R([500, 860, 1400, 890], "また次回、どうにかして勝つ方法を考えるしかないかな。", 3, 10),
                   R([1200, 860, 1260, 890], "15m", 5, 5.5), R([1200, 860, 1260, 890], "15m", 7, 7.5)]
    sr = bt.cue_segments(short_reply, mode="body")
    check("body：1–2 字的短台词只和下一句首尾挨着（末帧补的半个间隔）时自成一条，不被下一句吞掉；"
          "闪烁的 3 字 HUD（15m）盖不住半段，不挂进 cue",
          [(s / S, e / S) for s, e, _ in sr] == [(0.0, 3.0), (3.0, 10.0)]
          and [r.text for r in sr[0][2]] == ["カチーナ", "はあ…"]
          and [r.text for r in sr[1][2]] == ["カチーナ", "また次回、どうにかして勝つ方法を考えるしかないかな。"],
          [((s / S, e / S), [r.text for r in a]) for s, e, a in sr])
    hud = [R([900, 800, 1000, 840], "パイモン", 10, 14),
           R([500, 850, 1400, 880], "見ろ。壁にいろいろ落書きされてるぞ。", 10, 14),
           R([1300, 890, 1420, 920], "Lv.90", 0, 60)]
    hs = [a for a in bt.cue_segments(hud, mode="body") if any(r.text.startswith("見ろ") for r in a[2])]
    check("body：正文底下压着常驻 HUD（`Lv.90` 挂几十秒）时，正文仍是锚、自成一条 cue",
          [(s / S, e / S) for s, e, _ in hs] == [(10.0, 14.0)], [(s / S, e / S, [r.text for r in a]) for s, e, a in hs])
    punct = [R([900, 800, 1000, 840], "ムアラニ", 0, 20), R([850, 850, 950, 880], "…!!!", 8, 10)]
    punct[1].n_obs = 4
    check("body：名牌底下的纯标点短台词（读到过 ≥3 次）盖不住半段也留在 cue 里",
          any(r.text == "…!!!" for _, _, a in bt.cue_segments(punct, mode="body") for r in a))
    body_box, full_box = [776, 860, 804, 889], [774, 860, 1128, 887]
    check("打字机 1 字首帧：默认 2 字门接不上；`--typewriter-min-chars 1` 接上，但 1 个字必须逐字相同",
          not bt.typewriter_growth(body_box, "知", full_box, "知ってる、捕まえたのは僕だ。")
          and bt.typewriter_growth(body_box, "知", full_box, "知ってる、捕まえたのは僕だ。", min_chars=1)
          and not bt.typewriter_growth(body_box, "如", full_box, "知ってる、捕まえたのは僕だ。", min_chars=1))

    # ---- 回抠刷新 cue 边界：**不许把切分丢掉**（segment 档最容易发作）----
    # 常驻 `Auto` 挂 40 秒，20 条台词各 2 秒：segment 在每个首尾边界切一刀，
    # 于是 `Auto` 同时是 20 条 cue 的成员。按"成员生命周期 min/max"重算的话，
    # 20 条字幕会**全部变成 0–40 秒**——`--srt-only` 也会触发。
    runs = [bt.Run([0, 0, 100, 20], "Auto", 0, 40_000_000, 80, .9, ["Auto"])]
    runs += [bt.Run([0, 40, 400, 60], f"台词{i}", i * 2_000_000, (i + 1) * 2_000_000,
                    4, .9, [f"台词{i}"]) for i in range(20)]
    segs = bt.cue_segments(runs, mode="segment")
    eid = {}
    evs = []
    for i, r in enumerate(runs):
        eid[id(r)] = i
        evs.append(bt.event_dict(r, i, 0))
    seg_doc = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {}, "frame_us": 500_000,
               "size": [1000, 1000], "provenance": {"main_track": "r00"},
               "regions": [{"index": 0, "label": "subtitle"}],
               "tracks": [{"id": "r00", "kind": "region", "region": 0, "label": "subtitle",
                           "srt": "t-region00-subtitle.srt", "ui_lines": [],
                           "cues": bt.cues_from_segments("r00", segs, eid)}],
               "events": evs})
    before = [(c["t_start"], c["t_end"]) for c in seg_doc["tracks"][0]["cues"]]
    tracksio.refresh_cue_bounds(seg_doc)
    after = [(c["t_start"], c["t_end"]) for c in seg_doc["tracks"][0]["cues"]]
    check("**时间没变时，刷新不许动 cue 的切分边界**（常驻行不该把每条撑成整段）",
          after == before, f"{before[:2]} -> {after[:2]}")

    # 真回抠了：某条台词的边界挪动半个采样间隔，cue 的边界要跟着挪。
    # **配对靠回抠前的快照**——`before` 记的是"当初谁和这条 cue 的边界重合"。
    snap = tracksio.event_times(seg_doc)
    seg_doc["events"][1]["t_start"] -= 250_000
    seg_doc["events"][1]["t_end"] += 250_000
    tracksio.refresh_cue_bounds(seg_doc, snap)
    moved = [(c["t_start"], c["t_end"]) for c in seg_doc["tracks"][0]["cues"]]
    # 起点只有台词0一个来源 → 跟着挪；终点 2.0 s 上还有"台词1 开始"这个来源没动，
    # **共享切点取最早的那个证据**，所以留在 2.0 s（tracksio 里写了这个取舍）。
    check("回抠挪了成员边界，cue 跟着挪（且只挪那一条）",
          moved[0] == (before[0][0] - 250_000, before[0][1])
          and moved[2:] == before[2:], f"{moved[:3]}")
    check("**cue 首尾不许倒挂**（每个切点各自配对，必须再夹一道单调）",
          all(c["t_start"] <= c["t_end"] for c in seg_doc["tracks"][0]["cues"]))
    # **没有快照就一个边界都不许动**：那时无从知道是谁生成了这条边界，
    # 猜（min/max 或容差窗）就会把切分毁掉。
    seg_doc["events"][3]["t_end"] += 250_000
    keep = [(c["t_start"], c["t_end"]) for c in seg_doc["tracks"][0]["cues"]]
    tracksio.refresh_cue_bounds(seg_doc)
    check("**没给快照时不动边界**",
          [(c["t_start"], c["t_end"]) for c in seg_doc["tracks"][0]["cues"]] == keep)

    # **相邻两段共享同一个切点，回抠之后必须还共享**（第二轮复审）：
    # "B 消失"既是前段的终点、也是后段的起点，可后段的成员里已经没有 B 了——
    # 逐 cue 配对时后段的起点就不动，于是 A 在交界处重复显示 0.25 秒。
    A = bt.Run([0, 0, 100, 20], "A", 0, 10_000_000, 20, .9, ["A"])
    B = bt.Run([0, 40, 100, 60], "B", 0, 2_000_000, 4, .9, ["B"])
    two = bt.cue_segments([A, B], mode="segment")
    ids = {id(A): 0, id(B): 1}
    doc3 = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {}, "frame_us": 500_000,
            "size": [1000, 1000], "provenance": {"main_track": "r00"},
            "regions": [{"index": 0, "label": "subtitle"}],
            "tracks": [{"id": "r00", "kind": "region", "region": 0, "label": "subtitle",
                        "srt": "t.srt", "ui_lines": [],
                        "cues": bt.cues_from_segments("r00", two, ids)}],
            "events": [bt.event_dict(A, 0, 0), bt.event_dict(B, 1, 0)]})
    snap3 = tracksio.event_times(doc3)
    doc3["events"][1]["t_end"] = 2_250_000          # B 的消失点回抠到 2.25 s
    tracksio.refresh_cue_bounds(doc3, snap3)
    cs = doc3["tracks"][0]["cues"]
    check("**相邻段的共同切点一起挪**（否则交界处会重复显示）",
          cs[0]["t_end"] == cs[1]["t_start"] == 2_250_000,
          f"{cs[0]['t_end']} / {cs[1]['t_start']}")

    # **一条 cue 的边界只认它自己的成员**（第三轮复审）：只按"旧时间戳相同"合并的话，
    # 别的轨、别的 cue 里碰巧同一时刻开始/结束的事件会被当成同一个切点。
    def two_track_doc(mode):
        x = bt.Run([0, 0, 100, 20], "A", 1_000_000, 2_000_000, 2, .9, ["A"])
        y = bt.Run([0, 40, 100, 60], "B", 1_000_000, 2_000_000, 2, .9, ["B"])
        return x, y, with_main({
            "schema": tracksio.SCHEMA, "tag": "t", "meta": {}, "frame_us": 500_000,
            "size": [1000, 1000], "provenance": {"main_track": "r00"},
            "regions": [{"index": 0, "label": "subtitle"}, {"index": 1, "label": "subtitle"}],
            "tracks": [{"id": "r00", "kind": "region", "region": 0, "label": "subtitle",
                        "srt": "a.srt", "ui_lines": [],
                        "cues": bt.cues_from_segments("r00", bt.cue_segments([x], mode=mode),
                                                      {id(x): 0})},
                       {"id": "r01", "kind": "region", "region": 1, "label": "subtitle",
                        "srt": "b.srt", "ui_lines": [],
                        "cues": bt.cues_from_segments("r01", bt.cue_segments([y], mode=mode),
                                                      {id(y): 1})}],
            "events": [bt.event_dict(x, 0, 0), bt.event_dict(y, 1, 1)]})

    _, _, dd = two_track_doc("segment")
    snap4 = tracksio.event_times(dd)
    dd["events"][0]["t_start"], dd["events"][0]["t_end"] = 750_000, 2_250_000   # 只回抠 r00
    tracksio.refresh_cue_bounds(dd, snap4)
    c00, c01 = dd["tracks"][0]["cues"][0], dd["tracks"][1]["cues"][0]
    check("**只回抠一条轨，另一条不许跟着变**",
          (c01["t_start"], c01["t_end"]) == (1_000_000, 2_000_000),
          f"r01 变成了 {c01['t_start']}–{c01['t_end']}")
    check("**本轨的终点修正不许被别人压掉**",
          (c00["t_start"], c00["t_end"]) == (750_000, 2_250_000),
          f"r00 是 {c00['t_start']}–{c00['t_end']}")

    # `raw` 档：同轨两条**各自**回抠，起点相同不等于同一个切点
    c = bt.Run([0, 0, 100, 20], "C", 1_000_000, 2_000_000, 2, .9, ["C"])
    d = bt.Run([0, 40, 100, 60], "D", 1_000_000, 3_000_000, 4, .9, ["D"])
    ids2 = {id(c): 0, id(d): 1}
    raw_doc = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {}, "frame_us": 500_000,
               "size": [1000, 1000], "provenance": {"main_track": "r00"},
               "regions": [{"index": 0, "label": "subtitle"}],
               "tracks": [{"id": "r00", "kind": "region", "region": 0, "label": "subtitle",
                           "srt": "a.srt", "ui_lines": [],
                           "cues": bt.cues_from_segments(
                               "r00", bt.cue_segments([c, d], mode="raw"), ids2)}],
               "events": [bt.event_dict(c, 0, 0), bt.event_dict(d, 1, 0)]})
    snap5 = tracksio.event_times(raw_doc)
    raw_doc["events"][0]["t_start"] = 750_000
    raw_doc["events"][1]["t_start"] = 1_250_000
    tracksio.refresh_cue_bounds(raw_doc, snap5)
    got = [(x["t_start"], x["t_end"]) for x in raw_doc["tracks"][0]["cues"]]
    check("**raw 档：起点相同不等于同一个切点**（两条各回各的）",
          sorted(x[0] for x in got) == [750_000, 1_250_000], got)
    check("**同屏的两条 cue 不许被夹成首尾相接**（它们本来就重叠）",
          max(x[1] for x in got) == 3_000_000, got)

    # **首尾相接的独立字幕不算共享切点**（第四轮复审）：判据是"有成员跨过切点"，
    # 不是"旧时间戳相接"。A 0–2 s、B 2–4 s，回抠说 A 1.8 s 消失、B 1.9 s 出现——
    # 中间那 0.1 s 屏幕本来就是空的，绑成一个切点就会**在空白期提前显示**。
    for mode in ("cue", "raw", "segment"):
        A2 = bt.Run([0, 0, 100, 20], "A", 0, 2_000_000, 4, .9, ["A"])
        B2 = bt.Run([0, 0, 100, 20], "B", 2_000_000, 4_000_000, 4, .9, ["B"])
        ids3 = {id(A2): 0, id(B2): 1}
        gap_doc = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {}, "frame_us": 500_000,
                   "size": [1000, 1000], "provenance": {"main_track": "r00"},
                   "regions": [{"index": 0, "label": "subtitle"}],
                   "tracks": [{"id": "r00", "kind": "region", "region": 0,
                               "label": "subtitle", "srt": "a.srt", "ui_lines": [],
                               "cues": bt.cues_from_segments(
                                   "r00", bt.cue_segments([A2, B2], mode=mode), ids3)}],
                   "events": [bt.event_dict(A2, 0, 0), bt.event_dict(B2, 1, 0)]})
        snap6 = tracksio.event_times(gap_doc)
        gap_doc["events"][0]["t_end"] = 1_800_000
        gap_doc["events"][1]["t_start"] = 1_900_000
        tracksio.refresh_cue_bounds(gap_doc, snap6)
        gg = [(c["t_start"], c["t_end"]) for c in gap_doc["tracks"][0]["cues"]]
        check(f"**{mode} 档：相接但没有共同成员的两条，各回各的边界**"
              "（否则空白期就提前显示了）",
              sorted(gg) == [(0, 1_800_000), (1_900_000, 4_000_000)], gg)

    # 起点口径是**投影**，不是产物里的状态：存了 full 就切不回 first 的那个坑
    ev = doc3["events"][0]
    ev["t_full"] = 1_600_000
    ev["t_start"] = 1_000_000
    cue0 = cs[0]
    evs0 = [doc3["events"][i] for i in cue0["events"]]
    check("full 起点取成员 t_full 的最大值",
          tracksio.cue_start(cue0, evs0, "full") == 1_600_000)
    check("**再切回 first 还能回到首字**（full 不许写回 cue）",
          tracksio.cue_start(cue0, evs0, "first") == cue0["t_start"])

    # 端到端：build_tracks 只写 tracks.json；导出器写的 SRT 和内存里的投影（`tracksio.track_cues`）逐条相同
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        meta = {"width": 1000, "height": 1000, "sample_fps": 2, "video": "synthetic"}
        rows = []
        for i in range(40):
            t = i * 500_000
            rows.append({"t_us": t, "box": [100, 800, 700, 840],
                         "text": "ずっと同じ台詞です", "conf": .95})
            rows.append({"t_us": t, "box": [20, 20, 80, 40], "text": "Auto", "conf": .95})
            for k, txt in enumerate(("第一行文字", "第二行文字", "第三行文字")):
                y = 700 - i * 24 + k * 40
                rows.append({"t_us": t, "box": [100, y, 400, y + 30], "text": txt, "conf": .9})
        (d / "obs.jsonl").write_text(
            "\n".join(json.dumps(x) for x in [{"_meta": meta}, *rows]), encoding="utf-8")
        import contextlib
        import io
        with patch.object(sys, "argv", ["build_tracks.py", str(d / "obs.jsonl"), "--outdir",
                                        str(d), "--tag", "t", "--ui-min-support", "5"]), \
                contextlib.redirect_stdout(io.StringIO()):
            bt.main()
        built = sorted(p.relative_to(d).as_posix() for p in d.rglob("*.srt"))
        doc2 = tracksio.load(d / "t-tracks.json")
        check("**建轨（阶段 2）不写 SRT**（owner 2026-12-04）", not built, built)
        sub = d / "sub"
        sub.mkdir()
        lines = ("今日はいい天気ですね", "そうだね散歩に行こう", "どこへ行きましょうか", "公園がいいと思います", "それじゃ行きましょう")
        rows2 = [{"t_us": i * 500_000, "box": [300, 900, 1500, 950], "text": lines[i // 8], "conf": .95} for i in range(40)]
        rows2 += [{"t_us": i * 500_000, "box": [20, 20, 80, 40], "text": "Auto", "conf": .95} for i in range(40)]
        (sub / "obs.jsonl").write_text("\n".join(json.dumps(x) for x in [{"_meta": {**meta, "width": 1920, "height": 1080}}, *rows2]),
                                       encoding="utf-8")
        with patch.object(sys, "argv", ["build_tracks.py", str(sub / "obs.jsonl"), "--outdir", str(sub), "--tag", "t",
                                        "--ui-min-support", "5"]), contextlib.redirect_stdout(io.StringIO()):
            bt.main()
        sdoc = tracksio.load(sub / "t-tracks.json")
        mt = tracksio.main_track(sdoc)
        with contextlib.redirect_stdout(io.StringIO()):
            export.main([str(sub / "t-tracks.json"), "--main"])
        subs = sorted(q.relative_to(sub).as_posix() for q in sub.rglob("*.srt"))
        check("主轨总是 `kind=main` 的一条（种子只有一块区域时也是）：导出成 `<tag>-main.srt`；`flowocr-export --main` 只写它；"
              "provenance 记主轨导出的条数",
              mt is not None and mt["kind"] == "main" and mt["srt"] == "t-main.srt" and subs == ["t-main.srt"]
              and sdoc["provenance"]["main_cues"] == srtio.count_cues(sub / "t-main.srt") > 0,
              (mt and (mt["kind"], mt["srt"]), sdoc["provenance"].get("main_cues"), subs))
        cli_out = []
        for key in ("main_track", "main_srt"):
            try:
                with contextlib.redirect_stdout(io.StringIO()) as buf:
                    tracksio._main([str(sub / "t-tracks.json"), key])
                cli_out.append(buf.getvalue().strip())
            except SystemExit as e:
                cli_out.append(f"exit:{e}")
        check("`python -m flowocr.artifacts.tracksio <tracks> <字段>`：有的照打；没有的字段报错退出、不打空串（旧写法 `main_srt` 给出改法）",
              cli_out[0] == mt["id"] and cli_out[1].startswith("exit:") and "main_track" in cli_out[1], cli_out)
        redo = d / "redo"
        redo.mkdir()
        got_ex = export.export_srt(doc2, redo)
        same = [tracksio.track_cues(doc2, tr) == srtio.read_srt(redo / tr["srt"]) for tr in doc2["tracks"]]
        check("**每条轨：导出器写的 SRT 读回来和内存投影 `tracksio.track_cues` 逐条相同**（程序读主轨不必落文件）",
              len(got_ex) == len(doc2["tracks"]) >= 2 and all(same)
              and tracksio.main_cues(sdoc) == srtio.read_srt(sub / "t-main.srt"),
              (len(got_ex), same))
        try:
            tracksio.main_cues(doc2, "无主轨")
            no_main = "没报错"
        except SystemExit as e:
            no_main = str(e)
        check("没有主轨时 `tracksio.main_cues` 报错退出（不当成空轨往下算）",
              tracksio.main_track(doc2) is None and "没有主轨" in no_main, no_main)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                export.main([str(d / "t-tracks.json"), "--track", "nope", "--outdir", str(redo)])
            no_track = "没报错"
        except SystemExit as e:
            no_track = str(e)
        check("`flowocr-export --track` 给了不存在的轨：报错退出，不静默出空", "没有这条轨" in no_track, no_track)
        check("provenance 并进了同一份 JSON，不再单独一个文件",
              "provenance" in doc2 and not (d / "t-provenance.json").exists())
        from flowocr.analyze import textbox as TB
        vp_runs = {}
        for name, extra in (("vp", ["--viewport", "0,0,976,549"]), ("vp-out", ["--viewport", "100,500,976,549"])):
            (d / name).mkdir()
            try:
                with patch.object(sys, "argv", ["build_tracks.py", str(d / "obs.jsonl"), "--outdir", str(d / name), "--tag", "t",
                                                "--ui-min-support", "5", *extra]), contextlib.redirect_stdout(io.StringIO()):
                    bt.main()
                vp_runs[name] = tracksio.load(d / name / "t-tracks.json")
            except SystemExit as e:
                vp_runs[name] = str(e)
        check("建轨的 --viewport：只记进 provenance（产物别处和不给时相同），匹配时 recorded_viewport 读回 x,y,w,h；出了录像画面当场报错；不进默认指纹",
              vp_runs["vp"]["provenance"]["viewport"] == [0, 0, 976, 549] and tracksio.recorded_viewport(vp_runs["vp"]) == "0,0,976,549"
              and tracksio.recorded_viewport(doc2) is None and "viewport" not in doc2["provenance"]
              and vp_runs["vp"]["events"] == doc2["events"] and vp_runs["vp"]["regions"] == doc2["regions"]
              and "出了录像画面" in vp_runs["vp-out"] and "viewport" in bt.RUN_SPECIFIC,
              (vp_runs["vp"]["provenance"].get("viewport"), vp_runs["vp-out"]))
        # **全是沿用票时 n_independent = 0**，不许回退成 n_obs——那正好把
        # "这条一次都没被重新识别过"抹掉，而下游要的就是这件事（audit-4 C4）。
        allr = bt.Run([0, 0, 10, 10], "x", 0, 1_000_000, 3, .9, ["x"] * 3,
                      reused=[True, True, True])
        check("**全是沿用票时 n_independent 是 0**",
              bt.event_dict(allr, 0, 0)["n_independent"] == 0)
        halfr = bt.Run([0, 0, 10, 10], "x", 0, 1_000_000, 4, .9, ["x"] * 4,
                       reused=[False, True, False, True])
        check("有独立票时照常数", bt.event_dict(halfr, 0, 0)["n_independent"] == 2)
        check("会动的事件带轨迹，不动的只有一个框",
              all(len(e.get("boxes", [])) > 1 for e in doc2["events"] if "moving" in e["flags"])
              and all("boxes" not in e for e in doc2["events"] if "moving" not in e["flags"]))
        check("build_tracks 给每个区域写了对齐判定和依据（叠加导出只照着锚边）",
              doc2["regions"] and all(r["align"] in tracksio.ALIGNS and r["align_how"]["by"] in ("stats", "vote", "none")
                                      for r in doc2["regions"]))
        from flowocr.output import layout as LY
        from flowocr.output import script as SC
        n_dev = render_overlay(d / "dev.ass", SC.tracks_items(doc2, "all"), doc2, "dev")
        text = (d / "dev.ass").read_text(encoding="utf-8")
        # 条数契约：**不动的事件**底板 + 正文 + 编号各一条；会动的**按轨迹分段**，每段各一套——
        # 一条从首点到末点的 `\move` 会把停顿和步进抹成匀速滑（运动形态审计要看的恰恰是这个）。
        # 阶段 4 按字幕稿里的起止（厘秒）切段
        segs = sum(len(LY.motion_segments(e.get("boxes") if "moving" in e["flags"] else None,
                                          -(-e["t_start"] // 10_000) * 10_000, e["t_end"] // 10_000 * 10_000))
                   for e in doc2["events"])
        check("dev 叠加：每个事件只画一次，底板 / 正文 / 编号各一条 × 轨迹段数（不动的就是 1 段）",
              text.count("\nDialogue: 1,") == segs and text.count("\nDialogue: 2,") == segs
              and sum(n_dev[k] for k in ("line", "name")) == len(doc2["events"]), (text.count("\nDialogue: 1,"), segs))
        check("dev 叠加：Actor（Name 字段）带事件的区域号（Aegisub 里能按它排序、挑行）",
              all(ln.split(",")[4].startswith("r") for ln in text.splitlines() if ln.startswith("Dialogue:")))
        check("叠加 ASS 的 PlayRes 就是视频尺寸", "PlayResX: 1000" in text)
    one = [[0, [0, 0, 10, 10]], [1_000_000, [100, 0, 110, 10]]]
    half = LY.motion_segments(one, 0, 500_000)
    # 轨迹段被裁一半时端点要**插值**：照搬原端点的话，半段时间里会把整段位移重播一遍
    check("**裁一半的位移段，端点跟着插值**（不是重播整段）",
          len(half) == 1 and LY.pos_tag(0, 0, half[0], (0, 0)) == "\\move(0,0,50,0,0,500)", half)
    check("不裁的时候还是整段；不动的事件一段、用 \\pos",
          LY.pos_tag(0, 0, LY.motion_segments(one, 0, 1_000_000)[0], (0, 0)) == "\\move(0,0,100,0,0,1000)"
          and LY.motion_segments(None, 0, 9) == [(0, 9, None, None)]
          and LY.pos_tag(3, 4, (0, 9, None, None), (0, 0)) == "\\pos(3,4)")
    # 回抠把起点量到首个采样点之前：轨迹之前那一截停在首点画，不能漏（原来只补了尾巴，开头 0.05–0.5 s 原文裸露）
    late = [[300_000, [0, 0, 10, 10]], [800_000, [100, 0, 110, 10]]]
    check("起点早于轨迹首点：开头那一截停在首点画，接着按轨迹走、尾巴停在末点（头尾对称）",
          LY.motion_segments(late, 100_000, 1_000_000)
          == [(100_000, 300_000, (0, 0), (0, 0)), (300_000, 800_000, (0, 0), (100, 0)), (800_000, 1_000_000, (100, 0), (100, 0))]
          and LY.motion_segments(late, 0, 200_000) == [(0, 200_000, (0, 0), (0, 0))],
          (LY.motion_segments(late, 100_000, 1_000_000), LY.motion_segments(late, 0, 200_000)))
    check("在动的元素按它在条目框里的偏移跟着轨迹走（底板、正文、编号一起挪）",
          LY.pos_tag(5, 2, (0, 1000, (10, 0), (20, 0)), (0, 0)) == "\\move(15,2,25,2,0,1)")
    # 字号换算：**量出来的**（`output-format-plan（已归档）` §3.1，探针 一次性探针 probe_ass_fontsize.py）。
    # 写死一个数会让 overlay 的字比框小一大截
    check("叠加用的字体有自己量出来的换算比例，且 > 1（Fontsize 必然大于字形像素高）",
          set(export.FONT_H_RATIO) == {export.FONT_CN} and export.FONT_H_RATIO[export.FONT_CN] > 1,
          export.FONT_H_RATIO)
    check("ASS、SRT 的时刻都向下取整到整厘秒，负数记 0",
          [export.ass_time(1_234_567), srtio.fmt_ts_us(1_234_567), srtio.fmt_ts_us(3_725_999_999), srtio.fmt_ts_us(-7)]
          == ["0:00:01.23", "00:00:01,230", "01:02:05,990", "00:00:00,000"],
          [export.ass_time(1_234_567), srtio.fmt_ts_us(3_725_999_999)])
    # issue #1：起止是帧首时刻。写出去再读回来，按 libass 的规则（帧时刻截到毫秒、Start ≤ t 才画）还得从同一帧起画；
    # SRT 另要经得起编辑器读入时把毫秒截断或四舍五入到厘秒（Aegisub 3.2 截断、3.3 起四舍五入）
    import bisect
    from fractions import Fraction
    readers = {"ASS": lambda us: round(srtio._parse_ass_time(export.ass_time(us)) * 1000),
               "SRT 截断": lambda us: round(srtio.parse_srt(f"1\n{srtio.fmt_ts_us(us)} --> 99:00:00,000\nx\n", "t")[0].start * 1000) // 10 * 10,
               "SRT 四舍五入": lambda us: (round(srtio.parse_srt(f"1\n{srtio.fmt_ts_us(us)} --> 99:00:00,000\nx\n", "t")[0].start * 1000) + 5) // 10 * 10}
    off = []
    for fps in (Fraction(24000, 1001), 25, Fraction(30000, 1001), 30, 50, Fraction(60000, 1001), 60, 90):
        frame_ms = [int(k * 1000 / fps) for k in range(2400)]
        for k in range(1, len(frame_ms), 7):
            us = int(k * 1_000_000 / fps)
            off += [(float(fps), k, name) for name, read in readers.items() if bisect.bisect_left(frame_ms, read(us)) != k]
    check("帧首时刻写成 ASS / SRT 后仍从同一帧起画：24–90 fps，编辑器截断或四舍五入到厘秒都一样（issue #1）", not off, off[:5])
    check("花括号不会被当成覆盖标签", "{" not in export.ass_text("a{b}c"))


def t_overlay_style() -> None:
    """叠加样式（overlay-style 计划）：对齐判据、锚点、三个预设的保留集合、编号不影响正文、效果的门。"""
    print("叠加样式")
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr import extensions as X
    from flowocr.analyze import align as AL
    from flowocr.artifacts import tracksio
    from flowocr.output import export
    from flowocr.output import layout as LY
    from flowocr.output import render as R
    from flowocr.output import script as OV
    from flowocr.typeset import core as TS

    def ev(i, box, t0=0, t1=1_000_000, region=0, flags=(), text="あいうえお", **kw):
        return {"id": i, "region": region, "t_start": t0, "t_end": t1, "box": list(box), "text": text,
                "flags": list(flags), **kw}

    # ---- 对齐判据：区域统计 ----
    lefts = [ev(i, [100, 40 * i, 300 + 90 * i, 40 * i + 30]) for i in range(6)]
    centers = [ev(i, [960 - 100 - 45 * i, 40 * i, 960 + 100 + 45 * i, 40 * i + 30]) for i in range(6)]
    rights = [ev(i, [1500 - 200 - 90 * i, 40 * i, 1500, 40 * i + 30]) for i in range(6)]
    same_w = [ev(i, [100, 40 * i, 700, 40 * i + 30]) for i in range(6)]
    check("对齐·区域统计：左沿齐 → left、中心齐 → center、右沿齐 → right",
          [AL.by_stats(x)[0] for x in (lefts, centers, rights)] == ["left", "center", "right"])
    check("对齐·区域统计：行宽几乎不变（三条边一样稳）、样本太少都判不出，交给投票",
          AL.by_stats(same_w)[0] is None and AL.by_stats(lefts[:4]) == (None, None))
    # ---- 成对投票（owner 的"上下附近左边界一致"） ----
    full, short_l, short_c = [100, 800, 700, 830], [100, 840, 400, 870], [250, 840, 550, 870]
    check("对齐·成对投票：左沿齐中心不齐 → left；中心齐两沿不齐 → center；等宽的一对不投",
          AL.pair_vote(full, short_l) == "left" and AL.pair_vote(full, short_c) == "center"
          and AL.pair_vote(full, [100, 840, 700, 870]) is None)
    # 排满的左对齐文本框：大多数行等宽（统计判不出），两条 cue 的末行短、左沿齐 → 投票 left
    box_evs = [ev(i, full, t0=10_000_000 * i, t1=10_000_000 * i + 5) for i in range(8)]
    box_evs += [ev(8 + k, full, t0=100_000_000 + k * 10_000_000, t1=100_000_000 + k * 10_000_000 + 5) for k in range(2)]
    box_evs += [ev(10 + k, short_l, t0=100_000_000 + k * 10_000_000, t1=100_000_000 + k * 10_000_000 + 5) for k in range(2)]
    got, how = AL.judge(box_evs, [])
    check("对齐·统计判不出时投票定区域（排满的左对齐文本框，两条多行 cue 的末行短）",
          got == "left" and how["by"] == "vote" and how["votes"] == {"left": 2}, (got, how))
    def pair(i, t, other):
        return [ev(i, full, t0=t, t1=t + 5), ev(i + 1, other, t0=t, t1=t + 5)]
    base = [ev(i, full, t0=10_000_000 * i, t1=10_000_000 * i + 5) for i in range(20)]
    one_vote = base + pair(100, 900_000_000, short_l)
    tie = one_vote + pair(102, 910_000_000, short_l) + pair(104, 920_000_000, short_c) + pair(106, 930_000_000, short_c)
    check("对齐·1 票不算、2 : 2 平局居中（都记成 none）",
          AL.judge(one_vote, [])[0] == "center" and AL.judge(one_vote, [])[1]["by"] == "none"
          and AL.judge(tie, [])[0] == "center" and AL.judge(tie, [])[1]["by"] == "none")
    check("对齐·名牌不进统计但能当投票的邻居（名牌 + 单行正文左沿齐）",
          AL.judge([ev(0, full, t0=0, t1=5), ev(1, full, t0=10, t1=15)],
                   [ev(9, [100, 760, 250, 790], t0=0, t1=5, flags=["nameplate"]),
                    ev(8, [100, 760, 250, 790], t0=10, t1=15, flags=["nameplate"])])[0] == "left")
    check("对齐·在动 / 滚动 / 名牌 / UI 的事件不进区域统计",
          not any(AL.usable(ev(0, full, flags=[f])) for f in ("moving", "scrolling", "nameplate", "ui_footprint")))
    bad = {"schema": tracksio.SCHEMA, "meta": {}, "frame_us": 1, "size": [1, 1], "provenance": {}, "tracks": [],
           "events": [], "regions": [{"index": 0, "align": "middle", "align_how": {}}]}
    check("tracksio：align 取值不对就抛；没有 align 的旧产物照常能读",
          raises(lambda: tracksio.validate(bad), tracksio.SchemaError)
          and not raises(lambda: tracksio.validate({**bad, "regions": [{"index": 0}]})))

    # ---- 锚点 ----
    rows_half = [[100, 0, 900, 30], [300, 40, 500, 70]]          # 第二行被剔掉半截（真实是 300–700）
    check("锚点·matched 多行：居中取最宽那行的中心（半截的行不带歪），左 / 右取最外的沿",
          LY.anchor_axis(rows_half, "center", True) == [500, 500]
          and LY.anchor_axis(rows_half, "left", True) == [100, 100]
          and LY.anchor_axis(rows_half, "right", True) == [900, 900])
    check("锚点·tracks 一行：取这一行自己的框",
          LY.anchor_axis(rows_half, "center", False) == [500, 400] and LY.anchor_axis(rows_half, "left", False) == [100, 300])

    # ---- tracks 的三种保留集合 ----
    evs = [ev(0, [100, 900, 700, 930], region=0), ev(1, [100, 940, 400, 970], region=0),
           ev(2, [10, 10, 60, 30], region=1, text="HP"), ev(3, [100, 860, 200, 890], region=1, flags=["nameplate"], text="名前"),
           ev(4, [800, 500, 900, 530], region=1, text="UI", flags=["ui_footprint"])]
    doc = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {"src_fps": 30.0}, "frame_us": 500_000, "size": [1920, 1080],
           "provenance": {"main_track": "r00"},
           "regions": [{"index": 0, "align": "left", "align_how": {"by": "stats"}},
                       {"index": 1, "align": "center", "align_how": {"by": "none"}}],
           "events": evs,
           "tracks": [{"id": "r00", "kind": "region", "region": 0, "srt": "a.srt", "ui_lines": [],
                       "cues": [{"id": "r00c0", "t_start": 0, "t_end": 5, "events": [0, 1]},
                                {"id": "r00c1", "t_start": 5, "t_end": 9, "events": [1]}]},   # segment 模式：同一事件在两条 cue
                      {"id": "r01", "kind": "region", "region": 1, "srt": "b.srt", "ui_lines": ["HP"],
                       "cues": [{"id": "r01c0", "t_start": 0, "t_end": 9, "events": [2, 3, 4]}]},
                      {"id": "np", "kind": "nameplate", "region": -1, "srt": "n.srt", "ui_lines": [],
                       "cues": [{"id": "npc0", "t_start": 0, "t_end": 9, "events": [3]}]}]})
    tracksio.validate(doc)
    all_it, main_it = OV.tracks_items(doc, "all"), OV.tracks_items(doc, "main")
    check("tracks·全部：每个事件只出一条（segment 模式下跨 cue 的不重画），UI 按那条轨的 ui_lines + 全局框位标",
          [it.events[0]["id"] for it in all_it] == [0, 1, 2, 3, 4]
          and [it.ui for it in all_it] == [False, False, True, False, True]
          and [it.main for it in all_it] == [True, True, False, False, False]
          and all_it[3].kind == "name" and all_it[0].align == "left" and all_it[0].cue == "r00c0")
    check("tracks·主轨：主轨（cue_lines，UI 已剔）+ 名牌轨，按事件 id 去重",
          [it.events[0]["id"] for it in main_it] == [0, 1, 3])
    doc_band = {**doc, "provenance": {"main_track": "main"}, "events": [{**e, "flags": [*e["flags"], "main"]} if e["id"] <= 4 else e for e in doc["events"]],
                "tracks": [t for t in doc["tracks"] if t["kind"] != "main"] + [{"id": "main", "kind": "main", "seed": 0, "band": {"cy": .85, "h": .04, "x0": .1, "x1": .9, "y0": .8, "y1": .9, "n_core": 1}, "srt": "m.srt", "ui_lines": ["HP"],
                                            "cues": [{"id": "mc0", "t_start": 0, "t_end": 9, "events": [0, 1, 2, 3, 4]}]}]}
    band_it = OV.tracks_items(doc_band, "main")
    check("tracks·主轨：名牌所在区域并进了主轨时也只画一次；UI 按主轨自己的判定剔；同一条 cue 的两行合成一个句条目（名牌照旧单独一条）",
          sorted(sorted(e["id"] for e in it.events) for it in band_it) == [[0, 1], [3]]
          and [it.lines for it in band_it if it.kind == "line"] == [[evs[0]["text"], evs[1]["text"]]], [it.lines for it in band_it])
    from flowocr.artifacts import matchedio as MI
    m_items = [{"layer": "body", "start_us": 0, "end_us": 5_000_000, "rows": [evs[0]["box"], evs[1]["box"]],
                "events": [0, 1], "jp": "原文", "cn": "译文", "group": "dialogue", "fill": False},
               {"layer": "name", "start_us": 0, "end_us": 9_000_000, "rows": [evs[3]["box"]], "events": [3],
                "jp": None, "cn": None, "ocr": "名前", "group": "dialogue", "fill": False}]
    drawn: set[int] = set()
    bare: set[int] = set()
    OV.project_items(m_items, doc, "cn", MI.Visible(frozenset({"dialogue"}), True), drawn=drawn, bare=bare)
    check("matched·投影：可见、有中文的条目画出并记下事件；可见但没有中文的（没对上说话人的名牌）不画、事件记成 bare；组不可见的什么都不画",
          drawn == {0, 1} and bare == {3} and OV.project_items(m_items, doc, "cn", MI.Visible(frozenset({"unmatched"}), True)) == [],
          (drawn, bare))
    everyone = {e["id"] for e in evs}
    check("matched·OCR 原文补画（ocr_items）：只画给的事件，照 tracks 画、不当译文",
          [x.events[0]["id"] for x in OV.ocr_items(doc, {2, 3, 4})] == [2, 3, 4] and len(OV.ocr_items(doc, everyone)) == 5
          and not any(x.translated for x in OV.ocr_items(doc, everyone)))
    panel = OV.Item(0, 9_000_000, [[90, 890, 710, 980]], ["一段"], "block", translated=True, row_h=30)
    check("matched·OCR 原文补画：已画的阅读面板底下的事件不再补画原文（面板条目不记事件，按框 + 时间判）",
          [x.events[0]["id"] for x in OV.ocr_items(doc, everyone, [panel])] == [2, 3, 4])
    doc_fine = {**doc, "frame_us": 50_000}             # 采样间隔 50 ms：1 s 的事件切得开
    under = [x for x in OV.tracks_items(doc_fine, "all", per_event=True) if x.events[0]["id"] == 0][0]
    s0, e0, fu = under.start_us, under.end_us, doc_fine["frame_us"]
    mid = [OV.Item(s0 + 4 * fu, s0 + 6 * fu, panel.rows, ["一段"], "block"), OV.Item(s0 + 8 * fu, s0 + 9 * fu, panel.rows, ["一段"], "block")]
    parts = [(x.start_us, x.end_us) for x in OV.ocr_items(doc_fine, everyone, mid) if x.events[0]["id"] == 0]
    edge = [(x.start_us, x.end_us) for x in OV.ocr_items(doc_fine, everyone, [OV.Item(s0 + fu // 2, e0, panel.rows, ["一段"], "block")])
            if x.events[0]["id"] == 0]
    tiny = [x for x in OV.ocr_items({**doc, "frame_us": 10 * (e0 - s0)}, everyone) if x.events[0]["id"] == 0]
    far = [OV.Item(e0 + 20_000_000, e0 + 30_000_000, panel.rows, ["一段"], "block"), OV.Item(0, max(0, s0 - 1), panel.rows, ["一段"], "block")]
    tiny_far = [x for x in OV.ocr_items({**doc, "frame_us": 10 * (e0 - s0)}, everyone, far) if x.events[0]["id"] == 0]
    check("matched·OCR 原文补画：面板只盖住事件的一部分时间，只扣面板在屏的时段，面板前后、两块面板之间照画；扣剩不到一个采样间隔的碎段不画；"
          "没被面板盖到的事件哪怕本身短于一个采样间隔也照画；同位置、时间不相交的面板不算盖到（Codex 复审反例）",
          e0 - s0 >= 10 * fu and parts == [(s0, s0 + 4 * fu), (s0 + 6 * fu, s0 + 8 * fu), (s0 + 9 * fu, e0)] and edge == []
          and len(tiny) == 1 and len(tiny_far) == 1 and (tiny_far[0].start_us, tiny_far[0].end_us) == (s0, e0),
          (s0, e0, fu, parts, edge, len(tiny), len(tiny_far)))

    # ---- 建轨末尾结算回抠（--refine auto）：端到端跑 build_tracks.main——结算在内存里做、SRT 重出之后才写 tracks.json；
    #      结算或写出哪一步失败都不留下 tracks.json（上一轮的那份开头就删了），驱动判缓存认不到半成品 ----
    import contextlib
    import io
    import json as _json
    from unittest.mock import patch as _patch
    from flowocr.analyze import build_tracks as BT
    from flowocr.analyze import refine_boundaries as RBm
    with tempfile.TemporaryDirectory() as td2:
        d2 = Path(td2)
        tp2 = d2 / "t-tracks.json"
        obs2 = d2 / "o.jsonl"
        rows2 = [{"t_us": i * 500_000, "box": [100, 800, 700, 840], "text": "ずっと同じ台詞です", "conf": .95} for i in range(12)]
        obs2.write_text("\n".join(_json.dumps(x) for x in [
            {"_meta": {"width": 1000, "height": 1000, "sample_fps": 2, "video": "synthetic", "src_fps": 30.0, "frame_key": "t_us",
                       "config": {"refine_fused": True}, "edge": {"on": 3}}}, *rows2]), encoding="utf-8")

        def build(stub):
            tp2.write_text("{}", encoding="utf-8")                  # 上一轮的产物
            msg = ""
            with _patch.object(RBm, "refine_tracks", stub), contextlib.redirect_stdout(io.StringIO()), \
                    _patch.object(sys, "argv", ["build_tracks.py", str(obs2), "--outdir", str(d2), "--tag", "t"]):
                try:
                    BT.main()
                except SystemExit as exc:
                    msg = str(exc)
            return msg

        def stub(data, **kw):
            for ev in [*data["events"], *(c for tr in data["tracks"] for c in tr["cues"])]:
                ev["t_end"] += 10_000                                 # 帧级时刻：SRT 重出之后看得出来（SRT 只写到厘秒）
            data["text_effect"] = {"samples": 0}
            data["boundary_refined"] = {"runs": 1, "decoder": "obs"}
            return {"runs": 1, "moved": 1, "mean_start": 0.0, "mean_end": 0.0, "how": {}}
        build(stub)
        back = tracksio.load(tp2) if tp2.is_file() else {}
        built_srts = sorted(d2.rglob("*.srt"))
        cues_r = [c for tr in back.get("tracks", []) for c in tracksio.track_cues(back, tr)]
        check("建轨 --refine auto 正路径：tracks.json 带 boundary_refined（decoder=obs）、投影出的 SRT 是结算后的时刻、不写 SRT、不另存 -tracks-refined.json",
              back.get("boundary_refined", {}).get("decoder") == "obs" and cues_r and not built_srts
              and all(round(c.end * 1000) % 1000 == 10 for c in cues_r)
              and not list(d2.glob("*-refined*")), (sorted(p.name for p in d2.iterdir()), back.get("boundary_refined")))

        def boom(data, **kw):
            raise SystemExit("[证据] 一条证据都没认领到")
        msg = build(boom)
        check("建轨 --refine auto 结算失败：不留 tracks.json（上一轮的也删了，免得被当缓存复用），报错指向 --refine off",
              not tp2.exists() and "--refine off" in msg, msg)

        # SRT 起点口径（原来回抠 CLI 的 --srt-only --srt-start full）挪进导出：另存 -full，不覆盖默认那份
        tp3 = d2 / "e" / "t-tracks.json"
        tp3.parent.mkdir()
        tracksio.dump(tp3, {k: v for k, v in doc.items() if k != "schema"})
        with contextlib.redirect_stdout(io.StringIO()):
            export.main([str(tp3)])
            first = {p.name: p.read_bytes() for p in tp3.parent.glob("*.srt")}
            export.main([str(tp3), "--start", "full"])
        full = sorted(p.name for p in tp3.parent.glob("*-full.srt"))
        check("导出 --start full：每条轨另存一份 -full.srt，默认那份一个字节不动（起点口径只在导出时投影）",
              full == sorted(n[:-4] + "-full.srt" for n in first)
              and all((tp3.parent / n).read_bytes() == b for n, b in first.items()), full)

    # ---- 预览的字幕轨平移（dev_tools/preview.py：--mode ass 把原片时间轴的 ASS 平移到片段上） ----
    import preview as PV
    check("预览只用一份叠加 ASS：--preset default（一次出三份）在读产物之前就报错",
          raises(lambda: PV.render_ass(Path("不存在.json"), "default", {}, Path(".")), SystemExit))
    src = "\n".join([
        "[Events]",
        "Dialogue: 0,0:00:10.00,0:00:20.00,overlay,,0,0,0,,{\\alpha&HFF&\\t(1000,1001,\\alpha&H00&)}あ{\\alpha&HFF&\\t(6000,6001,\\alpha&H00&)}い",
        "Dialogue: 0,0:00:11.00,0:00:19.00,overlay,,0,0,0,,{\\move(0,0,100,0,1000,5000)}走到一半",
        "Dialogue: 0,0:00:10.00,0:00:19.00,overlay,,0,0,0,,{\\move(0,0,100,0,0,1000)}已走完",
        "Dialogue: 0,0:00:05.00,0:00:10.00,overlay,,0,0,0,,窗前",
        "Dialogue: 0,0:00:40.00,0:00:41.00,overlay,,0,0,0,,窗后",
        "Dialogue: 0,0:00:14.00,0:00:30.00,overlay,,0,0,0,,带, 逗号",
    ])
    shifted = [ln for ln in PV.shift_ass(src, 13.0, 10.0).splitlines() if ln.startswith("Dialogue:")]
    check("预览平移：已完成的 \\t 夹成 (0,1) 一开场就到位（不是 libass 当成整条的 (0,0)）、没完成的往前扣；"
          "走到一半的 \\move 从半路接着走、走完的换成 \\pos；窗外的丢掉；正文带逗号不串列",
          len(shifted) == 4
          and "\\t(0,1,\\alpha&H00&)}あ" in shifted[0] and "\\t(3000,3001," in shifted[0] and ",0:00:00.00,0:00:07.00," in shifted[0]
          and "\\move(25,0,100,0,0,3000)" in shifted[1]
          and "\\pos(100,0)" in shifted[2]
          and shifted[3].endswith(",带, 逗号") and ",0:00:01.00,0:00:10.00," in shifted[3],
          shifted)
    sl = [ln for ln in PV.slice_ass("\n".join([
        "[Events]",
        "Dialogue: 0,0:00:00.00,0:00:10.00,overlay,,0,0,0,,{\\alpha&HFF&\\t(5000,5001,\\alpha&H00&)}长",
        "Dialogue: 0,0:00:04.00,0:00:06.00,overlay,,0,0,0,,短"])).splitlines() if ln.startswith("Dialogue:")]
    check("预览字幕轨切段（为 VLC 3：时间重叠的事件会冻画面、漏画）：长事件在别人的起止处切成首尾相接的段，"
          "打字机时刻按段扣；被包住的短事件原样",
          len(sl) == 4
          and ",0:00:00.00,0:00:04.00," in sl[0] and "\\t(5000,5001," in sl[0]
          and ",0:00:04.00,0:00:06.00," in sl[1] and "\\t(1000,1001," in sl[1]
          and ",0:00:06.00,0:00:10.00," in sl[2] and "\\t(0,1," in sl[2]
          and sl[3].endswith(",0:00:04.00,0:00:06.00,overlay,,0,0,0,,短"), sl)

    def libass_alpha(ass: str, text: str, t_abs: float):
        """照 libass（`interpolate_alpha`，\\fad 的 t3 = 时长 − 淡出）算正文为 text 的事件在绝对时刻 t_abs 秒的透明度；不在屏上是 None。
        和 preview.py 各写一份：守卫核的是"画出来的样子"，不照抄被测的实现。"""
        import re
        for ln in ass.splitlines():
            if not ln.startswith("Dialogue:") or not ln.endswith("}" + text):
                continue
            f = ln.split(":", 1)[1].split(",", 9)
            s, e = (int(x[:-9]) * 3600 + int(x[-8:-6]) * 60 + float(x[-5:]) for x in (f[1].strip(), f[2]))
            if not s <= t_abs < e:
                continue
            m = re.search(r"\\fade?\(([-\d,]+)\)", f[9])
            v = [int(x) for x in m[1].split(",")]
            dur = round((e - s) * 1000)
            a1, a2, a3, t1, t2, t3, t4 = (255, 0, 255, 0, v[0], dur - v[1], dur) if len(v) == 2 else v
            now = round((t_abs - s) * 1000)
            if now < t1:
                return a1
            if now < t2:
                return a1 + (a2 - a1) * (now - t1) / (t2 - t1)
            if now < t3:
                return a2
            return a2 + (a3 - a2) * (now - t3) / (t4 - t3) if now < t4 else a3
        return None
    fsrc = "\n".join([
        "[Events]",
        "Dialogue: 0,0:00:00.00,0:00:04.00,overlay,,0,0,0,,{\\fad(1000,1000)}淡",
        "Dialogue: 0,0:00:00.50,0:00:03.50,overlay,,0,0,0,,{\\fad(0,0)}切",   # 切点落在淡入中间（0.5 s）和淡出中间（3.5 s）
        "Dialogue: 0,0:00:03.20,0:00:03.30,overlay,,0,0,0,,{\\fad(0,0)}再切"])
    w0, wd = 0.75, 3.0                        # 平移窗 [0.75, 3.75)：起点在淡入中间、终点在淡出中间
    variants = {"原文": (fsrc, 0.0), "切段": (PV.slice_ass(fsrc), 0.0), "平移": (PV.shift_ass(fsrc, w0, wd), w0),
                "平移后切段": (PV.slice_ass(PV.shift_ass(fsrc, w0, wd)), w0)}
    bad = []
    for k in range(0, 4000, 10):
        t_abs = k / 1000
        ref = libass_alpha(fsrc, "淡", t_abs)
        for name, (ass, off) in variants.items():
            if off and not off <= t_abs < off + wd:
                continue
            got = libass_alpha(ass, "淡", t_abs - off)
            if got is None or abs(got - ref) > 1:
                bad.append((name, t_abs, ref, got))
    check("预览字幕轨·淡入淡出：原文 / 切段 / 平移 / 平移后切段，同一绝对时刻的透明度处处相同（±1 级取整；按 libass 的算式逐 10 ms 核，"
          "切点落在淡入、淡出中间；平移生成的七参数 \\fade 再切段也接得上；窗尾截掉的淡出不凭空出现）",
          not bad, bad[:6])

    # ---- 画出来：编号不影响正文、锚点标签、UI / 非主轨的颜色 ----
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        render_overlay(d / "a.ass", all_it, doc, "dev")
        render_overlay(d / "b.ass", all_it, doc, "dev", label=False)
        a = [ln for ln in (d / "a.ass").read_text(encoding="utf-8").splitlines() if ln.startswith("Dialogue:")]
        b = [ln for ln in (d / "b.ass").read_text(encoding="utf-8").splitlines() if ln.startswith("Dialogue:")]
        check("编号不影响正文：有无编号，底板和正文的 Dialogue 逐字节相同，多出来的只有编号那层",
              [x for x in a if not x.startswith("Dialogue: 2,")] == b and sum(x.startswith("Dialogue: 2,") for x in a) == 5)
        text0 = [x for x in a if x.startswith("Dialogue: 1,")]
        check("左对齐区域用 \\an4 锚在自己框的左沿；居中区域 \\an5 锚在框中心",
              "\\an4\\pos(100,913)" in text0[0] and "\\an5\\pos(35,19)" in text0[2], text0[:3])   # 竖直按墨迹居中：行中心往上挪 export.ink_dy × 字号   # 贴边的 UI：字离画面边至少 EDGE_PAD，轴往里推
        check("dev：非主轨浅蓝（#73d7ff）、UI 黄字（#ffe033）且编号带 ui 后缀；主轨不改色",
              f"\\1c&H{TS.OFFMAIN_COLOR}&" in text0[3] and TS.OFFMAIN_COLOR == "FFD773"
              and f"\\1c&H{TS.UI_COLOR}&" in text0[2] and TS.UI_COLOR == "33E0FF" and "\\1c&H" not in text0[0]
              and any(x.startswith("Dialogue: 2,") and x.endswith("}1ui") for x in a))
        # 每条编号的位置：落在它前面那几块底板（同一条字幕）外接矩形的内侧右上角
        import re
        inner, plates_seen = [], []
        for x in a:
            m = re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", x)
            if x.startswith("Dialogue: 0,"):
                w, h = map(float, re.search(r"m 0 0 l ([\d.]+) 0 [\d.]+ ([\d.]+)", x).groups())
                plates_seen.append((float(m[1]), float(m[2]), float(m[1]) + w, float(m[2]) + h))
            elif x.startswith("Dialogue: 2,"):
                x1, y0 = max(p[2] for p in plates_seen), min(p[1] for p in plates_seen)
                inner.append("\\an9" in x and f"\\1c&H{TS.LABEL_COLOR}&" in x
                             and abs(float(m[1]) - (x1 - TS.LABEL_INSET)) < 1 and abs(float(m[2]) - (y0 + TS.LABEL_INSET)) < 1)
                plates_seen = []
        check("dev 的区域编号：红字（#ff2d2d）、右上对齐，画在这条字幕底板外接矩形的内侧右上角",
              len(inner) == 5 and all(inner) and TS.LABEL_COLOR == "2D2DFF", inner)
        render_overlay(d / "c.ass", all_it, doc, "default")
        c = (d / "c.ass").read_text(encoding="utf-8")
        check("default_all：UI 照常画、不改字色、没有编号，底板 α 是默认的 0x0F（不透明度 94%）",
              c.count("\nDialogue: 1,") == 5 and f"\\1c&H{TS.OFFMAIN_COLOR}&" not in c and f"\\1c&H{TS.UI_COLOR}&" not in c
              and "\nDialogue: 2," not in c and A_DEF in c)
        # 画面边界：左锚的译文比原文长、字比画面剩下的宽 → 轴往里推，右边贴着画面边
        wide = OV.Item(0, 1_000_000, [[1800, 0, 1900, 30]], ["あ" * 10], "line", align="left", translated=True)
        render_overlay(d / "w.ass", [wide], doc, "default")
        wline = [x for x in (d / "w.ass").read_text(encoding="utf-8").splitlines() if x.startswith("Dialogue: 1,")][0]
        size = int(wline.split("\\fs")[1].split("}")[0].split("\\")[0])
        x = float(wline.split("\\pos(")[1].split(",")[0])
        check("左锚的译文伸出画面时把轴往里推，右沿贴着画面边", abs(x + 10 * size - (1920 - LY.EDGE_PAD)) <= 1, wline)
        own = OV.Item(0, 1_000_000, [[1800, 0, 1900, 30]], ["あ" * 10], "line", align="left")
        render_overlay(d / "o.ass", [own], doc, "default")
        oline = [x for x in (d / "o.ass").read_text(encoding="utf-8").splitlines() if x.startswith("Dialogue: 1,")][0]
        check("原文压回自己的框不保底：字号只按框定（框偏高时保底会把字撑出框）",
              int(oline.split("\\fs")[1].split("}")[0].split("\\")[0]) == 10, oline)
        # 预设入口：叠加预设缺 align 当场报错；render 不给 --preset 就是 default（有检验力的是文件名和退出码——
        # 两边进的是同一个函数）。scriptmatch --ass 与 render 的端到端比对没进守卫（要剧本），是手跑核的
        old = {**doc, "regions": [{"index": 0}, {"index": 1}]}
        check("叠加预设读到没有对齐判定的旧产物当场报错（提示重跑 build_tracks），不静默退回居中；default 也在写任何文件之前报",
              raises(lambda: X.load("default_main", "preset").render(old, d / "x", {}), ValueError)
              and raises(lambda: X.load("default", "preset").render(old, d / "x0", {}), ValueError) and not (d / "x0").exists())
        tp = d / "t-tracks.json"
        tracksio.dump(tp, {k: v for k, v in doc.items() if k != "schema"})
        inked: list[int] = []

        def fake_ink(items):                                 # 记下每次真渲了几行：连跑时阶段 4 不该再渲
            inked.append(len(items))
            return [(48 * len(t), 30, 0, 0, 0) for _f, _s, t in items]
        with patch.object(export, "render_ink", fake_ink), contextlib.redirect_stdout(io.StringIO()) as said:
            rc = R.main([str(tp), "--outdir", str(d / "r"), "--opt", "plate_color=off"])   # 底板取色要视频，另有守卫
        said = said.getvalue()
        with patch.object(export, "render_ink", fake_ink):
            inked.clear()
            direct = X.load("default_main", "preset").render(tracksio.load(tp), d / "p", {"plate_color": "off"})
            inked_direct = list(inked)
            wide = X.load("default_all", "preset").render(tracksio.load(tp), d / "p", {"plate_color": "off"})
            srt_d = X.load("default_srt", "preset").render(tracksio.load(tp), d / "p", {})
            names = {(pr, n): [p.name for p in X.load(pr, "preset").render(tracksio.load(tp), d / "n" / pr / n.replace(".", "_"),
                                                                          {"name": n, "plate_color": "off"})]
                     for pr in ("default_main", "default") for n in ("x", "x.ass", "x.script.ass", "x.srt")}
            keep_all = X.load("default_main", "preset").render(tracksio.load(tp), d / "k", {"keep": "all", "plate_color": "off"})
            dev = X.load("dev", "preset").render(tracksio.load(tp), d / "k", {"plate_color": "off"})
        trio = ["t.ass", "t.script.ass", "t-all.ass", "t-all.script.ass", "t.srt"]
        check("render 不给 --preset 就是 default：一次写出主轨叠加 t.ass / t.script.ass、全部轨 t-all.*、主轨 SRT t.srt，"
              "内容和直接调 default_main / default_all / default_srt 相同",
              rc == 0 and sorted(p.name for p in (d / "r").iterdir()) == sorted(trio)
              and (d / "r" / "t.ass").read_bytes() == direct[0].read_bytes() and (d / "r" / "t-all.ass").read_bytes() == wide[0].read_bytes()
              and (d / "r" / "t.srt").read_bytes() == srt_d[0].read_bytes(), sorted(p.name for p in (d / "r").iterdir()))
        typeset_lines = [x for x in said.splitlines() if "flowocr-typeset" in x]
        check("default 跑完打印说明：交付用的 t.srt、两份稿各自的 flowocr-typeset 命令；建轨目录没有 <tag>-main.srt 时不提分析投影",
              "t.srt（交付用这份）" in said and any("t.script.ass" in x and "t-all" not in x for x in typeset_lines)
              and any("t-all.script.ass" in x for x in typeset_lines) and "分析投影" not in said, said)
        mt_srt = tracksio.main_track(doc)["srt"]
        (d / "proj").mkdir()
        (d / "proj" / mt_srt).write_text("1\n00:00:00,000 --> 00:00:01,000\nx\n", encoding="utf-8")
        with patch.object(export, "render_ink", fake_ink), contextlib.redirect_stdout(io.StringIO()) as said2:
            X.load("default", "preset").render(tracksio.load(tp), d / "proj", {"plate_color": "off"})
        check(f"同目录有 {mt_srt}（阶段 2 的主轨投影）时，说明里点明它是分析投影、不是交付物",
              f"{mt_srt} 是阶段 2 的分析投影" in said2.getvalue(), said2.getvalue())
        nomain = d / "nomain-tracks.json"
        tracksio.dump(nomain, {**{k: v for k, v in doc.items() if k != "schema"}, "provenance": {**doc["provenance"], "main_track": ""},
                               "tracks": [t for t in doc["tracks"] if t["kind"] != "main"],
                               "events": [{**e, "flags": [f for f in e.get("flags") or () if f != "main"]} for e in doc["events"]]})
        with patch.object(export, "render_ink", fake_ink), contextlib.redirect_stdout(io.StringIO()) as said3:
            nm = X.load("default", "preset").render(tracksio.load(nomain), d / "nm", {"plate_color": "off"})
        check("没有主轨的 tracks：default 只出全部轨那份叠加（t-all.*），不出主轨 SRT，打印一句说明",
              [p.name for p in nm] == ["t-all.ass", "t-all.script.ass"] and sorted(p.name for p in (d / "nm").iterdir()) == ["t-all.ass", "t-all.script.ass"]
              and "这份产物没有主轨：只出全部轨的叠加（没有主轨 SRT）" in said3.getvalue(), [p.name for p in nm])
        check("叠加预设返回 [最终 ASS, 字幕稿]（preview.py / scriptmatch --ass 靠这个）；文件名只看内容：keep=all 的 default_main 写 -all，dev 写 -dev",
              [p.name for p in direct] == ["t.ass", "t.script.ass"] and [p.name for p in wide] == ["t-all.ass", "t-all.script.ass"]
              and [p.name for p in keep_all] == ["t-all.ass", "t-all.script.ass"] and [p.name for p in dev] == ["t-dev.ass", "t-dev.script.ass"])
        check("name 是 stem：x / x.ass / x.script.ass / x.srt 一样；单个预设原样用，default 给全部轨那份接 -all",
              all(v == (["x.ass", "x.script.ass"] if pr == "default_main" else ["x.ass", "x.script.ass", "x-all.ass", "x-all.script.ass", "x.srt"])
                  for (pr, _n), v in names.items()), names)
        check("连跑时阶段 4 用阶段 3 量好的字宽，不再起 ffmpeg 渲一遍（一次预设调用只渲一次）", len(inked_direct) == 1, inked_direct)
        # default 的选项按各份认的分：叠加两份拿阶段 3、4 的键，SRT 拿 start / echo；三份都不认的在写任何文件之前报错
        ok_opts = {"style": "on", "plate_alpha": "0x20", "why": "on", "start": "full", "echo": "keep", "plate_color": "off"}
        with patch.object(export, "render_ink", fake_ink):
            spread = X.load("default", "preset").render(tracksio.load(tp), d / "o1", ok_opts)
            one_main = X.load("default", "preset").render(tracksio.load(tp), d / "o2", {"keep": "main", "plate_color": "off"})
            one_all = X.load("default", "preset").render(tracksio.load(tp), d / "o3", {"keep": "all", "plate_color": "off"})
        check("default 收 style / plate_alpha / why（给叠加两份）和 start / echo（给 SRT）；all 那份也带上 why 与底板 α",
              len(spread) == 5 and "\\1a&H20&" in spread[2].read_text(encoding="utf-8") and "why" in spread[3].read_text(encoding="utf-8"),
              [p.name for p in spread])
        check("不认识的键：default 在写任何文件之前报错；default_main / default_all / dev / script 单用也报错（不再静默丢）",
              raises(lambda: X.load("default", "preset").render(tracksio.load(tp), d / "o4", {"bogus": "1"}), ValueError)
              and not (d / "o4").exists()
              and all(raises(lambda pr=pr: X.load(pr, "preset").render(tracksio.load(tp), d / "o5", {"start": "full"}), ValueError)
                      for pr in ("default_main", "default_all", "dev", "script"))
              and not (d / "o5").exists())
        from flowocr.output.presets import script as SCP
        with patch.object(export, "render_ink", fake_ink):
            sc_all = SCP.render(tracksio.load(tp), d / "s", {"keep": "all"})
        check("script keep=all 的稿和 default_all 的稿同名、逐字节相同（半截读数的门不再按预设分）",
              [p.name for p in sc_all] == ["t-all.script.ass"] and sc_all[0].read_bytes() == wide[1].read_bytes())
        check("default 收到 keep=X 等同于 default_X：只出那一份叠加、不出 SRT",
              [p.name for p in one_main] == ["t.ass", "t.script.ass"] and [p.name for p in one_all] == ["t-all.ass", "t-all.script.ass"]
              and sorted(p.name for p in (d / "o3").iterdir()) == ["t-all.ass", "t-all.script.ass"])
        # 字幕稿是人改的那一层（owner 2026-11-11）：render 不给 --force 时两份稿任一已在就整个拒绝、五个文件都不动；--force 全覆盖；库调用照写
        r = d / "r"

        def stamps():
            return {p.name: p.stat().st_mtime_ns for p in r.iterdir()}
        draft = r / "t-all.script.ass"
        draft.write_text(draft.read_text(encoding="utf-8") + "; 改过\n", encoding="utf-8")
        (r / "t.ass").write_bytes(b"old")
        before = stamps()
        msg = ""
        with patch.object(export, "render_ink", fake_ink):
            try:
                R.main([str(tp), "--outdir", str(r), "--opt", "plate_color=off", "--opt", "plate_alpha=0x30"])
            except SystemExit as ex:
                msg = str(ex)
            kept = stamps() == before
            rc_f = R.main([str(tp), "--outdir", str(r), "--opt", "plate_color=off", "--force"])
            again = X.load("default", "preset").render(tracksio.load(tp), r, {"plate_color": "off"})
        check("render 遇到已有的字幕稿：不给 --force 整个拒绝、五个文件都不动，提示列出每份稿出成品的阶段 4、5 命令（带用户给的阶段 4 选项）；"
              "--force 全覆盖；库调用（驱动、预览）照写",
              msg and kept and str(r / "t.script.ass") in msg and str(draft) in msg and "flowocr-typeset" in msg
              and "plate_alpha=0x30" in msg and "flowocr-burn" in msg and "--force" in msg
              and rc_f == 0 and "; 改过" not in draft.read_text(encoding="utf-8")
              and (r / "t.ass").read_bytes() == direct[0].read_bytes() and again[0] == r / "t.ass", msg)
        dv = d / "k" / "t-dev.script.ass"
        try:
            tok = OV.OVERWRITE.set(False)
            X.load("dev", "preset").render(tracksio.load(tp), d / "k", {"plate_color": "off"})
            dmsg = ""
        except OV.ScriptExists as ex:
            dmsg = str(ex)
        finally:
            OV.OVERWRITE.reset(tok)
        check("单个叠加预设的稿已在：命令带上那份的样子（dev 的稿是 --preset dev）",
              subprocess.list2cmdline(["flowocr-typeset", str(dv), "--preset", "dev"]) in dmsg, dmsg)
        # 只有全部轨那份稿在：新 default 照样整个拒绝，主轨那份也不新写
        q = d / "only-all"
        q.mkdir()
        (q / "t-all.script.ass").write_text("; 改过\n", encoding="utf-8")
        qmsg = ""
        with patch.object(export, "render_ink", fake_ink), contextlib.redirect_stdout(io.StringIO()):
            try:
                R.main([str(tp), "--outdir", str(q), "--opt", "plate_color=off"])
            except SystemExit as ex:
                qmsg = str(ex)
        check("只有 t-all.script.ass 在、t.script.ass 不在：default 照样整个拒绝，一个文件都不新写",
              qmsg and sorted(x.name for x in q.iterdir()) == ["t-all.script.ass"] and str(q / "t-all.script.ass") in qmsg, qmsg)
        check("start / echo 写错：default 在写任何文件之前报错",
              all(raises(lambda kv=kv: X.load("default", "preset").render(tracksio.load(tp), d / "bad-se", {"plate_color": "off", **kv}), ValueError)
                  for kv in ({"start": "bad"}, {"echo": "bad"})) and not (d / "bad-se").exists())
        with patch.object(export, "render_ink", fake_ink), contextlib.redirect_stdout(io.StringIO()) as said4:
            sk = X.load("default", "preset").render(tracksio.load(tp), d / "sk", {"keep": "all", "start": "full", "echo": "keep", "plate_color": "off"})
            snm = X.load("default", "preset").render(tracksio.load(nomain), d / "snm", {"start": "full", "plate_color": "off"})
        check("只出一份叠加时（keep=X、没有主轨）SRT 专属的 start / echo 不报错：只出那份叠加，打印一句它们不起作用",
              [x.name for x in sk] == ["t-all.ass", "t-all.script.ass"] and [x.name for x in snm] == ["t-all.ass", "t-all.script.ass"]
              and sorted(x.name for x in (d / "snm").iterdir()) == ["t-all.ass", "t-all.script.ass"]
              and "这次不出 SRT，echo / start 不起作用" in said4.getvalue() and "这次不出 SRT，start 不起作用" in said4.getvalue(), said4.getvalue()[-400:])
        from flowocr.artifacts import matchedio as MI2
        from flowocr.output.presets import _overlay as OV_P
        check("matched 的全部轨：用户 show 里也有 all 时不拼出 show=all,all（复算命令照抄它）",
              OV_P.split({"schema": MI2.SCHEMA}, {"show": "all"}, "default_all")[0]["show"] == "all"
              and OV_P.split({"schema": MI2.SCHEMA}, {"show": "ui,all"}, "dev")[0]["show"] == "all,ui")
        check("name 剥掉扩展名后是空的（name=.ass / .script.ass / .srt）报错",
              all(raises(lambda n=n: OV.name_stem(n), ValueError) for n in (".ass", ".script.ass", ".srt")) and OV.name_stem("v.ass") == "v")

    # ---- 效果的门 ----
    def item(**kw):
        return OV.Item(0, 3_000_000, [[0, 0, 100, 30]], ["あいう"], "line", events=[ev(0, [0, 0, 100, 30], t1=3_000_000, **kw)])
    raw = {"frame_us": 500_000, "meta": {"src_fps": 30.0}}
    fr = OV.native_frame_us(raw)
    check("效果·没回抠：采样级全字出现离首字 ≥ 2 个采样间隔才逐字显出（多读两个字骗出来的一个间隔不算）",
          OV.effect_times(item(t_full_sampled=1_000_000), raw, fr)[0] == 1_000_000
          and OV.effect_times(item(t_full_sampled=500_000), raw, fr)[0] == 0)
    from dataclasses import replace as _rep
    check("效果·匹配器按时间切开的一段（split）：事件的效果时刻是整个事件的，三种效果都不做",
          OV.effect_times(_rep(item(t_full_sampled=1_000_000), split=True), raw, fr) == (0, 0, 0)
          and OV.srt_start_full(_rep(item(t_full=2_000_000), split=True)) == 0 and OV.srt_start_full(item(t_full=2_000_000)) == 2_000_000)
    whole = ev(0, [370, 925, 1586, 965], t0=0, t1=17_500_000, t_full_sampled=1_000_000)
    frag = ev(1, [398, 927, 584, 963], t0=14_000_000, t1=14_500_000, t_full_sampled=14_000_000, text="なると")
    line2 = ev(2, [666, 963, 1238, 1001], t0=1_000_000, t1=17_500_000, t_full_sampled=1_500_000)
    it_frag = OV.Item(0, 17_500_000, [whole["box"], line2["box"]], ["あいう", "えお"], "line", events=[whole, line2, frag])
    check("效果·碎片：det 切出来、框落在更早那行里的晚到事件不算时刻（gi-s2 50.5 s 那句被 64.5 s 的半截行拖成 15.5 s）；"
          "第二行框不在第一行里，照算",
          [e["id"] for e in OV.typing_events([whole, line2, frag])] == [0, 2]
          and OV.effect_times(it_frag, raw, fr)[0] == 1_500_000)
    # 淡出的碎片判据要同时在屏（defaults-log.md 1.68）：hsr 1:46:16 那句在 6377.5 s 断了一下、6378.0 s 起重新读出，框落在早先那次里
    early = ev(50, [504, 467, 1644, 494], t0=0, t1=900_000, t_full_sampled=0, t_full_end=880_000)
    again = ev(51, [504, 467, 1642, 494], t0=1_500_000, t1=10_000_000, t_full_sampled=1_500_000, t_full_end=10_000_000 - 10_000)
    it_again = OV.Item(0, 10_000_000, [early["box"]], ["あいう"], "line", events=[early, again])
    check("效果·碎片：更早、已经消失的同句读数不把后来的正文事件变成碎片，淡出不从早先那次消失时算（hsr 1:46:16 画成 124 s 的淡出）；"
          "打字机照旧把后出现的那个当碎片（不然判出 1.5 s 假打字机）；和原行同时在屏的 det 切行碎片两边都去掉",
          OV.effect_times(it_again, raw, fr) == (0, 0, 0)
          and [e["id"] for e in OV.typing_events(it_again.events)] == [50]
          and [e["id"] for e in OV.fade_events(it_again.events)] == [50, 51]
          and [e["id"] for e in OV.fade_events([whole, line2, frag])] == [0, 2],
          OV.effect_times(it_again, raw, fr))
    # 重读（检测器三场修复计划 U4）：zzz 7512.0 s 那句，台词框退场下移，最后一帧每行另起 n_obs 1 的事件
    S_ = 1_000_000
    r1, r2 = [355, 446, 620, 466], [356, 469, 604, 483]
    l1 = ev(5784, r1, t0=int(7512.5 * S_), t1=int(7520.0 * S_), t_full_sampled=int(7512.5 * S_), text="ちょちょちょ…もう戦闘モードなワケ？")
    l2 = ev(5785, r2, t0=int(7512.5 * S_), t1=int(7520.0 * S_), t_full_sampled=int(7513.0 * S_), text="あーしも戦わなきゃいけない感じ!？")
    tails = [ev(5788, [356, 463, 447, 482], t0=int(7520.0 * S_), t1=int(7520.5 * S_), t_full_sampled=int(7520.0 * S_), text="ちょちょちよ"),
             ev(5787, [501, 462, 619, 480], t0=int(7520.0 * S_), t1=int(7520.5 * S_), t_full_sampled=int(7520.0 * S_), text="闘モードなワケ？"),
             ev(5789, [355, 482, 605, 500], t0=int(7520.0 * S_), t1=int(7520.5 * S_), t_full_sampled=int(7520.0 * S_), text="あーしも戦わなきゃいけない感じ！？")]
    it_tail = OV.Item(int(7512.0 * S_), int(7520.5 * S_), [r1, r2], ["a", "b"], "line", events=[l1, l2] + tails)
    check("效果·重读：原事件消失时另起的、字几乎都在原事件里的晚到事件不算时刻（zzz 2:05:12 打字机从 8.0 s 回到 1.0 s；"
          "小写ょ读成よ的那条也算）；成员不变",
          [e["id"] for e in OV.effect_events(it_tail.events, 500_000)] == [5784, 5785]
          and OV.effect_times(it_tail, raw, fr)[0] == 1_000_000 and len(it_tail.events) == 5,
          OV.effect_times(it_tail, raw, fr))
    short2 = ev(9, [380, 470, 470, 490], t0=int(1.0 * S_), t1=int(9.0 * S_), t_full_sampled=int(1.5 * S_), text="てるの。")
    first = ev(8, [380, 440, 900, 466], t0=0, t1=int(9.0 * S_), t_full_sampled=int(1.0 * S_), text="あなたがそう思ってるの。")
    scroll = [ev(40, [100, 400, 900, 430], t0=0, t1=10 * S_, t_full_sampled=S_, t_full_end=10 * S_ - 300_000, text="記録の一行です"),
              ev(41, [100, 300, 900, 330], t0=10 * S_, t1=40 * S_, t_full_sampled=10 * S_, t_full_end=39_500_000, text="記録の一行です")]
    it_scroll = OV.Item(0, 40 * S_, [[100, 300, 900, 430]], ["x"], "line", events=scroll)
    check("效果·重读：淡出照样从最后那段读数算（对话记录滚动时同一行在新位置重读，排掉的话淡出从第一段算、拉成几十秒）",
          [e["id"] for e in OV.effect_events(scroll, 500_000)] == [40] and OV.effect_times(it_scroll, raw, fr)[2] == 500_000,
          OV.effect_times(it_scroll, raw, fr))
    # hsr 2982.0 s：对话记录合上时那行滑走（末段在动的门把终点从 12.02 s 留到采样级 12.5 s），11.9 s 起台词框里重读出同一句
    line = "ここからは、俺もこの世界に目を向けなくては。"
    rr = lambda how: [ev(60, [0, 0, 600, 30], t0=0, t1=12_500_000, t_full_sampled=0, t_end_how=how, text=line),  # noqa: E731
                      ev(61, [100, 300, 700, 330], t0=11_900_000, t1=14_200_000, t_full_sampled=12_000_000, text=line)]
    check("效果·重读：原事件的终点是末段在动的门留下的采样级（moving）时多容一个采样间隔，照样认出重读（hsr 2982.0 s 打字机从 6.1 s 回到 0）；"
          "终点是量出来的就照原来只容一个间隔",
          [e["id"] for e in OV.effect_events(rr("moving"), 500_000)] == [60]
          and [e["id"] for e in OV.effect_events(rr("curve"), 500_000)] == [60, 61])
    check("效果·重读：和第一行同时在屏的短第二行（字恰好都在第一行里，gi1 0:39:39）不是重读",
          [e["id"] for e in OV.effect_events([first, short2], 500_000)] == [8, 9])
    twin = [ev(20, [0, 0, 100, 30], t0=0, t1=S_, text="LEVEL"), ev(21, [0, 40, 100, 70], t0=0, t1=S_, text="LEVEL")]
    punct = [first, ev(10, [380, 470, 470, 490], t0=int(9.0 * S_), t1=int(9.5 * S_), text="……")]
    check("效果·重读：起点相同、字相同的两个事件不互相排掉；去完标点为空的读数不算重读",
          [e["id"] for e in OV.effect_events(twin, 500_000)] == [20, 21]
          and [e["id"] for e in OV.effect_events(punct, 500_000)] == [8, 10])
    only = [ev(31, [0, 40, 100, 70], t0=S_, t1=2 * S_, text="LEVEL")]
    pool = [ev(30, [0, 0, 100, 30], t0=0, t1=S_, text="LEVEL")] + only
    check("效果·重读：按行算时对照整条判，某一行会被拿空时这一行不去重读",
          [e["id"] for e in OV.effect_events(only, 500_000, pool)] == [31])
    ok = {"first": "agree", "full": "agree"}                     # 回抠过的事件带 t_full_how
    refined = {**raw, "text_effect": {"samples": 20, "verdict": "instant", "iqr_over_median": 0.5}}
    unclear = {**raw, "text_effect": {"samples": 20, "verdict": "instant", "iqr_over_median": 2.63}}
    check("效果·回抠过：整段判 instant 且字确实没有生长就不逐字显出，改复刻淡入（最长 FADE_IN_MAX_US）；"
          "判打字机或没判定（样本不够）才逐字显出",
          OV.effect_times(item(t_full=1_000_000, t_full_how=ok), refined, fr)[:2] == (0, OV.FADE_IN_MAX_US)
          and OV.effect_times(item(t_full=200_000, t_full_how=ok), refined, fr)[:2] == (0, 200_000)
          and OV.effect_times(item(t_full=1_000_000, t_full_how=ok), {**raw, "text_effect": {"samples": 20, "verdict": "typewriter"}}, fr)[:2] == (1_000_000, 0)
          and OV.effect_times(item(t_full=1_000_000, t_full_how=ok), {**raw, "text_effect": {"samples": 3}}, fr)[0] == 1_000_000)
    check("效果·回抠过：全字出现离首字不到 2 个原生帧不算打字机、也不复刻淡入；淡出不足一帧不做",
          OV.effect_times(item(t_full=40_000, t_full_how=ok), {**raw, "text_effect": {"samples": 3}}, fr) == (0, 0, 0)
          and OV.effect_times(item(t_full=80_000, t_full_how=ok), {**raw, "text_effect": {"samples": 3}}, fr)[0] == 80_000
          and OV.effect_times(item(t_full_end=3_000_000 - 10_000), refined, fr)[2] == 0
          and OV.effect_times(item(t_full_end=2_000_000), refined, fr)[2] == 1_000_000)
    l1 = ev(0, [0, 0, 100, 30], t0=0, t1=5_000_000, t_full_end=4_800_000, t_end_how="curve")
    l2c = ev(1, [0, 40, 100, 70], t0=0, t1=5_500_000, t_full_end=5_500_000, t_end_how="ncc")
    l2o = ev(1, [0, 40, 100, 70], t0=0, t1=5_500_000, t_end_how="open")
    two = lambda second: OV.Item(0, 5_500_000, [l1["box"], second["box"]], ["一行", "二行"], "line", events=[l1, second])  # noqa: E731
    check("效果·多行条目里有开放边界的成员（没看到它消失）：整条不做淡出，不借别的行的 t_full_end 给整句淡出（Codex 复审反例：从 0 变成 700 ms）；"
          "都量到了照常按最晚的完全显示结束算",
          OV.effect_times(two(l2o), refined, fr)[2] == 0 and OV.effect_times(two(l2c), refined, fr)[2] == 0
          and OV.effect_times(OV.Item(0, 5_500_000, [l1["box"]], ["一行"], "line", events=[l1]), refined, fr)[2] == 700_000)
    # hsr 6376.75 s：对话记录里同一处先读到一次（已消失、量到了 t_full_end），后一次随面板滚走、终点留在采样级（moving，没有 t_full_end）
    gone = ev(0, [0, 0, 100, 30], t0=0, t1=800_000, t_full_end=780_000, t_end_how="curve")
    slid = ev(1, [0, 0, 100, 30], t0=1_200_000, t1=9_750_000, t_end_how="moving")
    check("效果·成员里有末段在动的（moving：终点留在采样级、没有 t_full_end）：整条不做淡出，和开放边界一样，"
          "不借早先那次已消失读数的 t_full_end（hsr 6376.75 s 画成 9 s 的淡出）",
          OV.effect_times(OV.Item(0, 9_750_000, [gone["box"]], ["一行"], "line", events=[gone, slid]), refined, fr)[2] == 0
          and OV.effect_times(two(ev(1, [0, 40, 100, 70], t0=0, t1=5_500_000, t_end_how="moving")), refined, fr)[2] == 0)
    # 停着一跳拆开的前段（hop）整块跳走、清了 t_full_end：同条目里早先那次读数的 t_full_end 也不借
    check("效果·成员里有跳走的（hop）：整条不做淡出，不借早先读数的 t_full_end",
          OV.effect_times(OV.Item(0, 9_750_000, [gone["box"]], ["一行"], "line",
                                  events=[gone, ev(1, [0, 0, 100, 30], t0=1_200_000, t1=9_750_000, t_end_how="hop")]), refined, fr)[2] == 0)
    check("效果·整段 instant 但离散度 > 1（判不清，gi-s2 回抠产物是 2.63）：按逐条的帧数门走，拿不准时跟着原文打字的节奏",
          OV.effect_times(item(t_full=1_000_000, t_full_how=ok), unclear, fr)[:2] == (1_000_000, 0)
          and OV.effect_times(item(t_full=40_000, t_full_how=ok), unclear, fr)[:2] == (0, 0))
    check("效果·只回抠了部分区域：没被回抠的事件（没有 t_full_how）照样走采样级的门，不因为整份有 text_effect 就被关掉",
          OV.effect_times(item(t_full_sampled=1_000_000), refined, fr)[0] == 1_000_000)
    tw_ok = {**raw, "text_effect": {"samples": 20, "verdict": "typewriter"}}
    check("效果·回抠只量到首字、全字没量出来（full_how none）时，全字时刻按采样间隔的门量（它是采样级精度），也不拿它复刻淡入",
          OV.effect_times(item(t_full=600_000, t_full_how={"first": "agree", "full": "none"}), tw_ok, fr)[:2] == (0, 0)
          and OV.effect_times(item(t_full=600_000, t_full_how={"first": "agree", "full": "agree"}), tw_ok, fr)[0] == 600_000)
    moving = item(t_full_sampled=1_000_000)
    moving.boxes = [[0, [0, 0, 100, 30]], [1_000_000, [50, 0, 150, 30]]]
    check("效果·在动的、名牌不做",
          OV.effect_times(moving, raw, fr) == (0, 0, 0)
          and OV.effect_times(replace(item(t_full_sampled=1_000_000), kind="name"), raw, fr) == (0, 0, 0))
    # 半截读数的门（defaults-log.md 1.86；按条目的性质开，所有预设一样，owner 2026-12-16）：主轨上的 UI 行、主轨外除 subtitle 以外的，
    # 要每一行的中间读数读到过半截字才判打字机（`half=False` 只用来算"不关门时会给多少"）
    lab = {**tw_ok, "regions": [{"index": 0, "label": "misc"}, {"index": 1, "label": "subtitle"}]}
    first_how = {"first": "agree", "full": "agree"}

    def off(tfs, how=first_how, text="あいう", flags=(), **kw):
        e = ev(0, [0, 0, 100, 30], t0=0, t1=3_000_000, t_full=1_000_000, t_full_how=how, t_full_sampled=tfs, text=text, flags=flags)
        return OV.Item(0, 3_000_000, [[0, 0, 100, 30]], [text], "line", events=[e], region=0, main=False, **kw)

    def tw_of(it, d=lab, half=True):
        return OV.effect_times(it, d, fr, half=half)[0]
    check("效果·半截读数：主轨外（非 subtitle）的条目，首字可能挪过、采样级全字只晚一个采样间隔（第一票可能就读全了）不判打字机，按淡入走；"
          "晚过一个间隔加一帧、或首字没挪过（first 是 none、clipped_start 保留首票）晚半个间隔就算读到过半截字，照打；"
          "终稿只有 1 个内容字的没有半截；关门（half=False）时照旧",
          OV.effect_times(off(500_000), lab, fr, half=True)[:2] == (0, OV.FADE_IN_MAX_US)
          and tw_of(off(1_000_000)) == 1_000_000
          and tw_of(off(500_000, how={"first": "none", "full": "agree"})) == 1_000_000
          and tw_of(off(500_000, flags=["clipped_start"])) == 1_000_000
          and tw_of(off(1_000_000, text="X")) == 0
          and tw_of(off(500_000), half=False) == 1_000_000)
    e_two = ev(0, [0, 0, 100, 30], t0=0, t1=3_000_000, t_full_how=first_how, t_full_sampled=500_000)
    check("效果·半截读数的阈值是保守推断（钉住边界）：两票恰好隔一个采样间隔、首字回抠后没挪（或挪不到一帧）也被挡——"
          "和'首字挪了整整一个间隔、第一票已读全'在产物里分不开；没回抠的产物（无 text_effect）首票就是 t_start，晚半个间隔就算",
          not OV.row_half([e_two], [], [0, 0, 100, 30], "あいう", lab)
          and OV.row_half([{**e_two, "t_full_sampled": 500_000 + fr}], [], [0, 0, 100, 30], "あいう", lab)
          and OV.row_half([e_two], [], [0, 0, 100, 30], "あいう", raw))
    lead = lambda text, box=(0, 0, 60, 30), t0=-400_000: [[ev(9, list(box), t0=t0, t1=t0 + 400_000, text=text)]]  # noqa: E731
    check("效果·半截读数：半截行要在这一行之前出现、顺着行过半落在这一行里、字按顺序落在这一行里且比它短；字对不上、一样长、"
          "出现得比这一行晚、落在同一高度别处的都不算",
          tw_of(off(500_000, half_leads=lead("あい"))) == 1_000_000
          and tw_of(off(500_000, half_leads=lead("えお"))) == 0
          and tw_of(off(500_000, half_leads=lead("あいう"))) == 0
          and tw_of(off(500_000, half_leads=lead("あい", t0=100_000))) == 0
          and tw_of(off(500_000, half_leads=lead("あい", box=(500, 0, 560, 30)))) == 0)
    check("效果·半截读数：非 UI 的主轨条目、主轨外 subtitle 标签的（UI 行也算）、剧本译文不看这道门；主轨上的 UI 行看；"
          "没有主轨的产物上条目都算在主轨上（Item.main 默认 True），只有 UI 行看",
          tw_of(replace(off(500_000), main=True)) == 1_000_000
          and tw_of(replace(off(500_000), region=1)) == 1_000_000
          and tw_of(replace(off(500_000), region=1, ui=True)) == 1_000_000
          and tw_of(replace(off(500_000), translated=True)) == 1_000_000
          and tw_of(replace(off(500_000), main=True, ui=True)) == 0
          and tw_of(replace(off(500_000), main=True, ui=False, region=0)) == 1_000_000)
    # 一事件一条的（UI 行、跨 cue 常驻、matched 退回画的 OCR 原文）从 cue 的 partial 取半截行证据，起止不动
    pe = [ev(0, [0, 0, 60, 30], t0=0, t1=400_000, text="あい"),
          ev(1, [0, 0, 100, 30], t0=400_000, t1=3_000_000, text="あいう", t_full=1_400_000, t_full_how=first_how, t_full_sampled=900_000)]
    pdoc = {**lab, "events": pe, "provenance": {},
            "tracks": [{"id": "r00", "kind": "region", "region": 0, "ui_lines": ["あいう"],
                        "cues": [{"id": "c0", "t_start": 0, "t_end": 3_000_000, "events": [0, 1], "hide": [0], "partial": [0]}]}]}
    ui1 = [x for x in OV.tracks_items(pdoc, "all") if x.events[0]["id"] == 1][0]
    check("效果·半截读数：一事件一条的条目（这里是 UI 行）挂上同一条 cue 里挨着它的半截行，只当证据、起止照旧；"
          "matched 的 OCR 原文（per_event）同样挂",
          ui1.ui and ui1.start_us == 400_000 and [[ld["id"] for ld in ls] for ls in ui1.half_leads] == [[0]]
          and not ui1.row_leads and tw_of(ui1, pdoc) == 1_000_000 and tw_of(replace(ui1, half_leads=[[]]), pdoc) == 0
          and [[ld["id"] for ld in ls] for x in OV.tracks_items(pdoc, "all", per_event=True) if x.events[0]["id"] == 1
               for ls in x.half_leads] == [[0]])
    held = off(500_000)
    check("效果·半截读数：dev 的 why 写出不关门时 item_effects 会给的打字时长；typewriter=off、门没拦下时不写",
          "没读到半截字、不判打字机 1.00s" in OV.effect_why(held, lab, 0, OV.FADE_IN_MAX_US, 0, True)
          and "半截" not in OV.effect_why(held, lab, 0, 0, 0, False)
          and "半截" not in OV.effect_why(off(1_000_000), lab, 1_000_000, 0, 0, True))
    e1 = ev(0, [0, 0, 100, 30], t0=0, t1=5_000_000, t_full=1_000_000, t_full_how=first_how, t_full_sampled=500_000, text="あいう")
    e2 = ev(1, [0, 40, 100, 70], t0=1_000_000, t1=5_000_000, t_full=2_000_000, t_full_how=first_how, t_full_sampled=1_500_000, text="えおか")
    ld2 = ev(2, [0, 40, 60, 70], t0=600_000, t1=1_000_000, text="えお")
    rows2 = OV.Item(0, 5_000_000, [e1["box"], e2["box"]], ["あいう", "えおか"], "line", events=[e1, e2], region=0, main=False,
                    row_events=[[e1], [e2]], row_leads=[[], [ld2]], half_leads=[[], [ld2]])
    gated = lambda it: (OV.row_times(it, lab, fr, True, True), OV.item_effects(it, lab, fr, True, True, True)[0])  # noqa: E731
    no2 = replace(rows2, half_leads=[[], []])
    check("效果·半截读数·错峰起显：逐行时刻 rowt 和整条的 tw 同一道门，第一行没有证据不打字、第二行有半截行照打；"
          "两行都没证据整条不打、也不在条目起点补淡入（逐行显字的淡入不看这道门），why 报的是不关门时逐行算出的 2.00 s",
          gated(rows2) == ([(0, 0), (600, 2000)], 2_000_000) and gated(no2)[1] == 0
          and OV.item_effects(no2, lab, fr, True, True, True)[1] == 0
          and "不判打字机 2.00s" in OV.effect_why(no2, lab, 0, 0, 0, True), (gated(rows2), gated(no2)))
    f1 = ev(0, [0, 0, 100, 30], t0=0, t1=5_000_000, t_full=1_500_000, t_full_how=first_how, t_full_sampled=500_000, text="あいう")
    f2 = ev(1, [0, 40, 100, 70], t0=0, t1=5_000_000, t_full=1_000_000, t_full_how=first_how, t_full_sampled=1_000_000, text="えおか")
    near = OV.Item(0, 5_000_000, [f1["box"], f2["box"]], ["あいう", "えおか"], "line", events=[f1, f2], region=0, main=False,
                   row_events=[[f1], [f2]], row_leads=[[], []], half_leads=[[], []])
    tw_near, _, _, rowt_near = OV.item_effects(near, lab, fr, True, True, True)
    check("效果·半截读数·近同时起显：各行首字在一个采样间隔内、只有一行有证据时照写逐行时刻，没证据的那行不打字，"
          "不让另一行的证据放行整条；why 写'没读到半截字的行不打字'；关门时照旧不写 rowt",
          rowt_near == [(0, 0), (0, 1000)] and tw_near == 1_000_000 and OV.item_effects(near, lab, fr)[:2] == (tw_near, 0)
          and "没读到半截字的行不打字（不关门 1.50s）" in OV.effect_why(near, lab, tw_near, 0, 0, True)
          and OV.row_times(near, lab, fr, half=False) is None and OV.item_effects(near, lab, fr, half=False)[0] == 1_500_000,
          (rowt_near, tw_near))
    # 门逼出的逐行：留下的行打完的时刻（相对条目起点）不晚于不关门时整条打完的时刻——一行回抠（250 ms、没证据），
    # 另一行只有采样级、晚 100 ms 起显、有证据（外审第 4 轮的边界）
    h1 = ev(0, [0, 0, 100, 30], t0=0, t1=5_000_000, t_full=250_000, t_full_how=first_how, t_full_sampled=250_000, text="あいう")
    h2 = ev(1, [0, 40, 100, 70], t0=100_000, t1=5_000_000, t_full_sampled=1_600_000, text="えおか")
    late = OV.Item(0, 5_000_000, [h1["box"], h2["box"]], ["あいう", "えおか"], "line", events=[h1, h2], region=0, main=False,
                   row_events=[[h1], [h2]], row_leads=[[], []], half_leads=[[], []])
    whole_late = OV.effect_times(late, lab, fr, half=False)[0]
    rt_late = OV.row_times(late, lab, fr, True, True)
    check("效果·半截读数·门逼出的逐行：留下的行打完时刻不晚于不关门时整条打完的时刻（错开 100 ms 起显也一样）",
          whole_late > 0 and rt_late is not None and all(b <= max(a, whole_late // 1000) for a, b in rt_late)
          and rt_late[0] == (0, 0) and rt_late[1][1] > rt_late[1][0], (whole_late, rt_late))
    g1 = ev(0, [0, 0, 100, 30], t0=0, t1=5_000_000, t_full=0, t_full_how=first_how, t_full_sampled=0, text="あいう")
    g2 = ev(1, [0, 40, 100, 70], t0=3_000_000, t1=5_000_000, t_full=3_000_000, t_full_how=first_how, t_full_sampled=3_000_000, text="えおか")
    stag2 = OV.Item(0, 5_000_000, [g1["box"], g2["box"]], ["あいう", "えおか"], "line", events=[g1, g2], region=0, main=False,
                    row_events=[[g1], [g2]], row_leads=[[], []], half_leads=[[], []])
    check("效果·半截读数·why：逐行显字的条目各行本来就不打字时（整条的 effect_times 会给出 3 s），why 不说拦了打字机（gi1 0:07:39 那种误报）",
          OV.item_effects(stag2, lab, fr, True, True, False)[0] == 0 and OV.effect_times(stag2, lab, fr, half=False)[0] == 3_000_000
          and "半截" not in OV.effect_why(stag2, lab, 0, 0, 0, True))
    from flowocr.output.presets import _overlay as OVP, script as SCP
    from flowocr.output import timing_check as TC
    check("效果·半截读数：门不是选项，所有预设一样（owner 2026-12-16）——effect_modes 只读 typewriter / fade，"
          "tw_half 不在时间疑点的复算选项里，叠加预设和 script 预设都把它当不认识的键报错",
          OV.effect_modes({}) == (True, True) and "tw_half" not in TC.OPTS
          and "tw_half" not in OVP.KEYS and "tw_half" not in SCP.OPTIONS
          and all(raises(lambda pr=pr: OVP.split({"schema": tracksio.SCHEMA}, {"tw_half": "on"}, pr), ValueError) for pr in OVP.PRESETS)
          and raises(lambda: SCP.render({"schema": tracksio.SCHEMA}, Path("."), {"tw_half": "on", "keep": "all"}), ValueError))
    check("效果·半截读数：半截行落在这一行里的比例按半截行自己的长度算（比这一行宽的读数框不放过）",
          OV.lead_in([0, 0, 200, 30], [0, 0, 80, 30], "あい", "あい") == 0.4
          and OV.lead_in([150, 0, 250, 30], [100, 0, 400, 30], "あい", "あいうえ") == 1.0)


def t_script_fx() -> None:
    """字幕稿 + 阶段 4（script-fx 计划）：可以反复重跑、restore 逐字节还原、别人的行不碰、人改过的以人为准、
    扩展效果、`fo` 编码、卡拉OK 取整不漂。"""
    print("字幕稿与阶段 4")
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.output import layout as LYT
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS

    # ---- Effect 里的 fo 参数与 ASS 读写 ----
    nasty = "a;b,c{d}\\e%f\ng"
    enc = AF.encode_fo({"why": nasty, "rows": True, "off": False, "key": None, "box": "1 2 3 4|5 6 7 8"})
    check("fo：值里的 ; , { } \\ % 换行按百分号编码，读回来相同；True 只写名字，False / None 不写；"
          "编码后没有逗号（Effect 不是最后一个字段）；数值列表用空格",
          AF.parse_fo(enc) == {"why": nasty, "rows": True, "box": "1 2 3 4|5 6 7 8"}
          and AF.parse_fo("  " + enc + " ") == AF.parse_fo(enc) and AF.parse_fo("Banner;10") is None
          and not any(c in enc for c in ",{}\\\n"), enc)
    check("fo：可以跟在别的 Effect 内容后面（备注、Banner;…），它之后到末尾都是参数；不在项的开头的 fo: 不算",
          AF.parse_fo("Banner;10;" + enc) == AF.parse_fo(enc) and AF.parse_fo("备注;fo:rows") == {"rows": True}
          and AF.parse_fo("xfo:rows") is None)
    raw_ass = ("\ufeff[Script Info]\r\nScriptType: v4.00+\r\n\r\n[Aegisub Project Garbage]\r\nActive Line: 3\r\n\r\n"
               "[Events]\r\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\r\n"
               "Dialogue: 0,0:00:00.00,0:00:01.00,Body,,0,0,0,,带, 逗号\r\n")
    check("ASS 读写：BOM、CRLF、不认识的节（Aegisub 加的）原样；正文带逗号不串列",
          AF.loads(raw_ass).dumps() == raw_ass
          and AF.parse_row(AF.loads(raw_ass).section("Events").lines[1],
                           AF.format_of(AF.loads(raw_ass).section("Events")), AF.EVENT_KINDS).get("Text") == "带, 逗号")

    # ---- 打字机：tw 匀速逐字；手写的 \k 优先 ----
    long = [t[2] for t in TS.with_tw(TS.text_rows("一" * 40)[0], 3333, False)[0] if t[0] == "ch"]
    check("tw：40 个字、3.333 s，第 k 个字在 tw·k//39 毫秒出现（和拆之前逐字 \\alpha 的算法逐毫秒相同），末字正好在 tw",
          long == [3333 * k // 39 for k in range(40)])
    nl = [t[2] for t in TS.with_tw([TS.rows_joined(TS.text_rows("一二\\N三")[0])], 300, True)[0] if t[0] == "ch"]
    check("tw：整块画在一条里的几行，行间的换行也占一个位置（tracks 事件本身带的换行，和拆之前一样）", nl == [0, 100, 300], nl)
    hand = TS.text_rows("{\\k20}我{\\k30}们")
    check("手写的 \\k：按人写的节奏（音节起点），全字出现 = 最后一个音节的起点",
          [t[2] for t in hand[0][0] if t[0] == "ch"] == [0, 200] and hand[3] == 200)

    # ---- 一份字幕稿 ----
    def ev(i, box, **kw):
        return {"id": i, "box": box, "t_start": 0, "t_end": 5_000_000, "region": 0, "text": "x", **kw}
    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    it_a = SC.Item(0, 5_000_000, [[100, 900, 300, 930], [100, 940, 250, 970]], ["第一行台词", "第二行"], "line",
                   events=[ev(1, [100, 900, 300, 930], t_full_sampled=1_500_000), ev(1, [100, 900, 300, 930])],
                   region=0, align="left", translated=True, layer="body", key="k;1")
    it_b = SC.Item(1_000_000, 4_000_000, [[800, 500, 1100, 530]], ["UI文字"], "line",
                   events=[ev(2, [800, 500, 1100, 530])], region=1, ui=True, main=False)
    it_c = SC.Item(0, 1_000_000, [[0, 100, 100, 130]], ["走"], "line", events=[ev(3, [0, 100, 100, 130])], region=2,
                   boxes=[[0, [0, 100, 100, 130]], [1_000_000, [100, 100, 200, 130]]])
    it_d = SC.Item(0, 3_000_000, [[200, 200, 800, 400]], ["第一段文字比较长需要折行" * 3, "第二段"], "block",
                   region=3, translated=True, row_h=30, layer="panel")
    it_e = SC.Item(6_000_000, 8_000_000, [[100, 900, 700, 930]], ["上一句", "下一句"], "line",
                   events=[ev(5, [100, 900, 700, 930])], region=0, translated=True, layer="body")
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        d = Path(td)
        draft = d / "x.script.ass"
        SC.export_script(draft, [it_a, it_b, it_c, it_d, it_e], doc)
        text = draft.read_text(encoding="utf-8")
        src = [ln for ln in text.splitlines() if ln.startswith("Dialogue:")]
        check("字幕稿：一个条目一行源行，Style 按角色、Actor 是区域号、Effect 是 fo 参数（没有逗号，字段不串）；"
              "正文是一个 tag 块 + 纯文字（多行用 \\N）；打字机记成 tw，事件号去重",
              len(src) == 5 and [s.split(",")[3] for s in src] == ["Body", "UI", "Body", "Panel", "Body"]
              and [s.split(",")[4] for s in src] == ["r0", "r1", "r2", "r3", "r0"]
              and all(s.split(",", 9)[8].startswith("fo:") and s.split(",", 9)[9].startswith("{\\an")
                      and "fo:" not in s.split(",", 9)[9] for s in src)
              and src[0].split(",", 9)[9].endswith("}第一行台词\\N第二行") and ",fo:ev=1;key=k%3B1;" in src[0]
              and ";tw=1500;" in src[0] and "\\k" not in src[0] and ";off;" in src[1] and "orig" not in text
              and "FlowOCR Script: 1" in text and "Style: Body," in text and f",3,{LYT.PLATE_PAD_PX},0,5," in text, src[:2])

        def run(txt: str, look: str = "default", fx=(), unknown: str = "error", **kw):
            ts = TS.Typesetter(replace(TS.LOOKS[look], plate_color="off", **kw), TS.load_fx(fx), unknown)
            doc_ = AF.loads(txt)
            ts.run(doc_)
            return doc_.dumps(), ts

        def gen(txt: str, actor: str):
            return [ln for ln in txt.splitlines() if ln.startswith("Dialogue:") and _gen(ln)
                    and ln.split(",")[4] == actor]
        for lk in ("default", "dev"):
            _erase_twin(f"面板 / 在动 / UI（{lk}）", lambda lk=lk, **k: run(text, lk, **k)[0])

        final, ts = run(text)
        again, _ = run(final)
        rest = AF.loads(final)
        TS.restore(rest)
        check("阶段 4 可以反复重跑：跑在自己的输出上逐字节相同；restore 还原出逐字节相同的字幕稿",
              again == final and rest.dumps() == text)
        marked = [ln for ln in final.splitlines() if ",fo-fx|plate," in ln]
        drawn = [ln for ln in final.splitlines() if _gen(ln) and "\\p1" in ln]
        check("底板的标（阶段 5 只认它）：底板行 Effect 是 fo-fx|plate，正文、编号仍是 fo-fx；这份稿里没有别的绘图，底板 = 全部 \\p1 生成行",
              marked and marked == drawn and all(ln.startswith("Dialogue:") for ln in marked), (len(marked), len(drawn)))
        claim = d / "fx_claim.py"                      # 扩展效果把自己画的框叫作 plate：不打标（阶段 5 只抹阶段 4 自己画的底板）
        claim.write_text((ROOT / "examples" / "fx_minimal.py").read_text(encoding="utf-8").replace('"frame")]', '"plate")]'),
                         encoding="utf-8")
        claimed, _ = run(text.replace(",fo:ev=1;", ",fo:frame;ev=1;", 1), fx=(str(claim),))
        boxes = [ln for ln in claimed.splitlines() if "\\1a&HFF&\\3c&HFFFFFF&" in ln]
        check("底板的标只给阶段 4 自己画的底板：扩展效果自称 plate 的框仍是 fo-fx",
              boxes and all(",fo-fx," in ln for ln in boxes) and claimed.count(",fo-fx|plate,") == final.count(",fo-fx|plate,"), boxes[:1])
        check("生成行：派生样式 <Style>.fo-fx（BorderStyle 1、描边 2）、Effect fo-fx；源行改成 Comment、Effect 前面加 fo-src|",
              "Style: Body.fo-fx," in final and ",1,2,0,5," in final.split("Style: Body.fo-fx,")[1].split("\n")[0]
              and all(ln.startswith("Comment:") for ln in final.splitlines() if ",fo-src|" in ln)
              and sum(",fo-src|fo:" in ln for ln in final.splitlines()) == 5)
        check("生成行：打字机换成逐字 \\alpha（\\ko 不进最终文件）；多行按原框逐行摆",
              "\\ko" not in "".join(ln for ln in final.splitlines() if _gen(ln))
              and len([x for x in gen(final, "r0") if x.startswith("Dialogue: 1,") and "0:00:00.00" in x]) == 2)
        e_rows = [x for x in gen(final, "r0") if x.startswith("Dialogue: 1,") and "0:00:06.00" in x]
        check("一个原文框、译文两行：按原来一行的高度往下扩出一行、逐行摆，两行都画（原来按框 zip 只画第一行）",
              len(e_rows) == 2 and "\\pos(400,913)\\fs40}上一句" in e_rows[0] and "\\pos(400,943)\\fs40}下一句" in e_rows[1],   # 行中心 915 / 945 往上挪 0.04 × 40
              e_rows)
        panel = gen(final, "r3")
        check("面板：一整块底板 + 按框折行的正文（\\q2），不做效果",
              len(panel) == 2 and panel[0].startswith("Dialogue: 0,") and "\\q2" in panel[1] and "\\N" in panel[1], panel)

        # ---- 底板新选项在这份稿上（底板模型计划）：浅色底改深字、抹原文 + 译文垫底、只盖原文一整块、行上另写样式 ----
        dark = "\\1c&H1A1A1A&\\3c&HFFFFFF&"
        has_dark = lambda txt, actor: [dark in ln for ln in gen(txt, actor) if "\\p1" not in ln]          # noqa: E731
        lit = {k: run(text, fill="FFFFFF", **kw)[0] for k, kw in
               (("94", {"alpha": 0x0F}), ("50", {"alpha": TS.alpha_of(50)}), ("49", {"alpha": TS.alpha_of(49)}),
                ("src", {"alpha": 0x0F, "plate": "src"}), ("none", {"alpha": 0x0F, "plate": "none"}))}
        check("浅色底（L* > 62、不透明度 ≥ 50%）：正文和面板正文改深色字、描边换成底色；50% 算、49% 不算；只盖原文（src）的正文和不画底板（none）不改，"
              "src 时面板照样整块画、照样改；默认近黑底不改；取色时底色不起作用",
              all(has_dark(lit["94"], "r0")) and all(has_dark(lit["94"], "r3")) and all(has_dark(lit["50"], "r0"))
              and not any(has_dark(lit["49"], "r0")) and not any(has_dark(lit["src"], "r0")) and all(has_dark(lit["src"], "r3"))
              and not any(has_dark(lit["none"], "r0") + has_dark(lit["none"], "r3")) and dark not in final
              and not TS.Typesetter(replace(TS.LOOKS["default"], fill="FFFFFF", plate_color="on")).light,
              {k: (has_dark(v, "r0"), has_dark(v, "r3")) for k, v in lit.items()})
        both, _ = run(text, plate="text", erase=True, alpha=0xB3)
        back = AF.loads(both)
        TS.restore(back)
        check("抹原文 + 译文垫底：同一份稿既有擦除标记（Comment、fo-fx|erase）又有译文底板（fo-fx|plate）；restore 一并删掉、还原出原稿",
              ",fo-fx|erase," in both and ",fo-fx|plate," in both
              and all(ln.startswith("Comment:") for ln in both.splitlines() if ",fo-fx|erase," in ln) and back.dumps() == text)
        r0 = lambda txt: [r for r, _ in _plates_of("\n".join(ln for ln in txt.splitlines() if ln.split(",")[1:5:3] == ["0:00:00.00", "r0"]))]   # noqa: E731 —— r0 开头那条（两行原文）
        sb, sr = r0(run(text, plate="srcbox", typewriter="off")[0]), r0(run(text, plate="src", typewriter="off")[0])
        check("只盖原文一整块（srcbox）：两行原文画成一块，盖住逐行的两块（src）",
              len(sb) == 1 and len(sr) == 2 and all(sb[0][0] <= q[0] and sb[0][1] <= q[1] and sb[0][2] >= q[2] and sb[0][3] >= q[3] for q in sr),
              (sb, sr))
        own = re.sub(r"(Dialogue: [^\n]*,r0,[^\n]*?;)plate;", r"\1plate=textbox;", text, count=1)
        gone = re.sub(r"(Dialogue: [^\n]*,r0,[^\n]*?;)plate;", r"\1", text, count=1)
        ow, ts_ow = run(own, plate="none", erase=True)
        go, _ = run(gone, plate="none", erase=True)
        marks = lambda txt: [ln for ln in txt.splitlines() if ",fo-fx|erase," in ln and ln.split(",")[1:5:3] == ["0:00:00.00", "r0"]]   # noqa: E731
        check("行上另写旧样式（;plate=textbox）、整份抹原文不画：这一行照画 textbox 的底板、擦除标记照整份出，FlowOCR Typeset 记 plates_used；"
              "删掉 ;plate 的行既不画也不出擦除标记",
              own != text and gone != text and r0(ow) and marks(ow) and "plates_used=" in ow and "erase" in ow.split("FlowOCR Typeset:")[1].split("\n")[0].split()
              and not r0(go) and not marks(go), (r0(ow), len(marks(ow)), r0(go), len(marks(go))))
        line = lambda fo: re.sub(r"(Dialogue: [^\n]*,r0,[^\n]*?;)plate;", r"\1" + fo + ";", text, count=1)   # noqa: E731 —— 换掉 ;plate
        tw0 = {"typewriter": "off"}
        whole = {k: r0(run(text, **tw0, **kw)[0]) for k, kw in
                 (("rows", {}), ("box", {"plate": "box"}), ("text", {"plate": "text"}), ("text_erase", {"plate": "text", "erase": True}),
                  ("textbox_erase", {"plate": "textbox", "erase": True}))}
        lt, nt = {}, {}
        for k, fo, kw in (("tr_off", "plate;plate_tr=off", {"plate": "text"}), ("block", "plate;plate_shape=block", {}),
                          ("erase_tr", "plate;plate_tr=on", {"plate": "none", "erase": True}),
                          ("erase_block_tr", "plate;plate_tr=on", {"plate": "none", "erase": True, "block": True}),
                          ("legacy_off", "plate=text;plate_tr=off", {}), ("bad", "plate;plate_tr=maybe", {"plate": "text"})):
            out, ts_ = run(line(fo), **tw0, **kw)
            lt[k], nt[k] = out, [m for _, m in ts_.notes]
        check("逐行改底板（;plate_tr / ;plate_shape，owner 2026-12-12 定 b）：这一行按整份的原文一项、自己的译文 / 形状画——"
              "整份只盖译文时 plate_tr=off 就不画；plate_shape=block 画成一整块；抹原文的稿里 plate_tr=on 画译文底板（不盖原文）、擦除标记照出，"
              "整份一整块的照样一整块；写了旧值的先展开（;plate=text 的原文一项是不管）再覆盖；写错的打提示、那一项按整份",
              len({str(v) for v in (whole["rows"], whole["box"], whole["text"])}) == 3 and all(whole.values())   # 前提：几组分得开
              and r0(lt["tr_off"]) == [] and r0(lt["block"]) == whole["box"] and r0(lt["erase_tr"]) == whole["text_erase"]
              and marks(lt["erase_tr"]) and r0(lt["erase_block_tr"]) == whole["textbox_erase"] and len(whole["textbox_erase"]) == 1
              and r0(lt["legacy_off"]) == [] and r0(lt["bad"]) == whole["text"] and any("plate_tr" in m for m in nt["bad"]),
              ({k: r0(v) for k, v in lt.items()}, whole))
        pan = run(re.sub(r"(Dialogue: [^\n]*,r3,[^\n]*?;)plate=box;", r"\1plate=box;plate_tr=off;", text, count=1))[1].notes
        check("面板按整份画、不认行上的 plate_tr / plate_shape：写了就打提示", any("面板" in m and "plate_tr" in m for _, m in pan), pan)

        # ---- 别人的行不碰 ----
        foreign = ["Dialogue: 0,0:00:01.00,0:00:02.00,Body,,0,0,0,fx,{\\pos(1,1)}别人的特效行",
                   "Comment: 0,0:00:01.00,0:00:02.00,Body,,0,0,0,,用户自己停用的行",
                   "Comment: 0,0:00:01.00,0:00:02.00,Body,r0,0,0,0,fo:box=0 0 10 10;plate,用户自己停用的字幕稿行",
                   "Dialogue: 0,0:00:01.00,0:00:02.00,Body,,0,0,0,Banner;10,横幅"]
        with_foreign = text.rstrip("\n") + "\n" + "\n".join(foreign) + "\n"
        f2, ts2 = run(with_foreign)
        r2 = AF.loads(f2)
        TS.restore(r2)
        check("别人的 fx 行、用户注释掉的行（带不带 fo 参数都一样）、Banner 效果行：阶段 4 原样留着、不生成，restore 后也原样",
              all(x in f2.splitlines() for x in foreign) and r2.dumps() == with_foreign
              and sum("不是源行" in m for _, m in ts2.notes) == 2)

        noted = text.replace(src[1], src[1].replace(",fo:", ",备注;fo:", 1))
        f3, _ = run(noted)
        r3 = AF.loads(f3)
        TS.restore(r3)
        check("Effect 里 fo: 前面有别的内容：照样当源行生成（和没有时生成的一样），前面那段留在源行上、restore 逐字节还原",
              gen(f3, "r1") == gen(final, "r1") and r3.dumps() == noted
              and any(",fo-src|备注;fo:" in ln for ln in f3.splitlines()))

        # ---- 人改过的 ----
        a_line, e_line = src[0], src[4]
        a_fs = __import__("re").search(r"\\fs(\d+)", a_line)[1]
        a_pos = __import__("re").search(r"\\pos\(([^)]*)\)", a_line)[1]
        e_fs = __import__("re").search(r"\\fs(\d+)", e_line)[1]
        longer, _ = run(text.replace(e_line, e_line.replace("上一句", "上一句" + "很" * 40)))
        l_rows = [x for x in gen(longer, "r0") if x.startswith("Dialogue: 1,") and "0:00:06.00" in x]
        l_plate = [x for x in gen(longer, "r0") if x.startswith("Dialogue: 0,") and "0:00:06.00" in x]
        check("改了译文：字号重新适配（字多了，变小），底板跟着译文变宽",
              l_rows and f"\\fs{e_fs}" not in l_rows[0] and l_plate
              and float(l_plate[0].split(" l ")[1].split()[0]) > 700 - 100, (e_fs, l_rows[:1], l_plate[:1]))
        resized, ts_r = run(text.replace(a_line, a_line.replace(f"\\fs{a_fs}", "\\fs55", 1)))
        check("手改了 \\fs：以人为准、不再适配，打提示",
              all("\\fs55" in x for x in gen(resized, "r0") if x.startswith("Dialogue: 1,") and "0:00:00.00" in x)
              and any("字号改过" in m for _, m in ts_r.notes))
        moved, ts_m = run(text.replace(a_line, a_line.replace(f"\\pos({a_pos})", "\\pos(960,540)", 1)))
        m_rows = [x for x in gen(moved, "r0") if x.startswith("Dialogue: 1,") and "0:00:00.00" in x]
        check("拖了位置：以人为准，这一行整块画在人给的位置（不再按原框逐行摆），打提示",
              len(m_rows) == 1 and "\\pos(960,540)" in m_rows[0] and "\\N" in m_rows[0]
              and any("位置改过" in m for _, m in ts_m.notes), m_rows)
        noplate, _ = run(text.replace(src[1], src[1].replace(";plate;", ";", 1)))
        check("删掉 plate：这一行没有底板", not [x for x in gen(noplate, "r1") if x.startswith("Dialogue: 0,")]
              and [x for x in gen(final, "r1") if x.startswith("Dialogue: 0,")])
        hand = "Dialogue: 0,0:00:09.00,0:00:10.00,Body,,0,0,0,,{\\pos(10,10)}手补"
        handed, _ = run(text.rstrip("\n") + "\n" + hand + "\n")
        check("手补一行（没有 fo）：照主流 tag 原样生成一条，只换派生样式",
              "Dialogue: 0,0:00:09.00,0:00:10.00,Body.fo-fx,,0,0,0,fo-fx,{\\pos(10,10)}手补" in handed.splitlines())
        split_b = src[1].replace("0:00:01.00,0:00:04.00", "0:00:01.00,0:00:02.00") + "\n" + \
            src[1].replace("0:00:01.00,0:00:04.00", "0:00:02.00,0:00:04.00")
        splitted, _ = run(text.replace(src[1], split_b))
        check("一行拆成前后两条：各自按自己的起止渲染，底板都盖同一片原文",
              len([x for x in gen(splitted, "r1") if x.startswith("Dialogue: 0,")]) == 2
              and len({x.split("}")[0].split("\\pos")[1] for x in gen(splitted, "r1") if x.startswith("Dialogue: 0,")}) == 1)
        three = text.replace(src[0], src[0] + "\\N第三行")
        mis, _ = run(three)
        m_rows = [x for x in gen(mis, "r0") if x.startswith("Dialogue: 1,") and "0:00:00.00" in x]
        check("正文译文两个原文框、正文加到三行：按原文整块摆行（上对齐、行距按下沿量），第三行接着往下排、逐行摆",
              len(m_rows) == 3 and __import__("re").sub(r"\{[^}]*\}", "", m_rows[2]).endswith(",第三行")
              and ["\\pos(100,%d)" % y in r for r, y in zip(m_rows, (913, 953, 993))] == [True] * 3, m_rows)
        check("扩出的行往下会出画面就往上扩；横向取原文几行合起来的范围",
              LYT.expand_rows([[100, 1040, 700, 1070]], 1, 1080) == [[100, 1010, 700, 1040], [100, 1040, 700, 1070]]
              and LYT.expand_rows([[100, 900, 300, 930], [100, 940, 250, 970]], 1, 1080)[2] == [100, 980, 300, 1010])
        shifted = text.replace(src[2], src[2].replace("0:00:00.00,0:00:01.00", "0:00:00.50,0:00:01.50"))
        s_rows = [x for x in gen(run(shifted)[0], "r2") if x.startswith("Dialogue: 1,")]
        check("平移了在动的行的时间：轨迹按视频时刻走（0.5 s 时已经走到一半），走完之后停在终点",
              len(s_rows) == 2 and "\\move(100,113,150,113,0,500)" in s_rows[0] and "\\pos(150,113)" in s_rows[1], s_rows)
        unknown = text.replace(src[1], src[1].replace(";plate;", ";plate;foo=1;", 1))
        check("不认识的 fo 参数当场报错（列出行号）；unknown=ignore 才跳过并提示",
              raises(lambda: run(unknown), ValueError)
              and any("foo" in m for _, m in run(unknown, unknown="ignore")[1].notes))
        framed = text.replace(src[1], src[1].replace(";plate;", ";plate;frame=0000FF;", 1))
        fx_out, _ = run(framed, fx=(str(ROOT / "examples" / "fx_minimal.py"),))
        check("扩展效果（examples/fx_minimal.py）：带 frame 参数的行多一个空心框元素，其余行不受影响",
              sum("\\3c&H0000FF&" in x for x in gen(fx_out, "r1")) == 1
              and gen(fx_out, "r0") == gen(final, "r0"))
        dev, _ = run(text, "dev")
        check("dev：UI 黄字、非主轨浅蓝按 Style 和 off 画；区域号取 Actor",
              any(f"\\1c&H{TS.UI_COLOR}&" in x for x in gen(dev, "r1"))
              and any(x.startswith("Dialogue: 2,") and x.endswith("}1ui") for x in gen(dev, "r1")))
        wrapped = text.replace("第二段", "第二段改了")
        check("面板改了译文：按框重新折行", "改了" in "".join(gen(run(wrapped)[0], "r3")))

        # ---- 审查修的几处（Claude Code 自审 2026-09-27）----
        hr = TS.text_rows("你\\h好")
        hb = TS.body_of(TS.with_tw(hr[0], 200, False)[0], "on")
        check("硬空格 \\h 是一个字：逐字 \\alpha 不插进它中间；纯文字里换成不断行空格（量字宽、折行用）",
              hr[1] == ["你 好"] and "}\\h" in hb and "\\{" not in hb and hb.count("\\t(") == 3, hb)
        bl = next(ln for ln in text.splitlines() if ln.startswith("Style: Body,"))
        styled = text.replace(bl, bl.replace("Style: Body,", "Style: Sign.fx,") + "\n" + bl)
        s_final, _ = run(styled)
        s_rest = AF.loads(s_final)
        TS.restore(s_rest)
        check("用户自己起的 Sign.fx 样式不被当成派生样式删掉（派生样式后缀是 .fo-fx）",
              "Style: Sign.fx," in s_final and s_rest.dumps() == styled)
        a_no = text.splitlines().index(src[0]) + 1
        bad_tw = text.replace(src[0], src[0].replace(";tw=1500;", ";tw=1.5s;"))
        try:
            run(bad_tw)
            bad_msg = ""
        except ValueError as e:
            bad_msg = str(e)
        check("fo 参数的值写坏了（tw=1.5s）：报错并指出是第几行", f"第 {a_no} 行" in bad_msg, bad_msg)
        fl = final.splitlines()
        k_src = next(k for k, ln in enumerate(fl) if ",fo-src|" in ln and f"\\pos({a_pos})" in ln)
        fl[k_src] = fl[k_src].replace(f"\\pos({a_pos})", "\\pos(960,540)")
        _, ts_f = run("\n".join(fl))
        check("跑在阶段 4 的输出上时，提示的行号是这份文件里源行的行号（不是 restore 之后的）",
              (k_src + 1, "位置改过：以人为准，这一行不按原框逐行摆、不按轨迹走") in ts_f.notes,
              (k_src + 1, ts_f.notes[:3]))
        (d / "y.script.ass").write_text(text, encoding="utf-8")
        (d / "y.ass").write_text(final, encoding="utf-8")
        check("--restore 默认不覆盖已有的字幕稿（可能改过）；字幕稿本身不能拿来 restore；--force 才覆盖，还原出逐字节相同的",
              raises(lambda: TS.restore_file(d / "y.ass"), FileExistsError)
              and raises(lambda: TS.restore_file(d / "y.script.ass"), ValueError)
              and TS.restore_file(d / "y.ass", force=True)[0].read_text(encoding="utf-8") == text)
        check("默认输出名：x.script.ass → x.ass，其余 x.ass → x.fx.ass",
              TS.default_out(Path("a.script.ass")).name == "a.ass" and TS.default_out(Path("a.ass")).name == "a.fx.ass")
        from flowocr.typeset import __main__ as TM
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            rc_cli = TM.main([str(d / "y.script.ass"), "-o", str(d / "cli.ass"), "--opt", "plate_color=off"])
            rc_rst = TM.main([str(d / "cli.ass"), "--restore", "-o", str(d / "cli.script.ass")])
        # ---- Codex 复审（2026-09-27）与 owner 改字幕稿撞到的 ----
        e_line = src[4]
        inl = text.replace(e_line, e_line.replace("上一句", "上{\\t(0,1000,\\fs80)}一句").replace("下一句", "{\\fs80}下一句"))
        inl_out, ts_i = run(inl)
        e_rows = [x for x in gen(inl_out, "r0") if x.startswith("Dialogue: 1,") and "0:00:06.00" in x]
        check("行内的 \\fs80、\\t(…,\\fs80) 原样留着（只剥行首块里归阶段 4 管的）；行内的字号不算人改了整行字号",
              len(e_rows) == 2 and "上{\\t(0,1000,\\fs80)}一句" in e_rows[0] and "{\\fs80}下一句" in e_rows[1]
              and not any("字号改过" in m for _, m in ts_i.notes), e_rows)
        realn, ts_a = run(text.replace(a_line, a_line.replace("{\\an4\\pos(", "{\\an7\\pos(", 1)))
        r_rows = [x for x in gen(realn, "r0") if x.startswith("Dialogue: 1,") and "0:00:00.00" in x]
        check("改了对齐（\\an4 → \\an7）：以人为准，照人给的锚点和位置画、打提示（不再被改回 \\an4/5/6）",
              len(r_rows) == 1 and f"{{\\an7\\pos({a_pos})" in r_rows[0]
              and any("对齐改过" in m for _, m in ts_a.notes), r_rows)
        colored, _ = run(text.replace(a_line, a_line.replace("第一行台词", "第一行{\\1c&H0000FF&}台词", 1)))
        c_rows = [x for x in gen(colored, "r0") if x.startswith("Dialogue: 1,") and "0:00:00.00" in x]
        check("按原框逐行摆拆成几条时，上一行的行内样式（颜色）带到下一行开头",
              len(c_rows) == 2 and "}{\\1c&H0000FF&}" in c_rows[1] and "\\1c&H0000FF&" in c_rows[0], c_rows)
        c_line = src[2].replace("0:00:00.00,0:00:01.00", "0:00:00.50,0:00:01.50")
        c_line = c_line.replace(",{\\an5", ",{\\an5\\fad(100,100)", 1).replace(";was=", ";tw=800;was=", 1)
        c_line = c_line[:-1] + "走路啊"                               # 三个字：0 / 400 / 800 ms 出现
        mv_rows = [x for x in gen(run(text.replace(src[2], c_line))[0], "r2") if x.startswith("Dialogue: 1,")]
        check("在动的行按轨迹拆成几段：淡入淡出和逐字显出按源行时间算，不在每段从头放（段接段连起来是一整条的样子）",
              len(mv_rows) == 2 and "\\fade(255,0,255,0,100,900,1000)" in mv_rows[0] and "\\t(400,401," in mv_rows[0]
              and "\\fade(0,0,255,0,0,400,500)" in mv_rows[1] and "\\fad(" not in "".join(mv_rows)
              and "\\t(300,301," in mv_rows[1] and "\\t(400" not in mv_rows[1], mv_rows)
        p_line = src[3]
        p_pos = __import__("re").search(r"\\pos\(([^)]*)\)", p_line)[1]
        p_moved = p_line.replace(f"\\pos({p_pos})", "\\move(200,200,300,200)", 1).replace(";plate=box;", ";plate=box;frame;", 1)
        p_out, _ = run(text.replace(p_line, p_moved), fx=(str(ROOT / "examples" / "fx_minimal.py"),))
        p_gen = gen(p_out, "r3")
        check("面板也走公共流程：人把 \\pos 改成 \\move 时照 \\move 画（不是 \\pos(0,0)），扩展效果的挂点也调",
              any("\\move(200,200,300,200)" in x for x in p_gen) and not any("\\pos(0,0)" in x for x in p_gen)
              and any("\\3c&H" in x for x in p_gen), p_gen)
        check("一个原文框、正文两行：字幕稿（阶段 3）按同一规则扩行，预览的字号和位置跟阶段 4 一致（一行的字号、两行的中心）",
              all("\\fs40}" in r for r in e_rows) and "|fs:40|" in e_line and "\\pos(400,928)" in e_line, (e_rows, e_line[-120:]))
        wide_b = text.replace(src[1], src[1].replace("}UI文字", "}U{\\fs80}I文字", 1))
        b_plate = [x for x in gen(run(wide_b)[0], "r1") if x.startswith("Dialogue: 0,")][0]
        b_w = float(b_plate.split(" l ")[1].split()[0])
        check("行内 \\fs80 的字按 80 号量宽：底板跟着画出来的字宽（3 个字 × 80 超出原文框 300 宽）",
              b_w >= 3 * 80 + 2 * LYT.PLATE_PAD_PX, (b_w, b_plate))
        t_line = src[2].replace("0:00:00.00,0:00:01.00", "0:00:00.50,0:00:01.50")
        t_line = t_line.replace(",{\\an5", ",{\\an5\\t(0,500,\\1c&H0000FF&)", 1)
        t_rows = [x for x in gen(run(text.replace(src[2], t_line))[0], "r2") if x.startswith("Dialogue: 1,")]
        check("人写的 \\t 在轨迹分段后按源行时间接着算，不每段重播：第二段从 500 ms 起时已经变完，换成里面的 tag 本身"
              "（写成 \\t(-500,0,…) 会被 libass 读成到段尾才变完）；结束时刻写 0 的是到源行尾",
              len(t_rows) == 2 and "\\t(0,500,\\1c&H0000FF&)" in t_rows[0]
              and "\\1c&H0000FF&" in t_rows[1] and "\\t(" not in t_rows[1]
              and TS.shift_times("\\t(0,0,\\frz30)", 500, 1500) == "\\t(-500,1000,\\frz30)", t_rows)
        blur_py = d / "fx_blur.py"
        blur_py.write_text("NAME = 'blur'\n\ndef tags(line, value, el):\n    if el.kind == 'text':\n"
                           "        el.body = '{\\\\blur3}' + el.body\n", encoding="utf-8")
        bl_line = src[2].replace("0:00:00.00,0:00:01.00", "0:00:00.50,0:00:01.50").replace(";rows;", ";rows;blur;", 1)
        bl_rows = [x for x in gen(run(text.replace(src[2], bl_line), fx=(str(blur_py),))[0], "r2") if x.startswith("Dialogue: 1,")]
        check("扩展效果的 tags 挂点在轨迹分段之后调：每一段都有它改的东西（原来分段重算正文把它冲掉）",
              len(bl_rows) == 2 and all("}{\\blur3}" in r for r in bl_rows), bl_rows)
        short, _ = run(text.replace(a_line, a_line.replace("}第一行台词\\N第二行", "}台词", 1)))
        s_rows = [x for x in gen(short, "r0") if x.startswith("Dialogue: 1,") and "0:00:00.00" in x]
        check("正文译文两个原文框、正文并成一行：摆在原文第一行上（上对齐），字号按一行的高度适配（30 × 1.35），不放大到两行那么高",
              len(s_rows) == 1 and "\\fs40" in s_rows[0] and "\\pos(100,913)" in s_rows[0], s_rows)
        it_f = SC.Item(0, 1_000_000, [[100, 1040, 700, 1070]], ["上", "下"], "line", events=[ev(6, [100, 1040, 700, 1070])],
                       region=5, translated=True, boxes=[[0, [100, 1040, 700, 1070]], [1_000_000, [200, 1040, 800, 1070]]])
        it_g = SC.Item(0, 1_000_000, [[100, 500, 700, 560]], ["一行\n二行"], "line", events=[ev(7, [100, 500, 700, 560])],
                       region=6)
        SC.export_script(d / "z.script.ass", [it_f, it_g], doc)
        z = (d / "z.script.ass").read_text(encoding="utf-8")
        f_rows = [x for x in gen(run(z)[0], "r5") if x.startswith("Dialogue: 1,")]
        check("贴底的框多出一行：整块往里推到离底边 EDGE_PAD；在动的行轨迹照原文框走（基准不跟着摆行挪），两行中心 1029 / 1059、都在画面里（字往上挪 0.04 × 40）",
              len(f_rows) == 2 and __import__("re").search(r"\\move\(\d+,1027,\d+,1027,", f_rows[0])
              and __import__("re").search(r"\\move\(\d+,1057,\d+,1057,", f_rows[1]), f_rows)
        g_line = next(ln for ln in z.splitlines() if ",r6," in ln)
        g_out, ts_g = run(z.replace(g_line, g_line + "\\N三行"))
        g_fs = __import__("re").search(r"\\fs(\d+)", g_line)[1]
        g_rows = [x for x in gen(g_out, "r6") if x.startswith("Dialogue: 1,")]
        check("一个原文框本来装着两行（cap=2）、正文加到三行：框按一行的高度长出一行，字号不变，打提示",
              ";cap=2;" in g_line and len(g_rows) == 1 and __import__("re").search(rf"\\fs{g_fs}\D", g_rows[0])
              and any("扩出 1 行" in m for _, m in ts_g.notes), (g_fs, g_rows))
        check("命令行：出最终 ASS 和直接调一样；--restore -o 另写一份字幕稿",
              rc_cli == 0 and (d / "cli.ass").read_text(encoding="utf-8") == final
              and rc_rst == 0 and (d / "cli.script.ass").read_text(encoding="utf-8") == text)


def _clip_at(tags: str, t: float) -> tuple[float, ...]:
    """按 libass 的读法算一串 `\\clip(…)\\t(a,b,\\clip(…))…` 在 `t` 毫秒时的矩形：从前往后，每个 `\\t` 按进度把上一个值插到它的目标。"""
    import re
    nums = lambda s: tuple(float(v) for v in s.split(","))           # noqa: E731
    cur = nums(re.match(r"\\clip\(([^)]*)\)", tags)[1])
    for a, b, r in re.findall(r"\\t\((\d+),(\d+),\\clip\(([^)]*)\)\)", tags):
        a, b, r = float(a), float(b), nums(r)
        k = 0.0 if t <= a else 1.0 if t >= b else (t - a) / (b - a)
        cur = tuple(c + (x - c) * k for c, x in zip(cur, r))
    return cur


def t_plate_grow() -> None:
    """打字机行的底板跟着字长（overlay-quality-lang 计划第 1 件）：外包络、`rows` 切两块正好是并集、字没出现时零面积、
    全字后等于并集、不超出静态底板；阶段 3 的 `grow`（同键同夹法、采样级往前放一个间隔、缺行补齐）；阶段 4 只动打字机行的底板。"""
    print("底板跟着字长")
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS
    from flowocr.typeset import grow as G

    # ---- 折线与外包络 ----
    src = G.ramp(0, 1000, 120, 300)
    tr = G.steps([(0, 150), (500, 200), (1000, 260)])
    env = G.envelope([src, tr])
    check("外包络：匀速的原文追上逐字跳的译文处补节点，之后是原文；同一段匀速不拆碎",
          env == [(0, 150.0), (500 / 3, 150.0), (1000, 300)], env)
    check("还没出现是 None；跳的时刻左极限是跳之前、右值是跳之后",
          G.at(tr, -1) is None and G.before(tr, 0) is None and G.before(tr, 500) == 150 and G.at(tr, 500) == 200)

    # ---- rows：切两块，拼起来正好是并集 ----
    static = [90, 10, 310, 50]
    clips = G.row_clips(static, [(100, src), (140, tr)])
    check("左沿不同：在靠右的左沿（140）切成两块", len(clips) == 2)

    def union_ok(t):
        a, b = (_clip_at(c, t) for c in clips)
        cover = lambda r: (r[0], r[2]) if r[2] > r[0] else None      # noqa: E731
        ca, cb = cover(a), cover(b)
        want_r = max(v for v in (G.at(src, t), G.at(tr, t)) if v is not None)
        got = [c for c in (ca, cb) if c]
        no_overlap = not (ca and cb) or ca[1] <= cb[0]
        return no_overlap and min(c[0] for c in got) == 100 and abs(max(c[1] for c in got) - min(want_r, 310)) <= 1
    check("rows 两块：任何时刻不重叠、合起来 = [靠左的左沿, 两段右沿的较大值]，不超出静态底板",
          all(union_ok(t) for t in (0, 50, 166, 300, 499, 500, 750, 1000, 5000)))
    late = G.row_clips(static, [(100, G.ramp(300, 800, 120, 300)), (140, G.steps([(600, 180)]))])
    check("一方还没开始：右块按切点算、宽 0（不按负值或它的左沿算）；左块在左方出现前是零面积",
          _clip_at(late[1], 0)[2] == _clip_at(late[1], 0)[0] == 140 and _clip_at(late[0], 100)[2] == 0
          and _clip_at(late[0], 400)[0] == 100)
    same = G.row_clips(static, [(100, src), (105, tr)])
    check("左沿只差几像素（重画在原文上的原文）：不切块，一块", len(same) == 1 and _clip_at(same[0], 0)[0] == 100, same)
    gap = G.row_clips([90, 10, 400, 50], [(100, G.ramp(0, 100, 150, 150)), (300, G.steps([(0, 380)]))])
    check("两段不相连：全字后中间的空档不盖（并集，不是静态底板）",
          _clip_at(gap[0], 1000)[2] == 150 and _clip_at(gap[1], 1000)[0] == 300)

    # ---- 整块：外接矩形四条边都跟着走，只有右沿线性长 ----
    box = G.bbox_clip([90, 10, 310, 90], [(100, 10, 50, G.ramp(200, 500, 120, 300)),
                                          (100, 50, 90, G.ramp(500, 1000, 120, 250))])
    check("整块：第一段出现前零面积；第二行开始时下沿跳下去（\\t(t,t+1)）；全字后等于外接矩形、不超出静态底板",
          _clip_at(box, 100) == (0, 0, 0, 0) and _clip_at(box, 499)[3] == 50 and _clip_at(box, 501)[3] == 90
          and _clip_at(box, 5000) == (100, 10, 300, 90) and "\\t(500,501," in box, box)

    # ---- 阶段 3：grow ----
    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    rows = [[100, 900, 700, 930], [100, 940, 500, 970], [100, 980, 300, 1010]]

    def ev(box, s, f, **kw):
        return {"id": 1, "box": box, "t_start": s, "t_end": 9_000_000, "region": 0, "text": "x", "t_full_sampled": f, **kw}
    it = SC.Item(1_000_000, 9_000_000, rows, ["一", "二", "三"], "line",
                 events=[ev(rows[0], 1_000_000, 2_000_000), ev(rows[2], 3_000_000, 4_000_000)])
    g = SC.grow_times(it, doc, 3_000_000)
    check("grow（采样级）：首字 / 全字都往前放一个采样间隔、夹到 [0, tw]；没分到事件的第二行在前后两行之间按框宽补",
          g == [(0, 500), (500, 1500), (1500, 2500)], g)
    ok = {"first": "agree", "full": "agree"}
    it_r = replace(it, events=[ev(rows[0], 1_000_000, None, t_full=1_800_000, t_full_how=ok),
                               ev(rows[1], 2_000_000, None, t_full=2_600_000, t_full_how={"first": "none", "full": "agree"}),
                               ev(rows[2], 3_000_000, None, t_full=4_500_000, t_full_how=ok)])
    g_r = SC.grow_times(it_r, {**doc, "text_effect": {"samples": 20, "verdict": "typewriter"}}, 3_000_000)
    check("grow（回抠过）：量到的照用，只有没量到的首字往前放一个间隔；全字夹到 tw",
          g_r == [(0, 800), (500, 1600), (2000, 3000)], g_r)
    check("grow：没做打字机的不写", SC.grow_times(it, doc, 0) is None)

    # matched 正文：原文整块每行的早出现证据（block_leads）。认领的是第 2 行后来那次读数（1，5 s），
    # 建轨把同一处早一次的整行（2，2 s，和 1 隔了不止一个采样间隔）和打到一半的残片（3，1 s）放进 partial / hide
    from flowocr.artifacts import matchedio as MI
    b1, b2 = [100, 870, 600, 910], [100, 925, 600, 965]

    def mev(i, box, s, text):
        return {"id": i, "box": box, "t_start": s, "t_end": s + 500_000, "region": 0, "text": text, "flags": [], "t_full_sampled": s}
    mevs = [mev(0, b1, 1_000_000, "ゴクチョーは逃げるように、"), mev(1, b2, 5_000_000, "さっさと飛び去っていった。"),
            mev(2, [102, 927, 600, 969], 2_000_000, "さっさと飛び去っていった。"), mev(3, [160, 924, 250, 966], 1_000_000, "さと"),
            mev(4, b2, 500_000, "ぜんぜんちがう"), mev(5, [100, 1000, 600, 1040], 500_000, "さっさと飛び去っていった。")]
    mevs[0]["t_end"] = mevs[1]["t_end"] = 6_000_000
    mdoc = with_main({**doc, "events": mevs, "provenance": {"main_track": "r00"},
            "tracks": [{"id": "r00", "kind": "region", "region": 0, "cues": [{"id": "c0", "t_start": 500_000, "t_end": 6_000_000,
                                                                              "events": [0, 1, 2, 3, 4, 5], "partial": [3, 2], "hide": [2, 3, 4, 5]}]}]})
    m_it = {"layer": "body", "start_us": 1_000_000, "end_us": 6_000_000, "rows": [b1, b2], "events": [0, 1],
            "jp": "ゴクチョーは逃げるように、\\Nさっさと飛び去っていった。", "cn": "典狱长逃也似的飞走了。", "group": "dialogue", "fill": False,
            "block": [b1, b2], "block_src": ["ocr", "ocr"], "block_drawn_by": [None, None]}
    (mi,) = SC.project_items([m_it], mdoc, "cn", MI.Visible(frozenset({"dialogue"}), True))
    gm = SC.grow_times(replace(mi, rows=mi.block, row_leads=mi.block_leads), mdoc, 5_000_000)
    gm0 = SC.grow_times(replace(mi, rows=mi.block), mdoc, 5_000_000)
    check("grow（matched 正文）：主轨 cue 的半截行 / 藏起来的读数里同一行、字对得上这一行日文的挂成那一行的早出现证据（不受 ± 一个采样间隔的限制），"
          "取最早的；字对不上的、不在同一行的不挂；不进 events，打字机的逐行时刻照旧没有",
          [[x["id"] for x in r] for r in mi.block_leads] == [[], [2, 3]] and [e["id"] for e in mi.events] == [0, 1]
          and gm == [(0, 0), (0, 3500)] and gm0 == [(0, 0), (3500, 3500)] and SC.row_times(mi, mdoc, 33_333) is None,
          (mi.block_leads, gm, gm0))
    m_bor = {**m_it, "block": [[100, 870, 300, 910], b2], "block_src": ["event:3", "ocr"]}
    (mb,) = SC.project_items([m_bor], mdoc, "cn", MI.Visible(frozenset({"dialogue"}), True))
    check("grow（matched 正文）：整块从 cue 里借来的行，借来的那个事件就是这一行的早出现证据",
          [x["id"] for x in mb.block_leads[0]] == [3], mb.block_leads)
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        d = Path(td)
        SC.export_script(d / "g.script.ass", [it], doc)
        line = next(ln for ln in (d / "g.script.ass").read_text(encoding="utf-8").splitlines() if ln.startswith("Dialogue:"))
        fo = AF.parse_fo(line.split(",", 9)[8])
        check("字幕稿：打字机行写 grow，读回来和算的一样", fo.get("grow") and TS.grow_of(fo["grow"]) == g, fo)

        # ---- 阶段 4：只动打字机行的底板 ----
        text = (d / "g.script.ass").read_text(encoding="utf-8")

        def run(txt, **kw):
            ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", **kw))
            doc_ = AF.loads(txt)
            ts.run(doc_)
            return [ln for ln in doc_.dumps().splitlines() if _gen(ln) and "\\p1" in ln], ts
        plates, ts = run(text)
        check("阶段 4：打字机行的底板带 \\clip，字没出现之前零面积，全字后每行都盖上",
              plates and all("\\clip(" in p for p in plates) and ts.counts.get("plate_grow") == 1
              and any(_clip_at(p.split(A_DEF)[1], 5000)[2] > 0 for p in plates), plates)
        static, _ = run(text, typewriter="off")
        no_tw, _ = run(text.replace(";tw=3000;", ";").replace(f";grow={fo['grow']}", ""))
        check("不做打字机（typewriter=off，或没有 tw）：静态底板，没有 \\clip，和改之前一样每行一块",
              len(static) == 3 and not any("\\clip" in p for p in static) and no_tw == static, (static, no_tw))
        bad, ts_b = run(text.replace(f";grow={fo['grow']}", ";grow=0+500"))
        check("grow 段数和原文框对不上（人改过 box）：按整条的打字机节奏估原文，打提示",
              bad and any("对不上" in m for _, m in ts_b.notes))
        moved, _ = run(text.replace("\\pos(", "\\pos(1", 1))
        check("人挪过位置的行：静态底板", moved and not any("\\clip" in p for p in moved), moved)
        turned, ts_t = run(text.replace("\\fs", "\\frz5\\fs", 1))
        import re
        from flowocr.burn import plates as BP
        from flowocr.typeset import platecolor as PC

        def right(ln, ms):                 # 转过的：左沿 + 宽 × 这一刻的 \fscx；没转的：这一刻 \clip 的右沿（零面积是 None）
            r = PC.parse(ln).rect()
            if "\\fscx" in ln:
                k = BP.scale_at(ln, ms)
                return r[0] + (r[2] - r[0]) * k if k > 0 else None
            c = _clip_at(ln.split(A_DEF)[1], ms)
            return c[2] if c[2] > c[0] else None
        def rows_of(pls):                  # 每行（按上沿）的几块底板 → 这一刻的右沿取各块的最大（没转的行在两个左沿之间切成左右两块）
            got: dict = {}
            for p in pls:
                got.setdefault(round(PC.parse(p).rect()[1]), []).append(p)
            return {y: (lambda t, ps=ps: max((v for v in (right(q, t) for q in ps) if v is not None), default=None)) for y, ps in got.items()}
        ms = (0, 400, 900, 1600, 2400, 5000)
        ut, tt = rows_of(plates), rows_of(turned)
        check("转过的行（倾斜的整块）：底板也跟着字长——每行一块、带 \\frz5、不用屏幕坐标的 \\clip（不随 \\frz 转），改用 \\fscx 从左沿拉长；"
              "各时刻的右沿和没转时 \\clip 的右沿一致（差在多扩的 2 px 边距以内）",
              len(turned) == len(static) and all("\\clip" not in p and "\\frz5" in p and "\\fscx" in p for p in turned)
              and ts_t.counts.get("plate_grow") == 1 and len(ut) == len(tt)
              and all((ut[y](t) is None) == (tt[y2](t) is None) and (ut[y](t) is None or abs(ut[y](t) - tt[y2](t)) <= 2.5)
                      for y, y2 in zip(sorted(ut), sorted(tt)) for t in ms),
              [(t, [(ut[y](t), tt[y2](t)) for y, y2 in zip(sorted(ut), sorted(tt))]) for t in ms])
        ts_e = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", erase=True))
        doc_e = AF.loads(text.replace("\\fs", "\\frz5\\fs", 1))
        ts_e.run(doc_e)
        marks = [ln for ln in doc_e.dumps().splitlines() if ",fo-fx|erase," in ln]
        check("转过的打字机行的擦除标记：同样按 \\fscx 拉长，另带静态的外接框上限 \\clip（整数，只有一个、没有 \\t 的 \\clip）",
              marks and all("\\fscx" in m and len(re.findall(r"\\clip\(-?\d+,-?\d+,-?\d+,-?\d+\)", m)) == 1
                            and not re.search(r"\\t\([^)]*\\clip", m) for m in marks), marks)


def t_sentence_items() -> None:
    """字幕稿一句一条（cue-shape 计划的 a / c）：句条目和例外、半截行只给首字、逐行时刻 `rowt`、阶段 4 按行显字、原文逐行字号。"""
    print("字幕稿一句一条")
    from dataclasses import replace

    from unittest.mock import patch

    from flowocr.artifacts import tracksio
    from flowocr.output import export
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS

    S = 1_000_000

    def ev(i, box, t0, t1, text="あいうえおかきくけこ", flags=(), **kw):
        return {"id": i, "region": 0, "box": box, "t_start": int(t0 * S), "t_end": int(t1 * S), "text": text,
                "flags": list(flags), "conf": 0.9, "n_obs": 10, **kw}
    r1, r2, r3 = [100, 900, 700, 940], [100, 950, 600, 990], [100, 1000, 500, 1040]
    evs = [ev(0, r1, 0, 6), ev(1, r2, 0.1, 6), ev(2, [100, 840, 300, 880], 0, 20, "名前", ["nameplate"]),
           ev(3, [100, 950, 300, 990], 0, 0.1, "あいう"),                 # 第二行的半截行，正好在它出现时消失
           ev(4, [1500, 100, 1700, 130], 0, 6, "HP", ["ui_footprint"]),
           ev(5, r3, 0, 6.6, "とても遅く消える行"),                         # 比这一句晚 0.6 s 消失
           ev(6, [100, 1050, 400, 1090], 0, 20, "ずっと居る")]               # 挂在两条 cue 里
    doc = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {"src_fps": 30.0}, "frame_us": 500_000, "size": [1920, 1080],
           "provenance": {"main_track": "r00"}, "events": evs,
           "regions": [{"index": 0, "align": "left", "align_how": {"by": "stats"}}],
           "tracks": [{"id": "r00", "kind": "region", "region": 0, "srt": "a.srt", "ui_lines": [],
                       "cues": [{"id": "c0", "t_start": 0, "t_end": 6 * S, "events": [2, 0, 3, 1, 4, 5, 6], "hide": [3], "partial": [3]},
                                {"id": "c1", "t_start": 6 * S, "t_end": 20 * S, "events": [2, 6]}]}]})
    tracksio.validate(doc)
    its = SC.tracks_items(doc, "main")
    body = [it for it in its if len(it.events) > 1]
    check("一条 cue 的正文两行合成一个句条目，行间是可见的两行", len(body) == 1 and body[0].lines == [evs[0]["text"], evs[1]["text"]]
          and body[0].rows == [r1, r2], [(it.lines, [e["id"] for e in it.events]) for it in its])
    b = body[0]
    check("半截行不进 events、挂在它那一行的 row_leads 上；起点取半截行的（首字出现）",
          3 not in [e["id"] for e in b.events] and [[x["id"] for x in rl] for rl in b.row_leads] == [[], [3]] and b.start_us == 0)
    singles = sorted(it.events[0]["id"] for it in its if len(it.events) == 1)
    check("照旧单独一条：名牌、比这一句晚消失的、挂在两条 cue 里的；剔 UI 的主轨视图不画 UI", singles == [2, 5, 6], singles)
    check("全部区域视图：UI 按 UI 标、单独一条；per_event 时一事件一条",
          any(it.ui and it.events[0]["id"] == 4 for it in SC.tracks_items(doc, "all"))
          and all(len(it.events) == 1 for it in SC.tracks_items(doc, "all", per_event=True)))
    loose = {**doc, "events": [ev(3, [100, 950, 300, 990], 0, 0.05, "あいう") if e["id"] == 3 else e for e in evs]}
    loose["events"][1] = ev(1, r2, 2.0, 6)                           # 半截行 0.05 s 消失、整行 2 s 才出来：隔开了
    li = SC.tracks_items(loose, "main")
    check("和后续隔开了的半截行：不挂成首字，照原样单独一条", any(it.events[0]["id"] == 3 and len(it.events) == 1 for it in li),
          [[e["id"] for e in it.events] for it in li])
    dup = {**doc, "events": evs[:3] + [ev(3, r2, 0, 5.9, evs[1]["text"])] + evs[4:]}         # 同文本、长的被藏成半截行、和代表重叠
    dup["events"][1] = ev(1, r2, 5.0, 6)
    di = SC.tracks_items(dup, "main")
    lead_it = [it for it in di if it.events[0]["id"] == 3]
    check("单独画的半截行只画到同一处那行出现之前（同一处同一刻不画两层）", lead_it and lead_it[0].end_us <= 5 * S,
          [(it.events[0]["id"], it.start_us, it.end_us) for it in di])
    lone = with_main({**doc, "tracks": [{**doc["tracks"][0], "cues": [{"id": "c0", "t_start": 0, "t_end": 6 * S, "events": [3, 6], "hide": [3], "partial": [3]},
                                                            {"id": "c1", "t_start": 6 * S, "t_end": 20 * S, "events": [6]}]}]}, fresh=True)
    check("一条 cue 里没有能成句的事件（都单独一条）时，它的半截行也照原样单独画，不丢",
          any(it.events[0]["id"] == 3 for it in SC.tracks_items(lone, "main")))

    rows = tracksio.rows_of_events([{"box": [400, 921, 560, 966], "text": "大魔女を"}, {"box": [640, 918, 1000, 964], "text": "ユキを殺す【犯人】は、"},
                                    {"box": [1500, 920, 1700, 965], "text": "Auto"}])
    check("同一行相隔不远的两段拼成一行（全角之间直接相连），隔得远的同一行单独成行",
          [r["text"] for r in rows] == ["大魔女をユキを殺す【犯人】は、", "Auto"] and rows[0]["box"] == [400, 918, 1000, 966], rows)
    check("拼行：两边都不是全角时空一格", tracksio.join_row_text("INZONE", "Buds") == "INZONE Buds" and tracksio.join_row_text("君は", "Auto") == "君はAuto")

    # ---- 逐行时刻 ----
    d0 = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    stag = SC.Item(0, 8 * S, [r1, r2], ["一行目", "二行目"], "line", events=[ev(0, r1, 0, 8), ev(1, r2, 3, 8)],
                   row_events=[[ev(0, r1, 0, 8)], [ev(1, r2, 3, 8)]], row_leads=[[], []])
    check("即时出现、第二行晚 3 s 的句子：写 rowt，两行都不打字（全字 = 首字）", SC.row_times(stag, d0, 33_333) == [(0, 0), (3000, 3000)])
    typed = replace(stag, row_events=[[ev(0, r1, 0, 8, t_full_sampled=2 * S)], [ev(1, r2, 3, 8, t_full_sampled=5 * S)]])
    check("各行自己打字：每行在自己的 [首字, 全字]", SC.row_times(typed, d0, 33_333) == [(0, 2000), (3000, 5000)])
    check("各行首字都在起点一个采样间隔之内：不写 rowt", SC.row_times(replace(stag, row_events=[[ev(0, r1, 0, 8)], [ev(1, r2, 0.3, 8)]]), d0, 33_333) is None)

    # ---- 阶段 4 ----
    check("with_rowt：打字的行在自己的区间匀速、不打字的行整行在首字；关了打字机也按首字起显",
          [t[2] for t in TS.with_rowt([[("ch", "あ"), ("ch", "い"), ("ch", "う")]], [(1000, 3000)], True)[0]] == [1000, 2000, 3000]
          and [t[2] for t in TS.with_rowt([[("ch", "あ"), ("ch", "い")]], [(1000, 3000)], False)[0]] == [1000, 1000])
    check("dim + 逐行：首字之前全透明、全字之前半透明", TS.body_of([("ch", "あ", 0)], "dim", 3000, 1000).startswith("{\\alpha&HFF&\\t(1000,1001,\\alpha&H80&)\\t(3000,3001"))
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        dd = Path(td)
        SC.export_script(dd / "s.script.ass", [stag], d0)
        text = (dd / "s.script.ass").read_text(encoding="utf-8")
        fo = AF.parse_fo(next(ln for ln in text.splitlines() if ln.startswith("Dialogue:")).split(",", 9)[8])
        check("字幕稿：句条目写 rowt、一行都不打字时 tw 不写", fo.get("rowt") == "0+0|3000+3000" and not fo.get("tw"), fo)

        def run(txt, **kw):
            ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", **kw))
            doc_ = AF.loads(txt)
            ts.run(doc_)
            return [ln for ln in doc_.dumps().splitlines() if _gen(ln) and "\\p1" not in ln], ts
        lines, ts = run(text)
        second = [ln for ln in lines if "二" in ln]
        check("阶段 4：第二行的字在 3 s 才出现（不从条目起点画），第一行从起点",
              second and "\\t(3000,3001," in second[0] and any("一" in ln and "\\t(0,1," in ln for ln in lines), lines)
        off, _ = run(text, typewriter="off")
        check("阶段 4 关了打字机：第二行照样到首字时刻才出现", any("二" in ln and "\\t(3000,3001," in ln for ln in off), off)
        bad, ts_b = run(text.replace("rowt=0+0|3000+3000", "rowt=0+0"))
        check("rowt 段数和行数对不上：回退并提示", any("rowt" in m and "对不上" in m for _, m in ts_b.notes))
        def plates(txt, **kw):
            ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", **kw))
            doc_ = AF.loads(txt)
            ts.run(doc_)
            return [ln for ln in doc_.dumps().splitlines() if _gen(ln) and "\\p1" in ln]
        for mode in ("on", "dim"):
            low = [pl for pl in plates(text, typewriter=mode)
                   if "\\clip(" in pl and int(re.search(r"\\pos\(\d+,(\d+)\)", pl).group(1)) > 940]   # 第二行的底板
            check(f"阶段 4（typewriter={mode}）：晚出现那一行的底板在首字之前是零面积",
                  low and all(_clip_at(pl.split(A_DEF)[1], 1000)[2] - _clip_at(pl.split(A_DEF)[1], 1000)[0] <= 0 for pl in low), low)
        check("晚出现的行不淡入（淡入只在条目起点）", not any("二" in ln and "\\fad(" in ln for ln in lines))
        SC.export_script(dd / "o.script.ass", [replace(stag, row_events=[[ev(0, r1, 0, 8, t_full_sampled=2 * S)], [ev(1, r2, 3, 8, t_full_sampled=5 * S)]])],
                         d0, typewriter=False)
        fo_off = AF.parse_fo(next(ln for ln in (dd / "o.script.ass").read_text(encoding="utf-8").splitlines() if ln.startswith("Dialogue:")).split(",", 9)[8])
        check("阶段 3 typewriter=off：rowt 照写、全部全字 = 首字", fo_off.get("rowt") == "0+0|3000+3000", fo_off)
        k, _ = run(text.replace("}一行目", "}{\\k50}一行目"))
        check("人写了 \\k 节奏：以人为准，不用 rowt", not any("\\t(3000,3001," in ln for ln in k), k)
        sizes = [int(re.search(r"\\fs(\d+)", ln).group(1)) for ln in run(text.replace("box=100 900 700 940|100 950 600 990",
                                                                                      "box=100 900 700 940|100 950 600 970"))[0]]
        check("原文逐行摆：每行按自己的框适配字号（矮的那行字更小）", len(set(sizes)) == 2, sizes)
        from flowocr.output import layout as LY
        two = LY.plate_rects([[100, 900, 700, 940], [100, 950, 600, 970]], [600, 500], [400, 350], "rows", 6, "center", [40.0, 20.0])
        check("底板的正文高可以逐行给：矮行的底板不撑到大字那行的高", (two[1][3] - two[1][1]) < (two[0][3] - two[0][1]), two)


def t_default_srt() -> None:
    """阶段 3 的 SRT（`default_srt`，cue-shape 计划的 d）：条目和 `default` 同一批、名牌 / UI 不出、matched 出剧本原句、
    空行剔掉、`start=full`、`keep=all`；`scriptmatch --ass` 拒收只出 SRT 的预设。"""
    print("阶段 3 的 SRT")
    import json as _json
    import sys as _sys
    from unittest.mock import patch

    from flowocr import extensions as X
    from flowocr.analyze import scriptmatch as SM
    from flowocr.artifacts import matchedio as MI
    from flowocr.artifacts import srtio, tracksio
    from flowocr.output import script as SC

    S = 1_000_000
    P = X.load("default_srt", "preset")

    def ev(i, box, t0, t1, text, flags=(), **kw):
        return {"id": i, "region": 0, "box": box, "t_start": int(t0 * S), "t_end": int(t1 * S), "text": text,
                "flags": list(flags), "conf": 0.9, "n_obs": 10, **kw}
    r1, r2 = [100, 900, 700, 940], [100, 950, 600, 990]
    evs = [ev(0, r1, 0, 5, "一行目のせりふ", t_full=int(1 * S)), ev(1, r2, 0.2, 5, "二行目のせりふ", t_full=int(2 * S)),
           ev(2, [100, 840, 300, 880], 0, 5, "名前", ["nameplate"]), ev(3, [1500, 50, 1600, 80], 0, 5, "HP", ["ui_footprint"])]
    doc = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {"src_fps": 30.0}, "frame_us": 500_000, "size": [1920, 1080],
           "provenance": {"main_track": "r00"}, "events": evs,
           "regions": [{"index": 0, "align": "left", "align_how": {"by": "stats"}}],
           "tracks": [{"id": "r00", "kind": "region", "region": 0, "srt": "t-region00-subtitle.srt", "ui_lines": [],
                       "cues": [{"id": "c0", "t_start": 0, "t_end": 5 * S, "events": [2, 0, 1, 3]}]}]})
    tracksio.validate(doc)
    items = SC.tracks_items(doc, "main")
    check("名牌 / UI 不出、句条目一条、几行按 SRT 换行", SC.srt_blocks(items) == [(0, 5 * S, ["一行目のせりふ", "二行目のせりふ"])],
          SC.srt_blocks(items))
    check("start=full：取正文行全字出现的最晚时刻、夹在条目里", SC.srt_blocks(items, start="full")[0][0] == 2 * S)
    hdoc = with_main({**doc, "provenance": {**doc["provenance"], "args": {"cue_join": "on"}},
            "events": evs + [ev(4, [100, 1000, 400, 1040], 0, 9, "ずっと居る称号")],
            "tracks": [{**doc["tracks"][0], "cues": [{"id": "c0", "t_start": 0, "t_end": 5 * S, "events": [2, 0, 1, 3, 4]},
                                                     {"id": "c1", "t_start": 5 * S, "t_end": 9 * S, "events": [4]}]}]}, fresh=True)
    hit = SC.tracks_items(hdoc, "main")
    check("跨句常驻（挂在几条 cue 里）的行：字幕稿照画、SRT 不出", any(it.spans and it.lines == ["ずっと居る称号"] for it in hit)
          and all("ずっと居る称号" not in b[2] for b in SC.srt_blocks(hit)), SC.srt_blocks(hit))
    off = SC.tracks_items({**hdoc, "provenance": {**doc["provenance"], "args": {"cue_join": "off"}}}, "main")
    check("--cue-join off 建的产物（同一句可能被切成几条 cue）：不标跨句常驻，挂在几条 cue 里的行照进 SRT",
          not any(it.spans for it in off) and any("ずっと居る称号" in b[2] for b in SC.srt_blocks(off)))
    body = SC.tracks_items({**hdoc, "provenance": {**doc["provenance"], "args": {"cue_join": "on", "srt_mode": "body"}}}, "main")
    check("--srt-mode body 建的产物（不做同句合并）：同样不标跨句常驻", not any(it.spans for it in body))
    all_items, *_ = SC.build_items(doc, {"keep": "all"}, align=False)
    check("keep=all：条数等于 default_all 的正文条目数（跨句常驻的除外）",
          len(SC.srt_blocks(all_items)) == sum(1 for it in all_items if SC.style_of(it) in SC.SRT_STYLES and not it.spans))
    tr_it = SC.Item(0, S, [r1, r2], ["x", "y"], "line", translated=True, source="訳文の一行目\\N\\N  \n訳文の二行目")
    check("srt_text：matched 出剧本原句、\\N 和换行都认、空行剔掉", SC.srt_text(tr_it) == ["訳文の一行目", "訳文の二行目"], SC.srt_text(tr_it))
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        tp = d / "t-tracks.json"
        tracksio.dump(tp, doc)
        m = {"schema": MI.SCHEMA, "provenance": {"subs": str(tp)}, "stats": {}, "display": _disp(dialogue="always"),
             "cues": [{"start": 0.0, "end": 5.0, "ocr": "一行目のせりふ", "extra": [], "echo": None, "echo_of": None,
                       "ref": {"key": "k", "jp": "原文", "cn": "第一句译文\\N第二句译文", "group": "dialogue", "fill": False}}],
             "overlay": {"items": [{"layer": "body", "start_us": 0, "end_us": 5 * S, "rows": [r1, r2], "events": [0, 1], "claim": [0, -1],
                                    "jp": "原文", "cn": "第一句译文\\N第二句译文", "group": "dialogue", "fill": False},
                                   {"layer": "name", "start_us": 0, "end_us": 5 * S, "rows": [evs[2]["box"]], "events": [2], "cn": "名字",
                                    "group": "dialogue", "fill": False}],
                         "stats": {}, "fed": [0, 1, 2]}}
        got = P.render(m, d / "o", {"lang": "cn"})
        check("matched：译文出剧本原句、按剧本的换行分行；名牌层不出；文件名带 lang",
              [x.name for x in got] == ["t-cn.srt"] and [c.lines for c in srtio.read_srt(got[0])] == [("第一句译文", "第二句译文")],
              [c.lines for c in srtio.read_srt(got[0])])
        flat = X.load("matched_srt", "preset").render(m, d / "o", {"lang": "cn"})
        check("同一个目录里 default_srt 写 <tag>-<lang>.srt、matched_srt 写 <tag>-<lang>-flat.srt，互不覆盖（D12）",
              [x.name for x in flat] == ["t-cn-flat.srt"] and sorted(x.name for x in (d / "o").iterdir()) == ["t-cn-flat.srt", "t-cn.srt"])
        named = [X.load("matched_srt", "preset").render(m, d / "nv" / n.replace(".", "_"), {"lang": "cn", "name": n})[0].name for n in ("v", "v.srt")]
        check("matched_srt 的 name 也是 stem：name=v、name=v.srt 都写 v.srt", named == ["v.srt", "v.srt"], named)
        check("matched_srt 对不认识的键报错（start、tracks 之类）；keep 照旧给迁移提示",
              all(raises(lambda kv=kv: X.load("matched_srt", "preset").render(m, d / "ms-bad", {"lang": "cn", **kv}), ValueError)
                  for kv in ({"bogus": "1"}, {"start": "full"}, {"tracks": "x"}, {"keep": "all"})) and not (d / "ms-bad").exists())
        # stem 跟 tracks 产物的 tag 走：provenance.subs 指向一份 SRT、--opt tracks= 给出 tag 为 x、文件名对不上的 tracks
        other = d / "renamed-tracks.json"
        tracksio.dump(other, {**doc, "tag": "x"})
        m_x = {**m, "provenance": {"subs": str(d / "t-main.srt")}}
        got_x = P.render(m_x, d / "ox", {"lang": "cn", "tracks": str(other)})
        check("matched 的 stem 取 --opt tracks= 那份 tracks 的 tag（不看 provenance.subs、不看 tracks 的文件名）：SRT 和字幕稿都叫 x-<lang>.*",
              [x.name for x in got_x] == ["x-cn.srt"]
              and SC.draft_path(m_x, d, {"lang": "cn", "tracks": str(other)}).name == "x-cn.script.ass"
              and SC.draft_path(m_x, d, {"lang": "cn", "tracks": str(other), "show": "all"}).name == "x-cn-all.script.ass"
              and SC.stem_of(m_x, "cn") == "t-main-cn", [x.name for x in got_x])
        import os
        from flowocr import provenance as PR
        home, root = d / "home", d / "root"
        for b in (home, root / "rel"):
            b.mkdir(parents=True)
            tracksio.dump(b / "t-tracks.json", doc)
        with patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}), patch.object(PR, "data_root", lambda: root):
            by_home = P.render({**m, "provenance": {"subs": "~/t-tracks.json"}}, d / "oh", {"lang": "cn"})
            by_root = P.render({**m, "provenance": {"subs": "rel/t-tracks.json"}}, d / "or", {"lang": "cn"})
        check("provenance.subs 是 portable() 记的（~/… 或相对数据根）：按 provenance.local() 找到 tracks，不报找不到",
              [x.name for x in by_home] == [x.name for x in by_root] == ["t-cn.srt"]
              and by_home[0].read_bytes() == by_root[0].read_bytes() == got[0].read_bytes())
        check("matched 找不到对应的 tracks：报 FileNotFoundError",
              raises(lambda: P.render({**m, "provenance": {"subs": str(d / "nope.json")}}, d / "o2", {"lang": "cn"}), FileNotFoundError))
        argv = ["scriptmatch", str(d / "ref.json"), "--subs", str(tp), "--out", str(d / "m.json"), "--ass", str(d / "x.ass"),
                "--preset", "default_srt"]
        import contextlib
        import io
        err = io.StringIO()
        with patch.object(_sys, "argv", argv), contextlib.redirect_stderr(err):
            check("scriptmatch --ass 拒收只出 SRT 的预设（不把 SRT 写进给 ASS 的文件名）", raises(SM.main, SystemExit) and "不出 ASS" in err.getvalue(),
                  err.getvalue()[-200:])
        err2 = io.StringIO()
        with patch.object(_sys, "argv", argv[:-1] + ["default"]), contextlib.redirect_stderr(err2):
            check("scriptmatch --ass 拒收一次出多份的 default（它会在 --ass 旁另写 SRT 和一套 -all），匹配之前就报",
                  raises(SM.main, SystemExit) and "default_main" in err2.getvalue() and not (d / "m.json").exists(), err2.getvalue()[-200:])
    _ = _json


def t_srt_echo() -> None:
    """SRT 一类预设去回显（owner 2026-10-06，matcher-next 计划第 1 节）：`matched_srt` / `default_srt`（及走 `srt_blocks` 的用户预设）
    默认不出 `same_time` / `log`，`echo=keep` 放回来；字幕稿（叠加）照画。"""
    print("SRT 去回显")
    from flowocr import extensions as X
    from flowocr.artifacts import matchedio as MI
    from flowocr.artifacts import srtio, tracksio
    from flowocr.output import script as SC

    S = 1_000_000
    # 记录 0..6（第 i 条在 10·i 秒）；记录 0 带两条 extra：k5 有叠加条目、k6 没有（事件全被主认领占了那种）
    forms = (None, "same_time", "log", "replay", "other", "same_time", "log")
    of = (None, [0, -1], [0, -1], [0, -1], [0, -1], [0, 0], [0, 1])          # 5 的主是记录 0 的 extra k5，6 的主是 extra k6
    evs = [{"id": i, "region": 0, "box": [100, 900, 700, 940], "t_start": i * 10 * S, "t_end": (i * 10 + 5) * S,
            "text": f"せりふ{i}", "flags": [], "conf": 0.9, "n_obs": 10} for i in range(len(forms))]
    evs.append({**evs[0], "id": 7, "box": [100, 800, 700, 840], "text": "せりふ5"})
    doc = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {"src_fps": 30.0}, "frame_us": 500_000, "size": [1920, 1080],
           "provenance": {"main_track": "r00"}, "events": evs,
           "regions": [{"index": 0, "align": "left", "align_how": {"by": "stats"}}],
           "tracks": [{"id": "r00", "kind": "region", "region": 0, "srt": "t-region00-subtitle.srt", "ui_lines": [],
                       "cues": [{"id": f"c{i}", "t_start": i * 10 * S, "t_end": (i * 10 + 5) * S, "events": [i, 7] if i == 0 else [i]}
                                for i in range(len(forms))]}]})
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        tp = d / "t-tracks.json"
        tracksio.dump(tp, doc)

        def claim(k):
            return {"key": f"k{k}", "jp": f"台詞{k}", "cn": f"台词{k}", "score": 1.0, "group": "dialogue", "fill": False}
        m = {"schema": MI.SCHEMA, "provenance": {"subs": str(tp)}, "stats": {}, "display": _disp(dialogue="always"),
             "cues": [{"start": i * 10.0, "end": i * 10.0 + 5, "ocr": f"せりふ{i}", "how": "exact", "conf": "high", "cues": [i],
                       "ref": claim(i), "echo": f, "echo_of": of[i],
                       "extra": [{**claim(k), "echo": None, "echo_of": None} for k in ((5, 6) if i == 0 else ())]}
                      for i, f in enumerate(forms)],
             "overlay": {"items": [{"layer": "body", "start_us": i * 10 * S, "end_us": (i * 10 + 5) * S, "rows": [evs[i]["box"]],
                                    "events": [i], **claim(i), "claim": [i, -1], "echo": f, "echo_of": of[i]}
                                   for i, f in enumerate(forms)]
                      + [{"layer": "extra", "start_us": 0, "end_us": 5 * S, "rows": [evs[7]["box"]], "events": [7], **claim(5),
                          "claim": [0, 0], "echo": None, "echo_of": None}], "stats": {}, "fed": [e["id"] for e in evs]}}

        def texts(p):
            return sorted((round(c.start), c.lines[0]) for c in srtio.read_srt(p))
        ms = X.load("matched_srt", "preset")
        a = texts(ms.render(m, d / "a", {"lang": "cn"})[0])
        b = texts(ms.render(m, d / "b", {"lang": "cn", "echo": "keep"})[0])
        check("matched_srt：默认不出同时回显 / 记录面板回显（重播、其他照出）；主落在别的记录的 extra 上的回显照出（它只出 ref，不然这一句一次都不出）；echo=keep 全放回来",
              [t for _, t in a] == ["台词0", "台词3", "台词4", "台词5", "台词6"] and len(b) == 7, (a, b))
        ds = X.load("default_srt", "preset")
        a = texts(ds.render(m, d / "c", {"lang": "cn"})[0])
        b = texts(ds.render(m, d / "e", {"lang": "cn", "echo": "keep"})[0])
        check("default_srt：去掉主那次认领有条目要出的回显（1、2，以及主是有叠加条目的 extra k5 时的 5：k5 由那条 extra 出）；"
              "主是没有叠加条目的 extra（k6）时照出那条回显；echo=keep 全放回来",
              a == [(0, "台词0"), (0, "台词5"), (30, "台词3"), (40, "台词4"), (60, "台词6")] and len(b) == 8, (a, b))
        check("echo 的取值打错报错（两个 SRT 预设都是）",
              raises(lambda: ms.render(m, d / "f", {"echo": "all"}), ValueError) and raises(lambda: ds.render(m, d / "f", {"echo": "all"}), ValueError))
        items, *_ = SC.build_items(m, {"lang": "cn"}, align=False)
        check("字幕稿 / 叠加照画回显（去回显只在 SRT 投影里）", [it.echo for it in items] == [*forms, None], [it.echo for it in items])
        tracks_items = SC.tracks_items(doc, "main")
        check("tracks 产物没有回显判定，SRT 不受影响", len(SC.srt_blocks(tracks_items)) == len(forms))


def t_display_protocol() -> None:
    """显示协议的输出侧（miss-detector 计划，owner 2026-10-07）：所有吃匹配产物的预设按 `matchedio.visible` 的可见集合画；
    `show` / `hide` 只改点名的组或填位；`keep` / `layers` 对匹配产物报错；`unmatched` / `unfed` 补画 OCR 原文；`matched_srt` 按可见性出。"""
    print("显示协议（输出侧）")
    import contextlib
    import io
    from unittest.mock import patch

    from flowocr import extensions as X
    from flowocr.artifacts import matchedio as MI
    from flowocr.artifacts import srtio, tracksio
    from flowocr.output import export
    from flowocr.output import script as SC

    S = 1_000_000

    def ev(i, region, box, t0, text):
        return {"id": i, "region": region, "box": box, "t_start": t0 * S, "t_end": (t0 + 5) * S, "text": text,
                "flags": [], "conf": 0.9, "n_obs": 10}
    evs = [ev(0, 0, [100, 900, 700, 940], 0, "せりふ0"), ev(1, 1, [800, 500, 1000, 540], 0, "せんたく1"),
           ev(2, 1, [800, 560, 1000, 600], 30, "せんたく2"), ev(3, 1, [1500, 100, 1700, 140], 40, "めにゅう3"),
           ev(4, 0, [100, 900, 700, 940], 10, "せりふ4"), ev(5, 0, [100, 900, 700, 940], 20, "ざつおん"),
           ev(6, 1, [1500, 50, 1600, 80], 60, "よそ6"), ev(7, 1, [1000, 300, 1200, 330], 70, "めんか7")]
    doc = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {"src_fps": 30.0}, "frame_us": 500_000, "size": [1920, 1080],
           "provenance": {"main_track": "r00"}, "events": evs,
           "regions": [{"index": 0, "align": "left", "align_how": {"by": "stats"}}, {"index": 1, "align": "center", "align_how": {"by": "none"}}],
           "tracks": [{"id": f"r0{r}", "kind": "region", "region": r, "srt": f"t-region0{r}.srt", "ui_lines": [],
                       "cues": [{"id": f"r0{r}c{e['id']}", "t_start": e["t_start"], "t_end": e["t_end"], "events": [e["id"]]}
                                for e in evs if e["region"] == r]} for r in (0, 1)]})

    def claim(k, group, cn=True, fill=False):
        return {"key": f"k{k}", "jp": f"台詞{k}", "cn": f"台词{k}" if cn else None, "group": group, "fill": fill}

    def rec(t, ocr, ref, extra=(), echo=None, echo_of=None):
        return {"start": float(t), "end": t + 5.0, "ocr": ocr, "ref": ref, "extra": list(extra), "echo": echo, "echo_of": echo_of}

    def item(layer, k, group, events, t0, fill=False, cn=True, claim_=None):
        return {"layer": layer, "key": f"k{k}", "jp": f"台詞{k}", "cn": f"台词{k}" if cn else None, "group": group, "fill": fill,
                "start_us": t0 * S, "end_us": (t0 + 5) * S, "rows": [evs[events[0]]["box"]], "events": events,
                **({"block": [evs[events[0]]["box"]], "block_src": ["ocr"]} if layer in ("body", "extra") else {}),
                **({"claim": claim_, "echo": None, "echo_of": None} if claim_ else {})}
    # 记录：0 台词（always）+ 一条选项 extra；1 台词但没有中文；2 没认领；3 填位的选项；4 界面文字（off）；
    # 5 / 6 同一句台词，5 是主（填位）、6 是它的同时回显（不是填位）
    cues = [rec(0, "せりふ0", claim(0, "dialogue"), [claim(1, "choice")]), rec(10, "せりふ4", claim(4, "dialogue", cn=False)),
            rec(20, "ざつおん", None), rec(30, "せんたく2", claim(2, "choice", fill=True)), rec(40, "めにゅう3", claim(3, "ui")),
            rec(50, "せりふ6", claim(6, "dialogue", fill=True)), rec(60, "せりふ6", claim(6, "dialogue"), echo="same_time", echo_of=[5, -1])]
    panel = {"layer": "panel", "group": "panel", "fill": False, "start_us": 70 * S, "end_us": 76 * S, "rows": [[980, 280, 1300, 400]],
             "paras": {"jp": ["めんか"], "cn": ["面板"]}, "row_h": 30, "events": []}
    items = [item("body", 0, "dialogue", [0], 0, claim_=[0, -1]), item("choice", 1, "choice", [1], 0),
             item("body", 4, "dialogue", [4], 10, cn=False, claim_=[1, -1]), item("choice", 2, "choice", [2], 30, fill=True),
             item("offmain", 3, "ui", [3], 40), panel]
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        tp = d / "t-tracks.json"
        tracksio.dump(tp, doc)
        m = {"schema": MI.SCHEMA, "provenance": {"subs": str(tp)}, "stats": {}, "cues": cues,
             "display": _disp(dialogue="always", choice="on", ui="off", panel="off"),
             "overlay": {"items": items, "stats": {}, "fed": [0, 1, 2, 3, 4, 5], "textbox": {}}}
        MI.validate(m, need_overlay=True)

        def bad(**over):
            return raises(lambda: MI.validate({**m, **over}, need_overlay=True), MI.MatchedSchemaError)
        g0 = m["display"]["groups"]
        check("validate 拒收：组名用了关键字 all / fill、缺保留组、档位不合法、条目的组没声明、body 条目的组和它的认领对不上",
              bad(display={**m["display"], "groups": {**g0, "all": {"tier": "on", "label": "x"}}})
              and bad(display={**m["display"], "groups": {**g0, "fill": {"tier": "on", "label": "x"}}})
              and bad(display={**m["display"], "groups": {k: v for k, v in g0.items() if k != "unfed"}})
              and bad(display={**m["display"], "groups": {**g0, "ui": {"tier": "maybe", "label": "x"}}})
              and bad(overlay={**m["overlay"], "items": items + [{**items[1], "group": "nope"}]})
              and bad(overlay={**m["overlay"], "items": [{**items[0], "group": "choice"}] + items[1:]}))

        def build(**o):
            return SC.build_items(m, {"lang": "cn", **o}, align=False)[0]

        def keys(its):
            return sorted(it.key for it in its if it.translated and it.key)

        def raw(its):
            return sorted(it.events[0]["id"] for it in its if not it.translated)
        check("show / hide 报错：hide 一个 always 组、没声明的名字、hide=all、同名既 show 又 hide",
              raises(lambda: build(hide="dialogue"), ValueError) and raises(lambda: build(show="nope"), ValueError)
              and raises(lambda: build(hide="all"), ValueError) and raises(lambda: build(show="ui", hide="ui"), ValueError))
        check("匹配产物传 keep / layers 报错（叠加 / 字幕稿 / default_srt / matched_srt 都是）；tracks 产物传 show / hide 报错、keep 照旧",
              raises(lambda: build(keep="all"), ValueError) and raises(lambda: build(layers="body"), ValueError)
              and raises(lambda: X.load("default", "preset").render(m, d / "x", {"keep": "main"}), ValueError)
              and raises(lambda: X.load("default_main", "preset").render(m, d / "x", {"keep": "main"}), ValueError)
              and raises(lambda: X.load("default_srt", "preset").render(m, d / "x", {"keep": "all"}), ValueError)
              and raises(lambda: X.load("matched_srt", "preset").render(m, d / "x", {"layers": "body"}), ValueError)
              and raises(lambda: SC.build_items(doc, {"show": "all"}, align=False), ValueError)
              and not raises(lambda: SC.build_items(doc, {"keep": "all"}, align=False)))
        check("默认：always + on 的组画、off 的组（ui、panel）不画，填位按 display.fill（on）画；没有中文的台词不画、也不补画 OCR",
              keys(build()) == ["k0", "k1", "k2"] and raw(build()) == [], (keys(build()), raw(build())))
        check("show= 打开 off 的组；层只定怎么画（ui 组的 offmain 条目、panel 组的面板块都随组出来）",
              keys(build(show="ui")) == ["k0", "k1", "k2", "k3"]
              and [it.kind for it in build(show="panel") if it.kind == "block"] == ["block"])
        m_off = {**m, "display": {**m["display"], "fill": {"tier": "off"}}}
        check("填位：hide=fill 不画；display.fill=off 时默认不画、show=fill 画；hide=choice 连填位的选项一起关",
              keys(build(hide="fill")) == ["k0", "k1"]
              and keys(SC.build_items(m_off, {"lang": "cn"}, align=False)[0]) == ["k0", "k1"]
              and keys(SC.build_items(m_off, {"lang": "cn", "show": "fill"}, align=False)[0]) == ["k0", "k1", "k2"]
              and keys(build(hide="choice")) == ["k0"])
        un, unfed = MI.fed_rest(m, doc)
        check("lang=cn 且 unmatched 可见：没有中文的可见条目（k4）退回画 OCR 原文，另画 fed_rest 的 unmatched 事件；lang=jp 时 k4 画日文、不补画",
              (un, unfed) == ([5], [6, 7]) and raw(build(show="unmatched")) == [4, 5]
              and raw(SC.build_items(m, {"lang": "jp", "show": "unmatched"}, align=False)[0]) == [5]
              and "k4" in keys(SC.build_items(m, {"lang": "jp"}, align=False)[0]), raw(build(show="unmatched")))
        check("补画的事件集合：unmatched 可见 = fed_rest 的 unmatched（+ 没文本的可见条目），unfed 可见 = fed_rest 的 unfed；"
              "被隐藏组的条目引用的事件（ui 的 3）两组都不画",
              raw(build(show="unfed")) == unfed and raw(build(show="unmatched,unfed")) == sorted(un + unfed + [4])
              and 3 not in raw(build(show="unmatched,unfed")))
        # 正文 k0 的原文整块借了 cue 里的 5（没人认领）和 6（假装被选项条目 1 画着）
        m_borrow = {**m, "overlay": {**m["overlay"], "items": [{**items[0], "block": [evs[5]["box"], evs[6]["box"], evs[0]["box"]],
                                                                  "block_src": ["event:5", "event:6", "ocr"],
                                                                  "block_drawn_by": [None, 1, None]}] + items[1:]}}
        got_b = raw(SC.build_items(m_borrow, {"lang": "cn", "show": "unmatched,unfed"}, align=False)[0])
        check("补画：正文原文整块借来的事件在那个条目的底板下，unmatched / unfed 都不再补画（5）；被名牌这类条目画着的（block_drawn_by 非空）照旧（6）",
              got_b == [4, 6, 7], got_b)
        e7 = [it for it in build(show="unfed") if not it.translated and it.events[0]["id"] == 7]
        check("阅读面板：面板不画时它底下的 unfed 事件照画整段；面板画出来时扣掉被盖住的那段（这里整段都在面板里，不画）",
              len(e7) == 1 and (e7[0].start_us, e7[0].end_us) == (70 * S, 75 * S) and 7 not in raw(build(show="unfed,panel")))
        all_ = build(show="all")
        check("show=all：全部组加填位、两个保留组的 OCR 原文（没中文的 k4 退回 OCR；面板也画了，它底下的 7 扣掉）；hide 照样生效",
              keys(all_) == ["k0", "k1", "k2", "k3"] and raw(all_) == [4, 5, 6]
              and keys(build(show="all", hide="ui")) == ["k0", "k1", "k2"], (keys(all_), raw(all_)))
        with patch.object(export, "ink_widths", fake_widths), contextlib.redirect_stdout(io.StringIO()):
            drafts = {p: X.load(p, "preset").render(m, d / p, {"lang": "cn", "plate_color": "off", **o})[1].read_text(encoding="utf-8")
                      for p, o in (("default_main", {}), ("default_all", {}), ("dev", {"hide": "ui"}))}
            trio = X.load("default", "preset").render(m, d / "trio", {"lang": "cn", "plate_color": "off", "echo": "keep"})
            wide_only = X.load("default", "preset").render(m, d / "wide", {"lang": "cn", "plate_color": "off", "show": "all,ui"})
            # scriptmatch --ass x.ass 交给预设的就是 name=x.ass（`scriptmatch.main` 末尾）：三个叠加预设都原样写 x.ass
            as_ass = {pr: [p.name for p in X.load(pr, "preset").render(m, d / f"ass-{pr}", {"lang": "cn", "plate_color": "off", "name": "x.ass"})]
                      for pr in ("default_main", "default_all", "dev")}
        check("叠加预设：default_main 按默认可见集合；default_all / dev 等于 show=all（用户的 hide 照样生效）；字幕稿的 Note 写可见的组",
              "台词3" not in drafts["default_main"] and "ざつおん" not in drafts["default_main"]
              and "台词3" in drafts["default_all"] and "ざつおん" in drafts["default_all"]
              and "台词3" not in drafts["dev"] and "ざつおん" in drafts["dev"]
              and "FlowOCR Note: 剧本译文 cn，可见的组 dialogue,choice，填位画" in drafts["default_main"], drafts["default_main"][:600])
        check("matched 上的 default：五个文件都叫 <tag>-<lang>.*，主轨那份的稿和 default_main 的逐字节相同；"
              "show 里有 all 时只出 default_all 那一份叠加（D10）",
              [p.name for p in trio] == ["t-cn.ass", "t-cn.script.ass", "t-cn-all.ass", "t-cn-all.script.ass", "t-cn.srt"]
              and trio[1].read_text(encoding="utf-8") == drafts["default_main"]
              and trio[3].read_text(encoding="utf-8") == drafts["default_all"]
              and [p.name for p in wide_only] == ["t-cn-all.ass", "t-cn-all.script.ass"]
              and sorted(p.name for p in (d / "wide").iterdir()) == ["t-cn-all.ass", "t-cn-all.script.ass"], [p.name for p in trio])
        check("scriptmatch --ass x.ass 的写法（name=x.ass）配 default_main / default_all / dev 都写 x.ass 和 x.script.ass",
              all(v == ["x.ass", "x.script.ass"] for v in as_ass.values()), as_ass)

        def srt(preset, **o):
            with contextlib.redirect_stdout(io.StringIO()):
                p = X.load(preset, "preset").render(m, d / f"{preset}-{len(o)}-{'-'.join(o.values())}", {"lang": "cn", **o})[0]
            return [(round(c.start), c.lines[0]) for c in srtio.read_srt(p)]
        check("matched_srt：ref 可见、有中文才出剧本文本；没中文的只在 unmatched 可见时出 OCR；ref 为空的只在 unmatched 可见时出",
              srt("matched_srt") == [(0, "台词0"), (30, "台词2"), (50, "台词6")]
              and srt("matched_srt", show="unmatched") == [(0, "台词0"), (10, "せりふ4"), (20, "ざつおん"), (30, "台词2"), (50, "台词6")]
              and srt("matched_srt", show="ui", lang="jp") == [(0, "台詞0"), (10, "台詞4"), (30, "台詞2"), (40, "台詞3"), (50, "台詞6")],
              (srt("matched_srt"), srt("matched_srt", show="unmatched")))
        check("matched_srt：去回显叠在可见性之后——主（填位）被 hide=fill 关掉时它的同时回显照出，不然这一句一次都不出；hide=choice 关掉选项",
              srt("matched_srt", hide="fill") == [(0, "台词0"), (60, "台词6")] and srt("matched_srt", hide="choice") == [(0, "台词0"), (50, "台词6")])
        check("default_srt 走 build_items：默认不出 OCR 原文，show=unmatched 出；show=all 的文件名接 -all",
              all("ざつおん" not in t for _, t in srt("default_srt")) and any(t == "ざつおん" for _, t in srt("default_srt", show="unmatched"))
              and srt("default_srt", show="all") and (d / "default_srt-1-all" / "t-cn-all.srt").is_file())

        # 特殊上屏形式（`special` 组，owner 2026-11-07）：记录 4 的界面文字改成 special（offmain 层），再加一条 body 层的 special（记录 7）
        from flowocr.typeset import core as TC
        cues_sp = cues[:4] + [rec(40, "めにゅう3", claim(3, "special"))] + cues[5:] + [rec(80, "ばなー7", claim(7, "special")), rec(90, "ばなー9", claim(9, "special", cn=False))]
        items_sp = items[:4] + [item("offmain", 3, "special", [3], 40), panel, item("body", 7, "special", [4], 80, claim_=[7, -1])]
        m_sp = {**m, "cues": cues_sp, "display": _disp(dialogue="always", choice="on", special="on", ui="off", panel="off"),
                "overlay": {**m["overlay"], "items": items_sp}}
        MI.validate(m_sp, need_overlay=True)
        sp = [it for it in SC.build_items(m_sp, {"lang": "cn"}, align=False)[0] if it.key in ("k3", "k7")]
        check("special 组：默认画、不论哪一层都用 Special 样式（offmain 层的种类照旧是 offmain）；hide=special 关掉；阶段 4 按正文行排",
              sorted((it.key, it.kind, SC.style_of(it)) for it in sp) == [("k3", "offmain", "Special"), ("k7", "line", "Special")]
              and not [it for it in SC.build_items(m_sp, {"lang": "cn", "hide": "special"}, align=False)[0] if it.key in ("k3", "k7")]
              and "Special" in SC.STYLES and TC.KIND_OF_STYLE.get("Special", "line") == "line", sp)
        from flowocr.output import layout as LO
        sized, real_same = [], LO.same_size

        def spy(spans, sizes):
            sized.append([sp_[0] for sp_ in spans])
            return real_same(spans, sizes)
        with patch.object(export, "ink_widths", fake_widths), patch.object(LO, "same_size", spy), contextlib.redirect_stdout(io.StringIO()):
            draft = X.load("default_main", "preset").render(m_sp, d / "sp-default", {"lang": "cn", "plate_color": "off"})[1].read_text(encoding="utf-8")
        check("special 组：offmain 层的 special 条目（40 s）不参加同栏取同一字号，阶段 3（按样式选）和阶段 4（KIND_OF_STYLE）都是；选项照旧参加",
              len(sized) >= 2 and all(40 * S not in c for c in sized) and any(0 in c for c in sized), sized)
        check("special 组：字幕稿有 Special 样式，两条都写成 Special 行",
              "Style: Special," in draft and sum(1 for ln in draft.splitlines() if ln.startswith("Dialogue:") and ",Special," in ln) == 2, draft[:800])

        def srt_sp(preset, **o):
            with contextlib.redirect_stdout(io.StringIO()):
                p = X.load(preset, "preset").render(m_sp, d / f"sp-{preset}-{'-'.join(o.values())}", {"lang": "cn", **o})[0]
            return [ln for c in srtio.read_srt(p) for ln in c.lines]
        gone = {"台词3", "台詞3", "台词7", "台詞7", "めにゅう3", "ばなー7", "台詞9", "ばなー9"}
        check("special 组不进 SRT：matched_srt 默认 / show=special / show=all / show=unmatched 都不出，没有中文的（记录 9）开着 unmatched 也不退回 OCR 原文；"
              "default_srt show=all 也不出",
              all(not gone & set(srt_sp("matched_srt", **o)) for o in ({}, {"show": "special"}, {"show": "all"}, {"show": "unmatched", "lang": "jp"}, {"show": "unmatched"}))
              and not gone & set(srt_sp("default_srt", show="all")) and "台词0" in srt_sp("matched_srt", show="all"))


def t_grow_scale() -> None:
    """转过的行随字变长（倾斜块底板计划第 4 项）：`grow.scale_parts` 和 `\\clip` 写法在摆正坐标里一致；左、上、下沿跳变处切段、段外 `\\fscx0`；
    转过的底板多扩 `TURN_PAD`、擦除标记的静态外接框上限（`turn_limit`）。"""
    print("转过的行：\\fscx 随字变长、边距与擦除上限")
    from flowocr.burn import plates as BP
    from flowocr.typeset import core as TC, grow as G
    static = [100, 10, 700, 90]
    # 整块画（box）：第一行 0–500 ms 从 100 长到 400；第二行 600 ms 出现（下沿往下跳；它的左沿 90 被 static 限在 100），长到 700
    edges = G.bbox_edges(static, [(100, 10, 50, G.ramp(0, 500, 100, 400)), (90, 50, 90, G.ramp(600, 1200, 300, 700))])
    parts = G.scale_parts(edges)

    def right_at(ms):                  # 各段这一刻画出来的右沿（没画是 None）
        got = [r[0] + (r[2] - r[0]) * BP.scale_at(tags, ms) for r, tags in parts if BP.scale_at(tags, ms) > 0]
        return max(got) if got else None
    clip = G.clip_tags(*edges)
    check("box 方案的边：下沿在 600 ms 跳变（左沿 90 限在 static 里，不动）→ 切成两段，各自是整块矩形加 \\fscx 链；第一段晚 1 ms（601 ms）收回 \\fscx0、第二段之前是 \\fscx0、600 ms 跳出来",
          len(parts) == 2 and parts[0][0] == [100, 10, 400, 50] and parts[1][0] == [100, 10, 700, 90]
          and "\\t(601,602,\\fscx0)" in parts[0][1] and parts[1][1].startswith("\\fscx0\\t(600,601,"), parts)
    check("跳变那 1 ms 里两段的并集不窄于跳变前（不会有一帧露出原文）",
          all(right_at(ms) >= 400 for ms in (600, 600.25, 600.5, 600.75, 601, 601.5, 602)), [right_at(ms) for ms in (600, 600.5, 601, 601.5)])
    def same(ms):                      # \clip 零宽时 \fscx 那边也不画
        c = _clip_at(clip, ms)
        return right_at(ms) is None if c[2] <= c[0] else right_at(ms) is not None and abs(right_at(ms) - c[2]) <= 0.5
    check("各时刻的右沿和 \\clip 写法一致（差 ≤ 0.5 px；\\fscx 写到两位小数）；\\clip 零宽时不画",
          all(same(ms) for ms in (0, 123, 250, 499, 500, 600, 777, 1000, 1200, 3000)),
          [(ms, right_at(ms), _clip_at(clip, ms)[2]) for ms in (0, 123, 250, 600, 777, 1200)])
    check("\\fscx 夹在 0–100；只往右长的那一块从 0 起（字没出现之前不画）",
          all(0 <= float(v) <= 100 for _, t in parts for v in __import__("re").findall(r"\\fscx([\d.]+)", t))
          and BP.scale_at(parts[0][1], -1) >= 0, parts)
    later = G.scale_parts(G.bbox_edges(static, [(100, 10, 50, G.ramp(300, 800, 150, 400))]))
    check("第一段 300 ms 才出现：之前 \\fscx0，到点跳出来", later[0][1].startswith("\\fscx0\\t(300,301,") and BP.scale_at(later[0][1], 299) == 0, later)
    flat = G.scale_parts(G.bbox_edges(static, [(100, 10, 50, G.steps([(0, 100)]))]))
    check("最终宽为 0 的段不画", flat == [], flat)
    one = G.row_edges([90, 10, 400, 50], [(100, G.ramp(0, 100, 150, 150)), (300, G.steps([(0, 380)]))], split=False)
    check("转过的一行不在两个左沿之间切块（split=False）：一块，左沿取已出现的最靠左的", len(one) == 1 and G.at(one[0][0], 0) == 100, one)
    late = G.row_edges([90, 10, 400, 50], [(150, G.ramp(0, 100, 150, 300)), (100, G.steps([(200, 380)]))], split=False)
    lp = G.scale_parts(late[0])
    lr = lambda ms: max((r[0] + (r[2] - r[0]) * BP.scale_at(t, ms) for r, t in lp if BP.scale_at(t, ms) > 0), default=None)   # noqa: E731
    check("后出现的一段左沿更靠左：200 ms 左沿从 150 跳到 100、切成两段；右沿 0–100 ms 跟着长到 300，200 ms 后是 380；之前左沿 100 那截不画",
          len(lp) == 2 and lp[0][0][0] == 150 and lp[1][0][0] == 100 and abs(lr(50) - 225) <= 0.5 and lr(150) == 300 and lr(250) == 380,
          (lp, [lr(ms) for ms in (50, 150, 250)]))

    x = {"turn": "\\org(400,300)\\frz10", "pad": 0.0}
    check("转过的行的边距 = plate_pad + TURN_PAD；没转的不加",
          TC.plate_pad_of(x, 40) == TC.layout.plate_pad(40) + TC.TURN_PAD and TC.plate_pad_of({"turn": ""}, 40) == TC.layout.plate_pad(40))
    pad = TC.layout.plate_pad(40) + TC.TURN_PAD
    rect = [300 - pad, 280 - pad, 500 + pad, 320 + pad]
    lim = TC.turn_limit(rect, pad, x["turn"])
    pts = TC.turned_corners([300, 280, 500, 320], 400, 300, 10)
    m = pad - TC.TURN_PAD
    want = (math.floor(min(p[0] for p in pts) - m), math.floor(min(p[1] for p in pts) - m),
            math.ceil(max(p[0] for p in pts) + m), math.ceil(max(p[1] for p in pts) + m))
    check("擦除标记的静态上限：原文框（去掉边距）转过去的外接正框，外扩不含 TURN_PAD 的边距，坐标往外取整；没转的是空串",
          lim == "\\clip(%d,%d,%d,%d)" % want and TC.turn_limit(rect, pad, "") == "", (lim, want))
    # 上下挨着的两行（行距 2 px < 2 × 边距）：外扩后在中间劈开（`layout.plate_rects`），上限仍按各自的原文框算，不切进原文
    r0, r1 = [100, 100, 300, 140], [100, 142, 300, 182]
    split = TC.layout.plate_rects([r0, r1], [200, 200], None, "src", pad)
    turn = "\\org(200,141)\\frz4"
    tp = TC.turn_params(turn)

    def inside(lim_s, r):
        c = [int(v) for v in lim_s[6:-1].split(",")]
        return all(c[0] <= x <= c[2] and c[1] <= y <= c[3] for x, y in TC.turned_corners(r, *tp))
    lims = [TC.turn_limit(s, pad, turn, [r0, r1]) for s in split]
    check("上下挨着的两行劈开后，各自的上限仍盖住自己的原文框转过去的四个角（不从劈开的矩形反减边距）",
          split[0][3] == split[1][1] < r0[3] + pad and inside(lims[0], r0) and inside(lims[1], r1)
          and not inside(TC.turn_limit(split[0], pad, turn), r0), (split, lims))


@fixed_pad
def t_plate_grow_modes() -> None:
    """底板跟着字长的各条路：逐行摆的 `dim` / `plate=text`、整块画的 `single`（按 cap 等分、扩行）、正文译文行数少于原文整块（横条拼的底板）、
    带轨迹的行（人手加打字机）照旧静态、扩展效果的 `tags` 挂点在切成两块的一行上调两次、宽度不定的标点按全角算。"""
    print("底板跟着字长：各种排法")
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS

    cells = TS.cells_of(TS.with_tw(TS.text_rows("“中”…—")[0], 400, False)[0])[0]
    fr = TS.text_front(cells, 0, 500, 50, 0, None)
    check("译文右沿：引号、省略号、破折号（east_asian_width = A）和汉字一样按全角算，五个字各占五分之一",
          [round(v) for _, v in fr][1::2] == [100, 200, 300, 400] and fr[-1] == (400, 500.0), fr)

    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}

    def ev(i, box, s=0, f=2_000_000):
        return {"id": i, "box": box, "t_start": s, "t_end": 6_000_000, "region": 0, "text": "x", "t_full_sampled": f}
    it_t = SC.Item(0, 6_000_000, [[600, 900, 1300, 940]], ["短译文"], "line", events=[ev(1, [600, 900, 1300, 940])],
                   region=0, translated=True, layer="body")
    it_s = SC.Item(0, 6_000_000, [[600, 500, 1300, 580]], ["一行原文\n二行原文"], "line",
                   events=[ev(2, [600, 500, 1300, 580])], region=1)
    it_f = SC.Item(0, 6_000_000, [[600, 300, 1300, 340], [700, 345, 1200, 385]], ["一行"], "line",
                   events=[ev(3, [600, 300, 1300, 340]), ev(3, [700, 345, 1200, 385], 1_000_000)],
                   region=2, translated=True, layer="body")
    it_m = SC.Item(0, 2_000_000, [[100, 100, 400, 130]], ["走"], "line", events=[ev(4, [100, 100, 400, 130])], region=3,
                   boxes=[[0, [100, 100, 400, 130]], [2_000_000, [300, 100, 600, 130]]])
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        d = Path(td)
        SC.export_script(d / "m.script.ass", [it_t, it_s, it_f, it_m], doc)
        text = (d / "m.script.ass").read_text(encoding="utf-8")

        def run(txt, fx=(), **kw):
            ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", **kw), TS.load_fx(fx))
            doc_ = AF.loads(txt)
            ts.run(doc_)
            return doc_.dumps(), ts

        def plates(txt, actor):
            return [ln.split(A_DEF, 1)[1] for ln in txt.splitlines()
                    if _gen(ln) and "\\p1" in ln and ln.split(",")[4] == actor]
        out, _ = run(text)
        t_on = plates(out, "r0")
        pd = FIXED_PAD
        src_left = 600 - pd
        check("逐行摆、译文比原文窄：切成两块，一开始原文那块就有（领先一个行高），译文那块按首字",
              len(t_on) == 2 and _clip_at(t_on[0], 1)[0] == src_left and _clip_at(t_on[0], 1)[2] > src_left, t_on)
        dim, _ = run(text, typewriter="dim")
        d0 = plates(dim, "r0")
        check("dim：译文一开始就整行画着，译文那块从 0 起就是整行译文的宽（原文追上来之前不变），比逐字显出时宽",
              _clip_at(d0[1], 0)[2] == _clip_at(d0[1], 800)[2] > _clip_at(t_on[1], 1)[2], (d0, t_on))
        txt_mode, _ = run(text, plate="text")
        tm = plates(txt_mode, "r0")
        check("plate=text：只算译文——一块，左沿是译文的；原文那段（左边）从不盖",
              len(tm) == 1 and all(_clip_at(tm[0], t)[0] > src_left + 12 or _clip_at(tm[0], t)[2] == 0 for t in (1, 3000, 5000)), tm)

        s_line = next(ln for ln in text.splitlines() if ",r1," in ln)
        sp = plates(out, "r1")
        check("single（一个框装两行原文）：一块外接矩形；第一行原文先盖，第二行（按 cap 等分的下半格）后盖；全字后盖满框高",
              ";cap=2;" in s_line and len(sp) == 1 and _clip_at(sp[0], 100)[3] <= 540 + pd
              and _clip_at(sp[0], 5000)[1] <= 500 - pd + 1 and _clip_at(sp[0], 5000)[3] >= 580, (s_line, sp))
        grown, ts_g = run(text.replace(s_line, s_line + "\\N三行原文"))
        gp = plates(grown, "r1")
        check("single 扩行（正文加到三行，框往下扩出一行）：全字后 clip 盖到扩出来的那行（只有译文）",
              len(gp) == 1 and _clip_at(gp[0], 5000)[3] > 580 + pd and any("扩出 1 行" in m for _, m in ts_g.notes), gp)

        fp = plates(out, "r2")
        full = sorted(_clip_at(p, 5000) for p in fp)
        check("正文译文两个原文框、一行译文（n < k）：底板拼成不重叠的横条，各条按盖着它的那几段长，全字后盖住原文两行（各加边距）",
              len(fp) >= 3 and min(r[1] for r in full) == 300 - pd and max(r[3] for r in full) == 385 + pd
              and (min(r[0] for r in full if r[3] <= 354), max(r[2] for r in full if r[3] <= 354)) == (600 - pd, 1300 + pd)
              and (min(r[0] for r in full if r[3] > 354), max(r[2] for r in full if r[3] > 354)) == (700 - pd, 1200 + pd)
              and any(_clip_at(p, 1)[2] < _clip_at(p, 5000)[2] for p in fp), full)

        m_line = next(ln for ln in text.splitlines() if ",r3," in ln)
        mov, _ = run(text.replace(m_line, m_line.replace(";rows;", ";rows;tw=500;", 1)))
        check("带轨迹的行人手加了打字机：照旧静态底板（clip 是屏幕坐标、不跟 \\move 走）",
              ";path=" in m_line and plates(mov, "r3") and not any("\\clip" in p for p in plates(mov, "r3")),
              plates(mov, "r3"))

        mark = d / "mark.py"
        mark.write_text("NAME = 'mark'\nCALLS = []\n\ndef tags(line, value, el):\n    if el.kind == 'plate':\n"
                        "        CALLS.append(line.region)\n        el.tail += '\\\\blur1'\n", encoding="utf-8")
        t_line = next(ln for ln in text.splitlines() if ",r0," in ln)
        mk, ts_m = run(text.replace(t_line, t_line.replace(";rows;", ";rows;mark;", 1)), fx=(str(mark),))
        calls = next(iter(ts_m.fx.values())).CALLS
        check("扩展效果的 tags 挂点：切成两块的一行，底板上调两次、两块都带它改的东西",
              calls == [0, 0] and all("\\blur1" in p for p in plates(mk, "r0")), (calls, plates(mk, "r0")))


def t_scroll() -> None:
    """在动的条目的排字基准与横滚（文字效果计划第 3 步）：`script.path_rect` 取轨迹上的框（最后一个整个在画面里的；没有就露出最多的），
    在动的不往画面里推（`layout.axes_in_screen`）；横滚的源行带 `scroll`（条带）、左对齐，阶段 4 的底板不动、盖住条带，字沿轨迹走、横向裁到条带里；
    `restore` 逐字节还原。"""
    print("横滚与在动条目的排字基准")
    import re

    from flowocr import placeholders as PH
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.output import layout as LY
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS

    W, H = 1920, 1080
    inside = [[0, [-300, 100, 500, 140]], [1, [600, 100, 1400, 140]], [2, [700, 100, 1500, 140]], [3, [1500, 100, 2300, 140]]]
    wide = [[0, [-900, 100, 1300, 140]], [1, [-100, 100, 2100, 140]], [2, [0, 100, 2200, 140]]]
    check("排字框：取最后一个整个在画面里的轨迹框；都伸出画面时取露出最多的（一样多取靠后的）",
          SC.path_rect(inside, W, H) == [700, 100, 1500, 140] and SC.path_rect(wide, W, H) == [0, 100, 2200, 140],
          (SC.path_rect(inside, W, H), SC.path_rect(wide, W, H)))
    rows = [[-100, 100, 2100, 140]]
    check("在动的不往画面里推：比屏宽的字中心留在框中心（不在动的照旧推回画面）",
          LY.axes_in_screen(rows, [2200.0], "center", False, W, moving=True) == [1000.0]
          and LY.axes_in_screen(rows, [2200.0], "center", False, W) != [1000.0])
    check("只有轨迹伸出画面的才算不推（leaves_screen）：整条轨迹都在画面里的在动条目照旧推",
          LY.leaves_screen(inside, W) and LY.leaves_screen(wide, W) and not LY.leaves_screen(inside[1:3], W)
          and not LY.leaves_screen(None, W))

    doc = {"size": [W, H], "frame_us": 500_000, "meta": {"src_fps": 30.0}, "events": [], "tracks": [], "regions": []}
    # 中间那个点不在整厘秒上（29.97 fps 的采样时刻）：段间接缝照各自取整会空出一厘秒
    path = [[0, [1300, 900, 2300, 940]], [1_002_000, [800, 900, 1800, 940]], [2_000_000, [300, 900, 1300, 940]]]
    band = [300, 900, 1300, 940]                       # 比屏窄的条带（ticker）：字只在这一段里看得见
    ev = {"id": 0, "box": band, "t_start": 0, "t_end": 2_000_000, "region": 0, "text": "滚动的字幕条", "flags": ["moving", "scrolling", "marquee"]}
    it = SC.Item(0, 2_000_000, [SC.path_rect(path, W, H)], [ev["text"]], "line", events=[ev], region=0,
                 align="left", boxes=path, band=band)
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        d = Path(td)
        SC.export_script(d / "s.script.ass", [it], doc)
        text = (d / "s.script.ass").read_text(encoding="utf-8")
        line = next(ln for ln in text.splitlines() if ln.startswith("Dialogue"))
        check("阶段 3：横滚的源行带 scroll（条带）和 path、左对齐（\\an4）",
              ";scroll=300 900 1300 940;" in line and ";path=" in line and "\\an4" in line, line)

        def scrolled(**k):
            o = AF.loads(text)
            TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", **k), TS.load_fx(())).run(o)
            return o.dumps()
        _erase_twin("横滚", scrolled)
        ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off"), TS.load_fx(()))
        out = AF.loads(text)
        ts.run(out)
        gen = [ln for ln in out.dumps().splitlines() if _gen(ln)]
        plates = [ln for ln in gen if "\\p1" in ln]
        texts = [ln for ln in gen if "\\p1" not in ln]
        times = [ln.split(",")[1:3] for ln in texts]
        check("阶段 4：底板不动、整条只出一条（\\pos、没有 \\move，时长同源行），盖住条带",
              len(plates) == 1 and "\\pos(" in plates[0] and "\\move(" not in plates[0]
              and plates[0].split(",")[1:3] == ["0:00:00.00", "0:00:02.00"], plates)
        check("阶段 4：字按轨迹逐段 \\move、横向裁到条带里（\\clip 是条带的左右沿、整屏高）",
              len(texts) == 2 and all("\\move(" in ln and "\\clip(300,0,1300,1080)" in ln for ln in texts), texts)
        check("阶段 4：采样时刻不在整厘秒上，相邻两段写进 ASS 的时间首尾相接（前段终点 = 后段起点 1.00），没有空出的一厘秒",
              times == [["0:00:00.00", "0:00:01.00"], ["0:00:01.00", "0:00:02.00"]], times)
        x0 = [float(re.search(r"\\move\(([^,]*)", ln)[1]) for ln in texts]
        check("阶段 4：原文重画也按进度比例滚：首段从轨迹首点的左沿起（字宽和原文不同，后面的位移按比例缩放）",
              x0[0] == 1300 and x0[1] != 1300, x0)
        TS.restore(out)
        check("restore 逐字节还原带 scroll 的字幕稿", out.dumps() == text)

        def x0_of(boxes):                     # 阶段 3 预览的 \move 起点：贴着右边、比原文宽的在动译文推没推回画面
            got = SC.Item(0, 1_000_000, [SC.path_rect(boxes, W, H)], ["很长很长很长很长很长的一句译文"], "choice", region=1,
                          align="center", boxes=boxes, translated=True)    # 选项：不走正文排法（`body_text` 的 block_axes 一直推）
            SC.export_script(d / "m.script.ass", [got], doc)
            mt = (d / "m.script.ass").read_text(encoding="utf-8")
            mo = AF.loads(mt)
            TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off"), TS.load_fx(())).run(mo)
            s3 = next(ln for ln in mt.splitlines() if ln.startswith("Dialogue"))
            s4 = next(ln for ln in mo.dumps().splitlines() if _gen(ln) and "\\p1" not in ln)
            return [float(re.search(r"\\move\(([^,]*)", ln)[1]) for ln in (s3, s4)]
        near = x0_of([[0, [1650, 500, 1850, 540]], [1_000_000, [1700, 500, 1900, 540]]])
        away = x0_of([[0, [1650, 500, 1850, 540]], [1_000_000, [1800, 500, 2000, 540]]])
        check("开关全关、整条轨迹都在画面里的在动译文（选项）比原文宽：阶段 3、4 都照旧推回画面；轨迹伸出画面的不推（锚轴留在框中心）",
              near[0] < 1750 and away[0] == 1750 and near[1] < away[1] - 50, (near, away))

        # D3：译文按原文的进度比例滚
        full = [[0, [1300, 900, 3300, 940]], [1_000_000, [300, 900, 2300, 940]], [2_000_000, [-1700, 900, 300, 940]]]
        to = LY.scroll_map(full, band, 500)
        check("D3：整次横滚的译文（宽 500）和原文同一刻从条带右沿进、同一刻滑完左沿，中间按进度比例",
              to(full[0][1])[0] == 1300 and to(full[-1][1])[2] == 300 and to(full[1][1])[0] == 1300 - 0.5 * 1000, [to(b) for _, b in full])
        slide = {**ev, "box": [300, 900, 1300, 940], "flags": ["moving", "scrolling"],
                 "boxes": [[0, [400, 900, 1400, 940]], [1_000_000, [300, 900, 1300, 940]]]}
        reads = {**ev, "box": [153, 559, 341, 573], "flags": ["moving", "scrolling"],                    # zzz 聊天栏：读数框时宽时窄，最后一次读得窄，轨迹宽的中位比 box 宽
                 "boxes": [[0, [57, 684, 340, 699]], [500_000, [57, 652, 341, 667]], [1_000_000, [151, 621, 341, 635]],
                           [1_500_000, [57, 590, 341, 605]], [2_000_000, [153, 559, 341, 573]]]}
        check("横滚的条带只给横滚拼接拼出来的（带 `marquee`）；原有滑动判定只打 scrolling（轨迹是读数框）的照普通在动的字画",
              SC.scroll_band({**ev, "boxes": full}) == band and SC.scroll_band(slide) is None and SC.scroll_band(reads) is None
              and SC.scroll_band({**ev, "boxes": full, "flags": ["moving"]}) is None)
        right = [[0, [-700, 900, 300, 940]], [2_000_000, [1300, 900, 2300, 940]]]
        tr = LY.scroll_map(right, band, 500)
        check("D3：往右滚的按右沿算：译文同一刻从条带左沿进、同一刻滑出右沿",
              tr(right[0][1])[2] == 300 and tr(right[-1][1])[0] == 1300, [tr(b) for _, b in right])
        mid = [[0, [800, 900, 1800, 940]], [1_000_000, [300, 900, 1300, 940]], [2_000_000, [-700, 900, 300, 940]]]
        tm = LY.scroll_map(mid, band, 500)
        check("D3：轨迹从条带中间开始（切片开头已在滚、D2 强切的后段）也按进度比例：首点进度 25% 画在 25%，末点和原文同一刻滑完",
              tm(mid[0][1])[0] == 1300 - 0.25 * 1500 and tm(mid[-1][1])[2] == 300, [tm(b) for _, b in mid])
        tdoc = {**doc, "events": [{**ev, "boxes": full}]}
        got = SC._project_one({"layer": "body", "events": [0], "start_us": 0, "end_us": 2_000_000, "rows": [band],
                               "cn": "很长很长的一句译文"}, tdoc, "cn", None, {}, PH.Marks())
        check("matched 的正文挂着一条横滚事件：一整行、左对齐，带轨迹和条带，不按正文整块摆",
              got is not None and got.band == band and got.boxes == full and got.align == "left" and got.lines == ["很长很长的一句译文"]
              and not SC.body_text(got), got)
        SC.export_script(d / "t.script.ass", [got], tdoc)
        ttext = (d / "t.script.ass").read_text(encoding="utf-8")
        out = AF.loads(ttext)
        TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off"), TS.load_fx(())).run(out)
        tt = [ln for ln in out.dumps().splitlines() if _gen(ln) and "\\p1" not in ln]
        mv = [[float(v) for v in re.search(r"\\move\(([^)]*)\)", ln)[1].split(",")[:4]] for ln in tt]
        check("阶段 4 的译文：首段从条带右沿起滚，两段的位移比同原文（1:2），整段字裁到条带里",
              len(mv) == 2 and mv[0][0] == 1300 and abs(2 * (mv[0][2] - mv[0][0]) - (mv[1][2] - mv[1][0])) <= 2
              and mv[0][2] != 300 and all("\\clip(300,0,1300,1080)" in ln for ln in tt), (tt, mv))
        assert ttext.count("很长很长的一句译文") == 1
        out = AF.loads(ttext.replace("很长很长的一句译文", "很长很长的\\N一句译文"))      # 人在字幕稿里给横滚的行加了换行
        ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off"), TS.load_fx(()))
        ts.run(out)
        tt = [re.sub(r"\{[^}]*\}", "", ln.split(",", 9)[9]) for ln in out.dumps().splitlines() if _gen(ln) and "\\p1" not in ln]
        check("横滚的行人加了换行：并成一行照样滚，后面的字不丢，记一条说明",
              tt and all(t == "很长很长的一句译文" for t in tt) and any("并成一行" in n for _, n in ts.notes), (tt, ts.notes))


def t_body_motion() -> None:
    """matched 的正文 / extra 条目随在动的字挪（`script.body_motion`）：事件都在动、各行位移一致的，按带头事件相对事件框的位移挪——
    一直在动的整块跟着轨迹走（轨迹点 = 原文整块第一行 + 位移，阶段 4 逐段 `\\move`），大部分时间停在一处的静止平移到停留处（照常做效果）；
    只有部分行在动、各行位移不一致、晃动不到半行、事件框不在自己轨迹上的照旧画在事件框上。"""
    print("matched 正文随在动的字挪")
    import re
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr import placeholders as PH
    from flowocr.output import export
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS

    W, H = 1920, 1080
    # 两行的头顶气泡随镜头从左下滑到右上：事件框是轨迹的最后一个点
    e0 = {"id": 0, "region": 3, "t_start": 0, "t_end": 1_000_000, "text": "甲乙丙丁戊", "flags": ["moving"], "box": [500, 100, 800, 120],
          "boxes": [[0, [300, 140, 600, 160]], [500_000, [400, 120, 700, 140]], [1_000_000, [500, 100, 800, 120]]]}
    e1 = {"id": 1, "region": 3, "t_start": 0, "t_end": 1_000_000, "text": "己庚", "flags": ["moving"], "box": [500, 122, 620, 142],
          "boxes": [[0, [301, 162, 421, 182]], [1_000_000, [500, 122, 620, 142]]]}
    block = [[500, 100, 800, 120], [500, 122, 620, 142]]
    d, got = SC.body_motion([e0, e1], block, 0, 1_000_000)
    check("一直在动、位移一致：跟着走，轨迹 = 原文整块第一行 + 带头事件（轨迹点最多）相对事件框的位移",
          d is None and got == [[0, [300, 140, 600, 160]], [500_000, [400, 120, 700, 140]], [1_000_000, [500, 100, 800, 120]]], (d, got))
    off = {**e1, "boxes": [[0, [480, 140, 600, 160]], [1_000_000, [500, 122, 620, 142]]]}        # 第二行几乎没横移：两行位移差 180 px
    still = {k: v for k, v in e1.items() if k != "boxes"}
    shake = {**e0, "boxes": [[0, [492, 104, 792, 124]], [1_000_000, [500, 100, 800, 120]]]}        # 晃 8 px，行高 20 px
    virt = {**e0, "box": [450, 100, 900, 120]}                                                       # 事件框不是轨迹上的点（并集 / 虚框）
    crop = {**e0, "box": [700, 100, 800, 120], "boxes": [[0, [300, 140, 800, 160]], [1_000_000, [700, 100, 800, 120]]]}   # 最后一次读残（左边被裁）
    none = (None, None)
    check("各行位移不一致、有一行不动、晃不到半个行高、事件框不在轨迹上、框大小变了：都不挪",
          SC.body_motion([e0, off], block, 0, 1_000_000) == none and SC.body_motion([e0, still], block, 0, 1_000_000) == none
          and SC.body_motion([shake], block[:1], 0, 1_000_000) == none and SC.body_motion([virt], block[:1], 0, 1_000_000) == none
          and SC.body_motion([crop], [crop["box"]], 0, 1_000_000) == none)
    check("只看条目时段里的：条目在镜头停下之后才开始的不挪",
          SC.body_motion([e0, e1], block, 1_000_000, 2_000_000) == none)
    # 视觉小说对白：停了 9.5 s，对话框收起时最后一个读数上移 13 px（事件框是那个点）
    dwell = {**e0, "boxes": [[0, [500, 113, 800, 133]], [9_500_000, [500, 113, 800, 133]], [10_000_000, [500, 100, 800, 120]]]}
    check("大部分时间停在一处：静止平移到停留处，不跟着走",
          SC.body_motion([dwell], block[:1], 0, 10_000_000) == ((0.0, 13.0), None), SC.body_motion([dwell], block[:1], 0, 10_000_000))
    # 聊天选项入场：第一个读数在滑动途中（右 30 px、行高 20 px），之后停住；停留不到八成，但离停留处不到两行
    slide = {**e0, "boxes": [[0, [530, 100, 830, 120]], [500_000, [500, 100, 800, 120]], [1_000_000, [500, 100, 800, 120]]]}
    check("一直在动但离停留处不到两个行高：不跟着走（停留处就是事件框，不挪）",
          SC.body_motion([slide], block[:1], 0, 1_000_000) == none, SC.body_motion([slide], block[:1], 0, 1_000_000))
    # 列表上移一格：前一半停在上面 30 px、后一半停在事件框（行高 20 px）——两处各停一会儿，停留处取读到过的位置，不取两处中间
    step = {**e0, "boxes": [[0, [500, 70, 800, 90]], [400_000, [500, 70, 800, 90]], [500_000, [500, 100, 800, 120]], [1_000_000, [500, 100, 800, 120]]]}
    check("前后两段各停一会儿、离得不到两行：停留处取读到过的位置（这里是事件框，不挪），不取两处中间",
          SC.body_motion([step], block[:1], 0, 1_000_000) == none, SC.body_motion([step], block[:1], 0, 1_000_000))

    doc = {"size": [W, H], "frame_us": 500_000, "meta": {"src_fps": 30.0}, "events": [e0, e1], "tracks": [], "regions": []}
    it = {"layer": "body", "events": [0, 1], "start_us": 0, "end_us": 1_000_000, "rows": block, "block": block, "block_src": ["ocr", "ocr"],
          "cn": "一二三四五\n六七"}
    item = SC._project_one(it, doc, "cn", None, {}, PH.Marks(), textbox={"3": {"valign": "top", "align": "left"}})
    check("_project_one：正文条目带上轨迹（Item.boxes），仍按正文整块摆", item.boxes == got and SC.body_text(item), item)
    item_still = SC._project_one({**it, "events": [0]}, {**doc, "events": [shake]}, "cn", None, {}, PH.Marks())
    check("_project_one：晃不到半行的照旧没有轨迹、画在事件框上", item_still.boxes is None and item_still.rows == block)
    item_dw = SC._project_one({**it, "events": [0], "end_us": 10_000_000, "rows": block[:1], "block": block[:1], "block_src": ["ocr"]},
                              {**doc, "events": [dwell]}, "cn", None, {}, PH.Marks())
    check("_project_one：停在一处的行框、整块、事件框一起平移、没有轨迹（照常做效果）；产物里的事件不动",
          item_dw.boxes is None and item_dw.rows == [[500, 113, 800, 133]] and item_dw.block == [[500, 113, 800, 133]]
          and item_dw.events[0]["box"] == [500, 113, 800, 133] and dwell["box"] == [500, 100, 800, 120], item_dw)
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        p = Path(td) / "b.script.ass"
        SC.export_script(p, [item], doc)
        text = p.read_text(encoding="utf-8")
        line = next(ln for ln in text.splitlines() if ln.startswith("Dialogue"))
        check("阶段 3：源行写 path、box 是原文整块，预览 \\move 的终点就是静止位置（基准是整块第一行）",
              ";path=0:300 140 600 160|" in line and ";box=500 100 800 120|500 122 620 142;" in line and "\\move(" in line
              and ";tw=" not in line, line)
        out = AF.loads(text)
        TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off"), TS.load_fx(())).run(out)
        texts = [ln for ln in out.dumps().splitlines() if _gen(ln) and "\\p1" not in ln]
        mv = [[float(v) for v in re.search(r"\\move\(([^)]*)\)", ln)[1].split(",")[:4]] for ln in texts if "\\move(" in ln]
        first = [m for m, ln in zip(mv, texts) if ln.split(",")[1] == "0:00:00.00"]
        check("阶段 4：两行字都按轨迹逐段 \\move，首段从静止位置平移 (−200, +40) 起、平移 (+100, −20)",
              len(first) == 2 and all(m[2] - m[0] == 100 and m[3] - m[1] == -20 for m in first), (texts, mv))

        # 回抠把起点量到首个轨迹点之前（字在首票前 0.3 s 就出现了）、只读到了第 2 行（行框 ≠ 原文整块）：
        # 阶段 4 开头那 0.3 s 停在首点画，不漏；预览 \move 的终点仍以原文整块第一行为基准
        late0 = {**e0, "boxes": [[300_000, [300, 140, 600, 160]], [650_000, [400, 120, 700, 140]], [1_000_000, [500, 100, 800, 120]]]}
        late1 = {**e1, "boxes": [[300_000, [301, 162, 421, 182]], [1_000_000, [500, 122, 620, 142]]]}
        it_l = {**it, "rows": block[1:], "block_src": ["synth", "ocr"]}
        item_l = SC._project_one(it_l, {**doc, "events": [late0, late1]}, "cn", None, {}, PH.Marks(),
                                 textbox={"3": {"valign": "top", "align": "left"}})
        p2 = Path(td) / "late.script.ass"
        SC.export_script(p2, [item_l, replace(item_l, boxes=None)], doc)
        src = [ln for ln in p2.read_text(encoding="utf-8").splitlines() if ln.startswith("Dialogue")]
        mv_end = [float(v) for v in re.search(r"\\move\(([^)]*)\)", src[0])[1].split(",")[2:4]]
        pos = [float(v) for v in re.search(r"\\pos\(([^)]*)\)", src[1])[1].split(",")]
        check("预览：行框缺首行时 \\move 的终点仍是静止画的位置（基准取原文整块第一行，不取行框第一行）",
              item_l.boxes and item_l.boxes[0][0] == 300_000 and mv_end == pos, (src, item_l.boxes))
        p3 = Path(td) / "late-only.script.ass"
        SC.export_script(p3, [item_l], doc)
        out2 = AF.loads(p3.read_text(encoding="utf-8"))
        TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off"), TS.load_fx(())).run(out2)
        starts = sorted({ln.split(",")[1] for ln in out2.dumps().splitlines() if _gen(ln) and "\\p1" not in ln})
        check("阶段 4：条目起点早于首个轨迹点时，开头那一截照样画（从 0:00:00.00 起，不从首点 0.30 s 起）",
              starts[:1] == ["0:00:00.00"], starts)


def t_plate_pad() -> None:
    """底板边距随字号（`layout.plate_pad`，owner 2026-11-10：2 px + 0.05 个字宽）：阶段 4 的底板按这一条的字号外扩，
    阶段 3 的预览框逐行用 `\\bord` 覆盖样式的边距，阶段 4 不把行首的 `\\bord` 带进成品。"""
    print("底板边距随字号")
    import re
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.output import layout as LY
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS

    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    items = [SC.Item(0, 2_000_000, [b], ["短译文"], "line", events=[{"id": i, "box": b, "t_start": 0, "t_end": 2_000_000, "region": i, "text": "x"}],
                     region=i, translated=True, layer="body") for i, b in enumerate([[600, 900, 1300, 940], [600, 300, 1300, 320]])]
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        f = Path(td) / "p.script.ass"
        SC.export_script(f, items, doc)
        text = f.read_text(encoding="utf-8")
        d = AF.loads(text)
        TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", typewriter="off", plate="box")).run(d)
        gen = [ln for ln in d.dumps().splitlines() if _gen(ln)]
    ok = []
    for i, b in enumerate([[600, 900, 1300, 940], [600, 300, 1300, 320]]):
        src = next(ln for ln in text.splitlines() if ln.startswith("Dialogue:") and ln.split(",")[4] == f"r{i}")
        size = int(re.search(r"\\fs(\d+)", src)[1])
        pad = LY.plate_pad(size)
        plate = next(ln for ln in gen if ln.split(",")[4] == f"r{i}" and "\\p1" in ln)
        x0, y0 = map(float, re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", plate).groups())
        w = float(re.search(r"m 0 0 l ([\d.]+) 0", plate)[1])
        body = [ln for ln in gen if ln.split(",")[4] == f"r{i}" and "\\p1" not in ln]
        ok.append((pad, x0 == round(b[0] - pad) and x0 + w == round(b[2] + pad), f"\\bord{round(pad, 1):g}" in src,
                   not any("\\bord" in ln.split(",", 9)[9].split("}")[0] for ln in body)))
    check("底板边距 = 2 px + 0.05 × 字号：大字（40 号上下）和小字的底板各按自己的字号外扩；字幕稿每行 \\bord 同值；成品正文行首不带 \\bord",
          LY.plate_pad(40) == 4.0 and ok[0][0] > ok[1][0] and all(all(x[1:]) for x in ok)
          and f",3,{LY.PLATE_PAD_PX},0,5," in text, (ok, text[-600:]))


@fixed_pad
def t_plate_src() -> None:
    """`plate=src`（owner 2026-10-30）：只盖原文各行，译文超出原文的部分不加底板——译文比原文宽时底板仍是原文框加边距，
    译文多扩出的行没有底板，打字机行只跟着原文长、全字后等于原文框；`rows` 对照着照旧并进译文。"""
    print("底板只盖原文（plate=src）")
    import re
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.output import script as SC
    pd = FIXED_PAD
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS

    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}

    def ev(i, box, f=None):
        e = {"id": i, "box": box, "t_start": 0, "t_end": 6_000_000, "region": 0, "text": "x"}
        return {**e, "t_full_sampled": f} if f else e
    narrow = [900, 900, 1020, 940]
    it_w = SC.Item(0, 6_000_000, [narrow], ["很长很长很长很长的一行译文"], "line", events=[ev(1, narrow)],
                   region=0, translated=True, layer="body")
    it_x = SC.Item(0, 6_000_000, [[600, 600, 1300, 640]], ["一行\n二行"], "line", events=[ev(2, [600, 600, 1300, 640])],
                   region=1, translated=True, layer="body")
    it_t = SC.Item(0, 6_000_000, [narrow], ["很长很长很长很长的一行译文"], "line", events=[ev(3, narrow, 2_000_000)],
                   region=2, translated=True, layer="body")
    single = [600, 500, 1300, 580]
    it_s = SC.Item(0, 6_000_000, [single], ["一行原文\n二行原文"], "line", events=[ev(4, single, 2_000_000)], region=3)
    it_f = SC.Item(0, 6_000_000, [[600, 300, 1300, 340], [700, 345, 1200, 385]], ["一行"], "line",
                   events=[ev(5, [600, 300, 1300, 340]), ev(5, [700, 345, 1200, 385])], region=4, translated=True, layer="body")
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        d = Path(td)
        SC.export_script(d / "m.script.ass", [it_w, it_x, it_t, it_s, it_f], doc)
        text = (d / "m.script.ass").read_text(encoding="utf-8")

        def run(txt=None, **kw):
            ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", **kw), TS.load_fx(()))
            doc_ = AF.loads(txt or text)
            ts.run(doc_)
            return doc_.dumps()

        def rects(txt, actor):
            out = []
            for ln in txt.splitlines():
                if _gen(ln) and "\\p1" in ln and ln.split(",")[4] == actor:
                    x, y = (float(v) for v in re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", ln).groups())
                    w, h = (float(v) for v in re.search(r"m 0 0 l ([\d.]+) 0 [\d.]+ ([\d.]+)", ln).groups())
                    out.append(((x, y, x + w, y + h), ln))
            return out
        static_rows, static_src = run(typewriter="off"), run(typewriter="off", plate="src")
        want = (narrow[0] - pd, narrow[1] - pd, narrow[2] + pd, narrow[3] + pd)
        w_rows, w_src = rects(static_rows, "r0"), rects(static_src, "r0")
        check("译文比原文宽：rows 的底板并进译文（比原文框宽），src 只有原文框加边距",
              len(w_rows) == 1 and w_rows[0][0][2] - w_rows[0][0][0] > want[2] - want[0] + 100
              and [r for r, _ in w_src] == [want], (w_rows, w_src))
        x_rows, x_src = rects(static_rows, "r1"), rects(static_src, "r1")
        ys = [r[1::2] for r, _ in x_rows]
        check("译文多出一行（按行距排出第二行）：rows 拼成不重叠的横条，盖住原文 ∪ 两行译文；src 只有原文那一块",
              ys[0][0] == 600 - pd and ys[-1][1] == 680 + pd and all(a[1] == b[0] for a, b in zip(ys, ys[1:]))
              and len(x_src) == 1 and x_src[0][0][1] == 600 - pd and x_src[0][0][3] == 640 + pd, (x_rows, x_src))
        t_src = rects(run(plate="src"), "r2")
        clip_full = _clip_at(t_src[0][1].split(A_DEF, 1)[1], 6000) if t_src else None
        check("打字机行：src 一块，clip 只跟着原文长，全字后等于原文框加边距（不并进译文显出的部分）",
              len(t_src) == 1 and "\\clip" in t_src[0][1] and clip_full == want
              and all(_clip_at(t_src[0][1].split(A_DEF, 1)[1], t)[2] <= want[2] for t in (1, 500, 1500, 3000)),
              (t_src, clip_full))

        box_of = lambda r: (r[0] - pd, r[1] - pd, r[2] + pd, r[3] + pd)          # noqa: E731
        s_line = next(ln for ln in text.splitlines() if ",r3," in ln)
        grown = text.replace(s_line, s_line + "\\N三行原文")
        g_rows, g_src = rects(run(grown, typewriter="off"), "r3"), rects(run(grown, typewriter="off", plate="src"), "r3")
        check("单框扩行（一个框装两行、正文加到三行，框往下扩一行）：rows 的底板跟着扩，src 仍是原文框加边距",
              ";cap=2;" in s_line and len(g_src) == 1 and g_src[0][0] == box_of(single) and g_rows[0][0][3] > box_of(single)[3],
              (g_rows, g_src))
        s_tw = rects(run(plate="src"), "r3")
        check("单框打字机：src 一块，全字后 clip 等于静态底板（原文框加边距）",
              len(s_tw) == 1 and "\\clip" in s_tw[0][1] and _clip_at(s_tw[0][1].split(A_DEF, 1)[1], 6000) == box_of(single), s_tw)
        f_src = rects(static_src, "r4")
        check("正文译文两个原文框、一行译文（n < k）：src 逐行盖原文两行（各加边距，上下交叠从中间劈开）",
              [r for r, _ in f_src] == [(600 - pd, 300 - pd, 1300 + pd, 342), (700 - pd, 342, 1200 + pd, 385 + pd)], f_src)
        w_line = next(ln for ln in text.splitlines() if ",r0," in ln)
        pos = re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", w_line)
        moved = text.replace(w_line, w_line.replace(pos[0], "\\pos(%s,%s)" % (float(pos[1]) + 300, float(pos[2]) - 200), 1))
        m_src = rects(run(moved, typewriter="off", plate="src"), "r0")
        check("人挪过位置（\\pos 和 was 不一样）：src 的底板留在原文框上，不跟着字走",
              [r for r, _ in m_src] == [want], m_src)
        rb = text.replace(w_line, w_line.replace("很长很长很长很长", "{ruby:很长很长很长的读音}很长{/ruby}很长很长很长", 1))
        r_src, r_rows = rects(run(rb, typewriter="off", plate="src"), "r0"), rects(run(rb, typewriter="off"), "r0")
        check("带读音：src 的底板不并进读音（和没有读音时一样）；rows 并进去、往上长",
              [r for r, _ in r_src] == [want] and r_rows[0][0][1] < w_rows[0][0][1], (r_src, r_rows))
        for name, t in (("逐行 / 单框 / 横条", text), ("单框扩行", grown), ("人挪过", moved), ("读音", rb)):
            for tw in ("on", "off"):
                _erase_twin(f"{name}（打字机 {tw}）", lambda t=t, tw=tw, **k: run(t, typewriter=tw, **k))


@fixed_pad
def t_plate_textbox() -> None:
    """`plate=textbox`（owner 2026-11-24）：只盖译文、几行一整块——`text` 的整块版。普通行是逐行 `text` 底板的外接矩形、不并进原文框；
    打字机行跟着译文长，全字后等于静态底板；`col` 行竖排几列、横排几行各连成一块，都只算盖译文。"""
    print("底板只盖译文、一整块（plate=textbox）")
    import re
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS
    from flowocr.typeset import vertical as V

    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    wide = [500, 600, 1400, 640]
    ev = {"id": 1, "box": wide, "t_start": 0, "t_end": 6_000_000, "region": 0, "text": "x", "t_full_sampled": 2_000_000}
    it = SC.Item(0, 6_000_000, [wide], ["很长很长很长的一行\n短"], "line", events=[ev], region=0, translated=True, layer="body")
    two = [[400, 300, 1500, 340], [400, 345, 1500, 385]]
    it_s = SC.Item(0, 6_000_000, two, ["一行"], "line", events=[{**ev, "id": 2, "box": b, "region": 1} for b in two], region=1)
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        d = Path(td)
        SC.export_script(d / "m.script.ass", [it, it_s], doc)
        text = (d / "m.script.ass").read_text(encoding="utf-8")

        def rects(txt=None, actor="r0", **kw):
            ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", **kw), TS.load_fx(()))
            doc_ = AF.loads(txt or text)
            ts.run(doc_)
            out = []
            for ln in doc_.dumps().splitlines():
                if _gen(ln) and "\\p1" in ln and ln.split(",")[4] == actor:
                    x, y = (float(v) for v in re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", ln).groups())
                    w, h = (float(v) for v in re.search(r"m 0 0 l ([\d.]+) 0 [\d.]+ ([\d.]+)", ln).groups())
                    out.append(((x, y, x + w, y + h), ln))
            return out
        per_line, whole, both = (rects(typewriter="off", plate=m) for m in ("text", "textbox", "box"))
        hull = tuple(f(r[i] for r, _ in per_line) for i, f in enumerate((min, min, max, max)))
        check("两行译文：text 逐行两块，textbox 一块、正好是这两块的外接矩形（比原文框窄，没并进原文），box 连原文框一起盖",
              len(per_line) == 2 and len(whole) == 1 and whole[0][0] == hull and hull[0] > wide[0] and hull[2] < wide[2]
              and len(both) == 1 and both[0][0][0] < wide[0] and both[0][0][2] > wide[2], (per_line, whole, both))
        tw = rects(plate="textbox")
        check("打字机行：textbox 一块，clip 跟着译文长，全字后等于静态底板",
              len(tw) == 1 and "\\clip" in tw[0][1] and _clip_at(tw[0][1].split(A_DEF, 1)[1], 6000) == whole[0][0]
              and _clip_at(tw[0][1].split(A_DEF, 1)[1], 1)[2] < whole[0][0][2], tw)
        line = next(ln for ln in text.splitlines() if ",r0," in ln)
        tail = text.replace(line, line + "\\N")
        t_static, t_tw = rects(tail, typewriter="off", plate="textbox"), rects(tail, plate="textbox")
        from flowocr.output import layout as LY
        rows3 = [[500.0, 100.0, 900.0, 140.0], [500.0, 150.0, 900.0, 190.0], [500.0, 200.0, 900.0, 240.0]]
        unit = LY.plate_rects(rows3, [300.0, 100.0, 0.0], 700.0, "textbox", 6.0)
        check("译文尾部多一个空行：textbox 的静态底板不算没有字的行（竖直只到有字的第二行），打字机全字后的 clip 等于静态底板",
              unit == [[544.0, 94.0, 856.0, 196.0]] and len(t_static) == 1 and len(t_tw) == 1
              and _clip_at(t_tw[0][1].split(A_DEF, 1)[1], 6000) == t_static[0][0], (unit, t_static, t_tw))
        s_box, s_tb = rects(actor="r1", typewriter="off", plate="box"), rects(actor="r1", typewriter="off", plate="textbox")
        s_tw = rects(actor="r1", plate="textbox")
        s_full = _clip_at(s_tw[0][1].split(A_DEF, 1)[1], 6000) if s_tw else None
        check("原文框两个、正文一行（对不上，整块画在 \\pos 上）：textbox 和别的样式一样按原框加边距（静态底板不按各行的位置）；"
              "跟着字长时只盖译文，全字后的 clip 在静态底板以内",
              len(s_box) == 1 and s_tb == s_box and len(s_tw) == 1 and s_full[0] >= s_box[0][0][0] and s_full[2] <= s_box[0][0][2]
              and s_full[2] - s_full[0] < s_box[0][0][2] - s_box[0][0][0], (s_box, s_tb, s_full))
        one, nl = [("ch", "字", None)], ("nl", "\\N", None)
        fw = {("f", "字"): 1.0, ("f", " "): 0.3}
        gh, dy = 40 / export.h_ratio("f", fw), export.ink_dy("f", fw) * 40

        def span(t, y=150.0, va="middle"):
            return TS.free_lines(t, 500.0, y, va, 40, "f", fw, "center")

        def ys(c):
            return (c + dy - gh / 2, c + dy + gh / 2)
        f_bot = span(one + [nl, nl] + one, 300.0, "bottom")
        check("整块画的几行（free_lines）按 \\pos 的锚点和 libass 的行距排：有字的行一个字号、空行半个、末尾的 \\N 不画；只有 \\h 的行占一整行但不算有字",
              span(one) == span(one + [nl]) == [(0, 480.0, 40.0, *ys(150.0))] and span([("ch", "\\h", None), nl] + one) == [(1, 480.0, 40.0, *ys(170.0))]
              and span([nl] + one) == [(1, 480.0, 40.0, *ys(160.0))] and span([nl] + one, 100.0, "top") == [(1, 480.0, 40.0, *ys(140.0))]
              and [(r[0], r[3:]) for r in f_bot] == [(0, ys(220.0)), (2, ys(280.0))], f_bot)
        # 2026-11-24 用 libass 渲微软雅黑 48 号量的墨迹（相对锚点的上下沿）：\\an5「\\N国」(-2, 30)；\\an7「国\\N\\N国」第二个字 (82, 114)；
        # \\an2「国\\N国」(-86, -54)、(-38, -6)。算出来的每行要盖住墨迹，又不比墨迹高出几像素
        F, g = export.FONT_CN, [("ch", "国", None)]
        gw = {(F, "国"): 1.0}
        m1, m2, m3 = (TS.free_lines(t, 0.0, 0.0, va, 48, F, gw, "center")
                      for t, va in (([nl] + g, "middle"), (g + [nl, nl] + g, "top"), (g + [nl] + g, "bottom")))
        meas = [(m1[0], -2, 30), (m2[1], 82, 114), (m3[0], -86, -54), (m3[1], -38, -6)]
        check("整块画的几行：按 libass 实测的墨迹，算出来的每行竖直范围盖住墨迹、多出不到 6 像素（原来按原框等分会切进字形）",
              len(m1) == 1 and len(m2) == len(m3) == 2 and all(r[3] <= a and r[4] >= b and (r[4] - r[3]) - (b - a) < 6 for r, a, b in meas), meas)
        pos = re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", line)
        moved = text.replace(line, line.replace(pos[0], "\\pos(%s,%s)" % (float(pos[1]) + 300, pos[2]), 1))
        tsm = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", typewriter="off", plate="textbox"), TS.load_fx(()))
        dm = AF.loads(moved)
        tsm.run(dm)
        head_m = next(ln for ln in dm.dumps().splitlines() if ln.startswith(TS.INFO_KEY + ":"))
        check("整份 textbox、有一行被人挪开（底板留在原文框上）：都是只盖译文那一类，头部不另写 plates_used",
              "plate=textbox" in head_m and "plates_used" not in head_m, head_m)
        empty = text.replace(line, line.replace(";plate;", ";plate=text;", 1).rsplit("}", 1)[0] + "}")
        tse = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", plate="src"), TS.load_fx(()))
        de = AF.loads(empty)
        tse.run(de)
        out_e = de.dumps().splitlines()
        head_e = next(ln for ln in out_e if ln.startswith(TS.INFO_KEY + ":"))
        check("行上写了 plate=text、译文清空（跟着字长时一块底板事件都没生成）：不记进 plates_used",
              not any(_gen(ln) and "\\p1" in ln and ln.split(",")[4] == "r0" for ln in out_e) and "plates_used" not in head_e, head_e)
        hl = text.replace(line, line.replace("很长很长很长的一行", "\\h", 1))
        h_tw = rects(hl, plate="textbox")
        h_clip = _clip_at(h_tw[0][1].split(A_DEF, 1)[1], 1) if h_tw else None
        check("只有 \\h 的一行：textbox 跟着字长时也不算它，第二行的字出现之前没有一块露出来的底板",
              len(h_tw) == 1 and (h_clip[2] <= h_clip[0] or h_clip[3] <= h_clip[1]), (h_tw, h_clip))
        mixed = text.replace(line, line.replace(";plate;", ";plate=textbox;", 1) if ";plate;" in line else line)
        ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", typewriter="off"), TS.load_fx(()))
        doc_ = AF.loads(mixed)
        ts.run(doc_)
        head = next(ln for ln in doc_.dumps().splitlines() if ln.startswith(TS.INFO_KEY + ":"))
        ts0 = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", typewriter="off"), TS.load_fx(()))
        doc0 = AF.loads(text)
        ts0.run(doc0)
        head0 = next(ln for ln in doc0.dumps().splitlines() if ln.startswith(TS.INFO_KEY + ":"))
        bad = text.replace(line, line.replace(";plate;", ";plate=boxx;", 1))
        ts2 = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", typewriter="off"), TS.load_fx(()))
        ts2.run(AF.loads(bad))
        check("行上另写 plate=textbox：FlowOCR Typeset 记实际生成了底板的几种 plates_used=rows,textbox；"
              "整份都是默认样式时不写；行上写错的打提示、按整份的画",
              ";plate;" in line and "plate=rows" in head and "plates_used=rows,textbox" in head
              and "plates_used" not in head0
              and any("boxx" in n for _, n in ts2.notes), (line, head, ts2.notes))
    src = [[1500.0, 100.0, 1560.0, 700.0], [1420.0, 100.0, 1480.0, 500.0]]
    cols = [[1300.0, 100.0, 1360.0, 600.0], [1220.0, 100.0, 1280.0, 400.0]]
    v = V.plates("textbox", src, cols, 6.0, True, False)
    block, lines = [100.0, 100.0, 300.0, 220.0], [[100.0, 100.0, 300.0, 140.0], [140.0, 140.0, 260.0, 180.0]]
    h = V.plates("textbox", src, [block], 6.0, False, False, lines)
    check("col 行：竖排两列译文连成一块、横排块一块，都不盖原列、只算盖译文",
          [p.rect for p in v] == [[1214.0, 94.0, 1366.0, 606.0]] and v[0].cover == frozenset({0, 1})
          and [p.rect for p in h] == [[94.0, 94.0, 306.0, 226.0]] and h[0].cover == frozenset({0}), (v, h))


def t_ink_shift() -> None:
    """底板按墨迹实际落在哪里算（2026-10-05 owner 截图：译文左沿冲出底板）：libass 按字格对齐，墨迹偏移 = 居中 (左留白 − 右留白)/2、
    左对齐 左留白、右对齐 −右留白；字宽表里另记留白、只查 (字体, 文本) 的地方碰不到它。"""
    print("墨迹偏移")
    from flowocr.output import export
    from flowocr.typeset import core as TS

    f = "F"
    w = {(f, "疑惑。"): 3.0, (export.SIDE, f, "疑惑。"): (0.02, 0.5)}
    tok = TS.text_rows("疑惑。")[0][0]
    check("墨迹偏移：居中 = (左留白 − 右留白)/2 × 字号；左对齐 = 左留白；右对齐 = −右留白；没量过留白是 0",
          abs(TS.ink_shift(tok, 64, f, w, "center") - (0.02 - 0.5) / 2 * 64) < 1e-9
          and abs(TS.ink_shift(tok, 64, f, w, "left") - 0.02 * 64) < 1e-9
          and abs(TS.ink_shift(tok, 64, f, w, "right") + 0.5 * 64) < 1e-9
          and TS.ink_shift(TS.text_rows("别的")[0][0], 64, f, w, "center") == 0.0)
    check("留白另记在 (SIDE, 字体, 文本) 键下：ink_side 取得到，(字体, 文本) 仍是墨迹宽",
          export.ink_side(f, "疑惑。", w) == (0.02, 0.5) and w[(f, "疑惑。")] == 3.0 and export.ink_side(f, "无", w) == (0.0, 0.0))


def t_ink_shift_plates() -> None:
    """端到端：量到的右留白让居中行的底板整体左移 (左 − 右)/2 × 字号，字的 \\pos 不动。"""
    print("墨迹偏移进底板")
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS

    def widths_with(rsb):
        def fake(pairs, known=None):
            out = fake_widths(pairs, known)
            for (f, ln) in list(out):
                if isinstance(f, str) and f != export.SIDE:
                    out[(export.SIDE, f, ln)] = (0.0, rsb)
            return out
        return fake
    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    it = SC.Item(0, 3_000_000, [[700, 900, 1220, 940]], ["一二三四。"], "line",
                 events=[{"id": 1, "box": [700, 900, 1220, 940], "t_start": 0, "t_end": 3_000_000, "region": 0, "text": "x"}],
                 region=0, translated=True, layer="body")
    got = {}
    for rsb in (0.0, 0.5):
        with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", widths_with(rsb)):
            p = Path(td) / "e.script.ass"
            SC.export_script(p, [it], doc)
            d = AF.loads(p.read_text(encoding="utf-8"))
            ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", plate="text"))
            ts.run(d)
            lines = [ln for ln in d.dumps().splitlines() if _gen(ln)]
            plate = next(ln for ln in lines if "\\p1" in ln)
            text = next(ln for ln in lines if "\\p1" not in ln)
            got[rsb] = (float(plate.split("\\pos(")[1].split(",")[0]), text.split("}")[0], int(text.split("\\fs")[1].split("}")[0].split("\\")[0]))
    (x0, t0, fs), (x1, t1, _) = got[0.0], got[0.5]
    check("右留白 0.5 字号：text 底板左移 0.25 × 字号（±1 px），正文的位置和字号不变",
          abs((x0 - x1) - 0.25 * fs) <= 1 and t0 == t1, got)


def t_stacked_axes() -> None:
    """名牌下的称号和名字共用锚轴（gi-s2 0:45 摆帧：称号的框只框进右边的花纹，按自己的框居中歪出 19 px）：
    阶段 3 的预览位置和阶段 4 的正文都按名字的中心；时间不重叠、不紧挨着、不比它高的不算；人挪过的不动。"""
    print("名牌和称号共用锚轴")
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr.output import export, layout
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS

    name, title = [890, 849, 1028, 892], [930, 893, 1024, 923]          # 名字中心 959、称号中心 977
    got = layout.stacked_axes([(0, 10, name), (0, 5, title), (20, 30, title), (0, 10, [930, 960, 1024, 990]),
                               (0, 10, [700, 893, 760, 921]), None], [0.0] * 6, 1920)
    check("称号和它的名字都取名字的中心；时间不重叠、隔得远、名字的中心不在框里的不取",
          got == [959.0, 959.0, None, None, None, None], got)
    edge = layout.stacked_axes([(0, 10, [1760, 849, 1900, 892]), (0, 10, [1790, 893, 1870, 923])], [200.0, 60.0], 1920)
    check("名字和称号贴着画面右边、名字的译文长：两条按名字的字宽一起往里推，轴还是同一根（原来逐条推，名字 1814、称号 1830）",
          edge == [1914 - 100.0] * 2, edge)
    ui = layout.stacked_axes([(0, 10, [436, 768, 502, 806]), (0, 10, [160, 808, 512, 844]),      # 星铁菜单：字号相同、宽框
                              (0, 10, name), (0, 10, [1000, 893, 1300, 921])], [0.0] * 4, 1920)                   # 称号框的中心不在名字框里
    check("被误标成名牌的 UI：上下两行同一字号的不取（星铁「派閥」「35/35」）；两框中心不互相落在对方框里的不取", ui == [None] * 4, ui)
    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    its = [SC.Item(0, 3_000_000, [name], ["施拉姆"], "name", region=0, translated=True, layer="body"),
           SC.Item(0, 3_000_000, [title], ["佣兵"], "title", region=0, translated=True, layer="body")]
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        pth = Path(td) / "e.script.ass"
        SC.export_script(pth, its, doc)
        raw = pth.read_text(encoding="utf-8")
        pos = [ln.split("\\pos(")[1].split(",")[0] for ln in raw.splitlines() if ln.startswith("Dialogue:")]
        styles = [ln.split(",")[3] for ln in raw.splitlines() if ln.startswith("Dialogue:")]

        def stage4(text):
            d = AF.loads(text)
            TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off")).run(d)
            return [ln.split("\\pos(")[1].split(",")[0] for ln in d.dumps().splitlines()
                    if _gen(ln) and "\\p1" not in ln]
        out = stage4(raw)
        moved = stage4(re.sub(r"\\pos\(959,(\d+)\)([^}]*\}佣兵)", r"\\pos(990,\1)\2", raw))      # 只挪称号那行
    check("阶段 3 的预览位置、阶段 4 的正文：称号（样式 Title）都在名字的中心 959",
          pos == ["959", "959"] and out == ["959", "959"] and styles == ["Name", "Title"], (pos, out, styles))
    check("人在字幕稿里挪过称号：照人给的位置", moved == ["959", "990"], moved)
    rname, rtitle = [1760, 849, 1900, 892], [1790, 893, 1870, 923]
    its = [SC.Item(0, 3_000_000, [rname], ["施拉姆施拉姆施拉姆"], "name", region=0, translated=True, layer="body"),
           SC.Item(0, 3_000_000, [rtitle], ["佣兵"], "title", region=0, translated=True, layer="body")]
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        pth = Path(td) / "r.script.ass"
        SC.export_script(pth, its, doc)
        raw = pth.read_text(encoding="utf-8")
        rpos = [ln.split("\\pos(")[1].split(",")[0] for ln in raw.splitlines() if ln.startswith("Dialogue:")]
        rout = stage4(raw)
    check("贴着画面右边、名字译文长到要往里推：阶段 3 的预览位置、阶段 4 的正文里名字和称号仍是同一根轴，且都往里推过",
          len(set(rpos)) == 1 and len(set(rout)) == 1 and float(rpos[0]) < 1830, (rpos, rout))
    its = [SC.Item(0, 3_000_000, [rname], ["施拉"], "name", region=0, translated=True, layer="body"),
           SC.Item(0, 3_000_000, [rtitle], ["佣兵"], "title", region=0, translated=True, layer="body")]
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        pth = Path(td) / "f.script.ass"
        SC.export_script(pth, its, doc)
        raw = pth.read_text(encoding="utf-8")
        fout = stage4(raw.replace("}佣兵", "}佣{\\fs200}兵"))
    check("人在字幕稿里给称号行内加了 \\fs、称号变得比名字宽：阶段 4 按实际画出来的字宽一起避边，名字和称号仍是同一根轴",
          len(fout) == 2 and len(set(fout)) == 1 and float(fout[0]) < 1830, fout)


def t_plate_box_tall() -> None:
    """plate=box + 打字机：正文比原文框高时，跟着字长的 clip 全字后上下沿等于静态底板（原来 clip 按原文框高裁，字冲出底板）。"""
    print("box 底板盖住字高")
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS
    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    rows = [[700, 900, 1220, 920], [700, 950, 1220, 970]]           # 框只有 20 px 高，字号按两行行距撑大
    ev = lambda i, b: {"id": i, "box": b, "t_start": 0, "t_end": 3_000_000, "region": 0, "text": "x",   # noqa: E731
                       "t_full_sampled": 2_000_000}
    it = SC.Item(0, 3_000_000, rows, ["一二三四五", "六七八九十"], "line", events=[ev(1, rows[0]), ev(2, rows[1])],
                 region=0, translated=True, layer="body")
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        p = Path(td) / "b.script.ass"
        SC.export_script(p, [it], doc)
        d = AF.loads(p.read_text(encoding="utf-8"))
        TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", plate="box")).run(d)
        pl = next(ln for ln in d.dumps().splitlines() if _gen(ln) and "\\p1" in ln)
    import re
    x0, y0 = (int(v) for v in re.search(r"\\pos\((\d+),(\d+)\)", pl).groups())
    w, h = (int(v) for v in re.search(r"m 0 0 l (\d+) 0 \d+ (\d+)", pl).groups())
    clip = _clip_at(pl.split(A_DEF, 1)[1], 9000)
    check("plate=box 打字机行：全字后 clip 的上下沿等于静态底板（比原文框高）", clip[1] == y0 and clip[3] == y0 + h and h > 20 + 2 * 6 + 50,
          (clip, (x0, y0, w, h)))


@fixed_pad
def t_plate_color() -> None:
    """底板取色（阶段 4 的 `plate_color`）：在合成小视频上颜色取自背景、不被笔画带偏（关了笔画检测守卫会响）、
    跨两种背景的底板分格、字色按底板深浅；很短的行也取到色；阶段 3 记下视频、阶段 4 照它找；找不到报错；
    `dev` 不取色；重跑、`restore` 逐字节。"""
    print("底板取色")
    import contextlib
    import io
    from dataclasses import replace
    from unittest.mock import patch

    import numpy as np

    from flowocr import provenance
    from flowocr import timeaxis as TA
    from flowocr.artifacts import tracksio
    from flowocr.output import export
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS
    from flowocr.typeset import platecolor as PC

    LIGHT, DARK = "80C0E0", "603020"                          # 背景（ASS 的 BBGGRR）：左半浅、右半深
    S = 1_000_000

    def lab(bgr_hex):
        return PC.bgr_to_lab(np.array([list(bytes.fromhex(bgr_hex))], np.uint8))[0]

    def de(a, b):
        return float(np.linalg.norm(lab(a) - lab(b)))

    def cells(text):
        """取色小格：(区域号, 左边 x, 初始颜色)。"""
        return [(ln.split(",")[4], int(re.search(r"\\pos\((\d+)", ln)[1]), re.search(r"\\1c&H(\w{6})&", ln)[1])
                for ln in text.splitlines() if ln.startswith("Dialogue:") and ",P.fo-fx," in ln]

    def ev(i, box, t0, t1):
        return {"id": i, "region": i, "box": box, "t_start": int(t0 * S), "t_end": int(t1 * S), "text": "あいう",
                "flags": [], "conf": 0.9, "n_obs": 10}

    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        d = Path(td)
        vid = d / "v.mkv"
        strokes = [f"drawbox=x={x}:y=152:w=5:h=26:color=0x202020:t=fill" for x in range(70, 250, 20)]     # 浅底上的黑笔画
        strokes += [f"drawbox=x={x}:y=152:w=5:h=26:color=0xF0F0F0:t=fill" for x in range(390, 570, 20)]   # 深底上的白笔画
        rgb = lambda h: h[4:] + h[2:4] + h[:2]                                    # noqa: E731
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x{rgb(LIGHT)}:s=640x360:d=3:r=30",
                        "-vf", ",".join([f"drawbox=x=320:y=0:w=320:h=360:color=0x{rgb(DARK)}:t=fill"] + strokes),
                        "-c:v", "ffv1", "-pix_fmt", "bgr0", str(vid)], check=True)
        boxes = {0: [60, 150, 260, 180], 1: [380, 150, 580, 180], 2: [220, 60, 420, 90], 3: [60, 250, 260, 280]}
        evs = [ev(0, boxes[0], 0, 2.5), ev(1, boxes[1], 0, 2.5), ev(2, boxes[2], 0, 2.5), ev(3, boxes[3], 2.6, 2.8)]
        doc = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {"src_fps": 30.0}, "frame_us": 500_000, "size": [640, 360],
               "provenance": {"main_track": "r00", "video": provenance.portable(vid)}, "events": evs,
               "regions": [{"index": i, "align": "center", "align_how": {"by": "stats"}} for i in range(4)],
               "tracks": [{"id": f"r{i:02d}", "kind": "region", "region": i, "srt": f"{i}.srt", "ui_lines": [],
                           "cues": [{"id": f"c{i}", "t_start": e["t_start"], "t_end": e["t_end"], "events": [i]}]}
                          for i, e in enumerate(evs)]})
        tracksio.validate(doc)
        with contextlib.redirect_stdout(io.StringIO()):
            draft, *_ = SC.render_script(doc, d, {"keep": "all"})
        text = draft.read_text(encoding="utf-8")
        check("阶段 3 把产物记的源视频写进字幕稿的 FlowOCR Video", f"FlowOCR Video: {provenance.portable(vid)}" in text)

        def run(txt, look="default", video=None, fx=(), **kw):
            kw.setdefault("plate_color", "on" if look == "default" else TS.LOOKS[look].plate_color)   # 取色默认关：这里测的是打开时
            ts = TS.Typesetter(replace(TS.LOOKS[look], **kw), TS.load_fx(fx), video=video)
            dd = AF.loads(txt)
            ts.run(dd)
            return dd.dumps(), ts

        final, ts = run(text)
        got = cells(final)
        bad = [(x, c) for _, x, c in got if de(c, LIGHT if x < 300 else DARK) > 4]
        check("小格颜色取自背景：浅底、深底、跨两色、很短的各一块，笔画（黑 / 白）不带偏颜色，每格离所在背景 ΔE ≤ 4",
              not bad and {r for r, _, _ in got} == {"r0", "r1", "r2", "r3"}, (got, bad))
        straddle = sorted((x, c) for r, x, c in got if r == "r2")
        check("跨两种背景的底板切成小格：最左一格浅、最右一格深",
              len(straddle) >= 2 and de(straddle[0][1], LIGHT) <= 4 and de(straddle[-1][1], DARK) <= 4, straddle)
        body = {ln.split(",")[4]: ln.split(",", 9)[9] for ln in final.splitlines()
                if ln.startswith("Dialogue:") and ",Body.fo-fx," in ln and "\\p1" not in ln}
        check("字色按底板深浅：浅底深色字、深底白字，描边换成底板色",
              body["r0"].startswith("{\\1c&H1A1A1A&\\3c&H") and body["r1"].startswith("{\\1c&HFFFFFF&\\3c&H")
              and de(re.search(r"\\3c&H(\w{6})&", body["r0"])[1], LIGHT) <= 4, body)
        short = [c for r, _, c in got if r == "r3"]
        check("很短的行（0.2 s，头尾各去 0.15 s 就没了）取中点那一帧，也换成取色小格；没有没取到样的提示",
              len(short) == 1 and de(short[0], LIGHT) <= 4 and not ts.notes, (short, ts.notes))
        check("底板样式 P.fo-fx 只有一份；FlowOCR Typeset 记算法版本",
              final.count("Style: P.fo-fx,") == 1 and f"plate_color={PC.VERSION}" in final)
        again, _ = run(final)
        rest = AF.loads(final)
        TS.restore(rest)
        check("取色后重跑在自己的输出上逐字节相同；restore 删掉 P.fo-fx、还原出逐字节相同的字幕稿",
              again == final and rest.dumps() == text and "P.fo-fx" not in rest.dumps())
        with patch.object(PC, "INK_THR", 255):                    # 不找笔画：笔画按背景取进来
            worst = max(de(c, LIGHT if x < 300 else DARK) for _, x, c in cells(run(text)[0]))
        check("守卫会响：不抹笔画时有格子偏离背景 ΔE > 4", worst > 4, worst)

        novid = "\n".join(ln for ln in text.splitlines() if not ln.startswith("FlowOCR Video:"))

        def err(fn):
            try:
                fn()
            except ValueError as e:
                return str(e)
            return ""
        check("字幕稿里没记视频、或记的视频找不到：当场报错，提示 --video 和 plate_color=off（不静默退回近黑）",
              "--video" in err(lambda: run(novid)) and "plate_color=off" in err(lambda: run(novid))
              and "--video" in err(lambda: run(text.replace(provenance.portable(vid), provenance.portable(d / "nope.mkv")))))
        check("--video 优先于字幕稿里记的", cells(run(novid, video=str(vid))[0]) == got)
        late = text + "\n" + next(ln for ln in text.splitlines() if ",r3," in ln and ln.startswith("Dialogue:")) \
            .replace("0:00:02.60,0:00:02.80", "0:00:03.50,0:00:04.00").replace(",r3,", ",r9,")
        lfin, lts = run(late)
        check("字幕行在视频结尾之后：不报错，那块底板留近黑并提示，别的照常取色",
              any(",r9," in ln and f"\\1c&H{TS.OVERLAY_COLOR}&" in ln for ln in lfin.splitlines())
              and any("没取到样" in n for _, n in lts.notes) and cells(lfin) == got, lts.notes)
        dev, _ = run(novid, "dev")
        off, _ = run(novid, plate_color="off")
        grid = [t for t, _ in PC.frames(str(vid), 0.0, 3.0, 64, 36)]
        odd = []
        for t0 in [0.0, 0.03, 1.28, 1.3, 1.37, 2.199999, 2.85]:
            p = PC.Ev(["Dialogue: 0", "", "", "Body", "", "0", "0", "0", "fo-fx", ""], t0, t0 + 0.04)
            wd = PC.window_of(p, 3.0)
            hit = [t for t in grid if wd[0] <= t < wd[1]]
            if len(hit) != 1 or abs(hit[0] - (t0 + 0.02)) > 0.5 / PC.FPS + 1e-6:
                odd.append((t0, wd, hit))
        check("很短的行：取样窗口里正好一帧，是离中点最近的那帧（视频结尾前的也往前挪进视频里）", not odd and grid[-1] < 3.0, odd)
        tail = text + "\n" + next(ln for ln in text.splitlines() if ",r3," in ln and ln.startswith("Dialogue:")) \
            .replace("0:00:02.60,0:00:02.80", "0:00:02.92,0:00:02.99").replace(",r3,", ",r8,")
        tfin, tts = run(tail)
        check("视频结尾前最后一个取样帧之后的短行照样取到色，不算在结尾之后",
              any(r == "r8" for r, _, _ in cells(tfin)) and not tts.notes, tts.notes)
        only = "\n".join(ln for ln in novid.splitlines() if not ln.startswith("Dialogue:")) \
            + "\nComment: 0,0:00:00.00,0:00:01.00,Body,,0,0,0,,{\\p1}m 0 0 l 10 0 10 10 0 10"
        check("没有要取色的生成底板（只有注释里的 \\p1）：不找视频、不报错", "{\\p1}m 0 0" in run(only)[0])
        body_style = next(ln for ln in text.splitlines() if ln.startswith("Style: Body,"))
        named = text.replace(body_style, body_style + "\n" + body_style.replace("Style: Body,", "Style: P,"), 1) \
            .replace(",Body,r0,", ",P,r0,", 1)
        nfin, _ = run(named)
        st = [ln.split(":", 1)[1].split(",", 1)[0].strip() for ln in nfin.splitlines() if ln.startswith("Style:")]
        nrest = AF.loads(nfin)
        TS.restore(nrest)
        check("源样式叫 P 时，它的派生样式 P.fo-fx 和底板样式不重名（底板换成 P1.fo-fx）；restore 照样逐字节",
              len(st) == len(set(st)) and "P.fo-fx" in st and "P1.fo-fx" in st and ",P1.fo-fx,r0," in nfin
              and nrest.dumps() == named, st)
        real = PC.frames

        def broken(video, s0, e0, w, h, hw=False, **kw):
            if hw:
                raise RuntimeError("替身：NVDEC 中途坏了")
            return real(video, s0, e0, w, h, hw, **kw)
        with patch.object(PC, "hw_works", lambda *a: True), patch.object(PC, "frames", broken):
            try:
                run(text)
                said = ""
            except RuntimeError as e:
                said = str(e)
        check("NVDEC 试解过了、中途解码失败：报错退出，不写半成品", said == "替身：NVDEC 中途坏了", said)
        flip = d / "flip.mkv"                                     # 0.1 s 之前浅、之后深
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x{rgb(LIGHT)}:s=640x360:d=1:r=30",
                        "-vf", f"drawbox=x=0:y=0:w=640:h=360:color=0x{rgb(DARK)}:t=fill:enable='gte(t,0.1)'",
                        "-c:v", "ffv1", "-pix_fmt", "bgr0", str(flip)], check=True)
        first = "\n".join(ln for ln in text.splitlines() if not ln.startswith("Dialogue:") or ",r3," in ln) \
            .replace("0:00:02.60,0:00:02.80", "0:00:00.00,0:00:00.04")
        fc = cells(run(first, video=str(flip))[0])
        check("视频开头的短行（0–0.04 s）取的是 0 s 那帧（解码起点不为负，帧的时刻不错位）",
              len(fc) == 1 and de(fc[0][2], LIGHT) <= 4, fc)
        check("dev、plate_color=off 不取色、不读视频：没有 P.fo-fx", "P.fo-fx" not in dev + off and "\\p1" in dev + off)
        check("底板取色默认关（owner 2026-10-31：默认近黑半透明底板），两种外观都不开",
              TS.LOOKS["default"].plate_color == TS.LOOKS["dev"].plate_color == "off")
        check("plate_color 只认 off / on", raises(lambda: TS.look_of("default", {"plate_color": "auto"}), ValueError))

        r0 = next(ln for ln in text.splitlines() if ln.startswith("Dialogue:") and ",r0," in ln)
        framed = text.replace(r0, r0.replace(";plate", ";plate;frame=0000FF", 1))
        fxs = (str(ROOT / "examples" / "fx_minimal.py"),)
        frame_of = lambda t: [ln for ln in t.splitlines() if "\\3c&H0000FF&" in ln]      # noqa: E731
        f_on, f_off = run(framed, fx=fxs)[0], run(framed, fx=fxs, plate_color="off")[0]
        check("扩展效果画的框（也是 \\p1 矩形）不当底板：不切格、不换样式、不改色，和不取色时逐字相同；取色照旧",
              ";plate;frame" in framed and len(frame_of(f_on)) == 1 and frame_of(f_on) == frame_of(f_off)
              and cells(f_on) == got, frame_of(f_on))
        check("底板的标：取色换成的小格都带 fo-fx|plate，扩展效果画的框不带（阶段 5 不抹它）",
              all(",fo-fx|plate," in ln for ln in f_on.splitlines() if ",P.fo-fx," in ln)
              and all(",fo-fx|plate," not in ln and ",fo-fx," in ln for ln in frame_of(f_on)), frame_of(f_on))
        mine = text.replace(r0, r0.replace("あいう", "{\\1c&H00FF00&}あいう", 1))
        mb = next(ln for ln in run(mine)[0].splitlines() if ",r0," in ln and ",Body.fo-fx," in ln and "\\p1" not in ln)
        check("行首手写的 \\1c 写在自动字色之后（libass 取后写的），压过自动黑白字",
              0 <= mb.find("\\1c&H1A1A1A&") < mb.find("\\1c&H00FF00&"), mb)
        yellow = "\n".join(ln.replace(",&H00FFFFFF,", ",&H0000FFFF,", 1) if ln.startswith("Style: Body,") else ln
                             for ln in text.splitlines())
        yfin = run(yellow)[0]
        yb = [ln for ln in yfin.splitlines() if ",Body.fo-fx," in ln and "\\p1" not in ln and ln.startswith("Dialogue:")]
        check("人改过样式主色（Body 改成黄）：这个样式的正文不自动改字色、描边，底板照样取色",
              ",&H0000FFFF," in yellow and yb and not any("\\1c&H1A1A1A&" in ln or "\\1c&HFFFFFF&\\3c" in ln for ln in yb)
              and cells(yfin) == got, yb[:1])
        nostyle = "\n".join(ln for ln in text.splitlines() if not ln.startswith("Style:"))
        ns = run(nostyle)[0]
        nscell = [ln for ln in ns.splitlines() if ln.startswith("Dialogue:") and "\\blur" in ln and "\\p1" in ln]
        check("字幕稿没有 Style 行：不写底板样式，小格留在原样式、自带 \\an7\\bord0\\shad0（位置不跑）",
              nscell and "Style: P" not in ns and all("\\an7" in ln and "\\bord0" in ln for ln in nscell), nscell[:2])
        mv = PC.Ev(["0", "0:00:00.00", "0:00:02.50", "Body.fo-fx", "", "0", "0", "0", "fo-fx",
                    "{\\an7\\move(60,150,380,150,0,2000)\\p1\\bord0\\shad0\\1c&H101010&\\1a&H20&}m 0 0 l 200 0 200 30 0 30{\\p0}"],
                   0.0, 2.5)
        mres = PC.apply(["Comment: x", mv.line()], ["src", "plate"], str(vid), 640, 360)
        mcols = [re.findall(r"\\1c&H(\w{6})&", ln) for ln in mres.lines[1:]]
        check("带 \\move 的底板沿轨迹取色：从浅底走到深底，起始色浅、最后一个关键帧深",
              mres.sampled == 1 and mcols and all(de(c[0], LIGHT) <= 4 and de(c[-1], DARK) <= 4 for c in mcols), mcols)

        def right(chain, t):
            """\\clip 链在 t 毫秒时的右边沿（起始矩形 + 逐步线性过渡）。"""
            r = int(PC.CLIP_INIT.search(chain)[3])
            for m in PC.CLIP_STEP.finditer(chain):
                a, b, nr = int(m[1]), int(m[2]), int(m[5])
                r = r if t < a else nr if t >= b else r + (nr - r) * (t - a) / (b - a)
            return r
        chain = "{\\clip(100,0,100,50)" + "".join("\\t(%d,%d,\\clip(100,0,%d,50))" % (i * 100, i * 100 + 80, 100 + 50 * (i + 1))
                                                for i in range(8)) + "\\p1}m"
        diff = []
        for x0, x1 in [(90, 140), (180, 230), (260, 300), (480, 520), (600, 650)]:
            cut = PC.trim_clip(chain, x0, x1)
            seen = lambda c, t: min(max(right(c, t), x0), x1) if PC.CLIP_INIT.search(c) else x1     # noqa: E731
            diff += [(x0, t, seen(chain, t), seen(cut, t)) for t in range(0, 1000, 10) if abs(seen(chain, t) - seen(cut, t)) > 1e-6]
        check("打字机的 \\clip 链按格裁剪：每格在每个时刻露出的部分和整条链一样（写到之前藏着、写过之后整格可见）",
              not diff and len(PC.CLIP_STEP.findall(PC.trim_clip(chain, 180, 230))) < 8, diff[:5])
        va = d / "va.mkv"                                         # 音轨 5 s、画面 3 s
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(vid), "-f", "lavfi", "-i", "sine=d=5", "-c:v", "copy",
                        "-c:a", "flac", str(va)], check=True)
        afin, ats = run(late, video=str(va))
        check("音轨比画面长：时长按视频流算，落在音轨尾巴上的行留近黑并提示，不报解码错",
              abs(TA.duration(str(va)) - 3.0) < 0.05 and any("没取到样" in n for _, n in ats.notes)
              and cells(afin) == got, (TA.duration(str(va)), ats.notes))

        check(f"硬解试解（{PC.HWACCEL}）：ffv1 解不了，返回 False（整趟软解），不抛", PC.hw_works(str(vid), 0.0, 640, 360) is False)
        v264 = d / "v.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(vid), "-c:v", "libx264", "-pix_fmt", "yuv420p", str(v264)], check=True)
        if PC.hw_works(str(v264), 0.0, 640, 360):
            soft = [f for _, f in PC.frames(str(v264), 0.5, 2.5, 640, 360)]
            hard = [f for _, f in PC.frames(str(v264), 0.5, 2.5, 640, 360, hw=True)]
            check(f"{PC.HWACCEL} 和软解解出的帧逐字节相同（NVDEC 下传后转 yuv420p，和软解同一条转色路径）",
                  len(soft) == len(hard) == 10 and all((a == b).all() for a, b in zip(soft, hard)), (len(soft), len(hard)))
        else:
            print(f"  SKIP  这台机器不用或开不了硬解（HWACCEL={PC.HWACCEL!r}），不核两条路的帧")


def t_plate_color_offset() -> None:
    """底板取色在起点不为 0 的源上（mkv 的 start_time 2 s、mpegts 约 1.4 s）：取的帧和起点为 0 的同一份画面逐帧相同、时刻相同
    （时刻是减过容器 start_time 的相对秒，和阶段 1 的 t_us 一把尺）；mpegts 上 seek 落晚（落到下一个关键帧）时往前退、照样取对；
    视频结尾按相对时间算（mkv 的 DURATION 标签、容器时长报的是结束的绝对时刻）。"""
    print("底板取色：起点不为 0 的源")
    from flowocr import timeaxis as TA
    from flowocr.typeset import platecolor as PC

    with tempfile.TemporaryDirectory() as td:
        src = offset_sources(Path(td))
        starts = {k: float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=start_time", "-of", "csv=p=0", v],
                                          capture_output=True, text=True).stdout) for k, v in src.items()}
        check("前提：mkv 的容器 start_time 是 2 s、mpegts 的不为 0", abs(starts["mkv"] - 2) < 1e-3 and starts["ts"] > 0.5, starts)
        def first(s, e):
            dec = PC._Decode(src["ts"], s, s, e, 64, 36, False, True)
            got = dec.next()
            dec.close()
            return got
        late, none = first(1.4, 2.4), first(3.4, 4.0)
        check("前提：mpegts 上 -ss 1.4 落到 2 s 的关键帧（第一帧的输出 pts 晚于第 0 格）、-ss 3.4（最后一个关键帧之后）一帧都解不出，"
              "两种都要往前退", late is not None and late[0] > 0 and none is None, (late and late[0], none and none[0]))

        def got(v, s, e):
            return [(round(t, 6), float(img.mean())) for t, img in PC.frames(v, s, e, 64, 36, quiet=True)]
        for s, e in ((0.0, 1.0), (0.1, 1.1), (1.4, 2.4), (2.6, 3.4), (3.4, 4.0)):
            ref = got(src["mp4"], s, e)
            bad = {}
            for k in ("mkv", "ts"):
                try:
                    if (x := got(src[k], s, e)) != ref:
                        bad[k] = x[:3]
                except RuntimeError as err:
                    bad[k] = str(err)
            check(f"[{s}, {e}) 里取到的帧和时刻：mkv、mpegts 和起点为 0 的 mp4 逐帧相同（带 -seek_timestamp 时差 start_time 那么多；"
                  f"mpegts 落晚或片尾一帧都解不出时不退就取错或报错；起点不在 1/{PC.FPS} s 的网格上也能退到 0）",
                  not bad and len(ref) == round((e - s) * PC.FPS), (ref[:3], bad))
        durs = {k: TA.duration(v) for k, v in src.items()}
        check("视频结尾按相对时间：三份都是 4 s（mkv 的 DURATION 标签和容器时长报 6 s，是结束的绝对时刻）",
              all(abs(x - 4.0) < 0.05 for x in durs.values()), durs)
        tail = [t for t, _ in PC.frames(src["mkv"], 3.4, durs["mkv"], 64, 36)]
        check("mkv 片尾那段照常解出来（结尾按 6 s 算时会去解视频之后的 2 s、报帧数不够）", bool(tail) and tail[-1] < 4.0, tail)

        # 带音轨、画面比音轨晚起步：直接按源帧的 pts − S 判。fps 滤镜每格取"时刻 < 格点 + 半格"的最后一帧（四舍五入、恰好半格归下一格），
        # 所以格点 t 上取到的应是 off + N / 30 < t + 0.1 的最大 N（off 是视频流起点 − S，这里没有恰好半格的帧）
        avd = Path(td) / "av"
        avd.mkdir()
        av = av_sources(avd)
        for k, v in av.items():
            off = video_origin(v)
            wrong = []
            for s, e in ((0.1, 1.1), (1.4, 2.4), (3.4, 4.0)):
                for t, img in PC.frames(v, s, e, 64, 36, quiet=True):
                    want = math.ceil((t + 0.5 / PC.FPS - off) * 30) - 1
                    if frame_no(img) != want:
                        wrong.append((round(t, 3), frame_no(img), want))
            check(f"带音轨的 {k}（画面晚音轨 {off * 1000:.1f} ms 起步）：每个取样点取到的源帧按 pts − 容器 start_time 算都对"
                  "（不带 -copyts 时 mpegts 只解视频、从文件头解会平移到视频流的起点，差出这一截）", not wrong, wrong[:4])
        d = TA.duration(av["mp4"])
        check("视频晚于音轨起步时视频结尾是流起点 + 流时长（4.05 s），不是流时长（4 s）：落在 4.0–4.05 s 的字幕行照常取色",
              abs(d - 4.05) < 1e-3, d)


def t_placeholder_fill() -> None:
    """阶段 3 标的占位 `[`编号:值]`，阶段 4 按图例换成值、空的删掉并收拾标点；还原后字幕稿逐字节不变。"""
    print("占位：阶段 4 填值")
    import re
    from dataclasses import replace

    from flowocr import placeholders as PH
    from flowocr.output import export
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS
    from unittest.mock import patch
    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    mk = PH.Marks({"{NICKNAME}": {"value": "荧", "how": "测试"}})
    rows = [[700, 900, 1220, 940]]
    it = lambda s, text: SC.Item(s, s + 1_000_000, rows, [mk.mark(text)], "name", region=0, translated=True,  # noqa: E731
                                 layer="name")
    items = [it(0, "{NICKNAME}，你好"), it(2_000_000, "{X}，走吧"), it(4_000_000, "嗯，{NICKNAME}。")]
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        p = Path(td) / "p.script.ass"
        SC.export_script(p, items, doc, info=mk.legend())
        src = p.read_text(encoding="utf-8")
        d = AF.loads(src)
        ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off"))
        ts.run(d)
        out = d.dumps()
        TS.restore(d)
        back = d.dumps()
    gen = [re.sub(r"\{[^}]*\}", "", ln.split(",", 9)[9]) for ln in out.splitlines() if _gen(ln) and "\\p1" not in ln]
    check("字幕稿正文是标记、图例在 [Script Info]；阶段 4 换成值、空的连同落单的逗号删掉；还原逐字节相同",
          "[`0:荧]，你好" in src and "FlowOCR Placeholder 1: {X} 匹配器没给值" in src
          and gen == ["荧，你好", "走吧", "嗯，荧。"] and ts.fills == {("{NICKNAME}", "荧"): 2, ("{X}", ""): 1}
          and back == src, (gen, ts.fills))


def t_game_style() -> None:
    """剧本的行内样式（`flowocr.richtext`）：规范写法、投回纯文字的行、阶段 3 写成 ASS / SRT 标签、阶段 4 的字色。"""
    print("剧本样式")
    import re
    from dataclasses import replace

    import numpy as np

    from flowocr import placeholders as PH
    from flowocr import richtext as RT
    from flowocr.output import export
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS
    from flowocr.typeset import platecolor as PC
    from unittest.mock import patch

    got = [RT.from_unity(x) for x in ("<b>x<i>y</b>z</i>", "a<color=#yellow>b</color>c", "<color=cyan>a</color>",
                                       "<color=#00e1fff>a</color>", "多余</b>闭<i>没闭合", "<b></b>空")]
    check("规范写法：交叉的拆开重开、认不出的颜色只留字、Unity 颜色名和七位笔误认得、配不上对的删掉、没闭合的补上、空的一对去掉",
          got == ["<b>x<i>y</i></b><i>z</i>", "abc", "<color=#00ffff>a</color>", "<color=#00e1ff>a</color>", "多余闭<i>没闭合</i>", "空"], got)
    check("投回纯文字：非空白的字逐个对上，开标签贴后一个字、闭标签贴前一个字，\\N 当空白；字对不上是 None",
          RT.project("<b>ab</b> c<i>d\ne</i>", "ab\\Ncd e") == "<b>ab</b>\\Nc<i>d e</i>" and RT.project("<b>ab</b>", "ax") is None)
    check("投回：存进产物的那份本身带 \\N（剧本条内换行），按行投、并成一行投都对得上，行的布局按目标",
          RT.project("<color=#ffcc00>第一行</color>\\N第二行", "第一行\n第二行") == "<color=#ffcc00>第一行</color>\n第二行"
          and RT.project("<color=#ffcc00>第一行</color>\\N第二行", "第一行第二行") == "<color=#ffcc00>第一行</color>第二行")
    got = [RT.from_unity(x) for x in ("a<b> </b>c", "a<color=#FFB78C>\r\n</color>b")]
    check("只包着空白的一对去掉（绝区零逐字上色的换行）：不存成先闭后开、样式不漏到后面、写 ASS 不崩",
          got == ["a c", "a\r\nb"] and RT.to_ass("a</color>b", export.ass_text) == "ab"
          and RT.project("<b>x</b><i> </i>y", "x y") == "<b>x</b> y", got)
    got = RT.to_ass("<color=#dbc291>金<b>粗</b></color>白\n<i>斜</i>{x}", export.ass_text)
    check("ASS：#rrggbb 写成 \\1c&HBBGGRR&，闭标签回到外层（最外层是空的 \\1c）、只写变了的几项；正文的花括号照旧转义",
          got == "{\\1c&H91C2DB&}金{\\b1}粗{\\1c\\b0}白\\N{\\i1}斜{\\i0}(x)", got)

    it = {"layer": "choice", "start_us": 0, "end_us": 1, "rows": [[0, 0, 10, 10]], "events": [],
          "cn": "{NICKNAME}，你好呀", "cn_rich": "{NICKNAME}，<b>你好</b>呀"}
    on = SC._project_one(it, {"events": []}, "cn", set(), {}, PH.Marks({"{NICKNAME}": {"value": "荧"}}, "cn"), True)
    mk = PH.Marks({"{NICKNAME}": {"value": "荧"}}, "cn")
    off = SC._project_one(it, {"events": []}, "cn", set(), {}, mk, False)
    check("阶段 3 取文本：style=on 记带样式的原句（占位已标），行照旧是纯文字；off 没有样式；占位只数一次",
          on.styled == "[`0:荧]，<b>你好</b>呀" and on.lines == ["[`0:荧]，你好呀"] and off.styled is None
          and off.lines == on.lines and dict(mk.n) == {0: 1}, (on, off))
    body2 = dict(it, layer="body", rows=[[0, 0, 100, 10], [0, 20, 100, 30]], cn="第一行\\N第二行", cn_rich="<color=#ffcc00>第一行</color>\\N第二行")
    two = SC._project_one(body2, {"events": []}, "cn", set(), {}, PH.Marks(), True)
    check("阶段 3：带条内换行的剧本行，重分成两行后样式投得上（不悄悄退回纯文字）",
          two.lines == ["第一行", "第二行"] and SC.styled_lines(two, two.lines) == ["<color=#ffcc00>第一行</color>", "第二行"],
          (two.lines, SC.styled_lines(two, two.lines)))

    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    rows = [[700, 900, 1220, 940], [700, 950, 1220, 990]]
    items = [SC.Item(0, 1_000_000, rows, ["金色的话", "第二行"], "choice", region=0, translated=True, layer="choice",
                     source="金色的话第二行", styled="<color=#dbc291>金色的<b>话第</b></color>二行"),
             SC.Item(2_000_000, 3_000_000, rows[:1], ["没有样式"], "choice", region=0, translated=True, layer="choice")]
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        p = Path(td) / "p.script.ass"
        n, _w = SC.export_script(p, items, doc)
        src = p.read_text(encoding="utf-8")
        d = AF.loads(src)
        TS.Typesetter(replace(TS.LOOKS["dev"], plate_color="off")).run(d)
        out = d.dumps()
    body = [ln for ln in src.splitlines() if ln.startswith("Dialogue:")]
    check("字幕稿：样式按重分过的行投回去、跨行的标签在下一行照样生效；没样式的照旧纯文字；计数",
          "{\\1c&H91C2DB&}金色的{\\b1}话\\N第{\\1c\\b0}二行" in body[0]
          and body[1].endswith("}没有样式") and n["styled"] == 1, body)
    check("SRT 是基础输出：带样式的条目照样出纯文字", SC.srt_text(items[0]) == ["金色的话第二行"], SC.srt_text(items[0]))
    gen = [ln for ln in out.splitlines() if _gen(ln) and "\\p1" not in ln and "金色" in ln]
    check("阶段 4：剧本的字色标签照画；dev 给整行定了字色时，闭标签（空的 \\1c）回到这一行的字色，不回样式的白",
          gen and all("\\1c&H91C2DB&" in ln and not re.search(r"\\1c(?=[\\}])", ln.split("}", 1)[1]) for ln in gen), gen)

    light, dark = np.array([90.0, 0.0, 0.0]), np.array([20.0, 0.0, 0.0])
    t = "{\\an5}金{\\1c&H91C2DB&}色{\\1c}字{\\1c&H00FF00&}人"
    got_l, got_d = PC.recolor_text(t, light), PC.recolor_text(t, dark)
    check("底板取色：行内有值的颜色（剧本的、人写的）原样不动；闭标签（空的 \\1c）回到这一行的深 / 白字",
          all("\\1c&H91C2DB&" in g and "\\1c&H00FF00&" in g for g in (got_l, got_d))
          and "{\\1c&H1A1A1A&}字" in got_l and "{\\1c&HFFFFFF&}字" in got_d, (got_l, got_d))

    legend = {0: "{NICKNAME}"}
    got = [PH.apply(x, legend)[0] for x in ("{\\an5}{\\1c&H91C2DB&}[`0:]{\\1c}，你好", "{\\an5}{\\1c&H91C2DB&}[`0:荧]{\\1c}，你好",
                                            "{\\an5}[`0:]{\\1c&H91C2DB&}，你好{\\1c}")]
    check("空占位被剧本样式整段包着：那一对 tag 块一起去掉、落单的逗号照收拾；有值的照留；只认只开 / 只关样式的块，"
          "行首定位块不碰（占位后面紧接着开样式的，逗号隔着 tag 块收拾不到，已知限度）",
          got == ["{\\an5}你好", "{\\an5}{\\1c&H91C2DB&}荧{\\1c}，你好", "{\\an5}{\\1c&H91C2DB&}，你好{\\1c}"], got)


def t_game_ruby() -> None:
    """剧本的 Ruby（第一期：存、写标记，阶段 4 不画）：规范写法、投回、只剥一种、写成注释块、重分行不拆、阶段 4 原样带到最终 ASS。"""
    print("剧本 Ruby")
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr import placeholders as PH
    from flowocr import richtext as RT
    from flowocr.output import export
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS

    got = [RT.from_unity(x) for x in ('<ruby="a">x<ruby=b>y</ruby>z</ruby>', "<b>x<ruby=R>y</b>z</ruby>", "<ruby=R>a<b>b</ruby>c</b>",
                                       '<ruby="">x</ruby>', "<ruby=a> </ruby>", "<ruby=a>没闭合", "多余</ruby>", "<ruby=' a\n b '>x</ruby>")]
    check("规范写法·Ruby：嵌套的里层丢掉、和样式交叉时拆样式不拆 Ruby、读音空的 / 正文是空白的不要、没闭合的补上、落单的闭标签删掉、读音的空白并成一个",
          got == ["<ruby=a>xyz</ruby>", "<b>x</b><ruby=R><b>y</b>z</ruby>", "<ruby=R>a<b>b</b></ruby><b>c</b>", "x", " ",
                  "<ruby=a>没闭合</ruby>", "多余", "<ruby=a b>x</ruby>"], got)
    t = "<b>粗</b><ruby={TEXTJOIN#1}>正文</ruby>后"
    check("plain 连读音删掉；select 只剥一种；Ruby 的正文在纯文字里的范围",
          RT.plain(t) == "粗正文后" and RT.select(t, style=False) == "粗<ruby={TEXTJOIN#1}>正文</ruby>后"
          and RT.select(t, ruby=False) == "<b>粗</b>正文后" and RT.select(t, False, False) == RT.plain(t)
          and RT.ruby_spans(t) == [(1, 3)], (RT.select(t, style=False), RT.ruby_spans(t)))
    check("投回纯文字：Ruby 和别的标签一样贴着字；只包着空白的一对不要",
          RT.project("<ruby=かんじ>漢字</ruby>です", "漢字\nです") == "<ruby=かんじ>漢字</ruby>\nです"
          and RT.project("a<ruby=x>b</ruby>c", "a b c") == "a <ruby=x>b</ruby> c"
          and RT.project("a<ruby=x> </ruby>b", "a b") == "a b")
    got = [RT.to_ass(x, export.ass_text) for x in ("<b>粗<ruby=x>体</ruby></b>后", "<ruby=x><b>体</b></ruby>后",
                                                    "<ruby=a{b}\\c>字</ruby>", "<color=#dbc291>金<ruby=き>金</ruby></color>")]
    check("ASS：Ruby 写成单独的注释块 {ruby:读音} … {/ruby}，就在原位、不并进样式块（样式块在它前面先写出来）；读音里的花括号、反斜杠换成全角",
          got == ["{\\b1}粗{ruby:x}体{/ruby}{\\b0}后", "{ruby:x}{\\b1}体{/ruby}{\\b0}后", "{ruby:a｛b｝＼c}字{/ruby}",
                  "{\\1c&H91C2DB&}金{ruby:き}金{/ruby}"]
          and not any(re.search(r"\{[^{}]*\\[^{}]*ruby|\{ruby:[^{}]*\\", g) for g in got), got)

    plain_cut = SC.wrap_lines("一二三四五六", 3)
    kept = SC.wrap_lines("一二三四五六", 3, "一二<ruby=x>三四</ruby>五六")
    brk = SC.wrap_lines("一二三\\N四五六", None, "一二<ruby=x>三\\N四</ruby>五六")
    check("折行：Ruby 的正文当一个字、行界只落在它前后；它里面的剧本换行去掉；没给带标签的那份照旧",
          plain_cut == ["一二三", "四五六"] and kept == ["一二", "三四五", "六"] and brk == ["一二三四五六"], (plain_cut, kept, brk))
    it = {"layer": "body", "start_us": 0, "end_us": 1, "rows": [[0, 0, 100, 10], [0, 20, 100, 30]], "events": [],
          "block": [[0, 0, 100, 10], [0, 20, 100, 30]], "block_src": ["ocr", "ocr"],
          "cn": "一二三四五六", "cn_rich": "<b>一二</b><ruby={NICKNAME}>三四</ruby>五六"}
    tbox = {"-1": {"chars": 3}}                       # 没有事件的条目区域号是 −1
    mk = PH.Marks({"{NICKNAME}": {"value": "荧"}}, "cn")
    both = SC._project_one(it, {"events": []}, "cn", set(), {}, mk, True, True, tbox)
    check("阶段 3：行（纯文字）和投回的带标签的行一致，Ruby 整个在一行里；读音里的占位照样标",
          both.lines == ["一二", "三四五", "六"] and SC.styled_lines(both, both.lines) == ["<b>一二</b>", "<ruby=[`0:荧]>三四</ruby>五", "六"]
          and dict(mk.n) == {0: 1}, (both.lines, SC.styled_lines(both, both.lines)))
    mk = PH.Marks({"{NICKNAME}": {"value": "荧"}}, "cn")
    r_only = SC._project_one(it, {"events": []}, "cn", set(), {}, PH.Marks(), False, True, tbox)
    s_only = SC._project_one(it, {"events": []}, "cn", set(), {}, mk, True, False, tbox)
    none = SC._project_one(it, {"events": []}, "cn", set(), {}, PH.Marks(), False, False, tbox)
    check("阶段 3：style=off ruby=on 只留 Ruby，反过来只留样式（读音里的占位不标、不进图例），两个都关没有标签；纯文字的行都一样",
          r_only.styled == "一二<ruby=[`0:]>三四</ruby>五六" and s_only.styled == "<b>一二</b>三四五六" and none.styled is None
          and mk.ids == {} and r_only.lines == both.lines and none.lines == plain_cut, (r_only.styled, s_only.styled, mk.ids))
    lit = SC._project_one({**it, "cn": "按<b>键", "cn_rich": None}, {"events": []}, "cn", set(), {}, PH.Marks(), True, True)
    check("阶段 3：没有带样式那份时纯文字照原样，字面的 <b> 是字、不当标签", lit.styled is None and lit.lines[0] + "".join(lit.lines[1:]) == "按<b>键",
          (lit.styled, lit.lines))
    try:
        SC.build_items({"schema": "x"}, {"ruby": "yes"})
        bad = False
    except ValueError as e:
        bad = "ruby" in str(e)
    check("ruby 选项只认 on / off；叠加预设把它交给阶段 3",
          bad and SC.RUBY_MODES == ("on", "off") and "ruby" in __import__("flowocr.output.presets._overlay", fromlist=["x"]).STAGE3)

    toks = [[("tags", "ruby:x"), ("ch", "a", None), ("tags", "/ruby"), ("tags", "\\1c&H0000FF&")], [("ch", "b", None)]]
    rows, plain, lead, _k = TS.text_rows("{\\an5\\pos(1,2)}{ruby:x}漢{/ruby}字")
    rows2, _p, lead2, _k = TS.text_rows("{ruby:x}漢{/ruby}字")
    check("阶段 4：Ruby 标记块是行内块（在正文开头也不当行首块）、不是状态（逐行摆时不补到下一行开头）",
          TS.carry_rows(toks)[1] == [("tags", "\\1c&H0000FF&"), ("ch", "b", None)]
          and rows[0][0] == ("tags", "ruby:x") and lead == "" and plain == ["漢字"]
          and rows2[0][0] == ("tags", "ruby:x") and lead2 == "", (rows, lead, rows2, lead2))
    legend = {0: "{NICKNAME}"}
    got = [PH.apply(x, legend)[0] for x in ("{\\an5}{ruby:[`0:]}漢字{/ruby}です", "{\\an5}{ruby:[`0:荧]}漢字{/ruby}",
                                            "{ruby:[`0:]、三月七}失散{/ruby}", "{\\an5}{\\1c&H91C2DB&}{ruby:x}[`0:]{/ruby}{\\1c}，你好",
                                            "{\\an5}[`0:]，{ruby:x}漢{/ruby}字", "嗯，[`0:]，{ruby:x}走{/ruby}吧")]
    check("阶段 4 换占位：读音里的标记照换；读音换空了 Ruby 标记去掉、正文留着；正文删空的连同包着它的样式块去掉、标点照收拾；紧挨着 Ruby 标记的空占位照收拾标点",
          got == ["{\\an5}漢字です", "{\\an5}{ruby:荧}漢字{/ruby}", "{ruby:三月七}失散{/ruby}", "{\\an5}你好",
                  "{\\an5}{ruby:x}漢{/ruby}字", "嗯，{ruby:x}走{/ruby}吧"], got)

    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    rows = [[700, 900, 1220, 940], [700, 950, 1220, 990]]
    styled = "<color=#dbc291>金色<ruby=きん>的话</ruby></color>\n<ruby=に>第二</ruby>行"
    mk_item = lambda st: SC.Item(0, 1_000_000, rows, ["金色的话", "第二行"], "line", region=0, translated=True, layer="body",  # noqa: E731
                                 source="金色的话第二行", styled=st, events=[])

    def run(st: str | None) -> tuple[str, list[str], dict]:
        with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
            p = Path(td) / "p.script.ass"
            n, _w = SC.export_script(p, [mk_item(st)], doc)
            src = p.read_text(encoding="utf-8")
            d = AF.loads(src)
            TS.Typesetter(replace(TS.LOOKS["dev"], plate_color="off")).run(d)
        return src, [ln for ln in d.dumps().splitlines() if _gen(ln) and "\\p1" not in ln], n
    src, gen, n = run(styled)
    _s, ref, n0 = run(RT.select(styled, ruby=False))
    body = [ln for ln in src.splitlines() if ln.startswith("Dialogue:")][0]
    texts = [ln for ln in gen if "金" in ln or "第二" in ln]
    check("字幕稿 + 阶段 4：Ruby 标记写进字幕稿；最终 ASS 的正文行里没有标记、和不带 Ruby 的那次逐字相同（标记没补到下一行开头）；计数分开",
          "金色{ruby:きん}的话{/ruby}" in body and len(texts) == 2 and not any("ruby" in ln for ln in gen)
          and texts == [ln for ln in ref if "金" in ln or "第二" in ln]
          and n["ruby"] == 2 and n["styled"] == 1 and n0["ruby"] == 0, (body, texts, n))


@fixed_pad
def t_game_ruby_draw() -> None:
    """剧本的 Ruby（第二期：阶段 4 画）：读音画在正文那几个字的墨迹中心上方、字号按行缩放 / 缩到放得下 / 有下限 / 推进画面；
    整块画的按行等分，`\\move` 和阅读面板不画；底板并进读音（静态、跟着字长）；打字机、`dim`、按轨迹分段跟着正文；
    字色跟着正文（`dev` 的黄字、底板取色）；正文里不再有标记；没有 Ruby 的行和不带 Ruby 的那次逐字节相同。"""
    print("剧本 Ruby：阶段 4 画")
    import subprocess
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr import richtext as RT
    from flowocr.output import export, layout
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS
    from flowocr.typeset import ruby as RB

    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    rows = [[700, 900, 1220, 940], [700, 950, 1220, 990]]
    styled = "<color=#dbc291>金色<ruby=きん>的话</ruby></color>\n<ruby=に>第二</ruby>行"
    pad, gap = FIXED_PAD, RB.RUBY_GAP

    def item(st, rows=rows, lines=("金色的话", "第二行"), region=0, **kw):
        return SC.Item(0, 1_000_000, rows, list(lines), "line", region=region, translated=True, layer="body",
                       source="".join(lines), styled=st, events=[], **kw)

    def draft(items) -> str:
        with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
            p = Path(td) / "p.script.ass"
            SC.export_script(p, items, doc)
            return p.read_text(encoding="utf-8")

    def run(text, look="dev", video=None, **kw):
        ts = TS.Typesetter(replace(TS.LOOKS[look], **{"plate_color": "off", **kw}), video=video)
        d = AF.loads(text)
        with patch.object(export, "ink_widths", fake_widths):
            ts.run(d)
        return [ln for ln in d.dumps().splitlines() if _gen(ln)], ts

    def body(ln):
        return ln.split(",", 9)[9]

    def at(ln):                                        # \pos 或 \move 的起点
        m = re.search(r"\\(?:pos|move)\(([-\d.]+),([-\d.]+)", ln)
        return float(m[1]), float(m[2])

    def fs(ln):
        return int(re.search(r"\\fs(\d+)", ln)[1])

    def split(gen):                                    # 底板、正文、读音（\an2）；区域号是 \an9
        return ([ln for ln in gen if "\\p1" in ln], [ln for ln in gen if "\\p1" not in ln and "\\an2" not in ln and "\\an9" not in ln],
                [ln for ln in gen if "\\an2" in ln])

    def rect(ln):
        (x0, y0), m = at(ln), re.search(r"m 0 0 l ([\d.]+) 0 [\d.]+ ([\d.]+)", ln)
        return [x0, y0, x0 + float(m[1]), y0 + float(m[2])]

    def ruby_rect(ln, n):                              # 读音 n 个字（fake 字宽：每字 1 个字号）
        (x, y), s = at(ln), fs(ln)
        return [x - n * s / 2, y - s, x + n * s / 2, y]

    def near(a, b, tol=1.0):
        return abs(a - b) <= tol

    # ---- 按原框逐行摆 ----
    text = draft([item(styled)])
    gen, ts = run(text)
    plates, texts, rub = split(gen)
    (x0, y0), (x1, y1), sz = at(texts[0]), at(texts[1]), fs(texts[0])
    gh = sz / export.h_ratio(export.FONT_CN)
    want0 = (x0 - 4 * sz / 2 + 4 * sz - 2 * sz / 2, y0 - gh / 2 - gap * sz)        # 金色[的话]：行左沿 + 宽(前缀+正文) − 宽(正文) / 2
    want1 = (x1 - 3 * sz / 2 + 2 * sz - 2 * sz / 2, y1 - gh / 2 - gap * sz)        # [第二]行
    check("逐行摆：每处 Ruby 一条 \\an2 的读音，横向在正文那几个字的中心、底边在这一行字形顶往上 RUBY_GAP 个字号，字号是这一行的一半；计数",
          len(rub) == 2 and all(near(a, b) for a, b in zip(at(rub[0]) + at(rub[1]), want0 + want1))
          and at(rub[0])[1] < y0 - gh / 2 and fs(rub[0]) == fs(rub[1]) == int(sz * RB.RUBY_SCALE)
          and body(rub[0]).endswith("きん") and body(rub[1]).endswith("に") and ts.counts.get("ruby") == 2,
          (rub, want0, want1))
    rs = "\\fs%d" % fs(rub[0])
    check("读音前面接正文开头处生效的样式块（剧本的字色、从上一行补过来的那块），块后再写一次读音的字号；正文里没有标记",
          "{\\1c&H91C2DB&%s}きん" % rs in body(rub[0]) and "{\\1c&H91C2DB&\\1c%s}に" % rs in body(rub[1])
          and not any("ruby" in ln for ln in gen), rub)
    gen_r, _ = run(text.replace("{ruby:きん}", "{\\r}{ruby:きん}").replace("{ruby:に}第二{/ruby}", "第二{/ruby}"))
    _p, _t, rub_r = split(gen_r)
    gen_i, _ = run(text.replace("{ruby:に}第二{/ruby}", "{ruby:に}{\\b1}第二{\\b0}{/ruby}"))
    rub_i = split(gen_i)[2]
    check("开在 Ruby 里、正文第一个字前的样式块（星铁 {RUBY_B#<color=…>…）也接到读音前",
          len(rub_i) == 2 and body(rub_i[1]).endswith("\\b1%s}に" % rs), rub_i)
    check("人写的 \\r 不把读音退回正文大小；落单的 {/ruby} 也从正文里去掉",
          len(rub_r) == 1 and fs(rub_r[0]) == fs(rub[0]) and body(rub_r[0]).endswith("\\r%s}きん" % rs)
          and not any("ruby" in ln for ln in gen_r), gen_r)
    r0, r1 = ruby_rect(rub[0], 2), ruby_rect(rub[1], 1)
    p0, p1 = rect(plates[0]), rect(plates[1])
    check("底板（rows）：这一行那块往上并进读音（外扩边距）；下一行的读音落在上一行那块里时上沿停在上一行的下沿，两块不叠",
          near(p0[1], r0[1] - pad) and p0[0] <= r0[0] - pad and p0[2] >= r0[2] + pad and near(p1[1], p0[3]), (p0, p1, r0, r1))
    gen_b, _ = run(text, plate="box")
    pb = rect(split(gen_b)[0][0])
    check("底板（box）：一整块并进全部读音", len(split(gen_b)[0]) == 1 and pb[1] <= r0[1] - pad + 1 and pb[0] <= r1[0] - pad, pb)

    other = item(None, rows=[[700, 600, 1220, 640]], lines=("没有注音",), region=1)
    with_r, _ = run(draft([item(styled), other]))
    no_r, _ = run(draft([item(RT.select(styled, ruby=False)), other]))
    check("没有 Ruby 的行和不带 Ruby 的那次逐字节相同；带 Ruby 的那条的正文行也相同（只多了读音、底板并进去）",
          [ln for ln in with_r if ",r1," in ln] == [ln for ln in no_r if ",r1," in ln]
          and split(with_r)[1] == split(no_r)[1] and not split(no_r)[2], (with_r, no_r))

    # ---- 缩字号、下限、推进画面 ----
    def one(st, rows1=([700, 950, 1220, 990],), lines1=("第二行",), **kw):
        gen, _ = run(draft([item(st, rows=[list(r) for r in rows1], lines=lines1, **kw)]))
        return split(gen)
    _p, (t_s,), (r_s,) = one("<ruby=一二三四五六七八>第二</ruby>行")
    _p, (t_f,), (r_f,) = one("<ruby=" + "注" * 20 + ">第二</ruby>行")
    s_s, s_f = fs(t_s), fs(t_f)
    check("读音比这一行正文宽：缩到放得下；到 RUBY_MIN_SCALE 还放不下就照下限画、仍以正文为中心（两边伸出去）",
          fs(r_s) == int(3 * s_s / 8) and fs(r_f) == int(RB.RUBY_MIN_SCALE * s_f)
          and near(at(r_f)[0], at(t_f)[0] - 3 * s_f / 2 + s_f) and 20 * fs(r_f) > 3 * s_f, (r_s, r_f))
    _p, (t_c,), (r_c,) = one("<ruby=很长很长的读音注释>一</ruby>二", rows1=([10, 950, 130, 990],), lines1=("一二",), align="left")
    check("读音超出画面：往里推到 EDGE_PAD", "\\an4" in t_c and near(at(r_c)[0], layout.EDGE_PAD + 9 * fs(r_c) / 2), (t_c, r_c))

    # ---- 整块画：single、人挪过的 \pos、\move、阅读面板 ----
    # 一个框本来装两行（tracks 那种：fit=src；正文译文不再整块画，按原文整块摆行）
    single = draft([item(styled, rows=[[700, 900, 1220, 990]])]).replace("fo:box=", "fo:cap=2;box=").replace(";fit=tr;", ";fit=src;")
    _p, (t_1,), r_1 = split(run(single)[0])
    (x, y), s1 = at(t_1), fs(t_1)
    g1 = s1 / export.h_ratio(export.FONT_CN)
    want = [(x - 2 * s1 + 3 * s1, y - s1 / 2 - g1 / 2 - gap * s1), (x - 1.5 * s1 + s1, y + s1 / 2 - g1 / 2 - gap * s1)]
    check("一个框画几行（single）：几行按锚点排（行距一个字号），各行按对齐算左沿",
          "\\N" in body(t_1) and len(r_1) == 2 and all(near(a, b) for p, w in zip(r_1, want) for a, b in zip(at(p), w)), (r_1, want))
    rw = {(export.FONT_CN, "二"): 1.0, (export.FONT_CN, "よみ"): 2.0}
    r_e = RB.place([RB.Ruby("よみ", "", "二", [], None, 1)], 500.0, 300.0, "middle", "center", 40, [None, 40.0], export.FONT_CN, rw, 1920)
    check("读音所在的行前面是空行（\\N二）：空行只占半行高（libass），读音按第二行的中心（锚点往下 1/4 个字号）摆",
          len(r_e) == 1 and near(r_e[0].y, 300 + 10 - 40 / export.h_ratio(export.FONT_CN) / 2 - gap * 40), r_e)
    pos0 = re.search(r"\\pos\(960,\d+\)", text)[0]           # 阶段 3 写的预览位置（行中心往上挪了 export.ink_dy × 字号）
    moved = text.replace(pos0, "\\pos(800,500)")
    gen_m, ts_m = run(moved)
    pm, (t_m,), r_m = split(gen_m)
    sm = fs(t_m)
    gm = sm / export.h_ratio(export.FONT_CN)
    check("人挪过 \\pos（整块画）：读音按人给的锚点算；底板还在原文框上、不并进读音",
          len(r_m) == 2 and near(at(r_m[0])[0], 800 - 2 * sm + 3 * sm) and near(at(r_m[0])[1], 500 - sm / 2 - gm / 2 - gap * sm)
          and pm == split(run(re.sub(r"\{ruby:[^{}]*\}|\{/ruby\}", "", moved))[0])[0],
          (r_m, pm))
    gen_v, ts_v = run(text.replace(pos0, "\\move(960,945,1000,945)"))
    check("整块画在 \\move 上：不画 Ruby、打提示，正文里的标记照样去掉",
          not split(gen_v)[2] and not ts_v.counts.get("ruby") and any("Ruby" in m for _, m in ts_v.notes)
          and not any("ruby" in ln for ln in gen_v), (gen_v, ts_v.notes))
    panel = draft([SC.Item(0, 3_000_000, [[200, 200, 800, 400]], ["第一段", "第二段"], "block", region=3, translated=True,
                           row_h=30, layer="panel")]).replace("第二段", "{ruby:x}第二{/ruby}段")
    gen_p, ts_p = run(panel)
    check("阅读面板：不画 Ruby（按纯文字重新折行），没有标记", "{ruby:x}" in panel and not split(gen_p)[2]
          and not ts_p.counts.get("ruby") and not any("ruby" in ln for ln in gen_p), gen_p)

    # ---- 打字机、底板跟着字长、dim、按轨迹分段 ----
    tw = text.replace("fo:box=", "fo:tw=1000;box=")      # 7 个字匀速：的 = 第 2 个（333 ms）、第 = 第 4 个（666 ms）
    gen_t, _ = run(tw, plate="text")
    pt, tt, rt = split(gen_t)
    check("打字机：读音在正文第一个字出现时整段出现",
          "\\t(333,334,\\alpha&H00&)}的" in body(tt[0]) and body(rt[0]).endswith("{\\alpha&HFF&\\t(333,334,\\alpha&H00&)}きん")
          and body(rt[1]).endswith("{\\alpha&HFF&\\t(666,667,\\alpha&H00&)}に"), rt)

    def clip(ln):
        return ln.split("\\1a&H80&")[1].split("}")[0]

    def reach(lines, t):                               # 这一行几块 clip 合起来在 t 时的（上沿, 右沿）
        got = [r for r in (_clip_at(clip(ln), t) for ln in lines) if r[2] > r[0]]
        return (min(r[1] for r in got), max(r[2] for r in got)) if got else (None, None)
    row0 = [ln for ln in pt if rect(ln) == rect(pt[0])]
    check("底板跟着字长（逐行）：读音出现时这一行的右沿一下长到读音的右沿，竖直本来就是并进读音的整块高",
          reach(row0, 332)[1] < r0[2] + pad - 1 and reach(row0, 334)[1] >= r0[2] + pad - 1
          and reach(row0, 334)[0] <= r0[1] - pad + 1, (reach(row0, 332), reach(row0, 334), r0))
    pbx = split(run(tw, plate="box")[0])[0]
    check("底板跟着字长（整块 bbox）：读音出现时上沿一下长到读音的上沿；全字后盖住全部读音",
          len(pbx) == 1 and _clip_at(clip(pbx[0]), 332)[1] > r0[1] - pad + 1 and _clip_at(clip(pbx[0]), 334)[1] <= r0[1] - pad + 1
          and _clip_at(clip(pbx[0]), 5000)[2] >= r0[2] + pad - 1, pbx)
    _p, td_, rd = split(run(tw, typewriter="dim")[0])
    dim = re.match(r"\{\\alpha&H80&\\t\(\d+,\d+,\\alpha&H00&\)\}", body(td_[0]).split("}", 1)[1])
    check("dim：读音跟着这一行半透明、全字后显出", dim and all(body(r).split("}", 1)[1].startswith(dim[0]) for r in rd), (td_, rd))
    path = ";path=0:700 900 1220 940|500000:700 900 1220 940|1000000:800 900 1320 940"
    _p, tm, rmv = split(run(tw.replace(";rows;", path + ";rows;"))[0])
    segs_t = [ln for ln in tm if "金" in ln]
    segs_r = [ln for ln in rmv if "きん" in ln]

    def coords(ln):
        return [float(v) for v in re.search(r"\\(?:pos|move)\(([^)]*)\)", ln)[1].split(",")[:4]]
    off = [[a - b for a, b in zip(coords(r)[:2] * 2, coords(t)[:2] * 2)] for r, t in zip(segs_r, segs_t)]
    check("按轨迹分段：读音和正文同样分段、同样平移（\\move），逐字时刻换成各段的相对时间（段前已出现的直接显出）",
          len(segs_r) == len(segs_t) == 2 and "\\move(" in segs_r[1] and off[0] == off[1]
          and [a - b for a, b in zip(coords(segs_r[1]), coords(segs_t[1]))] == off[1]
          and "\\alpha" not in body(segs_r[1]) and "\\t(166,167,\\alpha&H00&)}に" in body([ln for ln in rmv if "に" in ln][1]),
          (segs_r, segs_t))

    # ---- 字色：dev 的黄字、底板取色 ----
    ui_text = draft([item(styled, ui=True, main=False)])
    _p, _t, r_ui = split(run(ui_text)[0])
    check("dev：UI 黄字的行，读音的行首块带同样的字色", ",UI.fo-fx," in r_ui[0]
          and all(f"\\1c&H{TS.UI_COLOR}&" in ln.split("}")[0] for ln in r_ui), r_ui)
    with tempfile.TemporaryDirectory() as td:
        vid = Path(td) / "v.mkv"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0xE0E0E0:s=1920x1080:d=1:r=5",
                        "-c:v", "ffv1", "-pix_fmt", "bgr0", str(vid)], check=True)
        gen_c, _ = run(text, look="default", video=str(vid), plate_color="on")
    _p, tc, rc = split(gen_c)
    check("底板取色：浅底板上读音和正文一起改成深字",
          rc and tc and all(body(ln).startswith("{\\1c&H1A1A1A&") for ln in rc + tc), (tc, rc))


@fixed_pad
def t_line_breaks() -> None:
    """叠加译文照目标语言版分行（line-breaks 计划第 1 步的阶段 3 / 4）：`layout.place_rows` 按原文整块摆行（n = k 逐行、n ≠ k 三种对齐、出画面往里推）、
    共用锚轴只按真实的框；字号跟原文的一字宽（`layout.body_size`：往外画、超上限才缩、整条同一字号、有"一行几字"时先折不缩），选项、名牌照旧；
    n ≠ k 时底板盖住原文整块 ∪ 译文（静态、跟着字长）；`fo` 的新参数与缺省；阶段 3 的预览位置和字号与阶段 4 摆的逐行相同；旧匹配产物出叠加当场报错。"""
    print("叠加译文分行与摆行")
    import contextlib
    import io
    import re
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr import placeholders as PH
    from flowocr.artifacts import matchedio as MI
    from flowocr.artifacts import tracksio
    from flowocr.output import export
    from flowocr.output import layout as LY
    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS

    pd = FIXED_PAD
    W, H = 1920, 1080
    block3 = [[400, 850, 1000, 890], [400, 900, 900, 940], [400, 950, 800, 990]]     # 下沿 890 / 940 / 990：行距 50，行高 40

    # ---- 摆行函数 ----
    check("摆行：n = k 逐行原样；n ≠ k 按行距排、上 / 下 / 居中对齐原文整块（按下沿量），横向取原文几行合起来的范围",
          LY.place_rows(block3, 3) == block3
          and LY.place_rows(block3, 2, "top") == [[400, 850, 1000, 890], [400, 900, 1000, 940]]
          and LY.place_rows(block3, 2, "bottom") == [[400, 900, 1000, 940], [400, 950, 1000, 990]]
          and LY.place_rows(block3, 2, "center") == [[400, 875, 1000, 915], [400, 925, 1000, 965]]
          and LY.place_rows(block3, 4, "top")[3] == [400, 1000, 1000, 1040]
          and LY.place_rows(block3, 2, "top", 60)[1] == [400, 910, 1000, 950],
          [LY.place_rows(block3, 2, v) for v in LY.VALIGNS])
    ruby_top = [[400, 830, 1000, 890], [400, 900, 900, 940]]                           # 首行带 Ruby：上沿被撑高
    check("摆行：行距按下沿量（首行 Ruby 撑高上沿不带偏）；一行的整块行距取它的高；出画面整块往里推到离边 EDGE_PAD",
          LY.block_pitch(ruby_top) == 50 and LY.block_pitch([[0, 100, 10, 130]]) == 30
          and LY.place_rows(block3, 5, "top", H=H)[-1][3] == H - LY.EDGE_PAD
          and LY.place_rows([[400, 0, 1000, 30]], 2, "center", H=H)[0][1] == LY.EDGE_PAD
          and LY.place_rows([[400, 0, 1000, 30]], 2, "center")[0][1] == -15)
    wide_synth = [[300, 850, 1100, 890], [400, 900, 900, 940]]                          # 第 0 行是匹配器合成的、比真实的宽
    rows2 = LY.place_rows(wide_synth, 2)
    check("共用锚轴只按原文整块里真实的框（合成的不算）：左对齐取真实框的左沿、居中取最宽真实框的中心；没有合成行时照全部的框",
          LY.block_axes(rows2, wide_synth, {0}, [100, 100], "left", W) == [400, 400]
          and LY.block_axes(rows2, wide_synth, {0}, [100, 100], "center", W) == [650, 650]
          and LY.block_axes(rows2, wide_synth, set(), [100, 100], "center", W) == [700, 700]
          and LY.block_axes(rows2, wide_synth, {0}, [100, 3000], "left", W)[0] < 400)

    # ---- 字号与横向（fake 字宽：每字 1 个字号，`em_unit` = 1）----
    fw = fake_widths([("F", k) for k in LY.EM_KEYS] + [("F", "一二三四五\n一二")])
    r1 = [[400, 900, 700, 940]]
    check("正文字号：一个全角字宽 ≈ 原文的 em（行比原文框宽也不缩，往外画）；宽过文本框宽 bw 才缩、整条同一字号；没有 bw 以画面宽为上限；"
          "没有 em 退回 fit_line；缩字号不设 0.75 下限",
          LY.body_size(r1, ["一二三四五"], "F", fw, 40, None, W) == 40 and LY.body_size(r1, ["一二三四五"], "F", fw, 80, None, W) == 80
          and LY.body_size(r1, ["一二三四五", "一二"], "F", fw, 80, 300, W) == 60
          and LY.body_size(r1, ["一二三四五"], "F", fw, 500, None, W) == int((W - 4 * LY.EDGE_PAD) / 5)
          and LY.body_size(r1, ["一二三四五"], "F", fw, None, None, W) == LY.fit_line(r1, ["一二三四五"], "F", fw, True, W)
          and LY.body_size(r1, ["一二三四五"], "F", fw, 80, 100, W) == 20 < int(LY.OVERLAY_MIN_SCALE * 40 * export.h_ratio("F")))

    doc = {"size": [W, H], "frame_us": 500_000, "meta": {"src_fps": 30.0}}

    def ev(i, box, f=None):
        e = {"id": i, "box": box, "t_start": 0, "t_end": 6_000_000, "region": 0, "text": "x"}
        return {**e, "t_full_sampled": f} if f else e

    def body_item(region, lines, block=block3, synth=(), tb=None, align="left", f=None, rows=None):
        rows = rows if rows is not None else [r for i, r in enumerate(block) if i not in synth]
        return SC.Item(0, 6_000_000, rows, list(lines), "line", events=[ev(region, r, f) for r in rows], region=region,
                       align=align, translated=True, layer="body", block=[list(r) for r in block], synth=list(synth),
                       textbox=tb, source="".join(lines))

    def draft(items) -> str:
        with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
            p = Path(td) / "p.script.ass"
            SC.export_script(p, items, doc)
            return p.read_text(encoding="utf-8")

    def run(text, **kw):
        ts = TS.Typesetter(replace(TS.LOOKS["default"], **{"plate_color": "off", **kw}))
        d = AF.loads(text)
        with patch.object(export, "ink_widths", fake_widths):
            ts.run(d)
        return [ln for ln in d.dumps().splitlines() if _gen(ln)], ts

    def src_line(text, actor):
        return next(ln for ln in text.splitlines() if ln.startswith("Dialogue:") and ln.split(",")[4] == actor)

    def at(ln):
        m = re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", ln)
        return float(m[1]), float(m[2])

    def fs(ln):
        return int(re.search(r"\\fs(\d+)", ln)[1])

    def texts(gen, actor):
        return [ln for ln in gen if ln.split(",")[4] == actor and "\\p1" not in ln]

    def plates(gen, actor):
        out = []
        for ln in gen:
            if ln.split(",")[4] == actor and "\\p1" in ln:
                (x, y), m = at(ln), re.search(r"m 0 0 l ([\d.]+) 0 [\d.]+ ([\d.]+)", ln)
                clip = re.search(r"(\\clip\(.*?)\}m 0 0", ln)
                out.append(([x, y, x + float(m[1]), y + float(m[2])], clip[1] if clip else None))
        return out

    def covered(rect, rects) -> bool:                  # rect 的格点（四角往里 1 px、中线）都落在 rects 的并里
        xs, ys = (rect[0] + 1, (rect[0] + rect[2]) / 2, rect[2] - 1), (rect[1] + 1, (rect[1] + rect[3]) / 2, rect[3] - 1)
        return all(any(r[0] <= x <= r[2] and r[1] <= y <= r[3] for r in rects) for x in xs for y in ys)

    def overlap(rects) -> float:
        return max((max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
                    for i, a in enumerate(rects) for b in rects[i + 1:]), default=0)

    # ---- 横向：三种对齐往外画，底板跟着放宽；文本框宽封顶 ----
    one = [[600, 500, 800, 540]]
    tb = {"valign": "top", "em": 40.0}
    its = [body_item(r, ["一二三四五六七八"], one, tb=tb, align=a) for r, a in ((1, "left"), (2, "right"), (3, "center"))]
    its.append(body_item(4, ["一二三四五六七八", "一二"], one, tb={**tb, "box_w": 240.0}, align="left"))
    text = draft(its)
    gen, _ = run(text, typewriter="off")
    (lt,), (rt,), (ct,) = texts(gen, "r1"), texts(gen, "r2"), texts(gen, "r3")
    (lp, _), (rp, _), (cp, _) = plates(gen, "r1")[0], plates(gen, "r2")[0], plates(gen, "r3")[0]
    check("横向：译文比原文宽时顺对齐方向往外画（左对齐往右、右对齐往左、居中两边各一半），锚点不动，底板跟着放宽；字号 = em",
          [fs(x) for x in (lt, rt, ct)] == [40] * 3 and "\\an4" in lt and "\\an6" in rt and "\\an5" in ct
          and at(lt)[0] == 600 and at(rt)[0] == 800 and at(ct)[0] == 700
          and lp[0] == 600 - pd and lp[2] == 600 + 320 + pd and rp[2] == 800 + pd and rp[0] == 800 - 320 - pd
          and cp[0] == 700 - 160 - pd and cp[2] == 700 + 160 + pd, (lt, rt, ct, lp, rp, cp))
    capped = texts(gen, "r4")
    check("横向：最宽那行宽过文本框宽（bw）就整条缩到放得下（8 字 × 30 = 240），各行同一字号；fo 写了 em / bw",
          [fs(x) for x in capped] == [30, 30] and ";em=40;bw=240;" in src_line(text, "r4") and ";va=top;" in src_line(text, "r4"), capped)
    it_w = {"layer": "body", "start_us": 0, "end_us": 6_000_000, "rows": one, "events": [], "block": one, "block_src": ["ocr"],
            "cn": "一二三四五六七八九十"}
    wrapped = SC._project_one(it_w, {"events": []}, "cn", set(), {}, PH.Marks(), textbox={"-1": {"chars": 6, "em": 40.0, "box_w": 240.0}})
    w_gen, _ = run(draft([replace(wrapped, region=5)]), typewriter="off")
    check("有「一行几个全角字」时先折、不缩：十个字按 6 字一行折成两行，字号仍是 em",
          wrapped.lines == ["一二三四五六", "七八九十"] and [fs(x) for x in texts(w_gen, "r5")] == [40, 40], (wrapped.lines, w_gen))

    # 对齐：正文 / extra 用画像的 align，画像没有时退回区域的；选项不看画像
    it_a = {**it_w, "cn": "一二"}
    aligns = {-1: "left"}
    by_prof = SC._project_one(it_a, {"events": []}, "cn", set(), aligns, PH.Marks(), textbox={"-1": {"align": "right"}})
    no_prof = SC._project_one(it_a, {"events": []}, "cn", set(), aligns, PH.Marks(), textbox={"-1": {"em": 40.0}})
    ch_a = SC._project_one({**it_a, "layer": "choice"}, {"events": []}, "cn", set(), aligns, PH.Marks(), textbox={"-1": {"align": "right"}})
    check("对齐：正文按文本框画像的 align（匹配器打分判的），画像没有 align 退回区域的；选项照旧按区域的",
          (by_prof.align, no_prof.align, ch_a.align) == ("right", "left", "left"), (by_prof.align, no_prof.align, ch_a.align))

    # ---- 字号路径：选项、名牌照旧 ----
    nb = [[900, 500, 960, 540]]
    ch = SC.Item(0, 6_000_000, nb, ["选项文字很长"], "choice", region=6, translated=True, layer="choice")
    nm = SC.Item(0, 6_000_000, nb, ["名字很长很长"], "name", region=7, translated=True, layer="name")
    by_fit = LY.fit_line(nb, ["选项文字很长"], export.FONT_CN, fake_widths([(export.FONT_CN, "选项文字很长")]), True, W)
    c_text = draft([ch, nm])
    c_gen, _ = run(c_text, typewriter="off")
    check("字号路径：选项、名牌照旧 fit_line（框窄时保底 0.75 × 框高换算）、不写摆行参数；阶段 4 同一个字号",
          by_fit == int(LY.OVERLAY_MIN_SCALE * 40 * export.h_ratio(export.FONT_CN))
          and [fs(src_line(c_text, a)) for a in ("r6", "r7")] == [by_fit] * 2
          and [fs(x) for x in texts(c_gen, "r6") + texts(c_gen, "r7")] == [by_fit] * 2
          and not re.search(r";(va|em|pitch|bw|syn)=", src_line(c_text, "r6") + src_line(c_text, "r7")), (by_fit, c_gen))

    # ---- 阶段 3 的预览与阶段 4 逐框一致；fo 参数 ----
    cases = [(10, ["一", "二", "三"], (), None), (11, ["一行"], (), {"valign": "top"}), (12, ["一行"], (), {"valign": "bottom"}),
             (13, ["一", "二"], (), {"valign": "center"}), (14, ["一", "二", "三", "四", "五"], (), {"valign": "top", "pitch": 60}),
             (15, ["一二", "三"], (0,), {"valign": "top", "em": 30.0})]
    p_items = [body_item(r, ls, block3, sy, tb, align="center") for r, ls, sy, tb in cases]
    p_text = draft(p_items)
    p_gen, _ = run(p_text, typewriter="off")
    agree = []
    for it, (r, *_x) in zip(p_items, cases):
        sl = src_line(p_text, f"r{r}")
        vr = SC.view_rows(it, H)
        got = texts(p_gen, f"r{r}")
        dy = export.ink_dy(export.FONT_CN) * fs(sl)
        agree.append(len(got) == len(vr) and all(at(g) == (at(sl)[0], round((v[1] + v[3]) / 2 - dy)) for g, v in zip(got, vr))
                     and all(fs(g) == fs(sl) for g in got) and at(sl)[1] == round((vr[0][1] + vr[-1][3]) / 2 - dy))
    s15 = src_line(p_text, "r15")
    check("阶段 3 的预览位置和字号与阶段 4 逐行相同：n = k、n < k（上 / 下对齐）、n > k（居中、给了行距、出画面往上推）、带合成行",
          agree == [True] * len(cases), (agree, p_gen))
    check("fo：box 是原文整块（含合成的行）；va / pitch / em / syn 照画像写，没有的不写；新参数在 FO_PARAMS 里",
          {"va", "pitch", "em", "bw", "le", "syn"} <= TS.FO_PARAMS
          and "box=400 850 1000 890|400 900 900 940|400 950 800 990;va=top;em=30;syn=0;fit=tr;" in s15
          and ";pitch=60;" in src_line(p_text, "r14") and ";va=center;" in src_line(p_text, "r13")
          and not re.search(r";(pitch|em|bw|syn)=", src_line(p_text, "r10")), s15)
    l10, l11 = src_line(p_text, "r10"), src_line(p_text, "r11")
    bare_gen = run(p_text.replace(l10, l10.replace(";va=top", "")).replace(l11, l11.replace(";va=top", "")), typewriter="off")[0]
    check("fo 缺省：没有 va / pitch / em / bw / le / syn 时取 top、按 box 现算行距、fit_line、画面宽、按全角字换算、整块都是真实的框（和写明的一样）；va 写错了报错",
          TS.body_params({}) == {"va": "top", "pitch": None, "em": None, "bw": None, "le": None, "synth": set()}
          and [ln for ln in bare_gen if ln.split(",")[4] in ("r10", "r11")] == [ln for ln in p_gen if ln.split(",")[4] in ("r10", "r11")]
          and raises(lambda: run(p_text.replace(l10, l10.replace(";va=top", ";va=middle")), typewriter="off"), ValueError))
    hand = p_text.replace(l10, l10.replace("一\\N二\\N三", "一二三四"))
    h_gen = texts(run(hand, typewriter="off")[0], "r10")
    check("人在字幕稿里改了行数（三行并成一行）：照样按原文整块摆（上对齐，摆在第一行上）",
          len(h_gen) == 1 and at(h_gen[0])[1] == round(870 - export.ink_dy(export.FONT_CN) * fs(h_gen[0])), h_gen)   # 第一行中心 870、字往上挪

    # ---- 底板：n < k 盖住每个原文行（三种对齐；静态、跟着字长）----
    b_items = [body_item(20 + j, ["一二"], block3, (), {"valign": v}, align="center", f=2_000_000) for j, v in enumerate(LY.VALIGNS)]
    b_text = draft(b_items)
    want = [LY.padded(r, pd) for r in block3]
    res = []
    for mode in ("rows", "box"):
        for tw_mode in ("off", "on"):
            gen_b, _ = run(b_text, typewriter=tw_mode, plate=mode)
            for j in range(3):
                pl = plates(gen_b, f"r{20 + j}")
                rects = [p for p, _ in pl] if tw_mode == "off" else [_clip_at(c, 6000) for _, c in pl]
                statics = list({tuple(p) for p, _ in pl})
                res.append((mode, tw_mode, j, all(covered(r, rects) for r in want), overlap([list(s) for s in statics]) == 0))
    check("底板（n < k，上 / 下 / 居中对齐）：rows 和 box 方案的静态底板、跟着字长的底板全字后都盖住每个原文行；rows 的几块不互相叠",
          all(ok and (mode == "box" or no_ov) for mode, _t, _j, ok, no_ov in res), res)
    gen_t, _ = run(b_text, typewriter="off", plate="text")
    t_pl = plates(gen_t, "r20")
    gen_s, _ = run(b_text, typewriter="off", plate="src")
    check("底板 text 方案照定义只盖译文（一块）；src 方案逐行盖原文",
          len(t_pl) == 1 and t_pl[0][0][3] - t_pl[0][0][1] < 3 * 50
          and [p for p, _ in plates(gen_s, "r20")][0][:3] == want[0][:3] and len(plates(gen_s, "r20")) == 3, (t_pl, plates(gen_s, "r20")))

    # ---- 旧匹配产物：出叠加当场报错，SRT 照常 ----
    evs = [{"id": 0, "region": 0, "box": [400, 900, 900, 940], "t_start": 0, "t_end": 2_000_000, "text": "せりふ", "conf": 0.9, "n_obs": 4}]
    tdoc = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {"src_fps": 30.0}, "frame_us": 500_000, "size": [W, H],
            "provenance": {"main_track": "r00"}, "events": evs, "regions": [{"index": 0, "align": "left", "align_how": {"by": "none"}}],
            "tracks": [{"id": "r00", "kind": "region", "region": 0, "srt": "t-r00.srt", "ui_lines": [],
                        "cues": [{"id": "c0", "t_start": 0, "t_end": 2_000_000, "events": [0]}]}]})
    with tempfile.TemporaryDirectory() as td:
        tp = Path(td) / "t-tracks.json"
        tracksio.dump(tp, tdoc)
        b_it = {"layer": "body", "group": "dialogue", "fill": False, "key": "k0", "jp": "せりふ", "cn": "台词", "start_us": 0, "end_us": 2_000_000,
                "rows": [evs[0]["box"]], "events": [0], "claim": [0, -1], "echo": None, "echo_of": None}
        old = {"schema": MI.SCHEMA, "provenance": {"subs": str(tp)}, "stats": {}, "display": _disp(dialogue="always"),
               "cues": [{"start": 0.0, "end": 2.0, "ocr": "せりふ", "extra": [], "echo": None, "echo_of": None,
                         "ref": {"key": "k0", "jp": "せりふ", "cn": "台词", "group": "dialogue", "fill": False}}],
               "overlay": {"items": [b_it], "stats": {}, "fed": [0]}}
        no_block = {**old, "overlay": {**old["overlay"], "textbox": {}}}
        new = {**old, "overlay": {**old["overlay"], "textbox": {"0": {"valign": "bottom"}},
                                  "items": [{**b_it, "block": [[400, 850, 900, 890], evs[0]["box"]], "block_src": ["synth", "ocr"]}]}}
        msg = []
        for m in (old, no_block):
            try:
                SC.build_items(m, {"lang": "cn"})
            except ValueError as e:
                msg.append(str(e))
        got = SC.build_items(new, {"lang": "cn"})[0]
        with contextlib.redirect_stdout(io.StringIO()):
            srt_ok = not raises(lambda: SC.build_items(old, {"lang": "cn"}, align=False))
    check("旧匹配产物（没有 overlay.textbox、正文条目没有 block）出叠加当场报错、提示重跑匹配；SRT（align=False）照常；新产物带上整块和画像",
          len(msg) == 2 and all("重跑匹配" in x for x in msg) and srt_ok
          and got[0].block == [[400, 850, 900, 890], [400, 900, 900, 940]] and got[0].synth == [0]
          and got[0].textbox == {"valign": "bottom"}, (msg, got[0] if got else None))

    # ---- 英文（en-target 计划）：按输出语种判、不看内容；阶段 3 / 4 同一个字号；面板往返不粘词 ----
    tb30 = {"valign": "top", "em": 30.0}
    e_items = [replace(body_item(20, ["Hello there friend"], tb=tb30), le=0.6),
               replace(body_item(21, ["[`0:Aether]!"], tb=tb30), le=0.6),              # 阶段 4 换成值以后才是拉丁字为主
               body_item(22, ["Biadam！"], tb=tb30),                                     # 中文输出里的丘丘人语：照旧按全角字
               SC.Item(0, 3_000_000, [[200, 200, 400, 400]], ["alpha beta gamma delta epsilon zeta"], "block", region=23,
                       translated=True, row_h=20, layer="panel", le=LY.LATIN_EM_DEFAULT)]
    e_text = draft(e_items)
    e_gen, _ = run(e_text, typewriter="off")
    e_src = {a: src_line(e_text, a) for a in ("r20", "r21", "r22", "r23")}
    body = e_src["r23"].split("}", 1)[1]
    gen23 = "".join(texts(e_gen, "r23")[0].split("}", 1)[1].split("\\N"))
    check("英文：字号按输出语种换算（le 只写在英文条目上，拉丁字平均宽 = le × em：30 × 0.6 = 18），中文里拉丁字为主的台词照旧一个全角字 = em；"
          "带占位的英文行阶段 3 / 4 同一个字号；面板英文段在空格处断、阶段 4 拼回不粘词",
          [fs(e_src[a]) for a in ("r20", "r21", "r22")] == [18, 18, 30]
          and all(fs(g) == fs(e_src[a]) for a in ("r20", "r21", "r22") for g in texts(e_gen, a))
          and ";le=0.6;" in e_src["r20"] and ";le=" not in e_src["r22"] and ";le=0.55;" in e_src["r23"]
          and "\\N" in body and "".join(body.split("\\N")) == "alpha beta gamma delta epsilon zeta"
          and gen23 == "alpha beta gamma delta epsilon zeta",
          ({a: fs(e_src[a]) for a in e_src if a != "r23"}, body, gen23, e_gen))


def t_delivery_cases() -> None:
    """按交付行为验收的打分（dev_tools/delivery_cases.py）：只读 ASS 里画了什么、什么时候、画在哪。"""
    print("交付病例打分")
    import delivery_cases as DC
    with tempfile.TemporaryDirectory() as td:
        ass = Path(td) / "x.ass"
        ass.write_text("\n".join([
            "[Events]",
            "Dialogue: 0,0:00:01.00,0:00:05.00,Name,,0,0,0,,{\\an5\\pos(500,860)}名前",
            "Dialogue: 0,0:00:01.00,0:00:03.00,Body,,0,0,0,,{\\an5\\move(500,960,500,920,0,500)}一行目の台詞、",
            "Dialogue: 0,0:00:03.00,0:00:06.00,Body,,0,0,0,,{\\an5\\pos(500,920)}一行目の台詞、",
            "Dialogue: 0,0:00:01.00,0:00:06.00,Body,,0,0,0,,{\\an5\\pos(500,960)}二行目です。",
            "Dialogue: 0,0:00:06.00,0:00:09.00,Log,,0,0,0,,{\\an5\\pos(500,300)}一行目の台詞、",
            "Dialogue: 0,0:00:01.00,0:00:06.00,Body,,0,0,0,,{\\p1}m 0 0 l 10 0 10 10",
            "Dialogue: 0,0:00:01.00,0:00:06.00,UI,,0,0,0,,{\\an5\\pos(1500,100)}メニュー",
        ]), encoding="utf-8")
        evs = DC.parse_ass(ass)
        body = {"id": "b", "kind": "dialogue", "text": "一行目の台詞、二行目です。", "box": [300, 900, 700, 980],
                "t_on": 1.2, "t_off": 6.0}
        r = DC.judge(body, 2.0, evs)
        check("交付病例：框里相邻的名牌不拼进正文；按位置切开的同一行按整条链算时段（另一处同文本的回显不接）",
              r["verdict"] == "完整" and r["t"] == [1.0, 6.0] and r["on_ok"] and r["off_ok"], r)
        # 同一行接缝处从 \an4（锚点在行首）换成 \an5（行中）：锚点差半个行宽，照样是同一处（G3-d 的 zzz z6）；
        # 一句的两行各自成链时，时段取两行都在屏的那一段
        al = Path(td) / "align.ass"
        al.write_text("\n".join([
            "[Events]",
            "Dialogue: 0,0:00:01.50,0:00:06.00,Body,,0,0,0,,{\\an5\\fs40\\pos(396,910)}四行目、",
            "Dialogue: 0,0:00:01.00,0:00:03.00,Body,,0,0,0,,{\\an4\\fs40\\pos(300,960)}三行目です。",
            "Dialogue: 0,0:00:03.00,0:00:06.00,Body,,0,0,0,,{\\an5\\fs40\\pos(396,960)}三行目です。",
        ]), encoding="utf-8")
        two = DC.judge({"id": "a", "kind": "dialogue", "text": "四行目、三行目です。", "box": [250, 880, 600, 990]},
                       2.0, DC.parse_ass(al))
        check("交付病例：同一行换了对齐方式照样接成一条链；拆成几行时时段取整句都在屏的那一段",
              two["verdict"] == "完整" and two["t"] == [1.5, 6.0], two)
        moved = DC.judge({**body, "box": [300, 600, 700, 700]}, 2.0, evs)
        ui = {"id": "u", "kind": "ui", "text": "設定", "box": [1400, 80, 1600, 120]}
        bad, gone = DC.judge(ui, 2.0, evs), DC.judge({**ui, "box": [0, 0, 50, 50]}, 2.0, evs)
        check("交付病例：整句画在框外 = 位置错；框里画的对不上 = 残缺；什么都没画 = 缺",
              (moved["verdict"], bad["verdict"], gone["verdict"]) == ("位置错", "残缺", "缺"), (moved, bad, gone))
        # 坐标系：病例框是视频像素，锚点是 ASS 的 PlayRes 坐标；不同就换算，缺一个就报错（验收 peer 2026-10-06）
        half = Path(td) / "half.ass"
        half.write_text("[Script Info]\nPlayResX: 960\nPlayResY: 540\n\n[Events]\n"
                        "Dialogue: 0,0:00:01.00,0:00:05.00,Body,,0,0,0,,{\\an5\\pos(250,470)}一行目の台詞、二行目です。\n",
                        encoding="utf-8")
        case = {"size": [1920, 1080], "moments": [{"t": 2.0, "items": [{"id": "b", "kind": "dialogue",
                "text": "一行目の台詞、二行目です。", "box": [300, 900, 700, 980]}]}]}
        got = DC.score_case(case, half)
        try:
            DC.score_case({k: v for k, v in case.items() if k != "size"}, half)
            raised = False
        except ValueError:
            raised = True
        check("交付病例：ASS 的 PlayRes 和病例视频尺寸不同时锚点换算到视频像素；病例没写 size 就报错",
              got[0]["verdict"] == "完整" and raised, (got, raised))
        # 选项菜单（hsr2-choice 的形状）：三个按钮上下相邻，第三个折成两行、各画一条事件；删掉一个按钮要判成缺
        menu = ["[Events]",
                "Dialogue: 1,0:00:49.00,0:00:54.00,Body.fo-fx,r43,0,0,0,fo-fx,{\\an5\\pos(1469,575)\\fs41}ナイスアイデア！",
                "Dialogue: 1,0:00:49.00,0:00:54.00,Body.fo-fx,r26,0,0,0,fo-fx,{\\an5\\pos(1466,657)\\fs37}それでいけるの？",
                "Dialogue: 1,0:00:49.00,0:00:54.00,Body.fo-fx,r17,0,0,0,fo-fx,{\\an5\\pos(1467,730)\\fs35}虚照に聞いたとこ",
                "Dialogue: 1,0:00:49.00,0:00:54.00,Body.fo-fx,r17,0,0,0,fo-fx,{\\an5\\pos(1447,761)\\fs36}無駄だったね。"]
        opts = [{"id": "o1", "kind": "option", "text": "ナイスアイデア！", "box": [1354, 554, 1586, 598], "t_on": 48.8, "t_off": 53.8},
                {"id": "o2", "kind": "option", "text": "それでいけるの？", "box": [1358, 639, 1574, 676]},
                {"id": "o3", "kind": "option", "text": "虚照に聞いたとこ無駄だったね。", "box": [1358, 713, 1576, 781]}]
        mp = Path(td) / "menu.ass"
        mp.write_text("\n".join(menu), encoding="utf-8")
        full = [DC.judge(o, 51.0, DC.parse_ass(mp)) for o in opts]
        mp.write_text("\n".join(menu[:1] + menu[2:]), encoding="utf-8")
        cut = [DC.judge(o, 51.0, DC.parse_ass(mp)) for o in opts]
        check("交付病例·选项：相邻按钮不拼进来、折成两行的按钮拼成整句、时段对；删掉一个按钮判成缺，别的不受影响",
              [r["verdict"] for r in full] == ["完整"] * 3 and full[0]["on_ok"] and full[0]["off_ok"]
              and [r["verdict"] for r in cut] == ["缺", "完整", "完整"], (full, cut))
        # alt：行尾被挡住时按看得见的标，匹配产物画剧本整句（hsr2-choice 的 c3）
        o3 = {**opts[2], "alt": ["虚照に聞いたところで、やっぱ無駄だったね。"]}
        mp.write_text("\n".join(menu[:3] + [
            "Dialogue: 1,0:00:49.00,0:00:54.00,Body.fo-fx,r17,0,0,0,fo-fx,{\\an5\\pos(1467,730)\\fs35}虚照に聞いたところで、",
            "Dialogue: 1,0:00:49.00,0:00:54.00,Body.fo-fx,r17,0,0,0,fo-fx,{\\an5\\pos(1447,761)\\fs36}やっぱ無駄だったね。"]),
            encoding="utf-8")
        whole, plain = DC.judge(o3, 51.0, DC.parse_ass(mp)), DC.judge(opts[2], 51.0, DC.parse_ass(mp))
        check("交付病例：alt 里的完整正文也算（只拿看得见的那截比是残缺）",
              whole["verdict"] == "完整" and plain["verdict"] == "残缺", (whole, plain))
        # 剔 UI 的 SRT 导出：没有位置，只量正文和时段；一条 cue 的几行逐行拼（双语主播字幕的英、中两行各是一项）
        srt = Path(td) / "x.srt"
        srt.write_text("1\n00:00:01,000 --> 00:00:03,000\n一行目の台詞、\n二行目です。\n\n"
                       "2\n00:00:03,000 --> 00:00:06,000\n一行目の台詞、\n二行目です。\n\n"
                       "3\n00:00:01,000 --> 00:00:06,000\nIt's not right!\n不是这样！\n\n"
                       "4\n00:00:08,000 --> 00:00:09,000\n<i>三行目の</i>\n", encoding="utf-8")
        case = {"size": [1920, 1080], "moments": [
            {"t": 2.0, "items": [{"id": "s", "kind": "dialogue", "text": "一行目の台詞、二行目です。", "box": [0, 0, 1, 1],
                                  "t_on": 1.0, "t_off": 6.0},
                                 {"id": "c", "kind": "caption", "text": "不是这样！", "box": [0, 0, 1, 1]},
                                 {"id": "n", "kind": "nameplate", "text": "名前", "box": [0, 0, 1, 1]}]},
            {"t": 8.5, "items": [{"id": "p", "kind": "dialogue", "text": "三行目の台詞です。", "box": [0, 0, 1, 1]}]}]}
        got = {r["id"]: r for r in DC.score_case(case, srt)}
        check("交付病例·SRT：不看框；首尾相接的同一句按整条链算时段；一条 cue 的几行逐行拼；拼不全 = 残缺、没有 = 缺",
              got["s"]["verdict"] == "完整" and got["s"]["t"] == [1.0, 6.0] and got["s"]["on_ok"] and got["s"]["off_ok"]
              and got["c"]["verdict"] == "完整" and got["p"]["verdict"] == "残缺" and got["n"]["verdict"] == "缺", got)
        # 解析边界：BOM、CRLF、`.` 作小数点、原文里的尖括号不当标签；只标 t_off（片段开头已在屏）；相似度低于 PART 判缺
        srt.write_bytes("\ufeff1\r\n00:00:01.000 --> 00:00:05.000\r\n<名前>の台詞です\r\n\r\n2\r\n00:00:01.000 --> 00:00:05.000\r\nまったく別の字\r\n"
                        .encode("utf-8"))
        case = {"moments": [{"t": 2.0, "items": [{"id": "b", "kind": "dialogue", "text": "<名前>の台詞です", "box": [0, 0, 1, 1],
                                                  "t_on": None, "t_off": 4.0},
                                                 {"id": "x", "kind": "dialogue", "text": "全然似ていない長い一文ですね", "box": [0, 0, 1, 1]}]}]}
        got = {r["id"]: r for r in DC.score_case(case, srt)}
        check("交付病例·SRT：BOM / CRLF / `.` 小数照读、原文的 `<名前>` 不当标签删；只标 t_off 的不判起点、终点差判出；相似度 < PART 判缺",
              got["b"]["verdict"] == "完整" and "on_ok" not in got["b"] and got["b"]["off_ok"] is False
              and got["x"]["verdict"] == "缺", got)


def t_evalset_compare() -> None:
    """结构化评测的两臂比较（dev_tools/evalset.py）：判定不变、数值变了的条目也要报出来。"""
    print("评测骨架·两臂比较")
    import evalset as ES
    k = ("delivery", "gi", "g3")
    A = {k: {"kind": "dialogue", "verdict": "完整", "metrics": {"sim": 1.0, "time_ok": 1}}}
    B = {k: {"kind": "dialogue", "verdict": "完整", "metrics": {"sim": 1.0, "time_ok": 0}}}
    mc = ES.metric_changes(A, B, [k])
    check("evalset compare：判定相同、time_ok 1 -> 0 也报出来（只比判定会读成不变）",
          mc == {"time_ok": [(k, 1, 0)]}, mc)

    # 外审 2026-12-06：没测到的计数不当 0；同键两条报错；build 不许透传改产物身份 / 不建轨的参数
    import json
    from collections import Counter
    R = {("events", "s", "t1/误报"): {"kind": "误报", "verdict": "计数", "count": True, "metrics": {"n": 2}},
         ("events", "s", "t2/误报"): {"kind": "误报", "verdict": "未测", "count": True, "metrics": {}}}
    got = ES.counts(R)[("events", "误报")]
    check("evalset 计数：没测到的时刻不加进合计、单独数出来",
          got[0] == Counter({"n": 2}) and got[1] == {("events", "s", "t1/误报")} and got[2] == 1, got)
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "dup.jsonl"
        row = json.dumps({"suite": "typewriter", "sample": "s", "item": "typewriter#0", "verdict": "配上"})
        p.write_text(row + "\n" + row + "\n", encoding="utf-8")
        try:
            ES.load(str(p))
            dup = False
        except SystemExit:
            dup = True
    check("evalset：同一个 (尺, 样本, 条目) 出现两次报错，不悄悄留后一条", dup)
    bad = []
    for extra in (["--tag", "x"], ["--outdir=y"], ["--out", "y"], ["--print-defaults"], ["-h"]):
        try:
            ES.check_extra(extra)
            bad.append(extra)
        except SystemExit:
            pass
    ES.check_extra(["--iou", "0.5", "--refine", "off"])
    check("evalset build：-- 之后拒掉 --tag / --outdir（含前缀缩写）/ --print-defaults / -h，放行普通建轨参数", not bad, bad)
    # 清单样本自带的 build 参数过同一道检查，在起子进程之前（第 2 轮）
    import argparse
    from unittest import mock
    with tempfile.TemporaryDirectory() as d:
        man = Path(d) / "m.json"
        man.write_text(json.dumps({"name": "x", "suite": "typewriter", "samples": [
            {"id": "s", "obs": "o.jsonl", "tag": "s", "tracks": str(Path(d) / "s-tracks.json"), "build": ["--tag", "y"]}]}),
            encoding="utf-8")
        ns = argparse.Namespace(manifest=str(man), arm="a", products="p", src=str(Path(d)))
        with mock.patch.object(ES.subprocess, "run") as run:
            try:
                ES.cmd_build(ns, [])
                stopped = False
            except SystemExit:
                stopped = True
    check("evalset build：清单样本的 build 里带 --tag 也拒掉，一个子进程都不起", stopped and not run.called, (stopped, run.called))


def t_events_eval() -> None:
    """事件级真值的打分器（dev_tools/events_eval.py）：外审 2026-12-06 各轮的最小反例。"""
    print("事件级打分器")
    import events_eval as EV

    def moment(items, ignore=()):
        return {"items": items, "ignore": list(ignore)}

    def item(i, text, box, **kw):
        return {"id": i, "kind": "ui", "text": text, "box": box, **kw}

    from itertools import permutations

    def verdicts(items, blk, alt=None):
        return {r["id"]: r["verdict"] for r in EV.score_moment(moment(items), blk, "c", alt or {})[0]}

    # ① 合框认领不随真值顺序漏条（第 1 轮：12345123 对 12345 + 123；第 2 轮：ABCABCDEF 对 AB / BC / CD，一步预看不够）
    blk = [{"box": [0, 0, 80, 10], "text": "12345123", "noise": False}]
    a, b = item("a", "123", [50, 0, 80, 10]), item("b", "12345", [0, 0, 50, 10])
    v = [verdicts(list(order), blk) for order in permutations([a, b])]
    check("事件级·认领：12345123 对 12345 + 123，两种真值顺序都两条完整", all(x == {"a": "完整", "b": "完整"} for x in v), v)
    blk = [{"box": [0, 0, 90, 10], "text": "ABCABCDEF", "noise": False}]
    three = [item("ab", "AB", [30, 0, 50, 10]), item("bc", "BC", [10, 0, 30, 10]), item("cd", "CD", [50, 0, 70, 10])]
    v = [verdicts(list(order), blk) for order in permutations(three)]
    check("事件级·认领：ABCABCDEF 对 AB / BC / CD，六种真值顺序都三条完整（取能同时认领的组合）",
          all(set(x.values()) == {"完整"} for x in v), v)
    # 候选位置重叠的也列（第 3 轮：XAAAA 里 XA 和末尾的 AAA；先挖掉再找会丢掉末尾那处）；同一种写法的位置不限前几处（AB 能用的是第 5 处）
    blk = [{"box": [0, 0, 50, 10], "text": "XAAAA", "noise": False}]
    pair = [item("xa", "XA", [0, 0, 20, 10]), item("aaa", "AAA", [20, 0, 50, 10])]
    res = [EV.score_moment(moment(list(order)), blk, "c", {}) for order in permutations(pair)]
    check("事件级·认领：XAAAA 对 XA + AAA，两种顺序都两条完整、不算近似",
          all({r["id"]: r["verdict"] for r in x[0]} == {"xa": "完整", "aaa": "完整"} and x[2] == 0 for x in res),
          [({r["id"]: r["verdict"] for r in x[0]}, x[2]) for x in res])
    blk = [{"box": [0, 0, 180, 10], "text": "XABYUABVWABZQABRAB", "noise": False}]
    five = [item("w1", "XABY", [0, 0, 40, 10]), item("w2", "UABV", [40, 0, 80, 10]), item("w3", "WABZ", [80, 0, 120, 10]),
            item("w4", "QABR", [120, 0, 160, 10]), item("ab", "AB", [160, 0, 180, 10])]
    v = [verdicts(order, blk) for order in (five, five[::-1])]
    check("事件级·认领：XABYUABVWABZQABRAB 里独立的 AB 用第 5 处，五条都完整", all(set(x.values()) == {"完整"} for x in v), v)
    # 逐个窗口列候选时，两头紧挨着的错字仍算进这一截（同 frag）：22:02 读成 22:01 不能只取 220 认领、把 1 甩成余字；
    # 紧挨着的字被别的条目认领了才可以不算（ABCDEFGHI 里 XEFGHI 的 D 归 ABCD）
    rows, bs, _ = EV.score_moment(moment([item("c", "22:02", [0, 0, 50, 10])]),
                                  [{"box": [0, 0, 50, 10], "text": "22:01", "noise": False}], "c", {})
    check("事件级·认领：22:02 读成 22:01 判残缺 0.75，不是认领 220 + 余字 1", rows[0]["verdict"] == "残缺" and rows[0]["sim"] == 0.75
          and bs[0]["status"] == "残读", (rows, bs))
    blk = [{"box": [0, 0, 90, 10], "text": "ABCDEFGHI", "noise": False}]
    xe = item("xe", "XEFGHI", [40, 0, 90, 10])
    v = [verdicts(list(order), blk) for order in permutations([item("ad", "ABCD", [0, 0, 40, 10]), xe])]
    alone = verdicts([xe], blk)
    check("事件级·认领：紧挨着的 D 归 ABCD 时 XEFGHI 认 EFGHI（完整），D 没人认领时要算进来（DEFGHI 0.83，残缺）",
          all(x == {"ad": "完整", "xe": "完整"} for x in v) and alone == {"xe": "残缺"}, (v, alone))
    keep = EV.PLACE_MAX
    try:
        EV.PLACE_MAX = 1
        n = EV.score_moment(moment(pair), [{"box": [0, 0, 50, 10], "text": "XAAAA", "noise": False}], "c", {})[2]
    finally:
        EV.PLACE_MAX = keep
    check("事件级·认领：候选被截断（PLACE_MAX = 1）就记近似，不报精确", n == 1, n)
    keep = EV.WINDOW_MAX
    try:
        EV.WINDOW_MAX = 1
        n = EV.score_moment(moment(pair), [{"box": [0, 0, 50, 10], "text": "XAAAA", "noise": False}], "c", {})[2]
    finally:
        EV.WINDOW_MAX = keep
    check("事件级·认领：试的窗口超过 WINDOW_MAX 就停、记近似", n >= 1, n)
    # 截断后一个候选也没剩，也要记近似（第 4 轮：ABCDEFGH 拆成 8 块、中间夹一块 AXXXXXXXX，块多于 8 只试连续的几块，都带着夹块，过不了门）
    blk, x = [], 0
    for tx in list("ABCD") + ["AXXXXXXXX"] + list("EFGH"):
        blk.append({"box": [x, 0, x + 10 * len(tx), 10], "text": tx, "noise": False})
        x += 10 * len(tx)
    n = EV.score_moment(moment([item("t", "ABCDEFGH", [0, 0, x, 10])]), blk, "c", {})[2]
    check("事件级·认领：块被截断后没有一个候选的条目也记近似（不当精确的残缺报）", n == 1, n)

    # ② 占位只免掉对到它上面的字：???ABCD 读成 ABCX，D -> X 照扣
    t = EV.certain({"text": "???ABCD", "unreadable": [0, 1, 2]})
    check("事件级·占位：???ABCD 对 ABCX 相似度 2×3/(4+4) = 0.75（不是 0.857）", abs(EV.frag(t, "ABCX")[0] - 0.75) < 1e-9,
          EV.frag(t, "ABCX"))
    t2 = EV.certain({"text": "??ms", "unreadable": [0, 1]})
    check("事件级·占位：??ms 读成 32ms 仍是 1.0（32 落在占位上）", EV.frag(t2, "32ms")[0] == 1.0, EV.frag(t2, "32ms"))

    # ③ ignore 按剩余那一截的位置判；重叠的 ignore 框只算一次
    blk = [{"box": [0, 0, 120, 10], "text": "ABCDEFGHIXYZ", "noise": False}]
    it = item("a", "ABCDEFGHI", [0, 0, 90, 10])
    rest_in = EV.score_moment(moment([it], [{"box": [90, 0, 120, 10]}]), blk, "c", {})[1][0]
    rest_out = EV.score_moment(moment([it], [{"box": [0, 0, 90, 10]}]), blk, "c", {})[1][0]
    check("事件级·余字：XYZ 整截在 ignore 里（只占块的 25%）不算余字；ignore 盖住块的 75% 但不在 XYZ 上，XYZ 照算",
          rest_in["status"] == "认领" and rest_out["status"] == "认领+余字" and rest_out["rest"] == "XYZ", (rest_in, rest_out))
    # 估计框只是按字数等分：块框把图标也框进去时，读错的键位（L3 读成 13）挨着 L3 的框、整截相似度 0.5，不记余字；
    # 远处只共一个字的 ZZ3ZZ 照记（第 2 轮）
    items = [item("k", "L3", [20, 0, 30, 10]), item("q", "ABCDEF", [30, 0, 90, 10])]
    bs = EV.score_moment(moment(items), [{"box": [0, 0, 100, 10], "text": "13ABCDEFZZ", "noise": False}], "c", {})[1][0]
    bs2 = EV.score_moment(moment(items), [{"box": [0, 0, 100, 10], "text": "13ABCDEFZZ3ZZ", "noise": False}], "c", {})[1][0]
    check("事件级·余字：读错的键位 13 算那处没认领上的 L3 的读数；远处的 ZZ3ZZ 只共一个 3，照记余字",
          bs["rest"] == "ZZ" and bs2["rest"] == "ZZ3ZZ", (bs, bs2))
    # 落在没认领上的条目框里的豁免只豁免框里的字（第 3 轮：L3 的框只盖六个 Z 里的两个）
    bs = EV.score_moment(moment([item("p", "ABC", [0, 0, 30, 10]), item("k", "L3", [50, 0, 70, 10])]),
                         [{"box": [0, 0, 90, 10], "text": "ABCZZZZZZ", "noise": False}], "c", {})[1][0]
    check("事件级·余字：ABCZZZZZZ、L3 的框只盖两个 Z，框外的四个 Z 照记余字", bs["rest"] == "ZZZZ", bs)
    lone = [{"box": [0, 0, 60, 10], "text": "QQ", "noise": False}]
    st = EV.score_moment(moment([], [{"box": [0, 0, 20, 10]}, {"box": [0, 0, 20, 10]}]), lone, "c", {})[1][0]["status"]
    check("事件级·ignore：两个相同的 ignore 框盖住块的 1/3，按并集算不到一半，记误报", st == "误报", st)
    # 跨行：ABCX / YDEF 认领 ABC、DEF 后，X 和 Y 各自整个在 ignore 里，不拼成一截用跨两行的外接框判（第 2 轮）
    blk = [{"box": [0, 0, 40, 20], "text": "ABCX\nYDEF", "noise": False}]
    two = [item("p", "ABC", [0, 0, 30, 10]), item("q", "DEF", [10, 10, 40, 20])]
    bs = EV.score_moment(moment(two, [{"box": [30, 0, 40, 10]}, {"box": [0, 10, 10, 20]}]), blk, "c", {})[1][0]
    check("事件级·余字：按行断开，行尾 X、下一行行首 Y 各自在 ignore 里就不算余字", bs["status"] == "认领" and not bs["rest"], bs)
    # 同一例走最终 ASS 的入口：`\N` 的行界要从 parse_ass 留到事件尺（第 3 轮）。字号 20、\an7 锚在左上：半角字宽 8、行高 20
    ass = ("[Script Info]\nPlayResX: 100\nPlayResY: 100\n\n[V4+ Styles]\n"
           "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
           "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
           "Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n\n"
           "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
           "Dialogue: 0,0:00:00.00,0:00:05.00,Default,,0,0,0,,{\\pos(0,0)\\an7}ABCX\\NYDEF\n")
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "x.ass"
        p.write_text(ass, encoding="utf-8")
        blk = EV.Product(p, [100, 100]).blocks(1.0)
    two = [item("p", "ABC", [0, 0, 24, 20]), item("q", "DEF", [8, 20, 32, 40])]
    rows, bs, _ = EV.score_moment(moment(two, [{"box": [24, 0, 32, 20]}, {"box": [0, 20, 8, 40]}]), blk, "c", {})
    check("事件级·余字：最终 ASS 的 ABCX\\NYDEF 走 parse_ass 入口，X、Y 各在 ignore 里不算余字",
          [r["verdict"] for r in rows] == ["完整", "完整"] and bs[0]["status"] == "认领" and not bs[0]["rest"], (blk, rows, bs))
    # 位置估不出、按整块判时，豁免了也要标出来（第 2 轮）
    blk = [{"box": [0, 0, 50, 10], "text": "ABCｶﾞ", "noise": False}]
    bs = EV.score_moment(moment([item("p", "ABC", [0, 0, 30, 10])], [{"box": [0, 0, 30, 10]}]), blk, "c", {})[1][0]
    check("事件级·余字：ABCｶﾞ 逐字归一和整句对不上，按整块判、因此豁免的也标 rest_whole", bs["rest_whole"] and not bs["rest"], bs)

    # ④ 收下的 alt 补出来的字读到了算认领，不留成余字；扩张只沿认领的那截连续往外，进冲突检查
    blk = [{"box": [0, 0, 70, 10], "text": "チャットXYZ", "noise": False}]
    it = item("a", "チ", [0, 0, 40, 10])
    rows, bs, _ = EV.score_moment(moment([it]), blk, "c", {"c/a": {"use": ["チャット"]}})
    check("事件级·alt：看得见 チ、收下补全 チャット，读到 チャットXYZ 时余字只剩 XYZ",
          rows[0]["verdict"] == "完整" and bs[0]["rest"] == "XYZ", (rows, bs))
    blk = [{"box": [0, 0, 70, 10], "text": "チャッXYZ", "noise": False}]
    bs = EV.score_moment(moment([it]), blk, "c", {"c/a": {"use": ["チャット"]}})[1]
    check("事件级·alt：补全整句不过门（チャッ 只读到一截）时，紧挨着的 ャッ 也不算余字（鸣潮 244.36）",
          bs[0]["rest"] == "XYZ", bs)
    blk = [{"box": [0, 0, 60, 10], "text": "ABZZIJ", "noise": False}]
    pair = [item("v", "AB", [0, 0, 20, 10]), item("ij", "IJ", [40, 0, 60, 10])]
    v = [verdicts(list(order), blk, {"c/v": {"use": ["ABXYIJ"]}}) for order in permutations(pair)]
    check("事件级·alt：补全 ABXYIJ 不隔着读错的 ZZ 吞掉相邻的 IJ，两种顺序 AB、IJ 都完整",
          all(x == {"v": "完整", "ij": "完整"} for x in v), v)
    # 扩张沿整句的对齐关系：看得见 ABCD、补全 ABXYCD，D 在补全里已是末字，读到 ABCDCD 时末尾的 CD 是余字（第 3 轮）
    rows, bs, _ = EV.score_moment(moment([item("v", "ABCD", [0, 0, 40, 10])]),
                                  [{"box": [0, 0, 60, 10], "text": "ABCDCD", "noise": False}], "c", {"c/v": {"use": ["ABXYCD"]}})
    check("事件级·alt：ABCD / 补全 ABXYCD / 读到 ABCDCD，末尾的 CD 记余字", rows[0]["verdict"] == "完整" and bs[0]["rest"] == "CD",
          (rows, bs))

    # 计数键：相邻时刻不撞（第 2 轮）
    check("事件级·计数键：14893.29 和 14893.30 的键不同", EV.moment_key(14893.29) != EV.moment_key(14893.30),
          (EV.moment_key(14893.29), EV.moment_key(14893.30)))


def t_timing_check() -> None:
    """时间疑点检测（时间疑点检测器计划）：同一句字的判定、五条规则命中 / 不命中、tracks 条目不触发 A2、B2 让给 A2、CLI 冒烟。"""
    print("时间疑点")
    import contextlib
    import io
    import json
    from dataclasses import replace

    from flowocr import textfold as TF
    from flowocr.artifacts import tracksio
    from flowocr.output import script as SC
    from flowocr.output import timing_check as TC

    S = 1_000_000
    check("同一句字：只差标点、全角半角、打字中途的前缀都算；一个字的前缀、别的字不算",
          TF.same_reading("裁判の後。", "裁判の後") and TF.same_reading("雪だ！ヒュー", "雪だ!ヒューヒュー!")
          and not TF.same_reading("裁", "裁判の後") and not TF.same_reading("カチーナ", "その継承者っていうのが"))

    def ev(i, box, t0, t1, text, flags=(), **kw):
        return {"id": i, "region": 0, "box": box, "t_start": int(t0 * S), "t_end": int(t1 * S), "text": text,
                "flags": list(flags), "conf": 0.9, "n_obs": 10, **kw}

    def tracks_doc(evs, cues):
        return with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {"src_fps": 30.0}, "frame_us": 500_000, "size": [1920, 1080],
                "provenance": {"main_track": "r00"}, "events": evs,
                "regions": [{"index": 0, "align": "left", "align_how": {"by": "stats"}}],
                "tracks": [{"id": "r00", "kind": "region", "region": 0, "srt": "a.srt", "ui_lines": [], "cues": cues}]})

    r1, r2, name_box, far = [100, 900, 700, 940], [100, 950, 600, 990], [100, 840, 300, 880], [1000, 900, 1500, 940]
    body = "その継承者っていうのが"

    def a2_on(variant_box):
        evs = [ev(0, name_box, 0, 30, "カチーナ"), ev(1, r1, 24, 30, body), ev(2, variant_box, 0, 24, body + "。")]
        doc = tracks_doc(evs, [{"id": "c0", "t_start": 0, "t_end": 30 * S, "events": [0, 1]},
                               {"id": "c1", "t_start": 0, "t_end": 24 * S, "events": [2]}])
        it = SC.Item(0, 30 * S, [r1], ["译文"], "line", events=[evs[1]], region=0, translated=True, layer="body", key="k1")
        return TC.rule_a2([it], doc, TC.Context(doc)), doc, evs
    sus, doc, evs = a2_on(far)
    check("A2：matched 正文条目的起点被同一条 cue 里的名牌定早，报出，定下它的是名牌、不同文；那一刻屏上没有同一句字",
          len(sus) == 1 and sus[0].evidence["setter"][0]["id"] == 0 and not sus[0].evidence["setter"][0]["same_reading"]
          and sus[0].evidence["same_on_screen"] == [], [s.evidence for s in sus])
    sus_v, *_ = a2_on(r1)
    check("A2：起点那一刻同一处已有同一句字（读数多一个句号、没收进成员）时照报，并列出那个事件（多半是成员没收全）",
          len(sus_v) == 1 and [x["id"] for x in sus_v[0].evidence["same_on_screen"]] == [2])
    near = SC.Item(24 * S - 500_300, 30 * S, [r1], ["译文"], "line", events=[evs[1]], region=0, translated=True, layer="body")
    check("A2：只早一个采样间隔（带几百微秒的抖动）的不报", TC.rule_a2([near], doc, TC.Context(doc)) == [])

    tdoc = tracks_doc([ev(0, name_box, 0, 30, "カチーナ", ["nameplate"]), ev(1, r1, 24, 30, body)],
                      [{"id": "c0", "t_start": 0, "t_end": 30 * S, "events": [0, 1]}])
    tracksio.validate(tdoc)
    titems = SC.tracks_items(tdoc, "main")
    check("A2：tracks 的条目按构造不触发（起点取成员最小值、cue 起点只从下面夹）",
          titems and not any(s.rule == "A2" for s in TC.check(titems, tdoc)), [(it.start_us, it.lines) for it in titems])

    def line(t0, t1, box, evs, **kw):
        return SC.Item(int(t0 * S), int(t1 * S), [box], ["x"], "line", events=evs, region=0, **kw)
    a = line(0, 10, r1, [ev(10, r1, 0, 10, "あいうえおか")])
    b = line(5, 15, r1, [ev(11, r1, 5, 15, "かきくけこさ")])
    c = line(5, 15, far, [ev(12, far, 5, 15, "さしすせそた")])
    d = line(9.5, 15, r1, [ev(13, r1, 9.5, 15, "たちつてとな")])
    na = line(0, 10, r1, [ev(14, r1, 0, 10, "リン")])
    nb = line(5, 15, r1, [ev(15, r1, 5, 15, "Uン")])
    ctx = TC.Context(doc)
    check("A1：同一处前后两条重叠超过容差报；横向不相交的、重叠不到 1.5 个采样间隔的不报",
          [s.rule for s in TC.rule_a1([a, b], doc, ctx)] == ["A1"] and TC.rule_a1([a, c], doc, ctx) == []
          and TC.rule_a1([a, d], doc, ctx) == [])
    short, longer = TC.rule_a1([na, nb], doc, ctx), TC.rule_a1([na, b], doc, ctx)
    check("A1：重叠的只是两边各一行短字（一直挂着的名字）照报、标出来；一边是长行的不标",
          [s.evidence["short_rows"] for s in short] == [True] and [s.evidence["short_rows"] for s in longer] == [False])

    first = ev(20, r1, 0, 30, "あいうえおかき", t_full_sampled=500_000)
    check("B1：第一行显出后隔 ≥ 1.5 s 才有下一行，报；隔 0.5 s 的不报",
          [s.rule for s in TC.rule_b1([line(0, 30, r1, [first, ev(21, r2, 3, 30, "くけこさしす")])], doc, ctx)] == ["B1"]
          and TC.rule_b1([line(0, 30, r1, [first, ev(21, r2, 1, 30, "くけこさしす")])], doc, ctx) == [])

    ten = "あいうえおかきくけこ"

    def tw_item(k, tw_s, dwell_s=2.0, lead_s=0.0):
        t0 = 20 * k
        e = ev(30 + k, r1, t0, t0 + tw_s + dwell_s, ten, t_full_sampled=int((t0 + tw_s) * S))
        return line(t0 - lead_s, t0 + tw_s + dwell_s, r1, [e])
    norm = [tw_item(k, 1.8) for k in range(6)]
    slow = tw_item(6, 9.0)
    check("B2：字速比邻近中位数慢 3 倍以上，报；正常的不报",
          [s.start_us for s in TC.rule_b2(norm + [slow], doc, ctx)] == [slow.start_us])
    slow_a2 = tw_item(6, 9.0, lead_s=3.0)
    got = TC.check(norm + [slow_a2], doc)
    slow_norm, fast = [tw_item(k, 9.0) for k in range(6)], tw_item(7, 1.8)       # 采样级的打字机至少 2 个采样间隔，偏快的就比慢邻居
    got_fast = TC.rule_b2(slow_norm + [fast], doc, ctx)
    check("B2：快到邻近中位数 1/3 以下的也报，证据标 fast",
          [(s.start_us, s.evidence["side"]) for s in got_fast] == [(fast.start_us, "fast")], [(s.start_us, s.evidence) for s in got_fast])
    check("B2：A2 报了起点早的条目不再报偏慢（首字就是那个偏早的起点）",
          {s.rule for s in got if s.start_us == slow_a2.start_us} == {"A2"}, [(s.rule, s.start_us) for s in got])
    stay = tw_item(6, 1.8, dwell_s=40.0)
    check("B3：全字后每字停留比邻近中位数长 4 倍以上、且停留 ≥ 3 s，报",
          [s.start_us for s in TC.rule_b3(norm + [stay], doc, ctx)] == [stay.start_us])
    tiny = [tw_item(k, 0.1, dwell_s=0.05) for k in range(6)] + [tw_item(6, 0.1, dwell_s=2.5)]
    few = [tw_item(k, 1.8) for k in range(6)] + [line(140, 182, r1, [ev(60, r1, 140, 182, "あいう", t_full_sampled=141 * S)])]
    check("B3：每字停留离群但总停留不到 3 s 的不报；不足 8 字的不参与",
          TC.rule_b3(tiny, doc, ctx) == [] and TC.rule_b3(few, doc, ctx) == [])

    with tempfile.TemporaryDirectory() as td:
        p, out = Path(td) / "t-tracks.json", Path(td) / "sus.json"
        p.write_text(json.dumps(tdoc, ensure_ascii=False), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            rc = TC.main([str(p), "--json", str(out)])
        check("命令行：读 tracks 产物，打汇总行，--json 存全量",
              rc == 0 and printed.getvalue().startswith("时间疑点 ") and "suspects" in json.loads(out.read_text(encoding="utf-8")),
              printed.getvalue())
    burst = [line(30 + 3 * k, 34 + 3 * k, r1, [ev(40 + k, r1, 30 + 3 * k, 34 + 3 * k, f"ノイズの読み{k}")]) for k in range(6)]
    got = TC.rule_a1(burst, doc, TC.Context(doc))
    check("A1：同一处接连的重叠并成一段只报一条，记次数和段尾；这一条自己的起止不变",
          len(got) == 1 and got[0].evidence.get("burst") == 5 and got[0].end_us == burst[1].end_us
          and got[0].evidence["burst_end_us"] == burst[-1].end_us, [(s.start_us, s.end_us, s.evidence) for s in got])
    # 回显条目单列（owner 2026-10-10，检测器三场修复计划 U1）：照报、注明哪一边、汇总单数、列表排后
    own = TC.rule_a1([a, replace(b, echo="log")], doc, ctx)
    other = TC.rule_a1([replace(a, echo="replay"), b], doc, ctx)
    check("回显：A1 这一条是回显的注明形态；前一条是回显的另记一边；都照报",
          [(s.echo, s.echo_other, s.echoish) for s in own] == [("log", None, True)] and "回显·对话记录" in own[0].notes
          and [(s.echo, s.echo_other) for s in other] == [(None, "replay")] and "前一条是回显·重演" in other[0].notes,
          [(s.echo, s.echo_other, s.notes) for s in own + other])
    mixed = burst[:2] + [replace(burst[2], echo="log")] + burst[3:]
    got = TC.rule_a1(mixed, doc, TC.Context(doc))
    check("回显：A1 并段里别的几次沾了回显、报出的第一次不沾的，照样单列并注明",
          len(got) == 1 and got[0].echoish and "并段里有回显·对话记录" in got[0].notes, [(s.echo_other, s.notes) for s in got])
    plain = TC.rule_a1([a, b], doc, ctx)
    rep = TC.report(own + plain, 1.0)
    check("回显：汇总行每条规则另报其中回显几条，逐条列表不沾回显的在前",
          "A1 同位重叠 2（主轨 2，每小时 2.0，其中回显 1）" in rep.splitlines()[0]
          and "（回显）" not in rep.splitlines()[1] and "（回显）" in rep.splitlines()[2], rep)
    check("回显：tracks 的条目没有回显判定，一条都不沾", not any(s.echoish for s in TC.check(titems, tdoc)))
    late = SC.Item(24 * S, 33 * S, [r1], ["译文"], "line", events=[evs[1]], region=0, translated=True, layer="body")
    got = TC.rule_a2([late], doc, TC.Context(doc))
    check("A2：终点晚于成员也报（证据里是终点那一侧）", [s.evidence["side"] for s in got] == ["end"], [s.detail for s in got])
    with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(io.StringIO()):
        _, n_rs, _, _ = SC.render_script(tdoc, td, {})
    check("阶段 3 的 render_script 跑检测器、计数放进 n", "timing_suspects" in n_rs, dict(n_rs))
    from unittest import mock
    with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(io.StringIO()) as printed, \
            mock.patch.object(TC, "check", return_value=sus):
        SC.render_script(tdoc, td, {"keep": "all", "why": "on", "typewriter": "dim", "tracks": "C:/a b/t-tracks.json"})
    hint = next((x for x in printed.getvalue().splitlines() if x.startswith("⚠ 时间疑点")), "")
    check("阶段 3 的疑点提示带上这次生效的选项（预设注入的 keep=all 也在内），只带决定条目和时刻的那几个",
          hint.endswith('flowocr-timing-check <这份产物> --opt keep=all --opt "tracks=C:/a b/t-tracks.json" --opt typewriter=dim'), hint)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "t-tracks.json"
        p.write_text(json.dumps(tdoc, ensure_ascii=False), encoding="utf-8")
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
                TC.main([str(p), "--opt", "fade=of"])
            typo = None
        except SystemExit:
            typo = err.getvalue()
    check("命令行的 typewriter / fade 拼错了照阶段 3 的判据报用法错，不静默按另一种口径算", typo is not None and "fade" in typo, typo)
    late_item = line(5, 30, r1, [first, ev(21, r2, 6, 30, "くけこさしす")])
    check("B1：最早的成员比条目起点还早开始时，全字时刻按条目起点夹（离下一行 1 s，不报；不夹会算成 5.5 s）",
          TC.rule_b1([late_item], doc, ctx) == [])

    def two_rows(k, tw2_s):
        t0 = 30 * k
        e1 = ev(70 + 2 * k, r1, t0, t0 + 20, ten, t_full_sampled=int((t0 + 1.8) * S))
        e2 = ev(71 + 2 * k, r2, t0 + 3, t0 + 20, ten, t_full_sampled=int((t0 + 3 + tw2_s) * S))
        return SC.Item(int(t0 * S), int((t0 + 20) * S), [r1, r2], ["x", "y"], "line", events=[e1, e2], region=0,
                       row_events=[[e1], [e2]])
    rows_norm, rows_slow = [two_rows(k, 1.8) for k in range(6)], two_rows(6, 9.0)
    got_rows = TC.rule_b2(rows_norm + [rows_slow], doc, ctx)
    check("B2：有逐行时刻的按行算，只报慢的那一行，明细写第几行",
          [(s.start_us, s.detail.startswith("第 2 行")) for s in got_rows] == [(rows_slow.start_us, True)], [(s.start_us, s.detail) for s in got_rows])
    def a3_on(early_box, early_text, early_end, member_text=body):
        evs = [ev(80, early_box, 0, early_end, early_text), ev(81, r1, 10, 20, member_text)]
        d3 = tracks_doc(evs, [{"id": "c0", "t_start": 0, "t_end": 20 * S, "events": [0, 1]}])
        return TC.rule_a3([line(10, 20, r1, [evs[1]])], d3, TC.Context(d3)), d3, evs
    hit, *_ = a3_on(r1, body + "。", 12)
    check("A3：起点之前同一处已有同一句字、一直在屏到起点，报，偏差是早出现的那段，明细注明没有字幕盖着",
          [(s.rule, s.off_us, s.evidence["drawn_by"]) for s in hit] == [("A3", 10 * S, None)] and "没有字幕盖着" in hit[0].detail,
          [(s.off_us, s.detail) for s in hit])
    check("A3：别的字、别处的同一句、起点前超过容差就没了的同一句都不报",
          a3_on(r1, "全然違う文章です", 12)[0] == [] and a3_on(far, body, 12)[0] == [] and a3_on(r1, body, 9)[0] == [])
    frag = [ev(80, r1, 0, 5, body), ev(82, r1, 5.5, 9.5, body + "。"), ev(81, r1, 10, 20, body)]
    d_frag = tracks_doc(frag, [{"id": "c0", "t_start": 0, "t_end": 20 * S, "events": [0, 1, 2]}])
    got_frag = TC.rule_a3([line(10, 20, r1, [frag[2]])], d_frag, TC.Context(d_frag))
    check("A3：同一句断成几段（段间隔一个采样间隔）挂到起点前也算，接到最早那段",
          [(s.off_us, s.evidence["segments"], s.evidence["gap"]) for s in got_frag] == [(10 * S, 2, True)]
          and "刚断开" in got_frag[0].detail, [(s.off_us, s.detail) for s in got_frag])
    check("A3：只差一个字的读错（SKILL INFD / SKILL INFO）也算同一句",
          len(a3_on(r1, "SKILL INFO", 12, "SKILL INFD")[0]) == 1)
    _, d3, evs3 = a3_on(r1, body + "。", 12)
    prev, cur = line(0, 10, r1, [evs3[0]]), line(10, 20, r1, [evs3[1]])
    drawn = TC.rule_a3([prev, cur], d3, TC.Context(d3))
    check("A3：早出现的那段已是前一条的成员（同一句拆成两条画）照报，明细标出前一条",
          [s.evidence["drawn_by"]["start_us"] for s in drawn] == [0] and "拆成两条" in drawn[0].detail, [s.detail for s in drawn])
    many = [ev(90 + k, [10 * k, 10, 10 * k + 5, 15], k, k + 3, "x") for k in range(40)] \
        + [ev(200, far, -500, 500, "y"), ev(201, far, 3, 20, "z")]           # 短事件走二分取窗，长的走另存的那份
    idx = tracksio.EventIndex(many, 5 * S)
    check("事件索引：按窗口取的某一刻在屏的事件（含起点放宽），和逐个扫一遍的一样；短事件走窗口、比窗口长的另存",
          len(idx.long) == 2 and all(
              sorted(e["id"] for e in idx.on_screen(t * S // 2, slack)) ==
              sorted(e["id"] for e in many if e["t_start"] <= t * S // 2 + slack and e["t_end"] > t * S // 2)
              for t in range(-4, 90) for slack in (0, S // 2)))
    alone = [replace(tw_item(k, 1.8), region=10 + k) for k in range(6)] + [replace(tw_item(6, 9.0), region=20)]
    check("B2：同组邻居不足 3 个时比整份的中位数（原来阶段 3 打字机偏慢警告的口径）",
          [s.start_us for s in TC.rule_b2(alone, doc, ctx)] == [alone[-1].start_us])


# ---- 竖排的列（`col` 行，vertical-text 计划的两种摆法）----

_VCOL_A, _VCOL_B, _VROW_H = [1500, 100, 1620, 700], [1300, 150, 1420, 750], [600, 900, 1300, 950]
"""守卫的竖排夹具：两列错开的竖排（右列 A、左列 B 往下错 50 px）和一行横排。字宽用 `fake_widths`（每个字宽 1）：
全角步进宽 1、墨迹宽 1，原文 6 字 / 600 px → 字距 100 → 字号 int(100 / 1.04) = 96（列宽上限 120 × 0.82 = 98.4 不起作用）。"""


def _vcol_doc() -> dict:
    return {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}


def _vcol_items(mixed: bool = False, typed: bool = False):
    """竖排两列的一条句条目（第二列晚 2 s 出现）；`mixed` 前面再加一行横排；`typed` 每行 1.5 s 打完（出 `tw` / `rowt` / `grow`）。"""
    from flowocr.output import script as SC

    def ev(i, box, text, t0):
        e = {"id": i, "box": box, "t_start": t0, "t_end": 6_000_000, "region": 0, "text": text}
        return {**e, "t_full_sampled": t0 + 1_500_000} if typed else e
    rows = ([(_VROW_H, "横排的字幕", 0)] if mixed else []) + [(_VCOL_A, "あいうえおか", 0), (_VCOL_B, "きくけこさし", 2_000_000)]
    evs = [ev(i, b, t, t0) for i, (b, t, t0) in enumerate(rows)]
    return SC.Item(0, 6_000_000, [b for b, _, _ in rows], [t for _, t, _ in rows], "line", events=evs, region=0,
                   row_events=[[e] for e in evs], row_leads=[[] for _ in evs])


def _vcol_script(items, d: Path) -> str:
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.output import script as SC
    with patch.object(export, "ink_widths", fake_widths):
        SC.export_script(d / "v.script.ass", items, _vcol_doc())
    return (d / "v.script.ass").read_text(encoding="utf-8")


def _vcol_run(text: str, notes: list | None = None, _twin: bool = True, **look) -> str:
    """阶段 4 跑一遍字幕稿（`default` 预设，`look` 覆盖字段），返回生成的 ASS；给了 `notes` 就把提示的文字追加进去。
    `plate="src"` 的稿顺带按抹原文再跑一遍、对照擦除标记（`_erase_twin`）。"""
    if _twin and look.get("plate") == "src":
        _erase_twin("竖排列 / 在动的列", lambda **k: _vcol_run(text, None, False, **{**look, **k}))
    from dataclasses import replace
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.typeset import assfile as AF
    from flowocr.typeset import core as TS
    with patch.object(export, "ink_widths", fake_widths):
        ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", **look))
        doc = AF.loads(text)
        ts.run(doc)
    if notes is not None:
        notes += [m for _, m in ts.notes]
    return doc.dumps()


def _plates_of(text: str) -> list[tuple[tuple[float, float, float, float], str]]:
    """生成的底板行 → (矩形, 行)。"""
    out = []
    for ln in text.splitlines():
        if ",fo-fx|plate," not in ln:
            continue
        x, y = (float(v) for v in re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", ln).groups())
        w, h = (float(v) for v in re.search(r"m 0 0 l ([\d.]+) 0 [\d.]+ ([\d.]+)", ln).groups())
        out.append(((x, y, x + w, y + h), ln))
    return out


def _glyphs_of(text: str) -> list[tuple[float, float, str, str]]:
    """生成的字行 → (x, y, 字, 行)。"""
    out = []
    for ln in text.splitlines():
        if ",fo-fx," in ln and "\\p1" not in ln:
            x, y = (float(v) for v in re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", ln).groups())
            out.append((x, y, re.sub(r"\{[^}]*\}", "", ln.split(",", 9)[9]), ln))
    return out


def _covered(r, plates, step: int = 7) -> bool:
    """矩形 `r` 里的格点都落在某块底板里。"""
    xs = [r[0] + (r[2] - r[0]) * k / step for k in range(step + 1)]
    ys = [r[1] + (r[3] - r[1]) * k / step for k in range(step + 1)]
    return all(any(p[0] <= x <= p[2] and p[1] <= y <= p[3] for p in plates) for x in xs for y in ys)


def _with_text(script: str, text: str, extra: str = "") -> str:
    """把字幕稿里 `col` 行的正文换成 `text`（行首块留着），`extra` 加进 fo 参数。"""
    out = []
    for ln in script.splitlines():
        if ";col;" in ln:
            head, body = ln.split("}", 1)
            ln = head + "}" + text
            if extra:
                ln = ln.replace(";col;", f";col;{extra};", 1)
        out.append(ln)
    return "\n".join(out) + "\n"


def t_vertical_flow() -> None:
    """竖排列选摆法：按译文有没有中日韩字（`textdir.cjk_count`），`flow` 覆盖；非法值当场报错。"""
    print("竖排列：选摆法")
    from flowocr.typeset import core as TS
    from flowocr.typeset import vertical as V
    check("有中日韩字竖排（没译的日文、夹着 YouTube 的中文），没有就横排（英文、全角拉丁字母 ＳＮＳ）",
          [V.flow_of(t) for t in ("はじめて", "看YouTube的", "Hello there", "ＳＮＳ")] == ["v", "v", "h", "h"])
    check("flow=v|h 覆盖按内容选的", V.flow_of("Hello", "v") == "v" and V.flow_of("你好", "h") == "h")
    check("阶段 4 的 --opt flow 取值不合法报错，合法的记进 FlowOCR Typeset",
          raises(lambda: TS.look_of("default", {"flow": "x"}), ValueError) and TS.look_of("default", {"flow": "h"})[0].flow == "h")
    with tempfile.TemporaryDirectory() as td:
        s = _vcol_script([_vcol_items()], Path(td))
        check("行上的 flow 取值不合法：阶段 4 报错", raises(lambda: _vcol_run(_with_text(s, "你好", "flow=x")), ValueError))
        out = _vcol_run(s, flow="h")
        check("FlowOCR Typeset 记着 flow", "flow=h" in next(ln for ln in out.splitlines() if ln.startswith("FlowOCR Typeset:")))


def t_vertical_script() -> None:
    """阶段 3：竖排列单独成 `col` 行；混排条目拆两条、`rowt` / `grow` 段数和各自的 `box` 一一对应；matched 的译文条目带竖条框也不出 `col`；条目、SRT 不变。"""
    print("竖排列：阶段 3 的 col 行")
    from dataclasses import replace

    from flowocr.output import script as SC
    from flowocr.typeset import assfile as AF
    with tempfile.TemporaryDirectory() as td:
        it = _vcol_items(mixed=True, typed=True)
        s = _vcol_script([it], Path(td))
        rows = [AF.parse_fo(ln.split(",", 9)[8]) for ln in s.splitlines() if ln.startswith("Dialogue:")]
        flat, col = rows if len(rows) == 2 else ({}, {})
        check("横竖都有的条目写成两条：横排一条（没有 col）、竖排一条（col，box 是从右往左的两列）",
              len(rows) == 2 and "col" not in flat and col.get("col") is True
              and AF.numbers(flat["box"]) == _VROW_H and col["box"] == "1500 100 1620 700|1300 150 1420 750", rows)
        check("两条的 rowt（横排那条还有 grow）段数和各自的 box 行数一一对应，col 行不写 grow（阶段 4 不用），tw 是整个条目的",
              len(rows) == 2 and all(len(r.get(k, "").split("|")) == len(r["box"].split("|")) for r, ks in ((flat, ("rowt", "grow")), (col, ("rowt",))) for k in ks)
              and "grow" not in col and flat.get("tw") == col.get("tw") is not None, rows)
        body = next(ln for ln in s.splitlines() if ";col;" in ln).split("}", 1)[1]
        check("col 行正文按列 \\N 分开、预览字号按原文的字距（字距 100 → 96）",
              body == "あいうえおか\\Nきくけこさし" and "|fs:96|an:5" in col["was"], (body, col["was"]))
        check("条目本身没拆：SRT 还是一条三行", SC.srt_blocks([it]) == [(0, 6_000_000, ["横排的字幕", "あいうえおか", "きくけこさし"])])
        tr = replace(_vcol_items(), translated=True, layer="body", lines=["竖排的译文"])
        s2 = _vcol_script([tr], Path(td))
        check("matched 的译文条目（rows 是原文整块、正文是译文）带竖条框也不出 col 行", ";col" not in s2)


def _vcol_item(rows, typed: bool = True, end: int = 6_000_000):
    """任意几行（`(框, 字, 出现时刻)`）的一条句条目；`typed` 每行 1.5 s 打完（出 `tw` / `rowt`）。"""
    from flowocr.output import script as SC

    def ev(i, box, text, t0):
        e = {"id": i, "box": box, "t_start": t0, "t_end": end, "region": 0, "text": text}
        return {**e, "t_full_sampled": t0 + 1_500_000} if typed else e
    evs = [ev(i, b, t, t0) for i, (b, t, t0) in enumerate(rows)]
    return SC.Item(0, end, [b for b, _, _ in rows], [t for _, t, _ in rows], "line", events=evs, region=0,
                   row_events=[[e] for e in evs], row_leads=[[] for _ in evs])


def _script_fo(text: str) -> list[dict]:
    from flowocr.typeset import assfile as AF
    return [AF.parse_fo(ln.split(",", 9)[8]) for ln in text.splitlines() if ln.startswith("Dialogue:")]


def t_vertical_split() -> None:
    """阶段 3：一个条目里不相邻的列（建轨的判据 `textdir.columns_adjacent`）拆成各自的 `col` 行——各自的 `ev`、`rowt`、`box`、字号，
    效果（`tw`、`\\fad`）整个条目算一次；相邻的列还是一行；列宽比门取 tracks 的 provenance 里建轨用的那个。"""
    print("竖排列：阶段 3 拆开不相邻的列")
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.output import script as SC
    # 片段 8 的样子：右边两个挨着的小标签（宽 38）、画面另一头一整列大字说明（宽 118），说明晚 1 s 出现
    lab1, lab2, cap = [1126, 810, 1164, 901], [1070, 808, 1108, 901], [24, 52, 142, 1044]
    it = _vcol_item([(lab1, "応接室", 0), (lab2, "校長室", 0), (cap, "各々隠れる場所が決定", 1_000_000)])
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        s = _vcol_script([it], d)
        rows = _script_fo(s)
        check("远处的列拆开：两个小标签一行、说明一行，都是 col 行", len(rows) == 2 and all(r.get("col") is True for r in rows), rows)
        a, b = rows if len(rows) == 2 else ({}, {})
        check("各行的 box、ev 是自己那几列的（从右往左），rowt 段数和 box 列数一一对应",
              a.get("box") == "1126 810 1164 901|1070 808 1108 901" and a.get("ev") == "0 1" and len(a.get("rowt", "").split("|")) == 2
              and b.get("box") == "24 52 142 1044" and b.get("ev") == "2" and b.get("rowt", "").startswith("1000+"), rows)
        lines = [ln for ln in s.splitlines() if ln.startswith("Dialogue:")]
        fs = [re.search(r"\|fs:(\d+)\|", r.get("was", "")) for r in rows]
        check("效果整个条目算一次（tw、\\fad、起止相同），字号各按自己那几列（说明的字号大于标签的）",
              len(lines) == 2 and a.get("tw") == b.get("tw") is not None and all(fs)
              and int(fs[1][1]) > int(fs[0][1])
              and re.findall(r"\\fad\([^)]*\)", lines[0]) == re.findall(r"\\fad\([^)]*\)", lines[1])
              and lines[0].split(",")[1:3] == lines[1].split(",")[1:3], (rows, lines))
        both = _script_fo(_vcol_script([SC.part(it, [0, 1])], d))
        check("挨着的两列还是一行，字号、位置和整个条目拆出来的那行相同（不受远处那列影响）",
              len(both) == 1 and (both[0]["box"], both[0]["was"]) == (a.get("box"), a.get("was")), (both, a))
        check("SRT 不变：条目没拆", SC.srt_blocks([it]) == [(0, 6_000_000, ["応接室", "校長室", "各々隠れる場所が決定"])])
        # 列宽比门：挨着但宽一倍多的两列默认拆开；建轨用 --region-h-ratio 0（provenance 里记着）时不拆
        wide = _vcol_item([([1500, 100, 1540, 700], "あいうえお", 0), ([1400, 100, 1500, 700], "かきくけこ", 0)])
        with patch.object(export, "ink_widths", fake_widths):
            SC.export_script(d / "w.script.ass", [wide], _vcol_doc())
            dflt = _script_fo((d / "w.script.ass").read_text(encoding="utf-8"))
            SC.export_script(d / "w.script.ass", [wide], {**_vcol_doc(), "provenance": {"args": {"region_h_ratio": 0}}})
            off = _script_fo((d / "w.script.ass").read_text(encoding="utf-8"))
        check("列宽比门取建轨的：默认 1.7 时宽 40 / 100 的两列拆成两行，provenance 记着 region_h_ratio=0 时一行",
              len(dflt) == 2 and len(off) == 1, (dflt, off))
        mixed = _vcol_script([_vcol_item([(_VROW_H, "横排的字幕", 0), (lab1, "応接室", 500_000), (cap, "各々隠れる場所が決定", 1_000_000)])], d)
        mr = _script_fo(mixed)
        check("横竖混排的条目：横排一行、两块列各一行，rowt 各自对上自己的 box",
              len(mr) == 3 and "col" not in mr[0] and all(r.get("col") for r in mr[1:])
              and all(len(r["rowt"].split("|")) == len(r["box"].split("|")) for r in mr), mr)
        # 阶段 4 译成英文（横排）：同时在屏的几块只在原文字号相近时取同一字号
        def en(text: str, bodies: list[str]) -> str:
            out, k = [], 0
            for ln in text.splitlines():
                if ln.startswith("Dialogue:") and ";col" in ln:
                    head, body = ln.split(",", 9)[:9], ln.split(",", 9)[9]
                    ln = ",".join(head) + "," + body[:body.index("}") + 1] + bodies[k]
                    k += 1
                out.append(ln)
            return "\n".join(out) + "\n"

        def sizes(text: str) -> dict[bool, set[int]]:
            got: dict[bool, set[int]] = {True: set(), False: set()}
            for x, _, _, ln in _glyphs_of(_vcol_run(text)):
                got[x < 700].add(int(re.search(r"\\fs(\d+)", ln)[1]))
            return got
        far = sizes(en(s, ["Reception\\NPrincipal's office", "Everyone has picked a hiding spot"]))
        check("横排：原文字号差得远的两块（小标签、大字说明）各定各的字号，说明的英文比标签的大",
              len(far[True]) == len(far[False]) == 1 and min(far[True]) > max(far[False]), far)
        # 原文字号相近（列长 600 / 540、各 6 字）的两块同时在屏：取同一字号
        pair = _vcol_item([([1500, 100, 1600, 700], "あいうえおか", 0), ([60, 100, 160, 640], "きくけこさし", 0)])
        ps = _vcol_script([pair], d)
        near = sizes(en(ps, ["Dog person", "or cat person?"]))
        check("横排：原文字号相近、同时在屏的两块取同一字号", len(_script_fo(ps)) == 2 and near[True] == near[False] and len(near[True]) == 1,
              (near, _script_fo(ps)))
        from flowocr.typeset import vertical as V
        chain = V.size_groups([(0, 10, 30), (0, 10, 45), (0, 10, 70)])
        apart = V.size_groups([(0, 10, 40), (20, 30, 40), (5, 25, 100)])
        brk = V.size_groups([(0, 10, 30), (0, 10, 50), (0, 10, 52)])
        check("分组：原文字号 30 / 45 / 70 同时在屏 → {30, 45}、{70}（组内同一字号，差得远的不被中间那块串起来）；"
              "时间上靠中间那块连起来的两块同字号的同组",
              chain == [[0, 1], [2]] and apart == [[0, 1], [2]], (chain, apart))
        check("分组在相邻比值最大处切：30 / 50 / 52 → {30}、{50, 52}（几乎一样大的两块不分开）", brk == [[0], [1, 2]], brk)


def _word_times(chars: list[tuple[str, int]]) -> list[list[int]]:
    """一行的 (字, 出现时刻) → 各个词（空格分开）的字的时刻。"""
    out: list[list[int]] = [[]]
    for c, t in chars:
        if c == " ":
            out.append([])
        else:
            out[-1].append(t)
    return [w for w in out if w]


def t_vertical_words() -> None:
    """阶段 4 横排块跟着打字机按整词出（`vertical.by_word`）：拉丁词在首字母的时刻整个显出，中日韩字仍逐字；
    普通横排行（不是 `col` 行）的逐字打字机不变。"""
    print("竖排列：横排块按整词出")
    from flowocr.typeset import vertical as V

    def ch(c, t):
        return ("ch", c, t)
    got = V.by_word([[ch("p", 0), ch("e", 10), ("tags", "\\i1"), ch("e", 20), ch("l", 30), ch(" ", 40), ch("j", 50), ch("u", 60)],
                     [ch("s", 70), ch("t", 80)]])
    check("一个词的字都取首字母的时刻（行内 tag 不断词），空格照旧，换行另起一个词",
          [[t[2] for t in r if t[0] == "ch"] for r in got] == [[0, 0, 0, 0, 40, 50, 50], [70, 70]], got)
    got = V.by_word([[ch("你", 0), ch("好", 10), ch("Y", 20), ch("o", 30), ch("u", 40), ch("的", 50), ch("x", None)]])
    check("中日韩字逐字，夹在里面的拉丁词整词；没有时刻的不动", [t[2] for t in got[0]] == [0, 10, 20, 20, 20, 50, None], got)

    def times(line: str) -> list[tuple[str, int]]:
        body = line.split(",", 9)[9]
        return [(c, int(t)) for t, c in re.findall(r"\\t\((\d+),\d+,\\alpha&H00&\)\}(.)", body)]
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        typed = _vcol_script([_vcol_items(typed=True)], d)
        for name, script, full in (("rowt", typed, 3500), ("tw", typed.replace(";tw=3500;rowt=0+1500|2000+3500", ";tw=2000"), 2000)):
            out = _vcol_run(_with_text(script, "fifteen minutes to peel"))
            words = [sorted(set(ts)) for *_, ln in _glyphs_of(out) for ts in _word_times(times(ln))]
            starts = [ts[0] for ts in words if ts]
            check(f"横排块（{name}）：每个词的字同一时刻出（{len(words)} 个词），词与词先后错开、都在 [0, {full}] 里",
                  len(words) == 4 and all(len(ts) == 1 for ts in words) and starts == sorted(set(starts)) and 0 == starts[0] and starts[-1] <= full,
                  words)
        dim = [ln for *_, ln in _glyphs_of(_vcol_run(_with_text(typed, "fifteen minutes"), typewriter="dim"))]
        check("横排块 dim：整块按首字 / 全字两步显出，没有逐字的 \\alpha", dim and all(ln.count("\\t(") == 1 for ln in dim), dim)
        flat = _vcol_script([_vcol_item([(_VROW_H, "peel just one", 0)])], d)
        got = [t for *_, ln in _glyphs_of(_vcol_run(flat)) for t in times(ln)]
        check("普通横排行（不是 col 行）照旧逐字母出", len(got) == 13 and [t for _, t in got] == sorted({t for _, t in got}), got)


def t_vertical_cells() -> None:
    """竖排的格：标点换竖排字形、默认字体有这些字形、縦中横 / 侧躺、自动分列避头尾、原文原样放得回原列。"""
    print("竖排列：格、字形、分列")
    import struct

    from flowocr.output import layout
    from flowocr.typeset import vertical as V

    def toks(s):
        return [("ch", c, None) for c in s]
    c = V.cells_of(toks("你好，「世界」。"), "f", {})
    check("标点换竖排字形（，→︐、「→﹁、」→﹂、。→︒），！？不换",
          "".join(x.tokens[-1][1] for x in c) == "你好︐﹁世界﹂︒" and V.cells_of(toks("！？"), "f", {})[0].tokens[-1][1] == "！")
    wave = V.cells_of(toks("～"), "f", {})[0]
    check("默认字体没有的竖排字形（≀）退回原字形、转 90°；逗号句号缺字形时挪到右上",
          wave.tokens[-1][1] == "～" and wave.tail == "\\frz-90" and "≀" in V.NO_GLYPH)
    font = Path("C:/Windows/Fonts/msyh.ttc")
    if font.is_file():
        b = font.read_bytes()
        off = struct.unpack(">I", b[12:16])[0] if b[:4] == b"ttcf" else 0
        ntab = struct.unpack(">H", b[off + 4:off + 6])[0]
        tabs = {b[off + 12 + 16 * i:off + 16 + 16 * i]: struct.unpack(">I", b[off + 20 + 16 * i:off + 24 + 16 * i])[0] for i in range(ntab)}
        co, cps = tabs[b"cmap"], set()
        for i in range(struct.unpack(">H", b[co + 2:co + 4])[0]):
            st = co + struct.unpack(">I", b[co + 8 + 8 * i:co + 12 + 8 * i])[0]
            if struct.unpack(">H", b[st:st + 2])[0] == 4:
                n2 = struct.unpack(">H", b[st + 6:st + 8])[0]
                ends = struct.unpack(">%dH" % (n2 // 2), b[st + 14:st + 14 + n2])
                starts = struct.unpack(">%dH" % (n2 // 2), b[st + 16 + n2:st + 16 + 2 * n2])
                cps.update(cp for a, z in zip(starts, ends) for cp in range(a, z + 1))
        forms = set(V.VERT_FORMS.values())
        check("默认字体（微软雅黑）逐字核：用到的竖排字形都有，NO_GLYPH 里的确实没有",
              all(ord(g) in cps for g in forms - V.NO_GLYPH) and not any(ord(g) in cps for g in V.NO_GLYPH),
              [g for g in forms if (ord(g) in cps) == (g in V.NO_GLYPH)])
    else:
        print("  SKIP  默认字体的竖排字形（这台机器没有 msyh.ttc）")
    w = {("f", "2"): 0.5, ("f", "YouTube"): 3.2}
    c = V.cells_of(toks("2セット目"), "f", w)
    check("1–2 个半角字母数字横着挤进一格（縦中横）", c[0].kind == "tcy" and c[0].text == "2" and len(c) == 5)
    c = V.cells_of(toks("看YouTube的"), "f", w)
    check("3 个以上整段侧躺（\\frz-90），占的长度 = 墨迹宽 + 字间的空",
          [x.kind for x in c] == ["ch", "side", "ch"] and c[1].tail == "\\frz-90"
          and abs(V.cell_len(c[1], 100, "f", w) - (320 + 100 * layout.COL_PITCH - 100)) < 1e-6, c)
    cells = V.cells_of(toks("あいうえ、おかきくけこ"), "f", {})
    got = V.split(cells, [1.0] * len(cells), [4.0] * 4)
    check("自动分列：从右往左填，「、」不打头（断点往前挪一个字），列的后半段有标点就断在标点后",
          [["".join(x.text for x in col) for col in got] if got else None] == [["あいう", "え、", "おかきく", "けこ"]],
          got and [["".join(x.text for x in col) for col in got]])
    got = V.split(V.cells_of(toks("あいう」えお"), "f", {}), [1.0] * 6, [3.0, 3.0, 3.0])
    check("「」」不打头：断点往前挪", got is not None and all(col[0].text not in "」" for col in got), got)
    with tempfile.TemporaryDirectory() as td:
        s = _vcol_script([_vcol_items()], Path(td))
        out = _vcol_run(s)
        g = _glyphs_of(out)
        check("原文不翻译（正文原样）：两列各放回自己的列（不拆列、不缩字号、首字从原列顶起）",
              len(g) == 12 and {x for x, *_ in g} == {1560.0, 1360.0} and all("\\fs96" in ln for *_, ln in g)
              and min(y for x, y, *_ in g if x == 1560) < 100 + 96 and max(y for x, y, *_ in g if x == 1560) < 700, g[:3])


def t_vertical_plates() -> None:
    """竖排 / 横排的底板：带镜像转置后的四种模式；译文列数和原文对不上时 rows / box / src 都盖全原文列；各列底板从自己的首字时刻起；
    人挪过时原文列底板和擦除矩形留在原列、译文那几块正好平移 \\pos − was 的 pos；restore 往返逐字节相同；底板取色按列分块。"""
    print("竖排列：底板、擦除、人改过的")
    from flowocr.burn import plates as BP
    from flowocr.output import layout
    from flowocr.typeset import core as TS
    from flowocr.typeset import platecolor as PC
    from flowocr.typeset import vertical as V
    pd = layout.plate_pad(96)

    def pad(r, p=pd):
        return (r[0] - p, r[1] - p, r[2] + p, r[3] + p)
    near = [[1500, 100, 1620, 700], [1420, 120, 1530, 700]]          # 两列外扩后左右交叠（原文本身也压着 10 px）
    src_pl = V.plates("src", near, [], 6.0, True, False)
    check("src：每列原文外扩边距、不劈开（交叠的两列也不劈：擦除要盖全原文）",
          [p.rect for p in src_pl] == [[1494, 94, 1626, 706], [1414, 114, 1536, 706]], [p.rect for p in src_pl])
    trs = [[1540, 100, 1580, 500], [1440, 120, 1480, 400]]
    rows = V.plates("rows", near, trs, 6.0, True, False)
    check("rows（列数相同）：每列一块 = 原列 ∪ 译文列，左右交叠的从中线劈开，盖着原文 i 和译文 i",
          len(rows) == 2 and rows[0].rect[0] == rows[1].rect[2] and [sorted(p.cover) for p in rows] == [[0, 2], [1, 3]], [p.rect for p in rows])
    box = V.plates("box", near, trs, 6.0, True, False)
    text = V.plates("text", near, trs, 6.0, True, False)
    check("box 一整块盖住全部；text 只盖译文列",
          len(box) == 1 and box[0].rect == [1414, 94, 1626, 706]
          and [p.rect[1::2] for p in text] == [[94, 506], [114, 406]], ([p.rect for p in box], [p.rect for p in text]))

    with tempfile.TemporaryDirectory() as td:
        s = _vcol_script([_vcol_items()], Path(td))
        one = _with_text(s, "短译")
        three = _with_text(s, "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥天地人")      # 25 字：两列往下长也放不下，往左加一列
        for name, txt, ncol in (("译文 1 列 / 原文 2 列", one, 1), ("译文 3 列 / 原文 2 列", three, 3)):
            got = {m: _vcol_run(txt, plate=m) for m in ("rows", "box", "src")}
            xs = sorted({x for x, *_ in _glyphs_of(got["rows"])}, reverse=True)
            ok = {m: all(_covered(pad(c), [r for r, _ in _plates_of(o)]) for c in (_VCOL_A, _VCOL_B)) for m, o in got.items()}
            check(f"{name}：rows / box / src 都盖全原文两列", len(xs) == ncol and all(ok.values()), (xs, ok))
        out = _vcol_run(s, plate="src")
        pl = _plates_of(out)
        check("各列底板从这一列的首字时刻起（第二列晚 2 s：那块底板的行从 0:00:02.00 起）",
              sorted(ln.split(",")[1] for _, ln in pl) == ["0:00:00.00", "0:00:02.00"], [ln.split(",")[1] for _, ln in pl])
        P, _rest = BP.load(out, (1920, 1080))
        early, late = P.at(1.0)[1], P.at(3.0)[1]
        want = [tuple(round(v) for v in pad(c)) for c in (_VCOL_A, _VCOL_B)]
        check("擦除（burn.plates.load）：矩形 = 外扩过的原列，起点 = 各列首字时刻（1 s 时只擦第一列）",
              early == want[:1] and sorted(late) == sorted(want), (early, late))

        line = next(ln for ln in one.splitlines() if ";col;" in ln)
        pos = re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", line)

        def moved(dx, dy, mode):
            return _vcol_run(one.replace(pos[0], "\\pos(%g,%g)" % (float(pos[1]) + dx, float(pos[2]) + dy), 1), plate=mode)
        m1, m2 = moved(100, 50, "rows"), moved(30, 20, "rows")
        p1, p2 = [r for r, _ in _plates_of(m1)], [r for r, _ in _plates_of(m2)]
        srcs = [r for r in p1 if r in p2]
        tr1, tr2 = [r for r in p1 if r not in p2], [r for r in p2 if r not in p1]
        g1 = _glyphs_of(m1)
        pitch = layout.COL_PITCH * 96
        check("人挪过（译文 1 列 / 原文 2 列，rows）：原文列的底板留在原地、就是外扩过的原列",
              sorted(srcs) == sorted(tuple(round(v) for v in pad(c)) for c in (_VCOL_A, _VCOL_B)), srcs)
        check("人挪过：译文的字和盖译文的底板正好平移 \\pos − was 的 pos",
              len(tr1) == len(tr2) == 1 and (tr1[0][0] - tr2[0][0], tr1[0][1] - tr2[0][1]) == (70, 30)
              and abs(g1[0][0] - (1560 + 100)) < 0.6 and abs(g1[0][1] - (100 + pitch / 2 - 0.04 * 96 + 50)) < 0.6, (tr1, tr2, g1[:1]))
        P, _rest = BP.load(moved(100, 50, "src"), (1920, 1080))
        check("人挪过：src 擦除矩形仍是外扩过的原列", sorted(P.at(3.0)[1]) == sorted(tuple(round(v) for v in pad(c)) for c in (_VCOL_A, _VCOL_B)), P.at(3.0)[1])
        an = _vcol_run(one.replace(line, line.replace("\\an5", "\\an7", 1)))
        check("\\an 对 col 行没意义：改了不用、不算挪过（和没改时的生成行相同）", _glyphs_of(an) == _glyphs_of(_vcol_run(one)))

        hz = _with_text(s, "Hello there my friends")
        o = _vcol_run(hz)
        hp = [r for r, _ in _plates_of(o)]
        check("横排（英文）：rows 盖全原文两列（外扩）、不是一整块（几块拼成），字一行一条",
              len(hp) > 1 and _covered(pad(_VCOL_A), hp) and _covered(pad(_VCOL_B), hp) and len(_glyphs_of(o)) >= 1, (hp, _glyphs_of(o)))
        hs = [r for r, _ in _plates_of(_vcol_run(hz, plate="src"))]
        check("横排 + src：只擦两列原文（各自外扩）", sorted(hs) == sorted(tuple(round(v) for v in pad(c)) for c in (_VCOL_A, _VCOL_B)), hs)

        fin = _vcol_run(three)
        from flowocr.typeset import assfile as AF
        doc = AF.loads(fin)
        TS.restore(doc)
        check("带 col 行的字幕稿过一遍阶段 4 再 restore：逐字节相同", doc.dumps() == three)
    kinds = ["src", "plate#0", "text#0", "plate#1", "text#1"]
    lines = ["Comment: x"] + ["Dialogue: 0,0:00:00.00,0:00:01.00,S,,0,0,0,fo-fx|plate,{\\an7\\pos(0,0)\\p1}m 0 0 l 1 0 1 1 0 1{\\p0}",
                              "Dialogue: 1,0:00:00.00,0:00:01.00,S,,0,0,0,fo-fx,{\\pos(0,0)}字"] * 2
    blocks = PC.blocks_of(lines, kinds)
    check("底板取色：同一条 col 行按列分块（plate#g / text#g 各成一块），字色按它所在那块定",
          len(blocks) == 3 and [len(b.plates) for b in blocks] == [0, 1, 1] and [len(b.texts) for b in blocks] == [0, 1, 1])


def t_vertical_balance() -> None:
    """横排的均衡折行：固定的词宽下各行剩余宽度的平方和最小、只在空格处断，不剩孤词（和贪心折不一样）。"""
    print("竖排列：横排的均衡折行")
    from flowocr.typeset import vertical as V
    got = V.balance([6, 1, 1, 1, 6], 1.0, 12.0)
    check("贪心会折成 [6 1 1 1] [6]，均衡折行两行各三四个词", got in ([(0, 3), (3, 5)], [(0, 2), (2, 5)]), got)
    check("放得下就一行；比行宽还宽的词独占一行", V.balance([2, 2], 1.0, 10.0) == [(0, 2)] and V.balance([20, 1], 1.0, 10.0) == [(0, 1), (1, 2)])


def _area(a, b) -> float:
    """两个矩形交叠的面积（不交是 0）。"""
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def t_vertical_block_plates() -> None:
    """竖排列横排时的 `rows` 底板（`vertical.block_rows` / `layout.pieces`）：外扩过的原列 + 逐行外扩过的译文拼成不重叠的几块，
    原列、每行译文都盖全，不多盖（两列之间的空当不填），每块的 `cover` 是它碰到的那些（时刻按它取），同一个 `group`；
    人挪过时原文那部分就是外扩过的原列、译文那部分另拼；`box` 仍是一整块；生成的底板行从它盖着的里面最早出现的时刻起。"""
    print("竖排列：横排块的逐行底板")
    from flowocr.output import layout
    from flowocr.typeset import vertical as V
    src = [[1500, 100, 1620, 700], [1300, 150, 1420, 750]]
    lines = [[1250, 300, 1670, 380], [1350, 380, 1570, 460]]          # 一行比两列都宽、一行窄些
    trs = [layout.union(lines)]
    pd = 6.4

    def pad(r):
        return layout.padded(r, pd)
    pl = V.plates("rows", src, trs, pd, False, False, lines)
    rs = [q.rect for q in pl]
    inputs = [(pad(r), 0) for r in lines] + [(pad(r), 1 + i) for i, r in enumerate(src)]
    check("横排 rows：几块之间不重叠（半透明的底板叠起来更黑）",
          len(pl) > 1 and all(_area(a, b) == 0 for i, a in enumerate(rs) for b in rs[i + 1:]), rs)
    check("横排 rows：两列原文（外扩过）和每行译文（外扩过）都盖全",
          all(_covered(r, rs) for r, _ in inputs), rs)
    check("横排 rows：不多盖——每块都在某个外扩过的原列或译文行里，两列之间、译文上面的空当不填",
          all(_covered(r, [layout.padded(i, 1) for i, _ in inputs], 3) for r in rs) and not _covered([1455, 120, 1465, 130], rs, 1), rs)   # 往外取整，多 1 px
    want = [frozenset(c for r_in, c in inputs if _area(q.rect, r_in) > 0) for q in pl]
    check("横排 rows：每块的 cover = 它碰到的译文（0）和原列（1..k），时刻按它取；同一个 group（底板取色按整张）",
          [q.cover for q in pl] == want and {q.group for q in pl} == {0}, ([q.cover for q in pl], want))
    mv = V.plates("rows", src, trs, pd, False, True, lines)
    srcs = [q for q in mv if not q.cover & {0}]
    check("横排 rows 人挪过：原文那部分就是外扩过（往外取整）的两列、只盖原文；译文那部分只盖译文（跟着字走）",
          sorted(q.rect for q in srcs) == sorted([float(math.floor(v)) if k < 2 else float(math.ceil(v)) for k, v in enumerate(pad(r))] for r in src)
          and all(q.cover == {0} for q in mv if q not in srcs) and len(mv) > len(srcs), [(q.rect, q.cover) for q in mv])
    bx = V.plates("box", src, trs, pd, False, False, lines)
    check("横排 box 仍是一整块 = 原列 ∪ 译文块（外扩）", [q.rect for q in bx] == [pad(layout.union(src + trs))], [q.rect for q in bx])

    with tempfile.TemporaryDirectory() as td:
        s = _vcol_script([_vcol_items()], Path(td))
        o = _vcol_run(_with_text(s, "Hello there my friends"))
        got = _plates_of(o)
        t0 = {r: ln.split(",")[1] for r, ln in got}

        def at(x, y):
            return [t0[r] for r in t0 if r[0] <= x <= r[2] and r[1] <= y <= r[3]]
        gl = _glyphs_of(o)
        check("生成的底板行：盖着译文的从 0 s 起，只盖第二列（晚 2 s）的从 2 s 起，只盖第一列的从 0 s 起",
              gl and all(at(x, y) == ["0:00:00.00"] for x, y, *_ in gl) and at(1360, 160) == ["0:00:02.00"]
              and at(1360, 745) == ["0:00:02.00"] and at(1560, 110) == ["0:00:00.00"], (sorted(t0.items()), [g[:2] for g in gl]))


def t_vertical_block_width() -> None:
    """竖排列横排时的块宽（`vertical.narrowest` / `block`）：放得进原列并集高度的最窄宽度（逐个宽度试出来的最窄的那个），不窄于最长的词；
    到上限还放不下取上限、行往上下长；最长的词比上限宽时取那个词宽。"""
    print("竖排列：横排块的宽")
    from flowocr.output import export
    from flowocr.typeset import vertical as V
    ws = [20.0, 45.0, 12.0, 70.0, 33.0, 28.0, 51.0, 9.0, 40.0]
    sp, pitch, gh = 8.0, 36.0, 24.0

    def height(w):
        return (len(V.balance(ws, sp, w)) - 1) * pitch + gh
    for uh in (100.0, 170.0, 260.0, 400.0):
        w = V.narrowest(ws, sp, pitch, gh, uh, 1000.0)
        brute = next(x / 4 for x in range(int(max(ws) * 4), 4001) if height(x / 4) <= uh)
        check(f"U 高 {uh:.0f}：最窄的放得下的宽（逐 0.25 px 试的 {brute}）", height(w) <= uh and w >= max(ws) and w <= brute + 1e-6
              and all(height(x) > uh for x in (w - 0.25, w - 1.0) if x >= max(ws)), (w, brute))
    check("U 足够高：一行一个词，块宽就是最长的词", abs(V.narrowest(ws, sp, pitch, gh, 1e6, 1000.0) - max(ws)) < 1e-3)
    check("到上限还放不下：取上限（之后行往上下长）", V.narrowest(ws, sp, pitch, gh, 30.0, 200.0) == 200.0)
    check("最长的词比上限宽：取那个词宽", V.narrowest(ws, sp, pitch, gh, 100.0, 60.0) == 70.0)

    words_s = "go to the shop and buy some milk".split()
    wd = {("f", t): 0.5 * len(t) for t in words_s}
    wd.update({("f", "xx"): 1.0, ("f", V.SPACE_KEYS[1]): 3.5})
    words = [[("ch", c, None) for c in t] for t in words_s]
    size = 40
    src = [[1500, 100, 1560, 700]]                       # 一列 600 px 高
    lines, centers, rect, rows = V.block(words, src, size, "f", wd, 1920, 1080)
    gh = size / export.h_ratio("f", wd)
    check("block：块高放得进原列的高、块宽不窄于最长的词、比 6 个字号窄（原来的下限）",
          rect[3] - rect[1] <= 600 + 1e-6 and rect[2] - rect[0] >= 0.5 * 4 * size - 1e-6 and rect[2] - rect[0] < 6 * size
          and abs(rect[3] - rect[1] - ((len(lines) - 1) * V.LINE_PITCH * size + gh)) < 1e-6, (rect, [len(x) for x in lines]))
    check("block 各行的矩形：居中、上下相接（行距中线分开）、首末两行到块的上下沿",
          len(rows) == len(lines) and rows[0][1] == rect[1] and rows[-1][3] == rect[3]
          and all(abs(a[3] - b[1]) < 1e-9 for a, b in zip(rows, rows[1:]))
          and all(abs((r[0] + r[2]) / 2 - (rect[0] + rect[2]) / 2) < 1e-9 and r[2] - r[0] <= rect[2] - rect[0] + 1e-9 for r in rows), rows)

    jw = {("f", "jump"): 2.3, (export.SIDE, "f", "jump"): (-0.05, 0.0), ("f", "xx"): 1.0, ("f", V.SPACE_KEYS[1]): 3.5}
    jump = [[("ch", c, None) for c in "jump"]]
    jsize = int(V.word_cap(jump, "f", jw, 200))
    jrect = V.block(jump, [[100, 20, 130, 180]], jsize, "f", jw, 200, 200)[2]
    check("左留白为负的词（墨迹比步进宽）：字号上限和块宽按同一个宽（墨迹 + 为正的留白）量，块不超过上限",
          jrect[2] - jrect[0] <= V.block_max_w(200) + 1e-9, (jsize, jrect, V.block_max_w(200)))


def t_vertical_text_lines() -> None:
    """横排块的 `text` 底板（只盖译文）逐行一块、拼成不重叠的几块，和普通行的 `text` 一样，不是整个译文块一块。"""
    print("竖排列：横排块的 text 底板逐行")
    from flowocr.typeset import vertical as V
    lines = [[100.0, 100.0, 300.0, 140.0], [140.0, 140.0, 260.0, 180.0], [120.0, 180.0, 280.0, 220.0]]
    block = [100.0, 100.0, 300.0, 220.0]
    got = V.plates("text", [[400.0, 50.0, 440.0, 600.0]], [block], 6.0, False, False, lines)
    rects = [p.rect for p in got]
    area = sum((r[2] - r[0]) * (r[3] - r[1]) for r in rects)
    whole = (300 - 100 + 12) * (220 - 100 + 12)
    check("text：不盖原列、逐行拼块（面积小于整块外扩）、各行都盖全、块之间不重叠、都算盖译文（cover 0）",
          all(r[0] < 400 - 6 for r in rects) and area < whole - 1
          and all(any(r[0] <= l[0] - 5 and r[2] >= l[2] + 5 and r[1] <= l[1] and r[3] >= l[1] for r in rects) for l in lines)
          and all(min(a[2], b[2]) <= max(a[0], b[0]) or min(a[3], b[3]) <= max(a[1], b[1]) for i, a in enumerate(rects) for b in rects[i + 1:])
          and all(p.cover == frozenset({0}) for p in got), (rects, [p.cover for p in got]))


def t_vertical_block_floor() -> None:
    """横排块宽的下限 `BLOCK_MIN_CAP` 个大写字母高：原列很高时也不一行一个词竖着叠（片段 8 的「On / the / 2nd / …」）。"""
    print("竖排列：横排块宽的下限")
    from flowocr.typeset import vertical as V
    words_s = "on the second floor where mukai is".split()
    wd = {("f", t): 0.5 * len(t) for t in words_s}
    wd.update({("f", "xx"): 1.0, ("f", V.SPACE_KEYS[1]): 3.5, (V.export.TALL, "f", V.CAP_KEY): 0.7})
    words = [[("ch", c, None) for c in t] for t in words_s]
    size = 40
    from unittest.mock import patch

    def run():
        return V.block(words, [[1500, 50, 1560, 1050]], size, "f", wd, 1920, 1080)[0]
    with patch.object(V, "BLOCK_MIN_CAP", 0):
        bare = run()
    lines = run()
    check(f"原列 1000 px 高：没有下限时几乎一行一个词（{len(bare)} 行）；按下限 {V.BLOCK_MIN_CAP} 个大写高折成更少的行（{len(lines)} 行）",
          len(bare) >= len(words_s) - 1 and len(lines) < len(bare), ([len(x) for x in bare], [len(x) for x in lines]))


def t_vertical_latin_font() -> None:
    """竖排列横排时的拉丁字体（`Look.latin_font`、`--opt latin_font`）：横排块的字行带 `\\fn`、按这个字体量字宽（行高、竖直偏移在表里没有时现量），
    竖排不用；默认是随包的 `export.FONT_LATIN`，给空跟着样式；有横排块或不是默认时记进 `FlowOCR Typeset`；字体名不合法报错；libass 找不到（量出来和替身一样）打提示。
    字体目录（`export.sub_filter`）：设了 `FLOWOCR_FONTS` 就给 `subtitles` 滤镜加那个 `fontsdir`（盘符冒号转义），不设加随包的字体目录，不是目录报错。"""
    print("竖排列：横排的拉丁字体、字体目录")
    import os
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.typeset import core as TS
    lk, _ = TS.look_of("default", {"latin_font": "Bangers"})
    check("--opt latin_font 进 Look；默认是随包的 Barlow Condensed，给空是跟着样式的字体",
          lk.latin_font == "Bangers" and TS.look_of("default", {})[0].latin_font == export.FONT_LATIN == "Barlow Condensed"
          and TS.look_of("default", {"latin_font": ""})[0].latin_font == "" and TS.LOOKS["dev"].latin_font == export.FONT_LATIN)
    check("latin_font 里有逗号、花括号、反斜杠：报错", all(raises(lambda v=v: TS.look_of("default", {"latin_font": v}), ValueError)
                                                   for v in ("A,B", "A{x}", "A\\N")))
    seen = []

    def spy(pairs, known=None):
        pairs = list(pairs)
        seen.extend(pairs)
        return fake_widths(pairs, known)
    with tempfile.TemporaryDirectory() as td:
        s = _vcol_script([_vcol_items()], Path(td))
        en = _with_text(s, "Hello there my friends")
        notes = []
        with patch.object(export, "ink_widths", spy):
            from dataclasses import replace
            from flowocr.typeset import assfile as AF
            ts = TS.Typesetter(replace(TS.LOOKS["default"], plate_color="off", latin_font="Bangers"))
            doc = AF.loads(en)
            ts.run(doc)
            out = doc.dumps()
        notes = [m for _, m in ts.notes]
        g = _glyphs_of(out)
        fonts = {f for f, t in seen for k in t.split("\n") if k == "Hello"}
        check("横排块的字行带 \\fnBangers，量词宽用 Bangers（原文字号仍按样式的字体量）",
              g and all("\\fnBangers" in ln for *_, ln in g) and fonts == {"Bangers"}
              and any(f == export.FONT_CN and layout_key in t for f, t in seen for layout_key in ("的",)), (fonts, [ln[-80:] for *_, ln in g]))
        check("FlowOCR Typeset 记下 latin_font", "latin_font=Bangers" in out)
        check("量出来和找不到字体时的替身一样（假字宽都一样）：打提示", any("多半 libass 找不到" in m for m in notes), notes)
        dflt = _vcol_run(en)
        check("不设 latin_font：字行带 \\fnBarlow Condensed；有横排块时 FlowOCR Typeset 照样记默认值（头自描述）",
              _glyphs_of(dflt) and all("\\fnBarlow Condensed" in ln for *_, ln in _glyphs_of(dflt))
              and re.search(r"latin_font=Barlow Condensed$", dflt, re.M) is not None)
        plain = _vcol_run(en, latin_font="")
        check("latin_font 给空：字行不带 \\fn（跟着样式），FlowOCR Typeset 记 latin_font=",
              all("\\fn" not in ln for *_, ln in _glyphs_of(plain)) and re.search(r"latin_font=$", plain, re.M) is not None)
        zh = _vcol_run(_with_text(s, "你好朋友"), latin_font="Bangers")
        check("竖排（有中日韩字）不用 latin_font", all("\\fn" not in ln for *_, ln in _glyphs_of(zh)))
        check("没有横排块、latin_font 是默认：FlowOCR Typeset 不记（这类产物的头逐字节不变）",
              "latin_font" not in _vcol_run(_with_text(s, "你好朋友")))
    w = {(export.TALL, "X", export.METRIC_REF): 0.8, (export.DY, "X", export.METRIC_REF): 0.07}
    check("表里没有的字体：行高换算、竖直偏移按量出来的；没量过退回微软雅黑的；表里有的照表",
          export.h_ratio("X", w) == 1 / 0.8 and export.ink_dy("X", w) == 0.07
          and export.h_ratio("X") == export.FONT_H_RATIO[export.FONT_CN] and export.ink_dy("X", {}) == export.FONT_INK_DY[export.FONT_CN]
          and export.h_ratio(export.FONT_CN, {(export.TALL, export.FONT_CN, export.METRIC_REF): 0.5}) == export.FONT_H_RATIO[export.FONT_CN])
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {export.FONTS_ENV: td}):
        f = export.sub_filter("burn.ass")
        want = Path(td).resolve().as_posix().replace(":", "\\:")
        missing = raises(lambda: (os.environ.__setitem__(export.FONTS_ENV, td + "/nope"), export.sub_filter("a.ass")), SystemExit)
    with patch.dict(os.environ, {export.FONTS_ENV: ""}):
        bare = export.sub_filter("burn.ass")
    mine = export.FONTS_BUNDLED.as_posix().replace(":", "\\:")
    check("FLOWOCR_FONTS：设了加那个 fontsdir（盘符冒号转义、引号包住），不设加随包的字体目录，不是目录报错",
          f == f"subtitles=burn.ass:fontsdir='{want}'" and bare == f"subtitles=burn.ass:fontsdir='{mine}'" and missing, (f, bare))
    from flowocr.output.presets import _overlay as OV
    from flowocr.typeset import core as TS4
    keys = {k for m in re.findall(r'o\.get\("([a-z_]+)"|o\["([a-z_]+)"\]|"([a-z_]+)" (?:not )?in o\b', inspect.getsource(TS4.look_of))
            for k in m if k}
    check("阶段 4 认的选项只有一份（`core.LOOK_OPTIONS`，含 latin_font）：look_of 读的键都在里面，连跑的叠加预设和预览工具按它分",
          keys == set(TS4.LOOK_OPTIONS) and "latin_font" in keys and OV.STAGE4 is TS4.LOOK_OPTIONS, (keys, OV.STAGE4))


def t_bundled_latin_font() -> None:
    """随包的拉丁字体（defaults §1.87）：字体文件在 `export.FONTS_BUNDLED`、族名就是默认的 `latin_font`、`pyproject.toml` 把它打进包、
    OFL 许可和来源说明在 `LICENSES/`（说明里的 sha256 对得上文件）；真起 libass 量：随包目录下找得到它（量出来和找不到字体时的替身不同），不给字体目录时和替身一样、或（系统装了这款字体时）和随包目录下一样。"""
    print("随包的拉丁字体")
    import hashlib
    import os
    import tomllib
    from unittest.mock import patch

    from PIL import ImageFont

    from flowocr.output import export
    from flowocr.paths import CODE_ROOT
    from flowocr.typeset import core as TS
    ttf = sorted(export.FONTS_BUNDLED.glob("*.ttf"))
    check("随包字体目录里只有一个 ttf，族名 = 默认 latin_font、字重 Regular",
          len(ttf) == 1 and ImageFont.truetype(str(ttf[0]), 20).getname() == (export.FONT_LATIN, "Regular"), ttf)
    pd = tomllib.loads((CODE_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"]
    check("pyproject 的 package-data 带上 flowocr/fonts/*.ttf", "fonts/*.ttf" in pd.get("flowocr", []), pd)
    lic, notice = CODE_ROOT / "LICENSES/BarlowCondensed-OFL.txt", CODE_ROOT / "LICENSES/BarlowCondensed-NOTICE.md"
    sha = hashlib.sha256(ttf[0].read_bytes()).hexdigest() if ttf else ""
    check("LICENSES/ 有 OFL 全文和来源说明，说明里的 sha256 对得上随包的文件",
          lic.is_file() and "SIL OPEN FONT LICENSE Version 1.1" in lic.read_text(encoding="utf-8")
          and notice.is_file() and sha and sha in notice.read_text(encoding="utf-8"))
    pairs = [(f, TS.FONT_PROBE) for f in (export.FONT_LATIN, TS.MISSING_FONT)]
    with patch.dict(os.environ, {export.FONTS_ENV: ""}):
        w = export.ink_widths(pairs)
        with patch.object(export, "fonts_dir", lambda: None):
            w0 = export.ink_widths(pairs)
    got = [w[p] for p in pairs]
    check("libass 真量：随包目录下 Barlow Condensed 和替身量出来不同（更窄）；不给字体目录时和替身一样（找不到），"
          "系统里装了这款字体时和随包目录下一样",
          0 < got[0] < got[1] and w0[pairs[0]] in (w0[pairs[1]], got[0]), (got, [w0[p] for p in pairs]))


def t_vertical_timing() -> None:
    """`col` 行的时刻策略（`vertical.col_timing`、`Timing.starts`）和人挪过时的位移（`col_offset` / `moved_where`）、晚出现的元素切段（`core.cut_seg` / `shift_move`）：纯函数逐项核。"""
    print("竖排列：时刻、人挪过的位移、切段")
    from flowocr.typeset import core as TS
    from flowocr.typeset import vertical as V
    rowt = [(0, 1500), (2000, 3500)]
    t = V.col_timing(rowt, 3500, None, 2, 2, "on", True)
    check("竖排、rowt 段数 = 原文列数 = 译文列数：逐列 spans、不用 tw、全字取最晚一列、底板起点是各列首字",
          (t.spans, t.tw, t.full, t.mode, t.src, t.notes) == (rowt, None, 3500, "on", [0, 2000], []), t)
    check("有 spans 时关了打字机也按首字起显（mode on），dim 照用",
          V.col_timing(rowt, 3500, None, 2, 2, "off", True).mode == "on" and V.col_timing(rowt, 3500, None, 2, 2, "dim", True).mode == "dim")
    t = V.col_timing(rowt, 3500, None, 3, 3, "on", True)
    check("rowt 段数 ≠ 原文列数（人改过 box）：不用 rowt、按整条 tw、打提示，原文各列底板从 0 起",
          (t.spans, t.tw, t.full, t.src) == (None, 3500, 3500, [0, 0, 0]) and len(t.notes) == 1 and "原文 3 列" in t.notes[0], t)
    auto, hand = V.col_timing(rowt, 3500, None, 2, 3, "on", False), V.col_timing(rowt, 3500, None, 2, 3, "on", True)
    check("译文列数 ≠ 原文列数：退回 tw；人用 \\N 分过列才打提示，自动分列（一段译文、空译文）不打",
          (auto.spans, auto.tw, auto.notes) == (None, 3500, []) and len(hand.notes) == 1 and "译文 3 列" in hand.notes[0]
          and auto.src == [0, 2000], (auto, hand))
    t = V.col_timing(rowt, 3500, None, 2, None, "on", False)
    check("横排：整块一段，最早一列的首字到最晚一列的全字", (t.spans, t.full, t.mode) == ([(0, 3500)], 3500, "on"), t)
    t = V.col_timing(None, None, 900, 2, 2, "dim", True)
    check("人写的 \\k：不改时刻（spans、tw 都没有）、全字是 \\k 的、打字机方式照预设",
          (t.spans, t.tw, t.full, t.mode) == (None, None, 900, "dim"), t)
    t = V.col_timing(rowt, None, 900, 2, 2, "on", True)
    check("人写的 \\k 且有 rowt：译文不用 rowt（没有 spans），原文各列的底板起点仍是 rowt 的首字",
          (t.spans, t.tw, t.full, t.src, t.notes) == (None, None, 900, [0, 2000], []), t)
    check("不打字（没有 rowt / tw / \\k）：off", V.col_timing(None, None, None, 2, 2, "on", False).mode == "off")

    def glyph(unit, *times):
        return V.Glyph(0, 0, [("ch", "字", x) for x in times], 10, "", None, None, unit)
    gl = [glyph(0, 0, 300), glyph(1, 900, 600)]
    on = V.col_timing(None, 1000, None, 2, 2, "on", False)
    check("底板起点（没有 spans）：逐字显出时译文各列取这一列最早的字，dim 时都是 0；后面接原文各列",
          on.starts(gl, 2) == [0, 600, 0, 0] and V.col_timing(None, 1000, None, 2, 2, "dim", False).starts(gl, 2) == [0, 0, 0, 0],
          on.starts(gl, 2))
    check("底板起点（有 spans）：取各列的首字", V.col_timing(rowt, 3500, None, 2, 2, "on", True).starts([], 2) == [0, 2000, 0, 2000])

    was = TS.parse_was("pos:100 200|fs:96|an:5")
    half = [V.col_offset(was, "100.5,231.5", None), V.col_offset(was, None, "100.5,200.5,120.5,201.5")]
    tops = [float(re.search(r"\\pos\([-\d.]+,([-\d.]+)\)", V.moved_where(0, y, half[0]))[1]) for y in (100.0, 131.0)]
    check("半像素的位移取整一次：各块平移同样多，在整数边界上拼严的底板不错开一像素",
          all(v == int(v) for q in half for v in q[1:5] if isinstance(v, float)) and tops[1] - tops[0] == 31, (half, tops))
    from flowocr.output import layout as LY
    seg = (0, 1_000_000, (10.5, 20.5), (10.5, 60.5))
    auto = [re.search(r"\\move\(([-\d.]+),([-\d.]+),[-\d.]+,([-\d.]+)", LY.pos_tag(0.0, y, seg, (0.0, 0.0))) for y in (100.0, 131.0)]
    check("自动轨迹截段插值到半像素：同一条的各块平移量先取整、平移同样多（拼严的底板不错开一像素）",
          all(auto) and float(auto[1][2]) - float(auto[0][2]) == 31 and float(auto[1][3]) - float(auto[0][3]) == 31, [a_[0] for a_ in auto if a_])
    early, late = LY.pos_tag(0.0, 100.0, seg, (0.0, 0.0)), LY.pos_tag(0.0, 100.0, seg, (0.0, 0.0), 500_000)
    from flowocr.output import export as EX
    check("晚出现的元素的平移按写进 ASS 的起点差算：33.333 ms 和 50 ms 起的两条写成 0.03 / 0.05 s，差 20 ms（不是 16.667 ms）",
          (EX.ass_cs(50_000) - EX.ass_cs(33_333)) * 10 == 20 and EX.ass_time(33_333).endswith(".03"), EX.ass_time(33_333))
    check("晚出现、从段中间切开的元素：\\move 沿用整段的端点、起止时刻减去晚的那段（起点为负），和先出现的同一条插值",
          early.split(",")[:4] == late.split(",")[:4] and late.endswith(",-500,500)") and early.endswith(",0,1000)"), (early, late))
    d = V.col_offset(was, "130,250", None)
    check("人挪了 \\pos：位移 = 新 \\pos − was 的 pos，元素平移这么多",
          d == ("pos", 30, 50) and V.moved_where(10, 20, d) == "\\pos(40,70)", d)
    d = V.col_offset(was, None, "110,200,310,220")
    check("人写了不带时刻的 \\move：起止点各减 was 的位置，生成的 \\move 也不带时刻（整条）",
          V.moved_where(10, 20, d) == "\\move(20,20,220,40)", V.moved_where(10, 20, d))
    d = V.col_offset(TS.parse_was("move:100 200 300 200 0 6000|fs:96"), None, "100,200,500,200,500,4000")
    check("带时刻的 \\move（原来在动的按 was 的 move 起点算位移）：时刻照抄",
          V.moved_where(10, 20, d) == "\\move(10,20,410,20,500,4000)", V.moved_where(10, 20, d))
    check("cut_seg：运动的一段从中间切开，起点按时间插值、止点不变；不动的段只改起点",
          TS.cut_seg((0, 4_000_000, (1500, 100), (1100, 100)), 2_000_000) == (2_000_000, 4_000_000, (1300.0, 100.0), (1100, 100))
          and TS.cut_seg((0, 4_000_000, None, None), 1_000_000) == (1_000_000, 4_000_000, None, None))
    check("shift_move：不带时刻的 \\move 从 a 毫秒切开 → 时刻 (−a, 时长−a)（libass 照算进度，ffmpeg 渲帧核过）；这一段之前已走完的换成终点的 \\pos",
          TS.shift_move("\\move(0,100,300,100)", 2000, 6000) == "\\move(0,100,300,100,-2000,4000)"
          and TS.shift_move("\\move(0,100,300,100,0,1000)", 2000, 6000) == "\\pos(300,100)")


def _moves(text: str, kind: str = "plate") -> list[tuple[str, str, list[float]]]:
    """生成的底板（`kind=plate`）或字行的 (起, 止, 位置 tag 的数)。"""
    out = []
    for ln in text.splitlines():
        if not ln.startswith("Dialogue:") or ",fo-fx" not in ln or ((",fo-fx|plate," in ln) != (kind == "plate")):
            continue
        m = re.search(r"\\(?:pos|move)\(([^)]*)\)", ln)
        f = ln.split(",", 9)
        out.append((f[1], f[2], [float(v) for v in m[1].split(",")]))
    return out


def t_vertical_paths() -> None:
    """`col` 行在 `emit` 里的几条路端到端走一遍：在动的行 + 晚出现的列、人写的 \\move + 晚出现的列、人写的 \\k、dim、横竖混排阶段 3 → 4、
    空译文、写不下（最后一列出画面 + 提示）；横排块贴着画面右沿；N 类小改（提示只在人分过列时打、非 col 行的 flow 提示、dev 区域号的出现时刻）。"""
    print("竖排列：在动、人挪过、\\k、dim、混排、空译文、写不下、贴边")
    from dataclasses import replace

    from flowocr.output import export, layout
    from flowocr.output import script as SC
    from flowocr.typeset import vertical as V
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        typed = _vcol_script([_vcol_items(typed=True)], d)
        # 1. 在动的 col 行（path）+ 第二列晚 2 s 出现：那块底板从 2 s 起，起点是轨迹在 2 s 时的位置（cut_seg 插值）。
        #    阶段 3 不给在动的条目写 rowt（`script.row_times`），这里手加（人在字幕稿里也能写；按 tw 逐字显出时晚出现的列走同一条路）
        path = [(0, list(_VCOL_A)), (4_000_000, [_VCOL_A[0] - 400, _VCOL_A[1], _VCOL_A[2] - 400, _VCOL_A[3]])]
        moving = _vcol_script([replace(_vcol_items(typed=True), boxes=path)], d).replace(";plate;", ";plate;rowt=0+1500|2000+3500;", 1)
        moving = _vcol_run(moving, plate="src")
        still = {tuple(r[:2]) for r, _ in _plates_of(_vcol_run(typed, plate="src"))}
        late = [m for m in _moves(moving) if m[0] == "0:00:02.00"]
        bx, by = next((x, y) for x, y in still if x < 1400)
        check("在动 + 晚出现的列：第二列底板从 2 s 切开，\\move 沿用整段的端点（0 → −400 px）、时刻是 −2000 到 2000 ms（切开时正走到 −200 px，和第一列同一条插值）",
              len(late) == 1 and late[0][1] == "0:00:04.00" and late[0][2] == [bx, by, bx - 400, by, -2000, 2000], (late, still))
        odd = [(33_333, list(_VCOL_A)), (4_000_000, [_VCOL_A[0] - 400, _VCOL_A[1], _VCOL_A[2] - 400, _VCOL_A[3]])]
        moving_odd = _vcol_run(_vcol_script([replace(_vcol_items(typed=True), boxes=odd)], d)
                               .replace(";plate;", ";plate;rowt=0+1500|2000+3500;", 1), plate="src")
        late_odd = [m for m in _moves(moving_odd) if m[0] == "0:00:02.00"]
        check("轨迹段从 33.333 ms 起（写成 0.03 s）、第二列 2 s 出现：\\move 按写出来的起点差 1970 ms 平移（不是 1966.667 ms）",
              len(late_odd) == 1 and late_odd[0][2][4:] == [-1970, 1996], late_odd)
        check("在动 + 晚出现的列：第一列底板 0–4 s 走、4–6 s 停在终点，第二列 2–4 s 走、4–6 s 停",
              sorted((a, b) for a, b, _ in _moves(moving)) == [("0:00:00.00", "0:00:04.00"), ("0:00:02.00", "0:00:04.00"),
                                                              ("0:00:04.00", "0:00:06.00"), ("0:00:04.00", "0:00:06.00")], _moves(moving))

        # 2. 人写的 \move（不带时刻）+ 晚出现的列：盖译文的底板跟着 \move 走，晚出现那块的 \move 时刻换成 (−2000, 4000)
        given = _with_text(typed, "甲乙丙\\N丁戊己")
        line = next(ln for ln in given.splitlines() if ";col;" in ln)
        px, py = (float(v) for v in re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", line).groups())
        mv = given.replace(line, line.replace(re.search(r"\\pos\([^)]*\)", line)[0], "\\move(%g,%g,%g,%g)" % (px + 100, py, px + 300, py), 1))
        base = {m[0]: m[2] for m in _moves(_vcol_run(given, plate="text"))}
        got = _moves(_vcol_run(mv, plate="text"))
        lp = [m for m in got if m[0] == "0:00:02.00"]
        ep = [m for m in got if m[0] == "0:00:00.00"]
        b2, b1 = base.get("0:00:02.00"), base.get("0:00:00.00")
        check("人写的 \\move + 晚出现的列：第二列的译文底板从 2 s 起，\\move 起止点 = 原位置 +100 / +300 px，时刻 (−2000, 4000)",
              b2 is not None and len(lp) == 1 and lp[0][2] == [b2[0] + 100, b2[1], b2[0] + 300, b2[1], -2000, 4000], (lp, b2))
        check("人写的 \\move：从 0 起的第一列底板和各个字的 \\move 不带时刻（整条）",
              b1 is not None and len(ep) == 1 and ep[0][2] == [b1[0] + 100, b1[1], b1[0] + 300, b1[1]]
              and all(len(v) == 4 for _, _, v in _moves(_vcol_run(mv, plate="text"), "text")), (ep, b1))

        # 3a. 人写的 \k：tw / rowt 作废，按 \k 逐字显出；译文列的底板从这一列最早的字起
        k = _vcol_run(_with_text(typed, "{\\k30}甲乙丙{\\k30}丁戊己\\N{\\k30}庚辛壬"), plate="text")
        times = {g: int(m[1]) for *_, g, ln in _glyphs_of(k) if (m := re.search(r"\\t\((\d+),", ln))}
        check("人写的 \\k：第 1、2、3 个音节在 0 / 300 / 600 ms 出现（不按 rowt 的 2000 ms）",
              [times.get(c) for c in "甲丁庚"] == [0, 300, 600], times)
        check("人写的 \\k：第二列的译文底板从这一列最早的字（600 ms）起",
              sorted(a for a, _, _ in _moves(k)) == ["0:00:00.00", "0:00:00.60"], _moves(k))
        # 3b. dim：列在首字前全透明、全字前半透明
        dim = {g: ln.split(",", 9)[9].split("}", 1)[1] for *_, g, ln in _glyphs_of(_vcol_run(given, typewriter="dim"))}
        check("dim：第一列整列半透明到 1500 ms，第二列 2000 ms 前全透明、3500 ms 前半透明",
              dim.get("甲", "").startswith("{\\alpha&H80&\\t(1500,1501,\\alpha&H00&)}")
              and dim.get("丁", "").startswith("{\\alpha&HFF&\\t(2000,2001,\\alpha&H80&)\\t(3500,3501,\\alpha&H00&)}"), dim)
        # 3c. 横竖混排的条目阶段 3 → 4：横排那条照普通行画，竖排那条逐字画、第二列 2 s 起
        mixed = _vcol_script([_vcol_items(mixed=True, typed=True)], d)
        out = _vcol_run(mixed)
        gs = _glyphs_of(out)
        hz = [g for *_, g, _ in gs if "横" in g]
        vt = {g: ln for *_, g, ln in gs if len(g) == 1}
        check("横竖混排阶段 3 → 4：横排一行一条（整行的字）、竖排 12 个字各一条，第二列首字 2000 ms 出现",
              len(hz) == 1 and hz[0] == "横排的字幕" and len(vt) == 12 and "\\t(2000,2001," in vt.get("き", ""), (hz, len(vt)))

        # 5. 空译文：只有盖原文的底板，没有字，不报错、不打 rowt 对不上的提示
        for flow in ("auto", "v"):
            notes: list = []
            e = _vcol_run(_with_text(typed, ""), notes, flow=flow)
            pl = [r for r, _ in _plates_of(e)]
            check(f"空译文（flow={flow}）：没有字，底板盖全原文两列，不打 rowt 的提示",
                  not _glyphs_of(e) and pl and all(_covered(c, pl) for c in (_VCOL_A, _VCOL_B)) and not any("rowt" in m for m in notes),
                  (pl, notes))
        notes = []
        _vcol_run(_with_text(typed, "甲乙丙丁戊己庚辛\\N壬癸子丑寅卯辰巳\\N午未申酉戌亥天地人"), notes)
        auto_notes: list = []
        _vcol_run(_with_text(typed, "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥天地人"), auto_notes)
        check("人用 \\N 分了 3 段（原文 2 列）打 rowt 对不上的提示；一段译文自动分成 3 列不打",
              any("译文 3 列" in m for m in notes) and not any("rowt" in m for m in auto_notes), (notes, auto_notes))

        # 6. 一列原文 + 很长的译文：往左加列到画面左沿，还写不下就最后一列出画面 + 提示
        one = _vcol_script([SC.part(_vcol_items(typed=True), [0])], d)
        notes = []
        far = _vcol_run(_with_text(one, "甲乙丙丁戊己庚辛壬癸" * 80), notes)
        xs = sorted({x for x, *_ in _glyphs_of(far)})
        check("一列原文 + 800 字译文：往左加列直到左沿（最左一列不出画面），写不下打提示",
              xs and xs[0] - (_VCOL_A[2] - _VCOL_A[0]) / 2 >= layout.EDGE_PAD and any("写不下" in m for m in notes), (xs[:2], notes))
        w = fake_widths([("f", x) for x in (*layout.COL_INK_KEYS, *layout.EM_KEYS)])
        cells = V.cells_of([("ch", c, None) for c in "甲乙丙丁戊己庚辛壬癸" * 80], "f", w)
        src = [list(_VCOL_A)]
        size, cols, sl, ok = V.fit_columns(cells, None, src, 96, False, 1080, "f", w)
        lens = [sum(V.cell_len(c, size, "f", w) for c in col) for col in cols]
        check("fit_columns 写不下：最小字号、能加的列都加了（再加一列就出左沿）、前几列在列长内、最后一列超出列长",
              not ok and size == V.min_size(96) and len(cols) == len(sl) and V.slots(src, 1080, True, len(sl)) is None
              and all(n <= s.cap + 0.5 for n, s in zip(lens[:-1], sl)) and lens[-1] > sl[-1].cap, (size, len(cols), lens[-2:]))

        # N 类：非 col 行的 flow 打提示；dev 的区域号和最早出现的那块底板一起出现
        notes = []
        _vcol_run("\n".join(ln.replace("fo:", "fo:flow=v;", 1) if ln.startswith("Dialogue:") and ";col;" not in ln else ln
                            for ln in mixed.splitlines()) + "\n", notes)
        check("flow 写在不是 col 的行上：打提示", any("flow 只管" in m for m in notes), notes)
        lateall = _vcol_run(typed.replace("rowt=0+1500|2000+3500", "rowt=1000+1500|2000+3500"), label=True)
        lab = [ln.split(",")[1] for ln in lateall.splitlines() if ln.startswith("Dialogue:") and "\\an9" in ln and "\\bord1" in ln]
        check("dev 的区域号：col 行最早的列 1 s 才出现时，区域号也从 1 s 起", lab == ["0:00:01.00"], lab)

    # 4. 横排块贴着画面右沿、英文很长：每行按步进宽（墨迹 + 两侧留白）居中画出来的墨迹都在 [EDGE_PAD, W − EDGE_PAD] 里
    words_s = "Unbelievably extraordinary circumstances surrounded everybody yesterday afternoon downtown".split()
    wd = {("f", t): 0.5 * len(t) for t in words_s}
    wd.update({(export.SIDE, "f", t): (0.06, 0.06) for t in words_s})
    wd.update({("f", "xx"): 1.0, ("f", V.SPACE_KEYS[1]): 3.5})
    words = [[("ch", c, None) for c in t] for t in words_s]
    W = 1920
    size = 60
    lines, centers, rect, _rows = V.block(words, [[1790, 100, 1900, 400]], size, "f", wd, W, 1080)
    sp = V.space_unit("f", wd) * size
    ink = []
    for ln, (cx, _) in zip(lines, centers):
        ts_ = [V.word_text(x) for x in ln]
        adv = sum((wd[("f", t)] + sum(wd[(export.SIDE, "f", t)])) * size for t in ts_) + sp * (len(ts_) - 1)
        ink.append((cx - adv / 2 + wd[(export.SIDE, "f", ts_[0])][0] * size, cx + adv / 2 - wd[(export.SIDE, "f", ts_[-1])][1] * size))
    check("横排块贴着右沿：块的矩形和每行按步进宽画出来的墨迹都在 [EDGE_PAD, W − EDGE_PAD] 里（只按墨迹宽估时冲出右沿）",
          len(lines) > 1 and layout.EDGE_PAD - 1e-6 <= rect[0] and rect[2] <= W - layout.EDGE_PAD + 1e-6
          and all(layout.EDGE_PAD - 0.5 <= a and b <= W - layout.EDGE_PAD + 0.5 for a, b in ink), (rect, ink))


def _tried(fn):
    """`fn()` 的结果；抛了就是异常本身（守卫要在改之前也跑得完、报 FAIL 而不是中断）。"""
    try:
        return fn()
    except Exception as e:      # noqa: BLE001
        return e


def t_vertical_edits() -> None:
    """人在字幕稿里改过的 `col` 行（验收第 2 轮）：手写 `\\k` 时原文列的底板和擦除仍从各列首字起；手写 `\\move` + 晚出现的列 + 底板取色
    （负的 `\\move` 时刻）能读能重画；删掉 `\\pos` 回按原列摆、坐标坏了报带行号的错；改译文 `\\fs` 不扩大擦除矩形；
    同时在屏的横排块最长单词放不下时一组一起缩、仍同一字号。"""
    print("竖排列：人改过的 \\k、\\move、\\pos、\\fs，横排块同组字号")
    from flowocr.burn import plates as BP
    from flowocr.output import layout
    from flowocr.typeset import platecolor as PC
    from flowocr.typeset import vertical as V
    pd = layout.plate_pad(96)

    def pad(r):
        return tuple(round(v) for v in (r[0] - pd, r[1] - pd, r[2] + pd, r[3] + pd))
    cols = [pad(c) for c in (_VCOL_A, _VCOL_B)]
    with tempfile.TemporaryDirectory() as td:
        typed = _vcol_script([_vcol_items(typed=True)], Path(td))
        line = next(ln for ln in typed.splitlines() if ";col;" in ln)
        pos = re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", line)

        # B1：手写 \k 让 rowt 不再管译文的节奏，但原文列的底板、src 擦除仍从各列首字（rowt）起
        for name, body in (("竖排", "{\\k30}甲乙丙\\N{\\k30}丁戊己"), ("横排", "{\\k30}peel \\N{\\k30}just one")):
            out = _tried(lambda: _vcol_run(_with_text(typed, body), plate="src"))
            starts = sorted(ln.split(",")[1] for _, ln in _plates_of(out)) if isinstance(out, str) else out
            P = BP.load(out, (1920, 1080))[0] if isinstance(out, str) else None
            er = [P.at(t)[1] for t in (1.0, 2.0 - BP.LEAD - 0.01, 3.0)] if P else []    # `at` 的时刻只增不减
            check(f"手写 \\k（{name}）+ src：两列原文的底板从 0 / 2 s 起，擦除到 2 s − LEAD 之前只有第一列、3 s 时两列（阶段 5 照底板行的起点 − LEAD）",
                  starts == ["0:00:00.00", "0:00:02.00"] and er[:2] == [cols[:1]] * 2 and sorted(er[2]) == sorted(cols), (starts, er))
        k = _vcol_run(_with_text(typed, "{\\k30}甲乙丙\\N{\\k30}丁戊己"), plate="rows")
        times = {g: int(m[1]) for *_, g, ln in _glyphs_of(k) if (m := re.search(r"\\t\((\d+),", ln))}
        check("手写 \\k + rows：译文仍按 \\k 出（甲 0、丁 300 ms），第二列那块底板从译文首字 300 ms 起（早于原文列的 2 s）",
              times.get("甲") == 0 and times.get("丁") == 300 and sorted(ln.split(",")[1] for _, ln in _plates_of(k)) == ["0:00:00.00", "0:00:00.30"],
              (times, [ln.split(",")[1] for _, ln in _plates_of(k)]))

        # 普通横排行写了 \k、rowt 又被人改坏：rowt 不用也不解析，整份稿照常生成（只有 col 行要它定原文列的起点）
        mixed = _vcol_script([_vcol_items(mixed=True, typed=True)], Path(td))
        hz = next(ln for ln in mixed.splitlines() if ln.startswith("Dialogue:") and ";col;" not in ln)
        head, body = hz.split(",", 9)[:9], hz.split(",", 9)[9]
        eff = re.sub(r";rowt=[^;,]*", "", head[8]) + ";rowt=0+|2000+3500"
        bad = ",".join(head[:8] + [eff]) + "," + body[:body.index("}") + 1] + "{\\k30}横排{\\k30}的字幕"
        got = _tried(lambda: _vcol_run(mixed.replace(hz, bad)))
        check("普通横排行：手写 \\k + 人改坏的 rowt（0+|2000+3500）照常生成，不报错", isinstance(got, str) and "横排" in got, got if not isinstance(got, str) else "")

        # B2：手写 \move + 晚出现的列：切段后的 \move 时刻是负的，取色器 / 阶段 5 读得出、重画小格时照抄
        given = _with_text(typed, "甲乙丙\\N丁戊己")
        gl = next(ln for ln in given.splitlines() if ";col;" in ln)
        px, py = (float(v) for v in re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", gl).groups())
        mv = given.replace(gl, gl.replace(re.search(r"\\pos\([^)]*\)", gl)[0], "\\move(%g,%g,%g,%g)" % (px + 100, py, px + 300, py), 1))
        evs = [PC.parse(ln) for ln in _vcol_run(mv, plate="text").splitlines() if ",fo-fx|plate," in ln]
        late = next((e for e in evs if e.start == 2.0), None)
        at = _tried(lambda: late.rect_at(2.0)) if late else None
        mv_args = [float(v) for v in re.search(r"\\move\(([^)]*)\)", late.text)[1].split(",")] if late else []
        want = mv_args[0] + (mv_args[2] - mv_args[0]) * 2000 / 6000 if len(mv_args) == 6 else None
        check("手写 \\move + 晚出现的列：底板行的 \\move(…,−2000,4000) 读得出，2 s（行首）时在起止点之间 1/3 处",
              isinstance(at, tuple) and want is not None and abs(at[0] - want) < 1e-6 and mv_args[4:] == [-2000, 4000], (at, mv_args))
        cell = _tried(lambda: PC.cell_text(late, 10, 20, 30, 40, "\\1c&H808080&")) if late else None
        check("底板取色重画小格：负的 \\move 时刻照抄、起止点一起平移", isinstance(cell, str) and ",-2000,4000)" in cell, cell)
        P = _tried(lambda: BP.load(_vcol_run(mv, plate="text"), (1920, 1080))[0].at(3.0))
        check("阶段 5 读手写 \\move 的底板（负时刻）不报错", isinstance(P, tuple), P)

        # B3：删掉 col 行的 \pos：回按原列摆（同没挪过），坐标坏了报带行号的错
        notes: list = []
        gone = _tried(lambda: _vcol_run(typed.replace(pos[0], "", 1), notes))
        check("删掉 col 行的 \\pos：按原列摆（和没改时的字、底板相同），打提示",
              isinstance(gone, str) and _glyphs_of(gone) == _glyphs_of(_vcol_run(typed))
              and _plates_of(gone) == _plates_of(_vcol_run(typed)) and any("没有 \\pos" in m for m in notes), (gone, notes))
        for bad in ("\\pos(100)", "\\move(1,2,3)"):
            e = _tried(lambda: _vcol_run(typed.replace(pos[0], bad, 1)))
            check(f"col 行的 {bad} 坐标不全：报 ValueError，指明源行号", isinstance(e, ValueError) and "第 " in str(e) and "行" in str(e), e)

        # S1：改译文的 \fs 不扩大原文的擦除（边距按原文的字号）
        big = _tried(lambda: _vcol_run(typed.replace("\\fs96", "\\fs180", 1), plate="src"))
        er = BP.load(big, (1920, 1080))[0].at(3.0)[1] if isinstance(big, str) else big
        check("译文 \\fs96 → 180：src 擦除矩形还是按原文字号外扩的原列", isinstance(er, list) and sorted(er) == sorted(cols), er)

    # S2：同组字号先按每块最长单词的上限压，组内一定同一字号；到下限还放不下的逐块标出
    for name, sizes, caps, want in (("中位数不超过各块最长单词的上限（60 / 60、上限 inf / 50.4 → 50，两块都放得下）", [60, 60], [float("inf"), 50.4], (50, [True, True])),
                                     ("上限低于中位数的 75% 时停在 75%（60 → 45），放不下的那块标 False", [60, 64, 40], [float("inf"), 30.0, 100.0], (45, [True, False, True])),
                                     ("上限都够时就是中位数", [50, 52, 70], [1e9] * 3, (52, [True] * 3))):
        got = _tried(lambda: V.shared_size(sizes, caps))
        check("同组字号：" + name, got == want, got)
    with tempfile.TemporaryDirectory() as td:
        pair = _vcol_item([([1500, 100, 1600, 700], "あいうえおか", 0), ([60, 100, 160, 640], "きくけこさし", 0)])
        ps = _vcol_script([pair], Path(td))
        bodies = iter(["Dog person", "Pneumonoultramicroscopicsilicovolcanoconiosis"])
        en = "\n".join((ln.split("}", 1)[0] + "}" + next(bodies)) if ln.startswith("Dialogue:") and ";col" in ln else ln
                       for ln in ps.splitlines()) + "\n"
        got: dict[bool, set[int]] = {True: set(), False: set()}
        notes: list = []
        for _, _, g, ln in _glyphs_of(_vcol_run(en, notes)):
            got["Pneumono" in g].add(int(re.search(r"\\fs(\d+)", ln)[1]))
        check("横排：同时在屏的两块里一块有长单词要缩字号，两块一起缩、仍同一字号；到最小字号还放不下的那块打提示（只那一块）",
              len(got[True]) == 1 and got[True] == got[False] and sum("最长的词" in m for m in notes) == 1, (got, notes))


@fixed_pad
def t_plate_model() -> None:
    """底板拆成原文 / 译文 / 形状三项（owner 2026-12-12，底板模型计划）：选项契约、旧写法展开、修整齐；抹原文的擦除标记由各节的合成稿在 `_erase_twin` 里逐份当场对照。"""
    print("底板模型：原文 / 译文 / 形状")
    from unittest.mock import patch

    from flowocr.output import export
    from flowocr.output import layout as LY
    from flowocr.output import script as SC
    from flowocr.typeset import core as TS
    from flowocr.typeset import grow as GR

    lk = lambda **o: TS.look_of("default", o)[0]                         # noqa: E731
    d0, er, er_tr = lk(), lk(plate_src="erase"), lk(plate_src="erase", plate_tr="on")
    check("默认：遮原文、译文垫底、逐行，不透明度 94%（α 0x0F）；抹原文：不画底板、写擦除标记、译文底板默认关，打开时 30%（α 0xB3）",
          (d0.plate, d0.alpha, d0.erase, d0.tidy) == ("rows", 0x0F, False, False)
          and (er.plate, er.erase, er.alpha) == ("none", True, 0xB3) and (er_tr.plate, er_tr.alpha) == ("text", 0xB3), (d0, er, er_tr))
    check("旧 plate= 照旧：五个值展开后画法和原来一样；展开出的三项都算用户给的，新选项逐项覆盖（plate=rows + plate_src=erase 仍垫译文）",
          all(lk(plate=v).plate == v for v in LY.PLATE_MODES) and lk(plate="rows", plate_src="erase").plate == "text"
          and lk(plate="src", plate_shape="block").plate == "srcbox", [lk(plate=v).plate for v in LY.PLATE_MODES])
    check("三项推画法：只盖原文一整块是 srcbox，原文不遮、译文不垫是 none；修整齐用逐行的几何另记 tidy",
          lk(plate_tr="off", plate_shape="block").plate == "srcbox" and lk(plate_src="keep", plate_tr="off").plate == "none"
          and (lk(plate_shape="tidy").plate, lk(plate_shape="tidy").tidy) == ("rows", True)
          and lk(plate_src="keep", plate_shape="block").plate == "textbox"
          and (lk(plate_src="erase", plate_shape="block").plate, lk(plate_src="erase", plate_shape="block").block) == ("none", True))
    check("不透明度换 α：⌊255 × (100 − 不透明度) / 100 + 0.5⌋（94 → 0x0F、30 → 0xB3、0 → 0xFF、100 → 0）；plate_alpha 照旧（ASS 的 α）",
          [TS.alpha_of(v) for v in (94, 30, 0, 100, "50")] == [0x0F, 0xB3, 0xFF, 0, 0x80] and lk(plate_alpha="0x40").alpha == 0x40
          and lk(plate_opacity=80).alpha == 0x33)
    check("选项写错报错：plate_alpha 与 plate_opacity 同给、不透明度出界、plate 写内部才有的 none / srcbox、抹原文配底板取色",
          raises(lambda: lk(plate_alpha=0x20, plate_opacity=90), ValueError) and raises(lambda: lk(plate_opacity=101), ValueError)
          and raises(lambda: lk(plate="none"), ValueError) and raises(lambda: lk(plate="srcbox"), ValueError)
          and raises(lambda: lk(plate_src="erase", plate_color="on"), ValueError) and raises(lambda: lk(plate_fill="12345"), ValueError))
    check("底色：plate_fill 写 RRGGBB（可带 #），存成 ASS 的 BBGGRR；dev 预设抹原文时也按 30%",
          lk(plate_fill="#123456").fill == "563412" and lk(plate_fill="abcdef").fill == "EFCDAB"
          and TS.rgb_of("563412") == "123456" and TS.look_of("dev", {"plate_src": "erase"})[0].alpha == 0xB3)

    # ---- 修整齐（layout.tidy） ----
    half = [[100, 0, 600, 40], [100, 40, 590, 80], [100, 80, 300, 120]]
    got = LY.tidy(half, 40)
    check("修整齐：两行半左对齐——左沿都齐，前两行右沿对齐到较长那行，第三行半截单独收（台阶）；不改传入的",
          got == [[100, 0, 600, 40], [100, 40, 600, 80], [100, 80, 300, 120]] and half[1][2] == 590, got)
    mid = LY.tidy([[100, 0, 900, 40], [120, 40, 880, 80], [400, 80, 600, 120]], 40)
    check("修整齐：居中的几行同一条规则——宽度相近的两边一起对齐，短的一行在中间收窄",
          mid == [[100, 0, 900, 40], [100, 40, 900, 80], [400, 80, 600, 120]], mid)
    stair = LY.tidy([[0, 0, 100, 10], [0, 10, 108, 20], [0, 20, 116, 30], [0, 30, 124, 40]], 10)
    check("修整齐：和组内极值比、不和相邻那块比——0 / 0.8 / 1.6 / 2.4 个字宽的台阶分成两组，不一路扩到最宽",
          [r[2] for r in stair] == [108, 108, 124, 124], stair)
    gap = LY.tidy([[0, 0, 100, 40], [0, 50, 100, 90]], 40)
    over = LY.tidy([[0, 0, 100, 50], [0, 40, 100, 90]], 40)
    far = LY.tidy([[0, 0, 100, 40], [50, 200, 300, 240]], 40)
    check("修整齐：簇内的竖直缝从中间合上；已经交叠的（读音块）不动；隔得远（缝超过阈值）的不算一簇、不对边",
          gap == [[0, 0, 100, 45], [0, 45, 100, 90]] and over == [[0, 0, 100, 50], [0, 40, 100, 90]]
          and far == [[0, 0, 100, 40], [50, 200, 300, 240]], (gap, over, far))

    # 打字机：修过的那块全字出现时贴满，切成两块的仍不重叠
    static = [0, 0, 200, 40]
    clips = GR.row_clips(static, [(50, GR.ramp(0, 1000, 60, 150)), (20, GR.ramp(0, 1000, 30, 120))], 1000)
    one = GR.row_clips(static, [(50, GR.ramp(0, 1000, 60, 150))], 1000)
    early = [_clip_at(c, 500) for c in clips]
    check("修整齐的打字机底板：全字出现的时刻左块变成 [静态左沿, 切点]、右块 [切点, 静态右沿]，拼起来正好是静态矩形、不重叠；"
          "只有一块时变成整个静态矩形；之前照常跟着字长",
          [_clip_at(c, 1500) for c in clips] == [(0, 0, 50, 40), (50, 0, 200, 40)] and _clip_at(one[0], 1500) == (0, 0, 200, 40)
          and early[0][0] == 20 and early[1][2] < 200, ([_clip_at(c, 1500) for c in clips], early))

    # 阶段 4 整条走一遍：三行原文（不翻译），左对齐
    doc = {"size": [1920, 1080], "frame_us": 500_000, "meta": {"src_fps": 30.0}}
    rows = [[100, 300, 700, 340], [100, 345, 690, 385], [100, 390, 400, 430]]
    texts = ["第一行原文字很长", "第二行原文字也长", "三行"]
    evs = [{"id": i, "box": r, "t_start": 0, "t_end": 6_000_000, "region": 0, "text": t, "t_full_sampled": 2_000_000}
           for i, (r, t) in enumerate(zip(rows, texts))]
    it = SC.Item(0, 6_000_000, rows, texts, "line", events=evs, region=0, align="left")
    with tempfile.TemporaryDirectory() as td, patch.object(export, "ink_widths", fake_widths):
        SC.export_script(Path(td) / "t.script.ass", [it], doc)
        text = (Path(td) / "t.script.ass").read_text(encoding="utf-8")
    flat = [r for r, _ in _plates_of(_vcol_run(text, typewriter="off", tidy=True))]
    plain = [r for r, _ in _plates_of(_vcol_run(text, typewriter="off"))]
    grown = _plates_of(_vcol_run(text, typewriter="on", tidy=True))
    finals = sorted({_clip_at(ln.split(A_DEF, 1)[1], 6000) for _, ln in grown if "\\clip" in ln})
    def tiled(r):                                     # 这一行（按上下沿）全字后的各块：从左沿起首尾相接，到右沿止
        ps = sorted(c for c in finals if (c[1], c[3]) == (r[1], r[3]))
        return bool(ps) and ps[0][0] == r[0] and ps[-1][2] == r[2] and all(a[2] == b[0] for a, b in zip(ps, ps[1:]))
    per = [r for r, _ in _plates_of(_vcol_run(text.replace(";plate;", ";plate;plate_shape=tidy;"), typewriter="off"))]
    legacy = [r for r, _ in _plates_of(_vcol_run(text.replace(";plate;", ";plate=rows;"), typewriter="off", tidy=True))]
    check("逐行修整齐：整份逐行、这一行写 ;plate_shape=tidy 的同整份修整齐；整份修整齐、这一行写旧值 ;plate=rows 的不修",
          per == flat and legacy == plain, (per, legacy))
    check("阶段 4 修整齐：块数同逐行；左沿都齐、上下相接；打字机行全字出现后，每一行的各块从修过的左沿首尾相接拼到修过的右沿",
          len(flat) == len(plain) == 3 and len({r[0] for r in flat}) == 1 and all(a[3] == b[1] for a, b in zip(flat, flat[1:]))
          and flat != plain and all(tiled(r) for r in flat), (plain, flat, finals))


def t_tilt() -> None:
    """倾斜的一块字（倾斜角计划）：整块角度按事件的 `rbox` 加权、小于噪声的当 0；摆正的行框绕中心转回去落回检测到的位置；阶段 3 的 tracks 条目带上。"""
    print("tilt 整块倾斜与摆正的行框")
    import math
    from flowocr.analyze import tilt as TL
    from flowocr.artifacts import tracksio
    from flowocr.output import script as SC

    def turn(p, c, deg):                   # 绕 c 逆时针转 deg 度（画面 y 朝下）
        a = math.radians(deg)
        dx, dy = p[0] - c[0], p[1] - c[1]
        return (c[0] + dx * math.cos(a) + dy * math.sin(a), c[1] - dx * math.sin(a) + dy * math.cos(a))

    def block(deg, pivot=(900.0, 500.0), widths=(600, 560, 300), h=50, pitch=70, x0=600):
        """摆正时左对齐的几行，绕 pivot 转 deg 度：返回 (外接正框, rbox) 每行一个。"""
        out = []
        for k, w in enumerate(widths):
            u = (x0 + w / 2, 430 + k * pitch + h / 2)
            p = turn(u, pivot, deg)
            cs = [turn((u[0] + sx * w / 2, u[1] + sy * h / 2), pivot, deg) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            out.append(([min(x for x, _ in cs), min(y for _, y in cs), max(x for x, _ in cs), max(y for _, y in cs)],
                        [p[0], p[1], float(w), float(h), float(deg)]))
        return out

    rows = block(4)
    evs = [{"id": i, "box": b, "rbox": rb, "text": "あいうえお"} for i, (b, rb) in enumerate(rows)]
    up = TL.upright_groups([(b, [e]) for (b, _), e in zip(rows, evs)], 4)
    c = SC.pivot(up)
    back = [turn(((r[0] + r[2]) / 2, (r[1] + r[3]) / 2), c, 4) for r in up]
    check("摆正的行框：宽高取 rbox；绕行框并集的中心转回 4°，每行中心落回检测到的位置（误差 < 0.3 px）",
          all(abs((r[2] - r[0]) - rb[2]) < 0.2 and abs((r[3] - r[1]) - rb[3]) < 0.2 for r, (_, rb) in zip(up, rows))
          and all(math.dist(q, rb[:2]) < 0.3 for q, (_, rb) in zip(back, rows)), (up, back))
    r30 = block(30, pivot=(700.0, 300.0))
    up30 = TL.upright_groups([(b, [{"box": b, "rbox": rb}]) for b, rb in r30], 30)
    back30 = [turn(((r[0] + r[2]) / 2, (r[1] + r[3]) / 2), SC.pivot(up30), 30) for r in up30]
    check("30° 的多行块（初始中心离不动点远）：不动点迭代到收敛，每行中心落回检测到的位置（误差 < 0.3 px）",
          all(math.dist(q, rb[:2]) < 0.3 for q, (_, rb) in zip(back30, r30)), (up30, back30))
    solved = TL.upright_groups([(b, [{"box": b}]) for b, _ in rows], 4)
    check("没有 rbox 的事件由外接正框反解，宽高同样还原（误差 < 1 px）",
          all(abs((r[2] - r[0]) - rb[2]) < 1 and abs((r[3] - r[1]) - rb[3]) < 1 for r, (_, rb) in zip(solved, rows)), solved)
    check("角度 0 时行框原样返回", TL.upright_groups([([1, 2, 30, 12], [])], 0) == [[1, 2, 30, 12]])
    check("整块角度按长边平方加权：600 px 的 4° 压过 60 px 的 −20°",
          abs(TL.block_roll([{"rbox": [0, 0, 600, 50, 4]}, {"rbox": [0, 0, 60, 20, -20]}]) - (360000 * 4 - 3600 * 20) / 363600) < 1e-9
          and TL.block_roll([{"box": [0, 0, 1, 1]}]) is None)
    check("首尾高差不到 6 px 的当 0：1000 px 的行 0.2° 当 0、0.5° 照转；80 px 的短框 3° 当 0",
          TL.snap(0.2, [[0, 0, 1000, 40]]) == 0 and TL.snap(0.5, [[0, 0, 1000, 40]]) == 0.5 and TL.snap(3, [[0, 0, 80, 30]]) == 0)
    name = [{"box": [300, 700, 660, 830], "rbox": [480, 765, 356, 125, -1.4]}]          # 大号首字的名牌：框被带斜 1.4°，高差 8.7 px < 0.2 × 125
    line = [{"box": [400, 900, 1400, 940], "rbox": [900, 920, 1000, 36, 1.0]}]          # 1000 px 的字幕长行真斜 1°：高差 17 px ≥ 0.2 × 36
    check("首尾高差不到 0.2 行高的当 0：大号首字的名牌（356 × 125，−1.4°）摆平；1000 × 36 的长行 1° 照转；行高取长边最长的那个 rbox 的短边",
          TL.roll_of(name, [name[0]["box"]]) == 0 and TL.roll_of(line, [line[0]["box"]]) == 1.0
          and TL.line_height(line + [{"rbox": [0, 0, 60, 90, 3]}]) == 36 and TL.line_height([{"box": [0, 0, 1, 1]}]) == 0)
    col = TL.upright_groups([([280, 300, 330, 700], [{"box": [280, 300, 330, 700], "rbox": [305, 500, 40, 398, -3]}])], -3)[0]
    check("竖排一列：摆正后仍是竖条，宽高取 rbox", abs((col[2] - col[0]) - 40) < 0.2 and abs((col[3] - col[1]) - 398) < 0.2, col)

    S = 1_000_000

    def doc_of(evs):
        evs = [{"id": i, "region": 0, "t_start": 0, "t_end": 5 * S, "flags": [], "conf": 0.9, "n_obs": 10, **e} for i, e in enumerate(evs)]
        d = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {"src_fps": 30.0}, "frame_us": 500_000, "size": [1920, 1080],
                       "provenance": {"main_track": "r00"}, "events": evs,
                       "regions": [{"index": 0, "align": "left", "align_how": {"by": "stats"}}],
                       "tracks": [{"id": "r00", "kind": "region", "region": 0, "srt": "a.srt", "ui_lines": [],
                                   "cues": [{"id": "c0", "t_start": 0, "t_end": 5 * S, "events": list(range(len(evs)))}]}]})
        tracksio.validate(d)
        return d
    texts = ["なのかのからだには", "きずがのこるはずだ", "なのに"]
    tilted = SC.tracks_items(doc_of([{"box": b, "rbox": rb, "text": t} for (b, rb), t in zip(rows, texts)]), "all")
    flat = SC.tracks_items(doc_of([{"box": b, "text": t} for (b, _), t in zip(rows, texts)]), "all")
    check("阶段 3 的 tracks 条目：带 rbox 的整块写 roll、行框摆正、转的中心是摆正行框并集的中心",
          len(tilted) == 1 and abs(tilted[0].roll - 4) < 1e-6 and tilted[0].org == SC.pivot(tilted[0].rows)
          and all(r[3] - r[1] < b[3] - b[1] for r, (b, _) in zip(tilted[0].rows, rows)), [(it.roll, it.rows) for it in tilted])
    check("没有 rbox 的同一块：不转，行框就是外接正框", len(flat) == 1 and flat[0].roll == 0 and flat[0].org is None
          and flat[0].rows == [b for b, _ in rows], [(it.roll, it.rows) for it in flat])
    # 竖排列：倾斜的一列摆正后写 \org\frz（阶段 3），阶段 4 逐字摆好后整组一起转；侧躺的字自己的 \frz-90 和整块的合成一次
    from flowocr.typeset import core as TC
    cbox = [1695.0, 86.0, 1751.0, 247.0]
    cdoc = doc_of([{"box": cbox, "rbox": [1723.0, 166.5, 48.0, 158.0, -9.0], "text": "山市DDDD出岗"}])
    citems = SC.tracks_items(cdoc, "all")
    check("竖排一列带 rbox：条目写 roll、行框摆正成竖条", len(citems) == 1 and abs(citems[0].roll + 9) < 1e-6
          and citems[0].rows[0][3] - citems[0].rows[0][1] > 3 * (citems[0].rows[0][2] - citems[0].rows[0][0]), [(it.roll, it.rows) for it in citems])
    with tempfile.TemporaryDirectory() as d:
        sp, *_ = SC.render_script(cdoc, Path(d), {"keep": "all"})
        col = [ln for ln in Path(sp).read_text(encoding="utf-8-sig").splitlines() if ln.startswith("Dialogue") and ";col" in ln]
        fx, ts = TC.typeset_file(Path(sp), Path(d) / "o.ass", quiet=True)
        gen = [ln for ln in fx.read_text(encoding="utf-8-sig").splitlines() if ln.startswith("Dialogue")]
        ex, _ = TC.typeset_file(Path(sp), Path(d) / "e.ass", options={"plate_src": "erase"}, quiet=True)
        emarks = [ln for ln in ex.read_text(encoding="utf-8-sig").splitlines() if ",fo-fx|erase," in ln]
        cplates = [ln for ln in gen if ",fo-fx|plate," in ln]
        flat = Path(d) / "flat.script.ass"
        flat.write_text(Path(sp).read_text(encoding="utf-8-sig").replace("\\frz-9}", "\\frz0}"), encoding="utf-8")
        fl, _ = TC.typeset_file(flat, Path(d) / "f.ass", quiet=True)
        fplates = [ln for ln in fl.read_text(encoding="utf-8-sig").splitlines() if ",fo-fx|plate," in ln]
    check("阶段 3 的 col 行写 \\org\\frz-9；阶段 4 生成的每一行（字、底板）都转：侧躺的字（DDDD）合成 \\frz-99、没有 \\org，其余带 \\org…\\frz-9",
          len(col) == 1 and "\\frz-9}" in col[0] and gen
          and all(("\\frz-99" in ln and "\\org" not in ln) or "\\frz-9\\" in ln or "\\frz-9}" in ln for ln in gen)
          and any("\\frz-99" in ln for ln in gen) and not any("不转" in n for _, n in ts.notes), (col, gen[:6], ts.notes))
    import re
    def widths_of(lns):
        return sorted(float(m[1]) for ln in lns for m in [re.search(r"m 0 0 l ([\d.]+) 0", ln)] if m)
    pw, fw = widths_of(cplates), widths_of(fplates)
    check("转过的竖排列：底板每边多扩 TURN_PAD（和同一列不转时比，每块宽多 2 × TURN_PAD，差在取整的 1 px 内）；擦除标记带一个静态的整数 \\clip（外接框上限）",
          pw and len(pw) == len(fw) and all(abs(a - b - 2 * TC.TURN_PAD) <= 1 for a, b in zip(pw, fw))
          and emarks and all(len(re.findall(r"\\clip\(-?\d+,-?\d+,-?\d+,-?\d+\)", m)) == 1 for m in emarks), (pw, fw, emarks[:2]))
    check("合成：锚点绕整块中心转过去、角度相加、不写 \\org；锚点是 \\move 的不合成",
          TC.own_turn("\\org(100,100)\\frz10", "\\pos(100,50)", "\\fscx80\\frz-90") == ("", "\\pos(91.3,50.8)", "\\fscx80\\frz-80")
          and TC.own_turn("\\org(100,100)\\frz10", "\\move(1,2,3,4)", "\\frz-90") is None)
