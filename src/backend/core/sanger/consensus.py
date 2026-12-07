"""Sanger 多 read Phred 加权共识投票、列质量与模糊位点提取（从 pipeline.py 拆出）。"""

import math
from typing import Dict, List, Optional, Tuple

from core.sanger import peak_shape
from core.sanger.aligner import fold_pos, merge_coverage
from core.sanger.evidence import _iupac_merge
from core.sanger.overlap import find_discordances
from core.sanger.params import DEGRADED_READ_SHARE
from core.sanger.readmap import ReadRefMap


def _variant_key(v: Dict) -> Tuple[int, str, str, int]:
    """归一化后的合并 key：同一 indel 无论被哪个 caller/read 报在哪一等价位都聚合。

    长度必须入 key：同一锚点上长度不同的删除（如 polyA 少 2 个 vs 少 3 个）
    是不同的构建体，不能合并——否则 support_reads 虚增、长度取决于 read 顺序。
    """
    return (int(v["ref_pos"]), v.get("type", ""), v.get("alt_base", "").upper(),
            int(v.get("length") or 1))


def _phred_weight(q: float) -> float:
    """Phred Q → 投票权重：log10(3p/e)，e = 10^(-Q/10)、p = 1 - e

    即「该列为 read 所报碱基」相对「为另外三种之一」的对数似然比，独立
    read 的票直接相加就是各候选碱基的后验比较（phred/phrap 的口径）；
    Q 截在 [2, 60]，保证权重为正、极端 Q 不至于一票压死其余全部 read。"""
    q = min(60.0, max(2.0, float(q)))
    e = 10.0 ** (-q / 10.0)
    return math.log10(3.0 * (1.0 - e) / e)


def _column_quality(aln: Dict, L: int, circular: bool
                    ) -> Tuple[Dict[int, int], Dict[int, int]]:
    """由逐列对齐视图得到 read 在每个参考位点（0-based 投票下标）的 Q

    返回 (base_q, ins_q)：base_q 为参考列上的 read Q（read 缺失列取左右
    相邻 read 碱基 Q 的较小者）；ins_q 为插入碱基 Q 的均值，键为插入点
    右侧参考位点。视图缺失或与比对长度不符时返回空表（调用方用 mean_q）。"""
    av = aln.get("aligned") or {}
    ref_al = av.get("ref_aligned") or ""
    read_al = av.get("read_aligned") or ""
    qs = av.get("q_aligned") or []
    if not ref_al or len(qs) != len(ref_al) or len(read_al) != len(ref_al):
        return {}, {}
    n = len(ref_al)
    # read 缺失列没有自己的 Q：取左右最近 read 碱基 Q 的较小者
    left = [0] * n
    last = None
    for i in range(n):
        if read_al[i] != "-":
            last = qs[i]
        left[i] = last
    right = [0] * n
    last = None
    for i in range(n - 1, -1, -1):
        if read_al[i] != "-":
            last = qs[i]
        right[i] = last

    def idx(p: int) -> int:
        return (fold_pos(p, L) - 1) if circular else p - 1

    base_q: Dict[int, int] = {}
    ins_q: Dict[int, int] = {}
    pos = int(av.get("ref_start") or aln.get("ref_start") or 1)
    ins_buf: List[int] = []
    for i in range(n):
        if ref_al[i] == "-":
            ins_buf.append(qs[i])
            continue
        if ins_buf:
            ins_q[idx(pos)] = int(round(sum(ins_buf) / len(ins_buf)))
            ins_buf = []
        if read_al[i] == "-":
            flank = [x for x in (left[i], right[i]) if x is not None]
            base_q[idx(pos)] = min(flank) if flank else 0
        else:
            base_q[idx(pos)] = qs[i]
        pos += 1
    if ins_buf:
        ins_q[idx(pos)] = int(round(sum(ins_buf) / len(ins_buf)))
    return base_q, ins_q


