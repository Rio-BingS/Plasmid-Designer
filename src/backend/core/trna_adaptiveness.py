"""宿主 tRNA 适应度（tAI）加载、局部翻译速度曲线与 Harmony Index 评分模块。

基于 NCBI RefSeq tRNAscan-SE 核/染色体功能性 tRNA 反密码子拷贝数与 dos Reis et al.
(Nucleic Acids Res 2004, 32:5036) 摆动配对权重（ALGORITHM_ROADMAP #2）：
- 表文件按 (路径, mtime_ns, 大小) 在进程内惰性缓存，O(1) 查表；
- 支持计算序列全局 tAI、滑动窗口局部翻译速度曲线，以及与源序列/理想宿主速度包络的
  局部翻译速度协调指数（Harmony Index，0~1）。
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.seq_utils import CODON_TABLE, CODON_TO_AA

_SPECIES_ALIASES = {
    "ecoli": ["ecoli", "e.coli", "e_coli", "escherichia", "k12", "ecoli_k12"],
    "human": ["human", "homo", "sapiens", "h_sapiens"],
    "yeast": ["yeast", "cerevisiae", "s_cerevisiae", "scerevisiae"],
    "cho": ["cho", "cricetulus", "hamster"],
}

_STOP_CODONS = {"TAA", "TAG", "TGA"}
_WEIGHT_FLOOR = 1e-6

_TRNA_DIGESTS: Dict[Tuple[str, int, int], str] = {}
_TRNA_TABLES: Dict[Tuple[str, int, int], Tuple[Dict[str, float], Dict[str, float]]] = {}
_TRNA_LOCK = threading.Lock()


def _trna_tables_dir() -> Optional[Path]:
    """tRNA 权重表目录：TRNA_TABLES_DIR 配置优先，其次项目内 data/trna_tables。"""
    from core.paths import trna_tables_dir as _configured_dir

    candidates = [_configured_dir()]
    here = Path(__file__).resolve()
    candidates.append(here.parents[3] / "data" / "trna_tables")
    candidates.append(here.parents[2] / "data" / "trna_tables")
    return next((p for p in candidates if p and p.is_dir()), None)


def resolve_trna_table_file(species: str) -> Optional[Path]:
    """按物种名解析 data/trna_tables/*.yaml；未知物种或目录缺失返回 None。"""
    species_key = (species or "ecoli").lower().strip()
    trna_dir = _trna_tables_dir()
    if not trna_dir:
        return None

    files = list(trna_dir.glob("*.yaml")) + list(trna_dir.glob("*.yml"))
    if not files:
        return None

    def _norm_id(s: str) -> str:
        return re.sub(r"[\s._\-()/]+", "", s.lower())

    tokens = {t for t in re.split(r"[\s._\-()/]+", species_key) if t}
    norm_species = _norm_id(species_key)

    def _matches_alias(alias: str) -> bool:
        na = _norm_id(alias)
        return bool(na) and (norm_species == na or alias.lower() in tokens or na in tokens)

    def score_file(path: Path) -> int:
        stem = path.stem.lower()
        stem_tokens = {t for t in re.split(r"[\s._\-()/]+", stem) if t}
        norm_stem = _norm_id(stem)
        for key, names in _SPECIES_ALIASES.items():
            if _matches_alias(key) or any(_matches_alias(a) for a in names):
                if norm_stem == _norm_id(key) or key in stem_tokens or any(
                    _norm_id(a) == norm_stem or a.lower() in stem_tokens or a.lower() in stem
                    for a in names
                ):
                    return 100
        if norm_species and (norm_species == norm_stem or species_key in stem_tokens):
            return 50
        return 0

    ranked = sorted(files, key=score_file, reverse=True)
    if score_file(ranked[0]) == 0:
        return None
    return ranked[0]


def trna_table_fingerprint(species: str) -> str:
    """物种所用 tRNA 权重表的内容指纹（用于密码子优化缓存键自动失效）。"""
    path = resolve_trna_table_file(species)
    if path is None:
        return "none"
    try:
        st = path.stat()
    except OSError:
        return "none"
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    with _TRNA_LOCK:
        digest = _TRNA_DIGESTS.get(key)
    if digest is not None:
        return digest
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return "none"
    with _TRNA_LOCK:
        for old in [k for k in _TRNA_DIGESTS if k[0] == key[0]]:
            del _TRNA_DIGESTS[old]
        _TRNA_DIGESTS[key] = digest
    return digest


def load_trna_weights(species: str) -> Tuple[Dict[str, float], Dict[str, float]]:
    """加载物种的 (绝对 tAI 权重表 tai_weights, 同义家族内相对 tAI 表 family_relative_tai)。"""
    path = resolve_trna_table_file(species)
    if path is None:
        return {}, {}
    try:
        st = path.stat()
    except OSError:
        return {}, {}
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    with _TRNA_LOCK:
        cached = _TRNA_TABLES.get(key)
    if cached is not None:
        return cached
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}, {}
    raw_abs = data.get("tai_weights") if isinstance(data.get("tai_weights"), dict) else {}
    raw_rel = data.get("family_relative_tai") if isinstance(data.get("family_relative_tai"), dict) else {}
    abs_map: Dict[str, float] = {}
    rel_map: Dict[str, float] = {}
    for k, v in raw_abs.items():
        if isinstance(k, str) and len(k) == 3:
            try:
                abs_map[k.upper()] = float(v)
            except (TypeError, ValueError):
                continue
    for k, v in raw_rel.items():
        if isinstance(k, str) and len(k) == 3:
            try:
                rel_map[k.upper()] = float(v)
            except (TypeError, ValueError):
                continue
    result = (abs_map, rel_map)
    with _TRNA_LOCK:
        for old in [k for k in _TRNA_TABLES if k[0] == key[0]]:
            del _TRNA_TABLES[old]
        _TRNA_TABLES[key] = result
    return result


def calculate_tai(dna_seq: str, tai_weights: Dict[str, float]) -> Optional[float]:
    """计算编码序列的全局 tRNA 适应指数 tAI（有义密码子 W_c 几何平均，dos Reis 2004）。"""
    if not dna_seq or not tai_weights or len(dna_seq) < 3:
        return None
    seq = dna_seq.upper()
    vals: List[float] = []
    for i in range(0, (len(seq) // 3) * 3, 3):
        c = seq[i:i + 3]
        if c in _STOP_CODONS or c not in CODON_TO_AA:
            continue
        w = tai_weights.get(c)
        if w is not None:
            vals.append(max(w, _WEIGHT_FLOOR))
    if not vals:
        return None
    return math.exp(sum(math.log(v) for v in vals) / len(vals))


def codon_speed_series(dna_seq: str, adaptiveness: Dict[str, float]) -> List[float]:
    """提取逐个有义密码子的局部相对翻译速度序列（0..1，忽略末尾终止密码子）。"""
    if not dna_seq or not adaptiveness:
        return []
    seq = dna_seq.upper()
    out: List[float] = []
    for i in range(0, (len(seq) // 3) * 3, 3):
        c = seq[i:i + 3]
        if c in _STOP_CODONS or c not in CODON_TO_AA:
            continue
        out.append(max(_WEIGHT_FLOOR, min(1.0, float(adaptiveness.get(c, 0.5)))))
    return out


def local_speed_profile(
    dna_seq: str,
    adaptiveness: Dict[str, float],
    window: int = 10,
) -> List[float]:
    """计算滑动窗口局部翻译速度曲线（窗口几何平均；序列短于 window 时退化为单窗口）。"""
    series = codon_speed_series(dna_seq, adaptiveness)
    if not series:
        return []
    w = max(1, min(window, len(series)))
    logs = [math.log(max(_WEIGHT_FLOOR, v)) for v in series]
    cur = sum(logs[:w])
    profile = [math.exp(cur / w)]
    for idx in range(w, len(logs)):
        cur += logs[idx] - logs[idx - w]
        profile.append(math.exp(cur / w))
    return profile


def speed_profile_variance(profile: List[float], skip_ramp_windows: int = 0) -> float:
    """评估延伸主体段局部翻译速度曲线的波动方差（越低代表局部翻译速度越平稳）。"""
    sub = profile[skip_ramp_windows:] if len(profile) > skip_ramp_windows + 1 else profile
    if len(sub) < 2:
        return 0.0
    mean = sum(sub) / len(sub)
    return sum((v - mean) ** 2 for v in sub) / len(sub)


def calculate_harmony_index(
    dna_seq: str,
    adaptiveness: Dict[str, float],
    reference_profile: Optional[List[float]] = None,
    ramp_codons: int = 20,
    window: int = 10,
) -> Optional[float]:
    """计算局部翻译速度协调指数 Harmony Index (0.0 ~ 1.0)。

    两种模式：
    1. 提供源物种参考速度曲线 reference_profile（天然野生型 CDS 跨宿主协调，Angov 2008 / Clarke & Clark 2008）：
       HI = clamp(1 - MAE(target_profile, reference_profile), 0, 1)。
    2. 仅提供氨基酸序列的目标宿主协调（GenSmart / Tuller 2010 / Cannarozzi 2010）：
       综合考量延伸主体段局部翻译速度平稳度（抑制局部骤降/尖峰）与相邻同义密码子同工 tRNA 连续耗竭惩罚。
    """
    profile = local_speed_profile(dna_seq, adaptiveness, window=window)
    if not profile:
        return None
    if reference_profile and len(reference_profile) == len(profile):
        mae = sum(abs(a - b) for a, b in zip(profile, reference_profile)) / len(profile)
        return round(max(0.0, min(1.0, 1.0 - mae)), 4)

    # 无源 DNA 参考：评估 5' ramp 之后延伸区局部速度标准差与连续同密码子重复率
    skip = min(max(0, ramp_codons - window // 2), max(0, len(profile) - 1))
    body = profile[skip:] if len(profile) > skip else profile
    mean_v = sum(body) / len(body)
    rmse = math.sqrt(sum((v - mean_v) ** 2 for v in body) / len(body)) if len(body) > 1 else 0.0

    # 统计多选同义家族（排除单密码子 M/W）相邻完全重复同一密码子的比例（同工 tRNA 局部耗竭）
    seq = dna_seq.upper()
    codons = [
        seq[i:i + 3]
        for i in range(0, (len(seq) // 3) * 3, 3)
        if CODON_TO_AA.get(seq[i:i + 3], "*") != "*"
    ]
    dup_pairs = 0
    deg_pairs = 0
    for c1, c2 in zip(codons, codons[1:]):
        aa1 = CODON_TO_AA[c1]
        if aa1 == CODON_TO_AA[c2] and aa1 not in ("M", "W"):
            deg_pairs += 1
            if c1 == c2:
                dup_pairs += 1
    dup_rate = (dup_pairs / deg_pairs) if deg_pairs > 0 else 0.0

    hi = 1.0 - 1.8 * rmse - 0.25 * dup_rate
    return round(max(0.0, min(1.0, hi)), 4)


def build_host_adaptiveness_map(
    codon_freq: Dict[str, float],
    family_rel_tai: Optional[Dict[str, float]] = None,
) -> Dict[str, float]:
    """构建宿主同义密码子局部翻译速度适应度映射 r(c) in (0, 1]。

    若存在宿主 tRNA 同义相对权重 family_rel_tai，则融合密码子使用相对适应度 w 与 tRNA 供给相对适应度
    （0.5 * w_usage + 0.5 * rel_tai），兼顾基因组密码子偏好与物理同工 tRNA 库容量。
    """
    adapt: Dict[str, float] = {}
    rel_tai = family_rel_tai or {}
    for aa, codons in CODON_TABLE.items():
        if aa == "*":
            continue
        max_f = max((codon_freq.get(c, 0.0) for c in codons), default=0.0)
        for c in codons:
            w_u = (codon_freq.get(c, 0.0) / max_f) if max_f > 0 else 1.0
            if c in rel_tai:
                adapt[c] = max(0.01, min(1.0, 0.5 * w_u + 0.5 * float(rel_tai[c])))
            else:
                adapt[c] = max(0.01, min(1.0, w_u))
    return adapt


def harmonize_initial_codons(
    aa_sequence: str,
    codon_freq: Dict[str, float],
    host_adapt: Dict[str, float],
    ramp_codons: int = 20,
    source_codons: Optional[List[str]] = None,
    source_adapt: Optional[Dict[str, float]] = None,
) -> Tuple[str, List[float]]:
    """局部翻译速度协调（Codon Harmonization）初始序列生成，返回 (dna_seq, target_pos_speeds)。

    1. 若给定野生型源序列 source_codons + source_adapt（跨宿主协调，Angov 2008 / Clarke & Clark 2008）：
       按每位点源宿主相对适应度 r_src(i) 在目标宿主同义家族中匹配最贴近的密码子，保留结构域边界慢速折叠位点。
    2. 若仅输入氨基酸序列（目标宿主内速度平滑与同工 tRNA 均衡，GenSmart / Tuller 2010 / Cannarozzi 2010）：
       - 5' 前 ramp_codons 位采用从 0.48 线性爬升至延伸稳态的渐进翻译斜坡；
       - 延伸主体段筛除极稀有停滞密码子（freq < 0.15 * max_freq），按宿主适应度权重使用确定性 D'Hondt
         配额分配同义密码子，并在相邻同氨基酸位置主动轮换同工密码子，防止单一 tRNA 池耗竭与局部速度尖峰。
    """
    has_src = (
        source_codons is not None
        and source_adapt is not None
        and len(source_codons) == len(aa_sequence)
    )
    used_counts: Dict[str, Dict[str, int]] = {aa: {} for aa in CODON_TABLE}
    last_for_aa: Dict[str, str] = {}
    chosen: List[str] = []
    target_speeds: List[float] = []

    # 预先估算各氨基酸在宿主延伸稳态的加权期望速度
    steady_by_aa: Dict[str, float] = {}
    for aa, cs in CODON_TABLE.items():
        if aa == "*":
            steady_by_aa[aa] = 1.0
            continue
        max_f = max((codon_freq.get(c, 0.0) for c in cs), default=0.0)
        viable = [c for c in cs if codon_freq.get(c, 0.0) >= 0.15 * max_f] or cs
        w_sum = sum(max(0.01, codon_freq.get(c, 0.01)) for c in viable)
        steady_by_aa[aa] = sum(
            max(0.01, codon_freq.get(c, 0.01)) * host_adapt.get(c, 0.8) for c in viable
        ) / max(1e-9, w_sum)

    for idx, aa in enumerate(aa_sequence):
        avail = CODON_TABLE.get(aa, [])
        if not avail:
            raise ValueError(f"无法找到氨基酸 {aa} 的密码子")
        ranked = sorted(avail, key=lambda c: -codon_freq.get(c, 0.0))
        if aa == "*" or len(ranked) == 1:
            c_pick = ranked[0]
            chosen.append(c_pick)
            target_speeds.append(host_adapt.get(c_pick, 1.0))
            continue

        if has_src:
            assert source_codons is not None and source_adapt is not None
            r_target = float(source_adapt.get(source_codons[idx], steady_by_aa[aa]))
            prev_c = last_for_aa.get(aa, "")
            c_pick = min(
                ranked,
                key=lambda c: (
                    abs(host_adapt.get(c, 0.5) - r_target)
                    + (0.04 if c == prev_c and len(ranked) > 1 else 0.0)
                ),
            )
            last_for_aa[aa] = c_pick
            chosen.append(c_pick)
            target_speeds.append(r_target)
            continue

        max_f = max(codon_freq.get(c, 0.0) for c in ranked)
        if idx < ramp_codons:
            frac = idx / max(1, ramp_codons - 1)
            r_target = 0.48 + (steady_by_aa[aa] - 0.48) * frac
            viable_ramp = [c for c in ranked if codon_freq.get(c, 0.0) >= 0.10 * max_f] or ranked
            c_pick = min(viable_ramp, key=lambda c: abs(host_adapt.get(c, 0.5) - r_target))
        else:
            r_target = steady_by_aa[aa]
            viable = [c for c in ranked if codon_freq.get(c, 0.0) >= 0.15 * max_f] or ranked[:2]
            prev_c = last_for_aa.get(aa, "")

            def _quota_score(c: str) -> float:
                weight = 0.6 * max(0.01, codon_freq.get(c, 0.01)) + 0.4 * host_adapt.get(c, 0.5)
                cnt = used_counts[aa].get(c, 0)
                repeat_pen = 0.82 if (c == prev_c and len(viable) > 1) else 1.0
                return (weight / (cnt + 1.0)) * repeat_pen

            c_pick = max(viable, key=_quota_score)
            used_counts[aa][c_pick] = used_counts[aa].get(c_pick, 0) + 1

        last_for_aa[aa] = c_pick
        chosen.append(c_pick)
        target_speeds.append(r_target)

    return "".join(chosen), target_speeds


def harmonize_window_score(
    dna: str,
    start: int,
    window: int,
    gc_target: Tuple[float, float],
    host_adapt: Dict[str, float],
    target_speeds: List[float],
    codon_pair_scores: Optional[Dict[str, float]] = None,
) -> float:
    """协调模式下的滑窗评分：局部速度向目标包络贴近度 + 同工密码子轮换奖励 + GC 贴近度 + CPB。"""
    seq = dna[start * 3:(start + window) * 3]
    codons = [seq[i:i + 3] for i in range(0, len(seq), 3)]
    sense = [c for c in codons if CODON_TO_AA.get(c, "*") != "*"]
    if sense:
        local_spd = math.exp(
            sum(math.log(max(0.01, host_adapt.get(c, 0.5))) for c in sense) / len(sense)
        )
    else:
        local_spd = 1.0
    tgt_slice = target_speeds[start:start + window]
    tgt_spd = (sum(tgt_slice) / len(tgt_slice)) if tgt_slice else 0.80
    speed_fit = max(0.0, 1.0 - 1.6 * abs(local_spd - tgt_spd))

    # 检查窗口及左右各 1 个邻居是否出现连续相同有义密码子（排除单密码子 M/W）
    n_codons = len(dna) // 3
    ext_lo = max(0, start - 1)
    ext_hi = min(n_codons, start + window + 1)
    ext_codons = [dna[k * 3:(k + 1) * 3] for k in range(ext_lo, ext_hi)]
    repeats = 0
    for c1, c2 in zip(ext_codons, ext_codons[1:]):
        aa1 = CODON_TO_AA.get(c1)
        if aa1 and aa1 not in ("*", "M", "W") and aa1 == CODON_TO_AA.get(c2) and c1 == c2:
            repeats += 1
    iso_bonus = -0.08 * repeats

    gc_bases = seq.count("G") + seq.count("C")
    gc = gc_bases / len(seq) if seq else 0.5
    mid = (gc_target[0] + gc_target[1]) / 2
    gc_part = max(0.0, 1.0 - abs(gc - mid) / mid) if mid > 0 else 0.0

    cpb_bonus = 0.0
    if codon_pair_scores:
        p_lo = max(0, start - 1)
        p_hi = min(n_codons - 1, start + window)
        pair_vals = []
        for idx in range(p_lo, p_hi):
            sc = codon_pair_scores.get(dna[idx * 3:(idx + 2) * 3].upper())
            if sc is not None:
                pair_vals.append(sc)
        if pair_vals:
            cpb_bonus = 0.15 * (sum(pair_vals) / len(pair_vals))

    return speed_fit + 0.30 * gc_part + cpb_bonus + iso_bonus
