"""各克隆方法引物/全基因合成分子编排与组装可行性自检（从 app.design_service 拆出）。"""

from __future__ import annotations

from typing import List, Optional, Tuple

from app.design_restriction import (
    RestrictionEnds,
    _circular_backbone_window,
    _vector_is_circular,
    derive_gg_overhangs,
    resolve_gibson_insert_pos,
)
from app.schemas import CloningMethod, DesignRequest, PrimerInfo
from core.primer_base import gg_junction_extra_sites, gg_site_count


def _primer_to_info(p, include_overhang: bool = True) -> PrimerInfo:
    from core.primer_base import PrimerType

    notes = p.notes or ""
    quality_notes = []
    if hasattr(p, "sequence"):
        from core.primer_designer import PrimerDesigner

        designer = PrimerDesigner()
        # 限制性引物的 p.sequence 含 5' 回文酶切尾，质量审查只针对退火区避免 100% 误报自互补
        qc_seq = p.sequence
        if (getattr(p, "primer_type", None) == PrimerType.PRIMER
                and isinstance(notes, str) and "Restriction cloning" in notes
                and len(qc_seq) > 20):
            qc_seq = qc_seq[-20:]
        self_comp = designer._max_self_complementarity(qc_seq)
        if self_comp >= 6:
            quality_notes.append(f"self-comp={self_comp}")
        if p.tm < 55 or p.tm > 65:
            quality_notes.append(f"Tm={p.tm:.1f}")
        if p.gc_content < 35 or p.gc_content > 65:
            quality_notes.append(f"GC={p.gc_content:.1f}%")
    if quality_notes:
        notes = (notes + "; " if notes else "") + "QC: " + ", ".join(quality_notes)

    full_seq = p.full_sequence if include_overhang else p.sequence
    is_oligo = getattr(p, "primer_type", None) == PrimerType.SYNTHESIS_OLIGO
    return PrimerInfo(
        name=p.name,
        sequence=p.sequence,
        full_sequence=full_seq,
        tm=p.tm,
        gc_content=p.gc_content,
        length=len(full_seq),
        overhang=getattr(p, "overhang", None) or None,
        target_start=getattr(p, "target_start", None) if is_oligo else None,
        target_end=getattr(p, "target_end", None) if is_oligo else None,
        notes=notes or None,
    )


def _construct_segment_molecule(assembly, plan, n_left: int, n_right: int,
                                circular: bool) -> Optional[str]:
    """合成分子 = 组装构建体上「片段（含接头残留）± 两侧侧翼」的真实段落。

    构建体是组装的既成结果、坐标自洽——分子直接取它的段落，oligo 与图谱
    的对应关系由构造保证，不再依赖任何臂/接头取向簿记（基因取向 vs 构建
    体取向正是 v2.26.2 首/尾 oligo 装反的根源）。片段边界用 insert_start/
    insert_end（基因本体）± 接头残留长度推出；跨原点（环状）取环绕段落。
    返回 None 表示取不到（回退路径 / 边界越界 / 含非 ATGC 碱基）。
    """
    if assembly is None or not getattr(assembly, "plan_used", True):
        return None
    cons = (assembly.sequence or "").upper()
    i_s, i_e = assembly.insert_start, assembly.insert_end
    if not cons or not i_s or not i_e or not (1 <= i_s <= i_e <= len(cons)):
        return None
    head_len = len(getattr(plan, "head", "") or "") if plan is not None else 0
    tail_len = len(getattr(plan, "tail", "") or "") if plan is not None else 0
    frag_start = i_s - head_len          # 1-based：接头残留首碱基
    frag_end = i_e + tail_len            # 1-based：接头残留末碱基
    start1, end1 = frag_start - n_left, frag_end + n_right
    length = len(cons)
    if start1 < 1 or end1 > length:
        if not circular or end1 - start1 + 1 > length:
            return None
        # 跨原点环绕：只可能一侧越界，两侧各取模。end1 不取模时切片
        # cons[:end1] 会被钳制成整条序列，长度校验必然失败、白走回退
        seg = cons[(start1 - 1) % length:] + cons[:end1 % length]
    else:
        seg = cons[start1 - 1:end1]
    if len(seg) != n_left + (frag_end - frag_start + 1) + n_right:
        return None
    if not set(seg) <= set("ATGC"):
        return None
    return seg


