"""Sanger 峰图信号扫描、变体置信度分层、同聚物报告与自动结论组装（从 pipeline.py 拆出）。"""

import sys
from typing import Dict, List, Optional, Tuple

from core.sanger import conclusion_fold, peak_shape, render_cds, render_mixed, render_poly, render_site
from core.sanger.artifacts import dye_blob_at
from core.sanger.cds_translate import _cds_reports_safe
from core.sanger.consensus import _merged_zone_artifact, _variant_key
from core.sanger.crosscheck import mixed_summary as build_mixed_summary
from core.sanger.evidence import (
    _conclusion_summary,
    _variant_reason_codes,
    attach_evidence_by_read,
    covering_not_supporting,
    low_confidence_cause,
)
from core.sanger.homopolymer import (
    CROSS_CHECK_MIN_Q,
    POLY_COMPRESSION_RATIO,
    _COMPLEMENT,
    _aligned_run_window,
    _anchor_verdict_for_read,
    _circ_len,
    _clean_cover_reads,
    _clean_cover_reads_sub,
    _poly_peak_amplitude_ratio,
    _poly_peak_count,
    _read_ref_maps,
    _read_run_verdict,
    collect_post_poly_dropouts,
    mixed_sample_confirmed,
)
from core.sanger.judge import compose_conclusion
from core.sanger.mixed_model import detect_and_classify, load_params as load_mixed_params
from core.sanger.noise import peak_snr
from core.sanger.params import END_MARGIN
from core.sanger.polycall import aggregate_run, poly_call
from core.sanger.readcall import ReadCalls
from core.sanger.readmap import ReadRefMap
from core.sanger.reliable_zone import core_zone, custom_zone_params, zone_class
from core.sanger.resolved_regions import build_resolved_regions, scattered_pending_lines
from core.sanger.scoring import confidence_tier as _variant_confidence
from core.sanger.signal import (
    detect_phase_shift,
    detect_post_poly_dropout,
    estimate_run_length,
    property_maps,
)
from core.sanger.sitecall import decide_variant
from core.sanger.zone_signal import TAIL_CLEAN_WIDTH_MAX, local_width_ratio


def _resolve_annotate_confidence():
    """读取 core.sanger.pipeline._annotate_confidence（兼容单测 monkeypatch）。"""
    pl_mod = sys.modules.get("core.sanger.pipeline")
    return getattr(pl_mod, "_annotate_confidence", _annotate_confidence) if pl_mod else _annotate_confidence


def _peak_snr(trace: Dict[str, List[int]], peak_indices: List[Optional[int]],
              read_pos: int, alt_base: str, called_bases: str = ""):
    """变体碱基通道信噪比（T13 起委托 noise.peak_snr：噪声本底改为
    局部非调用通道峰窗面积的 max(1, 1.4826×MAD)——旧「全轨迹中位数」
    在大面积静默通道（如 3730.ab1 的 T 通道）上恒 0 → None → 被误当
    响亮；新口径全零通道也给出确定 SNR）"""
    return peak_snr(trace, peak_indices, read_pos, alt_base, called_bases)


def _run_offset(aln: Dict, start: int, end: int) -> int:
    """参考区间 [start,end]（1..L）在该 read 展开坐标中的平移量：环状比对
    跨原点时，原点后段的区间位于 L+1.. 处（返回 L），否则 0。
    线性比对恒为 0，与此前的逐位比较完全一致。"""
    L = _circ_len(aln)
    if (L and aln.get("ref_end", 0) > L and end < aln.get("ref_start", 0)
            and start + L <= aln["ref_end"]):
        return L
    return 0


def _partial_alignment_note(filename: str, info: Dict) -> str:
    head = (f"注意：{filename} 修剪后 {info['trimmed_length']}bp，仅 "
            f"{info['aligned_read_len']}bp 比对上参考")
    txt = head + "——其余部分未验证（可能是载体外序列、污染或参考有误"
    if not info.get("circular"):
        txt += "；若参考实为环状质粒，请按环状参考分析"
    return txt + "），建议核对"


def _signal_maps(r: Dict) -> Optional[Dict]:
    """read 级 H(x)/W(x) property map（B1；惰性计算并缓存，_sigmaps 不进输出）"""
    if "_sigmaps" not in r:
        r["_sigmaps"] = property_maps(r["trace"], r["trimmed_peaks"])
    return r["_sigmaps"]


