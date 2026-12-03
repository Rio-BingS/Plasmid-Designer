"""质粒设计全链路审计修复真值回归集（PD1–PD22 + 虚拟湿实验闭环验证）"""

import pytest
from pydantic import ValidationError

from app.design_service import (
    build_restriction_preview,
    generate_genbank_from_result,
    resolve_gibson_insert_pos,
    run_design,
)
from app.map_body_limit import api_body_limit
from app.rate_limit import classify_endpoint
from app.routes.batch_routes import generate_batch_primer_tsv
from app.schemas import DesignRequest, DesignStatus, RestrictionPreviewRequest, RowParams
from app.spreadsheet_parse import parse_spreadsheet
from core.codon_optimizer import CodonOptimizer
from core.construct_assembly import apply_plan, plan_custom_arms, plan_golden_gate
from core.cut_pairs import enumerate_cut_pairs
from core.enzyme_sites import find_enzyme_sites
from core.export_formats import SnapGeneExporter, create_export_data_from_design
from core.plasmid_map.parsers import parse_file
from core.seq_utils import revcomp, translate
from core.vector_library import VectorLibrary


SAMPLE_AA = (
    "MSKGEELFTGVVPILVELDGDVNGHKFSVSGEGEGDATYGKLTLKFICTTGKLPVPWPTLVTTFSYGVQCFSR"
    "YPDHMKQHDFFKSAMPEGYVQERT*"
)


def _circular_equal(a: str, b: str) -> bool:
    a, b = a.upper(), b.upper()
    return len(a) == len(b) and b in (a + a)


def test_pd1_golden_gate_inward_sites_exact_wetlab_and_no_duplication():
    """PD1 (P0-1): 标准内向双 BsaI 目的载体自动提取真实 4nt 粘端、右端不重复 4bp、成品无残留位点"""
    base = "ATGCGTACGTAGCTAGCTAGCTAGCTAGCTAGCTAGCTAGCTAGCTAGCT" * 30
    # 左位点(-): ...CCAT A GAGACC (废片段) GGTCTC C TACG... 右位点(+)
    vec_seq = base[:400] + "CCATAGAGACC" + ("TTTAAACCCGGG" * 10) + "GGTCTCCTACG" + base[400:]
    res = run_design(
        "pd1",
        DesignRequest(
            sequence=SAMPLE_AA[:45] + "*",
            cloning_method="golden_gate",
            enzyme="BsaI",
            vector={"name": "pGGDest", "sequence": vec_seq, "topology": "circular", "features": []},
        ),
    )
    assert res.status == DesignStatus.COMPLETED, res.errors
    cons = res.construct_sequence or ""
    assert not find_enzyme_sites(cons, ["BsaI"], circular=True), "成品不应残留 BsaI 识别位点"
    # 检查右连接点未出现双倍 TACG 重复
    iend = res.insert_end or 0
    assert cons[iend : iend + 4] == "TACG"
    assert cons[iend + 4 : iend + 8] != "TACG"
    # 检查 PCR 引物携带的粘端正是载体真实切出的 CCAT / TACG
    fwd, rev = res.primers[0], res.primers[1]
    assert "CCAT" in (fwd.overhang or "")
    assert revcomp("TACG") in (rev.overhang or "")


def test_pd2_golden_gate_outward_sites_warn_and_single_site_falls_back():
    """PD2 (P0-1): 外向双 BsaI 保留在骨架上时显式告警重切风险；单 BsaI 位点回退 MCS 替换"""
    base = "ATGCGTACGTAGCTAGCTAGCTAGCTAGCTAGCTAGCTAGCTAGCTAGCT" * 30
    vec_outward = base[:400] + "GGTCTCAAATG" + ("TTTAAACCCGGG" * 10) + "GCTTTTGAGACC" + base[400:]
    res_out = run_design(
        "pd2_out",
        DesignRequest(
            sequence=SAMPLE_AA[:40] + "*",
            cloning_method="golden_gate",
            enzyme="BsaI",
            vector={"name": "pGGOut", "sequence": vec_outward, "topology": "circular", "features": []},
        ),
    )
    assert any("重切" in w or "保留在" in w for w in res_out.warnings), res_out.warnings

    warns_single: list[str] = []
    vec_one = base[:400] + "GGTCTCAAATG" + base[400:]
    plan_one = plan_golden_gate(vec_one, "BsaI", "AATG", "GCTT", circular=True, warnings=warns_single)
    assert plan_one is None
    assert any("1 个" in w or "至少" in w for w in warns_single)


