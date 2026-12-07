"""Sanger 目的基因/CDS 覆盖完整性、ORF 护栏对齐与单段/join 多段蛋白翻译判读。"""

import logging
import sys
from typing import Dict, List, Optional, Tuple

from core.sanger import render_cds
from core.sanger.orf_guard import find_guarded_orf, suspect_site
from core.seq_utils import revcomp as _seq_revcomp

logger = logging.getLogger(__name__)


def _resolve_find_orf():
    """读取 core.sanger.pipeline._find_orf（兼容单测 monkeypatch.setattr(pl, '_find_orf', ...)）。"""
    pl_mod = sys.modules.get("core.sanger.pipeline")
    return getattr(pl_mod, "_find_orf", _find_orf) if pl_mod else _find_orf


_ALT_STARTS = ("ATG", "GTG", "TTG", "ATT", "CTG", "ATC", "ATA")  # 细菌起始密码子


_STOP_CODONS = {"TAA", "TAG", "TGA"}


def _find_orf(ref: str, start: int, end: int, strand: str,
              transl_table=None, codon_start=None) -> Optional[Dict]:
    """特征区间内最佳 ORF（T16 起委托 orf_guard.find_guarded_orf：校正
    只允许同读框 ±3bp 标注偏差，超出保留原标注并给 suspect）"""
    return find_guarded_orf(ref, start, end, strand, transl_table, codon_start)


