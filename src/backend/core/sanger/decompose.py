"""tracy decompose 解卷积输出解析与等位判读（goal T10；A 3.6）

tracy v0.9.1 实测产物为 outprefix.json 与 outprefix.align1/.align2/.align3：
- outprefix.json 含 alt1align/alt2align（等位对参考比对串，带 '-' gap）、
  allele1align/allele2align（双等位比对串）与 allele1fraction/allele2fraction；
- outprefix.align1/.align2 首段为 >Alt1 / >Alt2 FASTA 记录，随后紧跟 >ref
  第二条记录及 ALIGNMENT SCORE / #--- 文本比对框。

解析顺序：JSON 优先（优先取 tracy v0.9.1 实测字段 alt1align/alt2align 或
allele1align/allele2align，兼容旧形状 alleles[] / allele1+allele2 /
primary+secondary；剥离比对 gap '-' 还原纯 ACGTN 等位序列）→ 退回
outprefix.align1/.align2（仅读取首条 FASTA 记录并剥离 '-'，截断后续 >ref
与 ASCII 比对块）。两条等位各自走与主流程同一套比对 + CDS 判读
（annotate_decomposed_allele），直接回答「主/次克隆各自是否正确」；
任一等位与设计不符由 verdict 记 allele_mismatch（pending）。
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from typing import Dict, List, Optional, Tuple


_ALIGN_FRAC_RE = re.compile(r"Estimated allelic Fraction:\s*([0-9]*\.?[0-9]+)", re.IGNORECASE)


def try_tracy_decompose(ab1_path: str, ref_fasta: str) -> Optional[List[Dict]]:
    """若 tracy 可用，对混合样品执行 decompose，返回两条等位基因序列。

    产物解析见模块 docstring；无 tracy / 运行失败 / 无可解析产物一律
    返回 None（调用方降级为不解卷积，终审 C-09 同款隔离）。"""
    from core.sanger.pipeline import TRACY_BIN  # 延迟导入避免环回

    tracy = shutil.which(TRACY_BIN) or (TRACY_BIN if os.path.isfile(TRACY_BIN) else None)
    if not tracy:
        return None
    try:
        with tempfile.TemporaryDirectory() as td:
            out_prefix = os.path.join(td, "dec")
            proc = subprocess.run(
                [tracy, "decompose", "-r", ref_fasta, "-o", out_prefix, ab1_path],
                capture_output=True, text=True, timeout=120,
            )
            if proc.returncode != 0:
                return None
            alleles = _parse_decompose_output(out_prefix)
            return alleles or None
    except (OSError, subprocess.SubprocessError):
        return None


def _clean_allele_seq(raw: str) -> str:
    """去除空白与比对 gap '-'，仅当全为合法碱基 ACGTN 时返回非空串。"""
    cleaned = "".join(str(raw).split()).upper()
    if not cleaned or not (set(cleaned) <= set("ACGTN-")):
        return ""
    ungapped = cleaned.replace("-", "")
    return ungapped if ungapped and set(ungapped) <= set("ACGTN") else ""


def _read_first_fasta_record(path: str) -> Tuple[str, Optional[float]]:
    """读取 .align1/.align2 中的首条等位 FASTA 记录（忽略后续 >ref 与文本比对框）。"""
    chunks: List[str] = []
    seen_header = False
    fraction: Optional[float] = None
    with open(path, encoding="utf-8") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line:
                if chunks:
                    break
                continue
            if line.startswith(">"):
                if seen_header or chunks:
                    break
                seen_header = True
                m = _ALIGN_FRAC_RE.search(line)
                if m:
                    try:
                        fraction = round(float(m.group(1)), 4)
                    except ValueError:
                        fraction = None
                continue
            upper = line.upper()
            if not (set(upper) <= set("ACGTN-")):
                break
            chunks.append(upper)
    return _clean_allele_seq("".join(chunks)), fraction


def _read_fasta_seq(path: str) -> str:
    seq, _ = _read_first_fasta_record(path)
    return seq


def _alleles_from_json(data) -> List[Dict]:
    """解析 decompose JSON 的等位序列（支持 tracy v0.9.1 实测字段及兼容形状）。"""
    out: List[Dict] = []
    if isinstance(data, dict):
        # 1) tracy v0.9.1 实测结构：alt1align/alt2align（对参考比对串）或 allele1align/allele2align
        for k1, k2 in (("alt1align", "alt2align"), ("allele1align", "allele2align")):
            s1, s2 = data.get(k1), data.get(k2)
            if isinstance(s1, str) and isinstance(s2, str):
                u1, u2 = _clean_allele_seq(s1), _clean_allele_seq(s2)
                if u1 and u2:
                    for u, fk in ((u1, "allele1fraction"), (u2, "allele2fraction")):
                        entry: Dict = {"sequence": u, "source": "json"}
                        fv = data.get(fk)
                        if isinstance(fv, (int, float)) and not isinstance(fv, bool):
                            entry["fraction"] = round(float(fv), 4)
                        out.append(entry)
                    return out

    cands: List = []
    if isinstance(data, list):
        cands = data
    elif isinstance(data, dict):
        if isinstance(data.get("alleles"), list):
            cands = data["alleles"]
        else:
            for k in ("allele1", "allele2", "primary", "secondary"):
                if isinstance(data.get(k), str):
                    cands.append({"sequence": data[k]})
    for e in cands:
        raw_seq = e if isinstance(e, str) else \
            (e.get("sequence") or e.get("seq") or "") if isinstance(e, dict) else ""
        seq = _clean_allele_seq(raw_seq)
        if seq:
            entry = {"sequence": seq, "source": "json"}
            if isinstance(e, dict) and isinstance(e.get("fraction"), (int, float)):
                entry["fraction"] = round(float(e["fraction"]), 4)
            out.append(entry)
    return out


def _parse_decompose_output(out_prefix: str) -> List[Dict]:
    """产物解析：JSON 优先，退回 .align1/.align2（首条 FASTA 记录）"""
    jp = out_prefix + ".json"
    if os.path.isfile(jp):
        try:
            with open(jp, encoding="utf-8") as fh:
                als = _alleles_from_json(json.load(fh))
            if als:
                return als
        except (ValueError, OSError):
            pass  # JSON 缺失/结构不识别 → 退回 align 文件
    out: List[Dict] = []
    for suffix in (".align1", ".align2"):
        p = out_prefix + suffix
        if os.path.isfile(p):
            seq, frac = _read_first_fasta_record(p)
            if seq:
                entry: Dict = {"sequence": seq, "source": suffix}
                if frac is not None:
                    entry["fraction"] = frac
                out.append(entry)
    return out


def annotate_decomposed_allele(al: Dict, ref: str, features: List[Dict]) -> None:
    """解卷积等位走与主流程同一套比对 + CDS 判读（goal T10；A 3.6）。

    就地写入 cds_reports / variants / identity；判读失败降级为空报告，
    不拖垮整份分析（终审 C-09 同款隔离）。等位无跨 read 互检，蛋白判定
    按单 read 口径。"""
    from core.sanger.aligner import align_read, merge_coverage
    from core.sanger.pipeline import _cds_reports_safe
    from core.sanger import indel_norm

    try:
        aln = align_read(al.get("sequence") or "", ref)
        # 等位序列是线性化产物，indel 归一化按线性口径（环状折回不适用）
        vs = [indel_norm.normalize_left(ref, v)
              for v in (aln.get("variants") or [])]
        covered = merge_coverage([(int(aln["ref_start"]), int(aln["ref_end"]))],
                                 len(ref))
        cov = sum(e - s + 1 for s, e in covered) / max(1, len(ref)) * 100
        consensus = {"covered_ranges": covered,
                     "coverage_percent": round(cov, 1),
                     "verified_ranges": covered, "trusted_ranges": covered,
                     "sequence": al.get("sequence") or ""}
        al["cds_reports"] = _cds_reports_safe(ref, features, vs, consensus)
        al["variants"] = [{"ref_pos": v["ref_pos"], "type": v.get("type"),
                           "length": int(v.get("length") or 1),
                           "alt_base": v.get("alt_base")} for v in vs]
        al["identity"] = aln.get("identity")
    except Exception:  # noqa: BLE001
        al["cds_reports"] = []


def decompose_and_annotate(ab1_path: str, ref_fasta: str, ref_seq: str,
                           features: List[Dict]) -> Optional[List[Dict]]:
    """decompose + 每等位判读（routes 单点入口；goal T10）"""
    als = try_tracy_decompose(ab1_path, ref_fasta)
    if not als:
        return None
    for al in als:
        annotate_decomposed_allele(al, ref_seq, features)
    return als