def _restriction_construct_molecule(assembly, enzyme_5: Optional[str],
                                    enzyme_3: Optional[str],
                                    n: int, circular: bool) -> Optional[str]:
    """限制性合成分子 = 构建体上「连接点外侧各 n nt + 位点残留 + 基因」段落。

    与 _construct_segment_molecule 同思路，但限制性的接头残留（位点复原）
    长度不等于识别序列长度的情形无法从 plan 直接拿——按位点残留在构建体
    上紧贴基因两端的实际位置定位。定位失败（回退路径 / 侧翼不足 / 侧翼里
    又出现所选酶位点——串联位点会多切一刀 / 线性载体侧翼越出末端）返回
    None，调用方回退固定保护碱基。
    """
    if assembly is None or not getattr(assembly, "plan_used", True):
        return None
    from core.construct_assembly import restriction_site
    site5 = restriction_site(enzyme_5 or "")
    site3 = restriction_site(enzyme_3 or "")
    if not site5 or not site3:
        return None
    cons = (assembly.sequence or "").upper()
    i_s, i_e = assembly.insert_start, assembly.insert_end
    if not cons or not i_s or not i_e or not (1 <= i_s <= i_e <= len(cons)):
        return None
    g5 = i_s - 1              # 0-based 基因首碱基
    g3 = i_e                  # 0-based 切片边界：基因末碱基后一位
    l5, l3 = len(site5), len(site3)
    if cons[g5 - l5:g5] == site5 and cons[g3:g3 + l3] == site3:
        head_len, tail_len = l5, l3
    elif cons[g5 - l3:g5] == site3 and cons[g3:g3 + l5] == site5:
        head_len, tail_len = l3, l5
    else:
        return None
    a = g5 - head_len - n                 # 0-based：分子起点（含侧翼）
    b = g3 + tail_len + n                 # 0-based：分子终点（不含）
    length = len(cons)
    if a >= 0 and b <= length:
        molecule = cons[a:b]
    elif circular and b - a <= length:     # 环状载体跨原点取环绕段落
        molecule = cons[a % length:] + cons[:b % length]
    else:
        return None
    if len(molecule) != n + head_len + (g3 - g5) + tail_len + n:
        return None
    for site in (site5, site3):
        for end in (molecule[:n], molecule[-n:]):
            if not end or site in end:
                return None
    return molecule


def _oligo_hits_construct(s: str, cons_up: str, cons_rc: str) -> bool:
    """oligo 序列是否命中构建体（顶链或其反向互补）。

    环状构建体上的合成分子可能是跨原点的环绕段落（切除区间跨原点被
    apply_plan 旋转后，右连接点就在字符串末端，侧翼必然绕过原点）——
    线性子串判断会漏掉环绕命中，把合法 oligo 误报成「无法定位」，用
    双倍序列补上环绕语义。
    """
    return (s in cons_up or s in cons_rc
            or s in cons_up + cons_up or s in cons_rc + cons_rc)


