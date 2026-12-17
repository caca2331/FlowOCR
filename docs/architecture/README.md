# 架构说明

系统怎么分工、哪些行为必须成立、为什么这样设计。环境搭建与开发命令见 [开发指南](../dev-guide/README.md)，采纳规则与当前默认值见 [defaults.md](defaults.md)。

```text
视频 ─阶段 1 提取─▶ obs.jsonl ─阶段 2 分析─▶ <tag>-tracks.json ─阶段 3 输出─▶ SRT / 字幕稿 ─阶段 4 特效─▶ 叠加 ASS ─阶段 5 烧录─▶ 视频
      flowocr.extract           flowocr.analyze                 flowocr.output               flowocr.typeset         flowocr.burn
                                （建轨、匹配、回抠）            （导出器、预设）
```

五个阶段各有独立产物与入口：换预设不重跑匹配，换匹配器不重跑提取，改字幕稿不重跑阶段 3。
- 阶段 3 的字幕稿（`*.script.ass`）是人工编辑层，阶段 4 只读它、可反复重跑（[字幕稿与排版契约](script-ass.md)）。
- 阶段 5 只读阶段 4 的叠加 ASS 与源视频，人工改过的叠加 ASS 照样能烧；阶段 3 的叠加预设加 `--burn` 可把 3–5 连跑。
- 匹配器、输出预设、阶段 4 扩展效果均为用户可写的 Python 模块（`flowocr.extensions`）。

---

## 模块与文档

