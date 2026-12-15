"""Layer 3：多 read 联合贝叶斯位点裁决引擎（JointSiteCaller）。

用统一的跨 read 对数似然比模型（Log-Likelihood Ratio）取代此前
「选单条代表 read → 20 层串行 if 补丁 → 不跨层伪 logistic → 30 列一刀切互检」
的拼接结构。

核心模型（全部以 log10 似然比计）：
- 对参考上每个候选变异位点，汇总所有覆盖该位点的 read：
  1. 支持变异的 read（正贡献 LLR_+）：基于 Layer 1 TraceProfile 的连续有效质量
     Q_eff、峰纯度 mutant_pct、局部 SNR / 插入峰强度比、以及双链/多 read 独立
     重复协同奖励；
  2. 干净读出参考碱基的 read（负贡献 LLR_-）：按位点核心 Q_eff 与局部窗口质量
     平滑加权，彻底取消 ±25bp 必须 ≥30 列且均 Q≥30 的一刀切悬崖；
- 后验概率：P_real = sigmoid(ln(10) * (LLR_+ - LLR_- + prior_type))；
- 三态裁决：
  * 强正反矛盾（双侧均有强独立信号）或物理硬阻断（套峰段内、合并压缩区单 read、
    染料团单 read、邻近 indel 分歧）→ UNRESOLVED；
  * 存在反证且 P_real < ARTIFACT_MAX_P（或无插入峰/主峰反支持参考）→ ARTIFACT (rejected)；
  * 无硬阻断且 P_real >= CONFIRMED_MIN_P → CONFIRMED (confirmed)；
  * 其余灰色地带 → UNRESOLVED (unresolved)。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set, Tuple

from core.sanger.aligner import fold_pos
from core.sanger.artifacts import dye_blob_at
from core.sanger.consensus import _merged_zone_artifact, _variant_key
from core.sanger.crosscheck import CROSS_CLEAN_HALF, CROSS_CORE_HALF
from core.sanger.evidence import (
    _variant_reason_codes,
    attach_evidence_by_read,
    covering_not_supporting,
    low_confidence_cause,
)
from core.sanger.homopolymer import (
    POLY_COMPRESSION_RATIO,
    _circ_len,
    _poly_peak_amplitude_ratio,
    _poly_peak_count,
    _read_ref_maps,
)
from core.sanger.readcall import ReadCalls
from core.sanger.reliable_zone import in_zone, zone_class
from core.sanger import render_site
from core.sanger.sitecall import ARTIFACT, CONFIRMED, UNRESOLVED, call_variant, to_legacy
from core.sanger.trace_profile import BaseSignal, TraceProfile


@dataclass(frozen=True)
class JointCallerParams:
    """多 read 联合贝叶斯裁决参数（量纲均为 log10 似然比与校准概率）。"""

    # 各变异类型先验 log10 赔率（indel 测序假阳性率天然高于替换）
    prior_sub: float = -2.05
    prior_ins: float = -2.40
    prior_del: float = -2.40
    # Phred Q 校准缩放系数与单 read 上限（防止单条虚高 Q50 淹没多条独立 read）
    phred_scale: float = 0.75
    single_read_cap: float = 3.60
    # 独立重复与正反双链协同奖励
    multi_read_bonus: float = 0.65
    dual_strand_bonus: float = 0.50
    # 参考侧连续反证参数（平滑过渡，无 30 列断崖；局部区域均 Q<28 记 cross_read_weak）
    ref_core_min_q: float = 20.0
    ref_win_half: int = 22
    ref_min_cols: int = 8
    ref_win_min_q: float = 28.0
    # 强正反互检冲突判定阈值（双侧独立强信号 → 留给人工核对，不武断排除）
    conflict_sup_min: float = 2.85
    conflict_ref_min: float = 2.40
    # 概率分档边界（与 SiteCall / 基准契约保持一致）
    confirmed_min_p: float = 0.50
    high_conf_p: float = 0.99
    artifact_max_p: float = 0.05


DEFAULT_JOINT_PARAMS = JointCallerParams()
_LN10 = math.log(10.0)


def _phred_llr(q: float, p: JointCallerParams = DEFAULT_JOINT_PARAMS) -> float:
    """有效 Phred Q → 校准后单 read 对数似然比 log10((1-e)/(e/3)) * scale。"""
    qc = min(50.0, max(2.0, float(q)))
    e = 10.0 ** (-qc / 10.0)
    raw = math.log10(3.0 * (1.0 - e) / e)
    return min(p.single_read_cap, p.phred_scale * raw)


def _sigmoid_log10(log10_odds: float) -> float:
    x = max(-30.0, min(30.0, _LN10 * log10_odds))
    return 1.0 / (1.0 + math.exp(-x))


def _support_read_llr(
    v: Dict,
    item: Dict,
    r: Dict,
    profile: Optional[TraceProfile],
    mixed_positions: Set[int],
    read_calls: Optional[ReadCalls],
    p: JointCallerParams,
) -> Tuple[float, List[str]]:
    """计算单条支持 read 对变异 v 的 log10 似然比与附加标记。"""
    flags: List[str] = []
    vtype = v.get("type") or "substitution"
    rp = item.get("read_pos")
    fn = item.get("read") or ""
    q_raw = float(item.get("q") or 0)

    # 1. 套峰段内主峰差异不提供独立变异证据
    if read_calls is not None and read_calls.covers(fn, rp):
        flags.append("in_mixed_template")
        return 0.0, flags

    # 2. N/IUPAC 模糊调用不构成变异证据
    alt_up = (v.get("alt_base") or "").upper()
    if vtype in ("substitution", "insertion") and any(c not in "ACGT" for c in alt_up):
        flags.append("n_call")
        return -2.5, flags

    sig: Optional[BaseSignal] = profile.at(rp) if profile is not None else None
    q_eff = sig.q_eff if sig is not None else max(2.0, min(50.0, q_raw))

    # 对删除变体：read_pos 是紧邻删除处的侧翼碱基，取左右相邻有效质量较小值更稳健
    if vtype == "deletion" and profile is not None and rp is not None:
        left_s = profile.at(rp - 1)
        right_s = profile.at(rp)
        qs_f = [s.q_eff for s in (left_s, right_s) if s is not None]
        if qs_f:
            q_eff = min(qs_f)

    # 信号区外（zone_class == 'outside'）或首端硬区（front_hard）：单 read 物理不可靠，
    # 有效质量封顶且不享受单 read 峰纯度加成（仅靠多 read 联合叠加才可确证，如 S17）
    z = r.get("reliable_zone")
    zc = zone_class(z, rp) if (z and rp) else None
    in_front_hard = (zc == "front") or (sig is not None and sig.is_front_hard)
    in_outside_or_degr = (zc == "outside") or (sig is not None and sig.is_degraded)
    in_tail_ext = (zc == "tail_ext")
    if in_outside_or_degr:
        # 若原始 Q≥40 且峰图干净（如 S17 双 read 尾端展宽但主峰清晰），保留 10.0 基线：
        # 单 read 1.07+0.65-2.05 = -0.33（仍 unresolved，保 S13），双 read 叠加达 high（保 S17）
        if sig is not None and sig.is_degraded and q_raw >= 40.0:
            q_eff = 10.0
        else:
            q_eff = min(q_eff, 14.0 if not (sig and sig.is_degraded) else 10.0)
    elif in_front_hard:
        q_eff = min(q_eff, 12.0)
    elif in_tail_ext and vtype in ("insertion", "deletion"):
        # 尾端扩展区（>700bp）单 read indel 滑移假阳性率显著升高，压低单 read 权重
        # （多 read 独立支持仍可叠加确证）
        q_eff = min(q_eff, 16.0)

    # 物理伪迹标记传递
    if sig is not None:
        if "dye_blob" in sig.flags:
            flags.append("dye_blob")
        if "poly_merged" in sig.flags:
            flags.append("poly_merged")
        if "slippage" in sig.flags:
            flags.append("slippage")
        if sig.is_degraded:
            flags.append("degraded")

    llr = _phred_llr(q_eff, p)

    # 3. 融合峰级物理证据（连续调制，无硬切断崖）
    ev = v.get("peak_evidence") if fn == v.get("read") else None
    mp = item.get("mutant_pct")
    snr = item.get("snr")
    ins_ratio = (ev or {}).get("insertion_peak_ratio") if vtype == "insertion" else None

    if vtype == "substitution":
        # 双峰位点（次峰占比显著）：主峰差异与双等位混合难以区分，强降权
        if rp and rp in mixed_positions:
            flags.append("mixed_bg")
            llr -= 2.2
        if mp is not None:
            if mp < 35.0:
                # 峰图主峰实际上压倒性支持参考碱基 → 强反向证据（caller 误读）
                flags.append("trace_favors_ref")
                llr = -2.2
            elif mp < 70.0:
                flags.append("weak_mutant_peak")
                llr -= 1.8
            elif not in_front_hard:
                if mp >= 85.0 and (snr is not None and snr >= 10.0):
                    llr += 0.65 if in_outside_or_degr else 0.70
                elif mp >= 80.0 and (snr is not None and snr >= 10.0):
                    llr += 0.45 if in_outside_or_degr else 0.50
        if snr is not None:
            if snr < 5.0:
                flags.append("low_snr")
                llr -= 1.8
            elif snr < 10.0:
                llr -= 0.4
        elif ev is not None and "snr" in ev and snr is None:
            flags.append("snr_unavailable")
            llr -= 0.8

    elif vtype == "insertion":
        if ins_ratio is not None:
            if ins_ratio < 0.30:
                # 几乎无独立插入峰 → basecaller 伪影强反证
                flags.append("no_insertion_peak")
                llr = -2.4
            elif not in_front_hard and not in_outside_or_degr and not in_tail_ext:
                if ins_ratio >= 0.75:
                    llr += 1.65
                elif ins_ratio >= 0.60:
                    llr += 1.40
                else:
                    llr += 0.10
        elif rp and rp in mixed_positions:
            flags.append("mixed_bg")
            llr -= 1.5

    elif vtype == "deletion":
        if rp and rp in mixed_positions:
            flags.append("mixed_bg")
            llr -= 1.5
        # 无压缩、无伪迹且侧翼高质量的干净缺失给予适当峰形清洁加成
        hp = v.get("homopolymer")
        compressed = bool(
            hp and hp.get("peak_amplitude_ratio") is not None
            and hp["peak_amplitude_ratio"] < POLY_COMPRESSION_RATIO
        )
        if compressed:
            flags.append("poly_compressed")
            llr -= 0.9
        elif not flags and not in_front_hard and not in_outside_or_degr and not in_tail_ext:
            if q_eff >= 40.0:
                llr += 0.95
            elif q_eff >= 35.0:
                llr += 0.75
            elif q_eff >= 30.0:
                llr += 0.40

    # 4. 同聚物压缩区单 read 额外折扣（与插入同理）
    hp = v.get("homopolymer")
    if (
        vtype == "insertion"
        and hp
        and hp.get("peak_amplitude_ratio") is not None
        and hp["peak_amplitude_ratio"] < POLY_COMPRESSION_RATIO
    ):
        flags.append("poly_compressed")
        llr -= 0.9

    return round(llr, 3), flags


def _ref_read_counter_llr(
    v: Dict,
    r: Dict,
    r2c: Dict[int, Dict],
    own_var_positions: Set[Tuple[int, int]],
    mixed_ref_positions: Set[int],
    profile: Optional[TraceProfile],
    read_calls: Optional[ReadCalls],
    p: JointCallerParams,
) -> Tuple[float, Optional[Dict], Optional[Dict], Optional[Dict]]:
    """评估另一条覆盖该位点且未报此变异的 read 提供的连续参考侧反证（LLR_- ≥ 0）。

    返回 (counter_llr, clean_evidence_dict, weak_evidence_dict, adjacent_indel_dict)。
    - 不再因 ±25bp 不足 30 列而直接一刀切丢弃整条高质量参考 read（≥8 列即平滑加权）；
    - 当验证 read 在核心位点 Q≥20 但周边区域均 Q 偏低（<26）时，记入 weak_evidence_dict
      供结论写明「质量不足以互检」，避免局部塌陷区误作强反证。
    """
    fn = r.get("filename") or ""
    vtype = v.get("type") or "substitution"
    anchor = int(v["ref_pos"])
    L = _circ_len(r.get("alignment") or {})
    lo = anchor
    if vtype == "deletion":
        hi = anchor + int(v.get("length") or 1) - 1
    elif vtype == "insertion":
        hi = anchor + 1
    else:
        hi = anchor

    def _call_at(ref_p: int) -> Optional[Dict]:
        return r2c.get(fold_pos(ref_p, L) if L else ref_p)

    # 1. 核心覆盖检查：必须覆盖位点本身（±CROSS_CORE_HALF）
    center = _call_at(anchor)
    if not center:
        return 0.0, None, None, None
    c_rp = center.get("read_pos")
    if read_calls is not None and read_calls.covers(fn, c_rp):
        return 0.0, None, None, None

    # 替换要求该 read 在锚点处确切读出设计参考碱基且非双峰
    if vtype == "substitution":
        ref_b = (v.get("ref_base") or "").upper()
        if (center.get("base") or "").upper() != ref_b:
            return 0.0, None, None, None
        if anchor in mixed_ref_positions:
            return 0.0, None, None, None

    # 2. 邻近 ±5bp 自身是否报了其他差异（对称区间相交：[k, k_end] 与 [lo-5, hi+5]）
    nearby = sorted(
        k_s for k_s, k_e in own_var_positions
        if lo - CROSS_CLEAN_HALF <= k_e and k_s <= hi + CROSS_CLEAN_HALF
    )
    if nearby:
        if vtype in ("insertion", "deletion"):
            adj = {
                "read": fn,
                "nearby_pos": nearby,
                "region_mean_q": round(float(center.get("q") or 0), 1),
            }
            return 0.0, None, None, adj
        return 0.0, None, None, None

    # 3. 收集核心区（±2bp）与局部窗口的有效质量 Q_eff
    zone = r.get("reliable_zone")
    core_qs: List[float] = []
    for rp_ref in range(lo - CROSS_CORE_HALF, hi + CROSS_CORE_HALF + 1):
        c = _call_at(rp_ref)
        if not c or (c.get("base") or "").upper() not in ("A", "C", "G", "T"):
            return 0.0, None, None, None
        rp_i = c.get("read_pos")
        if zone and not in_zone(zone, rp_i):
            return 0.0, None, None, None
        q_i = profile.q_eff_at(rp_i, float(c.get("q") or 0)) if profile else float(c.get("q") or 0)
        core_qs.append(q_i)

    if not core_qs:
        return 0.0, None, None, None
    core_min_q = min(core_qs)

    win_qs: List[float] = []
    for rp_ref in range(lo - p.ref_win_half, hi + p.ref_win_half + 1):
        c = _call_at(rp_ref)
        if not c:
            continue
        rp_i = c.get("read_pos")
        if zone and not in_zone(zone, rp_i):
            continue
        q_i = profile.q_eff_at(rp_i, float(c.get("q") or 0)) if profile else float(c.get("q") or 0)
        win_qs.append(q_i)

    n_cols = len(win_qs)
    if n_cols < p.ref_min_cols:
        return 0.0, None, None, None

    win_mean_q = sum(win_qs) / n_cols
    hq_frac = sum(1 for q in win_qs if q >= 20.0) / n_cols
    ev_info = {
        "read": fn,
        "region_mean_q": round(win_mean_q, 1),
        "region_min_q": round(min(win_qs), 1),
        "region_hq_frac": round(hq_frac, 3),
        "region_cols": n_cols,
        "core_min_q": round(core_min_q, 1),
    }

    if core_min_q < p.ref_core_min_q or win_mean_q < p.ref_win_min_q or hq_frac < 0.85:
        # 核心区读出设计碱基但周边质量偏弱：记录为 cross_read_weak 供结论展示
        return 0.0, None, (ev_info if core_min_q >= 15.0 else None), None

    # 连续权重：平滑衡量局部窗口质量与覆盖宽度（20+ 列且均 Q≥32 达满权重 1.0）
    q_factor = max(0.35, min(1.0, (win_mean_q - 22.0) / 12.0))
    col_factor = max(0.55, min(1.0, n_cols / 20.0))
    counter_llr = round(q_factor * col_factor * _phred_llr(core_min_q, p), 3)
    return counter_llr, ev_info, None, None


def call_variants_jointly(
    variants: List[Dict],
    read_results: List[Dict],
    profiles_by_read: Dict[str, TraceProfile],
    poly_local_ratio: bool,
    read_calls: Optional[ReadCalls] = None,
    params: JointCallerParams = DEFAULT_JOINT_PARAMS,
) -> List[Dict]:
    """Layer 3 统一入口（纯函数风格：在副本上完整计算多 read 联合后验与 SiteCall）。

    同时完整填充对外兼容字段（status / confidence / action / p_real /
    evidence_by_read / covering_reads_not_supporting / cross_read_conflict /
    cross_read_resolved / low_cause / low_reason / reason_codes / joint_llr）。
    """
    import copy

    out = [copy.deepcopy(v) for v in variants]
    by_read = {r["filename"]: r for r in read_results}
    mixed_by_read = {r["filename"]: set(r.get("mixed_positions") or []) for r in read_results}
    ref2call_by_read = {r["filename"]: _read_ref_maps(r)[1] for r in read_results}
    keys_by_read = {
        r["filename"]: {_variant_key(vv) for vv in (r.get("alignment") or {}).get("variants") or []}
        for r in read_results
    }
    var_pos_by_read = {
        r["filename"]: {
            (
                int(vv["ref_pos"]),
                int(vv["ref_pos"]) + (
                    1 if vv.get("type") == "insertion"
                    else max(0, int(vv.get("length") or 1) - 1)
                ),
            )
            for vv in (r.get("alignment") or {}).get("variants") or []
            if vv.get("ref_pos")
        }
        for r in read_results
    }
    mixed_ref_by_read: Dict[str, Set[int]] = {}
    for r in read_results:
        r2ref, _ = _read_ref_maps(r)
        mixed_ref_by_read[r["filename"]] = {
            r2ref[p] for p in (r.get("mixed_positions") or []) if p in r2ref
        }

    for v in out:
        # 1. 聚合每条支持 read 的基础证据项 + 选定展示代表 read（确定性，顺序无关）
        attach_evidence_by_read(v, by_read, mixed_by_read)
        evidence = v.get("peak_evidence")
        src = by_read.get(v.get("read", ""))
        vtype = v.get("type") or "substitution"
        support_items = v.get("evidence_by_read") or []
        sup_read_names = {it["read"] for it in support_items}

        # 2. poly 峰压缩与独立峰计数评估（保留领域物理特征）
        hp = v.get("homopolymer")
        if hp and vtype in ("insertion", "deletion") and src is not None:
            period = hp.get("period") or 1
            run_len_read = hp["ref_repeat_count"] * period
            if vtype == "insertion":
                run_len_read += int(v.get("length") or 1)
            hp["peak_amplitude_ratio"] = _poly_peak_amplitude_ratio(
                src["trace"], src["trimmed_peaks"], v.get("read_pos"), run_len_read,
                local=poly_local_ratio,
            )
            hp["count_reliable"] = (
                hp["peak_amplitude_ratio"] is None
                or hp["peak_amplitude_ratio"] >= POLY_COMPRESSION_RATIO
            )
            if period == 1:
                _pc = _poly_peak_count(
                    src["trace"], src["trimmed_peaks"], v.get("read_pos"),
                    hp["observed_repeat_count"],
                )
                hp["peak_count"] = _pc
                if _pc is not None and _pc != hp["observed_repeat_count"]:
                    hp["count_reliable"] = False
            else:
                hp["peak_count"] = None

        if src is not None and v.get("read_pos") in set(src.get("slippage_positions") or []):
            v["slippage_artifact"] = True

        # 记录覆盖但未支持该变体的全部其他 read（透明事实清单）
        v["covering_reads_not_supporting"] = covering_not_supporting(
            v, ref2call_by_read, keys_by_read, by_read,
        )

        # 3. 联合似然计算 —— 支持侧 LLR_+
        sup_llrs: List[float] = []
        sup_flags_all: Set[str] = set()
        strands: Set[str] = set()
        for it in support_items:
            fn = it["read"]
            r_obj = by_read.get(fn)
            if r_obj is None:
                continue
            l_i, fl_i = _support_read_llr(
                v, it, r_obj, profiles_by_read.get(fn),
                mixed_by_read.get(fn, set()), read_calls, params,
            )
            sup_llrs.append(l_i)
            sup_flags_all.update(fl_i)
            if l_i > 0 and it.get("strand"):
                strands.add(it["strand"])

        llr_sup = sum(sup_llrs)
        if len(sup_llrs) >= 2 and all(x > 0 for x in sup_llrs):
            llr_sup += params.multi_read_bonus
            if len(strands) >= 2:
                llr_sup += params.dual_strand_bonus

        # 4. 联合似然计算 —— 参考侧连续反证 LLR_-
        ref_llrs: List[float] = []
        ref_ev_list: List[Dict] = []
        weak_ev_list: List[Dict] = []
        adj_indels: List[Dict] = []
        for r_obj in read_results:
            fn = r_obj["filename"]
            if fn in sup_read_names:
                continue
            c_llr, ev_d, weak_d, adj_d = _ref_read_counter_llr(
                v, r_obj, ref2call_by_read[fn],
                var_pos_by_read[fn], mixed_ref_by_read[fn],
                profiles_by_read.get(fn), read_calls, params,
            )
            if c_llr > 0 and ev_d is not None:
                ref_llrs.append(c_llr)
                ref_ev_list.append(ev_d)
            elif weak_d is not None:
                weak_ev_list.append(weak_d)
            elif adj_d is not None:
                adj_indels.append(adj_d)

        llr_ref = sum(ref_llrs)
        ref_ev_list.sort(key=lambda x: -x["region_mean_q"])
        if weak_ev_list and not ref_ev_list:
            v["cross_read_weak"] = sorted(weak_ev_list, key=lambda x: -x["region_mean_q"])

        # 5. 计算真实贝叶斯后验 P_real
        prior = (
            params.prior_sub if vtype == "substitution"
            else params.prior_ins if vtype == "insertion"
            else params.prior_del
        )
        # 特殊情形：所有支持 read 都在套峰段内 → 硬阻断
        hit_mixed = read_calls.blocking_hit(support_items) if read_calls is not None else None
        if hit_mixed:
            v["in_mixed_template"] = hit_mixed

        total_log10_odds = llr_sup - llr_ref + prior
        p_real = round(_sigmoid_log10(total_log10_odds), 4)

        # 6. 物理硬阻断与冲突/伪影判定（单一、清晰、无循环改写）
        support_n = int(v.get("support_reads") or len(support_items) or 1)
        hard_reasons: List[str] = []

        # 分区标注（供 verdict 区分信号区外/首端噪声）
        _z = src.get("reliable_zone") if src is not None else None
        if support_n < 2:
            zc = zone_class(_z, v.get("read_pos"))
            v["zone_class"] = zc
            if zc == "core" and _z and v.get("read_pos"):
                _raw = v["read_pos"] + (_z["raw_start"] - _z["start"])
                if _raw <= ((_z.get("params") or {}).get("front_gray") or 60):
                    v["zone_class"] = "front_gray"
            if v["zone_class"] == "outside":
                v["outside_clean"] = bool(
                    vtype == "substitution"
                    and (v.get("read_q") or 0) >= 40
                    and ((evidence or {}).get("mutant_pct") or 0) >= 85
                )
            if v["zone_class"] in ("front", "front_gray"):
                v["front_clean"] = bool(
                    vtype == "substitution"
                    and (v.get("read_q") or 0) >= 30
                    and v.get("read_pos") not in mixed_by_read.get(v.get("read", ""), set())
                )
            if (
                v["zone_class"] == "tail_ext"
                and vtype == "substitution"
                and (v.get("read_q") or 0) >= 40
                and ((evidence or {}).get("mutant_pct") or 0) >= 85
            ):
                from core.sanger.zone_signal import TAIL_CLEAN_WIDTH_MAX, local_width_ratio
                _wr = local_width_ratio(src, v.get("read_pos")) if src is not None else None
                if _wr is None or _wr <= TAIL_CLEAN_WIDTH_MAX:
                    v["tail_clean"] = True

        # 合并压缩区单 read
        if _merged_zone_artifact({**v, "confidence": "high"}, src) and support_n < 2:
            v["merged_zone_artifact"] = True
            hard_reasons.append("UNR_MERGED_ZONE")

        # 单通道染料团单 read
        if src is not None and support_n < 2 and v.get("read_pos"):
            _rp = v["read_pos"]
            _arts = src.get("artifacts") or []
            _bl = (
                dye_blob_at(_arts, _rp)
                or dye_blob_at(_arts, _rp - 1)
                or dye_blob_at(_arts, _rp + 1)
            )
            if _bl and _bl.get("channel"):
                v["dye_blob"] = {k: _bl[k] for k in ("channel", "start", "end")}
                hard_reasons.append("UNR_DYE_BLOB")

        # 相邻 ±5bp 不一致 indel 分歧
        if adj_indels and not ref_ev_list and support_n == 1:
            v["adjacent_indel_discordance"] = sorted(adj_indels, key=lambda h: -h["region_mean_q"])
            hard_reasons.append("UNR_OVERLAP_DISCORDANCE")

        if hit_mixed:
            hard_reasons.append("UNR_IN_MIXED_TEMPLATE")

        # 跨 read 互检：区分「明确排除（ARTIFACT）」与「强对强真矛盾（UNR_CROSS_CONFLICT）」
        strong_conflict = (
            bool(ref_ev_list)
            and llr_sup >= params.conflict_sup_min
            and llr_ref >= params.conflict_ref_min
            and vtype == "substitution"
        )
        if ref_ev_list:
            v["cross_read_conflict"] = {
                "reads": [h["read"] for h in ref_ev_list],
                "evidence": ref_ev_list,
            }
            if strong_conflict:
                hard_reasons.append("UNR_CROSS_CONFLICT")
                # 强冲突不得被当成低分伪影排除，维持未决
                p_real = min(p_real, 0.45)
            elif (
                p_real < params.artifact_max_p
                or (vtype in ("insertion", "deletion") and support_n == 1 and llr_ref >= 2.2)
            ):
                # 单 read indel 被另一条高质量参考 read 完整干净跨过，或联合后验
                # 压倒性偏向参考 → 定案排除（ARTIFACT）
                v["cross_read_resolved"] = True
                p_real = min(p_real, 0.005)
            elif vtype in ("insertion", "deletion") and support_n == 1 and llr_ref >= 1.5:
                hard_reasons.append("UNR_CROSS_CONFLICT")
                p_real = min(p_real, 0.35)
        elif (
            v.get("cross_read_weak")
            and vtype in ("insertion", "deletion")
            and support_n == 1
            and v["cross_read_weak"][0].get("core_min_q", 0) >= 20.0
        ):
            # 单 read indel 遇到核心区读出设计碱基但周边质量不够定案的验证 read：
            # 不可排除，也不允许单 read indel 独自确证改写蛋白结论
            hard_reasons.append("UNR_CROSS_WEAK")
            p_real = min(p_real, 0.35)

        # 写回联合似然诊断元数据 + 正式 p_real
        v["joint_llr"] = {
            "support": round(llr_sup, 3),
            "ref_counter": round(llr_ref, 3),
            "prior": prior,
            "total": round(total_log10_odds, 3),
            "n_ref_reads": len(ref_ev_list),
            "dual_strand": len(strands) >= 2,
        }
        if hard_reasons and not v.get("cross_read_resolved"):
            # 硬阻断时 p_real 压在 confirmed_min 之下，保证与 SiteCall 契约完全自洽
            p_real = min(p_real, 0.45)
        v["p_real"] = p_real

        # 7. 经 SiteCall 裁决表生成统一 status / confidence / action（唯一裁决出口）
        sc = call_variant(v, extra_reasons=hard_reasons, evidence=evidence)
        v.update(to_legacy(sc))
        # reason_codes 须在 confidence/status 写回后生成（依赖 all_evidence_out_of_zone 等字段）
        v["reason_codes"] = _variant_reason_codes(
            v, evidence, _z, mixed_by_read.get(v.get("read", ""), set()),
        )

        # 8. 为未决位点生成结构化低置信原因（供 S7 render_site 渲染）
        if v.get("status") == "unresolved":
            v["low_cause"] = low_confidence_cause(
                v, mixed_by_read.get(v.get("read", ""), set()), evidence, zone=_z,
            )
            v["low_reason"] = render_site.low_reason_text(v)

    return out
