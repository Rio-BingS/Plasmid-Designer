"""Sanger 测序全自动分析管线（阶段编排入口）。

子模块分工（KNOWN_ISSUES #7）：
- core.sanger.consensus：多 read Phred 加权共识投票与列质量
- core.sanger.cds_translate：ORF 护栏定位与单段/join 多段 CDS 翻译判读
- core.sanger.confidence_pass：峰图信号扫描、置信度分层、同聚物报告与自动结论文本组装
本模块负责 tracy basecall 探测、单 read 质量修剪/比对与 S0–S7 全链路编排（analyze），
并保留历史公开/单测兼容重导出符号。
"""

import bisect
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

from core.sanger import indel_norm, peak_shape, stage_cache
from core.sanger.abif_reader import (  # noqa: F401
    AbiParseError,
    estimate_quality_from_trace,
    extract_read,
    peak_window as _peak_window,
)
from core.sanger.aligner import (
    align_read,
    align_read_circular,
    aln_segments,
    check_unaligned_hq_segment,
    fold_pos,
    merge_coverage,
)
from core.sanger.annotator import annotate_variants
from core.sanger.artifacts import artifact_at as _artifact_at, detect_artifacts
from core.sanger.cds_translate import (  # noqa: F401
    _ALT_STARTS,
    _STOP_CODONS,
    _build_cds_reports,
    _cds_reports_safe,
    _find_orf,
    _joined_cds_report,
)
from core.sanger.confidence_pass import (  # noqa: F401
    _CONCLUSION_BUDGET,
    _annotate_confidence,
    _build_conclusion,
    _homopolymer_report_pass,
    _partial_alignment_note,
    _peak_snr,
    _run_offset,
    _signal_analysis_pass,
    _signal_maps,
    _variant_confidence_pass,
)
from core.sanger.consensus import (  # noqa: F401
    _AMBIGUOUS_BASES,
    _ambiguous_columns,
    _build_consensus,
    _column_quality,
    _merged_zone_artifact,
    _phred_weight,
    _pick_base_vote,
    _read_segments,
    _variant_key,
)
from core.sanger.coverage import (  # noqa: F401
    _coverage_gaps,
    _gap_span_text,
    compute_coverage,
    expected_ranges,
)
from core.sanger.crosscheck import MIXED_STRETCH_MIN, mixed_summary as build_mixed_summary  # noqa: F401
from core.sanger.decompose import try_tracy_decompose
from core.sanger.evidence import (  # noqa: F401
    _collect_unresolved_sites,
    _conclusion_summary,
    _iupac_merge,
    _variant_peak_evidence,
    _variant_reason_codes,
    attach_evidence_by_read,
    covering_not_supporting,
    low_confidence_cause,
    variant_type_text,
)
from core.sanger.homopolymer import (  # noqa: F401
    CROSS_CHECK_MIN_Q,
    POLY_COMPRESSION_RATIO,
    _COMPLEMENT,
    _aligned_run_window,
    _anchor_quality,
    _anchor_verdict_for_read,
    _annotate_homopolymer,
    _circ_len,
    _clean_cover_reads,
    _clean_cover_reads_sub,
    _corroborate_mixed,
    _poly_peak_amplitude_ratio,
    _poly_peak_count,
    _read_ref_maps,
    _read_run_verdict,
    collect_post_poly_dropouts,
    find_homopolymers,
    find_repeat_runs,
    mixed_sample_confirmed,
    pos_ranges_str,
    run_label,
)
from core.sanger.joint_caller import call_variants_jointly
from core.sanger.judge import judge
from core.sanger.mixed_call import collect_mixed_variants
from core.sanger.mixed_model import (  # noqa: F401
    classify_mixed as _classify_mixed,
    detect_and_classify,
    detect_mixed_detail as _detect_mixed_detail,
    detect_mixed_positions as _detect_mixed_positions,
    load_params as load_mixed_params,
)
from core.sanger.overlap import double_strand_fraction as _double_strand_fraction, find_discordances  # noqa: F401
from core.sanger.params import (
    DEGRADED_READ_SHARE,
    END_MARGIN,
    MIN_TRIM_Q,
    MIN_WINDOW,
    PARTIAL_ALIGN_RATIO,
)
from core.sanger.polycall import build_poly_calls
from core.sanger.primer_check import check_reads
from core.sanger.readcall import build_read_calls
from core.sanger.readmap import ReadRefMap
from core.sanger.refprofile import build_reference_profile
from core.sanger.reliable_zone import (  # noqa: F401
    DEFAULT_ZONE,
    ZoneParams,
    compute_reliable_zone,
    core_zone,
    custom_zone_params,
    in_zone,
    zone_class,
    zone_text,
)
from core.sanger.scoring import confidence_tier as _variant_confidence  # noqa: F401
from core.sanger.signal import baseline_correct, continuous_read_length
from core.sanger.sitecall import apply_overlap_discordance, build_site_calls, dual_run_diffs
from core.sanger.split_read import classify_segment
from core.sanger.verdict import build_verdict  # noqa: F401
from core.seq_utils import revcomp as _seq_revcomp

_try_tracy_decompose = try_tracy_decompose
_normalize_indel = indel_norm.normalize_left
_normalize_indel_all = lambda ref, vs: [indel_norm.normalize_left(ref, v) for v in vs]
_pos_ranges_str = pos_ranges_str
_run_label = run_label

_TRACY_VERSION_CACHE: Dict[str, Optional[Tuple[int, ...]]] = {}


TRACY_BIN = os.environ.get("TRACY_BIN", "tracy")


