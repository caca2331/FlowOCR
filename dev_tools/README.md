# `dev_tools/` 工具清单

本目录放仍在维护的开发驱动、验证尺、对账脚本与发布工具；一次性实验放 `explore/`，生产代码放 `src/flowocr/`。

## 目录规矩

- **解释器与路径**：手敲 Python 命令走 `python dev_tools/pyrun.py ...`；bash 驱动统一 `CODE=$(cd "$(dirname "$0")/.." && pwd)` + `source "$CODE/dev_tools/pyenv.sh"` + `cd "$("$PY" -m flowocr.paths)"`。不要写死 `.venv` 路径或自己设 `PYTHONPATH`。
- **长任务纪律**：长任务运行期间不修改本目录文件、不修改正在运行的 `.sh` 脚本（见 [开发指南·长任务的纪律](../docs/dev-guide/README.md#长任务的纪律)）。
- **本地素材**：多数评测驱动依赖本地 `data/`（不随公开仓库发布），素材根由 `FLOWOCR_ARCHIVE` 或 `data/archive-root.txt` 指定（`archive.py`）；公开仓库用户可照写法换成自己的素材。
- **详细用法**：每个工具的具体参数和口径见其文件头 docstring / 注释；评测尺的计分协议见 [评测尺与真值口径](../docs/dev-guide/rulers.md)。

## 环境、运行与资源

| 工具 | 用途 |
| --- | --- |
| `pyrun.py` / `pyenv.sh` | 统一挑选本 checkout 或主 checkout 的 `.venv` 解释器并固定 `PYTHONPATH=$CODE/src`（`--which` 打印选用结果） |
| `archive.py` | 解析开发素材根路径（`FLOWOCR_ARCHIVE` 或 `data/archive-root.txt`） |
| `jobcpu.py` / `resmon.py` / `macres.py` | 整棵进程树 CPU 秒、内存峰值与 0.25 s 级按进程内存/显存画像（含 `gpu_bound_mb`）：Windows 用 Job Object；macOS 用 `macres.py` 按进程树采样，字段同名，内存是 `phys_footprint` 的采样峰值、GPU 是 `ioreg` 的整颗读数 |
| `residue_scan.py` | 探索前后快照与 diff，查项目目录外残留 |
| `ocr_progress.py` | 从 `obs.jsonl` 尾部 `t_us` 与 mtime 读长任务进度（不读块缓冲日志） |

## 守卫、文档、CI 与发布

| 工具 | 用途 |
| --- | --- |
| `check_docs.py` | 检查 Markdown 相对链接、标题锚点、plan 状态块；`--public` 检查公开文档不指向或提及私有路径 |
| `publish.py` | 按 `.publish.toml` 核对公开树（`check`）或从 `dev` 生成并发布公开分支 `main` |
| `public_tree.py` | 把指定提交剥离到 `tmp/public-tree/` 并在公开树里跑守卫与文档检查 |
| `ci_smoke.py` | 端到端冒烟：ffmpeg 生成 10 s 合成视频 → 提取 → 建轨 → 默认预设 → 底板烧录 |
| `ci_extensions.py` | 在非 editable 安装态验证 `examples/` 扩展加载与随包字体 |

## 样本集与 A/B 驱动

| 工具 | 用途 |
| --- | --- |
| `sampleset.sh` | 代表性片段验证驱动（`list\|quick\|evidence\|holdout2\|zh\|vertical\|fresh`；跑前先打总时长） |
| `ocr_ab.sh` / `ocr_ab_report.py` | 提取级多臂交错 A/B（墙钟 + 整树 CPU + 产物对账） |
| `head2head.sh` / `h2h_report.py` / `arm_table.py` | 五部整片头对头驱动、汇总与臂间表（含第 4 步 naninovel 覆盖表） |
| `reference/`（`match_ref.py` 等） | owner 早期写的参照匹配器，头对头用；它只吃单个 SRT，由 `feed_srt.py` 投影 |
| `gametext_eval.sh` / `gametext_report.py` | 游戏直播素材用途 2 驱动与按臂汇总 |
| `use2_arms.py` | 用途 2 多臂对照（`build_tracks → scriptmatch → game_align`，追加 `results.jsonl`） |
| `ui_share_ab.sh` | 常驻 UI 剔除一旋钮 A/B（异构切片，几十秒） |
| `arm_check.py` | A/B 跑前校验各臂解析后的生效配置是否撞车 |
| `run_full_ocr.sh` / `run_gamestream_ocr.sh` / `gamestream_tracks.sh` | 整片与游戏直播批量 OCR / 建轨驱动 |
| `regions_run.sh` | 自选范围（识别组）每组独立提取 + 建轨驱动 |
| `fetch_gamestream_slices.sh` / `prep_gamestream.sh` | 游戏直播切片获取与 av1→h264 预处理 |

## 体检、对账与契约测试

| 工具 | 用途 |
| --- | --- |
| `track_health.py` | 轨体检（条/h、cue 时长中位、逐字重复率、常驻短行占比；改完 `build_tracks` 先跑） |
| `usage1_health.py` | 用途 1 产物体检（只看产物，不看参照） |
| `main_invariants.py` | 检查 `flowocr-tracks/2` 主轨契约与 `near_main` / `main_doubt` 计数（违反退出码 1） |
| `tracks_identical.py` | 剥 provenance 后比两份建轨产物是否一致（先做 A/A） |
| `obs_identical.py` / `obs_diff.py` / `obs_textdiff.py` / `rec_engine_accept.py` | 观测逐字节对账、差异对比、文本分栏差与换 rec 引擎验收 |
| `arm_events.py` / `evpair.py` / `textkinds.py` | 跨臂事件级对账（IoU≥0.7 + 时间重叠）及共享配对/文本差异口径 |
| `ass_framediff.py` | 两份 ASS 经 libass 逐帧比像素（改 `\t` / `\fad` / 切段必跑；`--selftest` 复现两次回归） |
| `aux_identity_check.py` / `hw_retry_check.py` | 解码契约测试：同 `t_us` 同画面、硬解重试前整棵进程树退干净 |
| `compare_text.py` / `compare_timing.py` / `extra_entries.py` / `feed_srt.py` | SRT 文本/时间对齐比较、多出条目检查与匹配器喂入投影 |

## 评测尺与真值工具

| 工具 | 用途 |
| --- | --- |
| `evalset.py` | 结构化评测骨架（`build` / `run` / `compare`）：五把尺逐条配对、共同集合与判定转移矩阵 |
| `miss_detect.py` | 疑似漏字幕判断器（`gametext` 与 `naninovel --span-ref`）：按组 × 三档覆盖、定层与 B 清单 |
| `hit_delta.py` | 跨臂命中集合差（按三档拆）+ 重复认领 |
| `events_eval.py` / `sample_events.py` | 事件级真值抽样与按位置+文字打分器（含 `legacy` 对照模式） |
| `delivery_cases.py` | 交付病例打分器（量最终 ASS 或剔 UI 的 SRT） |
| `typewriter_eval.py` / `tw_sample.py` | 打字机四关键帧真值打分器与网格无关真值抽样 |
| `framegt_eval.py` | 逐帧转写字块真值对区域轨打分（分横排/竖排） |
| `fxsynth.py` / `fx_eval.py` | 文字效果合成样例生成与阶段 1–4 评测（含 `--replica` 复刻误差） |
| `h_ratio_ruler.py` / `slotpairs_relabel.py` | 聚类的尺多臂打分（逐对翻转清单）与盲复标工具 |
| `cue_shape.py` | 主轨切分与字幕稿形状量具（`run\|report\|overlay`） |
| `claim_audit.py` | 逐条列出打字机半截认领与改认长台词（`--frames` 抽帧） |

## 诊断、剖析、导出与预览

| 工具 | 用途 |
| --- | --- |
| `preview.py` | 叠加字幕预览视频生成（默认 120 s，CPU 烧录或 `--mode ass` 输出 mkv，可混入外置音轨） |
| `layout_export.py` | 从整场匹配产物导出游戏版式文件（`src/flowocr/analyze/layouts/<游戏>.json`） |
| `timeline_report.py` | 解析 `run_ocr2 --timeline` 各级时间线与 ORT 服务端等待对账 |
| `nsys_server.sh` / `nsys_report.py` | ORT 服务挂 Nsight Systems 采集与拆分（`overview\|runs\|stalls`） |
| `rec_window_replay.py` | 重放 `run_ocr2 --trace` 的复用判据因果轨迹（早期实验 `rec_window_sim.py` 把窗长高估了一倍多，勿拿其数） |
| `probe_gap_locate.py` / `match_probe.py` | 漏条位置归因与匹配器非循环配对导出 |
| `probe_band_layers.py` / `probe_slot_merge.py` / `probe_np_score.py` / `namelist.py` / `probe_ruby.py` / `probe_motion.py` | 分层/缝合/名牌（含角色名表辅助）/注音/运动诊断探针 |
| `predet_stop.py` / `audit7_reassign_probe.py` / `inproc_decode_probe.py` | predet 提前停止判据与保留的专项诊断探针 |