def _synthesis_molecule(
    request, optimized_dna: str, vector, backbone: str, *, assembly=None,
    enzyme_5: Optional[str], enzyme_3: Optional[str],
    gibson_double_digest: bool, gibson_plan, gibson_insert_pos: Optional[int],
    gibson_arms_plan, designer,
) -> Tuple[str, Optional[str], bool]:
    """全基因合成的目标分子：把克隆末端直接合进 oligo（能合就合）。

    返回 (分子序列, 说明, 末端是否取自构建体)。说明为 None 表示末端未
    包含（Golden Gate 等连接语义不同的方法）——调用方回退旧行为（合成
    基因 + 组装后扩增加末端）。

    分子优先直接取**组装构建体上「片段±侧翼」的现成段落**：构建体坐标
    自洽，oligo 与图谱的对应关系由构造保证，不需要任何取向换算；取不到
    （载体回退路径等）才退回按 plan 字段重新拼接，末端用固定保护碱基：

    - 限制性：两端各 6nt + 连接处位点残留 + 基因。侧翼/保护碱基保证酶切
      效率，酶切后随小片段去除；
    - Gibson（双酶切/单位点/自定义同源臂）：两端同源臂 + 基因（负链装配
      时基因取反向互补），合成产物退火后直接与线性化载体组装。
    """
    from core.construct_assembly import restriction_site
    from core.seq_utils import revcomp as _rc

    method = request.cloning_method
    pad = designer.PROTECTIVE_SPACER
    if method == CloningMethod.RESTRICTION:
        e5 = enzyme_5 or request.enzyme_5 or request.enzyme
        e3 = enzyme_3 or request.enzyme_3 or request.enzyme
        site5 = restriction_site(e5 or "")
        site3 = restriction_site(e3 or "")
        if site5 and site3:
            molecule = _restriction_construct_molecule(
                assembly, e5, e3, len(pad), _vector_is_circular(vector))
            if molecule:
                return (molecule,
                        f"合成 oligo 已包含克隆末端（{e5}/{e3} 位点与两端各 "
                        f"{len(pad)}nt 载体连接点侧翼）：合成产物酶切后可直接"
                        "连接载体，无需 PCR 扩增加末端；整条分子取自构建体"
                        "段落，oligo 全序列可在构建体图谱上核对",
                        True)
            return (pad + site5 + optimized_dna + _rc(site3) + pad,
                    f"合成 oligo 已包含克隆末端（{e5}/{e3} 位点与两端 "
                    f"{len(pad)}nt 保护碱基）：合成产物酶切后可直接连接载体，"
                    "无需 PCR 扩增加末端",
                    False)
    elif method == CloningMethod.GIBSON:
        lin = getattr(request, "gibson_linearization", "double_digest")
        arm = int(getattr(request, "homology_arm", 20) or 20)
        circular = _vector_is_circular(vector)
        if lin == "custom_arms" and gibson_arms_plan is not None:
            body = (_rc(optimized_dna) if gibson_arms_plan.insert_reverse
                    else optimized_dna)
            # 侧翼长度按解析后的左右臂取（用户两条臂长度可能不同）
            n_left = len(getattr(gibson_arms_plan, "arm_left_seq", "") or "")
            n_right = len(getattr(gibson_arms_plan, "arm_right_seq", "") or "")
            molecule = _construct_segment_molecule(
                assembly, gibson_arms_plan, n_left or arm, n_right or arm,
                circular)
            if molecule:
                return (molecule,
                        "合成 oligo 已包含两条同源臂（载体同源区，与构建体"
                        "序列一致）：合成产物可直接 Gibson 组装，无需 PCR "
                        "扩增加臂；整条分子取自构建体段落",
                        True)
            # 回退：按 plan 的构建体取向臂字段拼接（无构建体可用时）
            left_arm = (getattr(gibson_arms_plan, "arm_left_seq", "")
                        or gibson_arms_plan.arm_5_seq)
            right_arm = (getattr(gibson_arms_plan, "arm_right_seq", "")
                         or gibson_arms_plan.arm_3_seq)
            return (left_arm + body + right_arm,
                    "合成 oligo 已包含两条同源臂（载体同源区，与构建体序列"
                    "一致）：合成产物可直接 Gibson 组装，无需 PCR 扩增加臂",
                    True)
        if gibson_double_digest and gibson_plan is not None:
            body = _rc(optimized_dna) if gibson_plan.insert_reverse else optimized_dna
            molecule = _construct_segment_molecule(
                assembly, gibson_plan, arm, arm, circular)
            if molecule:
                return (molecule,
                        "合成 oligo 已包含两端同源臂（载体同源区+位点残留）："
                        "合成产物可直接 Gibson 组装，无需 PCR 扩增加臂；"
                        "整条分子取自构建体段落",
                        True)
            left_arm = _circular_backbone_window(
                backbone, gibson_plan.left_cut - arm, arm, circular)
            right_arm = _circular_backbone_window(
                backbone, gibson_plan.right_cut, arm, circular)
            return (left_arm + gibson_plan.head + body + gibson_plan.tail
                    + right_arm,
                    "合成 oligo 已包含两端同源臂（载体同源区+位点残留）："
                    "合成产物可直接 Gibson 组装，无需 PCR 扩增加臂",
                    True)
        insert_pos = (gibson_insert_pos if gibson_insert_pos is not None
                      else resolve_gibson_insert_pos(request, vector))
        insert_pos = max(0, min(insert_pos, max(0, len(backbone) - 1)))
        molecule = _construct_segment_molecule(
            assembly, None, arm, arm, circular)
        if molecule:
            return (molecule,
                    "合成 oligo 已包含两端同源臂：合成产物可直接 Gibson 组装，"
                    "无需 PCR 扩增加臂；整条分子取自构建体段落",
                    True)
        left_arm = _circular_backbone_window(
            backbone, insert_pos - arm, arm, circular)
        right_arm = _circular_backbone_window(
            backbone, insert_pos, arm, circular)
        return (left_arm + optimized_dna + right_arm,
                "合成 oligo 已包含两端同源臂：合成产物可直接 Gibson 组装，"
                "无需 PCR 扩增加臂",
                True)
    elif method == CloningMethod.GOLDEN_GATE:
        from core.enzyme_sites import golden_gate_enzymes, golden_gate_geometry
        from core.primer_base import _gg_spacer

        enz = request.enzyme or "BsaI"
        geo = golden_gate_geometry(enz)
        if geo is None:
            head = ", ".join(golden_gate_enzymes()[:6])
            raise ValueError(
                f"不支持的 Golden Gate 酶: {enz}（需可商购、切出 4 nt 5' 突出端的 "
                f"Type IIS 酶），可选如: {head} 等"
            )
        oh5, oh3, _derived = derive_gg_overhangs(vector, enz)
        site = geo["site"]
        spacer_f = _gg_spacer(enz, site, geo["spacer"], oh5, optimized_dna)
        spacer_r = _gg_spacer(enz, site, geo["spacer"], _rc(oh3), _rc(optimized_dna))
        left_box = f"GG{site}{spacer_f}"
        right_box = f"{_rc(spacer_r)}{_rc(site)}CC"
        return (
            f"{left_box}{oh5}{optimized_dna}{oh3}{right_box}",
            f"合成 oligo 已包含两端 Golden Gate 酶切盒（{enz} 识别位点、"
            f"间隔与 {oh5}/{oh3} 粘端）：重叠延伸拼出全长双链分子后可直接进"
            "一管法 Golden Gate 反应，无需再用 PCR 引物扩增加末端",
            False,
        )
    return optimized_dna, None, False


