"""密码子优化进阶算法测试（ALGORITHM_ROADMAP #2 / #3 / #6 扩展）：

1. #6 扩展 — 全基因组 (genomic) vs 高表达参考基因子集 (high_expression) 双模式：
   - 四物种高表达表完整性、NCBI RefSeq 溯源、同义家族求和 = 1.00；
   - E. coli 高表达模式 Phe 偏好翻转为 TTC > TTT（Sharp & Li 1987），与全基因组模式区分；
   - 缓存键隔离与表文件编辑自动失效。
2. #2 — 宿主 tRNA 适应度 (tAI) 与局部翻译速度协调 (Codon Harmonization)：
   - 四物种 tRNA 权重表溯源、61 有义密码子覆盖及细菌 tRNA-Ile(CAT) lysidine 区分；
   - harmonize 模式保持氨基酸翻译严格一致、避让正反链酶切位点与 poly-X，
     同时均衡同工 tRNA 分配并支持野生型源 CDS 跨宿主局部速度曲线拟合。
3. #3 — 可选 ViennaRNA / MIT Turner 2004 5' TIR 最小自由能 (MFE) 折叠评估：
   - MIT 许可守卫（viennarna 不进入 requirements*.in）；
   - 未安装 ViennaRNA 时的 turner_5p 降级分支与强 5' 发夹告警；
   - 安装 ViennaRNA 时的全序列 + 5' 双指标输出与 MAX_MFE_NT 长度上限保护；
   - run_design 与复杂批量 Excel 参数列端到端闭环。
"""

