"""审计 #8：tracy basecall -f json 次级调用作为混合峰独立印证（tracy 以桩模拟）

JSON 结构按 tracy v0.9.1 实际输出（gear-genomics/tracy src/json.h：
pos/peakA..T/basecallPos/basecallQual/basecalls/primarySeq/secondarySeq）。
"""

import json
import os
import random
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import core.sanger.pipeline as P  # noqa: E402
from abif_utils import make_ab1  # noqa: E402
from core.sanger.abif_reader import extract_read  # noqa: E402


def _tracy_json(primary, secondary, quals, positions):
    """按 tracy v0.9.1 的字段与形态拼 JSON（basecallPos 为 1-based 采样坐标）"""
    calls = {}
    for i, (p, s, pos) in enumerate(zip(primary, secondary, positions)):
        calls[str(pos)] = f"{i + 1}:{p}" + ("" if p == s else "|" + s)
    n = max(positions) + 3
    return json.dumps({
        "pos": list(range(1, n + 1)), "peakA": [4] * n, "peakC": [4] * n,
        "peakG": [4] * n, "peakT": [4] * n,
        "basecallPos": list(positions), "basecallQual": list(quals),
        "basecalls": calls, "primarySeq": primary, "secondarySeq": secondary,
    })


def test_parse_tracy_json_documented_shape():
    text = _tracy_json("ACGTA", "ACRTA", [40, 41, 30, 20, 0], [7, 19, 31, 43, 55])
    bases, qual, calls = P._parse_tracy_json(text)
    assert bases == "ACGTA" and qual == [40, 41, 30, 20, 0]
    assert calls["secondary"] == "ACRTA"
    # tracy v0.9.1 实测 basecallPos 为 1-based，解析端减 1 对齐 0 基 PLOC
    assert calls["positions"] == [6, 18, 30, 42, 54]


@pytest.mark.parametrize("bad", [
    "not json", "[]", json.dumps({"primarySeq": "ACGT"}),                 # 缺字段
    json.dumps({"primarySeq": "ACGT", "secondarySeq": "AC",              # 长度不符
                "basecallQual": [1, 2, 3, 4], "basecallPos": [1, 2, 3, 4]}),
    json.dumps({"primarySeq": "AC", "secondarySeq": "AC",
                "basecallQual": ["x", 2], "basecallPos": [1, 2]}),
    json.dumps({"primarySeq": "AC", "secondarySeq": "AC",                # 0 在 1-based 下越界
                "basecallQual": [30, 30], "basecallPos": [0, 12]}),
])
def test_parse_tracy_json_rejects_unknown_shape(bad):
    """结构漂移（未来/过旧版本）一律返回 None，由调用方退回 primary-only"""
    assert P._parse_tracy_json(bad) is None


class _FakeTracy:
    """模拟 tracy 可执行文件：--version 与 basecall -f json|fastq"""

    def __init__(self, version="0.9.1", json_text=None, fail=False):
        self.version, self.json_text, self.fail = version, json_text, fail
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd[1:3] if cmd[1] == "basecall" else cmd[1:2])
        if cmd[1] == "--version":
            out = f"Tracy version: v{self.version}\n" if self.version else "garbage\n"
            return subprocess.CompletedProcess(cmd, 0, out, "")
        if self.fail:
            return subprocess.CompletedProcess(cmd, 255, "", "File lacks basecalls!")
        fmt, out = cmd[cmd.index("-f") + 1], cmd[cmd.index("-o") + 1]
        with open(out, "w") as fh:
            if fmt == "json":
                fh.write(self.json_text or _tracy_json("ACGTAC", "ACGYAC", [40] * 6,
                                                       [5, 15, 25, 35, 45, 55]))
            else:
                fh.write("@primary\nACGTAC\n+\n" + chr(33 + 40) * 6 + "\n")
        return subprocess.CompletedProcess(cmd, 0, "", "")


@pytest.fixture
def fake_tracy(monkeypatch):
    def install(**kw):
        fake = _FakeTracy(**kw)
        monkeypatch.setattr(P.shutil, "which", lambda name: "/opt/fake/tracy")
        monkeypatch.setattr(P.subprocess, "run", fake)
        monkeypatch.setattr(P, "_TRACY_VERSION_CACHE", {})
        return fake
    return install


def test_tracy_basecall_json_returns_secondary(fake_tracy):
    fake = fake_tracy()
    bases, qual, calls = P._try_tracy_basecall(b"ab1")
    assert bases == "ACGTAC" and qual == [40] * 6
    assert calls["secondary"] == "ACGYAC" and calls["version"] == "0.9.1"
    assert ["basecall", "-f"] in fake.calls and fake.calls[-1] == ["basecall", "-f"]