def _annotate_synthesis_oligo_ends(infos, molecule: str, ends_note: Optional[str],
                                   request, *, ends_from_construct: bool = False,
                                   enzyme_5, enzyme_3, designer,
                                   vector=None) -> None:
    """给覆盖合成分子两端的首/尾 oligo 在 notes 里写明末端成分。

    限制性分子两端 = 载体侧翼/保护碱基 + 位点：末端取自构建体时 oligo
    全序列都在图谱里（首/尾 oligo 横跨连接点，正好用来核对拼接），位点
    在哪一端随装配链向而定，notes 不指名方向；回退固定保护碱基时酶切后
    随小片段去除、不进构建体（此时分子是基因取向，e5 贴 5′ 端）——差在
    哪、为什么差写进 notes，不留给用户猜。Gibson 分子的两端是载体同源臂，
    组装后与载体序列一致（就在图谱里）。Golden Gate 分子两端带外侧 Type IIS
    酶切盒，反应中随小片段切去，仅 4nt 粘端进入构建体。
    """
    if ends_note is None:
        return
    pad = designer.PROTECTIVE_SPACER
    pad_len = len(pad)
    mol_len = len(molecule)
    method = request.cloning_method
    e5 = enzyme_5 or request.enzyme_5 or request.enzyme
    e3 = enzyme_3 or request.enzyme_3 or request.enzyme
    gg_ohs: Optional[Tuple[str, str]] = None
    if method == CloningMethod.GOLDEN_GATE:
        oh5, oh3, _ = derive_gg_overhangs(vector, request.enzyme or "BsaI")
        gg_ohs = (oh5, oh3)
    for info in infos:
        ts, te = info.target_start, info.target_end
        if ts is None or te is None:
            continue
        parts: List[str] = []
        if method == CloningMethod.RESTRICTION:
            if ts == 0:
                if ends_from_construct:
                    parts.append(
                        f"分子5′末端={pad_len}nt载体连接点侧翼+连接处位点："
                        "均为构建体序列，oligo 全序列可在图谱核对")
                elif molecule.startswith(pad):
                    parts.append(
                        f"分子5′末端={pad_len}nt保护碱基+{e5}位点："
                        "保护碱基保障酶切效率，酶切后随小片段去除，不在构建体中")
            if te == mol_len:
                if ends_from_construct:
                    parts.append(
                        f"分子3′末端=连接处位点+{pad_len}nt载体连接点侧翼："
                        "均为构建体序列，oligo 全序列可在图谱核对")
                elif molecule.endswith(pad):
                    parts.append(
                        f"分子3′末端={e3}位点+{pad_len}nt保护碱基："
                        "酶切后去除，不在构建体中")
        elif method == CloningMethod.GIBSON:
            if ts == 0:
                parts.append("分子5′末端为载体同源臂（组装后与载体序列一致）")
            if te == mol_len:
                parts.append("分子3′末端为载体同源臂（组装后与载体序列一致）")
        elif method == CloningMethod.GOLDEN_GATE and gg_ohs is not None:
            enz = request.enzyme or "BsaI"
            if ts == 0:
                parts.append(
                    f"分子5′末端=2nt保护碱基+{enz}位点+间隔+{gg_ohs[0]}粘端："
                    "外侧酶切盒在反应中随小片段去除，粘端进入构建体")
            if te == mol_len:
                parts.append(
                    f"分子3′末端={gg_ohs[1]}粘端+间隔+{enz}反向位点+2nt保护碱基："
                    "外侧酶切盒在反应中去除，粘端进入构建体")
        if parts:
            info.notes = ((info.notes + "；") if info.notes else "") + "；".join(parts)


