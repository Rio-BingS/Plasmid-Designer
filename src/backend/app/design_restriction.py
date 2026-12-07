"""酶切末端指派、MCS 预览与载体构建体装配（从 app.design_service 按职责拆出）。"""

from __future__ import annotations

import logging
import sys
import threading
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from app.schemas import DesignRequest, MAP_MAX_LENGTH
from app.vector_library_cache import get_vector_library
from core.enzyme_sites import backbone_recut_warnings as _backbone_recut_warnings
from core.primer_base import screen_gg_overhang_pair

logger = logging.getLogger(__name__)


def _resolve_vector_library():
    """读取 app.design_service.get_vector_library（兼容单测 monkeypatch 锚点）。"""
    ds_mod = sys.modules.get("app.design_service")
    fn = getattr(ds_mod, "get_vector_library", get_vector_library) if ds_mod else get_vector_library
    return fn()


# Golden Gate 默认 overhang（当载体无法推导时的回退）
_DEFAULT_GG_OVERHANGS = ("AATG", "GCTT")


@dataclass
class ConstructAssembly:
    """完整质粒组装结果（1-based 注释坐标）。"""

    sequence: str
    insert_start: int
    insert_end: int
    features: List[Dict] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    # 切点/切除区间的可读说明（如「BamHI 切点 198 / EcoRI 切点 5000，切除 4802 bp」）
    junction: str = ""
    # 是否按真实切点方案（plan）组装。False = 回退 MCS 区间替换：构建体连接处
    # 没有位点、与引物带入的位点不对应，酶切-连接复现不出该构建体（调用方
    # 据此追加显式告警，不静默）
    plan_used: bool = True
    # 载体骨架上的左右连接边界（与 AssemblyPlan.left_cut / right_cut 同口径）
    left_cut: Optional[int] = None
    right_cut: Optional[int] = None


def ensure_vector_backbone(vector) -> str:
    """确保载体有可用骨架序列；YAML 无 sequence 时用特征拼出占位骨架。"""
    if vector.sequence and len(vector.sequence) >= 50 and set(vector.sequence.upper()) & set("ATGC"):
        return vector.sequence.upper().replace(" ", "").replace("\n", "")

    max_end = 5000
    if vector.elements:
        max_end = max(max_end, max(e.end for e in vector.elements))
    if vector.mcs:
        max_end = max(max_end, vector.mcs.end + 50)

    backbone = ["N"] * max_end
    for elem in vector.elements or []:
        seq = (elem.sequence or "").upper()
        if seq and all(b in "ATGCN" for b in seq):
            for i, nt in enumerate(seq):
                pos = elem.start - 1 + i
                if 0 <= pos < len(backbone):
                    backbone[pos] = nt

    # MCS 区填入酶识别位点，便于限制性克隆同源臂设计
    if vector.mcs and vector.mcs.sites:
        for site in vector.mcs.sites:
            rec = (site.recognition_seq or "").upper()
            if not rec:
                continue
            start = max(0, site.cut_position_5 - 1)
            for i, nt in enumerate(rec):
                pos = start + i
                if 0 <= pos < len(backbone) and nt in "ATGC":
                    backbone[pos] = nt

    return "".join(backbone)


def _vector_element_dicts(vector) -> List[Dict]:
    """载体元件 → 组装用的普通字典（core 层不依赖 Vector 类型）"""
    return [
        {"name": el.name, "type": el.element_type.value, "start": el.start,
         "end": el.end, "strand": el.strand, "description": el.description}
        for el in (vector.elements or [])
    ]


def _vector_is_circular(vector) -> bool:
    """载体拓扑是否环状（缺省按环状处理）"""
    return str(getattr(vector, "topology", "circular")
               or "circular").lower() != "linear"


def _circular_backbone_window(backbone: str, start: int, length: int,
                              circular: bool) -> str:
    """载体上 [start, start+length) 的连续窗口；环状时越过首尾自动绕回
    （跨原点的连接点碱基是真实存在的质粒序列），线性时负起点/越界截空"""
    n = len(backbone)
    if length <= 0 or n == 0:
        return ""
    if not circular:
        if start < 0:
            return ""
        return backbone[start:start + length]
    start %= n
    if start + length <= n:
        return backbone[start:start + length]
    return backbone[start:] + backbone[:start + length - n]