@pytest.mark.parametrize("src", ["pcr", "gene_synthesis"])
def test_pd3_gibson_single_site_respects_gibson_site_in_assembly_and_primers(src):
    """PD3 (P0-2): single_site 指定 gibson_site='BamHI' 时组装与引物/合成同源臂均锚定在 BamHI 切点"""
    res = run_design(
        f"pd3_{src}",
        DesignRequest(
            sequence="MKLVAGST*",
            vector_id="pET-28a",
            cloning_method="gibson",
            gibson_linearization="single_site",
            gibson_site="BamHI",
            insert_source=src,
        ),
    )
    assert res.status == DesignStatus.COMPLETED, res.errors
    # pET-28a BamHI GGATCC 在 198..203，cut_fwd = 199 -> insert_start = 200（绝非 XhoI 158）
    assert res.insert_start and res.insert_start >= 198, f"误插到了 {res.insert_start}"


def test_pd4_gibson_double_digest_pcr_primers_anneal_purely_to_gene_template():
    """PD4 (P0-3): Gibson 双酶切 PCR 引物的 sequence 必须 100% 匹配基因模板，不含载体粘端残留"""
    res = run_design(
        "pd4",
        DesignRequest(
            sequence="M" + "KLVAGST" * 10 + "*",
            vector_id="pET-28a",
            cloning_method="gibson",
            gibson_linearization="double_digest",
            enzyme_5="BamHI",
            enzyme_3="XhoI",
            insert_source="pcr",
        ),
    )
    assert res.status == DesignStatus.COMPLETED, res.errors
    gene = (res.cloned_sequence or "").upper()
    gene_rc = revcomp(gene)
    for p in res.primers:
        core = p.sequence.upper()
        assert len(core) >= 18
        assert (core in gene) or (core in gene_rc), f"{p.name} 退火区 {core} 不在基因模板中"


def test_pd5_ncoi_start_codon_frame_handling_on_pet28a():
    """PD5 (P0-4): pET-28a NcoI+XhoI：MA... 裁去 ATGG 无损保框；MK... 显式报 +1 移码警告"""
    res_ma = run_design(
        "pd5_ma",
        DesignRequest(
            sequence="MAKLVAGST*",
            vector_id="pET-28a",
            cloning_method="restriction",
            enzyme_5="NcoI",
            enzyme_3="XhoI",
        ),
    )
    assert res_ma.status == DesignStatus.COMPLETED
    mrna_ma = revcomp(res_ma.construct_sequence or "")
    idx_ma = mrna_ma.find("AAGGAGATATACC")
    assert idx_ma != -1
    cds_from_rbs = mrna_ma[idx_ma + len("AAGGAGATATACC") :]
    assert translate(cds_from_rbs[:27]) == "MAKLVAGST"

    res_mk = run_design(
        "pd5_mk",
        DesignRequest(
            sequence="MKLVAGST*",
            vector_id="pET-28a",
            cloning_method="restriction",
            enzyme_5="NcoI",
            enzyme_3="XhoI",
        ),
    )
    assert any("移码" in w for w in res_mk.warnings), res_mk.warnings


def test_pd6_multi_ndei_backbone_recut_fallback_preserves_insert_atg():
    """PD6 (P0-5): 双 NdeI 载体因骨架重切回退 MCS 替换时，不得提前删掉插入基因的 ATG"""
    vec_2nde = (
        ("ATGCGTACGT" * 20)
        + "CATATG"
        + ("GGGCCC" * 5)
        + "CTCGAG"
        + ("TTTAAA" * 30)
        + "CATATG"
        + ("CCCTTT" * 30)
    )
    res = run_design(
        "pd6",
        DesignRequest(
            sequence="MKLVAGST*",
            cloning_method="restriction",
            enzyme_5="NdeI",
            enzyme_3="XhoI",
            allow_backbone_cuts=False,
            trim_redundant_start=True,
            vector={
                "name": "TwoNde",
                "sequence": vec_2nde,
                "topology": "circular",
                "features": [{"name": "MCS", "type": "MCS", "start": 201, "end": 242, "strand": "+"}],
            },
        ),
    )
    assert not res.start_codon_removed
    assert (res.cloned_sequence or "").startswith("ATG")


