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

`--device auto`（默认）会自动检测可用的 NVIDIA 显卡并试跑一次推理：

- **显卡不可用**（装的是 `[cpu]`、没 N 卡、驱动低于 R580、CUDA 运行库加载失败）：自动退回 CPU 并打印原因，结果照常可用。
- **显卡可用但推理报错**（如显存不足、运行时异常）：直接报错退出，不会悄悄改用 CPU 掩盖问题。确认要用 CPU 请显式加 `--device cpu`。

其他开关：
- `--device gpu`：强制用 GPU，不行直接报错。实际用了哪个设备看观测第一行 `_meta` 的 `device_effective`。
- `--hwaccel=`（等号后留空）：`--device` 只管 OCR 推理，有 NVDEC 时解码仍默认走显卡；要连解码也强制走 CPU 软解，加上 `--hwaccel=`。

---

## TensorRT 加速（可选）

有 NVIDIA 显卡时，可以额外安装 NVIDIA TensorRT，把第 1 步检测/识别和第 5 步抹原文（LaMa）切换到 TensorRT 执行。第 1 步算上起动整趟快约 6%、不算起动的处理部分快约 11%，CPU 和内存也略省（30 分钟的测试集、RTX 5070 Ti 上量的）；第 5 步 `--inpaint` 快得更多（约 2 倍以上）。不装照常用 CUDA 跑，结果的差别在逐次运行的抖动量级。支持 Windows 与 Linux 的 x86-64（Linux 只在 WSL2 上验证过）。

```powershell
flowocr-trt install   # 按本机显卡算力下载必需的 TensorRT 库（约 0.3–0.7 GB）并建默认引擎（约 1.5–3 分钟）
flowocr-trt status    # 查看库、显卡算力、引擎缓存与旧版本
flowocr-trt remove    # 卸载全部 TensorRT 库与引擎缓存
```