from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from app.cache import cache
from app.design_service import run_design
from app.schemas import CloningMethod, DesignRequest, SequenceType
from app.spreadsheet_parse import generate_template_xlsx, parse_spreadsheet
from core import rna_fold
from core.codon_optimizer import CodonOptimizer, resolve_codon_table_file, translate_dna
from core.seq_utils import CODON_TO_AA, revcomp
from core.trna_adaptiveness import (
    build_host_adaptiveness_map,
    calculate_harmony_index,
    calculate_tai,
    load_trna_weights,
    local_speed_profile,
    trna_table_fingerprint,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
HIGH_EXPR_DIR = REPO_ROOT / "data" / "codon_tables" / "high_expression"
TRNA_DIR = REPO_ROOT / "data" / "trna_tables"

EXPECTED_SPECIES = {
    "Human": 9606,
    "CHO": 10029,
    "Yeast": 4932,
    "Ecoli_K12": 316407,
}

FAMILIES = {
    "F": ["TTT", "TTC"],
    "L": ["TTA", "TTG", "CTT", "CTC", "CTA", "CTG"],
    "I": ["ATT", "ATC", "ATA"],
    "M": ["ATG"],
    "V": ["GTT", "GTC", "GTA", "GTG"],
    "S": ["TCT", "TCC", "TCA", "TCG", "AGT", "AGC"],
    "P": ["CCT", "CCC", "CCA", "CCG"],
    "T": ["ACT", "ACC", "ACA", "ACG"],
    "A": ["GCT", "GCC", "GCA", "GCG"],
    "Y": ["TAT", "TAC"],
    "Stop": ["TAA", "TAG", "TGA"],
    "W": ["TGG"],
    "H": ["CAT", "CAC"],
    "Q": ["CAA", "CAG"],
    "N": ["AAT", "AAC"],
    "K": ["AAA", "AAG"],
    "D": ["GAT", "GAC"],
    "E": ["GAA", "GAG"],
    "C": ["TGT", "TGC"],
    "R": ["CGT", "CGC", "CGA", "CGG", "AGA", "AGG"],
    "G": ["GGT", "GGC", "GGA", "GGG"],
}


# ==================== 1. 高表达参考子集双模式 (#6 扩展) ====================

@pytest.mark.parametrize("name,taxid", list(EXPECTED_SPECIES.items()))
def test_high_expression_tables_provenance_and_normalization(name: str, taxid: int):
    path = HIGH_EXPR_DIR / f"{name}.yaml"
    assert path.is_file(), f"缺少高表达密码子表: {path}"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["taxonomy_id"] == taxid
    assert data.get("profile") == "high_expression"
    prov = str(data.get("data_provenance", ""))
    assert f"ncbi:refseq_high_expr:{taxid}" in prov and "fetched" in prov

    for aa, codons in FAMILIES.items():
        vals = [float(data[c]) for c in codons]
        assert math.isclose(sum(vals), 1.0, abs_tol=1e-6), f"{name} {aa} 求和 {sum(vals)} != 1.00"


def test_ecoli_high_expression_flips_phe_to_ttc_and_diverges_from_genomic():
    """Sharp & Li (1987) 经典特征：大肠杆菌全基因组 TTT > TTC，而高表达核糖体基因集 TTC 显著高于 TTT。"""
    opt_gen = CodonOptimizer("ecoli", profile="genomic")
    opt_he = CodonOptimizer("ecoli", profile="high_expression")
    assert opt_gen.codon_table_used == "Ecoli_K12"
    assert opt_he.codon_table_used == "Ecoli_K12:high_expression"
    assert opt_gen.codon_freq["TTT"] > opt_gen.codon_freq["TTC"]
    assert opt_he.codon_freq["TTC"] > opt_he.codon_freq["TTT"]

    # 在延伸区富含 Phe 的蛋白上，高表达模式应主要选用 TTC
    aa = "MKVLA" * 5 + "F" * 16 + "GAVLK" * 3
    res_gen = opt_gen.optimize(aa, gc_target=(0.35, 0.65))
    res_he = opt_he.optimize(aa, gc_target=(0.35, 0.65))
    assert translate_dna(res_gen.dna_sequence) == aa
    assert translate_dna(res_he.dna_sequence) == aa

    codons_he = [res_he.dna_sequence[i:i + 3] for i in range(0, len(res_he.dna_sequence), 3)]
    codons_gen = [res_gen.dna_sequence[i:i + 3] for i in range(0, len(res_gen.dna_sequence), 3)]
    assert codons_he.count("TTC") > codons_gen.count("TTC")


# ==================== 2. tRNA 权重表与 Codon Harmonization (#2) ====================

@pytest.mark.parametrize("name,taxid", list(EXPECTED_SPECIES.items()))
def test_trna_tables_provenance_and_61_sense_codons(name: str, taxid: int):
    path = TRNA_DIR / f"{name}.yaml"
    assert path.is_file(), f"缺少 tRNA 权重表: {path}"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["taxonomy_id"] == taxid
    assert int(data["total_trna_genes"]) >= 75
    prov = str(data.get("data_provenance", ""))
    assert f"ncbi:refseq_trnascan:{taxid}" in prov

    tai_w, rel_w = load_trna_weights(name)
    assert len(tai_w) == 61 and len(rel_w) == 61
    for codon, aa in CODON_TO_AA.items():
        if aa == "*":
            continue
        assert 0.0 < tai_w[codon] <= 1.0
        assert 0.0 < rel_w[codon] <= 1.0


def test_ecoli_trna_separates_ile_lysidine_cat_from_met_cat():
    data = yaml.safe_load((TRNA_DIR / "Ecoli_K12.yaml").read_text(encoding="utf-8"))
    aa_ac = data["aa_anticodon_counts"]
    assert aa_ac.get("I:CAT", 0) >= 1, "大肠杆菌须识别出 lysidine 修饰的 tRNA-Ile(CAT)"
    assert aa_ac.get("M:CAT", 0) >= 4


def test_harmonization_balances_isoacceptors_and_respects_hard_constraints():
    aa = (
        "MKVLWAALLTFLGCAATSGSQAPDRRNRLALASLLRLQGVSSVQIRCRDSDMNADADATIRR"
        "LEKQLAELEKQLAELEKQLAEVGGLVGGLVGGLV"
    )
    opt = CodonOptimizer("ecoli", profile="genomic")
    res_max = opt.optimize(aa, avoid_motifs=["GGTCTC"], gc_target=(0.40, 0.60), strategy="max_cai")
    res_harm = opt.optimize(aa, avoid_motifs=["GGTCTC"], gc_target=(0.40, 0.60), strategy="harmonize")

    assert translate_dna(res_harm.dna_sequence) == aa
    # 正反链 BsaI 必须全部避让，且无 >=4 同聚物
    assert "GGTCTC" not in res_harm.dna_sequence
    assert revcomp("GGTCTC") not in res_harm.dna_sequence
    for nt in "ATGC":
        assert nt * 4 not in res_harm.dna_sequence
    assert 0.40 <= res_harm.gc_content <= 0.60

    # Harmonize 在延伸区主动轮换同工 tRNA，而非单一最高频密码子垄断（例如 Leu 不全为 CTG）
    post_harm = [res_harm.dna_sequence[i * 3:(i + 1) * 3] for i in range(20, len(aa)) if aa[i] == "L"]
    post_max = [res_max.dna_sequence[i * 3:(i + 1) * 3] for i in range(20, len(aa)) if aa[i] == "L"]
    assert len(set(post_harm)) > len(set(post_max))
    assert res_harm.tai is not None and 0.2 < res_harm.tai <= 1.0
    assert res_harm.harmony_index is not None and 0.5 <= res_harm.harmony_index <= 1.0
    assert res_harm.harmony_index >= (res_max.harmony_index or 0.0)


def test_cross_species_source_dna_harmonization_matches_local_speed_profile():
    """给定带明显慢速连接区的源物种野生型 CDS 时，harmonize 比 max_cai 更忠实保留局部翻译速度谷值。"""
    # 构造大肠杆菌野生型 CDS：两端高速区 + 中部结构域连接区（第 25~38 位使用次优慢速密码子）
    fast_block = "CTG" * 12 + "GAA" * 6 + "GGT" * 6   # 24 aa 高适应度
    slow_linker = "TTA" * 6 + "GGA" * 6 + "AGA" * 2   # 14 aa 慢速折叠区
    tail_block = "CTG" * 10 + "GAA" * 6 + "GCT" * 6   # 22 aa 高适应度
    wt_ecoli_dna = "ATG" + fast_block + slow_linker + tail_block
    aa = translate_dna(wt_ecoli_dna)

    ecoli_opt = CodonOptimizer("ecoli")
    human_opt = CodonOptimizer("human")
    src_adapt = build_host_adaptiveness_map(ecoli_opt.codon_freq, ecoli_opt.family_rel_tai)
    dst_adapt = build_host_adaptiveness_map(human_opt.codon_freq, human_opt.family_rel_tai)
    src_prof = local_speed_profile(wt_ecoli_dna, src_adapt, window=10)

    res_max = human_opt.optimize(aa, gc_target=(0.35, 0.70), strategy="max_cai")
    res_harm = human_opt.optimize(
        aa,
        gc_target=(0.35, 0.70),
        strategy="harmonize",
        source_dna=wt_ecoli_dna,
        source_species="ecoli",
    )
    assert translate_dna(res_harm.dna_sequence) == aa
    hi_max = calculate_harmony_index(res_max.dna_sequence, dst_adapt, reference_profile=src_prof)
    hi_harm = calculate_harmony_index(res_harm.dna_sequence, dst_adapt, reference_profile=src_prof)
    assert hi_harm is not None and hi_max is not None
    assert hi_harm > hi_max, f"跨宿主协调 HI ({hi_harm}) 应高于纯 max_cai ({hi_max})"


# ==================== 3. 可选 ViennaRNA / Turner 5' MFE 折叠评估 (#3) ====================

def test_viennarna_not_in_mit_requirements():
    """许可红线：ViennaRNA 自定义许可与 MIT 不兼容，严禁写进生产依赖清单。"""
    for rel in ("src/backend/requirements.in", "deploy/docker/requirements.backend.in"):
        txt = (REPO_ROOT / rel).read_text(encoding="utf-8").lower()
        assert "viennarna" not in txt, f"{rel} 不得引入非 MIT 依赖 viennarna"


def test_rna_fold_fallback_turner_5p_distinguishes_unstructured_and_strong_hairpin(monkeypatch):
    monkeypatch.setattr(rna_fold, "_load_viennarna", lambda: None)

    unstructured = "ATGGCT" + "CAACAA" * 12
    strong_stem = "ATGGGCGCGCGCGCGCGCUUCGGCGCGCGCGCGCGCCAA".replace("U", "T") + "GCTGCT" * 6

    rep_flat = rna_fold.evaluate_mrna_folding(unstructured)
    rep_hair = rna_fold.evaluate_mrna_folding(strong_stem)
    assert rep_flat is not None and rep_flat.backend == "turner_5p"
    assert rep_flat.mfe_full is None
    assert rep_flat.mfe_5prime is not None and rep_flat.mfe_5prime >= -2.5

    assert rep_hair is not None and rep_hair.backend == "turner_5p"
    assert rep_hair.mfe_5prime is not None and rep_hair.mfe_5prime < -18.0


def test_rna_fold_viennarna_optional_backend_and_length_cap(monkeypatch):
    fake_vienna = SimpleNamespace(
        fold=lambda seq: ("." * len(seq), -0.35 * len(seq))
    )
    monkeypatch.setattr(rna_fold, "_load_viennarna", lambda: fake_vienna)
    monkeypatch.setenv("MAX_MFE_NT", "120")

    short_dna = "ATGGCTGCT" * 10  # 90 nt <= 120
    rep_short = rna_fold.evaluate_mrna_folding(short_dna)
    assert rep_short is not None
    assert rep_short.backend == "viennarna"
    assert rep_short.mfe_5prime == round(-0.35 * 60, 2)
    assert rep_short.mfe_full == round(-0.35 * 90, 2)
    assert rep_short.full_skipped_reason is None

    long_dna = "ATGGCTGCT" * 20  # 180 nt > 120
    rep_long = rna_fold.evaluate_mrna_folding(long_dna)
    assert rep_long is not None
    assert rep_long.backend == "viennarna"
    assert rep_long.mfe_5prime == round(-0.35 * 60, 2)
    assert rep_long.mfe_full is None
    assert rep_long.full_skipped_reason and rep_long.full_skipped_reason.startswith("length_exceeded")


# ==================== 4. 缓存键、run_design 与复杂批量表格闭环 ====================

def test_cache_keys_isolated_by_strategy_profile_and_trna_table():
    aa = "MKVLWAALLTFLGCAATSGSQAPDRRNRLALASLL"
    k_base = cache._codon_opt_key(aa, "ecoli", 40, 60, [])
    k_harm = cache._codon_opt_key(aa, "ecoli", 40, 60, [], codon_strategy="harmonize")
    k_he = cache._codon_opt_key(aa, "ecoli", 40, 60, [], codon_profile="high_expression")
    assert len({k_base, k_harm, k_he}) == 3
    assert trna_table_fingerprint("ecoli") not in ("", "none")


def test_run_design_and_spreadsheet_expose_advanced_codon_fields():
    req = DesignRequest(
        sequence="MKVLWAALLTFLGCAATSGSQAPDRRNRLALASLLRLQGVSSVQIRCRDSDM",
        sequence_type=SequenceType.AMINO_ACID,
        sequence_name="harm_he_gene",
        vector_id="pET-28a",
        cloning_method=CloningMethod.RESTRICTION,
        enzyme_5="BamHI",
        enzyme_3="XhoI",
        target_species="ecoli",
        codon_strategy="harmonize",
        codon_profile="high_expression",
    )
    res = run_design("test_adv_codon", req, store_result=False)
    assert res.status.value == "completed", res.errors
    assert res.codon_strategy == "harmonize"
    assert res.codon_profile == "high_expression"
    assert res.tai is not None and 0.2 < res.tai <= 1.0
    assert res.harmony_index is not None and 0.4 < res.harmony_index <= 1.0
    assert res.mfe_5prime is not None and res.mfe_5prime <= 0.0
    assert res.mfe_backend in ("turner_5p", "viennarna")

    # 复杂批量模板包含新列且支持中英文别名解析
    xlsx_bytes = generate_template_xlsx("complex")
    import io
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    headers = [c.value for c in wb["序列清单"][1]]
    assert "密码子策略" in headers and "密码子表模式" in headers

    csv_bytes = (
        "序列名,序列,密码子策略,密码子表模式\n"
        "G1,MKVLWAALLTFLGCAAT,局部速度协调,高表达子集\n"
        "G2,MKVLWAALLTFLGCAAT,max_cai,genomic\n"
    ).encode("utf-8-sig")
    parsed = parse_spreadsheet(csv_bytes, ".csv")
    assert parsed[0]["params"] == {"codon_strategy": "harmonize", "codon_profile": "high_expression"}
    assert parsed[1]["params"] == {"codon_strategy": "max_cai", "codon_profile": "genomic"}