def _signal_analysis_pass(read_results: List[Dict], poly_runs: List[Dict],
                          poly_local_ratio: bool) -> None:
    """B4/B5 每 read 的信号层分析（就地修改 read_results）：滑移 echo、
    poly 下游骤降、合并压缩区、mixed 逐位判定与分级（P17：stutter 先于 merge）。
    """
    # 每 read 的信号层分析（B4/B5）：滑移 echo 位置 → 从 mixed 中剔除；
    # poly 末端下游骤降记录。mixed 判定在此进行（P17 顺序：stutter 先于 merge）。
    # Step A：run 窗口对该 read 呈"合并压缩"（无可分辨峰/强压缩）时记入
    # merged_zones——该 read 在 run 内的逐位双峰不可分辨，属伪差异证据源
    poly_runs_p1 = [r for r in poly_runs if r["period"] == 1]
    for r in read_results:
        aln = r["alignment"]
        rmap = ReadRefMap.from_alignment(r)
        slip: set = set()
        dropouts: List[Dict] = []
        merged_zones: List[Dict] = []
        for run in poly_runs_p1:
            # run 窗口走统一坐标映射（goal T9）：折回键直查，软剪切/indel/
            # 反向镜像都在映射内处理（线性偏移式已删）
            win = rmap.run_window(run["start"], run["end"])
            if win is None:
                continue
            i0, i1 = win
            if i1 < 0 or i0 > len(r["trimmed_peaks"]) - 1:
                continue
            w0, w1 = max(0, i0), min(i1, len(r["trimmed_peaks"]) - 1)
            slip.update(detect_phase_shift(
                r["trace"], r["trimmed_peaks"], w0, w1,
                # 反向 read 的 trace 通道按读向（互补链）记录，必须取互补碱基
                run["base"] if aln["direction"] == "+" else _COMPLEMENT[run["base"]],
            ))
            drop = detect_post_poly_dropout(
                r["trace"], r["trimmed_peaks"], w0, w1,
                bases=r["trimmed_bases"], end_margin=2 * END_MARGIN,
            )
            if drop:
                dropouts.append({"base": run["base"], "ref_start": run["start"],
                                 "ref_end": run["end"], "read_pos": i1, **drop})
            # 压缩判定（与 report 循环同口径）：峰计数为 0 或峰幅比过半压缩
            wpc = _poly_peak_count(r["trace"], r["trimmed_peaks"], w0 + 1, w1 - w0 + 1)
            wamp = _poly_peak_amplitude_ratio(
                r["trace"], r["trimmed_peaks"], w0 + 1, w1 - w0 + 1,
                local=poly_local_ratio)
            if wpc == 0 or (wamp is not None and wamp < POLY_COMPRESSION_RATIO):
                # run 窗内（含 echo 边界 ±2）逐位双峰均不可作证据
                merged_zones.append({
                    "base": run["base"], "ref_start": run["start"],
                    "ref_end": run["end"],
                    "positions": list(range(max(1, w0 - 1), w1 + 3)),
                })
        r["slippage_positions"] = sorted(slip)
        r["post_poly_dropouts"] = dropouts
        r["poly_merged_zones"] = merged_zones
        merged_span: set = set()
        for z in merged_zones:
            merged_span.update(z["positions"])
        # 峰形退化区段（goal v3.1 X1 / RB P0-1）：read 坐标（修剪后 1-based）。
        # exclude 传入合并压缩区 + 滑移 echo——同聚物高台/滑移处峰宽同样变大，
        # 但那是结构本身的形态（已有专门处理），不是「尾端展宽」。
        r["degraded_ranges"] = peak_shape.read_degraded(
            r["trace"], r["trimmed_peaks"], exclude=merged_span | slip)
        # 双峰检出 + read 级分级走 mixed_model 自适应背景模型（goal T11；
        # A 3.1）：滑移 echo / 合并压缩区剔除、可信区外剔除（末端拖尾不凭空
        # 触发「连续双峰段」误报），通道对比值表一次构图，站点检测与
        # floor 兜底路径共用
        # 峰形退化区段（goal v3.1 X1 / RB P0-1）：段内双峰是峰展宽的产物
        # （相邻峰半高宽交叠冒充次峰），不是独立次等位——剔除出 mixed，
        # 与 Q 衰减同等计入「测序未达」。exclude 用 read 坐标（1-based）
        _degr = peak_shape.expand_runs(
            r.get("degraded_ranges") or [], len(r.get("trimmed_bases") or ""))
        _degr_span = set()
        for _ds, _de in _degr:
            _degr_span.update(range(max(1, _ds), _de + 1))
        mixed_detail, r["mixed_profile"] = detect_and_classify(
            r["trimmed_bases"], r["trace"], r["trimmed_peaks"],
            # 双峰分级只采核心区（2026-11-10）：尾端扩展区的成串次峰是衰减
            # 段常态（真实单克隆 40003 尾端 15 处，Q45-57），不作混合证据
            quality=r.get("trimmed_quality"), zone=core_zone(r.get("reliable_zone")),
            tracy_calls=r.get("tracy_calls"),
            params=load_mixed_params(r.get("instrument")),
            exclude=slip | merged_span | _degr_span,
        )
        # mixed_positions 只收硬检出位点（soft 带不进置信度/互检闸，
        # goal v3 W4：软带仅供 verdict 在声明范围×功能区出 pending 复核项）
        r["mixed_positions"] = [e["pos"] for e in mixed_detail
                                if not e["pullup"] and not e.get("soft")]
        # 逐位证据（次级通道/占比/自适应 z 值）随结果下发，供前端峰图标注；
        # call_disagrees_with_trace（T24.4）：调用碱基不在峰面积前两通道。
        # 软检出带（W4）单列 mixed_soft——所有既有消费方（互检分母、poly
        # 判读、报告双峰计数）口径不变，verdict 侧合并读取
        _md = [e for e in mixed_detail if not e["pullup"] and not e.get("soft")]
        r["mixed_detail"] = [
            {"pos": e["pos"], "ratio": round(e["ratio"], 3),
             "secondary_base": e["secondary_base"], "mixed_z": e.get("mixed_z"),
             **({"call_disagrees_with_trace": True}
                if e.get("call_disagrees_with_trace") else {})}
            for e in _md
        ]
        r["mixed_soft"] = [
            {"pos": e["pos"], "ratio": round(e["ratio"], 3),
             "secondary_base": e["secondary_base"]}
            for e in mixed_detail if not e["pullup"] and e.get("soft")
        ]
        if r.get("tracy_calls") is not None:
            tags = {e["pos"]: e.get("tracy") for e in mixed_detail if not e["pullup"]}
            for d in r["mixed_detail"]:
                d["tracy"] = tags.get(d["pos"])


