# 常见问题与排错

按常见报错或现象分类整理，善用页面搜索（`Ctrl + F`）或文档站顶部搜索框直接搜报错关键词。

---

## 安装与命令行

### 找不到 `flowocr-ocr` 等命令
- 直接安装版（`uv tool install`）：多半是漏了 `uv tool update-shell`，运行一次然后**重开终端**。
- 源码安装版：还没激活虚拟环境，在仓库目录执行 `.venv\Scripts\activate`（Linux 用 `source .venv/bin/activate`），或者在命令前加 `uv run --no-sync`。

### 提示「没装推理后端（onnxruntime）」或「onnxruntime-gpu 和 onnxruntime 同时装着」
安装时必须从 `[nvidia]` 和 `[cpu]` 里**二选一**。重新覆盖安装即可：
```powershell
uv tool install --reinstall "flowocr[nvidia]"   # 或 "flowocr[cpu]"
```

### 找不到 `ffmpeg` / `ffprobe`，或提示缺 `showinfo` 滤镜
FlowOCR 需要完整构建的 ffmpeg 8.0+，且 `ffmpeg` 和 `ffprobe` 都在 `PATH` 中。Windows 运行 `winget install Gyan.FFmpeg` 后重开终端；Linux 建议下载 BtbN 的 `linux64-gpl` 静态构建并把 `bin` 加入 `PATH`。

