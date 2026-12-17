# OCR 全流程的技术路径

这一页回答「默认跑一遍，每一段在做什么、哪些判据以采样间隔为单位」。
- 参数取值与依据只在 [defaults.md](defaults.md) / [defaults-log.md](defaults-log.md)，本页不抄第二份。
- 进程拓扑、帧身份（PTS）、推理服务与阶段 5 烧录的系统级约束见 [架构说明](README.md)；一级产物与字幕稿契约见 [artifacts.md](artifacts.md) 与 [script-ass.md](script-ass.md)。

```text
视频 ─(1) run_ocr2─▶ obs.jsonl（每行一框 + 在线回抠证据 edge）
     ─(2) build_tracks─▶ <tag>-tracks.json（唯一一级产物；末尾结算回抠至帧级）
                          ├─ 逐轨 SRT / main.srt（flowocr.output.export）
                          ├─ 字幕稿 *.script.ass（flowocr.output.script）─(4) flowocr.typeset─▶ 叠加 ASS ─(5) flowocr.burn─▶ 视频
                          └─ 匹配（flowocr-match → *-matched.json）→ 译文字幕 / 叠加；评测尺
```

默认路径**全屏扫、不排区、不预扫**（自选范围识别组为可选）。回抠无独立 CLI：测量在阶段 1 在线做，结算在阶段 2 末尾做；obs 没有证据就用默认设置重跑阶段 1。

---

## 1. 观测：`flowocr.extract.run_ocr2`