# 结果口径版本（goal_sanger_full_fix_v2 §2）：写入每次分析 result["algo_version"]，
# 任何改变结论口径的提交都要递增并在 HANDOVER §2 登记
SANGER_ALGO_VERSION = "v20"  # v20: 2026-12-15 统一四层架构重构（Layer 1 TraceProfile 逐碱基物理信号与同位共峰/连续 Q_eff + Layer 2 Viterbi HMM 单一真相源状态分段 + Layer 3 JointSiteCaller 多 read 贝叶斯对数似然联合裁决 + Layer 4 VerdictEngine 去无关一票否决）；v19: 2026-12-06 同聚物 COUNT_CONFIRMED 变体主行 indel 长度与 poly 子行 abs(PolyCall.delta) 对齐并括注比对长度（KNOWN_ISSUES #10）；v18: 2026-12-03 重叠区相邻(±5bp)不一致单 read indel 互检分歧降为 unresolved（overlap_discordance），不再双双确证判 ✗（xr1b）；v17: 2026-11-12 二期 ReadCall——read 级套峰判定（全程/某点后/局部，readcall.py），套峰段内差异与 split-read 断点不作确证、不逐位记 mixed_variant；单条 read 套峰报 seq_overlap_peaks 待定，不同 read 同区段套峰才报 mixed_template 疑似混合模板；SANGER_READ_MIXED_CALL=0 回旧口径；v16: 2026-11-10 v3.2 回归修复——可信区分核心区(≤700)/尾端扩展区(计覆盖、单 read 不确证、双峰不计分级)、单 read 区外低置信、未决差异按分区进待核或只列出、孤立双峰按 AF 0.23 分流、低丰度双峰须 2 read 印证、删 mutual_support、ORF ≤12bp 同框校正；v15: goal v3.1——峰形门控（peak_shape）、复核队列三级聚合+结论行预算、头行唯一来源 verdict.headline、indel 双坐标(左对齐+HGVS 3′)+consequence、范围记忆按用户隔离；v14: goal v3 W10——scope 来源推断 infer_scope（design_insert/filename_match）、parse-reference 预设、Form scope、批量「验证范围」列；v13: W9——resolve_auto 参考名×read 名歧义判别、显式选择未去重（嵌套可选/重名报错）、变体 coords 双坐标（质粒+c./p.）


# tracy basecall -f json 的 primarySeq/secondarySeq 字段自 v0.3.10 起已稳定
# （gear-genomics/tracy src/json.h）；更早版本或无法解析的输出只用 primary
TRACY_JSON_MIN_VERSION = (0, 3, 10)


def _read_grade(trimmed: str, trimmed_q: List[int]) -> Tuple[str, float, int]:
    """Read 质量评级（ClinQC/Mutation Surveyor 类工具的 QC 口径）

    A：Q20 比例 ≥90%、修剪后 ≥400bp、无 N
    C：Q20 比例 <70% 或修剪后 <100bp
    B：其余
    返回 (等级, Q20 比例, CRL)；CRL = QV>20 最长连续段（测序服务商常用定义，
    常规质粒/PCR 测序以 >500bp 为成功参考）。
    """
    q20 = sum(1 for q in trimmed_q if q >= 20)
    q20_ratio = round(q20 / len(trimmed_q), 3) if trimmed_q else 0.0
    n_count = trimmed.upper().count("N")
    if q20_ratio >= 0.9 and len(trimmed) >= 400 and n_count == 0:
        return "A", q20_ratio, continuous_read_length(trimmed_q)
    if q20_ratio < 0.7 or len(trimmed) < 100:
        return "C", q20_ratio, continuous_read_length(trimmed_q)
    return "B", q20_ratio, continuous_read_length(trimmed_q)


def alignment_span_text(aln: Dict, sep: str = "–") -> str:
    """read 比对区段的展示文本（报告用）：线性即「s–e」；环状跨原点按折回
    坐标分两段「s–L、1–e'」"""
    return "、".join(f"{a}{sep}{b}" for a, b in aln_segments(aln)) or \
        f"{aln.get('ref_start', 0)}{sep}{aln.get('ref_end', 0)}"


def _check_partial_alignment(trimmed: str, aln: Dict,
                             circular: bool = False) -> Optional[Dict]:
    """read 大段未比对上参考时给出说明（未比对部分没有任何验证）。

    环状参考在主流程中已按「参考 + 参考头部」比对，跨原点的 read 整条
    比对上、坐标折回，不会落到这里；此处只剩其他原因的截断：载体外序列、
    污染、参考有误，或参考实为环状却按线性分析。"""
    n = len(trimmed)
    aligned = int(aln.get("aligned_read_len") or 0)
    if n == 0 or aligned >= PARTIAL_ALIGN_RATIO * n:
        return None
    return {
        "aligned_read_len": aligned,
        "trimmed_length": n,
        "circular": bool(circular),
    }


def _trim_by_quality(bases: str, quality: List[int], min_q: int) -> Tuple[int, int]:
    """返回保留区间 [start, end)（0-based）：Mott/Phred 式累积分数修剪

    逐碱基「剥掉 Q<阈值」碰到一个高质量碱基就会提前停手——真实 ab1 的
    首末端是低质量区里夹杂零星好碱基，逐碱基法几乎剪不动。这里改为
    Mott 算法：每碱基计分 q-threshold，取累积和最大的子区间（Kadane），
    整段坏末端（即使夹着好碱基）会被整体剪掉。
    """
    best_sum, cur_sum, best_start, cur_start, best_end = 0, 0, 0, 0, 0
    for i, q in enumerate(quality):
        if cur_sum <= 0:
            cur_start = i
            cur_sum = 0
        cur_sum += q - min_q
        if cur_sum > best_sum:
            best_sum, best_start, best_end = cur_sum, cur_start, i + 1
    return (best_start, best_end)


def _trim_span_mask(quality: List[int], min_q: int) -> Tuple[int, int]:
    """估 Q 路径的修剪口径（goal T24.5）：首末好碱基张成区间，凹陷掩蔽

    峰型估的 Q 对中段凹陷系统性偏悲观（峰高受染料团/压缩影响，不纯代表
    碱基错误率），Kadane 会在凹陷处把 read 截断丢掉一整侧。改为取首个与
    最后一个 Q≥min_q 的碱基张成区间：区间内的低 Q 凹陷**保留不截**，由
    调用方在 low_q_ranges 里掩蔽标注（Q 低 → 置信口径自然保守）。"""
    good = [i for i, q in enumerate(quality) if q >= min_q]
    if not good:
        return (0, 0)
    return (good[0], good[-1] + 1)


def _tracy_version(tracy: str) -> Optional[Tuple[int, ...]]:
    """`tracy --version` → (major, minor, patch)；无法判定返回 None"""
    if tracy in _TRACY_VERSION_CACHE:
        return _TRACY_VERSION_CACHE[tracy]
    ver = None
    try:
        proc = subprocess.run([tracy, "--version"], capture_output=True,
                              text=True, timeout=10)
        m = re.search(r"version:?\s*v?(\d+)\.(\d+)\.(\d+)",
                      (proc.stdout or "") + (proc.stderr or ""), re.I)
        if m:
            ver = tuple(int(x) for x in m.groups())
    except (OSError, subprocess.SubprocessError):
        ver = None
    _TRACY_VERSION_CACHE[tracy] = ver
    return ver


