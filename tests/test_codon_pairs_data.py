"""波次 W4 密码子对偏好（FDA CoCoPUTs Refseq_Bicod 61×61 CPS / CPB）回归测试。"""

import yaml

from app.cache import CODON_OPT_ALGO, cache
from app.design_service import run_design
from app.schemas import CloningMethod, DesignRequest, DesignStatus, SequenceType
from core.codon_optimizer import CodonOptimizer, translate_dna
from core.codon_pairs import (
    calculate_cpb,
    codon_pair_fingerprint,
    load_codon_pair_scores,
    resolve_codon_pair_file,
)
from core.seq_utils import CODON_TO_AA

_STOP_CODONS = {"TAA", "TAG", "TGA"}
_SENSE_CODONS = sorted(c for c in CODON_TO_AA if c not in _STOP_CODONS)


def test_four_species_codon_pair_tables_complete_and_consistent():
    """四物种 CoCoPUTs 密码子对评分表均包含完整 61×61=3721 对有义双密码子，且轻量解析与 PyYAML 完全一致。"""
    expected = [
        ("human", "Human.yaml", 9606),
        ("cho", "CHO.yaml", 10029),
        ("yeast", "Yeast.yaml", 4932),
        ("ecoli", "Ecoli_K12.yaml", 316407),
    ]
    assert len(_SENSE_CODONS) == 61

    for alias, fname, taxid in expected:
        path = resolve_codon_pair_file(alias)
        assert path is not None and path.name == fname
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert doc["taxonomy_id"] == taxid
        assert f"cocoputs:refseq_bicod:{taxid}" in str(doc.get("data_provenance", ""))
        yaml_pairs = doc["pairs"]
        assert len(yaml_pairs) == 61 * 61

        fast_pairs = load_codon_pair_scores(alias)
        assert len(fast_pairs) == 61 * 61
        for k, v in yaml_pairs.items():
            assert fast_pairs[k] == float(v)

        # 单一密码子氨基酸（Met=ATG, Trp=TGG）任意组合理论期望等于实测，CPS 恒为 0.0
        for single_pair in ("ATGATG", "ATGTGG", "TGGATG", "TGGTGG"):
            assert fast_pairs[single_pair] == 0.0


def test_calculate_cpb_and_optimizer_active_pair_preference():
    """滑窗精修在同等同义候选下主动规避强负向抑制密码子对，产出正向 CPB 且严格保持蛋白序列不变。"""
    opt = CodonOptimizer(species="human")
    aa = "MKVLWAALLTFLGCAATSGSQAPDRRNRLALASLLRLQGVSSVQIRCRDSDMNADADATIRR"

    # 构造一条同义但专挑每步与前一位形成最低 CPS 的“去优化”序列作负向基线
    codons = ["ATG"]
    from core.seq_utils import CODON_TABLE

    for ch in aa[1:]:
        prev = codons[-1]
        worst = min(
            CODON_TABLE[ch],
            key=lambda c: opt.codon_pair_scores.get(prev + c, 0.0),
        )
        codons.append(worst)
    deopt_dna = "".join(codons)
    deopt_cpb = calculate_cpb(deopt_dna, opt.codon_pair_scores)
    assert deopt_cpb is not None and deopt_cpb < -0.15

    res = opt.optimize(aa)
    assert translate_dna(res.dna_sequence) == aa
    assert res.cpb is not None
    assert res.cpb > deopt_cpb + 0.25
    assert res.cpb > 0.0


def test_design_result_exposes_cpb_and_cache_tracks_pair_fingerprint(monkeypatch, tmp_path):
    """端到端设计响应包含 cpb 指标，且密码子对表内容变化自动切换缓存指纹。"""
    assert CODON_OPT_ALGO == "v2.7"
    req = DesignRequest(
        sequence="MKVLWAALLTFLGCAATSGSQAPDRRNRLALASLLRLQGVSS",
        sequence_type=SequenceType.AMINO_ACID,
        sequence_name="cpbProbe",
        vector_id="pET-28a",
        cloning_method=CloningMethod.RESTRICTION,
        enzyme_5="BamHI",
        enzyme_3="XhoI",
        optimize_codons=True,
        target_species="ecoli",
    )
    res = run_design("w4_cpb_e2e", req)
    assert res.status == DesignStatus.COMPLETED, res.errors
    assert res.cpb is not None

    # 校验缓存键纳入密码子对表文件指纹
    p_tmp = tmp_path / "Ecoli_K12.yaml"
    p_tmp.write_text("pairs:\n  AAAAAA: 0.1000\n", encoding="utf-8")
    monkeypatch.setenv("CODON_PAIRS_DIR", str(tmp_path))
    fp1 = codon_pair_fingerprint("ecoli")
    k1 = cache._codon_opt_key("MKVLW", "ecoli", 40.0, 60.0, [])

    p_tmp.write_text("pairs:\n  AAAAAA: -0.4500\n  AAAAAG: 0.2000\n", encoding="utf-8")
    fp2 = codon_pair_fingerprint("ecoli")
    k2 = cache._codon_opt_key("MKVLW", "ecoli", 40.0, 60.0, [])
    assert fp1 != "none" and fp2 != "none" and fp1 != fp2
    assert k1 != k2
