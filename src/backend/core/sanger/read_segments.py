"""Layer 2：统一 Read 级状态分割模型与单点双峰真相源（read_segments.py）。

彻底合并此前互相打架的四套双峰/混合系统（mixed_model / ReadCall /
mixed_call / crosscheck mixed_uncorroborated），建立两层正交模型：

1. **Read 级 Viterbi HMM 分段**（基于 Layer 1 TraceProfile 的同位共峰双峰）：
   - 隐状态 `CLEAN`（本底假双峰率 p0=0.025）vs `MIXED`（套峰/移码双峰率 p1=0.35）；
   - 数学最优变点分割精确产出 `OK` / `MIXED_TEMPLATE` / `SHIFT_AFTER_POINT` / `LOCAL_MIXED`；
   - **铁律**：落入 `MIXED` 段或 `DEGRADED` 段的双峰 100% 由 Read 级事件承载，
     绝不泄露为逐位 `mixed_variant` 或上百条 `unresolved_site`。

2. **CLEAN 段内的单点双峰物理与统计检验**：
   - 先由 Layer 1 `sec_colocalized` 剔除相邻碱基拖尾串扰（真实数据上消除 >55% 假双峰）；
   - 剔除 `pullup` / `dye_blob` / `poly_merged` / `slippage` / `degraded` / `front_hard`；
   - 对剩余孤立双峰计算连续的位点混合似然 `site_mix_llr`（融合 AF、Q_eff、
     通道对自适应 mixed_z 与主峰分流 rel_height），与跨 read 联合证据统一裁决。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from core.sanger import readcall as _rc
from core.sanger.mixed_model import (
    MixedParams,
    _q_ratio,
    _ratio_cv,
    _thirds,
    _tracy_mixed_corroboration,
    load_params as load_mixed_params,
)
from core.sanger.reliable_zone import core_zone, in_zone
from core.sanger.trace_profile import BaseSignal, TraceProfile


@dataclass(frozen=True)
class HMMParams:
    """2-state Viterbi 分段参数（物理意义清晰，无经验拼接）。"""

    p_clean: float = 0.025       # CLEAN 段偶发同位次峰背景率
    p_mixed: float = 0.35        # MIXED（套峰/移码）段同位双峰发射率
    trans_enter: float = 13.0    # CLEAN -> MIXED 转移惩罚（nats）
    trans_exit: float = 11.0     # MIXED -> CLEAN 转移惩罚（nats）
    min_seg_len: int = 50        # 常规套峰段最短长度（bp）
    min_seg_sites: int = 15      # 常规套峰段最少双峰数
    min_seg_density: float = 18.0  # 常规套峰段最低密度（每 100bp）
    min_stretch_sites: int = 8   # 紧凑连续双峰段最少位点数（indel 移码短尾）
    min_stretch_density: float = 50.0
    shift_offset: int = 80       # 距有效区起点超过此距离 → SHIFT_AFTER_POINT
    template_cov: float = 0.45   # 套峰段覆盖有效区比例 ≥ 此值 → MIXED_TEMPLATE


DEFAULT_HMM = HMMParams()


@dataclass
class ReadSegmentResult:
    """单条 read 的统一双峰与状态分段输出。"""

    state: str                          # OK / MIXED_TEMPLATE / SHIFT_AFTER_POINT / LOCAL_MIXED
    segments: List[List[int]]           # [[start, end, n_sites], ...] (1-based trimmed read)
    breakpoint: Optional[int]
    coverage: float
    mixed_detail: List[Dict]            # 供前端展示与下游消费的硬检出同位双峰
    mixed_soft: List[Dict]              # 地板下软检出带
    mixed_positions: List[int]          # 硬检出 1-based 位点
    mixed_profile: Dict                 # 兼容旧 API 的 read 级画像（与 state 同源）
    raw_hits_in_zone: List[int] = field(default_factory=list)


def _viterbi_mixed_segments(
    hit_positions: Sequence[int],
    z_start: int,
    z_end: int,
    p: HMMParams = DEFAULT_HMM,
) -> List[Tuple[int, int, int]]:
    """在 [z_start, z_end]（1-based 闭区间）上运行 2-state Viterbi 分段。

    仅使用 O(L) 时间与内存，输出每个有效 MIXED 段的 (first_hit, last_hit, n_sites)。
    """
    if z_end < z_start or len(hit_positions) < p.min_stretch_sites:
        return []
    hits = sorted(x for x in hit_positions if z_start <= x <= z_end)
    if len(hits) < p.min_stretch_sites:
        return []

    hit_set = set(hits)
    n = z_end - z_start + 1
    ll_1 = math.log(p.p_mixed / p.p_clean)                # ~ +2.639
    ll_0 = math.log((1.0 - p.p_mixed) / (1.0 - p.p_clean))  # ~ -0.4055

    # 动态规划：s0 = 当前在 CLEAN 态最大对数似然比，s1 = 当前在 MIXED 态最大对数似然比
    s0 = 0.0
    s1 = -p.trans_enter
    back0 = bytearray(n)  # 0=from CLEAN, 1=from MIXED
    back1 = bytearray(n)

    for idx in range(n):
        pos = z_start + idx
        emit = ll_1 if pos in hit_set else ll_0

        # 转移到 CLEAN (emit_clean = 0 基准)
        c_stay = s0
        c_from_m = s1 - p.trans_exit
        if c_from_m > c_stay:
            ns0 = c_from_m
            back0[idx] = 1
        else:
            ns0 = c_stay
            back0[idx] = 0

        # 转移到 MIXED
        m_from_c = s0 - p.trans_enter + emit
        m_stay = s1 + emit
        if m_stay >= m_from_c:
            ns1 = m_stay
            back1[idx] = 1
        else:
            ns1 = m_from_c
            back1[idx] = 0

        s0, s1 = ns0, ns1

    # 回溯最优隐状态路径
    state = 1 if s1 > s0 else 0
    states = bytearray(n)
    for idx in range(n - 1, -1, -1):
        states[idx] = state
        state = back1[idx] if state == 1 else back0[idx]

    # 提取连续 MIXED 区间并收缩到首末实际双峰位点
    raw_segs: List[Tuple[int, int]] = []
    i = 0
    while i < n:
        if states[i] == 1:
            j = i
            while j + 1 < n and states[j + 1] == 1:
                j += 1
            raw_segs.append((z_start + i, z_start + j))
            i = j + 1
        else:
            i += 1

    out: List[Tuple[int, int, int]] = []
    for a, b in raw_segs:
        seg_hits = [x for x in hits if a <= x <= b]
        if not seg_hits:
            continue
        s_a, s_b, cnt = seg_hits[0], seg_hits[-1], len(seg_hits)
        length = s_b - s_a + 1
        density = 100.0 * cnt / max(1, length)
        is_std = (length >= p.min_seg_len and cnt >= p.min_seg_sites and density >= p.min_seg_density)
        is_stretch = (cnt >= p.min_stretch_sites and density >= p.min_stretch_density)
        if is_std or is_stretch:
            out.append((s_a, s_b, cnt))
    return out


def _longest_stretch(positions: Sequence[int], max_gap: int = 2) -> int:
    if not positions:
        return 0
    best = cur = 1
    for a, b in zip(positions, positions[1:]):
        if b - a <= max_gap:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 1
    return best


def site_mix_evidence(sig: BaseSignal, *, has_real_trace: bool) -> Dict:
    """对 CLEAN 段内单个双峰位点计算结构化物理/统计混合证据。

    返回 {artifact: bool, artifact_reason: str, llr: float, high_conf: bool}。
    - artifact=True 表示明确的色谱物理伪影（邻峰拖尾、染料团、滑移、压缩、首端区）；
    - llr > 0 支持真实位点双等位混合，llr < 0 倾向单克隆噪声；
    - high_conf=True 仅在高质量、高 Z、高 AF 且无伪迹掩码时成立。
    """
    if sig.degenerate:
        return {"artifact": True, "artifact_reason": "degenerate_window", "llr": -4.0, "high_conf": False}
    if sig.is_pullup:
        return {"artifact": True, "artifact_reason": "pullup", "llr": -4.0, "high_conf": False}
    if not sig.sec_colocalized and has_real_trace:
        return {"artifact": True, "artifact_reason": "neighbor_bleed", "llr": -3.5, "high_conf": False}
    if "dye_blob" in sig.flags:
        return {"artifact": True, "artifact_reason": "dye_blob", "llr": -3.0, "high_conf": False}
    if "poly_merged" in sig.flags:
        return {"artifact": True, "artifact_reason": "poly_merged", "llr": -3.0, "high_conf": False}
    if "slippage" in sig.flags:
        return {"artifact": True, "artifact_reason": "slippage", "llr": -3.0, "high_conf": False}
    if "degraded" in sig.flags:
        return {"artifact": True, "artifact_reason": "degraded", "llr": -3.0, "high_conf": False}
    if "front_hard" in sig.flags:
        return {"artifact": True, "artifact_reason": "front_hard", "llr": -2.5, "high_conf": False}
    if "front_gray" in sig.flags:
        return {"artifact": True, "artifact_reason": "front_gray", "llr": -1.5, "high_conf": False}

    # 连续对数似然比评分（仅用物理可解释项）
    llr = 0.0
    # 1. AF 贡献：真实双克隆混合通常 AF >= 0.25；0.15-0.23 在单 read 中多为通道噪声
    if sig.af >= 0.30:
        llr += 2.2
    elif sig.af >= 0.23:
        llr += 1.0
    elif sig.af >= 0.15:
        llr -= 0.4
    else:
        llr -= 1.5

    # 2. 有效质量贡献：低 Q 碱基上的双峰极可能是测序噪声而非真双等位
    if sig.q_eff >= 35:
        llr += 1.2
    elif sig.q_eff >= 25:
        llr += 0.5
    elif sig.q_eff < 18:
        llr -= 1.8

    # 3. 通道对自适应背景 Z-score：显著高出局部同通道对背景
    if sig.mixed_z is not None:
        if sig.mixed_z >= 10.0:
            llr += 1.2
        elif sig.mixed_z >= 6.0:
            llr += 0.6
        elif sig.mixed_z < 4.5:
            llr -= 1.2
    elif sig.af >= 0.25:
        # 合成无背景样本或极短序列：适度中性偏正
        llr += 0.5

    # 4. 真实峰图的主峰分流检查：两克隆混合时主峰高度必然被次等位分流压低；
    # 若主峰高度丝毫未降（rel_height >= 0.96）且 AF 不高（< 0.35）且存在局部背景/
    # 中低 Z（非零本底极端干净峰），高度疑似加性串扰
    if has_real_trace:
        if sig.rel_height <= 0.82:
            llr += 0.8
        elif (
            sig.rel_height >= 0.96
            and sig.af < 0.35
            and sig.mixed_z is not None
            and sig.mixed_z < 20.0
        ):
            llr -= 1.2
        if sig.local_bg_r is not None and sig.local_bg_r >= 0.05:
            # 局部通道对背景本底偏高（易串扰上下文）
            llr -= 0.8

    high_conf = (llr >= 2.6 and sig.af >= 0.23 and sig.q_eff >= 25)
    return {
        "artifact": False,
        "artifact_reason": "",
        "llr": round(llr, 2),
        "high_conf": high_conf,
    }


def segment_read(
    profile: TraceProfile,
    reliable_zone: Optional[Dict] = None,
    *,
    tracy_calls: Optional[Dict] = None,
    trimmed_peaks: Optional[Sequence[Optional[int]]] = None,
    mixed_params: Optional[MixedParams] = None,
    hmm_params: HMMParams = DEFAULT_HMM,
    instrument: Optional[str] = None,
) -> ReadSegmentResult:
    """基于 Layer 1 TraceProfile 运行统一的 Read 级双峰检出与 Viterbi 分段。"""
    mp = mixed_params or load_mixed_params(instrument)
    # 沿用核心区作为 read 级双峰评估边界（避免尾端低信噪扩展区误判套峰）
    cz = core_zone(reliable_zone)
    z_start = int((cz or {}).get("start") or 1)
    z_end = int((cz or {}).get("end") or len(profile))
    has_real_trace = profile.has_trace and profile.median_spacing >= 4.0

    # 1. 从 TraceProfile 提取同位共峰硬检出与软检出双峰（一次遍历，零重复扫 trace）
    hard_entries: List[Dict] = []
    soft_entries: List[Dict] = []
    hmm_hits: List[int] = []
    floor_hits: List[int] = []
    pullup_excluded = 0

    for sig in profile.signals:
        if not in_zone(cz, sig.pos):
            continue
        if sig.is_pullup and sig.sec_ratio > mp.ratio_floor:
            pullup_excluded += 1
            continue
        if sig.degenerate or sig.is_pullup or sig.has_artifact_mask or sig.is_front_hard:
            continue
        # 物理同位共峰门控：真实峰图上直接过滤邻峰拖尾串扰
        if has_real_trace and not sig.sec_colocalized:
            continue
        if sig.sec_ratio <= mp.soft_ratio_floor:
            continue

        if sig.sec_ratio <= mp.ratio_floor:
            soft_entries.append({
                "pos": sig.pos,
                "ratio": round(sig.sec_ratio, 3),
                "secondary_base": sig.secondary_base,
                "called_base": sig.called,
            })
            continue

        # 硬检出带：检查自适应通道对背景阈值（同时兼容均匀全程混合导致的自熄情形）
        floor_hits.append(sig.pos)
        passes_bg = True
        if sig.local_bg_r is not None and sig.local_bg_mad is not None:
            thr = max(mp.ratio_floor, sig.local_bg_r + mp.adaptive_k * mp.mad_scale * sig.local_bg_mad)
            # 自熄救援：若整段局部背景本身已被混合抬高到 >= ratio_floor，且位点 Q 健康
            uniform_mix_bg = (sig.local_bg_r >= mp.ratio_floor and sig.q_raw >= 15)
            passes_bg = (sig.sec_ratio > thr) or uniform_mix_bg
        if not passes_bg:
            continue

        site_ev = site_mix_evidence(sig, has_real_trace=has_real_trace)
        entry = {
            "pos": sig.pos,
            "ratio": round(sig.sec_ratio, 3),
            "secondary_base": sig.secondary_base,
            "mixed_z": sig.mixed_z,
            "rel_height": sig.rel_height,
            "site_mix_llr": site_ev["llr"],
            "site_mix_high_conf": site_ev["high_conf"],
            **({"call_disagrees_with_trace": True} if sig.call_disagrees else {}),
        }
        hard_entries.append(entry)
        # 进 HMM 分段的观测：排除 front_gray，避免引物首端残余噪声触发假套峰
        if "front_gray" not in sig.flags:
            hmm_hits.append(sig.pos)

    # 2. 运行 2-state Viterbi HMM 分段（ReadCall 单一真相源）
    segs = _viterbi_mixed_segments(hmm_hits, z_start, z_end, hmm_params)
    # 兼容均匀全 read 混合（如合成 30%/50% 全 read 均匀次峰）：若背景自熄导致
    # hard_entries 覆盖过密或 Viterbi 命中，均由 segs 捕获
    eff_len = max(1, z_end - z_start + 1)
    if segs:
        cov = round(sum(b - a + 1 for a, b, _n in segs) / float(eff_len), 3)
        first_a = segs[0][0]
        if first_a - z_start > hmm_params.shift_offset:
            rc_state = _rc.SHIFT_AFTER_POINT
            bp = first_a
        elif cov >= hmm_params.template_cov:
            rc_state = _rc.MIXED_TEMPLATE
            bp = None
        else:
            rc_state = _rc.LOCAL_MIXED
            bp = None
    else:
        cov = 0.0
        rc_state = _rc.OK
        bp = None

    # 3. 构造与 ReadCall 同源的 mixed_profile（彻底消除 ReadCall vs mixed_profile 互相打架）
    positions = [e["pos"] for e in hard_entries]
    ratios = [e["ratio"] for e in hard_entries]
    n_sites = len(positions)
    span = [positions[0], positions[-1]] if positions else None
    longest = _longest_stretch(positions, max_gap=2)
    cv = _ratio_cv(ratios)
    med_r = sorted(ratios)[len(ratios) // 2] if ratios else None
    minor_frac = round(med_r / (1.0 + med_r), 3) if med_r is not None else None
    q_list = [s.q_raw for s in profile.signals]
    q_ratio = _q_ratio(positions, q_list)
    read_len = max(1, len(profile))
    thirds = _thirds(positions, read_len)
    span_frac = ((positions[-1] - positions[0]) / float(read_len)) if n_sites >= 2 else 0.0

    # 与 ReadCall 严格一致的分级：
    # - 套峰（MIXED_TEMPLATE / SHIFT_AFTER_POINT）或连续双峰段 ≥ stretch_min → widespread
    # - 局部套峰（LOCAL_MIXED）→ local
    # - 稀疏均匀多点克隆混合（≥5 点、比值高度一致、分布广、高 Q，如 S14）→ widespread (sparse_consistent)
    # - 其余按形态归 noise / local / scattered / none
    if rc_state in (_rc.MIXED_TEMPLATE, _rc.SHIFT_AFTER_POINT):
        mp_class = "widespread"
        mp_reason = "hmm_shift_after_point" if rc_state == _rc.SHIFT_AFTER_POINT else "hmm_mixed_template"
    elif longest >= mp.stretch_min and q_ratio >= mp.site_q_ratio_min:
        mp_class = "widespread"
        mp_reason = "contiguous_stretch"
    elif rc_state == _rc.LOCAL_MIXED:
        mp_class = "local"
        mp_reason = "hmm_local_mixed"
    elif n_sites <= 1:
        mp_class = "none"
        mp_reason = "below_min"
    elif n_sites < mp.widespread_min:
        mp_class = "scattered"
        mp_reason = "few_sites"
    elif q_ratio < mp.site_q_ratio_min:
        mp_class = "noise"
        mp_reason = "low_site_quality"
    elif span_frac <= mp.segment_span_max or sum(1 for t in thirds if t > 0) < 2:
        mp_class = "local"
        mp_reason = "concentrated_segment"
    elif cv is not None and cv < mp.ratio_cv_max:
        mp_class = "widespread"
        mp_reason = "consistent_spread"
    else:
        mp_class = "noise"
        mp_reason = "inconsistent_ratios"

    profile_dict: Dict = {
        "class": mp_class,
        "class_reason": mp_reason,
        "count": n_sites,
        "positions": positions,
        "span": span,
        "longest_stretch": longest,
        "median_ratio": round(med_r, 3) if med_r is not None else None,
        "minor_fraction": minor_frac,
        "ratio_cv": round(cv, 3) if cv is not None else None,
        "site_q_ratio": round(q_ratio, 3),
        "thirds": thirds,
        "pullup_excluded": pullup_excluded,
        "tracy_corroboration": None,
        "hmm_state": rc_state,
    }

    # 可选 tracy 次级调用印证（仅作附加证据，不改分级）
    if tracy_calls is not None and trimmed_peaks is not None:
        corrob_in = [{**e, "pullup": False, "called_base": profile.bases[e["pos"] - 1]} for e in hard_entries]
        tracy_info = _tracy_mixed_corroboration(corrob_in, list(trimmed_peaks), tracy_calls, zone=cz)
        profile_dict["tracy_corroboration"] = tracy_info
        tags = {e["pos"]: e.get("tracy") for e in corrob_in}
        for d in hard_entries:
            d["tracy"] = tags.get(d["pos"])

    return ReadSegmentResult(
        state=rc_state,
        segments=[[a, b, c] for a, b, c in segs],
        breakpoint=bp,
        coverage=cov,
        mixed_detail=hard_entries,
        mixed_soft=soft_entries,
        mixed_positions=positions,
        mixed_profile=profile_dict,
        raw_hits_in_zone=hmm_hits,
    )