# 结论正文行数预算（goal v3.1 §3.2「头行 + 最多 5 行要点」；含头行共 6 行）。
# 折叠逻辑见 conclusion_fold（真实子集 15 行 → 6 行，短结论不受影响）
_CONCLUSION_BUDGET = conclusion_fold.CONCLUSION_BUDGET


def _variant_confidence_pass(variants: List[Dict], read_results: List[Dict],
                             poly_local_ratio: bool,
                             read_calls: Optional[ReadCalls] = None) -> List[Dict]:
    """二期 k：S3 置信阶段的纯函数入口——不改上游传入的 variants，返回标注
    后的新列表（逐条深拷贝后在副本上标注；判定逻辑与旧版逐字相同）"""
    import copy
    out = [copy.deepcopy(v) for v in variants]
    _resolve_annotate_confidence()(out, read_results, poly_local_ratio, read_calls)
    return out


def _annotate_confidence(variants: List[Dict], read_results: List[Dict],
                         poly_local_ratio: bool,
                         read_calls: Optional[ReadCalls] = None) -> None:
    """变异置信度（Mutation Surveyor 式：峰强比 + 信噪比 + Q 值 + 多 read 支持），
    含跨 read 干净覆盖反证与互检定案、合并压缩区降级（只在
    _variant_confidence_pass 生成的副本上标注）。
    """
    # 变异置信度（Mutation Surveyor 式：峰强比 + 信噪比 + Q 值 + 多 read 支持）
    by_read = {r["filename"]: r for r in read_results}
    mixed_by_read = {r["filename"]: set(r["mixed_positions"]) for r in read_results}
    # 跨 read 反证预计算：每 read 的 参考坐标→比对列 映射与自身变体 key 集
    ref2call_by_read = {r["filename"]: _read_ref_maps(r)[1] for r in read_results}
    keys_by_read = {
        r["filename"]: {_variant_key(vv) for vv in r["alignment"]["variants"]}
        for r in read_results
    }
    for v in variants:
        # T14 多 read 证据聚合（A 3.4 / B P1-6）：evidence_by_read + 代表
        # read 择强（重绑 read/read_pos/read_q——后续置信度分级、混合背景、
        # zone 强制、互检全部基于代表 read，与上传顺序无关，M2）；
        # peak_evidence 取代表 read 的峰证据
        attach_evidence_by_read(v, by_read, mixed_by_read)
        evidence = v.get("peak_evidence")
        src = by_read.get(v.get("read", ""))
        # 尾端扩展区干净替换（2026-11-10，保留 T12/S1 原意）：Q≥40、主峰为
        # 突变碱基（mutant_pct≥85）、局部峰宽 ≤ 中段 1.2 倍 → 按证据定置信；
        # 其余尾端扩展区单 read 差异（indel、峰展宽、次峰高）低置信进待核
        v.pop("tail_clean", None)
        if (src is not None and v.get("type") == "substitution"
                and (v.get("support_reads") or 1) < 2
                and zone_class(src.get("reliable_zone"), v.get("read_pos")) == "tail_ext"
                and (v.get("read_q") or 0) >= 40
                and ((evidence or {}).get("mutant_pct") or 0) >= 85):
            _wr = local_width_ratio(src, v.get("read_pos"))
            if _wr is not None and _wr <= TAIL_CLEAN_WIDTH_MAX:
                v["tail_clean"] = True
        # poly 区 indel 的峰压缩评估：决定重复数计数是否可靠（参与置信度分级）
        hp = v.get("homopolymer")
        if hp and v.get("type") in ("insertion", "deletion") and src is not None:
            # run 窗长以碱基计：period>1 的重复（如 (CAG)n）按单元数×period 折算
            period = hp.get("period") or 1
            run_len_read = hp["ref_repeat_count"] * period
            if v["type"] == "insertion":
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
                # 峰图独立计数交叉验证（仅同聚物）：可分辨峰与该 read 的调用数
                # 有任何出入即判计数不可靠——人工核对以可见峰为准，不设容差；
                # 二/三核苷酸重复只做结构标注，不做峰图计数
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
        # 跨 read 干净覆盖反证（Step B 推广到非 poly 区）：indel 仅单 read
        # 支持、另一条 read 完整跨过同一 junction 却未报 → 互检矛盾。
        # 真实变异（clonal）必然被覆盖该位的每条 read 独立报出，单 read
        # 独有的 indel 是伪影高发形态，不能单独驱动"蛋白与设计不一致"
        # T14：互检信息扩展到所有变体（A 3.4）——覆盖该位点但未支持该变体
        # 的其他 read 一律记录（只记覆盖事实，含 N 列/质量不足/邻近有差异的
        # read）；反证推断仍走下面的干净覆盖口径，判定语义不变
        v["covering_reads_not_supporting"] = covering_not_supporting(
            v, ref2call_by_read, keys_by_read, by_read)
        contradicts: List[Dict] = []
        weak_cover: List[Dict] = []
        discordant_indels: List[Dict] = []
        if (v.get("support_reads") or 1) == 1:
            if v.get("type") in ("insertion", "deletion"):
                contradicts = _clean_cover_reads(
                    v, read_results, ref2call_by_read, keys_by_read,
                    weak_cover, discordant_indels)
            elif v.get("type") == "substitution":
                contradicts = _clean_cover_reads_sub(
                    v, read_results, ref2call_by_read, keys_by_read,
                    mixed_by_read, weak_cover)
            if weak_cover and not contradicts:
                # 有其他引物读出设计碱基但该区质量不够：明确告诉用户为什么没能互检
                v["cross_read_weak"] = sorted(
                    weak_cover, key=lambda h: -h["region_mean_q"])
            if discordant_indels and not contradicts:
                v["adjacent_indel_discordance"] = sorted(
                    discordant_indels, key=lambda h: -h["region_mean_q"])
            if contradicts:
                # 按验证区域平均 Q 从高到低排序，首条即质量最高的验证 read
                v["cross_read_conflict"] = {
                    "reads": [h["read"] for h in contradicts],
                    "evidence": contradicts,
                }
        v["confidence"] = _variant_confidence(
            v, mixed_by_read.get(v.get("read", ""), set()), evidence,
            zone=src.get("reliable_zone") if src is not None else None,
        )
        # 分区标记（2026-11-10，verdict 据此决定低置信差异进待核还是只列出）：
        # 单 read 才有意义；首端干净替换（Q≥30、非双峰位）单独标记——引物
        # 3′ 附近的真实连接错误不能静默（S9），而首端 indel/低 Q/双峰是噪声
        _z = src.get("reliable_zone") if src is not None else None
        if (v.get("support_reads") or 1) < 2:
            v["zone_class"] = zone_class(_z, v.get("read_pos"))
            if v["zone_class"] == "core" and _z and v.get("read_pos"):
                # 首端灰区（原始 31–60bp，front_gray）：信号刚稳定，与首端同一
                # 处置（M13R-88 在原始 31bp 的 Q30 双峰插入，main 判 ✓）
                _raw = v["read_pos"] + (_z["raw_start"] - _z["start"])
                if _raw <= ((_z.get("params") or {}).get("front_gray") or 60):
                    v["zone_class"] = "front_gray"
            if v["zone_class"] == "outside":
                # 信号区外仍有 Q≥40 清晰突变主峰：不确证，但进待核不静默
                # （S13）；真实 40001 的 969bp Q12 替换不满足，只列出
                v["outside_clean"] = bool(
                    v.get("type") == "substitution"
                    and (v.get("read_q") or 0) >= 40
                    and ((evidence or {}).get("mutant_pct") or 0) >= 85)
            if v["zone_class"] in ("front", "front_gray"):
                v["front_clean"] = bool(
                    v.get("type") == "substitution"
                    and (v.get("read_q") or 0) >= 30
                    and v.get("read_pos") not in mixed_by_read.get(v.get("read", ""), set()))
        # 互检定案：单 read 差异被其他引物在可靠区干净读出参考碱基——
        # 判为源 read 的测序误差，直接排除，不再作为"不确定"写进结论。
        # indel 是伪影高发形态，一律定案；替换只有源 read 自身证据不强
        # （非高置信）时定案——强峰对强峰才是真正需要人工看的互检矛盾
        if contradicts and (v.get("type") != "substitution"
                            or v["confidence"] != "high"):
            v["cross_read_resolved"] = True
        # Step A 抑制：变异位点落在源 read 的合并压缩 run 窗内 → 该 read 在
        # 此处根本没有可分辨证据，逐位判定（含 indel 锚点）不可信，强制降级
        # （跨 read 互证一致的变异不受单 read 降级影响——support_reads 聚合
        # 来自各 read 独立证据，merged read 的伪差异已被 mixed 抑制挡在门外）
        if _merged_zone_artifact(v, src):
            v["confidence"] = "low"
            v["merged_zone_artifact"] = True
        # 互检矛盾：另一条 read 的干净覆盖压过单 read 的 indel 报告——
        # 与 poly 合并区抑制同口径，矛盾证据不进确证判定与共识
        if v.get("cross_read_conflict") and v.get("confidence") != "low":
            v["confidence"] = "low"
        # 单 read indel 遇到"读出设计序列但区域质量不够定案"的验证 read：
        # 不足以排除，但也不能让单条 read 的 indel 独自改写蛋白结论（与此前
        # junction 反证同口径），降为低置信、写明原因待人工核对
        if (v.get("cross_read_weak") and v.get("type") in ("insertion", "deletion")
                and v.get("confidence") != "low"
                and v["cross_read_weak"][0].get("core_min_q", 0) >= CROSS_CHECK_MIN_Q):
            v["confidence"] = "low"
        if v.get("adjacent_indel_discordance") and v.get("confidence") != "low":
            v["confidence"] = "low"
        # v3.5：单 read 差异落在该 read 的单通道染料团区（±1 位）→ 不得确证
        if (src is not None and (v.get("support_reads") or 1) < 2
                and v.get("confidence") != "low"):
            _rp = v.get("read_pos")
            _arts = src.get("artifacts") or []
            _bl = None
            if _rp:
                _bl = (dye_blob_at(_arts, _rp) or dye_blob_at(_arts, _rp - 1)
                       or dye_blob_at(_arts, _rp + 1))
            if _bl and _bl.get("channel"):
                v["confidence"] = "low"
                v["dye_blob"] = {k: _bl[k] for k in ("channel", "start", "end")}
        # S4 第 2 步：位点结论由 SiteCall 唯一判定（sitecall.decide_variant）
        # ——含 ReadCall 套峰阻断（UNR_IN_MIXED_TEMPLATE）、p_real、三态、
        # 四档 action 与 confidence 回填；本函数此后只生成说明文案
        decide_variant(v, evidence, read_calls)
        if v.get("confidence") == "low" and not v.get("cross_read_resolved"):
            # S7 第 2 片：分析阶段只给结构化原因，文案由呈现层生成
            v["low_cause"] = low_confidence_cause(
                v, mixed_by_read.get(v.get("read", ""), set()), evidence,
                zone=src.get("reliable_zone") if src is not None else None)
            v["low_reason"] = render_site.low_reason_text(v)
        # 机器可读原因码（goal T1）：在 SiteCall 定案之后计算
        v["reason_codes"] = _variant_reason_codes(
            v, evidence,
            src.get("reliable_zone") if src is not None else None,
            mixed_by_read.get(v.get("read", ""), set()),
        )


