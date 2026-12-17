# 局部识别、加速与环境参考

本页记录 `--regions` 局部识别 JSON 规格、设备与后端底层开关（CUDA / TensorRT / CoreML）、阶段 2 进阶参数、环境变量总表及离线与源码安装细节。基础调优选型见[调优、加速与离线部署](../guide/tuning.md)。

---

## 局部识别（`--regions`）JSON Schema 与多组运行

第 1 步传 `--regions <配置.json>` 限定识别范围或挖除干扰区域（主播摄像头、聊天栏等）：

```json
{
  "groups": [
    {
      "name": "subs",
      "rects": [
        {"box": [0, 70, 100, 100], "t": [180, null]},
        {"box": [80, 70, 100, 80], "neg": true}
      ]
    }
  ]
}
```

字段与语义：
- `box`：`[左, 上, 右, 下]`，单位为画面宽高的**百分比（0–100）**（注意区分原文匹配 `--viewport x,y,w,h` 的**像素坐标**）。
- `"neg": true`：排除区（遮罩挖掉）。只配负矩形的组等于全屏减去负矩形。
- `"t": [开始秒, 结束秒]`：可选生效时段，半开区间 `[t0, t1)`，`null` 表示开放端（片头或片尾）；不写 `"t"` 则全程生效。组里配了正矩形但当前时刻不在任何正矩形的 `t` 时段内时，这段时间**不识别、也不退回全屏**。
- **多组与聚类隔离**：一个 JSON 可含多个 `groups`，`flowocr-ocr` 每次用 `--region-group <name>` 跑其中一组。同组内多个正矩形一起聚类；互不影响的区域拆成不同组。
- **多组共享解码并发**（仅源码安装入口）：`python -m flowocr.extract.run_groups` 对多组同时跑，共用解码默认 2 路分片（传 `--decode-shards 1` 改为各组各自解码）。
- **小字顺带收益**：单组裁剪框长边 ≤ 960 像素时，检测本来就按原分辨率看，无需开 `--small-text on`（1080p 下行高 < 8 像素的字三档都读不到）。

---

## 设备、解码与推理后端底层开关

### 通用设备与解码参数

- `--device auto|gpu|cpu`：
  - `auto`（默认）：尝试启用 GPU 并试推理一次；硬件/驱动/包不支持时自动退回 CPU 并打印原因；**GPU 可用但试推理报错（如显存不足、驱动异常）时直接报错退出，不静默回退**。
  - `gpu`：强制 GPU，不可用直接报错；`cpu`：强制 CPU。
  - 实际生效的设备与后端记在 `*.jsonl` 第一行 `_meta.device_effective` 与 `_meta.backend`。
- `--hwaccel`：解码硬解开关，默认 `auto` 按平台挑（Apple silicon 选 `videotoolbox`，其余选 `cuda` 即 NVDEC），开跑前试解一小段，失败（如 10-bit 视频）自动退回软解。`--device` 只管 OCR 推理，**要连解码也强制软解须传 `--hwaccel=`（等号后留空）**。
- `--decode-shards N`：解码分片数。NVIDIA / CPU 默认 `1`（高端 N 卡如 RTX 5070 Ti 传 `2` 可提速约一成，CPU 多约三成、显存多约 0.4 GB，中低端卡可能更慢，有的素材反而慢几个百分点）；Apple silicon 走 CoreML 时默认 `2`（软解 `--hwaccel=` 或 `--device cpu` 时为 `1`；M5 Pro 上 VP9 快约 3 成、其余持平到快 6%，代价是 CPU 多用约四成、内存多 1–2 GB；四路比两路慢）。

### Apple silicon（CoreML）底层细节与校验

- **禁用参数**：`--backend trt`、`--backend cuda`、`--hwaccel cuda`、`--det-precision fp16`、`--device gpu:1` 均直接报错；`--backend auto` 与 `--backend coreml` 等价。
- **默认差异**：走 CoreML 时 `--ort-batch-ladder` 默认取 `4,16`（其余平台为 2 的幂 1、2、4…32），`--decode-shards` 默认取 `2`（若因推理库不含 CoreML 导致 `--device auto` 退回 CPU，这两项仍按 CoreML 取，想省 CPU 显式加 `--decode-shards 1`）。
- **`--ort-coreml-static-max N`**：最多为几种输入尺寸各编专用模型（默认 `32`），超出共用通用模型。
- **缓存位置与清理**：
  - FlowOCR 缓存：数据目录 `coreml/`（`FLOWOCR_COREML` 可改），每种尺寸约 120 MB；升级推理库或 macOS 后旧版缓存 7 天未用在下次运行时自动清理。
  - macOS 系统层缓存：`~/Library/Caches/<进程名>/com.apple.e5rt.e5bundlecache`（进程名常为 `python`），每种约 70 MB，不随 `coreml/` 自动删，均可手动安全删除（下次按需重编）。
- **环境自检命令**（确认原生 arm64 与完整 `ffmpeg-full`）：
  ```bash
  uname -m                                     # 必须为 arm64（x86_64 说明开了 Rosetta）
  brew --prefix                                # 必须为 /opt/homebrew（非 /usr/local）
  which ffmpeg ffprobe                         # 均应在 /opt/homebrew/bin 下
  file -L "$(which ffmpeg)"                    # 应含 arm64
  ffmpeg -hide_banner -filters | grep scale_vt # 应有输出；缺失时 brew unlink ffmpeg && brew link --force ffmpeg-full
  ```

