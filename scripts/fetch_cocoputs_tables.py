#!/usr/bin/env python3
"""从 FDA HIVE-CUTs / CoCoPUTs（Refseq_species.tsv）拉取并校准四物种密码子频率表。

用法：
  # 在线从 FDA DNA HIVE 拉取最新 CoCoPUTs 对象并更新 data/codon_tables/*.yaml
  python scripts/fetch_cocoputs_tables.py

  # 从已保存的原始 JSON 快照离线重生成（可复现校验）
  python scripts/fetch_cocoputs_tables.py --from-json snapshot.json --fetched-date 2026-12-06
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "codon_tables"
DNAHIVE_CGI = "https://dnahive.fda.gov/dna.cgi"

SPECIES_SPECS = [
    {
        "filename": "Human.yaml",
        "title": "Homo sapiens 密码子使用频率表（FDA CoCoPUTs RefSeq 基准校准）",
        "species": "Homo sapiens",
        "taxid": 9606,
        "extra_comments": [],
    },
    {
        "filename": "CHO.yaml",
        "title": "Cricetulus griseus（中国仓鼠，CHO 细胞亲本）密码子使用频率表（FDA CoCoPUTs RefSeq 基准校准）",
        "species": "Cricetulus griseus (CHO 细胞亲本，中国仓鼠)",
        "taxid": 10029,
        "extra_comments": [
            "# 注意: CHO 细胞来自中国仓鼠 Cricetulus griseus (10029)，",
            "# 不是叙利亚仓鼠 Mesocricetus auratus (10036)",
        ],
    },
    {
        "filename": "Yeast.yaml",
        "title": "Saccharomyces cerevisiae 密码子使用频率表（FDA CoCoPUTs RefSeq 基准校准）",
        "species": "Saccharomyces cerevisiae",
        "taxid": 4932,
        "extra_comments": [],
    },
    {
        "filename": "Ecoli_K12.yaml",
        "title": "大肠杆菌（K-12 菌株 W3110）密码子使用频率表（FDA CoCoPUTs RefSeq 基准校准）",
        "species": "Escherichia coli K-12 (W3110)",
        "taxid": 316407,
        "extra_comments": [
            "# taxonomy 316407 = E. coli K-12 W3110",
        ],
    },
]

FAMILY_SECTIONS: List[Tuple[str, List[str]]] = [
    ("苯丙氨酸 Phe (F)", ["TTT", "TTC"]),
    ("亮氨酸 Leu (L)", ["TTA", "TTG", "CTT", "CTC", "CTA", "CTG"]),
    ("异亮氨酸 Ile (I)", ["ATT", "ATC", "ATA"]),
    ("甲硫氨酸 Met (M)", ["ATG"]),
    ("缬氨酸 Val (V)", ["GTT", "GTC", "GTA", "GTG"]),
    ("丝氨酸 Ser (S)", ["TCT", "TCC", "TCA", "TCG", "AGT", "AGC"]),
    ("脯氨酸 Pro (P)", ["CCT", "CCC", "CCA", "CCG"]),
    ("苏氨酸 Thr (T)", ["ACT", "ACC", "ACA", "ACG"]),
    ("丙氨酸 Ala (A)", ["GCT", "GCC", "GCA", "GCG"]),
    ("酪氨酸 Tyr (Y)", ["TAT", "TAC"]),
    ("终止密码子 (Stop)", ["TAA", "TAG", "TGA"]),
    ("色氨酸 Trp (W)", ["TGG"]),
    ("组氨酸 His (H)", ["CAT", "CAC"]),
    ("谷氨酰胺 Gln (Q)", ["CAA", "CAG"]),
    ("天冬酰胺 Asn (N)", ["AAT", "AAC"]),
    ("赖氨酸 Lys (K)", ["AAA", "AAG"]),
    ("天冬氨酸 Asp (D)", ["GAT", "GAC"]),
    ("谷氨酸 Glu (E)", ["GAA", "GAG"]),
    ("半胱氨酸 Cys (C)", ["TGT", "TGC"]),
    ("精氨酸 Arg (R)", ["CGT", "CGC", "CGA", "CGG", "AGA", "AGG"]),
    ("甘氨酸 Gly (G)", ["GGT", "GGC", "GGA", "GGG"]),
]


def fetch_latest_cocoputs_objid() -> int:
    q = urllib.parse.quote('alloftype("svc-codon-usage")[0]')
    req = urllib.request.Request(
        f"{DNAHIVE_CGI}?cmdr=objQry&qry={q}",
        headers={"User-Agent": "PlasmidDesigner/2.37"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return int(json.loads(resp.read().decode("utf-8")))


def fetch_refseq_species_row(obj_id: int, taxid: int) -> Dict[str, str]:
    params = {
        "cmdr": "ionTaxidCollapseExt",
        "svcType": "svc-codon-usage",
        "objId": str(obj_id),
        "fileSource": "Refseq_species.tsv",
        "plen": "3",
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
    with urllib.request.urlopen(req, timeout=45) as resp:
        txt = resp.read().decode("utf-8").strip()
    pairs = [ln.split(",", 1) for ln in txt.splitlines()[1:] if "," in ln]
    return dict(pairs)


def normalize_family_fractions(counts: List[int]) -> List[float]:
    """最大余数法保留两位小数，保证同义密码子家族 fraction 精确相加为 1.00。"""
    if len(counts) == 1:
        return [1.0]
    total = sum(counts)
    if total <= 0:
        raise ValueError("同义密码子家族总计数不能为 0")
    scaled = [c * 100.0 / total for c in counts]
    floors = [int(x) for x in scaled]
    rem = 100 - sum(floors)
    order = sorted(range(len(counts)), key=lambda i: (scaled[i] - floors[i], counts[i]), reverse=True)
    for idx in order[:rem]:
        floors[idx] += 1
    return [f / 100.0 for f in floors]


def render_yaml(spec: Dict, raw: Dict[str, str], obj_id: int, fetched_date: str) -> str:
    clean = {k.strip('"'): v.strip('"') for k, v in raw.items()}
    all_codons = [c for _, cs in FAMILY_SECTIONS for c in cs]
    codon_counts = {c: int(clean[c]) for c in all_codons}
    total_codons = sum(codon_counts.values())
    reported_total = int(clean.get("#codon", total_codons))
    if total_codons != reported_total:
        raise ValueError(f"taxid {spec['taxid']}: 64 密码子计数和 {total_codons} != #codon {reported_total}")
    cds_count = int(clean.get("#CDS", "0"))
    gc_pct = clean.get("GC%", "")

    lines = [
        f"# {spec['title']}",
        "# 数据源: FDA HIVE-CUTs / CoCoPUTs — Refseq_species.tsv (https://dnahive.fda.gov/dna.cgi?cmd=cuts_main)",
        f"# 抓取日期: {fetched_date}；对象 ID: objId={obj_id} (Organelle=genomic)",
        f"# CDS 统计: {cds_count} CDS / {total_codons} 密码子 (GC={gc_pct}%)",
    ]
    lines.extend(spec["extra_comments"])
    lines.extend([
        "",
        f"species: {spec['species']}",
        f"taxonomy_id: {spec['taxid']}",
        (
            f"data_provenance: cocoputs:refseq:{spec['taxid']} "
            f"(FDA HIVE-CUTs objId={obj_id}, {cds_count} CDS / {total_codons} codons, fetched {fetched_date})"
        ),
        "",
    ])

    for header, codons in FAMILY_SECTIONS:
        lines.append(f"# {header}")
        counts = [codon_counts[c] for c in codons]
        fracs = normalize_family_fractions(counts)
        for codon, cnt, frac in zip(codons, counts, fracs):
            per_k = cnt * 1000.0 / total_codons
            lines.append(f"{codon}: {frac:.2f}  # per_thousand={per_k:.2f}")
        lines.append("")

    lines.append("# 注：optimal_codons 段已移除（与频率行易自相矛盾且加载器不读取）")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from-json", type=Path, help="从离线原始 JSON 快照生成")
    ap.add_argument("--obj-id", type=int, default=537, help="FDA HIVE-CUTs svc-codon-usage 对象 ID")
    ap.add_argument("--fetched-date", default=dt.date.today().isoformat(), help="抓取日期 YYYY-MM-DD")
    args = ap.parse_args()

    if args.from_json:
        raw_by_taxid = json.loads(args.from_json.read_text(encoding="utf-8"))
        obj_id = args.obj_id
    else:
        obj_id = fetch_latest_cocoputs_objid()
        raw_by_taxid = {
            str(spec["taxid"]): fetch_refseq_species_row(obj_id, spec["taxid"])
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