def design_primers_for_method(
    request: DesignRequest,
    optimized_dna: str,
    vector,
    backbone: str,
    *,
    assembly=None,
    enzyme_5: Optional[str] = None,
    enzyme_3: Optional[str] = None,
    gibson_double_digest: bool = False,
    gibson_plan=None,
    gibson_insert_pos: Optional[int] = None,
    gibson_arms_plan=None,
) -> List[PrimerInfo]:
    """按「插入片段来源 × 克隆方法」设计引物/寡核苷酸。

    enzyme_5 / enzyme_3 是**已解析**的指派（接基因 5′/3′ 端的酶）：由
    resolve_restriction_ends 按载体表达盒定下来，这里不再读 request 里的原值，
    否则引物和构建体会各说各话。gibson_insert_pos 是组装用的单位点线性化
    位置（同酶双填回退时已被覆盖为该酶自己的切点），不传才就地重算。

    - 来源=PCR：产出带克隆末端的扩增引物对（末端形态由克隆方法决定）
    - 来源=全基因合成：克隆末端（位点+保护碱基/同源臂）直接合进重叠
      组装 oligo 组，合成产物即可组装/酶切（Golden Gate 末端语义不同，
      保留「合成基因 + 组装后扩增加末端」旧路径）
    """
    from core.primer_designer import PrimerDesigner

    designer = PrimerDesigner()
    name = request.sequence_name or "insert"
    primers: List[PrimerInfo] = []

    def _cloning_pair() -> List[PrimerInfo]:
        """按克隆方法设计带对应末端的引物对"""
        if request.cloning_method == CloningMethod.GIBSON:
            if (getattr(request, "gibson_linearization", "double_digest")
                    == "custom_arms"):
                # 自定义同源臂：插入分子 = 臂5 + 基因 + 臂3。臂序列用
                # plan 的解析结果（栏位顺序/粘贴链向可能已被自动纠正），
                # 不再直接用 request 里的原始填写
                arms = (gibson_arms_plan if gibson_arms_plan is not None else None)
                arm5_seq = getattr(arms, "arm_5_seq", "") or request.homology_arm_5
                arm3_seq = getattr(arms, "arm_3_seq", "") or request.homology_arm_3
                pair = designer.design_custom_arm_primers(
                    optimized_dna, arm5_seq, arm3_seq, primer_name=name)
                return [_primer_to_info(pair.forward), _primer_to_info(pair.reverse)]
            if gibson_double_digest and gibson_plan is not None:
                # 双酶切线性化：退火区必须严格针对基因模板 body（不含载体粘端残留
                # head/tail），载体同源臂与位点残留一并置于 5' overhang
                from core.seq_utils import revcomp as _gene_rc
                body = _gene_rc(optimized_dna) if gibson_plan.insert_reverse else optimized_dna
                pair = designer.design_gibson_primers(
                    body,
                    backbone if backbone else "N" * 5000,
                    gibson_plan.left_cut,
                    gibson_plan.right_cut,
                    homology_arm=request.homology_arm,
                    primer_name=name,
                    circular=_vector_is_circular(vector),
                )
                if gibson_plan.head:
                    pair.forward.overhang = (pair.forward.overhang or "") + gibson_plan.head
                if gibson_plan.tail:
                    pair.reverse.overhang = (pair.reverse.overhang or "") + _gene_rc(gibson_plan.tail)
                return [_primer_to_info(pair.forward), _primer_to_info(pair.reverse)]
            insert_pos = (gibson_insert_pos
                          if gibson_insert_pos is not None
                          else resolve_gibson_insert_pos(request, vector))
            insert_pos = max(0, min(insert_pos, max(0, len(backbone) - 1)))
            pair = designer.design_gibson_primers(
                optimized_dna,
                backbone if backbone else "N" * 5000,
                insert_pos,
                homology_arm=request.homology_arm,
                primer_name=name,
                circular=_vector_is_circular(vector),
            )
            return [_primer_to_info(pair.forward), _primer_to_info(pair.reverse)]

        if request.cloning_method == CloningMethod.GOLDEN_GATE:
            oh5, oh3, _derived = derive_gg_overhangs(vector, request.enzyme)
            pair = designer.design_golden_gate_primers(
                optimized_dna,
                enzyme_name=request.enzyme,
                overhang_seq_5=oh5,
                overhang_seq_3=oh3,
                primer_name=name,
            )
            return [_primer_to_info(pair.forward), _primer_to_info(pair.reverse)]

        # restriction：双酶切（5'/3' 端可用不同酶；未提供时回落到单酶 enzyme）
        e5 = enzyme_5 or request.enzyme_5 or request.enzyme
        e3 = enzyme_3 or request.enzyme_3 or request.enzyme
        if not e5 or not e3:
            raise ValueError(
                "限制性克隆需指定限制酶：enzyme_5 与 enzyme_3（或单酶 enzyme）"
            )
        pair = designer.design_restriction_primers(
            optimized_dna, e5, e3, primer_name=name
        )
        return [_primer_to_info(pair.forward), _primer_to_info(pair.reverse)]

    if request.insert_source == "gene_synthesis":
        if len(optimized_dna) < 6:
            raise ValueError(
                f"插入片段序列过短 ({len(optimized_dna)}bp，不足 6bp)，无法设计全基因合成寡核苷酸"
            )
        # 全基因合成：克隆末端（同源臂/位点+保护碱基/Type IIS 酶切盒）直接合进 oligo——
        # 合成产物即可组装/酶切，省掉「合成基因 → PCR 加末端」一轮
        molecule, ends_note, ends_from_construct = _synthesis_molecule(
            request, optimized_dna, vector, backbone, assembly=assembly,
            enzyme_5=enzyme_5, enzyme_3=enzyme_3,
            gibson_double_digest=gibson_double_digest, gibson_plan=gibson_plan,
            gibson_insert_pos=gibson_insert_pos,
            gibson_arms_plan=gibson_arms_plan, designer=designer)
        oligos = designer.design_synthesis_oligos(
            molecule,
            oligo_length_min=request.oligo_length_min or request.oligo_length,
            oligo_length_max=request.oligo_length_max or request.oligo_length,
            overlap_length=request.overlap_length,
            primer_name=name,
        )
        infos = [_primer_to_info(o) for o in oligos]
        _annotate_synthesis_oligo_ends(
            infos, molecule, ends_note, request,
            ends_from_construct=ends_from_construct,
            enzyme_5=enzyme_5, enzyme_3=enzyme_3, designer=designer,
            vector=vector)
        primers.extend(infos)
        if ends_note is None:
            # 组装完成后用带克隆末端的引物扩增出可克隆的插入片段
            primers.extend(_cloning_pair())
    else:
        primers = _cloning_pair()

    # KNOWN_ISSUES #4：custom_arms 模式可选产出反向 PCR 载体线性化引物（Backbone_F / Backbone_R）
    if (
        request.cloning_method == CloningMethod.GIBSON
        and getattr(request, "gibson_linearization", "double_digest") == "custom_arms"
        and getattr(request, "design_backbone_primers", False)
        and gibson_arms_plan is not None
        and backbone
        and _vector_is_circular(vector)
    ):
        bb_pair = designer.design_backbone_linearization_primers(
            backbone,
            gibson_arms_plan.left_cut,
            gibson_arms_plan.right_cut,
            primer_name=name,
        )
        primers.extend([_primer_to_info(bb_pair.forward), _primer_to_info(bb_pair.reverse)])

    return primers


