"""文字效果评测（`dev_tools/fx_eval.py`）的尺：手写的小真值 + 手写的事件，钉住配对、拆散、四个关键帧与分档、效果判对、轨迹误差。
不渲染、不跑管线。"""
from __future__ import annotations

from guards._common import *  # noqa: F401,F403

FPS = 30


def _line(lid: str, text: str, track: list, kf: tuple, motion: str = "static", enter: str = "instant",
          exit_: str = "instant", group=None) -> dict:
    keys = ("first", "full", "last_full", "gone")
    return {"id": lid, "text": text, "lang": "ja", "font": "Noto Sans JP", "size": 64, "border": 3, "shadow": 0,
            "clip_rect": None, "enter": {"kind": enter, "ms": 0, "per_char_ms": None}, "exit": {"kind": exit_, "ms": 0},
            "motion": motion, "keyframes_us": dict(zip(keys, kf)),
            "keyframes_frame": {k: None if v is None else round(v * FPS / 1e6) for k, v in zip(keys, kf)},
            "motion_keyframes_us": {"enter_screen": None, "exit_screen": None, "starts": [], "stops": [], "corners": []},
            "track": track, "group": group}


def _truth(lines: list[dict], theme: str = "combo") -> dict:
    return {"schema": "fxsynth/1", "set": "guard", "clip": "g", "seed": 0, "video": "g.mp4", "width": 1920, "height": 1080,
            "fps": FPS, "duration_us": 15_000_000, "theme": theme, "degrade": {"crf": 0, "blur": 0},
            "background": {"kind": "solid", "source": None}, "content_rect": [0, 0, 1920, 1080], "lines": lines}