def _homopolymer_report_pass(poly_runs: List[Dict], variants: List[Dict],
                             read_results: List[Dict],
                             coverage_ranges: List[Tuple[int, int]]) -> List[Dict]:
    """poly 重复结构清单：仅列出落在测序覆盖范围内的结构，回填测得重复数。
    对每条覆盖该结构的 read 做峰图独立计数并交叉验证（B2/B3/B4 口径），
    并给出整段重复数的 Step B 综合评判。"""
    # poly 重复结构清单：仅列出落在测序覆盖范围内的结构，回填测得重复数。
    # 除调用碱基外，对每条覆盖该结构的 read 做峰图独立计数并交叉验证：
    # 正反 read 的滑移位置不同，计数互差或与调用数不符 → 重复数不可靠。
    # B2：每条覆盖 read 同时输出宽度法长度估计（峰完全合并时峰数法失效的
    # 救援）；B3：period>1 重复只做结构标注（重复数以单元计），不做峰图计数
    homopolymer_report: List[Dict] = []
    for run in poly_runs:
        if not any(max(run["start"], s) <= min(run["end"], e) for s, e in coverage_ranges):
            continue
        entry = {
            "base": run["base"], "unit": run["unit"], "period": run["period"],
            "tier": run["tier"], "lus": run["lus"],
            "start": run["start"], "end": run["end"], "length": run["length"],
            "ref_repeat_count": run["repeat_count"],
            "observed_repeat_count": run["repeat_count"],
            "count_reliable": True,
            "variant": None,
        }
        for v in variants:
            hp = v.get("homopolymer")
            if (hp and hp["base"] == run["base"] and hp["unit"] == run["unit"]
                    and hp["start"] == run["start"]
                    and v["type"] in ("insertion", "deletion")):
                entry["observed_repeat_count"] = hp["observed_repeat_count"]
                entry["count_reliable"] = hp.get("count_reliable", True)
                entry["variant"] = {
                    "ref_pos": v["ref_pos"], "type": v["type"],
                    "length": int(v.get("length") or 1),
                    "confidence": v.get("confidence"),
                }
                break
        run_reads: List[Dict] = []
        if run["period"] == 1:
            for r in read_results:
                aln = r["alignment"]
                # 环状跨原点 read：run 位于原点后段时在展开坐标中平移 +L，
                # 覆盖段 cs/ce 折回 run 自身坐标（线性 off 恒为 0）
                off = _run_offset(aln, run["start"], run["end"])
                rs_, re_ = run["start"] + off, run["end"] + off
                if aln["ref_end"] < rs_ or aln["ref_start"] > re_:
                    continue
                # 覆盖判读（B4）：完整跨过才给整段证据；截断/起始落在结构内的
                # read 只对覆盖段负责——人工核对会综合两条 read 而不是整体舍弃，
                # 部分覆盖的 read 照常数峰、只与其覆盖段比较
                full_aln = aln["ref_start"] <= rs_ and aln["ref_end"] >= re_
                cs = run["start"] if full_aln else max(rs_, aln["ref_start"]) - off
                ce = run["end"] if full_aln else min(re_, aln["ref_end"]) - off
                win = _aligned_run_window(aln, cs, ce, run["base"])
                called = None
                pc = None
                est = None
                full = full_aln
                if win is not None:
                    i0, i1, aln_called = win
                    # B4：质量修剪常把 poly 末端低 Q 压缩区剪掉，而那里正是
                    # 计数证据所在（SnapGene 显示原始 read，所以人工看到的
                    # 覆盖比修剪后长）——峰窗沿原始 read 的连续同碱基外扩、
                    # 越出修剪边界。两侧都见到非 run 碱基侧翼时，该 read 的
                    # run 完整对应参考整段（人类"数两个侧翼之间的 A 串"口径）
                    s_off = r.get("trim_start") or 0
                    raw_bases = (r.get("raw_bases") or "").upper()
                    b_up = run["base"]
                    # 反向 read 的原始碱基串是读向的：run 在读向为互补碱基
                    b_read = b_up if aln["direction"] == "+" else _COMPLEMENT[b_up]
                    r0, r1 = s_off + i0, s_off + i1
                    if raw_bases:
                        while r0 > 0 and raw_bases[r0 - 1] == b_read:
                            r0 -= 1
                        while r1 < len(raw_bases) - 1 and raw_bases[r1 + 1] == b_read:
                            r1 += 1
                        # 对齐列窗口可能比连续 run 段宽（缺失放 run 前端时
                        # 末端多包非 run 碱基）：向内收紧到连续 run 碱基，
                        # 峰窗即"两个侧翼之间的 A 串"——非 run 碱基自己的
                        # 通道峰会经跨通道 max 混进 _poly_peak_count 计数
                        while r0 <= r1 and raw_bases[r0] != b_read:
                            r0 += 1
                        while r1 >= r0 and raw_bases[r1] != b_read:
                            r1 -= 1
                        flank_l = r0 > 0 and raw_bases[r0 - 1] not in (b_read, "N")
                        flank_r = (r1 < len(raw_bases) - 1
                                   and raw_bases[r1 + 1] not in (b_read, "N"))
                        full = full_aln or (flank_l and flank_r)
                        if full:
                            cs, ce = run["start"], run["end"]
                        called = sum(1 for c in raw_bases[r0:r1 + 1] if c == b_read)
                        pc = _poly_peak_count(r["trace"], r["peak_indices"],
                                              r0 + 1, r1 - r0 + 1)
                        if not full:
                            ext_low, ext_high = (s_off + i0) - r0, r1 - (s_off + i1)
                            if aln["direction"] == "-":
                                ext_low, ext_high = ext_high, ext_low
                            cs = max(run["start"], cs - ext_low)
                            ce = min(run["end"], ce + ext_high)
                        est = estimate_run_length(
                            r["trace"], r["peak_indices"], r0, r1,
                            maps=_signal_maps(r))
                    else:
                        called = aln_called
                        pc = _poly_peak_count(r["trace"], r["trimmed_peaks"],
                                              i0 + 1, i1 - i0 + 1)
                        est = estimate_run_length(
                            r["trace"], r["trimmed_peaks"], max(0, i0),
                            min(i1, len(r["trimmed_peaks"]) - 1),
                            maps=_signal_maps(r))
                run_reads.append({
                    "filename": r["filename"], "direction": aln["direction"],
                    "coverage": "full" if full else "partial",
                    "covered_span": [cs, ce],
                    "called_count": called,
                    "peak_count": pc,
                    "length_estimate": est["n"] if est else None,
                    "length_method": est["method"] if est else None,
                    "length_ci": ([est["ci_low"], est["ci_high"]] if est else None),
                    # Step A 单 read 判读（先单条分析）：resolvable 峰图证据
                    # 完整 / merged 峰合并不可判定 / conflicting 证据内部矛盾
                    **_read_run_verdict(
                        called, pc, est,
                        *_anchor_verdict_for_read(r, run, aln)),
                })
        entry["read_counts"] = run_reads
        # S4 PolyCall（polycall.aggregate_run，纯函数）：跨 read 综合评判
        entry.update(aggregate_run(run, run_reads))
        homopolymer_report.append(entry)

    return homopolymer_report


