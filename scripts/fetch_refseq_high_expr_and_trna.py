#!/usr/bin/env python3
"""从 NCBI RefSeq 官方基因组注释拉取并生成：
1. 四物种高表达参考基因子集密码子表：data/codon_tables/high_expression/{Human,CHO,Yeast,Ecoli_K12}.yaml
   （遵循 Sharp & Li, Nucleic Acids Res 1987, 15:1281 高表达核糖体蛋白 + 核心翻译延伸因子/糖酵解酶基因集，
   每个基因座仅取 1 条代表性核基因组标准 CDS，同义密码子家族按最大余数法精确归一至 1.00）
2. 四物种核/染色体功能性 tRNA 反密码子拷贝数与 tAI 权重表：data/trna_tables/{Human,CHO,Yeast,Ecoli_K12}.yaml
   （基于 NCBI RefSeq tRNAscan-SE 注释提取外显子剪接后精确反密码子与同工氨基酸类别，区分细菌 lysidine
   修饰 tRNA-Ile(CAT)->ATA 与 tRNA-Met(CAT)->ATG，按 dos Reis et al., NAR 2004, 32:5036 计算 tAI 权重）

用法：
  # 在线从 NCBI RefSeq FTP 拉取并可选保存原始统计快照 JSON
  python scripts/fetch_refseq_high_expr_and_trna.py --save-json snapshot.json

  # 从已保存的快照 JSON 离线重生成（可复现校验）
  python scripts/fetch_refseq_high_expr_and_trna.py --from-json snapshot.json --fetched-date 2026-12-10
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import io
import json
import math
import re
import ssl
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
HIGH_EXPR_OUT_DIR = ROOT / "data" / "codon_tables" / "high_expression"
TRNA_OUT_DIR = ROOT / "data" / "trna_tables"

NCBI_FTP = "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF"

SPECIES_SPECS = [
    {
        "key": "Human",
        "filename": "Human.yaml",
        "species": "Homo sapiens",
        "taxid": 9606,
        "domain": "eukaryote",
        "assembly": "GCF_000001405.40_GRCh38.p14",
        "ftp_dir": f"{NCBI_FTP}/000/001/405/GCF_000001405.40_GRCh38.p14",
        "title_high": "Homo sapiens 高表达参考基因子集密码子使用频率表（NCBI RefSeq GRCh38.p14 核糖体/核心翻译基因基准）",
        "title_trna": "Homo sapiens 核基因组功能性 tRNA 反密码子拷贝数与 tAI 适应性权重表（NCBI RefSeq GRCh38.p14 tRNAscan-SE）",
    },
    {
        "key": "CHO",
        "filename": "CHO.yaml",
        "species": "Cricetulus griseus (CHO 细胞亲本，中国仓鼠)",
        "taxid": 10029,
        "domain": "eukaryote",
        "assembly": "GCF_003668045.3_CriGri-PICRH-1.0",
        "ftp_dir": f"{NCBI_FTP}/003/668/045/GCF_003668045.3_CriGri-PICRH-1.0",
        "title_high": "Cricetulus griseus（中国仓鼠，CHO 细胞亲本）高表达参考基因子集密码子使用频率表（NCBI RefSeq CriGri-PICRH-1.0）",
        "title_trna": "Cricetulus griseus（中国仓鼠，CHO 细胞亲本）核基因组功能性 tRNA 反密码子拷贝数与 tAI 权重表（NCBI RefSeq CriGri-PICRH-1.0）",
    },
    {
        "key": "Yeast",
        "filename": "Yeast.yaml",
        "species": "Saccharomyces cerevisiae",
        "taxid": 4932,
        "domain": "eukaryote",
        "assembly": "GCF_000146045.2_R64",
        "ftp_dir": f"{NCBI_FTP}/000/146/045/GCF_000146045.2_R64",
        "gtrnadb_tar_url": "https://gtrnadb.ucsc.edu/genomes/eukaryota/Scere3/sacCer3-tRNAs.tar.gz",
        "title_high": "Saccharomyces cerevisiae 高表达参考基因子集密码子使用频率表（NCBI RefSeq R64 核糖体/糖酵解核心基因基准）",
        "title_trna": "Saccharomyces cerevisiae 核基因组功能性 tRNA 反密码子拷贝数与 tAI 权重表（GtRNAdb / RefSeq R64 tRNAscan-SE）",
    },
    {
        "key": "Ecoli_K12",
        "filename": "Ecoli_K12.yaml",
        "species": "Escherichia coli K-12 (W3110)",
        "taxid": 316407,
        "domain": "prokaryote",
        "assembly": "GCF_000010245.2_ASM1024v1",
        "ftp_dir": f"{NCBI_FTP}/000/010/245/GCF_000010245.2_ASM1024v1",
        "title_high": "大肠杆菌（K-12 菌株 W3110）高表达参考基因子集密码子使用频率表（NCBI RefSeq ASM1024v1 Sharp & Li 核糖体/延伸因子基准）",
        "title_trna": "大肠杆菌（K-12 菌株 W3110）染色体功能性 tRNA 反密码子拷贝数与 tAI 权重表（NCBI RefSeq ASM1024v1 tRNAscan-SE）",
    },
]

FAMILY_SECTIONS: List[Tuple[str, str, List[str]]] = [
    ("F", "苯丙氨酸 Phe (F)", ["TTT", "TTC"]),
    ("L", "亮氨酸 Leu (L)", ["TTA", "TTG", "CTT", "CTC", "CTA", "CTG"]),
    ("I", "异亮氨酸 Ile (I)", ["ATT", "ATC", "ATA"]),
    ("M", "甲硫氨酸 Met (M)", ["ATG"]),
    ("V", "缬氨酸 Val (V)", ["GTT", "GTC", "GTA", "GTG"]),
    ("S", "丝氨酸 Ser (S)", ["TCT", "TCC", "TCA", "TCG", "AGT", "AGC"]),
    ("P", "脯氨酸 Pro (P)", ["CCT", "CCC", "CCA", "CCG"]),
    ("T", "苏氨酸 Thr (T)", ["ACT", "ACC", "ACA", "ACG"]),
    ("A", "丙氨酸 Ala (A)", ["GCT", "GCC", "GCA", "GCG"]),
    ("Y", "酪氨酸 Tyr (Y)", ["TAT", "TAC"]),
    ("Stop", "终止密码子 (Stop)", ["TAA", "TAG", "TGA"]),
    ("W", "色氨酸 Trp (W)", ["TGG"]),
    ("H", "组氨酸 His (H)", ["CAT", "CAC"]),
    ("Q", "谷氨酰胺 Gln (Q)", ["CAA", "CAG"]),
    ("N", "天冬酰胺 Asn (N)", ["AAT", "AAC"]),
    ("K", "赖氨酸 Lys (K)", ["AAA", "AAG"]),
    ("D", "天冬氨酸 Asp (D)", ["GAT", "GAC"]),
    ("E", "谷氨酸 Glu (E)", ["GAA", "GAG"]),
    ("C", "半胱氨酸 Cys (C)", ["TGT", "TGC"]),
    ("R", "精氨酸 Arg (R)", ["CGT", "CGC", "CGA", "CGG", "AGA", "AGG"]),
    ("G", "甘氨酸 Gly (G)", ["GGT", "GGC", "GGA", "GGG"]),
]

AA3_TO_AA1 = {
    "Ala": "A", "Arg": "R", "Asn": "N", "Asp": "D", "Cys": "C",
    "Gln": "Q", "Glu": "E", "Gly": "G", "His": "H", "Ile": "I",
    "Leu": "L", "Lys": "K", "Met": "M", "Phe": "F", "Pro": "P",
    "Ser": "S", "Thr": "T", "Trp": "W", "Tyr": "Y", "Val": "V",
    "fMet": "M", "Ile2": "I",
}

ALL_CODONS = [c for _, _, cs in FAMILY_SECTIONS for c in cs]
SENSE_CODONS = [c for aa, _, cs in FAMILY_SECTIONS if aa != "Stop" for c in cs]
CODON_TO_AA = {c: aa for aa, _, cs in FAMILY_SECTIONS if aa != "Stop" for c in cs}
STOP_SET = {"TAA", "TAG", "TGA"}
COMP_TABLE = str.maketrans("ACGT", "TGCA")


def revcomp(seq: str) -> str:
    return seq.upper().translate(COMP_TABLE)[::-1]


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _stream_gzip_lines(url: str, timeout: int = 180) -> Iterable[str]:
    req = urllib.request.Request(url, headers={"User-Agent": "PlasmidDesigner/2.37"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
        with gzip.GzipFile(fileobj=resp) as gz:
            reader = io.TextIOWrapper(gz, encoding="utf-8", errors="replace")
            for line in reader:
                yield line.rstrip("\r\n")


def _fetch_primary_nuclear_seqids(spec: Dict) -> Set[str]:
    """从 *_assembly_report.txt 提取仅属于 Primary Assembly（排除 non-nuclear 线粒体及 ALT/PATCH 支架）的 RefSeq 序列号。"""
    asm = spec["assembly"]
    url = f"{spec['ftp_dir']}/{asm}_assembly_report.txt"
    req = urllib.request.Request(url, headers={"User-Agent": "PlasmidDesigner/2.37"})
    with urllib.request.urlopen(req, timeout=60, context=_ssl_context()) as resp:
        text = resp.read().decode("utf-8", errors="replace")
    seqids: Set[str] = set()
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 10:
            continue
        # 标准 10 列：0:Sequence-Name 1:Sequence-Role 2:Assigned-Molecule
        # 3:Location/Type 4:GenBank-Accn 5:Relationship 6:RefSeq-Accn
        # 7:Assembly-Unit 8:Sequence-Length 9:UCSC-style-name
        refseq_accn = cols[6].strip()
        asm_unit = cols[7].strip()
        if asm_unit == "Primary Assembly" and refseq_accn and refseq_accn != "na":
            seqids.add(refseq_accn)
    return seqids


# ==================== 高表达参考基因子集筛选规则（Sharp & Li 1987） ====================

_MAMMAL_MARKERS = {
    "EEF1A1", "EEF1G", "EEF2", "EIF4A1", "GAPDH", "ENO1", "PGK1", "PKM",
    "ALDOA", "TPI1", "LDHA", "ACTB", "ACTG1", "TUBA1B", "TUBB", "HSP90AA1",
    "HSP90AB1", "HSPA8", "PPIA", "FAU", "RACK1", "UBA52",
}
_YEAST_MARKERS = {
    "TEF1", "TEF2", "EFT1", "EFT2", "EFB1", "TIF1", "TIF2",
    "TDH1", "TDH2", "TDH3", "ENO1", "ENO2", "PGK1", "CDC19", "PDC1",
    "ADH1", "FBA1", "TPI1", "GPM1", "ACT1", "SSA1", "SSA2", "HSC82", "HSP82",
}
_ECOLI_MARKERS = {
    "TUFA", "TUFB", "FUSA", "TSF", "INFB", "INFC", "OMPA", "OMPC", "OMPF",
    "LPP", "GAPA", "ENO", "PGK", "TPIA", "FBAA", "PYKF", "ACEE", "GROL",
    "GROS", "DNAK", "ATPA", "ATPD",
}


def is_high_expression_gene(species_key: str, gene: str, protein: str) -> bool:
    g = gene.strip().upper()
    p_low = protein.lower()
    if not g or "mitochondri" in p_low or "chloroplast" in p_low or "pseudogene" in p_low or "-like" in p_low:
        return False
    if species_key in ("Human", "CHO"):
        if g in _MAMMAL_MARKERS:
            return True
        # 胞质 60S/40S 核糖体蛋白（RPL* / RPS*，排除线粒体 MRPL/MRPS 及假基因）
        if re.match(r"^RP[LS]\d+[A-Z0-9]*$", g) or re.match(r"^RPLP[012]$", g):
            return "ribosomal" in p_low or "60s" in p_low or "40s" in p_low or "ubiquitin" in p_low
        return False
    if species_key == "Yeast":
        if g in _YEAST_MARKERS:
            return True
        if re.match(r"^RP[LS]\d+[AB]?$", g) or re.match(r"^RPP[012][AB]?$", g):
            return True
        return False
    if species_key == "Ecoli_K12":
        if g in _ECOLI_MARKERS:
            return True
        if re.match(r"^RP[LSM][A-Z]$", g):
            return True
        return False
    return False


def extract_high_expr_codon_counts(spec: Dict, primary_seqids: Optional[Set[str]] = None) -> Dict:
    """流式读取 *_cds_from_genomic.fna.gz，每个高表达基因座取 1 条最优标准核 CDS 统计密码子。"""
    asm = spec["assembly"]
    url = f"{spec['ftp_dir']}/{asm}_cds_from_genomic.fna.gz"
    best_by_gene: Dict[str, Tuple[Tuple[int, int], str]] = {}

    cur_header: Optional[str] = None
    cur_chunks: List[str] = []

    def _process_record(header: str, seq: str) -> None:
        if "[pseudo=true]" in header.lower():
            return
        if primary_seqids:
            seqid_m = re.match(r"^>lcl\|([A-Za-z0-9_.]+)_cds_", header)
            if seqid_m and seqid_m.group(1) not in primary_seqids:
                return
        loc_m = re.search(r"\[gbkey=CDS\]", header)
        if not loc_m:
            return
        # 排除线粒体序列（NC_012920 / NC_001224 / NC_007938 或 header 标注 mitochondrion）
        if any(mt in header for mt in ("NC_012920", "NC_001224", "NC_007938", "location=mitochondrion")):
            return
        gene_m = re.search(r"\[gene=([^\]]+)\]", header)
        if not gene_m:
            return
        prot_m = re.search(r"\[protein=([^\]]+)\]", header)
        prot_id_m = re.search(r"\[protein_id=([^\]]+)\]", header)
        gene = gene_m.group(1).strip()
        protein = prot_m.group(1).strip() if prot_m else ""
        prot_id = prot_id_m.group(1).strip() if prot_id_m else ""

        if not is_high_expression_gene(spec["key"], gene, protein):
            return
        s = seq.upper()
        if len(s) < 120 or len(s) % 3 != 0 or set(s) - set("ACGT"):
            return
        # 检查无内部终止密码子，且末位是标准终止密码子
        if s[-3:] not in STOP_SET:
            return
        if any(s[i:i + 3] in STOP_SET for i in range(0, len(s) - 3, 3)):
            return
        # 优先 reviewed NP_/YP_ 蛋白（优于预测 XP_），其次取代表性长度（避免极端截短异构体）
        is_reviewed = 1 if (prot_id.startswith("NP_") or prot_id.startswith("YP_")) else 0
        rank = (is_reviewed, len(s))
        gkey = gene.upper()
        prev = best_by_gene.get(gkey)
        if prev is None or rank > prev[0]:
            best_by_gene[gkey] = (rank, s)

    for line in _stream_gzip_lines(url):
        if line.startswith(">"):
            if cur_header is not None:
                _process_record(cur_header, "".join(cur_chunks))
            cur_header = line
            cur_chunks = []
        else:
            cur_chunks.append(line.strip())
    if cur_header is not None:
        _process_record(cur_header, "".join(cur_chunks))

    counts = {c: 0 for c in ALL_CODONS}
    gc_bases = 0
    total_bases = 0
    for _, seq in best_by_gene.values():
        total_bases += len(seq)
        gc_bases += seq.count("G") + seq.count("C")
        for i in range(0, len(seq), 3):
            counts[seq[i:i + 3]] += 1

    return {
        "cds_count": len(best_by_gene),
        "total_codons": sum(counts.values()),
        "gc_pct": round(gc_bases * 100.0 / max(1, total_bases), 2),
        "genes_sample": sorted(best_by_gene.keys())[:15],
        "codon_counts": counts,
    }


# ==================== tRNAscan-SE GFF + RNA FASTA 反密码子提取 ====================

def _parse_gff_attrs(attr_str: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for part in attr_str.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _parse_anticodon_positions(ac_field: str) -> List[int]:
    """解析 GFF anticodon=(pos:225415..225417) 或 anticodon=(pos:complement(join(100..101,135)))
    返回按基因组坐标升序排列的 3 个 1-based 基因组位点。"""
    m = re.search(r"pos:([0-9.,()a-zA-Z_]+)", ac_field)
    if not m:
        return []
    expr = m.group(1)
    positions: List[int] = []
    for token in re.findall(r"\d+\.\.\d+|\d+", expr):
        if ".." in token:
            a_s, b_s = token.split("..", 1)
            a, b = int(a_s), int(b_s)
            lo, hi = min(a, b), max(a, b)
            positions.extend(range(lo, hi + 1))
        else:
            positions.append(int(token))
    return sorted(positions)


def _map_genomic_to_spliced_rna(
    genomic_positions: List[int],
    exons: List[Tuple[int, int]],
    strand: str,
    rna_seq: str,
) -> Optional[str]:
    """将基因组 1-based 位点通过剪接外显子链映射到 rna_from_genomic 5'->3' 序列并提取反密码子。"""
    if len(genomic_positions) != 3 or not exons or not rna_seq:
        return None
    if strand == "+":
        ordered_exons = sorted(exons, key=lambda x: x[0])
        coord_to_idx: Dict[int, int] = {}
        idx = 0
        for s, e in ordered_exons:
            for gpos in range(s, e + 1):
                coord_to_idx[gpos] = idx
                idx += 1
        if idx != len(rna_seq):
            return None
        if not all(p in coord_to_idx for p in genomic_positions):
            return None
        ac = "".join(rna_seq[coord_to_idx[p]] for p in sorted(genomic_positions))
    else:
        ordered_exons = sorted(exons, key=lambda x: x[1], reverse=True)
        coord_to_idx = {}
        idx = 0
        for s, e in ordered_exons:
            for gpos in range(e, s - 1, -1):
                coord_to_idx[gpos] = idx
                idx += 1
        if idx != len(rna_seq):
            return None
        if not all(p in coord_to_idx for p in genomic_positions):
            return None
        # 负链上 5'->3' 方向对应基因组坐标从大到小
        ac = "".join(rna_seq[coord_to_idx[p]] for p in sorted(genomic_positions, reverse=True))
    ac = ac.upper().replace("U", "T")
    return ac if len(ac) == 3 and not (set(ac) - set("ACGT")) else None


def _extract_gtrnadb_tar_counts(tar_url: str) -> Dict:
    """当 SGD/RefSeq GFF 未内联 anticodon=(pos:...) 时，从同基因组 GtRNAdb 官方 tRNAscan-SE tar.gz 提取。"""
    import tarfile

    req = urllib.request.Request(tar_url, headers={"User-Agent": "PlasmidDesigner/2.37"})
    with urllib.request.urlopen(req, timeout=60, context=_ssl_context()) as resp:
        raw_bytes = resp.read()
    aa_anticodon_counts: Dict[str, int] = defaultdict(int)
    resolved_total = 0
    with tarfile.open(fileobj=io.BytesIO(raw_bytes), mode="r:gz") as tf:
        out_member = next(
            (m for m in tf.getmembers() if "tRNAs.out" in m.name),
            None,
        )
        if out_member is None:
            raise ValueError(f"GtRNAdb archive missing tRNAs.out: {tar_url}")
        fobj = tf.extractfile(out_member)
        assert fobj is not None
        text = fobj.read().decode("utf-8", errors="replace")

    in_body = False
    for line in text.splitlines():
        if line.startswith("---"):
            in_body = True
            continue
        if not in_body or not line.strip():
            continue
        cols = [c.strip() for c in line.split("\t")]
        if len(cols) < 6:
            continue
        seq_name = cols[0].lower()
        if "chrm" in seq_name or "mito" in seq_name:
            continue
        note = cols[14].lower() if len(cols) > 14 else ""
        if "pseudo" in note:
            continue
        aa1 = AA3_TO_AA1.get(cols[4])
        ac = cols[5].upper().replace("U", "T")
        if aa1 and len(ac) == 3 and not (set(ac) - set("ACGT")):
            aa_anticodon_counts[f"{aa1}:{ac}"] += 1
            resolved_total += 1
    return {
        "total_trnas": resolved_total,
        "aa_anticodon_counts": dict(sorted(aa_anticodon_counts.items())),
    }


def extract_trna_anticodon_counts(spec: Dict, primary_seqids: Optional[Set[str]] = None) -> Dict:
    """从 *_genomic.gff.gz + *_rna_from_genomic.fna.gz（或同基因组 GtRNAdb tar.gz）提取核/染色体功能性 tRNA 拷贝数。"""
    if spec.get("gtrnadb_tar_url"):
        return _extract_gtrnadb_tar_counts(spec["gtrnadb_tar_url"])
    asm = spec["assembly"]
    gff_url = f"{spec['ftp_dir']}/{asm}_genomic.gff.gz"
    rna_url = f"{spec['ftp_dir']}/{asm}_rna_from_genomic.fna.gz"

    organelle_seqids: Set[str] = set()
    trna_records: Dict[str, Dict] = {}
    exons_by_parent: Dict[str, List[Tuple[int, int]]] = defaultdict(list)

    for line in _stream_gzip_lines(gff_url):
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 9:
            continue
        seqid, _, ftype, start_s, end_s, _, strand, _, attr_s = parts
        if primary_seqids and seqid not in primary_seqids:
            continue
        if ftype == "region":
            attrs = _parse_gff_attrs(attr_s)
            genome_tag = attrs.get("genome", "").lower()
            if genome_tag in ("mitochondrion", "chloroplast", "plastid", " mitochondrial"):
                organelle_seqids.add(seqid)
            continue
        if seqid in organelle_seqids:
            continue
        if ftype == "tRNA":
            attrs = _parse_gff_attrs(attr_s)
            if attrs.get("pseudo", "").lower() == "true":
                continue
            rna_id = attrs.get("ID", "")
            prod = attrs.get("product", "")
            # product 形如 tRNA-Ala / tRNA-Ile / tRNA-Met / tRNA-SeC
            aa_m = re.match(r"^tRNA-([A-Za-z0-9]+)$", prod)
            if not aa_m:
                continue
            aa1 = AA3_TO_AA1.get(aa_m.group(1))
            if not aa1:
                continue
            ac_pos = _parse_anticodon_positions(attrs.get("anticodon", ""))
            if len(ac_pos) != 3:
                continue
            trna_records[rna_id] = {
                "seqid": seqid,
                "start": int(start_s),
                "end": int(end_s),
                "strand": strand,
                "aa": aa1,
                "ac_pos": ac_pos,
                "locus_tag": attrs.get("locus_tag", ""),
            }
        elif ftype == "exon":
            if "Parent=rna-" not in attr_s and "gbkey=tRNA" not in attr_s:
                continue
            attrs = _parse_gff_attrs(attr_s)
            for parent in attrs.get("Parent", "").split(","):
                parent = parent.strip()
                if parent:
                    exons_by_parent[parent].append((int(start_s), int(end_s)))

    # 只保留核基因组功能性 tRNA（过滤后转成按 locus_tag 或 (seqid, start, end, strand) 索引）
    by_locus: Dict[str, List[str]] = defaultdict(list)
    by_coord: Dict[Tuple[str, int, int], str] = {}
    for rna_id, rec in list(trna_records.items()):
        if rec["seqid"] in organelle_seqids:
            del trna_records[rna_id]
            continue
        if not exons_by_parent.get(rna_id):
            exons_by_parent[rna_id] = [(rec["start"], rec["end"])]
        if rec["locus_tag"]:
            by_locus[rec["locus_tag"]].append(rna_id)
        by_coord[(rec["seqid"], rec["start"], rec["end"])] = rna_id

    # 流式读取 *_rna_from_genomic.fna.gz，只收集命中 tRNA 的序列（总内存 <1 MB）
    rna_seqs: Dict[str, str] = {}
    target_rna_id: Optional[str] = None
    chunks: List[str] = []

    def _match_header_to_rna_id(header: str) -> Optional[str]:
        if "[gbkey=tRNA]" not in header:
            return None
        # 优先按精确基因组外包络坐标 (seqid, min_pos, max_pos) 匹配
        seqid_m = re.match(r"^>lcl\|([A-Za-z0-9_.]+)_trna_", header)
        loc_m = re.search(r"\[location=([^\]]+)\]", header)
        if seqid_m and loc_m:
            nums = [int(x) for x in re.findall(r"\d+", loc_m.group(1))]
            if nums:
                rid = by_coord.get((seqid_m.group(1), min(nums), max(nums)))
                if rid:
                    return rid
        lt_m = re.search(r"\[locus_tag=([^\]]+)\]", header)
        if lt_m and lt_m.group(1) in by_locus and len(by_locus[lt_m.group(1)]) == 1:
            return by_locus[lt_m.group(1)][0]
        return None

    for line in _stream_gzip_lines(rna_url):
        if line.startswith(">"):
            if target_rna_id is not None:
                rna_seqs[target_rna_id] = "".join(chunks)
            target_rna_id = _match_header_to_rna_id(line)
            chunks = []
        elif target_rna_id is not None:
            chunks.append(line.strip())
    if target_rna_id is not None:
        rna_seqs[target_rna_id] = "".join(chunks)

    # 统计 (aa, anticodon) 与总 anticodon 计数
    aa_anticodon_counts: Dict[str, int] = defaultdict(int)
    resolved_total = 0
    for rna_id, rec in trna_records.items():
        seq = rna_seqs.get(rna_id, "")
        ac = _map_genomic_to_spliced_rna(
            rec["ac_pos"], exons_by_parent[rna_id], rec["strand"], seq
        )
        if ac:
            aa_anticodon_counts[f"{rec['aa']}:{ac}"] += 1
            resolved_total += 1

    return {
        "total_trnas": resolved_total,
        "aa_anticodon_counts": dict(sorted(aa_anticodon_counts.items())),
    }


# ==================== dos Reis (2004) / Tuller (2010) tAI 权重计算 ====================

def compute_tai_weights(
    aa_anticodon_counts: Dict[str, int],
    domain: str,
) -> Tuple[Dict[str, float], Dict[str, float], Dict[str, int]]:
    """按同工氨基酸内 Crick/Inosine 摆动配对规则计算 61 有义密码子的绝对 tAI 权重 W_c 与同义相对适应度 w_c。

    分组约束：只在同一编码氨基酸 (aa) 内的同工 tRNA 之间累加配对贡献，防止分裂密码子盒
    （如 Ile/Met、Asn/Lys、Phe/Leu、Asp/Glu、His/Gln）发生跨氨基酸伪摆动累加，并原生支持
    原核 tRNA-Ile(CAT) lysidine 修饰特异解码 ATA。
    """
    by_aa: Dict[str, Dict[str, int]] = defaultdict(dict)
    merged_ac: Dict[str, int] = defaultdict(int)
    for key, cnt in aa_anticodon_counts.items():
        aa, ac = key.split(":", 1)
        by_aa[aa][ac] = by_aa[aa].get(ac, 0) + int(cnt)
        merged_ac[ac] += int(cnt)

    w_g_u = 0.59 if domain == "eukaryote" else 0.68  # G34 : U3 wobble
    w_i_c = 0.72                                     # I34(A34) : C3 wobble
    w_i_a = 0.0001                                   # I34(A34) : A3 minor wobble
    w_u_g = 0.32                                     # U34(T34) : G3 wobble

    raw_w: Dict[str, float] = {}
    for codon in SENSE_CODONS:
        aa = CODON_TO_AA[codon]
        ac_pool = by_aa.get(aa, {})
        wc_ac = revcomp(codon)  # 完全互补反密码子 5'->3'
        prefix_2_3 = wc_ac[1:]  # 反密码子第 2,3 位必须严格互补密码子第 2,1 位
        c3 = codon[2]

        w_val = 0.0
        if c3 == "T":
            w_val += 1.0 * ac_pool.get("A" + prefix_2_3, 0)
            w_val += w_g_u * ac_pool.get("G" + prefix_2_3, 0)
        elif c3 == "C":
            w_val += 1.0 * ac_pool.get("G" + prefix_2_3, 0)
            w_val += w_i_c * ac_pool.get("A" + prefix_2_3, 0)
        elif c3 == "A":
            w_val += 1.0 * ac_pool.get("T" + prefix_2_3, 0)
            w_val += w_i_a * ac_pool.get("A" + prefix_2_3, 0)
            if domain == "prokaryote" and codon == "ATA":
                # 细菌 tRNA-Ile2(CAT) C34 经 TilS 修饰为 lysidine (k2C)，专一识别 ATA
                w_val += 1.0 * ac_pool.get("CAT", 0)
        elif c3 == "G":
            w_val += 1.0 * ac_pool.get("C" + prefix_2_3, 0)
            w_val += w_u_g * ac_pool.get("T" + prefix_2_3, 0)
        raw_w[codon] = w_val

    nonzero = [v for v in raw_w.values() if v > 0]
    w_max = max(nonzero) if nonzero else 1.0
    geom_mean = (
        math.exp(sum(math.log(v / w_max) for v in nonzero) / len(nonzero))
        if nonzero else 0.5
    )

    abs_tai: Dict[str, float] = {}
    for c in SENSE_CODONS:
        abs_tai[c] = round((raw_w[c] / w_max) if raw_w[c] > 0 else geom_mean, 6)

    rel_tai: Dict[str, float] = {}
    for aa, _, codons in FAMILY_SECTIONS:
        if aa == "Stop":
            continue
        fam_max = max(abs_tai[c] for c in codons)
        for c in codons:
            rel_tai[c] = round(abs_tai[c] / fam_max if fam_max > 0 else 1.0, 6)

    return abs_tai, rel_tai, dict(sorted(merged_ac.items()))


# ==================== YAML 渲染器 ====================

def normalize_family_fractions(counts: List[int]) -> List[float]:
    """最大余数法保留两位小数，保证同义密码子家族 fraction 精确相加为 1.00。"""
    if len(counts) == 1:
        return [1.0]
    total = sum(counts)
    if total <= 0:
        # 极端情况（如高表达子集中某终止密码子计数全落在 TAA）
        return [round(1.0 / len(counts), 2) for _ in counts]
    scaled = [c * 100.0 / total for c in counts]
    floors = [int(x) for x in scaled]
    rem = 100 - sum(floors)
    order = sorted(range(len(counts)), key=lambda i: (scaled[i] - floors[i], counts[i]), reverse=True)
    for idx in order[:rem]:
        floors[idx] += 1
    return [f / 100.0 for f in floors]


def render_high_expr_yaml(spec: Dict, stats: Dict, fetched_date: str) -> str:
    cds_count = int(stats["cds_count"])
    total_codons = int(stats["total_codons"])
    gc_pct = float(stats["gc_pct"])
    codon_counts = stats["codon_counts"]
    asm = spec["assembly"]

    lines = [
        f"# {spec['title_high']}",
        f"# 数据源: NCBI RefSeq ({asm}_cds_from_genomic.fna.gz)",
        f"# 抓取日期: {fetched_date}；筛选准则: Sharp & Li (1987) 核糖体蛋白 + 核心翻译延伸/糖酵解高表达参考基因（每基因座单条代表核 CDS）",
        f"# 高表达参考集规模: {cds_count} 代表基因 / {total_codons} 密码子 (GC={gc_pct:.3f}%)",
        "",
        f"species: {spec['species']}",
        f"taxonomy_id: {spec['taxid']}",
        "profile: high_expression",
        (
            f"data_provenance: ncbi:refseq_high_expr:{spec['taxid']} "
            f"(NCBI RefSeq {asm}, {cds_count} canonical high-expression genes / {total_codons} codons, fetched {fetched_date})"
        ),
        "",
    ]
    for _, header, codons in FAMILY_SECTIONS:
        lines.append(f"# {header}")
        counts = [int(codon_counts[c]) for c in codons]
        fracs = normalize_family_fractions(counts)
        for codon, cnt, frac in zip(codons, counts, fracs):
            per_k = cnt * 1000.0 / max(1, total_codons)
            lines.append(f"{codon}: {frac:.2f}  # per_thousand={per_k:.3f}")
        lines.append("")
    return "\n".join(lines) + "\n"


def render_trna_yaml(spec: Dict, trna_stats: Dict, fetched_date: str) -> str:
    asm = spec["assembly"]
    total_trnas = int(trna_stats["total_trnas"])
    aa_ac_counts = trna_stats["aa_anticodon_counts"]
    abs_tai, rel_tai, merged_ac = compute_tai_weights(aa_ac_counts, spec["domain"])

    lines = [
        f"# {spec['title_trna']}",
        f"# 数据源: NCBI RefSeq ({asm}_genomic.gff.gz + {asm}_rna_from_genomic.fna.gz, tRNAscan-SE)",
        f"# 抓取日期: {fetched_date}；功能性核/染色体 tRNA 基因总数: {total_trnas}（排除假基因、线粒体/细胞器与抑制子/硒代 tRNA）",
        "# 算法: dos Reis et al., Nucleic Acids Res 2004, 32:5036（同工氨基酸限定摆动矩阵 + 细菌 tRNA-Ile(CAT) lysidine 修饰）",
        "",
        f"species: {spec['species']}",
        f"taxonomy_id: {spec['taxid']}",
        f"domain: {spec['domain']}",
        f"total_trna_genes: {total_trnas}",
        (
            f"data_provenance: ncbi:refseq_trnascan:{spec['taxid']} "
            f"(NCBI RefSeq {asm}, {total_trnas} functional nuclear/chromosomal tRNA genes, fetched {fetched_date})"
        ),
        "aa_anticodon_counts:",
    ]
    for k in sorted(aa_ac_counts.keys()):
        lines.append(f"  '{k}': {int(aa_ac_counts[k])}")
    lines.append("anticodon_counts:")
    for ac in sorted(merged_ac.keys()):
        lines.append(f"  {ac}: {int(merged_ac[ac])}")
    lines.append("tai_weights:")
    for c in SENSE_CODONS:
        lines.append(f"  {c}: {abs_tai[c]:.6f}")
    lines.append("family_relative_tai:")
    for c in SENSE_CODONS:
        lines.append(f"  {c}: {rel_tai[c]:.6f}")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from-json", type=Path, help="从离线统计快照 JSON 生成 YAML")
    ap.add_argument("--save-json", type=Path, help="在线拉取后将原始统计快照保存为 JSON")
    ap.add_argument("--json-only", action="store_true", help="仅拉取并写出 --save-json，不写 YAML")
    ap.add_argument("--fetched-date", default=dt.date.today().isoformat(), help="抓取日期 YYYY-MM-DD")
    args = ap.parse_args()

    if args.from_json:
        snapshot = json.loads(args.from_json.read_text(encoding="utf-8-sig"))
    else:
        snapshot = {}
        for spec in SPECIES_SPECS:
            print(f"Fetching NCBI RefSeq high-expr CDS & tRNAscan-SE for {spec['key']} ({spec['assembly']})...")
            primary_seqids = _fetch_primary_nuclear_seqids(spec)
            he_stats = extract_high_expr_codon_counts(spec, primary_seqids=primary_seqids)
            trna_stats = extract_trna_anticodon_counts(spec, primary_seqids=primary_seqids)
            snapshot[spec["key"]] = {
                "taxid": spec["taxid"],
                "assembly": spec["assembly"],
                "high_expression": he_stats,
                "trna": trna_stats,
            }
            print(
                f"  -> {spec['key']}: {he_stats['cds_count']} high-expr genes "
                f"({he_stats['total_codons']} codons), {trna_stats['total_trnas']} tRNAs"
            )
        if args.save_json:
            args.save_json.parent.mkdir(parents=True, exist_ok=True)
            args.save_json.write_text(
                json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print(f"Saved snapshot to {args.save_json}")

    if args.json_only:
        return

    HIGH_EXPR_OUT_DIR.mkdir(parents=True, exist_ok=True)
    TRNA_OUT_DIR.mkdir(parents=True, exist_ok=True)
    for spec in SPECIES_SPECS:
        entry = snapshot[spec["key"]]
        he_yaml = render_high_expr_yaml(spec, entry["high_expression"], args.fetched_date)
        (HIGH_EXPR_OUT_DIR / spec["filename"]).write_text(he_yaml, encoding="utf-8", newline="\n")
        trna_yaml = render_trna_yaml(spec, entry["trna"], args.fetched_date)
        (TRNA_OUT_DIR / spec["filename"]).write_text(trna_yaml, encoding="utf-8", newline="\n")
        print(f"Wrote high_expression/{spec['filename']} and trna_tables/{spec['filename']}")


if __name__ == "__main__":
    main()
