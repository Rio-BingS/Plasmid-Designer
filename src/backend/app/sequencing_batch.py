"""批量测序分析的归组与逐组分析（与 FastAPI 请求上下文无关的纯流程）

网页批量端点（app/routes/sequencing_routes._run_batch）与离线脚本
（scripts/batch_sequencing_report.py）共用本模块：归组 → 逐组跑 Sanger
管线 → 一句话结论 → 对外 payload，保证两端结论、整理包内容不会各自漂移。

请求相关的部分（上传读取、数量上限的 HTTP 报错、分析记录登记与持久化、
访问令牌）留在路由里，经 register 回调与参数注入。

文件条目约定（两端一致）：{"name", "ext", "stem", "bytes"}，离线脚本额外带
"path"（原始文件路径，供整理清单追溯）。
"""

import logging
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from app import sequencing_store
from core.sanger.batch import (
    READ_EXTS, excel_conclusion, feature_alias_names, match_files,
    match_reference_aliases, norm_stem,
)
from core.sanger.pipeline import analyze
from core.sanger.primer_check import library_primers
from core.sanger.review import build_queue
from core.sanger.reference_parser import parse_reference_topology

logger = logging.getLogger(__name__)

# register(label, ref_seq, features, res) -> (analysis_id, record)
Register = Callable[[str, str, List[Dict], Dict], Tuple[str, Dict]]


def reference_circular(topology: Optional[bool]) -> bool:
    """参考拓扑 → 是否按环状比对：文件明确标 linear 才按线性；标 circular
    或未标明（FASTA）按环状——测序验证的参考绝大多数是质粒，且环状比对
    对不跨原点的 read 结果与线性完全一致，误判为环状的代价最低。"""
    return topology is not False


def group_batch_uploads(
    reads: List[Dict], refs: List[Dict], rows: Optional[List[Dict]]
):
    """把 reads/refs 归组到各质粒

    reads/refs 每项：{"name", "ext", "stem", "bytes"}。
    带信息表（rows 非 None）时用 core.sanger.match_files（引物列→reads、
    质粒名称→图谱）；无信息表时按包含关系归组——每个图谱自成一个质粒，
    测序文件名主干包含且仅包含一个图谱主干时归入该质粒。

    返回 (ordered_names, per_plasmid, unmatched)：
    per_plasmid: 质粒名 -> {"reference": {"file","how"}|None, "reads": [{"file","how"}]}
    """
    if rows is not None:
        per_plasmid, unmatched = match_files(rows, reads + refs)
        ordered = [r["name"] for r in rows]
        ordered += [n for n in per_plasmid if n not in set(ordered)]
        return ordered, per_plasmid, unmatched

    per_plasmid: Dict[str, Dict] = {}
    unmatched: List[Dict] = []
    for r in refs:
        raw_stem = r["name"].rsplit(".", 1)[0] if "." in r["name"] else r["name"]
        if norm_stem(raw_stem) in {norm_stem(k) for k in per_plasmid}:
            unmatched.append({"file": r, "reason": "已存在同名图谱，本文件未采用"})
            continue
        per_plasmid[raw_stem] = {
            "reference": {"file": r, "how": "文件名即质粒名"},
            "reads": [],
        }
    for f in reads:
        cands = {k: norm_stem(k) for k in per_plasmid if norm_stem(k) and norm_stem(k) in f["stem"]}
        if not cands:
            unmatched.append({"file": f, "reason": "文件名不包含任何图谱名"})
            continue
        # 图谱名互为前缀时（MX 与 MX2）取最长包含（最具体者），仍有并列才放弃
        best_len = max(len(v) for v in cands.values())
        best = sorted(k for k, v in cands.items() if len(v) == best_len)
        if len(best) > 1:
            unmatched.append({"file": f,
                              "reason": f"文件名同时包含多个图谱名（{'、'.join(best)[:80]}），无法唯一归组"})
        else:
            per_plasmid[best[0]]["reads"].append({"file": f, "how": "文件名包含图谱名"})
    return list(per_plasmid.keys()), per_plasmid, unmatched


def plasmid_groups(ordered: List[str], per_plasmid: Dict[str, Dict]) -> List[Dict]:
    """质粒模式归组 → 统一的 groups 结构（与克隆模式 match_clone_files 同形）"""
    return [{"plasmid": p, "clone": "", "reference": per_plasmid[p]["reference"],
             "reads": per_plasmid[p]["reads"],
             "scope_text": per_plasmid[p].get("scope_text") or ""} for p in ordered]


