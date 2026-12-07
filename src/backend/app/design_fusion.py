"""正负链融合读码框检查、侧翼接头拼接与冗余起始密码子消解（从 app.design_service 拆出）。"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from app.design_restriction import (
    RestrictionEnds,
    _circular_backbone_window,
    _mcs_window,
    _vector_element_dicts,
    _vector_is_circular,
    resolve_gibson_insert_pos,
)
from app.schemas import CloningMethod
from core.enzyme_sites import backbone_recut_warnings as _backbone_recut_warnings


def _fusion_frame_warnings(
    fusion: Dict,
    pos: int,
    *,
    minus_strand: bool = False,
    starts_with_atg: bool = True,
) -> List[str]:
    """融合克隆的读码框 / 内部 Met 告警（Gibson 单点与自定义臂正/负链共用口径）"""
    name = fusion.get("name") or fusion.get("type") or "CDS"
    # 正链：从元件 start 数到 left_cut（pos）；负链：从元件 end 数到 right_cut+1（共 end - pos）
    cnt = (int(fusion["end"]) - pos) if minus_strand else (pos - int(fusion["start"]) + 1)
    strand_note = "（负链读法）" if minus_strand else ""
    if cnt % 3 == 0:
        if not starts_with_atg:
            return []
        return [
            "Gibson 融合克隆提示："
            f"线性化点紧邻 {name}（CDS）末端{strand_note}且同框，插入序列开头的 ATG 会作为"
            "内部甲硫氨酸进入融合蛋白；如需纯融合请去掉序列开头的 ATG，"
            "保留与否请按实验意图确认"
        ]
    return [
        "Gibson 融合克隆读码框不匹配："
        f"线性化点位于 {name}（CDS）内{strand_note}，插入点前该 CDS 已有 {cnt} bp"
        f"（非 3 的倍数），直接拼接会使下游读码框移位 {3 - cnt % 3} bp；"
        "请调整线性化位置或同源臂设计"
    ]


def _apply_flanks(request, optimized_dna: str, warnings: List[str]) -> str:
    """把 5′ 前置 / 3′ 尾随固定 DNA 接头按基因方向拼进插入序列。

    接头是既定序列（Kozak、信号肽编码区、终止密码子后标签等）：不参与
    密码子优化与排除位点避让（process_sequence 已在拼接前跑完），拼进后
    随整段走组装——负链插入时 _rc 整段反向互补，接头自然落在基因的
    5′/3′ 端，不需要单独的方向逻辑。

    做两件不修改序列的事：
    - 前置接头末尾自带 ATG 且序列以 M 开头 → 提示冗余起始（与酶切位点
      自带 ATG 同类，但接头是用户给的既定序列，只提示不自动去除）；
    - 接头里命中本设计的克隆酶或排除清单里的酶识别序列 → 信息性提示
      （既定序列不该被改动，但克隆前值得知道）。
    """
    up = getattr(request, "upstream_flank", None) or ""
    down = getattr(request, "downstream_flank", None) or ""
    if not up and not down:
        return optimized_dna
    if up:
        if optimized_dna.startswith("ATG") and up.endswith("ATG"):
            warnings.append(
                "5′ 前置序列末尾自带 ATG，插入序列又以 ATG 开头，蛋白 N 端会"
                "出现连续两个 Met（Met-Met）；请去掉输入序列开头的 M（或前置"
                "序列末尾的 ATG）后重新设计")
    from core.enzyme_sites import canonical_enzyme_name, get_enzyme
    from core.seq_utils import revcomp as _flank_rc

    cloned = [e for e in (getattr(request, "enzyme_5", None),
                          getattr(request, "enzyme_3", None),
                          getattr(request, "enzyme", None)) if e]
    watch = set(cloned) | set(getattr(request, "exclude_enzymes", None) or [])
    for name in sorted(watch):
        spec = get_enzyme(canonical_enzyme_name(name))
        site = (spec.get("site") or "").upper() if spec else ""
        if not site or not set(site).issubset(set("ACGT")):
            continue
        site_rc = _flank_rc(site)
        span = "5′ 前置" if (site in up or site_rc in up) else (
            "3′ 尾随" if (site in down or site_rc in down) else None)
        if span:
            warnings.append(
                f"{span}接头序列内含 {name}（{site}）识别位点：接头是既定"
                f"序列不会改动，但{f'它与克隆酶相同，' if name in cloned else ''}"
                "会破坏克隆/切出接头，请确认位点不干扰本次设计")
    return up + optimized_dna + down


def _resolve_redundant_start_codon(
    request, vector, backbone: str, optimized_dna: str,
    resolved_ends: Optional[RestrictionEnds],
    gibson_single_site: bool = False,
    gibson_arms_plan=None,
    gibson_insert_pos: Optional[int] = None,
    cut_pair: Optional[Tuple[int, int]] = None,
) -> Tuple[str, List[str]]:
    """限制性克隆与 Gibson 的起始密码子及阅读框一致性检查（NdeI / NcoI 等）。"""
    if (request.cloning_method == CloningMethod.GIBSON
            and gibson_arms_plan is not None):
        return _resolve_custom_arms_start_codon(
            request, vector, backbone, gibson_arms_plan, optimized_dna)
    if (request.cloning_method == CloningMethod.GIBSON
            and (gibson_single_site
                 or getattr(request, "gibson_linearization", "double_digest")
                 != "double_digest")):
        return _resolve_gibson_start_codon(
            request, vector, backbone, optimized_dna, gibson_insert_pos=gibson_insert_pos)
    if request.cloning_method not in (CloningMethod.RESTRICTION,
                                      CloningMethod.GIBSON) or not optimized_dna:
        return optimized_dna, []
    up_seq = str(optimized_dna).upper()
    if not up_seq.startswith("ATG"):
        return optimized_dna, []

    enzyme_5_name = (resolved_ends.enzyme_5 if resolved_ends and resolved_ends.enzyme_5
                     else (request.enzyme_5 or request.enzyme))
    enzyme_3_name = (resolved_ends.enzyme_3 if resolved_ends and resolved_ends.enzyme_3
                     else (request.enzyme_3 or request.enzyme))
    if not enzyme_5_name:
        return optimized_dna, []
    from core.construct_assembly import plan_restriction, restriction_site
    from core.seq_utils import revcomp as _revcomp
    site = restriction_site(enzyme_5_name)
    if not site:
        return optimized_dna, []

    strand = (resolved_ends.strand if resolved_ends and resolved_ends.strand else "+")
    gibson_double = (request.cloning_method == CloningMethod.GIBSON
                     and not gibson_single_site)
    if gibson_double and not getattr(request, "keep_restriction_sites", True):
        return optimized_dna, []

    eff_site = _revcomp(site) if strand == "-" else site
    supplies_exact = eff_site.endswith("ATG")
    supplies_plus1 = (len(eff_site) == 6 and eff_site[2:5] == "ATG")
    if not supplies_exact and not supplies_plus1:
        return optimized_dna, []

    circular = str(getattr(vector, "topology", "circular")
                   or "circular").lower() != "linear"
    join_mode = "gibson" if gibson_double else "sticky"
    probe = plan_restriction(
        backbone, enzyme_5_name, enzyme_3_name or enzyme_5_name,
        window=_mcs_window(vector), circular=circular, warnings=[],
        join=join_mode, cut_pair=cut_pair)
    if probe is None:
        return optimized_dna, []
    # 与 assemble_construct 保持同一套骨架重切回退门控：若未确认多切点且未指定
    # cut_pair，组装将回退 MCS 替换（位点不复原），绝不能提前删掉基因的 ATG
    if (not gibson_double and not getattr(request, "allow_backbone_cuts", False)
            and cut_pair is None):
        recut = _backbone_recut_warnings(
            backbone, probe.left_cut, probe.right_cut,
            [enzyme_5_name, enzyme_3_name or enzyme_5_name], circular=circular)
        if recut:
            return optimized_dna, []

    if supplies_plus1:
        fourth_nt = eff_site[5]
        if getattr(request, "trim_redundant_start", True) and len(optimized_dna) > 7 and up_seq.startswith("ATG" + fourth_nt):
            return optimized_dna[4:], [
                "已自动去除冗余起始密码子："
                f"{enzyme_5_name} 位点（{site}）自带 ATG{fourth_nt} 充当起始密码子与第 2 密码子首碱基，"
                f"已去掉插入序列开头的 ATG{fourth_nt} 以保持阅读框与输入蛋白一致"
            ]
        return optimized_dna, [
            f"警告：{enzyme_5_name} 位点（{site}）自带起始密码子 ATG 且紧随碱基 {fourth_nt}，"
            "直接连接以 ATG 开头的编码序列会导致 +1 bp 移码；请将第 2 位氨基酸改为以 "
            f"{fourth_nt} 开头的密码子（如 Gly/Ala）、在基因前补 2 bp 保框碱基，或改用 NdeI 等位点"
        ]

    if getattr(request, "trim_redundant_start", True) and len(optimized_dna) > 6:
        trimmed = optimized_dna[3:]
        return trimmed, [
            "已自动去除冗余起始密码子："
            f"{enzyme_5_name} 位点自带 ATG 并充当起始密码子，插入序列再以 ATG 开头"
            "会使蛋白 N 端出现连续两个 Met；已去掉插入序列开头的 ATG"
            "（第一个甲硫氨酸由位点提供，蛋白与你输入的氨基酸序列一致）。"
            "不希望自动去除可在设计表单取消勾选「位点自带起始密码子时去除冗余 ATG」"
        ]
    return optimized_dna, [
        "检测到冗余起始密码子："
        f"{enzyme_5_name} 位点自带 ATG 并充当起始密码子，插入序列又以 ATG 开头，"
        "蛋白 N 端会出现连续两个 Met（Met-Met）；建议去掉输入序列开头的 ATG/M "
        "重新设计，或勾选「位点自带起始密码子时去除冗余 ATG」"
    ]


def _resolve_custom_arms_start_codon(
    request, vector, backbone: str, plan, optimized_dna: str,
) -> Tuple[str, List[str]]:
    """自定义同源臂：融合读码框检查（正链与负链对称，KNOWN_ISSUES #3）与起始密码子判定。

    正链装配先查 left_cut 是否落在正链 CDS/tag 内，负链装配对称检查 right_cut+1
    是否落在负链 CDS/tag 内（移码无论插入序列是否以 ATG 开头均告警；同框且以 ATG
    开头时提示内部 Met，不自动裁剪）。非融合场景下按基因 5′ 连接点的载体碱基判定
    冗余起始 ATG（环状载体跨原点按绕回窗口取）。
    """
    if not backbone or not optimized_dna:
        return optimized_dna, []
    starts_atg = str(optimized_dna).upper().startswith("ATG")
    circular = _vector_is_circular(vector) if vector is not None else True
    if vector is not None:
        from core.construct_assembly import gibson_junction_fusion, gibson_junction_fusion_minus
        elems = _vector_element_dicts(vector)
        if plan.insert_reverse:
            fusion = gibson_junction_fusion_minus(elems, plan.right_cut)
            if fusion is not None:
                return optimized_dna, _fusion_frame_warnings(
                    fusion, plan.right_cut, minus_strand=True, starts_with_atg=starts_atg
                )
        else:
            fusion = gibson_junction_fusion(elems, plan.left_cut)
            if fusion is not None:
                return optimized_dna, _fusion_frame_warnings(
                    fusion, plan.left_cut, minus_strand=False, starts_with_atg=starts_atg
                )
    if not starts_atg:
        return optimized_dna, []
    if plan.insert_reverse:
        from core.seq_utils import revcomp as _rc
        leading_ok = _rc(_circular_backbone_window(
            backbone, plan.right_cut, 3, circular)) == "ATG"
    else:
        leading_ok = _circular_backbone_window(
            backbone, plan.left_cut - 3, 3, circular).upper() == "ATG"
    if not leading_ok:
        return optimized_dna, []
    where = "线性化点前" if not plan.insert_reverse else "线性化点后（负链读法）"
    if getattr(request, "trim_redundant_start", True) and len(optimized_dna) > 6:
        return optimized_dna[3:], [
            "已自动去除冗余起始密码子："
            f"{where}的载体碱基以 ATG 结尾并充当起始密码子，插入序列再以 ATG 开头"
            "会使蛋白 N 端出现连续两个 Met；已去掉插入序列开头的 ATG"
            "（第一个甲硫氨酸由载体提供，蛋白与你输入的氨基酸序列一致）。"
            "不希望自动去除可在设计表单取消勾选「位点自带起始密码子时去除冗余 ATG」"
        ]
    return optimized_dna, [
        "检测到冗余起始密码子："
        f"{where}的载体碱基以 ATG 结尾并充当起始密码子，插入序列又以 ATG 开头，"
        "蛋白 N 端会出现连续两个 Met（Met-Met）；建议去掉输入序列开头的 ATG/M "
        "重新设计，或勾选「位点自带起始密码子时去除冗余 ATG」"
    ]


def _resolve_gibson_start_codon(
    request, vector, backbone: str, optimized_dna: str,
    *, gibson_insert_pos: Optional[int] = None,
) -> Tuple[str, List[str]]:
    """Gibson 的起始密码子一致性（比 restriction 复杂，见各分支）。"""
    if not backbone or not optimized_dna or not vector:
        return optimized_dna, []
    if not str(optimized_dna).upper().startswith("ATG"):
        return optimized_dna, []

    from core.construct_assembly import gibson_junction_fusion
    pos = (gibson_insert_pos if gibson_insert_pos is not None
           else resolve_gibson_insert_pos(request, vector))          # 0-based
    if pos >= len(backbone):
        return optimized_dna, []
    circular = _vector_is_circular(vector)
    # 连接点前 3bp：环状时跨原点按绕回窗口取（载体末尾 + 开头）
    leading = _circular_backbone_window(backbone, pos - 3, 3, circular).upper()
    elements = _vector_element_dicts(vector)
    fusion = gibson_junction_fusion(elements, pos)
    if fusion is not None:
        # 融合克隆：读码框与内部 Met 告警与插入序列首密码子无关
        return optimized_dna, _fusion_frame_warnings(fusion, pos)

    if leading != "ATG":
        return optimized_dna, []
    where = request.gibson_site or "MCS 起点"
    if getattr(request, "trim_redundant_start", True) and len(optimized_dna) > 6:
        return optimized_dna[3:], [
            "已自动去除冗余起始密码子："
            f"线性化点（{where}处）前的载体碱基以 ATG 结尾并充当起始密码子，"
            "插入序列再以 ATG 开头会使蛋白 N 端出现连续两个 Met；已去掉插入序列"
            "开头的 ATG（第一个甲硫氨酸由载体提供，蛋白与你输入的氨基酸序列一致）。"
            "不希望自动去除可在设计表单取消勾选「位点自带起始密码子时去除冗余 ATG」"
        ]
    return optimized_dna, [
        "检测到冗余起始密码子："
        f"线性化点（{where}处）前的载体碱基以 ATG 结尾并充当起始密码子，"
        "插入序列又以 ATG 开头，蛋白 N 端会出现连续两个 Met（Met-Met）；"
        "建议去掉输入序列开头的 ATG/M 重新设计，或勾选"
        "「位点自带起始密码子时去除冗余 ATG」"
    ]