### TensorRT（NVIDIA，Windows / Linux x86-64）底层细节

- 管理命令：`flowocr-trt install`（默认只建默认模型 fp32 引擎；加 `--precision both` 连 fp16 一起建）、`flowocr-trt status`、`flowocr-trt remove`。
- 离线安装：从 [NVIDIA 包索引](https://pypi.nvidia.com/tensorrt-cu13-libs/) 按 `flowocr-trt install --help` 列出的文件名下载对应 wheel（约 1.9 GB），再运行 `flowocr-trt install --from <wheel>`。
- 推理开关：装好后 GPU 默认优先 TensorRT；临时退回 CUDA 用 `--backend cuda`；要求打印未用上警告用 `--backend trt`；`--trt-precision fp16` 比默认 `fp32` 略快（有少量确定性读数变化）；`--det-precision` 只管非 TensorRT 时的检测。
- 回退、补建与升级：未装、配对版本变动、建引擎或自检失败时自动退回 CUDA 不报错（开头 `[后端]` 行与 `_meta.backend` 记原因）；首次用 `fp16`、换语言模型或换显卡时，第 1 步会先补建引擎（每个模型约 0.5–1.5 分钟，之后直接读缓存）。升级 FlowOCR 后配对版本变更时依次运行：
  ```powershell
  flowocr-trt remove
  flowocr-trt install
  ```
- 显存与位置：推理服务稳定约 2.3 GB，建引擎峰值约 3.8 GB；文件装在数据目录 `trt/<版本>/`（约 0.7–1.1 GB，`FLOWOCR_TRT` 可改）。

---

## 阶段 2（`flowocr-tracks`）进阶开关

| 参数 | 默认 | 作用与约束 |
| --- | --- | --- |
| `--no-ruby-mark` | 开启注音标记 | 关闭按位置猜测并隐藏日文假名注音（振り仮名）；注音误藏任务栏短标题时使用 |
| `--main-band <倍数>` | `3`（须 > 0） | 放宽或收紧主字幕带纵向范围（离主带中心上下几倍字高） |
| `--main-band-h <下限> <上限>` | `0.7` `1.4` | 主带字高比范围 |
| `--no-main-band-x` | 开启横向对齐检查 | 关闭主带横向对齐检查 |
| `--no-link-predict --no-link-marquee --no-link-edge --no-track-keyframes` | 开启在动字追踪 | 关闭横滚/弹幕/平移文字追踪；**四个开关必须一起传**。注意：缩放、旋转、3D 透视与逐字消失目前均认不出 |

主轨筛选去处：纯数字、血量计数、常驻短字与一闪而过的短字不进主轨、归 `v-offmain-ui.srt`（短台词被判成界面字时查这里）；前后均有正文且同处起笔的短字（如对话框里的「え？」）仍进主轨并标成存疑。

---

## 环境变量总表

| 环境变量 | 作用 |
| --- | --- |
| `FLOWOCR_DATA_ROOT` | 覆盖数据目录（`models/`、`gametext/`、`trt/`、`coreml/` 的根路径） |
| `FLOWOCR_GAMETEXT` | 指定游戏文本包文件或目录（低于命令行 `--gametext`） |
| `FLOWOCR_TRT` | 覆盖 TensorRT 库与引擎缓存目录 |
| `FLOWOCR_COREML` | 覆盖 Apple silicon CoreML 编译缓存目录 |
| `FLOWOCR_MODELS` | 覆盖 ONNX 模型目录（默认数据目录下的 `models/`） |
| `FLOWOCR_TRT_INDEX` | `flowocr-trt install` 下载 TensorRT 包所用的包索引地址（可换镜像） |
| `FLOWOCR_FONTS` | 第 4、5 步加载系统字体目录之外的自定义字体目录（两步均须设） |
| `HF_ENDPOINT` | 指定 Hugging Face 镜像站地址，解决模型下载不通 |

---

## 离线模型与源码安装细节

### 离线模型管理（`flowocr-models`）

- 方案 1（GitHub Release 离线包，仅含默认检测与识别模型，不含韩/俄/泰语与 LaMa）：
  ```powershell
  flowocr-models install flowocr-models-<版本>.zip
  flowocr-models list
  ```
- 方案 2（联网机预取后整目录拷入离线机数据目录 `models/`）：
  ```powershell
  flowocr-models fetch                       # 默认检测与识别模型
  flowocr-models fetch rec-ko rec-ru rec-th  # 可选韩/俄/泰语模型（--ocr-lang auto 会自动下齐这三个）
  flowocr-models fetch lama                  # 第 5 步 --inpaint 所需 big-lama ONNX（约 200 MB，首次烧录本地生成派生图共约 590 MB）
  ```

### 从源码安装要点

- 必须用 `git clone https://github.com/caca2331/FlowOCR.git`（不要 Download ZIP：无 `.git` 目录时数据目录会落到 `%LOCALAPPDATA%\flowocr` 而非仓库根）。
- 依赖同步：`uv sync --frozen --extra nvidia`（无 N 卡与 Apple silicon 用 `--extra cpu`，两者互斥；装错先退出终端、删 `.venv` 再重跑）。
- Windows PowerShell 激活报错「禁止运行脚本」：执行 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` 后再 `.venv\Scripts\activate`，或不激活、每条命令前加 `uv run --no-sync`。
- 开发环境与测试守卫见[开发指南](../../dev-guide/README.md#环境)。