def _build_cds_reports(
    ref: str, features: List[Dict], variants: List[Dict], consensus: Dict,
    _ref_pos_of=None, unresolved_sites: Optional[List[Dict]] = None,
) -> List[Dict]:
    """CDS 级别测序结论：覆盖完整性 + 共识重建 CDS 的翻译产物与参考逐位比对

    回答“整段 CDS 测序结果有没有问题”：
    - 覆盖：CDS 区间与共识覆盖区间求交，未覆盖部分按参考填充、不参与判定；
    - 编码区校正：特征边界偏差（1-3bp 很常见）时自动对齐区间内最佳 ORF，
      以真实编码区翻译，避免阅读框整体错位；
    - 嵌套去重：被更大 CDS 完全包含的小特征（如 6xHis 标签）不单独出结论；
    - 蛋白：从共识差异重建 CDS 序列（按链方向翻译），与参考翻译逐位比对，
      给出一致/不一致、移码数、无义提前终止位置与氨基酸替换清单；
      CDS 内有 N/模糊调用位点时蛋白判定降级为待定（protein_identical=None，
      goal T1；B P0-2——N 参与翻译只会产出 X，「一致」无从谈起）。
    - 多段 CDS（GenBank join，含跨原点）：各段按编码方向拼成虚拟参考后
      走同一套判读，见 _joined_cds_report。

    _ref_pos_of：内部参数，把本次调用的坐标映射回原参考坐标（仅用于
    结论文案里的位置；多段 CDS 递归时传入）。
    unresolved_sites：N/模糊调用等未决位点清单（analyze 下发，用于 CDS 待定判定）。
    """
    from Bio.Seq import Seq
    from core.sanger.annotator import group_feature_segments

    _rp = _ref_pos_of or (lambda pos: pos)

    ALT_START_CODONS = set(_ALT_STARTS)

    def _translate(seq: str, strand: str) -> str:
        s = _seq_revcomp(seq) if strand == "-" else seq
        s = s[:len(s) - len(s) % 3]  # 移码可能留下不足整密码子的尾部
        prot = str(Seq(s).translate(table=11))
        if prot and s[:3] in ALT_START_CODONS:
            prot = "M" + prot[1:]  # 细菌替代起始密码子按惯例显示为 M
        return prot[:-1] if prot.endswith("*") else prot  # 去掉末尾终止密码子

    covered_ranges = consensus.get("covered_ranges", [])
    verified_ranges = consensus.get("verified_ranges") or covered_ranges
    trusted_ranges = consensus.get("trusted_ranges") or covered_ranges

    def _span_coverage(start: int, end: int, ranges=None) -> float:
        cov = 0
        for s, e in (ranges or covered_ranges):
            lo, hi = max(s, start), min(e, end)
            if hi >= lo:
                cov += hi - lo + 1
        length = end - start + 1
        return round(cov / length * 100, 1) if length else 0.0

    L_ref = len(ref)

    def _del_positions(v: Dict) -> List[int]:
        """缺失覆盖的参考坐标。环状参考上跨原点的缺失（ref_pos+len-1 > L）
        折回 1..L（与 _joined_cds_report 的折回口径一致）；线性参考上缺失
        不会越过 L，结果与原线性区间相同"""
        a, n = int(v["ref_pos"]), int(v.get("length") or 1)
        return [(p - 1) % L_ref + 1 for p in range(a, a + n)] if L_ref else []

    def _rebuild_from_variants(start: int, end: int, vs: List[Dict]) -> str:
        """按变体列表重建区间核酸（anchor 语义：插入位于 ref_pos 与 ref_pos+1 之间）"""
        subs = {v["ref_pos"]: v["alt_base"] for v in vs if v["type"] == "substitution"}
        dels: set = set()
        for v in vs:
            if v["type"] == "deletion":
                dels.update(_del_positions(v))
        ins_at: Dict[int, List[str]] = {}
        for v in vs:
            if v["type"] == "insertion" and start <= v["ref_pos"] < end:
                ins_at.setdefault(v["ref_pos"], []).append(v["alt_base"])
        out: List[str] = []
        for pos in range(start, end + 1):
            if pos not in dels:
                out.append(subs.get(pos) or ref[pos - 1])
            for alt in ins_at.get(pos, []):
                out.append(alt)
        return "".join(out)

    def _protein_alignment(ref_prot: str, alt_prot: str) -> Dict:
        """蛋白层面全局比对（BLOSUM62，blastp 同款 gap 罚分；HGVS 要求的对比方式）

        返回一致残基数、首个分歧参考位置（0-based，含 gap 事件）、
        错义替换清单（仅对齐块内）与残基水平的插入/缺失总数。
        """
        from Bio import Align

        # 终审 C-08：任一侧为空（如起始密码子突变为终止 → alt 截断为空串）
        # 时 Biopython 抛 ValueError: sequence has zero length，整份分析 500。
        # 空比对 = 全部残基为 gap 事件的退化对齐，直接构造结果。
        if not ref_prot or not alt_prot:
            return {
                "identical": 0,
                "aligned_ref": 0,
                "aligned_alt": 0,
                "first_diff": 0,
                "subs": [],
                "gap_residues": len(ref_prot) + len(alt_prot),
            }
        aligner = Align.PairwiseAligner()
        try:
            from Bio.Align import substitution_matrices
            aligner.substitution_matrix = substitution_matrices.load("BLOSUM62")
        except Exception:
            aligner.match_score = 2
            aligner.mismatch_score = -1
        aligner.open_gap_score = -11
        aligner.extend_gap_score = -1
        best = aligner.align(ref_prot, alt_prot)[0]

        blocks = best.aligned
        identical = 0
        aligned_ref = 0
        aligned_alt = 0
        first_diff: Optional[int] = None
        prev_ref_end = 0
        subs: List[str] = []
        for (rs, re_), (qs, qe_) in zip(blocks[0], blocks[1]):
            if rs > prev_ref_end and first_diff is None:
                first_diff = prev_ref_end  # 比对 gap：参考缺失或 alt 插入残基
            for k in range(re_ - rs):
                a, b = ref_prot[rs + k], alt_prot[qs + k]
                if a == b:
                    identical += 1
                else:
                    if first_diff is None:
                        first_diff = rs + k
                    subs.append(f"{a}{rs + k + 1}{b}")
            aligned_ref += re_ - rs
            aligned_alt += qe_ - qs
            prev_ref_end = re_
        if first_diff is None and aligned_ref < len(ref_prot):
            first_diff = aligned_ref  # 尾部参考残基在 alt 中缺失
        return {
            "identical": identical,
            "aligned_ref": aligned_ref,
            "aligned_alt": aligned_alt,
            "first_diff": first_diff if first_diff is not None else len(ref_prot),
            "subs": subs,
            "gap_residues": (len(ref_prot) - aligned_ref) + (len(alt_prot) - aligned_alt),
        }

    reports: List[Dict] = []
    # 嵌套去重：被更大 CDS 完全包含的小特征（如 6xHis 标签）不单独出结论
    cds_feats = [f for f in (features or []) if f.get("type") == "CDS"]
    cds_groups = group_feature_segments(cds_feats)
    nested_ids = {
        id(f)
        for f in cds_feats
        for g in cds_feats
        if g is not f
        and int(g["start"]) <= int(f["start"]) and int(f["end"]) <= int(g["end"])
        and (int(g["end"]) - int(g["start"])) > (int(f["end"]) - int(f["start"]))
    }
    for group in cds_groups:
        if len(group) > 1:
            # 多段 CDS 的各段不参与嵌套去重（段本身不是独立编码区）
            reports.extend(_joined_cds_report(ref, group, variants, consensus,
                                              unresolved_sites=unresolved_sites))
            continue
        f = group[0]
        if id(f) in nested_ids:
            continue
        feat_start, feat_end = int(f["start"]), int(f["end"])
        if feat_start < 1 or feat_end > len(ref) or feat_start > feat_end:
            continue
        strand = f.get("strand") or "+"
        # 编码区校正（T16 护栏）：特征边界常有 1-3bp 偏差（如起点多含上游
        # 碱基），对齐区间内最佳 ORF 后再翻译，此后 start/end 均指真实编码
        # 区；偏差超出 ±3bp 同读框护栏 → 保留原标注并记 orf_annotation_suspect
        # （标注疑点交人工确认，不被静默改写）
        orf = _resolve_find_orf()(ref, feat_start, feat_end, strand,
                        transl_table=f.get("transl_table"),
                        codon_start=f.get("codon_start"))
        start, end = (orf["orf_start"], orf["orf_end"]) if orf else (feat_start, feat_end)
        if orf and orf.get("suspect") and unresolved_sites is not None:
            # 注意不能写 (unresolved_sites or [])：空列表为假值会拿到新
            # 抛弃列表，位点丢失
            unresolved_sites.append(
                suspect_site(feat_start, feat_end, f.get("name") or "CDS"))
        # 读框注（S7 第 4 片：结构化，文案在 render_cds.frame_note_text）
        if orf and (start, end) != (feat_start, feat_end):
            frame = {"kind": "orf_shift",
                     "feat_start": int(_rp(feat_start)), "feat_end": int(_rp(feat_end)),
                     "start": int(_rp(start)), "end": int(_rp(end)),
                     "shift_side": "start" if start != feat_start else "end",
                     "shift_bp": int(abs(start - feat_start) if start != feat_start
                                     else abs(end - feat_end))}
        elif (end - start + 1) % 3:
            frame = {"kind": "len_not_mult3", "length": end - start + 1}
        else:
            frame = None
        cov_pct = _span_coverage(start, end)
        # verified 口径（goal T3；B P0-4）：verified/trusted 覆盖随报告下发
        # （verified_percent 字段 + coverage 区块 + 导出小写标注），full 判定
        # 与状态语义的切换随 T5 ROI / T12 可信区变宽落地——T3 单独切换会让
        # 短 CDS（首端硬区占比高）的对照组误降级（约束：对照组不得变红）
        cov_verified = _span_coverage(start, end, verified_ranges)
        cov_trusted = _span_coverage(start, end, trusted_ranges)
        cov_ok = cov_pct >= 99
        # CDS 内的 N/模糊调用位点（goal T1；B P0-2）：重建时置 N（翻译产出
        # X），蛋白判定降级待定——「N 读成参考碱基」的老口径会把错义位点的
        # 蛋白误报成与设计一致
        n_sites = [u for u in (unresolved_sites or [])
                   if u.get("kind") in ("n_call", "iupac")
                   and start <= int(u.get("ref_pos") or 0) <= end]
        n_in_cds = len(n_sites)
        base = {
            "name": f.get("name") or "CDS",
            "start": start,
            "end": end,
            "strand": strand,
            "covered_percent": cov_pct,
            "verified_percent": cov_verified,
            "trusted_percent": cov_trusted,
            "coverage_status": "full" if cov_ok else ("uncovered" if cov_pct <= 0 else "partial"),
            # 目的基因模式的分析目标标记（cds_extract 伪特征）；结论头据此做
            # 覆盖资格判定（_conclusion_summary）。全质粒模式的 CDS 无此键
            **({"analysis_target": True} if f.get("analysis_target") else {}),
        }
        if cov_pct <= 0:
            reports.append({
                **base,
                "ref_protein_length": None,
                "alt_protein_length": None,
                "protein_identical": None,
                "premature_stop_aa": None,
                "frameshift_count": 0,
                "aa_changes": [],
                "consequences": [],
                "synonymous_count": 0,
                "pending_low_confidence": 0,
                "verdict": render_cds.uncovered_text(),
            })
            continue

        ref_prot = _translate(ref[start - 1:end], strand)

        # 变体是否影响该 CDS：替换/缺失按碱基区间与 CDS 相交判定；
        # 插入发生在 ref_pos 与 ref_pos+1 之间，插入点严格落在 CDS 内部
        #（anchor ∈ [start, end-1]）才影响该 CDS，紧贴边界的插入不改变 CDS 自身序列
        def _affects(v: Dict) -> bool:
            if v.get("type") == "insertion":
                return start <= v["ref_pos"] < end
            if v.get("type") == "deletion":
                return any(start <= p <= end for p in _del_positions(v))
            return start <= v["ref_pos"] <= end

        in_cds = [v for v in variants if _affects(v)]
        # 置信度分层：低置信变异（峰级证据/Q 值不支持，疑似测序噪声）不计入
        # 确证判定，单独提示待复核——避免噪声推翻整段 CDS 结论。
        # S5：三态只读 SiteCall 写回的 status（sitecall.site_status 唯一入口）
        from core.sanger.sitecall import site_status
        confirmed = [v for v in in_cds if site_status(v) == "confirmed"]
        pending = [v for v in in_cds if site_status(v) != "confirmed"]
        # 重建不掺 N：N 位点按参考填充参与翻译，N 的影响只体现为「判定待定」
        # （protein_identical=None）——若把 N 强制掺进产物，X 残基会把
        # 「没读清」误算成「与设计不一致」（未决 ≠ 反证）
        alt_nt_full = _rebuild_from_variants(start, end, confirmed)
        alt_prot_raw = _translate(alt_nt_full, strand)
        stop_idx = alt_prot_raw.find("*")  # 内部终止（-1 为无）
        alt_prot = alt_prot_raw[:stop_idx] if stop_idx >= 0 else alt_prot_raw
        indels = [v for v in confirmed if v.get("type") in ("insertion", "deletion")]
        # 移码自判定：删除按其实际落入 CDS 的碱基数取模——跨边界删除只有
        # 部分落在 CDS 内时，按变体全长取模会误判 inframe/frameshift
        #（不依赖全局注释——注释器只看变体自身所在特征，会漏掉边界插入）
        def _indel_len_in_cds(v: Dict) -> int:
            vlen = int(v.get("length") or 1)
            if v["type"] == "insertion":
                return vlen  # anchor 落在 CDS 内部（_affects 已保证）
            return sum(1 for p in _del_positions(v) if start <= p <= end)
        frameshifts = [v for v in indels if _indel_len_in_cds(v) % 3 != 0]
        inframe_ins = sum(1 for v in indels if v["type"] == "insertion" and int(v.get("length") or 1) % 3 == 0)
        inframe_del = sum(1 for v in indels if v["type"] == "deletion" and int(v.get("length") or 1) % 3 == 0)
        protein_identical = ref_prot == alt_prot_raw
        # ✓ 资格门（CDS 层，goal T1；B P0-2）：CDS 内有 N/模糊调用时蛋白
        # 「一致」无从判定（该位点可能是任何错义/无义），降级待定（None）；
        # 确证损伤（False）保留——真差异证据优先于未决提示
        if n_in_cds and protein_identical:
            protein_identical = None

        # 起始/终止密码子状态（参考方向核酸层面判定，参照 VEP/snpEff 的 start_lost/stop_lost）

        def _orient(s: str) -> str:
            return _seq_revcomp(s) if strand == "-" else s

        start_codons = {"ATG"} | ALT_START_CODONS
        stop_codons = {"TAA", "TAG", "TGA"}
        ref_o = _orient(ref[start - 1:end])
        alt_o = _orient(alt_nt_full)
        alt_o_codons = alt_o[:len(alt_o) - len(alt_o) % 3]
        start_lost = ref_o[:3] in start_codons and alt_o[:3] not in start_codons
        # 移码下整个下游阅读框已改变，参考终止密码子无从谈起，不报 stop_lost
        stop_lost = (
            not frameshifts
            and len(ref_o) >= 3 and ref_o[-3:] in stop_codons
            and (len(alt_o_codons) < 3 or alt_o_codons[-3:] not in stop_codons)
        )

        # CDS 区间内的 DNA 替换数（确证变体，用于同义突变统计）
        dna_subs = sum(
            1 for v in confirmed
            if v.get("type") == "substitution" and start <= v["ref_pos"] <= end
        )

        aln = _protein_alignment(ref_prot, alt_prot)
        first_diff = aln["first_diff"]  # 0-based；一致前缀长度
        aa_diffs = [] if frameshifts else aln["subs"]  # 移码区的“替换”是移码噪声，不列
        # 同义计数仅在无移码/无内部终止时可靠（错义数来自蛋白比对）
        synonymous = max(0, dna_subs - len(aa_diffs)) if not frameshifts and stop_idx < 0 else 0

        # Sequence Ontology 标准后果词表（与 VEP/snpEff/bcftools csq 对齐，按影响从高到低）
        consequences: List[str] = []
        if stop_idx >= 0:
            consequences.append("stop_gained")
        if stop_lost:
            consequences.append("stop_lost")
        if start_lost:
            consequences.append("start_lost")
        if frameshifts:
            consequences.append("frameshift_variant")
        if inframe_ins:
            consequences.append("inframe_insertion")
        if inframe_del:
            consequences.append("inframe_deletion")
        if aa_diffs:
            consequences.append("missense_variant")
        if synonymous:
            consequences.append("synonymous_variant")

        # S7 第 4 片：结论句所需的结构化事实（位置已映射回原参考坐标），
        # 文案在 render_cds.verdict_text 生成
        def _pv(v: Dict) -> Dict:
            d = {k: v[k] for k in ("type", "length", "ref_base", "alt_base",
                                   "low_reason") if k in v}
            d["ref_pos"] = int(_rp(v["ref_pos"]))
            return d

        pending_impact = None
        pending_plain: List[Dict] = []
        pending_conflicted: List[Dict] = []
        if pending:
            would_change = _translate(_rebuild_from_variants(start, end, in_cds), strand) != alt_prot_raw
            pending_impact = "would_change" if would_change else "no_effect"
            pending_plain = [_pv(v) for v in pending if not v.get("cross_read_conflict")]
            pending_conflicted = [
                {**_pv(v), "reads": list((v.get("cross_read_conflict") or {}).get("reads") or [])}
                for v in pending if v.get("cross_read_conflict")]
        confirmed_subs = []
        if frameshifts or stop_idx >= 0:
            confirmed_subs = [_pv(v) for v in confirmed
                              if v.get("type") == "substitution" and start <= v["ref_pos"] <= end]
        cds_facts = {
            "name": base["name"],
            "cov_pct": cov_pct,
            "frame": frame,
            "protein_identical": protein_identical,
            "n_in_cds": n_in_cds,
            "n_positions": sorted(int(u["ref_pos"]) for u in n_sites),
            "aa_diffs": list(aa_diffs),
            "ref_len": len(ref_prot),
            "alt_len": len(alt_prot),
            "frameshifts": [_pv(v) for v in frameshifts],
            "first_diff": int(first_diff),
            "stop_idx": int(stop_idx),
            "start_lost": [ref_o[:3], alt_o[:3]] if start_lost else None,
            "stop_lost": bool(stop_lost),
            "inframe_ins": inframe_ins,
            "inframe_del": inframe_del,
            "inframe_bp": sum(int(v.get("length") or 1) for v in indels
                              if int(v.get("length") or 1) % 3 == 0),
            "synonymous": synonymous,
            "confirmed_subs": confirmed_subs,
            "pending_impact": pending_impact,
            "pending_plain": pending_plain,
            "pending_conflicted": pending_conflicted,
        }
        verdict = render_cds.verdict_text(cds_facts)
        reports.append({
            **base,
            "coverage_status": "full" if cov_ok else "partial",
            "ref_protein_length": len(ref_prot),
            "alt_protein_length": len(alt_prot),
            "protein_identical": protein_identical,
            "premature_stop_aa": stop_idx + 1 if stop_idx >= 0 else None,
            "frameshift_count": len(frameshifts),
            "aa_changes": aa_diffs[:10],
            "consequences": consequences,
            "synonymous_count": synonymous,
            "pending_low_confidence": len(pending),
            # N/模糊调用位点的机器字段（goal T1；B P0-2）：待定判定与前端渲染用
            "n_in_cds": n_in_cds,
            "pending_impact": pending_impact,
            "cds_facts": cds_facts,
            "verdict": verdict,
        })
    return reports


