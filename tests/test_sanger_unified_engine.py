"""v20 统一 Sanger 四层引擎专项测试：

- Layer 1 (trace_profile.py)：邻峰拖尾串扰 vs 同位共峰分离、无 700bp 硬切的连续 Q_eff；
- Layer 2 (read_segments.py)：2-state Viterbi HMM 套峰分段、ReadCall 与 mixed_profile 同源；
- Layer 3 (joint_caller.py)：多 read 贝叶斯对数似然联合裁决、无 30 列悬崖的连续反证、双链协同；
- Layer 4 (verdict.py / polycall.py)：超长 poly 物理分辨率容差、参考 ORF 偏移与已覆盖坏 read/套峰去一票否决。
"""

import random

from core.sanger.pipeline import analyze
from core.sanger.polycall import COUNT_CONFIRMED, CONFLICTING, aggregate_run, poly_call
from core.sanger.read_segments import segment_read
from core.sanger.trace_profile import build_trace_profile
from tests.abif_utils import make_trace_ab1


def _rand_seq(seed: str, n: int) -> str:
    rng = random.Random(seed)
    return "".join(rng.choice("ACGT") for _ in range(n))


def _gaussian_trace(seq: str, spb: int = 12, sigma: float = 2.2,
                    extra_peaks=None, bleed_at=None):
    """生成真实采样密度（每碱基 12 点）的高斯四通道峰图，用于物理峰形测试。

    extra_peaks: {pos_1based: (base, rel_amp)} 在主峰中心叠加真实同位次峰；
    bleed_at: {pos_1based: (base, edge_amp)} 在窗口右边缘叠加单调外升的邻峰拖尾。
    """
    import math
    n = len(seq)
    total = n * spb + 20
    trace = {b: [0] * total for b in "ACGT"}
    peaks = [i * spb + 10 for i in range(n)]
    extra_peaks = extra_peaks or {}
    bleed_at = bleed_at or {}

    for i, b in enumerate(seq):
        pk = peaks[i]
        for x in range(max(0, pk - 10), min(total, pk + 11)):
            v = int(round(1000.0 * math.exp(-0.5 * ((x - pk) / sigma) ** 2)))
            trace[b][x] += v
        pos = i + 1
        if pos in extra_peaks:
            sb, amp = extra_peaks[pos]
            for x in range(max(0, pk - 10), min(total, pk + 11)):
                v = int(round(1000.0 * amp * math.exp(-0.5 * ((x - pk) / sigma) ** 2)))
                trace[sb][x] += v
        if pos in bleed_at:
            sb, amp = bleed_at[pos]
            # 模拟相邻右侧大峰的指数拖尾（峰心在 pk + 8，窗口右界在 pk + 6）
            bleed_center = pk + 8
            for x in range(max(0, pk - 2), min(total, pk + 16)):
                v = int(round(1000.0 * amp * math.exp(-0.5 * ((x - bleed_center) / 3.0) ** 2)))
                trace[sb][x] += v
    return trace, peaks


# ---------------- Layer 1: TraceProfile ----------------

def test_trace_profile_separates_colocalized_peak_from_neighbor_bleed():
    seq = _rand_seq("tp_bleed", 120)
    # 选两个与相邻碱基不同的位点
    b_true = next(c for c in "ACGT" if c != seq[59])
    b_bleed = next(c for c in "ACGT" if c != seq[89] and c != seq[90])
    trace, peaks = _gaussian_trace(
        seq,
        extra_peaks={60: (b_true, 0.55)},
        bleed_at={90: (b_bleed, 1.4)},
    )
    prof = build_trace_profile(seq, [45] * len(seq), trace, peaks)

    s_true = prof.at(60)
    s_bleed = prof.at(90)
    assert s_true is not None and s_bleed is not None
    assert s_true.sec_colocalized is True, "中心同位次峰必须识别为真实共峰"
    assert s_bleed.sec_ratio > 0.18, "边缘拖尾在全窗积分下确实产生假高比值"
    assert s_bleed.sec_colocalized is False, "窗口边缘单调外升拖尾必须被同位判据剔除"

    # Layer 2 segment_read 必须保留 60、滤掉 90
    seg = segment_read(prof)
    assert 60 in seg.mixed_positions
    assert 90 not in seg.mixed_positions


