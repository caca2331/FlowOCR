"""阶段 2（建轨、聚类、常驻 UI、名牌、回抠结算、聚类的尺）的守卫。"""
from __future__ import annotations

import importlib  # noqa: F401
import inspect  # noqa: F401
import subprocess  # noqa: F401
import sys  # noqa: F401
import tempfile  # noqa: F401
from pathlib import Path  # noqa: F401

from guards._common import *  # noqa: F401,F403


def t_panel_like() -> None:
    """面板样 cue 的判定（`build_tracks.panel_like`）+ `scriptmatch.feed_from_doc` 只按标取舍。

    判据是量出来的（matcher 计划 §9.1）：行数 ≥5 且框并集高 > 0.15 画面高。
    这里守两件事：**正常的多行字幕不许被判成面板**（"名牌 + 两行"就是 3 行，
    按行数单独剔会塌 −73），以及**投影层不许自己重判**（artifacts.md 第 1 条）。
    """
    print("build_tracks.panel_like / scriptmatch.feed_from_doc")
    import copy as _copy0

    from flowocr.analyze import build_tracks as bt
    from flowocr.analyze import scriptmatch as SM

    def evs(boxes):
        return [{"box": b, "text": f"行{i}"} for i, b in enumerate(boxes)]

    H = 1080
    # 正常字幕：名牌 + 两行正文，挤在画面下方一小条里
    sub = evs([[400, 830, 900, 865], [300, 880, 1600, 925], [300, 930, 1500, 975]])
    check("名牌 + 两行字幕不是面板样", not bt.panel_like(sub, H))
    # 面板：6 行、竖着铺开 1/3 屏
    panel = evs([[300, 200 + i * 60, 1600, 240 + i * 60] for i in range(6)])
    check("6 行、竖跨 0.3 屏 = 面板样", bt.panel_like(panel, H))
    # 行数够但挤在一起（密排小字）→ 不算：框高不过门
    tight = evs([[300, 900 + i * 8, 1600, 906 + i * 8] for i in range(6)])
    check("行数够但框高不过门就不是面板样", not bt.panel_like(tight, H))
    check("行数不够一律不是面板样",
          not bt.panel_like(evs([[0, 0, 100, 100], [0, 500, 100, 600]]), H))
    check("画面高未知（0）时不判面板", not bt.panel_like(panel, 0))

    # 投影：feed_from_doc 只看标，不自己算
    doc = {"size": [1920, H], "provenance": {"main_track": "main"},
           "events": [{"text": "正文", "box": [300, 880, 1600, 925]},
                      {"text": "面板行", "box": [300, 200, 1600, 560]}],
           "tracks": [
               {"id": "main", "kind": "main", "srt": "x-main.srt", "ui_lines": [],
                "cues": [{"id": "mc0", "t_start": 0, "t_end": 1_000_000, "events": [0]}]},
               {"id": "r00", "kind": "region", "label": "dialogue-or-caption",
                "srt": "x-region00.srt", "ui_lines": [],
                "cues": [{"id": "c0", "t_start": 0, "t_end": 1_000_000, "events": [0]},
                         {"id": "c1", "t_start": 2_000_000, "t_end": 3_000_000,
                          "events": [1], "panel_like": True}]},
               {"id": "r01", "kind": "region", "label": "noise",
                "srt": "x-region01-noise.srt", "ui_lines": [],
                "cues": [{"id": "n0", "t_start": 4_000_000, "t_end": 5_000_000, "events": [0]}]}]}
    cues, evs_of, panel_of, _ = SM.feed_from_doc(doc, "nonoise")
    check("feed nonoise 排除主轨那条聚合轨（不然同一段文字喂两遍）", len(cues) == 2,
          f"{len(cues)} 条")
    check("feed nonoise 不含 noise 轨", all("noise" not in c.source for c in cues))
    check("feed all 含 noise 轨", len(SM.feed_from_doc(doc, "all")[0]) == 3)
    # scored：不看区域标签、按事件上的 junk 取舍；去掉的事件另成保留 cue（只给夹缝认领）；没有 junk 的旧产物当场报错
    sd = _copy0.deepcopy(doc)
    sd["events"][0]["junk"], sd["events"][1]["junk"] = 0.1, 0.9
    sc, sevs, _, srv = SM.feed_from_doc(sd, "scored")
    check("feed scored 按 junk 去事件、noise 区域里的低分事件照喂；去掉的整条成保留 cue",
          [[e["text"] for e in x] for x in sevs] == [["正文"], ["面板行"], ["正文"]] and srv == [False, True, False],
          ([[e["text"] for e in x] for x in sevs], srv))

    zd = _copy0.deepcopy(sd)
    zd["tracks"][1]["cues"][0]["t_end"] = 0          # 起止相同的 cue（产物里真有：hsr-s2 5 条）
    check("feed scored：没拆开的零时长 cue 照喂（同 nonoise）", SM.feed_from_doc(zd, "scored")[3].count(False) == 2,
          SM.feed_from_doc(zd, "scored")[3])

    def fed_res(d):
        cs, _, _, rv = SM.feed_from_doc(d, "scored")
        return [(c.start, c.end) for c, r in zip(cs, rv) if not r], [(c.start, c.end, c.lines) for c, r in zip(cs, rv) if r]
    # 去掉的事件撑出了 cue 的头：起点裁到留下的事件；尾是留下的事件撑的，不动
    cd = with_main({"size": [1920, H], "provenance": {"main_track": "r00"},
          "events": [{"text": "F", "box": [300, 800, 340, 840], "t_start": 0, "t_end": 1_000_000, "junk": 0.9},
                     {"text": "正文", "box": [300, 880, 1600, 925], "t_start": 400_000, "t_end": 1_000_000, "junk": 0.1}],
          "tracks": [{"id": "r00", "kind": "region", "label": "dialogue-or-caption", "srt": "x.srt", "ui_lines": [],
                      "cues": [{"id": "c0", "t_start": 0, "t_end": 1_000_000, "events": [0, 1]}]}]})
    clip = fed_res(cd)
    check("feed scored：去掉的事件撑出来的首尾裁到留下的事件（起止不再沿用被去掉的 F 的）；F 自成保留 cue、时段是它自己的",
          clip == ([(0.4, 1.0)], [(0.0, 1.0, ("F",))]), clip)
    cd["events"][1]["t_start"] = 1_000_000          # 留下的字在这条 cue 结束那一刻才出现：裁完没有时长，整条不喂
    check("feed scored：裁完没有时长的 cue 不喂（保留 cue 照出）", fed_res(cd) == ([], [(0.0, 1.0, ("F",))]), fed_res(cd))
    cd["events"][0]["t_start"], cd["events"][1]["t_start"] = 400_000, 0     # 反过来：留下的字撑出了头，保留 cue 的起点裁到 F 自己那头
    check("feed scored：保留 cue 同样裁到自己的事件", fed_res(cd)[1] == [(0.4, 1.0, ("F",))], fed_res(cd))
    try:
        SM.feed_from_doc(doc, "scored")
        check("没有 junk 的产物喂 scored 当场报错", False)
    except SystemExit as e:
        check("没有 junk 的产物喂 scored 当场报错", "junk" in str(e))
    check("面板标随 cue 一起返回（strict 用）", panel_of == [False, True], f"{panel_of}")
    check("cue 的来源轨记在 Cue.source 上（归因用）",
          {c.source for c in cues} == {"x-region00.srt"})
    kept, _, _, _ = SM.feed_from_doc(doc, "nonoise", "keep")
    dropped, _, _, _ = SM.feed_from_doc(doc, "nonoise", "drop")
    check("--feed-panel drop 按标剔掉面板样 cue", len(kept) - len(dropped) == 1,
          f"{len(kept)} -> {len(dropped)}")
    check("drop 之后剩下的是正文那条", len(dropped) == 1 and dropped[0].lines == ("正文",))
    check("evs_of 和 cue 一一对应（叠加层要拿框）", len(evs_of) == len(cues))
    # cue 的文字按可见的行拼：同一行被切成三段、事件序按框上沿排是乱的（hsr「船の行き先は…」，2026-10-05）
    row = _copy0.deepcopy(doc)
    row["events"] = [{"text": "姫子", "box": [914, 794, 1004, 846]},
                     {"text": "と呼ばれる場所よ。", "box": [1176, 854, 1400, 890]},
                     {"text": "「渡画泉隠」", "box": [1032, 858, 1184, 887]},
                     {"text": "船の行き先は境界", "box": [500, 860, 974, 887]}]
    row["tracks"][1]["cues"] = [{"id": "c0", "t_start": 0, "t_end": 1_000_000, "events": [0, 1, 2, 3]}]
    rc, revs, _, _ = SM.feed_from_doc(row, "nonoise")
    check("feed 的 cue 文字按行从上往下、行内从左往右拼（同一行的几段连成一行）",
          rc[0].lines == ("姫子", "船の行き先は境界「渡画泉隠」と呼ばれる場所よ。") and len(revs[0]) == 4,
          (rc[0].lines, len(revs[0])))

    # **喂入是白名单，不是黑名单**（2026-09-20，owner 和复审同时指出的真回归）：
    # `kind="nameplate"` 轨和区域轨**装的是同一批 run**（build_tracks 有意让它重叠），
    # 原来这里只排 `kind == "main"`，名牌于是被喂第二遍、而且是**独立成条**的形式——
    # audit-3 记过代价：只有名字的 cue 会去抢含名字的剧本行，**每多 1 条净覆盖，重复认领多 2.2–7.0 条**。
    # 游戏素材的用途 2 默认就是 `--feed nonoise`，这条路是通的。
    withnp = _copy0.deepcopy(doc)
    withnp["tracks"].append(
        {"id": "np", "kind": "nameplate", "label": "nameplate", "region": -1,
         "srt": "x-nameplate.srt", "ui_lines": [],
         "cues": [{"id": "p0", "t_start": 0, "t_end": 1_000_000, "events": [0]}]})
    for mode in ("nonoise", "all", "main"):
        a = len(SM.feed_from_doc(doc, mode)[0])
        b = len(SM.feed_from_doc(withnp, mode)[0])
        check(f"加一条名牌轨，`--feed {mode}` 的条数不变（同一批 run 不许喂两遍）", a == b,
              f"{a} -> {b}")

    # **三种主轨形态都不许丢真实区域**（2026-09-18 审计的 P1）：`flowocr-tracks/1` 时 `build_tracks` 只在真的并了带时
    # 才另建一条 `kind="main"` 的聚合轨，没并带时 `provenance.main_track` 直接指向一条真实区域（`r00` 那种）；
    # 原来按 `id == main_track` 排，于是只有一条字幕区域的产物上全量喂入输出 0 条。`/2` 起主轨总是 `kind=main`，白名单照旧要按 `kind` 排。
    import copy as _copy
    no_agg = _copy.deepcopy(doc)
    no_agg["tracks"] = [tr for tr in no_agg["tracks"] if tr.get("kind") != "main"]
    no_agg["provenance"]["main_track"] = "r00"          # 没并带：主轨就是那条真实区域
    got, _, _, _ = SM.feed_from_doc(no_agg, "nonoise")
    check("**没并带时不许把真实主区域排掉**（审计 P1：那会把正文整条扔了）", len(got) == 2,
          f"{len(got)} 条")
    only_one = _copy.deepcopy(no_agg)
    only_one["tracks"] = [tr for tr in only_one["tracks"] if tr["id"] == "r00"]
    check("只有一条字幕区域时全量喂入也要出 cue（原来是 0 条）",
          len(SM.feed_from_doc(only_one, "nonoise")[0]) == 2)
    no_main = _copy.deepcopy(no_agg)
    no_main["provenance"]["main_track"] = ""            # 挑不出主轨，但屏幕上仍有文字
    check("挑不出主轨的产物照样能全量喂入", len(SM.feed_from_doc(no_main, "nonoise")[0]) == 2)
    # 标是 build_tracks 打的：把标去掉，drop 就不该剔（投影层不许自己重判）
    import copy
    doc2 = copy.deepcopy(doc)
    for tr in doc2["tracks"]:
        for c in tr["cues"]:
            c.pop("panel_like", None)
    check("没有标时 drop 不许自己重判", len(SM.feed_from_doc(doc2, "nonoise", "drop")[0]) == 2)


def t_drop_ui() -> None:
    """常驻 UI 短行的剔除：会响，但**不能把说话人名牌也剔了**。"""
    print("build_tracks.drop_persistent_ui")
    from flowocr.analyze import build_tracks as bt

    class R:                      # 只用到 .text
        def __init__(self, t): self.text = t

    def segs(rows):               # rows: 每条 cue 的行列表
        return [(i * 1000, i * 1000 + 500, [R(t) for t in r]) for i, r in enumerate(rows)]

    # `Auto` 在 100% 的 cue 里 -> 剔；名字只在 30% -> 留
    # 正文每条都不同——**这很重要**：判据是"短行在多少条 cue 里出现"，
    # 拿同一句台词复制 10 遍当样本，它自己就会被判成 UI（第一版测试就是这么写错的）。
    rows = [["Auto", f"这是第{i}句台词"] for i in range(30)]
    rows += [["Auto", "階堂ヒロ", f"名牌那条第{i}句"] for i in range(13)]
    out = bt.drop_persistent_ui(segs(rows), 0.5)
    texts = [[r.text for r in a] for _, _, a in out]
    check("常驻 UI 行被剔掉", all("Auto" not in t for t in texts))
    check("30% 的名牌行被留下", any("階堂ヒロ" in t for t in texts))
    check("cue 数不变（每条都还有正文）", len(out) == len(rows), f"{len(out)} vs {len(rows)}")
    check("名牌占比 13/43 = 30% < 0.5 所以留下",
          sum(1 for t in texts if "階堂ヒロ" in t) == 13)

    # 整条只有 UI 的 cue 要整条删掉，不能留个空 cue
    rows2 = [["Auto"]] * 4 + [["Auto", f"第{i}句"] for i in range(6)]
    out2 = bt.drop_persistent_ui(segs(rows2), 0.5, min_support=1)
    check("只剩 UI 的 cue 被整条删掉", len(out2) == 6, f"得到 {len(out2)}")

    # **绝对条数下限**：小区域不能因为"这行占了 100%"就被整个清空。
    # 这正是上一版的病：yuka 五部产物里出现 89-139 个空的区域 SRT，
    # zh-news 60 秒片段上 23 个区域清空 11 个（methodology-audit-2 报告）。
    check("默认 min_support=20 时，10 条的小区域一行都不剔",
          len(bt.drop_persistent_ui(segs(rows2), 0.5)) == len(rows2),
          f"得到 {len(bt.drop_persistent_ui(segs(rows2), 0.5))}")
    tiny = [["米"]]                                   # 1 条 cue 的区域
    check("1 条 cue 的区域不会被整个清空",
          len(bt.drop_persistent_ui(segs(tiny), 0.5)) == 1)
    check("支持度够了就照剔（Auto 出现 30 次）",
          "Auto" not in {r.text for _, _, a in
                         bt.drop_persistent_ui(segs(rows), 0.5) for r in a})
    check("persistent_ui_lines 报的就是被删的那些行",
          bt.persistent_ui_lines(segs(rows), 0.5) == {"Auto"},
          str(bt.persistent_ui_lines(segs(rows), 0.5)))

    # --ui-min-onshare：全片尺度的地板（gamestream-first-look 报告 §10.3）
    # 上面这 43 条 cue 每条 500 µs，`Auto` 在场共 21,500 µs。
    check("min_onshare 默认 0 时行为不变",
          bt.persistent_ui_lines(segs(rows), 0.5, min_onshare=0.0) == {"Auto"})
    check("给了 min_onshare 却没给 film_us 要报错，不许拿区域跨度顶替",
          raises(lambda: bt.persistent_ui_lines(segs(rows), 0.5, min_onshare=0.3)))
    check("同一批 cue：片长 43,000 µs（在场 50%）时 `Auto` 仍判 UI",
          bt.persistent_ui_lines(segs(rows), 0.5, min_onshare=0.3,
                                 film_us=43_000) == {"Auto"})
    check("**同一批 cue、片长长 10 倍（在场 5%）就不再判 UI** —— 这正是整片上塌掉的那件事",
          bt.persistent_ui_lines(segs(rows), 0.5, min_onshare=0.3,
                                 film_us=430_000) == set())

    # 阈值 0 = 关
    check("min_share<=0 时原样返回", len(bt.drop_persistent_ui(segs(rows), 0)) == len(rows))

    # 长行不算 UI，哪怕它每条都在（常驻旁白不该被当按钮删掉）
    long_rows = [["这是一句很长的常驻说明文字", f"第{i}句台词"] for i in range(10)]
    out3 = bt.drop_persistent_ui(segs(long_rows), 0.5)
    check("超过 6 字的行不判为 UI",
          all(len(a) == 2 for _, _, a in out3), "长行被误删了")


def t_punct() -> None:
    """`is_punct_only`：疑似真漏归因的分界线，两档漏条率差 54 倍，判错了结论就反。"""
    print("evalkit.is_punct_only")
    for s in ("……！", "――", "…………。", "っ……！", "！！", "(……)", "  "):
        check(f"{s!r} 判为纯标点", evalkit.is_punct_only(s))
    for s in ("エマくん。", "……っと言った", "A", "1"):
        check(f"{s!r} 不判为纯标点", not evalkit.is_punct_only(s))
    check("ASS 换行符先去掉再判", evalkit.is_punct_only("……" + chr(92) + "N！"))
    # "不算内容字"只有一份定义（`textfold.is_content_char`）：空白、`\N`、类别 P* / S*、`ー` `~` 和促音 `ッ` `っ`。
    # 三档（`evalkit`）和匹配器的纯标点（`textfold.punct_only`）以前各有一张表：横线、`【】`、`█` 在三档里算内容字，`ッ` 在匹配器里算
    from flowocr import textfold
    for s in ("～", "─", "█", "〜", "·", "•", "【】", "—–", "♪★◆"):
        check(f"{s!r} 不是内容字（三档和纯标点同口径）", evalkit.content_len(s) == 0 and textfold.punct_only(s),
              (evalkit.content_len(s), textfold.punct_only(s)))
    check("`ッ！` 是纯标点（促音在小书写假名折大之前判，折完是内容字 `ツ`）",
          textfold.punct_only("ッ！") and evalkit.triviality("ッ！") == evalkit.CLASSES[0] and textfold.punct_only("ｯ！"))
    check("`つ` 是 1 个内容字、`ラーメン` 是 3 个（词里的长音也不数）",
          evalkit.content_len("つ") == 1 and evalkit.content_len("ラーメン") == 3,
          (evalkit.content_len("つ"), evalkit.content_len("ラーメン")))
    check("半角长音 NFKC 后不数、平假名促音同片假名",
          evalkit.content_len("ﾗｰﾒﾝ") == 3 and textfold.punct_only("っ！") and evalkit.content_len("ちょっと") == 3,
          (evalkit.content_len("ﾗｰﾒﾝ"), textfold.punct_only("っ！"), evalkit.content_len("ちょっと")))
    check("NFKC 展成带字母的符号（`™` `℃` `㍻`）原字是 S*，不是内容字",
          all(not textfold.is_content_char(c) for c in "™℃㍻"))
    from flowocr.analyze import pair_features
    check("聚类尺的 `pair_features.content_len` 有意不同（按 isalnum，长音促音都数）：别顺手统一，标注集按它筛的",
          pair_features.content_len("ラーメン") == 4 and pair_features.content_len("ッ") == 1)
    for q, s in (("──", "──"), ("··", "··"), ("•", "・"), ("——！", "——ッ！"), ("ーー！", "ーー！")):
        check(f"{q!r} 按纯标点认得上 {s!r}", textfold.punct_fits(q, s))
    check("认不出标点类的纯标点（`っ`、`【】`）`punct_fits` 不认（naninovel 的分叉改按相似度比）",
          not textfold.punct_fits("っ", "っ") and not textfold.punct_fits("【】", "【】"))
    check("纯标点要有字符：空串、只有空白和 `\\N` 的不算（三档里归纯标点档）",
          not textfold.punct_only("") and not textfold.punct_only(" " + chr(92) + "N") and evalkit.is_punct_only(""))
    check("median 偶数取两中间数的平均", evalkit.median([1, 2, 3, 4]) == 2.5)
    check("median 奇数取中间那个", evalkit.median([5, 1, 3]) == 3)

    # 三档分类（owner 2026-09-06）。**内容字数不是字符数**：
    # `…………。` 有 6 个字符、0 个内容字——历史上的"行长分档"就栽在这上面。
    check("内容字数不数标点", evalkit.content_len("…………。") == 0
          and evalkit.content_len("エマは……") == 3, evalkit.content_len("エマは……"))
    P, T, C = evalkit.CLASSES
    for s, want in (("……！", P), ("――", P), ("っ……！", P),
                    ("え？", T), ("はい。", T), ("大", T),
                    ("エマは……", C), ("君はどうして嘘をつくんだ。", C)):
        check(f"{s!r} 归到 {want}", evalkit.triviality(s) == want, evalkit.triviality(s))
    check("三档名字是唯一口径（别在工具里各写各的）", len(evalkit.CLASSES) == 3)


def t_purity() -> None:
    """`probe_slot_merge.purity`：跨层比较的那个量必须**按 run 数**，不能按组数。

    为什么要测（methodology-audit-2 报告 §3）：三层产物的组大小差两个数量级
    ——行级组在一个 60 秒窗里只有几条 run，槽位是全片的。
    第一版按"多少个组是纯的"数，层 1 必然赢，**和算法好坏无关**，
    而这种偏差不会报错，只会打出一张看着很合理的表。
    """
    print("\n[probe_slot_merge.purity]")
    from probe_slot_merge import purity

    # 一个 100 条的混合组（名字 10 条）+ 十个 1 条的纯名牌组
    groups = [list(range(100))] + [[100 + i] for i in range(10)]
    flag = [i < 10 or i >= 100 for i in range(110)]
    got, n_grp, med = purity(groups, flag, 0.5)
    check("按 run 数算：混合组里的 10 条不算『分出来了』", got == 10, got)
    check("纯组数只是参考，不参与那个比例", n_grp == 10, n_grp)
    check("占比中位按名字 run 加权（10 条 0.1 vs 10 条 1.0）", med == 0.55, med)
    # 全在一个大组里 = 完全没分出来
    got2, _, med2 = purity([list(range(110))], flag, 0.5)
    check("全并成一个组时纯度为 0", got2 == 0, got2)
    check("没有名字的组不进中位数统计", purity([[0, 1]], [False, False], 0.5) == (0, 0, 0.0))


def t_nameplate_attach() -> None:
    """`merge_nameplate --paste` 的贴法：**时间重叠最大**那条，不是"起点最近"也不是"覆盖起点的最后一条"
    （speaker-name-line 报告：那两种只有 73.1% / 97.2% 对）。"""
    print("[名牌贴法]")
    from flowocr.analyze.merge_nameplate import attach

    C = srtio.Cue
    main = [C(10.0, 12.0, ("台词甲",)), C(12.5, 16.0, ("台词乙",))]
    names = [C(9.5, 12.2, ("桜羽エマ",))]        # 和甲重叠 2.0s、和乙重叠 0
    blocks, tagged = attach(main, names)
    check("名牌贴进重叠最大的那条", blocks[0][2] == ["桜羽エマ", "台词甲"], blocks[0][2])
    check("不重叠的那条不动", blocks[1][2] == ["台词乙"], blocks[1][2])
    check("贴上几条要报出来", tagged == 1, tagged)
    check("cue 数不变（贴进去 != 多一条）", len(blocks) == len(main))
    dup = attach([C(10.0, 12.0, ("桜羽エマ", "台词甲"))], names)
    check("正文里已经粘着这个名字就不重复贴", dup[1] == 0, dup[1])


def t_persistence_invariance() -> None:
    """常驻度**只该跟着屏上占用变，不该跟着切分变**（methodology-audit-4 报告 C2）。"""
    print("常驻度对切分的不变性")
    from flowocr.analyze import build_tracks as bt

    W = 60_000_000                                   # 60 秒一个窗
    one = [bt.Run(box=[0, 0, 10, 10], text="x", t_start=0, t_end=180_000_000,
                  n_obs=360, conf=1.0)]
    three = [bt.Run(box=[0, 0, 10, 10], text="x", t_start=k * 60_000_000,
                    t_end=(k + 1) * 60_000_000, n_obs=120, conf=1.0) for k in range(3)]
    a = bt.covered_windows(one, [0], W)
    b = bt.covered_windows(three, [0, 1, 2], W)
    check("一条 180 秒的 run 覆盖三个窗", a == [0, 1, 2], a)
    check("**切成三条之后覆盖不变**（屏上占用没变）", b == a, (a, b))
    # 归属窗那套仍然是 1 个——它是给"别重复输出"用的，不该拿来数常驻度
    check("window_of 仍按中点给一个归属窗", bt.window_of(one[0], W) == 1,
          bt.window_of(one[0], W))


def t_refine_no_evidence() -> None:
    """回抠：**"没找到边界"不能写成"成功定位"**（methodology-audit-4 报告 C5）。

    原来开视频测时 `first_true` / `last_true` 找不到返回区间端点、被当成边界写出"精确"的新时间；现在只有 obs 证据那条路
    （离线测量 frame-pts 计划删了），同一条契约落在证据上：没量到的那一侧原样退回，量没量到要说清楚。
    """
    print("回抠的证据契约")
    import types
    sys.modules.setdefault("cv2", types.ModuleType("cv2"))
    from flowocr.analyze import refine_boundaries as rb
    from flowocr.extract import edge_refine as ER
    from flowocr.extract.framegrid import AuxClock, Clock, SampleClock

    clk = AuxClock(Clock(60), SampleClock(2))
    rs = dict(t_start=500_000, t_end=1_500_000, text="hello", box=[0, 0, 10, 10], n_obs=1)
    job = rb.make_job(rs, 500_000)
    m = ER.measured_from_records(None, None, None, rs["t_end"], 500_000, clk)
    rb.apply(job, None, None)
    check("**一条证据都没有：measured 为 None、不记 refined、时间原样**",
          m is None and not job["refined"] and rs["t_start"] == 500_000 and rs["t_end"] == 1_500_000 and "t_full" not in rs,
          (m, job["refined"], rs))
    off = {"lo": 1_150_000, "hi": 1_700_000, "last_us": 1_000_000, "n": 5, "text": "hello",
           "ncc_end": None, "ncc_open": False, "last_full": None, "gone": None}
    check("结尾证据里 ncc 没找到（ncc_end 是 None）、曲线也没给：不算量到，原样退回",
          ER.measured_from_records(None, None, off, 1_500_000, 500_000, clk) is None)
    m_ncc = ER.measured_from_records(None, None, dict(off, ncc_end=1_116_667), 1_500_000, 500_000, clk)
    m_open = ER.measured_from_records(None, None, dict(off, ncc_end=1_516_667, ncc_open=True, last_full=1_400_000),
                                      1_500_000, 500_000, clk)
    check("**开放边界**：最后还像的帧到了链断的那个采样点（ncc_open）记 open、t_end 只是下界、完全显示结束不填；"
          "窗里看到它消失了是 ncc，t_end = 它后面那一个辅助帧（ncc_end）",
          m_ncc[0] == 1_116_667 and m_ncc[4] == "ncc" and m_open[4] == "open" and m_open[0] == 1_516_667 and m_open[3] is None,
          (m_ncc, m_open))
    check("short / stale 的证据当没量到", ER.measured_from_records(None, None, dict(off, ncc_end=1_116_667, short=True),
                                                             1_500_000, 500_000, clk) is None
          and not ER.usable(dict(off, stale=True)))

    # 建轨默认 `--refine auto`（owner 2026-09-25）：要**真的有**证据才结算；没有就原样、不开视频、不报错
    import contextlib
    import io
    import json
    from flowocr.analyze import build_tracks as bt
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)

        def obs_with(meta):
            p = d / f"o{len(list(d.iterdir()))}.jsonl"
            p.write_text(json.dumps({"_meta": meta}) + "\n", encoding="utf-8")
            return p
        real = obs_with({"src_fps": 60.0, "config": {"refine_fused": True}, "edge": {"on": 12}})
        noop = obs_with({"src_fps": 60.0, "config": {"refine_fused": True}, "edge": {"on": 0, "noop": True}})
        old = obs_with({"src_fps": 60.0, "config": {}})
        oldkey = obs_with({"src_fps": 60.0, "config": {"refine_fused": True}, "edge": {"on": 12}, "stride": 30})
        check("回抠的证据判定：配置开了融合、而且 edge 真有条数才算；空臂（noop）、旧 obs 都不算",
              rb.obs_evidence(real)[1] and not rb.obs_evidence(noop)[1] and not rb.obs_evidence(old)[1])
        check("**有证据、但帧身份是旧的帧号（没有 frame_key）的 obs：要回抠就报错退出、说重跑阶段 1**（`--refine off` 照读）",
              raises(lambda: bt.settle_refine({"events": []}, oldkey, "t"), SystemExit))
        with contextlib.redirect_stdout(io.StringIO()) as said:
            untouched = {"events": []}
            settled = bt.settle_refine(untouched, old, "t")
        check("建轨 --refine auto 碰上没证据的 obs：不结算、不动产物、打一行提示（产物停在采样级）",
              settled is False and untouched == {"events": []} and "没有在线回抠的证据" in said.getvalue(), said.getvalue())
        import tomllib
        scripts = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
        check("回抠没有命令行入口（owner 2026-09-26：测量只在阶段 1、结算只在建轨，不另存 -tracks-refined.json）："
              "模块没有 main、pyproject 里没有 flowocr-refine",
              not hasattr(rb, "main") and "flowocr-refine" not in scripts, sorted(scripts))
        now_fp = bt.code_fp(rb.CODE_FP_FILES)
        check("评测驱动判建轨缓存：产物回抠过而回抠代码指纹和现在的不同就报原因（只改回抠代码时不静默复用）；没回抠过、指纹相同都不报",
              rb.refine_code_changed({}) is None
              and rb.refine_code_changed({"boundary_refined": {"code_fp": now_fp}}) is None
              and "对不上" in (rb.refine_code_changed({"boundary_refined": {"code_fp": "old"}}) or ""))


def t_typewriter_fuse() -> None:
    """打字机首字 / 全字的多信号融合（tools/typewriter_fuse.py）：投票、区间、两种"出现"的定义。"""
    print("typewriter_fuse")
    import numpy as np

    from flowocr.extract import typewriter_fuse as TF

    # 全片 OCR 打字速度的两道门（2026-09-24，ocr-regions §5.1 末尾：3 条假斜率把 yuka-f1 遮罩臂定成 163 ms/字）
    check("OCR 斜率：字数随时间严格增加才拟（停在 11 个字 2 秒、读少了的不是打字）",
          TF.ocr_slope([(0, 3), (500_000, 12), (1_000_000, 11), (1_500_000, 11)], 24) is None
          and TF.ocr_slope([(0, 3), (500_000, 12)], 24) is not None)
    import json
    from flowocr.analyze import refine_boundaries as RB
    _j = lambda: {"run": {"t_start": 0, "t_full_sampled": 1_000_000, "text": "あ" * 24}, "box": [0, 0, 100, 30]}
    _rows = lambda k: "\n".join(json.dumps({"t_us": t, "box": [0, 0, 100, 30], "text": "あ" * n})
                                for t, n in ((0, 3), (500_000, 12))) + "\n"
    with tempfile.TemporaryDirectory() as _d:
        _p = Path(_d) / "o.jsonl"
        _p.write_text('{"_meta": {}}\n' + _rows(0), encoding="utf-8")
        _few = RB.attach_ocr([_j() for _ in range(TF.OCR_SLOPES_MIN - 1)], _p)
        _enough = RB.attach_ocr([_j() for _ in range(TF.OCR_SLOPES_MIN)], _p)
    check(f"全片 OCR 打字速度：拟得出斜率的少于 {TF.OCR_SLOPES_MIN} 句就不给（退回逐字格斜率），够了才给",
          _few is None and _enough is not None, (_few, _enough))
    with tempfile.TemporaryDirectory() as _d:
        _p = Path(_d) / "o.jsonl"
        _p.write_text('{"_meta": {}}\n' + _rows(0), encoding="utf-8")
        _mixed = RB.attach_ocr([_j() for _ in range(TF.OCR_SLOPES_MIN - 1)] + [dict(_j(), effect_pool=False)], _p)
    check("全片 OCR 打字速度只从正文区域的 job 统计（defaults-log.md 1.65）：标题 / UI 的 job（effect_pool=False）不凑数",
          _mixed is None, _mixed)

    # 回抠覆盖全部区域、文字效果只看正文区域（defaults-log.md 1.65）
    _sig = inspect.signature(RB.refine_tracks).parameters["labels"].default
    check("回抠默认覆盖全部区域：DEFAULT_LABELS = all，refine_tracks 的默认就是它",
          RB.DEFAULT_LABELS == "all" and _sig == RB.DEFAULT_LABELS, (RB.DEFAULT_LABELS, _sig))
    _tw = [{"text": "あいうえおかきく", "grow_ms": 400 + 10 * k} for k in range(8)]   # 每字 50 ms 上下，很紧
    _fade = [{"text": "第三章消えた灯台", "grow_ms": g} for g in (0, 0, 0, 0, 0, 0, 30, 60, 900, 1200, 1500, 1800, 2000, 2500)]
    _base = RB.text_effect_of([{"label": "dialogue-or-caption", "runs": _tw}], 1e6 / 60)
    _with_ui = RB.text_effect_of([{"label": "dialogue-or-caption", "runs": _tw}, {"label": "misc", "runs": _fade},
                                  {"label": "noise", "runs": _fade}], 1e6 / 60)
    _as_main = RB.text_effect_of([{"label": "dialogue-or-caption", "runs": _tw + _fade}], 1e6 / 60)
    check("文字效果只从正文区域统计：misc / noise 区域里四散的生长不改判定；同样的 run 放进正文区域才会改（对照，守卫本身灵敏）",
          _base == _with_ui and _base.get("verdict") == "typewriter" and _as_main.get("verdict") != "typewriter",
          (_base, _with_ui, _as_main))

    _bad = TF.ocr_fit([(1_000_000, 3), (1_500_000, 12), (2_000_000, 11)], 24, 2_500_000, 3_000_000, 500_000, 20_000)
    _one = TF.ocr_fit([(1_000_000, 3)], 24, 2_500_000, 3_000_000, 500_000, 20_000)
    check("单句外推：中途读数字数不严格增加时不拟直线，按只有第一个读数 + 全片速度处理（同 ocr_slope 那道门）",
          _bad == _one, (_bad, _one))
    from flowocr.extract.reuse_v2 import same_text
    check("回补比文本去掉标点和空白（只差一个 `、` 的重读不算改了历史）；两边都只剩标点时仍逐字比",
          same_text("華を添えるが如く、", "華を添えるが如く") and not same_text("彼女の", "その")
          and same_text("……！", "……！") and not same_text("……！", "？？"))

    v, how = TF.fuse([100_000, 110_000, 400_000], 0, 500_000, 0)
    check("两路同意取那一簇，离群的一路不参与", how == "agree" and 100_000 <= v <= 110_000, (v, how))
    v, how = TF.fuse([None, 200_000], 0, 500_000, 0)
    check("只剩一路记 single", (v, how) == (200_000, "single"), (v, how))
    v, how = TF.fuse([900_000], 0, 500_000, 300_000)
    check("**区间外的候选丢掉**、退回 fallback 并记 none", (v, how) == (300_000, "none"), (v, how))
    # 外推值落在区间下界上不投票（2026-09-24，ocr-regions §5.1：三路像素各成一簇时它靠"平票取靠前"赢下、首字早一个采样间隔）
    _of = TF.ocr_fit
    try:
        TF.ocr_fit = lambda pts, n, t0, tf, span, v: (t0 - span, None)
        _ts = list(range(0, 1_000_001, 16_667))
        _sig = {"ts": _ts, "n": 10, "cell": [700_000, 950_000], "first_old": 800_000, "first_rise": 866_667,
                "full_glyph": 950_000}
        _pinned = TF.combine(_sig, 1_000_000, 1_000_000, 500_000, [], None, None)
        TF.ocr_fit = lambda pts, n, t0, tf, span, v: (t0 - 150_000, None)
        _free = TF.combine(_sig, 1_000_000, 1_000_000, 500_000, [], None, None)
    finally:
        TF.ocr_fit = _of
    check("combine：外推首字压在区间下界上不投票（像素三路平票时取像素那边）；不在下界上的外推值照旧排第一",
          _pinned["first"] == TF.snap(_ts, 866_667) and _free["first"] == TF.snap(_ts, 850_000), (_pinned, _free))
    # issue #3：亮字压在亮底上，出字前一致率就停在门上方，出字时跳到 1
    check("settled_at：窗首就过门时，有干净的跳变取跳变那一帧；不在窗首的照 last_onset",
          [TF.settled_at([0.75, 0.78, 0.74, 0.76, 1.0, 0.98, 1.0]), TF.settled_at([0.2, 0.3, 0.65, 0.9, 1.0])] == [4, 2])
    check("settled_at：一直在的字仍给 0（一路高、高处抖、落差不够、只有模板帧那一跳）；一帧都不过门给 None",
          [TF.settled_at([0.95, 1.0, 0.97, 1.0]), TF.settled_at([0.86, 0.93, 0.88, 0.95, 0.91, 0.97]),
           TF.settled_at([0.82, 0.8, 0.95, 0.96, 1.0]), TF.settled_at([0.7, 0.72, 0.71, 1.0]), TF.settled_at([0.1, 0.2])]
          == [0, 0, 0, 0, None])
    check("fit_cells：窗首的格不多于一半时去掉；没在窗首的不到两格、或窗首的占多数时全留",
          TF.fit_cells([(0, 0), (1, 5), (2, 6), (3, 7)]) == [(1, 5), (2, 6), (3, 7)]
          and TF.fit_cells([(0, 0), (1, 0), (2, 5), (3, 6)]) == [(2, 5), (3, 6)]
          and TF.fit_cells([(0, 0), (1, 5)]) == [(0, 0), (1, 5)]
          and TF.fit_cells([(0, 0), (1, 0), (2, 0), (3, 4), (4, 5)]) == [(0, 0), (1, 0), (2, 0), (3, 4), (4, 5)])
    # 合成一行三个字：第 0 格的字形像素出字前后一样亮（窗首，找不到跳变），第 1、2 格在第 5 帧出来
    _row = np.full((10, 18, 36), 90, np.uint8)
    for _c in range(3):
        _row[:, 4:14, 2 + 12 * _c:10 + 12 * _c] = 250 if _c == 0 else 120
        _row[5:, 4:14, 2 + 12 * _c:10 + 12 * _c] = 250
    _rts = [i * 16_667 for i in range(10)]
    _rfit = TF.cell_fit(_row, _rts, 0, 36, 3, first_old=_rts[TF._first_unlike(_row)])
    check("cell_fit：窗首的那一格不进直线，首字、全字都是第 5 帧",
          _rfit is not None and abs(_rfit[0] - _rts[5]) < 1 and abs(_rfit[1] - _rts[5]) < 1, _rfit)
    # 字早在屏上（仿 hsr 名牌「？？？」）：第 1 格一直是最终样子；第 2 格前两帧暗一下、第 2 帧定稿；第 0 格第 2–8 帧被挡、第 9 帧才回来。
    # 整框第一次变样在第 2 帧；只拿没在窗首的两格拟直线，首字落在第 5–6 帧之间，晚于它 → 退回全部格，首字是第 2 帧
    _occ = np.full((10, 18, 36), 90, np.uint8)
    _occ[:, 4:14, [2 + 12 * _c + _x for _c in range(3) for _x in range(8)]] = 250
    _occ[:2, 4:14, 26:34] = 90
    _occ[2:9, 4:14, 2:10] = 90
    _first = TF._first_unlike(_occ)
    _ofit = TF.cell_fit(_occ, _rts, 0, 36, 3, first_old=_rts[_first])
    _obare = TF.cell_fit(_occ, _rts, 0, 36, 3, first_old=None)
    check("cell_fit：去掉窗首格拟出的首字晚于 first_old（整框开始变样）时退回全部格；first_old 为空也全用",
          _first == 2 and _ofit == _obare and _ofit is not None and abs(_ofit[0] - _rts[2]) < 1, (_first, _ofit, _obare))
    check("last_onset 取最后一段持续到末尾的过门起点", TF.last_onset([1, 1, 0, 1, 1]) == 3)
    check("末帧不过门 = 没找到（不给端点）", TF.last_onset([1, 1, 0]) is None)
    check("字一帧弹出：开始出现 = 定稿那一帧", TF.rise_onset([0, 0, 0, 1, 1]) == 3)
    check("逐字淡入：退到淡入起点，不停在定稿",
          TF.rise_onset([0.1, 0.1, 0.2, 0.4, 0.7, 1, 1]) == 2)
    a, b = TF.theil_sen(range(6), [10, 12, 14, 16, 100, 20])
    check("Theil–Sen 不被一个被挡住的字格带偏", abs(b - 2) < 1e-9 and abs(a - 10) < 1e-9, (a, b))
    tpl = np.zeros((20, 20), np.uint8)
    tpl[5:15, 8:12] = 255
    s = TF.glyph_score(np.stack([np.zeros_like(tpl), tpl]), tpl)
    check("亮字判亮；没字的帧一致率 0、长全的帧 1", TF.polarity(tpl) and s[0] == 0 and s[1] == 1, str(s))
    first, full = TF.ocr_fit([(1_000_000, 5), (1_500_000, 10)], 20, 1_000_000, 2_500_000, 500_000, None)
    check("两个中途读数外推到第 0.5 / N−0.5 个字",
          abs(first - 550_000) < 1 and abs(full - 2_450_000) < 1, (first, full))
    ts = list(range(0, 3_000_000, 16_667))
    sig = {"ts": ts, "n": 10, "first_old": None, "first_rise": 1_000_000, "full_glyph": 2_400_000, "cell": None}
    got = TF.combine(sig, 1_000_000, 1_500_000, 500_000, [], None, None)
    check("**全字只防晚很多：不晚于 OCR 读全 + 10 帧**（远晚的候选不采纳）",
          got["full"] <= 1_500_000 + TF.LATE_CAP_US, got)
    # 证据网格带锚点舍入（毫秒时间基，2026-09-24 --fps 2.2 上撞到）：ts 整体晚 333 µs 时，吸附后的首字仍不晚于 t_start
    _sig333 = dict(sig, ts=[t + 333 for t in ts], first_rise=1_000_000)
    _g333 = TF.combine(_sig333, 1_000_000, 1_500_000, 500_000, [], None, None)
    check("**首字吸附到证据网格之后仍不晚于 t_start**（网格是锚点折算的估计，t_start 是实测 pts）",
          _g333["first"] <= 1_000_000 and _g333["full"] >= _g333["first"], _g333)
    # 结尾：10 帧完全清楚 → 3 帧淡出 → 空白 → 同位置出下一句（亮字，暗底，4 个字格）
    frames = []
    for k in range(20):
        f = np.full((20, 44), 20, np.uint8)
        alpha = 1.0 if k < 10 else max(0.0, 1 - (k - 9) / 4) if k < 14 else (1.0 if k >= 16 else 0.0)
        for c in range(4):
            f[5:15, 3 + c * 10:8 + c * 10] = int(20 + 200 * alpha)
        frames.append(f)
    lf, gone = TF.end_keyframes(np.stack(frames), [k * 16_667 for k in range(20)], (2, 2, 42, 18), "abcd")
    check("**结尾：完全显示结束 = 最后一帧全清楚，完全消失 = 之后第一帧全看不见（下一句紧接着出也不影响）**",
          lf == 9 * 16_667 and gone == 13 * 16_667, (lf, gone))
    import typewriter_eval as TE
    late20, early20 = 20 / 60 * 1e6, -20 / 60 * 1e6
    check("**代价按『缩短清晰显示』那一侧重罚**：全字晚 20 帧 ×5、完全消失早 20 帧 ×5，反方向 ×2",
          TE.cost_of(late20, "full") == 60 and TE.cost_of(early20, "full") == 30
          and TE.cost_of(early20, "gone") == 60 and TE.cost_of(late20, "gone") == 30,
          (TE.cost_of(late20, "full"), TE.cost_of(early20, "full"), TE.cost_of(early20, "gone"), TE.cost_of(late20, "gone")))
    te_doc = with_main({"provenance": {"main_track": "r00"}, "tracks": [{"id": "r00", "kind": "region", "cues": [{"events": [0, 1]}]}],
              "events": [{"id": 0, "text": "あ", "t_start": 1_000_000, "t_end": 3_000_000, "t_end_how": "open"},
                         {"id": 1, "text": "い", "t_start": 5_000_000, "t_end": 7_000_000, "t_end_how": "ncc"}]})
    te = TE.score(te_doc, {"events": [{"text": "あ", "first": 1.0, "gone": 4.0}, {"text": "い", "first": 5.0, "gone": 7.0}]},
                  False, "")
    check("评测：完全消失是开放边界（t_end_how = open，只是下界）的单独数、不进分档和代价；量到的照常打",
          te["open"] == 1 and sum(te["bins"]["gone"].values()) == 1 and te["cost"]["gone"] == 0, te)
    first, _ = TF.ocr_fit([(1_000_000, 15)], 20, 1_000_000, 2_500_000, 500_000, 100_000)
    check("**外推出界时夹进 OCR 证据给的区间**（首字不早于上一个采样点）", first == 500_000, first)
    # `signals` 里"整框像不像窗口首帧"那一段 2026-09-16 改成整叠一次算（原来逐帧调 ncc，占 signals 的 2/3），
    # 但**累加的精度从 float32 变成了 float64**，当时只在 yuka-f1 一段上核过 497 条事件逐帧相同。
    # 这里拿逐帧 `TF.ncc` 当参照实现对账，包括故意把相关系数摆在 EMPTY_THR 上下的帧（2026-09-17 审计补的）
    rng = np.random.default_rng(3)
    base = rng.integers(0, 255, (12, 26), dtype=np.uint8)
    bad = 0
    for trial in range(40):
        st = [base]
        for k in range(1, 9):
            noise = rng.integers(0, 255, base.shape, dtype=np.uint8)
            w = 0.02 * trial + 0.01 * k              # 逐步从"几乎没变"混到"完全不像"，必然跨过 0.90
            st.append((base * (1 - w) + noise * w).astype(np.uint8))
        st = np.stack(st)
        ref = next((i for i in range(len(st))
                    if float(st[i].std()) >= 1.0 and TF.ncc(st[i], st[0]) < TF.EMPTY_THR), None)
        sig = TF.signals(st, [i * 16_667 for i in range(len(st))], (2, 2, 24, 10), "abc")
        got = None if sig is None else sig["first_old"]
        if got != (None if ref is None else ref * 16_667):
            bad += 1
    check("**`signals` 的向量化和逐帧 `ncc` 逐个对得上**（40 组、相关系数横跨 EMPTY_THR）", bad == 0, bad)

    # 2026-10-16：uint8 上的中位数 / 95 分位走直方图、结尾窗 ncc 模板侧预算——都要和 numpy 原式逐位相同（升级 numpy 时这条先报）
    rng = np.random.default_rng(7)
    bad = []
    for tr in range(600):
        shp = (int(rng.integers(1, 30)), int(rng.integers(1, 120)))
        img = (rng.integers(0, 256, shp) if tr % 3 == 0 else rng.choice(rng.integers(0, 256, 3), shp) if tr % 3 == 1
               else np.clip(rng.normal(rng.integers(0, 256), 25, shp), 0, 255)).astype(np.uint8)
        dev = img.astype(np.int16) - int(np.median(img))
        b, d = dev[dev > 0], -dev[dev < 0]
        if TF.polarity(img) != bool((np.percentile(b, 95) if b.size else 0) >= (np.percentile(d, 95) if d.size else 0)):
            bad.append(("polarity", tr))
        if TF._u8_median_int(img) != int(np.median(img)):
            bad.append(("median_int", tr))
        m1, m2 = TF._u8_median_f32(img), np.median(img.astype(np.float32))
        if type(m1) is not type(m2) or m1 != m2:
            bad.append(("median_f32", tr))
        r1, r2 = TF._u8_rowmedian_f32(img), np.median(img.astype(np.float32), axis=1)
        if r1.dtype != r2.dtype or not np.array_equal(r1, r2):
            bad.append(("rowmedian", tr))
        other = rng.integers(0, 256, shp).astype(np.uint8)
        if TF.ncc_to(img)(other) != TF.ncc(other, img):
            bad.append(("ncc_to", tr))
    check("**直方图版中位数 / 95 分位、`ncc_to` 和 numpy 原式逐位相同**（600 组随机 / 三值 / 偏态 uint8）", not bad, bad[:5])

    # 2026-10-16：`signals` 里"整叠不像首帧"改走整数矩、字形一致率 / 逐字格改成只碰字形像素的计数——都要和原式逐位相同
    def glyph_ref(frames, tpl):
        mask = TF.glyph_mask(tpl)
        if mask.sum() < 20:
            return np.full(len(frames), np.nan)
        return (np.abs(frames.astype(np.int16) - tpl.astype(np.int16))[:, mask] <= TF.GLYPH_TOL).mean(axis=1)

    def cell_ref(frames, ts, x0, x1, n_chars):
        k = len(frames) - 1
        mask = TF.glyph_mask(frames[k], TF.polarity(frames[k]))
        close = np.abs(frames.astype(np.int16) - frames[k].astype(np.int16)) <= TF.GLYPH_TOL
        cw = (x1 - x0) / n_chars
        xs, ys = [], []
        for c in range(n_chars):
            a, b = int(round(x0 + c * cw)), int(round(x0 + (c + 1) * cw))
            m = mask[:, a:b]
            if m.sum() < TF.CELL_MIN_PX:
                continue
            o = TF.last_onset(close[:, :, a:b][:, m].mean(axis=1) >= TF.GLYPH_THR)
            if o is not None:
                xs.append(c)
                ys.append(ts[o])
        fit = TF.theil_sen(xs, ys)
        return None if fit is None else (fit[0], fit[0] + fit[1] * (n_chars - 1))
    bad = []
    for tr in range(300):
        T, h, w = int(rng.integers(3, 30)), int(rng.integers(6, 40)), int(rng.integers(10, 300))
        if tr % 3 == 0:
            st = rng.integers(0, 256, (T, h, w)).astype(np.uint8)
        else:                                            # 逐字长出来的亮字 / 暗字，加一点噪声
            st = np.repeat(rng.integers(30, 90, (1, h, w)), T, 0)
            n = max(2, w // h)
            for t in range(T):
                for j in range(min(n, int(n * t / (0.7 * T)))):
                    st[t, h // 4: 3 * h // 4, j * h + 1: (j + 1) * h - 1] = 220 if tr % 3 == 1 else 5
            st = np.clip(st + rng.integers(-3, 4, st.shape), 0, 255).astype(np.uint8)
        near = st.copy()                                 # 和首帧的相关系数贴着门限
        near[1:] = st[0]
        j = int(rng.integers(0, h * w))
        near[1:].reshape(T - 1, -1)[:, :j] = rng.integers(0, 256, j)
        for x in (st, near):
            if TF._first_unlike(x) != TF._first_unlike_ref(x):
                bad.append(("first_unlike", tr))
        g1, g2 = TF.glyph_score(st, st[-1]), glyph_ref(st, st[-1])
        if g1.dtype != g2.dtype or not np.array_equal(g1, g2, equal_nan=True):
            bad.append(("glyph_score", tr))
        ts = list(range(0, T * 16_667, 16_667))
        n = int(rng.integers(2, 20))
        if TF.cell_fit(st, ts, 1, w - 1, n, first_old=None) != cell_ref(st, ts, 1, w - 1, n):
            bad.append(("cell_fit", tr))
    check("**整数矩版\"不像首帧\"、计数版字形一致率 / 逐字格和原式逐位相同**（300 组随机 / 逐字长出 + 贴门限的叠）", not bad, bad[:5])


def t_edge_refine() -> None:
    """两遍合一遍（edge_refine，reuse-budget 计划 §7.6）：合成一段打字机，帧环 + 链事件 -> `edge` 证据，
    再从证据重建 measured 走 refine_boundaries.apply——三个时刻都要落在合成的真值上。时间全是帧自己的 `t_us`（frame-pts 计划）。"""
    print("edge_refine（两遍合一遍）")
    import threading
    import types

    import numpy as np

    sys.modules.setdefault("cv2", types.ModuleType("cv2"))
    from flowocr.extract import edge_refine as ER
    from flowocr.extract import framesource as fs
    from flowocr.extract import ocr_args
    from flowocr.extract import ocr_parallel
    from flowocr.extract.framegrid import AuxClock, Axis, Clock, SampleClock
    from flowocr.analyze import refine_boundaries as rb

    dual = fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=Axis((1, 60)),
                               aux={"clock": [30, 1, 2, 1], "scale": 0.5, "url": "tcp://127.0.0.1:5"})
    ds = " ".join(dual)
    check("**同一次解码分两路**：split 双输出，采样帧走 pipe:1（带 showinfo）、辅助流走 TCP（灰度、缩、按辅助桶取帧），都读到 EOF",
          "-filter_complex" in dual and "split=2" in ds and "showinfo@main=checksum=0[sa]" in ds
          and "format=gray,showinfo@aux=checksum=0[sb]" in ds
          and dual[dual.index("pipe:1") - 1] == "nv12" and dual[-1] == "tcp://127.0.0.1:5" and "-frames:v" not in dual
          and "-vf" not in dual, ds)
    # 双输出和 hwaccel 组合得了（辅路 scale_cuda 在显存里缩），细节在 t_frame_grid。这里只钉住"缩放要的宽高没给就报错"
    check("硬解辅路没给宽高就报错（scale_cuda 不吃表达式）",
          raises(lambda: fs.build_ffmpeg_cmd("a.mp4", window=window2(0, 8), axis=Axis((1, 60)), hwaccel="cuda",
                                             aux={"clock": [60, 1, 2, 1], "scale": 0.5, "url": "tcp://x"})))
    vid = str(Path(__file__).resolve())
    cfg0 = ocr_args.config_of([vid, "--out", "x"])
    offs = [ocr_args.config_of([vid, "--out", "x", *extra]) for extra in
            (["--no-refine-fused"], ["--no-reuse-v2"], ["--no-reuse"])]
    check("**`--refine-fused` 是默认**（owner 09-17，能开就开）：默认就在 config 里；`--no-refine-fused`、"
          "`--no-reuse-v2`、`--no-reuse` 时自动不开（`--hwaccel` 不在这张名单里）、那组键一个不留（OPT_IN_FUSED）",
          ocr_args.OPT_IN_FUSED <= set(cfg0) and cfg0["refine_fused"] is True
          and all(not (ocr_args.OPT_IN_FUSED & set(c)) for c in offs))
    m = ocr_parallel.merge_metas([{"edge": {"on": 2, "worker_busy_sec": 1.5, "aux_last_key": 5_000_000},
                                   "reuse_v2": {"cache_peak": 7_000_000, "refresh": 3},
                                   "advanced_us": 1, "requested_us": 1, "complete": True},
                                  {"edge": {"on": 3, "worker_busy_sec": 0.25, "aux_last_key": 9_000_000},
                                   "reuse_v2": {"cache_peak": 6_000_000, "refresh": 4},
                                   "advanced_us": 1, "requested_us": 1, "complete": True}],
                                 {}, wall=1.0, cuts_sec=[0.5])
    check("--workers 拼 _meta 时 edge / reuse_v2 的计数逐键相加；辅助流最后一帧的位置（aux_last_key）取最大",
          m["edge"] == {"on": 5, "worker_busy_sec": 1.75, "aux_last_key": 9_000_000}, m.get("edge"))
    check("**峰值不相加**：三个 worker 各自的缓存峰值取 max，不然 8 MB 上限会被拼成 21 MB（2026-09-17）",
          m["reuse_v2"] == {"cache_peak": 7_000_000, "refresh": 7}, m.get("reuse_v2"))
    check("并行产物也记实际用了几个 worker（不然读的人分不出『三个 worker』和『旧产物』）",
          m["workers_effective"] == 2, m.get("workers_effective"))
    check("`--refine-aux` 是产物参数（noop 不产 edge）：空臂和默认的 config 必须不等",
          "refine_aux" in cfg0 and not ocr_args.same_arm([vid, "--out", "x"], [vid, "--out", "x", "--refine-aux", "noop"]))
    check("**A/B 的臂撞没撞比解析后的配置、不比参数字面**：默认值一翻，"
          "`--reuse-v2 --reuse-corr 0.8 --refresh-every 32` 就和空参数是同一条臂了（dev_tools/arm_check.py）",
          ocr_args.same_arm([vid, "--out", "a"], [vid, "--out", "b", "--reuse-v2", "--reuse-corr", "0.8",
                                                  "--refresh-every", "32"])
          and not ocr_args.same_arm([vid, "--out", "a"], [vid, "--out", "b", "--no-reuse-v2", "--no-refine-fused"]))
    check("obs 也有代码指纹（`_meta.code_fp`，不进 config）：覆盖在线量时刻的那几份代码",
          len(ocr_args.code_fp()) == 12
          and {"src/flowocr/extract/run_ocr2.py", "src/flowocr/extract/reuse_v2.py"} <= set(ocr_args.CODE_FP_FILES)
          and {"src/flowocr/extract/edge_refine.py", "src/flowocr/extract/typewriter_fuse.py"} <= set(ocr_args.CODE_FP_FILES)
          and "code_fp" not in ocr_args.config_of([vid, "--out", "x"]))
    # obs 指纹表的 import 闭包（2026-09-24：新加的选帧模块决定证据窗口取哪些帧，漏进表里差点没人发现）。
    # 例外：timeline（--timeline 的计时，NON_PRODUCT）、paths（文件放哪，不改数）、priority（CPU 路径降进程优先级，不改数）
    import re
    _fp = set(ocr_args.CODE_FP_FILES)
    _miss = set()
    for _f in _fp:
        _t = (ROOT / _f).read_text(encoding="utf-8")
        for _base, _names in re.findall(r"^[ \t]*from (flowocr[\w.]*) import ([^\n#(]+)", _t, re.M):
            for _it in (x.strip().split()[0] for x in _names.split(",") if x.strip()):
                _leaf = (ROOT / "src" / Path(*(_base + "." + _it).split("."))).with_suffix(".py")
                _p = _leaf if _leaf.exists() else (ROOT / "src" / Path(*_base.split("."))).with_suffix(".py")
                if _p.exists():
                    _miss.add(_p.relative_to(ROOT).as_posix())
    _miss -= _fp | {"src/flowocr/extract/timeline.py", "src/flowocr/paths.py", "src/flowocr/priority.py"}
    check("obs 指纹表盖住它 import 的本地模块（例外只有 timeline / paths / priority）", not _miss, sorted(_miss))
    fp_ocr = set(ocr_args.CODE_FP_FILES)
    check("OCR 指纹覆盖 ORT 那条路（recdecode / recort / ortclient / 服务端）",
          {"src/flowocr/extract/recdecode.py", "src/flowocr/extract/recort.py", "src/flowocr/extract/ortclient.py",
           "src/flowocr/extract/ort_server.py"} <= fp_ocr,
          sorted(fp_ocr))
    import json
    from flowocr.analyze import refine_boundaries as RB
    check("回抠指纹覆盖吸附目标点的时间桶（framegrid：结算时把候选时刻吸附到哪些点由它定）",
          "src/flowocr/extract/framegrid.py" in RB.CODE_FP_FILES, RB.CODE_FP_FILES)
    # 五张表 2026-09-21 统一成仓库相对路径（flowocr.provenance 文件头）；basename 混进来就是又一处旧口径
    check("五张指纹表全是仓库相对路径（tools/… src/… `explore/`…）",
          all("/" in f for m in (importlib.import_module("flowocr.analyze.build_tracks"), RB, ocr_args,
                                 importlib.import_module("flowocr.analyze.gamescript"), importlib.import_module("flowocr.analyze.scriptmatch"))
              for f in m.CODE_FP_FILES))
    # **运行时必需的源文件必须在版本库里**：`.gitignore` 的 `/explore/*` 曾把 `ort_server.py` 整个吞掉
    import subprocess
    tracked = set(subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True,
                                 text=True, check=True).stdout.split())
    need = set(ocr_args.CODE_FP_FILES) | set(RB.CODE_FP_FILES) | set(importlib.import_module("flowocr.analyze.build_tracks").CODE_FP_FILES)
    check("**指纹里的每个文件都在 git 里**（不然新 checkout 上根本没有这份代码）",
          need <= tracked, sorted(need - tracked))
    ring = ER.FrameRing(5)
    ring.release(10_000)
    for i in range(15):
        ring.push(i * 1000, np.zeros((2, 2), np.uint8))
    check("**帧环：放掉之后才推进来的旧帧不占位**（第一版就是被这些旧帧填满而死锁的）",
          len(ring.frames) == 5 and ring.highest == 14_000 and ring.dropped == 10 and ring.wait_for(14_000),
          (len(ring.frames), ring.highest, ring.dropped))
    r2 = ER.FrameRing(100)
    for k in (0, 16_667, 33_333, 116_667, 133_333, 150_000, 400_000):      # 键不等距（VFR、缺口）
        r2.push(k, np.full((1, 1), k % 251, np.uint8))
    r2.release(30_000)
    check("**帧环按 t_us 做键、二分取帧**：键不等距时 [lo, hi] 取的就是落在里面的帧（升序）；放帧按时刻；键不递增当场抛",
          [k for k, _ in r2.take(20_000, 150_000)] == [33_333, 116_667, 133_333, 150_000]
          and [k for k, _ in r2.take(0, 10**9)] == [33_333, 116_667, 133_333, 150_000, 400_000]
          and r2.take(200_000, 399_999) == [] and r2.covers(30_000) and not r2.covers(29_999)
          and raises(lambda: r2.push(400_000, np.zeros((1, 1), np.uint8)), RuntimeError))
    clk60 = AuxClock(Clock(60), SampleClock(2))
    er2 = ER.EdgeRefiner(start_us=0, width=64, height=32, scale=1.0, clock=clk60.as_list(), ref_fps=60, thr=.8)
    seg2 = er2._open(7, {}, "ab", [4, 4, 40, 20], 500_000, 5)
    seg3 = er2._open(8, {}, "ab", [4, 4, 40, 20], 20_000, 5)
    er2.abort()
    check("**打字机窗从上一个采样帧再往前 LEAD 起、按时间取环里的帧**（不再对齐网格）；不越过窗口起点",
          seg2.lo == 450_000 and seg3.lo == 0, (seg2.lo, seg3.lo))
    check("**落盘前等的是『这一批开的段都停变了』那一批**，不是这一批本身（辅助流落后时证据会挂在已落盘的行上）",
          er2.settled_by(10) == 10 + ER.MAX_OPEN_SAMPLES + 1)
    check("放帧按上一个采样帧的时刻往回留：一个名义间隔 + max(LEAD, 半个间隔 + END_LEAD)（VFR 上采样帧常晚到，按名义间隔从当前帧倒推会判 short）",
          er2.interval_us == 500_000 and er2.keep_back_us == 500_000 + 300_000 + 1)
    # 结尾窗起点：末次观测 − 0.5 个名义采样间隔 − 50 ms（owner 2026-11-23）。**CFR 上和旧的帧号口径逐位相同**：
    # 旧 = 下一格 − round(1.5 × 间隔帧数) − round(50 ms 的帧数)、再落到辅助网格上；终点 = 下一格 + 200 ms 的帧数、落到辅助网格上
    bad = []
    for fps, q, step in ((60, 30, 1), (60, 30, 2), (60, 6, 1), (30, 15, 1), (24, 12, 1), (60, 12, 4)):
        us_ = 1e6 / fps
        for last in range(q * 3, q * 40, q):
            t_end = last + q
            old_lo = t_end - int(round(1.5 * (t_end - last))) - int(round(ER.END_LEAD_US / us_))
            old_lo += (-old_lo) % step                  # 旧的往下落到辅助网格上；现在按时间取，不对齐网格（取环里 ≥ lo 的第一帧）
            old_hi = t_end + int(round(ER.END_TAIL_US / us_))
            old_hi += (-old_hi) % step
            lo, hi = ER.end_window(round(last * us_), round(t_end * us_), q * us_)
            new = [i for i in range(0, q * 50, step) if lo <= round(i * us_)]
            new_hi = [i for i in range(0, q * 50, step) if round(i * us_) <= hi][-1]
            if new[0] != old_lo or (fps % 5 == 0 and new_hi != old_hi):
                bad.append((fps, q, step, last, new[0], old_lo, new_hi, old_hi))
    check("**结尾窗起点在 CFR 上和旧的帧号口径取到同一帧**（60/30/24 fps、各种采样间隔；辅助流隔帧时旧的还往下对齐网格，现在不对齐，"
          "比的是不对齐时的那一帧；owner 2026-11-23）；"
          "终点 t_end + 200 ms 在 200 ms 是整帧数的帧率上也相同（24 fps 上旧的按帧取整多取 8 ms，现在按微秒）",
          not bad, bad[:3])
    check("结尾窗在 VFR 上不跟着实际间隔往回伸：t_end 晚很多时起点照样是末次观测 − 半个名义间隔 − 50 ms；不早于链首",
          ER.end_window(10_000_000, 15_000_000, 500_000) == (9_700_000, 15_200_000)
          and ER.end_window(10_000_000, 10_500_000, 500_000, first_us=9_900_000) == (9_900_000, 10_700_000))
    # **帧环的容量必须装得下批 det 的前瞻**（2026-09-17 实测的死锁），按时间算（frame-pts 计划第 5 节）：
    # 跨度 = max(5, strides, 在途 + 4) 个名义采样间隔 + LEAD + END_LEAD + END_TAIL，× (辅助帧率 + 采样帧率) + 8
    check("容量按时间算：没有在途时 5 个采样间隔 + 窗口头尾，×（辅助 60 + 采样 2）+ 8 = 182 帧",
          ER.ring_capacity(500_000, 60, 2) == 182, ER.ring_capacity(500_000, 60, 2))
    check("**容量 = 在途 + 4 个间隔**：默认 20 -> 24 个间隔、拆进程 36 -> 40 个（`--refine-ring` 更大时按它）；辅助流 30 时约减半",
          ER.ring_capacity(500_000, 60, 2, 5, in_flight=20) == -(-(24 * 500_000 + 300_000) * 62 // 1_000_000) + 8
          and ER.ring_capacity(500_000, 60, 2, 5, in_flight=36) == -(-(40 * 500_000 + 300_000) * 62 // 1_000_000) + 8
          and ER.ring_capacity(500_000, 60, 2, 48, in_flight=20) == -(-(48 * 500_000 + 300_000) * 62 // 1_000_000) + 8
          and ER.ring_capacity(500_000, 30, 2) == -(-2_800_000 * 32 // 1_000_000) + 8)
    # 容量够用：按辅助桶取的辅助流里，连续 n 个采样帧之间的辅助帧数不超过 (n + 1) 个名义间隔 × (辅助 + 采样) 帧率——
    # VFR 上空桶里没有帧，不让上界失效。合成一条不规则的 120 fps 时间轴（片段 4 那种稀密不均）核这条上界
    import random as _rnd
    _r = _rnd.Random(5)
    _t, _ts = 0, []
    while _t < 120 * 60:
        _ts.append(_t)
        _t += _r.choice([1, 1, 2, 3, 5, 8, 13, 40])
    _clk = AuxClock(Clock(60), SampleClock(2))
    _pa, _sel, _samp = None, [], []
    for _p in _ts:
        _c = _clk.cells(_p, Axis((1, 120)))
        if _c != _pa:
            _sel.append(_p)
            if _pa is None or _c[0] != _pa[0]:
                _samp.append(_p)
        _pa = _c
    _worst = 0
    for _i in range(len(_samp) - 30):
        _n = sum(1 for _p in _sel if _samp[_i] <= _p <= _samp[_i + 30])
        _worst = max(_worst, _n / (31 * 0.5 * 62))
    check("容量按时间算够用：不规则时间轴上任意 30 个连续采样帧之间的辅助帧数不超过 31 个名义间隔 ×（辅助 + 采样）帧率",
          _worst <= 1.0, round(_worst, 3))
    from types import SimpleNamespace as _NS
    from flowocr.extract import decode_proc as _DP
    base = dict(prefetch=4, det_batch=4, det_prefetch=2, det_lookahead=1, rec_window=4, decode_shards=0,
                recover_async=False, rec_async=True)
    n0 = ER.ring_in_flight(_NS(**base))
    grows = {k: ER.ring_in_flight(_NS(**{**base, k: base[k] + 1})) > n0
             for k in ("prefetch", "det_batch", "det_prefetch", "det_lookahead", "rec_window")}
    check("在途逐项算全：取帧预取 + det 批 ×（1 + det 预取 + 流水）+ rec 窗口 + 拆进程的槽，每一项加 1 在途都跟着涨"
          "（漏一项就是 09-23 那种环满）",
          n0 == 4 + 4 * (1 + 2 + 1) + 4 and all(grows.values())
          and ER.ring_in_flight(_NS(**{**base, "decode_shards": 2})) == n0 + _DP.slots_for(4, 2)
          and ER.ring_in_flight(_NS(**{**base, "det_batch": 1})) == 4 + 1 * (1 + 2) + 4,
          (n0, grows))
    check("回补异步时扣着等回补的回抠批次也压着帧环：在途加 RECOVER_HOLD；同步 rec 池用不上它、不加",
          ER.ring_in_flight(_NS(**{**base, "recover_async": True})) == n0 + ER.RECOVER_HOLD
          and ER.ring_in_flight(_NS(**{**base, "recover_async": True, "rec_async": False})) == n0)
    stall = ER.FrameRing(2, stall_sec=0.2)
    for i in range(4):                               # 塞满又没人取
        stall.push(i, np.zeros((2, 2), np.uint8))
    check("**互等有出口**：环满、没人取、流没结束，卡过 stall_sec 就抛，不再挂到天荒地老"
          "（同一条教训的第三次：§7.6 的帧环、§7.12 的负 pts）",
          stall.stalled and raises(lambda: stall.wait_for(99), RuntimeError), stall.stalled)

    # 合成：200x40 灰度，暗底 20；框 [20,10,120,30] 里 5 个字格，字 c 在第 30+3c 帧弹出（亮 220），第 gone_at 帧整行消失。
    # 60 fps、采样 10 fps（每 6 帧）：第 5 个采样点（帧 30）新链 "a"，帧 36 "abc"，帧 42 "abcde"，帧 48 起不变，帧 90 那个采样点没框了。
    us = 1_000_000 / 60
    box = [20, 10, 120, 30]

    def frame(i: int, gone_at: int = 90) -> np.ndarray:
        f = np.full((40, 200), 20, np.uint8)
        if i < gone_at:
            for c in range(5):
                if i >= 30 + 3 * c:
                    f[15:25, 25 + 20 * c:35 + 20 * c] = 220
        return f
    CLK = AuxClock(Clock(60), SampleClock(10))

    def run_synth(pts, stale_at: int | None = None, clock=CLK, gone_at: int = 90):
        """喂一遍这段合成素材，返回 (on, off, stats)。`pts(帧号) -> t_us` 是真实时间轴；辅助流只推 `clock` 选中的帧
        （同 ffmpeg 辅路：辅助桶或采样桶换了）。`stale_at` = 在第几个采样点报"这条链的历史被回补改过"。"""
        er = ER.EdgeRefiner(start_us=pts(0), width=200, height=40, scale=1.0, clock=clock.as_list(), ref_fps=60, thr=0.8)

        def feed() -> None:
            prev = None
            for i in range(121):
                c = clock.cells(i, Axis((1, 60)))
                if c != prev:
                    er.ring.push(pts(i), frame(i, gone_at))
                prev = c
            er.ring.close()
        threading.Thread(target=feed, daemon=True).start()
        rows_ = {}
        texts = {5: ("a", "new"), 6: ("abc", "changed"), 7: ("abcde", "changed")}
        for k in range(0, 5):                      # 前几个采样点没有框：工作线程照样记下它们的时刻（"上一个采样帧"从这里取）
            er.sample(k, pts(6 * k), [], [])
        for k in range(5, 15):
            rows_[k] = {"t_us": pts(6 * k), "box": box, "text": "abcde"}
            text, kind = texts.get(k, ("abcde", "same"))
            er.sample(k, pts(6 * k), [(1, rows_[k], box, text, kind)], [], {1} if stale_at == k else ())
        er.sample(15, pts(90), [], [(1, rows_[14], box, "abcde", pts(84))], {1} if stale_at == 15 else ())
        st_ = er.finish(pts(120))
        return rows_[5]["edge"]["on"], rows_[14]["edge"]["off"], st_

    P = lambda i: int(round(i * us))
    on, off, st = run_synth(P)
    check("链首行挂上 `edge.on`：窗从首字前一个采样帧 − LEAD 到停变那个采样帧（µs），模板 = 帧 48",
          st["on"] == 1 and st["off"] == 1 and (on["lo"], on["hi"], on["n"]) == (P(24) - 50_000, P(48), 5)
          and not any(k in on for k in ("a_idx", "a_us", "step", "grid")), (st, on))
    check("首字格开始出现 = 帧 30、尾字格定稿 = 帧 42、逐字格直线首尾也落在 30 / 42（时刻是帧自己的 t_us）",
          on["first_rise"] == P(30) and on["full_glyph"] == P(42)
          and on["cell"] and abs(on["cell"][0] - 30 * us) < us and abs(on["cell"][1] - 42 * us) < us, on)
    check("链末行挂上 `edge.off`：last_us = 末次观测；退回判据在帧 89 还像模板 -> ncc_end = 它后面那一个辅助帧（帧 90）、没到链断的采样点（ncc_open 假）；"
          "曲线说完全显示结束 89 / 完全消失 90",
          off["last_us"] == P(84) and off["ncc_end"] == P(90) and off["ncc_open"] is False
          and off["last_full"] == P(89) and off["gone"] == P(90) and "last_idx" not in off and "ncc_gone" not in off, off)
    check("帧环没死锁、窗口要的帧都进过环", st["frames_pushed"] >= 103 and st["short_windows"] == 0, st)
    # 第二遍：证据 -> measured -> apply()
    run = dict(t_start=P(30), t_end=P(90), t_full_sampled=P(42), text="abcde", box=box, n_obs=10)
    job = rb.make_job(run, P(6))
    job["measured"] = ER.measured_from_records(on, on, off, run["t_end"], P(6), CLK)
    rb.apply(job, None, None)
    check("**从 obs 证据重建后三个时刻落在合成真值上**：首字 30、全字 42、完全显示结束 89、完全消失 90（帧）",
          job["refined"] and abs(run["t_start"] - 30 * us) < 1 and abs(run["t_full"] - 42 * us) < 1
          and abs(run["t_end"] - 90 * us) < 1 and abs(run["t_full_end"] - 89 * us) < 1 and run["t_end_how"] == "curve", run)

    # 末段在动的门（defaults-log.md 1.65）：同一份证据，run 的采样级终点放在帧 96（晚于真值 90），看终点认不认结尾窗
    def settle(boxes, starts=True, t_end=96, **job_extra):
        r = dict(run, t_start=P(30), t_end=P(t_end), t_full=None, **({"boxes": boxes} if boxes else {}))
        r.pop("t_end_how", None), r.pop("t_full_end", None)
        j = dict(rb.make_job(r, P(6)), **job_extra)
        j["measured"] = ER.measured_from_records(on if starts else None, on if starts else None, off, r["t_end"], P(6), CLK)
        rb.apply(j, None, None)
        return r, j
    t78, t84 = P(78), P(84)
    bx = [200, 10, 300, 30]                                                    # 轨迹离屏边远（字高 20 px）
    mv = lambda k: [bx[0] - k, bx[1], bx[2] - k, bx[3]]                        # 往左飞 k px
    r_fly, j_fly = settle([[P(30), bx], [t78, mv(40)], [t84, mv(60)]])                  # 最后一步 20 px = 1 个字高
    r_slow, _ = settle([[P(30), bx], [t78, mv(40)], [t84, mv(48)]])                     # 最后一步 8 px = 0.4 个字高
    r_stop, _ = settle([[P(30), bx], [P(42), mv(40)], [t84, mv(48)]])                   # 早停：收尾点隔 7 个间隔、摊下来 0.06
    r_out, _ = settle([[P(30), bx], [t78, [0, 10, 40, 30]], [t84, [0, 12, 20, 28]]])     # 出屏：左沿贴屏边、右沿走 20 px，框被裁矮
    r_still, _ = settle(None)
    r_bare, j_bare = settle([[P(30), bx], [t78, mv(40)], [t84, mv(60)]], starts=False)
    r_grow, _ = settle([[P(30), bx], [t78, mv(40)], [t84, [bx[0] - 40, bx[1], bx[2] + 20, bx[3]]]])   # 只有右沿走 60 px：形变
    r_late, _ = settle([[P(30), bx], [t78, mv(40)], [t84, mv(60)]], t_end=84)        # 证据（帧 90）晚于采样级（帧 84）
    r_union, _ = settle([[P(30), bx], [t78, mv(40)], [t84, [bx[0] - 60, bx[1], bx[2] - 40, bx[3]]]], off_box=mv(60))
    r_right, _ = settle([[P(30), bx], [t78, [150, 10, 195, 30]], [t84, [170, 10, 200, 30]]], frame_size=(200, 100))  # 右沿贴屏边
    check("**末段在动的 run 终点留采样级**（t_end_how = moving，不填完全显示结束），起点照样回抠到帧 30；出屏的（贴边那条边不动、框被裁矮）也算",
          r_fly["t_end"] == P(96) and r_fly["t_end_how"] == "moving" and r_fly["t_full_end"] is None
          and abs(r_fly["t_start"] - 30 * us) < 1 and j_fly["refined"] and j_fly.get("moving_end")
          and r_out["t_end_how"] == "moving" and r_out["t_end"] == P(96), (r_fly, r_out))
    check("末段在动的门不碰静止 / 慢移 / 早停 / 只有一条边在动（形变）的 run：终点照旧认证据（帧 90、curve）",
          all(abs(r["t_end"] - 90 * us) < 1 and r["t_end_how"] == "curve" for r in (r_still, r_slow, r_stop, r_grow)),
          [(r["t_end"], r.get("t_end_how")) for r in (r_still, r_slow, r_stop, r_grow)])
    check("末段在动的门只拒收比采样级早的终点：证据晚于采样级的照收（帧 90、curve）",
          abs(r_late["t_end"] - 90 * us) < 1 and r_late["t_end_how"] == "curve", r_late)
    check("末段在动的门：收尾点是并集时按 obs 里最后一次观测的真实框判平移；右沿贴屏边（画面尺寸来自产物）只看左沿",
          r_union["t_end_how"] == "moving" and r_union["t_end"] == P(96)
          and r_right["t_end_how"] == "moving" and r_right["t_end"] == P(96), (r_union, r_right))
    check("末段在动、起点也没证据的 run：时刻全不动、不算回抠成功，但 t_end_how 记 moving（数得出来）",
          r_bare["t_end"] == P(96) and r_bare["t_end_how"] == "moving" and not j_bare["refined"]
          and j_bare.get("moving_end"), r_bare)
    # **开放边界**（在线证据）：字其实还在屏上、链却在帧 90 那个采样点断了（det 切碎、读数变了）——退回判据一路像到链断的采样点
    on_o, off_o, _ = run_synth(P, gone_at=110)
    m_o = ER.measured_from_records(None, None, off_o, P(90), P(6), CLK)
    check("**开放边界**：最后还像的帧到了链断那个采样点（帧 90）-> 工作线程记 ncc_open、ncc_end = 帧 91；结算记 open、t_end 只是下界、"
          "不填完全显示结束；早一帧就不像了的（上面那份）照旧是 ncc",
          off_o["ncc_open"] is True and off_o["ncc_end"] == P(91) and m_o[4] == "open" and m_o[1] and m_o[3] is None
          and m_o[0] == P(91) and ER.measured_from_records(None, None, dict(off, gone=None), P(90), P(6), CLK)[4] == "ncc",
          (off_o, m_o))
    check("没有任何证据 = None（该条原样退回，同 no_evidence）",
          ER.measured_from_records(None, None, None, 1, 1, CLK) is None
          and ER.measured_from_records({"short": True, "lo": 0, "hi": 1}, None, None, 1, 1, CLK) is None)
    # **辅助流不是每帧都要时**（60 fps 上辅助 24 fps + 采样 10 fps，两种桶的公共细分）：窗口按时间取真实的辅助帧、证据不 short；
    # 阶段 2 重建的 ts 是 [lo, hi] 里辅助流的目标点（辅助桶与采样桶的 T_k），三个时刻离真值不超过辅助帧的间距
    C24 = AuxClock(Clock(24), SampleClock(10))
    ong, offg, stg = run_synth(P, clock=C24)
    sg = ER.sig_from_records(ong, ong, C24)
    check("**辅助流隔帧（24 fps）：证据齐全；重建的 ts 是目标点**（证据里不存每帧时刻）",
          stg["short_windows"] == 0 and sg is not None and sg["ts"] == C24.targets_us(ong["lo"], ong["hi"])
          and sg["ts"][0] >= ong["lo"] and sg["ts"][-1] <= ong["hi"], (stg, sg and sg["ts"][:6]))
    check("辅助流隔帧：首字 / 全字 / 消失离真值不超过 3 帧（辅助帧间距 2~3 帧）",
          abs(ong["first_rise"] - 30 * us) <= 3 * us and abs(ong["full_glyph"] - 42 * us) <= 3 * us
          and offg["gone"] is not None and abs(offg["gone"] - 90 * us) <= 3 * us,
          (ong["first_rise"] / us, ong["full_glyph"] / us, offg["gone"] and offg["gone"] / us))
    # **逐帧候选也吸附到目标点**：pts 按毫秒取整的素材（yuka）上证据里的帧时刻离目标点零点几毫秒，不吸附就和吸附过的外推值 /
    # 逐字格直线混着比——FUSE_TOL_US 正好 3 帧，first_old 早 0.33 ms 就和外推值拆成两簇、首字落到采样级起点上。
    # 数取自 yuka-f5 15063.5 s「すでに十分お話はしましたし」的真实证据（旧臂 15063.400、修之前 15063.500，真值 15063.417）
    from flowocr.extract import typewriter_fuse as TF
    C60 = AuxClock(Clock(60), SampleClock(2))
    on_y = {"lo": 15_062_950_000, "hi": 15_064_500_000, "n": 13, "text": "すでに十分お話はしましたし",
            "first_old": 15_063_383_000, "first_rise": 15_063_517_000, "full_glyph": None,
            "cell": [15_063_540_250.0, 15_063_711_250.0]}
    sy = ER.sig_from_records(on_y, on_y, C60)
    est_y = TF.combine(sy, 15_063_500_000, 15_064_000_000, 500_000,
                       [(15_063_500_000, 5), (15_064_000_000, 13)], None, 16_577.380952467236)
    check("**逐帧候选（first_old / first_rise / full_glyph）吸附到目标点**，和外推值按同一组点比 3 帧容差："
          "毫秒取整的 first_old 不再被拆出外推值那一簇（yuka-f5 那条首字 15063.400，不是采样级 15063.500）",
          sy["first_old"] == 15_063_383_333 and sy["first_rise"] == 15_063_516_667 and sy["full_glyph"] is None
          and est_y["first"] == 15_063_400_000, (sy and {k: sy[k] for k in ("first_old", "first_rise")}, est_y))
    # **时刻就是帧自己的 pts**：同一段像素、时间轴整体挪 0.25 s（15 帧，目标点也正好挪 15 个），三个时刻和窗口端点必须跟着挪
    SH = 250_000
    on2, off2, _ = run_synth(lambda i: P(i) + SH)
    check("**证据里的时刻都是帧自己的 t_us**：时间轴整体偏 0.25 s，窗口端点、首字 / 全字 / 消失跟着偏",
          on2["lo"] - on["lo"] == SH and on2["hi"] - on["hi"] == SH and on2["first_rise"] - on["first_rise"] == SH
          and on2["full_glyph"] - on["full_glyph"] == SH and off2["gone"] - off["gone"] == SH
          and off2["last_full"] - off["last_full"] == SH and off2["ncc_end"] - off["ncc_end"] == SH, (on2, off2))
    check("重建也一样（ncc_end / 目标点都跟着挪）",
          ER.measured_from_records(on2, on2, off2, 0, P(6), CLK)[0] - ER.measured_from_records(on, on, off, 0, P(6), CLK)[0] == SH
          and ER.sig_from_records(on2, on2, CLK)["ts"][0] - ER.sig_from_records(on, on, CLK)["ts"][0] == SH)
    # **回补把变化点前移 -> 这一段的证据作废**（审计 P2）：帧环只留几个采样间隔，重新量不可能，
    # 所以标 stale、第二遍当没量到（口径同 short），该 run 退回采样级
    on3, off3, st3 = run_synth(P, stale_at=7)
    check("回补改写历史 -> `edge` 证据标 stale、当没量到（不是拿错窗口的时刻去写产物）",
          on3.get("stale") and st3["stale_windows"] >= 1 and not ER.usable(on3)
          and ER.measured_from_records(on3, on3, dict(off3, stale=True), 7, 1, CLK) is None, (on3.get("stale"), st3))
    check("stale 的 off 不参与结尾判决，但 on 还能用时打字机那一侧照旧",
          ER.usable(off) and not ER.usable(dict(off, stale=True))
          and ER.measured_from_records(on, on, dict(off, stale=True), 123, 1, CLK)[0] == 123)
    # refine_from_obs：按 run 的首行 / 末行认领证据（同一行位置）
    d = Path(tempfile.mkdtemp())
    obs = d / "o.jsonl"
    obs.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in [
        {"_meta": {"aux_clock": CLK.as_list(), "frame_key": "t_us"}},
        {"t_us": P(30), "box": box, "text": "a", "edge": {"on": on}},
        {"t_us": P(84), "box": box, "text": "abcde", "edge": {"off": off}},
        {"t_us": P(84), "box": [20, 200, 120, 220], "text": "zzz", "edge": {"off": off}},
    ]) + "\n", encoding="utf-8")
    run2 = dict(run)
    j2 = rb.make_job(run2, P(6))
    ev = rb.refine_from_obs([j2], obs, us, P(6))
    check("refine_from_obs：首行的 on + 末行的 off 认领到这条 run，别的行位置的 off 不认（默认救回作废证据，这里没有作废的）",
          ev == {"on_rows": 1, "off_rows": 2, "jobs": 1, "jobs_with_on": 1, "jobs_with_off": 1,
                 "off_rows_salvaged": 0, "jobs_with_off_salvaged": 0} and "measured" in j2, ev)
    # 采样间隔不等长（VFR / 不整除）：段首证据在 run 起点前 1.03 个名义间隔那一票上，也要认领到
    run3 = dict(run, t_start=round(30 * us + 1.03 * 6 * us))
    j3 = rb.make_job(run3, P(6))
    ev3 = rb.refine_from_obs([j3], obs, us, P(6))
    check("refine_from_obs：「前一票」按 1.5 个名义间隔找（间隔比名义长一帧时照样认领段首证据）",
          ev3["jobs_with_on"] == 1, ev3)
    # 停着一跳拆开的前段：终点夹到了后段首票（不等距网格），"终点 − 一个间隔"不是末票；末票由 last_of 给
    run4 = dict(run, id=7, t_end=P(87))
    ev4 = [rb.refine_from_obs([rb.make_job(dict(run4), P(6))], obs, us, P(6), last_of=lo)["jobs_with_off"] for lo in (None, {7: P(84)})]
    check("refine_from_obs：终点不是末票 + 一个间隔的事件按 last_of 给的末票认领结尾证据", ev4 == [0, 1], ev4)
    obs_old = d / "old.jsonl"
    obs_old.write_text(json.dumps({"_meta": {"stride": 6}}) + "\n", encoding="utf-8")
    check("refine_from_obs：obs 没记 aux_clock（旧的帧号口径）就报错，不拿别的时间桶吸附",
          raises(lambda: rb.refine_from_obs([rb.make_job(dict(run), P(6))], obs_old, us, P(6)), ValueError))


def t_slot_fits_why() -> None:
    print("build_tracks.slot_fits_why")
    import random

    from flowocr.analyze import build_tracks as bt

    rng = random.Random(7)

    def sig():
        x0 = rng.uniform(0, 1500); y0 = rng.uniform(0, 1000)
        ch = rng.uniform(8, 60)
        h = ch * rng.choice((1.0, rng.uniform(2, 10)))         # 列长 > 列宽的是竖排的列
        return (x0 + rng.uniform(10, 300) / 2, x0, x0 + rng.uniform(10, 400),
                y0, y0 + rng.uniform(10, 300), h, ch, 1.0 if h > ch else 0.0)

    pairs = [(sig(), sig()) for _ in range(500)]
    same = all(bt.slot_fits(a, b, 1920, True) == bt.slot_fits_why(a, b, 1920, True)[0]
               for a, b in pairs)
    check("slot_fits 就是 slot_fits_why 的第一个返回值（判据只有一份）", same)
    consistent = all((bt.slot_fits_why(a, b, 1920, True)[0] is None)
                     == bool(bt.slot_fits_why(a, b, 1920, True)[1])
                     for a, b in pairs)
    check("不匹配时必须说出是哪一条，匹配时理由为空", consistent)
    hit = {bt.slot_fits_why(a, b, 1920, True)[1] for a, b in pairs} - {""}
    check("随机签名能覆盖到多条判据（否则这个测试没在测东西）",
          len(hit) >= 3, f"只覆盖到 {sorted(hit)}")


def t_slot_orient_gate() -> None:
    print("build_tracks：跨窗缝合的方向门（owner 2026-12-07 定为唯一行为，defaults-log.md 1.90）")
    from flowocr.analyze import build_tracks as bt

    def run(box, text):
        return bt.Run(box=box, text=text, t_start=0, t_end=1, n_obs=1, conf=1.0)
    # 竖排集片段 5（852×480）：上方的横排标题和右边的竖排列，除了方向，几何上过得了缝合的全部几何门
    runs = [run([11, 60, 834, 179], "金川案成功も称賛なし"),
            run([621, 43, 725, 338], "マジドに"), run([529, 40, 647, 476], "見てるよね？"), run([658, 46, 802, 460], "紗耶の活躍")]
    title, cols = bt.region_geom(runs, [0]), bt.region_geom(runs, [1, 2, 3])
    cols_h = cols[:7] + (0.0,)            # 同一块几何、只把方向改成横排：两边都横排时 y 尺度按字号，正是没有门时的判法
    check("门要拦的形状：片段 5 的标题和竖排列只差方向（把竖排一边当横排，其余几何门都过）",
          bt.slot_fits(title, cols_h, 852, True) is not None and bt.slot_fits(cols_h, title, 852, True) is not None)
    check("横排为主和竖排为主的不缝，理由是方向（两个方向都拦）",
          bt.slot_fits_why(title, cols, 852, True) == (None, "横竖不同")
          and bt.slot_fits_why(cols, title, 852, True) == (None, "横竖不同"))
    check("同方向的照旧（两边都竖排、两边都横排）",
          bt.slot_fits(cols, cols, 852, True) is not None and bt.slot_fits(title, title, 852, True) is not None)
    check("方向门排在所有判据最前：锚点关着（--no-slot-anchor）也拦",
          bt.slot_fits_why(title, cols, 852, False) == (None, "横竖不同"))
    wr = [{"runs": [0]}, {"runs": [1, 2, 3]}]
    on = bt.stitch_slots(runs, wr, 852, 480)
    on_r = bt.stitch_slots(runs, wr, 852, 480, reassign=True)
    check("stitch_slots：标题和竖排列拆成两个槽位（重分配开着、关着都是）", len(on) == 2 and len(on_r) == 2, (on, on_r))
    sc = lambda slots: bt.slot_consistency(runs, wr, slots, 852, True, False, bt.SLOT_SPAN_RATIO, "median")  # noqa: E731
    check("slot_consistency 用同一道门：硬并成一个槽位的报『横竖不同』，缝合出来的槽位 0 个不满足",
          sc([[0, 1]])[2].get("横竖不同", 0) >= 1 and sc(on)[0] == 0, (sc([[0, 1]]), sc(on)))
    try:
        bt.make_parser().parse_args(["x.jsonl", "--outdir", "o", "--no-slot-orient-gate"])
        gone = False
    except SystemExit:
        gone = True
    check("CLI：方向门没有开关（--no-slot-orient-gate 不认）", gone and not hasattr(bt.make_parser().parse_args(["x.jsonl", "--outdir", "o"]), "slot_orient_gate"))
    from flowocr.analyze import cluster_layers as CL
    L = CL.Layers("t", Path("o.jsonl"), "v", 852, 480, 1, CL._args("t", []), runs, wr, "")
    check("cluster_layers.stitch（聚类的尺）缝出来的和生产一样拆开", len(CL.stitch(L)) == 2, CL.stitch(L))
    try:
        CL.check_extra(["--slot-orient-gate"])
        ok = False
    except SystemExit:
        ok = True
    check("聚类的尺 --build-args 不认方向门的旗", ok and "slot_orient_gate" not in CL.STITCH_ARGS + CL.LAYER_ARGS)


def t_evpair() -> None:
    """事件配对的判据（`dev_tools/evpair.py`）——**只有一份**，而且和遍历顺序无关。

    2026-09-19 复审抓到的：`arm_events` 是"全局按 IoU 排序后独占分配"，
    `text_direction` 却另写了一份"逐个事件挑当前最优"——后者换个事件顺序结果就可能不同，
    而两者回答的是同一个问题。抽成共享层之后，这里钉住三条不变量。
    """
    print("evpair（事件配对）")
    import random

    import evpair

    def ev(x0, y0, x1, y1, t0, t1, text=""):
        return {"box": [x0, y0, x1, y1], "t_start": t0, "t_end": t1, "text": text}

    a1 = [ev(0, 0, 100, 40, 0, 1000), ev(0, 0, 100, 40, 2000, 3000)]
    b1 = [ev(2, 1, 101, 41, 100, 1100), ev(2, 1, 101, 41, 2100, 3100)]
    pa, pb = evpair.pair_events(a1, b1, 0.7)
    check("同一处的两段**按时间各配各的**（不会串到另一段上）", pa == {0: 0, 1: 1}, pa)
    check("反向表和正向表一致", pb == {0: 0, 1: 1}, pb)

    far = [ev(0, 0, 100, 40, 0, 1000), ev(500, 0, 600, 40, 0, 1000)]
    near = [ev(0, 0, 100, 40, 0, 1000)]
    pa, _ = evpair.pair_events(far, near, 0.7)
    check("**一对一**：B 只有一个事件时，A 里只能有一个配上", len(pa) == 1 and 0 in pa, pa)

    check("时间不重叠就不配（几何像也不行）",
          evpair.pair_events([ev(0, 0, 100, 40, 0, 1000)],
                             [ev(0, 0, 100, 40, 5000, 6000)], 0.7) == ({}, {}), "配上了")

    # **和遍历顺序无关**：把两侧打乱再配，配出来的"事件对"集合必须一样
    rng = random.Random(3)
    ea = [ev(x, 0, x + 100, 40, t, t + 900) for x in (0, 60, 300) for t in (0, 1000, 2000)]
    eb = [ev(x + 3, 1, x + 102, 41, t + 50, t + 950) for x in (0, 60, 300) for t in (0, 1000, 2000)]
    base = {(id(ea[i]), id(eb[j])) for i, j in evpair.pair_events(ea, eb, 0.7)[0].items()}
    same = True
    for _ in range(20):
        ia, ib = list(range(len(ea))), list(range(len(eb)))
        rng.shuffle(ia)
        rng.shuffle(ib)
        sa, sb = [ea[i] for i in ia], [eb[j] for j in ib]
        got = {(id(sa[i]), id(sb[j])) for i, j in evpair.pair_events(sa, sb, 0.7)[0].items()}
        same &= got == base
    check("**打乱两侧的顺序，配出来的事件对集合不变**（原来那份逐个贪心的会变）", same)


def t_nameplate_track() -> None:
    """名牌这一层的结构不变量（2026-09-20 接进管线时补，复审第 3 条）。

    两条：**打标不删**（名牌轨里的事件必须同时还在它自己的区域轨里），
    以及**判据只有一份**（`build_tracks` 不许自己重写一遍，调 `uigate`）。
    """
    print("名牌轨：打标不删 + 判据只有一份")
    import re

    from flowocr.analyze import build_tracks as bt
    from flowocr.analyze import uigate

    src = (ROOT / "src" / "flowocr" / "analyze" / "build_tracks.py").read_text(encoding="utf-8")
    check("build_tracks 挑名牌调的是 uigate，没自己写一份",
          "uigate.pick_nameplates(" in src
          and not re.search(r"def .*nameplate.*\(", src))
    check("uigate.py 进了代码指纹文件表（产物变了要追溯得到）",
          "src/flowocr/analyze/uigate.py" in bt.CODE_FP_FILES, bt.CODE_FP_FILES)

    # 一个最小的 doc：两条 run，一条是名牌（在正文带上方、时长更长、文本重复）
    body = [uigate.Item((300, 880, 1600, 925), t, t + 4_000_000, f"这是第{i}句台词，够长了", key=("b", i))
            for i, t in enumerate(range(0, 40_000_000, 5_000_000))]
    plate = [uigate.Item((300, 800, 500, 845), t, t + 4_500_000, "階堂ヒロ", key=("p", k))
             for k, t in enumerate(range(0, 40_000_000, 5_000_000))]
    keys = {it.key for it in body}     # 主轨成员：正文那几条
    got = uigate.pick_nameplates(body + plate, win_us=120_000_000, body=keys)
    check("名牌挑得出来（在正文带上方 + 时长 ≥ 台词 + 词表小）",
          got and all(it.text == "階堂ヒロ" for it in got), [it.text for it in got][:3])
    check("正文自己不会被当成名牌", all(it not in body for it in got))
    # 把正文的时长拉长到名牌之上 → 第 6 条判据（时长 ≥ 台词）把它挡掉
    long_body = [uigate.Item(b.box, b.t0, b.t0 + 9_000_000, b.text, key=b.key) for b in body]
    check("正文更长时名牌被挡掉（owner 09-19：时长通常 >= 台词）",
          not uigate.pick_nameplates(long_body + plate, win_us=120_000_000, body=keys))
    # **窗里东西太少就不判**（`len(chunk) < 10` 那条地板）：窗开到 10 秒时每窗只剩两三条，
    # 带都聚不出来。钉住这个行为——它解释了"为什么窗不能开太小"。
    check("窗太小（每窗不足 10 条）时一条都不挑，不会瞎判",
          not uigate.pick_nameplates(body + plate, win_us=10_000_000, body=keys))

    # **正文带拿主轨当参照**（`body`，main-runs 计划）：没台词的窗里菜单当正文、上方的按钮标成名牌（F4）
    check("给了主轨成员：窗里没有主轨成员就一条不标（菜单不再当正文）",
          not uigate.pick_nameplates(body + plate, win_us=120_000_000, body=set()))
    check("给了主轨成员：名牌自己进了主轨也不把正文带顶上去（正文长度门留着）",
          {it.text for it in uigate.pick_nameplates(body + plate, win_us=120_000_000,
                                                    body=keys | {it.key for it in plate})} == {"階堂ヒロ"})
    # 占比门留着：主轨里一闪而过的两个框位（夹在名牌和正文之间）不许把正文带顶上去（G6：f-hsr-s3 的 `虚照`）
    flash = [uigate.Item((300, 820, 900, 865), 1_000_000, 1_500_000, "一闪而过的半截台词", key=("f", 0)),
             uigate.Item((1000, 825, 1600, 870), 6_000_000, 6_500_000, "另一处一闪而过的字", key=("f", 1))]
    check("给了主轨成员：一闪而过的主轨框位不把正文带顶上去（占比门留着）",
          {it.text for it in uigate.pick_nameplates(body + plate + flash, win_us=120_000_000,
                                                    body=keys | {it.key for it in flash})} == {"階堂ヒロ"})
    menu = [uigate.Item((300, 880, 1600, 925), t, t + 4_000_000, f"菜单第{i}项说明文字够长", key=("m", i))
            for i, t in enumerate(range(0, 40_000_000, 5_000_000))]
    check("给了主轨成员：正文带只认含主轨成员的框位（只有菜单的窗不标）",
          not uigate.pick_nameplates(menu + plate, win_us=120_000_000, body=keys))


def t_within_regions() -> None:
    """非区域轨只装区域轨已有的 run（2026-10-05：`--srt-mode body` 的筛行按上下文定，
    同一条 run 在区域轨里被筛、在主轨 / 名牌轨里留下，写到最后被 schema 拦下，12 臂崩 2 臂）。"""
    print("非区域轨的段：只留区域轨里已有的 run")
    from types import SimpleNamespace

    from flowocr.analyze import build_tracks as bt

    a, b, c = (SimpleNamespace(text=t) for t in ("甲", "乙", "丙"))
    segs = [(0, 10, [a, b]), (10, 20, [c]), (20, 30, [b])]
    got, dropped = bt.within_regions(segs, {id(a), id(b)})
    check("区域轨筛掉的行拿掉、拿空的段整段丢、其余原样",
          [(s, e, [r.text for r in rs]) for s, e, rs in got] == [(0, 10, ["甲", "乙"]), (20, 30, ["乙"])] and dropped == 1,
          (got, dropped))
    src = (ROOT / "src" / "flowocr" / "analyze" / "build_tracks.py").read_text(encoding="utf-8")
    check("主轨和名牌轨的段都过这道闸", src.count("within_regions(cue_segments(") == 2)


def t_column_regions() -> None:
    """竖排列的相邻判据只有一份（`textdir.columns_adjacent`，阶段 3 拆 `col` 行也用它）：建轨并区照旧按列轨的中位数判、宽比门是 `--region-h-ratio`。"""
    print("竖排列：建轨并区的相邻判据")
    from flowocr.analyze import build_tracks as bt
    from flowocr.artifacts import textdir

    check("列宽比门的默认值和建轨的 REGION_H_RATIO 相等", textdir.COL_W_RATIO == bt.REGION_H_RATIO)
    adj = textdir.columns_adjacent
    a = (0, 100, 50, 20)
    check("判据逐项：cx 差 ≤ 2.2 个较窄列宽且上下有重叠算相邻；远了、宽比超门、上下不重叠都不算；宽比门 0 = 不看",
          [adj(a, (10, 110, 94, 20), 1.7), adj(a, (10, 110, 95, 20), 1.7), adj(a, (10, 110, 80, 40), 1.7),
           adj(a, (10, 110, 80, 40), 0), adj(a, (100, 200, 70, 20), 1.7)] == [True, False, False, True, False])

    def run(box, text):
        return bt.Run(box=box, text=text, t_start=0, t_end=1_000_000, n_obs=1, conf=1.0)
    # 片段 8 的样子：两个挨着的小标签（宽 38）和一整列大字说明（宽 118，在画面另一头），再加一列紧挨着说明、宽一倍多的列
    runs = [run([1126, 810, 1164, 901], "応接室"), run([1070, 808, 1108, 901], "校長室"),
            run([24, 52, 142, 1044], "各々隠れる場所が決定"), run([150, 60, 400, 1000], "とても太い列の字")]
    tracks = [[0], [1], [2], [3]]
    got = sorted(sorted(g) for g in bt.build_regions(runs, tracks, 1920, 1080))
    check("建轨并区：挨着的两列并成一块，远处的列、宽比超门的列各自一块", got == [[0, 1], [2], [3]], got)
    got = sorted(sorted(g) for g in bt.build_regions(runs, tracks, 1920, 1080, h_ratio=0))
    check("--region-h-ratio 0 也关掉列宽比门（挨着的宽列并进来），远处的列仍然分开", got == [[0, 1], [2, 3]], got)


def t_region_assign() -> None:
    """窗内并区的连块方式（`--region-assign`，cluster-uf 实验）：默认 `uf` 照旧是并查集；两条实验臂不沿一串相邻行传染、对话框（名牌 + 两三行）照旧一块。"""
    print("窗内并区：连块方式")
    import inspect
    from flowocr.analyze import build_tracks as bt
    from flowocr.analyze import slot_pairs as SP

    def row(y, text, h=30, x0=400, x1=1500, t=0):
        return bt.Run(box=[x0, y, x1, y + h], text=text, t_start=t, t_end=t + 1_000_000, n_obs=2, conf=0.9)
    # 一列菜单：8 行、行距 1.6 个字高，每一步都过两两相邻的门（2.2），两端隔 11 个字高
    menu = [row(100 + 48 * k, f"項目{k}") for k in range(8)]
    # 对话框：名牌（字高 0.8）在上、三行正文行距 1.3 个字高
    box = [row(760, "アキラ", h=24, x0=400, x1=560), row(800, "一行目"), row(839, "二行目"), row(878, "三行目")]
    one = lambda rs: [[i] for i in range(len(rs))]   # noqa: E731
    sig = inspect.signature(bt.build_regions).parameters["assign"].default
    check("默认是并查集 `uf`，命令行默认同一个值", sig == "uf"
          and bt.make_parser().parse_args(["o.jsonl", "--outdir", "o"]).region_assign == "uf")
    check("uf：菜单一整列串成一块（传染，现行行为）", len(bt.build_regions(menu, one(menu), 1920, 1080)) == 1)
    for arm in ("seed", "cap"):
        got = bt.build_regions(menu, one(menu), 1920, 1080, assign=arm)
        span = max((max(menu[i].cy for i in g) - min(menu[i].cy for i in g)) / 30 for g in got)
        cap = 2 * bt.REGION_SEED_R if arm == "seed" else bt.REGION_CAP_SPAN
        check(f"{arm}：菜单拆成几块、每块行心跨度封顶（不沿相邻行传染）", len(got) >= 2 and span <= cap, (got, span))
        check(f"{arm}：名牌 + 三行台词的对话框照旧一块",
              bt.build_regions(box, one(box), 1920, 1080, assign=arm) == [[0, 1, 2, 3]],
              bt.build_regions(box, one(box), 1920, 1080, assign=arm))
    check("三种连块方式用同一道两两相邻判据：两两都不相邻的轨哪种都不并",
          all(len(bt.build_regions([row(100, "上"), row(600, "下")], [[0], [1]], 1920, 1080, assign=a)) == 2
              for a in bt.REGION_ASSIGN))
    # seed 的契约是"限制链式扩张"、不是"只许直接邻接种子"：行距 2 个字高的一串，接力到种子半径内的入组，出了半径的另开块
    chain = [row(100 + 60 * k, f"行{k}") for k in range(4)]          # 离种子 0 / 2 / 4 / 6 个字高
    got = sorted(sorted(g) for g in bt.build_regions(chain, one(chain), 1920, 1080, assign="seed"))
    check(f"seed：经中间行接力、离种子 4 个字高（≤ {bt.REGION_SEED_R:g}）的入组，6 个字高的另开块",
          got == [[0, 1, 2], [3]], got)
    # cap 混排：一行横排压在五列竖排上（列宽 20、列心横跨 160 px）。整块几何按 `linked` 的约定（有横排就按横排看），结果和输入顺序无关
    cols = [row(300, "あいう", h=45, x0=500 + 40 * k, x1=520 + 40 * k) for k in range(5)]
    head = row(307, "横に長い見出しの行", x0=480, x1=700)
    orders = [cols + [head], [head] + cols]
    groups = [sorted(sorted(id(rs[i]) for i in g) for g in bt.build_regions(rs, one(rs), 1920, 1080, assign="cap")) for rs in orders]
    check("cap：横排行和竖排列混在一块时，分组和输入顺序无关", groups[0] == groups[1] and all(bt.vertical_run(c) for c in cols), groups)
    raised = False
    try:
        bt.build_regions(menu, one(menu), 1920, 1080, assign="nope")
    except ValueError:
        raised = True
    check("不认识的连块方式报错，不静默退回并查集", raised)
    from flowocr.analyze import cluster_layers as CL

    def rejects(extra, forbid=()):
        try:
            CL.check_extra(extra, forbid)
        except SystemExit:
            return True
        return False
    check("尺的 --build-args 按写出来的选项查：--min-obs、--matcher（会换匹配器补丁）、缩写都拒，"
          "--region-assign / --slot-h-ratio 收；各臂覆盖的 --slot-geom 在抽样 / 评分入口拒",
          rejects(["--min-obs", "5"]) and rejects(["--matcher", "naninovel"]) and rejects(["--region-ass", "cap"])
          and not rejects(["--region-assign", "cap"]) and not rejects(["--slot-h-ratio=2"])
          and not rejects(["--slot-geom", "pooled"]) and rejects(["--slot-geom", "pooled"], tuple(SP.ARM_DESTS.values())))
    check("尺的各臂覆盖的旋钮都登记在 ARM_DESTS 里（登记的才在 --build-args 里拒）",
          {k for v in SP.ARMS.values() for k in v} <= set(SP.ARM_DESTS)
          and set(SP.ARM_DESTS.values()) <= set(CL.STITCH_ARGS), SP.ARM_DESTS)
    win = []
    for w in ("0", "1e-7", "nan", "inf", "1e308"):
        try:
            CL.load("__no_such_tag__", ["--window-sec", w])
        except SystemExit as e:
            win.append("微秒" in str(e))
        except Exception as e:                            # 没拦住、走到了找 obs
            win.append(repr(e))
    check("尺的窗长按换成微秒之后的值查：0、1e-7 s（换出来 0 µs）、nan / inf / 1e308 都在读 obs 之前拒（不抛 traceback）",
          win == [True] * 5, win)


def t_row_order() -> None:
    """cue 里的行序：先分行、行从上往下、行内从左往右（cue-shape 计划的 c）。"""
    print("行序：分行之后行内从左到右")
    from types import SimpleNamespace

    from flowocr.analyze import build_tracks as bt
    from flowocr.artifacts import tracksio

    def run(t, box):
        return SimpleNamespace(text=t, box=box, t_start=0, cy=(box[1] + box[3]) / 2, cx=(box[0] + box[2]) / 2)
    top = run("君は私の凶器。", [400, 860, 700, 905])
    left = run("大魔女を", [400, 921, 560, 966])          # 破折号断开的同一行：左半截纵向中心略低
    right = run("ユキを殺す【犯人】は、", [640, 918, 1000, 964])
    last = run("私の役割だ。", [400, 980, 640, 1025])
    got = [r.text for r in bt.row_order([last, right, top, left])]
    check("破折号断开的同一行按左沿排、行从上往下", got == ["君は私の凶器。", "大魔女を", "ユキを殺す【犯人】は、", "私の役割だ。"], got)
    check("输入顺序不影响结果（segment_runs 拿 id 列表判内容没变）",
          [r.text for r in bt.row_order([left, top, last, right])] == got)
    tall = [400, 860, 900, 966]                          # 一个框装着两行
    check("高框不和旁边的单行框串成一行（字高比 > 1.7）",
          not tracksio.same_row(tall, [950, 860, 1200, 905], "二行の\n高い框", "単行"))
    # 竖排（vertical-text 计划）：三列竖排说明字（片段 5 的 15 s），读序是列从右往左；同一列被切成上下两截时按上沿拼成一列
    c1 = run("紗耶の活躍", [658, 46, 802, 460])
    c2 = run("もっとみんな", [539, 37, 632, 474])
    c3 = run("褒めてよ！", [452, 40, 551, 436])
    got = [r.text for r in bt.row_order([c3, c1, c2])]
    check("竖排的列从右往左", got == ["紗耶の活躍", "もっとみんな", "褒めてよ！"], got)
    rows = tracksio.rows_of_events([{"text": "てみます", "box": [300, 500, 360, 760]}, {"text": "してみます", "box": [200, 100, 262, 420]},
                                    {"text": "セルフロウリュウ", "box": [300, 60, 362, 470]}])
    check("竖排一列切成上下两截按上沿拼回一列、列从右往左", [r["text"] for r in rows] == ["セルフロウリュウてみます", "してみます"],
          [r["text"] for r in rows])
    check("两根竖条左右并排不算同一行（按列宽比重叠）",
          not tracksio.same_row([300, 60, 362, 470], [200, 100, 262, 420], "セルフロウリュウ", "してみます"))
    # 竖条框装着单个窄字（wuwa 文字墙的「Ⅱ」）照横排排：按列算会被排到所有横排行之后
    rows = tracksio.rows_of_events([{"text": "上の行", "box": [100, 100, 400, 140]}, {"text": "Ⅱ", "box": [100, 160, 120, 200]},
                                    {"text": "下の行", "box": [100, 220, 400, 260]}])
    check("竖条框里的单个窄字照横排按纵向排", [r["text"] for r in rows] == ["上の行", "Ⅱ", "下の行"], [r["text"] for r in rows])
    check("一竖一横不算同一行（同一行要按同一个轴排）",
          not tracksio.same_row([100, 100, 130, 160], [140, 105, 300, 155], "縦列", "横の行"))
    _r = [bt.Run(box=[1800, 200, 1840, y1], text="あいうえおかきくけこ"[:n], t_start=0, t_end=1, n_obs=1, conf=1.0) for y1, n in ((300, 3), (600, 9))]
    check("跨窗缝合的字高：竖排的列量列宽，不量列长", [bt.char_h(r) for r in _r] == [40, 40], [bt.char_h(r) for r in _r])

    def _col(y0, y1, n):            # 一个窗里同一处的竖排列：宽 20 px
        return bt.region_geom([bt.Run(box=[1800, y0, 1820, y1], text="あいうえおかきくけこ"[:n], t_start=0, t_end=1,
                                      n_obs=1, conf=1.0)], [0])
    check("跨窗缝合：同一处竖排列，长句窗（200 px）和短句窗（100 px）缝得上（字高比门量列宽）",
          bt.slot_fits(_col(200, 300, 5), _col(200, 400, 10), 1920, anchor=True) is not None)
    check("跨窗缝合：同一处竖排列两窗错开 40 px 缝得上（共边容差按框高，不按列宽）",
          bt.slot_fits(_col(200, 400, 10), _col(240, 440, 10), 1920, anchor=True) is not None)

    def _geom(boxes, text):
        return bt.region_geom([bt.Run(box=b, text=text, t_start=0, t_end=1, n_obs=1, conf=1.0) for b in boxes],
                              list(range(len(boxes))))
    # 片段 2 的读数：横排字幕带 y 788–1036、字高 156；竖排说明字的槽位 y 71–1005、列宽 96、列长 718。
    # 共边容差、跨度比下限按列长算的话两道门都放空（跨度比 934 / (2 × 156) = 2.99 ≤ 3），字幕带缝进了竖排那块
    _band = _geom([[80, 788, 1826, 944], [80, 880, 1826, 1036]], "何なん俺お前しか会えへんの？")
    _cols = _geom([[700, 71, 796, 789], [600, 287, 696, 1005]], "さくちゃんは意外と力持ち")
    check("跨窗缝合：横排字幕带不缝进同一片高度上的竖排列（方向门拦）",
          bt.slot_fits(_band, _cols, 1920, anchor=True) is None and bt.slot_fits(_cols, _band, 1920, anchor=True) is None,
          bt.slot_fits_why(_band, _cols, 1920, anchor=True))
    _cols_h = _cols[:7] + (0.0,)       # 方向门之下也不放空：同一块几何当横排看，空间尺度按字号，共边 / 跨度比照样拦
    check("跨窗缝合：两边都横排时空间尺度按字号（片段 2 那块几何当横排看也缝不进字幕带）",
          bt.slot_fits(_band, _cols_h, 1920, anchor=True) is None and bt.slot_fits(_cols_h, _band, 1920, anchor=True) is None,
          bt.slot_fits_why(_band, _cols_h, 1920, anchor=True))
    from flowocr.analyze import uigate

    def _top(texts):                   # 每句在屏 10 s、接着排
        f = uigate.Footprint([0, 0, 100, 30], [uigate.Item((0, 0, 100, 30), k * 10_000_000, (k + 1) * 10_000_000, t)
                                               for k, t in enumerate(texts)])
        return uigate.measure(f, 10_000_000 * len(texts), 500_000)["top_share"]
    check("静态 UI 的\"同一句\"：读法在抖的标签、在变的分数还是同一句；轮着换的提问（同一句式换两个字也算）各句不是",
          _top(["Dummy", "Duininy", "Duminy", "Dumny"]) >= 0.5 and _top(["スコア：1000", "スコア：4800", "スコア：600"]) == 1.0
          and _top(["Q・好きな食べ物は？", "Q・休みの日は何してる？", "Q・横浜の印象は？", "Q・絵を描くのは得意？"]) <= 0.25
          and _top(["Q・好きな映画は？", "Q・好きな音楽は？", "Q・好きな料理は？", "Q・好きな動物は？"]) <= 0.25)
    chain = [[0, 0, 100, 40], [110, 25, 210, 85], [220, 70, 320, 110]]   # 中间一个略高的框同时压着上下两行
    check("三个框链式重叠（首尾不重叠）：不做传递闭包、不把上下两行串成一行",
          tracksio.row_index(chain, ["a"] * 3)[0] != tracksio.row_index(chain, ["a"] * 3)[2], tracksio.row_index(chain, ["a"] * 3))


def t_cue_join() -> None:
    """同句合并（`--cue-join on`，cue-shape 计划的 b）：并哪些、不并哪些、藏哪些成员。"""
    print("同句合并：并 / 不并 / 藏")
    from flowocr.analyze import build_tracks as bt
    from flowocr.artifacts import tracksio

    S = 1_000_000
    TOL = S // 2

    def run(text, t0, t1, y=900, x0=400, n=None, name=False):
        r = bt.Run([x0, y, x0 + 40 * max(1, len(text)), y + 40], text, int(t0 * S), int(t1 * S), n if n is not None else max(1, int(2 * (t1 - t0))), 0.9)
        r.nameplate = name
        return r

    def segs_of(rs, join=True):
        return bt.cue_segments(rs, "segment", end_tol_us=TOL, join=join)

    def texts(segs):
        return [[r.text for r in a] for _, _, a in segs]

    # 打字机半截：OCR 把 · / ・ 读得不一样、run 断了
    l1 = run("そして館長は言い、", 0, 10, y=900)
    half = run("飼育·展", 1.5, 3, y=960)             # 读到 3 次：不是杂行，得按"被接上"藏
    full = run("飼育・展示することを決めたのです", 3, 10, y=960)
    got = segs_of([l1, half, full])
    check("半截行续上：并成一条，半截行留作成员", len(got) == 1 and {r.text for r in got[0][2]} == {l1.text, half.text, full.text}, texts(got))
    check("半截行投影时藏（partial）", bt.seg_hide(*got[0], TOL)[1] == {id(half)}, bt.seg_hide(*got[0], TOL))
    check("开头相似：短行错 1 个字照认，错 2 个不认", bt.head_similar("飼育·展", "飼育・展示することを")
          and not bt.head_similar("飼育·展", "飼料が展示"))
    check("以句末标点结尾的一行只认精确前缀（魔裁 `……どうして。` 和下一句 `どうしてユキちゃんは、`）",
          not bt.head_similar("……どうして。", "どうしてユキちゃんは、") and bt.head_similar("君は私の凶器。", "君は私の凶器。大魔女を"))
    check("句末标点读得不一样、后面没字了：照认（同一句重读）", bt.head_similar("Amazonにて販売中!", "Amazonにて販売中！"))
    title, name = run("傭兵", 0, 20, y=860, n=40), run("シュラム", 0, 20, y=820, n=40)
    lead2, line = run("がのオレ", 3, 4, n=2), run("がのオレでも、人間とフェイの関係が", 4, 19)
    check("首帧碎片 + 一直在屏的短称号：并（称号同一条 run 接上就算）", any(lead2 in a and line in a for _, _, a in segs_of([title, name, lead2, line])))
    a, b = run("……どうして。", 0, 2.6), run("どうしてユキちゃんは、", 2.6, 8)
    check("说完的一句和下一句只差一个字：不并", len(segs_of([a, b])) == 2)
    check("--cue-join off 等于原来的切分", texts(segs_of([l1, half, full], join=False))
          == texts(bt.merge_growing_segments(bt.drop_slivers(bt.segment_runs([l1, half, full]), 150_000))))
    # ▼ 一闪一灭（1 字、5 字的误读都算杂行）
    for tri, y, hidden in (("0", 1000, True), ("un2ra", 900, True), ("un2ra", 1000, False)):
        body = run("ありがとう、助かったよ。", 0, 8)
        tip = run(tri, 3, 4, y=y, x0=1000, n=2)
        got = segs_of([body, tip])
        where = "和正文同一行" if y == 900 else "自成一行"
        check(f"▼ 读成 `{tri}`（{where}）一闪：不切开；" + ("藏成杂行" if hidden else "≥ 3 字、自成一行的不藏（可能是晚打出来的真正文）"),
              len(got) == 1 and (id(tip) in bt.seg_hide(*got[0], TOL)[0]) == hidden, texts(got))
    # 名牌抖动、正文是同一条 run
    body = run("それじゃあ、また明日ね。", 0, 8)
    n1, n2 = run("ビリー", 0, 4, y=840, name=True), run("• ビU— •", 4, 8, y=840, name=True)
    check("名牌抖动、正文同一条 run：并", len(segs_of([body, n1, n2])) == 1)
    # 打字机首帧的 1–2 字碎片
    lead = run("は", 0, 0.5, n=1)
    rest = run("はじめまして、よろしくね。", 0.5, 6)
    check("首帧碎片是后一行的前缀、正好在它出现时消失：并", len(segs_of([lead, rest])) == 1)
    # 不并
    a, b = run("今日はいい天気ですね。", 0, 5), run("明日は雨が降るそうです。", 5, 10)
    check("两句不同：不并", len(segs_of([a, b])) == 2)
    a, b = run("今日はいい天気ですね。", 0, 5), run("今日はいい天気ですね。", 6, 10)
    check("同一句、中间空了超过容差：不并", len(segs_of([a, b])) == 2)
    a, b = run("ありがとう！", 0, 5), run("ありがとう！", 5, 10)
    na, nb = run("リン", 0, 5, y=840, name=True), run("ニコ", 5, 10, y=840, name=True)
    check("换了说话人的同一句（正文换了 run、名牌不同）：不并", len(segs_of([a, b, na, nb])) == 2)
    hud = run("矢を放つ", 0, 60, y=200, n=120)
    dlg = run("ここから先は気をつけて進もう。", 10, 15)
    check("常驻 HUD 行一直挂着、对话出现：不并进 HUD 那条（新行要和被接上的行一起消失）",
          not any(len(a) == 2 and a[0].t_start == 0 for _, _, a in segs_of([hud, dlg]) if a[0] is hud and dlg in a and _ == 0), texts(segs_of([hud, dlg])))
    old = run("REJECPREJEC", 0, 10, n=21)
    sup = run("SUPPORTER", 9.5, 20, y=960, n=21)
    new = run("REJECT", 10, 20, n=20)
    check("长命行只有尾巴落在段里、正好在切点消失：不当杂行，换成别的字不并（wuwa 广告横幅）",
          not any({old.text, new.text} <= {r.text for r in a} for _, _, a in segs_of([old, sup, new])), texts(segs_of([old, sup, new])))
    # 别的行（画面字、留着的名字条）挂着、和下一句一起消失时，只读到 1–2 次的短台词被同一处的下一句顶掉（2026-12 hikaru）
    sign = run("元部長", 0, 7, y=500, x0=1500, n=14)
    short, nxt = run("女子です", 2, 3, n=2), run("いやそんな急がなくていいですから", 3, 7, x0=300)
    got = segs_of([sign, short, nxt])
    check("短台词被同一处的另一句顶掉：不并，短台词看得见",
          not any(short in a and nxt in a for _, _, a in got)
          and any(short in a and id(short) not in bt.seg_hide(s, e, a, TOL)[0] for s, e, a in got), texts(got))
    for r_text, q_text in (("モ一ニ工", "モーニエ"), ("姬子", "姫子"), ("Amazonicz饭亮年！", "Amazonにて販売中!"),
                           ("……私は擬似ドライ", "·私は擬似ドライブの完成に向けて")):
        p, q = run(r_text, 2, 3, n=1), run(q_text, 3, 7)
        check(f"同一处的重读（`{r_text}` → `{q_text}`）不算换了一句：照并", len(segs_of([sign, p, q])) == 1, texts(segs_of([sign, p, q])))
    p, q = bt.Run([410, 900, 434, 940], "h", 2 * S, 3 * S, 1, 0.9), run("ん……手持ちの情報では判断できませんが。", 3, 7, x0=400)
    p.nameplate = False
    check("打字机首帧乱读（1–2 字、窄、落在后一行的开头）：照并", len(segs_of([sign, p, q])) == 1, texts(segs_of([sign, p, q])))
    # 首帧乱读只认读到 1–2 次的（diff 审查 neon S2）：长命的 1–2 字短台词后接同一处的长句时拆开、看得见；
    # 读到 1–2 次的照并——已知代价：有别的行挂着时它并进下一句、按杂行藏掉（前面紧接着上一句时拆开本来看得见，neon 第 2 轮的反例）
    for t, n in (("はい。", 3), ("うむ…", 6), ("はあ？", 2), ("え", 1)):
        p, q = run(t, 2, 3, x0=560, n=n), run("いやそんな急がなくていいですから", 3, 7, x0=300)
        got = segs_of([sign, p, q])
        apart = not any(p in a and q in a for _, _, a in got)
        check(f"居中的短台词 `{t}`（读到 {n} 次）后接同一处的长句：" + ("不并，看得见" if n > 2 else "当首帧乱读照并"),
              (apart and any(p in a and id(p) not in bt.seg_hide(s, e, a, TOL)[0] for s, e, a in got)) if n > 2 else not apart, texts(got))
    # 只管正文行以外的消失行、而且消失的是杂行或接上来的是正文行（peer 第 1 轮的探针，基线都是 1 条）
    typo = run("飼盲・展", 1.5, 3, y=960, n=3)
    check("开头读错一个字的打字机半截（正文行，`continues` 管）：照并",
          len(segs_of([l1, typo, full])) == 1, texts(segs_of([l1, typo, full])))
    for n in (1, 2):                                   # 只读到 1–2 次的半截按 flicker 是杂行，走 replaced_at_cut（diff 审查的探针）
        t2 = run("飼盲・展", 1.5, 3, y=960, n=n)
        check(f"开头读错一个字、只读到 {n} 次的打字机半截（杂行，`continues` 接上不算换句）：照并",
              len(segs_of([l1, t2, full])) == 1 and len(segs_of([t2, full])) == 1, texts(segs_of([l1, t2, full])))
    body = run("今日はいい天気ですね", 0, 10)
    c19, c20 = run("19", 0, 3, y=960, x0=1500, n=6), run("20", 3, 10, y=960, x0=1500, n=14)
    check("长命的 1–2 字行在同一处换字（跳动的计数）：不切开正文", len(segs_of([body, c19, c20])) == 1, texts(segs_of([body, c19, c20])))
    j1, j2 = run("凛", 0, 3, y=850, n=6), run("禀", 3, 10, y=850, n=14)
    check("没打名牌标的单字名字抖动：不切开正文", len(segs_of([j1, j2, body])) == 1, texts(segs_of([j1, j2, body])))
    big = run("でもご心配なく、ずばり地脈共鳴！この", 0, 20, x0=100)
    frag = bt.Run([100 + 40 * 8, 900, 100 + 40 * 18, 940], "ずばり地脈共鳴！この", int(1 * S), int(2.5 * S), 3, 0.9)
    frag.nameplate = False
    got = segs_of([big, frag])
    check("det 多切出来的碎片（框在另一行里、文本是它的一段）消失：不切开，藏成半截",
          len(got) == 1 and id(frag) in bt.seg_hide(*got[0], TOL)[1], texts(got))
    # 不变量：藏掉的半截行，同一行里留着一条看得见的顶替它的 run（peer 代码审 B1）
    other = run("次の行のテキスト", 0, 7, y=960, n=14)
    a1, a2 = run("同じ言葉です。", 0, 5, n=10), run("同じ言葉です。", 5, 7, n=4)    # 同文本断开，前一条更长
    hide, part = bt.seg_hide(0, 7 * S, [a1, a2, other], TOL)
    check("同文本断开、前一条更长：只藏一条，那一行还看得见", len({id(a1), id(a2)} & hide) == 1, (hide, part))
    big2, small2 = run("おいおいー", 0, 1, n=2), run("おいおい", 1, 6, n=10)        # 杂行 + 它的碎片
    hide, part = bt.seg_hide(0, 6 * S, [big2, small2, other], TOL)
    check("杂行加上它的碎片：那一行留一条看得见的", id(small2) not in hide or id(big2) not in hide, (hide, part))
    late = run("無事で何よりよ、ビリー", 5, 5.5, y=1100, n=1)
    check("自成一行、晚打出来、只读到 1 次的正文（≥ 3 字）不藏", id(late) not in bt.seg_hide(0, 7 * S, [other, late], TOL)[0])
    tip1 = run("0", 5, 5.5, y=1100, n=1)
    check("自成一行的 1–2 字杂字（▼ 读成的 `0`）照藏", id(tip1) in bt.seg_hide(0, 7 * S, [other, tip1], TOL)[0])
    j1, j2 = run("飼育·展示することを決めた", 0, 4, n=8), run("飼育・展示することを決めた", 4, 5, n=2)   # 抖动续接断得晚：前一条更长
    hide, part = bt.seg_hide(0, 5 * S, [j1, j2, other], TOL)
    check("OCR 抖动的续接断得晚（前一条更长）：只留一条可见，另一条是半截行", len({id(j1), id(j2)} & part) == 1, (hide, part))
    o1, o2 = run("同時に読めた行です", 0, 6, n=12), run("同時に読めた行です", 1, 5, n=8)     # 同文本、时间重叠的两次读数
    check("同文本、时间重叠的两次读数：只留一条", len({id(o1), id(o2)} & bt.seg_hide(0, 6 * S, [o1, o2, other], TOL)[0]) == 1)
    c1, c2 = (run("キャッシュの行です", 0, 6, n=12), other), (run("キャッシュの行です", 0, 6, n=12), other)
    bt._HIDE_CACHE[(0, 6 * S, TOL, tuple(id(r) for r in c2))] = (c1, ({-1}, {-1}))     # 同样的键、另一批对象（id 复用的情形）
    check("seg_hide 的缓存：键对上但不是同一批 run 时不用缓存的结果", bt.seg_hide(0, 6 * S, list(c2), TOL) != ({-1}, {-1}))
    host = run("飼育·展示することを決めた", 0, 3, x0=100, n=6)
    jit = run("飼育・展示することを決めた", 3, 7, x0=100, n=8)
    fr = bt.Run([100 + 40 * 4, 900, 100 + 40 * 10, 940], "することを", int(1 * S), int(2 * S), 3, 0.9)
    fr.nameplate = False
    hide, part = bt.seg_hide(0, 7 * S, [host, jit, fr, other], TOL)
    check("碎片的宿主被藏、代表是抖动版：碎片也藏，不露半行", id(fr) in hide and id(jit) not in hide, (hide, part))
    lv1, lv2 = run("Lv.90", 0, 7, x0=100, n=14), run("Lv.90", 2, 5, x0=1200, n=6)
    check("同一高度、横向离得远的两处同样的字：都留着", not bt.seg_hide(0, 7 * S, [lv1, lv2, other], TOL)[0])
    # 藏：同一行同文本的重复读数只留活得最久的；一行都不剩时不藏
    w1, w2, w3 = run("取録", 0, 9, y=100, n=18), run("取録", 15, 20, y=100, n=10), run("KU100", 0, 30, y=60, n=60)
    hide, partial = bt.seg_hide(0, 30 * S, [w1, w2, w3], TOL)
    check("同一行文本相同的几条只留一条（消失得晚的那条）", partial == {id(w1)} and id(w2) not in hide, (hide, partial))
    lone = run("x", 0, 1, n=1)
    check("一段只有短命行时不藏", bt.seg_hide(0, 10 * S, [lone], TOL) == (set(), set()))
    h1, h2 = run("0", 0, 0.5, n=1), run("0", 0.5, 1, n=1)                         # 代表也是 1–2 字的杂字：只撤杂行，半截行照藏
    check("代表全被判成杂行时：杂行不藏，半截行照藏", bt.seg_hide(0, 10 * S, [h1, h2], TOL) == ({id(h1)}, {id(h1)}),
          bt.seg_hide(0, 10 * S, [h1, h2], TOL))
    from flowocr.artifacts import tracksio as _T
    rdoc = {"events": [{"id": 0, "t_start": 0, "t_end": 1 * S}, {"id": 1, "t_start": 1 * S, "t_end": 5 * S}],
            "tracks": [{"id": "r00", "cues": [{"id": "c0", "t_start": 0, "t_end": 5 * S, "events": [0, 1], "hide": [0], "partial": [0]}]}]}
    before = _T.event_times(rdoc)
    rdoc["events"][0]["t_start"] = 300_000                 # 回抠把半截行的首字挪到 0.3 s
    _T.refresh_cue_bounds(rdoc, before)
    check("合并后回抠：cue 起点跟着半截行回抠后的起点走（半截行仍是成员）", rdoc["tracks"][0]["cues"][0]["t_start"] == 300_000)
    # 投影：cue 上的 hide / partial
    doc = {"events": [{"id": i, "text": t, "flags": []} for i, t in enumerate(["半截", "全句", "▼"])]}
    tr = {"ui_lines": []}
    cue = {"events": [0, 1, 2], "hide": [0, 2], "partial": [0]}
    check("cue_lines：剔 UI 的投影两类都不给，全部文字的视图只不给半截行",
          [e["text"] for e in tracksio.cue_lines(doc, tr, cue)] == ["全句"]
          and [e["text"] for e in tracksio.cue_lines(doc, tr, cue, drop_filtered=False)] == ["全句", "▼"])


def t_ui_alarm_gate() -> None:
    """**报警的门必须低于剔除的门**（2026-09-19 实测踩到的一档）。

    `build_tracks.persistent_ui_lines` 按 `min_share`（0.5）剔常驻 UI，而 `track_health` 原来
    **也**用 0.5 报警——于是"差一点没被剔掉"的那一档既不剔、也不报。
    e-yuka-f5 上组批臂的 `Auto` 落在 **49.2%**：污染了 293/595 条主轨 cue，用途 2 的命中 158 → 0，
    而四个体检数一个都没响。同 `scriptmatch` 那个"可疑改写的门取了 --fuzzy、于是恒为 0"。
    """
    print("常驻 UI：报警的门 vs 剔除的门")
    import track_health

    check("`track_health` 的报警门**严格低于** `build_tracks` 的剔除门",
          track_health.UI_NEAR < track_health.UI_SHARE,
          (track_health.UI_NEAR, track_health.UI_SHARE))
    check("两边说的是同一条线：track_health 的 UI_SHARE 跟着 build_tracks 的默认 --ui-share",
          abs(track_health.UI_SHARE - 0.5) < 1e-9, track_health.UI_SHARE)
    # 真发生过的那三个占比：49.2% 必须报、34% 不许报（那是真字幕里的字）
    check("49.2%（贴着门没被剔）要报警", track_health.UI_NEAR <= 0.492 < track_health.UI_SHARE)
    check("34%（真字幕的字）不许报警", 0.34 < track_health.UI_NEAR)
    # 最常见短行同票时按文本取：原来 Counter.most_common 按插入次序、每条 cue 的行又先进集合，同一份产物两次跑会印出不同的短行
    with tempfile.TemporaryDirectory() as td:
        srt = Path(td) / "tie.srt"
        srt.write_text("".join(f"{i + 1}\n00:00:0{i},000 --> 00:00:0{i},500\n{t}\n\n"
                               for i, t in enumerate(["Bbb", "Aaa", "Bbb", "Aaa"])), encoding="utf-8")
        h = track_health.health(srt)
        check("体检的最常见短行同票时按文本取（Aaa 先于 Bbb，与出现次序无关）",
              (h["top_short"], h["top_share"]) == ("Aaa", 0.5), (h["top_short"], h["top_share"]))


def t_prefix_min() -> None:
    """前缀加分的最短长度门（audit-4 C4 第二条）。"""
    print("build_tracks.text_sim 前缀门")
    from flowocr.analyze import build_tracks as bt

    long_line = "すがのオレでも、人間とフェイの関係がさらに悪"
    check("显式 prefix_min=0 仍是旧行为：1 个字也给 0.95",
          bt.text_sim("1", "1-ザ-ID:712688376", 0) == 0.95)
    # 绊线：默认必须是开着的（改回 0 等于把那条退化路径放回来）
    check("**默认开着**（PREFIX_MIN_CHARS > 0，CLI 的 default 就取它）",
          bt.PREFIX_MIN_CHARS > 0, str(bt.PREFIX_MIN_CHARS))
    check("**开了门之后 1 个字不再算前缀**（那个 `1` 配上 ID 串的实例）",
          bt.text_sim("1", "1-ザ-ID:712688376", 3) < 0.55,
          str(bt.text_sim("1", "1-ザ-ID:712688376", 3)))
    check("2 个字也不算（trivial 档）",
          bt.text_sim("任務", "任務進行度 12/30", 3) < 0.55)
    # **≥3 字的真打字机不能被误伤**——这半是审计说错的那半
    check("5 字前缀照旧 0.95（真的打字机增长）",
          bt.text_sim("すがのオレ", long_line, 3) == 0.95)
    check("3 字整好过门", bt.text_sim("すがの", long_line, 3) == 0.95)
    check("门只挡前缀分支，不影响完全相同", bt.text_sim("1", "1", 3) == 1.0)
    check("**3 就是 evalkit 三档里那条线，不是新常数**",
          bt.PREFIX_MIN_CHARS == 3 and
          evalkit.triviality("abc") == evalkit.CLASSES[2] and
          evalkit.triviality("ab") == evalkit.CLASSES[1],
          f"{bt.PREFIX_MIN_CHARS} / {evalkit.triviality('abc')} / {evalkit.triviality('ab')}")


def t_vote_independent() -> None:
    """文本投票只数独立读数：一次读错不该被框级复用复制成多数（audit-4 C4）。"""
    print("build_tracks 投票口径")
    from flowocr.analyze import build_tracks as bt

    box = [100, 900, 500, 940]

    def obs(seq):          # seq: [(text, reused), ...]，一帧一条，位置不动
        return [{"t_us": i * 500_000, "box": list(box), "text": t, "conf": 0.9,
                 **({"reused": True} if ru else {})} for i, (t, ru) in enumerate(seq)]

    # 第一帧读错（多个"火"），随后两帧是**复用**同一个错读，最后两帧独立读对
    seq = [("本当に帰る火", False), ("本当に帰る火", True), ("本当に帰る火", True),
           ("本当に帰る", False), ("本当に帰る", False)]
    old = bt.build_runs(obs(seq), 500_000, 0.35, 0.55, 1)
    new = bt.build_runs(obs(seq), 500_000, 0.35, 0.55, 1, vote_independent=True)
    check("并成了一条 run（前提没塌）", len(old) == 1 and len(new) == 1,
          f"{len(old)} / {len(new)}")
    check("旧口径：复用把错读顶成多数（3 比 2）", old[0].text == "本当に帰る火", old[0].text)
    check("**只数独立票之后选对了**（1 比 2）", new[0].text == "本当に帰る", new[0].text)

    # 全是沿用的 run 没有独立票——退回全体，**不能把它清空**
    allru = [("Auto", False)] + [("Auto", True)] * 4
    r = bt.build_runs(obs(allru), 500_000, 0.35, 0.55, 1, vote_independent=True)
    check("全是沿用的 run 退回全体投票，文本不为空",
          len(r) == 1 and r[0].text == "Auto", str([x.text for x in r]))
    check("每一票都记了是不是沿用来的",
          len(r[0].reused) == len(r[0].texts) == 5, f"{r[0].reused}")
    # 代表文本三选（综合清单 M3）：3 票低 conf 的错读 vs 2 票高 conf 的正读
    cobs = [{"t_us": i * 500_000, "box": [100, 100, 300, 130], "text": t, "conf": c}
            for i, (t, c) in enumerate([("本当に帰る火", .6), ("本当に帰る", .99), ("本当に帰る火", .6),
                                        ("本当に帰る", .99), ("本当に帰る火", .6)])]
    picks = {m: bt.build_runs(cobs, 500_000, 0.35, 0.55, 1, text_pick=m)[0].text for m in ("vote", "conf", "maxconf")}
    check("代表文本：vote 按票数（3 票错读赢），conf 按置信度加权、maxconf 取最高那票（2 票高 conf 的正读赢）",
          picks == {"vote": "本当に帰る火", "conf": "本当に帰る", "maxconf": "本当に帰る"}, picks)



def t_forks() -> None:
    """分叉（owner 2026-12-04）：短句带一串标点，相邻两句被标点抬过连 run 的门、并成一条；投票只留一句，另一句记进事件的 `forks`。"""
    print("build_tracks 分叉")
    from flowocr.analyze import build_tracks as bt
    box = [420, 860, 590, 920]
    seq = ["ぐっ……。"] * 6 + ["あっ……。"] * 4
    runs = bt.build_runs([{"t_us": i * 500_000, "box": list(box), "text": t, "conf": 0.98} for i, t in enumerate(seq)],
                         500_000, 0.35, 0.55, 1)
    ev = bt.event_dict(runs[0], 0, 0) if len(runs) == 1 else {}
    check("前提：`あっ……。` 被标点抬过了门、并进 `ぐっ……。` 那条 run（切分照旧）", len(runs) == 1 and runs[0].text == "ぐっ……。",
          [r.text for r in runs])
    check("另一句记成分叉：文字、起止（采样级，止于 run 的终点）、票数",
          ev.get("forks") == [{"text": "あっ……。", "t_start": 3_000_000, "t_end": runs[0].t_end, "n": 4, "edge": "tail"}], ev.get("forks"))
    mid = bt.build_runs([{"t_us": i * 500_000, "box": list(box), "text": t, "conf": 0.98}
                         for i, t in enumerate(["ぐっ……。"] * 6 + ["あっ……。"] * 2 + ["ぐっ……。"])], 500_000, 0.35, 0.55, 1)
    check("分叉之后还有一票读成定下来的文字（A、B、A，哪怕只剩一票）：不记 `edge`，匹配器不切",
          len(mid) == 1 and [("edge" in f) for f in bt.forks(mid[0])] == [False], [(r.text, bt.forks(r)) for r in mid])
    two = bt.build_runs([{"t_us": i * 500_000, "box": list(box), "text": t, "conf": 0.98}
                         for i, t in enumerate(["ぐっ……。"] * 6 + ["あっ……。"] * 2 + ["え……。"] * 3)], 500_000, 0.35, 0.55, 1)
    check("同一头两段分叉（A、B、C）：只有最外的 C 记 `edge`，B 切到尾会盖住 C",
          len(two) == 1 and [(f["text"], f.get("edge")) for f in bt.forks(two[0])] == [("あっ……。", None), ("え……。", "tail")],
          [(r.text, bt.forks(r)) for r in two])
    jit = bt.build_runs([{"t_us": i * 500_000, "box": list(box), "text": t, "conf": 0.98}
                         for i, t in enumerate(["本当に帰る"] * 4 + ["本当に帰る火"] + ["本当に帰る..."] * 3)], 500_000, 0.35, 0.55, 1)
    check("不记分叉：一票的读错（`本当に帰る火`）、只差标点读法的（`本当に帰る...`）；没有分叉的事件不写这个键",
          len(jit) == 1 and "forks" not in bt.event_dict(jit[0], 0, 0), [(r.text, bt.forks(r)) for r in jit])


def t_rbox() -> None:
    """转过的框（倾斜角计划）：obs 的四点框 -> `[cx, cy, w, h, deg]`，事件按逐票读数取中位；方块框、在动的、对不上字的不算。"""
    print("build_tracks 转过的框 rbox")
    import json
    import math
    from flowocr.analyze import build_tracks as bt
    from flowocr.artifacts import obsio

    def poly(cx, cy, w, h, deg):           # 左上、右上、右下、左下（detpost 的顺序），逆时针为正
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        return [[round(cx + dx * c + dy * s, 3), round(cy - dx * s + dy * c, 3)]
                for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))]

    def box_of(p):
        return [min(x for x, _ in p), min(y for _, y in p), max(x for x, _ in p), max(y for _, y in p)]

    rb = obsio.poly_rbox(poly(600, 400, 500, 50, 4))
    check("横排逆时针 4°：中心、摆正的宽高、角度都还原", rb and all(abs(a - b) < 0.01 for a, b in zip(rb, (600, 400, 500, 50, 4))), rb)
    rb = obsio.poly_rbox(poly(300, 500, 48, 400, -2))
    check("竖排一列：w < h，角度取上边（就是整列的倾斜）", rb and rb[2] < rb[3] and abs(rb[4] + 2) < 0.01, rb)
    check("方块框（长短边比 < 2）不认", obsio.poly_rbox(poly(100, 100, 60, 40, 3)) is None
          and obsio.poly_rbox([[0, 0], [1, 0]]) is None)

    def mini(p):                           # detpost.get_mini_boxes 给四个角排的序：按 x 排，左边两点 y 小的是左上、右边两点 y 小的是右上
        q = sorted(p, key=lambda v: v[0])
        i1, i4 = (0, 1) if q[1][1] > q[0][1] else (1, 0)
        i2, i3 = (2, 3) if q[3][1] > q[2][1] else (3, 2)
        return [q[i1], q[i2], q[i3], q[i4]]
    got = [obsio.poly_rbox(mini(poly(300, 500, 40, 400, d))) for d in (7, -7)]
    check("长竖列斜 ±7°（检测器把长边排成上边）：归到 ±45° 里，仍是 w < h、角度 ±7°",
          all(rb and rb[2] < rb[3] and abs(rb[4] - d) < 0.01 for rb, d in zip(got, (7, -7))), got)
    rb = obsio.poly_rbox(mini(poly(600, 400, 500, 50, 30)))
    check("横排斜 30°：照常", rb and abs(rb[2] - 500) < 0.01 and abs(rb[4] - 30) < 0.01, rb)

    us = 500_000
    full, half = poly(640, 300, 520, 52, 4), poly(540, 307, 320, 52, 4)
    rows = [{"t_us": i * us, "box": box_of(half), "text": "ち、違う", "conf": 0.98} for i in range(2)] \
        + [{"t_us": i * us, "box": box_of(full), "text": "ち、違うの！ わたしは", "conf": 0.98} for i in range(2, 8)]
    runs = bt.build_runs(rows, us, 0.35, 0.55, 1, prefix_min=3)
    ok = len(runs) == 1 and runs[0].text == "ち、違うの！ わたしは"
    rb_at = {r["t_us"]: [(r["text"], tuple(r["box"]), obsio.poly_rbox(p))] for r, p in zip(rows, [half] * 2 + [full] * 6)}
    for t in (2 * us, 3 * us):                 # 同一时刻：别处同字的框（不重叠）、这里读成别的字的框
        rb_at[t] += [("ち、違うの！ わたしは", (0, 900, 520, 950), (260, 925, 520, 50, -9.0)),
                     ("ちがう", tuple(box_of(full)), (640, 300, 520, 52, -9.0))]
    ev = bt.event_dict(runs[0], 0, 0, rb_at=rb_at) if ok else {}
    check("前提：打字机长成一条 run", ok, [r.text for r in runs])
    check("事件的 rbox：只用定稿那几票（半截读数的框短、不混进来），别处同字、这里异字的读数不算",
          ev.get("rbox") == [640.0, 300.0, 520.0, 52.0, 4.0], ev.get("rbox"))
    check("不给 rb_at 就不写", "rbox" not in bt.event_dict(runs[0], 0, 0) if ok else False)
    if ok:
        runs[0].moving = True
    check("在动的不写", ok and "rbox" not in bt.event_dict(runs[0], 0, 0, rb_at=rb_at))

    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "x.jsonl"
        lines = [{"_meta": {}},
                 {"t_us": 0, "box": box_of(full), "text": "好的", "conf": 0.9, "poly": full},
                 {"t_us": 0, "box": box_of(full), "text": "低的", "conf": 0.2, "poly": full},
                 {"t_us": 0, "box": box_of(full), "text": "补的", "conf": 0.9, "poly": full, "probe": True},
                 {"t_us": 0, "box": [0, 0, 60, 40], "text": "方块", "conf": 0.9, "poly": poly(30, 20, 60, 40, 0)},
                 {"t_us": 0, "box": box_of(full), "text": "A ", "conf": 0.9, "poly": full},
                 {"t_us": us, "box": box_of(full), "text": "无的", "conf": 0.9}]
        f.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
        got = obsio.read_rboxes(f, 0.5)
    check("read_rboxes：只留够置信度、不是补读、四点框可信、有 ≥ 2 个字的读数",
          list(got) == [0] and [t for t, _, _ in got[0]] == ["好的"], got)


def t_dur_cap() -> None:
    """时长闸门只剩下限：上限那道悬崖已经去掉（2026-09-08）。"""
    print("build_tracks 时长闸门")
    from flowocr.analyze import build_tracks as bt

    base = {"cy": 0.87, "w": 0.14, "n_runs": 74, "n_tracks": 4, "h": 0.035,
            "fill_active": 0.30, "persistence": 1.0, "dominant_share": 0.23,
            "time_text_ratio": 0.0, "y_span": 0.19, "x_span": 0.5,
            "lang": "ja", "letter_frac": 0.9, "median_dur_s": 14.5}

    def lab_score(dur):
        f = dict(base, median_dur_s=dur)
        lab = bt.label_region(f, 2)
        return lab, bt.primary_score(f, lab)

    # 原神那段实测：10 分钟窗中位 14.5s、5 分钟窗 16.2s——**同一条字幕带**
    a, b = lab_score(14.5), lab_score(16.2)
    check("14.5s 和 16.2s 的字幕带判成同一类（15s 那道悬崖没了）",
          a[0] == b[0], f"{a[0]} vs {b[0]}")
    check("两边都拿得到非零主轨分", a[1] > 0 and b[1] > 0, f"{a[1]} / {b[1]}")
    check("长到 60s 也不再因为时长被否", lab_score(60.0)[1] > 0)
    # 下限还在：闪一下就没的不是字幕
    check("下限还在：0.2s 的仍然给 0 分", lab_score(0.2)[1] == 0.0)
    # 上限的职责由 resident 判据接着管，别以为去掉上限=什么都收
    resident = dict(base, median_dur_s=120.0, fill_active=0.95, dominant_share=0.9)
    check("**常驻且不换内容的照旧被排除**（这才是上限原来的职责）",
          bt.primary_score(resident, bt.label_region(resident, 2)) == 0.0,
          bt.label_region(resident, 2))


def t_main_band() -> None:
    print("build_tracks.in_band / member_in_band（主带判据）")
    from flowocr.analyze import build_tracks as bt

    # 主带 cy=0.82 字高 0.039（约 42px/1080）；第二行差 2 倍字高
    mf = {"cy": 0.820, "h": 0.039}
    second = {"cy": 0.898, "h": 0.038}            # 同带第二行 dcy=2.0
    far = {"cy": 0.500, "h": 0.039}               # 太远
    small = {"cy": 0.840, "h": 0.010}             # 同高度但字太小
    big = {"cy": 0.860, "h": 0.120}               # 同高度但字太大
    band = lambda f, dcy=3.0, **kw: bt.in_band(mf, f, None, None, dcy, 0.7, 1.4, **kw)
    check("同一条带的第二行在带上", band(second))
    check("差太远的不在带上", not band(far))
    check("字高比不对的不在带上（太小/太大各一个）", not band(small) and not band(big))
    check("容差收到 1 倍字高，第二行就不在带上", not band(second, 1.0))
    # x 判据：主带横贯画面，候选缩在最右侧且 cx 差远 -> 该挡
    mg = (960.0, 300.0, 1620.0, 880.0, 920.0, 42.0)
    side = (1850.0, 1800.0, 1900.0, 960.0, 1000.0, 41.0)
    same = (960.0, 300.0, 1620.0, 960.0, 1000.0, 41.0)
    check("**x 判据挡掉画面另一侧的**（x 不重叠且 cx 差 >0.08W）",
          not bt.in_band(mf, second, mg, side, 3.0, 0.7, 1.4, W=1920))
    check("x 对得上的照旧在带上", bt.in_band(mf, second, mg, same, 3.0, 0.7, 1.4, W=1920))
    # 逐条判时，中心落在主带行上的一条字高上限放宽（框被 `？`、全角数字撑高；2026-12《魔裁》f2 / f3）；离主带行远的高字照挡
    W, H = 1920, 1080

    def run(cy, h, t0):
        return bt.Run([600, cy - h / 2, 1300, cy + h / 2], "あいうえお", int(t0), int(t0 + 2e6), 4, 0.9)
    runs = [run(885, 42, 1e6), run(885, 66, 5e6), run(800, 66, 9e6), run(300, 40, 13e6)]
    ref = {"cy": 885 / H, "h": 42 / H}
    got = [bt.member_in_band(runs, i, ref, None, 3.0, 0.7, 1.4, W, H) for i in range(len(runs))]
    check("逐条过带：中心在主带行上、框高 1.6 倍的照进；离主带行 2 倍字高、同样高的不进；远处的不进",
          got == [True, True, False, False], str(got))
    # 主带取种子区域的**核心**（`main_core`）：混了带外 run 的区域，带外那几条不进核心、不把主带拉偏
    seed = [run(885, 42, t) for t in (1e6, 3e6, 5e6, 7e6, 9e6)] + [run(300, 40, 11e6), run(310, 40, 13e6)]
    core, mf2, g2 = bt.main_core(seed, list(range(len(seed))), W, H, 3.0, 0.7, 1.4, False)
    check("main_core：混合区域里带外的 run 不进核心，主带是核心的中位；不看 x 时没有签名",
          core == [0, 1, 2, 3, 4] and abs(mf2["cy"] - 885 / H) < 1e-9 and g2 is None, f"{core} {mf2}")
    odd = [run(100, 100, 1e6), run(900, 20, 3e6)]   # cy、字高各取中位后谁都不在带上
    core, _, _ = bt.main_core(odd, [0, 1], W, H, 3.0, 0.7, 1.4, False)
    check("main_core：一条都不过时退回整个区域（主带总有参照）", core == [0, 1], str(core))
    # 几何三档（`main_tiers`）：标准档 / 只过边缘档（`mainpick.EDGE`，字高比下限放到 0.6）/ 出带
    from flowocr.analyze import mainpick
    tri = [run(885, 42, 1e6), run(885, 27, 3e6), run(300, 42, 5e6)]
    got = bt.main_tiers(tri, ref, None, 3.0, 0.7, 1.4, mainpick.EDGE, W, H)
    check("main_tiers：标准档 in、只过边缘档 edge（字高 0.64 倍）、远处 out", got == ["in", "edge", "out"], str(got))
    # **默认值本身是个结论，不是随手填的**（2026-09-08 owner 拍板由 0 改成 3）：0 现在直接报错（`check_main_band`）
    check("--main-band 默认是正数（MAIN_BAND_DEFAULT > 0）",
          bt.MAIN_BAND_DEFAULT > 0 and bt.make_parser().get_default("main_band") == bt.MAIN_BAND_DEFAULT, str(bt.MAIN_BAND_DEFAULT))
    # 下游"在不在主轨"按事件判：事件带 `main` 标（`flowocr-tracks/2`），不看区域
    from flowocr.artifacts import tracksio
    check("在不在主轨只看事件的 `main` 标", tracksio.in_main({"region": 7, "flags": ["main"]}) and not tracksio.in_main({"region": 3, "flags": []}))


def t_pick_main() -> None:
    """主轨：**排名和接受是两件事**，接受不了就没有主轨。

    存在的理由（methodology-audit-4 报告 C3 + gamestream-first-look 报告 §3）：
    旧写法只要有区域就无条件 `max(primary_score)` 指一条主轨，哪怕全是 0 分；
    换素材实测有台词的 5 段里错了 2 段，而且**错的那两条分数比对的还高**。
    """
    print("主轨选择")
    from flowocr.analyze import build_tracks as bt

    def reg(i, lab, score):
        return (i, lab, {"primary_score": score, "cy": 0.8})

    rows = [reg(0, "misc", 25.6), reg(1, "subtitle", 9.3), reg(2, "dialogue-or-caption", 1.9)]
    main, cand = bt.pick_main(rows)
    check("分更高但 label 不是正文类的不当主轨", main is not None and main[0] == 1,
          main[0] if main else None)
    check("候选按分数排序、只留可接受的", [c[0] for c in cand] == [1, 2], [c[0] for c in cand])
    check("全是 0 分时没有主轨", bt.pick_main([reg(0, "subtitle", 0.0)])[0] is None)
    check("一个可接受的都没有时没有主轨", bt.pick_main([reg(0, "misc", 99.0)])[0] is None)
    check("min_score 抬高后可以没有主轨",
          bt.pick_main(rows, min_score=10.0)[0] is None)
    check("空输入不炸", bt.pick_main([])[0] is None)


def t_audit7() -> None:
    """审计七的四条契约（methodology-audit-7 报告）。**这一批是"改完没人钉住"的落点**：
    七个提交动了缝合 / UI 门 / 名牌判据 / 共享服务，守卫一条都没加。"""
    print("audit-7 契约")
    import argparse
    import json
    import socket
    import threading

    from flowocr.analyze import build_tracks as bt
    from flowocr.extract import ortclient as oc
    from flowocr.artifacts import tracksio
    from flowocr.analyze import uigate as ug

    # ---- ①时间占比：同一段占用，拆 / 并 / 重叠，读数不变（§1.1）----
    # ⚠ `step` 是**采样间隔**：run 的 t_end 本来就已经含一个间隔，所以补齐是恒等的。
    # 拿"run 时长的中位数"当 step 正是 §1.1 那个病（比中位数短的 run 被拉长）。
    span, step = 100_000_000, 500_000
    def share(items):
        return ug.measure(ug.Footprint(box=[0, 0, 10, 10], items=items), span, step)["share"]
    one = [ug.Item((0, 0, 10, 10), 0, 10_000_000, "x")]
    many = [ug.Item((0, 0, 10, 10), i * 500_000, (i + 1) * 500_000, "x") for i in range(20)]
    dup = one * 3                                     # 同一段重复观测
    overlap = [ug.Item((0, 0, 10, 10), 0, 6_000_000, "x"),
               ug.Item((0, 0, 10, 10), 4_000_000, 10_000_000, "x")]
    check("时间占比：一条 10 s 的 run = 0.10", abs(share(one) - 0.10) < 1e-9, share(one))
    check("**拆成 20 条 0.5 s 读数不变**（原来逐条相加 = 0.20，拆得越碎占比越高）",
          abs(share(many) - 0.10) < 1e-9, share(many))
    _ext = max(i.t1 for i in dup) - min(i.t0 for i in dup)
    check("占用**不会超过这个框位自己的首末跨度**（旧口径逐条相加会，读成 0.30）",
          ug.occupancy(dup, step) <= _ext
          and sum(max(it.t1 - it.t0, step) for it in dup) > _ext)
    check("同一段重复观测不重复计", abs(share(dup) - 0.10) < 1e-9, share(dup))
    check("重叠的两段按并集算", abs(share(overlap) - 0.10) < 1e-9, share(overlap))
    check("点观测（obs 行）补满一个采样间隔",
          ug.occupancy([ug.Item((0, 0, 1, 1), t, t, "x") for t in (0, 500_000)], 500_000)
          == 1_000_000)

    # ---- ②新增一条无关正文带，不改变原正文的"在带里"（§1.2）----
    band = lambda top: {"top": top, "h": 40, "x0": 100, "xl": 100, "xr": 400,
                        "w": 10, "ts": set()}
    body = [100, 200, 400, 240]                       # 正好落在 top=200 那条带里
    a, b = ug.relate(body, 10.0, [band(200)]), ug.relate(body, 10.0, [band(200), band(320)])
    check("**下方多一条带，正文的 in_band 不变**（UI 门拿它当正文保护）",
          a["in_band"] and b["in_band"], (a["in_band"], b["in_band"]))
    plate = [100, 80, 200, 110]                       # 在 top=200 那条带上方 3 个字高
    r = ug.relate(plate, 3.0, [band(20), band(200)])
    check("名牌仍归给**下方 1~6 个字高**那条带，不是最近的那条",
          r["band_top"] == 200 and not r["in_band"], (r["band_top"], r["in_band"]))

    # ---- ③三种 UI 模式真的隔离（§1.4）----
    segs = [(0, 1_000_000, [])]
    args = argparse.Namespace(ui_gate="footprint", ui_share=0.5)
    check("`--ui-gate footprint` 真的关掉文本门",
          bt.text_ui_lines(segs, args, {}) == set())
    check("`--ui-gate text` 真的关掉框位门",
          bt.ui_footprints([], 500_000, argparse.Namespace(ui_gate="text")) == set())
    # 名牌保护绑时间窗（审计七 §3.8）：左上角常驻按钮 10 分钟里每分钟一条，第 0 条被误标成名牌——只放行它所在那个窗
    auto = [bt.Run(box=[80, 20, 220, 60], text="オート再生", t_start=k * 60_000_000, t_end=k * 60_000_000 + 50_000_000,
                   n_obs=100, conf=.9) for k in range(10)]
    auto[0].nameplate = True
    dargs = bt.make_parser().parse_args(["x.jsonl", "--outdir", "o"])
    check("框位门的名牌保护只盖名牌标所在的那个窗（同一位置别的时段照判 UI）",
          bt.ui_footprints(auto, 500_000, dargs) == set(range(2, 10)), sorted(bt.ui_footprints(auto, 500_000, dargs)))

    # ---- ④重分配：成员守恒 + 碎片化看得见（§2.1）----
    runs = [bt.Run(box=[100, 100 + 60 * k, 400, 130 + 60 * k], text=f"行{k}",
                   t_start=k * 10 ** 6, t_end=k * 10 ** 6 + 500_000, n_obs=1, conf=.9)
            for k in range(6)]
    wr = [{"runs": [k], "win": k} for k in range(6)]
    slots = bt.stitch_slots(runs, wr, 1280, 720, reassign=True)
    check("重分配之后成员守恒（不多不少）",
          sorted(i for sl in slots for i in sl) == list(range(6)),
          sorted(i for sl in slots for i in sl))
    check("每个窗区域只属于一个槽位",
          len([i for sl in slots for i in sl]) == 6)

    # ---- ⑤ui_footprint 在**两条**投影路上都算 UI（§3.1）----
    ev_fp = {"text": "UID: 1", "flags": ["ui_footprint"]}
    ev_tx = {"text": "Auto", "flags": ["ui_filtered"]}
    ev_ok = {"text": "台词", "flags": []}
    check("ui_flagged 认 ui_footprint 和 ui_filtered，不认正文（**只给没有轨的地方用**）",
          tracksio.ui_flagged(ev_fp) and tracksio.ui_flagged(ev_tx)
          and not tracksio.ui_flagged(ev_ok))
    # ⚠ **作用域**：`ui_filtered` 是**区域轨**那一遍盖的影子标，主轨自己的 `ui_lines`
    # 是另判的。拿事件上的标当全局判据，就会把"区域轨里判的 UI"带进主轨——
    # 2026-09-20 一天踩两次（第二次：并带主轨 build 写 457、重导只剩 329）。
    doc2 = {"events": [ev_tx, ev_ok], "tracks": [], "regions": [], "provenance": {}}
    main_tr = {"id": "main", "kind": "main", "ui_lines": []}      # 主轨没判它是 UI
    reg_tr = {"id": "r00", "kind": "region", "ui_lines": ["Auto"]}
    got_main = tracksio.cue_lines(doc2, main_tr, {"id": "c0", "events": [0, 1]})
    got_reg = tracksio.cue_lines(doc2, reg_tr, {"id": "c0", "events": [0, 1]})
    check("**区域轨判的 UI 不许带进主轨**：主轨 ui_lines 为空就该留着它",
          [e["text"] for e in got_main] == ["Auto", "台词"], [e["text"] for e in got_main])
    check("同一个事件在它自己的区域轨里照旧被剔（逐轨判决还在）",
          [e["text"] for e in got_reg] == ["台词"], [e["text"] for e in got_reg])

    # **端到端走一遍导出器**：上面那条单测钉的是 `cue_lines`，而回归是在 `export_srt`
    # 上被发现的（并带主轨 build 写 457、重导 329）。原来那条"逐字节相同"的守卫
    # 跑的数据里**没有并带主轨**，`ui_filtered` 和 `ui_lines` 恰好等价，所以挡不住。
    from flowocr.output import export as _ex
    with tempfile.TemporaryDirectory() as _d:
        _d = Path(_d)
        doc3 = {"schema": tracksio.SCHEMA, "tag": "g", "meta": {},
                "frame_us": 500_000, "size": [1000, 1000],
                "regions": [{"index": 0, "label": "misc", "n_windows_present": 1,
                             "lang": "ja", "primary_score": 1.0, "features": {}}],
                "events": [{"id": 0, "region": 0, "t_start": 0, "t_end": 1_000_000,
                            "t_full": 0, "box": [0, 0, 10, 10], "text": "Auto",
                            "conf": .9, "n_obs": 2, "flags": ["ui_filtered"]},
                           {"id": 1, "region": 0, "t_start": 0, "t_end": 1_000_000,
                            "t_full": 0, "box": [0, 20, 10, 30], "text": "台词",
                            "conf": .9, "n_obs": 2, "flags": []}],
                "tracks": [{"id": "r00", "kind": "region", "region": 0, "label": "misc",
                            "srt": "g-region00-misc.srt", "ui_lines": ["Auto"],
                            "cues": [{"id": "r00c0", "t_start": 0, "t_end": 1_000_000,
                                      "events": [0, 1]}]},
                           {"id": "main", "kind": "main", "seed": 0, "band": {"cy": .85, "h": .04, "x0": .1, "x1": .9, "y0": .8, "y1": .9, "n_core": 1}, "label": "misc",
                            "srt": "g-main.srt", "ui_lines": [],
                            "cues": [{"id": "mainc0", "t_start": 0, "t_end": 1_000_000,
                                      "events": [0, 1]}]}],
                "provenance": {"main_track": "main"}}
        for e in doc3["events"]:
            e["flags"].append("main")
        tracksio.validate(doc3)
        _ex.export_srt(doc3, _d)
        main_txt = (_d / "g-main.srt").read_text(encoding="utf-8")
        reg_txt = (_d / "g-region00-misc.srt").read_text(encoding="utf-8")
        check("**并带主轨重导时不许被区域轨的 ui_filtered 削掉**（457 → 329 那次回归）",
              "Auto" in main_txt and "台词" in main_txt, main_txt.replace("\n", "|"))
        check("同一次导出里，区域轨该剔的照旧剔掉",
              "Auto" not in reg_txt and "台词" in reg_txt, reg_txt.replace("\n", "|"))
    doc = {"events": [ev_fp, ev_ok], "tracks": [], "regions": [], "provenance": {}}
    tr = {"id": "r00", "kind": "region", "ui_lines": []}
    kept = tracksio.cue_lines(doc, tr, {"id": "c0", "events": [0, 1]})
    check("cue_lines 也剔框位那条（导出器和 build_tracks 才对得上）",
          [e["text"] for e in kept] == ["台词"], [e["text"] for e in kept])

    # ---- ⑤b 冗余率按**事件**数，一条 run 被几条 cue 引用不该把它撑起来（§6.3）----
    import importlib.util as _ilu
    _sp = _ilu.spec_from_file_location(
        "a7probe", ROOT / "dev_tools/audit7_reassign_probe.py")
    _a7 = _ilu.module_from_spec(_sp)
    _sp.loader.exec_module(_a7)
    _ev = [{"id": 0, "region": 0, "t_start": 0, "t_end": 9_000_000, "text": "同一句"},
           {"id": 1, "region": 0, "t_start": 20_000_000, "t_end": 21_000_000, "text": "同一句"},
           {"id": 2, "region": 0, "t_start": 0, "t_end": 1_000_000, "text": "别的"}]
    _mk = lambda cues: {"events": _ev, "provenance": {"main_track": "main"},
                        "tracks": [{"id": "main", "kind": "main", "cues": cues}]}
    one = _mk([{"id": "c0", "events": [0, 2]}, {"id": "c1", "events": [1]}])
    split = _mk([{"id": "c0", "events": [0, 2]}, {"id": "c1", "events": [0]},
                 {"id": "c2", "events": [0]}, {"id": "c3", "events": [1]}])
    check("**同一个事件被几条 cue 引用，冗余率不变**（原来按 cue 引用数，虚高 13.3% → 46.3%）",
          _a7.redundancy(one) == _a7.redundancy(split) == (0, 3),
          (_a7.redundancy(one), _a7.redundancy(split)))
    near = _mk([{"id": "c0", "events": [0, 2]},
                {"id": "c1", "events": [1]}])
    near["events"] = [dict(_ev[0]), dict(_ev[1], t_start=2_000_000), dict(_ev[2])]
    check("**两个独立的同文事件挨得近才算冗余**（2 s < 5 s）",
          _a7.redundancy(near) == (1, 3), _a7.redundancy(near))

    # ---- ⑤c A/B 报表：框变了也要能对账，而且**不许把"没比"印成 0**（2026-09-20）----
    import ocr_ab_report as _ab
    A = [{"t_us": 0, "box": [0, 0, 9, 9], "text": "同", "conf": 0.9},
         {"t_us": 1, "box": [0, 0, 9, 9], "text": "变前", "conf": 0.9},
         {"t_us": 2, "box": [5, 5, 9, 9], "text": "只在 A", "conf": 0.9}]
    B = [{"t_us": 0, "box": [0, 0, 9, 9], "text": "同", "conf": 0.9},
         {"t_us": 1, "box": [0, 0, 9, 9], "text": "变后", "conf": 0.9},
         {"t_us": 3, "box": [7, 7, 9, 9], "text": "只在 B", "conf": 0.9}]
    c = _ab.compare_obs(A, B)
    check("**框序列不同也照样对账**（原来直接返回 None，汇总再把它当 0）",
          c["text_diff"] == 1 and c["cmp_rows"] == 2, c)
    check("只在一侧有的行单独数，不混进比较",
          c["only_a"] == 1 and c["only_b"] == 1, (c["only_a"], c["only_b"]))
    c2 = _ab.compare_obs(A, [dict(x) for x in A])
    check("逐行相同时 identical / same_boxes 都成立、文本改 0",
          c2["identical"] and c2["same_boxes"] and c2["text_diff"] == 0)
    c3 = _ab.compare_obs(A, [{"t_us": 9, "box": [1, 1, 2, 2], "text": "x", "conf": 0.9}])
    check("**一行都配不上时 cmp_rows = 0**（分母用它，报表才不会印出假的 0%）",
          c3["cmp_rows"] == 0 and c3["text_diff"] == 0, c3)
    # ⚠ **B 臂新增的行也要数**（2026-09-20 复审第 1 条）：原来汇总只报
    # `rows_a - cmp_rows`（= A 独有），B 新出现的行一条都不出现在报表里，
    # 而它们照样会改下游。实测六段：A 独有 419、**B 独有 412**。
    c4 = _ab.compare_obs(A[:1], A[:1] + [{"t_us": 7, "box": [1, 1, 2, 2], "text": "B 新增",
                                          "conf": 0.9}])
    check("**只有 B 新增行时也要报出来**（only_b 不许漏）",
          c4["only_b"] == 1 and c4["only_a"] == 0 and c4["cmp_rows"] == 1, c4)
    c5 = _ab.compare_obs(A[:1] + [{"t_us": 7, "box": [1, 1, 2, 2], "text": "只在 A", "conf": 0.9}],
                         A[:1])
    check("交换 A/B 之后两侧的数对称地换过来",
          c5["only_a"] == 1 and c5["only_b"] == 0, c5)

    # ---- ⑥名牌判据只接 run 级 Item（`cover` 在点观测上恒 ≈ 1，§3.3）----
    pts = [ug.Item((0, 0, 10, 10), t, t, "名") for t in range(0, 20_000_000, 500_000)]
    try:
        ug.pick_nameplates(pts, body=set())
        ok = False
    except ValueError:
        ok = True
    check("pick_nameplates 拒收点观测（否则 cover 那条判据静默失效）", ok)

    # ---- ⑦共享 ORT 服务：能力核不过就退回自己 spawn，不抛异常（§1.3）----
    def fake_server(reply: dict) -> str:
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        def serve():
            conn, _ = srv.accept()
            f = conn.makefile("rwb")
            f.readline()
            f.write((json.dumps(reply) + "\n").encode())
            f.flush()
            conn.close()
            srv.close()
        threading.Thread(target=serve, daemon=True).start()
        return f"127.0.0.1:{srv.getsockname()[1]}"

    # 地址表：**一个引擎一个服务**，各连各的；要的模型分散在两个服务里就自己 spawn
    check("老写法（不分引擎）原样返回", oc.pick_addr("127.0.0.1:1", {"rec": "x"}) == "127.0.0.1:1")
    check("`rec=…,det=…` 按模型挑",
          oc.pick_addr("rec=h:1,det=h:2", {"rec": "x"}) == "h:1"
          and oc.pick_addr("rec=h:1,det=h:2", {"det": "x"}) == "h:2")
    check("**一个 client 要的两个模型在两个服务里就不连**（一根管子连不了两处）",
          oc.pick_addr("rec=h:1,det=h:2", {"rec": "x", "det": "y"}) == "")
    check("表里没有这个模型也不连", oc.pick_addr("rec=h:1", {"det": "x"}) == "")
    check("没设这个变量就不连", oc.pick_addr("", {"rec": "x"}) == "")

    cli = oc.OrtClient.__new__(oc.OrtClient)
    cli.device = "gpu"          # 握手要报自己要哪个设备（Codex 审计 P1：设备不对就别接）
    cli.cap_in = 1024
    cli.shm = type("S", (), {"name": "dummy", "close": lambda self: None,
                             "unlink": lambda self: None})()
    check("共享服务不提供 det 时**返回 False**（调用方自己 spawn），不抛",
          cli._attach(fake_server({"ok": 0, "missing": ["det"], "models": ["rec"]}),
                      {"det": "x.onnx"}) is False)
    _addr = fake_server({"ok": 1, "models": ["rec", "det"], "device": "gpu",
                         "providers": {"rec": "CUDAExecutionProvider", "det": "TensorrtExecutionProvider"}})
    check("服务给得出就接上去；记下连的是哪个服务（合并几个进程的服务端累计数时分组用）",
          cli._attach(_addr, {"rec": "x.onnx"}) is True and cli.server_id == _addr)
    check("接上之后记下服务给**这个 client 的模型**实际用的 provider（进 _meta.ort，追溯设备；det 走 TRT 不串到 rec 上）",
          cli.provider == "CUDAExecutionProvider")
    check("默认拓扑下 client 带着两个模型时，追溯设备按模型取（det 退回 CUDA、rec 走 TRT 时各是各的）",
          cli.provider_for("det") == "TensorrtExecutionProvider" and cli.provider_for("rec") == "CUDAExecutionProvider")
    check("几个模型 provider 不同时用 + 连起来",
          oc.provider_of({"providers": {"det": "TensorrtExecutionProvider", "rec": "CUDAExecutionProvider"}}, ["det", "rec"])
          == "TensorrtExecutionProvider+CUDAExecutionProvider")
    import io as _io
    check("ready 行之前的提示行（缺 TRT 引擎时现建）跳过，读到的是 ready 那行",
          oc.read_ready(_io.StringIO('{"note": "[trt] 建 det"}\nnative noise\n{"ready": 1, "providers": {}}\n')).get("ready") == 1
          and oc.read_ready(_io.StringIO("Traceback boom\n")) == {"line": "Traceback boom\n"})
    cli.f.close()
    cli.sock.close()
    check("**设备对不上就不接**（服务是 CPU 的、这个 client 要 GPU）：返回 False，自己 spawn",
          cli._attach(fake_server({"ok": 0, "missing": [], "models": ["rec"], "device": "cpu"}),
                      {"rec": "x.onnx"}) is False)
    check("连不上也只是返回 False（服务先挂了的情形）",
          cli._attach("127.0.0.1:1", {"rec": "x.onnx"}) is False)


def t_motion() -> None:
    """位移事件（text-motion 计划第 1 步）：**序列，不是三个汇总数**。"""
    print("probe_motion")
    from flowocr.analyze import build_tracks as bt
    import probe_motion as pm

    # 三行一起往上滚：estimate_shift 要 >=3 票才认，一行独滚认不出来（探针自己会报）
    obs = []
    for i in range(8):
        for k, txt in enumerate(("第一行文字", "第二行文字", "第三行文字")):
            y = 600 - i * 24 + k * 40
            obs.append({"t_us": i * 500_000, "box": [100, y, 400, y + 30],
                        "text": txt, "conf": .9 - i * .05, "reused": bool(i % 2)})
    runs = bt.build_runs(obs, 500_000, .35, .55, 1)
    check("一起滚的三行合成三条 run", len(runs) == 3, len(runs))
    check("**会动**的 run 带位置历史", all(r.moving and len(r.boxes) == 8 for r in runs),
          [(r.moving, len(r.boxes)) for r in runs])
    steps = pm.steps_of(runs[0])
    check("位移事件是一串，不是一个平均", len(steps) == 7, len(steps))
    check("每步 dy = −24、间隔 = 一个采样间隔",
          all(abs(dy + 24) < 1e-6 and dt == 500_000 for _, _, dy, dt in steps))

    still = bt.build_runs([{"t_us": i * 500_000, "box": [0, 0, 100, 20],
                            "text": "不动的一行", "conf": .9} for i in range(6)],
                          500_000, .35, .55, 1)
    check("不动的 run 一条位移事件都没有", pm.steps_of(still[0]) == [])
    check("不动的 run 不留轨迹（只有首帧那一条）", len(still[0].boxes) == 1)

    check("行距用**同时并存**的两行 cy 差，不是字高", abs(pm.pitch_of(runs) - 40) < 1)
    check("并存的行不够时退回 0，由调用方决定怎么办", pm.pitch_of(still) == 0.0)
    check("conf 趋势能看出淡出（末段比首段低）", pm.conf_trend(runs[0]) < 0,
          pm.conf_trend(runs[0]))
    check("票数太少时不硬给趋势", pm.conf_trend(still[0]) == 0.0 or len(still[0].confs) >= 4)
    # **间隔是"上一次位移到这一次位移"**，不是"离上一条记录多久"（第二轮复审）：
    # 轨迹里有静止段的收尾点，拿它当基准会把步进滚动的 interval/Δ 一律压成 1。
    step_obs = []
    for i in range(10):
        dy = 0 if i < 3 else (24 if i < 6 else 48)          # 1.5 s 和 3.0 s 各一步
        for k, txt in enumerate(("第一行", "第二行", "第三行", "第四行")):
            y = 600 - dy + k * 40
            step_obs.append({"t_us": i * 500_000, "box": [100, y, 400, y + 30],
                             "text": txt, "conf": .9})
    step_runs = bt.build_runs(step_obs, 500_000, .35, .55, 1)
    ivs = [dt for *_, dt in pm.steps_of(step_runs[0])]
    check("**步进的间隔是两次位移之间**（1.5 s，不是一个采样间隔）",
          ivs == [1_500_000, 1_500_000], ivs)
    check("散点图没有点也不炸", "没有位移事件" in pm.scatter([])[0])
    check("散点图只有一个点也不除零（上下界相等）", len(pm.scatter([(1.0, 1.0)])) > 2)


def t_link_predict() -> None:
    """`--link-predict`（text-fx 计划识别的 a 条）：逐 run 的运动预测、第一步与外推落空时放宽、按轨迹点判在动。"""
    print("link_predict")
    from flowocr.analyze import build_tracks as bt
    W, H = 1920, 1080

    def ob(i, x, y, text, w=300, h=40):
        return {"t_us": i * 500_000, "box": [x, y, x + w, y + h], "text": text, "conf": .9}

    def runs(o, on=True):
        return bt.build_runs(o, 500_000, .35, .55, 1, link_predict=(W, H) if on else None)

    # 一行独自横移，每个采样间隔挪 1.5 倍框宽：旧连链每帧断，开关开着连成一条、带完整轨迹
    fast = [ob(i, 1500 - i * 450, 500, "独自横移的一行字") for i in range(4)]
    check("快速独移：关着每帧一条", len(runs(fast, False)) == 4, len(runs(fast, False)))
    rf = runs(fast)
    check("快速独移：开着连成一条、moving、4 个轨迹点",
          len(rf) == 1 and rf[0].moving and [b[0] for b in rf[0].boxes] == [0, 500_000, 1_000_000, 1_500_000],
          [(r.text, r.moving, r.boxes) for r in rf])
    # 第一步之后靠速度外推：第 3 帧开始变速 20%，预测框 IoU 仍过门
    var = [ob(i, x, 500, "独自横移的一行字") for i, x in enumerate((1500, 1050, 510, 0))]
    check("变速 20% 靠外推接上", len(runs(var)) == 1, len(runs(var)))
    # 同文两道（同文弹幕）：第一步有同文本候选就不连
    lanes = [ob(i, 1500 - i * 450, y, "同样的弹幕文字") for i in range(3) for y in (300, 600)]
    rl = runs(lanes)
    check("同文两道：第一步不连（每帧各起一条）", len(rl) == 6, len(rl))
    # 打字机刚打出的半截是上一句的前缀：不算同一串字，不走第一步（zzz-s1 typewriter #7）
    tw = [{"t_us": 0, "box": [626, 883, 1214, 911], "text": "ヴェリナ、あたしもノルムーのことが心配よ。", "conf": .9},
          {"t_us": 500_000, "box": [542, 864, 678, 893], "text": "ヴェリナ", "conf": .9},
          {"t_us": 1_000_000, "box": [540, 864, 1202, 891], "text": "ヴェリナ様。空巡局が現在、中央エレベータ付近に", "conf": .9}]
    rt = runs(tw)
    check("前缀不算同一串字：半截接上自己那句（打字机），不接上一句", [(r.t_start, r.n_obs) for r in rt] == [(0, 1), (500_000, 2)],
          [(r.t_start, r.text, r.n_obs) for r in rt])
    # 太短的字不走第一步
    short = [ob(i, 1500 - i * 450, 500, "OK", w=60) for i in range(3)]
    check("不足 3 字不走第一步", len(runs(short)) == 3, len(runs(short)))
    # 慢速平移：每帧挪 0.35 字高（框 IoU 一直过门），从第一次位移起就有轨迹点
    slow = [ob(i, 800 - i * 14, 500, "慢慢左移的一行") for i in range(6)]
    rs = runs(slow)
    check("慢速平移：开着从第一次位移起就有轨迹点",
          len(rs) == 1 and rs[0].moving and len(rs[0].boxes) == 6, [(r.moving, len(r.boxes)) for r in rs])
    old = runs(slow, False)
    check("慢速平移：关着（旧判据）前几帧没有轨迹点", len(old) == 1 and len(old[0].boxes) < 6,
          [(r.moving, len(r.boxes)) for r in old])
    # 框抖、读丢末字只挪一侧边：不算在动
    jit = [{"t_us": i * 500_000, "box": [400 + (i % 2) * 3, 500, 700 - (i % 3) * 25, 540],
            "text": "不动的字幕一行" if i % 3 else "不动的字幕一", "conf": .9} for i in range(8)]
    rj = runs(jit)
    check("框抖 / 读丢末字：不算在动", len(rj) == 1 and not rj[0].moving, [(r.moving, r.boxes) for r in rj])
    # 小字上下沿一起抖 4 px（0.2 字高）：不算在动
    small = [{"t_us": i * 500_000, "box": [200, 353 + (i % 2) * 4, 430, 373 + (i % 2) * 4], "text": "任务追踪栏的一行",
              "conf": .9} for i in range(6)]
    check("小字整体抖 0.2 字高：不算在动", not any(r.moving for r in runs(small)), [(r.moving, r.boxes) for r in runs(small)])
    # 小字：先读到半截（框高 20），再读到整句（框高 22–30），上下沿一起下移 6–8 px——是框抖，不算在动
    grow = [{"t_us": 0, "box": [202, 353, 432, 373], "text": "ゲットのところに向かう", "conf": .9}] + [
        {"t_us": i * 500_000, "box": [114, 359, 472, 381], "text": "クエストターゲットのところに向かう", "conf": .9} for i in range(1, 5)]
    check("小字框高变了、上下沿一起挪 6 px：不算在动（像素下限）", not any(r.moving for r in runs(grow)),
          [(r.moving, r.boxes) for r in runs(grow)])
    # 从右边进屏：右沿贴画面边、只有左沿在挪，也算在动
    enter = [{"t_us": i * 500_000, "box": [W - 100 - i * 100, 500, W, 540], "text": "进屏的一行字幕"[:3 + i],
              "conf": .9} for i in range(4)]
    re_ = runs(enter)
    check("从右边进屏（右沿贴边）：算在动", len(re_) == 1 and re_[0].moving, [(r.text, r.moving) for r in re_])
    # 停顿前补的点用上一次观测到的框（不是并集框）
    walk = [ob(i, 1000 if i < 3 else 1000 - (i - 2) * 300, 500, "走走停停的一行") for i in range(5)]
    rw = runs(walk)
    # 外推落空也退回第一步：缓动加速到 3 倍、折线拐弯、停顿后再起动
    ease = [ob(i, x, 500, "缓动加速的一行") for i, x in enumerate((1500, 1380, 1050, 600))]
    check("缓动加速 3 倍：外推落空退回第一步，连成一条", len(runs(ease)) == 1, len(runs(ease)))
    corner = [ob(i, x, y, "折线拐弯的一行") for i, (x, y) in enumerate(((1200, 200), (900, 300), (600, 400), (700, 700), (800, 1000)))]
    check("折线拐弯：连成一条", len(runs(corner)) == 1, len(runs(corner)))
    # 纵滚面板：一行慢慢上滚出顶边，下一个采样点底下进来同文本的一行——往回跳、远超外推量，不连
    back = [ob(i, 400, y, "重复出现的一行") for i, y in enumerate((120, 90, 60))] + [ob(3, 400, 900, "重复出现的一行")]
    check("滚出去的一行不被底下新进来的同文本行接上", len(runs(back)) == 2, [(r.t_start, r.boxes) for r in runs(back)])
    # 静止的一行消失，下一个采样点隔着几十行远的另一处出现同文本（另一个面板的新行）：跨行太远，不连
    far = [ob(i, 1040, 160, "重复出现的一行", w=350, h=34) for i in range(3)] + [ob(3, 80, 900, "重复出现的一行", w=350, h=34)]
    check("静止行不被跨行很远的同文本新行接上", len(runs(far)) == 2, [(r.t_start, r.boxes) for r in runs(far)])
    resume = [ob(i, x, 500, "停一下再走的一行") for i, x in enumerate((1500, 1100, 700, 700, 700, 300, 0))]
    rr = runs(resume)
    check("停顿后再起动：连成一条，停顿段两端都有轨迹点",
          len(rr) == 1 and [b[0] for b in rr[0].boxes] == [0, 500_000, 1_000_000, 2_000_000, 2_500_000, 3_000_000],
          [(r.text, r.boxes) for r in rr])
    # 按键提示换位：停着、一跳、又停着——拆回两条；停着、一跳、就没了——也拆
    hop = [ob(i, 1500 if i < 3 else 900, 500, "状態／効果") for i in range(6)]
    rh = runs(hop)
    check("停—跳—停：拆成两条，都不算在动", len(rh) == 2 and not any(r.moving for r in rh)
          and [(r.t_start, r.n_obs) for r in rh] == [(0, 3), (1_500_000, 3)], [(r.t_start, r.n_obs, r.moving) for r in rh])
    gone = [ob(i, 1500, 500, "状態／効果") for i in range(3)] + [ob(3, 900, 500, "状態／効果")]
    rg = runs(gone)
    check("停—跳—没了：拆成两条", len(rg) == 2 and not any(r.moving for r in rg), [(r.t_start, r.n_obs) for r in rg])
    check("停顿段收尾点是上一次观测的框",
          len(rw) == 1 and rw[0].boxes[:2] == [(0, [1000, 500, 1300, 540]), (1_000_000, [1000, 500, 1300, 540])],
          rw[0].boxes if rw else None)
    # 打字机：半截的窄框长成整句后，锚框换成长好的框——下一帧整句左沿 +9 px、右沿 +12 px 是框抖，不算在动
    # （e-zzz-s2 97 s：拿半截的框比，左沿 +9 px 过了门，静止的对白被判在动）
    full = "ならば一緒に行きましょう、ね？"
    typed = [{"t_us": 0, "box": [625, 912, 697, 958], "text": "なら", "conf": .9},
             {"t_us": 500_000, "box": [634, 921, 1256, 949], "text": full, "conf": .9}] + [
        {"t_us": i * 500_000, "box": [634, 921, 1268, 949], "text": full, "conf": .9} for i in (2, 3)]
    rty = runs(typed)
    check("打字机长成整句后框抖：一条、不算在动、锚框是整句的框",
          len(rty) == 1 and not rty[0].moving and rty[0].boxes == [(0, [634, 921, 1256, 949])],
          [(r.text, r.moving, r.boxes) for r in rty])
    # 贴边字的框高抖动不算在动：原神右下角的 UID 底边离画面下沿几个像素，读数框高 20–32 px 来回变、上下沿反向跳
    # （gi2 一条事件 139 个轨迹点）；真截断时贴边那一侧停在边上（滚出顶边的片尾字幕上沿 0 不动、下沿往上走）
    uid = [{"t_us": i * 500_000, "box": [1676, 1060, 1860, 1074] if i % 2 else [1676, 1050, 1860, 1078],
            "text": "UID:1802502318", "conf": .9} for i in range(8)]         # 框高 28 ↔ 14：上沿 ±10、下沿反向 ∓4，下沿贴着画面下沿
    ru = runs(uid)
    credit = [{"t_us": i * 500_000, "box": [800, 0, 1100, 60 - 10 * i], "text": "Executive Producer", "conf": .9}
              for i in range(1, 5)]                                          # 滚出顶边：上沿 0，下沿每步 −10
    rc = runs(credit)
    check("贴画面边的常驻字框高抖动（上下沿反向跳）不算在动；滚出顶边的字（上沿贴着不动、下沿上移）照样在动、速度按下沿量",
          len(ru) == 1 and not ru[0].moving and len(rc) == 1 and rc[0].moving
          and bt.edge_shift(1052, 1072, 1044, 1078, 0, 1080, 10, 3) == 0.0
          and bt.edge_shift(0, 30, 0, 20, 0, 1080, 15, 3) == -10 and bt.edge_shift(0, 30, 1, 20, 0, 1080, 15, 3) == -10,
          ([(r.moving, len(r.boxes)) for r in ru], [(r.moving, r.boxes[:2]) for r in rc]))
    # 贴边抖动门的边界（AGY 审 UID 修正第 1 轮）：上 / 左贴边那一侧也拦；同向挪不拦；只拦超过门的；门有像素下限；只查垂直于行的方向
    check("贴边抖动门：上沿贴边反向跳拦、同向挪放、恰在门上放",
          bt.edge_shift(2, 22, 8, 16, 0, 1080, 10, 3) == 0.0
          and bt.edge_shift(1065, 1080, 1035, 1075, 0, 1080, 10, 3) == -30
          and bt.edge_shift(1050, 1076, 1060, 1073, 0, 1080, 13, 3) == 10
          and bt.edge_shift(1050, 1076, 1060, 1072, 0, 1080, 13, 3) == 0.0
          and bt.edge_shift(2, 22, 8, 16, 0, 1080, 10) == -6,
          None)
    check("贴边抖动门只查垂直于行的方向：横滚出入屏丢 / 进一个字（贴边那侧反跳一个字宽）照样是位移；"
          "滚出顶边被裁矮后上沿抖 2 px 不吞下沿的位移；竖排的列查 x，贴边容差按列宽（离顶边 100 px 的 400 px 长列不算贴边）",
          bt.box_shift([5, 500, 405, 540], [15, 500, 375, 540], 1920, 1080) == (-30, 0.0)
          and bt.box_shift([1625, 500, 1905, 540], [1555, 500, 1920, 540], 1920, 1080) == (-70, 0.0)
          and bt.box_shift([800, 0, 1100, 30], [800, 2, 1100, 20], 1920, 1080) == (0.0, -10)
          and bt.box_shift([1890, 100, 1916, 500], [1896, 100, 1912, 500], 1920, 1080, vert=True) == (0.0, 0.0)
          and bt.box_shift([1890, 100, 1916, 500], [1896, 100, 1912, 500], 1920, 1080) == (6, 0.0)
          and bt.box_shift([1600, 100, 1626, 500], [1600, 120, 1626, 560], 1920, 1080, vert=True) == (0.0, 20),
          [bt.box_shift([5, 500, 405, 540], [15, 500, 375, 540], 1920, 1080),
           bt.box_shift([800, 0, 1100, 30], [800, 2, 1100, 20], 1920, 1080)])
    col = [{"t_us": i * 500_000, "box": [1600, 100 + 20 * i, 1626, 500 + 20 * i], "text": "縦書きの説明文です", "conf": .9}
           for i in range(4)]                                                # 列宽 26、列长 400，每步下移 20 px
    rcol = runs(col)
    check("竖排的列：在动的门按列宽（0.3 × 26 < 8 px 下限），每步下移 20 px 判在动（按列长要 120 px）",
          len(rcol) == 1 and rcol[0].moving, [(r.moving, r.boxes) for r in rcol])


def t_split_hops() -> None:
    """`split_hops`：在动的 run 里"停着一跳、又停住或跳回来"的那几步拆开；一直在挪的不拆；拆出来的段占原 run 在组、行轨里的位置；
    `seam_hops`：回抠之后同一跳的段界对齐到量到的时刻。"""
    print("split_hops")
    from flowocr.analyze import build_tracks as bt
    W, H = 1920, 1080

    def ob(i, x, y, text, w=300, h=40):
        return {"t_us": i * 500_000, "box": [x, y, x + w, y + h], "text": text, "conf": .9}

    def runs(o):
        return bt.build_runs(o, 500_000, .35, .55, 1, link_predict=(W, H), keep_boxes=True)

    def split(o):
        out = []
        for r in runs(o):
            out += bt.split_hops(r, 500_000, W, H) or [r]
        return out

    # gi1 240 s 的对话记录面板：整块读到一次、一弹上去两行多、读到一次、又回位——整块一起挪，连链按滚动位移连成在动的，拆成三段静止的
    lines = ("格好よく撮ってくれよな", "ってちがーう！なんでここにいるんだよ", "旅人がまもなく旅立つって聞いたから")
    bounce = [ob(i, 600, 560 + 60 * j - (85 if i == 1 else 0), x) for i in range(5) for j, x in enumerate(lines)]
    rb, sb = runs(bounce), split(bounce)
    first = [r for r in sb if r.text == lines[0]]
    check("读一次—整块跳两行多—又跳回：连链把三票连成在动的，拆开后三段都不动、起止接在采样点上",
          sum(r.moving for r in rb) == 3 and not any(r.moving for r in sb)
          and [(r.t_start, r.t_end, r.n_obs, r.box) for r in first]
          == [(0, 500_000, 1, [600, 560, 900, 600]), (500_000, 1_000_000, 1, [600, 475, 900, 515]),
              (1_000_000, 2_500_000, 3, [600, 560, 900, 600])],
          ([(r.moving, r.n_obs) for r in rb], [(r.t_start, r.t_end, r.n_obs, r.box) for r in first]))
    near = [ob(0, 900, 500, "入場する選択肢")] + [ob(i, 870, 500, "入場する選択肢") for i in range(1, 4)]
    far = [ob(0, 1000, 500, "入場する選択肢")] + [ob(i, 870, 500, "入場する選択肢") for i in range(1, 4)]
    check("停着一步不到一行（中心挪 30 px、字高 40）不拆；挪过一行（130 px）又停住拆成两段、都不动",
          [(r.n_obs, r.moving) for r in split(near)] == [(4, True)]
          and [(r.n_obs, r.moving) for r in split(far)] == [(1, False), (3, False)],
          ([(r.n_obs, r.moving) for r in split(near)], [(r.n_obs, r.moving) for r in split(far)]))
    # 横排的单个窄字（宽 30、高 40）挪 35 px：不到一个字高，不拆（字高取框高，不取短边的框宽）
    nb = [[900, 500, 930, 540]] + [[865, 500, 895, 540]] * 3
    nts = [i * 500_000 for i in range(4)]
    narrow = bt.Run(box=nb[-1], text="あ", t_start=0, t_end=2_000_000, n_obs=4, conf=.9, texts=["あ"] * 4, reused=[False] * 4,
                    confs=[.9] * 4, times=nts, moving=True, boxes=[(0, nb[0]), (500_000, nb[1])], last=nb[-1],
                    oboxes=[tuple(b) for b in nb])
    check("横排单个窄字挪不到一个字高（框宽比字高窄）不拆", bt.split_hops(narrow, 500_000, W, H) is None,
          [(p.t_start, p.n_obs, p.box) for p in bt.split_hops(narrow, 500_000, W, H) or ()])
    # 采样网格不等距（第二票比名义间隔早一帧，433 ms）：前段的末票占满一个间隔会越过后段首票，夹到后段首票
    # （越过的话叠着的那一点被段切分切成碎段丢掉，cue 首尾和两段起止对不上；末票另由 seam_info 带给回抠）
    uneven = [{**o, "t_us": t} for o, t in zip(far, (0, 433_333, 933_333, 1_433_333))]
    check("采样间隔不等距：拆开的前段终点不越过后段首票", [(r.t_start, r.t_end) for r in split(uneven)]
          == [(0, 433_333), (433_333, 1_933_333)], [(r.t_start, r.t_end) for r in split(uneven)])
    # 竖排的列：贴边容差按横排字高，一列 400 px 高的字离左右边 200 px 内就算贴边；竖排不按贴边挡，停着一跳照样拆
    col = [[150, 300, 190, 700]] + [[150, 440, 190, 840]] * 3
    vrun = bt.Run(box=col[-1], text="縦書き", t_start=0, t_end=2_000_000, n_obs=4, conf=.9, texts=["縦書き"] * 4, reused=[False] * 4,
                  confs=[.9] * 4, times=[i * 500_000 for i in range(4)], moving=True, boxes=[(0, col[0]), (500_000, col[1])],
                  last=col[-1], oboxes=[tuple(b) for b in col])
    check("竖排的列离左边不到半个列高：不按贴边挡，停着一跳照样拆", bt.vertical_run(vrun)
          and [p.n_obs for p in bt.split_hops(vrun, 500_000, W, H) or [vrun]] == [1, 3],
          (bt.vertical_run(vrun), [(p.t_start, p.n_obs) for p in bt.split_hops(vrun, 500_000, W, H) or [vrun]]))
    two = [ob(0, 700, 240, "あれは、言ってもよかったのか。"), ob(1, 1000, 240, "あれは、言ってもよかったのか。")]
    check("只读到两处（跳过去之后没有下一票）不拆：分不出换位和快速平移（f-zzz-s3 2048.5 s 气泡随镜头右移）",
          any(r.moving for r in runs(two)) and all(bt.split_hops(r, 500_000, W, H) is None for r in runs(two)),
          [(r.moving, r.n_obs) for r in runs(two)])
    pan = [ob(i, 1500 - 200 * i, 300, "镜头平移的气泡") for i in range(5)]
    slide = [ob(0, 1500, 300, "滑入后慢滑"), ob(1, 1100, 300, "滑入后慢滑")] + [ob(i, 1100 - 20 * (i - 1), 300, "滑入后慢滑") for i in range(2, 5)]
    # f-zzz-s3 1867 s：气泡随镜头抖，868 → 930 → 894 px，跳过去之后既没停住、也没回到原处
    shake = [ob(0, 1500, 300, "随镜头晃的气泡"), ob(1, 1300, 300, "随镜头晃的气泡"), ob(2, 1360, 300, "随镜头晃的气泡")] + [
        ob(i, 1320, 300, "随镜头晃的气泡") for i in range(3, 5)]
    # 跳过去停了一票、接着一直挪（列表一下翻过去再滚）：跳的后一段仍在动
    resume = [ob(0, 600, 800, "翻过去再滚的一行"), ob(1, 600, 600, "翻过去再滚的一行"), ob(2, 600, 600, "翻过去再滚的一行"),
              ob(3, 600, 560, "翻过去再滚的一行"), ob(4, 600, 520, "翻过去再滚的一行")]
    shapes = [[(r.n_obs, r.moving) for r in split(x)] for x in (pan, slide, shake, resume)]
    check("一直在挪的不拆：顺着同一方向平移（气泡随镜头）、大步滑入后同向慢滑、跳过去接着挪到第三处（随镜头来回晃）、"
          "跳过去停一下又接着挪（跳的前后有一段仍在动，hsr 1:46 对话记录界面来回滚）",
          shapes == [[(5, True)]] * 4, shapes)
    # gi1 3:00:51 连链判成在动的一句对白：打字机长字（只动右沿），再一次读丢句首 `ふん、`（左沿 +80、右沿 +264），又读全——
    # 框宽跟着读到的字变，不是同一串字整框换位，不拆
    T = ["ふん、", "ふん、失礼ね…私がここにいるんだから、境門は片付いたに", "失礼ね…私がここにいるんだから、境門は片付いたに決まってるで"] + [
        "ふん、失礼ね…私がここにいるんだから、境門は片付いたに決まっ"] * 3
    bs = [[407, 925, 493, 961], [408, 927, 1234, 961], [488, 921, 1498, 965]] + [[408, 925, 1498, 965]] * 3
    ts = [i * 500_000 for i in range(6)]
    misread = bt.Run(box=bs[-1], text=T[-1], t_start=0, t_end=3_000_000, n_obs=6, conf=.9, texts=T, reused=[False] * 6,
                     confs=[.9] * 6, times=ts, moving=True, boxes=[(t, b) for t, b in zip(ts, bs[:4])], last=bs[-1],
                     oboxes=[tuple(b) for b in bs])
    check("读丢、读多头尾几个字（框宽跟着变、两侧边都可能挪）不算一跳、不拆（gi1 3:00:51）",
          bt.split_hops(misread, 500_000, W, H) is None,
          [(p.t_start, p.n_obs, p.box) for p in bt.split_hops(misread, 500_000, W, H) or ()])
    edge = [ob(0, 1700, 300, "出屏的一行字", w=220), ob(1, 1820, 300, "出屏的一行", w=100)] + [ob(i, 1820, 300, "出屏的一行", w=100) for i in (2, 3)]
    check("贴着画面左右边的（出入屏截断）不拆", all(bt.split_hops(r, 500_000, W, H) is None for r in runs(edge)),
          [(r.moving, r.oboxes) for r in runs(edge)])
    # 贴着上边（滚出顶边的一行，`edgeclip.virtualize` 换整行高的虚框、`trackkf` 外推出屏）：同样的一跳也不拆
    top = [ob(0, 1000, 2, "入場する選択肢")] + [ob(i, 870, 2, "入場する選択肢") for i in range(1, 4)]
    check("只贴着画面上边或下边的也不拆（同样的一跳离开上边就拆）",
          [(r.n_obs, r.moving) for r in split(top)] == [(4, True)] and [(r.n_obs, r.moving) for r in split(far)] == [(1, False), (3, False)],
          [(r.n_obs, r.moving) for r in split(top)])
    a, b = bt.Run([0, 0, 1, 1], "a", 0, 1, 1, .9), bt.Run([0, 0, 1, 1], "b", 0, 1, 1, .9)
    p1, p2 = bt.Run([0, 0, 1, 1], "b1", 0, 1, 1, .9), bt.Run([0, 0, 1, 1], "b2", 0, 1, 1, .9)
    tracks, groups, wr = bt.reindex_runs([a, b], [a, p1, p2], [[0, 1]], [([1], 3, [0])], [{"runs": [0, 1]}], {id(b): [p1, p2]})
    check("拆出来的段占原 run 在行轨、组、窗区域里的位置，组的其他字段不变",
          tracks == [[0, 1, 2]] and groups == [([1, 2], 3, [0])] and wr == [{"runs": [0, 1, 2]}], (tracks, groups, wr))

    # 面板两行一起跳上去又跳回（各拆三段：0–0.5、0.5–1.0、1.0–2.5 s），另有一行同一时刻往别处跳、一行段界一个都没量到
    A, B, A2, B2, S = [0, 100, 300, 140], [0, 15, 300, 55], [0, 160, 300, 200], [0, 75, 300, 115], [300, 300, 600, 340]

    def ev(i, s, e, box, how=None, first=None):
        return {"id": i, "t_start": s, "t_end": e, "t_end_how": how, "t_full": s, "t_full_how": {"first": first, "full": first},
                "t_full_end": e if how else None, "box": box, "flags": []}
    evs = [ev(0, 0, 300_000, A, "curve"), ev(1, 500_000, 1_000_000, B), ev(2, 820_000, 2_500_000, A, first="single"),
           ev(3, 0, 500_000, A2), ev(4, 500_000, 1_000_000, B2), ev(5, 1_000_000, 2_500_000, A2),
           ev(6, 0, 450_000, [0, 300, 300, 340], "ncc"), ev(7, 500_000, 1_000_000, S),
           ev(8, 3_000_000, 3_500_000, A), ev(9, 3_500_000, 4_000_000, B, "curve"), ev(10, 4_600_000, 5_000_000, A, first="single")]
    pre = {e["id"]: (e["t_start"], e["t_end"]) for e in evs}
    pre.update({0: (0, 500_000), 2: (1_000_000, 2_500_000), 6: (0, 500_000), 10: (4_000_000, 5_000_000)})
    doc = {"events": evs}
    up, down, side = (0.0, -85.0), (0.0, 85.0), (300.0, 0.0)
    def last(pre, seams):                      # 等距网格：前段末票 = 回抠之前的终点 − 一个间隔
        return [(a, b, v, h, pre[a][1] - 500_000) for a, b, v, h in seams]
    n = bt.seam_hops(doc, last(pre, [(0, 1, up, 40), (1, 2, down, 40), (3, 4, up, 40), (4, 5, down, 40), (6, 7, side, 40),
                                     (8, 9, up, 40), (9, 10, down, 40)]), pre)
    got = [(e["t_start"], e["t_end"], e["t_end_how"], e["t_full_how"]["first"], e["t_full"]) for e in evs]
    paths = [(e.get("boxes"), "moving" in e["flags"]) for e in evs]
    check("段界接上挪的那一段：一起跳的几行各取中位，前段画到离开（量到的终点，没量到取末票）、后段从离开起从旧位置挪到新位置"
          "（量到的起点，没量到取首票），接上的前段终点都记 hop（量到的就是中位的那行也记）；往别处跳的另算，落在前段末票和后段首票之外的量数不算",
          n == (3, 8) and got == [
              (0, 300_000, "hop", None, 0), (300_000, 500_000, "hop", "hop", 300_000), (500_000, 2_500_000, None, "hop", 500_000),
              (0, 300_000, "hop", None, 0), (300_000, 500_000, "hop", "hop", 300_000), (500_000, 2_500_000, None, "hop", 500_000),
              (0, 450_000, "hop", None, 0), (450_000, 1_000_000, None, "hop", 450_000),
              (3_000_000, 3_500_000, None, None, 3_000_000), (3_500_000, 4_000_000, "curve", None, 3_500_000),
              (4_600_000, 5_000_000, None, "single", 4_600_000)]
          and paths[1] == ([[300_000, A], [500_000, B]], True) and paths[2] == ([[500_000, B], [820_000, A]], True)
          and paths[5] == ([[500_000, B2], [820_000, A2]], True) and paths[7] == ([[450_000, [0, 300, 300, 340]], [500_000, S]], True)
          and all(p == (None, False) for p in paths[8:]),
          (n, got, paths))

    def hops(evs, seams, pre):
        doc = {"events": evs}
        return bt.seam_hops(doc, last(pre, seams), pre), {e["id"]: e for e in evs}
    # 前段只读到一票（0 s）、离开没量到，后段量到 0.35 s 到达：前段画到到达为止、在那里切开不挪（不留 0.35–0.5 s 两处都有字）
    _, e1 = hops([ev(0, 0, 500_000, A), ev(1, 350_000, 1_500_000, B, first="single")], [(0, 1, up, 40)],
                 {0: (0, 500_000), 1: (500_000, 1_500_000)})
    check("前段只读到一票、只量到后段的到达：前段画到到达、后段从那里起，不叠着画、不挪",
          (e1[0]["t_end"], e1[0]["t_end_how"], e1[1]["t_start"], e1[1].get("boxes"), "moving" in e1[1]["flags"])
          == (350_000, "hop", 350_000, None, False), (e1[0], e1[1]))
    # 一条 run 拆成三段（X0 两票 0–1.0、X1 一票 1.0、X2 1.5 起）：第一跳量到离开 0.6 s，第二跳只量到到达 1.2 s；段界按后一跳在前的次序给
    X0, X1, X2 = [0, 500, 300, 540], [0, 415, 300, 455], [0, 500, 300, 540]
    three = [ev(0, 0, 600_000, X0, "curve"), ev(1, 1_000_000, 1_500_000, X1), ev(2, 1_200_000, 3_000_000, X2, first="single")]
    _, e3 = hops(three, [(1, 2, down, 40), (0, 1, up, 40)], {0: (0, 1_000_000), 1: (1_000_000, 1_500_000), 2: (1_500_000, 3_000_000)})
    check("三段的中间段：段界给的次序颠倒也按时间先后接，中间段从第一跳离开时起挪、在第二跳的离开时刻（末票）走，后段挪到量到的到达",
          [(e3[i]["t_start"], e3[i]["t_end"]) for i in range(3)] == [(0, 600_000), (600_000, 1_000_000), (1_000_000, 3_000_000)]
          and e3[1]["boxes"] == [[600_000, X0], [1_000_000, X1]] and e3[2]["boxes"] == [[1_000_000, X1], [1_200_000, X2]],
          [(e["t_start"], e["t_end"], e.get("boxes")) for e in three])
    # 到达正好是后段的终点（后段只有挪的那一段）：照样带上挪的轨迹，不画成停在新位置
    _, ee = hops([ev(0, 0, 700_000, A, "curve"), ev(1, 1_000_000, 1_000_000, B, "curve")], [(0, 1, up, 40)],
                 {0: (0, 1_000_000), 1: (1_000_000, 1_500_000)})
    check("到达正好落在后段终点：后段整段是挪的那一段，带轨迹",
          ee[1]["t_start"] == 700_000 and ee[1].get("boxes") == [[700_000, A], [1_000_000, B]] and "moving" in ee[1]["flags"], ee[1])
    # 量到的两头交叉（离开 0.8 s 晚于到达 0.7 s）：在中点 0.75 s 切开、不挪
    _, ex = hops([ev(0, 0, 800_000, A, "curve"), ev(1, 700_000, 1_500_000, B, first="single")], [(0, 1, up, 40)],
                 {0: (0, 1_000_000), 1: (1_000_000, 1_500_000)})
    check("离开不早于到达：在两者中点切开、不挪",
          (ex[0]["t_end"], ex[1]["t_start"], ex[1].get("boxes")) == (750_000, 750_000, None), (ex[0], ex[1]))
    # 一起跳的两行量到的离开是 0.65、0.75 s，中位 0.7 s：先离开的那行推后到 0.7 s，它量到的完全显示结束（0.65 s）要清掉，不然多画 50 ms 淡出
    _, ef = hops([ev(0, 0, 650_000, A, "curve"), ev(1, 1_000_000, 1_500_000, B), ev(2, 0, 750_000, A2, "curve"),
                  ev(3, 1_000_000, 1_500_000, B2)], [(0, 1, up, 40), (2, 3, up, 40)],
                 {0: (0, 1_000_000), 1: (1_000_000, 1_500_000), 2: (0, 1_000_000), 3: (1_000_000, 1_500_000)})
    check("前段的终点被对齐挪过（hop）：完全显示结束清空，不画假淡出",
          (ef[0]["t_end"], ef[0]["t_end_how"], ef[0]["t_full_end"], ef[2]["t_end"], ef[2]["t_full_end"]) == (700_000, "hop", None, 700_000, None),
          (ef[0], ef[2]))
    # 只一行量到离开（0.65 s，中位就是它自己）：终点不变，也记 hop、清掉量到的完全显示结束——跳走不是淡出
    _, e5 = hops([{**ev(0, 0, 650_000, A, "curve"), "t_full_end": 600_000}, ev(1, 1_000_000, 1_500_000, B)], [(0, 1, up, 40)],
                 {0: (0, 1_000_000), 1: (1_000_000, 1_500_000)})
    check("单行量到的离开就是中位：终点不动，照样记 hop、清淡出",
          (e5[0]["t_end"], e5[0]["t_end_how"], e5[0]["t_full_end"], e5[1]["t_start"]) == (650_000, "hop", None, 650_000), e5[0])
    # 采样网格不等距：前段两票（0、0.5 s），后段首票 0.933 s（间隔短一帧），前段终点夹到 0.933 s。离开没量到、到达量到 0.7 s：
    # 离开取 seam 带来的末票 0.5 s，不按"终点 − 一个间隔"反推成 0.433 s（早于前段自己最后一次观测）
    un = [ev(0, 0, 933_333, A), ev(1, 700_000, 2_000_000, B, first="single")]
    bt.seam_hops({"events": un}, [(0, 1, up, 40, 500_000)], {0: (0, 933_333), 1: (933_333, 2_000_000)})
    check("不等距网格：离开没量到时取建轨带来的前段末票，不早于前段最后一次观测",
          (un[0]["t_end"], un[1]["t_start"], un[1].get("boxes")) == (500_000, 500_000, [[500_000, A], [700_000, B]]), un)
    # 只开 --link-predict（横滚拼接、出入屏截断、轨迹关键帧都关）也要逐票的框：拆段按它重放
    ap_ = bt.make_parser()
    only = {**{k: ap_.get_default(k) for k in bt.RUN_ARGS}, "link_marquee": False, "link_edge": False, "track_keyframes": False,
            "link_predict": True}
    mr = bt.make_runs(far, W, H, 500_000, only)
    check("只开 --link-predict：run 留着逐票的框，停着一跳照样拆", all(len(r.oboxes) == r.n_obs for r in mr)
          and [len(bt.split_hops(r, 500_000, W, H) or [r]) for r in mr if r.moving] == [2], [(r.moving, r.oboxes) for r in mr])

    # 回抠里对齐（`refine_tracks(seams=…)`）：cue 首尾只按回抠之前的快照刷新一次。拆段的后段 b（回抠量到 0.85 s 到达）和另一行 c（0.8 s）
    # 同在一条 cue 里，对齐把 b 挪到离开的 0.6 s；先刷新、对齐之后再刷新一次的话，第二次只认得 0.8 s 的 c，cue 盖不住 b
    import contextlib
    import io
    import tempfile
    from pathlib import Path
    from unittest.mock import patch

    from flowocr.analyze import refine_boundaries as RBX
    meas = {0: (0, 600_000, "curve", None), 1: (850_000, 2_000_000, None, "single"), 2: (800_000, 2_000_000, None, "single")}

    def fake_apply(j, v_ocr, v_cell):
        r = j["run"]
        s, e, how, first = meas[r["id"]]
        r["t_start"], r["t_end"] = s, e
        if how:
            r["t_end_how"] = how
        if first:
            r["t_full_how"], r["t_full"] = {"first": first, "full": first}, s
        j.update(refined=True, moved=True, d_start=0.0, d_end=0.0)
    cdoc = {"frame_us": 500_000, "size": [W, H], "regions": [{"index": 0, "label": "subtitle"}],
            "events": [{"id": i, "region": 0, "t_start": s, "t_end": e, "box": bx, "text": "x", "flags": [], "t_full": s}
                       for i, s, e, bx in ((0, 0, 1_000_000, A), (1, 1_000_000, 2_000_000, B), (2, 1_000_000, 2_000_000, S))],
            "tracks": [{"id": "r00", "cues": [{"id": "c0", "t_start": 0, "t_end": 1_000_000, "events": [0]},
                                              {"id": "c1", "t_start": 1_000_000, "t_end": 2_000_000, "events": [1, 2]}]}]}
    got_last: list = []                        # refine_tracks 把 seams 的前段末票作 last_of 传给证据认领
    with tempfile.TemporaryDirectory() as td, patch.object(RBX, "attach_ocr", lambda jobs, p: None), \
            patch.object(RBX, "refine_from_obs",
                         lambda *a, **k: got_last.append(k.get("last_of")) or {"jobs_with_on": len(a[0]), "jobs_with_off": 1}), \
            patch.object(RBX, "apply", fake_apply), patch.object(RBX, "text_effect_of", lambda *a: {}):
        op = Path(td) / "o.jsonl"
        op.write_text("", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            st = RBX.refine_tracks(cdoc, fps=60.0, obs=op, seams=[(0, 1, up, 40, 500_000)])
    c0, c1 = cdoc["tracks"][0]["cues"]
    check("回抠里对齐段界：cue 首尾只按回抠之前的快照刷新一次，盖住被对齐挪早的成员；统计记进 boundary_refined；前段末票作 last_of 传给证据认领",
          (c0["t_end"], c1["t_start"], cdoc["events"][1]["t_start"], st["hop"], cdoc["boundary_refined"].get("hop"), got_last)
          == (600_000, 600_000, 600_000, (1, 1, 1), {"seams": 1, "measured": 1, "set": 1}, [{0: 500_000}]),
          (c0, c1, cdoc["events"][1], st["hop"], got_last))


def t_marquee() -> None:
    """`--link-marquee`（text-fx 计划识别的 b 条）：比屏宽的横滚碎成的短 run 并回一条，带整句虚框；不该并的不并。"""
    print("marquee")
    from flowocr.analyze import build_tracks as bt
    from flowocr.analyze import marquee as mq
    from flowocr.analyze.refine_boundaries import entering_clipped
    W, H = 1920, 1080
    T = "今日の天気は晴れのち曇り、午後から所により雨が降るでしょう。お出かけの際は傘をお持ちください。明日は全国的に晴れる見込みです。"

    def roll(text, v, h=40, y=900, t0=0, x0=W, edit=None, F=500_000):
        """整句从 x0 起每个采样间隔左移 v 像素，一字 h 宽；每刻读到完整落在画面里的那一段。"""
        out, i = [], 0
        while x0 - i * v + len(text) * h >= 0:
            x = x0 - i * v
            vis = [j for j in range(len(text)) if x + j * h >= 0 and x + (j + 1) * h <= W]
            if vis:
                s = text[vis[0]:vis[-1] + 1]
                out.append({"t_us": t0 + i * F, "box": [x + vis[0] * h, y, x + (vis[-1] + 1) * h, y + h],
                            "text": edit(i, s) if edit else s, "conf": .9})
            i += 1
        return out

    def go(o, F=500_000):
        runs = bt.build_runs(sorted(o, key=lambda x: x["t_us"]), F, .35, .55, 1, keep_boxes=True, link_predict=(W, H))
        return runs, mq.stitch_marquee(runs, W, F, 1)

    def desc(rs):
        return [(r.t_start, r.n_obs, r.moving, r.scrolling, r.text) for r in rs]

    def ed(i, s):
        if i == 3:
            s = s.replace("晴", "睛", 1)                  # 1 字读错
        if i == 5:
            s = s.replace("でしょう", "てしょう")          # 浊点读丢（假名折算）
        return s
    o = roll(T, 600, x0=W - 80, edit=ed)                  # 第一次读数只露 2 字（贴右沿的短尾巴）
    before, after = go(o)
    check("横滚：带读错、浊点读丢、贴右沿 2 字的碎片并成一条，moving + scrolling、整句文本",
          len(before) > 1 and len(after) == 1 and after[0].moving and after[0].scrolling and after[0].text == T
          and after[0].n_obs == len(o), desc(after))
    check("拼接比较字时折掉浊点、半浊点（接缝只有几个字、不容读错时也接得上）",
          [mq.key(c) for c in "でざパ"] == [mq.key(c) for c in "てさハ"] and mq.key("で") != mq.key("た"))
    vb = after[0].boxes
    check("横滚：整句虚框首点伸出右边、宽 = 整句、往左走",
          vb[0][1][2] > W and abs((vb[0][1][2] - vb[0][1][0]) - 40 * len(T)) <= 40 and vb[-1][1][0] < vb[0][1][0] - W,
          vb[:2] + vb[-1:])
    check("refine：首点越出画面的虚框不认首个观测框里量的全字出现",
          entering_clipped({"boxes": [list(b) for b in vb]}, (W, H))
          and not entering_clipped({"boxes": [[0, [10, 10, 200, 50]]]}, (W, H))
          and not entering_clipped({"boxes": [list(b) for b in vb]}, None))
    o = roll(T, 600, x0=W - 80)
    r4, k = o[4], len(o[4]["text"]) - 2                   # 第 5 次读数被 det 切开：切下的 2 个字单独成链、按位置落在整句中间
    o[4:5] = [{**r4, "box": [r4["box"][0], 900, r4["box"][0] + 40 * k, 940], "text": r4["text"][:k]},
              {**r4, "box": [r4["box"][0] + 40 * k + 6, 900, r4["box"][2], 940], "text": r4["text"][k:]}]
    _, after = go(o)
    check("横滚：落在前面几条链范围里的重读不另接到句尾，整句宽取各链最远的右端（fx-dev marquee-2 的「风越」）",
          len(after) == 1 and after[0].text == T and abs(after[0].boxes[0][1][2] - after[0].boxes[0][1][0] - 40 * len(T)) <= 40,
          (desc(after), after[0].boxes[:1] if after else None))
    slow = roll(T, 30, F=250_000)                         # 每采样间隔挪不到一字：常有相邻两次读数一样
    _, after = go(slow, 250_000)
    long_ = [r for r in after if r.scrolling]
    check("横滚：慢速偶发同读数也并成一条", any(a["text"] == b["text"] for a, b in zip(slow, slow[1:]))
          and len(long_) == 1 and long_[0].text == T, desc(after))
    _, after = go(roll(T, 30))                            # 同样的慢速、0.5 s 一采样：滚 72 s
    span = [r for r in after if r.moving and len(r.text) > 10]
    check("横滚：连着滚超过 60 s 在 run 边界切开（D2）",
          len(span) == 2 and all(r.t_end - r.t_start <= mq.MARQUEE_SPAN_US for r in span), desc(after))
    if len(span) == 2:
        a, b = sorted(span, key=lambda r: r.t_start)
        ta = dict((t, q) for t, q in a.boxes)
        check("横滚 D2 切开的后段（只从左沿滑出、单看判不出宽）照样按横滚画；前段的轨迹走到切点、不原地停，接缝两侧右沿对得上",
              a.scrolling and b.scrolling and a.boxes[-1][0] == a.t_end == b.t_start
              and abs(ta[a.t_end][2] - b.boxes[0][1][2]) <= 40, (desc(span), a.boxes[-2:], b.boxes[:1]))
        from flowocr.output import script as SC
        bands = [SC.scroll_band(bt.event_dict(r, k, 0)) for k, r in enumerate((a, b))]
        check("横滚 D2 切开的两段，阶段 3 都按横滚画（带 `marquee`、有条带）：后段的整句比条带还窄，不能靠宽度认",
              all(bands) and b.boxes[0][1][2] - b.boxes[0][1][0] <= b.box[2] - b.box[0], (bands, b.box, b.boxes[0]))
    _, after = go(roll(T, 35))                            # 每 0.5 s 挪 35 px：切点后的尾段只剩一条 run（Codex 验收第 3 轮的例子）
    mv = sorted((r for r in after if r.moving), key=lambda r: r.t_start)
    check("横滚 D2 切开后只剩一条 run 的尾段也接着按横滚画（继承前一段的判定，不当单条窄 run 筛掉）",
          len(mv) >= 2 and all(r.marquee for r in mv) and mv[-1].t_start >= mq.MARQUEE_SPAN_US, desc(after))

    def pan(text, x0, t0, t1, v=8):
        return [{"t_us": t0 + i * 500_000, "box": [x0 - i * v, 900, x0 - i * v + 40 * len(text), 940], "text": text, "conf": .9}
                for i in range((t1 - t0) // 500_000)]
    A = pan("abcdefghij", 1500, 0, 66_000_000)
    runs = [r for lo, hi in ((0, 15), (15, 30), (30, 45), (45, 60), (60, 66))      # 一句窄字连着平移 66 s，碎成几条 run
            for r in bt.build_runs([o for o in A if lo * 1e6 <= o["t_us"] < hi * 1e6], 500_000, .35, .55, 1,
                                   keep_boxes=True, link_predict=(W, H))]
    runs += bt.build_runs(pan("uvwxyzabcd", W - 400, 61_000_000, 67_000_000), 500_000, .35, .55, 1,
                          keep_boxes=True, link_predict=(W, H))                   # 同道下一句普通平移，从右沿进来
    after = mq.stitch_marquee(sorted(runs, key=lambda r: (r.t_start, r.cy, r.cx)), W, 500_000, 1)
    check("窄链封顶后另起的续段，前一段不是横滚时不和同道下一句平移接成一条（Codex 验收第 4 轮的例子）",
          not any(r.marquee for r in after) and all(r.text in ("abcdefghij", "uvwxyzabcd") for r in after), desc(after))
    import numpy as np
    pa = vars(bt.make_parser().parse_args(["x.jsonl", "--outdir", "o"]))
    shut = [x for x in roll(T, 300) if not 4_100_000 < x["t_us"] < 4_400_000]
    full = np.ones((H, W), bool)
    cut = bt.make_runs(shut, W, H, 500_000, pa, [(4_100_000, full), (4_400_000, full)])
    check("横滚拼接、出入屏截断不跨自选范围的时间切点接回去（4.10–4.40 s 关掉的那段：切成两条，各带截断标记）",
          len(bt.make_runs(shut, W, H, 500_000, pa)) == 1 and len(cut) == 2
          and cut[0].clip_end == 4_100_000 and cut[1].clip_start == 4_100_000, desc(cut))
    gap = [x for x in roll(T, 300) if not 4_000_000 < x["t_us"] < 5_500_000]      # 4.0 s 之后、5.5 s 之前没读数
    pa3 = {**pa, "gap_frames": 3}
    far = bt.make_runs(gap, W, H, 500_000, pa3, [(4_600_000, full), (4_900_000, full)])
    check("关掉的那段（4.60–4.90 s）落在两次读数之间、两端都离切点超过一个间隔（不带截断标记）：横滚拼接也不接过去",
          len(bt.make_runs(gap, W, H, 500_000, pa3)) == 1 and len(far) == 2, desc(far))

    def resident(sec, uid=False):
        """常驻字的一条 run，`sec` 秒：贴着右沿、原地不动、读数在两种之间变（竖排提示字）；
        `uid`：右下角的水印，中途整个框挪了 12 px（过在动的门；gi2 的 UID 是读数时宽时窄、框沿跳过门）。"""
        if uid:
            o = [{"t_us": i * 500_000, "box": [1676 + (12 if i >= sec else 0), 1052, 1860 + (12 if i >= sec else 0), 1072],
                  "text": "UID:1802502318", "conf": .9} for i in range(2 * sec)]
        else:
            o = [{"t_us": i * 500_000, "box": [1850, 0, 1916, 240], "text": "※質問やらも" + ("ー" if i % 2 else ""), "conf": .9}
                 for i in range(2 * sec)]
        rs = [r for r in go(o)[0] if r.n_obs > 1]
        return rs[0] if len(rs) == 1 else None
    r50, r70, u70 = resident(50), resident(70), resident(70, uid=True)
    check("横滚：一条 run 超过 60 s 的是常驻字、不算候选（原地不动的提示字、框沿跳过在动门的水印都是），不超过的照算"
          "（不然长片上每次试接都重拼它，按时长的平方变慢）",
          r50 is not None and r70 is not None and u70 is not None and not r70.moving and u70.moving
          and mq.candidate(r50, W) and not mq.candidate(r70, W) and not mq.candidate(u70, W),
          (r50 and desc([r50]), r70 and desc([r70]), u70 and desc([u70])))
    T2 = ("Breaking news: See you tomorrow at the station, the mayor said today, "
          "while fans shouted See you tomorrow back at the crowd outside the hall.")

    def cut2(o, h=20):                                     # 短语第二次出现时 det 在它前面的空格处切开：它单独一块贴着右沿进屏
        out = []
        for x in o:
            s, k = x["text"], x["text"].rfind(" See y")
            if k > 0 and x["text"].find("See y") < k:
                b = x["box"]
                out += [dict(x, text=s[:k], box=[b[0], b[1], b[0] + k * h, b[3]]),
                        dict(x, text=s[k + 1:], box=[b[0] + (k + 1) * h, b[1], b[2], b[3]])]
            else:
                out.append(x)
        return out
    _, after = go(cut2(roll(T2, 200, h=20)))
    check("横滚：重复出现的短语不被摆回前一处", len(after) == 1 and after[0].text == T2, desc(after))

    def split(o):                                          # det 在句号后把一行切成两块
        out = []
        for x in o:
            s, k = x["text"], x["text"].find("。")
            if 0 < k < len(s) - 1:
                b = x["box"]
                out += [dict(x, text=s[:k + 1], box=[b[0], b[1], b[0] + (k + 1) * 40, b[3]]),
                        dict(x, text=s[k + 1:], box=[b[0] + (k + 1) * 40, b[1], b[2], b[3]])]
            else:
                out.append(x)
        return out
    _, after = go(split(roll(T, 600)))
    check("横滚：det 在句间切开的两块不互相串字", {r.text for r in after}
          == {"今日の天気は晴れのち曇り、午後から所により雨が降るでしょう。", "お出かけの際は傘をお持ちください。明日は全国的に晴れる見込みです。"},
          desc(after))
    for name, (xs, xl) in (("居中", (760, 680)), ("左对齐", (100, 100))):
        o = [{"t_us": 0, "box": [xs, 900, xs + 400, 940], "text": "それじゃあまた明日ね", "conf": .9}] + [
            {"t_us": i * 500_000, "box": [xl, 900, xl + 560, 940], "text": "また明日ね、駅前で待ってるよ", "conf": .9}
            for i in range(1, 6)]
        before, after = go(o)
        check(f"1 次读数的短句换成 5 次静止的长句（{name}）：不拼", len(before) == 2 and after == before, desc(after))
    hop = [{"t_us": i * 500_000, "box": [1560, 900, 1920, 940] if i < 4 else [0, 900, 400, 940],
            "text": "天気は晴れのち曇り" if i < 4 else "晴れのち曇りでしょう", "conf": .9} for i in range(8)]
    before, after = go(hop)                                # 贴着右边静止、跳到左边又静止；文本首尾接得上
    check("静止—一跳—静止：不拼", after == before, desc(after))
    lanes = []
    for k, s in enumerate(("前方高能预警", "这个好看啊啊啊", "哈哈哈哈哈哈", "第一次看这个")):
        lanes += roll(s, 300, y=100, t0=k * 1_500_000)
    _, after = go(lanes)
    check("同一条道、同速先后飞过的弹幕：不并", all(sum(s in r.text for s in ("前方高能预警", "这个好看啊啊啊", "哈哈哈哈哈哈", "第一次看这个")) <= 1
                                     for r in after) and len([r for r in after if len(r.text) >= 6]) == 4, desc(after))
    def hb(i, x0, x1, s):
        return {"t_us": i * 500_000, "box": [x0, 230, x1, 252], "text": s, "conf": .9}
    # q-hsr-s2 157.5–176.5 s 右上角的按键提示：`状態/効果` 读一次后左跳 68 px 停着、中间跳回去一阵；右边的 `L2 + R2` det 时切时连
    frag = {2: "R2", 3: "L2 + R2", 5: "R2", 6: "L2 + R2", 7: "R2", 13: "R2", 14: "R2", 15: "+ R2", 16: "R2",
            25: "L2 + R2", 26: "+ R2", 27: "R2", 28: "+ R2", 29: "L2 + R2", 38: "+R2"}
    hint = []
    for i in range(39):
        if i == 12:
            hint.append(hb(i, 1694, 1882, "状態/効果L2+R2"))
            continue
        x = 1762 if i == 0 or 30 <= i <= 36 else 1694
        hint.append(hb(i, x, x + 98, "状態/効果"))
        if i in frag:
            f = frag[i]
            hint.append(hb(i, 1880 - 14 * len(f.replace(" ", "")) - 6 * f.count(" "), 1880, f))
    before, after = go(hint)
    check("原地的按键提示只跳了一下（往左挪的大半是一步）：不当成横滚并", after == before, desc(after))
    two = roll(T, 600)[:2]
    before, after = go(two)
    check("只有两次读数的：不并（只有一步，验不了推进单调）", after == before, desc(after))
    credits = [{"t_us": i * 500_000, "box": [800, y, 1080, y + 40], "text": s, "conf": .9}
               for i in range(20) for k, s in enumerate(("監督　山田太郎", "脚本　佐藤花子", "音楽　鈴木一郎", "撮影　田中次郎"))
               for y in [1000 + k * 120 - i * 60] if 0 <= y <= 1040]
    before, after = go(credits)
    check("纵滚的片尾字幕表：不动", after == before and not any(r.scrolling for r in after), desc(after))
    check("keep_boxes 关着（开关关着）不留逐次读数框",
          all(not r.oboxes for r in bt.build_runs(lanes, 500_000, .35, .55, 1, link_predict=(W, H))))


def t_edgeclip() -> None:
    """`--link-edge`（text-fx 计划识别的 c 条）：进屏 / 出屏时贴边露出的一两个字并回在动的那条，截断时刻换成整句虚框；
    贴边的静止字、别的条带上的、读错的单字不并。"""
    print("edgeclip")
    from flowocr.analyze import build_tracks as bt
    from flowocr.analyze import edgeclip as ec
    from flowocr.analyze import marquee as mq
    W, H, F, h = 1920, 1080, 500_000, 40

    def fly(text, v, x0, y=200, t0=0, split=None, sign=-1):
        """一句字从 x0 起每个采样间隔挪 v 像素（sign -1 往左）；框是看得见的部分（截断的字也框进去），文本是露出 ≥60% 的字。
        `split`：(第几次读数, 在第几个字前切开) —— det 在那一刻把这一行切成两块。"""
        out, i = [], 0
        while True:
            x = x0 + sign * i * v
            if (sign < 0 and x + len(text) * h <= 0) or (sign > 0 and x >= W):
                break
            js = [j for j in range(len(text)) if min(W, x + (j + 1) * h) - max(0, x + j * h) >= 0.6 * h]
            if js:
                a, b = max(0, x), min(W, x + len(text) * h)
                if split and split[0] == i:
                    c = x + split[1] * h
                    out += [{"t_us": t0 + i * F, "box": [a, y, c - 4, y + h], "text": text[js[0]:split[1]], "conf": .9},
                            {"t_us": t0 + i * F, "box": [c + 4, y, b, y + h], "text": text[split[1]:js[-1] + 1], "conf": .9}]
                else:
                    out.append({"t_us": t0 + i * F, "box": [a, y, b, y + h], "text": text[js[0]:js[-1] + 1], "conf": .9})
            i += 1
        return out

    def go(o):
        runs = bt.build_runs(sorted(o, key=lambda x: (x["t_us"], x["box"][0])), F, .35, .55, 1, keep_boxes=True,
                             link_predict=(W, H))
        runs = mq.stitch_marquee(runs, W, F, 1)
        after = ec.absorb(runs, W, F, 1)
        return runs, after, ec.virtualize(after, W, 1080)

    def desc(rs):
        return [(r.t_start, r.n_obs, r.moving, r.text) for r in rs]

    T = "そろそろ出発しようか"
    o = fly(T, 186, W - 45)                                # 第一次读数只露出「そ」，最后一次只剩「か」
    before, after, nv = go(o)
    check("进屏的头一个字、出屏的最后一个字各成一条（并之前）",
          o[0]["text"] == "そ" and o[-1]["text"] == "か" and len(before) == 3, desc(before))
    r = after[0] if len(after) == 1 else None
    check("进屏 / 出屏贴边的一个字并回整句：一条 run、起止盖住首末读数、读数一个不少",
          r is not None and r.text == T and r.t_start == 0 and r.n_obs == len(o), desc(after))
    if r is not None:
        b0, b1 = r.boxes[0][1], r.boxes[-1][1]
        check("截断时刻换成整句虚框：首点保留左沿、伸出右边，末点保留右沿、伸出左边，宽 = 整句",
              nv >= 2 and b0[0] == o[0]["box"][0] and abs(b0[2] - b0[0] - h * len(T)) <= h
              and b1[2] == o[-1]["box"][2] and b1[0] < 0 and abs(b1[2] - b1[0] - h * len(T)) <= h, r.boxes[:2] + r.boxes[-1:])
    o = fly("駅前の本屋が閉まった", 186, 45 - 10 * h, sign=1)   # 从左边进屏、往右走、从右边出屏：贴左边的是尾、贴右边的是头
    _, after, _ = go(o)
    check("往右走的：从左边进屏露出的尾、从右边出屏剩下的头也并回去",
          o[0]["text"] == "た" and o[-1]["text"] == "駅" and len(after) == 1 and after[0].n_obs == len(o), desc(after))
    T2 = "ありがとう、助かったよ"
    o = fly(T2, 230, W - 45, y=400, split=(1, 6))          # 第 2 次读数在「、」后切开，右块「助」贴着右边
    check("同刻切开的一块贴着右边", [x["text"] for x in o if x["t_us"] == F] == ["ありがとう、", "助"], o[:4])
    _, after, _ = go(o)
    lane = [r for r in after if r.box[1] < 500]
    check("同刻 det 切开、贴右边的一块并进那一刻的读数（不另记一次读数）",
          len(lane) == 1 and lane[0].n_obs == len({x["t_us"] for x in o}), desc(after))
    if len(lane) == 1:
        ob = dict(zip(lane[0].times, lane[0].oboxes)).get(F)
        cut = [x["box"] for x in o if x["t_us"] == F]
        check("那一块也并进那一刻的读数框（`trackkf` 按读数框量露出长度）",
              ob is not None and ob[0] == min(c[0] for c in cut) and ob[2] == max(c[2] for c in cut), (ob, cut))
    TL = "冬の港町では朝から雪が降り続いていて船の汽笛が遠くで鳴っているのが聞こえた明日の朝には晴れるだろうか"   # 比画面宽：没有不贴边的读数
    o = fly(TL, 186, W - 170, y=600)                      # 最后一次读数只剩末字
    _, after, nv = go(o)
    lane = [r for r in after if r.box[1] > 500]
    b1 = lane[0].boxes[-1][1] if len(lane) == 1 else None
    check("比画面宽的横滚：出屏剩下的末字并回去后，末点按横滚的虚框宽换成整句虚框（不是贴左沿那一小截）",
          b1 is not None and o[-1]["text"] == TL[-1] and b1[2] == o[-1]["box"][2] and b1[0] < 0
          and abs(b1[2] - b1[0] - h * len(TL)) <= 2 * h, (desc(after), lane[0].boxes[-3:] if lane else None))
    o = fly(T, 186, W - 45)
    hud = [{"t_us": t, "box": [W - 40, 205, W, 235], "text": "そ", "conf": .9} for t in range(0, 4 * F, F)]
    _, after, _ = go(o[1:] + hud)                          # 贴右边一直停着的「そ」：位置跟不上外推
    check("贴边停着的同字不并", sum(r.text == "そ" for r in after) == 1, desc(after))
    _, after, _ = go(o[1:] + [{**o[0], "box": [W - 45, 600, W, 640]}])   # 别的条带上的
    check("别的条带上贴边的一个字不并", sum(r.text == "そ" for r in after) == 1, desc(after))
    _, after, _ = go(o[1:] + [{**o[0], "text": "女"}])     # 一个字读错了：一个字的不容错
    check("贴边只一个字、又不是整句的头：不并", sum(r.text == "女" for r in after) == 1, desc(after))
    mid = [x for x in o if x["box"][0] > 600]              # 在屏中间就没了；下一个采样点左边冒出一个「か」，离外推的尾差几百像素
    _, after, _ = go(mid + [{"t_us": mid[-1]["t_us"] + F, "box": [0, 200, 40, 240], "text": "か", "conf": .9}])
    check("贴边的一个字离宿主外推的位置太远：不并", sum(r.text == "か" for r in after) == 1, desc(after))
    nxt = {**o[0], "t_us": o[-1]["t_us"] + F}             # 这一条从左边出完，紧接着同一条道从右边进来下一条、头一个字一样
    _, after, _ = go(o + [nxt])
    check("出屏之后紧接着从对边进来的同字头不并（方向对不上）",
          sum(r.text == "そ" for r in after) == 1 and max(r.t_end for r in after if r.text == T) <= nxt["t_us"], desc(after))


def t_trackkf() -> None:
    """`--track-keyframes`（text-fx 计划识别的 d 条）：首 / 末次读数被可视范围截着时，进屏 / 出屏 = 那次读数时刻 ∓ 露出长度 ÷ 速度；
    可视范围的边不必是画面边（ticker 条带）。整句都露出来的按离画面边的路程推（横竖两维取先到、整体平移）；
    离画面边超过一个间隔的路、不匀速的、带时间切点的不动。上下边截断补整行高的虚框。"""
    print("trackkf")
    from flowocr.analyze import build_tracks as bt
    from flowocr.analyze import trackkf as kf
    W, F, T = 1920, 500_000, "そろそろ出発しようか"

    def run(x0, v, n, lo=0, hi=W, t0=10 * F, y=100, h=40, T=T, **kw):
        """整句宽 w、每个采样间隔挪 v；可视范围是 [lo, hi]，读数框是看得见的那段、文本按露出的字数取头 / 尾。"""
        times, full, vis, texts, w = [], [], [], [], 40 * len(T)
        for i in range(n):
            x = x0 + i * v
            a, b = max(lo, x), min(hi, x + w)
            if b - a < 20:
                continue
            k = max(1, round((b - a) / 40))
            times.append(t0 + i * F)
            full.append([x, y, x + w, y + h])
            vis.append((a, y, b, y + h))
            texts.append(T if k >= len(T) else T[:k] if x + w > hi else T[-k:])
        return bt.Run(box=list(vis[-1]), text=T, t_start=times[0], t_end=times[-1] + F, n_obs=len(times), conf=.9,
                      texts=texts, reused=[False] * len(times), moving=True, confs=[.9] * len(times),
                      boxes=list(zip(times, full)), times=times, oboxes=vis, **kw)

    r = run(1800, -186, 12)                                # 首次读数露出 120 px、末次读数露出 154 px
    k = kf.run_keyframes(r, W, 1080, F)
    te, tx = r.times[0] - 120 / 186 * F, r.times[-1] + 154 / 186 * F
    check("往左走：进屏 = 首读时刻 − 露出 ÷ 速度、出屏 = 末读时刻 + 露出 ÷ 速度，框按速度平移",
          k is not None and abs(k["enter"][0] - te) <= 1 and abs(k["exit"][0] - tx) <= 1
          and abs(k["enter"][1][0] - W) <= 1 and abs(k["exit"][1][2]) <= 1, (k, te, tx))
    k_in = kf.run_keyframes(r, W, 1080, F, (r.times[0], r.times[-1] + 4 * F))
    k_out = kf.run_keyframes(r, W, 1080, F, (r.times[0] - 3 * F, r.times[-1]))
    check("**首读在这段 obs 的第一个采样帧上不外推进屏、末读在最后一个上不外推出屏**（窗口外没有采样点，外推会落到窗口外）；另一端照旧",
          k_in is not None and k_in["enter"] is None and abs(k_in["exit"][0] - tx) <= 1
          and k_out is not None and k_out["exit"] is None and abs(k_out["enter"][0] - te) <= 1, (k_in, k_out))
    k_odd = kf.run_keyframes(r, W, 1080, F, (r.times[0] - int(0.6 * F), r.times[-1] + int(0.6 * F)))
    check("采样点不等距：首 / 末读离窗口头尾超过半个间隔、外推的时刻却落在窗口外（进屏早 0.65 个间隔、出屏晚 0.83 个），不外推",
          k_odd is None or (k_odd["enter"] is None and k_odd["exit"] is None), k_odd)
    r = run(1500, -186, 9, hi=1600)                        # 条带右沿在 1600：首读露出 100 px
    k = kf.run_keyframes(r, W, 1080, F)
    check("可视范围的边不是画面边（ticker 条带）：照样按露出长度外推",
          k is not None and abs(k["enter"][0] - (r.times[0] - 100 / 186 * F)) <= 1, k)
    r = run(1000, -186, 5)
    check("首读、末读都露出整句（在屏中间冒出来、消失）：不外推", kf.run_keyframes(r, W, 1080, F) is None)
    r = run(1000, -186, 5, T=T[:3])
    check("短字整句露出、一个间隔走得比它宽：也不外推（没被截着）", kf.run_keyframes(r, W, 1080, F) is None)
    r = run(368, 0, 4, T="がのオレでも、人間とフェイの関係")
    r.boxes = [(t, [368, 100, 368 + 40 * (2 + 5 * i), 140]) for i, (t, _) in enumerate(r.boxes)]   # 打字机往右长
    r.oboxes = [tuple(b) for _, b in r.boxes]
    r.texts = [r.text[:2 + 5 * i] for i in range(len(r.boxes))]
    check("打字机往右长（左沿不动）：不当成进屏", kf.run_keyframes(r, W, 1080, F) is None)
    r = run(1800, -186, 12)
    del r.boxes[0]
    k = kf.run_keyframes(r, W, 1080, F)
    check("轨迹首点不是首次读数：进屏不外推", k is None or k["enter"] is None, k)
    r = run(1700, -186, 12)                                # 首读露出 220 px > 一个间隔的位移 186 px
    k = kf.run_keyframes(r, W, 1080, F)
    check("露出的比一个采样间隔走的还多（上一个采样点就该读到）：进屏不外推", k is None or k["enter"] is None, k)
    r = run(1800, -186, 12)
    r.boxes[2] = (r.boxes[2][0], [x - 300 for x in r.boxes[2][1]])
    k = kf.run_keyframes(r, W, 1080, F)
    check("头三个点不匀速：进屏不外推", k is None or k["enter"] is None, k)
    r = run(1800, -186, 12, clip_start=10 * F, clip_end=20 * F)
    check("带时间切点的两端都不外推", kf.run_keyframes(r, W, 1080, F) is None)
    r = run(1800, -186, 12)
    r.boxes.insert(0, (r.times[0] - F, list(r.boxes[0][1])))
    r.times.insert(0, r.times[0] - F); r.oboxes.insert(0, r.oboxes[0]); r.texts.insert(0, r.texts[0])
    k = kf.run_keyframes(r, W, 1080, F)
    check("先停着再起动（首点之后才动）：进屏不外推", k is None or k["enter"] is None, k)
    r = run(1800, -186, 12)
    k = kf.run_keyframes(r, W, 1080, F)
    # 回抠量的起点比外推还早（L013 那样）：全字被抬到新起点
    ev = {"id": 3, "t_start": r.times[0] - 400_000, "t_full": r.times[0] - 400_000, "t_end": r.t_end, "t_full_end": r.t_end - 1,
          "t_full_how": {"first": "single", "full": "agree"}, "t_end_how": "moving", "flags": [], "boxes": [list(p) for p in r.boxes]}
    n = kf.apply({"events": [ev]}, {3: k})
    check("写回：起止换成外推、来源记 track、补首末轨迹点、全字不早于新起点、清掉完全显示结束",
          n == {"enter": 1, "exit": 1, "start": 0, "stop": 0, "corner": 0} and ev["t_start"] == k["enter"][0] and ev["t_end"] == k["exit"][0]
          and ev["t_full_how"] == {"first": "track", "full": "agree"} and ev["t_end_how"] == "track" and ev["t_full_end"] is None
          and ev["t_full"] == ev["t_start"] and ev["boxes"][0][0] == ev["t_start"] and ev["boxes"][-1][0] == ev["t_end"]
          and all(a[0] < b[0] for a, b in zip(ev["boxes"], ev["boxes"][1:])), ev)

    # 竖着走、贴上下边（滚动的片尾字幕）：截短的点换成整行高的虚框；首 / 末读露出整句的，按离画面边的路程外推
    from flowocr.analyze import edgeclip as ec
    H = 1080

    def vrun(y0, v, n, h=32, t0=10 * F, x=(100, 700)):
        """整行高 h、每个采样间隔竖着挪 v；读数框是画面里看得见的那段（露出不到 6 px 的读不到）。"""
        times, full, vis = [], [], []
        for i in range(n):
            y = y0 + i * v
            a, b = max(0, y), min(H, y + h)
            if b - a < 6:
                continue
            times.append(t0 + i * F)
            full.append([x[0], y, x[1], y + h])
            vis.append([x[0], a, x[1], b])
        return bt.Run(box=list(vis[-1]), text="Executive Producer", t_start=times[0], t_end=times[-1] + F,
                      n_obs=len(times), conf=.9, texts=["Executive Producer"] * len(times), reused=[False] * len(times),
                      moving=True, confs=[.9] * len(times), boxes=[(t, list(b)) for t, b in zip(times, vis)],
                      times=times, oboxes=[tuple(b) for b in vis])

    r = vrun(1068, -78, 15)                                # 首读露出 12 px（贴底）、末读 [.., 0, .., 8]（贴顶）
    nv = ec.virtualize([r], W, H)
    check("上下边截断：贴底的首点保留上沿、贴顶的末点保留下沿，高换成整行高；中间的点不动",
          nv == 2 and r.boxes[0][1] == [100, 1068, 700, 1100] and r.boxes[-1][1] == [100, -24, 700, 8]
          and r.boxes[1][1] == [100, 990, 700, 1022], (nv, r.boxes[0], r.boxes[-1]))
    k = kf.run_keyframes(r, W, H, F)
    check("上下边截断换成虚框后：进屏 = 首读 − 露出高 ÷ 速度、出屏 = 末读 + 露出高 ÷ 速度",
          k is not None and abs(k["enter"][0] - (r.times[0] - 12 / 78 * F)) <= 1
          and abs(k["exit"][0] - (r.times[-1] + 8 / 78 * F)) <= 1, k)
    r = vrun(1030, -77, 14)                                # 首读整行露出、上沿离底 50 px；末读 [.., 29, .., 61] 整行露出
    k = kf.run_keyframes(r, W, H, F)
    check("首 / 末读露出整句、离画面边不到一个间隔的路：按画面边外推（进屏 = 首读 − 50/77 间隔、出屏 = 末读 + 61/77 间隔）",
          k is not None and abs(k["enter"][0] - (r.times[0] - 50 / 77 * F)) <= 1
          and abs(k["exit"][0] - (r.times[-1] + 61 / 77 * F)) <= 1 and abs(k["exit"][1][3]) <= 1, k)
    r = vrun(900, -77, 10)                                 # 首读上沿离底 180 px > 一个间隔 77 px；末读下沿 239 px
    check("整句露出、离画面边超过一个间隔的路（在屏里冒出来、消失）：不外推", kf.run_keyframes(r, W, H, F) is None)
    def mk(bxs):
        ts = [10 * F + i * F for i in range(len(bxs))]
        return bt.Run(box=list(bxs[-1]), text="なつかしい", t_start=ts[0], t_end=ts[-1] + F, n_obs=len(ts), conf=.9,
                      texts=["なつかしい"] * len(ts), reused=[False] * len(ts), moving=True, confs=[.9] * len(ts),
                      boxes=[(t, list(b)) for t, b in zip(ts, bxs)], times=ts, oboxes=[tuple(b) for b in bxs])

    r = mk([[1790 - 150 * j, 8 + 60 * j, 1910 - 150 * j, 40 + 60 * j] for j in range(4, -1, -1)])     # 往右上斜着走
    k = kf.run_keyframes(r, W, H, F)
    check("斜着走（往右上）、末读整句露出：横竖各算离画面边的时刻、取先到的——下沿离顶边 40 px（2/3 间隔）先于后沿离右边 130 px（13/15 间隔）",
          k is not None and k["exit"] is not None and abs(k["exit"][0] - (r.times[-1] + 40 / 60 * F)) <= 1
          and k["enter"] is None, k)
    r = mk([[500, 189, 720, 221], [500, 112, 720, 144], [500, 35, 600, 67]])     # 往上滚，末读少读了右边一截
    k = kf.run_keyframes(r, W, H, F)
    check("整句露出、末读比邻点窄（读少了一截）：横向两条边挪得不一样不算平移，出屏按竖向推（67/77 间隔），外推框整体平移、宽高不变",
          k is not None and k["exit"] is not None and abs(k["exit"][0] - (r.times[-1] + 67 / 77 * F)) <= 1
          and k["exit"][1] == [500.0, -32.0, 600.0, 0.0], k)
    r = mk([[100, 65, 700, 97], [100, 25, 700, 57], [100, 0, 700, 17]])          # 往上走 40 px / 间隔，末读被顶边截掉 15 px（不到半个字高，不换虚框）
    k = kf.run_keyframes(r, W, H, F)
    check("上沿贴边截掉不到半个字高、算整句露出：速度按没贴边的下沿量（40 px / 间隔，不是上沿的 25），出屏 = 末读 + 17/40 间隔",
          k is not None and k["exit"] is not None and abs(k["exit"][0] - (r.times[-1] + 17 / 40 * F)) <= 1, k)
    r = mk([[1094, 185, 1516, 232], [1098, 111, 1516, 153], [1096, 32, 1518, 79]])   # 片尾字幕（fx-real L062）：两条边均速 76.5，离顶边 79
    k = kf.run_keyframes(r, W, H, F)
    check("出屏推出来 1.03 个间隔、下一个采样点上只剩 2.5 px 露着（读不出）：不丢，夹到一个间隔，框整体上移 76.5",
          k is not None and k["exit"] == (r.times[-1] + F, [1096.0, -44.5, 1518.0, 2.5]), k)
    r = mk([[396, 985, 1500, 1028], [398, 911, 1500, 951], [398, 834, 1502, 874]])   # 片尾字幕进屏（fx-real L074）：离底边 95、每间隔上移 75.5
    k = kf.run_keyframes(r, W, H, F)
    check("进屏推出来 1.26 个间隔（超出不到 CLAMP）、上一个采样点上只露 19.5 px（字高 43，读不出）：夹到一个间隔，框整体下移 75.5",
          k is not None and k["enter"] == (r.times[0] - F, [396.0, 1060.5, 1500.0, 1103.5]), k)
    r = mk([[140, 18, 1776, 46], [136, 93, 1780, 127], [132, 161, 1784, 208]][::-1])  # 第三个点的框读高了 19 px（fx-real L007）
    k = kf.run_keyframes(r, W, H, F)
    check("核对匀速的第三个点两条边挪得不一样（框读歪）：取均值、交给 AGREE 门，不否掉出屏（46/78 间隔）",
          k is not None and k["exit"] is not None and abs(k["exit"][0] - (r.times[-1] + 46 / 78 * F)) <= 1, k)
    ex = lambda bxs, text=None: (lambda r: (kf.run_keyframes(r, W, H, F) or {}).get("exit"))(
        mk(bxs) if text is None else bt.Run(**{**mk(bxs).__dict__, "text": text, "texts": [text] * len(bxs)}))
    def clipped(vb, text="なつかしい"):
        """轨迹点是整行虚框（`virtualize` 写的），读数框是虚框裁进画面的那一截。"""
        r = mk(vb)
        r.oboxes = [(b[0], max(b[1], 0), b[2], min(b[3], H)) for b in vb]
        r.box, r.text, r.texts = list(r.oboxes[-1]), text, [text] * len(vb)
        return r
    slow = {"截着、每间隔上移 4 px（不到 STILL 个字高）、末读露出 2 px（半个间隔就走完）":
            clipped([[100, y, 700, y + 32] for y in range(62, -31, -4)]),
            "截着、每间隔上移 8 px、末读露出 15 px（要 1.9 个间隔，超出过 CLAMP）": clipped([[100, y, 700, y + 32] for y in range(39, -18, -8)]),
            "整句露出、每间隔左移 12 px、离左边 29 px（要 2.4 个间隔）": mk([[25, 500, 53, 540], [13, 500, 41, 540], [1, 500, 29, 540]])}
    exr = lambda r: (kf.run_keyframes(r, W, H, F) or {}).get("exit")
    check("慢的不推：截着的也要每间隔挪过 STILL 个字高；超出一个间隔的时长不到 CLAMP（0.5）、那个采样点上露出不到半个字高，两条都满足才夹（AGY 审第 2 轮）",
          all(exr(r) is None for r in slow.values()), {k: exr(r) for k, r in slow.items()})
    r = clipped([[100, 20, 700, 52], [100, -20, 700, 12]])        # 两个点：整行读到一次，末读被顶边截到 12 px
    check("整行高取没贴上下边的读数（edgeclip.full_height = 32），不取全部读数框高的中位（22，会把截到 12 px 的末读当成整句露出）：按截着的推，出屏 = 末读 + 12/40 间隔",
          (exr(r) or [0])[0] == r.times[-1] + round(12 / 40 * F), exr(r))
    from flowocr.analyze import edgeclip as ec2
    def vcol(text):                                              # 往上走的竖条，末读被顶边截到 150 px；轨迹点还没换虚框
        r = clipped([[1600, y, 1626, y + 400] for y in (300, 200, 100, 0, -250)], text)
        r.boxes = [(t, list(b)) for t, b in zip(r.times, r.oboxes)]
        return r
    rv, rh = vcol("縦書きの説明文です"), vcol("12345")
    nv, nh = ec2.virtualize([rv], W, H), ec2.virtualize([rh], W, H)
    check("virtualize 不动竖排的列（贴边容差、整行高都按横排定）；同样的框配读数像横排的字照换（对照）",
          nv == 0 and rv.boxes[-1][1] == [1600, 0, 1626, 150] and nh >= 1, (nv, nh, rv.boxes[-1], rh.boxes[-1]))
    rp = mk([[30, 100, 56, 500], [20, 100, 46, 500]])
    rp.text, rp.box = "縦書きの説明文です", [20, 100, 46, 500]
    check("predict_box：竖排的列贴边容差按列宽（13 px）——离左边 20 px 的列不算贴边、左沿跟着挪；按列长（200 px）会把左沿钉住",
          bt.predict_box(rp, rp.times[-1] + F, (-10 / F, 0.0), W, H)[0] == 10, bt.predict_box(rp, rp.times[-1] + F, (-10 / F, 0.0), W, H))
    diag = [[1450, 120, 1550, 160], [1615, 110, 1715, 150], [1780, 20, 1880, 60]]     # 往右上斜着走，末一步竖向快了 9 倍
    even = [[1450, 200, 1550, 240], [1615, 110, 1715, 150], [1780, 20, 1880, 60]]     # 对照：竖向匀速
    check("核对匀速的第三个点只在胜出的那一维（竖向）上算：竖向变速被 AGREE 否掉，不会换到横向那一维蒙混过去（竖向匀速的照推，60/90 间隔）",
          ex(diag) is None and ex(even) is not None and abs(ex(even)[0] - (12 * F + 60 / 90 * F)) <= 1, (ex(diag), ex(even)))
    e = ex([[10, 180, 500, 220], [10, 100, 500, 140], [10, 20, 400, 60]])          # 左对齐往上滚，末读少读右边 100 px
    e2 = ex([[10, 190, 180, 230], [10, 110, 180, 150], [10, 30, 80, 70]])           # 短行，末读读窄
    check("靠左边的纵滚末读读窄：非主方向不认单边，横向不动（框 [10, 400]），出屏按竖向 60/80 间隔；短行也不由横向抢先（70/80）",
          e is not None and e[1] == [10.0, -40.0, 400.0, 0.0] and e[0] == 10 * F + 2 * F + round(0.75 * F)
          and e2 is not None and e2[0] == 12 * F + round(70 / 80 * F), (e, e2))
    jump = [[896, 804, 1016, 844], [1554, 286, 1674, 326]]                          # 两个点、一步跳 16 个字高（gi1 连错的两块 UI 那种）
    check("整句露出的只有两个轨迹点不推进出屏（核不了匀速，验收 S1）",
          (kf.run_keyframes(mk(jump), W, H, F) or {}).get("enter") is None and ex(jump) is None)
    col = [[1630, 250, 1656, 550], [1730, 250, 1756, 550], [1830, 250, 1856, 550]]   # 竖条框每间隔右移 100 px
    check("竖排的列不推进出屏（字高、整句长、贴边容差都是按横排定的，同 edgeclip.virtualize）；同样的框配读数像横排的字照推（对照）",
          exr(clipped(col, "縦書きの説明文です")) is None and exr(clipped(col, "12345")) is not None)
    r = run(1760, -186, 3, T=T[:3])                        # 横着走的短字：首读 [1760, 1880] 整句露出，末读右沿 1508
    k = kf.run_keyframes(r, W, H, F)
    check("横着走同理：首读整句露出、前沿（左沿）离画面右边 160 px，进屏 = 首读 − 160/186 间隔；末读后沿离左边远，出屏不外推",
          k is not None and abs(k["enter"][0] - (r.times[0] - 160 / 186 * F)) <= 1 and k["exit"] is None, k)



def t_trackkf_inner() -> None:
    """`--track-keyframes` 的起动 / 停下 / 拐弯：停着的点和相邻在动段的直线求交、拐弯两侧直线求交，插成轨迹点。
    首 / 末点只靠外推认停着的要更多证据；缓动、变速、在动的点不够、贴边截短、几乎掉头、两侧太短、直线对不上的都不插。"""
    print("trackkf 起动 / 停下 / 拐弯")
    import types
    from flowocr.analyze import trackkf as kf
    F, w, h = 500_000, 400, 40

    def box(x, y):
        return [round(x, 1), round(y, 1), round(x + w, 1), round(y + h, 1)]

    def seq(pts):
        """[(秒, x, y)…]（框左上角）直接当轨迹点。"""
        b = [(round(t * 1e6), box(x, y)) for t, x, y in pts]
        return types.SimpleNamespace(moving=True, boxes=b, box=b[-1][1], text="なつかしい", oboxes=[],
                                     clip_start=None, clip_end=None)

    def run(knots, t0, t1, edit=None):
        """折线轨迹 knots = [(秒, x, y)…]（段内匀速、两头之外停着），从 t0 到 t1 每个采样间隔读一次；
        停着的一串只留头尾两个点（同建轨）。`edit` 就地改 [(秒, x, y)…]。"""
        def at(t):
            if t <= knots[0][0]:
                return knots[0][1:]
            for (ta, xa, ya), (tb, xb, yb) in zip(knots, knots[1:]):
                if t <= tb:
                    f = (t - ta) / (tb - ta)
                    return xa + (xb - xa) * f, ya + (yb - ya) * f
            return knots[-1][1:]
        pts = [(t0 + i * .5, *at(t0 + i * .5)) for i in range(round((t1 - t0) / .5) + 1)]
        if edit:
            edit(pts)
        keep = [p for j, p in enumerate(pts) if not (0 < j < len(pts) - 1 and pts[j - 1][1:] == p[1:] == pts[j + 1][1:])]
        return seq(keep)

    def got(r, kind=None):
        k = kf.run_keyframes(r, 1920, 1080, F)
        return [p for p in (k["inner"] if k else []) if kind is None or p[4] == kind]

    def at_time(p, t, x, y):
        p[[round(q[0] * 2) for q in p].index(round(t * 2))] = (t, x, y)

    walk = [(10.3, 1000, 500), (11.8, 400, 500)]            # 10.3 s 起动、每秒 400 px 往左、11.8 s 停下
    ins = got(run(walk, 9.0, 13.0))
    check("走走停停：起动、停下各插一个点，时刻对到 ≤1 ms，框是停着的那个、插在那根弦里",
          [p[4] for p in ins] == ["start", "stop"] and abs(ins[0][2] - 10_300_000) <= 1000 and abs(ins[1][2] - 11_800_000) <= 1000
          and ins[0][3][0] == 1000 and ins[1][3][0] == 400 and ins[0][:2] == [10_000_000, 10_500_000], ins)
    rv = run(walk, 9.0, 13.0)
    rv.box, rv.text = [400, 500, 426, 900], "縦書きの説明文です"          # 竖排的列：只不推进出屏，起动 / 停下照算
    check("竖排的列照插起动、停下（只跳过进出屏外推）", [p[4] for p in got(rv)] == ["start", "stop"], got(rv))
    ins = got(run(walk, 10.0, 13.0))
    check("首点就是停着的那次读数（没有停着的邻点）：外推离它够远、第三点对得上，照样插起动",
          [p[4] for p in ins][:1] == ["start"] and abs(ins[0][2] - 10_300_000) <= 1000, ins)
    uni = [(9.0, 1600, 500), (13.0, 0, 500)]                 # 一直每秒 400 px 往左
    check("匀速穿过首点（一直在动）：不插", got(run(uni, 10.0, 12.5)) == [])
    ins = got(run(uni, 10.0, 12.5, edit=lambda p: at_time(p, 10.0, p[0][1] - 12, 500)))
    check("首点比匀速的位置往前多了 0.3 个字高（抖动）：不当成首点停着", ins == [], ins)
    ins = got(run(uni, 10.0, 12.5, edit=lambda p: at_time(p, 12.5, p[-1][1] + 75, 500)))
    r = run(uni, 10.0, 12.5)
    r.boxes[-1] = (r.boxes[-1][0], [r.boxes[-1][1][0] + 150] + r.boxes[-1][1][1:])
    check("末点的框比邻点窄（贴着可视范围的边截短了、中心挪了 75 px）：不当成停下；同样挪了但没变窄的当停下",
          got(r) == [] and [p[4] for p in ins] == ["stop"], (got(r), ins))
    ins = got(run([(9.0, 1520, 500), (10.3, 1260, 500), (12.0, 580, 500)], 9.5, 12.0))
    check("变速（200 → 400 px/s，没停过）：不插起动、停下", ins == [], ins)
    ins = got(run([(10.3, 1000, 500), (10.8, 940, 500), (11.3, 760, 500), (11.8, 400, 500), (13.0, 0, 500)], 9.0, 12.0))
    check("缓动起步（头两段速度差得多）：不插起动", all(p[4] != "start" for p in ins), ins)
    ins = got(run([(10.3, 1000, 500), (11.1, 680, 500)], 9.0, 12.5))
    check("起动后只在动两个点就停下（第三段里已经停了）：不插起动、停下", ins == [], ins)
    ins = got(run([(10.3, 1000, 500), (10.8, 800, 500)], 9.0, 12.5))
    check("中间只有一个在动的点：不插", ins == [], ins)
    ins = got(run([(10.3, 1000, 500), (10.45, 940, 500)], 9.0, 12.5))
    check("起动后不到一个采样间隔就停下（之后一直停着）：不插", ins == [], ins)
    ins = got(run([(10.3, 1000, 500), (10.45, 940, 500), (11.3, 940, 500), (12.8, 340, 500)], 9.0, 13.5), "start")
    check("先挪一小步（不到一个间隔）停一下再走：小步不插，再起动的那次照插",
          len(ins) == 1 and abs(ins[0][2] - 11_300_000) <= 1000, ins)
    ins = got(run([(10.3, 1000, 400), (10.45, 1000, 460), (11.95, 400, 460)], 9.0, 13.0), "start")
    check("起步那根弦里先往下走了一截再往左（停着的点不在后面那段直线上）：不插起动", ins == [], ins)
    ins = got(run([(10.3, 1200, 300), (11.3, 800, 300), (12.8, 800, 900)], 9.0, 13.5), "start")
    check("起动后第三段就拐了弯：不插起动", ins == [], ins)
    ins = got(run([(9.75, 1000, 500), (12.5, -100, 500)], 9.0, 12.0, edit=lambda p: at_time(p, 10.0, 1000, 500)), "start")
    check("弦里走得比后面一个采样间隔还远（推出来的起动早于停着的那次读数）：不插", ins == [], ins)
    ins = got(run([(10.3, 1600, 500), (13.3, 400, 500)], 9.0, 14.0, edit=lambda p: [p.pop(3), p.pop(3)]), "start")
    check("停着之后隔了两次没读到才读到在动的：外推超过一个采样间隔，不插", ins == [], ins)
    poly = [(10.3, 1200, 300), (12.2, 440, 300), (13.9, 440, 980)]   # 12.2 s 往左转往下，各 400 px/s
    ins = got(run(poly, 9.5, 14.5))
    co = [p for p in ins if p[4] == "corner"]
    check("折线：拐点插一个点，时刻 ≤1 ms、框落在拐点上；挨着的两根弦不插",
          len(co) == 1 and abs(co[0][2] - 12_200_000) <= 1000 and abs(co[0][3][0] - 440) <= 1 and abs(co[0][3][1] - 300) <= 1
          and co[0][:2] == [12_000_000, 12_500_000], ins)
    ins = got(run(poly, 9.5, 14.5, edit=lambda p: at_time(p, 12.0, 520 + 2, 300 + 5)), "corner")
    check("拐点前那个点抖了几个像素：照样只在拐点那根弦里插一个（挨着的弦两头都在直线上，不插）",
          len(ins) == 1 and ins[0][:2] == [12_000_000, 12_500_000], ins)
    ins = got(run([(10.3, 1200, 300), (12.2, 440, 300), (14.1, 1200, 330)], 9.5, 14.5), "corner")
    check("几乎掉头（方向差过 150°）：不当拐弯", ins == [], ins)
    ins = got(run([(10.3, 1200, 300), (12.2, 1177, 300), (13.9, 1177, 320)], 9.5, 14.5), "corner")
    check("拐弯两侧每段走不到一个字高：不当拐弯", ins == [], ins)

    def shift_b(p):                                         # 拐弯之后那段（12.5 s、13.0 s）整体往右挪 60 px：和前一段的直线碰不上
        for t in (12.5, 13.0):
            q = next(q for q in p if q[0] == t)
            at_time(p, t, q[1] + 60, q[2])
    ins = got(run(poly, 9.5, 14.5, edit=shift_b), "corner")
    check("拐点两侧的直线在弦里碰不上（相距过半个字高）：不当拐弯", ins == [], ins)
    ins = got(seq([(10.0, 1400, 300), (10.5, 1200, 300), (11.0, 1000, 300), (11.5, 1040, 540), (12.0, 1040, 740), (12.5, 1040, 940)]))
    check("两条直线在弦外才碰上（轨迹点自相矛盾）：不当拐弯", ins == [], ins)
    r = run(walk, 9.0, 13.0)
    k = kf.run_keyframes(r, 1920, 1080, F)
    ev = {"id": 1, "t_start": 9_000_000, "t_end": 13_000_000, "boxes": [list(p) for p in r.boxes]}
    gone = {"id": 2, "t_start": 9_000_000, "t_end": 13_000_000, "boxes": [list(p) for p in r.boxes if p[0] != 10_500_000]}
    n = kf.apply({"events": [ev, gone]}, {1: k, 2: k})
    check("写回：插在弦的两点之间、时刻严格递增、起止不动；弦不在了（那个点没了）就不插",
          n["start"] == 1 and n["stop"] == 2 and len(ev["boxes"]) == len(r.boxes) + 2 and ev["t_start"] == 9_000_000
          and all(a[0] < b[0] for a, b in zip(ev["boxes"], ev["boxes"][1:])) and len(gone["boxes"]) == len(r.boxes), (n, ev, gone))



def t_motion_gates() -> None:
    """两道运动闸门（text-motion 计划第 2/3 步）：**默认都不生效**。

    第 2 步的机制要说清：**不是把在动的区域从缝合里删掉**（那会丢 run），
    只是把它排到最后再去找槽位——65% 那次事故的机制是"排序键把最坏的样本
    排在最前面当种子"，改的是顺序，不是成员规则。
    """
    print("运动闸门")
    from flowocr.analyze import build_tracks as bt

    def R(y, moving=False, scrolling=False, n=1):
        r = bt.Run([0, y, 100, y + 20], "x", 0, 1_000_000, n, .9, ["x"])
        r.moving, r.scrolling = moving, scrolling
        return r

    runs = [R(0), R(20, moving=True), R(40, scrolling=True), R(60)]
    check("moving_share 两个原语都算", bt.moving_share(runs, [0, 1, 2, 3]) == 0.5)
    check("空集合不除零", bt.moving_share(runs, []) == 0.0)
    check("只看给的那几条", bt.moving_share(runs, [1]) == 1.0)

    # 第 2 步：种子顺序。滚动的大区域 run 最多，默认必然第一个当种子。
    scroll = [R(y, moving=True) for y in range(0, 400, 20)]          # 20 条，跨度大
    still = [R(800), R(820)]                                        # 2 条，底部窄带
    all_runs = scroll + still
    wr = [{"win": 0, "tracks": [], "runs": list(range(len(scroll)))},
          {"win": 1, "tracks": [], "runs": [len(scroll), len(scroll) + 1]}]
    order_default = bt.stitch_slots(all_runs, wr, 1000, 1000)
    check("默认（闸门关）时 run 多的先当种子", len(order_default) >= 1)
    slots_gate = bt.stitch_slots(all_runs, wr, 1000, 1000, move_seed_last=0.5)
    seeded_first = slots_gate[0][0] if slots_gate else None
    check("**开闸门后，第一个种子不是那个在动的区域**", seeded_first == 1,
          f"第一个槽位的种子是窗区域 {seeded_first}")
    check("在动的区域没被丢掉，仍在某个槽位里",
          any(0 in sl for sl in slots_gate), slots_gate)
    # **默认路径必须逐字不动**：这是改默认路径的旋钮，关着的时候要和没有它一样。
    check("闸门关（0）时和不传这个参数完全一样",
          bt.stitch_slots(all_runs, wr, 1000, 1000, move_seed_last=0.0) == order_default)

    # 第 3 步：主轨接受判据
    def rep(score, moving):
        return [(0, "subtitle", {"primary_score": score, "moving_share": moving})]

    # 绊线：owner 09-11 翻成默认、同日从 0.5 改到 0.3（星铁 / 绝区零整场主轨被阅读面板 / 弹幕抢走；
    # 0.5 离面板的 0.536 只差 0.036），CLI 的 default 就取它
    check("**默认 0.3：在动的区域（阅读面板那种 0.536）不当主轨**，CLI 默认取同一个常数",
          bt.MAIN_MOVE_MAX == 0.3 and bt.pick_main(rep(5.0, 0.536))[0] is None
          and bt.pick_main(rep(5.0, 0.048))[0] is not None
          and "default=MAIN_MOVE_MAX" in (ROOT / "src/flowocr/analyze/build_tracks.py").read_text(encoding="utf-8"))
    check("1.0 = 不拦（在动的照样能当主轨）",
          bt.pick_main(rep(5.0, 0.9), 0.0, 1.0)[0] is not None)
    # **边界**：`moving_share` 本身能取到 1.0（整块都在动），关闸也是 1.0——
    # 写成 `share < move_max` 时这条在关着的时候也被排除了：关掉的旋钮改了行为。
    check("**moving_share=1.0 时，闸门关（1.0）仍然保留候选**",
          bt.pick_main(rep(5.0, 1.0), 0.0, 1.0)[0] is not None)
    check("**开了阈值就不接受在动的区域**",
          bt.pick_main(rep(5.0, 0.9), 0.0, 0.5)[0] is None)
    check("不动的区域不受影响",
          bt.pick_main(rep(5.0, 0.1), 0.0, 0.5)[0] is not None)
    check("没有 moving_share 字段的旧调用当 0 处理",
          bt.pick_main([(0, "subtitle", {"primary_score": 5.0})], 0.0, 0.5)[0] is not None)


def t_cluster_ruler() -> None:
    """聚类的尺和 `--cluster learned` 那条路（2026-09-21，cluster-ruler 计划）。"""
    print("\n[聚类的尺 / learned 聚类]")
    from flowocr.analyze import build_tracks as bt
    from flowocr.analyze import cluster_layers as CL
    from flowocr.analyze import pair_features as PF
    from flowocr.analyze import slot_learned as SL
    from flowocr.analyze import slot_lines
    from flowocr.analyze import slot_pairs as SP
    src = "\n".join(Path(bt.__file__).read_text(encoding="utf-8").splitlines())
    cut = src.index("\n" + CL.LAYER_END)
    check("层缓存的键只 hash `slot_fits` 之前的代码——决定 run / 窗区域的函数必须都在它前面",
          all(src.index(f"\ndef {fn}(") < cut for fn in
              ("build_runs", "build_tracks", "build_regions", "cluster_windowed", "region_geom", "window_of")))
    a = CL._args("f5", [])
    check("层缓存键里的参数表都是 build_tracks 真有的参数", all(k in a for k in CL.LAYER_ARGS),
          [k for k in CL.LAYER_ARGS if k not in a])
    with tempfile.TemporaryDirectory() as td_:
        fake = Path(td_) / "o.jsonl"
        fake.write_text("{}\n", encoding="utf-8")
        k0 = CL.layer_key(fake, a)
        check("层缓存的键：换**缝合层**的参数不变（`--slot-geom` / `--cluster` / `--slot-reassign`），换**层**参数要变（`--iou`）",
              k0 == CL.layer_key(fake, CL._args("f5", ["--slot-geom", "pooled", "--no-slot-reassign", "--cluster", "learned"]))
              and k0 != CL.layer_key(fake, CL._args("f5", ["--iou", "0.5"])))
        check("`load()` 用的就是 `layer_key`（别再出现『函数改了、真正的键没改』）",
              "key = layer_key(obs, a)" in Path(CL.__file__).read_text(encoding="utf-8"))
        check("层缓存的键认在动的字的开关（翻 `--link-*` / `--track-keyframes` 要重建 run）",
              all(k0 != CL.layer_key(fake, CL._args("f5", [f])) for f in
                  ("--no-link-predict", "--no-link-marquee", "--no-link-edge", "--no-track-keyframes")))
    check("run 的参数表（`make_runs` 读的）都在层缓存的键里、都是 build_tracks 真有的参数",
          set(bt.RUN_ARGS) <= set(CL.LAYER_ARGS) and all(k in a for k in bt.RUN_ARGS))
    check("层缓存的键 hash 了 `make_runs` 在 build_tracks 之外调的模块（横滚拼接、出入屏截断）",
          {m.__name__ for m in CL.RUN_MODULES} >= {"flowocr.analyze.marquee", "flowocr.analyze.edgeclip"})
    rt = Path(CL.__file__).read_text(encoding="utf-8") + Path(bt.__file__).read_text(encoding="utf-8")
    check("run 只由 `make_runs` 建：聚类的尺和管线都不直接调 `build_runs`（不然翻默认后尺上的 run 静默地是旧建轨）",
          "bt.make_runs(" in rt and "runs = make_runs(obs," in rt
          and "bt.build_runs(" not in Path(CL.__file__).read_text(encoding="utf-8"))
    from types import SimpleNamespace as _NS
    mv = _NS(moving=True, box=[0, 300, 10, 310], boxes=[(0, [0, 500, 10, 510]), (1_000_000, [0, 400, 10, 410]), (3_000_000, [0, 300, 10, 310])])
    check("摆帧画框：动过的 run 取 t 时刻轨迹上的框（`r.box` 是最后的位置，滚动面板上会画到别的行上，cluster-ruler §6.5）；没动过的照旧",
          SP.box_at(mv, 2_000_000) == [0, 400, 10, 410] and SP.box_at(mv, 0) == [0, 500, 10, 510]
          and SP.box_at(_NS(moving=False, box=[1, 2, 3, 4], boxes=[(0, [9, 9, 9, 9])]), 5e6) == [1, 2, 3, 4])
    # —— Codex 审计（2026-09-21）要的两条契约 ——
    cached = {"tag": "x", "obs": "o.jsonl", "video": "v", "W": 1920, "H": 1080, "frame_us": 500000,
              "args": CL._args("f5", ["--slot-geom", "pooled", "--no-slot-reassign"]), "runs": [], "win_regions": []}
    got_kw = {}
    L2 = CL.from_cache(cached, a, key="")               # key="" -> stitch 不读写磁盘缓存
    real_stitch = bt.stitch_slots
    bt.stitch_slots = lambda runs, wr, W, H, **kw: got_kw.update(kw) or []
    try:
        CL.stitch(L2)
    finally:
        bt.stitch_slots = real_stitch
    check("同一份层缓存先后用不同缝合参数加载：**传给缝合器的是本次的参数**，不是建缓存那次的",
          (got_kw.get("geom_mode"), got_kw.get("reassign")) == ("median", True), got_kw)
    ka, kb, kc = [[0, 1, [0, 0, 9, 9], t] for t in "abc"]
    it_ok = {"a": {"key": ka}, "b": {"key": kb}, "label": "same", "stratum": "S2"}
    it_lost = {"a": {"key": ka}, "b": {"key": kc}, "label": "same", "stratum": "S2"}       # c 在臂 Y 里对不回
    it_gone = {"a": {"key": kc}, "b": {"key": kc}, "label": "same", "stratum": "S2"}       # 两端都对不回
    asg = {"X": {SP.item_key({"key": k}): 1 for k in (ka, kb, kc)},
           "Y": {SP.item_key({"key": k}): 1 for k in (ka, kb)}}
    check("标注两端全部 / 部分失联时不许进『预测正确』（`None == None` 不是同类）",
          SP.verdicts(asg, it_ok) == {"X": True, "Y": True} and SP.verdicts(asg, it_lost) is None
          and SP.verdicts({"Y": asg["Y"]}, it_gone) is None)
    r = SP.score_doc({"tag": "__fake__", "items": [it_ok, it_lost, it_gone]}, {}, cache={"__fake__": (asg, None)})
    # 缓存归调用方：同一片名、同名的额外臂换了实现，换一个 cache 就是新算的（模块级缓存时第二次读到第一次的分配，窗内聚类外审 2026-12-05）
    o_assign = SP.assign_doc
    calls = []
    SP.assign_doc = lambda tag, arms, extra=None, build_args=None: (calls.append(extra["X"]) or ({"X": extra["X"]}, None))
    try:
        doc1 = {"tag": "t", "items": [it_ok]}
        got = [SP.score_doc(doc1, {}, {"X": m}, cache={})["X"] for m in (asg["X"], {})]
        c1 = {}
        SP.score_doc(doc1, {}, {"X": asg["X"]}, cache=c1)
        SP.score_doc(doc1, {}, {"X": {}}, cache=c1)
    finally:
        SP.assign_doc = o_assign
    check("评分缓存归调用方：换一个 cache 就重算（同名额外臂换实现读到的是新的）；同一个 cache 里同一部片子只算一次",
          got[0][("S2", "same", "together")] == 1 and got[1][("S2", "lost")] == 1 and len(calls) == 3, (got, len(calls)))
    check("各臂的比较分母必须一致：一条臂对不回的样本，所有臂都记 lost",
          r["X"] == r["Y"] and r["X"][("S2", "lost")] == 2 and r["X"][("S2", "same", "together")] == 1, r)
    check("默认：`--slot-geom median`（owner 09-21）、`--cluster slots`（learned 是实验性的，不进默认）",
          (a["slot_geom"], a["cluster"]) == ("median", "slots"), (a["slot_geom"], a["cluster"]))
    check("尺的每条臂都把旋钮显式写出来（空字典 = 跟着默认漂，默认一翻两条臂就塌成一条）",
          all(v for v in SP.ARMS.values()) and SP.BASE in SP.ARMS, SP.ARMS)
    m = SL.load_model()
    check("随代码走的模型和当前特征表对得上（特征一改就要 `slot_learned.py --save` 重训）",
          m.names == SL.USED_NAMES and len(m.coef) == len(m.names) == len(m.mean) == len(m.scale))
    import numpy as np
    pr = m.predict_proba(np.zeros((2, len(m.names))))
    check("模型加载不依赖 sklearn、输出是概率", pr.shape == (2, 2) and abs(float(pr[0].sum()) - 1) < 1e-9)
    check("`slot_learned` 顶层不拖重模块进来（build_tracks --cluster learned 要 import 它）",
          not any(x in Path(SL.__file__).read_text(encoding="utf-8").split("def main()")[0]
                  for x in ("\nimport slot_pairs", "\nimport pair_model", "\nimport cluster_layers", "\nimport sklearn")))
    # 行位 -> 带：相邻行、同一种 x 锚才并；不同锚的不并（第一版"任一方的锚对得上就并"会一路串）
    sig = [{"tx": "xl", "y0": 860, "y1": 900, "h": 40, "xl": .22, "xc": .40, "xr": .60},
           {"tx": "xl", "y0": 908, "y1": 948, "h": 40, "xl": .22, "xc": .35, "xr": .50},
           {"tx": "xc", "y0": 956, "y1": 996, "h": 40, "xl": .22, "xc": .50, "xr": .80}]
    band = slot_lines.band_of(sig, column=False)
    check("带：同锚相邻行并、锚类型不同的不并", band[0] == band[1] != band[2], band)
    check("成对特征的顺序和 FEATURE_NAMES 一致（pair() 里有断言，这里核通道前缀）",
          {n.split(":")[0] for n in PF.FEATURE_NAMES} == set(PF.CHANNELS))


def t_bridge_runs() -> None:
    """事后续接（`build_tracks.plan_bridges` / `apply_bridges`，gap-bridge 计划）：同一行断了 1–2 个采样点又出现，
    空档里每个采样点都有字还在的证据才续；`build_runs` 只出方案，聚类之后才按同组应用。"""
    print("bridge_runs")
    from flowocr.analyze import build_tracks as bt
    from flowocr.artifacts import obsio
    F = 500_000
    box = [100, 900, 700, 940]
    full = "BlueAura was revived just now"
    row = lambda i, b, text, **kw: {"t_us": i * F, "box": b, "text": text, "conf": .95, **kw}  # noqa: E731
    head = [row(i, box, full) for i in range(3)]
    tail = [row(i, box, full) for i in range(4, 7)]
    texts = lambda rs: sorted((r.text, r.n_obs) for r in rs)  # noqa: E731

    def br(obs, *a, bridge=bt.BRIDGE_MAX, **kw):
        """建 run、按方案全部应用（不按分组挑）：等于聚类之后 A、B 都在同一组。"""
        plan: list = []
        rs = bt.build_runs(obs, *a, bridge=bridge, bridge_plan=plan, **kw)
        return bt.apply_bridges(rs, plan, a[1])
    # 1. 空档里什么都没有：不续（可能真消失了又出现）
    gap = br(head + tail, F, .35, .55, 1)
    check("空档里没有证据：照旧两条 run", len(gap) == 2, texts(gap))
    # 2. 残片：框落在旧框里、文字是整行的一段（≥ 3 个内容字）——续成一条，残片的 run 删掉
    frag = [row(3, [100, 900, 300, 940], "BlueAura was")]      # IoU 0.33：过不了普通匹配的几何门
    one = br(head + frag + tail, F, .35, .55, 1)
    off = br(head + frag + tail, F, .35, .55, 1, bridge=0)
    check("残片当证据：续成一条、6 票、首尾覆盖整段，残片那条删掉",
          len(one) == 1 and one[0].n_obs == 6 and one[0].t_start == 0 and one[0].t_end == 7 * F, texts(one))
    pf = br(head + [row(3, box, full, probe=True), row(3, [560, 900, 700, 940], "just now")] + tail, F, .35, .55, 1)
    check("补读已作证、同一刻还有一截窄残片（和旧框 IoU 不到 --reuse-link-iou，阶段 1 照样补读）：残片 run 照样删",
          len(pf) == 1 and pf[0].n_obs == 6, texts(pf))
    check("对照臂（--bridge 0）照旧两条：残片那一刻断开，整行回来按打字机生长接到残片上（空档 0 个采样点的形状）",
          len(off) == 2 and min(r.t_start for r in off) == 0 and max(r.t_start for r in off) == 3 * F, texts(off))
    fade = br(head + frag + [row(4, [100, 900, 220, 940], "BlueAura")], F, .35, .55, 1)
    check("紧接着的只剩残片（淡出、被挡）：不续", len(fade) == 2, texts(fade))
    # 3. 合并块：盖住旧框、文字含整行（和下一行并成了一块）；合并块那条 run 不删
    merged = [row(3, [100, 860, 700, 1000], "Chad: Yes " + full)]   # 三行并成一块：IoU 0.29
    got = br(head + merged + tail, F, .35, .55, 1)
    check("合并块当证据：续成一条，合并块的 run 留着", len(got) == 2 and max(r.n_obs for r in got) == 6, texts(got))
    # 4. 补读行（阶段 1 的 probe）：自己不建 run，只当证据；读成别的字不算
    probe = [row(3, box, full, probe=True)]
    got = br(head + probe + tail, F, .35, .55, 1)
    check("补读行当证据：续成一条，补读行不进 run 的票", len(got) == 1 and got[0].n_obs == 6, texts(got))
    bad = br(head + [row(3, box, "Ammo pack 40%", probe=True)] + tail, F, .35, .55, 1)
    check("补读读出别的字：不续，补读行也不建 run", len(bad) == 2, texts(bad))
    # 5. 空档两个采样点要每个都有证据
    two = [row(i, box, full) for i in range(3)] + [row(3, box, full, probe=True)] + [row(i, box, full) for i in range(5, 8)]
    check("空档 2 个采样点、只有 1 个有证据：不续", len(br(two, F, .35, .55, 1)) == 2)
    # 6. 同框误读：并进旧行当票，不当成品文字。读得够花（text_sim < --sim、过不了普通匹配）、大半字还在才走到这条路
    med = lambda i, t: row(i, [100, 900, 260, 940], t)  # noqa: E731
    mis = [med(i, "MEDIPACK") for i in range(3)] + [med(3, "TPACK8B")] + [med(i, "MEDIPACK") for i in range(4, 7)]
    got = br(mis, F, .35, .55, 1)
    check("同框误读（纯文字行读花、带个读成数字的 8）：续成一条、误读并进票（7 票）、成品文字是多数那版；对照臂三条",
          len(got) == 1 and got[0].n_obs == 7 and got[0].text == "MEDIPACK"
          and len(br(mis, F, .35, .55, 1, bridge=0)) == 3, texts(got))
    # 7. 1–2 字的旧行：残片 / 误读 / 补读都不算（HUD 上的数常是真变了；图标误读续长了会过默认叠加的时长门）
    short = [row(i, [10, 10, 40, 30], "94") for i in range(3)] + [row(3, [10, 10, 40, 30], "82")] + \
            [row(i, [10, 10, 40, 30], "94") for i in range(4, 7)]
    check("1–2 字的旧行不拿误读当证据", len(br(short, F, .35, .55, 1)) == 3)
    icon = [row(i, [10, 10, 40, 30], "X") for i in (0, 1, 2, 4, 5, 6)] + [row(3, [10, 10, 40, 30], "X", probe=True)]
    check("1–2 字的旧行连补读也不认（图标误读续长了会过默认叠加的时长门）", len(br(icon, F, .35, .55, 1)) == 2)
    nxt = head + [row(3, [100, 900, 300, 940], "BlueAura was")] + \
        [row(i, [100, 900, 780, 940], "BlueAura was revived just now, again") for i in range(4, 7)]
    check("紧接着的下一句以上一句开头：不是同一行回来，不续", len(br(nxt, F, .35, .55, 1)) == 2)
    swap = head + [row(3, box, "Ammo pack collected")] + tail
    check("同一位置真换了一句又换回来：那句不算误读、不被吞掉（照旧三条）", len(br(swap, F, .35, .55, 1)) == 3,
          texts(br(swap, F, .35, .55, 1)))

    key = "Main Objective: Find the key"     # 对 Objective complete：text_sim 0.52（过不了普通匹配）、char_share 0.65（过比例门）
    obj = lambda c: ([row(i, box, key) for i in range(3)]  # noqa: E731
                     + [row(3, box, "Objective complete", conf=c)] + [row(i, box, key) for i in range(4, 7)])
    check("同一位置换成共用大半字的另一句、读得有把握（置信度 0.97、多出连续新字 complete）：不当误读，照旧三条",
          len(br(obj(.97), F, .35, .55, 1)) == 3, texts(br(obj(.97), F, .35, .55, 1)))
    check("同一读数没把握（置信度 0.6）：照旧当误读续成一条（读错的样子）",
          len(br(obj(.6), F, .35, .55, 1)) == 1, texts(br(obj(.6), F, .35, .55, 1)))
    check("new_span：零散读错只算最长那段（TPACK8B 对 MEDIPACK 是 2）、读半截不算（[T]）、换了一个词算整段，"
          "碰巧对上的单个字母不算对上（failed 对 Find the key 是 6）",
          bt.new_span("TPACK8B", "MEDIPACK") == 2 and bt.new_span("[T]", "[Return] to Type, [Tab] for Map") == 0
          and bt.new_span("Objective failed", key) == 6, bt.new_span("Objective failed", key))

    hud = [row(i, box, "60/180") for i in range(3)] + [row(3, box, "48/188")] + \
          [row(i, box, "39/180") for i in range(4, 7)]
    check("同一位置的数变了（字大半相同、数字串不同）：不当误读", len(br(hud, F, .35, .55, 1)) == 3,
          texts(br(hud, F, .35, .55, 1)))
    # 在动的字开着（逐票框、预测连链）：续接剥残片、并票之后，票、时刻、逐票框还是一一对应（轨迹关键帧在续接之后按它们算）
    shapes = {"残片": head + frag + tail, "补读": head + probe + tail, "合并块": head + merged + tail, "误读": mis,
              "紧接着的残片": head + frag + [row(i, box, full) for i in range(4, 7)]}
    fx = {k: br(o, F, .35, .55, 1, keep_boxes=True, link_predict=(1920, 1080)) for k, o in shapes.items()}
    check("开着逐票框续接（残片 / 补读 / 合并块 / 误读 / 紧接着的残片）：每条 run 的票数、时刻数、逐票框数相同，结果和不开时一样",
          all(len(r.oboxes) == len(r.texts) == len(r.times) == r.n_obs for rs in fx.values() for r in rs)
          and all(texts(rs) == texts(br(shapes[k], F, .35, .55, 1)) for k, rs in fx.items()),
          {k: [(r.text, r.n_obs, len(r.oboxes)) for r in rs] for k, rs in fx.items()})
    half = head + [row(3, box, full, probe=True), row(4, [100, 900, 300, 940], "BlueAura was")] + tail[1:]
    check("B 首票只读到半截、下一票打字机长成整句：续接比的是首次读数的框（逐票框），开着在动的字和关着结果一样"
          "（开着 --link-predict 时 boxes[0] 会换成长好的框）",
          texts(br(half, F, .35, .55, 1, keep_boxes=True, link_predict=(1920, 1080))) == texts(br(half, F, .35, .55, 1)),
          (texts(br(half, F, .35, .55, 1, keep_boxes=True, link_predict=(1920, 1080))), texts(br(half, F, .35, .55, 1))))
    # 停着的 run 跳到别处没被确认、拆回两条（`unhop`）之后，观测 -> run 的归属表照样指向交出去的 run，条数等于各自的票数
    seen: list = []
    real = bt.plan_bridges

    def spy(rs, by_t, probe_by_t, owner, *a, **kw):
        ids = {id(r) for r in rs}
        rows = [o for os in by_t.values() for o in os]
        n: dict = {}
        for o in rows:
            n[id(owner[id(o)])] = n.get(id(owner[id(o)]), 0) + 1
        seen.append(all(id(owner[id(o)]) in ids for o in rows)
                    and all(n.get(id(r), 0) == r.n_obs == len(r.oboxes) for r in rs))
        return real(rs, by_t, probe_by_t, owner, *a, **kw)
    ob = lambda i, x, text: row(i, [x, 500, x + 300, 540], text)  # noqa: E731
    hops = {"停—跳—停": [ob(i, 1500 if i < 3 else 900, "状態／効果") for i in range(6)],
            "停—跳—没了": [ob(i, 1500, "状態／効果") for i in range(3)] + [ob(3, 900, "状態／効果")],
            "停着之后起动": [ob(i, x, "停一下再走的一行") for i, x in enumerate((1500, 1500, 1500, 1100, 700, 300))]}
    bt.plan_bridges = spy
    try:
        for o in hops.values():
            bt.build_runs(o, F, .35, .55, 1, keep_boxes=True, link_predict=(1920, 1080), bridge_plan=[])
    finally:
        bt.plan_bridges = real
    check("停着跳过去没被确认、拆回两条之后（停—跳—停 / 停—跳—没了 / 停着之后起动）：每条观测的归属都是交出去的 run，"
          "每条 run 被指向的次数等于票数、等于逐票框数", len(seen) == 3 and all(seen), seen)
    # 直接调 plan_bridges / apply_bridges：轨迹、滚动位移（peer review 的 B1 / S1 / S2）
    def run_(b, t0, n, moving=False, boxes=None):
        return bt.Run(box=list(b), text=full, t_start=t0 * F, t_end=(t0 + n - 1) * F, n_obs=n, conf=.9,
                      texts=[full] * n, times=[(t0 + i) * F for i in range(n)], reused=[False] * n, confs=[.9] * n,
                      moving=moving, boxes=boxes or [(t0 * F, list(b))])
    up = [100, 860, 700, 900]

    def bridged(rs, *a):
        return bt.apply_bridges(rs, bt.plan_bridges(rs, *a), .35)
    pr = lambda b: {3 * F: [row(3, b, full, probe=True)]}  # noqa: E731
    flat = {t * F: (0.0, 0.0) for t in (0, 1, 2, 4, 5, 6)}
    got = bridged([run_(up, 0, 3, True, [(0, box), (F, up)]), run_(up, 4, 3)], {}, pr(up), {}, flat, F, .35, .55)
    ts = [t for t, _ in got[0].boxes]
    check("续上一条在动的 run：轨迹时刻严格递增（A 的最后位置记在 A 自己的末票时刻）",
          len(got) == 1 and ts == sorted(set(ts)) and (2 * F) in ts, [t // F for t in ts])
    off = {t: (0.0, -300.0) for t in flat}                   # 片子早先滚过一次：累计位移不为 0，空档里这一点只有补读
    got = bridged([run_(box, 0, 3), run_(box, 4, 3)], {}, pr(box), {}, off, F, .35, .55)
    check("只有补读的空档采样点按它之前最近的累计位移算（早先滚过也续得上）", len(got) == 1)
    scroll = {**{t * F: (0.0, 0.0) for t in (0, 1, 2)}, **{t * F: (0.0, -40.0) for t in (4, 5, 6)}}
    got = bridged([run_(box, 0, 3), run_(up, 4, 3)], {}, pr(box), {}, scroll, F, .35, .55)   # 补读在旧框原位
    check("空档里整体滚动了：续上的 run 按移动记轨迹，不取两处的并集框（字高不被撑大）",
          len(got) == 1 and got[0].moving and got[0].box == up, (got[0].box, got[0].moving))
    late = run_(box, 4, 3)                                    # B 的首票离 A 的末票只有半个采样间隔（按时间桶取帧的缺口）
    late.t_start, late.times, late.boxes = 2 * F + F // 2, [2 * F + F // 2, 4 * F, 5 * F], [(2 * F + F // 2, list(box))]
    try:
        hp = bt.plan_bridges([run_(box, 0, 3), late], {}, {}, {}, flat, F, .35, .55)
        ok, why = True, len(hp)
    except IndexError as e:
        ok, why = False, repr(e)
    check("两个采样点只隔半个采样间隔：当紧接着算，不崩（原来算出 -1 个空档采样点）", ok, why)
    # 聚类之后才应用：聚类吃的 run 和 --bridge 0 逐位相同；跨组的不续、链断了后面的也不续；重编号对得上
    seq = head + frag + tail + [row(7, box, full, probe=True)] + [row(i, box, full) for i in range(8, 10)]
    plan: list = []
    on = bt.build_runs(seq, F, .35, .55, 1, bridge_plan=plan)
    off = bt.build_runs(seq, F, .35, .55, 1, bridge=0)
    check("开续接时喂给聚类的 run 和 --bridge 0 逐位相同（续接只出方案）",
          [vars(r) for r in on] == [vars(r) for r in off] and len(plan) == 2, (len(plan), texts(on)))
    kept = bt.apply_bridges(on, plan, .35, keep=lambda op: False)
    check("方案项一处都不放行（A、B 不同组）：run 原样", len(kept) == len(on), texts(kept))
    plan2: list = []
    on2 = bt.build_runs(seq, F, .35, .55, 1, bridge_plan=plan2)
    first = plan2[0]
    chain = bt.apply_bridges(on2, plan2, .35, keep=lambda op: op is not first)
    check("链式续接（A→B、A→C）第一处不放行：后面那处也不应用", len(chain) == len(on2), texts(chain))
    tracks = [[0, 1], [2], [3]]
    groups = [([0, 1, 3], 2, [0, 1]), ([2], 1, [1])]
    wr = [{"win": 0, "tracks": [0], "runs": [0, 1]}, {"win": 1, "tracks": [1, 2], "runs": [2, 3]}]
    rs = [bt.Run(box=[0, 0, 1, 1], text=str(i), t_start=i, t_end=i, n_obs=1, conf=1.0) for i in range(4)]
    t2, g2, w2 = bt.reindex_runs(rs, [rs[0], rs[3]], tracks, groups, wr)      # 1 并进 0、2 是删掉的残片
    check("续接后重编号：行轨、分组、窗区域成员跟着改，成员删空的组去掉，其他字段不动",
          t2 == [[0], [], [1]] and g2 == [([0, 1], 2, [0, 1])] and [w["runs"] for w in w2] == [[0], [1]]
          and w2[1]["tracks"] == [1, 2], (t2, g2, w2))
    check("聚类尺（cluster_layers）不再认 --bridge：续接在聚类之后，不进 run / 窗区域那两层",
          "bridge" not in __import__("flowocr.analyze.cluster_layers", fromlist=["LAYER_ARGS"]).LAYER_ARGS)
    from flowocr.extract import ocr_args
    vid = "x.mp4"
    old = {k: v for k, v in ocr_args.config_of([vid, "--out", "x"]).items() if k not in ("reuse_probe", "reuse_probe_corr")}
    check("加补读之前的 obs：--reuse-probe 0 的臂能复用，默认（补读开）的臂判要重建",
          ocr_args.config_differs(old, ocr_args.config_of([vid, "--out", "x", "--reuse-probe", "0"])) == []
          and ocr_args.config_differs(old, ocr_args.config_of([vid, "--out", "x"])) == ["reuse_probe"])
    check("`fuzzy_in` 按对上的字数算：`128` 不是 `185` 的一段，`Thank you` 是聊天行的一段",
          not bt.fuzzy_in("128", "185") and bt.fuzzy_in("Thank you", "> > BlueAura: Thank you"))
    check("补读行认得出、建 run 的字段白名单里有 probe",
          obsio.is_probe({"probe": True}) and not obsio.is_probe({}) and "probe" in obsio.RUN_FIELDS)
    a = bt.make_parser().parse_args(["x.jsonl", "--outdir", "o"])
    check("续接默认开（--bridge 2）、可关", a.bridge == bt.BRIDGE_MAX == 2)


def t_rejoin_split() -> None:
    """det 切行拼接（`build_tracks.rejoin_split_lines`，followups「det 切行的碎片另起事件」）：
    wuwa-s1 31.5 s 的形状——在场的一整行在一个采样点上被切成两块，右边那块单独也能过普通匹配的门。"""
    print("rejoin_split")
    from flowocr.analyze import build_tracks as bt
    full = "今令尹から聞いたわ。あなたの言う通り、あの人がいなければ乗霄山の"
    row = lambda t, box, text: {"t_us": t, "box": box, "text": text, "conf": .9}  # noqa: E731
    seq = [row(0, [608, 812, 1310, 834], full), row(500_000, [608, 812, 1310, 834], full),
           row(1_000_000, [826, 810, 1310, 838], "あなたの言う通り、あの人がいなければ乗霄山の"),
           row(1_000_000, [608, 812, 818, 834], "今令尹から聞いたわ。"),
           row(1_500_000, [608, 812, 1310, 834], full)]
    on = bt.build_runs(seq, 500_000, .35, .55, 1)
    off = bt.build_runs(seq, 500_000, .35, .55, 1, rejoin_split=False)
    check("切成两块的那一刻拼回去：只有一条 run、4 个采样点、文本是整行", len(on) == 1 and on[0].n_obs == 4 and on[0].text == full,
          [(r.text, r.n_obs) for r in on])
    check("对照臂（--no-rejoin-split）照旧另起 run", len(off) == 2, [(r.text, r.n_obs) for r in off])
    # 两行上下挨着、各自在场：别把下一行的块拼进上一行
    two = [row(0, [100, 100, 500, 130], "上の行のテキスト"), row(0, [100, 140, 500, 170], "下の行のテキスト"),
           row(500_000, [100, 100, 300, 130], "上の行の"), row(500_000, [300, 100, 500, 130], "テキスト"),
           row(500_000, [100, 140, 500, 170], "下の行のテキスト")]
    runs = bt.build_runs(two, 500_000, .35, .55, 1)
    check("只拼同一行上的块，旁边那行照常匹配", len(runs) == 2 and sorted(r.n_obs for r in runs) == [2, 2],
          [(r.text, r.n_obs) for r in runs])
    # 拼起来不像这一行（是换了一句话）：不拼
    other = [row(0, [100, 100, 500, 130], "上の行のテキスト"),
             row(500_000, [100, 100, 300, 130], "まったく別の"), row(500_000, [300, 100, 500, 130], "台詞です")]
    check("拼起来文本对不上的不拼", len(bt.build_runs(other, 500_000, .35, .55, 1)) == 3)
    check("层缓存的键认 rejoin_split（翻它要重建 run）",
          "rejoin_split" in __import__("flowocr.analyze.cluster_layers", fromlist=["LAYER_ARGS"]).LAYER_ARGS)
    a = bt.make_parser().parse_args(["x.jsonl", "--outdir", "o"])
    b = bt.make_parser().parse_args(["x.jsonl", "--outdir", "o", "--no-seg-skip-footprint", "--no-rejoin-split"])
    check("切分前拿出框位 UI（--seg-skip-footprint）默认开、可关；切行拼接默认开、可关",
          a.seg_skip_footprint and a.rejoin_split and not b.seg_skip_footprint and not b.rejoin_split)
    c = bt.make_parser().parse_args(["x.jsonl", "--outdir", "o", "--no-link-predict", "--no-link-marquee", "--no-link-edge",
                                     "--no-track-keyframes"])
    fx4 = ("link_predict", "link_marquee", "link_edge", "track_keyframes")
    check("在动的字的四个建轨开关默认开、`--no-…` 关（defaults-log.md 1.93）",
          all(getattr(a, k) is True for k in fx4) and all(getattr(c, k) is False for k in fx4))
    # 区域轨：水印和台词同一区域时分开切，台词 cue 的起点不被水印提前；水印的事件仍在轨里、自成 cue
    wm = bt.Run(box=[1700, 1000, 1900, 1030], text="ユーザーID", t_start=0, t_end=60_000_000, n_obs=100, conf=.9)
    line = bt.Run(box=[600, 900, 1300, 940], text="台詞の一行目です", t_start=30_000_000, t_end=34_000_000, n_obs=8, conf=.9)
    idx = {id(wm): 0, id(line): 1}
    kw = {"mode": "segment"}
    segs, body = bt.split_hidden([wm, line], {0}, idx, kw)
    mixed = bt.cue_segments([wm, line], **kw)
    check("区域轨·框位 UI 分开切：正文段的起点是台词自己的（混着切时这一段从 0 开始）",
          [s for s, _, a in body] == [30_000_000] and any(line in a and s < 30_000_000 for s, _, a in mixed)
          and any(a == [wm] for _, _, a in segs), [(s, [r.text for r in a]) for s, _, a in segs])
    joined = bt._joined([{"text": "HP", "box": [0, 0, 40, 20]}, {"text": "100", "box": [42, 0, 80, 20]},
                         {"text": "Enter", "box": [100, 0, 160, 20]}])
    check("拼接的空格按几何：紧挨着的直接拼，间隙 ≥0.3 行高才隔空格", joined == "HP100 Enter", joined)
    check("--main-band-x 默认开（defaults-log.md 1.30）、--no-main-band-x 可关；--ruby-mark 默认开；--refine-salvage-end 默认开（1.32）",
          a.main_band_x and a.ruby_mark and a.refine_salvage_end
          and not bt.make_parser().parse_args(["x.jsonl", "--outdir", "o", "--no-main-band-x"]).main_band_x)

    # 振り仮名（`ruby_runs`）：wuwa-s1 28 s 的形状 + 两个不该标的（居中名牌、单个假名）
    R = lambda box, text, t0=0, t1=4_000_000: bt.Run(box=box, text=text, t_start=t0, t_end=t1, n_obs=8, conf=.9)  # noqa: E731
    body = R([604, 812, 1310, 852], "今令尹から聞いたわ。あなたの言う通り")
    runs = [body, R([600, 786, 684, 814], "こんれいいん"),              # 正文左段上方、字高 0.7、全假名 → 注音
            R([930, 786, 990, 814], "リン"),                          # 中心和正文对齐 → 居中的名牌，不标
            R([700, 786, 730, 814], "を"),                            # 单个假名 → 不标
            R([604, 700, 700, 728], "こんにちは"),                     # 离正文太远 → 不标
            R([604, 786, 700, 814], "こんれい", 3_000_000, 9_000_000)]  # 和正文同屏不到自己时长一半 → 不标
    check("振り仮名：只标紧贴含汉字正文上方、字高约一半、全假名 ≥2 字、不居中的那条", bt.ruby_runs(runs) == {1},
          sorted(bt.ruby_runs(runs)))
    check("振り仮名：正文没有汉字就不标", bt.ruby_runs([R(body.box, "あいうえおかきくけこ"), runs[1]]) == set())
    kata = R([604, 812, 1304, 852], "ここにいるのはスターゲイザー号の皆")    # 14 字、每字 50 px；片假名称号压在假名上
    check("振り仮名：中心正下方（±1 字）没有汉字的不标（片假名名字 / 称号压在假名或片假名上，peer 审查 edb5cc4）",
          bt.ruby_runs([kata, R([610, 786, 700, 814], "ここ")]) == set()
          and bt.ruby_runs([kata, R([1210, 786, 1300, 814], "みな")]) == {1})
    label = R([800, 812, 1000, 852], "聖火競技場")                     # 地图地名：5 字的短标签，注音整词居中
    check("振り仮名：居中只在正文是正文长度（≥ BODY_CLEN 内容字）时当名牌不标；短标签上整词居中的注音照标（gi1 留出检验）",
          bt.ruby_runs([label, R([790, 786, 1010, 814], "せいかきょうぎじょう")]) == {1}
          and 2 not in bt.ruby_runs(runs))
    from flowocr.output import script as OVL
    rdoc = {"events": [{"id": 0, "text": "こんれいいん", "flags": ["ruby"], "box": [600, 786, 684, 814], "region": 0,
                        "t_start": 0, "t_end": 1_000_000},
                       {"id": 1, "text": "今令尹", "flags": [], "box": [604, 812, 1310, 852], "region": 0,
                        "t_start": 0, "t_end": 1_000_000}],
            "tracks": [{"id": "r00", "kind": "region", "region": 0, "ui_lines": [], "cues": [{"id": "c0", "events": [0, 1]}]}],
            "regions": [{"index": 0, "label": "subtitle"}], "provenance": {}}
    check("振り仮名：全部区域叠加（dev / default_all）照画、按 UI 标；主轨叠加（default_main）不画",
          [(it.events[0]["id"], it.ui) for it in OVL.tracks_items(rdoc, "all")] == [(0, True), (1, False)]
          and [it.events[0]["id"] for it in OVL.tracks_items(with_main({**rdoc, "events": [dict(e) for e in rdoc["events"]]}), "main")] == [1])
    from flowocr.artifacts import tracksio as TIO
    doc = {"events": [{"id": 0, "text": "こんれいいん", "flags": ["ruby"]}, {"id": 1, "text": "今令尹", "flags": []}]}
    check("振り仮名：cue_lines 剔 UI 的模式（SRT / 匹配器 / default）不给 ruby 事件，全部文字的模式照给（误标读得回来）",
          [e["id"] for e in TIO.cue_lines(doc, {}, {"events": [0, 1]})] == [1]
          and [e["id"] for e in TIO.cue_lines(doc, {}, {"events": [0, 1]}, drop_filtered=False)] == [0, 1])

    # 聚类的尺的重新锚定（`slot_pairs.reanchor`）
    from flowocr.analyze import slot_pairs as SP
    cur = [R([100, 100, 500, 130], "上の行のテキスト", 1_000_000, 5_500_000), R([100, 300, 500, 330], "別の行", 0, 9_000_000)]
    check("尺·对不回的 run 按时间 + 框 + 文本锚到现在那条；锚不上（文本不像）就是 None",
          SP.reanchor((1_000_000, 5_000_000, "上の行のテキスト", (100, 100, 500, 130)), cur)
          == (1_000_000, 5_500_000, "上の行のテキスト", (100, 100, 500, 130))
          and SP.reanchor((1_000_000, 5_000_000, "まったく違う", (100, 100, 500, 130)), cur) is None)
    twins = [cur[0], R([100, 100, 500, 130], "上の行のテキスト", 1_000_000, 5_500_000)]
    check("尺·两条一样好时不锚（并列就算对不回）", SP.reanchor((1_000_000, 5_000_000, "上の行のテキスト", (100, 100, 500, 130)), twins) is None)
    # 两端锚到同一条 run（切行拼接把标注时的两块拼成了一条）：不算"同槽"，算对不回（2026-09-26 审计）
    joined = R([100, 100, 500, 130], "左の半分右の半分", 1_000_000, 5_000_000)
    half = lambda t, x0, x1: {"key": [1_000_000, 5_000_000, [x0, 100, x1, 130], t]}  # noqa: E731
    it_split = {"label": "different", "a": half("左の半分", 100, 300), "b": half("右の半分", 300, 500)}
    k_join = (joined.t_start, joined.t_end, joined.text, tuple(joined.box))
    check("尺·一对的两端锚到同一条 run 就不进分母（原来各臂白拿同槽）",
          SP.verdicts({"X": {k_join: 0}}, it_split, [joined]) is None)


def t_cluster_lines() -> None:
    """`build_tracks --cluster lines`（实验性）：slot_lines 的行位 -> 带当区域，散 run 回落到缝合分组。"""
    print("cluster_lines")
    from flowocr.analyze import build_tracks as bt
    from flowocr.analyze import slot_lines as SL
    runs = []
    for k in range(40):                                    # 底部字幕带两行（每行 20 条）+ 3 条散的
        for j, y in enumerate((900, 950)):
            runs.append(bt.Run(box=[600, y, 1300, y + 36], text=f"台詞{k}-{j}", t_start=k * 2_000_000,
                               t_end=k * 2_000_000 + 1_500_000, n_obs=3, conf=.9))
    runs += [bt.Run(box=[50 + 300 * i, 100, 90 + 300 * i, 120], text="x", t_start=i, t_end=i + 500_000, n_obs=1, conf=.5)
             for i in range(3)]
    fb = {i: 1000 + i for i in range(len(runs))}
    groups = SL.groups_for_pipeline(runs, 1920, 1080, fallback=fb)
    flat = sorted(i for g in groups for i in g)
    check("--cluster lines：分组正好覆盖每条 run 一次；底部两行并成一条带", flat == list(range(len(runs)))
          and any(set(range(80)) <= set(g) for g in groups), [len(g) for g in groups])
    check("--cluster 收 lines", bt.make_parser().parse_args(["x.jsonl", "--outdir", "o", "--cluster", "lines"]).cluster == "lines")
    # lines 进管线时：同刻同框的上下行并成一条带，不看 x 锚类型；从不同时在场的相邻行不并
    rr = [bt.Run(box=[600, 900, 1300, 936], text="a", t_start=k * 2_000_000, t_end=k * 2_000_000 + 1_500_000, n_obs=3, conf=.9)
          for k in range(10)]
    rr += [bt.Run(box=[700, 950, 1200, 986], text="b", t_start=k * 2_000_000, t_end=k * 2_000_000 + 1_500_000, n_obs=3, conf=.9)
           for k in range(10)]
    rr += [bt.Run(box=[650, 1000, 1250, 1036], text="c", t_start=100_000_000 + k * 2_000_000,
                  t_end=100_000_000 + k * 2_000_000 + 1_500_000, n_obs=3, conf=.9) for k in range(10)]
    lines_ = [(("y", "xl", 0), list(range(10))), (("y", "xc", 1), list(range(10, 20))), (("y", "xc", 2), list(range(20, 30)))]
    sig_ = [{"tx": "xl", "y0": 900, "y1": 936, "h": 36, "xl": .31, "xc": .49, "xr": .68},
            {"tx": "xc", "y0": 950, "y1": 986, "h": 36, "xl": .36, "xc": .49, "xr": .63},
            {"tx": "xc", "y0": 1000, "y1": 1036, "h": 36, "xl": .34, "xc": .49, "xr": .65}]
    b2 = SL.band_cooccur(lines_, sig_, rr, [0, 1, 2])
    check("--cluster lines：同刻在场的上下两行（锚类型不同）并成一条带，从不同时在场的相邻行不并",
          b2[0] == b2[1] and b2[2] not in (b2[0], b2[1]), b2)
    # 聚类的尺的 S5（同刻相邻行）：只看几何和时间——同时在场的上下行进候选；不同时在场的、同一行左右两段、隔得远的都不进
    from types import SimpleNamespace as _NS
    from flowocr.analyze import slot_pairs as SP
    r5 = [bt.Run(box=[600, 900, 1300, 936], text="一行目です", t_start=0, t_end=4_000_000, n_obs=5, conf=.9),
          bt.Run(box=[650, 950, 1250, 986], text="二行目です", t_start=500_000, t_end=4_000_000, n_obs=5, conf=.9),
          bt.Run(box=[650, 1000, 1250, 1036], text="あとの行です", t_start=5_000_000, t_end=8_000_000, n_obs=5, conf=.9),
          bt.Run(box=[1310, 900, 1600, 936], text="同じ行の右側", t_start=0, t_end=4_000_000, n_obs=5, conf=.9),
          bt.Run(box=[600, 300, 1300, 336], text="遠くの行です", t_start=0, t_end=4_000_000, n_obs=5, conf=.9)]
    adj = SP.adjacent_pairs(_NS(runs=r5))
    check("尺·S5 候选：同时在场的上下相邻行才进（不同时在场、同一行、隔得远的不进）",
          [(i, j) for i, j, _ in adj] == [(0, 1)] and 500_000 <= adj[0][2] <= 4_000_000, adj)

    # 回抠结算救回被回补作废的结尾证据（--refine-salvage-end）
    import json as _json
    from flowocr.analyze import refine_boundaries as RBS
    with tempfile.TemporaryDirectory() as td:
        op = Path(td) / "o.jsonl"
        off = {"lo": 0, "hi": 1_000_000, "last_us": 500_000, "stale": True, "text": "あ"}
        rows = [{"_meta": {"aux_clock": [60, 1, 2, 1], "src_fps": 60.0, "frame_key": "t_us"}},
                {"t_us": 500_000, "box": [0, 0, 100, 30], "text": "あ", "conf": .9, "edge": {"off": off}},
                {"t_us": 1_000_000, "box": [0, 100, 100, 130], "text": "い", "conf": .9,
                 "edge": {"off": {**off, "last_us": 1_000_000, "short": True, "text": "い"}}},
                # 换句那条路：回补把挂证据的这一行也改成了新句（行上 `う`、证据量的是旧句 `え`）——模板帧上已经是新句
                {"t_us": 500_000, "box": [0, 200, 100, 230], "text": "う", "conf": .9,
                 "edge": {"off": {**off, "text": "え"}}}]
        op.write_text("\n".join(_json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        jobs = lambda: [{"run": {"t_start": 0, "t_end": 1_000_000, "box": [0, 0, 100, 30]}},   # noqa: E731
                        {"run": {"t_start": 0, "t_end": 1_500_000, "box": [0, 100, 100, 130]}},
                        {"run": {"t_start": 0, "t_end": 1_000_000, "box": [0, 200, 100, 230]}}]
        j0, j1 = jobs(), jobs()
        s0 = RBS.refine_from_obs(j0, op, 1e6 / 60, 500_000, salvage_stale_end=False)
        s1 = RBS.refine_from_obs(j1, op, 1e6 / 60, 500_000, salvage_stale_end=True)
        check("回抠·救回作废的结尾证据：关了不认领；开了认领窗口凑齐、挂它的行没被改写的那条（作废标去掉）；"
              "窗口不全的、挂它的行被回补改成别的文本的仍不认",
              s0["jobs_with_off"] == 0 and s1["jobs_with_off"] == 1 and s1["jobs_with_off_salvaged"] == 1
              and j1[0]["ev_off"]["stale"] is False and "ev_off" not in j1[1] and "ev_off" not in j1[2], (s0, s1))

    # 匹配器的相邻合并按来源区域各自判（nonoise 喂法把各区域的 cue 交错着喂）
    from flowocr.analyze import scriptmatch as SM
    def rec(i, t0, t1, key):
        return {"start": t0, "end": t1, "ocr": key, "how": "exact", "conf": "high",
                "ref": {"key": key, "jp": key, "cn": None, "score": 1.0}, "extra": [], "cues": [i]}
    recs = [rec(0, 0, 3, "a"), rec(1, 3.2, 4, "z"), rec(2, 4.5, 8, "a"), rec(3, 8, 9, "a")]
    src = ["r01", "r05", "r01", "r05"]
    got = SM.merge_runs([dict(r) for r in recs], SM.MERGE_GAP, src)
    check("匹配器·合并按区域判相邻：同一区域里被别的区域的 cue 隔开的同一句并上；另一区域的同一句不并过去",
          [(r["start"], r["end"], r["ref"]["key"], r["n_cues"]) for r in got]
          == [(0, 8, "a", 2), (3.2, 4, "z", 1), (8, 9, "a", 1)], [(r["start"], r["end"], r["n_cues"]) for r in got])
    one = SM.merge_runs([dict(r) for r in recs], SM.MERGE_GAP, ["main"] * 4)
    check("匹配器·只有一个来源（--feed main）时仍按喂入序列判相邻：中间隔了别的剧本行就不并",
          [(r["start"], r["n_cues"]) for r in one] == [(0, 1), (3.2, 1), (4.5, 2)], [(r["start"], r["n_cues"]) for r in one])

    # 叠加块按位置切段（2026-09-26 审计：hsr-s1 一句对白 2 s 里换了四处，并成一块后整段画在第一处）
    from flowocr.artifacts import srtio
    def ev(i, box, t0, t1):
        return {"id": i, "box": box, "t_start": t0, "t_end": t1}
    pcues = [srtio.Cue(0.983, 1.017, ("x",)), srtio.Cue(1.2, 1.4, ("x",)),
             srtio.Cue(1.483, 1.533, ("x",)), srtio.Cue(2.267, 2.633, ("x",))]
    grow = [(0, [ev(0, [148, 786, 300, 814], 983_000, 1_017_000)]),     # 打字机：小框落进后一条的大框里
            (1, [ev(1, [148, 786, 658, 814], 1_200_000, 1_400_000)])]
    moved = grow + [(2, [ev(2, [266, 693, 776, 721], 1_483_000, 1_533_000)]),
                    (3, [ev(3, [148, 786, 658, 814], 2_267_000, 2_633_000)])]
    segs = SM.position_segments(moved, pcues, 983_000, 2_633_000)
    check("叠加·同一认领的正文换了位置就另起一段、段间空档不画；回到原处也另起；首尾段贴记录的起止",
          [(sg.start, sg.end, [e["id"] for e in sg.evs]) for sg in segs]
          == [(983_000, 1_400_000, [0, 1]), (1_483_000, 1_533_000, [2]), (2_267_000, 2_633_000, [3])],
          [(sg.start, sg.end) for sg in segs])
    # Codex 复审的反例：每一步和上一步重叠过半，五步之后完全离开首框
    dcues = [srtio.Cue(k * 0.5, k * 0.5 + 0.5, ("x",)) for k in range(5)]
    drift = [(k, [ev(k, [100, 100 + 10 * k, 600, 128 + 10 * k], k * 500_000, k * 500_000 + 500_000)]) for k in range(5)]
    dsegs = SM.position_segments(drift, dcues, 0, 2_500_000)
    check("叠加·慢慢漂的字：段里每条都要和画的那个框同处（只比上一条没有传递性），不许整段钉在首框",
          len(dsegs) > 1 and all(max(SM.box_inside(e["box"], r), SM.box_inside(r, e["box"])) >= SM.SAME_PLACE
                                 for evs, rows, *_ in dsegs for e in evs
                                 for r in [[min(x[0] for x in rows), min(x[1] for x in rows),
                                            max(x[2] for x in rows), max(x[3] for x in rows)]]),
          [(sg.start, sg.end, sg.rows) for sg in dsegs])
    # 画的框因行数变多换掉时，已在段里的也要重核：第三条两行、框下移，首条已不在新框里 -> 第三条另起
    swap = [(0, [ev(0, [100, 100, 600, 128], 0, 500_000)]), (1, [ev(1, [100, 110, 600, 138], 500_000, 1_000_000)]),
            (2, [ev(2, [100, 120, 600, 148], 1_000_000, 1_500_000), ev(3, [100, 150, 600, 178], 1_000_000, 1_500_000)])]
    check("叠加·画的框换成行数更多的那条时，段里已有的也要和新框同处，不同处就另起一段",
          [[e["id"] for e in sg.evs] for sg in SM.position_segments(swap, dcues, 0, 1_500_000)] == [[0, 1], [2, 3]])
    WH = [1920, 1080]
    still = {"id": 9, "box": [586, 735, 692, 770], "t_start": 0, "t_end": 9_000_000}
    scroll = {**still, "boxes": [[0, [586, 963, 692, 999]], [500_000, [588, 739, 690, 768]], [1_000_000, [586, 735, 692, 770]],
                                 [1_500_000, [586, 677, 692, 713]], [2_000_000, [586, 663, 692, 713]], [5_000_000, [584, 735, 694, 780]]]}
    check("叠加·名牌层：不动的事件一段（框和起止就是事件的）；在动的沿轨迹按位置切段、同处的并成一段、首尾贴事件的起止（星铁对话记录里的 `ドロシー`）",
          SM.event_segments(still, WH) == [([586, 735, 692, 770], 0, 9_000_000)]
          and [(a, b) for _, a, b in SM.event_segments(scroll, WH)]
          == [(0, 500_000), (500_000, 1_500_000), (1_500_000, 5_000_000), (5_000_000, 9_000_000)],
          SM.event_segments(scroll, WH))
    enter = {**still, "box": [1700, 735, 1920, 770],
             "boxes": [[0, [1820, 735, 2120, 770]], [500_000, [1700, 735, 2000, 770]], [1_000_000, [1580, 735, 1880, 770]]]}
    segs = SM.event_segments(enter, WH)
    check("叠加·名牌层：轨迹点是伸出画面的整句虚框（进屏截断）时，按画面里看得见的部分摆块",
          all(0 <= b[0] < b[2] <= 1920 for b, *_ in segs) and segs[0][0][2] == 1920, segs)
    check("叠加·打字机长字（小框落进大框）不切，只有一段时起止就是记录的起止",
          [(sg.start, sg.end) for sg in SM.position_segments(grow + [(2, [])], pcues, 983_000, 1_533_000)]
          == [(983_000, 1_533_000)])


def t_offmain_groups() -> None:
    """非主轨分组（`flowocr.analyze.offmain`）：分哪些、归哪组、组轨的 cue 怎么取、导出、清旧产物、字幕稿的 Name。"""
    print("非主轨分组：归组、组轨、导出、清旧产物、Name")
    import re
    from flowocr.analyze import offmain
    from flowocr.artifacts import tracksio
    from flowocr.analyze import build_tracks as bt
    from flowocr.output import export, script
    S = 1_000_000

    def ev(i, text, region, t0, t1, conf=0.95, flags=(), junk=0.05):
        return {"id": i, "region": region, "t_start": t0 * S, "t_full": None, "t_end": t1 * S, "box": [0, 900, 400, 940],
                "text": text, "conf": conf, "n_obs": 4, "n_independent": 4, "flags": list(flags), "junk": junk}
    evs = [ev(0, "主轨上的台词", 0, 0, 4), ev(1, "女子です", 0, 2, 3), ev(2, "MENU", 1, 0, 6), ev(3, "Ltx", 1, 2, 4, conf=0.59, junk=0.9),
           ev(4, "Auto", 2, 0, 6, flags=["ui_footprint"]), ev(5, "名前", 0, 0, 3, flags=["nameplate"]), ev(6, "半", 0, 3, 4),
           ev(7, "……", 1, 3, 6, junk=0.97)]
    regions = [{"index": 0, "label": "subtitle"}, {"index": 1, "label": "misc"}, {"index": 2, "label": "misc"}]

    def reg(i, cues):
        return {"id": f"r{i:02d}", "kind": "region", "region": i, "label": regions[i]["label"],
                "srt": f"t-regions/t-region{i:02d}.srt", "ui_lines": [], "cues": cues}

    def cue(cid, a, b, ids, **kw):
        return {"id": cid, "t_start": a * S, "t_end": b * S, "events": ids, **kw}
    doc = with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {}, "frame_us": S // 2, "size": [1920, 1080],
           "provenance": {"main_track": "r00"}, "regions": regions, "events": evs,
           "tracks": [reg(0, [cue("a", 0, 1, [5, 0]), cue("b", 1, 3, [5, 1, 0], hide=[1]), cue("c", 3, 4, [6, 0], hide=[6], partial=[6])]),
                      reg(1, [cue("d", 0, 2, [2]), cue("e", 2, 3, [2, 3]), cue("e2", 3, 4, [2, 3, 7]), cue("f", 4, 6, [2, 7])]),
                      reg(2, [cue("g", 0, 3, [4]), cue("h", 3, 6, [4])])]})
    for i in (2, 3, 7):                                # 画面字、乱读、纯标点在带外
        evs[i]["box"] = [0, 100, 400, 140]
    n = offmain.apply(doc, tag="t")
    g = {e["id"]: (e.get("group"), e.get("group_why")) for e in evs}
    check("主轨上看得见的、名牌、只当半截行的不分组", g[0] == g[5] == g[6] == (None, None), g)
    check("主轨里被藏掉、在字幕带上的短台词归 speech、带 main-hidden", g[1] == ("speech", ["band", "main-hidden"]), g[1])
    check("画面字归 scene，不是字（junk ≥ 门）归 noise，框位 UI 归 ui",
          g[2][0] == "scene" and g[3] == ("noise", ["junk"]) and g[7] == ("noise", ["junk"]) and g[4] == ("ui", ["ui-footprint"]), g)
    real_dots = {**evs[7], "junk": 0.2}
    check("纯标点不一律进 noise：屏上真有的 `……` 按自己的分数走（带外归 scene）",
          offmain.classify(real_dots, "misc", offmain.band_of([[0, 900, 400, 940]]), set(), set())[0] == "scene")
    in_band_icon = {**evs[1], "text": "o", "junk": 0.9}
    check("字幕带上的图标（读成 `o`）也归 noise：noise 判在 speech 前面",
          offmain.classify(in_band_icon, "subtitle", offmain.band_of([[0, 900, 400, 940]]), set(), set()) == ("noise", ["junk"]))
    gt = {t["id"]: t for t in doc["tracks"] if t["kind"] == "group"}
    check("组轨一组一条、没有事件的组不出", set(gt) == {"g-ui", "g-speech", "g-noise", "g-scene"}
          and n == {"speech": 1, "scene": 1, "noise": 2, "ui": 1}, (set(gt), n))
    sc = [(c["t_start"], c["t_end"], c["events"]) for c in gt["g-scene"]["cues"]]
    check("常驻行跨几条区域 cue：组轨里前后相接、成员相同的合成一条，起止不超出区域 cue（不按生命期撑）",
          sc == [(0, 6 * S, [2])], sc)
    sp = [(c["t_start"], c["t_end"]) for c in gt["g-speech"]["cues"]]
    check("被藏掉的短台词：组 cue 的起止不超出它自己的一生（区域 cue 是并过的 1–3 s，它只在 2–3 s）", sp == [(2 * S, 3 * S)], sp)
    ui = [(c["t_start"], c["t_end"]) for c in gt["g-ui"]["cues"]]
    check("框位 UI 进 ui 组（组轨不剔 UI）", ui == [(0, 6 * S)], ui)
    nz = [(c["t_start"], c["t_end"], c["events"]) for c in gt["g-noise"]["cues"]]
    check("组成员变了就另起一条", nz == [(2 * S, 3 * S, [3]), (3 * S, 4 * S, [3, 7]), (4 * S, 6 * S, [7])], nz)
    tracksio.validate(doc)
    bad = {**doc, "tracks": doc["tracks"] + [{"id": "g-x", "kind": "group", "srt": "x.srt", "cues": [cue("z", 0, 1, [99])]}]}
    try:
        tracksio.validate(bad)
        check("组轨里有不在区域轨里的事件要响", False)
    except tracksio.SchemaError:
        check("组轨里有不在区域轨里的事件要响", True)

    def rejects(ev_over: dict) -> bool:
        try:
            tracksio.validate({**doc, "events": [{**doc["events"][0], **ev_over}, *doc["events"][1:]]})
        except tracksio.SchemaError:
            return True
        return False
    e0 = doc["events"][0]
    off = [[e0["t_start"], [-300, 900, 100, 940]], [e0["t_end"], [1800, 900, 2200, 940]]]     # 伸出画面的虚框：合法
    tick = {"box": [750, 900, 950, 940], "flags": ["moving", "scrolling", "marquee"]}       # 窄 ticker：条带 750–950
    check("看得见的部分（`tracksio.visible`）：裁到画面里；横滚的再裁到条带里，整句虚框落在条带外、画面里的那截也看不见",
          tracksio.visible(tick, [600, 900, 1400, 940], (1920, 1080)) == [750, 900, 950, 940]
          and tracksio.visible(tick, [960, 900, 1700, 940], (1920, 1080)) is None
          and tracksio.visible({**tick, "flags": ["moving"]}, [960, 900, 2100, 940], (1920, 1080)) == [960, 900, 1920, 940])
    check("产物校验：轨迹的虚框可以伸出画面；宽高不为正的框、时刻不严格递增的轨迹要响",
          not rejects({"boxes": off}) and rejects({"boxes": [off[0], [e0["t_start"], off[1][1]]]})
          and rejects({"boxes": [off[0], [e0["t_end"], [100, 900, 100, 940]]]}) and rejects({"box": [10, 10, 5, 20]}),
          e0["t_start"] < e0["t_end"])
    n2 = offmain.apply(doc, tag="t")
    check("重跑分组：组轨换掉、不重复", n2 == n and sum(t["kind"] == "group" for t in doc["tracks"]) == 4)
    check("没有主轨时 speech 按区域标签判", offmain.classify(evs[1], "subtitle", None, set(), set())[0] == "speech"
          and offmain.classify(evs[2], "misc", None, set(), set())[0] == "scene")
    hud = {**evs[1], "text": "5057/5057"}
    check("字幕带上的纯数字（HUD 的血量、计数）归 ui、带 numeric；带字母的不算",
          offmain.classify(hud, "subtitle", None, set(), set()) == ("ui", ["numeric"])
          and offmain.classify({**hud, "text": "Lv.80"}, "subtitle", None, set(), set())[0] == "speech")
    # 只并进一部分进主轨的区域：同一条区域 cue 里主轨上的字幕和画面字同时消失，`keep=all` 拆成两条、各自的 `main` 对（diff 审查 neon S5.1）
    pe = [ev(0, "主轨上的台词", 0, 0, 4, flags=["main"]), ev(1, "底部的字幕", 1, 0, 4, flags=["main"]), ev(2, "黒板の字", 1, 0, 4)]
    pe[2]["box"] = [0, 100, 400, 140]
    pdoc = {"schema": tracksio.SCHEMA, "tag": "p", "meta": {}, "frame_us": S // 2, "size": [1920, 1080],
            "provenance": {"main_track": "main"}, "regions": regions[:2], "events": pe,
            "tracks": [reg(0, [cue("a", 0, 4, [0])]), reg(1, [cue("b", 0, 4, [1, 2])]),
                       {"id": "main", "kind": "main", "seed": 0, "band": {"cy": .85, "h": .04, "x0": .1, "x1": .9, "y0": .8, "y1": .9, "n_core": 1},
                        "label": "subtitle", "srt": "p-main.srt", "ui_lines": [],
                        "cues": [cue("m", 0, 4, [0, 1])]}]}
    tracksio.validate(pdoc)
    got = sorted((tuple(e["id"] for e in it.events), it.main) for it in script.tracks_items(pdoc, "all") if it.region == 1)
    check("部分并入区域的一条 cue：主轨字幕和画面字分成两条，`main` 各自对", got == [((1,), True), ((2,), False)], got)
    from flowocr.output import script as SC
    e_main, e_scene = {"id": 0, "text": "字幕"}, {"id": 1, "text": "黒板", "group": "scene", "group_why": ["label:misc"]}
    whole = SC.offmain_named(SC.Item(0, 1_000_000, [[0, 900, 100, 940], [500, 100, 540, 400]], ["字幕", "黒板"], "line",
                                     events=[e_main, e_scene], region=1, row_events=[[e_main], [e_scene]]))
    h, v = SC.part(whole, [0]), SC.part(whole, [1])
    check("拆横竖混排的条目：各半条按自己的事件重填组名（横排主轨字幕不带画面字的组，diff 审查 neon S4）",
          whole.offgroup == "scene" and (h.offgroup, h.grp) == ("", "") and (v.offgroup, v.grp) == ("scene", "label:misc"),
          (whole.offgroup, h.offgroup, v.offgroup))
    check("只有符号、没有数字的（`♪`、`〜`、`·`）不算 numeric",
          all("numeric" not in offmain.classify({**hud, "text": t}, "subtitle", None, set(), set())[1] for t in ("♪", "〜", "·")))
    band = offmain.band_of([[100, 900, 500, 940]] * 19 + [[100, 100, 500, 140]])
    check("字幕带取主轨行框的分位数：零星的错行不把带撑大", band.y0 == 900 and band.y1 == 940, band)
    check("带里：中心在带里、字高比 0.25–3.5；带外、太大都不算",
          band.holds([200, 905, 300, 935]) and band.holds([200, 910, 260, 920]) and not band.holds([200, 500, 300, 540])
          and not band.holds([100, 850, 500, 1000]), band)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        export.export_srt(doc, d)
        check("导出：区域轨写进 `<tag>-regions/`（先建目录），组轨写在顶层",
              (d / "t-regions" / "t-region00.srt").exists() and (d / "t-offmain-ui.srt").exists())
        check("组 SRT 不剔 UI", "Auto" in (d / "t-offmain-ui.srt").read_text(encoding="utf-8"))
        (d / "t-region03-misc.srt").write_text("", encoding="utf-8")
        (d / "u-offmain-ui.srt").write_text("", encoding="utf-8")
        bt.clear_stale_products(d, "t")
        left = sorted(q.relative_to(d).as_posix() for q in d.rglob("*") if q.is_file())
        check("清旧产物：`<tag>-regions/` 里的、`<tag>-offmain-*`、分组之前顶层的区域 SRT 都删，别的 tag 不碰",
              left == ["u-offmain-ui.srt"], left)
    names = {script.actor_of(it) for it in script.offmain_names(script.tracks_items(doc, "all"))}
    check("default_all 的 Name：分了组的是 `<组>/r<两位区域号>`，没分组的照旧 `r<区域号>`",
          {"speech/r00", "scene/r01", "ui/r02", "r0"} <= names, sorted(names))
    main_names = {script.actor_of(it) for it in script.tracks_items(doc, "main")}
    check("default（keep=main）的 Name 不带组", all("/" not in x for x in main_names), sorted(main_names))
    import flowocr.typeset.core as tc
    pat = re.compile(tc.ACTOR_REGION)
    check("阶段 4 从 `rN`、`组/rN`、`组+组/rN` 里都取得出区域号",
          [int(pat.fullmatch(x).group(1)) for x in ("r3", "speech/r03", "speech+scene/r12")] == [3, 3, 12])
    check("阶段 4 认 `grp` 参数", "grp" in tc.FO_PARAMS)


def t_textscore() -> None:
    """事件"不是字"的概率（`flowocr.analyze.textscore`）：模型随包、特征对得上、树的求值、打分写进事件。"""
    print("textscore：模型、特征、树的求值、打分")
    import numpy as np
    from flowocr.analyze import offmain, textscore as TS
    m = TS.model()
    feats = TS.text_features("x")
    check("模型随包、schema 对、树不空", m.trees and TS.MODEL_PATH.is_file())
    # 一棵手搭的树：x0 <= 0.5 走左叶（+1），否则右叶（-1）；缺失值走左
    tree = {"feature": [0, 0, 0], "threshold": [0.5, 0, 0], "left": [1, 0, 0], "right": [2, 0, 0],
            "missing_left": [1, 0, 0], "is_leaf": [0, 1, 1], "value": [0, 1.0, -1.0]}
    tm = TS.TreeModel({"schema": TS.SCHEMA, "names": ["a"], "baseline": 0.5, "trees": [tree]})
    got = tm.raw(np.array([[0.2], [0.9], [np.nan]])).tolist()
    check("树的求值：基线 + 叶值，<= 门走左，缺失值按 missing_left", got == [1.5, -0.5, 1.5], got)
    S = 1_000_000

    def ev(i, text, conf, n, box):
        return {"id": i, "region": 0, "t_start": 0, "t_full": None, "t_end": n * S // 2, "box": box, "text": text, "conf": conf,
                "n_obs": n, "n_independent": n, "flags": []}
    doc = {"size": [1920, 1080], "regions": [{"index": 0, "label": "misc", "features": {"n_runs": 40, "fill_active": 0.5}}],
           "events": [ev(0, "おはようございます", 0.99, 12, [500, 900, 1100, 950]), ev(1, "LtX", 0.55, 1, [1700, 80, 1740, 100])],
           "tracks": [], "provenance": {}}
    f = TS.features(doc, set(), None)
    check("特征名和模型一致（改了特征要重训）", set(f[0]) == set(m.names), sorted(set(f[0]) ^ set(m.names)))
    check("读数特征：大小写乱跳（`LtX` 三个字翻两次）、只有拉丁字", feats["ascii_only"] == 1.0 and abs(TS.text_features("LtX")["case_flip"] - 2 / 3) < 1e-9)
    p = TS.score(doc, set(), None)
    check("清楚的台词分低、单帧低置信度的乱码分高", p[0] < 0.2 and p[1] > 0.8, p)
    bad = TS.TreeModel({"schema": TS.SCHEMA, "names": ["nope"], "baseline": 0.0, "trees": [tree]})
    TS._MODEL, keep = bad, TS._MODEL
    try:
        TS.score(doc, set(), None)
        check("特征名和模型对不上要抛", False)
    except ValueError:
        check("特征名和模型对不上要抛", True)
    finally:
        TS._MODEL = keep
    check("offmain 的门在 textscore 写的字段上", offmain.JUNK_T == 0.5)


def t_main_runs():
    """主轨逐条 run（main-runs 计划）：门的判定、`flowocr-tracks/2` 主轨契约、`near_main` 分组和下游按事件判主轨。"""
    print("\n主轨逐条 run")
    from types import SimpleNamespace as NS
    from flowocr.analyze import build_tracks as bt, mainpick as MP, offmain
    from flowocr.artifacts import tracksio
    from flowocr.output import script as SC
    S = 1_000_000
    run = lambda text, n=4: NS(text=text, n_obs=n)
    flat = {"clen": 9, "dig": 0.0, "same_wins": 0}
    check("门：纯数字、HUD 样、常驻短字、闪字、边缘档的短字是强信号（进 ui）",
          MP.gate(run("5057/5057"), "in", flat, False, S // 2) == ("ui", ["numeric"])
          and MP.gate(run("x9"), "in", {"clen": 2, "dig": 0.5, "same_wins": 0}, False, S // 2)[1] == ["hud"]
          and MP.gate(run("OK"), "in", {**flat, "same_wins": 3}, False, S // 2)[1] == ["static", "short"]
          and MP.gate(run("OK", 1), "in", flat, False, S // 2)[1] == ["short", "brief"]
          and MP.gate(run("OK"), "edge", flat, False, S // 2)[1] == ["edge", "short"])
    check("门：弱信号两个进 near_main、一个是 main_doubt、没有是 in；挂在正文上的名字不吃 short",
          MP.gate(run("これは長いせりふです", 1), "edge", flat, False, S // 2) == ("near", ["edge", "brief"])
          and MP.gate(run("これは長いせりふです"), "edge", flat, False, S // 2) == ("doubt", ["edge"])
          and MP.gate(run("これは長いせりふです"), "in", flat, False, S // 2) == ("in", [])
          and MP.gate(run("OK"), "in", flat, True, S // 2) == ("in", []))
    check("门：纯标点照样算闪字（真台词靠前后同位救回）",
          MP.gate(run("…！！！", 1), "in", flat, False, S // 2) == ("ui", ["short", "brief"]))
    body = lambda t0, t1, x=300: NS(text="これは長いせりふです", box=[x, 900, x + 800, 940], t_start=t0 * S, t_end=t1 * S)
    short = lambda t0, t1, x=300, text="え？": NS(text=text, box=[x, 902, x + 80, 942], t_start=t0 * S, t_end=t1 * S)
    rs = [body(0, 3), short(3, 4), body(4, 8), short(9, 10, x=1500), body(30, 33), short(33, 34), short(5, 6, text="12")]
    pk = MP.Pick(outcome={0: "in", 1: "ui", 2: "in", 3: "ui", 4: "in", 5: "near", 6: "ui"},
                 why={0: [], 1: ["static", "short"], 2: [], 3: ["short", "brief"], 4: [], 5: ["short", "brief"], 6: ["numeric"]})
    got = MP.momentum(rs, pk, list(range(len(rs))), S // 2)
    check("前后同位：前后各有一行正文起笔同位的短 run 救回；位置不同、只有一边、强信号是 numeric 的不救", got == {1}, got)
    check("前后同位：给了 skip（面板样）的不救", MP.momentum(rs, pk, list(range(len(rs))), S // 2, {1}) == set())
    ui2 = MP.Pick(outcome={0: "in", 1: "ui", 2: "in"}, why={0: [], 1: ["short", "brief"], 2: []})
    frag = [body(0, 3), short(3, 3, text="こ"), body(3.5, 8)]
    lap = [body(0, 5), short(3, 4), body(4.5, 8)]
    check("前后同位：紧接着上屏、开头就是它的正文在的不救（打字机首帧的碎片）；和它同时在屏的正文不算前一句",
          MP.momentum(frag, ui2, [0, 1, 2], S // 2) == set() and MP.momentum(lap, ui2, [0, 1, 2], S // 2) == set()
          and MP.leads_into("八ハ", "ハハッ…ハハハ") and not MP.leads_into("え？", "これは") and not MP.leads_into("…！", "……"))
    check("--main-band 要正数：0、负数和 nan 报错（没有\"不看带\"的主轨），正数照常",
          raises(lambda: bt.check_main_band(NS(main_band=0.0)), SystemExit) and raises(lambda: bt.check_main_band(NS(main_band=-1.0)), SystemExit)
          and raises(lambda: bt.check_main_band(NS(main_band=float("nan"))), SystemExit)
          and bt.check_main_band(NS(main_band=3.0)) is None)
    check("旧的主轨挑法旋钮删干净了（--main-pick、--main-band-unit、--main-band-label）",
          not {"main_pick", "main_band_unit", "main_band_label"} & {a.dest for a in bt.make_parser()._actions})

    def mk():
        evs = [{"id": i, "region": r, "t_start": 0, "t_end": S, "t_full": None, "box": box, "text": t, "conf": .9, "n_obs": 2,
                "n_independent": 1, "flags": [], "junk": 0.1}
               for i, (r, t, box) in enumerate([(0, "主轨のせりふ", [300, 900, 1500, 940]), (0, "HP", [300, 900, 400, 940]),
                                                (1, "近いせりふ", [300, 905, 1500, 945]), (1, "黒板", [100, 100, 300, 140])])]
        return with_main({"schema": tracksio.SCHEMA, "tag": "t", "meta": {}, "frame_us": S // 2, "size": [1920, 1080],
                          "provenance": {"main_track": "r00"}, "regions": [{"index": 0, "label": "subtitle"}, {"index": 1, "label": "subtitle"}], "events": evs,
                          "tracks": [{"id": f"r0{r}", "kind": "region", "region": r, "label": "subtitle", "srt": f"t-r0{r}.srt", "ui_lines": [],
                                      "cues": [{"id": f"c{r}", "t_start": 0, "t_end": S, "events": [i for i in range(4) if evs[i]["region"] == r]}]}
                                     for r in (0, 1)]})
    doc = mk()
    doc["tracks"][-1]["cues"][0]["events"] = [0]           # 主轨只收 0；1 是同一块区域里被门挡掉的 UI
    doc["events"][1]["flags"] = []
    tracksio.validate(doc)
    check("契约：同一块区域可以只有一部分进主轨（按事件的 main 标，不按区域）", True)

    def broken(mut):
        d = mk()
        d["tracks"][-1]["cues"][0]["events"] = [0]
        d["events"][1]["flags"] = []
        mut(d)
        return raises(lambda: tracksio.validate(d), tracksio.SchemaError)
    check("契约：`regions[].panel` 只在非种子区域上", broken(lambda d: d["regions"][0].update(panel=True))
          and not broken(lambda d: d["regions"][1].update(panel=True)))

    def no_main(d, panel):
        d["tracks"] = [tr for tr in d["tracks"] if tr.get("kind") != "main"]
        d["provenance"]["main_track"] = ""
        for e in d["events"]:
            e["flags"] = [f for f in e["flags"] if f not in ("main", "main_doubt")]
            e.pop("main_why", None)
        if panel:
            d["regions"][1]["panel"] = True
    check("契约：没有主轨时任何区域都不许带 `panel`（没有主轨就没有面板判定）",
          broken(lambda d: no_main(d, True)) and not broken(lambda d: no_main(d, False)))
    check("契约：只带 main 的事件不许有 main_why；main_doubt 要有 main_why；main_why 只取约定的原因",
          broken(lambda d: d["events"][0].update(main_why=["edge"]))
          and broken(lambda d: d["events"][0].update(flags=["main", "main_doubt"]))
          and broken(lambda d: d["events"][0].update(flags=["main", "main_doubt"], main_why=["huh"]))
          and not broken(lambda d: d["events"][0].update(flags=["main", "main_doubt"], main_why=["edge"])))
    check("契约：main 标和主轨 cue 对得上；主轨没有 regions、band 键齐；旧的 band_merged 不认",
          broken(lambda d: d["events"][1].update(flags=["main"])) and broken(lambda d: d["tracks"][-1].update(regions=[0]))
          and broken(lambda d: d["tracks"][-1]["band"].pop("y0")) and broken(lambda d: d["events"][3].update(flags=["band_merged"])))
    check("契约：near_main 组的事件不带 main",
          broken(lambda d: d["events"][0].update(group="near_main", group_why=["edge"], main_why=["edge"])))

    n = offmain.apply(doc, "t", near={2: ["edge", "brief"], 3: ["short", "static"]}, strong={1: ["hud"]})
    g = {e["id"]: (e.get("group"), e.get("group_why"), e.get("main_why")) for e in doc["events"]}
    tracksio.validate(doc)
    check("near_main 最先判、group_why 和 main_why 都记原因；强信号挡掉的进 ui、group_why 带 gate:<信号>；组轨 near_main 排第一",
          g[2] == ("near_main", ["edge", "brief"], ["edge", "brief"]) and g[1][0] == "ui" and "gate:hud" in g[1][1]
          and [t["id"] for t in doc["tracks"] if t["kind"] == "group"][0] == "g-near_main" and n.get("near_main") == 2, g)
    doc["events"][3]["flags"] = ["ui_footprint"]
    offmain.apply(doc, "t", near={3: ["short", "static"]})
    check("带框位 UI 标的不进 near_main（照旧进 ui），重跑分组时旧的 main_why 清掉",
          doc["events"][3]["group"] == "ui" and "main_why" not in doc["events"][3] and "main_why" not in doc["events"][2])
    check("字幕稿里 near_main 排在 speech 前面", sorted(["scene", "speech", "near_main", "ui"], key=SC.group_rank) == ["near_main", "speech", "ui", "scene"])

    doc = mk()
    doc["tracks"][-1]["cues"][0]["events"] = [0]
    doc["events"][1]["flags"] = []
    got = sorted((tuple(e["id"] for e in it.events), it.main) for it in SC.tracks_items(doc, "all") if it.region == 0)
    check("同一块区域、同一条 cue 里一部分进主轨：主轨的和门挡掉的分开成条，`main` 各自对", got == [((0,), True), ((1,), False)], got)
    nomain = {**doc, "provenance": {}, "tracks": [t for t in doc["tracks"] if t["kind"] != "main"],
              "events": [{**e, "flags": []} for e in doc["events"]]}
    check("没有主轨时字幕稿条目全算主轨上的", all(it.main for it in SC.tracks_items(nomain, "all")))
    from flowocr.analyze import scriptmatch as SM
    ev_of = [[doc["events"][0], doc["events"][1]], [doc["events"][1]], [doc["events"][3]]]
    check("cue_main：按 cue 里的事件带不带 main 标判（同一块区域里门挡掉的那条 cue 不算主轨）；只喂主轨时全算",
          SM.cue_main([0, 1, 2], ev_of, doc) == [True, False, False] and SM.cue_main([0, 1], None, None) == [True, True])