# 模糊调用（N 与 IUPAC 简并码）：它们可以代表"该 read 在这里没读清"，
# 但不能压过另一条 read 干净读出的具体碱基（见 _pick_base_vote）
_AMBIGUOUS_BASES = frozenset("NRYSWKMBDHVU")


def _pick_base_vote(cell: Dict[str, float]) -> str:
    """多位点投票的胜出键：明确碱基优先于 N/IUPAC 模糊调用。

    单 read 覆盖时调用方根本不走这里（以该 read 为准，N 如实保留）。
    多个 read 打平时，只要有一条 read 给出具体碱基（ACGT 或插入/缺失），
    就选它在权重最高的那个；只有全场都是模糊调用时才让 N 胜出——
    否则"一条 read 读 N、另一条干净读出参考碱基"会让共识序列出现 N。
    插入（"+A"）与缺失（"-"）不是模糊调用，照常参与。"""
    definite = {k: w for k, w in cell.items() if k not in _AMBIGUOUS_BASES}
    return max((definite or cell).items(), key=lambda kv: kv[1])[0]


def _merged_zone_artifact(v: Dict, src: Optional[Dict]) -> bool:
    """变异是否落在源 read 的合并压缩窗内、且只靠单条 read 支撑。

    read 在那段同聚物区没有可分辨证据（逐位判定含 indel 锚点都不可信），
    所以单 read 报告一律降级；但跨 read 互证一致（support_reads >= 2）的
    变异不受影响——各 read 的证据是独立的，合并压缩只削弱其中一条。"""
    if src is None or v.get("confidence") == "low":
        return False
    if (v.get("support_reads") or 1) >= 2:
        return False
    positions = set()
    for zone in src.get("poly_merged_zones") or []:
        positions.update(zone.get("positions") or ())
    return v.get("read_pos") in positions