| 环节 | 默认做法 |
| --- | --- |
| 进程 | 监督者起 1 个 worker（`--workers 1`）：管线进程（默认单路 ffmpeg 解码；`--decode-shards 2` 时另起只解码进程）+ 回抠进程 + 1 个共用 ORT 推理服务（det/rec 同服务）。硬解出错整棵树收尾退回软解 |
| 解码 | ffmpeg（默认硬解 `--hwaccel auto`：NVDEC，Apple silicon 上 VideoToolbox；失败回退软解；`--device cpu` 只切推理，强制软解另给 `--hwaccel=`）按时间桶输出采样帧与 540p 灰度辅助流（采样帧 ⊆ 辅助流），帧身份为真实 pts `t_us`（[帧身份与解码](README.md#帧身份与解码)） |
| 检测 | 每采样帧全屏 det（`PP-OCRv6_medium_det` 官方 fp32 ONNX，长边 960；GPU CUDA EP 下默认派生 fp16，TRT 与 CPU 走 fp32），`fast_det` 前处理 + `detpost` 后处理，攒批与后处理重叠；`--small-text auto` 在粗检出现漏小字证据时对有证据的切块（1080p 是 2×2）按原分辨率补检并合并（`finedet`） |
| 框级复用 | `reuse_v2`：按文本类别分门、框宽门、链首跨空档；框内灰度相关过门则沿用文本、不送 rec，到期强制刷新；沿用错的由回补改写 |
| 按旧框补读 | 链断 ≤ `--reuse-probe`（2）采样点、原位无 det 框、像素相关 ≥ `--reuse-probe-corr`（0.3）且 ≥3 字链时，按旧框重读并写 `probe: true` 行（链的文本还在途时等它定了再决定；读空的不写；不进复用链与回抠，仅作阶段 2 断链续接证据） |
| 识别 | 仅新框 / 变化框 / 刷新框裁剪送 rec（`PP-OCRv6_medium_rec` 官方 ONNX），按目标宽收 320 倍数分桶组批、异步在途 |
| 在线回抠证据 | 辅助流上于链首 / 文本变 / 链断时量像素信号（首字 / 全字 / 消失证据窗），写入 obs 行的 `edge`；被回补改写的段证据作废 |
| 写出与完成契约 | 逐框流式写 JSONL，跑完改写首行 `_meta`；完成与否按下面的契约判，未跑完退出码 3，pts 非法退出码 4 |

**`_meta` 与完成契约**：
- `_meta` 记生效参数 `config`、帧身份标记 `frame_key`、采样 / 辅助流的生效桶、代码指纹、设备回退原因、`timebase = "pts"`（`-ss` 也按这条时间轴给）；`start_sec` / `end_sec` 记**请求**窗口供复用判据对账，`pts_first_sec` / `pts_last_sec` 记实际覆盖区间。
- `_meta.complete` 要求推进时长 ≥ 请求时长 × 0.98（µs：`advanced_us` 是最后一个采样帧所在桶的结束 − 窗口起点，`requested_us` 是窗口长、`--end 0` 时到容器时长），且辅助流没断：pts 对不上、或辅助流没盖到采样流的最后一帧时 `ocr_complete.aux_shortfall` 一票否决（不用 `aux_stopped_early`：它读到半帧才置，单看它分不出谁先断）。
- 驱动按 `complete` 决定跳过还是重跑。

**观测行格式**：`t_us, box, poly, text, conf, reused?, edge?, det?, det_score?`（`det: "fine"` 标小字补检，下游不读）；补读行为 `t_us, box, text, conf, probe: true, corr`（读 obs 作读数时一律跳过 `obsio.is_probe`）。

`det_score` 是检测模型给这个框的分数（保留 4 位小数，2026-12 起写；更早的 obs 没有它，照样有效、照样复用）：DB 后处理（`detpost.box_score_fast`）在 det 输入分辨率上取框（扩边之前的最小外接矩形）里文字概率图的均值，低于 `box_thresh`（读 det 模型自带的 `inference.yml`，默认 det 是 0.45）的框当场丢掉，所以写出来的都不低于它。沿用上一帧读数的行写的也是这一帧这个框的分；按 `--regions` 拆出的子框沿用原框的分；细检来的框是细检那一遍的分，拼缝并成一个框时取各段的最大。只记录、下游都不读（阶段 2 读 obs 只取 `obsio.RUN_FIELDS`）。

---

## 2. 轨：`flowocr.analyze.build_tracks`

1. **时间合并 `build_runs`**（观测 → run）：
   - 逐帧拼回 det 切碎的在场一行（`--rejoin-split`）；按文本相似度（`--sim`）与 IoU（`--iou`）配对到在场 run；打字机中间态单判（单侧生长 + 前缀 + 框高比门）；前缀加分要求短边 ≥ `--prefix-min`（3）字；断档容忍 `(gap_frames + 0.5) × frame_us`；文本多数投票；同帧两框不重复计入同一 run。
   - **断链续接**（`--bridge 2`）：同一行断 1–2 个采样点复现且空档每点有字还在证据（残片 / 合并大块 / 同框误读 / 补读行）时记录方案（残片之后紧接着整行回来、空档 0 个采样点的也记；1–2 字不续，HUD 数字常是真变了）；**在空间分组之后才应用**且只续同组两段，避免改动跨窗缝合。
   - **停着一跳拆静止**（`split_hops`）：续接后把一步整框跳超一字高并停住/回原位的在动 run 拆成静止段（归原组与行轨；拆完一跳前后有一段仍在动的不拆，那是连续运动），回抠后用 `seam_hops` 接上段界挪动轨迹（[defaults-log.md 1.94](defaults-log.md#194-在动的字停着一跳拆成几段静止的叠加里跟着走的字在采样点之间也跟着轨迹2026-12-10暂按建议执行)）。
2. **三层空间聚类**（run → 行轨 → 60 s 窗内区域 → 跨窗槽位）：
   - 行轨按中位质心；窗内按并查集（Δcy、x 重叠或中心对齐、字高比门；实验臂 `--region-assign seed` / `cap` 换成不传染的分配 / 给整块加几何上限）；跨窗 `stitch_slots` 按成员几何逐分量中位数缝合（横竖不互缝），收敛后重分配。
3. **打标（不删事件）**：常驻 UI 两条判据（文本 + cue 占比、框位 + 时间占比）、名牌（正文带上方、时长够、词表小、重复文本占比，按时间分窗）、注音 `ruby`（几何）。
4. **判读与主轨**：区域特征 → `label_region`（`noise` / `clock` / `static-overlay` / `text-wall` / `subtitle` / `dialogue-or-caption` / `ui-static` / `misc`）→ `primary_score` → `pick_main`（排名与接受分离：分数 > 0、标签可当主轨、没有在动才接受，接受不了就"没有主轨"）→ 区域给种子、成员逐 run 按主带定主轨（[defaults-log.md 1.95](defaults-log.md#195-主轨按-run-挑区域只给种子成员逐条定名牌拿主轨当参照2026-12-11owner-定)）。
5. **切分与落盘**：`--srt-mode segment`（按同屏行集合切段、"行只增不减"的相邻段并掉 + 同句不切开 `--cue-join on`）；框位 UI 与注音在切分前分离；< 150 ms 碎片丢弃；只写 `<tag>-tracks.json`（含 provenance），不写 SRT（见 [artifacts.md](artifacts.md)）。

---

## 3. 回抠结算：`flowocr.analyze.refine_boundaries`（建轨末尾，`--refine auto`）

不开视频，拿 obs 的 `edge` 证据配到全部区域的 run（整段文字效果与打字速度仅从 `subtitle` / `dialogue-or-caption` 统计，[defaults-log.md 1.65](defaults-log.md#165-回抠覆盖全部区域文字效果只从正文区域统计2026-10-24)）：

- **首字 / 全字**（`typewriter_fuse`）：多信号融合（OCR 中途外推、首字格出现、逐字格定稿稳健直线、尾字格定稿），记 `t_full_how`。
- **完全显示结束 / 完全消失**：结尾窗逐字格量字形对比度出 `t_full_end` 与 `t_end`（`t_end_how = curve | ncc`；窗尾仍在屏记 `open`，末段平移记 `moving` 留采样级终点）。量不到时留采样级。
- 结算后调用 `tracksio.refresh_cue_bounds` 只更新边界不改切分，最后落盘 `tracks.json`。

---

## 4. 哪些判据以采样间隔为单位

`frame_us = round(1e6 / sample_fps)` 不仅是量化精度，也是下表判据的**基本单位**。调整 `--fps` 前须逐条决定「保持帧数」还是「保持时间」，否则换 fps 等于同时修改十个默认。
（时间桶取帧下，不整除素材的相邻间隔差一个源帧、缺口处隔空桶，下游容差统一按 1.5 个名义间隔留余量。）

| 位置 | 现行（默认 2 fps） | 4 fps 下的变化 |
| --- | --- | --- |
| 观测时刻 | 仅在采样帧有值（回抠后为帧级） | 采样级量化 ±0.25 s → ±0.125 s |
| run 终点 | `t_end` = 末次观测 + 1 × `frame_us` | "末帧占满一格"时长减半 |
| 断档容忍 | `(gap_frames + 0.5) × frame_us`（默认 1 = 0 帧断档） | 同等掉帧时长更容易断 |
| 时间支持度 `n_obs` / `--min-obs` | 数采样点 | 票数翻倍 |
| 复用刷新 `--refresh-every` | 数采样帧（`reuse_v2` 下默认 32） | 刷新时间间隔减半（需定保策略还是保时间预算） |
| 滚动位移 `estimate_shift` | 每采样间隔位移 ≥ 4 px、12 px 网格 | 隐含速度阈值翻倍（按秒计） |
| 打字机增长 | 每帧可长十余字 | 每帧增长字数减半 |
| cue 终点容差 | `--cue-end-tol-frames 1.0` × `frame_us` | 0.5 s → 0.25 s |
| 回抠认领起点前一票 / 融合首字下界 | 1.5 个名义间隔内 | 时间窗口减半 |
| `usage1_health --sample-us` | 写死 `500_000` | 不改即量错 |

**绝对时间（不随 fps 变）**：`--window-sec 60`、碎片下限 150 ms、时长下限 0.3 s、`--ui-min-support 20`（数 cue）。

---

## 5. 成本热点与非默认功能

- **成本概览**：GPU 默认路径的主循环大半时间在等帧（2026-12-10 quick 六段，不分片时 `stage_sec.wait_frames` 占墙钟 50%–87%，[defaults-log.md 1.18](defaults-log.md#118-解码分片--decode-shards默认关2026-09-24-默认开-2-路2026-12-10-owner-改回默认关)）；管线里单次推理比单独跑慢是并发提交的正常代价（[单独跑的推理延迟不能当管线里的延迟](../dev-guide/pitfalls.md#单独跑的推理延迟不能当管线里的延迟)）；CPU 路径上 det 和 rec 各自就能吃满物理核（[CPU 回退](README.md#cpu-回退owner-2026-09-23每个操作都要有-cpu-版)）；辅助流是整条管线最大的数据搬运方（成本在搬运不在缩放）；建轨在 10 分钟切片秒级、3–5 h 整场分钟级，回抠结算 10 分钟切片 1–2 秒。
- **已实现但不在默认路径**：`predet_scan`（稀疏预扫候选区）、`--exclude-regions`、`--workers`（切段并行，缺口素材拒绝）、`--vote-independent`、`--mutual-x`、`--region-time-gate`（星铁补丁启用）、`--cluster learned / lines`。各自依据与状态见 [defaults-log.md §3](defaults-log.md#3-量过之后没有采纳的) 与 [§4](defaults-log.md#4-还没定的旋钮在默认关等证据)。