- **装完即生效**：不需要加额外参数，默认优先走 TensorRT；某次不想用加 `--backend cuda`；想看没用上的警告加 `--backend trt`。`--trt-precision fp16` 可比默认 `fp32` 再快一点（会有少量确定性的读数变化）；`--det-precision` 只管不走 TensorRT 时的检测。
- **确认用上了没有**：用不上时（没装、版本对不上、建引擎或自检出错）退回 CUDA 照常跑，不报错。每趟开头那行 `[后端]` 写着每个模型走了哪条路、为什么（也记在观测的 `_meta.backend`）。
- **显存**：推理服务稳定在约 2.3 GB（引擎按形状上限一次预留，不随素材涨）；建引擎时峰值约 3.8 GB。
- **升级与建引擎**：升级 FlowOCR 后若配对的 TensorRT 版本变了，第 1 步会自动退回 CUDA 并提示——跑一次 `flowocr-trt remove` 再 `flowocr-trt install` 即可。`install` 只建默认模型的 fp32 引擎（`install --precision both` 连 fp16 一起建）；首次用 `fp16`、换语言模型或换显卡时第 1 步会先补建引擎（每个模型约 0.5–1.5 分钟），之后直接读缓存。
- **离线安装**：在联网机器上从 [NVIDIA 包索引](https://pypi.nvidia.com/tensorrt-cu13-libs/) 下载对应 wheel（约 1.9 GB，具体文件名见 `flowocr-trt install --help`），再运行 `flowocr-trt install --from <wheel>`。
- **许可与位置**：TensorRT 是 NVIDIA 专有软件，不随 FlowOCR 分发，下载使用即表示接受 [NVIDIA TensorRT 许可协议](https://docs.nvidia.com/deeplearning/tensorrt/latest/reference/sla.html)（另见 [TensorRT-NOTICE](https://github.com/caca2331/FlowOCR/blob/main/LICENSES/TensorRT-NOTICE.md)）。文件装在数据目录的 `trt\<版本>\`（约 0.7–1.1 GB，环境变量 `FLOWOCR_TRT` 可改位置）。

## 解码分片（`--decode-shards`）

第 1 步默认一路 ffmpeg 解码。在高端显卡（如 RTX 5070 Ti）上，如果解码跟不上推理，加 `--decode-shards 2` 用两路分块解码可提速约一成（CPU 多占约三成、显存多约 0.4 GB，主轨逐条相同；有的素材反而慢几个百分点）；中低端显卡上推理本身是瓶颈，开了反而可能变慢。（另外，用源码开发入口 `python -m flowocr.extract.run_groups` 对 `--regions` 多组同时跑时，共用解码默认就是两路分片，传 `--decode-shards 1` 会让各组各解各的。）

---

## 小字检测（`--small-text`）

默认检测会把 1080p 画面缩一半再找字，文档面板或 HUD 里行高十来像素的小字容易漏。第 1 步用 `--small-text` 控制补检策略：

- `auto`（默认）：粗检怀疑某块漏了小字时，自动按原分辨率切块补检。普通字幕几乎不触发（耗时仅多约 3%），能接住文档面板等**成片**小字，但接不住孤零零的一行 9–10 像素小字。
- `on`：每帧全图切块补检，几乎不漏，耗时约翻倍。满屏小字或要抓零散 HUD 小标注时用。
- `off`：关闭补检。

> 如果小字固定在画面某个角落，也可以用下面的 `--regions` 只框出那一块——框出来长边不超过 960 像素时，检测本来就会按原分辨率看，既准又快。1080p 下行高小于 8 像素的字三档都读不到。

---

## 只识别画面的一部分（`--regions`）

第 1 步加 `--regions <配置.json>` 可以划定识别范围或挖掉干扰区域（比如主播摄像头、聊天栏）：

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

- `box` 是 `[左, 上, 右, 下]` 四条边，单位为画面宽高的**百分比（0–100）**。上面的例子表示「取底部 30% 画面，但挖掉右上角一小块」。（注意别和原文匹配的 `--viewport x,y,w,h` 混淆，那个是像素坐标。）
- `"neg": true` 表示排除区；还可以加 `"t": [开始秒, 结束秒]` 限定生效时段。组里配了正矩形、当前时刻都不在任何正矩形的 `t` 时段内时，这段时间不识别，也不退回全屏；只配了负矩形的组等于全屏减去负矩形。
- 一个配置文件里可以定义多个 `groups`，每次用 `--region-group <name>` 跑其中一组。同一组里的多个正矩形会照常一起聚类；要让两块互不影响，拆到两个组里即可。

---

## 识别语言（`--ocr-lang`）

默认模型已经覆盖**简体中文、繁体中文、日文、英文**，以及德、法、西、葡、意、土、印尼等常见拉丁字母语言。

- **韩语 / 俄语 / 泰语**：第 1 步加 `--ocr-lang ko`、`ru` 或 `th`，用到时会自动下载对应语言模型（各约 8–13 MB；它们都兼认英文字母与数字，但不认汉字和假名）。
- **自动检测语言**：`--ocr-lang auto` 会下载这三个模型（共约 29 MB），开跑前抽帧判断整部视频的语言，判不出时退回默认模型。
- 越南语目前没有官方覆盖模型。

---

## 画面注音、主轨范围与动态文字

- **日文汉字上方的假名注音（振り仮名）**：第 2 步会自动按位置标出注音，主轨 SRT、`default`、`default_srt` 和匹配器默认不单独输出它们（`default_all` 和 `dev` 照画）。判据是按位置猜的，偶尔会把任务栏之类的假名当成注音：要找回这些字先看 `default_all` / `dev`；不想要这一步，第 2 步加 `--no-ruby-mark`。（这是画面识别的注音，和[剧本自带的 Ruby](matching.md#剧本里的样式与-ruby) 不同。）
- **主轨逐条挑与微调范围**：第 2 步先找主字幕带再逐条挑台词。纯数字、血量计数、一直挂着的短字、一闪而过的短字不进主轨，归 `v-offmain-ui.srt`（短台词被判成界面字时在这里找）；但短字前后都有正文、而且和它们在同一处起笔的（对话框里的「え？」），照样进主轨、标成存疑。像台词但不够像的归 `v-offmain-near_main.srt`。需要放宽或收紧主带范围时，可调 `--main-band`（离主带中心上下几倍字高，默认 `3`，须为正数）、`--main-band-h`（字高比范围，默认 `0.7`–`1.4`）、`--no-main-band-x`（关闭横向对齐检查）。
- **在动的字（横滚 / 弹幕 / 平移）**：第 2 步默认会追踪移动中的文字（比画面宽的横滚字幕拼回整句、弹幕与平移字幕连成轨迹），第 4 步会跟着轨迹画。代价：从面板边、条带边滑进来的字，进屏时刻取的是可能范围里最早的那一端，可能提早零点几秒。不想要这一步，第 2 步加上四个开关（要一起给）：`--no-link-predict --no-link-marquee --no-link-edge --no-track-keyframes`。缩放、旋转、透视（随镜头动的 3D 场景里的字）、逐字消失还认不出。

---

## 数据目录、离线模型与源码安装

### 数据目录

模型（`models\`）、游戏文本包（`gametext\`）和可选的 TensorRT（`trt\`）都存在数据目录里：

- **直接安装（`uv tool install`）**：Windows 默认在 `%LOCALAPPDATA%\flowocr`，Linux 默认在 `~/.local/share/flowocr`（设了 `XDG_DATA_HOME` 就在它下面）。
- **源码安装**：就在 `git clone` 出来的仓库根目录里。

跑一下 `flowocr-paths` 就能看到当前生效的数据目录；设环境变量 `FLOWOCR_DATA_ROOT` 可以改到其他盘。命令行里写的输出路径（如 `out\v\v.jsonl`）永远相对当前工作目录，和数据目录无关。

### 模型镜像与离线安装

模型来自 Hugging Face 上的 PaddlePaddle 官方 ONNX 权重（下载后按 sha256 校验）。连不上 Hugging Face 时，设环境变量 `HF_ENDPOINT` 指向镜像站即可。

完全离线的电脑有两种装法：

1. **从 GitHub Release 下载模型包**（包里只有默认的识别与检测模型；韩/俄/泰语模型和抹原文用的 LaMa 要走第 2 种）：下载 `flowocr-models-<版本>.zip`，然后运行：
   ```powershell
   flowocr-models install flowocr-models-<版本>.zip
   flowocr-models list
   ```
2. **从联网电脑搬运**：在联网电脑跑 `flowocr-models fetch`（另需韩/俄/泰语模型加 `rec-ko rec-ru rec-th`，另需抹原文加 `lama`），再把数据目录下的 `models\` 整个拷进离线电脑的同一位置。

### 从源码安装（想改代码或用开发工具时）

普通使用推荐直接 `uv tool install`。只有在你想修改源码、或者需要使用 `dev_tools\` 里的开发脚本（如导出自己的版式文件）时才需要从源码安装：

```powershell
git clone https://github.com/caca2331/FlowOCR.git
cd FlowOCR
uv sync --frozen --extra nvidia   # 无 N 卡改用 --extra cpu（两种只能选一种）
.venv\Scripts\activate            # Linux 用 source .venv/bin/activate
```

- 激活时提示「禁止运行脚本」：先运行 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` 再激活；或者不激活，每条命令前加 `uv run --no-sync`。
- 装错了 `nvidia` / `cpu`：先 `deactivate`（或关掉终端），删掉源码目录下的 `.venv`，再用另一个 extra 重跑 `uv sync`。
- 请用 `git clone`，不要用网页上的 Download ZIP：没有 `.git` 目录时数据目录会落到 `%LOCALAPPDATA%\flowocr`，而不是源码目录。

完整开发环境与验证命令见[开发指南](../../dev-guide/README.md#环境)。