def test_tracy_basecall_old_version_uses_fastq(fake_tracy):
    """版本守卫：低于 JSON 最低版本只跑 FASTQ，返回旧形态 (bases, quality)"""
    fake_tracy(version="0.3.2")
    out = P._try_tracy_basecall(b"ab1")
    assert out == ("ACGTAC", [40] * 6)


def test_tracy_basecall_unparseable_json_falls_back(fake_tracy):
    """JSON 结构识别不了（含版本号无法判定时）→ 退回 FASTQ，不报错"""
    fake_tracy(version=None, json_text='{"primarySeq": "ACGTAC"}')
    assert P._try_tracy_basecall(b"ab1") == ("ACGTAC", [40] * 6)


def test_tracy_basecall_failure_and_missing_degrade_silently(fake_tracy, monkeypatch):
    fake_tracy(fail=True)
    assert P._try_tracy_basecall(b"ab1") is None
    monkeypatch.setattr(P.shutil, "which", lambda name: None)
    monkeypatch.setattr(P, "TRACY_BIN", "/nonexistent/tracy")
    assert P._try_tracy_basecall(b"ab1") is None


def test_tracy_basecall_timeout_degrades(fake_tracy, monkeypatch):
    fake_tracy()

    def boom(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 60)
    monkeypatch.setattr(P.subprocess, "run", boom)
    monkeypatch.setattr(P, "_TRACY_VERSION_CACHE", {})
    assert P._try_tracy_basecall(b"ab1") is None


def test_classify_mixed_tracy_corroboration_counts():
    """agree / disagree / unmatched / tracy_only 计数；院内分级不受影响"""
    peaks = [10 * i + 5 for i in range(100)]              # 院内峰坐标
    entries = [
        {"pos": 31, "ratio": 0.6, "secondary_base": "G", "called_base": "A", "pullup": False},
        {"pos": 41, "ratio": 0.5, "secondary_base": "T", "called_base": "C", "pullup": False},
        {"pos": 51, "ratio": 0.5, "secondary_base": "A", "called_base": "G", "pullup": False},
        {"pos": 61, "ratio": 0.5, "secondary_base": "C", "called_base": "T", "pullup": False},
        {"pos": 71, "ratio": 0.4, "secondary_base": "C", "called_base": "A", "pullup": True},
    ]
    base = P._classify_mixed([dict(e) for e in entries], 100)
    # tracy 的峰坐标整体偏 2 个采样点（不同 caller 的峰定位略有出入）
    primary = list("C" * 100)
    secondary = list(primary)
    primary[30], secondary[30] = "A", "R"      # pos 31：A/G 一致 → agree
    primary[40], secondary[40] = "C", "C"      # pos 41：tracy 单峰 → disagree
    primary[50], secondary[50] = "G", "T"      # pos 51：次级碱基不同 → disagree
    secondary[75] = "T"                        # 院内未报 → tracy_only
    secondary[5] = "T"                         # 首尾 END_MARGIN 内：不计
    tpos = [p + 2 for p in peaks]
    del primary[60], secondary[60], tpos[60]   # pos 61 附近无 tracy 调用 → unmatched
    calls = {"primary": "".join(primary), "secondary": "".join(secondary),
             "positions": tpos, "version": "0.9.1"}
    prof = P._classify_mixed([dict(e) for e in entries], 100, tracy_calls=calls, peaks=peaks)
    tc = prof["tracy_corroboration"]
    assert (tc["agree"], tc["disagree"], tc["unmatched"], tc["tracy_only"]) == (1, 2, 1, 1)
    assert tc["agreement"] == pytest.approx(1 / 3, abs=1e-3) and tc["version"] == "0.9.1"
    assert {k: v for k, v in prof.items() if k != "tracy_corroboration"} == \
        {k: v for k, v in base.items() if k != "tracy_corroboration"}
    assert base["tracy_corroboration"] is None


_ALT_OF = {"A": "G", "C": "T", "G": "A", "T": "C"}


def _mixed_ab1(seq, sites):
    traces = {ch: [100 if ch == b else 4 for b in seq] for ch in "ATGC"}
    for pos, alt in sites.items():
        traces[alt][pos] = 60
    return make_ab1(seq, [40] * len(seq), traces=[traces[c] for c in "ATGC"])


def _stub_tracy_from(blob, het_sites):
    """以 ab1 自身碱基与峰坐标构造 tracy 结果，het_sites {0-based: IUPAC 次级}"""
    rd = extract_read(blob)
    sec = list(rd["bases"])
    for i, code in het_sites.items():
        sec[i] = code
    return (rd["bases"], list(rd["quality"]),
            {"primary": rd["bases"], "secondary": "".join(sec),
             "positions": list(rd["peak_indices"]), "version": "0.9.1"})


