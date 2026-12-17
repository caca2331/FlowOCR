# 烧进视频

第 5 步 `flowocr-burn <叠加 ASS>` 把第 4 步产出的叠加 ASS（`*.ass`，**不是**字幕稿 `*.script.ass`）烧进源视频（源视频挪位置时加 `--video <路径>`，输出默认在 ASS 旁边：`x.ass` → `x.burn.mp4`，抹原文是 `x.inpaint.mp4`，完整输入输出与 `--burn` 一步连跑规则见[精确参考·烧录精确规格](../reference/cli-and-matching.md#烧录精确规格flowocr-burn)）。

```powershell
# 默认：原样压底板烧录
flowocr-burn out\v\v-cn.ass

# 先抹掉原文，再叠上白字黑边译文
flowocr-burn out\v\v-cn.ass --inpaint

# 先试烧 30 秒看效果（时间戳照原片对）
flowocr-burn out\v\v-cn.ass --start 60 --end 90
```

---

## 两种烧录方式怎么选

![原画面、默认底板烧录与抹原文烧录对比](../../assets/plate-vs-inpaint.png)

### 1. 默认底板烧录

叠加 ASS 在 mpv 里长什么样，烧出来就什么样——译文压在近黑底板（默认不透明度 94%）上，原文基本看不出来。速度快，纯 CPU 也能跑。

### 2. 先抹原文再烧录（`--inpaint`）

使用本地 **LaMa** 修补模型把原文抹成背景，再叠上白字黑边的译文。涂抹范围会跟着打字机逐字展开，比原文略早开始、略晚收起；静止画面与换行时背景没变就沿用上一块补丁，不会无故跳动。

使用时注意三件事（兼容旧稿与参数约束详见[精确参考·烧录精确规格](../reference/cli-and-matching.md#烧录精确规格flowocr-burn)）：

1. **第 4 步加 `--opt plate_src=erase`**：记下原文范围留给第 5 步抹；默认译文不垫底，想垫一层薄底加 `--opt plate_tr=on`（选项见[底板：原文、译文、形状、底色](editing.md#底板原文译文形状底色)）。
2. **`--inpaint` 写在 ASS 路径后面**：`flowocr-burn x.ass --inpaint`。
3. **两档质量**：默认档（较快）与 `--inpaint hq`（补得更细、慢约七成）；镜头或人物剧烈移动时边缘可能略微错位。

### 性能与设备

`--inpaint` 装了 [TensorRT](tuning.md#tensorrt-加速可选) 会优先走 TensorRT（每档首次运行会花约 1 分钟建引擎，之后复用缓存）；没装自动走 CUDA；没有 N 卡走 CPU；有 N 卡想强行用 CPU 加 `--device cpu`。

参考耗时（3 分钟 1080p60 原神录像，RTX 5070 Ti，default 档）：TensorRT 约 100 秒，CUDA 约 230 秒，CPU 约每秒视频花 10 秒。显存占用约 0.8 GB（CUDA 约 1.5 GB），内存约 2 GB。

Apple silicon 的 Mac 上 `--inpaint` 走 CoreML（GPU），每档第一次用时编译约 1–3 秒并存进缓存（和第 1 步的放在一起，见[Apple silicon 上的 CoreML](tuning.md#apple-silicon-上的-coreml)），`--device cpu` 改走 CPU。参考耗时（10 分钟 1080p60 原神录像，M5 Pro，default 档，各量一次）：默认（CoreML 修补 + `libx264`）约 260 秒，`--device cpu` 约 950 秒。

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

- **分辨率、帧率与音轨**：默认沿用源视频（mp4 装不下的音轨自动转 AAC），可用 `--size`、`--fps` 覆盖；输出色深固定 8 bit。
- **编码器与画质**：Windows / Linux 默认优先硬件编码（`hevc_nvenc` → H.264 硬件 → `libx264`）；Apple silicon 的 Mac 默认用 `libx264`（硬件编码同画质文件明显偏大，需省 CPU 时可手动 `--codec hevc_videotoolbox`）。
- **长视频自动控体积**：短于 30 分钟默认用偏保守的高画质参数；30 分钟及以上会自动抽样试压（约 2 分钟），按 VMAF 95 寻优参数以省体积。
- **截段试烧**：`--start <秒> --end <秒>`，字幕自动按原片时间对上。

`--codec`、`--device cpu`、`--quality`（含 VideoToolbox 方向差异）与 VMAF 自动寻优的完整参数规格见[精确参考·烧录精确规格](../reference/cli-and-matching.md#烧录精确规格flowocr-burn)。