def _build_consensus(reference: str, read_results: List[Dict],
                     skip_keys: Optional[set] = None,
                     unresolved_keys: Optional[set] = None,
                     circular: bool = False) -> Dict:
    """按参考坐标逐位质量加权投票生成共识序列

    每个 read 在其覆盖的每个参考位点投一票，票投给它在该位点的观测：
    参考碱基，或该处变体（替换碱基 / 缺失 '-' / 插入 '+ALT'，插入记在插入点
    右侧位点）。票的权重取该列自身的 Q（aligned.q_aligned，经 _phred_weight
    由错误概率换算成对数似然比）——Sanger read 沿读长单调退化，后段低 Q
    误判不应与前段高 Q 正确调用同权；无逐列 Q 时退回 read 的 mean_q。
    单 read 覆盖的位点显式以该 read 为准（模拟人工核对）；多 read 覆盖时
    按列 Q 加权多数，孤立低质量差异被压制。

    skip_keys：rejected（有正面反证被互检定案）变体的 key 集合。这些调用
    不写入共识——该 read 在此处按参考碱基投票（T1 三态：只有 rejected
    可以从判定中剔除）。

    unresolved_keys：证据不足（低置信）变体的 key 集合。这些位点不再回填
    参考碱基：unresolved 替换输出 IUPAC 合并码（如 K=R? K=G/T），unresolved
    indel 照实写入共识并在 diffs 标 unresolved: true——「没读清」不冒充
    「与参考一致」（goal T1；A 3.3）。

    circular=True：环状参考，跨原点 read 的展开坐标、跨原点的缺失与
    原点处（L 与 1 之间）的插入都按环折回，不再有「参考末端之后」的插入。
    """
    L = len(reference)

    def _idx(p: int) -> int:  # 1-based 参考坐标 → 0-based 投票下标（环状折回）
        return (fold_pos(p, L) - 1) if circular else p - 1

    votes: List[Dict[str, float]] = [{} for _ in range(L)]
    voters: List[List[str]] = [[] for _ in range(L)]   # 每位点各 read 的观测
    end_insert_votes: Dict[str, float] = {}  # 参考末端之后的插入（无右侧锚定位）
    end_insert_voters: Dict[str, int] = {}   # 各候选插入的票数（单票 → unresolved）
    # 重叠区分歧明细（goal T21；A 4.4）：非参考票全记，热位点（已出现非参
    # 考票）上的参考票也记——分歧判定与各 read 调用/Q 下发都用它
    voter_info: Dict[int, List[Dict]] = {}
    hot_pos: set = set()

    for r in read_results:
        mean_q = float(r.get("mean_q") or 0)
        aln = r["alignment"]
        base_q, ins_q = _column_quality(aln, L, circular)
        observed: Dict[int, str] = {}      # 投票下标 → 该 read 的非参考观测
        obs_q: Dict[int, float] = {}       # 插入票的 Q（插入碱基自身的 Q）
        for v in aln["variants"]:
            if skip_keys and _variant_key(v) in skip_keys:
                continue
            if v["type"] == "substitution":
                idx = _idx(v["ref_pos"])
                if 0 <= idx < L:
                    observed[idx] = v["alt_base"].upper()
            elif v["type"] == "deletion":
                for k in range(v["length"]):
                    idx = _idx(v["ref_pos"] + k)
                    if 0 <= idx < L:
                        observed[idx] = "-"
            elif v["type"] == "insertion":
                idx = _idx(v["ref_pos"] + 1)  # 插入点右侧参考位置
                key = f"+{v['alt_base'].upper()}"
                q = ins_q.get(idx, v.get("quality", mean_q))
                if 0 <= idx < L:
                    observed[idx] = key
                    obs_q[idx] = q
                elif idx == L:
                    # 参考末端之后的插入（无右侧锚定位）。T25.3 与 skip_keys
                    # 同口径：rejected（skip_keys）与 unresolved（低置信）票
                    # 不参与定插——单 low 票不把插入写进共识
                    if skip_keys and _variant_key(v) in skip_keys:
                        continue
                    if unresolved_keys and \
                            (L, "insertion", v.get("alt_base", "").upper(),
                             int(v.get("length") or 1)) in unresolved_keys:
                        continue
                    end_insert_votes[key] = end_insert_votes.get(key, 0.0) + _phred_weight(q)
                    end_insert_voters[key] = end_insert_voters.get(key, 0) + 1
        # read 在参考列上调用为 N/IUPAC 的位点：投它自己的调用，而不是默认投参考碱基——
        # 否则只有 N 覆盖的位点会被参考碱基悄悄填上，拼接结果看起来就是参考序列
        ambig = _ambiguous_columns(aln, L, circular)
        for pos in range(aln["ref_start"], aln["ref_end"] + 1):
            if circular:
                pos = fold_pos(pos, L)
            if 1 <= pos <= L:
                i = pos - 1
                key = observed.get(i) or ambig.get(i) or reference[i].upper()
                q = obs_q.get(i, base_q.get(i, mean_q))
                w = _phred_weight(q)
                votes[i][key] = votes[i].get(key, 0.0) + w
                voters[i].append(key)
                if key != reference[i].upper():
                    hot_pos.add(i)
                if i in hot_pos:
                    voter_info.setdefault(i, []).append(
                        {"read": r.get("filename") or "?", "call": key,
                         "q": q, "w": w})

    consensus_chars: List[str] = []
    char_ref: List[int] = []      # 每个共识字符对应的参考位点（插入碱基记插入点右侧位点）
    char_cov: List[bool] = []     # 该字符是否来自 read 实测（False = 未测位置的参考填充）
    diffs: List[Dict] = []  # 共识与参考的差异位（供前端高亮，人工核对最终构建体）
    covered: List[bool] = []
    # 近平局分歧位点（goal T21；A 4.4）：共识输出 IUPAC 合并码，不再静默
    # 按投票顺序取一边；分歧记录随共识下发
    discordances = find_discordances(voter_info, reference)
    discordance_map = {_idx(d["ref_pos"]): d for d in discordances}

    def _emit(chars, pos: int, cov: bool) -> None:
        for ch in chars:
            consensus_chars.append(ch)
            char_ref.append(pos)
            char_cov.append(cov)

    for pos in range(1, L + 1):
        cell = votes[pos - 1]
        if not cell:
            _emit(reference[pos - 1].upper(), pos, False)
            covered.append(False)
            continue
        covered.append(True)
        d = discordance_map.get(_idx(pos))
        if d is not None:
            _emit(d["consensus"], pos, True)
            diffs.append({
                "ref_pos": pos, "ref_base": reference[pos - 1].upper(),
                "cons_base": d["consensus"],
                "cons_index": len(consensus_chars) - 1,
                "unresolved": True, "overlap_discordance": True,
            })
            continue
        if len(voters[pos - 1]) == 1:
            best_key = voters[pos - 1][0]   # 单 read 覆盖：以该 read 为准
        else:
            best_key = _pick_base_vote(cell)

        def _is_unresolved(key: str) -> bool:
            if not unresolved_keys:
                return False
            if key.startswith("+"):
                # 插入票挂在锚点右侧参考位（ref_pos+1），变体 key 用左侧锚位
                # ——查表前折回锚位（环状 pos=1 时锚为 L）
                anchor = ((pos - 2) % L) + 1
                return (anchor, "insertion", key[1:], len(key) - 1) in unresolved_keys
            if key == "-":
                return (pos, "deletion", "-", 1) in unresolved_keys or \
                    any(k[0] == pos and k[1] == "deletion" for k in unresolved_keys)
            return (pos, "substitution", key, 1) in unresolved_keys

        if best_key.startswith("+"):
            alt = best_key[1:]
            cons_index = len(consensus_chars)
            _emit(alt, pos, True)
            # 插入只新增碱基，紧跟其后的参考碱基必须保留，
            # 否则共识序列会悄悄吞掉插入位点右侧的参考碱基
            _emit(reference[pos - 1].upper(), pos, True)
            diffs.append({
                "ref_pos": pos, "ref_base": "-", "cons_base": alt,
                "cons_index": cons_index,
                **({"unresolved": True} if _is_unresolved(best_key) else {}),
            })
        elif best_key == "-":
            diffs.append({
                "ref_pos": pos, "ref_base": reference[pos - 1].upper(), "cons_base": "-",
                **({"unresolved": True} if _is_unresolved(best_key) else {}),
            })
        else:
            unresolved_sub = (best_key != reference[pos - 1].upper()
                              and _is_unresolved(best_key))
            # unresolved 替换：共识输出 IUPAC 合并码（ref 与 alt 的并集），
            # 不再回填参考碱基冒充「与参考一致」
            _emit(_iupac_merge(reference[pos - 1], best_key)
                  if unresolved_sub else best_key, pos, True)
            if best_key != reference[pos - 1].upper():
                diffs.append({
                    "ref_pos": pos, "ref_base": reference[pos - 1].upper(),
                    "cons_base": _iupac_merge(reference[pos - 1], best_key)
                    if unresolved_sub else best_key,
                    "cons_index": len(consensus_chars) - 1,
                    **({"unresolved": True} if unresolved_sub else {}),
                })

    if end_insert_votes:
        best_key = max(end_insert_votes.items(), key=lambda kv: kv[1])[0]
        alt = best_key[1:]
        cons_index = len(consensus_chars)
        _emit(alt, L, True)
        # 单票（仅一条 read 报告该末端插入）：照实写入但标 unresolved，
        # 不冒充已验证序列（与主循环插入位点的 unresolved 口径一致）
        diffs.append({"ref_pos": L, "ref_base": "-", "cons_base": alt,
                      "cons_index": cons_index,
                      **({"unresolved": True}
                         if end_insert_voters.get(best_key, 0) <= 1 else {})})

    covered_ranges = merge_coverage(
        [(i + 1, i + 1) for i, c in enumerate(covered) if c], L
    )
    # 峰形退化区段（goal v3.1 X1，read 级占比 ≥30%）不算实测覆盖：从共识
    # 覆盖区间里扣除，使 measured 口径与 coverage_ranges 同源（SC6 的
    # 500bp 退化段 → measured 掉到缺口口径 → partial + read_shortfall）。
    # 小段退化（SC10 的尾端 3%）保留为实测、由 verified 排除——那是
    # 「读了但读不清」，不是「没测到」。
    _bad_ref = set()
    for r in read_results:
        if peak_shape.degraded_share(r) < DEGRADED_READ_SHARE:
            continue
        rmap = ReadRefMap.from_alignment(r)
        zone = r.get("reliable_zone") or {}
        z0, z1 = int(zone.get("start") or 1), int(zone.get("end") or 0)
        for ds, de in (r.get("degraded_ranges") or []):
            for rp in range(ds, de + 1):
                # 只扣「本来算实测」的碱基：可信区外（含尾端硬区）已被
                # verified/trusted 排除，重复扣除会把 S17 的实测覆盖切掉
                if z1 and not (z0 <= rp <= z1):
                    continue
                rf = rmap.read_to_ref(rp)
                if rf:
                    _bad_ref.add(int(rf))
    if _bad_ref:
        covered_ranges = merge_coverage(
            [(i + 1, i + 1) for i, c in enumerate(covered)
             if c and (i + 1) not in _bad_ref], L)
    coverage = sum(1 for c in covered if c) / L if L else 0.0
    sequence = "".join(consensus_chars)
    segments = _read_segments(sequence, char_ref, char_cov)
    return {
        "sequence": sequence,
        "covered_ranges": covered_ranges,
        "coverage_percent": round(coverage * 100, 2),
        "diffs": diffs,
        # 重叠区近平局分歧记录（goal T21）：ref_pos/calls/vote_gap/consensus
        "overlap_discordances": discordances,
        # 由 read 实测拼接出的连续片段（不含未测位置的参考填充）；
        # cons_start/cons_end 为 sequence 内 1 起始闭区间，ref_start/ref_end 为参考坐标
        "segments": segments,
        "assembled_length": sum(len(g["sequence"]) for g in segments),
    }


