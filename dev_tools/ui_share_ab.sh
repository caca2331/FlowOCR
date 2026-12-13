#!/usr/bin/env bash
# **常驻 UI 剔除这条规则会不会乱咬**——在异构素材上一旋钮 A/B。
#
# 存在的理由（methodology-audit-2 报告 §5.2）：这条规则的阈值是照着
# yuka 那五部调出来的（下界由名牌占比 27-28% 定、上界由 `Auto` 的 97% 定），
# 然后**在同一批素材上评估**。换到短行天然多的素材（歌词、新闻标题条、英文
# `OK.`）会不会乱咬，没人验过。这个脚本就是那次验证，跑一遍几十秒。
#
# 只动 `--ui-share` 一个旋钮，其它全默认；比三个数：
#   总 cue（丢了多少内容）/ 导出为空的区域轨（有没有整块被清空）/ 被剔掉的行数。
#
# 用法：bash dev_tools/ui_share_ab.sh                      # 全部 60 秒切片
#       bash dev_tools/ui_share_ab.sh out/zh-news/paddle-v6medium.jsonl
#       bash dev_tools/ui_share_ab.sh out/yuka/i3-full.jsonl   # **整片**（十几分钟，两次全量重建）
#
# **切片上的结论不能外推到整片**（docs/dev-guide/verification.md「小样本上的结论不外推」）：60 秒里"某短行占了过半 cue"和
# 整片里是完全不同的事件——切片只有几十条 cue，分母小，判据天然更容易触发。
# 所以整片至少要跑一部。整片的 obs 都在 out/yuka/ 下，名字取 obs 文件名而不是目录名。
set -uo pipefail
# **代码在哪、产物在哪，是两件事**（照搬 finesub 的 paths.py）：
# `CODE` 是这个脚本所在的 checkout —— 在 worktree 里就是槽，改完直接跑的就是它；
# `cd` 过去的是**产物根**，worktree 会解析回主 checkout（那里才有 out/ tmp/ 素材）。
CODE=$(cd "$(dirname "$0")/.." && pwd)
source "$CODE/dev_tools/pyenv.sh"   # PY = pyrun.py 挑的解释器（槽里没有 .venv 就用主 checkout 的），PYTHONPATH 钉到 $CODE/src
cd "$("$PY" -m flowocr.paths)"
OBS_LIST=${*:-$(ls out/*/paddle-v6medium.jsonl 2>/dev/null)}
OUT=tmp/ui-ab
mkdir -p "$OUT"

cnt() {   # $1 = 目录；打印 "总cue 空轨数 剔掉的行"：只数区域轨导出成 SRT 时的条数（`tracksio.track_blocks`，建轨不写 SRT），剔掉的行同建轨日志（`ui_drop_report`）
  "$PY" - "$1" <<'PYEOF'
import sys
from pathlib import Path
from flowocr.analyze.build_tracks import ui_drop_report
from flowocr.artifacts import tracksio
d = Path(sys.argv[1])
doc = tracksio.load(next(d.glob("*-tracks.json")))
n = [len(tracksio.track_blocks(doc, t)) for t in doc["tracks"] if t["kind"] == "region"]
print(sum(n), sum(1 for k in n if k == 0), sum(x[2] for x in ui_drop_report(doc)))
PYEOF
}

printf "%-18s %10s %8s  %10s %8s %10s\n" 素材 关-总cue 关-空 开-总cue 开-空 被剔的行
for OBS in $OBS_LIST; do
  NAME=$(basename "$OBS" .jsonl)
  [ "$NAME" = paddle-v6medium ] && NAME=$(basename "$(dirname "$OBS")")
  ok=1
  for U in 0 0.5; do
    D="$OUT/$NAME-ui$U"
    "$PY" -m flowocr.analyze.build_tracks "$OBS" --outdir "$D" --tag "$NAME" --ui-share $U \
      > "$OUT/$NAME-ui$U.log" 2>&1 || { echo "[fail] $NAME ui=$U"; ok=0; }
  done
  [ "$ok" = 1 ] || continue
  read -r C0 Z0 _ <<< "$(cnt "$OUT/$NAME-ui0")"
  read -r C5 Z5 DROP <<< "$(cnt "$OUT/$NAME-ui0.5")"
  MARK=""
  [ "$Z5" -gt "$Z0" ] && MARK="  ← **有区域被整个清空**"
  printf "%-18s %10s %8s  %10s %8s %10s%s\n" \
    "$NAME" "$C0" "$Z0" "$C5" "$Z5" "${DROP:-0}" "$MARK"
done
echo
echo "被剔掉的是什么（开 0.5 那一侧的日志）："
grep -h -A3 '常驻 UI 剔除' "$OUT"/*-ui0.5.log 2>/dev/null | grep -E '^    ' | sort -u | head -20
