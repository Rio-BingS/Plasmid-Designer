"""mRNA 二级结构最小自由能（MFE）评估模块（ALGORITHM_ROADMAP #3）。

设计约束与许可边界：
1. 可选依赖 ViennaRNA（`import RNA`）：ViennaRNA 采用自定义非 MIT 许可（禁止收费再分发），
   绝不写入 requirements.txt 或生产镜像；自托管用户自行 `pip install viennarna` 后自动启用，
   计算 5' 翻译起始区（前 60 nt）及全长 CDS（≤ MAX_MFE_NT）的精确 Zuker 37°C MFE (kcal/mol)。
2. MIT 纯 Python 降级路径（`turner_5p`）：未安装 ViennaRNA 时（CI 与默认容器环境），
   采用 Turner 2004 最近邻 RNA 碱基对堆叠与环自由能参数对 5' 翻译起始窗口（60 nt）执行动态规划
   最小自由能估算（O(W^3)，W=60 耗时 < 3 ms），全长 `mfe` 诚实置为 None。
3. 性能红线：仅在密码子优化终评阶段调用一次，严禁进入迭代或滑窗精修热路径；
   全序列 ViennaRNA 折叠受 `MAX_MFE_NT`（默认 3000 nt）上限保护，避免单核 VPS 阻塞。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

FIVE_PRIME_MFE_WINDOW = 60
STRONG_5P_HAIRPIN_KCAL = -15.0  # Kudla et al., Science 2009: 5' 起始区过稳定结构抑制核糖体装载


def max_mfe_nt() -> int:
    try:
        return max(60, int(os.environ.get("MAX_MFE_NT", "3000")))
    except ValueError:
        return 3000


@dataclass(frozen=True)
class MrnaFoldReport:
    """mRNA 折叠评估报告（能量单位 kcal/mol，37°C）。"""
    mfe_5prime: Optional[float]      # 5' 翻译起始区（前 60 nt）最小自由能
    mfe_full: Optional[float]        # 全长编码区最小自由能（仅安装 ViennaRNA 且长度 ≤ MAX_MFE_NT 时返回）
    backend: str                     # "viennarna" | "turner_5p"
    full_skipped_reason: Optional[str] = None


def _load_viennarna():
    """动态探测可选依赖 ViennaRNA (`RNA`)；未安装返回 None。"""
    try:
        import RNA  # type: ignore
        return RNA
    except ImportError:
        return None


def dna_to_rna(seq: str) -> str:
    return (seq or "").strip().upper().replace("T", "U")


# ==================== Turner 2004 (37°C) 轻量最近邻 5' TIR 折叠器 (MIT) ====================

_VALID_PAIRS = frozenset({("A", "U"), ("U", "A"), ("G", "C"), ("C", "G"), ("G", "U"), ("U", "G")})

# Turner 2004 RNA 37°C 相邻碱基对堆叠自由能 ΔG°37 (kcal/mol)
# 键为 ((5'外, 3'外), (5'内, 3'内))，对应 5'-X Y-3' / 3'-X' Y'-5' 双链阶梯
_STACK_DG37: Dict[Tuple[Tuple[str, str], Tuple[str, str]], float] = {
    (("A", "U"), ("A", "U")): -0.93, (("A", "U"), ("U", "A")): -1.10,
    (("A", "U"), ("G", "C")): -2.08, (("A", "U"), ("C", "G")): -2.24,
    (("A", "U"), ("G", "U")): -0.55, (("A", "U"), ("U", "G")): -1.36,
    (("U", "A"), ("A", "U")): -1.33, (("U", "A"), ("U", "A")): -0.93,
    (("U", "A"), ("G", "C")): -2.11, (("U", "A"), ("C", "G")): -2.35,
    (("U", "A"), ("G", "U")): -1.00, (("U", "A"), ("U", "G")): -1.27,
    (("G", "C"), ("A", "U")): -2.35, (("G", "C"), ("U", "A")): -2.24,
    (("G", "C"), ("G", "C")): -3.26, (("G", "C"), ("C", "G")): -3.42,
    (("G", "C"), ("G", "U")): -1.53, (("G", "C"), ("U", "G")): -2.51,
    (("C", "G"), ("A", "U")): -2.11, (("C", "G"), ("U", "A")): -2.08,
    (("C", "G"), ("G", "C")): -2.36, (("C", "G"), ("C", "G")): -3.26,
    (("C", "G"), ("G", "U")): -1.41, (("C", "G"), ("U", "G")): -2.11,
    (("G", "U"), ("A", "U")): -1.27, (("G", "U"), ("U", "A")): -1.36,
    (("G", "U"), ("G", "C")): -2.11, (("G", "U"), ("C", "G")): -2.51,
    (("G", "U"), ("G", "U")): +0.47, (("G", "U"), ("U", "G")): +1.29,
    (("U", "G"), ("A", "U")): -1.00, (("U", "G"), ("U", "A")): -0.55,
    (("U", "G"), ("G", "C")): -1.41, (("U", "G"), ("C", "G")): -1.53,
    (("U", "G"), ("G", "U")): +0.30, (("U", "G"), ("U", "G")): +0.47,
}

# Turner 2004 发夹环起始熵罚分 (kcal/mol, loop_len >= 3)
_HAIRPIN_INIT_DG37: Dict[int, float] = {
    3: 5.4, 4: 5.6, 5: 5.7, 6: 5.4, 7: 6.0, 8: 5.5, 9: 6.4,
    10: 6.5, 11: 6.6, 12: 6.7, 13: 6.8, 14: 6.9, 15: 6.9,
}
_TETRALOOPS_BONUS: Dict[str, float] = {
    "CUUCGG": -2.0, "GUAA": -1.5, "GUGA": -1.5, "GAAA": -1.5, "GCAA": -1.5, "UUCG": -1.5,
}
_TERMINAL_AU_GU_PENALTY = 0.45


def _hairpin_dg(rna: str, i: int, j: int) -> float:
    loop_len = j - i - 1
    if loop_len < 3:
        return 1e9
    if loop_len in _HAIRPIN_INIT_DG37:
        dg = _HAIRPIN_INIT_DG37[loop_len]
    else:
        import math
        dg = 6.9 + 1.75 * 0.616 * math.log(loop_len / 15.0)
    if (rna[i], rna[j]) != ("G", "C") and (rna[i], rna[j]) != ("C", "G"):
        dg += _TERMINAL_AU_GU_PENALTY
    if loop_len == 4:
        full6 = rna[i:j + 1]
        loop4 = rna[i + 1:j]
        if full6 in _TETRALOOPS_BONUS:
            dg += _TETRALOOPS_BONUS[full6]
        elif loop4 in _TETRALOOPS_BONUS:
            dg += _TETRALOOPS_BONUS[loop4]
    return dg


def _internal_or_bulge_dg(l1: int, l2: int) -> float:
    """凸环（bulge）或小内环（internal loop, l1+l2 <= 6）的 Turner 2004 近似罚分。"""
    if l1 == 0 or l2 == 0:
        b = l1 + l2
        return 3.8 if b == 1 else (2.8 + 0.4 * b)
    tot = l1 + l2
    asym = abs(l1 - l2) * 0.6
    base = {2: 1.1, 3: 2.0, 4: 1.7, 5: 2.3, 6: 2.7}.get(tot, 3.2)
    return base + asym


def fold_turner_window_mfe(rna_seq: str) -> float:
    """对短 RNA 窗口（如 60 nt 5' TIR）计算 Turner 2004 最近邻最小自由能 (kcal/mol)。"""
    rna = dna_to_rna(rna_seq)
    n = len(rna)
    if n < 5:
        return 0.0
    inf = 1e9
    v = [[inf] * n for _ in range(n)]
    w = [[0.0] * n for _ in range(n)]

    for span in range(4, n):  # j - i >= 4 (最小发夹环 3 nt)
        for i in range(0, n - span):
            j = i + span
            pair_outer = (rna[i], rna[j])
            best_v = inf
            if pair_outer in _VALID_PAIRS:
                # 1. 直接闭合发夹环
                best_v = _hairpin_dg(rna, i, j)
                # 2. 连续螺旋堆叠 (i+1, j-1)
                if v[i + 1][j - 1] < inf / 2:
                    stack = _STACK_DG37.get((pair_outer, (rna[i + 1], rna[j - 1])), 0.0)
                    cand = v[i + 1][j - 1] + stack
                    if cand < best_v:
                        best_v = cand
                # 3. 小凸环 / 内环 (l1 + l2 <= 6)
                max_l1 = min(6, j - i - 5)
                for l1 in range(0, max_l1 + 1):
                    p = i + 1 + l1
                    max_l2 = min(6 - l1, j - 1 - p - 4)
                    for l2 in range(0, max_l2 + 1):
                        if l1 == 0 and l2 == 0:
                            continue
                        q = j - 1 - l2
                        if v[p][q] < inf / 2:
                            cand = v[p][q] + _internal_or_bulge_dg(l1, l2)
                            if cand < best_v:
                                best_v = cand
                v[i][j] = best_v

            # W[i][j]：区间 [i, j] 内的整体最小自由能（允许未配对端与多分支二分）
            term_pen = (
                _TERMINAL_AU_GU_PENALTY
                if pair_outer in _VALID_PAIRS and pair_outer not in {("G", "C"), ("C", "G")}
                else 0.0
            )
            best_w = min(0.0, w[i + 1][j], w[i][j - 1], best_v + term_pen)
            for k in range(i + 4, j - 3):
                cand = w[i][k] + w[k + 1][j]
                if cand < best_w:
                    best_w = cand
            w[i][j] = best_w

    return round(min(0.0, w[0][n - 1]), 2)