def test_pd7_cut_pair_honored_identically_in_preview_and_run_design_for_restriction_and_gibson():
    """PD7 (P0-6): 多切点载体显式选 cut_pair 时，限制性与 Gibson 双酶切均与预览保持完全同源"""
    vf = (
        ("A" * 50)
        + ("TTGACA" + "A" * 17 + "TATAAT" + "A" * 21)
        + ("C" * 20)
        + "GGATCC"
        + ("G" * 180)
        + "GAATTC"
        + ("T" * 40)
        + "GGATCC"
        + ("A" * 300)
    )
    ff = [{"name": "prom", "type": "promoter", "start": 51, "end": 100, "strand": "+"}]
    vec_in = {"name": "FlipVec", "sequence": vf, "topology": "circular", "features": ff}

    for method in ("restriction", "gibson"):
        pv = build_restriction_preview(
            RestrictionPreviewRequest(
                enzymes=["EcoRI", "BamHI"],
                cut_pair=(121, 307),
                direction="auto",
                cloning_method=method,
                insert_length=30,
                vector=vec_in,
            )
        )
        rd = run_design(
            f"pd7_{method}",
            DesignRequest(
                sequence="MKLVAGST*",
                cloning_method=method,
                gibson_linearization="double_digest",
                enzyme_5="EcoRI",
                enzyme_3="BamHI",
                cut_pair=(121, 307),
                allow_backbone_cuts=True,
                insert_direction="auto",
                vector=vec_in,
            ),
        )
        assert rd.status == DesignStatus.COMPLETED, rd.errors
        cds = next(f for f in rd.construct_features if f["type"] == "CDS")
        assert cds["strand"] == pv["strand"] == "+"
        assert rd.final_length == pv["construct_length"] - 30 + len(rd.cloned_sequence or "")


def test_pd8_complex_batch_spreadsheet_row_params_preserve_all_columns():
    """PD8 (P0-7): 复杂批量解析出的线性化、方向、物种三列必须全部进入 RowParams，且未知键报错"""
    csv_bytes = (
        "名称,序列,克隆方法,线性化,酶1,酶2,方向,物种\n"
        "GeneHuman,MSKGEELFTGVVPILVELD*,gibson,单位点,BamHI,,反向,human\n"
    ).encode("utf-8")
    rows = parse_spreadsheet(csv_bytes, ".csv", "amino_acid")
    rp = RowParams(**rows[0]["params"])
    dumped = rp.model_dump(exclude_none=True)
    assert dumped["gibson_linearization"] == "single_site"
    assert dumped["insert_direction"] == "reverse"
    assert dumped["target_species"] == "human"

    with pytest.raises(ValidationError):
        RowParams(unknown_bogus_column="123")


def test_pd9_custom_arms_across_circular_origin_takes_short_arc():
    """PD9 (P0-10): 环状载体跨原点自定义同源臂取短切除弧，不删 98% 主链"""
    import random

    rng = random.Random(42)
    seq = "".join(rng.choice("ATGC") for _ in range(5000))
    plan = plan_custom_arms(seq, seq[4950:4970], seq[20:40], circular=True)
    assert plan.removed_bp == 50
    cons, _, _, _, _ = apply_plan(seq, [], plan, insert="ATGAAAGGGTAA", circular=True)
    assert len(cons) == 5000 - 50 + 12


def test_pd10_api_body_limit_covers_exact_design_and_batch_paths():
    """PD10 (P1-1): POST /api/design 与 /api/design/batch 均受流式请求体体积守卫保护"""
    from app.map_body_limit import BATCH_JSON_BYTES

    assert api_body_limit("/api/design") is not None and api_body_limit("/api/design") > 0
    assert api_body_limit("/api/design/batch") == BATCH_JSON_BYTES


def test_pd11_linear_vector_topology_preserved_across_result_genbank_and_map():
    """PD11 (P1-2): 线性内联载体设计结果保留 linear 拓扑，GenBank 与 MapDocument 均为 linear"""
    from app.map_documents import design_map_document

    lin_seq = ("ATGCGTACGT" * 40) + "GGATCC" + ("TTTTAAAA" * 10) + "GAATTC" + ("CGATCGATCG" * 40)
    res = run_design(
        "pd11",
        DesignRequest(
            sequence="MKLVAGST*",
            cloning_method="restriction",
            enzyme_5="BamHI",
            enzyme_3="EcoRI",
            vector={"name": "LinVec", "sequence": lin_seq, "topology": "linear", "features": []},
        ),
    )
    assert res.status == DesignStatus.COMPLETED
    assert res.topology == "linear"
    gb = generate_genbank_from_result(res)
    parsed = parse_file("LinVec.gb", gb.encode("utf-8"))
    assert parsed.topology == "linear"
    mdoc = design_map_document(res)
    assert mdoc["topology"] == "linear"