| 模块 | 职责 | 现行说明 |
| --- | --- | --- |
| `flowocr.extract.run_ocr2` / `run_groups` | 解码、采样、det/rec、复用判据、在线回抠证据 → obs | [pipeline.md](pipeline.md)、[defaults.md](defaults.md)、下文各节 |
| `flowocr.extract.framesource` / `framegrid` / `decode_*` / `supervisor` | 软硬解取帧、pts 时间桶、解码分片、硬解失败整段退回 | [帧身份与解码](#帧身份与解码) |
| `flowocr.hwdecode` | `--hwaccel` 按平台解析（`auto`）与各家硬解的 ffmpeg 写法，阶段 1 取帧和阶段 4 底板取色共用 | [硬解校验、重试与在线回抠](#硬解校验重试与在线回抠) |
| `flowocr.extract.ort_server` / `ortclient` / `recort` / `recpool` / `fast_det` / `detpost` / `trt_engine` / `coreml_ep` | ORT 推理服务、rec 组批、det 前后处理、TensorRT 与 CoreML 后端 | [推理服务](#推理服务) |
| `flowocr.extract.ocr_args` / `ocr_complete` | 唯一参数解析器与 obs 复用判据 | [obs 复用判据](#obs-复用判据) |
| `flowocr.analyze.build_tracks` / `uigate` / `align` / `offmain` / `textscore` | run → 区域 → 槽位 → 轨；UI/名牌/注音打标；对齐；非主轨分组；"不是字"打分 | [defaults.md](defaults.md)、[已知的坑](../dev-guide/pitfalls.md) |
| `flowocr.analyze.match` / `scriptmatch` / `matchers/` | 匹配器入口、`gametext`（含按游戏补丁 `PATCHES` / `cluster_patch`：默认 → 补丁 → CLI 显式）与 `naninovel` 匹配器 | [精确参考·原文匹配规格](../manual/reference/cli-and-matching.md#原文匹配精确规格)、[扩展契约](../manual/reference/extensions.md) |
| `flowocr.analyze.gamescript` / `gtdbundle` / `game_align` | `gtd-bundle/1` 文本包消费（核两种哈希、写包指纹）与用途 2 尺 | [artifacts.md](artifacts.md#剧本与游戏文本包gtd-bundle1-消费端)、[精确参考·文本包指纹](../manual/reference/cli-and-matching.md#游戏文本包完整性与指纹核对flowocr-gtdbundle) |
| `flowocr.analyze.refine_boundaries` | 建轨末尾用 obs `edge` 证据结算帧级起止（`--refine auto`，无独立 CLI） | [defaults.md](defaults.md)、[artifacts.md](artifacts.md#3-回抠只更新时间) |
| `flowocr.artifacts.tracksio` / `matchedio` / `srtio` / `evalkit` | 一级产物与字幕读写校验、评测自检 | [artifacts.md](artifacts.md) |
| `flowocr.output.export` / `script` / `layout` / `render` / `presets/` | 阶段 3 投影出 SRT / 字幕稿与 3–4 共用排版 | [artifacts.md](artifacts.md)、[script-ass.md](script-ass.md) |
| `flowocr.typeset`（`core` / `assfile` / `fx/` / `platecolor`） | 阶段 4：字幕稿 → 最终叠加 ASS、`restore`、扩展效果、底板取色 | [script-ass.md](script-ass.md)、`examples/fx_minimal.py` |
| `flowocr.burn`（`pipeline` / `encode` / `plates` / `inpaint` / `lamagraph`） | 阶段 5：底板原样烧或 LaMa 抹原文烧录 | [烧进视频（阶段 5）](#烧进视频阶段-5) |
| `flowocr.timeaxis` | 相对秒时间轴（容器起点、相对秒换算、mpegts seek 往前退），阶段 1/2/4/5 共用 | [帧身份与解码](#帧身份与解码)、[烧进视频（阶段 5）](#烧进视频阶段-5) |
| `flowocr.paths` / `provenance` | 唯一路径解析入口（代码根 / 数据根）；git HEAD、`+dirty`、代码指纹 | [开发指南](../dev-guide/README.md#在-worktree-里并行开发)、[验证与报数](../dev-guide/verification.md#追溯产物要能追溯到是哪一版代码产的) |

---

## 产物契约

机器侧一级产物只有一份 `<tag>-tracks.json`（匹配产物同理为 `*-matched.json`），读写只走 `flowocr.artifacts.tracksio` / `matchedio`，别的格式一律由阶段 3 从它投影（owner 2026-09-08/09）；人工编辑层是阶段 3 的字幕稿 `*.script.ass`，阶段 4 只读它、不回读阶段 2。

- 切分、常驻 UI 判定、主轨挑选结果都已写入 JSON，导出器只做投影、不重新判断。
- 过滤不删事件、只打标（文本 UI 权威清单为逐轨 `tracks[].ui_lines`），用途 1 与用途 2 共用同一份数据。
- 下游遍历 `tracks` 一律用白名单 `kind == "region"`（非区域轨装的是区域轨里已有的同一批 run）。
- 阶段 2 不写 SRT；要文件用 `flowocr-export`，程序里用 `tracksio.track_cues` / `main_cues`。
- provenance 已并进 JSON；命令行取值用 `python -m flowocr.artifacts.tracksio <tracks.json> main_track`，不自己 `json.load`。

完整数据结构与四条契约见 [artifacts.md](artifacts.md)，字幕稿与排版契约见 [script-ass.md](script-ass.md)。

---

## 帧身份与解码

### 时间轴与时间桶（`framegrid.py`）

- **帧身份即真实 PTS**：`t_us = round(pts_time × 1e6) − S`（整数微秒，`S` 为容器 `format.start_time`），播放器、阶段 1、阶段 4 底板取色与阶段 5 烧录共用同一条时间轴。换算只在 `framegrid.frame_key` 一处；obs 行没有帧号字段。
- **严格递增门**（`ptsclock.py`）：非有限 / 为负 / 不严格递增（同一 pts 出现两次）当场报错退出码 4；主路、辅路、分片合流各核一次。
- **时间桶选帧**：目标点 `T_k = k / f` 锚在 0，桶号 `floor((t + δ) · f)`（`δ = 1000.5 µs`）。桶号相对上一帧变化才入选（目标点及之后第一帧，同一帧只留一帧）。`--fps` 不要求整除帧率；缺口与 VFR 稀处记为空桶（`_meta.cells_skipped`）。ffmpeg `select` 与 Python 用同一串双精度表达式保证选同一批帧。
- **辅助流**：按"名义帧率 / k"（≤ `--aux-max-fps`）分桶，辅助桶或采样桶变化即入选，保证采样帧 ⊆ 辅助流。详见 [defaults-log.md 1.79](defaults-log.md#179-帧身份是帧自己的时间戳按时间桶取帧2026-11-23-owner-定帧身份计划)。
- **参考帧率** `_meta.src_fps`（`framesource.ref_rate`）：名义帧率在 `[平均帧率 × 0.999, 平均帧率 × 2]` 内取名义，否则取平均；仅用于下游容差与吞帧门，不决定帧身份。

### 窗口、PTS 校验与分片

- **窗口与 mpegts seek**：`--start` / `--end` 吸附到最近采样目标点，精确 seek 落在起点前 `δ + 1 ms`，保证窗口跑、`--workers N` 与整片取同一批帧。无索引容器（mpegts）seek 落晚或无帧时，`framesource.window_seek` 先试解一帧、落晚则按 2 s 起倍增往前退（同阶段 5 `timeaxis.seek_from`），前面多解的帧由 `select` 挡掉；落点没晚的容器（mp4、mkv、webm）seek 位置一字不改（守卫 `t_window_seek_mpegts`）。窗口尾靠 `-t` + `select` 收口，各路读到 EOF。
- **PTS 核对**：一律带 `-copyts`，从 `showinfo@main` / `@aux` 按序号 `n` 逐帧核对，撞号或丢行当场报错；开流时核前几帧 `pts × time_base` 与 `pts_time` 一致到 µs。
- **解码分片**（`--decode-shards`，单组默认关，多组共用广播解码时没给就按 2 路，Apple silicon 上推理走 GPU 时默认 2 路（[1.104](defaults-log.md#1104-apple-silicon-上默认两路分片硬解--decode-shards-没给就取-22026-12-16owner-定mac-accel-计划)：VideoToolbox 单会话卡 vp9 的墙钟），[defaults-log.md 1.18](defaults-log.md#118-解码分片--decode-shards默认关2026-09-24-默认开-2-路2026-12-10-owner-改回默认关)）：按关键帧切 `[kf, next_kf)`，合流时接缝同桶去重（`decode_shards.seam_drop`）；前提是容器逐帧带 pts 且解码 pts 等于包 pts（裸 h264 / AVI 这类缺 pts 的容器上可能不成立，现有素材碰不到）。

### 硬解校验、重试与在线回抠

- **硬解选择**：默认 `--hwaccel auto`，只按平台解析（不探硬件）：Apple silicon 上 `videotoolbox`（`-hwaccel_output_format videotoolbox_vld`，辅路 `scale_vt`），其余 `cuda`（NVDEC，辅路 `scale_cuda`）；config 记解析后的值，所以 `auto` 和显式写平台值在同一台机器上是同一组生效参数。Apple silicon 上显式给 `cuda` 在解析参数时报错。下面的校验与回退对两者一样（`flowocr.hwdecode`）。
- **硬解校验**（吞帧会被同桶下一帧顶上，故问源文件 `framesource.PacketIndex`，按 60 s 一段批量取包 pts、缓存）：
  1. 开跑前 `hwaccel_blocker` 试解起点后 4 个采样桶，核两路正常结束（只比 pts 时两路都出错交 0 帧会放行）与硬/软解 pts 列表一致；任一项不过即整段改软解并记 `_meta.hwaccel_blocked`。
  2. （只对 NVDEC）报申请解码面超 NVDEC 32 张上限时（面数 = 参考帧 + 余量 + 帧线程数，CPU 线程多的机器上不写重排上限的 h264 会碰上），按超出张数减 `-threads:v`（`surface_retry_threads`）重试一次，过则记 `_meta.hwaccel_retry`，之后一路、分片、广播解码的硬解 ffmpeg 都带这个线程数，不过改软解。没撞上的素材命令一字不改；`--workers N` 时各段各自试解，父进程把这两项按段合并。
  3. 中途空桶或帧晚于桶起点 > 1.5 参考帧间隔时查源包：源里有包即判吞帧（`HwaccelMismatch` → worker 退出码 75 → 外层监督者按进程树收尾清空后起软解重试，记 `_meta.hwaccel_fallback`），无包则放行。
  4. 分片下 2、3 两条在块内做；块尾由合流方探到块终点，块交出的第一帧在硬解路上另补一道（`decode_shards.block_first_eaten`）。
  5. 有前摇的 av1 硬解从文件头起解：`-ignore_editlist` + 整数 `setpts` 平移，试解再核像素。
- **在线回抠与辅助流**：阶段 1 在线量 `edge`（`--refine-fused` 默认开），阶段 2 `--refine auto` 只读证据结算、不开视频。空臂 `--refine-aux noop` 和 `_meta.edge.on = 0` 不算有证据（停在采样级），**有证据却一条都认领不到时非零退出**。没有开视频的离线测量，在线证据的质量由打字机真值把关。软硬解缩放器不同，其 `edge` 不等价、obs 互不复用。辅助流是整条管线最大的搬运方（300 s 540p 约 9.3 GB，采样流 1.87 GB），成本在搬运不在缩放；帧环按 `t_us` 做键，容量按时间跨度算，结算时候选时刻（含逐帧候选）先吸附到辅助流目标点再融合（防止零点几毫秒偏差拆散同意票；pts 精确素材差 < 1 µs，毫秒取整素材实测 ±0.67 ms）。
- **辅助写端生命周期**（改了才会出事的不变量）：
  - 连接与认证前登记可取消的单一 socket 所有者；MP 适配器只借用句柄，不负责关闭数字句柄。
  - 正常结束须排空并交付 PTS 结束标记；显式取消才可丢弃对应同伴的排队帧，不能伪造正常结束。
  - 广播同伴分别取消，全部离开才取消源。
  - 分片收尾串行登记清理错误、等待工作线程；清理失败通过错误消息交回调用方，并继续回收共享内存。
- **契约测试**：`tests/guards/extract.py` 的 `t_select_contracts`、`dev_tools/aux_identity_check.py`、`dev_tools/hw_retry_check.py`。

---

## 推理服务

### 资源预算与最坏情况读数

owner 2026-10-05 定预算（按 8 GB 卡常驻 1.5 GB 估）：**flowocr 显存 ≤ 6.5 GB**（设计目标，arena 上限 6144 MB，运行时不硬卡；没在 8 GB 卡上实测，owner 定放弃；超预算表现为 CUDA 溢到系统内存变慢、不报错；按空闲显存做运行时兜底 owner 定不做）、**私有内存之和 ≤ 8 GB**。以下为 2026-10-05 `jobcpu.py` / `resmon.py` 实测（显存含 ffmpeg 上界，1 GB = 1000 MiB）：

| 场景 | 显存（GB） | 私有内存（GB） |
| --- | --- | --- |
| quick 六段（1080p60，默认档） | ≤ 4.3 | ≤ 3.3 |
| 长片单趟（zzz 3.7 h，720p） | 5.35 | 3.1 |
| 4K（gi-s1 放大，默认档 / high 档） | 4.5 / 4.6 | 4.9 / 5.5 |
| 多组 4 组（wuwa-s2 5 min / wuwa 1080p 60 min） | 5.9–6.2 / 6.1 | 4.9 / 4.8 |
| 单组结构最坏（池满 + 双 rec 最宽满批 + det 批 4） | ORT 5.96，加 ffmpeg 约 6.7–7.1（超预算，owner 接受：真实素材碰不到） | — |
| 纯 CPU（gi-s1 60 s） | 0.7（仅硬解） | 1.9 |
| 阶段 2（523 k / 157 万条 obs） | — | 0.55 / 1.43 |

ORT 显存在长片上随历史最高并发需求与碎片逐级上涨，短片段会低估整片。

**Apple silicon**（owner 2026-12-14）：统一内存，GPU 占的也是系统内存，显存和内存分不开，所以只记一条总账：默认配置下整棵进程树的物理占用 ≤ 8 GB，让 16 GB 内存的 Mac 不换页（8 GB 内存的 Mac 不保证）。读数按各进程 `phys_footprint` 之和、0.25 s 采样取峰值（`dev_tools/macres.py`，经 `jobcpu.py`；采样会漏短暂尖峰，和 Windows 的 Job 峰值不是一个口径；Metal / CoreML 的分配是否全计进 `phys_footprint` 没核实）。M5 Pro 上 quick 六段：默认（CoreML + 两路分片硬解 + 批维梯子 `4,16`）5.0–6.1 GB，一路解码时少 1.1–2.1 GB，`--device cpu` 1.6–2.1 GB；阶段 5 `--inpaint`（gi-s2 600 s，default 档，单轮）CoreML 修补 + VideoToolbox 编码 1.76 GB、`--device cpu` 2.44 GB。`ioreg` 给的 GPU 占用是整颗 GPU 的（别的程序也在里面），不能当 flowocr 的读数。

### 共享服务、显存与引擎

- **只用 ONNX Runtime**：2026-10 已去 Paddle。det 读 ONNX 仓库 `inference.yml`，DB 后处理照抄 PaddleX（`detpost.py`），靠冻结输出 `tests/_oracle_*` 做回归。
- **单 worker 共用服务**：det 并进 rec 的 ORT 服务，多连接并发不加全局锁，靠 `--exit-on-stdin-eof` 自退出；附着客户端仅关闭自身连接与共享内存，发送退出消息失败时缓冲流与 socket 仍分别关闭。多组 / `--workers` 共用同一服务并按 `批 × 宽` 准入（[defaults-log.md 1.42](defaults-log.md#142-宽识别批封顶多组只起一个-ort-服务2026-10-05resource-计划)）。`--workers` 维持 1（owner 2026-09-19；`--workers 3` 整机 15.3 GB，因显存出局）。
- **显存共享模式**：
  - 默认 `--ort-share-mem`（[1.13](defaults-log.md#113---ort-share-mem2026-09-23-夜owner自由探索分批提交decode-buffer)）：同模型 session 共用进程级 CUDA arena 与一份权重，每形状约 50 MB，池上限 `--ort-max-sessions 64`（装得下一段素材的全部形状、不淘汰），这时 `ort_server --gpu-mem-mb`（默认 6144）才真是 arena 的总上限；配 `--ort-arena-extend same` + `--ort-cublas-ws :4096:1`（[1.41](defaults-log.md#141-ort-显存arena-按需扩---ort-arena-extend-samecublas-工作区---ort-cublas-ws-409612026-10-05resource-计划)）。共享权重的 CUDA 数据缓冲与服务进程同寿命；DLPack 元数据由 native OrtValue 单独拥有，以同一 CRT/libc 的原生 free 回收，不依赖 Python 回调或 keep 列表的销毁顺序；转换或拷贝失败只回收尚未发布的当前 CUDA 缓冲。
  - 回退 `--no-ort-share-mem`：每 session 独立 arena（~155 MB + 激活峰值），显存按形状线性涨，池限 12 并 LRU 淘汰；`gpu_mem_limit` 只管单个 session 的 arena，封住总量的是 session 数。
- **并发代价**：管线内单次 det/rec 比单独跑慢 2–5× 是多路并发提交换吞吐的正常代价，别拿单独跑的延迟推管线墙钟（[已知的坑](../dev-guide/pitfalls.md#单独跑的推理延迟不能当管线里的延迟)）。
- **进程内存**（2026-10-05 读数，分片开着时量；单组默认不分片少只解码进程、提交量少 ~2.2 GB，WDDM 下 CUDA 预留按 1:1 计提交量非物理占用）：ORT 服务 1.9–2.2 GB（另有约 1.7 GB 是映射的 CUDA 库文件，文件支撑、系统可回收，不计）、管线 0.3–0.7 GB（长片上随轨的状态涨）、回抠 0.1–0.2 GB（4K high 1.4 GB：帧环按帧数封顶）、ffmpeg 各 ~0.2 GB（4K 各 ~0.5 GB；硬解另占显存 ~0.3 GB，4K ~0.7 GB；分片时只解码进程 0.3–0.8 GB，预取按字节封顶 1 GB、4K 时 1.2 GB）。提交量整棵树单组约 10 GB、4K 12–13 GB、4 组 16.6 GB，主要是 CUDA 预留；8 GB 内存的机器要靠页面文件兜住提交量（2026-10-05 一趟采样，没在别的机器上核过）。
- **批边界**：批成本在 Paddle 批 16 / ORT 批 32 后趋平、同进程多线程不扩展——**该读数是合成裁剪与 Paddle 时期的，换引擎（如 TRT）须重量**。动态形状与补零见 [已知的坑](../dev-guide/pitfalls.md#ort-的动态形状)。

### TensorRT 后端（可选，装了默认走）

详见 [defaults-log.md 1.60](defaults-log.md#160-tensorrt-后端--backend-auto--trt-precision-fp32rec-池-1-个det-profile-上限批-42026-10-16-owner-定trt-后端计划)：

- **两段判定与回退**：客户端（`run_ocr2.trt_plan`）查库安装、`--backend`、自带模型与 ORT 版本；服务端（`ort_server.start_trt`）核 ORT 版本、载库、建引擎、算 CPU 参考、建 session 与自检。任一步失败则该模型整体回退 CUDA EP 按形状 session，原因按"哪一步：原因"记 `_meta.backend.models.<模型>.fallback`。服务端在 ready 行之前把进度和回退写成 `{"note": …}` 行，客户端转给用户。
- **缓存与并发锁**（`extract/trt_engine.py`）：服务端按文件路径载入它（服务可能跑在另一个解释器里，同 `recprep.py`，所以这个模块不能 import flowocr；库目录、引擎目录经命令行传）；缺引擎时在服务端那个进程里建，缓存名里的 ORT 版本因此和实际跑的对得上。缓存名 = 模型 sha256（ORT 自己只按图结构算哈希，换权重不换结构会误读旧引擎）+ TRT/ORT 版本 + 算力 + 精度 + 全部影响引擎的 EP 选项哈希；建到临时目录、冒烟过后再原子改名进 `engines/`（`.engine` 最后放）。多进程缺同一引擎时用**操作系统文件锁**排队（不用心跳锁，因 ORT 建引擎全程持 GIL）。
- **session 池与防静默降级**：ORT 1.29 同一个 TRT session 并发串行，故每模型建小池排队（排队时间算进 `session_ms`）；超 profile 或运行报错单次退 CUDA EP（记 `trt_oop` / `trt_err`，跑完有就警告）。GPU session 建时一律关 `enable_fallback=0` 防 ORT 悄悄回退 CPU 或往 stdout 管道打印杂字。TRT 布尔选项只认字符串 `'True'`/`'False'`，写错时整个 EP 静默退回 CUDA EP，所以 `make_session` 断言首选 provider 确为 TRT。
- **显存与起动自检**：每引擎单 profile（ORT 1.29 建得出多 profile 的引擎，跑的时候只用第一个）、按上限预留激活，显存为与素材无关的平线（`--gpu-mem-mb` 管不到 TRT workspace）。起动自检用入库合成图 `extract/trt_check.npz` 在 min/opt/max 三形状对 CPU 参考（浮点差 > 0.25 的元素 ≤ 0.5%，整数不一致 ≤ 2%）。多组 / `--workers` 共用同一服务时，各组 `_meta` 中的 `trt_oop` / `trt_err` 反映整个服务，`_meta.ort.<模型>.server` 记这个连接实际连的服务（接上的地址，或自己起的服务进程号），合并各段按它分组（同一服务取 max，不同服务相加）。

### CoreML 后端（Apple silicon）

Apple silicon 上 GPU 只有这一条路：`--device auto` / `gpu` 与 `--backend auto` 落到 ORT 的 CoreML EP（`--backend coreml` 同义），`--backend trt` / `cuda`、`--device gpu:N`（N > 0）、`--det-precision fp16` 在解析参数时报错（`ocr_args.resolve_gpu_backend`）；别的平台上 `--backend coreml` 报错。平台只按 `platform` 判（`ocr_args.gpu_ep`），不探硬件。Windows / Linux 上给推理服务的参数、provider 与 `config` 逐项不变（守卫按假平台核）。

- **每个形状一个定死维度的 session**（`extract/coreml_ep.py`，服务端按文件路径载入，同 `trt_engine.py`）：`MLProgram` + `CPUAndGPU`，喂 fp32 图，命名的动态维用 `add_free_dimension_override_by_name` 定死、`RequireStaticInputShapes=1`。动态形状的 CoreML session 没走 GPU 的快路径、图也切得碎（rec 13 个分区），定死后 det、rec 单次快约 5 倍。定死的个数由 `--ort-coreml-static-max`（默认 32，det、rec 合计，整个服务进程共用、发出去不收回）封顶，超出的形状走每个模型一个的动态形状 session。池子不按 LRU 淘汰（`--ort-max-sessions` 不看），CUDA 专用的共用 arena、共享权重、cuBLAS 都不建。形状数靠批维梯子压：`--ort-batch-ladder` 没给时取 `4,16`（[1.103](defaults-log.md#1103-apple-silicon-上-rec-批维梯子默认-416--ort-batch-ladder-没给就取2026-12-16暂按建议执行mac-accel-计划)：quick 集 36 → 19 种形状，墙钟少 6–20%），5 分钟一段 8–16 种，碰不到上限。CoreML 路径不降进程优先级（GPU 的活）。
- **建 session 是整段持 GIL 的**（ORT 的 python 封装）：冷编译 rec 一个形状约 3.7 s、命中缓存约 0.9 s，这期间推理服务里别的请求线程全停。所以预热（`--ort-warm`）在 CoreML 上是和推理抢时间的，Apple silicon 上默认关（[1.102](defaults-log.md#1102-apple-silicon-上默认不预热--ort-warm-没给就关2026-12-15暂按建议执行mac-accel-计划)：wuwa-s2 60 s 热缓存时开预热 26–27 s、不开 20 s；5 分钟 65 s 对 57 s；单趟、噪声没量）。
- **防静默降级**：`get_providers()` 给的是注册顺序，CoreML 一个节点都没分到时首位照样是它，所以建 session 时只把这个 session 的日志开到 INFO 级，fd 2 临时接到文件上，从里面取 CoreML EP 的分区那一行。定死的要节点 ≥ 99% 且分区 ≤ 2（det 276/276·1 个分区、rec 309/310·2 个分区），动态的另一道门（节点 ≥ 90%、分区 ≤ 16，暂定）；过不了门的形状退回 CPU EP，原因记 `_meta.ort.<模型>.coreml.why`。建 session 本身报错照常往外抛，`--device auto` 的试推理据此退回 CPU（`GPU_UNAVAILABLE_MARKS` 认"没有 CoreMLExecutionProvider"）。CoreML 上的试推理用素材的帧大小（320×320 那个形状之后用不上，白占一个定死名额）。
- **编译缓存**：`paths.coreml_root()`（`FLOWOCR_COREML` > 数据根的 `coreml/`）下按版本分一层（`ort<版本>-macos<版本>/`，工厂建起来时刷新自己那层、删掉 7 天没用过的别的版本那层，`coreml_ep.prune_stale`），其下每个 session 一个子目录，名字带模型内容 sha256 + 定死的形状 + EP 选项 + ORT 版本 + macOS 版本的哈希。ORT 自己的 `ModelCacheDirectory` 只按模型路径作键：同一路径不同定死形状会读到别的形状的编译结果，同一路径换了权重会静默给出旧权重的输出。
  - **瘦身**：编完删掉各分区编译前的源模型（`model/Data/`），rec 每个形状约 196 → 119 MB，命中后建 session 仍约 0.9 s、输出逐位相同。
  - ⚠ macOS 自己另有一层缓存 `~/Library/Caches/<进程名>/com.apple.e5rt.e5bundlecache`（进程名通常是 `python`；每个 rec 形状约 72 MB），按文件身份作键：改修改时间、删 `Data/` 都还命中，拷一份换回就不命中。所以不做透明压缩（`ditto --hfsCompression` 是拷一份换回）：它只再省约 33 MB/形状，换来下一次载入每个形状多约 2 s 重建这层缓存（wuwa-s2 60 s 那一趟 74 s，再下一趟 27 s），旧条目还留在系统缓存里。删 `coreml/` 不会清这层缓存，归 macOS 管。所以每个 rec 形状实际占盘约 119 + 72 MB。
  - **读不了的缓存**：命中时建 session 报错，或建好后拿全零输入试跑报错，就删掉这个子目录重编一次，原因记 `coreml.cache.why`。
  - **多进程**：每个子目录一把操作系统文件锁（`<子目录>.lock`），建 session、试跑、瘦身都在锁里。
- **`_meta`**：`backend.models.<模型>` 记 `coreml`、计算单元与格式，`backend.coreml` 是服务的说明（EP 选项、上限、缓存根、ORT / macOS 版本、两道门）。`ort.<模型>.coreml` 是服务端的累计计数：定死几个、几个退回 CPU、动态 / CPU 各调几次、分到 CoreML 的节点占比与分区数、缓存命中 / 冷编 / 重编 / 瘦身前后的盘。`ort.<模型>.shape_calls` 是每个输入形状调了几次（主连接与旁路相加，各段相加），各平台都记。
- **复用判据**：`--ort-coreml-static-max` 进 `NOISE_EQUIV`（同 `ort_max_sessions`，只决定哪些形状走定死的、哪些走动态的；两种 session 对 CPU EP 都是 fp32 量级的差，wuwa-s2 60 s 上全动态与默认文本 1827/1827 相同），只在 Apple silicon 上进 `config`。CoreML 对 CPU 留在 `device` / `backend` 的 `NOISE_EQUIV` 里，互相复用（owner 2026-12-16 定）：quick 六段观测 39772 行框全对上、文本改 59 行（0.15%），主轨六段逐条相同，打字机真值（两段 yuka、48 条）逐条相同；事件级约 5140 个里 CoreML 多 7 个、少 1 个（都是 UI 上的小字），文本差 3 条。

### CPU 回退（owner 2026-09-23：每个操作都要有 CPU 版）

- `--device auto` 在 GPU 上建模型并试推理一次：命中 `ocr_args.GPU_UNAVAILABLE_MARKS`（无 CUDA 库/无卡/驱动旧/架构不支持/运行库加载失败；Apple silicon 上是 onnxruntime 没带 CoreML EP）则整体退回 CPU 并记 `_meta.device_fallback`；GPU 可用但试推理报其他错（如显存不足）直接报错退出，不静默降级（2026-09-25）。`_meta.device_*` 记实际设备；CPU 版不求与 GPU 逐字一致、不求并发。
- CPU 上两条调度规则自动生效（2026-09-25）：rec 仅留 1 个在途（`--rec-inflight auto`，显式给数照给的）、不分形状建 session、不预热——CPU 的 det 和 rec 各自就能吃满物理核，多一个在途只是互相挤，按形状分 session 是 CUDA EP 才需要的；`--ort-spin off` 为 GPU/CPU 共同默认（[1.27](defaults-log.md#127-ort-线程池不自旋--ort-spin-off2026-09-25-owner-定gpu--cpu-一样perf-nightly-0925-报告)；三样叠起 gi-s1 60 s 72 → 44 s，生效的服务参数记 `_meta.ort_server_args`；证据仅一段 60 s 素材、一台 8 核机器）。

---

## obs 复用判据

驱动仅复用「跑完、pts 时间轴、`frame_key == "t_us"`、同一窗口、同一组解析后生效 `config`」的 obs（`flowocr.extract.ocr_complete`，参数解析唯一入口在 `ocr_args.py`，按解析后的生效值比，默认值翻了也拦）：

| 档位 | 行为 | 准入条件 |
| --- | --- | --- |
| `NON_PRODUCT` | 不写入 `config` | 不影响产物的输出类参数（路径、进度、时间线、trace） |
| `SCHEDULING` | 写进 `config`，**不触发重建** | 任何取值不改产物；入档前须 `obs_identical` 逐字节验过 |
| `NOISE_EQUIV` | 同 `SCHEDULING` | owner 定的噪声级等价，不是逐字节相同（owner 2026-09-23：资源/调度类对账后可直接入；改读哪帧的不算） |
| `ADDED_NOOP` | 仅豁免新旋钮的旧行为值 | 新增默认关旋钮，避免存量 obs 全量重建 |
| `REMOVED_NOOP` | 仅豁免已删旋钮的关闭值 | 已删旋钮的旧 obs 兼容 |

- `rec_engine` / `det_engine` 虽不再是选项，仍固定写入 `config` 作身份串（无此键的旧 obs 按 `paddle` 判差异；`det_engine` 默认 det + 官方 ONNX 走 `NOISE_EQUIV_IF`）。
- 改产物的旋钮一翻默认，磁盘上现成 obs 的 `config` 就对不上、驱动会一律重建——这是有意的。obs 头（`_meta`）只看 `config`，不记命令行原样（`argv`）。
- `video` 存可移植路径（数据根下相对、用户目录下 `~/…`），复用判据比之前两边都先换成这个形式；缺画面宽高的旧 obs 建轨直接报错要求重跑提取（2026-10-06）。
- 代码指纹不进复用判据；改"读哪一帧"的变更须自升标识作废旧产物（如缺 `_meta.frame_key = "t_us"` 的旧 obs 一律拒复用，原因写"帧身份是旧的帧号，重跑阶段 1"；建轨 `--refine auto` 报同样的原因退出，`--refine off` 照读（那条路只用 `t_us`），旧的 `tracks.json` 下游照读）。
- `--aux-max-fps` 不按原值比（60 fps 素材上 60 和 120 是同一回事），而是与 `--fps` 结合 `_meta.nominal_fps` 换算为生效桶，与 `_meta.sample_clock` / `aux_clock` 比较。

---

## 烧进视频（阶段 5）

两条路线：默认底板路线（单 ffmpeg `subtitles` 滤镜原样烧）与 `--inpaint` 路线（边解码边用 LaMa 修补阶段 4 标出的原文范围边编码，整片不进内存）。详见 [defaults-log.md 1.70](defaults-log.md#170-阶段-5-的默认烧录路线编码质量修补两档2026-10-31)。

- **只认标抹**：`FlowOCR Typeset` 带 `erase` 的稿（阶段 4 `plate_src=erase`）只抹 Effect 为 `fo-fx|erase` 的擦除标记（`Comment:` 行），`fo-fx|plate` 底板照画；不带的旧稿抹 `fo-fx|plate` 底板、底板不画。每帧取矩形与当前 `\clip` 之交，`\move` 按时段插值；转过的（`\org\frz`）按当前 `\fscx` 的宽转过去、再与 `\clip` 求交，得到一个凸多边形，掩码按它填、只贴它里面的像素（分组、露字、背景变化的判据按它的外接矩形），只有矩形时与不支持多边形之前逐像素相同。旧稿无标却含 `\p1` 绘图（旧阶段 4 产物）或带标却非整块矩形（做过底板取色）均直接报错，不静默漏抹（`burn.plates`）。
- **流式与内存**：inpainting 为解码 + 编码两 ffmpeg 进程经 bgr24 管道连接，读写各一线程、主线程只修补，两头队列各上限 4 帧。显存不随片长涨；内存随片长缓涨（libass 缓存 + mp4 索引与音轨约 23 MB/h；60 分钟比 10 分钟的峰值多约 10%，11 小时的整片没实测）。
- **精确色彩转换**：YUV ↔ RGB 按源色彩矩阵/范围转换（未标源高 ≥ 720 按 BT.709，否则 BT.601），输出帧标上同样的色彩信息；必须同时开启 swscale 的 `accurate_rnd`、`full_chroma_int`、`full_chroma_inp`（偏差压到 ±0.03 级，代价约 +6% 墙钟；只开 `accurate_rnd` 仍偏 ~0.65 级，只换矩阵不开三开关亮度反偏 −1.6 级；`zscale` 精度相同、精确转换多出的 CPU 少约四成但整条流水线墙钟不变，未采纳）。
- **原子写出**：先写 `<输出>.part`，成功再改名；失败或 Ctrl-C 删临时文件并终止两个 ffmpeg；输出指向源视频或 ASS 时报错。
- **时间基准与 mpegts 缺口**：
  - ASS 时间为减容器 `format.start_time`（`S`）的相对秒。inpainting 解视频带 `-copyts` 自行减 `S`；底板路线与 inpainting 取音轨不带 `-copyts`（免照拷音轨留在绝对时间），先各解一帧量出 0 点偏移，烧字幕（及换帧率）前加回相对秒、烧完减回输出轴，保证音画相对位置与源一致（不换帧率时差半帧以内；降帧率 30→15/20 fps 差 ≤ 1 输出帧，20 fps 实测 38 ms；升帧率未量上限）。`-ss` 相对 `S`。inpainting 成品 0 点取音轨与首帧较早者，音轨晚起步时推后音轨（以音轨为 0 的话开头的画面落到负时间戳，普通 mp4 的读法会把它们丢掉）；原始帧走管道丢了时间戳，第一帧的时刻另解一帧量出来，修补和烧字幕都从它起算。
  - 缺口：两路不带 `-copyts` 的 ffmpeg 一律带 `-dts_delta_threshold 1e9`（`pipeline.KEEP_GAPS`），否则 ffmpeg 会把中途超过 10 s 的时间戳跳变当断点拉平、断点后的字幕或声音错开缺口那么长；这个参数只对 mpegts 这类带不连续标记的容器起作用，mp4/mkv/webm 上产物逐字节不变。成品表现：底板路线为无帧空段（播放器停在断点前画面），inpainting 用重复帧填平。无索引容器 seek 落到起点后的下一个关键帧（实测晚 0.7–2 s，起点在最后一个关键帧之后时一帧都解不出），用 `timeaxis.seek_from` 按 2 s 起倍增往前退（最多退到 0），再剪回起点。守卫 `t_burn_offset` / `t_burn_gap` 覆盖合成片；真素材仅量过一段 30 s 60 fps 片，带前摇 av1、4K、10 bit/HDR 源尚未实测对账。
- **后端**：同阶段 1 规矩但不给开关——装 TRT 走 TRT EP fp16（引擎缓存与阶段 1 共用，`flowocr-trt remove` 一并清），未装走 CUDA EP fp32（显存池上限 2 GiB）并提示，无 GPU 走 CPU；fp16 出 NaN 的窗按需建 fp32 会话重算并在结尾报数。Apple silicon 上走 CoreML EP（LaMa 派生图换成 CoreML 收的写法、整张图进 CoreML，会话、编译缓存与防降级门同阶段 1 的 [CoreML 后端](#coreml-后端apple-silicon)），出 NaN 的窗用同一张图的 CPU EP 重算；编码器自动选择不含 VideoToolbox、落到 libx264，VideoToolbox 只能指定（`-allow_sw 0`，`-q:v` 越大画质越高，[1.105](defaults-log.md#1105-apple-silicon-上阶段-5-默认仍用-libx264videotoolbox-编码只能指定-qv-默认-722026-12-16owner-定mac-accel-计划)、[1.106](defaults-log.md#1106-apple-silicon-上阶段-5-的修补走-coreml2026-12-16暂按建议执行mac-accel-计划)）。