def _golden_gate_site_warning(sequence: str, enzyme_name: str) -> Optional[str]:
    """返回插入序列内 Type IIS 位点警告（含双链方向）。

    酶参数走 REBASE（get_enzyme），任何 Golden Gate 候选酶都能检查，
    不再只认默认菜单里的 BsaI/BsmBI/BbsI。"""
    from core.enzyme_sites import get_enzyme

    spec = get_enzyme(enzyme_name)
    if spec is None:
        return f"未知 Golden Gate 酶 {enzyme_name}，无法检查内部识别位点"
    # 按识别序列计数：靠近插入片段末端、切点落在片段外的位点 find_enzyme_sites
    # 会丢掉，但接上引物尾后切点就在扩增子内，照样会切
    n = gg_site_count(sequence, enzyme_name)
    if not n:
        return None
    return (
        f"插入序列内部含 {n} 个 {enzyme_name} 识别位点 {spec['site']}，"
        "Golden Gate 可能切碎"
    )


def _golden_gate_junction_warning(primers: List[PrimerInfo], insert: str,
                                  enzyme_name: str) -> Optional[str]:
    """克隆引物对或一步法合成首/尾 oligo 与插入片段拼接处额外形成的位点"""
    fwd = [p for p in primers if p.overhang and p.name.endswith("_F")]
    rev = [p for p in primers if p.overhang and p.name.endswith("_R")]
    if fwd and rev:
        extra = gg_junction_extra_sites(insert, enzyme_name, fwd[-1].overhang, rev[-1].overhang)
    else:
        from core.enzyme_sites import golden_gate_geometry

        geo = golden_gate_geometry(enzyme_name or "")
        syn = [p for p in primers if p.target_start is not None and p.target_end is not None]
        if not geo or not syn:
            return None
        tail_len = 2 + len(geo["site"]) + int(geo["spacer"]) + int(geo.get("overhang_len", 4))
        first = next((p for p in syn if p.target_start == 0), None)
        last = max(syn, key=lambda p: p.target_end or 0, default=None)
        if (first is None or last is None
                or len(first.full_sequence) < tail_len
                or len(last.full_sequence) < tail_len):
            return None
        extra = gg_junction_extra_sites(
            insert, enzyme_name, first.full_sequence[:tail_len], last.full_sequence[:tail_len]
        )
    if not extra:
        return None
    return (f"警告：Golden Gate 引物尾部与插入片段拼接处另形成 {extra} 个 {enzyme_name} "
            "识别位点，酶切会多切；建议更换 overhang 或酶")