def _mcs_window(vector) -> Optional[Tuple[int, int]]:
    """MCS 区间（1-based 闭区间），供「切点是否落在多克隆位点附近」判定

    一次性载体的推测 MCS 是「点插入」写法（start=point, end=point-1），
    这里折成退化区间 (point, point)，否则会被当成「跨原点的整圈」。
    """
    mcs = getattr(vector, "mcs", None)
    if not mcs or not mcs.start:
        return None
    start = int(mcs.start)
    end = int(mcs.end or 0)
    if end < start:
        return (start, start)
    return (start, end)


@dataclass
class RestrictionEnds:
    """双酶切两个连接端的最终指派（方向已解析）

    enzyme_5 / enzyme_3 是**接基因 5′ / 3′ 端**的酶，由载体表达盒决定，
    不是用户填的那两个框的顺序。strand 是基因最终落在构建体的哪条链上。
    """

    enzyme_5: str
    enzyme_3: str
    strand: str = "+"
    source: str = "default"          # annotation / auto_detected / ambiguous / default / user
    hint: Dict = field(default_factory=dict)
    removed_bp: int = 0
    warnings: List[str] = field(default_factory=list)
    # 自动识别出来、载体本身没有注释的元件（预览要用它们画启动子）
    detected: List[Dict] = field(default_factory=list)
    # 方向解析时跑过的切点对规划（plan_restriction 结果），校验复用免二次扫描
    plan: Optional[object] = None


_ANNOTATION_CACHE: Dict[str, List[Dict]] = {}


_ANNOTATION_LOCK = threading.Lock()


def _auto_annotate(backbone: str, circular: bool) -> List[Dict]:
    """对骨架跑一次元件库识别（载体没有注释时用来找启动子）

    5 kb 质粒约 130–230 ms，按序列摘要 + 拓扑缓存，同一载体只有第一次付这个代价。
    """
    import hashlib

    if not backbone:
        return []
    key = hashlib.sha256(backbone.encode()).hexdigest() + ("c" if circular else "l")
    with _ANNOTATION_LOCK:
        hit = _ANNOTATION_CACHE.get(key)
        if hit is not None:
            return [dict(d) for d in hit]
    try:
        from core.plasmid_map.annotate import annotate

        feats = annotate(backbone, circular) or []
    except Exception:
        logger.warning("载体自动元件注释异常，按无注释降级", exc_info=True)
        return []
    converted = []
    for feat in feats:
        strand = feat.get("strand")
        converted.append({
            "name": feat.get("name") or "",
            "type": feat.get("type") or "",
            "start": feat.get("start"),
            "end": feat.get("end"),
            "strand": "-" if strand in (-1, "-") else "+",
        })
    with _ANNOTATION_LOCK:
        if len(_ANNOTATION_CACHE) > 16:
            _ANNOTATION_CACHE.clear()
        _ANNOTATION_CACHE[key] = converted
    return [dict(d) for d in converted]


def _cassette_elements(vector, backbone: str, circular: bool) -> Tuple[List[Dict], str]:
    """载体的方向性元件：先用自己的注释，没有启动子时自动识别

    返回 (元件列表, 来源)。来源 = annotation / auto_detected / none。
    """
    from core.construct_assembly import is_promoter

    elements = _vector_element_dicts(vector)
    if any(is_promoter(e) for e in elements):
        return elements, "annotation"
    detected = _auto_annotate(backbone, circular)
    if any(is_promoter(e) for e in detected):
        # 自动识别的元件补进来；和已有注释重叠的丢掉（注释优先）
        extra = [e for e in detected if not _overlaps_any(e, elements)]
        return elements + extra, "auto_detected"
    return elements, "none"


def _overlaps_any(element: Dict, others: List[Dict]) -> bool:
    """元件与已有注释是否重叠（同位置重复的自动识别结果不再重复画）"""
    start = int(element.get("start") or 0)
    end = int(element.get("end") or 0)
    for other in others:
        os_ = int(other.get("start") or 0)
        oe = int(other.get("end") or 0)
        if start <= oe and os_ <= end:
            return True
    return False