def test_trace_profile_continuous_q_eff_no_700bp_cliff():
    seq = _rand_seq("tp_qeff", 850)
    trace, peaks = _gaussian_trace(seq)
    prof = build_trace_profile(seq, [45] * len(seq), trace, peaks)
    # 780bp 处峰形锐利、无退化 → Q_eff 保持高质量（不再被 700bp 硬切打低）
    s780 = prof.at(780)
    assert s780 is not None and s780.q_eff >= 40.0
    # 首端硬区（≤30bp）有效质量受物理上限约束
    s15 = prof.at(15)
    assert s15 is not None and s15.q_eff <= 14.0


# ---------------- Layer 2: Viterbi HMM Segmentation ----------------

def test_viterbi_detects_shift_after_point_accurately():
    seq = _rand_seq("hmm_shift", 400)
    # 201..400 模拟 indel 移码后的连续套峰（约 40% 位点双峰）
    rng = random.Random("hmm_shift_pts")
    extra = {}
    for pos in range(201, 395):
        if rng.random() < 0.45:
            sb = next(c for c in "ACGT" if c != seq[pos - 1])
            extra[pos] = (sb, 0.65)
    trace, peaks = _gaussian_trace(seq, extra_peaks=extra)
    prof = build_trace_profile(seq, [38] * len(seq), trace, peaks)
    seg = segment_read(prof)
    assert seg.state == "SHIFT_AFTER_POINT"
    assert seg.breakpoint is not None and 195 <= seg.breakpoint <= 215
    assert seg.mixed_profile["class"] == "widespread"
    assert seg.mixed_profile["hmm_state"] == "SHIFT_AFTER_POINT"


def test_viterbi_clean_read_with_scattered_noise_stays_ok():
    seq = _rand_seq("hmm_clean", 500)
    # 仅 3 处偶发低幅次峰 → 必须判 OK，不误升套峰
    extra = {
        120: (next(c for c in "ACGT" if c != seq[119]), 0.28),
        260: (next(c for c in "ACGT" if c != seq[259]), 0.25),
        410: (next(c for c in "ACGT" if c != seq[409]), 0.26),
    }
    trace, peaks = _gaussian_trace(seq, extra_peaks=extra)
    prof = build_trace_profile(seq, [45] * len(seq), trace, peaks)
    seg = segment_read(prof)
    assert seg.state == "OK"
    assert seg.segments == []


# ---------------- Layer 3: Joint Bayesian Caller ----------------

def test_joint_caller_resolves_noisy_single_read_near_edge_without_30col_cliff():
    """验证无 30 列悬崖：另一条高质量参考 read 仅覆盖变异周围 ~18bp（旧版 <30 列
    会彻底放弃反证导致 pending），v20 联合贝叶斯模型应明确排除低质量单 read 噪点。"""
    ref = _rand_seq("jc_edge", 1000)
    alt = next(c for c in "ACGT" if c != ref[399])
    # r1 在 400 位报低 Q (Q18) 替换；r2 高质量覆盖 388..600（在 400 左侧仅 12bp，总窗 <30 列）
    r1_seq = ref[:399] + alt + ref[400:700]
    q1 = [45] * len(r1_seq)
    q1[399] = 18
    b1 = make_trace_ab1(r1_seq, q=q1)
    # r2 从 360 起（扣除首端 30bp 硬区后可信区自 391 起，400 左侧仅 9bp 可信列，
    # 旧版 ±25bp 要求 ≥30 列会丢弃反证；v20 平滑窗口 ≥8 列即生效）
    b2 = make_trace_ab1(ref[359:750], q=45)
    res = analyze([("r1.ab1", b1), ("r2.ab1", b2)], ref, [], circular=False)
    v400 = next(v for v in res["variants"] if v["ref_pos"] == 400)
    assert v400["status"] == "rejected"
    assert v400.get("cross_read_resolved") is True
    assert v400.get("joint_llr", {}).get("n_ref_reads", 0) >= 1
    assert res["verdict"]["status"] == "pass"


