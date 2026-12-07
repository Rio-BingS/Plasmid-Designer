"""波次 W1 回归测试：
1. 目的基因模式（cds_target）在线性参考首尾越界钳制与环状负链多段 join 裁剪最短弧包络；
2. Golden Gate 全基因合成 oligo 一步法直接包含两侧 Type IIS 酶切盒与 4nt 粘端。
"""

import pytest

from app.design_service import run_design
from app.schemas import CloningMethod, DesignRequest, DesignStatus, SequenceType
from core.sanger.cds_extract import prepare_scope_mode
from core.seq_utils import revcomp
from core.vector_library import MCS, Vector, VectorElement, ElementType


def _rand_like_dna(length: int) -> str:
    motif = "ATGCGTACCTGATCGATCGTAGCTAGCTAGCGATCG"
    return (motif * ((length // len(motif)) + 2))[:length]


def test_prepare_scope_mode_linear_near_ends_no_wrap():
    """线性参考上靠近首端/末端的 CDS，接合区 ±30bp 必须钳制到 [1, L] 而不得折回另一端。"""
    seq = _rand_like_dna(2000)
    feats = [
        {"name": "NearStart", "type": "CDS", "start": 10, "end": 120, "strand": "+"},
        {"name": "NearEnd", "type": "CDS", "start": 1900, "end": 1995, "strand": "+"},
    ]
    _, _, scope_start, circ_s = prepare_scope_mode(
        seq, feats, "NearStart", [], explicit_name="NearStart", circular=False
    )
    assert circ_s is False
    assert scope_start.ranges == [(10, 120)]
    for a, b in scope_start.merged_ranges():
        assert 1 <= a <= b <= 150, f"线性首端 CDS 接合区误折回末端: {scope_start.merged_ranges()}"

    _, _, scope_end, circ_e = prepare_scope_mode(
        seq, feats, "NearEnd", [], explicit_name="NearEnd", circular=False
    )
    assert circ_e is False
    assert scope_end.ranges == [(1900, 1995)]
    for a, b in scope_end.merged_ranges():
        assert 1870 <= a <= b <= 2000, f"线性末端 CDS 接合区误折回首端: {scope_end.merged_ranges()}"


def test_prepare_scope_mode_linear_over_max_ref_clamps_window():
    """超长线性参考触发取窗裁剪时，近首端 CDS 窗口不得跨首尾取模拼入末端序列。"""
    seq = "A" * 500 + "C" * 3500 + "G" * 1000
    feats = [{"name": "HeadGene", "type": "CDS", "start": 20, "end": 320, "strand": "+"}]
    win, feats_out, scope, circ = prepare_scope_mode(
        seq, feats, "HeadGene", [], explicit_name="HeadGene", circular=False, max_ref_bp=2000
    )
    assert circ is False
    # flank = 1500 -> [1, 1820]
    assert len(win) == 1820
    assert win == seq[:1820]
    assert "G" not in win
    assert scope.ranges == [(20, 320)]
    assert any(f.get("analysis_target") for f in feats_out)


def test_prepare_scope_mode_circular_minus_join_crop_keeps_all_exons():
    """环状超长质粒上负链多外显子 complement(join(2100..2300, 2500..2800))：
    parts 按转录方向排为 [(2500,2800), (2100,2300)]，裁剪窗口必须覆盖 [2100, 2800] 正向短弧。
    """
    L = 10000
    seq = _rand_like_dna(L)
    feats = [
        {
            "name": "MinusJoined",
            "type": "CDS",
            "start": 2500,
            "end": 2800,
            "strand": "-",
            "feature_id": "mj1",
            "segment_index": 0,
            "segment_count": 2,
        },
        {
            "name": "MinusJoined",
            "type": "CDS",
            "start": 2100,
            "end": 2300,
            "strand": "-",
            "feature_id": "mj1",
            "segment_index": 1,
            "segment_count": 2,
        },
    ]
    win, feats_out, scope, circ = prepare_scope_mode(
        seq, feats, "MinusJoined", [], explicit_name="MinusJoined", circular=True, max_ref_bp=5000
    )
    assert circ is False
    # 最短弧 [2100, 2800] (701 bp) + 左右 1500 bp 侧翼 = 3701 bp
    assert len(win) == 3701
    assert len(scope.ranges) == 2
    target_feats = [f for f in feats_out if f.get("analysis_target")]
    assert len(target_feats) == 2


def test_prepare_scope_mode_circular_origin_wrapping_join_crop():
    """环状超长质粒跨原点 join(9800..10000, 1..250) 裁剪取跨原点短弧，两段均完整保留。"""
    L = 10000
    seq = _rand_like_dna(L)
    feats = [
        {
            "name": "WrapGene",
            "type": "CDS",
            "start": 9800,
            "end": 10000,
            "strand": "+",
            "feature_id": "wg1",
            "segment_index": 0,
            "segment_count": 2,
        },
        {
            "name": "WrapGene",
            "type": "CDS",
            "start": 1,
            "end": 250,
            "strand": "+",
            "feature_id": "wg1",
            "segment_index": 1,
            "segment_count": 2,
        },
    ]
    win, feats_out, scope, circ = prepare_scope_mode(
        seq, feats, "WrapGene", [], explicit_name="WrapGene", circular=True, max_ref_bp=5000
    )
    assert circ is False
    # 跨原点弧长 201 + 250 = 451 bp，两侧 1500 bp -> 3451 bp
    assert len(win) == 3451
    # 旋转进线性窗口后两段在原点接上，合并为连续或相邻两段，总长恒为 451 bp
    total_cds_bp = sum(e - s + 1 for s, e in scope.ranges)
    assert total_cds_bp == 451
    assert len([f for f in feats_out if f.get("analysis_target")]) == 2


@pytest.mark.parametrize(
    "enzyme,site_f,spacer_len",
    [
        ("BsaI", "GGTCTC", 1),
        ("BbsI", "GAAGAC", 2),
    ],
)
def test_golden_gate_one_step_synthesis_reassembles_and_aligns_with_construct(
    monkeypatch, enzyme, site_f, spacer_len
):
    """Golden Gate 全基因合成一步法：
    1) oligo 重建分子精确等于 GG + site + spacer_f + oh5 + insert + oh3 + rc(spacer_r) + rc(site) + CC；
    2) 在真实内向 Type IIS 目的载体上通过构建体定位自检（无「无法定位」警告），无多余 _F/_R 扩增引物。
    """
    import app.design_service as ds

    # 构造含一对标准内向（左负链、右正链）Type IIS 位点的环状目的载体：
    # 左切点在负链：top strand 呈现 oh5 + spacer + rc(site_f)（识别位点落入中间切除区）
    # 右切点在正链：top strand 呈现 site_f + spacer + oh3（识别位点落入中间切除区）
    oh5, oh3 = "AATG", "GCTT"
    sp_vec = "A" * spacer_len
    left_flank = "GCTAGCTAGCATGCATGCAT" * 20
    stuffer = "TTTAAACCCGGGTTTAAACCCGGG"
    right_flank = "CGATCGATCGTACGTACGTA" * 20
    backbone = (
        left_flank
        + oh5
        + sp_vec
        + revcomp(site_f)
        + stuffer
        + site_f
        + sp_vec
        + oh3
        + right_flank
    )
    mcs_start = len(left_flank) + 1
    mcs_end = len(left_flank) + 4 + spacer_len + len(site_f) + len(stuffer) + len(site_f) + spacer_len + 4
    vec = Vector(
        id=f"dest_{enzyme.lower()}",
        name=f"pDest-{enzyme}",
        sequence=backbone,
        vector_type="expression",
        host=["E. coli"],
        antibiotic_resistance=["Ampicillin"],
        copy_number="high",
        mcs=MCS(start=mcs_start, end=mcs_end, sites=[]),
        elements=[
            VectorElement(
                name="T7_promoter",
                element_type=ElementType.PROMOTER,
                start=len(left_flank) - 30,
                end=len(left_flank) - 10,
                strand="+",
                sequence="",
            )
        ],
        description="Golden Gate destination vector",
    )

    class _FakeLib:
        def get_vector(self, vid):
            return vec if vid == vec.id else None

    monkeypatch.setattr(ds, "get_vector_library", lambda: _FakeLib())

    insert = (
        "ATGAAAGGCCTGTTCGATAAACCGGTTGCGCGTCTGAAAGAACTGTTTAAC"
        "GGCCATACCGTGAAACTGGATCCGTTTGCGCAGAAACTGGGC"
    )
    req = DesignRequest(
        sequence=insert,
        sequence_type=SequenceType.DNA,
        sequence_name="ggSyn",
        vector_id=vec.id,
        cloning_method=CloningMethod.GOLDEN_GATE,
        enzyme=enzyme,
        insert_source="gene_synthesis",
        optimize_codons=False,
    )
    res = run_design("w1_gg_syn", req)
    assert res.status == DesignStatus.COMPLETED, res.errors
    assert len(res.primers) >= 2 and len(res.primers) % 2 == 0
    assert not any(p.name.endswith(("_F", "_R")) for p in res.primers)
    assert not any("无法在构建体序列上定位" in w for w in res.warnings), res.warnings
    assert any("Golden Gate 首尾 oligo" in w for w in res.warnings), res.warnings
    assert "酶切盒" in (res.clone_protocol or "")

    # 按 oligo 坐标重建双链分子顶链
    mol_len = max(p.target_end for p in res.primers if p.target_end is not None)
    buf = [""] * mol_len
    for idx, p in enumerate(res.primers):
        seg = p.full_sequence.upper() if idx % 2 == 0 else revcomp(p.full_sequence.upper())
        for j, ch in enumerate(seg):
            buf[(p.target_start or 0) + j] = ch
    molecule = "".join(buf)

    box_len = 2 + len(site_f) + spacer_len
    assert molecule.startswith("GG" + site_f)
    assert molecule.endswith(revcomp(site_f) + "CC")
    # 剥去两端外侧酶切盒后恰为 oh5 + insert + oh3，且完整落在成品构建体中
    cleaved_core = molecule[box_len:-box_len]
    assert cleaved_core == oh5 + insert + oh3
    assert cleaved_core in res.construct_sequence