def _parse_tracy_json(text: str) -> Optional[Tuple[str, List[int], Dict]]:
    """解析 tracy basecall -f json；结构不符（版本漂移）返回 None

    字段（tracy v0.3.10+，src/json.h）：primarySeq / secondarySeq 等长，
    secondary 与 primary 相同为单峰，否则为其余过阈值碱基的 IUPAC 码；
    basecallQual 为逐碱基 Q，basecallPos 为峰在 trace 采样点上的 1-based 坐标
    （生产容器 tracy v0.9.1 实测：JSON pos 从 1 起算，basecallPos = 0 基 PLOC + 1），
    此处减 1 统一对齐为院内 0 基 PLOC 口径。"""
    try:
        d = json.loads(text)
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    prim, sec = d.get("primarySeq"), d.get("secondarySeq")
    qual, pos = d.get("basecallQual"), d.get("basecallPos")
    if not (isinstance(prim, str) and isinstance(sec, str)
            and isinstance(qual, list) and isinstance(pos, list)):
        return None
    n = len(prim)
    if n == 0 or len(sec) != n or len(qual) < n or len(pos) < n:
        return None
    try:
        q = [int(x) for x in qual[:n]]
        tp = [int(x) - 1 for x in pos[:n]]   # tracy basecallPos 为 1-based，减 1 对齐 0 基 PLOC
    except (TypeError, ValueError):
        return None
    if any(x < 0 for x in q) or any(x < 0 for x in tp):
        return None
    prim, sec = prim.upper(), sec.upper()
    return prim, q, {"primary": prim, "secondary": sec, "positions": tp}


def _try_tracy_basecall(ab1_bytes: bytes):
    """tracy basecall 重新 basecall（现代 caller，对峰压缩区/indel 更强）

    tracy 是正式发表的 Sanger 分析工具（BMC Bioinformatics 2020），其 basecall
    与 ABI 内嵌 caller 相互独立——一致即为交叉印证，给出"独立第二意见"。
    以 -f json 运行，返回 (bases, quality, calls)：bases/quality 为 primary
    序列（与旧版 -f fastq 输出逐字相同），calls 带 secondary 次级调用与峰的
    trace 坐标，供混合峰印证。版本低于 TRACY_JSON_MIN_VERSION 或 JSON 结构
    不符时退回 -f fastq，返回 (bases, quality)。tracy 不可用或失败返回 None。
    """
    tracy = shutil.which(TRACY_BIN) or (TRACY_BIN if os.path.isfile(TRACY_BIN) else None)
    if not tracy:
        return None
    try:
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "read.ab1")
            with open(src, "wb") as fh:
                fh.write(ab1_bytes)
            ver = _tracy_version(tracy)
            if ver is None or ver >= TRACY_JSON_MIN_VERSION:
                out = os.path.join(td, "bc.json")
                proc = subprocess.run(
                    [tracy, "basecall", "-f", "json", "-o", out, src],
                    capture_output=True, text=True, timeout=60,
                )
                if proc.returncode == 0 and os.path.isfile(out):
                    with open(out) as fh:
                        parsed = _parse_tracy_json(fh.read())
                    if parsed is not None:
                        bases, qual, calls = parsed
                        calls["version"] = ".".join(map(str, ver)) if ver else None
                        return bases, qual, calls
                    logger.info("tracy JSON 结构无法识别（版本 %s），退回 FASTQ", ver)
            return _tracy_basecall_fastq(tracy, src, td)
    except (OSError, subprocess.SubprocessError):
        return None


def _tracy_basecall_fastq(tracy: str, src: str, td: str) -> Optional[Tuple[str, List[int]]]:
    """primary-only 路径（旧版行为）：返回 (bases, quality)，失败 None"""
    out = os.path.join(td, "bc.fastq")
    proc = subprocess.run(
        [tracy, "basecall", "-f", "fastq", "-o", out, src],
        capture_output=True, text=True, timeout=60,
    )
    if proc.returncode != 0 or not os.path.isfile(out):
        return None
    with open(out) as fh:
        lines = [ln.strip() for ln in fh if ln.strip()]
    # FASTQ 4 行：@primary / seq / + / qual（tracy 输出 primary 序列）
    if len(lines) < 4:
        return None
    bases = lines[1].upper()
    qual = [ord(c) - 33 for c in lines[3]]
    if not bases or len(qual) < len(bases) or not all(q >= 0 for q in qual[: len(bases)]):
        return None
    return bases, qual[: len(bases)]