def resolve_restriction_ends(
    vector,
    backbone: str,
    enzyme_a: Optional[str],
    enzyme_b: Optional[str],
    *,
    direction: str = "auto",
    circular: bool = True,
    window: Optional[Tuple[int, int]] = None,
    join: str = "sticky", cut_pair: Optional[Tuple[int, int]] = None,
) -> RestrictionEnds:
    """把「两把酶」解析成「接基因 5′ 端 / 3′ 端」的指派。

    方向按载体表达盒判定（cassette_hint）；direction=auto 听载体的，
    plus/minus/reverse 是用户显式指定（覆盖载体的判定）。
    """
    from core.construct_assembly import cassette_hint, plan_restriction

    ends = RestrictionEnds(enzyme_5=enzyme_a or "", enzyme_3=enzyme_b or "")
    if not enzyme_a or not enzyme_b or enzyme_a == enzyme_b:
        return ends
    probe = plan_restriction(backbone, enzyme_a, enzyme_b, window=window,
                             circular=circular, warnings=[], join=join, cut_pair=cut_pair)
    if probe is None or probe.left_cut == probe.right_cut:
        return ends
    left_owner, right_owner = (
        (enzyme_b, enzyme_a) if probe.insert_reverse else (enzyme_a, enzyme_b)
    )
    elements, element_source = _cassette_elements(vector, backbone, circular)
    if element_source == "auto_detected":
        annotated = _vector_element_dicts(vector)
        ends.detected = [e for e in elements if e not in annotated]
    hint = cassette_hint(elements, probe.left_cut, probe.right_cut,
                         plasmid_length=len(backbone), circular=circular)
    base = hint.get("strand")
    if direction == "plus":
        desired = "+"
    elif direction == "minus":
        desired = "-"
    elif direction == "reverse":
        # 相对「载体判定」反向：反义构建。载体判不出时按默认（正链）反向
        desired = "-" if (base or "+") == "+" else "+"
    else:
        desired = base or "+"
    if desired == "+":
        ends.enzyme_5, ends.enzyme_3 = left_owner, right_owner
    else:
        ends.enzyme_5, ends.enzyme_3 = right_owner, left_owner
    ends.strand, ends.hint, ends.plan = desired, hint, probe
    ends.removed_bp = probe.removed
    if direction in ("plus", "minus", "reverse"):
        ends.source = "user"
        ends.warnings.append(
            f"按你的选择做{'负链' if desired == '-' else '正链'}插入：基因 5′ 端接 "
            f"{ends.enzyme_5}、3′ 端接 {ends.enzyme_3}"
            + ("（与载体表达方向相反，转录产物为反义 RNA）" if desired != (base or "+") else "")
        )
    elif base:
        ends.source = "auto_detected" if element_source == "auto_detected" else "annotation"
    elif hint.get("ambiguous"):
        ends.source = "ambiguous"
        ends.warnings.append(
            f"插入区间两侧都有启动子/RBS 证据，无法自动判定方向：已按默认处理"
            f"（5′ 端接上游切点 {left_owner}）。若与预期不符，请在表单上勾选「反向」重新设计"
        )
    else:
        ends.source = "default"
        ends.warnings.append(
            f"载体上没有可判定的启动子/RBS，插入方向按默认处理（5′ 端接上游切点 "
            f"{left_owner}）。若与预期不符，请勾选「反向」重新设计"
        )
    return ends