def _read_ref_bytes(path) -> Optional[bytes]:
    """离线条目（只有 path）按需读字节；读不到返回 None"""
    if path is None:
        return None
    try:
        return Path(str(path)).read_bytes()
    except OSError:
        return None


def rescue_references_by_features(
    groups: List[Dict],
    unmatched: List[Dict],
    rows: Optional[List[Dict]],
    *,
    all_refs: Optional[List[Dict]] = None,
    cds_mode: bool = False,
) -> List[Dict]:
    """图谱文件名对不上时，改用文件内部的 CDS/gene 名称反查归组。

    1. 信息表模式（rows 非空）：未匹配的图谱按内部 CDS/gene 名称反查质粒名称，
       候选唯一才认领；开启 cds_mode 时，对仍缺图谱的分组额外允许在整批已上传
       图谱（all_refs）中按内部 CDS 名唯一匹配共享同一多基因图谱。
    2. 无信息表 + 目的基因模式（rows 为 None 且 cds_mode=True）：未匹配的 .ab1
       read 按文件名主干匹配各图谱内部的 CDS/gene 名称，唯一命中某张图谱时归入该组。"""
    if not rows:
        if not cds_mode or not groups or not unmatched:
            return unmatched
        from core.sanger.cds_extract import _stem_hits

        group_aliases: List[Tuple[Dict, set]] = []
        for g in groups:
            rf = ((g.get("reference") or {}).get("file")) or {}
            data = rf.get("bytes")
            if data is None and rf.get("path"):
                data = _read_ref_bytes(rf.get("path"))
            if not data:
                continue
            try:
                _s, feats, _t = parse_reference_topology(rf["name"], data)
            except Exception:  # noqa: BLE001
                continue
            aliases = set(feature_alias_names(feats))
            if aliases:
                group_aliases.append((g, aliases))
        if not group_aliases:
            return unmatched

        remaining_reads: List[Dict] = []
        for u in unmatched:
            f = (u or {}).get("file") or {}
            if f.get("ext") not in READ_EXTS:
                remaining_reads.append(u)
                continue
            stem = norm_stem(f.get("stem") or f.get("name") or "")
            matched_groups: List[Tuple[Dict, str]] = []
            for grp, aliases in group_aliases:
                hits = _stem_hits(stem, aliases)
                if len(hits) == 1:
                    cname, how = next(iter(hits.items()))
                    matched_groups.append((grp, f"{cname}: {how}"))
                elif len(hits) > 1:
                    # 同一图谱内同时撞上多个 CDS，仍可先归入该图谱（具体范围在逐组阶段判歧义）
                    matched_groups.append((grp, "、".join(sorted(hits)[:3])))
            if len(matched_groups) == 1:
                grp, detail = matched_groups[0]
                grp["reads"].append({"file": f, "how": f"文件名匹配图谱内 CDS（{detail}）"})
            else:
                remaining_reads.append(u)
        return remaining_reads

    names = {r["name"] for r in rows if r.get("name")}
    if not names:
        return unmatched
    remaining: List[Dict] = []
    for u in unmatched:
        ref_file = (u or {}).get("file") or {}
        if ref_file.get("ext") in READ_EXTS:
            remaining.append(u)
            continue
        data = ref_file.get("bytes")
        if data is None:  # 离线脚本的条目只带 path，字节按需从磁盘读
            data = _read_ref_bytes(ref_file.get("path"))
        if data is None:
            remaining.append(u)
            continue
        try:
            _seq, features, _topo = parse_reference_topology(
                ref_file["name"], data)
        except Exception:  # noqa: BLE001 解析失败保持原说明，不影响归组
            remaining.append(u)
            continue
        plasmid, how = match_reference_aliases(
            feature_alias_names(features), names)
        if plasmid is None:
            remaining.append(u)
            continue
        free = [g for g in groups
                if g.get("plasmid") == plasmid and g.get("reference") is None]
        if not free:
            remaining.append(u)  # 已有图谱：原来的说明更准确
            continue
        for g in free:
            g["reference"] = {"file": ref_file, "how": how}

    # 开启目的基因模式时：允许多个质粒行按各自 CDS 名共享同一张已上传多基因图谱
    if cds_mode and all_refs and any(g.get("reference") is None for g in groups):
        parsed_refs: List[Tuple[Dict, List[str]]] = []
        for rf in all_refs:
            data = rf.get("bytes")
            if data is None and rf.get("path"):
                data = _read_ref_bytes(rf.get("path"))
            if not data:
                continue
            try:
                _s, feats, _t = parse_reference_topology(rf["name"], data)
            except Exception:  # noqa: BLE001
                continue
            aliases = feature_alias_names(feats)
            if aliases:
                parsed_refs.append((rf, aliases))
        for g in groups:
            if g.get("reference") is not None or not g.get("plasmid"):
                continue
            cands: List[Tuple[Dict, str]] = []
            for rf, aliases in parsed_refs:
                hit, how = match_reference_aliases(aliases, {g["plasmid"]})
                if hit:
                    cands.append((rf, how))
            if len(cands) == 1:
                rf, how = cands[0]
                g["reference"] = {"file": rf, "how": how}
    return remaining