def _script(rows: list[tuple[str, str]]) -> str:
    head = ["[Script Info]", "PlayResX: 1920", "PlayResY: 1080", "", "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    return "\n".join(head + [f"Dialogue: 0,0:00:00.00,0:00:15.00,Body,r0,0,0,0,{eff},{{\\an5{tags}}}字" for eff, tags in rows]) + "\n"


def t_fx_eval() -> None:
    print("文字效果评测：配对、拆散、关键帧分档、效果判对、轨迹误差")
    import fx_eval as FX
    L1 = _line("L1", "こんにちは世界です", [[1_000_000, 100, 900, 700, 964], [3_200_000, 100, 900, 700, 964]],
               (1_000_000, 1_500_000, 3_000_000, 3_200_000), enter="typewriter", exit_="fade")
    L2 = _line("L2", "Moving text here", [[4_000_000, 0, 300, 400, 348], [6_000_000, 1000, 300, 1400, 348]],
               (4_000_000, 4_000_000, 6_000_000, 6_000_000), motion="translate")
    L3 = _line("L3", "ABCDEFGHIJKLMNOPQRSTUVWXYZ", [[8_000_000, 1920, 600, 5920, 664], [12_000_000, -4000, 600, 0, 664]],
               (8_000_000, 8_000_000, 12_000_000, 12_000_000), motion="marquee")
    events = [
        # 静止打字机：首字晚 1 帧、完全消失晚 3 帧，读错 1 个字
        {"id": 0, "text": "こんにちは世界てす", "t_start": 1_033_333, "t_full": 1_500_000, "t_full_end": 3_000_000,
         "t_end": 3_300_000, "t_end_how": "curve", "box": [100, 900, 700, 964], "flags": []},
        # 平移：轨迹整体往下偏半个字高，末段还在动（终点没量出）
        {"id": 1, "text": "Moving text here", "t_start": 4_000_000, "t_full": 4_000_000, "t_end": 6_000_000, "t_end_how": "moving",
         "box": [0, 324, 1400, 372], "flags": ["moving"],
         "boxes": [[4_000_000, [0, 324, 400, 372]], [5_000_000, [500, 324, 900, 372]], [6_000_000, [1000, 324, 1400, 372]]]},
        # 横滚拆成两段（框贴满屏宽、不动）
        {"id": 2, "text": "ABCDEFGHIJ", "t_start": 8_000_000, "t_end": 10_000_000, "t_end_how": "ncc",
         "box": [0, 600, 1920, 664], "flags": ["scrolling"]},
        {"id": 3, "text": "MNOPQRSTUVWXYZ", "t_start": 10_000_000, "t_end": 12_000_000, "t_end_how": "ncc",
         "box": [0, 600, 1920, 664], "flags": ["scrolling"]},
        # 同一时段、同样的字、在另一处（另一道弹幕）：空间门挡住，不串配 -> 幽灵
        {"id": 4, "text": "Moving text here", "t_start": 4_000_000, "t_end": 6_000_000, "t_end_how": "ncc",
         "box": [0, 900, 400, 948], "flags": []},
    ]
    script = _script([("fo:ev=0;tw=500", "\\fad(0,200)"), ("fo:ev=1", ""), ("fo:ev=2", "\\fad(300,0)"), ("fo:ev=3", "")])
    truth = _truth([L1, L2, L3])
    Ls = _line("Ls", "Moving text here", [[4_000_000, 100, 300, 500, 348], [6_000_000, 100, 300, 500, 348]],
               (4_000_000, 4_000_000, 6_000_000, 6_000_000))
    other_band = {"id": 9, "text": "Moving text here", "t_start": 4_000_000, "t_end": 6_000_000, "box": [750, 300, 950, 348],
                  "flags": ["moving", "scrolling", "marquee"],
                  "boxes": [[4_000_000, [0, 300, 1400, 348]], [6_000_000, [-200, 300, 1200, 348]]]}   # 整句虚框伸出条带，盖到真值那处
    check("配对的空间门用产出看得见的部分：横滚的整句虚框伸出它的条带、盖到条带外同高处的同文，不配",
          not FX.near(_truth([Ls]), Ls, other_band) and FX.near(_truth([Ls]), Ls, {**other_band, "box": [0, 300, 1920, 348]}))
    rows, cnt = FX.score_clip(truth, events, script)
    R = {r["item"]: r for r in rows}
    m1, m2, m3 = (R[k]["metrics"] for k in ("L1", "L2", "L3"))
    check("配对：各行配上的事件；同文另一道的事件不串配，记成幽灵",
          FX.pair_all(truth, events) == {"L1": [0], "L2": [1], "L3": [2, 3]}
          and cnt["metrics"] == {"幽灵": 1, "碎片": 0, "底图字": 0, "未标": 0, "误并": 0, "误并·同组": 0}
          and cnt["ghosts"][0]["id"] == 4,
          (FX.pair_all(truth, events), cnt["metrics"]))
    check("拆散：横滚那行配上 2 个事件，别的 1 个；字准 = 1 − 编辑距离 / 真值字数",
          (m1["n_ev"], m2["n_ev"], m3["n_ev"]) == (1, 1, 2) and abs(m1["acc"] - (1 - 1 / 9)) < 1e-3, (m1, m3))
    check("四个关键帧：首字晚 1 帧（≤1 档）、完全消失晚 3 帧（2–3 档）、全字和完全显示结束 0",
          (m1["first"], m1["full"], m1["last_full"], m1["gone"]) == (1.0, 0.0, 0.0, 3.0)
          and FX.bin_of(m1["first"]) == "≤1" and FX.bin_of(m1["gone"]) == "2–3" and FX.bin_of(4.0) == "4–10"
          and FX.bin_of(10.3) == "10+", m1)
    check("关键帧：终点没量出（moving）记未量出、不当数；最早那段没有 t_full 记未测；横滚的首末取最早 / 最晚的事件",
          m2["gone"] == FX.OPEN and m2["first"] == 0.0 and m3["full"] == FX.UNMEASURED and m3["last_full"] == FX.UNMEASURED
          and m3["first"] == 0.0 and m3["gone"] == 0.0, (m2, m3))
    check("效果判对：tw -> 打字机、\\fad 的 b > 0 -> 淡出；横滚看最早那段的进场、最晚那段的退场",
          (m1["enter_got"], m1["exit_got"], m2["enter_got"], m3["enter_got"], m3["exit_got"])
          == ("typewriter", "fade", "instant", "fade", "instant"), (m1, m2, m3))
    check("效果判对：≤2 个原生帧的淡入淡出看不出来，算即时（60 fps 下 33 ms 是即时、50 ms 是淡出）",
          FX.exit_of({"tw": False, "fad": (0, 33)}, 60) == "instant" and FX.exit_of({"tw": False, "fad": (0, 50)}, 60) == "fade"
          and FX.enter_of({"tw": False, "fad": (33, 0)}, 60) == "instant")
    check("运动判对：无标 -> 静止、moving 横向 -> 横移、scrolling -> 横滚；纵向位移大 -> 纵移；真值同一口径",
          (m1["motion_got"], m2["motion_got"], m3["motion_got"]) == ("静止", "横移", "横滚")
          and FX.motion_of([{"flags": ["moving"], "boxes": [[0, [0, 0, 10, 10]], [1, [5, 100, 15, 110]]]}]) == "纵移"
          and (R["L2"]["truth"]["motion"], R["L3"]["truth"]["motion"]) == ("横移", "横滚")
          and FX.truth_motion({"motion": "translate", "track": [[0, 0, 0, 10, 10], [1, 5, 100, 15, 110]]}, False) == "纵移",
          (m1["motion_got"], m2["motion_got"], m3["motion_got"]))
    check("轨迹误差：每个原生帧上偏半个字高 -> 中位 / 95 分位 0.5、覆盖 60/60；横滚两段接起来覆盖 120/120；静止的行不算",
          (m2["traj_med"], m2["traj_p95"], m2["traj_frames"], m2["traj_covered"]) == (0.5, 0.5, 60, 60)
          and (m3["traj_frames"], m3["traj_covered"]) == (120, 120) and "traj_frames" not in m1, (m2, m3))
    pts = [(t * 500_000, [x, y, x + 96, y + 48]) for t, (x, y) in
           enumerate([(0, 0), (0, 0), (0, 0), (100, 0), (200, 0), (200, 100), (200, 100)])]
    mp = FX.motion_points(pts, 48)
    conv = lambda us: FX.fr(us, FPS)  # noqa: E731
    check("运动关键帧：起动 / 停下取交界点本身（最后一个静止点 / 第一个停下的点），拐弯取夹角 > 15° 的点；±1 s 内一对一配，配不上记漏",
          mp == {"starts": [1_000_000], "stops": [2_500_000], "corners": [2_000_000]}
          and FX.match_times([1_200_000, 5_000_000], [1_250_000], conv) == [1.5, FX.LOST], mp)
    # 精确的起动点（1.2 s，原位）写进轨迹后误差是 0：短的运动段（1.2–1.25 s）按速度判，不因位移小被当成静止
    ex = [(0, [0, 0, 96, 48]), (1_000_000, [0, 0, 96, 48]), (1_200_000, [0, 0, 96, 48]), (1_250_000, [10, 0, 106, 48]),
          (1_750_000, [110, 0, 206, 48])]
    check("运动关键帧：精确的起动点写进轨迹，误差 0", FX.motion_points(ex, 48)["starts"] == [1_200_000], FX.motion_points(ex, 48))
    jit = [(1_000_000, [0, 0, 96, 48]), (1_016_667, [2, 0, 98, 48]), (1_500_000, [2, 0, 98, 48]), (1_533_333, [0, 1, 96, 49])]
    check("运动关键帧：相隔一帧、差 1–2 px 的框抖动不产生起动 / 停下 / 拐弯", FX.motion_points(jit, 48) == {"starts": [], "stops": [], "corners": []},
          FX.motion_points(jit, 48))
    # 精确拐点在采样点后 1 帧（60 fps）、这一小段只移 3.3 px（< 0.1 字高）：跟着前一段算在动，读出拐弯、不读出停下 / 起动
    cp = [(500_000, [0, 0, 120, 60]), (1_000_000, [100, 0, 220, 60]), (1_016_667, [103.3, 0, 223.3, 60]), (1_500_000, [103.3, 97, 223.3, 157])]
    check("运动关键帧：贴着采样点的精确拐点读成拐弯", FX.motion_points(cp, 60) == {"starts": [], "stops": [], "corners": [1_016_667]},
          FX.motion_points(cp, 60))
    # 静止碎片连成阶梯：真值 1 个起动，产出每一级一对起动 / 停下 -> 多报
    S = _line("S", "階段のように動く字", [[0, 0, 0, 400, 48], [1_000_000, 0, 0, 400, 48], [3_000_000, 800, 0, 1200, 48]],
              (0, 0, 3_000_000, 3_000_000), motion="translate")
    S["motion_keyframes_us"]["starts"] = [1_000_000]
    stair = [{"id": k, "text": "階段のように動く字", "t_start": t0, "t_end": t0 + 400_000, "t_end_how": "ncc",
              "box": [x, 0, x + 400, 48], "flags": []}
             for k, (t0, x) in enumerate([(0, 0), (1_400_000, 160), (1_900_000, 360), (2_400_000, 560)])]
    ms = {r["item"]: r for r in FX.score_clip(_truth([S], "translate"), stair, None)[0]}["S"]["metrics"]
    check("运动关键帧：阶梯形的静止碎片，产出里没配上真值的起动 / 停下记多报",
          ms["starts_extra"] == 2 and ms["stops_extra"] == 3 and len(ms["starts"]) == 1, ms)
    check("文本相容：碎片是整句的子串就配；≥5 字的碎片读错 1 个字也配；3–4 字的要精确；不相干的不配",
          FX.text_ok("今日はいい天気ですね本当に", "いい天気で")
          and FX.text_ok("今日はいい天気ですね本当に", "いい天氣ですね")
          and not FX.text_ok("今日はいい天気ですね本当に", "いい夫")
          and not FX.text_ok("今日はいい天気ですね本当に", "明日も雨が降る"))
    # 同一组反例的两行被同一个事件配上：误并，且算进同组
    G1 = _line("G1", "同じ場所の字幕", [[0, 100, 900, 600, 964], [2_000_000, 100, 900, 600, 964]], (0, 0, 2_000_000, 2_000_000),
               group="g1")
    G2 = _line("G2", "次の字幕が来た", [[2_000_000, 100, 900, 600, 964], [4_000_000, 100, 900, 600, 964]],
               (2_000_000, 2_000_000, 4_000_000, 4_000_000), group="g1")
    _, c2 = FX.score_clip(_truth([G1, G2], "negative"),
                          [{"id": 0, "text": "同じ場所の字幕次の字幕が来た", "t_start": 0, "t_end": 4_000_000, "box": [100, 900, 600, 964],
                            "flags": []}], None)
    check("误并：一个事件配上同一组的两行，误并 1、同组 1", c2["metrics"]["误并"] == 1 and c2["metrics"]["误并·同组"] == 1,
          c2["metrics"])
    # 相邻两条评论文本互相包含（「かっこいい！！」「かっこいい」），一个事件只归最像的那条；另一条没有自己的事件 -> 漏检，不算误并
    K1 = _line("K1", "かっこいい！！", [[0, 100, 500, 400, 534], [2_000_000, 100, 500, 400, 534]], (0, 0, 2_000_000, 2_000_000))
    K2 = _line("K2", "かっこいい", [[0, 100, 540, 330, 574], [2_000_000, 100, 540, 330, 574]], (0, 0, 2_000_000, 2_000_000))
    rk, ck = FX.score_clip(_truth([K1, K2], "negative"), [{"id": 0, "text": "かっこいい!!", "t_start": 0, "t_end": 2_000_000,
                                                          "box": [100, 500, 400, 534], "flags": []}], None)
    vk = {r["item"]: r["verdict"] for r in rk}
    check("配对：相邻行文本互相包含，一个事件只归最像的一行", vk == {"K1": FX.MATCHED, "K2": FX.MISSED} and ck["metrics"]["误并"] == 0,
          (vk, ck["metrics"]))
    # 同一次连续横滚的两句（在屏时段首尾相叠）并成一个事件：按一次滚动打分，不记误并
    M1 = _line("M1", "最初の文が流れていく", [[1_000_000, 1920, 900, 2720, 964], [5_000_000, -800, 900, 0, 964]],
               (1_000_000, None, None, 5_000_000), motion="marquee")
    M2 = _line("M2", "次の文も続いて流れる", [[4_000_000, 1920, 900, 2720, 964], [8_000_000, -800, 900, 0, 964]],
               (4_000_000, None, None, 8_000_000), motion="marquee")
    rm, cm = FX.score_clip(_truth([M1, M2], "marquee"), [{"id": 0, "text": "最初の文が流れていく次の文も続いて流れる", "t_start": 1_000_000,
                                                          "t_end": 8_000_000, "t_end_how": "ncc", "box": [0, 900, 1920, 964],
                                                          "flags": ["scrolling"]}], None)
    check("横滚：一次连续滚动的两句并成一行（id M1+M2），并成一个事件不记误并，字准 1、首末时刻 0",
          [r["item"] for r in rm] == ["M1+M2"] and cm["metrics"]["误并"] == 0 and rm[0]["metrics"]["acc"] == 1.0
          and (rm[0]["metrics"]["first"], rm[0]["metrics"]["gone"]) == (0.0, 0.0), (rm, cm["metrics"]))
    # 真实素材：首字出现在切片开头、完全消失在切片结尾的那一端不打（没标 clipped_start / clipped_end 也一样）
    real = FX.from_real({"schema": "fxreal/1", "clip": "r", "width": 1920, "height": 1080, "fps": 30, "duration_us": 10_000_000,
                         "time_res_us": 100_000, "theme": "marquee", "content_rect": [0, 0, 1920, 1080],
                         "lines": [{"id": "R1", "text": "abc", "lang": "en", "motion": "static", "enter": {"kind": "instant"},
                                    "exit": {"kind": "instant"}, "first_s": 0.0, "gone_s": 10.0, "boxes": [[1.0, 0, 0, 10, 10]]},
                                   {"id": "R2", "text": "abd", "lang": "en", "motion": "static", "enter": {"kind": "instant"},
                                    "exit": {"kind": "instant"}, "first_s": 2.0, "gone_s": 5.0, "boxes": [[3.0, 0, 0, 10, 10]]}]})
    kr = [(L["keyframes_us"]["first"], L["keyframes_us"]["gone"]) for L in real["lines"]]
    check("真实素材：切片开头 / 结尾一个时刻精度以内的一端不打", kr == [(None, None), (2_000_000, 5_000_000)], kr)
    # 静帧底图上的字：正片和底图版在不同时段读到，同处同字 -> 底图字；平移底图差 1 s 以上 -> 幽灵
    B = _line("B", "上に流れる字幕", [[0, 100, 900, 600, 964], [2_000_000, 100, 900, 600, 964]], (0, 0, 2_000_000, 2_000_000))
    bge = [{"id": 0, "text": "大", "t_start": 0, "t_end": 20_500_000, "box": [849, 277, 1004, 461], "flags": []}]
    ev = [{"id": 0, "text": "大", "t_start": 27_500_000, "t_end": 30_000_000, "box": [860, 286, 996, 453], "flags": []}]
    cb = {k: FX.score_clip({**_truth([B]), "background": {"kind": k, "source": "x", "video": "x.bg.mp4"}}, ev, None, bg_events=bge)[1]["metrics"]
          for k in ("still", "pan")}
    check("配不上的事件：静帧底图上同处同字不看时间记底图字，平移底图差 1 s 以上记幽灵",
          (cb["still"]["底图字"], cb["still"]["幽灵"], cb["pan"]["底图字"], cb["pan"]["幽灵"]) == (1, 0, 0, 1), cb)
    import fxsynth as SY
    from types import SimpleNamespace
    bad = [(fps, ms) for fps in (25, 30, 60) for ms in range(0, 30_000, 7)
           if (SY.Builder.snap(SimpleNamespace(fps=fps), ms) * fps) % 1000 == 0]
    ff = [(fps, ms) for fps in (25, 30, 60) for ms in range(0, 3_000, 3)
          if not (SY.render_ms(n := SY.first_frame(ms, fps), fps) >= ms and (n == 0 or SY.render_ms(n - 1, fps) < ms))]
    check("合成器：ASS 时刻都避开帧时刻；first_frame 是 render_ms ≥ 时刻的最小帧", not bad and not ff, (bad[:3], ff[:3]))
