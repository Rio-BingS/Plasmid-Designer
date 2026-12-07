#!/usr/bin/env python3
"""从 FDA HIVE-CUTs / CoCoPUTs（Refseq_Bicod.tsv）拉取并生成四物种 61×61 密码子对偏好评分表（CPS）。

评分定义（Coleman et al., Science 2008, 320:1784；Alexaki et al., J Mol Biol 2019）：
  对任意一对相邻有义密码子 (A, B)，设其编码氨基酸对为 (X, Y)：
    CPS(AB) = ln( N(AB) / ( (F(A) * F(B)) / (F(X) * F(Y)) * N(XY) ) )
  其中：
    - N(AB) 为基因组 CDS 内有义双密码子 AB 的实测频数；
    - N(XY) = sum_{A' in X, B' in Y} N(A'B') 为氨基酸对 XY 的实测总频数；
    - F(A)  = 0.5 * (sum_{B'} N(AB') + sum_{B'} N(B'A)) 为有义密码子 A 在双密码子表中的边际频数；
    - F(X)  = sum_{A' in X} F(A') 为氨基酸 X 的边际频数。
  CPS > 0 表示该相邻密码子对在宿主基因组中显著富集（正向偏好），
  CPS < 0 表示该相邻密码子对被宿主显著规避（潜在抑制延伸组合）。

用法：
  # 在线从 FDA DNA HIVE 拉取最新 CoCoPUTs 对象并生成 data/codon_pairs/*.yaml
  python scripts/fetch_cocoputs_bicod.py

  # 从已保存的原始 JSON 快照离线重生成（可复现校验）
  python scripts/fetch_cocoputs_bicod.py --from-json bicod_snapshot.json --fetched-date 2026-12-07
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "codon_pairs"
DNAHIVE_CGI = "https://dnahive.fda.gov/dna.cgi"

SPECIES_SPECS = [
    {
        "filename": "Human.yaml",
        "title": "Homo sapiens 61×61 有义密码子对评分表 CPS（FDA CoCoPUTs Refseq_Bicod 基准）",
        "species": "Homo sapiens",
        "taxid": 9606,
    },
    {
        "filename": "CHO.yaml",
        "title": "Cricetulus griseus（中国仓鼠，CHO 细胞亲本）61×61 有义密码子对评分表 CPS（FDA CoCoPUTs Refseq_Bicod 基准）",
        "species": "Cricetulus griseus (CHO 细胞亲本，中国仓鼠)",
        "taxid": 10029,
    },
    {
        "filename": "Yeast.yaml",
        "title": "Saccharomyces cerevisiae 61×61 有义密码子对评分表 CPS（FDA CoCoPUTs Refseq_Bicod 基准）",
        "species": "Saccharomyces cerevisiae",
        "taxid": 4932,
    },
    {
        "filename": "Ecoli_K12.yaml",
        "title": "大肠杆菌（K-12 菌株 W3110）61×61 有义密码子对评分表 CPS（FDA CoCoPUTs Refseq_Bicod 基准）",
        "species": "Escherichia coli K-12 (W3110)",
        "taxid": 316407,
    },
]

SENSE_FAMILIES: List[Tuple[str, List[str]]] = [
    ("F", ["TTT", "TTC"]),
    ("L", ["TTA", "TTG", "CTT", "CTC", "CTA", "CTG"]),
    ("I", ["ATT", "ATC", "ATA"]),
    ("M", ["ATG"]),
    ("V", ["GTT", "GTC", "GTA", "GTG"]),
    ("S", ["TCT", "TCC", "TCA", "TCG", "AGT", "AGC"]),
    ("P", ["CCT", "CCC", "CCA", "CCG"]),
    ("T", ["ACT", "ACC", "ACA", "ACG"]),
    ("A", ["GCT", "GCC", "GCA", "GCG"]),
    ("Y", ["TAT", "TAC"]),
    ("W", ["TGG"]),
    ("H", ["CAT", "CAC"]),
    ("Q", ["CAA", "CAG"]),
    ("N", ["AAT", "AAC"]),
    ("K", ["AAA", "AAG"]),
    ("D", ["GAT", "GAC"]),
    ("E", ["GAA", "GAG"]),
    ("C", ["TGT", "TGC"]),
    ("R", ["CGT", "CGC", "CGA", "CGG", "AGA", "AGG"]),
    ("G", ["GGT", "GGC", "GGA", "GGG"]),
]

CODON_TO_AA: Dict[str, str] = {c: aa for aa, cs in SENSE_FAMILIES for c in cs}
SENSE_CODONS: List[str] = sorted(CODON_TO_AA.keys())


def fetch_latest_cocoputs_objid() -> int:
    q = urllib.parse.quote('alloftype("svc-codon-usage")[0]')
    req = urllib.request.Request(
        f"{DNAHIVE_CGI}?cmdr=objQry&qry={q}",
        headers={"User-Agent": "PlasmidDesigner/2.37"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return int(json.loads(resp.read().decode("utf-8")))


def fetch_refseq_bicod_row(obj_id: int, taxid: int) -> Dict[str, str]:
    params = {
        "cmdr": "ionTaxidCollapseExt",
        "svcType": "svc-codon-usage",
        "objId": str(obj_id),
        "fileSource": "Refseq_Bicod.tsv",
        "plen": "6",
        "taxid": str(taxid),
        "filterInColName": '["Organelle"]',
        "filterIn": '["genomic"]',
        "searchDeep": "true",
        "raw": "1",
    }
    req = urllib.request.Request(
        f"{DNAHIVE_CGI}?{urllib.parse.urlencode(params)}",
        headers={"User-Agent": "PlasmidDesigner/2.37"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        txt = resp.read().decode("utf-8").strip()
    pairs = [ln.split(",", 1) for ln in txt.splitlines()[1:] if "," in ln]
    return {k.strip('"'): v.strip('"') for k, v in pairs}


def compute_cps_table(clean: Dict[str, str]) -> Tuple[Dict[str, float], int]:
    """从原始双密码子计数字典计算 3,721 对有义双密码子的 CPS（保留 6 位小数）。"""
    obs_pair: Dict[str, int] = {}
    for a in SENSE_CODONS:
        for b in SENSE_CODONS:
            ab = a + b
            if ab not in clean:
                raise ValueError(f"Refseq_Bicod 缺少有义双密码子键: {ab}")
            obs_pair[ab] = int(clean[ab])

    total_sense_pairs = sum(obs_pair.values())
    if total_sense_pairs <= 0:
        raise ValueError("有义双密码子总计数为 0")

    left_codon = {a: sum(obs_pair[a + b] for b in SENSE_CODONS) for a in SENSE_CODONS}
    right_codon = {b: sum(obs_pair[a + b] for a in SENSE_CODONS) for b in SENSE_CODONS}
    f_codon = {c: 0.5 * (left_codon[c] + right_codon[c]) for c in SENSE_CODONS}
    f_aa = {aa: sum(f_codon[c] for c in cs) for aa, cs in SENSE_FAMILIES}

    obs_aa_pair: Dict[Tuple[str, str], int] = {}
    for aa1, cs1 in SENSE_FAMILIES:
        for aa2, cs2 in SENSE_FAMILIES:
            obs_aa_pair[(aa1, aa2)] = sum(obs_pair[c1 + c2] for c1 in cs1 for c2 in cs2)

    cps: Dict[str, float] = {}
    for a in SENSE_CODONS:
        aa1 = CODON_TO_AA[a]
        fa = f_codon[a]
        fx = f_aa[aa1]
        for b in SENSE_CODONS:
            aa2 = CODON_TO_AA[b]
            fb = f_codon[b]
            fy = f_aa[aa2]
            n_xy = obs_aa_pair[(aa1, aa2)]
            n_ab = obs_pair[a + b]
            if fx <= 0 or fy <= 0 or fa <= 0 or fb <= 0 or n_xy <= 0:
                score = 0.0
            else:
                expected = (fa / fx) * (fb / fy) * n_xy
                if expected <= 0:
                    score = 0.0
                else:
                    # 极个别物种在某对上实测为 0 时用 0.5 伪计数避免 -inf
                    adj_obs = n_ab if n_ab > 0 else 0.5
                    val = math.log(adj_obs / expected)
                    score = 0.0 if abs(val) < 5e-7 else round(val, 6)
            cps[a + b] = score
    return cps, total_sense_pairs


def render_yaml(spec: Dict, raw: Dict[str, str], obj_id: int, fetched_date: str) -> str:
    clean: Dict[str, str] = {}
    for k, v in raw.items():
        ks = k.strip('"')
        clean[ks.upper() if len(ks) == 6 and ks.isalpha() else ks] = v.strip('"')
    cps, total_pairs = compute_cps_table(clean)
    cds_count = int(clean.get("#CDS", "0"))
    total_codons = int(clean.get("#codon", "0"))

    lines = [
        f"# {spec['title']}",
        "# 数据源: FDA HIVE-CUTs / CoCoPUTs — Refseq_Bicod.tsv (https://dnahive.fda.gov/dna.cgi?cmd=cuts_main)",
        f"# 抓取日期: {fetched_date}；对象 ID: objId={obj_id} (Organelle=genomic, plen=6)",
        f"# 统计规模: {cds_count} CDS / {total_codons} 密码子 / {total_pairs} 有义相邻密码子对",
        "# 公式: CPS(AB) = ln( N(AB) / [ (F(A)/F(X)) * (F(B)/F(Y)) * N(XY) ] ) (Coleman et al., Science 2008)",
        "",
        f"species: {spec['species']}",
        f"taxonomy_id: {spec['taxid']}",
        (
            f"data_provenance: cocoputs:refseq_bicod:{spec['taxid']} "
            f"(FDA HIVE-CUTs objId={obj_id}, {cds_count} CDS / {total_pairs} sense pairs, fetched {fetched_date})"
        ),
        "pairs:",
    ]
    for ab in sorted(cps.keys()):
        lines.append(f"  {ab}: {cps[ab]:.6f}")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from-json", type=Path, help="从离线原始 JSON 快照生成")
    ap.add_argument("--obj-id", type=int, default=537, help="FDA HIVE-CUTs svc-codon-usage 对象 ID")
    ap.add_argument("--fetched-date", default=dt.date.today().isoformat(), help="抓取日期 YYYY-MM-DD")
    args = ap.parse_args()

    if args.from_json:
        raw_by_taxid = json.loads(args.from_json.read_text(encoding="utf-8-sig"))
        obj_id = args.obj_id
    else:
        obj_id = fetch_latest_cocoputs_objid()
        raw_by_taxid = {
            str(spec["taxid"]): fetch_refseq_bicod_row(obj_id, spec["taxid"])
            for spec in SPECIES_SPECS
        }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for spec in SPECIES_SPECS:
        raw = raw_by_taxid[str(spec["taxid"])]
        content = render_yaml(spec, raw, obj_id=obj_id, fetched_date=args.fetched_date)
        (OUT_DIR / spec["filename"]).write_text(content, encoding="utf-8", newline="\n")
        print(f"Wrote {spec['filename']} (taxid={spec['taxid']})")


if __name__ == "__main__":
    main()