def build_restriction_preview(request) -> Dict:
    """限制性克隆实时预览：占位基因跑真实组装，坐标与正式设计完全一致。"""
    from core.construct_assembly import physical_sites

    inline = getattr(request, "vector", None)
    warnings: List[str] = []
    if inline is not None:
        from app.adhoc_vector import vector_from_inline

        vector, vec_meta = vector_from_inline(inline, max_length=MAP_MAX_LENGTH)
        warnings.extend(vec_meta.get("warnings") or [])
    elif request.vector_id:
        vector = _resolve_vector_library().get_vector(request.vector_id)
        if vector is None:
            raise ValueError(f"未找到载体 {request.vector_id}")
    else:
        raise ValueError("预览需要 vector_id 或内联载体")

    enzymes = [e for e in (getattr(request, "enzymes", None) or []) if e]
    backbone = ensure_vector_backbone(vector)
    circular = str(getattr(vector, "topology", "circular") or "circular").lower() != "linear"
    gene_len = int(getattr(request, "insert_length", 0) or 600)
    estimated = not getattr(request, "insert_length", None)
    # Gibson 双酶切线性化与限制性克隆几何相同：连接语义不同（join/保留位点）
    is_gibson = getattr(request, "cloning_method", "restriction") == "gibson"
    arms_mode = getattr(request, "cloning_method", "restriction") == "custom_arms"
    custom_plan = None
    backbone_risk, pair, cut_options = False, None, []
    ends = None

    if arms_mode:
        # 自定义同源臂：臂序列即定位。plan_custom_arms 的 ValueError（无匹配/
        # 多处匹配/两臂相对位置围不出区间）直接抛给前端——这就是拼接顺序的
        # 「判断」：定位不成立用户立刻看到原因，不用提交设计再失败
        from core.construct_assembly import plan_custom_arms
        arm5 = str(getattr(request, "homology_arm_5", "") or "")
        arm3 = str(getattr(request, "homology_arm_3", "") or "")
        if not arm5 or not arm3:
            raise ValueError("同源臂预览需要 5′/3′ 两条重组臂序列")
        custom_plan = plan_custom_arms(
            backbone, arm5, arm3, circular=circular,
            direction=getattr(request, "direction", "auto"),
            elements=_cassette_elements(vector, backbone, circular)[0])
        warnings.extend(custom_plan.warnings)
        strand = "-" if custom_plan.insert_reverse else "+"
        source = "user"
        ambiguous = False
        evidence: List[Dict] = []
        label5 = f"臂5 {len(arm5)}bp"
        label3 = f"臂3 {len(arm3)}bp"
        sites: List[Dict] = []
        removed = max(0, custom_plan.removed)
    else:
        if len(enzymes) < 2 or enzymes[0] == enzymes[1]:
            raise ValueError("预览需要两个不同的限制酶")
        keep_sites = not is_gibson or getattr(request, "keep_restriction_sites", True)
        pair = tuple(map(int, _rp)) if (_rp := getattr(request, "cut_pair", None)) else None
        ends = resolve_restriction_ends(
            vector, backbone, enzymes[0], enzymes[1],
            direction=getattr(request, "direction", "auto"),
            circular=circular, window=_mcs_window(vector),
            join="gibson" if is_gibson else "sticky", cut_pair=pair)
        warnings.extend(ends.warnings)
        from core.cut_pairs import enumerate_cut_pairs
        cut_options = enumerate_cut_pairs(backbone, enzymes[0], enzymes[1],
                                          window=_mcs_window(vector), circular=circular)
        backbone_risk = False
        if not is_gibson and ends.plan is not None:
            # 骨架重切不阻断（决定权在用户）：预览展示警告，设计需知情确认
            recut = _backbone_recut_warnings(
                backbone, ends.plan.left_cut, ends.plan.right_cut,
                [ends.enzyme_5, ends.enzyme_3], circular=circular)
            backbone_risk, _ = bool(recut), warnings.extend(recut)
        strand = ends.strand
        source = ends.source
        ambiguous = bool(ends.hint.get("ambiguous"))
        evidence = ends.hint.get("evidence") or []
        label5, label3 = ends.enzyme_5, ends.enzyme_3

    asm = assemble_construct(
        vector, "N" * gene_len, "insert",
        method="gibson" if arms_mode else "restriction",
        enzyme_5=(ends.enzyme_5 if not arms_mode else None),
        enzyme_3=(ends.enzyme_3 if not arms_mode else None),
        check_cassette=True,
        extra_elements=(ends.detected if not arms_mode else None),
        join="gibson" if (is_gibson or arms_mode) else "sticky",
        keep_sites=keep_sites if not arms_mode else True, custom_plan=custom_plan,
        allow_backbone_cuts=True, cut_pair=pair)
    warnings.extend(asm.warnings)
    construct = asm.sequence

    if arms_mode:
        removed = max(0, custom_plan.removed)
    else:
        # 切除长度取规划值：构建体两端补了位点残留，长度差反推会算错；
        # 无缝（Gibson 保留位点关）切点外扩到位点边界，按无缝 plan 重取
        removed = max(0, ends.removed_bp)
        if is_gibson and not keep_sites:   # 无缝：按外扩后的无缝 plan 重取
            from core.construct_assembly import plan_restriction as _plan_seamless
            seamless_plan = _plan_seamless(
                backbone, ends.enzyme_5, ends.enzyme_3, window=_mcs_window(vector),
                circular=circular, warnings=[], join="gibson", keep_sites=False,
                cut_pair=pair)
            if seamless_plan is not None:
                removed = max(0, seamless_plan.removed)
    sites: List[Dict] = []
    if not arms_mode:  # custom_arms 无位点可画
        for role, enzyme, boundary in (("five", ends.enzyme_5, asm.insert_start),
                                       ("three", ends.enzyme_3, asm.insert_end)):
            hits = physical_sites(construct, enzyme, circular=circular) if enzyme else []
            if not hits:
                continue
            best = min(hits, key=lambda h: abs(int(h["cut_fwd"]) - boundary))
            sites.append({"role": role, "enzyme": enzyme, "junction": True,
                          "position": int(best["position"]), "cut": int(best["cut_fwd"]),
                          "end": int(best["position"]) + len(best.get("recognition") or "") - 1})
    # 徽标口径=原始载体的位点数；cut_marks=原载体全部切点（图①②用）。
    # Gibson 双酶切几何与 restriction 相同，同样出三图；仅 arms_mode 不画
    from core.cut_pairs import cut_marks_for_preview, vector_enzyme_counts
    _e5, _e3 = (ends.enzyme_5, ends.enzyme_3) if ends else (label5, label3)
    enzyme_counts = vector_enzyme_counts(backbone, (_e5, _e3), circular=circular)
    cut_marks = ([] if (arms_mode or ends is None) else
                 cut_marks_for_preview(backbone, _e5, _e3, pair, ends.plan, circular=circular))

    lo, hi, features = asm.insert_start - 3000, asm.insert_end + 3000, []
    for feat in asm.features:
        start = int(feat.get("start") or 0)
        end = int(feat.get("end") or 0)
        # 占位基因不是元件：起止都命中才跳过（只看 start 会吞掉恰好同起点的元件）
        if ((start, end) == (asm.insert_start, asm.insert_end)
                and str(feat.get("type") or "").upper() == "CDS"):
            continue
        if end < lo or start > hi:
            continue
        features.append({"name": feat.get("name") or "feature",
                         "type": feat.get("type") or "other", "start": start,
                         "end": end, "strand": feat.get("strand") or "+"})
    features.sort(key=lambda item: item["start"])
    features = features[:16]

    five_at, three_at = max(0, asm.insert_start - 7), max(0, asm.insert_end - 6)
    return {
        "vector": {"name": vector.name or "vector", "length": len(backbone),
                   "topology": "linear" if not circular else "circular"},
        "sites": sites,
        "gene": {"start": asm.insert_start, "end": asm.insert_end,
                 "length": gene_len, "estimated": estimated},
        "removed_bp": removed,
        "construct_length": len(construct),
        "strand": strand,
        "source": source,
        "ambiguous": ambiguous,
        "gene_5prime_enzyme": label5,
        "gene_3prime_enzyme": label3,
        "enzyme_counts": enzyme_counts, "backbone_cut_risk": backbone_risk,
        "cut_options": cut_options, "cut_pair": list(pair) if pair else None,
        "cut_marks": cut_marks,
        "evidence": evidence,
        "features": features,
        "junctions": {
            "five": construct[five_at:five_at + 16],
            "three": construct[three_at:three_at + 16],
        },
        "warnings": warnings,
    }