def _read_segments(sequence: str, char_ref: List[int], char_cov: List[bool]) -> List[Dict]:
    """把共识序列中 read 实测的字符切成连续片段。

    共识序列为了坐标对齐用参考碱基填充了未测位置；用户要的「拼接结果」是
    测序结果本身拼出来的序列，因此单独给出实测片段。片段按共识下标切分，
    有插入/缺失时与参考坐标不再一一对应，下游一律用 cons_start/cons_end 切。"""
    out: List[Dict] = []
    i, n = 0, len(sequence)
    while i < n:
        if not char_cov[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and char_cov[j + 1]:
            j += 1
        out.append({
            "cons_start": i + 1, "cons_end": j + 1,
            "ref_start": char_ref[i], "ref_end": char_ref[j],
            "sequence": sequence[i:j + 1],
        })
        i = j + 1
    return out


def _ambiguous_columns(aln: Dict, L: int, circular: bool) -> Dict[int, str]:
    """read 在参考列上的 N/IUPAC 调用：{0-based 投票下标: 调用字符}"""
    av = aln.get("aligned") or {}
    ref_al = av.get("ref_aligned") or ""
    read_al = av.get("read_aligned") or ""
    if not ref_al or len(read_al) != len(ref_al):
        return {}
    out: Dict[int, str] = {}
    pos = int(av.get("ref_start") or aln.get("ref_start") or 1)
    for rc, qc in zip(ref_al, read_al):
        if rc == "-":
            continue
        q = qc.upper()
        if q not in ("A", "C", "G", "T", "-"):
            out[(fold_pos(pos, L) - 1) if circular else pos - 1] = q
        pos += 1
    return out