def _group_reference_meta(ref_file: Optional[Dict]) -> Optional[Dict]:
    """10e③：组参考的文件级元数据（GenBank COMMENT 里的避开酶）；失败不阻断"""
    if not ref_file:
        return None
    f = ref_file.get("file") or {}
    data = f.get("bytes")
    if data is None and f.get("path"):
        data = _read_ref_bytes(f.get("path"))
    if not data:
        return None
    try:
        from core.sanger.reference_parser import parse_reference_meta
        return parse_reference_meta(f.get("name") or "", data) or None
    except Exception:
        return None


def _parse_group_reference(ref_file: Dict, max_ref_bp: Optional[int]):
    """解析一个分组的参考图谱 → (ref_seq, features, circular)；失败返回异常对象"""
    try:
        ref_seq, features, topology = parse_reference_topology(
            ref_file["file"]["name"], ref_file["file"]["bytes"])
        if len(ref_seq) < 50:
            raise ValueError(f"参考序列过短（{len(ref_seq)} bp），无法比对")
        # 终审 C-01：长度上限（批量一次可能解析多个大图谱，
        # 无上限时逐个跑局部比对会拖垮整批）
        if max_ref_bp is not None and len(ref_seq) > max_ref_bp:
            raise ValueError(
                f"参考序列过长（{len(ref_seq)} bp > {max_ref_bp} bp）："
                "请截取待验证区段后重新分析")
        return (ref_seq, features, reference_circular(topology))
    except Exception as e:  # noqa: BLE001 失败也缓存，同质粒后续克隆不再重复解析
        return e


def parse_group_references(groups: List[Dict],
                           max_ref_bp: Optional[int] = None,
                           *,
                           cds_mode: bool = False) -> Dict[str, object]:
    """预先解析各分组将参与比对的参考图谱，返回 {质粒名: 解析结果或异常}。

    只解析「有图谱且有 read」的分组（与 run_batch_groups 的惰性解析范围
    一致）；开启 cds_mode 时暂不在预解析处拦截超长参考（交逐组 prepare_scope_mode
    按 W8 窗口裁剪后再校验上限）；结果原样传给 run_batch_groups(ref_cache=...)。"""
    cap = None if cds_mode else max_ref_bp
    cache: Dict[str, object] = {}
    for g in groups:
        if g["reference"] and g["reads"] and g["plasmid"] not in cache:
            cache[g["plasmid"]] = _parse_group_reference(g["reference"], cap)
    return cache


def estimate_batch_cost(groups: List[Dict], ref_cache: Dict[str, object]) -> int:
    """批次计算量估算：Σ(参考长度 bp × 该组 read 数)，单位 bp·read。

    局部比对的耗时与内存都随「参考长度 × read 数」线性增长（read 长度
    约 1 kb 量级，视为常数）；解析失败或无图谱的分组不跑比对，不计入。"""
    total = 0
    for g in groups:
        entry = ref_cache.get(g["plasmid"]) if g["reference"] and g["reads"] else None
        if isinstance(entry, tuple):
            total += len(entry[0]) * len(g["reads"])
    return total