def _build_conclusion(
    read_results: List[Dict], variants: List[Dict], mixed_corroboration: Dict,
    edge_ambiguous_reads: List[Dict], consensus: Dict,
    coverage_ranges: List[Tuple[int, int]], coverage_gaps: List[Dict],
    homopolymer_report: List[Dict], ref: str, features: List[Dict],
    unresolved_sites: Optional[List[Dict]] = None,
    errors: Optional[List[Dict]] = None,
    cds_reports: Optional[List[Dict]] = None,
    mixed_profiles: Optional[Dict] = None,
    verdict: Optional[Dict] = None,
    poly_calls: Optional[List[Dict]] = None,
    mixed_summary: Optional[Dict] = None,
    dropouts: Optional[List[Dict]] = None,
) -> Tuple[str, List[Dict], Dict]:
    """结论文本组装：互检定案行、CDS 判读、dropout/mixed/可信区提示与
    自动结论（编码区结论放最前）。返回 (conclusion, cds_reports,
    mixed_profiles, resolved_regions)——resolved_regions 为区间裁决行的
    结构化形态（前端高亮用）。cds_reports/mixed_profiles/verdict 可由
    analyze 预计算传入（T5：结构化判定先行，结论头由 verdict.status 驱动）；
    缺省时内部自算（兼容直调）。
    """
    # 互检定案的差异（单 read 报告、其他引物可靠区干净读出参考）不再进入
    # 任何判读文本：变体清单保留并标注，结论只用一句话交代排除了几处
    shown_variants = [v for v in variants if not v.get("cross_read_resolved")]
    resolved_variants = [v for v in variants if v.get("cross_read_resolved")]
    # S7：poly 文案只读 PolyCall（未传时由条目转换，兼容直调）
    if poly_calls is None:
        poly_calls = [poly_call(e) for e in homopolymer_report]

    if cds_reports is None:
        cds_reports = _cds_reports_safe(ref, features, shown_variants, consensus,
                                        unresolved_sites=unresolved_sites)

    # B5：poly 下游信号骤降注记（S7 第 4 片：汇总在 homopolymer，
    # 文案在 render_poly.dropout_lines）
    if dropouts is None:
        dropouts = collect_post_poly_dropouts(read_results)
    dropout_notes: List[str] = render_poly.dropout_lines(dropouts)

    # 双峰（疑似混合样品）结论行：read 级分级后给可行动的提示。
    # 混合样品影响整份判读（主峰序列只是多数克隆），必须显式写出——此前
    # mixed_positions 只进结构化字段，结论与报告完全不可见，混合样品会被
    # 报成"与设计一致"。多条 read 全部 widespread 时聚合成一条综合判读
    # （逐 read 明细在报告双峰章节），否则 N 条近似长句把关键建议淹没
    if mixed_profiles is None:
        mixed_profiles = {r["filename"]: r["mixed_profile"] for r in read_results
                          if r["mixed_profile"]["count"] > 0}
    # S7 第 3 片：判定在 crosscheck.mixed_summary，文案在 render_mixed
    if mixed_summary is None:
        mixed_summary = build_mixed_summary(read_results, mixed_corroboration)
    crossable = mixed_summary["crossable"]
    mixed_lines: List[str] = render_mixed.read_lines(mixed_summary)  # 待折叠组（R6）
    # scattered（个别双峰位点）只提示不升级结论：待核行与区间裁决行同款
    # 表述（2026-11-06 用户定稿），构建在 resolved_regions 模块（T0 拆分）
    mixed_lines.extend(
        scattered_pending_lines(read_results, mixed_corroboration, crossable,
                                features))
    # 跨引物互检汇总：只保留「多引物同报双峰」（真实混合的最强信号）；
    # R6：⚠ 信号行不进折叠组（前端正文常驻）
    mixed_signal_lines: List[str] = render_mixed.signal_lines(mixed_summary)
    # 差异摘要行（「共检出 N 处差异…」）：按对象身份交给折叠预算，作为第 5 级
    # 可挤行——只在给 ⚠ 级混合汇总行（永不折叠）腾位、且挤掉就回到预算内时移走
    summary_lines: List[str] = []

    # read 可信区提示（2026-11-06 用户定稿）：默认边界的「首尾不可信区按低置信
    # 处理」教育行删——差异该标低置信的已在变体表标注，结论里这句话是噪声；
    # 只有用户自定义了边界时才说明边界（此时 Read 表数字与直觉可能不符）
    end_note = render_site.custom_zone_note(custom_zone_params(read_results))

    # 互检定案 → 区间裁决行（2026-11-05 用户定稿结构）：文本行与结构化
    # resolved_regions 同源产出，构建在 resolved_regions 模块（T0 拆分）
    resolved_lines, resolved_regions = build_resolved_regions(
        resolved_variants, read_results, features)

    # 自动结论（编码区结论放最前，直接回答“整段 CDS 有没有问题”）
    cds_lines = render_cds.conclusion_lines(cds_reports)
    if not read_results:
        conclusion = "没有可分析的测序文件"
    elif not shown_variants:
        # 用户定稿结构（2026-11-05）：正文 = 区间裁决行 → CDS 行。裁决头
        # 由 _conclusion_summary 统一生成（✓/✗/△ + 强度），正文不再重复
        # 覆盖数字与「构建序列与设计一致」复述
        body_lines = list(resolved_lines)
        # scattered 双峰提示：互检能归为噪声的不再打扰；仅剩「无覆盖待核」的
        # 位点才保留一行（双峰是源 read 自身属性，与构建判读无关）
        body_lines.extend(mixed_lines + mixed_signal_lines)
        body_lines.extend(cds_lines)
        # poly 重复数峰图计数存疑时不能只报“一致”（观察级 run 不告警）；
        # 按 PolyCall 状态分措辞（render_poly.warning_lines）
        poly_warnings = render_poly.warning_lines(poly_calls)
        # 端点歧义按 PolyCall 豁免：已确证计数时端点滑动不影响判定
        poly_warnings.extend(render_poly.edge_lines(edge_ambiguous_reads, poly_calls))
        # accepted 但锚不可靠的 run：计数确证 ≠ 定位确证，须显式写明
        poly_warnings.extend(render_poly.anchor_notes(poly_calls))
        body_lines.extend(poly_warnings)
        body_lines.extend(dropout_notes)
        body_lines.append(end_note)
        conclusion = "\n".join(x for x in body_lines if x)
    else:
        # 有确认差异：区间裁决行 → 差异摘要 → CDS 行（确认差异是主要事件，
        # 但被排除的区间行依然靠前——它们是 read 质量信息，不是待办）
        lines = list(resolved_lines)  # 区间裁决行紧跟头行（2026-11-05 定稿结构）
        _diff_header = render_site.diff_header(
            len(shown_variants), consensus["coverage_percent"], coverage_ranges)
        summary_lines.append(_diff_header)
        lines.append(_diff_header)
        # 疑似混合样品影响整份判读，紧跟首行（⚠ 汇总行 + ↳ 逐 read 明细）
        lines.extend(mixed_lines)
        lines.extend(mixed_signal_lines)
        severity_tagged = render_site.severity_lines(shown_variants, poly_calls)
        lines.extend(text for text, _kind in severity_tagged)
        # CDS 结论紧随其后（整段编码区有没有问题是第一信息，此前重构时遗漏）
        lines.extend(cds_lines)
        # poly 判读（合并口径，C2）：峰图计数与调用不一致的 poly 结构只出一条
        # 线——变体锚点 + 峰图实测 + 逐 read 调用/峰数。此前变体行与峰图判读
        # 行两条 ↳ 各说一遍，同一事件在结论里出现两次
        # 计数可靠的重复区 indel 单列重复数变化（实验员关心的“多了/少了几个”）；
        # 峰图矛盾的结构由下面的峰图判读行统一覆盖
        lines.extend(render_poly.repeat_variant_lines(shown_variants, poly_calls))
        # 峰图判读行（PolyCall 状态分措辞，同一 run 只出一条，逐 read 证据随行）
        lines.extend(render_poly.detail_lines(poly_calls))
        lines.extend(dropout_notes)
        # 端点歧义行按 verdict 豁免（Step B）：run 已有可分辨 read 互证出
        # 确定重复数（accepted）时，端点滑动不再影响判定——只有无判决或
        # 判决存疑的 run 才提示定位偏差
        lines.extend(render_poly.edge_lines(edge_ambiguous_reads, poly_calls))
        # accepted 但锚不可靠的 run：计数确证 ≠ 定位确证，须显式写明
        lines.extend(render_poly.anchor_notes(poly_calls))
        lines.append(end_note)
        # 覆盖 % 首行已有；「部分测序是常规策略」安抚话术删（2026-11-05 用户
        # 定稿）——只保留未覆盖缺口的位置提示（判断是否补引物用得上）
        gap_line = render_site.gap_note(consensus["coverage_percent"], coverage_gaps)
        if gap_line:
            lines.append(gap_line)
        conclusion = "\n".join(lines)

    # 结论头部一句话总结：✓/✗/△ 先给判读结果，区间裁决行紧跟其后
    # （2026-11-05 定稿结构；scattered 双峰只提示不升级，不算混合）
    partial_reads = [r for r in read_results if r.get("partial_alignment")]
    if partial_reads:
        conclusion = "\n".join(
            [conclusion] + [_partial_alignment_note(r["filename"], r["partial_alignment"])
                            for r in partial_reads])
    # R6 结构化分组（goal §2 判定不依赖文案）：前端折叠组由构建端显式给出，
    # 不靠文案匹配。X2 起混合判读行（⚠ 汇总 + ↳ 逐 read）归 mixed_detail——
    # 它是 read 级问题，由复核队列承载，正文只在预算允许时展示
    conclusion_groups = {
        "low": [text for text, kind in (severity_tagged if shown_variants else [])
                if kind == "low"],
        "mixed_detail": list(mixed_lines) + list(mixed_signal_lines),
        "resolved": list(resolved_lines),
    }
    # 正文全量（原顺序）：报告/导出按行消费，折叠只是正文展示层面的取舍
    conclusion_detail: List[str] = [ln for ln in conclusion.split("\n") if ln.strip()]
    if read_results:
        # has_mixed 用机器判定（A 5.2：不靠文案匹配），与 mixed_lines 同源
        has_mixed = mixed_sample_confirmed(read_results, mixed_corroboration)
        # goal v3.1 X3（RB P0-3）：结论首行**只**由 verdict.headline 生成，
        # 三出口逐字同源；else 支是「旧记录无 verdict」的降级路径（旧文案）
        _head = (verdict or {}).get("headline") or ""
        if _head:
            conclusion = compose_conclusion(_head, [conclusion], verdict)
        else:
            conclusion = (_conclusion_summary(
                shown_variants, cds_reports, has_mixed,
                partial_reads=len(partial_reads),
                resolved=len(resolved_variants),
                unresolved_sites=len(unresolved_sites or []),
                failed_reads=len(errors or []),
                failed_names="、".join(
                    e.get("filename", "?") for e in (errors or [])[:2])
                + ("等" if len(errors or []) > 2 else ""),
                verdict=verdict) + "\n" + conclusion)
        # 正文预算（goal v3.1 §3.2，RB P0-2）：头行 + 最多 5 行要点，明细
        # 按优先级进折叠组。优先级与判读要点的白名单见 conclusion_fold。
        conclusion = conclusion_fold.apply_budget(
            conclusion, conclusion_groups, mixed_lines, mixed_signal_lines,
            budget=_CONCLUSION_BUDGET, summary_lines=summary_lines)

    return (conclusion, cds_reports, mixed_profiles, resolved_regions,
            conclusion_groups, conclusion_detail)
