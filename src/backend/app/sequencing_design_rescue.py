"""批量测序缺图谱兜底：按质粒名/目的基因名从当前登录用户的已完成设计补全参考图谱。

严格遵守多租户边界与「歧义不猜」原则：
- 仅在已登录请求（owner_id 非空）下检索 `user_id == owner_id` 的已完成设计记录；
  匿名请求或无匹配记录时直接原样返回，绝不访问他户或无属主设计。
- 匹配口径复用 `core.sanger.batch._match_ref_name`（全名精确 > 忽略分隔符精确 >
  组成段一致 > 双向包含）；同名设计若存在多条且构建体序列不同，视为歧义不猜。
- 命中后经 `generate_genbank_from_result` 生成完整 GenBank 字节（含真实拓扑、
  构建体特征与克隆酶注释），使逐组比对、目的基因范围解析与 ZIP 整理包归档
  与常规上传 `.gb` 图谱走完全一致的数据路径。
"""

from __future__ import annotations

import logging
import re
from typing import Dict, List, Optional, Tuple

from core.sanger.batch import READ_EXTS, _match_ref_name, norm_stem

logger = logging.getLogger(__name__)


def _design_candidate_names(result) -> List[str]:
    """提取一条已完成设计可用于匹配测序质粒名/read 名的候选标识。"""
    out: List[str] = []
    seen = set()

    def _add(val: Optional[str]) -> None:
        s = (val or "").strip()
        k = norm_stem(s)
        if k and k not in seen and k not in ("insert", "designedinsert", "construct"):
            seen.add(k)
            out.append(s)

    _add(getattr(result, "plasmid_name", None))
    # 构建体首个落在 insert_start..insert_end 的 CDS 特征通常携带插入基因名
    ins_s = getattr(result, "insert_start", None)
    ins_e = getattr(result, "insert_end", None)
    for f in (getattr(result, "construct_features", None) or ()):
        if str(f.get("type") or "").strip().lower() != "cds":
            continue
        if ins_s and ins_e and int(f.get("start") or 0) == int(ins_s) and int(f.get("end") or 0) == int(ins_e):
            _add(f.get("name"))
            break
    return out


def load_user_completed_designs(owner_id: Optional[str]) -> List:
    """加载指定登录用户已完成的 DesignResult 列表（内存镜像 + 存储层去重合并）。"""
    if not owner_id:
        return []
    from app.routes.design_routes import designs_db
    from app.routes.models import DesignResult, DesignStatus
    from app.storage import get_design_store

    by_id: Dict[str, DesignResult] = {}
    for did, dres in list(designs_db.items()):
        if getattr(dres, "user_id", None) == owner_id and getattr(dres, "status", None) == DesignStatus.COMPLETED:
            seq = getattr(dres, "construct_sequence", None) or getattr(dres, "optimized_sequence", None)
            if seq and len(seq) >= 50:
                by_id[did] = dres

    try:
        rows = get_design_store().list_designs_by_user(owner_id, limit=500)
        for data in rows:
            did = data.get("design_id")
            if not did or did in by_id or data.get("user_id") != owner_id:
                continue
            try:
                dres = DesignResult.model_validate(data)
            except Exception:  # noqa: BLE001
                continue
            if dres.status == DesignStatus.COMPLETED:
                seq = dres.construct_sequence or dres.optimized_sequence
                if seq and len(seq) >= 50:
                    by_id[did] = dres
    except Exception:  # noqa: BLE001
        logger.warning("读取用户 %s 历史设计用于测序缺图谱兜底失败", owner_id, exc_info=True)

    # 按完成/创建时间倒序（同序列重复设计保留最新一条）
    return sorted(
        by_id.values(),
        key=lambda r: str(getattr(r, "completed_at", None) or getattr(r, "created_at", None) or ""),
        reverse=True,
    )


def _index_unique_designs(designs: List) -> Tuple[Dict[str, object], set]:
    """构建 {候选名: DesignResult}，若同名对应不同构建体序列则标记进 ambiguous_keys。"""
    by_norm: Dict[str, Tuple[str, object, str]] = {}
    ambiguous_norms: set = set()

    for dres in designs:
        seq = (getattr(dres, "construct_sequence", None) or getattr(dres, "optimized_sequence", None) or "").upper()
        if not seq:
            continue
        for cand in _design_candidate_names(dres):
            nk = norm_stem(cand)
            if not nk or nk in ambiguous_norms:
                continue
            prev = by_norm.get(nk)
            if prev is None:
                by_norm[nk] = (cand, dres, seq)
            elif prev[2] != seq:
                ambiguous_norms.add(nk)
                by_norm.pop(nk, None)

    name_to_design = {cand: dres for cand, dres, _seq in by_norm.values()}
    return name_to_design, ambiguous_norms