def run_batch_groups(
    groups: List[Dict], min_q: int, register: Register,
    max_ref_bp: Optional[int] = None,
    ref_cache: Optional[Dict[str, object]] = None,
    soft_timeout: Optional[float] = None,
    zone=None,
    batch_controls: Optional[List[Optional[Dict]]] = None,
    poly_thresholds: Optional[Dict] = None,
    enzymes=None,
    cds_mode: bool = False,
    cds_name: Optional[str] = None,
) -> Tuple[List[Dict], Dict[str, Dict]]:
    """逐组跑管线并给出一句话结论，返回 (items, records_by_id)

    每组恰好产出一个 item，顺序与 groups 一致（整理包打包依赖此对应）。
    成功分析的组经 register 登记并取回 (analysis_id, record)；record 即整理包
    报告与 分析结果.json 的数据来源。单组失败不阻断批次。

    ref_cache：parse_group_references 的结果（已解析的图谱直接复用）。
    batch_controls：与 groups 对齐的批内对照证据（离线流式批次逐组调用时
    由全批预扫描算好传入，见 scripts/batch_sequencing_report.py）；None 时
    在本次调用的分组之间计算（网页端整批一次调用）。
    soft_timeout：批次墙钟软时限（秒）。只在开始比对下一组之前检查——
    工作线程无法被安全中断，正在比对的组总会跑完；超时后剩余分组不再
    比对，结论记为「分析失败：…超过时限…」，已完成的分组照常返回。
    """
    records_by_id: Dict[str, Dict] = {}
    items: List[Dict] = []
    pending: List[Dict] = []
    # 同一质粒多个克隆共用一张图谱：解析结果（或异常）按质粒缓存
    ref_cache = {} if ref_cache is None else ref_cache
    deadline = (time.monotonic() + soft_timeout) if soft_timeout else None
    for gi, g in enumerate(groups):
        plasmid, clone = g["plasmid"], g["clone"]
        ref_file = g["reference"]
        n_reads = len(g["reads"])
        label = f"{clone} {plasmid}".strip() or plasmid or "sample"
        item = {
            "plasmid": plasmid,
            "clone": clone or None,
            "status": "analyzed",
            "conclusion": "",
            "analysis_id": None,
            "reference_name": ref_file["file"]["name"] if ref_file else None,
            "reference_source": ref_file.get("how") if ref_file else None,
            "reference_from_design": bool(ref_file and ref_file.get("from_design")),
            "reference_length": None,
            "read_count": n_reads,
            "variant_count": 0,
            "pending_count": 0,
            "coverage_percent": None,
            "target_cds": None,
            "scope_source": None,
        }
        if ref_file is None and n_reads == 0:
            item["status"] = "not_found"
            item["conclusion"] = (f"未找到克隆 {clone} 的图谱或测序文件" if clone
                                  else "未在文件夹中找到该质粒的测序文件或图谱")
            items.append(item)
            continue

        res = None
        # W10（PL §C5）+ P2 批量目的基因模式：优先级 user（信息表验证范围列）>
        # cds_target（目的基因模式）> design_insert（历史设计补全插入边界）> 未声明
        scope_obj, scope_note, cds_note = None, "", ""
        _scope_text = (g.get("scope_text") or "").strip()
        if ref_file and n_reads:
            if deadline is not None and time.monotonic() > deadline:
                item["status"] = "failed"
                item["conclusion"] = (
                    f"分析失败：本批次运行超过 {int(soft_timeout)} 秒的时限，"
                    "该组未比对；请拆分为更小的批次后重新分析")
                items.append(item)
                continue
            ref_entry = ref_cache.get(plasmid)
            if ref_entry is None:
                ref_entry = _parse_group_reference(
                    ref_file, None if cds_mode else max_ref_bp)
                ref_cache[plasmid] = ref_entry
            if isinstance(ref_entry, Exception):
                item["status"] = "failed"
                item["conclusion"] = f"分析失败：{ref_entry}"
                items.append(item)
                continue
            ref_seq, features, circular = ref_entry
            full_ref, full_circular = None, False
            if _scope_text:
                from core.sanger.scope import resolve_scope
                scope_obj, scope_note = resolve_scope(
                    _scope_text, features, len(ref_seq), normalize=False)
            elif cds_mode:
                import os as _os
                from core.sanger import cds_extract
                ref_stem = _os.path.splitext(_os.path.basename(ref_file["file"]["name"]))[0]
                read_names = [r["file"]["name"] for r in g["reads"]]
                try:
                    ref2, feats2, scope_obj, circ2, t_cds = cds_extract.resolve_batch_group_scope(
                        ref_seq, features, ref_stem, plasmid, read_names,
                        explicit_name=(cds_name or "").strip() or None,
                        circular=circular,
                        max_ref_bp=max_ref_bp or cds_extract.MAX_REF_BP_DEFAULT,
                    )
                    item["target_cds"] = t_cds or None
                    if ref2 is not ref_seq:
                        full_ref, full_circular = ref_seq, circular
                    ref_seq, features, circular = ref2, feats2, circ2
                except cds_extract.CdsResolveError as exc:
                    cds_note = str(exc)
                    if exc.candidates:
                        cds_note += "；可选 CDS：" + "、".join(c["name"] for c in exc.candidates[:6])
            elif ref_file.get("design_insert_range"):
                from core.sanger.scope import resolve_scope
                scope_obj, _ = resolve_scope(
                    None, [], len(ref_seq),
                    insert_range=ref_file["design_insert_range"],
                    infer=True, circular=circular,
                )

            if max_ref_bp is not None and len(ref_seq) > max_ref_bp:
                item["status"] = "failed"
                item["conclusion"] = (
                    f"分析失败：参考序列过长（{len(ref_seq)} bp > {max_ref_bp} bp）："
                    "请截取待验证区段后重新分析")
                items.append(item)
                continue

            # goal v3.1 X5 §3.5：批量路径**不套用**范围记忆——信息表里
            # 一行一个构建，若某行留空就从记忆带出范围，整批会被上一次的
            # 单一范围污染；批量必须逐行显式声明（留空即未声明口径）
            try:
                ab1s = [(r["file"]["name"], r["file"]["bytes"]) for r in g["reads"]]
                _lib = library_primers()
                _pmap = {}
                for _r in g["reads"]:
                    _pn = _r.get("primer")
                    if not _pn:
                        continue
                    _pr = _lib.get(str(_pn).lower())
                    if _pr:
                        _pmap[_r["file"]["name"]] = {
                            "name": _pr["name"], "seq": _pr["seq"],
                            "direction": _pr["direction"]}
                _kw = dict(min_q=min_q, circular=circular, zone_params=zone,
                           primer=(_pmap or None), scope=scope_obj,
                           full_ref=full_ref, full_circular=full_circular,
                           poly_thresholds=poly_thresholds, enzymes=enzymes,
                           reference_meta=_group_reference_meta(ref_file))
                res = analyze(ab1s, ref_seq, features, **_kw)
                pending.append({"gi": gi, "item": item, "label": label, "ref_seq": ref_seq,
                                "features": features, "ab1s": ab1s, "kw": _kw,
                                "res": res, "n_reads": n_reads,
                                "scope_note": scope_note, "scope_text": _scope_text,
                                "cds_note": cds_note})
                items.append(item)
                continue
            except Exception as e:  # noqa: BLE001 单个质粒失败不阻断批次
                item["status"] = "failed"
                item["conclusion"] = f"分析失败：{e}"
                if scope_note:
                    item["conclusion"] = (f"范围无法识别：{_scope_text}"
                                          f"（{scope_note}）。" + item["conclusion"])
                elif cds_note:
                    item["conclusion"] = f"目的基因未定位（{cds_note}）。" + item["conclusion"]
                items.append(item)
                continue

        if ref_file and n_reads == 0:
            item["status"] = "no_reads"
            item["conclusion"] = (f"已找到参考图谱，但未匹配到克隆 {clone} 的测序文件（.ab1）"
                                  if clone else
                                  "已找到参考图谱，但未匹配到它的测序文件（.ab1）")
        elif ref_file is None:
            item["status"] = "no_reference"
            item["conclusion"] = excel_conclusion(label, None, n_reads, False)
        else:
            item["conclusion"] = excel_conclusion(label, res, n_reads, True)
        if scope_note:
            # W10：范围无法识别——回填提示，该组按未声明口径分析，不阻塞
            item["conclusion"] = (f"范围无法识别：{_scope_text}（{scope_note}）。"
                                  + item["conclusion"])
        items.append(item)
    _finalize_batch_controls(pending, register, records_by_id, deadline,
                             batch_controls=batch_controls)
    return items, records_by_id