def test_analyze_mixed_sample_tracy_agrees_and_clean_stays_clean(monkeypatch):
    """MX 样品仍判 widespread 并获 tracy 全部印证；干净样品不新增双峰"""
    random.seed(7)
    ref = "".join(random.choice("ACGT") for _ in range(600))
    sites = {p: _ALT_OF[ref[p]] for p in (80, 130, 200, 260, 330, 400, 470, 540)}
    mx = _mixed_ab1(ref, sites)
    clean = _mixed_ab1(ref, {})
    iupac = {frozenset("AG"): "R", frozenset("CT"): "Y"}
    stubs = {mx: _stub_tracy_from(mx, {p: iupac[frozenset((ref[p], a))]
                                       for p, a in sites.items()}),
             clean: _stub_tracy_from(clean, {})}
    monkeypatch.setattr(P, "_try_tracy_basecall", lambda blob: stubs[blob])

    res = P.analyze([("mx.ab1", mx)], ref, [], circular=False)
    prof = res["mixed_profiles"]["mx.ab1"]
    assert prof["class"] == "widespread" and prof["count"] == 8
    tc = prof["tracy_corroboration"]
    assert tc["agree"] == 8 and tc["disagree"] == 0 and tc["agreement"] == 1.0
    assert all(d["tracy"] == "agree" for d in res["reads"][0]["mixed_detail"])
    assert "tracy_calls" not in res["reads"][0]          # 内部数据不随结果下发
    assert res["engine"] == "internal+biopython+tracy-basecall"

    res2 = P.analyze([("clean.ab1", clean)], ref, [], circular=False)
    assert res2["reads"][0]["mixed_positions"] == []
    assert res2["reads"][0]["mixed_profile"]["class"] == "none"
    assert res2["reads"][0]["mixed_profile"]["tracy_corroboration"]["tracy_only"] == 0


def test_analyze_tracy_fastq_fallback_has_no_corroboration(monkeypatch):
    """退化路径（旧版 tracy，仅 primary）：照常交叉 basecall，不出印证字段值"""
    random.seed(7)
    ref = "".join(random.choice("ACGT") for _ in range(600))
    sites = {p: _ALT_OF[ref[p]] for p in (80, 130, 200, 260, 330)}
    mx = _mixed_ab1(ref, sites)
    rd = extract_read(mx)
    monkeypatch.setattr(P, "_try_tracy_basecall",
                        lambda blob: (rd["bases"], list(rd["quality"])))
    res = P.analyze([("mx.ab1", mx)], ref, [], circular=False)
    prof = res["mixed_profiles"]["mx.ab1"]
    assert prof["class"] == "widespread" and prof["tracy_corroboration"] is None
    assert res["engine"] == "internal+biopython+tracy-basecall"


# ==================== T10：decompose 产物解析与等位判读 ====================

def _fixture_dir(tmp_path, with_json=True, with_align=True, bad_json=False):
    """把 fixtures/tracy 的样例铺成 outprefix 形态（dec.json/.align1/.align2）"""
    import shutil as _sh
    fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "tracy")
    prefix = os.path.join(str(tmp_path), "dec")
    if with_json:
        text = open(os.path.join(fx, "decompose_sample.json")).read()
        if bad_json:
            text = "{\"shape\": \"unknown\"}"
        with open(prefix + ".json", "w") as fh:
            fh.write(text)
    if with_align:
        for k in (1, 2):
            _sh.copy(os.path.join(fx, f"decompose_sample_align{k}.fasta"),
                     f"{prefix}.align{k}")
    return prefix


def test_decompose_parse_json_first(tmp_path):
    """T10：产物解析 JSON 优先——json 在场时返回 json 来源的两条等位"""
    from core.sanger.decompose import _parse_decompose_output
    als = _parse_decompose_output(_fixture_dir(tmp_path))
    assert [a["source"] for a in als] == ["json", "json"]
    assert len({a["sequence"] for a in als}) == 2


def test_decompose_parse_falls_back_to_align(tmp_path):
    """T10：JSON 缺失/结构不识别 → 退回 outprefix.align1/.align2（FASTA）"""
    from core.sanger.decompose import _parse_decompose_output
    als = _parse_decompose_output(_fixture_dir(tmp_path, with_json=False))
    assert [a["source"] for a in als] == [".align1", ".align2"]
    als2 = _parse_decompose_output(_fixture_dir(tmp_path, bad_json=True))
    assert [a["source"] for a in als2] == [".align1", ".align2"]