def test_joint_caller_preserves_strong_vs_strong_conflict():
    """强峰对强峰（Q50 突变 vs Q50 参考）必须保持 unresolved，绝不武断排除或确证。"""
    ref = _rand_seq("jc_conflict", 1000)
    alt = next(c for c in "ACGT" if c != ref[399])
    b1 = make_trace_ab1(ref[:399] + alt + ref[400:700], q=50)
    b2 = make_trace_ab1(ref[:700], q=50)
    res = analyze([("mut.ab1", b1), ("ref.ab1", b2)], ref, [], circular=False)
    v400 = next(v for v in res["variants"] if v["ref_pos"] == 400)
    assert v400["status"] == "unresolved"
    assert res["verdict"]["status"] == "pending"


# ---------------- Layer 4: PolyCall Tolerance & Clean VerdictEngine ----------------

def test_polycall_long_homopolymer_tolerance_vs_short_strict():
    """超长 poly（≥30bp，如 107bp polyA 尾）跨链差 1bp 属于毛细管电泳物理误差内，
    应判 COUNT_CONFIRMED + WITHIN_TOLERANCE；短 poly（20bp）差 1bp 仍严格判 CONFLICTING。"""
    long_run = {"base": "A", "unit": "A", "period": 1, "tier": "poly",
                "start": 100, "end": 206, "length": 107, "repeat_count": 107}
    long_reads = [
        {"filename": "f.ab1", "direction": "+", "coverage": "full",
         "covered_span": [100, 206], "called_count": 104, "peak_count": 104,
         "resolution": "resolvable", "anchor_grade": "reliable",
         "length_estimate": 104, "length_ci": [103, 105], "length_method": "peaks"},
        {"filename": "r.ab1", "direction": "-", "coverage": "full",
         "covered_span": [100, 206], "called_count": 103, "peak_count": 103,
         "resolution": "resolvable", "anchor_grade": "reliable",
         "length_estimate": 103, "length_ci": [102, 104], "length_method": "peaks"},
    ]
    agg_long = aggregate_run(long_run, long_reads)
    pc_long = poly_call({**long_run, "ref_repeat_count": 107, "read_counts": long_reads, **agg_long})
    assert pc_long["state"] == COUNT_CONFIRMED
    assert pc_long["measured"] == 104
    assert "WITHIN_TOLERANCE" in pc_long["reasons"]

    short_run = {"base": "A", "unit": "A", "period": 1, "tier": "poly",
                 "start": 100, "end": 119, "length": 20, "repeat_count": 20}
    short_reads = [
        {"filename": "f.ab1", "direction": "+", "coverage": "full",
         "covered_span": [100, 119], "called_count": 20, "peak_count": 20,
         "resolution": "resolvable", "anchor_grade": "reliable",
         "length_estimate": 20, "length_ci": [20, 20], "length_method": "peaks"},
        {"filename": "r.ab1", "direction": "-", "coverage": "full",
         "covered_span": [100, 119], "called_count": 19, "peak_count": 19,
         "resolution": "resolvable", "anchor_grade": "reliable",
         "length_estimate": 19, "length_ci": [19, 19], "length_method": "peaks"},
    ]
    agg_short = aggregate_run(short_run, short_reads)
    pc_short = poly_call({**short_run, "ref_repeat_count": 20, "read_counts": short_reads, **agg_short})
    assert pc_short["state"] == CONFLICTING


def test_minority_failed_read_does_not_veto_fully_covered_clone():
    """同组 3 条 read 中 2 条高质量完整覆盖目标、仅 1 条文件损坏 → 应给出确定结论
    pass 并把损坏 read 记入 info，不再一票判 failed_reads。"""
    ref = _rand_seq("v_minority_fail", 900)
    b1 = make_trace_ab1(ref[:600], q=45)
    b2 = make_trace_ab1(ref[200:850], q=45)
    corrupt = b"ABIF2GARBAGE" + bytes(range(100))
    res = analyze([("r1.ab1", b1), ("r2.ab1", b2), ("bad.ab1", corrupt)], ref, [], circular=False)
    assert res["verdict"]["status"] == "pass"
    info_kinds = {x["kind"] for x in res["verdict"]["info"]}
    assert "read_failed" in info_kinds
