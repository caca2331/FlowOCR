# 烧进视频

第 5 步 `flowocr-burn <叠加 ASS>` 把第 4 步产出的叠加 ASS（`*.ass`，**不是**字幕稿 `*.script.ass`）烧进源视频。

源视频路径已经自动记在 ASS 开头，如果视频挪过位置，加 `--video <视频路径>` 即可。输出默认写在 ASS 旁边（`x.ass` → `x.mp4`，抹原文为 `x.inpaint.mp4`），用 `-o` 可另指定位置；跑到一半失败或按 Ctrl-C 不会留下半成品。

```powershell
# 默认：原样压底板烧录
flowocr-burn out\v\v-cn-main.ass

# 先抹掉原文，再叠上白字黑边译文
flowocr-burn out\v\v-cn-main.ass --inpaint

# 先试烧 30 秒看效果（时间戳照原片对）
flowocr-burn out\v\v-cn-main.ass --start 60 --end 90
```

> **一步到底**：如果不需要人工改稿，第 3 步使用叠加预设时可以直接加 `--burn plate|inpaint|hq` 连跑 3、4、5 步（选 `inpaint` 或 `hq` 会自动加上 `plate_src=erase`）。

---

## 两种烧录方式怎么选

![原画面、默认底板烧录与抹原文烧录对比](../../assets/plate-vs-inpaint.png)

### 1. 默认底板烧录

叠加 ASS 在 mpv 里长什么样，烧出来就什么样——译文压在近黑底板（默认不透明度 94%）上，原文基本看不出来。速度快，纯 CPU 也能跑。

### 2. 先抹原文再烧录（`--inpaint`）

使用本地 **LaMa** 修补模型把原文抹成背景，再叠上白字黑边的译文。涂抹范围会跟着打字机逐字展开，比原文略早开始、略晚收起；静止画面与换行时背景没变就沿用上一块补丁，不会无故跳动。

使用时注意三件事：

1. **第 4 步要加 `--opt plate_src=erase`**：第 4 步据此记下原文的范围（只贴原文，不含译文伸出去的部分），第 5 步只抹这些地方。默认译文不垫底；想给译文垫一层薄底，第 4 步再加 `--opt plate_tr=on`（默认不透明度 30%），这层底板照常画上去、不会被抹掉，选项见[底板：原文、译文、形状、底色](editing.md#底板原文译文形状底色)。第 4 步没加 `plate_src=erase` 的稿也能烧：第 5 步把底板盖住的地方当成要抹的范围、不画底板，底板不只盖原文时打印提示建议重出；0.3.0 之前的第 4 步出的稿读不出范围，会直接报错，按提示重出。
2. **`--inpaint` 要写在 ASS 文件路径后面**：写成 `flowocr-burn x.ass --inpaint`；写到前面会被当成档位名报 `invalid choice`。
3. **两档质量**：`--inpaint`（默认档，较快）和 `--inpaint hq`（补得更细，慢约七成）。如果镜头或人物在剧烈移动，修补区域边缘可能略微看出错位。

> 只抹第 4 步自己记下的范围；自定义扩展特效画出来的图形框不会被抹。

### 性能与设备

`--inpaint` 装了 [TensorRT](tuning.md#tensorrt-加速可选) 会优先走 TensorRT（每档首次运行会花约 1 分钟建引擎，之后复用缓存）；没装自动走 CUDA；没有 N 卡走 CPU；有 N 卡想强行用 CPU 加 `--device cpu`。

参考耗时（3 分钟 1080p60 原神录像，RTX 5070 Ti，default 档）：TensorRT 约 100 秒，CUDA 约 230 秒，CPU 约每秒视频花 10 秒。显存占用约 0.8 GB（CUDA 约 1.5 GB），内存约 2 GB。

---

## 离线准备 LaMa 模型

首次使用 `--inpaint` 时会自动下载约 200 MB 的 ONNX 版 big-lama 模型（连同两档派生图共占约 590 MB；GitHub Release 的默认模型包**不含** LaMa）。

离线机器请先在联网电脑上运行：

```powershell
flowocr-models fetch lama
```

然后把数据目录 `models\` 下的 `LaMa-ONNX\` 整个拷到离线机器的同一位置即可，首次烧录会在本地生成派生图。模型许可见 [LaMa-NOTICE](https://github.com/caca2331/FlowOCR/blob/main/LICENSES/LaMa-NOTICE.md)。

---

## 输出视频规格与画质控制

- **分辨率、帧率与音轨**：默认与源视频一致，音轨直接复制（mp4 装不下的音频格式会自动重编码成 AAC）。可用 `--size 宽x高` 和 `--fps <帧率>` 覆盖。
- **编码器（`--codec`）**：默认 `auto`，按顺序挑第一个可用的：`hevc_nvenc`（H.265 硬件编码）→ H.264 硬件编码 → `libx264`（CPU）。也可以直接指定，如 `--codec libx265`。
- **纯 CPU 模式（`--device cpu`）**：整个第 5 步不碰显卡，编码器只在 `libx264` / `libx265` 里挑，inpainting 推理也走 CPU。如果只想编码走 CPU、修补照样用显卡，只传 `--codec libx264` 即可。
- **画质与体积（`--quality <n>`）**：对应硬件编码器的恒定质量值或 `libx264` 的 CRF，数字越大文件越小。不给时：
  - **短于 30 分钟**：用偏保守的高画质默认值（硬件 26、libx264 14），画质接近原片，文件通常会比原片稍大。
  - **30 分钟及以上**：自动在源视频上抽样试压（约 2 分钟），找 VMAF 画质分数刚到 95 的参数，体积通常能省一到三成。想不管长短都自动寻优，加 `--quality auto`，目标分数用 `--target <分>` 改（需要带 `libvmaf` 的完整版 ffmpeg；缺少时会自动退回默认质量，显式 `--quality auto` 则报错）。
- **截段试烧（`--start` / `--end`）**：单位为秒，字幕会自动按原片时间对上。
- **色深**：输出固定为 8 bit（`yuv420p`）；10 bit / HDR 的源没试过，会降成 8 bit。