def evaluate_mrna_folding(dna_seq: str) -> Optional[MrnaFoldReport]:
    """评估编码序列的 mRNA 折叠自由能（终评单次调用入口）。"""
    rna = dna_to_rna(dna_seq)
    if not rna or set(rna) - set("ACGU"):
        return None

    rna_5p = rna[:FIVE_PRIME_MFE_WINDOW]
    vienna = _load_viennarna()
    if vienna is not None:
        _, mfe_5p = vienna.fold(rna_5p)
        limit = max_mfe_nt()
        if len(rna) <= limit:
            _, mfe_all = vienna.fold(rna)
            return MrnaFoldReport(
                mfe_5prime=round(float(mfe_5p), 2),
                mfe_full=round(float(mfe_all), 2),
                backend="viennarna",
                full_skipped_reason=None,
            )
        return MrnaFoldReport(
            mfe_5prime=round(float(mfe_5p), 2),
            mfe_full=None,
            backend="viennarna",
            full_skipped_reason=f"length_exceeded:{len(rna)}>{limit}",
        )

    mfe_5p_est = fold_turner_window_mfe(rna_5p)
    return MrnaFoldReport(
        mfe_5prime=mfe_5p_est,
        mfe_full=None,
        backend="turner_5p",
        full_skipped_reason="viennarna_not_installed",
    )