def _build_design_ref_entry(dres, fallback_name: str, how: str) -> Dict:
    """将命中的 DesignResult 包装为标准批量参考条目（附 GenBank 字节与插入边界）。"""
    from app.design_service import generate_genbank_from_result

    label = (getattr(dres, "plasmid_name", None) or fallback_name or getattr(dres, "design_id", "construct")).strip()
    safe_stem = re.sub(r'[\\/:*?"<>|]+', "_", label)[:80] or "construct"
    gb_bytes = generate_genbank_from_result(dres).encode("utf-8")
    ins_s = getattr(dres, "insert_start", None)
    ins_e = getattr(dres, "insert_end", None)
    seq = getattr(dres, "construct_sequence", None) or getattr(dres, "optimized_sequence", None) or ""
    insert_range = (
        (int(ins_s), int(ins_e))
        if ins_s and ins_e and not (int(ins_s) == 1 and int(ins_e) == len(seq))
        else None
    )
    return {
        "file": {
            "name": f"{safe_stem}.gb",
            "ext": ".gb",
            "stem": norm_stem(safe_stem),
            "bytes": gb_bytes,
        },
        "how": how,
        "from_design": True,
        "design_insert_range": insert_range,
    }


def _match_read_stem_to_design_name(stem: str, names: set) -> Tuple[Optional[str], str]:
    """无信息表纯 .ab1 文件夹下：用 read 文件名主干（及分隔符 token）匹配唯一历史设计名。"""
    hits: Dict[str, str] = {}
    name, how = _match_ref_name(stem, names, label="历史设计")
    if name:
        hits[name] = how
    for tok in re.split(r"[\s._\-]+", stem):
        if len(tok) < 3 or tok == stem:
            continue
        tname, thow = _match_ref_name(tok, names, label="历史设计")
        if tname:
            hits.setdefault(tname, f"{thow}（{tok}）")
    if len(hits) == 1:
        k, h = next(iter(hits.items()))
        return k, h
    return None, ""


def rescue_missing_references_from_designs(
    groups: List[Dict],
    unmatched: List[Dict],
    owner_id: Optional[str],
    *,
    rows_present: bool = False,
    cds_mode: bool = False,
) -> List[Dict]:
    """对缺参考图谱的分组（以及无信息表 + 目的基因模式下的未匹配 .ab1）尝试从本账号已完成设计补全参考。"""
    need_group_rescue = any(g.get("reference") is None and g.get("reads") for g in groups)
    need_unmatched_rescue = (
        not rows_present
        and cds_mode
        and any(((u or {}).get("file") or {}).get("ext") in READ_EXTS for u in unmatched)
    )
    if not owner_id or (not need_group_rescue and not need_unmatched_rescue):
        return unmatched

    designs = load_user_completed_designs(owner_id)
    if not designs:
        return unmatched

    name_to_design, _amb = _index_unique_designs(designs)
    if not name_to_design:
        return unmatched
    candidate_names = set(name_to_design.keys())

    # 1) 已有分组缺图谱（典型为信息表列出了质粒名与测序引物，但交付文件夹未附 .dna/.gb）
    ref_by_design_id: Dict[str, Dict] = {}
    for g in groups:
        if g.get("reference") is not None or not g.get("reads"):
            continue
        p_stem = norm_stem(g.get("plasmid") or "")
        if not p_stem:
            continue
        matched_name, how = _match_ref_name(p_stem, candidate_names, label="历史设计")
        if not matched_name:
            continue
        dres = name_to_design[matched_name]
        ref_entry = ref_by_design_id.get(dres.design_id)
        if ref_entry is None:
            ref_entry = _build_design_ref_entry(
                dres, g.get("plasmid") or matched_name, f"历史设计补全（{how}）"
            )
            ref_by_design_id[dres.design_id] = ref_entry
        g["reference"] = ref_entry

    # 2) 无信息表 + 开启目的基因模式：纯 .ab1 拖入时按文件名匹配本账号唯一历史设计自动成组
    if not need_unmatched_rescue:
        return unmatched

    group_by_plasmid: Dict[str, Dict] = {norm_stem(g["plasmid"]): g for g in groups if g.get("plasmid")}
    remaining: List[Dict] = []
    for u in unmatched:
        f = (u or {}).get("file") or {}
        if f.get("ext") not in READ_EXTS:
            remaining.append(u)
            continue
        matched_name, how = _match_read_stem_to_design_name(f.get("stem") or norm_stem(f.get("name") or ""), candidate_names)
        if not matched_name:
            remaining.append(u)
            continue
        dres = name_to_design[matched_name]
        plasmid_label = getattr(dres, "plasmid_name", None) or matched_name
        pk = norm_stem(plasmid_label)
        grp = group_by_plasmid.get(pk)
        if grp is None:
            ref_entry = ref_by_design_id.get(dres.design_id)
            if ref_entry is None:
                ref_entry = _build_design_ref_entry(
                    dres, plasmid_label, f"历史设计补全（{matched_name}）"
                )
                ref_by_design_id[dres.design_id] = ref_entry
            grp = {
                "plasmid": plasmid_label,
                "clone": "",
                "reference": ref_entry,
                "reads": [],
            }
            groups.append(grp)
            group_by_plasmid[pk] = grp
        grp["reads"].append({"file": f, "how": f"文件名匹配历史设计（{how}）"})
    return remaining