def _analyze_one_read(
    filename: str, blob: bytes, *, ref: str, align_fn, norm_variants,
    zone_params, min_q: int, signal_correct: bool, circular: bool,
    full_ref: Optional[str] = None, full_circular: bool = False,
) -> Tuple[Optional[Dict], Optional[Dict]]:
    """analyze 的逐 read 阶段：解析→质量修剪→比对→tracy 交叉 basecall。

    返回 (read 结果字典, None) 或 (None, errors 条目)：单文件失败不阻断整体。
    """
    try:
        read = extract_read(blob)
    except (AbiParseError, Exception) as e:  # noqa: BLE001 单文件失败不阻断整体
        return None, {"filename": filename, "error": f"解析失败: {e}"}

    bases = read["bases"]
    quality = read["quality"]
    if len(bases) < MIN_WINDOW:
        return None, {"filename": filename, "error": "碱基数过少（<50bp）"}

    # tracy 交叉 basecall（提前到此，无 PCON 时先借它的 Q；生产镜像内置，
    # 缺失时降级。终审 C-09：交叉 basecall 异常不得拖垮整份多 read 分析）
    cross = _try_tracy_basecall(blob)

    # 质量值来源（goal T24.5）：PBAS 内嵌 Q 为常规来源；PCON 缺失/全 0
    # （个别老机型/导出工具）先试 tracy 重新 basecall 的 Q（长度须与
    # PBAS 对齐），无 tracy 环境按峰型估 Q——绝不让「无 Q」等同「读不了」
    quality_source = "pbas"
    if not any((q or 0) > 0 for q in quality):
        cq = cross[1] if cross else None
        if cq and len(cq) == len(bases):
            quality = list(cq)
            quality_source = "tracy_basecall"
        else:
            quality = estimate_quality_from_trace(
                read["trace"], read["peak_indices"], len(bases))
            quality_source = "peak_estimate"
    read["quality_source"] = quality_source

    # A2 基线校正：峰级定量前扣除各通道加性本底（通道映射不动）；
    # 显示与定量统一使用校正后信号（关闭开关回退原始信号）
    if signal_correct:
        read["trace"] = baseline_correct(read["trace"])

    # 估 Q 路径用 span+mask 口径（凹陷掩蔽而非截断），常规路径保持 Mott
    if quality_source == "peak_estimate":
        s, e = _trim_span_mask(quality, min_q)
    else:
        s, e = _trim_by_quality(bases, quality, min_q)
    trimmed = bases[s:e]
    trimmed_q = quality[s:e]
    # 阈值高于全部碱基 Q 值时修剪结果为空：记为错误条目，
    # 不能送进 PairwiseAligner（空序列会抛 ValueError → 500）
    if len(trimmed) < MIN_WINDOW:
        return None, {
            "filename": filename,
            "error": f"Q≥{min_q} 的碱基不足 {MIN_WINDOW}bp（修剪后仅 {len(trimmed)}bp），无法比对",
        }
    # 估 Q 路径的凹陷掩蔽标注（goal T24.5）：区间内 Q<min_q 的连续段记入
    # 结果（0 基半开区间，与 trim_start 同系），供前端/证据包标注
    # 「测到但峰型不可信」——掩蔽而非截断
    low_q_ranges: List[List[int]] = []
    if quality_source == "peak_estimate" and e > s:
        run: Optional[List[int]] = None
        for i in range(s, e):
            if quality[i] < min_q:
                if run and run[1] == i:
                    run[1] = i + 1
                else:
                    if run:
                        low_q_ranges.append(run)
                    run = [i, i + 1]
        if run:
            low_q_ranges.append(run)
    mean_q = sum(trimmed_q) / len(trimmed_q) if trimmed_q else 0
    grade, q20_ratio, crl = _read_grade(trimmed, trimmed_q)

    aln = align_fn(trimmed, ref, trimmed_q)
    # 截断提示：环状参考的跨原点 read 已整条比对，仍截断即另有原因
    partial = _check_partial_alignment(trimmed, aln, circular)
    # 端部软剪切高质量段（goal T6；A 2.1）：连接/结构异常，不再静默成"没测到"；
    # split-read 二次定位（goal T19）：命中→结构断点坐标，未命中→未知序列
    hq_segments = check_unaligned_hq_segment(aln, trimmed_q)
    for seg in hq_segments:
        sr = classify_segment(trimmed[seg["start"] - 1:seg["end"]], ref, circular)
        if sr.get("status") != "breakpoint" and full_ref:
            # W8 裁剪窗口路径：段在窗口上无落点时按完整质粒再定位——
            # 能连续定位 = 读取越过窗口边缘的正常延续，记 located_outside
            # 不算异常（goal W8「能连续定位到窗口外的段不算异常」）
            sr_full = classify_segment(trimmed[seg["start"] - 1:seg["end"]],
                                       full_ref, full_circular)
            if sr_full.get("status") == "breakpoint":
                sr = {**sr_full, "status": "located_outside"}
        seg["split_read"] = sr
    # 未比对部分全部能在完整质粒上连续定位（窗口外已定位）→ 不判
    # partial_alignment（W8 裁剪路径；仍有未定位段时照旧判）
    if partial and full_ref and hq_segments and all(
            (s.get("split_read") or {}).get("status") == "located_outside"
            for s in hq_segments):
        partial = None

    # 变体附加质量值，并归一化为最左表示（重复/同聚物区 anchor 漂移时
    # 不同 read / 不同 caller 报告的等价 indel 才能合并印证）
    aln["variants"] = norm_variants(aln["variants"])
    for v in aln["variants"]:
        rp = v.get("read_pos") or 1
        qi = min(max(rp - 1, 0), len(trimmed_q) - 1)
        v["quality"] = trimmed_q[qi]

    # tracy 交叉 basecall 结果复用（已在修剪前调用，见上）：独立 caller 的
    # 第二意见，全流程降级隔离（终审 C-09）
    used_tracy = cross is not None
    cross_variants: List[Dict] = []
    tracy_calls: Optional[Dict] = None
    if used_tracy:
        cb, cq = cross[0], cross[1]
        # 第三项为 JSON 路径的次级调用（FASTQ 退化路径无此项）
        tracy_calls = cross[2] if len(cross) > 2 else None
        cs, ce = _trim_by_quality(cb, cq, min_q)
        # 终审 C-09：守卫必须看修剪后长度——修剪后为空时
        # align_read("") 抛 ValueError，一条低质量 read 拖垮整份分析
        if ce - cs >= MIN_WINDOW:
            caln = align_fn(cb[cs:ce], ref, cq[cs:ce])
            for v in caln["variants"]:
                rp = v.get("read_pos") or 1
                qi = min(max(rp - 1, 0), len(cq[cs:ce]) - 1)
                v["quality"] = cq[cs:ce][qi]
            cross_variants = norm_variants(caln["variants"])

    # 混合峰检测移至 poly 结构识别之后（B4：滑移 echo 先于 mixed 判定剔除）
    # 变体 read_pos 基于 trimmed 碱基（1-based）；峰坐标保持 trace 数据点坐标系，
    # 与 PLOC 一致，供混合检测与峰级证据按相邻峰窗口取样
    trimmed_peaks = [
        read["peak_indices"][i] for i in range(s, min(e, len(read["peak_indices"])))
    ]

    return ({
        "filename": filename,
        "sample_name": read["sample_name"],
        "raw_length": len(bases),
        "trimmed_length": len(trimmed),
        "mean_q": round(mean_q, 1),
        "grade": grade,
        "q20_ratio": q20_ratio,
        "crl": crl,
        # 质量值来源（goal T24.5）：pbas / tracy_basecall / peak_estimate
        "quality_source": quality_source,
        # PLOC 比 PBAS 短的条数（goal T24.2/M12；0=正常），管线汇总告警
        "ploc_shortfall": read.get("ploc_shortfall") or 0,
        **({"abif_repair": read["abif_repair"]} if read.get("abif_repair") else {}),
        **({"low_q_ranges": low_q_ranges} if low_q_ranges else {}),
        "trimmed_bases": trimmed,
        "trimmed_quality": trimmed_q,
        "alignment": aln,
        "trace": read["trace"],
        "peak_indices": read["peak_indices"],
        "trimmed_peaks": trimmed_peaks,
        # 通用伪迹区段（goal T20；A 3.5）：压缩/dye blob/短同聚物滑移，
        # 只作 T15 特征与 verdict info，不进任何判定分支
        "artifacts": detect_artifacts(read["trace"], trimmed_peaks, trimmed),
        # poly 计数用：质量修剪常剪掉 poly 末端低 Q 压缩区，峰窗需沿
        # 原始 read 外扩（B4），保留原始碱基串与修剪偏移
        "raw_bases": bases,
        "trim_start": s,
        "cross_variants": cross_variants if used_tracy else None,
        "tracy_calls": tracy_calls,
        "partial_alignment": partial,
        "unaligned_hq_segments": hq_segments,  # 端部软剪切高质量段（T6）；空=无
        # read 可信区：位置先验（首端硬区/灰区、尾端灰区/硬区）+ Q 值与峰型
        "reliable_zone": compute_reliable_zone(
            len(bases), s, trimmed_q, read["trace"], trimmed_peaks, zone_params),
        # degraded_ranges 在 _signal_analysis_pass 里算（需要 poly_merged_zones
        # 排除同聚物高台——goal v3.1 X1）
        "degraded_ranges": [],
    }, None)