def _assemble_by_mcs(backbone: str, vector, insert: str, insert_name: str,
                     warnings: List[str]) -> ConstructAssembly:
    """回退路径：把 MCS 注释区间整段换成插入片段（旧行为）

    只在「按真实切点建模」做不了时使用（载体上没有所选酶的位点、切点跨原点等），
    调用方已在 warnings 里说明原因——绝不静默退回。
    """
    if vector.mcs and vector.mcs.start > 0:
        # YAML 坐标为 1-based inclusive
        cut_start = max(0, vector.mcs.start - 1)
        cut_end = min(len(backbone), vector.mcs.end)
    else:
        cut_start = len(backbone) // 2
        cut_end = cut_start
        warnings.append("载体缺少 MCS 定义，已在骨架中部插入")

    # 替换 MCS 区间为 insert
    full = backbone[:cut_start] + insert + backbone[cut_end:]
    insert_start = cut_start + 1  # 1-based
    insert_end = cut_start + len(insert)

    features: List[Dict] = []
    # 插入片段
    features.append(
        {
            "name": insert_name or "Insert",
            "type": "CDS",
            "start": insert_start,
            "end": insert_end,
            "strand": "+",
            "description": "Designed insert",
        }
    )

    # 平移载体原有元件（MCS 之后的元件右移 insert_len - mcs_len）
    mcs_len = max(0, cut_end - cut_start)
    delta = len(insert) - mcs_len
    for elem in vector.elements or []:
        if elem.element_type.value == "multiple_cloning_site":
            continue
        start = elem.start
        end = elem.end
        if end <= cut_start:
            pass
        elif start > cut_end:
            start += delta
            end += delta
        else:
            # 与 MCS 重叠的元件跳过或截断
            continue
        features.append(
            {
                "name": elem.name,
                "type": elem.element_type.value,
                "start": start,
                "end": end,
                "strand": elem.strand or "+",
                "description": elem.description or "",
            }
        )

    return ConstructAssembly(sequence=full, insert_start=insert_start,
                             insert_end=insert_end, features=features,
                             warnings=warnings, plan_used=False,
                             left_cut=cut_start, right_cut=cut_end)