def test_pd12_export_formats_construct_full_length_and_snapgene_dna_roundtrip():
    """PD12 (P1-3): create_export_data_from_design 导出完整构建体，SnapGeneExporter 通过 parse_file 往返"""
    res = run_design(
        "pd12",
        DesignRequest(
            sequence="MKLVAGST*",
            vector_id="pET-28a",
            cloning_method="restriction",
            enzyme_5="BamHI",
            enzyme_3="XhoI",
        ),
    )
    ed = create_export_data_from_design(res.model_dump(mode="json"))
    assert ed.sequence == res.construct_sequence
    dna_bytes = SnapGeneExporter.export(ed)
    rec = parse_file("construct.dna", dna_bytes)
    assert rec.sequence == res.construct_sequence
    assert rec.topology == "circular"
    assert len(rec.features) >= len(res.construct_features)

    gb = generate_genbank_from_result(res)
    assert "pd_enzyme" in gb or "BamHI" in gb


def test_pd13_primer_order_tsv_types_row_numbers_and_full_sequence_lengths():
    """PD13 (P1-4): PCR 引物标 Forward/Reverse、行号递增，且所有克隆方法 length == len(full_sequence)"""
    for m_kw in (
        dict(cloning_method="restriction", enzyme_5="BamHI", enzyme_3="XhoI"),
        dict(cloning_method="gibson", gibson_linearization="double_digest", enzyme_5="BamHI", enzyme_3="XhoI"),
        dict(cloning_method="gibson", gibson_linearization="single_site", gibson_site="BamHI"),
        dict(cloning_method="golden_gate", vector_id="pcDNA3.1", enzyme="BsaI"),
    ):
        kw = {"sequence": SAMPLE_AA[:40] + "*", "vector_id": "pET-28a", **m_kw}
        r = run_design("pd13", DesignRequest(**kw))
        for p in r.primers:
            assert p.length == len(p.full_sequence), f"{m_kw} {p.name}: {p.length} != {len(p.full_sequence)}"
            assert p.target_start is None

    r_pcr = run_design(
        "pd13_tsv",
        DesignRequest(sequence=SAMPLE_AA[:40] + "*", vector_id="pET-28a", cloning_method="restriction", enzyme_5="BamHI", enzyme_3="XhoI"),
    )
    tsv = generate_batch_primer_tsv([("GFP", p) for p in r_pcr.primers]).splitlines()
    cols_1 = tsv[1].split("\t")
    cols_2 = tsv[2].split("\t")
    assert cols_1[0] == "1" and cols_1[3] == "Forward"
    assert cols_2[0] == "2" and cols_2[3] == "Reverse"


def test_pd14_fixed_flanks_5bp_kozak_signal_atg_and_degenerate_rejection():
    """PD14 (P1-5): 5bp Kozak 通过校验；信号肽接头不被 NdeI 误裁 ATG；非编码接头不外扩 CDS；简并碱基 422"""
    r_kozak = run_design(
        "pd14_k5",
        DesignRequest(
            sequence="MKLVAGST*",
            upstream_flank="CCACC",
            vector_id="pcDNA3.1",
            cloning_method="restriction",
            enzyme_5="BamHI",
            enzyme_3="EcoRI",
        ),
    )
    assert r_kozak.status == DesignStatus.COMPLETED, r_kozak.errors

    r_sig = run_design(
        "pd14_sig",
        DesignRequest(
            sequence="KLVAGST*",
            upstream_flank="ATGAAAAAACTG",
            vector_id="pET-21a",
            cloning_method="restriction",
            enzyme_5="NdeI",
            enzyme_3="XhoI",
        ),
    )
    assert r_sig.status == DesignStatus.COMPLETED, r_sig.errors
    assert (r_sig.cloned_sequence or "").startswith("ATGAAAAAACTG")

    r_nc = run_design(
        "pd14_nc",
        DesignRequest(
            sequence="MKLVAGST*",
            upstream_flank="GCCACC",
            vector_id="pET-21a",
            cloning_method="restriction",
            enzyme_5="NdeI",
            enzyme_3="XhoI",
        ),
    )
    cds = next(f for f in r_nc.construct_features if f["type"] == "CDS")
    # 负链 pET-21a：非编码 GCCACC 不应让 CDS 扩展到 NdeI 的 ATG
    assert cds["end"] == r_nc.insert_end

    with pytest.raises(ValidationError):
        DesignRequest(sequence="MKLVAGST*", upstream_flank="GCCRCC", cloning_method="restriction", enzyme_5="BamHI", enzyme_3="EcoRI")