def test_decompose_allele_annotate_and_verdict(tmp_path):
    """T10：等位走与主流程同一套比对 + CDS 判读；带突变等位 →
    verdict 记 allele_mismatch（pending），正确等位不记"""
    from core.sanger.decompose import annotate_decomposed_allele
    from core.sanger.decompose import _parse_decompose_output
    from core.sanger.verdict import build_verdict
    fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "tracy")
    ref = json.load(open(os.path.join(fx, "decompose_ref.json")))["ref"]
    feats = [dict(name="GeneX", type="CDS", start=101, end=400, strand="+")]
    als = _parse_decompose_output(_fixture_dir(tmp_path, with_align=False))
    for al in als:
        annotate_decomposed_allele(al, ref, feats)
    assert als[0]["cds_reports"] and als[0]["cds_reports"][0]["protein_identical"] is True
    assert als[1]["cds_reports"][0]["protein_identical"] is False
    res = {"variants": [], "unresolved_sites": [], "cds_reports": [], "errors": [],
           "reads": [], "mixed_profiles": {}, "mixed_variants": [],
           "decomposed_alleles": {"mix.ab1": als},
           "consensus": {}, "coverage": {}, "features": feats}
    vd = build_verdict(res, len(ref))
    am = [b for b in vd["blocking"] if b["kind"] == "allele_mismatch"]
    assert am and am[0]["refs"] == ["mix.ab1"] and "等位 2" in am[0]["detail"]
    assert vd["status"] == "pending"  # allele_mismatch ∈ PENDING_KINDS


def test_decompose_parse_real_tracy_v091_json_and_align_blocks(tmp_path):
    """线上容器 tracy v0.9.1 实测结构：
    1) dec.json 输出 alt1align/alt2align（带首尾及内部 '-' gap）与 allele1fraction/allele2fraction；
    2) .align1/.align2 首段 >Alt1/>Alt2 后紧跟 >ref 与 ALIGNMENT SCORE / #--- 文本比对框。
    两者均应还原出无 gap 纯 ACGTN 等位序列并带出 fraction，且能正常走通比对与 CDS 判读。
    """
    from core.sanger.decompose import _parse_decompose_output, annotate_decomposed_allele

    fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "tracy")
    ref = json.load(open(os.path.join(fx, "decompose_ref.json")))["ref"]
    wt_seg = ref[60:320]
    del3_seg = ref[60:180] + ref[183:320]  # 3bp 缺失

    # 1. 真实 tracy v0.9.1 JSON 形态
    p_json = os.path.join(str(tmp_path), "v091_json")
    real_json = {
        "meta": {"program": "tracy", "version": "0.9.1"},
        "pos": [1, 2, 3],
        "alt1align": ("-" * 60) + wt_seg + ("-" * (len(ref) - 320)),
        "ref1align": ref,
        "alt2align": ("-" * 60) + ref[60:180] + "---" + ref[183:320] + ("-" * (len(ref) - 320)),
        "ref2align": ref,
        "allele1fraction": 0.64,
        "allele1align": wt_seg,
        "allele2fraction": 0.35,
        "allele2align": ref[60:180] + "---" + ref[183:320],
        "hetindel": 1,
    }
    with open(p_json + ".json", "w", encoding="utf-8") as fh:
        json.dump(real_json, fh)
    als_j = _parse_decompose_output(p_json)
    assert len(als_j) == 2
    assert als_j[0] == {"sequence": wt_seg, "source": "json", "fraction": 0.64}
    assert als_j[1] == {"sequence": del3_seg, "source": "json", "fraction": 0.35}

    feats = [dict(name="GeneX", type="CDS", start=100, end=280, strand="+")]
    for al in als_j:
        annotate_decomposed_allele(al, ref, feats)
    assert als_j[0]["variants"] == []
    assert any(v["type"] == "deletion" and v["length"] == 3 for v in als_j[1]["variants"])

    # 2. 真实 tracy v0.9.1 .align1 / .align2 多段混合文件形态
    p_aln = os.path.join(str(tmp_path), "v091_aln")
    for idx, (seq_val, frac_val) in enumerate(((wt_seg, 0.64), (del3_seg, 0.35)), 1):
        wrapped = "\n".join(seq_val[i:i + 60] for i in range(0, len(seq_val), 60))
        content = (
            f">Alt{idx} (Estimated allelic Fraction: {frac_val})\n"
            f"{wrapped}\n"
            f">ref\n{ref[:120]}\n"
            "ALIGNMENT SCORE: 880\n"
            "#-------------------------------------------------------------------------\n"
            f"ALT         1 ----------{seq_val[:50]}\n"
            "              ||||||||||||||||||||||||||||||||||||||||||||||||||\n"
            f"REF        61 {ref[50:110]}\n"
            "#-------------------------------------------------------------------------\n"
        )
        with open(f"{p_aln}.align{idx}", "w", encoding="utf-8") as fh:
            fh.write(content)

    als_a = _parse_decompose_output(p_aln)
    assert len(als_a) == 2
    assert als_a[0] == {"sequence": wt_seg, "source": ".align1", "fraction": 0.64}
    assert als_a[1] == {"sequence": del3_seg, "source": ".align2", "fraction": 0.35}

