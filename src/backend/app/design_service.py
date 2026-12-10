"""统一设计服务：单任务与批量共用同一流水线。

子职责模块（KNOWN_ISSUES #7 按职责拆分）：
- app.design_restriction：酶切末端解析、MCS 预览与构建体装配
- app.design_fusion：正负链融合读码框、侧翼接头与冗余起始密码子消解
- app.design_primers_flow：引物/全基因合成分子构造与组装可行性自检
本模块保留顶层流水线编排（process_sequence / run_design / generate_genbank_from_result）
及既有公开/单测重导出符号。
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from app.cache import cache
from app.config import settings  # 测试经 design_service.settings 打补丁（patch 面）
from app.design_fusion import (  # noqa: F401
    _apply_flanks,
    _fusion_frame_warnings,
    _resolve_custom_arms_start_codon,
    _resolve_gibson_start_codon,
    _resolve_redundant_start_codon,
)
from app.design_primers_flow import (  # noqa: F401
    _annotate_synthesis_oligo_ends,
    _assembly_feasibility_warnings,
    _construct_segment_molecule,
    _direction_summary,
    _golden_gate_junction_warning,
    _golden_gate_site_warning,
    _oligo_hits_construct,
    _primer_to_info,
    _restriction_construct_molecule,
    _synthesis_molecule,
    design_primers_for_method,
)
from app.design_restriction import (  # noqa: F401
    _DEFAULT_GG_OVERHANGS,
    ConstructAssembly,
    RestrictionEnds,
    _assemble_by_mcs,
    _auto_annotate,
    _cassette_elements,
    _circular_backbone_window,
    _extend_insert_cds_for_site_start,
    _mcs_window,
    _overlaps_any,
    _vector_element_dicts,
    _vector_is_circular,
    assemble_construct,
    build_restriction_preview,
    derive_gg_overhangs,
    ensure_vector_backbone,
    resolve_gibson_insert_pos,
    resolve_restriction_ends,
)
from app.schemas import (
    MAP_MAX_LENGTH,
    CloningMethod,
    DesignRequest,
    DesignResult,
    DesignStatus,
    PrimerInfo,
    SequenceType,
)
from app.vector_library_cache import (  # noqa: F401
    get_vector_library,
    invalidate_vector_library_cache,
)
from core.genbank_format import (
    format_feature_line,
    format_locus_line,
    format_qualifier,
    render_origin_block,
)
from core.primer_base import screen_gg_overhang_pair

logger = logging.getLogger(__name__)


def process_sequence(
    sequence: str,
    sequence_type: SequenceType,
    optimize_codons: bool,
    target_species: str,
    gc_min: float,
    gc_max: float,
    exclude_enzymes: Optional[List[str]] = None,
    codon_strategy: str = "max_cai",
    codon_profile: str = "genomic",
) -> Tuple[str, Optional[float], Optional[float], List[str]]:
    """处理输入序列 → DNA；返回 (dna, cai, gc, warnings)。

    exclude_enzymes: 需要从优化序列中排除的限制酶名称。**只对「氨基酸输入且
    启用密码子优化」生效**：DNA 输入、未启用密码子优化的反翻译都原样返回，
    不校验、不告警、也不做避让。该列表同样从不作用于载体骨架或组装过程
    （载体序列只参与组装，排除位点只在插入片段的反翻译/优化里使用）。
    """
    from core.codon_optimizer import CodonOptimizer
    from core.sequence_analysis import RESTRICTION_ENZYMES

    # 字符归一（全角/异体星号/各类空白）：粘贴来的序列常带全角＊、全角空格、
    # NBSP 与零宽字符，散在各处 .replace(" ", "") 处理不干净
    from core.seq_input import normalize_dna_text, normalize_sequence_text

    seq = (normalize_dna_text(sequence) if sequence_type == SequenceType.DNA
           else normalize_sequence_text(sequence))
    warnings: List[str] = []
    # 排除位点只能靠同义密码子实现：只有「氨基酸输入 + 启用密码子优化」这条
    # 路径能真正做到。DNA 输入无法沉默突变，未优化路径只是反翻译，都不该让
    # 用户以为排除已生效——因此直接忽略该参数，连未知酶/位点告警也不产生。
    applies_exclusion = sequence_type == SequenceType.AMINO_ACID and optimize_codons
    exclude_enzymes = (
        [e for e in (exclude_enzymes or []) if e] if applies_exclusion else []
    )

    # 酶名合法性检查，取识别序列作为避让 motif（仅适用时）。
    # 酶名先归一到规范拼写（ndei → NdeI）：Excel 排除酶列常是小写
    from core.enzyme_sites import canonical_enzyme_name, get_enzyme

    motifs: List[str] = []
    unknown: List[str] = []
    for enzyme in exclude_enzymes:
        canonical = canonical_enzyme_name(enzyme)
        spec = get_enzyme(canonical)
        entry = RESTRICTION_ENZYMES.get(canonical)
        site_str = (spec["site"] if spec and spec.get("site") else (entry[0] if entry else None))
        if site_str:
            motifs.append(site_str.upper())
        else:
            unknown.append(enzyme)
    if unknown:
        warnings.append(f"忽略未知限制酶: {', '.join(unknown)}")

    if sequence_type == SequenceType.DNA:
        # DNA 输入不做任何排除：序列已是指定碱基，沉默突变不可能，排除参数
        # 在这里没有可执行的语义（不是「尝试后失败」，而是根本不适用）。
        return seq, None, None, warnings

    # 终审 A-05：未知物种在此显式失败（设计结果 FAILED + 错误明细），
    # 不再静默回退大肠杆菌表——此前 pichia/insect/bacillus/martian 全部
    # 静默返回 COMPLETED。CodonOptimizer 构造抛 ValueError。
    optimizer = CodonOptimizer(species=target_species, profile=codon_profile)
    if optimize_codons:
        # 密码子优化结果缓存（24h TTL）：同 (序列, 物种, 策略, 表模式, GC 区间, 排除酶) 直接复用
        cache_key_enzymes = sorted(exclude_enzymes)
        try:
            cached_opt = cache.get_codon_optimization(
                sequence=seq,
                species=target_species,
                gc_min=gc_min,
                gc_max=gc_max,
                exclude_enzymes=cache_key_enzymes,
                codon_strategy=codon_strategy,
                codon_profile=codon_profile,
            )
        except Exception:
            cached_opt = None
        if cached_opt is not None:
            return (
                cached_opt["dna_sequence"],
                cached_opt["cai"],
                cached_opt["gc_content"],
                list(cached_opt["warnings"]),
            )

        result = optimizer.optimize(
            seq,
            gc_target=(gc_min / 100, gc_max / 100),
            avoid_motifs=motifs,
            strategy=codon_strategy,
        )
        # 终审 D-04：未知限制酶、经优化仍无法排除的位点这两条局部告警
        # 此前被整体丢弃（exclude_enzymes=["NotAnEnzyme"] 返回 warnings=[]，
        # 用户以为序列干净直接下单合成），必须合并进返回值
        warnings.extend(result.warnings)
        if motifs:
            from core.seq_utils import revcomp as _motif_rc
            kept = [m for m in motifs if m in result.dna_sequence or _motif_rc(m) in result.dna_sequence]
            if kept:
                warnings.append(
                    f"警告：经密码子优化仍无法完全排除的位点: {', '.join(kept)}"
                )
        try:
            cache.cache_codon_optimization(
                sequence=seq,
                species=target_species,
                gc_min=gc_min,
                gc_max=gc_max,
                exclude_enzymes=cache_key_enzymes,
                codon_strategy=codon_strategy,
                codon_profile=codon_profile,
                result={
                    "dna_sequence": result.dna_sequence,
                    "cai": result.cai,
                    "gc_content": result.gc_content * 100,
                    # 缓存键含 exclude_enzymes，告警与该输入绑定，可整体缓存
                    "warnings": list(warnings),
                },
            )
        except Exception:
            pass
        return result.dna_sequence, result.cai, result.gc_content * 100, list(warnings)

    # 不优化：按物种频率忠实反翻译（最高频密码子，不做 GC 迭代）。
    # 排除位点参数在上方已按 apply 条件清空，这里不再有任何避让分支。
    dna = optimizer.back_translate(seq)
    warnings.append("未启用密码子优化，使用物种最优密码子反翻译")
    cai = optimizer._calculate_cai(dna, seq)
    gc = optimizer._calculate_gc_content(dna) * 100
    return dna, cai, gc, warnings


def run_design(
    design_id: str,
    request: DesignRequest,
    *,
    store_result: bool = True,
) -> DesignResult:
    """执行完整设计流水线，返回 DesignResult。"""
    from core.clone_strategy import CloningMethod as CM
    from core.clone_strategy import generate_cloning_strategy
    from core.sequence_validator import SequenceValidator

    result = DesignResult(
        design_id=design_id,
        status=DesignStatus.RUNNING,
        input_sequence=request.sequence,
        vector_id=request.vector_id,
        cloning_method=request.cloning_method,
        insert_source=request.insert_source,
        exclude_enzymes=list(request.exclude_enzymes) if request.exclude_enzymes else None,
        created_at=datetime.now(),
    )

    try:
        # 1. 序列处理（氨基酸且开启密码子优化时，自动把本次限制性/Golden Gate 克隆酶并入避让列表）
        effective_exclude = list(request.exclude_enzymes or [])
        if request.sequence_type == SequenceType.AMINO_ACID and request.optimize_codons:
            auto_avoid: List[str] = []
            if request.cloning_method == CloningMethod.RESTRICTION:
                auto_avoid.extend(e for e in (request.enzyme_5, request.enzyme_3, request.enzyme) if e)
            elif request.cloning_method == CloningMethod.GOLDEN_GATE and request.enzyme:
                auto_avoid.append(request.enzyme)
            seen_ex = {e.lower() for e in effective_exclude if e}
            for enz in auto_avoid:
                if enz.lower() not in seen_ex:
                    effective_exclude.append(enz)
                    seen_ex.add(enz.lower())
        optimized_dna, cai, gc, seq_warnings = process_sequence(
            request.sequence,
            request.sequence_type,
            request.optimize_codons,
            request.target_species,
            request.gc_min,
            request.gc_max,
            exclude_enzymes=effective_exclude or None,
            codon_strategy=request.codon_strategy,
            codon_profile=request.codon_profile,
        )
        result.optimized_sequence = optimized_dna
        result.cai = cai
        result.gc_content = gc
        if cai is not None and optimized_dna:
            from core.codon_optimizer import CodonOptimizer, RAMP_CODONS
            from core.codon_pairs import calculate_cpb, load_codon_pair_scores
            from core.rna_fold import evaluate_mrna_folding
            from core.trna_adaptiveness import (
                build_host_adaptiveness_map,
                calculate_harmony_index,
                calculate_tai,
                load_trna_weights,
            )

            result.codon_strategy = request.codon_strategy
            result.codon_profile = request.codon_profile
            _cpb = calculate_cpb(optimized_dna, load_codon_pair_scores(request.target_species))
            result.cpb = round(_cpb, 4) if _cpb is not None else None

            _tai_abs, _tai_rel = load_trna_weights(request.target_species)
            _tai = calculate_tai(optimized_dna, _tai_abs)
            result.tai = round(_tai, 4) if _tai is not None else None

            try:
                _opt_meta = CodonOptimizer(species=request.target_species, profile=request.codon_profile)
                _host_adapt = build_host_adaptiveness_map(_opt_meta.codon_freq, _tai_rel)
                result.harmony_index = calculate_harmony_index(
                    optimized_dna, _host_adapt, ramp_codons=RAMP_CODONS
                )
            except Exception:
                result.harmony_index = None

            _fold = evaluate_mrna_folding(optimized_dna)
            if _fold is not None:
                result.mfe_5prime = _fold.mfe_5prime
                result.mfe = _fold.mfe_full
                result.mfe_backend = _fold.backend
        result.warnings.extend(seq_warnings)

        # 2. 对纯基因编码区先做 ORF/三联体密码子合法性校验（非 3 倍数固定接头如 5bp Kozak
        # 已在 Schema 层完成 ACGT 纯碱基校验，不把非编码接头混入三联体密码子检查）
        validator = SequenceValidator()
        val = validator.validate(optimized_dna, sequence_type="dna")
        result.validation_passed = val.is_valid
        result.errors.extend(val.errors)
        result.warnings.extend(val.warnings)
        if not val.is_valid:
            result.status = DesignStatus.FAILED
            result.completed_at = datetime.now()
            return result

        # 2b. 固定 DNA 接头（5′ 前置 / 3′ 尾随，如 Kozak）：既定序列不参与
        # 优化与 ORF 倍数校验，在组装前拼进克隆工作序列；optimized_sequence 保持纯 CDS
        optimized_dna = _apply_flanks(request, optimized_dna, result.warnings)

        # 3. 载体
        # 一次性载体（设计页本地上传/在线导入）优先：它不属于载体库，
        # 序列与元件都在请求里，不落盘、也不依赖管理员导入权限
        inline = getattr(request, "vector", None)
        if inline is not None:
            from app.adhoc_vector import vector_from_inline

            vector, vec_meta = vector_from_inline(inline, max_length=MAP_MAX_LENGTH)
            result.vector_id = vector.id
            result.warnings.extend(vec_meta["warnings"])
        else:
            vector = get_vector_library().get_vector(request.vector_id)
        result.topology = ("circular" if _vector_is_circular(vector) else "linear") if vector else "linear"

        # 组装与方案文本共用的方法参数：切点/overhang 先算一次
        # （vector 为 None 时 derive_gg_overhangs 返回默认值）
        gibson_pos: Optional[int] = None
        gibson_arms_plan = None
        gg_oh5: Optional[str] = None
        gg_oh3: Optional[str] = None
        gg_derived = False
        # Gibson 双酶切线性化（主流实践）：载体用两把酶切开、区间被切走，
        # 组装几何与 restriction 完全一致——方向判定、位点残留起始密码子、
        # CDS 完整性逻辑全套复用；区别仅在引物（同源臂）与方案文本。
        # 位点不全时回退单位点线性化（旧模型）并明确告警
        gibson_single = False
        gibson_arms_mode = False
        gibson_same_enzyme = False
        if request.cloning_method == CloningMethod.GIBSON:
            if getattr(request, "gibson_linearization", "double_digest") == "custom_arms":
                # 自定义同源臂：臂序列即定位（plan 在 else 分支拿到 backbone
                # 后计算），不走酶切位点
                gibson_arms_mode = True
            elif getattr(request, "gibson_linearization", "double_digest") == "single_site":
                gibson_single = True
                gibson_pos = resolve_gibson_insert_pos(request, vector)
            elif ((request.enzyme_5 or request.enzyme)
                  and (request.enzyme_3 or request.enzyme)
                  and (request.enzyme_5 or request.enzyme)
                  != (request.enzyme_3 or request.enzyme)):
                gibson_single = False
            else:
                gibson_single = True
                gibson_same_enzyme = bool(
                    (request.enzyme_5 or request.enzyme)
                    and (request.enzyme_5 or request.enzyme)
                    == (request.enzyme_3 or request.enzyme))
                gibson_pos = resolve_gibson_insert_pos(request, vector)
                result.warnings.append(
                    "Gibson 双酶切线性化需要两个不同的酶切位点："
                    + (f"两把酶相同（{request.enzyme_5 or request.enzyme}）。"
                       if gibson_same_enzyme else "未提供完整位点，")
                    + "已按单位点线性化处理")
        elif request.cloning_method == CloningMethod.GOLDEN_GATE:
            gg_oh5, gg_oh3, gg_derived = derive_gg_overhangs(vector, request.enzyme)

        backbone = "N" * 5000
        resolved_ends: Optional[RestrictionEnds] = None
        if not vector:
            result.warnings.append(f"未找到载体 {request.vector_id}，使用空骨架回退")
            result.vector_name = request.vector_id
            assembly = ConstructAssembly(
                sequence=optimized_dna,
                insert_start=1,
                insert_end=len(optimized_dna),
                features=[
                    {
                        "name": request.sequence_name or "Insert",
                        "type": "CDS",
                        "start": 1,
                        "end": len(optimized_dna),
                        "strand": "+",
                        "description": "Insert only (no vector)",
                    }
                ],
            )
        else:
            result.vector_name = vector.name
            backbone = ensure_vector_backbone(vector)
            # 成品质粒名：默认为序列名；开启前缀后为「载体名-序列名」。
            # GenBank LOCUS 与下载文件名都以它为准
            _base_name = request.sequence_name or "insert"
            if request.vector_name_prefix and result.vector_name:
                result.plasmid_name = f"{result.vector_name}-{_base_name}"
            else:
                result.plasmid_name = _base_name

            # 自定义同源臂：由臂序列反推线性化边界（定位失败/歧义直接抛
            # ValueError，设计以失败态给出原因，不做静默回退）
            if gibson_arms_mode:
                from core.construct_assembly import plan_custom_arms
                # 顺序/链向无关：栏位贴反自动对调、装配链向按启动子自动判定
                gibson_arms_plan = plan_custom_arms(
                    backbone, request.homology_arm_5, request.homology_arm_3,
                    circular=str(getattr(vector, "topology", "circular")
                                 or "circular").lower() != "linear",
                    direction=getattr(request, "insert_direction", "auto"),
                    elements=_vector_element_dicts(vector))
                # 拼接顺序的「判断」写成结果层说明：两臂锚定在哪、替换了
                # 哪段、基因按哪条链装配（定位失败/歧义在上方已直接抛错）
                result.warnings.append(
                    "拼接定位："
                    + gibson_arms_plan.junction
                    + "；两臂在载体上均唯一精确匹配")
                if getattr(request, "design_backbone_primers", False) and not _vector_is_circular(vector):
                    result.warnings.append(
                        "提示：线性载体不支持单对反向 PCR 载体线性化引物，已仅生成插入片段引物"
                    )
            elif gibson_same_enzyme:
                # 同酶双填回退的单点线性化：优先落在这把酶自己的切点上
                # （MCS 窗口内优先），与用户填这把酶的意图一致，而不是
                # 笼统落到 MCS 起点
                from core.construct_assembly import physical_sites
                _enz = request.enzyme_5 or request.enzyme
                _hits = physical_sites(backbone, _enz,
                                       circular=_vector_is_circular(vector))
                if _hits:
                    _lo, _hi = _mcs_window(vector) or (0, len(backbone))
                    _pick = next(
                        (s for s in _hits if _lo <= int(s["position"]) <= _hi),
                        _hits[0])
                    gibson_pos = int(_pick["cut_fwd"])

            _rp = getattr(request, "cut_pair", None)
            _pair = (
                tuple(_rp)
                if _rp and (
                    request.cloning_method == CloningMethod.RESTRICTION
                    or (request.cloning_method == CloningMethod.GIBSON
                        and not gibson_single and not gibson_arms_mode)
                )
                else None
            )

            if (request.cloning_method == CloningMethod.RESTRICTION
                    or (request.cloning_method == CloningMethod.GIBSON
                        and not gibson_single and not gibson_arms_mode)):
                # 方向由载体表达盒决定：两把酶填成什么顺序都不影响结果，
                # 只有用户显式选「正向/反向」时才覆盖（反义构建）
                resolved_ends = resolve_restriction_ends(
                    vector, backbone,
                    request.enzyme_5 or request.enzyme,
                    request.enzyme_3 or request.enzyme,
                    direction=getattr(request, "insert_direction", "auto"),
                    circular=str(getattr(vector, "topology", "circular")
                                 or "circular").lower() != "linear",
                    window=_mcs_window(vector),
                    join="gibson" if request.cloning_method == CloningMethod.GIBSON
                    else "sticky",
                    cut_pair=_pair,
                )
                result.warnings.extend(resolved_ends.warnings)
                if (resolved_ends.strand and resolved_ends.source
                        in ("annotation", "auto_detected")):
                    result.warnings.append(_direction_summary(resolved_ends))

            start_trimmed_nt = 0
            has_up_flank = bool(getattr(request, "upstream_flank", None))
            if request.cloning_method in (CloningMethod.RESTRICTION,
                                          CloningMethod.GIBSON) and not has_up_flank:
                pre_len = len(optimized_dna)
                result.cloned_sequence, start_codon_warnings = _resolve_redundant_start_codon(
                    request, vector, backbone, optimized_dna, resolved_ends,
                    gibson_single_site=gibson_single,
                    gibson_arms_plan=gibson_arms_plan,
                    gibson_insert_pos=gibson_pos,
                    cut_pair=_pair)
                start_trimmed_nt = max(0, pre_len - len(result.cloned_sequence))
                optimized_dna = result.cloned_sequence
                result.warnings.extend(start_codon_warnings)
                result.start_codon_removed = any(
                    w.startswith("已自动去除") for w in start_codon_warnings)
            else:
                result.cloned_sequence = optimized_dna
            assembly = assemble_construct(
                vector, optimized_dna, request.sequence_name or "insert",
                method=("restriction" if (request.cloning_method
                                          == CloningMethod.RESTRICTION
                                          or (request.cloning_method
                                              == CloningMethod.GIBSON
                                              and not gibson_single
                                              and not gibson_arms_mode))
                        else request.cloning_method.value),
                insert_pos=gibson_pos,
                enzyme=request.enzyme,
                enzyme_5=(resolved_ends.enzyme_5 if resolved_ends
                          else request.enzyme_5 or request.enzyme),
                enzyme_3=(resolved_ends.enzyme_3 if resolved_ends
                          else request.enzyme_3 or request.enzyme),
                overhang_5=gg_oh5,
                overhang_3=gg_oh3,
                check_cassette=not (resolved_ends and resolved_ends.source == "user"),
                extra_elements=resolved_ends.detected if resolved_ends else None,
                join=("gibson" if request.cloning_method == CloningMethod.GIBSON
                      else "sticky"),
                keep_sites=(True if request.cloning_method == CloningMethod.RESTRICTION
                            else getattr(request, "keep_restriction_sites", True)),
                custom_plan=gibson_arms_plan,
                allow_backbone_cuts=getattr(request, "allow_backbone_cuts", False),
                cut_pair=_pair,
                has_upstream_flank=has_up_flank,
                start_trimmed_nt=start_trimmed_nt,
            )
            result.warnings.extend(assembly.warnings)
            # C 端融合标签终止密码子遮蔽检查（如 pET-28a XhoI 紧邻下游 6xHis）
            if optimized_dna[-3:].upper() in ("TAA", "TAG", "TGA") and assembly.features:
                ins_cds = next((f for f in assembly.features if str(f.get("type") or "").upper() == "CDS"
                                and f.get("start") and f.get("end")), None)
                if ins_cds is not None:
                    ins_strand = str(ins_cds.get("strand") or "+")
                    for f in assembly.features:
                        if f is ins_cds or str(f.get("type") or "").lower() != "tag":
                            continue
                        if str(f.get("strand") or "+") != ins_strand:
                            continue
                        gap_3 = (int(f["start"]) - int(ins_cds["end"]) - 1) if ins_strand == "+" else (int(ins_cds["start"]) - int(f["end"]) - 1)
                        if 0 <= gap_3 <= 36:
                            result.warnings.append(
                                f"提示：插入序列 3′ 端带有终止密码子（{optimized_dna[-3:].upper()}），"
                                f"将提前终止翻译并阻断下游紧邻的 C 端标签 {f.get('name') or 'tag'}；"
                                "如需表达 C 端融合标签，请去掉输入序列末尾的终止符（*）"
                            )
                            break


        if request.cloning_method == CloningMethod.GOLDEN_GATE:
            warning = _golden_gate_site_warning(optimized_dna, request.enzyme)
            if warning:
                result.warnings.append(warning)
        elif request.cloning_method == CloningMethod.RESTRICTION:
            # 仅经典限制性克隆需要酶切插入片段 PCR 产物（Gibson 双酶切仅切空载体）
            from core.enzyme_sites import canonical_enzyme_name, get_enzyme
            from core.sequence_analysis import RESTRICTION_ENZYMES
            from core.seq_utils import revcomp as _seq_revcomp
            for enz in dict.fromkeys(
                e for e in (
                    (resolved_ends.enzyme_5 if resolved_ends else None) or request.enzyme_5 or request.enzyme,
                    (resolved_ends.enzyme_3 if resolved_ends else None) or request.enzyme_3 or request.enzyme,
                ) if e
            ):
                spec_e = get_enzyme(canonical_enzyme_name(enz))
                site = (spec_e["site"] if spec_e and spec_e.get("site")
                        else (RESTRICTION_ENZYMES.get(canonical_enzyme_name(enz)) or (None,))[0])
                if site and (site in optimized_dna
                             or _seq_revcomp(site) in optimized_dna):
                    result.warnings.append(
                        f"警告：插入序列内部含 {enz} 识别位点 {site}，"
                        f"酶切会切断插入片段，请改用其他酶或先做定点突变去除"
                    )

        result.final_length = len(assembly.sequence)
        result.construct_sequence = assembly.sequence
        result.construct_features = assembly.features
        result.insert_start = assembly.insert_start
        result.insert_end = assembly.insert_end
        # 实际使用的克隆酶（解析后的规范拼写）：图谱强制显示并高亮这些
        # 标签——多切点克隆酶的标签曾按拥挤规则被藏掉，用户选的位点反而
        # 不显示，巧合的单切点酶看起来像克隆位点
        if resolved_ends and resolved_ends.enzyme_5:
            result.cloning_enzymes = [e for e in (resolved_ends.enzyme_5,
                                                  resolved_ends.enzyme_3) if e]
        elif request.cloning_method == CloningMethod.GOLDEN_GATE and request.enzyme:
            result.cloning_enzymes = [request.enzyme]
        elif (request.cloning_method == CloningMethod.GIBSON
              and getattr(request, "gibson_linearization", "double_digest")
              == "single_site" and getattr(request, "gibson_site", None)):
            result.cloning_enzymes = [request.gibson_site]

        # 4. 引物
        gibson_double_plan = None
        if (request.cloning_method == CloningMethod.GIBSON and not gibson_single
                and not gibson_arms_mode):
            # 与 assemble_construct 用同一套参数重算（解析后的酶指派 +
            # 相同 window/join/keep_sites），保证引物/方案文本与构建体
            # 的切点、取向完全一致——用原始酶重算会在显式方向覆盖下
            # 与实际组装各说各话；若组装已回退 MCS 区间替换，则同步锚定
            # MCS 左右边界（避免反向引物同源臂落进已被切除的 MCS 废片段）
            from core.construct_assembly import (
                AssemblyPlan as _AssemblyPlan,
                plan_restriction as _plan_restriction,
            )
            if getattr(assembly, "plan_used", True):
                gibson_double_plan = _plan_restriction(
                    backbone,
                    (resolved_ends.enzyme_5 if resolved_ends else "")
                    or (request.enzyme_5 or request.enzyme),
                    (resolved_ends.enzyme_3 if resolved_ends else "")
                    or (request.enzyme_3 or request.enzyme),
                    window=_mcs_window(vector),
                    circular=_vector_is_circular(vector),
                    warnings=[], join="gibson",
                    keep_sites=getattr(request, "keep_restriction_sites", True),
                    cut_pair=_pair)
            if (gibson_double_plan is None
                    and getattr(assembly, "left_cut", None) is not None
                    and getattr(assembly, "right_cut", None) is not None):
                gibson_double_plan = _AssemblyPlan(
                    method="gibson",
                    left_cut=int(assembly.left_cut),
                    right_cut=int(assembly.right_cut),
                    head="",
                    tail="",
                    junction=f"MCS 区间替换 ({int(assembly.left_cut) + 1}..{int(assembly.right_cut)})",
                    insert_reverse=False,
                    removed_bp=max(0, int(assembly.right_cut) - int(assembly.left_cut)),
                    seamless=True,
                )
        result.primers = design_primers_for_method(
            request, optimized_dna, vector, backbone, assembly=assembly,
            enzyme_5=resolved_ends.enzyme_5 if resolved_ends else None,
            enzyme_3=resolved_ends.enzyme_3 if resolved_ends else None,
            gibson_double_digest=(request.cloning_method == CloningMethod.GIBSON
                                  and not gibson_single and not gibson_arms_mode),
            gibson_plan=gibson_double_plan,
            gibson_insert_pos=gibson_pos,
            gibson_arms_plan=gibson_arms_plan,
        )

        # 4.0 组装可行性自检（限制性 / Gibson 双酶切线性化）：回退、粘端
        # 方向性、位点复原、引物位点一致性——发现「按引物做不出这条构建体」
        # 的情形就显式告警，不留到用户实验失败
        if vector and (request.cloning_method == CloningMethod.RESTRICTION
                       or (request.cloning_method == CloningMethod.GIBSON
                           and not gibson_single and not gibson_arms_mode)):
            result.warnings.extend(_assembly_feasibility_warnings(
                request, assembly, resolved_ends, result.primers))

        # 4.0 Golden Gate：按完整扩增子数位点，引物尾与插入片段拼接处新生的位点也会多切
        if request.cloning_method == CloningMethod.GOLDEN_GATE and result.primers:
            gg_warning = _golden_gate_junction_warning(result.primers, optimized_dna,
                                                       request.enzyme)
            if gg_warning:
                result.warnings.append(gg_warning)

        # 4.0 Gibson：骨架含 N 占位时同源臂不可信，明确告警
        if request.cloning_method == CloningMethod.GIBSON and "N" in backbone:
            result.warnings.append(
                "警告：载体骨架序列不完整（含 N 占位碱基），Gibson 同源臂基于占位序列生成，"
                "不可直接合成；请先提供完整载体序列"
            )

        # 4.1 全基因合成：交叉杂交审查（DNAWorks 式 3' 端匹配检查）
        if request.insert_source == "gene_synthesis" and result.primers:
            from core.primer_designer import PrimerDesigner
            syn_only = [p for p in result.primers if p.target_start is not None]
            xh = PrimerDesigner().cross_hybridization_count(syn_only) if syn_only else 0
            if xh:
                result.warnings.append(
                    f"警告：检测到 {xh} 处寡核苷酸间潜在交叉杂交（3' 端 12mer 匹配），"
                    "建议调整 oligo 长度范围后重新设计"
                )

        # 4.1 全基因合成：克隆末端已合进 oligo（限制性/Gibson/Golden Gate）——说明
        # 合成产物可直接组装，省掉扩增加末端一轮；并写明两端的成分与去向，
        # 避免用户拿 oligo 去图谱搜索时对不上就以为序列是乱加的
        if (request.insert_source == "gene_synthesis"
                and request.cloning_method in (CloningMethod.RESTRICTION,
                                               CloningMethod.GIBSON,
                                               CloningMethod.GOLDEN_GATE)):
            # 末端是否取自构建体：直接看每条合成 oligo 能否**全序列**命中
            # 构建体（顶链或反向互补，环状允许跨原点环绕）——取到了就是
            # 「构建体现成段落」模式，有保护碱基/外侧酶切盒的需剥除切去段后才命中
            from core.seq_utils import revcomp as _cons_rc
            cons_up = (result.construct_sequence or "").upper()
            cons_rc = _cons_rc(cons_up) if cons_up else ""
            syn_oligos = [p for p in result.primers
                          if p.target_start is not None]
            flanked = bool(cons_up and syn_oligos) and all(
                _oligo_hits_construct(p.full_sequence.upper(), cons_up, cons_rc)
                for p in syn_oligos)
            ends_tail = ""
            if request.cloning_method == CloningMethod.RESTRICTION:
                ends_tail = ("限制性克隆合成分子两端各 6nt 直接取自载体连接点"
                             "外侧序列，oligo 每个碱基都可在构建体图谱上核对"
                             if flanked else
                             "限制性克隆首尾 oligo 两端的保护碱基只保障酶切效率，"
                             "酶切后随小片段去除，不在构建体图谱中")
            elif request.cloning_method == CloningMethod.GOLDEN_GATE:
                ends_tail = ("Golden Gate 首尾 oligo 两端的外侧 Type IIS 酶切盒"
                             "在边切边连反应中随小片段去除（不在构建体图谱中），"
                             "仅 4nt 粘端进入构建体")
            result.warnings.append(
                "全基因合成的 oligo 已包含克隆末端（同源臂/酶切位点+载体侧翼"
                "或保护碱基）：重叠延伸拼出全长分子后即可直接 Gibson 组装或"
                "酶切连接，无需再用引物扩增补末端。"
                + (ends_tail + "；" if ends_tail else "")
                + "负链插入时 oligo 与图谱序列互为反向互补")

            # 4.1b oligo↔构建体一致性自检：每条合成 oligo 都必须能在构建体
            # 序列（顶链或其反向互补）上定位；限制性保护碱基或 Golden Gate 外侧
            # Type IIS 酶切盒在酶切后去除，折算时允许剥掉两端被切走长度再比对。
            # 定位失败说明合成产物拼出的分子与构建体不是同一个东西，必须显式报警
            if result.construct_sequence and getattr(assembly, "plan_used", True):
                from core.seq_utils import revcomp as _cons_rc
                cons_up = result.construct_sequence.upper()
                cons_rc = _cons_rc(cons_up)
                trim_n = 6
                if request.cloning_method == CloningMethod.GOLDEN_GATE:
                    from core.enzyme_sites import golden_gate_geometry

                    _ggeo = golden_gate_geometry(request.enzyme or "BsaI")
                    trim_n = (2 + len(_ggeo["site"]) + int(_ggeo["spacer"])) if _ggeo else 9
                unlocated: List[str] = []
                for info in result.primers:
                    if info.target_start is None:
                        continue
                    s = info.full_sequence.upper()
                    cands = [s]
                    if len(s) > 2 * trim_n:  # 端部 oligo 剥切去末端后再比对
                        cands += [s[trim_n:], s[:-trim_n], s[trim_n:-trim_n]]
                    if not any(_oligo_hits_construct(c, cons_up, cons_rc)
                               for c in cands):
                        unlocated.append(info.name)
                if unlocated:
                    shown = "、".join(unlocated[:5]) + ("等" if len(unlocated) > 5 else "")
                    result.warnings.append(
                        f"警告：合成 oligo {shown} 无法在构建体序列上定位"
                        "（已按酶切去除两端保护碱基折算）——合成产物与构建体"
                        "不一致，请核对设计")

        # 5. 克隆方案
        method_map = {
            CloningMethod.GIBSON: CM.GIBSON,
            CloningMethod.GOLDEN_GATE: CM.GOLDEN_GATE,
            CloningMethod.RESTRICTION: CM.RESTRICTION,
            CloningMethod.GENE_SYNTHESIS: CM.GENE_SYNTHESIS,
        }
        strategy_kwargs: Dict = {
            "insert_source": request.insert_source,
            "oligo_length": request.oligo_length,
            "overlap_length": request.overlap_length,
        }
        if request.cloning_method == CloningMethod.GIBSON:
            strategy_kwargs.update({
                # 与组装用的线性化点一致（此前会重复算一次，两边可能不一致）
                "insert_position": gibson_pos if gibson_pos is not None else 0,
                "homology_arm": request.homology_arm,
            })
            if not gibson_single and not gibson_arms_mode:
                strategy_kwargs.update(
                    enzyme_5=(resolved_ends.enzyme_5 if resolved_ends else "")
                    or request.enzyme_5 or request.enzyme or "",
                    enzyme_3=(resolved_ends.enzyme_3 if resolved_ends else "")
                    or request.enzyme_3 or request.enzyme or "",
                    insert_position=(gibson_double_plan.left_cut
                                     if gibson_double_plan else 0),
                )
        elif request.cloning_method == CloningMethod.GOLDEN_GATE:
            overhang_5 = gg_oh5 if gg_oh5 is not None else "AATG"
            overhang_3 = gg_oh3 if gg_oh3 is not None else "GCTT"
            if not gg_derived:
                result.warnings.append(
                    "警告：无法从载体 MCS 推导 Golden Gate overhang，"
                    f"已回退默认值 {overhang_5}/{overhang_3}，请自行确认 overhang 与阅读框及载体衔接"
                )
            gg_issues = screen_gg_overhang_pair(overhang_5, overhang_3)
            if gg_issues:
                result.warnings.append(
                    f"警告：Golden Gate overhang {overhang_5}/{overhang_3} 未通过"
                    "连接保真度筛查（" + "；".join(gg_issues) + "），"
                    "该载体推不出更好的组合，已按此继续；建议改用自定义 overhang 或换载体"
                )
            strategy_kwargs.update({
                "enzyme": request.enzyme,
                "overhang_5": overhang_5,
                "overhang_3": overhang_3,
            })
        elif request.cloning_method == CloningMethod.RESTRICTION:
            # 终审 A-09：传入载体元件（elements，1-indexed），切点破坏必需
            # 元件时出告警；转成 find_enzyme_sites 消费的 {name,type,start,end} 形
            strategy_kwargs.update({
                "enzyme_5": (resolved_ends.enzyme_5 if resolved_ends and resolved_ends.enzyme_5
                             else request.enzyme_5 or request.enzyme),
                "enzyme_3": (resolved_ends.enzyme_3 if resolved_ends and resolved_ends.enzyme_3
                             else request.enzyme_3 or request.enzyme),
                "circular": _vector_is_circular(vector) if vector else True,
                "vector_features": (
                    [{"name": el.name, "type": el.element_type.value,
                      "start": el.start, "end": el.end}
                     for el in vector.elements] if vector else None
                ),
            })
        elif request.cloning_method == CloningMethod.GENE_SYNTHESIS:
            strategy_kwargs = {
                "oligo_length": request.oligo_length,
                "overlap_length": request.overlap_length,
            }

        strategy = generate_cloning_strategy(
            method=method_map[request.cloning_method],
            insert_seq=optimized_dna,
            insert_name=request.sequence_name,
            vector_seq=backbone if vector else "",
            vector_name=result.vector_name or request.vector_id,
            **strategy_kwargs,
        )
        # 方案里的产物长度按**实际组装结果**校正：各策略自己估的 MCS 区间可能与
        # 真实切点不一致（Gibson 不切除、双酶切切走切点之间），协议文本与图谱
        # 必须同口径
        if vector and assembly.sequence:
            strategy.expected_product_size = len(assembly.sequence)
        result.clone_protocol = strategy.to_protocol(language=request.protocol_language)

        result.status = DesignStatus.COMPLETED
        result.completed_at = datetime.now()

    except Exception as e:
        # 结果对象只装一句 str(e)，堆栈必须落日志（否则失败不可诊断）
        logger.exception("design %s failed", result.design_id)
        result.status = DesignStatus.FAILED
        result.errors.append(str(e))
        result.completed_at = datetime.now()

    return result


def _int_or_none(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def generate_genbank_from_result(result: DesignResult) -> str:
    """基于完整构建体生成 GenBank。"""
    construct = result.construct_sequence or result.optimized_sequence or ""
    features = list(result.construct_features or [])
    insert_start = result.insert_start
    insert_end = result.insert_end

    if not features and result.optimized_sequence:
        features = [
            {
                "name": "insert",
                "type": "CDS",
                "start": 1,
                "end": len(result.optimized_sequence),
                "strand": "+",
                "description": "insert",
            }
        ]
        if insert_start is None:
            insert_start, insert_end = 1, len(result.optimized_sequence)

    from core.export_formats import design_enzyme_annotations

    lines = []
    # LOCUS 名优先用质粒名（序列名或「载体名-序列名」），旧结果回退 design_id
    locus_name = (result.plasmid_name or result.design_id.replace("-", "_"))
    length = len(construct) or result.final_length or 0
    topology = "linear" if getattr(result, "topology", "circular") == "linear" else "circular"
    enz_feats, comment = design_enzyme_annotations(
        result.model_dump(mode="json"), construct, circular=(topology == "circular")
    )

    lines.append(format_locus_line(locus_name, length, topology=topology))
    lines.append(f"DEFINITION  {result.vector_name} with designed insert")
    lines.append(f"ACCESSION   {result.design_id}")
    lines.append(f"VERSION     {result.design_id}.1")
    if comment:
        for i, ln in enumerate(comment.splitlines()):
            lines.append(("COMMENT     " if i == 0 else "            ") + ln)
    lines.append("SOURCE      synthetic construct")
    lines.append("  ORGANISM  synthetic construct")
    lines.append("FEATURES             Location/Qualifiers")
    lines.append(f"     source          1..{length}")
    lines.append('                     /organism="synthetic construct"')
    lines.append('                     /mol_type="other DNA"')

    for feat in features:
        ftype = feat.get("type") or "misc_feature"
        start = feat.get("start", 1)
        end = feat.get("end", start)
        strand = feat.get("strand", "+")
        loc = f"complement({start}..{end})" if strand == "-" else f"{start}..{end}"
        lines.append(format_feature_line(ftype, loc))
        name = feat.get("name") or "feature"
        lines.append(format_qualifier("label", name))
        if feat.get("description"):
            lines.append(format_qualifier("note", feat["description"]))

    for ef in enz_feats:
        loc = f"complement({ef.start}..{ef.end})" if ef.strand == "-" else f"{ef.start}..{ef.end}"
        lines.append(format_feature_line(ef.feature_type, loc))
        lines.append(format_qualifier("label", ef.name))
        if ef.description:
            lines.append(format_qualifier("note", ef.description))

    # 补一条兜底 CDS 只在「构建体里根本没有插入片段注释」时才需要。判据是
    # 「有 CDS 特征覆盖插入区间」，不是起止精确相等——位点 ATG 充当起始
    # 密码子时 CDS 特征被扩展几个 bp（insert_end 仍是克隆坐标），按精确
    # 相等判会误判成「没有注释」，导出里出现两条重叠的 insert CDS。
    # 也不是名字是否叫 insert——插入特征名跟随用户序列名
    covered = any(
        str(f.get("type") or "").upper() == "CDS"
        and _int_or_none(f.get("start")) is not None
        and _int_or_none(f.get("end")) is not None
        and _int_or_none(f.get("start")) <= insert_start
        and _int_or_none(f.get("end")) >= insert_end
        for f in features
    )
    if insert_start and insert_end and not covered:
        lines.append(f"     CDS             {insert_start}..{insert_end}")
        lines.append('                     /label="insert"')

    lines.append("ORIGIN")
    lines.extend(render_origin_block(construct))
    lines.append("//")
    return "\n".join(lines)
