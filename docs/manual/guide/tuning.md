# 调优、加速与离线部署

默认参数已经能应付大多数视频。如果你需要更高的时间精度、更快的处理速度、识别极小字或局部画面、换识别语言，或者在无网环境运行，查这一页就够了。

---

## 精度与速度档位（`--quality`）

第 1 步 `flowocr-ocr` 提供三档预设：`--quality high | default | fast`（默认 `default`）。

| 档位 | 起止时间精度 | 特点与适用场景 |
| --- | --- | --- |
| `default`（默认） | 精确到 1–2 帧 | 速度与精度均衡，日常推荐 |
| `high` | 精确到单帧 | 辅助流帧率最高，最准，略多占 CPU 与内存 |
| `fast` | 略粗 | **每秒只读 1 帧文字**，显示不到 1 秒的短字幕可能会漏，适合只求快、不在意短字幕的场景 |

具体展开的参数可用 `flowocr-ocr --help` 查看；显式传入的 `--fps`、`--aux-max-fps`、`--refine-scale` 会覆盖档位默认值。

---

## 设备切换：GPU、CPU 与软解

`--device auto`（默认）会自动检测可用的 GPU：NVIDIA 显卡上走 CUDA（装了 TensorRT 优先走 TensorRT），**Apple silicon 上默认走 CoreML（GPU）**。显卡不可用时自动退回 CPU 并打印原因；显卡可用但试推理报错（如显存不足）会直接退出，确认要切 CPU 请显式加 `--device cpu`。

解码默认自动启用硬解（NVIDIA 走 NVDEC，Apple silicon 走 VideoToolbox），硬解不了（如 10 bit 视频）自动退回软解；要连解码也强制软解加 `--hwaccel=`。

### Apple silicon 上的 CoreML

Apple silicon 的 Mac 上，`flowocr[cpu]` 自带 CoreML，识别默认就走 GPU，文字读数与 CPU 路径可互相复用。首次运行会为每种输入尺寸编译一次模型（每种约 4 秒），编好存入缓存（FlowOCR 自己的一层加 macOS 另存的一层，30 分钟、6 段的测试集合计约 3 GB），之后再跑就会快很多（M5 Pro 上同一测试集，CPU 耗时约为 CoreML 的 1.6–3.4 倍，比的是一路解码、批大小按 2 的幂的 CoreML；内存峰值 CoreML 约 5–6 GB，CPU 约 1.6–2.1 GB）。