def assemble_construct(
    vector,
    insert_dna: str,
    insert_name: str = "insert",
    *,
    method: str = "mcs",
    insert_pos: Optional[int] = None,
    enzyme: Optional[str] = None,
    enzyme_5: Optional[str] = None,
    enzyme_3: Optional[str] = None,
    overhang_5: Optional[str] = None,
    overhang_3: Optional[str] = None,
    anchor: Optional[int] = None,
    check_cassette: bool = True,
    extra_elements: Optional[List[Dict]] = None,
    join: str = "sticky",
    keep_sites: bool = True,
    custom_plan=None,
    allow_backbone_cuts: bool = False, cut_pair: Optional[Tuple[int, int]] = None,
    has_upstream_flank: bool = False, start_trimmed_nt: int = 0,
) -> ConstructAssembly:
    """按克隆方法把插入片段拼进载体，生成完整构建体序列与注释。

    gibson / restriction / golden_gate 按**真实切点**建模（见
    core/construct_assembly.py：Gibson 一位点线性化、双酶切切走切点间片段、
    GG 切走 Type IIS 切点间片段，两端补位点残留/overhang）；mcs（或缺省）
    沿用「MCS 区间整段替换」——只在按切点建模做不了时回退并说明原因。
    """
    from core.construct_assembly import (
        apply_plan, cassette_direction, cassette_hint, plan_gibson,
        plan_golden_gate, plan_restriction,
    )

    backbone = ensure_vector_backbone(vector)
    insert = insert_dna.upper().replace(" ", "").replace("\n", "")
    warnings: List[str] = []
    if not backbone or set(backbone) == {"N"}:
        warnings.append("载体骨架序列不完整，使用占位骨架组装")

    plan = None
    plan_warnings: List[str] = []   # 单独收集，避免与 apply_plan 的返回重复
    if method in ("gibson", "restriction", "golden_gate") and backbone:
        circular = str(getattr(vector, "topology", "circular") or "circular").lower() != "linear"
        window = (anchor, anchor) if anchor is not None else _mcs_window(vector)
        try:
            if method == "gibson" and custom_plan is not None:
                # 自定义同源臂：边界由臂序列定位（plan 已在调用方算好）
                plan = custom_plan
            elif method == "gibson":
                pos = insert_pos
                if pos is None:
                    pos = (int(vector.mcs.start) - 1) if vector.mcs and vector.mcs.start \
                        else len(backbone) // 2
                plan = plan_gibson(backbone, pos)
            elif method == "restriction":
                plan = plan_restriction(backbone, enzyme_5 or "", enzyme_3 or "", window=window,
                                        circular=circular, warnings=plan_warnings, join=join,
                                        keep_sites=keep_sites, cut_pair=cut_pair)
                # 骨架重切风险：警告始终给出（知情记录/建议改酶）；
                # 自动选择下有风险且未确认 allow_backbone_cuts 时回退 MCS
                # 替换——用户显式传 cut_pair 选片段本身即知情，不拦截
                if plan is not None and join == "sticky":
                    recut = _backbone_recut_warnings(
                        backbone, plan.left_cut, plan.right_cut,
                        [enzyme_5 or "", enzyme_3 or ""], circular=circular)
                    plan_warnings.extend(recut)
                    if recut and not allow_backbone_cuts and cut_pair is None:
                        plan = None
            else:
                plan = plan_golden_gate(backbone, enzyme or "", overhang_5 or "",
                                        overhang_3 or "", window=window,
                                        circular=circular, warnings=plan_warnings)
        except ValueError as exc:
            warnings.extend(plan_warnings)
            warnings.append(f"{exc}：已按 MCS 区间替换构建体")
            plan = None

    if plan is not None and method == "restriction" and check_cassette:
        # 表达方向自检：5'/3' 两端酶填反时粘端照样配得上、构建体照样拼得出来，
        # 只是基因整个反着进质粒（转录不出目标蛋白），而图谱上看不出对错。
        # 载体自己带启动子注释时用它判定基因该往哪条链读，判定结果与本次装配
        # 相反就明确告警并给出「把两端酶对调」的具体写法——不静默改动用户填写。
        required, promoter = cassette_direction(
            _vector_element_dicts(vector) + list(extra_elements or []),
            plan.left_cut, plan.right_cut)
        if required and (required == "-") != bool(plan.insert_reverse):
            # 写进 plan.warnings（apply_plan 会把它复制进返回的告警列表）
            plan.warnings.append(
                f"插入方向和载体启动子相反：{promoter.get('name') or '启动子'}"
                f"（{promoter.get('start')}..{promoter.get('end')}，"
                f"{'负' if str(promoter.get('strand') or '+') == '-' else '正'}链）"
                f"紧邻插入片段的{'下游' if required == '-' else '上游'}一侧，"
                f"按现在的填写（5′ 端 {enzyme_5 or '-'}、3′ 端 {enzyme_3 or '-'}）"
                f"基因会反着插进去、转录不出目标蛋白。把两端酶对调后重新设计"
                f"（5′ 端填 {enzyme_3 or '-'}、3′ 端填 {enzyme_5 or '-'}）。")

    if plan is not None and method == "gibson" and check_cassette:
        # Gibson 方向自检（对称）：基因取向由臂/同源臂设计决定，与载体
        # 表达盒（启动子/RBS）判出的方向相反时，组装出的是反义构建体——
        # 必须在结果层说清；一致时（同源臂模式）也明确说「方向正确」
        right_hint = (plan.right_cut if plan.right_cut > plan.left_cut
                      else plan.left_cut + 1)
        hint = cassette_hint(
            _vector_element_dicts(vector) + list(extra_elements or []),
            plan.left_cut, right_hint,
            plasmid_length=len(backbone), circular=circular)
        hint_strand = hint.get("strand")
        assembly_strand = "-" if plan.insert_reverse else "+"
        if hint_strand and hint_strand != assembly_strand:
            promoter = hint.get("promoter") or {}
            advice = ("请交换两条重组臂的来源位置（取载体另一侧的同源区）重新填写"
                      if custom_plan is not None else
                      "请确认引物同源臂取向与此一致，或改用双酶切克隆（自动判向）")
            where = (f"{promoter.get('name') or '启动子'}"
                     f"（{promoter.get('start')}..{promoter.get('end')}，"
                     f"{'负' if str(promoter.get('strand') or '+') == '-' else '正'}链）"
                     if promoter else "载体表达盒")
            plan.warnings.append(
                f"CDS 方向与启动子相反：{where}决定的转录方向是"
                f"{'负链' if hint_strand == '-' else '正链'}，而按当前臂/同源臂的"
                f"锚定位置，基因落在{'负链' if assembly_strand == '-' else '正链'}"
                f"上，转录产物为反义 RNA。{advice}"
                + ("；把两条臂改为其反向互补序列可翻转装配方向"
                   if custom_plan is not None else ""))
        elif hint_strand and custom_plan is not None:
            # 同源臂模式：明确说「拼对了」，用户不用自己去图上核对
            plan.warnings.append(
                f"CDS 方向与启动子一致（{'负链' if hint_strand == '-' else '正链'}）："
                "按当前两条臂的锚定位置，基因与载体表达方向相同")

    if plan is not None:
        try:
            seq, feats, istart, iend, plan_warnings = apply_plan(
                backbone, _vector_element_dicts(vector) + list(extra_elements or []), plan,
                insert=insert, insert_name=insert_name,
                circular=circular)
        except ValueError:
            warnings.extend(plan_warnings)
            warnings.append("切点跨越载体原点，已按 MCS 区间替换构建体")
        else:
            warnings.extend(plan_warnings)
            _extend_insert_cds_for_site_start(
                seq, feats, istart, iend, plan, enzyme_5, vector,
                has_upstream_flank=has_upstream_flank,
                start_trimmed_nt=start_trimmed_nt,
            )
            return ConstructAssembly(
                sequence=seq, insert_start=istart, insert_end=iend,
                features=feats, warnings=warnings, junction=plan.junction,
                left_cut=plan.left_cut, right_cut=plan.right_cut)

    # plan 被打掉（骨架重切未确认等）：plan_warnings 里的原因说明一并带出，
    # 否则用户只看到「无法按双酶切建模」却不知道为什么
    warnings.extend(plan_warnings)
    return _assemble_by_mcs(backbone, vector, insert, insert_name, warnings)