def compute_batch_evidence(entries: List[Tuple[str, str, Dict]]) -> Dict[str, Dict]:
    """[(组键, 参考序列, 第一遍结果)] → {组键: 单组对照证据}（网页/离线共用）"""
    from core.sanger import batch_control as bc
    return bc.compute([{"clone": k, "ref_key": bc.ref_key(seq), "ref_len": len(seq),
                        "result": res} for k, seq, res in entries])


def _finalize_batch_controls(pending: List[Dict], register: Register,
                             records_by_id: Dict[str, Dict],
                             deadline: Optional[float],
                             batch_controls: Optional[List[Optional[Dict]]] = None) -> None:
    """批内同引物克隆互为对照（2026-11-11，core.sanger.batch_control）。

    第一遍各组独立分析完成后：同参考、同引物（同方向且比对起点相近）、
    不同克隆的 read 互为对照，判出「批内背景」双峰位点；有背景位点的组
    带证据重跑一遍 analyze，使 verdict、结论正文、Excel 全部同源更新。
    再统一登记与回填结论。重跑失败或超时则保留第一遍结果（不阻断）。"""
    from core.sanger import batch_control as bc
    evidence: Dict[str, Dict] = {}
    if batch_controls is not None:
        evidence = {str(p["gi"]): batch_controls[p["gi"]] for p in pending
                    if p["gi"] < len(batch_controls) and batch_controls[p["gi"]]}
    elif len(pending) >= 2:
        try:
            evidence = compute_batch_evidence(
                [(str(p["gi"]), p["ref_seq"], p["res"]) for p in pending])
        except Exception:  # noqa: BLE001 对照计算失败不影响第一遍结果
            logger.exception("批内对照计算失败，保留第一遍结果")
            evidence = {}
    if evidence:
        for p in pending:
            ev = evidence.get(str(p["gi"]))
            if not ev:
                continue
            if deadline is not None and time.monotonic() > deadline:
                continue
            if bc.background_positions(ev) and any(bc.background_positions(ev).values()):
                try:
                    p["res"] = analyze(p["ab1s"], p["ref_seq"], p["features"],
                                       batch_control=ev, **p["kw"])
                except Exception:  # noqa: BLE001
                    logger.exception("批内对照重跑失败，保留第一遍结果")
            else:
                p["res"]["batch_control"] = ev
    for p in pending:
        item, res, label = p["item"], p["res"], p["label"]
        try:
            aid, rec = register(label, p["ref_seq"], p["features"], res)
            item["analysis_id"] = aid
            records_by_id[aid] = rec
            item["reference_length"] = len(p["ref_seq"])
            item["verdict_status"] = res["verdict"]["status"]
            _vscope = (res.get("verdict") or {}).get("scope") or {}
            item["scope_source"] = _vscope.get("source")
            if not item.get("target_cds") and _vscope.get("source") == "cds_target":
                _els = _vscope.get("elements") or []
                if _els:
                    item["target_cds"] = _els[0]
            confirmed = [v for v in res["variants"] if v.get("confidence") != "low"]
            item["variant_count"] = len(confirmed)
            item["pending_count"] = len(res["variants"]) - len(confirmed)
            item["coverage_percent"] = res["consensus"]["coverage_percent"]
            _q = build_queue(res)
            item["review_count"] = len(_q)
            item["review_prio"] = _q[0]["prio"] if _q else None
            item["conclusion"] = excel_conclusion(label, res, p["n_reads"], True)
        except Exception as e:  # noqa: BLE001 单个质粒失败不阻断批次
            item["status"] = "failed"
            item["conclusion"] = f"分析失败：{e}"
        if p["scope_note"]:
            item["conclusion"] = (f"范围无法识别：{p['scope_text']}（{p['scope_note']}）。"
                                  + item["conclusion"])
        elif p.get("cds_note"):
            item["conclusion"] = f"目的基因未定位（{p['cds_note']}）。" + item["conclusion"]


def batch_payload(items: List[Dict], unmatched: List[Dict], min_q: int,
                  excel_mode: bool, clone_mode: bool, ignored: List[str],
                  *, cds_mode: bool = False) -> Dict:
    """批量结果的对外 JSON（网页端点响应体，也是整理包 批次总览.txt 的数据源）"""
    return {
        "batch_id": f"seqbatch_{uuid.uuid4().hex[:12]}",
        "created_at": datetime.now().isoformat(),
        "min_q": min_q,
        "excel_mode": excel_mode,
        "clone_mode": clone_mode,
        "cds_mode": bool(cds_mode),
        "items": items,
        "unmatched": [
            {"filename": u["file"].get("name") or str(u["file"]["path"].name),
             "reason": u["reason"]}
            for u in unmatched
        ],
        "ignored_files": ignored,
    }