def _bc_background_positions(batch_control: Optional[Dict]) -> Dict[str, set]:
    from core.sanger.batch_control import background_positions
    return background_positions(batch_control)


def _mark_mixed_noise_evidence(mixed_variants: List[Dict], corroboration: Dict) -> None:
    by_read = (corroboration or {}).get("by_read") or {}
    for m in mixed_variants:
        srcs = []
        for fn in m.get("reads") or []:
            chk = by_read.get(fn) or {}
            if m["ref_pos"] in (chk.get("clean_ref") or []):
                srcs.append("cross_primer")
            elif m["ref_pos"] in (chk.get("batch_ref") or []):
                srcs.append("batch_background")
            else:
                srcs = []
                break
        if srcs:
            m["noise_evidence"] = sorted(set(srcs))


def _make_norm_all(ref: str, circular: bool):
    """indel 最左归一化：环状参考上可越过原点左移——在三倍参考的中间一份
    上归一化（坐标 +L 抬升），结果折回；线性参考维持原口径"""
    L_ref = len(ref)
    ref3 = ref * 3 if circular else ""

    def _norm_all(vs: List[Dict]) -> List[Dict]:
        if not circular:
            return [indel_norm.normalize_left(ref, v) for v in vs]
        out = []
        for v in vs:
            nv = indel_norm.normalize_left(
                ref3, {**v, "ref_pos": int(v["ref_pos"]) + L_ref})
            out.append({**nv, "ref_pos": fold_pos(nv["ref_pos"], L_ref)})
        return out
    return _norm_all


def read_stage(ab1_files: List[Tuple[str, bytes]], ref: str, *, circular: bool,
               zone_params: ZoneParams, min_q: int, signal_correct: bool,
               full_ref: Optional[str] = None, full_circular: bool = False
               ) -> Tuple[List[Dict], List[Dict]]:
    """S1：每条 read 独立分析（不看其他 read），返回 (read_results, errors)。

    按阶段缓存（stage_cache，SANGER_STAGE_CACHE=1 开启，默认关）：键为
    read 内容哈希 + 参考哈希 + 本阶段参数，命中时返回深拷贝。"""
    _align = align_read_circular if circular else align_read
    _norm_all = _make_norm_all(ref, circular)
    read_results: List[Dict] = []
    errors: List[Dict] = []
    for filename, blob in ab1_files:
        key = stage_cache.read_key(
            filename, blob, ref, circular=circular, zone_params=zone_params,
            min_q=min_q, signal_correct=signal_correct,
            full_ref=full_ref or None, full_circular=full_circular)
        hit = stage_cache.get(key)
        if hit is not None:
            rd, err = hit
        else:
            rd, err = _analyze_one_read(
                filename, blob, ref=ref, align_fn=_align, norm_variants=_norm_all,
                zone_params=zone_params, min_q=min_q, signal_correct=signal_correct,
                circular=circular, full_ref=(full_ref or None),
                full_circular=full_circular)
            stage_cache.put(key, (rd, err))
        if err is not None:
            errors.append(err)
        elif rd is not None:
            read_results.append(rd)
    # 可信区折算到参考坐标（展开坐标，与 alignment.ref_start/ref_end 同系）：
    # 报告「read 概况」按参考坐标列出每条 read 的不可信区段
    for r in read_results:
        zone = r.get("reliable_zone")
        if not zone:
            continue
        r2ref, _ = _read_ref_maps(r, fold=False)
        inside = [rf for rp, rf in r2ref.items() if in_zone(zone, rp)]
        zone["ref_trusted"] = [min(inside), max(inside)] if inside else None
    return read_results, errors


def merge_variants_stage(read_results: List[Dict], features: List[Dict], ref: str,
                         poly_runs: List[Dict]) -> List[Dict]:
    """S2：跨 read 合并变体（变体已按最左表示归一化，key 聚合等价 indel）→
    注释 → poly 结构归属。返回新列表，不改 read_results。"""
    all_variants: List[Dict] = []
    for r in read_results:
        for v in r["alignment"]["variants"]:
            vv = {**v, "read": r["filename"], "read_q": v.get("quality", 0)}
            all_variants.append(vv)
    # 按 (ref_pos, type, alt) 去重合并（多 read 支持计数）
    merged: Dict[Tuple, Dict] = {}
    for v in all_variants:
        key = _variant_key(v)
        # T14：逐 read 证据聚合的原料——每条支持 read 的 read_pos/Q 记入
        # _per_read（attach_evidence_by_read 消费后弹出，不外发）
        pr = {"read": v["read"], "read_pos": v.get("read_pos"),
              "read_q": v["read_q"]}
        if key in merged:
            merged[key]["support_reads"] += 1
            merged[key]["read_q"] = max(merged[key]["read_q"], v["read_q"])
            merged[key]["_per_read"].append(pr)
        else:
            merged[key] = {**v, "support_reads": 1, "_per_read": [pr]}
    variants = list(merged.values())
    variants.sort(key=lambda x: (x["ref_pos"], x["type"]))
    variants = annotate_variants(variants, features, ref)
    _annotate_homopolymer(ref, variants, poly_runs)
    return variants