def test_pd15_rebase_commercial_enzymes_work_in_primers_and_codon_exclusion():
    """PD15 (P1-6): BsiWI 双酶切与 Esp3I/PaqCI 排除位点正常生效"""
    vec = ("ATGCGTACGT" * 20) + "CGTACG" + ("TTTAAA" * 15) + "GAATTC" + ("CCCGGG" * 20)
    res = run_design(
        "pd15",
        DesignRequest(
            sequence="MKLVAGST" * 5 + "*",
            cloning_method="restriction",
            enzyme_5="BsiWI",
            enzyme_3="EcoRI",
            exclude_enzymes=["Esp3I", "PaqCI"],
            vector={"name": "BsiVec", "sequence": vec, "topology": "circular", "features": []},
        ),
    )
    assert res.status == DesignStatus.COMPLETED, res.errors
    assert not any("忽略未知限制酶" in w for w in res.warnings)


def test_pd16_linear_find_enzyme_sites_no_wraparound_and_enumerate_cut_pairs():
    """PD16 (P1-7): 线性序列不把越界 Type IIS 切点绕回对端，首端 MluCI 正常取粘端，enumerate_cut_pairs 非空"""
    from app.adhoc_vector import overhang_bases

    # 末尾 BsaI (+) 切点落在序列外，线性模式下不应作为有效切割位点返回
    lin_tail_bsai = "AATT" + ("CGTACGTACG" * 10) + "GGTCTC"
    sites = find_enzyme_sites(lin_tail_bsai, ["BsaI", "MluCI"], circular=False)
    assert not [s for s in sites if s["name"] == "BsaI"]
    mlu = [s for s in sites if s["name"] == "MluCI" and s["position"] == 1]
    assert mlu and overhang_bases(lin_tail_bsai, mlu[0], circular=False) == "AATT"

    lin_vec = ("ATGCGTACGT" * 10) + "CGTACG" + ("TTTAAA" * 10) + "GAATTC" + ("CCCGGG" * 10)
    pairs = enumerate_cut_pairs(lin_vec, "BsiWI", "EcoRI", circular=False)
    assert len(pairs) == 1 and pairs[0]["left_cut"] < pairs[0]["right_cut"]


def test_pd17_resolve_gibson_insert_pos_exact_cut_fwd_and_unlisted_unique_site():
    """PD17 (P1-8): pYES2 KpnI (GGTAC^C) 定位在真实 cut_fwd 而非识别位点左端；pET-28a EcoRI 正常定位"""
    from app.vector_library_cache import get_vector_library

    vlib = get_vector_library()
    pyes2 = vlib.get_vector("pYES2")
    pos_kpni = resolve_gibson_insert_pos(
        DesignRequest(sequence="MKLVAGST*", vector_id="pYES2", cloning_method="gibson", gibson_linearization="single_site", gibson_site="KpnI"),
        pyes2,
    )
    assert pyes2.sequence[pos_kpni - 5 : pos_kpni + 1] == "GGTACC"

    pet28 = vlib.get_vector("pET-28a")
    pos_ecori = resolve_gibson_insert_pos(
        DesignRequest(sequence="MKLVAGST*", vector_id="pET-28a", cloning_method="gibson", gibson_linearization="single_site", gibson_site="EcoRI"),
        pet28,
    )
    assert pet28.sequence[pos_ecori - 1 : pos_ecori + 5] == "GAATTC"