CoreML 缓存路径、`--ort-coreml-static-max`、`--ort-batch-ladder`、`--decode-shards` 与平台禁用参数清单见[精确参考·Apple silicon（CoreML）底层细节](../reference/tuning-and-env.md#apple-siliconcoreml底层细节与校验)。

---

## TensorRT 加速（可选）

有 NVIDIA 显卡时（Windows / Linux x86-64），可额外安装 NVIDIA TensorRT 加速第 1 步检测/识别（整趟快约 6%、处理部分快约 11%）和第 5 步 `--inpaint` 抹原文（快约 2 倍以上）。不装照常用 CUDA，装完即自动生效，用不上时自动退回 CUDA。Linux 只在 WSL2 上验证过。

```powershell
flowocr-trt install   # 按本机显卡算力下载 TensorRT 库（约 0.3–0.7 GB）并建默认引擎（约 1.5–3 分钟）
flowocr-trt status    # 查看库、显卡算力、引擎缓存与旧版本
flowocr-trt remove    # 卸载全部 TensorRT 库与引擎缓存
```

TensorRT 是 NVIDIA 专有软件，不随 FlowOCR 分发，下载使用即表示接受 [NVIDIA TensorRT 许可协议](https://docs.nvidia.com/deeplearning/tensorrt/latest/reference/sla.html)（另见 [TensorRT-NOTICE](https://github.com/caca2331/FlowOCR/blob/main/LICENSES/TensorRT-NOTICE.md)）。`--backend`、`--trt-precision`、离线 wheel 安装与显存细节见[精确参考·TensorRT 底层细节](../reference/tuning-and-env.md#tensorrtnvidiawindows--linux-x86-64底层细节)。

## 解码分片（`--decode-shards`）

第 1 步在 NVIDIA / CPU 上默认一路解码（高端 N 卡传 `--decode-shards 2` 可再提速约一成，中低端卡可能变慢）；Apple silicon 走 CoreML 时默认两路分片（VP9 提速最明显，不想要加 `--decode-shards 1`）。详见[精确参考·通用设备与解码参数](../reference/tuning-and-env.md#通用设备与解码参数)。

---

## 小字检测（`--small-text`）

默认检测会把 1080p 画面缩一半再找字，文档面板或 HUD 里行高十来像素的小字容易漏。第 1 步用 `--small-text` 控制补检策略：

- `auto`（默认）：粗检怀疑某块漏了小字时，自动按原分辨率切块补检。普通字幕几乎不触发（耗时仅多约 3%），能接住文档面板等**成片**小字，但接不住孤零零的一行 9–10 像素小字。
- `on`：每帧全图切块补检，几乎不漏，耗时约翻倍。满屏小字或要抓零散 HUD 小标注时用。
- `off`：关闭补检。

> 如果小字固定在画面某个角落，也可以用下面的 `--regions` 只框出那一块——框出来长边不超过 960 像素时，检测本来就会按原分辨率看，既准又快。1080p 下行高小于 8 像素的字三档都读不到。

---

## 只识别画面的一部分（`--regions`）

第 1 步支持通过 `--regions <配置.json>` 划定识别区域、挖掉干扰区（主播摄像头、聊天栏）或限定生效时段（如跳过片头），还可以在同一份配置里拆出多组互不影响地识别。最小的例子：

```json
{
  "groups": [
    {
      "name": "subs",
      "rects": [
        {"box": [0, 70, 100, 100]},
        {"box": [80, 70, 100, 80], "neg": true}
      ]
    }
  ]
}
```

`box` 是 `[左, 上, 右, 下]`，单位是画面宽高的**百分比（0–100）**；上面表示「取底部 30% 画面，但挖掉这一条右上角的一小块」，`"neg": true` 表示排除区。存成 `regions.json` 后这样用：

```powershell
flowocr-ocr video.mp4 --out out\v\v.jsonl --regions regions.json
```

不想手写 JSON？直接用自然语言让 AI Agent 替你生成配置（见[让 AI Agent 替你调用 FlowOCR](use-with-agent.md#4-自然语言生成---regions-局部识别配置或主播画中画---viewport)）；完整 JSON 格式与多组语义见[精确参考·局部识别 JSON Schema](../reference/tuning-and-env.md#局部识别--regionsjson-schema-与多组运行)。

---

## 识别语言（`--ocr-lang`）

默认模型已经覆盖**简体中文、繁体中文、日文、英文**，以及德、法、西、葡、意、土、印尼等常见拉丁字母语言。

- **韩语 / 俄语 / 泰语**：第 1 步加 `--ocr-lang ko`、`ru` 或 `th`，用到时会自动下载对应语言模型（各约 8–13 MB；它们都兼认英文字母与数字，但不认汉字和假名）。
- **自动检测语言**：`--ocr-lang auto` 会下载这三个模型（共约 29 MB），开跑前抽帧判断整部视频的语言，判不出时退回默认模型。
- 越南语目前没有官方覆盖模型。

---

## 画面注音、主轨范围与动态文字

- **日文汉字上方的假名注音（振り仮名）**：第 2 步默认按位置标出并从主轨与匹配输出中隐藏（`default_all` 和 `dev` 照画）。偶尔误藏任务栏短标题时可先看 `default_all` / `dev`，或加 `--no-ruby-mark` 关闭。（这是画面识别的注音，与[剧本自带的 Ruby](matching.md#剧本里的样式与-ruby) 不同。）
- **主轨范围微调**：第 2 步会自动过滤纯数字、血量、常驻短字等非台词，像台词但未进主轨的归 `v-offmain-near_main.srt`。需要放宽或收紧主带范围可调 `--main-band*`。
- **在动的字（横滚 / 弹幕 / 平移）**：第 2 步默认追踪移动中的文字，第 4 步跟着轨迹画（缩放、旋转、3D 透视与逐字消失尚认不出）。

上述阶段 2 进阶开关（含关闭动字追踪的四开关组合）见[精确参考·阶段 2 进阶开关](../reference/tuning-and-env.md#阶段-2flowocr-tracks进阶开关)。

---

## 数据目录、离线模型与源码安装

### 数据目录

模型（`models\`）、游戏文本包（`gametext\`）、可选 TensorRT（`trt\`）和 CoreML 编译缓存（`coreml/`）都存在数据目录里：直接安装版 Windows 默认在 `%LOCALAPPDATA%\flowocr`，Linux / macOS 默认在 `~/.local/share/flowocr`；源码安装版在仓库根目录。跑 `flowocr-paths` 可查看当前生效路径，设 `FLOWOCR_DATA_ROOT` 可改位置。

### 模型镜像与离线安装

模型默认从 Hugging Face 下载（sha256 校验），连不上时设环境变量 `HF_ENDPOINT` 指向镜像站。完全离线环境可从 GitHub Release 下载 `flowocr-models-<版本>.zip` 用 `flowocr-models install` 安装，或在联网电脑跑 `flowocr-models fetch` 后把 `models\` 整目录拷过去；完整离线命令见[精确参考·离线模型管理](../reference/tuning-and-env.md#离线模型管理flowocr-models)，全部环境变量见[环境变量总表](../reference/tuning-and-env.md#环境变量总表)。

### 从源码安装（想改代码或用开发工具时）

普通使用推荐 `uv tool install`。需要改源码或使用 `dev_tools\` 时用 `git clone https://github.com/caca2331/FlowOCR.git` 克隆后运行 `uv sync --frozen --extra nvidia`（无 N 卡与 Apple silicon 用 `--extra cpu`）。激活与排错要点见[精确参考·从源码安装要点](../reference/tuning-and-env.md#从源码安装要点)，完整开发环境见[开发指南](../../dev-guide/README.md#环境)。