def _joined_cds_report(
    ref: str, parts: List[Dict], variants: List[Dict], consensus: Dict,
    unresolved_sites: Optional[List[Dict]] = None,
) -> List[Dict]:
    """多段 CDS（GenBank join，含环状质粒跨原点的 join(2701..3000,1..300)）

    各段按编码方向拼接成虚拟参考（正链即段顺序；负链段逆序拼正链序列，
    其反向互补即编码序列），把变体与覆盖区间映射到虚拟坐标后复用单段
    判读；报告的 start/end 映射回原参考坐标（跨原点时 start > end），
    并附 segments 列出编码区实际落在参考上的各段（编码方向顺序）。
    段间链方向不一致（反式剪接）时无法拼接，不出报告。
    """
    strands = {p.get("strand") or "+" for p in parts}
    if len(strands) != 1:
        return []
    strand = strands.pop()
    L = len(ref)
    fwd = list(reversed(parts)) if strand == "-" else list(parts)
    vmap: List[int] = []  # 虚拟坐标（0-based 下标）→ 原参考 1-based 坐标
    part_vranges: List[Tuple[int, int]] = []  # 各段（fwd 顺序）的虚拟 1-based 区间
    for p in fwd:
        s, e = int(p["start"]), int(p["end"])
        if s < 1 or e > L or s > e:
            return []
        part_vranges.append((len(vmap) + 1, len(vmap) + e - s + 1))
        vmap.extend(range(s, e + 1))
    inv: Dict[int, List[int]] = {}
    for k, pos in enumerate(vmap, 1):
        inv.setdefault(pos, []).append(k)
    vref = "".join(ref[pos - 1] for pos in vmap)

    vvars: List[Dict] = []
    for v in variants:
        t, a = v.get("type"), int(v["ref_pos"])
        if t == "substitution":
            vvars.extend({**v, "ref_pos": k} for k in inv.get(a, []))
        elif t == "insertion":
            # 插入位于 a 与 a+1 之间：两者在虚拟序列中也相邻才算落在 CDS 内
            nxt = a % L + 1 if L else a + 1
            vvars.extend({**v, "ref_pos": k} for k in inv.get(a, [])
                         if k < len(vmap) and vmap[k] == nxt)
        elif t == "deletion":
            n = int(v.get("length") or 1)
            ks = sorted(k for i in range(n) for k in inv.get((a - 1 + i) % L + 1, []))
            run_start = prev = None
            for k in ks + [None]:
                if k is not None and prev is not None and k == prev + 1:
                    prev = k
                    continue
                if run_start is not None:
                    vvars.append({**v, "ref_pos": run_start, "length": prev - run_start + 1})
                run_start = prev = k

    covered = bytearray(L + 2)
    for s, e in consensus.get("covered_ranges", []):
        for pos in range(max(1, int(s)), min(L, int(e)) + 1):
            covered[pos] = 1
    vcov: List[Tuple[int, int]] = []
    for k, pos in enumerate(vmap, 1):
        if covered[pos]:
            if vcov and vcov[-1][1] == k - 1:
                vcov[-1] = (vcov[-1][0], k)
            else:
                vcov.append((k, k))

    head = parts[0]
    vfeat = {"name": head.get("name") or "CDS", "type": "CDS",
             "start": 1, "end": len(vref), "strand": strand}
    # N/模糊调用位点同样映射进虚拟坐标（蛋白判定待定口径与单段一致）
    vns: List[Dict] = []
    for u in unresolved_sites or []:
        if u.get("kind") in ("n_call", "iupac"):
            vns.extend({**u, "ref_pos": k} for k in inv.get(int(u["ref_pos"]), []))
    reports = _build_cds_reports(vref, [vfeat], vvars, {"covered_ranges": vcov},
                                 _ref_pos_of=lambda k: vmap[k - 1],
                                 unresolved_sites=vns)
    for r in reports:
        vs, ve = int(r["start"]), int(r["end"])
        segs = []
        for ps, pe in part_vranges:
            lo, hi = max(ps, vs), min(pe, ve)
            if lo <= hi:
                segs.append([vmap[lo - 1], vmap[hi - 1]])
        if strand == "-":
            segs.reverse()
        r["start"], r["end"] = vmap[vs - 1], vmap[ve - 1]
        r["segments"] = segs
    return reports


def _cds_reports_safe(ref: str, features: List[Dict], variants: List[Dict],
                      consensus: Dict,
                      unresolved_sites: Optional[List[Dict]] = None) -> List[Dict]:
    """CDS 判读（终审 C-08）：意外异常降级为单条失败报告，不得让一条
    畸形特征（空蛋白比对、非法翻译边界等）拖垮整份多 read 分析。
    独立成函数供 analyze 先于结论文本调用（verdict 需要它）。"""
    try:
        return _build_cds_reports(ref, features, variants, consensus,
                                  unresolved_sites=unresolved_sites)
    except Exception as e:
        logger.exception("CDS 判读整体失败，降级为占位报告")
        return [{
            "name": "CDS",
            "start": 0,
            "end": 0,
            "strand": "+",
            "covered_percent": 0.0,
            "coverage_status": "partial",
            "ref_protein_length": None,
            "alt_protein_length": None,
            "protein_identical": None,
            "premature_stop_aa": None,
            "frameshift_count": 0,
            "aa_changes": [],
            "consequences": [],
            "synonymous_count": 0,
            "pending_low_confidence": 0,
            "verdict": render_cds.failed_text(type(e).__name__),
        }]