def _direction_summary(ends) -> str:
    """把 resolve_restriction_ends 的自动方向判定写成一句用户能看见的话。

    判定成功时 resolve_restriction_ends 不产生任何告警——用户（尤其走
    Gibson 双酶切线性化时）看不出方向识别是否生效，这里补一条结果层说明。
    """
    promoter = ends.hint.get("promoter") if ends.hint else None
    if promoter:
        basis = (f"启动子 {promoter.get('name') or 'promoter'}"
                 f"（{promoter.get('start')}..{promoter.get('end')}，"
                 f"{'负' if str(promoter.get('strand') or '+') == '-' else '正'}链）")
    else:
        evidence = (ends.hint.get("evidence") or []) if ends.hint else []
        names = "、".join(str(e.get("name") or "") for e in evidence[:2] if e.get("name"))
        basis = f"载体表达盒证据（{names}）" if names else "载体表达盒位置"
    strand_text = "负链（-）" if ends.strand == "-" else "正链（+）"
    return (f"方向判定：基因 5′ 端接 {ends.enzyme_5}、3′ 端接 {ends.enzyme_3}，"
            f"按{strand_text}插入（依据：{basis}）")


def _assembly_feasibility_warnings(
    request, assembly, resolved_ends: Optional[RestrictionEnds],
    primers: List[PrimerInfo],
) -> List[str]:
    """双酶切组装可行性自检（限制性克隆 / Gibson 双酶切线性化共用）。

    切点几何由 plan_restriction/apply_plan 保证；这里检查的是「按返回的
    引物做酶切-连接能否真的得到这条构建体」：

    1. 组装走了 MCS 区间回退 → 构建体连接处没有位点，与引物带入的位点
       不对应，酶切-连接复现不出该构建体（此前只有笼统的回退告警）；
    2. 两把酶粘端相同（如 XhoI/SalI 同为 TCGA）或都是平末端 → 连接方向
       不唯一，载体判定的方向没有物理约束，必须测序确认；
    3. 保留位点模式下构建体必须能找到两个完整识别序列、无缝模式下必须
       找不到（位点复原自检）；引物必须带对应的位点（限制性克隆）。

    发现任何一条都写成显式告警，不静默。
    """
    from core.construct_assembly import restriction_site, sticky_overhang_spec
    from core.seq_utils import revcomp as _rc

    warnings: List[str] = []
    e5 = (resolved_ends.enzyme_5 if resolved_ends and resolved_ends.enzyme_5
          else (request.enzyme_5 or request.enzyme or ""))
    e3 = (resolved_ends.enzyme_3 if resolved_ends and resolved_ends.enzyme_3
          else (request.enzyme_3 or request.enzyme or ""))
    if not e5 or not e3:
        return warnings
    if e5 == e3:
        if request.cloning_method == CloningMethod.RESTRICTION:
            warnings.append(
                f"警告：单酶切克隆（{e5}）两端粘端一致，载体极易自连且插入片段正反向随机连接；"
                "建议对线性化载体去磷酸化（CIP/rSAP）并通过菌落 PCR / 测序确认插入方向"
            )
        return warnings

    if not getattr(assembly, "plan_used", True):
        if request.cloning_method == CloningMethod.GIBSON:
            warnings.append(
                f"警告：{e5}/{e3} 无法按双酶切建模（位点缺失或区间无法围出），"
                "构建体与 Gibson 引物同源臂已同步回退至 MCS 区间两端——"
                f"但仅凭 {e5}/{e3} 酶切无法线性化出该边界（无法直接复现该构建体）；"
                "请改用载体序列上真实存在的酶切位点，或按 MCS 边界做反向 PCR 线性化载体")
        else:
            warnings.append(
                f"警告：{e5}/{e3} 无法按双酶切建模（位点缺失或区间无法围出），"
                "构建体是按 MCS 区间替换生成的——连接处没有这两个位点，"
                "按引物引入位点酶切-连接无法复现该构建体；"
                "请改用载体序列上真实存在的酶切位点，或核对导入的载体序列")
        return warnings

    if request.cloning_method == CloningMethod.RESTRICTION:
        pol5, oh5 = sticky_overhang_spec(e5)
        pol3, oh3 = sticky_overhang_spec(e3)
        if oh5 and pol5 == pol3 and oh5 == oh3:
            warnings.append(
                f"警告：{e5} 与 {e3} 的粘端相同（{oh5}），插入片段两种方向都能连接且载体可自连——"
                "载体表达盒判定的方向不构成物理约束，构建完成后请测序确认方向；"
                "如需方向强制，换用粘端不同的酶组合")
        elif not oh5 and not oh3:
            warnings.append(
                f"警告：{e5} 与 {e3} 均为平末端，连接无方向性且效率低——"
                "插入方向完全随机，请测序确认；建议优先选择带粘端的酶组合")

    keep_sites = (True if request.cloning_method == CloningMethod.RESTRICTION
                  else getattr(request, "keep_restriction_sites", True))
    construct = assembly.sequence or ""
    seamless = not keep_sites   # 无缝仅对 Gibson 双酶切线性化有意义；restriction 恒保留位点
    if construct:
        sites_in = [name for name, site in ((e5, restriction_site(e5)),
                                            (e3, restriction_site(e3)))
                    if site and site in construct]
        if keep_sites and not seamless and len(sites_in) < 2:
            warnings.append(
                "警告：构建体中未找到完整的 "
                + "、".join(n for n in (e5, e3) if n not in sites_in)
                + " 识别序列——位点没有正确复原，酶切-连接无法复现该构建体，"
                "请核对载体序列与酶选择")
        elif seamless and sites_in:
            warnings.append(
                f"警告：无缝连接的构建体中仍存在 {'、'.join(sites_in)} 位点序列——"
                "与无缝连接语义矛盾，请核对组装结果")

    if (request.cloning_method == CloningMethod.RESTRICTION and primers
            and keep_sites):
        site5, site3 = restriction_site(e5), restriction_site(e3)
        fwd = next((p for p in primers if p.name.endswith("_F")), None)
        rev = next((p for p in primers if p.name.endswith("_R")), None)
        if (site5 and fwd and site5 not in fwd.sequence.upper()) or \
           (site3 and rev and site3 not in rev.sequence.upper()):
            warnings.append(
                f"警告：克隆引物 5′ 端未携带完整的 {e5}/{e3} 位点——"
                "PCR 产物酶切后无法与载体两端配对连接，请检查引物")
    return warnings
