"""Gibson 双酶切线性化引物的内容级正确性（第三轮审计 P1）

修复前反向引物同源臂取自左切点下游（被切除的废片段内部），在线性化
载体上无处退火；负链装配（pET-28a 表达盒在负链）时片段基因还是正向的，
照引物做出来的构建体与设计图（负链）矛盾。本文件用**内容级**断言锁死：

- 两臂分别锚定左切点上游 / 右切点下游（跨原点时绕回）；
- 片段基因取向与构建体 CDS 链向一致（负链装配 = head + revcomp(基因) + tail）；
- 无缝（keep_sites=False）时臂锚定外扩后的切点、无位点残留。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.design_service import (  # noqa: E402
    CloningMethod, _mcs_window, ensure_vector_backbone, get_vector_library,
    run_design,
)
from app.routes.models import DesignRequest, DesignStatus  # noqa: E402
from core.construct_assembly import plan_restriction  # noqa: E402
from core.primer_designer import PrimerDesigner  # noqa: E402
from core.seq_utils import revcomp  # noqa: E402

AA = "M" + "EKT" * 20
ARM = 20
FILLER = "ACGTTGCAAGGCTATCCTAGG"
GENE = "ATGGGCTAATTCCGGATCAAAGTCCATTTGAC"


def _request(**over) -> DesignRequest:
    payload = {
        "sequence": AA, "sequence_type": "amino_acid", "vector_id": "pET-28a",
        "cloning_method": CloningMethod.GIBSON, "enzyme_5": "NdeI",
        "enzyme_3": "XhoI",
    }
    payload.update(over)
    return DesignRequest(**payload)


def _pet28a():
    vector = get_vector_library().get_vector("pET-28a")
    return vector, ensure_vector_backbone(vector)


def _pet28a_plan(backbone, vector, keep_sites=True):
    """与 run_design 内部重算完全同参的 plan（pET-28a 上解析后酶 == 原始酶）"""
    return plan_restriction(
        backbone, "NdeI", "XhoI", window=_mcs_window(vector), circular=True,
        warnings=[], join="gibson", keep_sites=keep_sites)


def _insert_cds(result):
    return next(f for f in result.construct_features if f["type"] == "CDS"
                and "designed insert" in (f.get("description") or "").lower())


def test_arms_anchor_both_junctions_on_pet28a():
    """双酶切引物：F 臂 = 左切点上游、R 臂 = 右切点下游的互补链。
    修复前 R 臂错取左切点下游（被切除区域），实测值为 AAGCTTGCGGCCGCACTCGA"""
    vector, backbone = _pet28a()
    plan = _pet28a_plan(backbone, vector)
    assert plan.left_cut < plan.right_cut          # 确实切走了一段（非单点）
    result = run_design("gdp_arm", _request())
    assert result.status == DesignStatus.COMPLETED, result.errors
    fwd, rev = result.primers[0], result.primers[1]
    L, R = plan.left_cut, plan.right_cut
    assert fwd.overhang.upper() == backbone[L - ARM:L] + plan.head
    assert rev.overhang.upper() == revcomp(backbone[R:R + ARM]) + revcomp(plan.tail)
    # 审计实证的错误来源（左切点下游 = 废片段内部）绝不允许再出现
    assert not rev.overhang.upper().startswith(revcomp(backbone[L:L + ARM]))
    assert rev.overhang.upper().startswith("GGTGCCGCGCGGCAGCCATA")   # 探针推导的精确值


def test_minus_strand_fragment_matches_construct_strand():
    """pET-28a 负链装配：构建体 CDS 在负链，PCR 片段基因必须是反向互补
    （overhang 末尾带位点残留，引物退火区 sequence 严格匹配基因模板本身）"""
    vector, backbone = _pet28a()
    plan = _pet28a_plan(backbone, vector)
    assert plan.insert_reverse is True
    result = run_design("gdp_minus", _request())
    assert result.status == DesignStatus.COMPLETED, result.errors
    cds = _insert_cds(result)
    assert cds["strand"] == "-"
    gene_rc = revcomp(result.cloned_sequence)   # 克隆工作序列（位点 ATG 已裁）
    fwd, rev = result.primers[0], result.primers[1]
    # 片段 = head(TCGAG) + revcomp(基因) + tail(CA)：head/tail 在 overhang，退火区 100% 匹配基因模板
    assert fwd.overhang.upper().endswith(plan.head)
    assert gene_rc.startswith(fwd.sequence.upper())
    assert rev.overhang.upper().endswith(revcomp(plan.tail))
    rc_rev = revcomp(rev.sequence.upper())
    assert gene_rc.endswith(rc_rev)


def test_forward_assembly_arms_and_body_unit():
    """正链装配（合成载体，NdeI 切点在前）：臂锚定两侧切点、基因正向进片段"""
    bb = FILLER * 5 + "CATATG" + FILLER * 3 + "CTCGAG" + FILLER * 5
    plan = plan_restriction(bb, "NdeI", "XhoI", window=None, circular=True,
                            warnings=[], join="gibson")
    assert plan is not None and plan.insert_reverse is False
    fragment = plan.fragment(GENE)          # head + 基因 + tail
    pair = PrimerDesigner().design_gibson_primers(
        fragment, bb, plan.left_cut, plan.right_cut,
        homology_arm=ARM, primer_name="g")
    assert pair.forward.overhang == bb[plan.left_cut - ARM:plan.left_cut]
    assert pair.reverse.overhang == revcomp(bb[plan.right_cut:plan.right_cut + ARM])
    assert pair.forward.sequence.startswith(plan.head)
    assert GENE.startswith(pair.forward.sequence[len(plan.head):])


def test_seamless_double_digest_arms_anchor_expanded_cuts():
    """无缝（keep_sites=False）：臂锚定外扩后的切点，片段无位点残留"""
    vector, backbone = _pet28a()
    plan = _pet28a_plan(backbone, vector, keep_sites=False)
    assert plan.head == "" and plan.tail == ""
    result = run_design("gdp_seam", _request(keep_restriction_sites=False))
    assert result.status == DesignStatus.COMPLETED, result.errors
    fwd, rev = result.primers[0], result.primers[1]
    assert fwd.overhang.upper() == backbone[plan.left_cut - ARM:plan.left_cut]
    assert rev.overhang.upper() == revcomp(
        backbone[plan.right_cut:plan.right_cut + ARM])
    # 无缝 + 负链：片段直接以 revcomp(基因) 开头
    assert fwd.sequence.upper().startswith(
        revcomp(result.cloned_sequence)[:8])


def test_homology_arm_wraps_origin():
    """左切点靠近原点时正向臂绕回载体尾部（环状切片，不再截短）。
    NdeI 切点 2 在前、XhoI 在 ~28：短方向为 2→28，左切点 = 2"""
    bb = "CATATG" + FILLER + "CTCGAG" + FILLER * 4 + "TTACC"
    plan = plan_restriction(bb, "NdeI", "XhoI", window=None, circular=True,
                            warnings=[], join="gibson")
    assert plan is not None and plan.left_cut == 2
    pair = PrimerDesigner().design_gibson_primers(
        GENE, bb, plan.left_cut, plan.right_cut, homology_arm=ARM,
        primer_name="g", circular=True)
    assert pair.forward.overhang == bb[-18:] + bb[:2]   # 20bp 跨原点


def test_gibson_double_digest_mcs_fallback_anchors_both_mcs_boundaries():
    """KNOWN_ISSUES #2：Gibson 双酶切所选酶不在载体上（如 KpnI/PstI 不在 pET-28a 上）
    导致组装回退 MCS 区间替换时，正向/反向引物同源臂及全基因合成 oligo 必须同步锚定
    MCS 左右边界（cut_start / cut_end），反向臂不得落进已被切除的 MCS 内部片段。"""
    vector, backbone = _pet28a()
    cut_start = vector.mcs.start - 1
    cut_end = vector.mcs.end
    assert cut_end > cut_start

    # 1) PCR 引物模式
    res_pcr = run_design("gdp_mcs_fb_pcr", _request(
        enzyme_5="KpnI", enzyme_3="PstI", insert_source="pcr",
    ))
    assert res_pcr.status == DesignStatus.COMPLETED, res_pcr.errors
    fwd, rev = res_pcr.primers[0], res_pcr.primers[1]
    assert fwd.overhang.upper() == backbone[cut_start - ARM:cut_start]
    assert rev.overhang.upper() == revcomp(backbone[cut_end:cut_end + ARM])
    # 扩增产物全序列（左臂 + 基因 + 右臂）必须在回退构建体上完整连续出现
    expected_amplicon = (
        backbone[cut_start - ARM:cut_start]
        + res_pcr.cloned_sequence.upper()
        + backbone[cut_end:cut_end + ARM]
    )
    assert expected_amplicon in res_pcr.construct_sequence.upper()
    assert any("MCS 区间" in w and "复现该构建体" in w for w in res_pcr.warnings)

    # 2) 全基因合成 oligo 模式
    res_syn = run_design("gdp_mcs_fb_syn", _request(
        enzyme_5="KpnI", enzyme_3="PstI", insert_source="gene_synthesis",
    ))
    assert res_syn.status == DesignStatus.COMPLETED, res_syn.errors
    cons_up = res_syn.construct_sequence.upper()
    cons_rc = revcomp(cons_up)
    for oligo in res_syn.primers:
        seq = oligo.full_sequence.upper()
        assert seq in cons_up or seq in cons_rc, f"{oligo.name} 未命中回退构建体"