### 第一次运行模型下载失败
默认从 Hugging Face 下载官方 ONNX 模型。连不上时，把环境变量 `HF_ENDPOINT` 设为镜像站再重试；完全无网的环境请看[离线安装模型](tuning.md#模型镜像与离线安装)（抹原文用的 LaMa 模型需按[离线准备 LaMa](burn.md#离线准备-lama-模型)单独拷过去）。

---

## GPU、CUDA 与 TensorRT

### 打印 `--device auto 退回 CPU：…`
说明当前环境无法启用 GPU 推理，具体原因就在冒号后面（常见：装的是 `[cpu]` 版、驱动低于 R580、没有 N 卡）。想用显卡请按提示修复环境；只用 CPU 跑的话忽略即可。

### 打印 `[设备] GPU 可用，但试推理出错——不退回 CPU…` 后退出
显卡本身可用但运行时报错（如显存不够或驱动异常）。程序故意不静默回退 CPU，以免掩盖问题。请按报错排查显存/驱动，或显式加 `--device cpu` 改用 CPU。

### 打印 `[后端] ⚠ --backend …：…，用 CUDA EP` 或 `退回 CUDA EP`
TensorRT 没用上（常见原因：没装 TensorRT、升级 FlowOCR 后配对版本变了、建引擎失败），程序已自动退回 CUDA 正常跑完。用 `flowocr-trt status` 查看状态；版本对不上时先 `flowocr-trt remove` 再 `flowocr-trt install`。

### 打印 `…次形状超出 TensorRT 引擎的范围` 或运行中 TensorRT 报错
通常是调大了 `--det-batch`（超过 4）或遇到异常输入尺寸，这几批已自动改走 CUDA，不影响结果。如果报错反复出现，请先加 `--backend cuda`，并把那一行日志发到 Issue。

---

## Apple silicon（Mac）

### 报 `--backend trt：TensorRT 只支持 NVIDIA 显卡` 或 `--hwaccel cuda 在 Apple silicon 上用不了`
命令是照 Windows 上的写法抄来的。Mac 上 GPU 只有 CoreML、硬解只有 VideoToolbox，不写这两个参数就是它们（`--backend auto`、`--hwaccel auto`）；`--det-precision fp16`、`--device gpu:1` 同理会报错。要全走 CPU 就 `--device cpu --hwaccel=`。

### 第一次跑特别慢，之后正常
CoreML 在给每种输入尺寸编译模型（每种约 4 秒），编好存进缓存，下一次直接用。升级 FlowOCR 或 macOS 之后的第一次跑也会重编。缓存在哪、占多大、能不能删，见[精确参考·Apple silicon（CoreML）底层细节](../reference/tuning-and-env.md#apple-siliconcoreml底层细节与校验)。

### 磁盘被 `coreml` 目录或 `com.apple.e5rt.e5bundlecache` 占了几个 GB
前者是 FlowOCR 的 CoreML 编译缓存（数据目录下），后者是 macOS 自己另存的一层（`~/Library/Caches/<进程名>/` 下，进程名通常是 `python`）。两处都可以直接删，代价是下一次跑要重新编译。

### 打印 `--device auto 退回 CPU：…没有 CoreMLExecutionProvider`，或开头那行 `[后端]` 不是 `coreml`
装的推理库不带 CoreML，或 Python 不是 arm64 的。按[macOS（Apple silicon）安装](../quickstart/install.md#macosapple-silicon安装)核一遍：终端里 `uname -m` 要是 `arm64`、装的是 `flowocr[cpu]`。

### 解码打印试解没过、改用软解
VideoToolbox 解不了的视频（比如 10 bit 的）会自动退回 CPU 软解，结果照常可用，只是 CPU 占得多。如果所有视频都这样，多半是 ffmpeg 不对：要 `/opt/homebrew` 下的 `ffmpeg-full`（带 `scale_vt` 滤镜、arm64），见[安装步骤](../quickstart/install.md#1-安装-homebrewuv-和-ffmpeg)。

### 第 5 步在 Mac 上用的哪个编码器，能不能用硬件编码
默认 `libx264`（CPU）。Mac 的硬件编码器同画质下文件明显更大，所以不进自动选择；想让烧录时 CPU 空闲一些，用 `--codec hevc_videotoolbox` 指定，画质参数的方向见[精确参考·烧录精确规格](../reference/cli-and-matching.md#烧录精确规格flowocr-burn)。

---

## 提取、建轨与旧版观测文件

### 第 2 步退出：`帧身份是旧的帧号，重跑阶段 1`
这份 `.jsonl` 观测文件是 1.0.0 或更早版本生成的。用当前版本默认参数重跑一次第 1 步再建轨即可；如果只想拿采样级结果不想重跑第 1 步，给第 2 步加 `--refine off`。

### 第 3 步、`flowocr-export` 或匹配报 `schema 不是 flowocr-tracks/2`
这份 `*-tracks.json`（或匹配产物引用的那份）是 1.0.1 或更早版本建的。观测文件不用重跑：用它重跑第 2 步，再重跑匹配和第 3 步。已经出好的字幕稿照旧能跑第 4、5 步。

### 第 2 步提示「obs 里没有在线回抠的证据…产物停在采样级」
观测文件太旧，或第 1 步关掉了回抠。此时字幕起止时刻停留在采样点（默认 0.5 秒一格），需要帧级精度请用默认设置重跑第 1 步。

### 第 2 步输出里没有 `←主轨`（提示没有主轨）
不代表没读到字，通常是因为字幕位于画面上半部分，而主轨默认只从画面中下部挑。第 3 步不给 `--preset` 时会只出全部区域的 `v-all.ass` / `v-all.script.ass`（没有主轨 SRT），或用 `flowocr-export` 导出后查看 `v-offmain-speech.srt` 和逐区域 SRT（见[没有主轨怎么办](outputs.md#提示没有主轨怎么办)）。

---

## 原文匹配与游戏文本包

### `没找到 <游戏> 的游戏文本包`
文本包没放进数据目录的 `gametext\`，或者 `--gametext` 指错了路径。跑 `flowocr-paths` 确认数据目录在哪，把 `.zip` 包放进里面的 `gametext\` 即可。

### `文本包 … 和清单对不上（sha256）`
包文件损坏或被改动过，重新打包或重新拷贝一份。

### `文本包 … 缺 …×ja`
这份文本包打包时去掉了日文；匹配需要日文原文，请换一份包含中日文的包。

### 提示 schema 版本不匹配（如 `不是 flowocr-gameref/7` 或 `给的是 flowocr-matched/7`）
这是旧版本生成的剧本或匹配产物。它依赖的轨道文件多半也旧了，按版本重跑：
- 观测是 1.0.0 及更早生成的：重跑第 1 步（只要采样级的时刻，也可以不重跑、第 2 步加 `--refine off`）；1.0.1 的观测直接用。
- 然后重跑第 2 步，游戏文本包路线再重跑 `flowocr-gamescript`，最后重跑 `flowocr-match`。

### `… 不是这一版的版式文件`
`--ctx layout=` 传入的版式文件格式不匹配，请换当前版本导出的文件，或加 `--ctx layout=none` 不使用版式文件。

---

## 字幕稿、特效排版与烧录

### 第 3 步报错：`字幕稿已经在（可能是改过的），不覆盖`
为了防止不小心冲掉你在 Aegisub 里改过的字幕稿，第 3 步默认不覆盖已有 `.script.ass`，一个文件都不写（默认预设的两份稿任一已在就整个拒绝）。改过的稿要出成品，照报错里列的命令对它直接跑第 4、5 步（`flowocr-typeset <稿>`、`flowocr-burn <x.ass>`）；确认要从产物重出请加 `--force`（会冲掉稿里的改动，改过的稿先另存），或用 `--outdir` 写到别的目录。

### 第 5 步报找不到源视频
源视频移动或改名了，在命令里补上 `--video <新视频路径>` 即可。

### 第 5 步 `--inpaint` 报 `invalid choice`
`--inpaint` 写到了 ASS 路径前面。正确写法是把 `--inpaint` 放在 ASS 后面：
```powershell
flowocr-burn out\v\v-cn.ass --inpaint
```

### 第 5 步 `--inpaint` 报底板取过色，或找不到打了标的底板
这份叠加 ASS 是旧写法出的（第 4 步开过底板取色，或是旧版第 4 步出的），第 5 步读不出要抹的范围。用当前版本重跑一次 `flowocr-typeset <字幕稿> --opt plate_src=erase` 再烧录即可。