def _extend_insert_cds_for_site_start(seq: str, feats: List[Dict],
                                      istart: int, iend: int,
                                      plan, enzyme_5: Optional[str],
                                      vector=None,
                                      *,
                                      has_upstream_flank: bool = False,
                                      start_trimmed_nt: int = 0) -> None:
    """CDS 完整性：连接处紧贴基因 5′ 端的载体自带 ATG 就是实际起始密码子
    （restriction 的位点残留 ATG / Gibson 线性化点前 3bp）——把它包进 CDS
    注释。
    """
    if plan is None or has_upstream_flank:
        return
    offset = 0
    if plan.method == "restriction":
        if not enzyme_5:
            return
        from core.construct_assembly import restriction_site
        site = restriction_site(enzyme_5)
        if not site:
            return
        if plan.insert_reverse:
            from core.seq_utils import revcomp as _revcomp
            rc_site = _revcomp(site)
            j = rc_site.rfind("ATG")
            if j < 0:
                return
            cand = len(rc_site) - j
            if cand != 3 and start_trimmed_nt != cand:
                return
            offset = cand
        else:
            i = site.rfind("ATG")
            if i < 0:
                return
            cand = len(site) - i
            if cand != 3 and start_trimmed_nt != cand:
                return
            offset = cand
    elif plan.method == "gibson":
        from core.construct_assembly import gibson_junction_fusion
        if (vector is not None and not plan.insert_reverse
                and gibson_junction_fusion(
                    _vector_element_dicts(vector), plan.left_cut) is not None):
            return
        offset = 3
    else:
        return

    feat = feats[0] if feats and feats[0].get("type") == "CDS" else None
    if feat is None:
        return
    if plan.method == "restriction" and getattr(plan, "seamless", False):
        return  # 无缝连接（位点去除）：CDS 起点就是基因自身起点
    if plan.insert_reverse:
        if iend + offset > len(seq):
            return
        from core.seq_utils import revcomp as _revcomp
        if _revcomp(seq[iend + offset - 3:iend + offset]) != "ATG":
            return
        feat["end"] = iend + offset
    else:
        start = istart - offset
        if start < 1 or seq[start - 1:start + 2] != "ATG":
            return
        feat["start"] = start
    origin = (f"{enzyme_5} 位点" if plan.method == "restriction"
              else "线性化点前的载体碱基")
    feat["description"] = (feat.get("description") or "") + \
        f"；起始密码子来自 {origin}（CDS 已包含）"


