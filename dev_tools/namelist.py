"""角色名表这把尺：读名表、判一条文本像不像角色名。**只用来给探针打标签、评判据，不进修法**——换素材就没有名表了。

消费者是 `probe_np_score.py`（名牌判据的精确率 / 召回）和 `probe_slot_merge.py`（名牌 run 在哪一层被并走）。
口径只有这一份：历史上这段规则被抄过三份（探针、scratchpad、报告脚本），
fuzzy 阈值一处改了别处没改，两张表就不可比了。
"""
from __future__ import annotations

from difflib import SequenceMatcher
from pathlib import Path


def load_names(p: Path) -> list[str]:
    """`CharacterNames.bytes` 里 `; 名字` 那些行（跳过 `; 日本…` 的表头）。"""
    return sorted({ln[2:].strip() for ln in p.read_text(encoding="utf-8").splitlines()
                   if ln.startswith("; ") and not ln.startswith("; 日本") and ln[2:].strip()})


def is_name_variant(s: str, names: list[str], max_chars: int = 8,
                    min_sub: int = 2) -> bool:
    """比 `is_name` 松：某个名字的**子串**（至少 `min_sub` 个字），或相似度 ≥0.6。

    用来给"精确率是下界"配一个上界。判为"不是名字"的 run 里最常见的是 `桜羽工マ`
    ——OCR 把 `桜羽エマ` 的 `エ` 读成 `工`，相似度 0.75，**卡在 `is_name` 的 0.8 门槛下面**；
    其次是 `桜羽工` / `桜` / `橘` 这种截断读。

    ⚠ **`min_sub` 默认 2**（ui-gate 计划 §21.2 的口径）：取 1 时**单个汉字**只要出现在
    任何角色名里就算"像名字"——`月` / `大` / `橘` / `桜` 全都过，f5 的精确率上界虚高
    77% → 真值 69%。**"和旧表校准一致"证明不了尺是对的**——旧表用的就是那把松尺。
    要复现 §21.2 之前的数就显式给 `min_sub=1`。
    """
    s = s.strip()
    if not s or len(s) > max_chars:
        return False
    return any((len(s) >= min_sub and s in n)
               or SequenceMatcher(None, s, n).ratio() >= 0.6 for n in names)


def is_name(s: str, names: list[str], max_chars: int = 8) -> bool:
    """这条文本像不像角色名：和某个名字相同、是它至少 3 个字的后缀，或相似度 ≥0.8。"""
    s = s.strip()
    if not s or len(s) > max_chars:
        return False
    return any(s == n or (len(s) >= 3 and n.endswith(s)) or
               SequenceMatcher(None, s, n).ratio() >= 0.8 for n in names)
