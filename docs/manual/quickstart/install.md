# 安装与环境

装好 FlowOCR 只需要三样东西：`uv`、`ffmpeg` 和 FlowOCR 本身。

## 系统要求

| 项目 | 要求与建议 |
| --- | --- |
| 操作系统 | Windows 10 / 11（64 位）；Linux 已在 WSL2 Ubuntu 24.04（x86-64）上验证过，原生 Linux 未实测；macOS 14 及以上的 Apple silicon（M 系列）Mac，见[macOS（Apple silicon）安装](#macosapple-silicon安装)；Intel 芯片的 Mac 不支持 |
| 显卡（可选） | NVIDIA 显卡，驱动需 R580 或更新（推理库带 RTX 20 / GTX 16 至 RTX 50 系列原生代码）。没有 N 卡或驱动不够时会自动改用 CPU，结果照常可用，只是会慢一到两个数量级。Apple silicon 上默认走 CoreML（GPU），`[cpu]` 那份包就带着它（见[Apple silicon 上的 CoreML](../guide/tuning.md#apple-silicon-上的-coreml)） |
| 实测范围 | 目前在 Windows 10 + RTX 5070 Ti（驱动 610.62）与同机 WSL2 Ubuntu 24.04 上实跑过（CPU 路径在同一台机器关掉显卡测得），另在 macOS 26 + M5 Pro 上源码安装实跑过；其他显卡、老卡、真无卡机器和原生 Linux 未实测，欢迎开 issue 反馈。识别语言实际验证过日文与简体中文，英文仅零星试跑，日文竖排在 8 段片段上验证过 |
| 显存 | 默认设置下峰值约 4–5 GB（3.7 小时的长片约 5.3 GB；自选范围分 4 组同时跑（源码装的 `run_groups`）约 6 GB；这几个数是检测改半精度之前量的，现在少 0.5–1 GB）；没有 N 卡时不需要 |
| 内存 | 默认设置下约 3–5 GB（4K 素材约 4.9 GB，`--quality high` 约 5.5 GB） |
| 磁盘空间 | NVIDIA 版依赖约 2 GB（CPU 版约 0.3 GB），首次运行自动下载约 0.2 GB 识别模型；可选的 TensorRT 约 0.7–1.1 GB；Apple silicon 上 CoreML 的编译缓存连同 macOS 自己那层约 3 GB（首次运行时按需生成，素材种类多时更多）；另留产物空间 |
| ffmpeg | 必须。8.0 或更新的完整构建（如 gyan.dev 或 BtbN 的 full build），`ffmpeg` 和 `ffprobe` 都要在 `PATH` 上；更老的版本会警告，已知 6.1 在部分素材上取帧出错。构建里要有 `showinfo` 滤镜；能硬解时解码走硬解（NVDEC；Apple silicon 上 VideoToolbox），不能就自动软解。启动时会检查这些，缺了直接说缺什么 |

> Python 3.12 会由 `uv` 自动下载管理，不用自己提前装。

## Windows 安装

### 1. 安装 uv 和 ffmpeg

打开 PowerShell，运行下面两条命令（装完后**重开一个终端**，让环境变量生效）：

```powershell
winget install astral-sh.uv
winget install Gyan.FFmpeg
```

### 2. 安装 FlowOCR

按你的电脑有没有 NVIDIA 显卡二选一：

```powershell
# 有 NVIDIA 显卡
uv tool install "flowocr[nvidia]"

# 没有 NVIDIA 显卡（纯 CPU）
uv tool install "flowocr[cpu]"
```

如果你是第一次用 `uv tool`，再跑一句把命令目录加进 `PATH`，然后**重开终端**：

```powershell
uv tool update-shell
```

验证一下是否装好：

```powershell
flowocr-ocr --help
```

能正常打印帮助信息就说明装成功了。以后想升级，直接跑 `uv tool upgrade flowocr`；如果装错了版本，用 `uv tool install --reinstall "flowocr[cpu]"`（或 `[nvidia]`）换回来即可。

## Linux（WSL2）安装

Linux 下在 WSL2 Ubuntu 24.04（x86-64）上跑通过 CPU 和 NVIDIA GPU，产物和 Windows 上一致（只差噪音级的个别单字和框位置）。和 Windows 不同的地方只有三点：

1. **安装 uv**：`curl -LsSf https://astral.sh/uv/install.sh | sh`
2. **安装 ffmpeg 8.0+**：Ubuntu 自带的 `apt install ffmpeg` 是 6.1，版本偏旧。建议直接下载 [BtbN 的 Linux 静态构建](https://github.com/BtbN/FFmpeg-Builds/releases)（`linux64-gpl`），把解压出来的 `bin` 目录放进 `PATH`。
3. **WSL2 使用显卡**：在 Windows 宿主装好新版 NVIDIA 驱动即可，**不要**在 WSL 里再装 Linux 显卡驱动。

然后同样运行 `uv tool install "flowocr[nvidia]"`（或 `[cpu]`）和 `uv tool update-shell` 即可。

## macOS（Apple silicon）安装

M 系列芯片（Apple silicon）的 Mac 上，第 1 步的识别和解码、第 5 步的抹原文会用上芯片自带的 GPU 和硬件解码（CoreML、VideoToolbox），不用另装驱动。Intel 芯片的 Mac 不在适配范围内。从源码安装在 macOS 26 + M5 Pro 上走通过；推理库只提供 macOS 14 起的版本，更老的系统装不上。

整套工具都要是原生 arm64 的。x86_64 的程序在 Apple silicon 上会经 Rosetta 转译着跑：x86_64 的 ffmpeg 解码、编码都慢得多；推理库在 macOS 上只有 arm64 的版本，x86_64 的 Python 装不上。终端里 `uname -m` 要打印 `arm64`（打印 `x86_64` 说明这个终端开着 Rosetta）。

### 1. 安装 Homebrew、uv 和 ffmpeg

1. **原生 Homebrew**：按 [Homebrew 官网](https://brew.sh/) 的安装命令装，装好后 `brew --prefix` 应是 `/opt/homebrew`。如果是 `/usr/local`，那是 Intel 版的 Homebrew，用它装的 ffmpeg 是 x86_64 的，要换成装在 `/opt/homebrew` 的那套。
2. **uv 和 ffmpeg**：
   ```bash
   brew install uv ffmpeg-full
   ```
   要装 `ffmpeg-full`，不是 `ffmpeg`：第 1 步硬解要它带的 `scale_vt` 滤镜，第 5 步烧字幕要 `libass`，第 5 步自动寻优画质要 `libvmaf`，精简版的 `ffmpeg` 不全带这些。
3. **确认 ffmpeg 在 `PATH` 上、是 arm64 的**：
   ```bash
   which ffmpeg ffprobe                         # 都应在 /opt/homebrew/bin 下
   file -L "$(which ffmpeg)"                    # 应含 arm64
   ffmpeg -hide_banner -filters | grep scale_vt # 应有一行
   ```
   `which` 找不到时，是 Homebrew 没把 `ffmpeg-full` 链进 `/opt/homebrew/bin`（它被标成 keg-only），跑一次 `brew link --force ffmpeg-full`；之前装过精简版 `ffmpeg` 的，先 `brew unlink ffmpeg`。

### 2. 安装 FlowOCR

Mac 上装 `[cpu]` 那份：它带的推理库（`onnxruntime`）自带 CoreML，识别默认就走 GPU；`[nvidia]` 那份只有 NVIDIA 显卡用得上。

```bash
uv tool install "flowocr[cpu]"
uv tool update-shell     # 第一次用 uv tool 时跑，然后重开终端
flowocr-ocr --help
```

从源码装的同样选 `--extra cpu`（见[从源码安装](../guide/tuning.md#从源码安装想改代码或用开发工具时)）。

第一次跑第 1 步会慢一些：CoreML 要给每种输入尺寸编译一次模型，编好存进缓存（约 3 GB），之后再跑就快了，见[Apple silicon 上的 CoreML](../guide/tuning.md#apple-silicon-上的-coreml)。

## 推荐顺手装的两个免费软件

- **[Aegisub](https://aegisub.org/)**：用来打开并修改字幕稿（改译文、调时间轴、删多余行）。
- **[mpv](https://mpv.io/)**：用来挂载叠加 ASS 字幕直接预览效果（与最终烧录共用同一套 libass 渲染器；竖排英文随包字体的预览注意点见[精确参考·竖排文字底层细节](../reference/script-ass-editing.md#竖排文字col字体微调与限制)）。

> 需要离线安装模型包、指定代理镜像、或从源码安装来改代码？请看第二级的[数据目录、离线模型与源码安装](../guide/tuning.md#数据目录离线模型与源码安装)。

---

**下一步**：[第一次跑通](first-run.md)