def derive_gg_overhangs(vector, enzyme_name: str) -> Tuple[str, str, bool]:
    """从载体真实 Type IIS 切点（优先）或 MCS 推导 Golden Gate 4bp overhang。"""
    if vector is not None and enzyme_name:
        seq = getattr(vector, "sequence", None)
        if isinstance(seq, str) and len(seq) >= 20:
            from core.construct_assembly import extract_gg_site_pair
            pair_info = extract_gg_site_pair(
                seq, enzyme_name,
                window=_mcs_window(vector),
                circular=_vector_is_circular(vector),
            )
            if pair_info is not None:
                return pair_info["oh5"], pair_info["oh3"], True
    if vector and getattr(vector, "mcs", None) and vector.mcs.sites:
        unique = [s for s in vector.mcs.sites if s.is_unique and s.overhang]
        pads = [s.overhang[:4].upper().ljust(4, "A")[:4] for s in unique]
        if len(pads) >= 2:
            for i in range(len(pads)):
                for j in range(len(pads) - 1, i, -1):
                    if not screen_gg_overhang_pair(pads[i], pads[j]):
                        return pads[i], pads[j], True
            return pads[0], pads[-1], True
        if len(pads) == 1:
            return pads[0], _DEFAULT_GG_OVERHANGS[1], False
    return _DEFAULT_GG_OVERHANGS[0], _DEFAULT_GG_OVERHANGS[1], False


def resolve_gibson_insert_pos(request: DesignRequest, vector) -> int:
    """解析 Gibson 同源重组位置（0-based 切点边界，即 cut_fwd）。"""
    seq = getattr(vector, "sequence", "") if vector is not None else ""
    if request.gibson_site and vector:
        if isinstance(seq, str) and len(seq) >= 20:
            from core.construct_assembly import physical_sites
            hits = physical_sites(seq, request.gibson_site, circular=_vector_is_circular(vector))
            if hits:
                lo, hi = _mcs_window(vector) or (0, len(seq))
                pick = next((s for s in hits if lo <= int(s["position"]) <= hi), hits[0])
                return int(pick["cut_fwd"])
        cuts = getattr(vector, "unique_site_cuts", None) or {}
        hit = cuts.get(request.gibson_site) or []
        if len(hit) == 1:
            return max(0, int(hit[0]))
        if getattr(vector, "mcs", None) and vector.mcs.sites:
            for site in vector.mcs.sites:
                if site.enzyme_name == request.gibson_site and site.cut_position_5:
                    return max(0, int(site.cut_position_5) - 1)
    if vector and getattr(vector, "mcs", None) and vector.mcs.start:
        return max(0, int(vector.mcs.start) - 1)
    seq_len = len(seq or "")
    return seq_len // 2 if seq_len >= 2 else 100