def test_pd18_gene_synthesis_protocol_and_ultrashort_template_rejection():
    """PD18 (P1-9): 全基因合成方案不要求模板 DNA 做 PCR；超短序列 (<15bp) 明确报错"""
    res_syn = run_design(
        "pd18_syn",
        DesignRequest(
            sequence=SAMPLE_AA[:45] + "*",
            vector_id="pET-28a",
            insert_source="gene_synthesis",
            cloning_method="restriction",
            enzyme_5="BamHI",
            enzyme_3="XhoI",
        ),
    )
    assert res_syn.status == DesignStatus.COMPLETED
    assert "模板DNA" not in (res_syn.clone_protocol or "")
    assert "寡核苷酸" in (res_syn.clone_protocol or "") or "oligo" in (res_syn.clone_protocol or "").lower()

    for src in ("pcr", "gene_synthesis"):
        r_short = run_design(
            f"pd18_short_{src}",
            DesignRequest(sequence="M", cloning_method="golden_gate", enzyme="BsaI", insert_source=src),
        )
        assert r_short.status == DesignStatus.FAILED


def test_pd19_parse_spreadsheet_rate_limit_not_shadowed_by_batch():
    """PD19 (P1-10): /api/design/batch/parse-spreadsheet 归入 upload 档而非 batch 档"""
    assert classify_endpoint("POST", "/api/design/batch/parse-spreadsheet") == "upload"
    assert classify_endpoint("POST", "/api/design/batch") == "batch"


def test_pd20_codon_optimizer_auto_avoids_cloning_enzymes_stop_cai_and_species_guard():
    """PD20 (P2-1): 密码子优化自动避让本次克隆酶、短肽终止符用 TAA 且不降 CAI、未知物种不误撞 CHO"""
    res = run_design(
        "pd20_auto",
        DesignRequest(
            sequence="M" + "GDP" * 15 + "EF" * 10 + "*",
            cloning_method="restriction",
            enzyme_5="BamHI",
            enzyme_3="EcoRI",
        ),
    )
    assert res.status == DesignStatus.COMPLETED
    assert "GAATTC" not in (res.cloned_sequence or "")
    assert "GGATCC" not in (res.cloned_sequence or "")

    opt = CodonOptimizer("ecoli")
    r_stop = opt.optimize("MKLVAGST*")
    r_nostop = opt.optimize("MKLVAGST")
    assert r_stop.dna_sequence.endswith("TAA")
    assert abs(r_stop.cai - r_nostop.cai) < 1e-6

    with pytest.raises(ValueError):
        CodonOptimizer("trichoderma")


def test_pd21_gibson_no_false_cleavage_warning_and_hindiii_saci_not_same_overhang():
    """PD21 (P2-2): Gibson 双酶切不误报酶切插入片段；HindIII(5')+SacI(3') 不误报同粘端；单酶切告警自连"""
    r_gib = run_design(
        "pd21_gib",
        DesignRequest(
            sequence="ATGGCTGCTGGATCCGCTGCTGAATTCGCTGCTTAA",
            sequence_type="dna",
            optimize_codons=False,
            cloning_method="gibson",
            gibson_linearization="double_digest",
            enzyme_5="BamHI",
            enzyme_3="EcoRI",
        ),
    )
    assert not any("切断插入片段" in w for w in r_gib.warnings)

    r_hs = run_design(
        "pd21_hs",
        DesignRequest(
            sequence="MKLVAGST" * 4 + "*",
            vector_id="pUC19",
            cloning_method="restriction",
            enzyme_5="HindIII",
            enzyme_3="SacI",
        ),
    )
    assert not any("粘端相同" in w for w in r_hs.warnings)

    r_single = run_design(
        "pd21_single",
        DesignRequest(
            sequence="MKLVAGST" * 4 + "*",
            vector_id="pET-28a",
            cloning_method="restriction",
            enzyme="BamHI",
        ),
    )
    assert any("方向" in w or "自连" in w for w in r_single.warnings)


def test_pd22_builtin_vector_yaml_metadata_and_overhang_integrity():
    """PD22 (P2-4): 内置载体库 YAML 粘端、标签与推荐克隆方案与真实序列一致"""
    from pathlib import Path

    vlib = VectorLibrary()
    vlib.load_from_directory(str(Path(__file__).resolve().parents[1] / "data" / "vectors"))
    for v in vlib.list_vectors():
        if v.mcs:
            for s in v.mcs.sites:
                if s.enzyme_name == "NotI":
                    assert s.overhang == "GGCC"
                if s.enzyme_name == "NdeI":
                    assert s.overhang == "TA"
        if v.id in ("pET-21a", "pET-28a"):
            for el in v.elements:
                if el.name == "RBS" and 140 <= el.start <= 350:
                    assert el.strand == "-"