def analyze(
    ab1_files: List[Tuple[str, bytes]],
    reference: str,
    features: Optional[List[Dict]] = None,
    min_q: int = MIN_TRIM_Q,
    allow_decompose: bool = True,
    signal_correct: bool = True,
    poly_local_ratio: bool = True,
    *,
    circular: bool,
    zone_params: Optional[ZoneParams] = None,
    primer: Optional[Dict] = None,
    scope=None,
    synonymous_action: str = "ok",
    full_ref: Optional[str] = None,
    full_circular: bool = False,
    batch_control: Optional[Dict] = None,
    poly_thresholds: Optional[Dict] = None,
    enzymes=None,
    reference_meta: Optional[Dict] = None,
) -> Dict:
    """全自动分析入口

    ab1_files: [(filename, bytes), ...]
    reference: 参考载体序列（1-based 坐标）
    circular: 参考是否环状，**必填关键字参数（goal T25.2/M9）**——拓扑是
    判定语义的一部分，核心层不猜测：由调用方从参考对象读取后显式传入
    （app 层走载体/图谱记录的真实 topology，见 reference_circular）。
    True 时每条 read 对「参考 + 参考[:k]」比对（k≈read 长），跨越原点的
    read 整条比对上；变体、覆盖区间（跨原点拆为两段）、共识、read↔参考
    坐标映射全部按 ((p-1) % L) + 1 折回。False 按线性参考比对。
    signal_correct: A2 基线校正（逐通道扣除滑动低分位本底后再做峰级定量，
    显示 trace 亦为校正后信号）；False 回退原始信号（约束 2 的前后对比开关）。
    poly_local_ratio: B1 poly 压缩比分母用局部峰幅 H(run)（False 回退全 read
    中位数——信号沿 read 衰减时后段正常 poly 会被误判压缩）。
    zone_params: read 可信区边界（首端硬区/灰区、尾端灰区/硬区，read 坐标 bp），
    缺省 30/60/700/900，见 reliable_zone。
    scope: 需测范围（goal v3 W1，可选关键字，只增不改）：None / Scope /
    dict / str（元件名、「301-900」、多段、关键字，见 core.sanger.scope）。
    analyze 只把它透传给 build_verdict 并写入 result["scope"]——per-read
    分析与覆盖计算不随 scope 变化（换范围不重跑分析，§0.6）；范围语义
    （缺口归因/未声明口径）在 build_verdict 侧（W2 起）。
    full_ref: 完整质粒序列（goal v3 W8，可选关键字，只增不改）：参考被
    裁剪取窗时（cds_mode 超 MAX_REF_BP 路径）传入完整质粒——端部未比对
    高质量段在窗口上无落点时按完整质粒再定位，能连续定位 = 读取越过窗口
    边缘的正常延续（记 located_outside，不算异常）；未比对部分全部定位
    成功时不判 partial_alignment。full_circular 为完整质粒的拓扑。
    batch_control：批内同引物克隆对照证据（core.sanger.batch_control.compute
    的单样品切片，2026-11-11）；只由批量路径第二遍传入，None 时行为不变。
    """
    features = features or []
    zone_params = zone_params or DEFAULT_ZONE
    # S0a/S0b：参考画像（归一参考、重复结构、声明范围）一次算好，下游只读
    ref_profile = build_reference_profile(
        reference, features, circular, scope, enzymes=enzymes,
        design_comment=(reference_meta or {}).get("design_comment"))
    ref = ref_profile["ref"]
    if not ref:
        raise ValueError("参考序列为空，无法进行比对分析")
    scope_obj = ref_profile["scope"]

    L_ref = len(ref)
    # S1 read 阶段：逐 read 修剪/比对/可信区/信号（可按阶段缓存，见 read_stage）
    read_results, errors = read_stage(
        ab1_files, ref, circular=circular, zone_params=zone_params, min_q=min_q,
        signal_correct=signal_correct, full_ref=full_ref,
        full_circular=full_circular)
    # S2 变体汇总：跨 read 合并 → 注释 → poly 归属（参考画像的重复结构）
    poly_runs = ref_profile["poly_runs"]
    variants = merge_variants_stage(read_results, features, ref, poly_runs)

    # 比对端点落在同聚物区内部 → 落点歧义标注（不改变判定）：
    # local 比对在同聚物内的起止随打分滑移，read 端部悬空也源于此——
    # 覆盖边界与跨引物互检的参考定位在该端点附近可能有数 bp 偏差
    poly_p1 = [run for run in poly_runs
               if run["period"] == 1 and run.get("tier") == "poly"]
    edge_ambiguous_reads: List[Dict] = []
    for r in read_results:
        aln = r["alignment"]
        if aln.get("ref_end", 0) <= 0:
            continue
        hits = []
        for edge_key, edge_label in (("ref_start", "起点"), ("ref_end", "终点")):
            pos = aln[edge_key]
            if _circ_len(aln):
                pos = fold_pos(pos, L_ref)
            run = next((rn for rn in poly_p1
                        if rn["start"] <= pos <= rn["end"]), None)
            if run:
                hits.append({"edge": edge_label, "ref_pos": pos,
                             "base": run.get("base") or "",
                             "start": run["start"], "end": run["end"]})
        if hits:
            r["homopolymer_edge_hits"] = hits
            edge_ambiguous_reads.append({
                "filename": r["filename"], "hits": hits})

    _signal_analysis_pass(read_results, poly_runs, poly_local_ratio)
    # ReadCall 阶段（readcall.build_read_calls，纯函数）：read 级套峰判定
    # （全程 / 某点后 / 局部）+ 参考区段 + 跨 read 印证。下游只经 ReadCalls
    # 接口读取；reads[].read_mixing 仅作 API 兼容镜像
    read_calls = build_read_calls(read_results)
    for r in read_results:
        _rc_call = read_calls.get(r["filename"])
        r["read_mixing"] = _rc_call.legacy()
    # 跨 read 双峰互检（传入 read_calls：套峰段已由 Read 级事件承载，不再逐位泄露）
    mixed_corroboration = _corroborate_mixed(
        read_results, batch_bg=_bc_background_positions(batch_control),
        read_calls=read_calls)

    # Layer 3 统一多 read 贝叶斯位点联合裁决（取代单代表 read 20 层 if 补丁与 30 列互检悬崖）
    profiles_by_read = {
        r["filename"]: r["_trace_profile"]
        for r in read_results if r.get("_trace_profile") is not None
    }
    variants = call_variants_jointly(
        variants, read_results, profiles_by_read, poly_local_ratio, read_calls)
    # 单点双峰次等位（goal T7）：映射到参考，verdict 按 AF/判定范围分流；
    # 套峰段内的双峰由 read 级结论报出，不逐位记
    mixed_variants = collect_mixed_variants(read_results, ref,
                                            skip=read_calls.covers)
    # 反证标注（2026-11-11）：报该位点的每条 read 都有反证——其他引物干净
    # 读出（互检否决口径）或批内同引物对照判背景——才标 noise_evidence，
    # verdict 降 info；任一 read 无反证即保持原判
    _mark_mixed_noise_evidence(mixed_variants, mixed_corroboration)
    # tracy 交叉印证仅作标记、不改置信度：两个 caller 读的是同一条 read 的
    # 同一个信号，信号弱点（峰压缩/低 Q 区）的错误高度相关，call 一致并不
    # 构成独立证据。是否真实仍由峰级证据、多 read 支持与 Q 值决定。
    corrob_keys: set = set()
    for r in read_results:
        for cv in r.get("cross_variants") or []:
            corrob_keys.add(_variant_key(cv))
    if corrob_keys:
        for v in variants:
            if _variant_key(v) in corrob_keys:
                v["corroborated_by_basecall"] = True

    # 共识口径（goal T1 三态）：只有 rejected（互检定案）不写入共识按参考投票；
    # unresolved 不再回填参考——替换输出 IUPAC 合并码、indel 照实写入并标
    # unresolved（「没读清」不冒充「与参考一致」）
    rejected_keys = {_variant_key(v) for v in variants
                     if v.get("status") == "rejected"}
    unresolved_keys = {_variant_key(v) for v in variants
                       if v.get("status") == "unresolved"}
    consensus = _build_consensus(ref, read_results, skip_keys=rejected_keys,
                                 unresolved_keys=unresolved_keys,
                                 circular=circular)
    # 重叠区分歧（goal T21；A 4.4）：近平局的非参考碱基冲突 → 冲突变体双方
    # 降 unresolved（共识已在 _build_consensus 内按 IUPAC 合并）
    discordances = consensus.get("overlap_discordances") or []
    if discordances:
        apply_overlap_discordance(variants, discordances)

    # 覆盖区间按折回坐标合并：环状跨原点 read 拆成 [s, L] + [1, e-L] 两段
    # （线性比对即 (ref_start, ref_end)，与此前一致）
    # 峰形退化区段（goal v3.1 X1 / RB P0-1）：
    # - 小段退化（< 覆盖的 30%）→ 仍算实测，但不可信 → verified 收缩
    #   （SC10：11bp 尾巴 → measured 100%、verified 98.9% → pending）；
    # - 大面积退化（≥ 30%）→ 该 read 后半程已无有效信号，按「测序未达」
    #   扣除实测覆盖，缺口随之归因 read_shortfall（SC6：read 一半以上
    #   峰宽 ×3.0 → partial + scope_read_shortfall）。
    # 30% 与 X2 的 read 级折叠阈值同源（goal §3.2「退化区段占其范围内
    # ≥30%」），两处必须一致。
    _cov_spans = []
    for r in read_results:
        _segs = aln_segments(r["alignment"])
        if peak_shape.degraded_share(r) >= DEGRADED_READ_SHARE:
            _cov_spans.extend(sp for seg in _segs
                              for sp in peak_shape.split_span_by_degraded(seg, r,
                                      ReadRefMap.from_alignment(r).read_to_ref))
        else:
            _cov_spans.extend(_segs)
    coverage_ranges = merge_coverage(_cov_spans, len(ref))
    # 理论覆盖 E 与缺口归因（goal v3 W6，PL B1/B2）：expected_ranges 以
    # 比对起点为默认依据（引物结合位点随 W7）；缺口只对声明范围判 cause，
    # 未声明范围整参考缺口照旧（报告用），cause 同步给出
    _expected = expected_ranges(read_results)
    # W8：缺口按需测并集（含接合区窗口）归因——cds_target 的接合区属于
    # 需测范围，其缺口同样要给 cause
    coverage_gaps = _coverage_gaps(
        coverage_ranges, len(ref), circular=circular, expected=_expected,
        scope_ranges=(scope_obj.merged_ranges() if (scope_obj is not None
                                                    and scope_obj.declared)
                      else None))

    homopolymer_report = _homopolymer_report_pass(
        poly_runs, variants, read_results, coverage_ranges)
    # S4 PolyCall：全部结构级 poly 的结构化判定（含未覆盖的 NOT_COVERED）
    poly_calls = build_poly_calls(poly_runs, homopolymer_report)
    # S7：双峰结论行所需的结构化判定（呈现层只读它）
    mixed_summary = build_mixed_summary(read_results, mixed_corroboration,
                                        read_calls)
    # measured/verified 双覆盖口径（goal T3；B P0-4）：verified = measured ∩
    # 可信区 − N/模糊调用列；注入共识供 CDS 判定切 verified 口径
    coverage = compute_coverage(read_results, len(ref), coverage_ranges,
                                circular=circular)
    # E 与带 cause 的缺口随 coverage 下发（goal v3 W6）：verdict 据此把
    # roi_uncovered 拆 scope_beyond_primer / scope_read_shortfall /
    # scope_uncovered；前端 W13 用 expected_ranges 画理论窗
    coverage["expected_ranges"] = _expected
    coverage["gaps"] = coverage_gaps
    consensus["verified_ranges"] = coverage["verified_ranges"]
    consensus["trusted_ranges"] = coverage["trusted_ranges"]
    # 未决位点清单（goal T1；B P0-2）：N/模糊调用、poly 不可判定、dropout、
    # 无法互检的双峰——它们不进已验证口径，也是 ✓ 的资格门输入
    unresolved_sites = _collect_unresolved_sites(
        read_results, homopolymer_report, mixed_corroboration, poly_calls)
    for d in discordances:
        unresolved_sites.append({
            "ref_pos": d["ref_pos"], "kind": "overlap_discordance",
            "reads": [c["read"] for c in d["calls"]],
            "detail": d["detail"],
            "consensus_base": d["consensus"],
        })
    _disc_seen = {(int(u.get("ref_pos") or 0), u.get("kind")) for u in unresolved_sites}
    for v in variants:
        if v.get("adjacent_indel_discordance") and v.get("status") == "unresolved":
            rp_v = int(v.get("ref_pos") or 0)
            if rp_v and (rp_v, "overlap_discordance") not in _disc_seen:
                _disc_seen.add((rp_v, "overlap_discordance"))
                rds = [v.get("read", "")] + [h["read"] for h in v["adjacent_indel_discordance"]]
                unresolved_sites.append({
                    "ref_pos": rp_v,
                    "kind": "overlap_discordance",
                    "reads": list(dict.fromkeys(r for r in rds if r)),
                    "detail": v.get("low_reason") or "重叠区相邻单 read indel 分歧",
                })
    # 结构化判定先于结论文本（goal T2/T5）：verdict.status 驱动结论头符号
    mixed_profiles = {r["filename"]: r["mixed_profile"] for r in read_results if r["mixed_profile"]["count"] > 0}
    cds_reports = _cds_reports_safe(
        ref, features, [v for v in variants if not v.get("cross_read_resolved")],
        consensus, unresolved_sites=unresolved_sites)
    # 引物校验（goal T17；A 1.5）：方向/结合位点/3′ 端距离逐 read 校验，
    # mismatch 由 verdict 判 fail（默认），无法确定引物只记 info
    primer_checks = check_reads(primer, read_results, ref)
    # S7 第 4 片：poly 下游信号骤降的 run 级汇总（结构化，文案在 render_poly）
    poly_dropouts = collect_post_poly_dropouts(read_results)
    verdict = judge({
        "variants": variants, "unresolved_sites": unresolved_sites,
        "primer_checks": primer_checks,
        "cds_reports": cds_reports, "errors": errors, "reads": read_results,
        "read_calls": read_calls.to_list(),
        "circular": bool(circular),
        "mixed_profiles": mixed_profiles, "mixed_variants": mixed_variants,
        "mixed_corroboration": mixed_corroboration, "consensus": consensus,
        "coverage": coverage, "features": features or [],
        "poly_calls": poly_calls,
        "elements": ref_profile.get("elements"),
        "design_enzymes": ref_profile.get("design_enzymes"),
        "algo_version": SANGER_ALGO_VERSION,
    }, len(ref), scope=scope_obj,
    synonymous_action=synonymous_action, poly_thresholds=poly_thresholds)
    (conclusion, cds_reports, mixed_profiles, resolved_regions,
     conclusion_groups, conclusion_detail) = _build_conclusion(
        read_results, variants, mixed_corroboration, edge_ambiguous_reads,
        consensus, coverage_ranges, coverage_gaps, homopolymer_report,
        ref, features, unresolved_sites=unresolved_sites, errors=errors,
        cds_reports=cds_reports, mixed_profiles=mixed_profiles, verdict=verdict,
        poly_calls=poly_calls, mixed_summary=mixed_summary, dropouts=poly_dropouts)
    # 混合样品提示：检出疑似混合位点时建议人工复核或使用 tracy decompose 解卷积
    mixed_reads = [r for r in read_results if r["mixed_positions"]]
    any_tracy = any(r.get("cross_variants") is not None for r in read_results)  # tracy 实际运行过

    # 解析层告警（goal T24.2/T24.5）：PLOC 截短与质量值来源降级，不静默
    warnings: List[str] = []
    for r in read_results:
        k = r.get("ploc_shortfall") or 0
        if k:
            warnings.append(
                f"PLOC 比 PBAS 短 {k} 条（{r['filename']}，read 尾端 {k}bp）："
                "缺失区段峰位置不可用，峰级证据按缺失处理")
        if r.get("abif_repair"):
            _rp = r["abif_repair"]
            warnings.append(
                f"{r['filename']}：ab1 文件结构损坏（{_rp.get('problem')}），已自动"
                f"修复（目录平移 {_rp.get('dir_shift')} 字节、{_rp.get('shifted_blocks')}"
                " 个数据块复位）后分析；建议向测序公司索取原始文件核对")
        if r.get("quality_source") == "peak_estimate":
            warnings.append(
                f"{r['filename']}：PCON 质量值缺失/全 0，已按峰型估 Q"
                "（quality_source=peak_estimate），置信口径相应保守")

    # S4 SiteCall 已成为正式唯一判定方（二期收口）；双跑一致性已由 test_sanger_sitecall
    # 锁定，生产路径仅在显式开启 SANGER_SITECALL_SHADOW=1 调试时才附带构建与校验（KNOWN_ISSUES #21）
    _shadow = {}
    if os.environ.get("SANGER_SITECALL_SHADOW") == "1":
        _site_calls = build_site_calls(variants, mixed_variants)
        _sc_diffs = dual_run_diffs(variants, mixed_variants, _site_calls)
        if _sc_diffs:
            logger.warning("SiteCall 双跑不一致 %d 处，首条 %s",
                           len(_sc_diffs), _sc_diffs[0])
        _shadow = {"site_calls": _site_calls, "site_call_diffs": _sc_diffs}

    return {
        **_shadow,
        "read_calls": read_calls.to_list(),
        "poly_calls": poly_calls,
        "mixed_summary": mixed_summary,
        "poly_dropouts": poly_dropouts,
        "reads": [
            {k: v for k, v in r.items()
             if k not in ("trace", "peak_indices", "cross_variants", "tracy_calls", "_sigmaps", "_width_cache",
                          "_trace_profile", "_segment_result", "raw_bases", "trim_start")}
            for r in read_results
        ],
        # 峰图原始数据（与 reads 同序）：四通道 + 碱基 + 质量 + 峰位置。
        # peak_indices 按原始 read 碱基索引，前端换算采样窗需要修剪偏移
        "traces": [
            {
                "filename": r["filename"],
                "bases": r["trimmed_bases"],
                "quality": r["trimmed_quality"],
                "channels": r["trace"],
                "peak_indices": r["peak_indices"],
                "trim_start": r.get("trim_start", 0),
            }
            for r in read_results
        ],
        "variants": variants,
        "consensus": consensus,
        "coverage_ranges": coverage_ranges,
        "coverage_gaps": coverage_gaps,
        "circular": bool(circular),
        "cds_reports": cds_reports,
        "homopolymers": homopolymer_report,
        "conclusion": conclusion,
        "conclusion_groups": conclusion_groups,  # R6 结构化折叠组（low/mixed_detail/resolved）
        # goal v3.1 §3.2：正文只留要点，未决明细逐条在此（结论正文已剔除，
        # 报告与导出用它恢复完整清单）
        "conclusion_detail": conclusion_detail,
        # 未决位点（goal T1 三态）：判定区域内「没读清」的地方，✓ 资格门输入
        "unresolved_sites": unresolved_sites,
        "primer_checks": primer_checks,
        # measured/verified 双覆盖（goal T3；B P0-4）：verified_percent/
        # verified_bp 供 CDS/闸门/结论切口径，coverage_percent 保留实测语义
        "coverage": coverage,
        # 算法版本（goal §2 约束 6）：口径变更时递增并在 HANDOVER §2 登记
        "algo_version": SANGER_ALGO_VERSION,
        # 区间裁决行（互检排除差异的 read×区段 聚合，前端高亮展示）
        "resolved_regions": resolved_regions,
        # 结构化判定（goal T2；A 5.1/5.5）：status/blocking/roi/reads，
        # 网页/Excel/归档/API 出口统一由它驱动（先于结论文本构建，见上）
        "verdict": verdict,
        # 需测范围（goal v3 §3.1；None=未声明，W2 起合成 measured 口径）
        "scope": scope_obj.to_dict() if scope_obj is not None else None,
        # 参考注释（goal v3 W9/SC9）：随结果下发，build_verdict 直接以
        # result 重算 scope（元件名/区间解析）与 element_verdicts 不再
        # 依赖调用方另行传 features
        "features": features or [],
        # 10e S0a：元件补全（标注/自动识别/推定）与设计酶集合（方案 C）
        "elements": ref_profile.get("elements"),
        "design_enzymes": ref_profile.get("design_enzymes"),
        "mixed_detected": {r["filename"]: r["mixed_positions"] for r in mixed_reads},
        "mixed_profiles": mixed_profiles,
        "mixed_variants": mixed_variants,   # 单点双峰次等位（goal T7；AF=次等位丰度）
        "mixed_corroboration": mixed_corroboration,
        # 批内同引物对照证据（2026-11-11；仅批量第二遍有，单样品分析为 None）
        "batch_control": batch_control,
        "errors": errors,
        # 解析层告警（goal T24.2/T24.5；旧结果无此键，API 向后兼容）
        "warnings": warnings,
        "engine": "internal+biopython+tracy-basecall" if any_tracy else "internal+biopython",
    }
