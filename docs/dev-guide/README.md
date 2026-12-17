# 开发指南

怎么搭环境、跑管线、做日常验证、让使用手册跟上改动、在 worktree 里并行开发以及遵守长任务纪律。

| 主题 | 文档 |
| --- | --- |
| 报数、A/B、墙钟与验证规矩 | [验证与报数](verification.md) |
| 各把评测尺与真值计分口径 | [评测尺与真值口径](rulers.md) |
| 踩过的坑与成立条件 | [已知的坑](pitfalls.md) |
| 系统分工、帧身份、推理服务与烧录契约 | [架构说明](../architecture/README.md) |
| 完整开发驱动与验证工具清单 | [`dev_tools/README.md`](https://github.com/caca2331/FlowOCR/blob/main/dev_tools/README.md) |

---

## 环境

一个 `.venv` 装全（ONNX Runtime + OpenCV + dev 工具），editable 安装当前 checkout；驱动脚本只认它。

### 前置依赖

- **[uv](https://docs.astral.sh/uv/)**：管理 Python 3.12 与全部依赖（`.venv` 内的 Python 不上 `PATH`）。
- **`PATH` 上的 `python`（或 `python3`，≥ 3.11）**：`dev_tools/pyrun.py`、`dev_tools/pyenv.sh` 用它挑选 `.venv` 解释器；`check_docs.py` 直接用它跑（经 `publish.py` 依赖 3.11 的 `tomllib`）。
- **`PATH` 上的 `ffmpeg` / `ffprobe`**：完整构建（见 [使用手册·安装与环境](../manual/quickstart/install.md#系统要求)）。

```powershell
uv sync --frozen --extra nvidia --group dev     # 建 / 更新 .venv（锁是 uv.lock；CPU 机器与 Apple silicon 用 --extra cpu）
```

### 运行时与模型要点

- **显式 `--group dev`**：`pyproject.toml` 设了 `default-groups = []`，`uv sync` 默认不装 dev 组。
- **推理只用 ONNX Runtime**：ORT 1.29（CUDA 13.0，运行库钉在 `pyproject.toml`，`.venv` 约 2 GB）。`ort_server.py` 自己调用 `preload_dlls()`，**不要把 CUDA 13 的 DLL 目录加进 `PATH`**（子进程继承后，ORT 每个新形状首跑会从 0.15 s 涨到 2 s，见 [已知的坑](pitfalls.md#别把-cuda-库目录塞进-path)）。
- **换 ORT 版本做 A/B**：设 `FLOWOCR_ORT_PYTHON=<另一 venv 的 python>` 将 ORT worker 钉到指定解释器。
- **模型管理**：OCR 的 ONNX 模型全用官方发布版（owner 2026-09-22；阶段 5 的 LaMa 是例外，采用 Hugging Face 上第三方转换版，owner 2026-10-31），由 `flowocr.models` 按钉死的 commit + sha256 取到数据根 `models/`（缺了管线自动取，也可手动 `python -m flowocr.models fetch`）。许可与改动说明见 `LICENSES/`。
- **TensorRT（可选，不进 `pyproject.toml`）**：`flowocr-trt install` 将版本与 sha256 钉死在 `src/flowocr/trt.py` 的库及引擎缓存装入数据根 `trt/<版本>/`（`FLOWOCR_TRT` 可改，worktree 共用主 checkout）。装好后 GPU 默认走 TRT，A/B 比 CUDA EP 加 `--backend cuda`；升级 ORT 时核对 `flowocr.trt.ORT_TRT`（[推理服务](../architecture/README.md#推理服务)）。
- **CoreML（Apple silicon）**：编译缓存在数据根 `coreml/`（`FLOWOCR_COREML` 可改，worktree 共用主 checkout），每个 session 一个子目录、随时可删；macOS 另在 `~/Library/Caches/<进程名>/com.apple.e5rt.e5bundlecache`（进程名通常是 `python`） 存一层、不随它删。A/B 量墙钟别拿冷缓存那趟比（首次编译每个形状约 4 s），见[CoreML 后端](../architecture/README.md#coreml-后端apple-silicon)。
- **游戏文本包（`gtd-bundle/1`）**：默认在数据根 `gametext/`；未建该目录且旁边克隆了 `game-text-data` 时，`explore/env.sh` / `env.ps1` 自动将 `FLOWOCR_GAMETEXT` 指到其 `out/`。

### 探索候选的隔离环境

一次性实验在 `explore/` 下独立建目录与 venv，缓存统一走 `explore/env.ps1`，目标是「删掉实验目录和 explore 的 `_cache/` 即完全干净」：

```powershell
. .\explore\env.ps1                                                # 将 HF_HOME / TORCH_HOME / UV_CACHE_DIR 指到 explore 的 _cache 目录（要 PaddleX 的实验自己设 PADDLE_PDX_CACHE_HOME）
uv venv explore\<name>\.venv                                       # 独立 venv，卸载 = 删目录
python dev_tools\residue_scan.py snapshot --label before-<name>    # 安装前后各拍一张，再 diff
python dev_tools\residue_scan.py diff --before before-<name> --after after-<name>
```

做不到「删目录即干净」的候选，须写明留在目录外的内容与清理方法。

---

## 常用命令

### 五阶段管线

各阶段 console script 见 `pyproject.toml` 的 `[project.scripts]`；开发与基线提取一律带 `--quality high`（驱动已内置，放 `$OCR_ARGS` 前）。

```powershell
# 阶段 1：视频 -> obs.jsonl（run_groups 支持自选范围多组同跑）
python dev_tools\pyrun.py -m flowocr.extract.run_ocr2 <video> --out <obs.jsonl> --quality high
python dev_tools\pyrun.py -m flowocr.extract.run_groups ...

# 阶段 2：obs -> tracks.json（唯一一级产物，不写 SRT）与匹配
python dev_tools\pyrun.py -m flowocr.analyze.build_tracks <obs.jsonl> --outdir <dir> --tag <tag>
python dev_tools\pyrun.py -m flowocr.analyze.match <tracks.json> --matcher gametext --ctx ref=<ref.json> --out <matched.json>

# 阶段 3：导出 SRT / 字幕稿（同名字幕稿存在时不覆盖、报错退出，重出加 --force；库调用照写）
python dev_tools\pyrun.py -m flowocr.output.export <tracks.json> --outdir <dir>                 # 逐轨 SRT（--main 只要主轨）
python dev_tools\pyrun.py -m flowocr.output.render <tracks.json> --preset script --opt keep=all --outdir <dir>
python dev_tools\pyrun.py -m flowocr.output.render <matched.json> --preset matched_srt --opt lang=cn
python -m flowocr.artifacts.tracksio <tracks.json> main_track                                   # 读一级产物走 tracksio，别自己 json.load

# 阶段 4：字幕稿 -> 最终叠加 ASS（可反复重跑；--restore 还原字幕稿）
python dev_tools\pyrun.py -m flowocr.typeset <x.script.ass> [--preset dev] [--fx <扩展效果>]
python dev_tools\pyrun.py -m flowocr.output.render <tracks.json> --preset dev --outdir <dir>    # 3+4 连跑（不给预设是 default：主轨、全部轨两份叠加加主轨 SRT）

# 阶段 5：叠加 ASS -> 视频（默认底板烧录；--inpaint [hq] 先抹原文；--start/--end 烧一段）
python dev_tools\pyrun.py -m flowocr.burn <x.ass> [--inpaint] [--start <秒> --end <秒>]
python dev_tools\pyrun.py -m flowocr.output.render <tracks.json> --burn inpaint --outdir <dir>  # 3+4+5 连跑（默认预设只烧主轨那份）
```

用户扩展（匹配器 / 输出预设 / 阶段 4 特效）入口契约见 `src/flowocr/extensions.py` 文件头，模板在 `examples/`；内置与用户扩展走同一条加载路径。

### 日常验证入口

完整工具清单见 [`dev_tools/README.md`](https://github.com/caca2331/FlowOCR/blob/main/dev_tools/README.md)。日常最常跑的命令：

```bash
python dev_tools/pyrun.py -m pytest                               # 共享层守卫，改完代码先跑（默认并行，本机约 70 s）；直接用系统 python 会带出依赖版本的假报错
python dev_tools/check_docs.py && python dev_tools/check_docs.py --public  # 文档链接、锚点与公开可见性检查
python dev_tools/publish.py check                                 # 公开树剥离核对（不写文件）
python dev_tools/track_health.py <x-tracks.json> --hours <h>      # 改完 build_tracks 先跑的主轨体检
python -m flowocr.output.timing_check <tracks|matched.json> [--opt …] [--json x.json]  # 字幕稿起止时间疑点（只读产物，秒级）
bash dev_tools/sampleset.sh quick                                 # 30 分钟代表性验证集（跑前先打总时长）
TAG=<臂名> B_ARGS="<旋钮>" bash dev_tools/ocr_ab.sh quick && python dev_tools/ocr_ab_report.py tmp/ab/<臂名>  # 提取级交错 A/B
python dev_tools/evalset.py run <清单.json> --arm <臂> --out <x.jsonl> && python dev_tools/evalset.py compare <a.jsonl> <b.jsonl>
python dev_tools/preview.py <tracks|matched.json> --preset dev [--opt lang=cn] [--start <秒>] --out <mp4>
```

**守卫组织**：pytest 收集，按领域分在 `tests/guards/`（`extract` / `smalltext` / `analyze` / `gametext` / `output` / `burn` / `infra`，评测工具的尺在 `fxeval`，共用辅助在 `_common.py`）；新增 `t_*` 函数自动收集，无需登记。 守卫里用 `check()` 记检查，一处挂了接着往下查；`tests/conftest.py` 在每个守卫跑完后把新增的失败判成这个用例失败，抛异常只挂自己。 按名挑用 `-k <名>`，调试加 `-n0`（默认 `-n auto`，上限在 conftest 的 `MAX_WORKERS`，那里记着各档的墙钟与内存，默认约 4.5 GB；有别的 flowocr 任务在跑时设环境变量 `PYTEST_XDIST_AUTO_NUM_WORKERS=2` 或加 `-n0`，免得两者合起来超出内存预算；本机上整套以低于正常的 CPU 优先级跑（`flowocr.priority.lower()`，worker 和 ffmpeg 子进程继承），只在 CPU 被争用时让路，设了 `CI` 的环境不降）；看耗时加 `--durations=10`。 守卫之间不共享状态：一个守卫用到的结果自己算，别靠同一进程里先跑的守卫往模块里攒（并行时它们在别的 worker 上）；并行墙钟的下限是最长的那个守卫，单个超过约 20 s 的，把互相独立的场景拆成几个 `t_*`。
`tests/_oracle_dbpost.npz`（40 张概率图、71 个框）和 `tests/_oracle_detspec.json`（7 种 det yml 写法）是 PaddleX 3.7.2 的冻结输出（2026-10-02，cv2 4.10.0、numpy 2.3.5），输入与输出一并冻结（cv2 升级会改输入，只存种子会让输入和期望一起失效）；重冻须在一次性 PaddleX 环境中进行，生成脚本在拦截 paddle import 时必须非零退出。

### CI 与发版

- **CI**（`.github/workflows/ci.yml`）：Windows + CPU、Linux + CPU、Apple silicon 的 macOS + CPU 三个 job（Linux 用 BtbN ffmpeg 8.1 静态构建，macOS 用 Homebrew 的 `ffmpeg-full`；这两个不打包、不查文档，macOS 也不跑装成包那一步）。除守卫与文档检查外，依次跑 `dev_tools/ci_smoke.py`、`uv build` + `twine check`、`dev_tools/ci_extensions.py`（全新非 editable venv 加载 `examples/` 扩展；本地复现可 `uv build --wheel` 之后 `--no-deps` 装进临时 venv）。另有一个 `docs-site` job 只做文档站的严格构建（`mkdocs build --strict`，命令同 `docs.yml`、不部署）：它在发布闸门里，死链、坏锚点在推 `main` 之前就拦住。
- **发版**（`.github/workflows/release.yml`，手动派发）：从 `main` 或 tag 构建并在全新 venv 跑离线冒烟（含一段 inpainting）；`target=release` 时建 GitHub Release 并传 PyPI。

---

## 使用手册跟着改

使用手册分三级。改了 CLI 参数或用户看得见的行为时，按级落：

- **精确参考**（`docs/manual/reference/`）是参数取值、默认值、文件格式与契约的准，先改这里。
- **完整指南**（`docs/manual/guide/`）写概念、怎么选和最常用的写法，完整规格链接到参考页；写到的事实要和参考页一致，两处都有的一起改。
- **快速上手**（`docs/manual/quickstart/`）只放最短路径，新参数一般不进。
- 新加参考页时，同步 `mkdocs.yml` 的导航、[文档地图](../README.md)和参考入口页的[按任务找参考页](../manual/reference/README.md#按任务找参考页)表。

---

## 在 worktree 里并行开发

日常开发在 `dev` 上，公开的 `main` 仅由 `dev_tools/publish.py` 生成；并行任务各开一个 worktree 槽位：

```bash
git worktree add .worktrees/<slot> -b <branch>
```

- **目录与数据隔离**：`.worktrees/` 已 ignore（`git clean -xdff` 会删掉它，单 `-f` 会跳过）。槽内没有被 ignore 的 `data/`、`out/`、`tmp/` 与 `explore/` venv。
  - **路径唯一入口**（`src/flowocr/paths.py`）：`CODE_ROOT` 指向当前 checkout，`data_root()` 在 linked worktree 里经 `.git` 文件解析回主 checkout（`FLOWOCR_DATA_ROOT` 可覆盖）。读 `data/` 一律走 `data_root()`，`explore/env.sh` / `env.ps1` 也把 explore 的 `_cache/` 指到数据根。
  - **解释器唯一入口**（`dev_tools/pyrun.py`）：优先选本 checkout `.venv`，没有则用主 checkout `.venv`，并把本 checkout `src` 排在 `PYTHONPATH` 最前（防止 `.venv` junction 导回主 checkout 代码）。Python 子进程工具用 `from pyrun import interpreter, code_env`；bash 驱动统一 `source "$CODE/dev_tools/pyenv.sh"` + `cd "$("$PY" -m flowocr.paths)"`（守卫强制检查）。
  - **后果**：槽里改完可以直接跑整片——跑的是槽里的代码，读写的是主 checkout 的素材与产物，provenance 的 `git_head` 记槽自己的 HEAD；槽里没有 `.venv` 也能跑。
- **删槽前必做**：
  1. 用 `git -C <slot> clean -xdn` 分诊被 ignore 的文件（`git worktree remove` 会静默删掉 ignored 文件）。
  2. 若槽内 `.venv` 是指回主 checkout 的 junction，**务必先拆 junction 再删槽**（PowerShell：`cmd /c rmdir <slot>\.venv`；Git Bash：`cmd //c rmdir <slot>\.venv`）。直接 `git worktree remove` 会顺着 junction 把主 checkout 的 `.venv` 删空。
- 上面的 `git worktree add` 从本地 HEAD 分叉；Claude Code 自己开的槽也从 HEAD 分叉，靠的是维护者项目设置里的 `worktree.baseRef: "head"`（不在公开仓库里，别处的 checkout 要自己设）。每次提交后报告当前分支与 commit hash。

### 只适用于 Claude Code

暂不用 `EnterWorktree` / `ExitWorktree`（其隔离守卫会拒掉大部分复合命令；守卫放宽后改回 `path` 形式）：会话留在主 checkout，用 `git worktree add` 开槽，合并回 `dev` 在主 checkout 执行 `git merge <分支>`。因为会话在主 checkout，相对路径、Bash 的 cwd、Grep / Glob 的默认搜索范围和自动加载的入口文件都是主 checkout 的，注意：

- 读写槽内文件用槽内绝对路径；搜索显式传 `path=<槽>`（不传时 Grep 搜不到 `.worktrees/`，Glob 会混列主 checkout 和槽的同名文件）。
- git 命令用 `git -C <槽>`。
- 在槽内跑命令用子 shell 包裹 `(cd <槽> && python dev_tools/pyrun.py ...)`：pyrun 按自己所在的 checkout 挑代码，`cd` 让脚本和数据的相对路径也按槽解析；括号让 `cd` 只在这一条命令里生效，避免主会话 cwd 切进槽导致删槽时报 Permission denied。

---

## 长任务的纪律

长任务指整片 OCR、头对头、多段样本集这类跑几十分钟以上的批处理。

1. **跑着的时候不改 `dev_tools/`、`explore/`，也不提交**（含文档提交）：provenance 的 `git_head` 记 HEAD，中途提交会让一批产物出现两个 `git_head`，中途改文件会让后半批带 `+dirty` 被 `h2h_report` 拒收。要改就等它跑完，或改完整体重跑。
2. **不改正在运行的 shell 脚本**：bash 边读边执行，中途改文件会从错位偏移继续读，导致虚假退出码与日志。
3. **看进度读产物，不读日志**：管道里 `grep` / `sed` / `awk` 写文件默认 4 KB 块缓冲（驱动一律加 `--line-buffered`）。查进度用 `dev_tools/ocr_progress.py`（读产物尾部 `t_us` 与 mtime）；读正在写入的文件大小用 bash `stat`（PowerShell 目录枚举曾报过 0 字节）。
4. **合回 `dev` 前确认主 checkout 无长任务在跑**，理由同第 1 条。
