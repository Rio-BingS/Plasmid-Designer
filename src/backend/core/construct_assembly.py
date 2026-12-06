"""克隆组装：按克隆方法真实模拟「切点 → 切除区间 → 连接处碱基」

此前设计管线只有一套组装：**把 MCS 注释区间整段换成插入片段**
（assemble_construct 的旧实现）。三种克隆方法共用它，于是

* Gibson 是在一个位点线性化、一个碱基都不切掉的，却被删掉整段 MCS；
* 双酶切的真实切点落在 MCS 注释之外时，该被切走的片段留在图谱里；
* Golden Gate 两个 Type IIS 切点之间的片段同样没被切掉。

用户看到的就是「位点没认准、图谱上残留该被酶切掉的部分」。这里按方法建模，
统一成一句话：**用 head + 基因 + tail 替换载体上 (left_cut, right_cut] 这一段**。

| 方法 | left_cut | right_cut | head / tail |
|---|---|---|---|
| Gibson | 线性化点 | 同左（不切除） | 无 |
| 双酶切 | e5 的顶链切点 | e3 的顶链切点 | site5 切点之后的残留 / site3 切点之前的残留 |
| Golden Gate | 第一个位点的顶链切点 | 第二个位点的顶链切点 | overhang5 / overhang3 |

坐标一律 1-based。「切点在 k」= 顶链在第 k 个碱基之后断开（k 可为 0），
与 core.enzyme_sites 的 cut_fwd 口径一致。

连接处的碱基为什么要补：PCR 产物两端带着酶位点（引物尾部），酶切后基因片段的
顶链一端从位点中间开始、另一端在位点中间结束；与载体连接后位点被复原。
只把「裸基因」插进切点会得到缺 5–6 bp 的错误图谱——这正是用户反馈的
「拼接不完整」。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from core.cut_pairs import (
    _best_ordered_pair, _candidate_pairs, _excised_between, _forward_dist,
    _pair_score, enumerate_cut_pairs, pick_flanking,
)
from core.enzyme_sites import find_enzyme_sites, get_enzyme, golden_gate_geometry
from core.seq_utils import revcomp


@dataclass
class AssemblyPlan:
    """组装方案：用 head + 基因 + tail 替换载体顶链 (left_cut, right_cut] 区间"""

    method: str
    left_cut: int                       # 1-based：保留 1..left_cut
    right_cut: int                      # 1-based：保留 right_cut+1..L
    head: str = ""                      # 基因 5' 侧补的碱基（位点残留/overhang）
    tail: str = ""                      # 基因 3' 侧补的碱基
    junction: str = ""                  # 人类可读的切点说明（写进方案文本）
    # 插入片段是否反向（负链）插入。不是排布细节而是物理事实：粘端只在同一位点
    # 之间互补，引物端 e5 的位点在载体上位于 e3 之后时，基因只能反向插进去。
    # pET-28a 的整个表达盒（T7 promoter / RBS / His-tag）都在负链上，用 BamHI
    # 做 5'、XhoI 做 3' 克隆出来的基因必须反向才与启动子同向。
    insert_reverse: bool = False
    # 被切走的载体碱基数。切除区间跨原点时 right_cut - left_cut 是负数，
    # 不能靠坐标差反推，由规划函数显式给出（left==right 表示纯插入 = 0）
    removed_bp: int = 0
    # 无缝连接（Gibson 同源臂越过位点、重组消费掉位点碱基）：切点已外扩到
    # 完整位点边界，构建体里没有位点序列。起始密码子语义归基因自身，
    # CDS 扩展据此跳过——不能用「head/tail 为空」判断，平末端酶保留位点时
    # head/tail 同样是空串
    seamless: bool = False
    # 自定义同源臂：解析后的臂序列（按装配链向从载体位点取正链或其反向互补）。
    # 引物设计直接消费它——用户粘贴的栏位顺序/链向可能已被自动纠正
    arm_5_seq: str = ""
    arm_3_seq: str = ""
    # 同两臂的「构建体取向」（载体正链、按左/右连接点摆放）：arm_left_seq 是
    # 构建体上左连接点外侧的正链臂、arm_right_seq 是右连接点外侧的正链臂。
    # 合成分子必须用这一对——arm_5_seq/arm_3_seq 是「基因取向」（负链装配时
    # 左右互换且各自反互补），直接拼接会把合成分子两臂装反，首/尾 oligo
    # 与图谱对不上（pET-21a 实测）
    arm_left_seq: str = ""
    arm_right_seq: str = ""
    warnings: List[str] = field(default_factory=list)

    @property
    def removed(self) -> int:
        """被切走的载体碱基数（left==right 表示纯插入）"""
        return max(0, self.removed_bp)

    def fragment(self, insert: str) -> str:
        return self.head + insert + self.tail


def _enzyme_cut(enzyme: str) -> Tuple[str, int, int]:
    """酶 → (识别序列, 顶链切点偏移, 底链切点偏移)；不可用于双酶切时抛 ValueError"""
    spec = get_enzyme(enzyme)
    if not spec:
        raise ValueError(f"未知限制酶: {enzyme}")
    site = str(spec.get("site") or "")
    c1, c2 = spec.get("cut") or (0, 0)
    if not site or min(int(c1), int(c2)) < 0:
        raise ValueError(f"{enzyme} 的切点不在识别序列内（Type IIS/上游切割），不能用双酶切建模")
    return site, int(c1), int(c2)


def restriction_site(enzyme: str) -> str:
    """酶的识别序列（大写）；未知/不可用于建模的酶返回空串（不抛错）。

    供起始密码子一致性检查用：NdeI CATATG / NcoI CCATGG 这类位点在连接处
    复原后自带 ATG，紧贴基因时通常充当起始密码子。"""
    try:
        site, _, _ = _enzyme_cut(enzyme)
        return site.upper()
    except ValueError:
        return ""


def sticky_overhang_spec(enzyme: str) -> Tuple[str, str]:
    """酶切突出端 (极性 '5prime'|'3prime'|'', 突出单链 5'→3' 序列)。

    5' 突出只能与同序列 5' 突出配对，3' 突出只能与同序列 3' 突出配对
    （HindIII 5'-AGCT 与 SacI 3'-AGCT 物理上不可连接）。
    """
    try:
        site, c1, c2 = _enzyme_cut(enzyme)
    except ValueError:
        return "", ""
    if c1 == c2:
        return "", ""
    if c2 > c1:
        return "5prime", site[c1:c2].upper()
    from core.seq_utils import revcomp as _rc
    return "3prime", _rc(site[c2:c1])


def sticky_overhang(enzyme: str) -> str:
    """酶切产生的突出单链序列（5'→3' 字母）；平末端返回空串。"""
    return sticky_overhang_spec(enzyme)[1]


def gibson_junction_fusion(elements, pos: int) -> Optional[Dict]:
    """Gibson 线性化点是否落在正链 CDS/tag 元件内或紧贴其末端（融合克隆）。

    pos 与 plan_gibson 的 left_cut 同义（1-based「保留到该位」），插入片段
    占据 (pos, ...]：元件 start <= pos <= end 时，该元件的碱基直接续接插入
    片段——基因与元件（如 His-tag）融合，读码框与内部 Met 语义取代
    「起始密码子」语义。负链元件与正链插入片段不融合，不算。
    """
    for el in elements or []:
        kind = str(el.get("type") or "").strip().lower()
        if kind not in ("cds", "tag"):
            continue
        if str(el.get("strand") or "+") != "+":
            continue
        try:
            s, e = int(el.get("start") or 0), int(el.get("end") or 0)
        except (TypeError, ValueError):
            continue
        if s > 0 and s <= pos <= e:
            return el
    return None


def gibson_junction_fusion_minus(elements, right_cut: int) -> Optional[Dict]:
    """负链装配时，基因 5′ 连接点（right_cut + 1）是否落在负链 CDS/tag 元件内或紧贴其末端（KNOWN_ISSUES #3）。

    负链转录/翻译沿高坐标向低坐标行进：保留右侧骨架从 1-based `right_cut + 1` 起，
    若负链 CDS/tag 满足 `start <= right_cut + 1 <= end`，则从元件 5′ 端 `end` 读到
    `right_cut + 1` 共 `end - right_cut` 个碱基直接续接基因 5′ 端，与正链融合对称。
    """
    pos_minus = int(right_cut) + 1
    for el in elements or []:
        kind = str(el.get("type") or "").strip().lower()
        if kind not in ("cds", "tag"):
            continue
        if str(el.get("strand") or "+") != "-":
            continue
        try:
            s, e = int(el.get("start") or 0), int(el.get("end") or 0)
        except (TypeError, ValueError):
            continue
        if s > 0 and s <= pos_minus <= e:
            return el
    return None


def physical_sites(sequence: str, enzyme: str, *, circular: bool = True) -> List[Dict]:
    """载体的某酶位点（每个物理位点一条；回文酶正反链重复上报已去重）"""
    if not sequence:
        return []
    raw = find_enzyme_sites(sequence, [enzyme], circular=circular)
    seen = set()
    out: List[Dict] = []
    for s in raw:
        key = (s["position"], s["cut_fwd"], s["cut_rev"])
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    out.sort(key=lambda s: s["position"])
    return out


def plan_restriction(
    sequence: str, enzyme_5: str, enzyme_3: str, *,
    window: Optional[Tuple[int, int]] = None, circular: bool = True,
    warnings: List[str], join: str = "sticky", keep_sites: bool = True,
    cut_pair: Optional[Tuple[int, int]] = None,
) -> Optional[AssemblyPlan]:
    """双酶切：两个切点之间整段被切走，基因两端补回位点残留碱基。

    载体上没有位点时返回 None（调用方回退 MCS 区间替换并保留告警）。
    join="sticky"（默认）与 "gibson" 几何完全一致，仅连接处物理约束不同——
    粘端配对强制基因取向，Gibson 取向由同源臂决定。keep_sites=False 仅对
    gibson 有意义：同源臂越过位点、重组消费位点碱基（无缝连接），切点外扩
    到完整位点边界，构建体不再含位点序列，起始密码子语义归基因自身。

    cut_pair=(left_cut, right_cut)：用户在预览里显式挑选的片段（切点对）。
    指定时跳过自动选择，直接按该对构建 plan——胶回收哪条带由用户决定；
    坐标必须真实存在（多切点酶常见），无效时 ValueError 由调用方转 422。"""
    length = len(sequence)
    try:
        site5, k5, _ = _enzyme_cut(enzyme_5)
        site3, k3, _ = _enzyme_cut(enzyme_3)
    except ValueError as exc:
        warnings.append(f"{exc}：双酶切按 MCS 区间替换处理")
        return None

    sites5 = physical_sites(sequence, enzyme_5, circular=circular)
    sites3 = physical_sites(sequence, enzyme_3, circular=circular)
    missing = [n for n, s in ((enzyme_5, sites5), (enzyme_3, sites3)) if not s]
    if missing:
        warnings.append(
            "载体上没有 " + "、".join(missing) + " 位点：无法按双酶切切除片段，"
            "已按 MCS 区间替换构建体，请核对酶切方案")
        return None

    cuts5 = sorted({s["cut_fwd"] for s in sites5})
    cuts3 = sorted({s["cut_fwd"] for s in sites3})

    if cut_pair is not None:
        # 用户显式选片段：两坐标必须一个属于 e5、一个属于 e3（谁左谁右都行，
        # 反向由粘端配对自动处理），区间必须围得出来
        lc, rc = int(cut_pair[0]), int(cut_pair[1])
        valid = ((lc in cuts5 and rc in cuts3) or (lc in cuts3 and rc in cuts5))
        d = _forward_dist(lc, rc, length, circular)
        if not valid or d <= 0:
            raise ValueError(
                f"所选片段切点 {lc}/{rc} 不属于 {enzyme_5}/{enzyme_3} 的位点"
                f"（或区间不成立）：载体或酶可能已变化，请重新选择")
        left_enzyme = enzyme_5 if lc in cuts5 else enzyme_3
        return _plan_from_pair(sequence, enzyme_5, enzyme_3, lc, rc, left_enzyme,
                               length=length, circular=circular,
                               warnings=warnings, join=join, keep_sites=keep_sites,
                               site5=site5, k5=k5, site3=site3, k3=k3)

    # 两个方向都要试：废片段可能在 e5 之后、e3 之前。只按「e5 → e3」单向找，
    # pET-28a 这类位点顺序与引物端指派相反的载体会把 5.3 kb 主链当废片段
    # （实测把质粒删成 40 bp）；同一对切点反着算就是「整圈减废片段」，先排除
    # 超半圈方向——推测 MCS 恰落在切点上时旧 penalty 会让整圈区间胜出
    # （pET-30a 实测 188 bp 被算成 5234 bp 后回退 MCS 整段替换）。
    best = _best_ordered_pair(
        ((cuts5, cuts3, enzyme_5), (cuts3, cuts5, enzyme_3)),
        window, length, circular, interior_sets=(cuts5 + cuts3, cuts3 + cuts5))

    if best is None:
        common = sorted(set(cuts5) & set(cuts3))
        if not common:
            warnings.append(f"{enzyme_5}/{enzyme_3} 的位点排布无法围出可切除区间，"
                            "已按 MCS 区间替换构建体")
            return None
        # 单酶切/单一位点：纯插入，位点在两端各复原一次
        point = common[0]
        if join == "gibson" and not keep_sites:
            # 无缝纯插入：位点两侧序列一并去除，切点外扩到各自完整位点边界
            # （与双切点无缝同一套域归一规则）
            left = point - k5
            right = point + len(site3) - k3
            if circular:
                if length:
                    left = ((left - 1) % length) + 1
                    right = ((right - 1) % length) + 1
            elif left < 0 or right > length:
                warnings.append(
                    f"{enzyme_5}/{enzyme_3} 位点紧贴载体末端，无缝外扩越界："
                    "已按 MCS 区间替换构建体")
                return None
            removed = _forward_dist(left, right, length, circular)
            warnings.append(
                f"酶切位点已从构建体去除（无缝连接）：连接处不再保留 "
                f"{enzyme_5}/{enzyme_3} 位点序列，位点无法再次酶切")
            return AssemblyPlan(
                "restriction", left, right, head="", tail="",
                removed_bp=removed, seamless=True,
                junction=(f"{enzyme_5} 单切点 {point}（纯插入，位点已去除，"
                          "无缝连接，Gibson 同源臂连接）"),
                warnings=warnings)
        return AssemblyPlan(
            "restriction", point, point, head=site5[k5:], tail=site3[:k3],
            junction=f"{enzyme_5} 单切点 {point}（纯插入）", warnings=warnings)

    score, left, right, left_enzyme = best
    if score[0] == 2:
        warnings.append(
            f"{enzyme_5}/{enzyme_3} 的两个切点都不在 MCS 区间内"
            f"（将切除 {_forward_dist(left, right, length, circular)} bp），请核对酶切方案")
    plan = _plan_from_pair(sequence, enzyme_5, enzyme_3, left, right, left_enzyme,
                           length=length, circular=circular, warnings=warnings,
                           join=join, keep_sites=keep_sites,
                           site5=site5, k5=k5, site3=site3, k3=k3,
                           auto_score=score)
    if plan is not None and circular and plan.removed_bp * 2 > length:
        warnings.append(
            f"切除区间 {plan.removed_bp} bp 超过载体一半（{length} bp）：只有当两个方向"
            "都超过半圈时才会这样切，请核对酶切方案")
    return plan

def extract_gg_site_pair(
    sequence: str, enzyme: str, *,
    window: Optional[Tuple[int, int]] = None, circular: bool = True,
) -> Optional[Dict]:
    """定位载体上的一对 Type IIS 切点并提取真实 4 nt 突出端。

    标准 Golden Gate 目的载体的左位点在负链（识别序列位于切点右侧废片段内）、
    右位点在正链（识别序列位于切点左侧废片段内），连接后成品不含识别序列；
    优先挑选该内向配对，不存在时回退任意方向配对并标记 inward_ok=False。
    """
    length = len(sequence or "")
    if length <= 0:
        return None
    sites = physical_sites(sequence, enzyme, circular=circular)
    if len(sites) < 2:
        return None
    geo = golden_gate_geometry(enzyme)
    oh_len = int(geo["overhang_len"]) if geo else 4

    minus_cuts = sorted({int(s["cut_fwd"]) for s in sites if s.get("strand") == "-"})
    plus_cuts = sorted({int(s["cut_fwd"]) for s in sites if s.get("strand") == "+"})

    picked = None
    inward_ok = False
    if minus_cuts and plus_cuts:
        cand = pick_flanking(minus_cuts, plus_cuts, window=window, length=length, circular=circular)
        if cand is not None:
            cand_l, cand_r_start, _pen = cand
            cand_r = (cand_r_start + oh_len) % length if (circular and cand_r_start + oh_len > length) else (cand_r_start + oh_len)
            if circular or cand_r <= length:
                excised = _forward_dist(cand_l, cand_r, length, circular)
                if not circular or excised * 2 <= length:
                    picked = cand
                    inward_ok = True

    if picked is None:
        all_cuts = sorted({int(s["cut_fwd"]) for s in sites})
        if len(all_cuts) < 2:
            return None
        picked = pick_flanking(all_cuts, all_cuts, window=window, length=length, circular=circular)
        if picked is None:
            return None

    left_cf, right_cf, penalty = picked
    left = 0 if (circular and left_cf == length) else left_cf
    if right_cf + oh_len <= length:
        right = right_cf + oh_len
    elif circular:
        right = (right_cf + oh_len) % length
    else:
        return None

    seq2 = sequence.upper() + sequence.upper()
    oh5 = seq2[left_cf : left_cf + oh_len]
    oh3 = seq2[right_cf : right_cf + oh_len]
    cut_length = _forward_dist(left, right, length, circular)
    return {
        "left": left,
        "right": right,
        "oh5": oh5,
        "oh3": oh3,
        "penalty": penalty,
        "cut_length": cut_length,
        "inward_ok": inward_ok,
    }


def plan_golden_gate(
    sequence: str, enzyme: str, overhang_5: str, overhang_3: str, *,
    window: Optional[Tuple[int, int]] = None, circular: bool = True,
    warnings: List[str],
) -> Optional[AssemblyPlan]:
    """Golden Gate：两个 Type IIS 切点（含两侧 4 nt 突出端区间）被切走，两端补 overhang"""
    sites = physical_sites(sequence, enzyme, circular=circular)
    if not sites:
        warnings.append(f"载体上没有 {enzyme} 位点：无法按 Golden Gate 线性化，"
                        "已按 MCS 区间替换构建体")
        return None
    if len(sites) < 2:
        warnings.append(f"载体上仅有 1 个 {enzyme} 位点（Golden Gate 需至少 2 个位点围出可切除区间），"
                        "已按 MCS 区间替换构建体")
        return None
    geo = golden_gate_geometry(enzyme)
    if geo and str(sites[0].get("recognition") or "") and \
            geo["site"] != str(sites[0]["recognition"]):
        warnings.append(f"{enzyme} 在 REBASE 中记为上游切割，切点按扫描位置近似")

    pair_info = extract_gg_site_pair(sequence, enzyme, window=window, circular=circular)
    if pair_info is None:
        warnings.append(f"{enzyme} 的位点排布无法围出可切除区间，已按 MCS 区间替换")
        return None

    left = pair_info["left"]
    right = pair_info["right"]
    cut_length = pair_info["cut_length"]
    if pair_info["penalty"] == 2:
        warnings.append(f"{enzyme} 的两个切点都不在 MCS 区间内"
                        f"（将切除 {cut_length} bp），请核对酶切方案")

    oh5 = overhang_5 or pair_info["oh5"]
    oh3 = overhang_3 or pair_info["oh3"]

    # 检查切除后保留骨架是否仍残留该 Type IIS 酶识别序列（朝向外侧会导致持续重切）
    if right >= left:
        retained_probe = sequence[:left] + oh5 + "ATGAAATAA" + oh3 + sequence[right:]
    else:
        retained_probe = sequence[right:left] + oh5 + "ATGAAATAA" + oh3
    if physical_sites(retained_probe, enzyme, circular=circular):
        warnings.append(
            f"警告：载体上所选 {enzyme} 位点朝向使识别序列保留在成品骨架中，"
            f"Golden Gate 边切边连循环会重切组装产物；标准目的载体的两个 {enzyme} 识别序列应朝向被切除片段内侧"
        )

    return AssemblyPlan(
        "golden_gate", left, right, head=oh5, tail=oh3,
        removed_bp=cut_length,
        junction=(f"{enzyme} 切点 {left}/{right}"
                  f"（切除 {cut_length} bp，overhang {oh5}/{oh3}）"),
        warnings=warnings,
    )


def plan_custom_arms(
    backbone: str, arm_a: str, arm_b: str, *,
    circular: bool = True, min_len: int = 15, max_len: int = 200,
    direction: str = "auto", elements=None,
) -> AssemblyPlan:
    """用户自定义同源臂的 Gibson 定位：由臂序列反推线性化边界。

    **顺序与链向无关**（与「填两把酶切位点」同一体验）：两条臂贴进哪个栏、
    按正链还是反向互补贴都不影响结果——

    1. 各自在载体上定位（正反两种取向都试，须唯一精确匹配）；
    2. 按位置自动分左右：上游同源区成为臂5 侧、下游成为臂3 侧
       （用户栏位贴反时自动纠正并说明）；
    3. 装配链向按「用户显式方向 > 载体启动子（cassette_hint）> 粘贴链向
       共识（两条都按反向互补匹配 = 负链）> 默认正链」决定，臂序列按
       链向从载体位点重建（负链时臂5 = 右端同源区的反向互补），写入
       plan.arm_5_seq / plan.arm_3_seq 供引物设计直接消费。

    定位失败/多处匹配/两臂重叠围不出区间时抛 ValueError（用户输入问题
    应显式失败）。v1 限制：匹配不跨线性编号原点（跨原点臂请旋转载体
    坐标后重试）。
    """
    def _clean(name: str, seq: str) -> str:
        seq = re.sub(r"\s+", "", str(seq or "")).upper()
        if not seq:
            raise ValueError(f"{name}为空：请填写重组臂序列")
        if len(seq) < min_len:
            raise ValueError(
                f"{name}仅 {len(seq)} bp：短于 {min_len}bp 的同源臂组装效率低，"
                f"请使用 ≥{min_len}bp 的臂")
        if len(seq) > max_len:
            raise ValueError(f"{name}长 {len(seq)} bp：超过上限 {max_len}bp，"
                             "请确认没有误粘贴整段序列")
        bad = set(seq) - set("ACGT")
        if bad:
            raise ValueError(f"{name}含非 ACGT 碱基：{''.join(sorted(bad))}")
        return seq

    a = _clean("臂①（原 5′ 臂栏）", arm_a)
    b = _clean("臂②（原 3′ 臂栏）", arm_b)
    length = len(backbone)

    def _find_all(query: str) -> List[int]:
        """非跨原点的全部精确匹配起点（0-based）"""
        out, start = [], 0
        while True:
            i = backbone.find(query, start)
            if i < 0:
                return out
            out.append(i)
            start = i + 1

    from core.seq_utils import revcomp as _revcomp

    def _locate(seq: str, label: str) -> Tuple[int, bool]:
        """两个取向的全部匹配：(起点, 是否反向互补匹配)。

        回文臂自身与其反向互补在同一位点重复命中，按同位点去重（记正链）；
        不同位点的多处命中仍是不唯一，显式报错。
        """
        by_pos: Dict[int, bool] = {}
        for p in _find_all(seq):
            by_pos.setdefault(p, False)
        for p in _find_all(_revcomp(seq)):
            if p not in by_pos:
                by_pos[p] = True
        if len(by_pos) > 1:
            pos_desc = "、".join(
                f"{p + 1}（{'负链' if rc else '正链'}）" for p, rc in sorted(by_pos.items()))
            raise ValueError(
                f"{label}在载体上匹配到 {len(by_pos)} 处（{pos_desc}）："
                "定位不唯一，请加长臂序列或调整臂的位置")
        if not by_pos:
            raise ValueError(
                f"{label}在载体上无精确匹配：请确认臂序列来自该载体"
                "（两种取向均已尝试；跨线性编号原点的臂请旋转载体坐标）")
        return next(iter(by_pos.items()))

    pa, rc_a = _locate(a, "臂①（原 5′ 臂栏）")
    pb, rc_b = _locate(b, "臂②（原 3′ 臂栏）")

    # 检查两臂同源区自身不得重叠
    end_a, end_b = pa + len(a), pb + len(b)
    overlaps = not (end_a <= pb or end_b <= pa)
    if overlaps:
        raise ValueError(
            "两条重组臂的相对位置无法围出插入区间："
            f"臂① 匹配在 {pa + 1}（{'负链' if rc_a else '正链'}）、"
            f"臂② 匹配在 {pb + 1}（{'负链' if rc_b else '正链'}）——"
            "两臂同源区重叠，请确认各自位于插入区间的两侧")

    if circular:
        # 环状载体：只有不跨原点的直连区间超过半圈（> length/2，即误把主链当废片段）时，
        # 才走跨原点的短切除弧；两方向均不超半圈时保持直连区间不翻转
        if end_a <= pb:
            direct = pb - end_a
            wrap = (pa - end_b) % length
            take_ab = not (direct * 2 > length and wrap < direct)
        else:
            direct = pa - end_b
            wrap = (pb - end_a) % length
            take_ab = (direct * 2 > length and wrap < direct)
        if take_ab:
            left_pos, left_len, left_rc = pa, len(a), rc_a
            right_pos, right_len, right_rc = pb, len(b), rc_b
            left_label, right_label = "臂①", "臂②"
            removed = (pb - end_a) % length
        else:
            left_pos, left_len, left_rc = pb, len(b), rc_b
            right_pos, right_len, right_rc = pa, len(a), rc_a
            left_label, right_label = "臂②", "臂①"
            removed = (pa - end_b) % length
    elif end_a <= pb:
        left_pos, left_len, left_rc = pa, len(a), rc_a
        right_pos, right_len, right_rc = pb, len(b), rc_b
        left_label, right_label = "臂①", "臂②"
        removed = pb - end_a
    else:
        left_pos, left_len, left_rc = pb, len(b), rc_b
        right_pos, right_len, right_rc = pa, len(a), rc_a
        left_label, right_label = "臂②", "臂①"
        removed = pa - end_b

    left = left_pos + left_len
    right = right_pos

    # 装配链向：显式方向 > 启动子 > 粘贴链向共识 > 默认正链
    if right < left and circular:
        hint = cassette_hint(elements or [], 0, max(1, left - right),
                             plasmid_length=length, circular=circular)
    else:
        right_hint = right if right > left else left + 1
        hint = cassette_hint(elements or [], left, right_hint,
                             plasmid_length=length, circular=circular)
    hint_strand = hint.get("strand")
    if direction == "plus":
        strand = "+"
    elif direction == "minus":
        strand = "-"
    elif direction == "reverse":
        strand = "-" if (hint_strand or "+") == "+" else "+"
    elif hint_strand:
        strand = hint_strand
    elif rc_a and rc_b:
        strand = "-"      # 两条都按反向互补匹配：沿用粘贴链向共识
    else:
        strand = "+"

    seq_left_plus = backbone[left_pos:left_pos + left_len].upper()
    seq_right_plus = backbone[right_pos:right_pos + right_len].upper()
    # 构建体取向的臂（左连接点外侧正链 / 右连接点外侧正链）：合成分子直接用
    arm_left_seq, arm_right_seq = seq_left_plus, seq_right_plus
    if strand == "+":
        arm_5_seq, arm_3_seq = seq_left_plus, seq_right_plus
    else:
        # 基因取向（引物用）：负链装配时基因 5′ 在右连接点，臂随基因反互补
        arm_5_seq, arm_3_seq = _revcomp(seq_right_plus), _revcomp(seq_left_plus)

    notes: List[str] = []
    if left_label != "臂①":
        notes.append(
            f"两条臂的栏位顺序与载体位置相反，已自动对调："
            f"{left_label} 栏的序列在上游（充当臂5 侧）、"
            f"{right_label} 栏的序列在下游（充当臂3 侧）——同源臂填写顺序无关")
    for label, pasted, resolved, pasted_rc in (
            ("臂①", a, arm_5_seq, rc_a), ("臂②", b, arm_3_seq, rc_b)):
        if resolved.upper() != pasted.upper():
            notes.append(
                f"{label}按装配链向取自载体同源区"
                f"（{'反向互补' if pasted_rc else '正链'}匹配）：引物中的臂序列"
                "以解析结果为准，粘贴的链向/栏位不影响构建体")

    if hint_strand:
        notes.append(
            f"装配方向按载体启动子判定：基因按"
            f"{'负链' if strand == '-' else '正链'}插入"
            + ("（与粘贴链向不同，已自动纠正）"
               if (rc_a and rc_b) != (strand == "-") else ""))
    elif direction in ("plus", "minus", "reverse"):
        notes.append(f"装配方向按你的选择：基因按"
                     f"{'负链' if strand == '-' else '正链'}插入")
    elif not (rc_a and rc_b):
        notes.append("载体上没有可判定的启动子/RBS，装配方向按默认（正链）处理；"
                     "若与预期不符，请在表单勾选「反向」重新设计")

    junction = (f"自定义同源臂定位：臂5 末端 {left} / 臂3 起点 {right + 1}"
                f"（替换 {removed} bp，无缝，"
                f"{'负链' if strand == '-' else '正链'}装配）")
    return AssemblyPlan("gibson", left, right, head="", tail="",
                        insert_reverse=(strand == "-"), removed_bp=removed,
                        arm_5_seq=arm_5_seq, arm_3_seq=arm_3_seq,
                        arm_left_seq=arm_left_seq, arm_right_seq=arm_right_seq,
                        junction=junction, warnings=notes)


def plan_gibson(sequence: str, insert_pos: int) -> AssemblyPlan:
    """Gibson：在一位点线性化，不切除任何碱基（同源臂由引物提供）"""
    length = len(sequence)
    pos = 0 if length <= 0 else max(0, min(int(insert_pos), length))
    return AssemblyPlan("gibson", pos, pos,
                        junction=f"在线性化点 {pos} bp 处插入（不切除载体碱基）")


def clamp_span(start: int, end: int, length: int) -> Optional[Tuple[int, int]]:
    """载体元件坐标裁剪到 [1, length]；完全越界返回 None"""
    s = max(1, min(int(start), length))
    e = max(1, min(int(end), length))
    return None if s > e else (s, e)


def apply_plan(
    sequence: str,
    elements: Optional[Sequence[Dict]],
    plan: AssemblyPlan,
    *,
    insert: str,
    insert_name: str = "insert",
    circular: bool = True,
) -> Tuple[str, List[Dict], int, int, List[str]]:
    """按方案生成构建体序列与注释 → (序列, 元件, 插入起点, 插入终点, 告警)

    切除区间跨过原点（right < left，载体编号不在 MCS 处起始时很常见）时不再
    直接放弃：把载体旋转到切除区间不跨原点、走同一套逻辑，构建体按旋转后的
    坐标输出（旧编号的 1 号碱基本来就在被切走的废片段里，无法保留），元件坐标
    同步旋转，图谱与序列始终自洽。
    """
    length = len(sequence)
    left, right = plan.left_cut, plan.right_cut
    # 反向插入：粘端只在同一位点间互补，指派与载体位点顺序相反时，构建体正链上
    # 放的是基因的反向互补（注释标负链），否则图谱上的 CDS/ORF 会整个反过来
    body = revcomp(insert) if plan.insert_reverse else insert
    fragment = plan.head + body + plan.tail
    strand = "-" if plan.insert_reverse else "+"
    warnings = list(plan.warnings)

    if length <= 0:
        return fragment, [], 1, len(fragment), warnings
    if left < 0 or right > length:
        # 切点越出 [0, length] 切片域：Python 负索引/越界切片会静默给出
        # 错误序列，宁可显式失败走 MCS 回退（调用方已有 ValueError 分支）
        raise ValueError("cut pair wraps origin")
    if right < left:
        if not circular:
            raise ValueError("cut pair wraps origin")
        # 旋转：新坐标 right+1 → 1，切除区间变成 (left-shift, length]
        shift = right
        rotated: List[Dict] = []
        for el in elements or []:
            start = int(el.get("start", 1))
            end = int(el.get("end", 1))
            rotated.append({
                **el,
                "start": ((start - shift - 1) % length) + 1,
                "end": ((end - shift - 1) % length) + 1,
            })
        sequence = sequence[shift:] + sequence[:shift]
        left, right = left - shift, length
        elements = rotated

    # 跨原点时坐标差为负，规划函数已把真实切除长度写进 removed_bp
    removed = plan.removed or max(0, right - left)
    construct = sequence[:left] + fragment + sequence[right:]
    # 插入片段在构建体上的坐标只算**基因本身**：两端的位点残留/overhang 属于
    # 克隆接头，算进 CDS 会让图谱上的编码区从 "GATCC" 开始、ORF 平移
    insert_start = left + 1 + len(plan.head)
    insert_end = insert_start + len(body) - 1
    delta = len(fragment) - removed

    features: List[Dict] = [{
        "name": insert_name or "insert",
        "type": "CDS",
        "start": insert_start,
        "end": max(insert_start, insert_end),
        "strand": strand,
        "description": ("Designed insert (reverse complement on the minus strand)"
                        if plan.insert_reverse else "Designed insert"),
    }]
    for el in elements or []:
        raw_s = int(el.get("start", 1))
        raw_e = int(el.get("end", 1))
        if circular and raw_s > raw_e and 1 <= raw_s <= length and 1 <= raw_e <= length:
            # 环状载体跨原点元件（start > end）：切除区间 [left+1..right] 在单圈内部
            item = {
                "name": el.get("name") or "feature",
                "type": el.get("type") or "other",
                "start": raw_s,
                "end": raw_e,
                "strand": el.get("strand") or "+",
                "description": el.get("description") or "",
            }
            orig_len = (length - raw_s + 1) + raw_e
            if raw_s > right and raw_e <= left:
                item["start"] = raw_s + delta
                features.append(item)
            elif raw_s <= right and raw_e <= left and ((length - right) + raw_e) * 2 >= orig_len:
                item["start"] = right + 1 + delta
                features.append(item)
                warnings.append(f"载体元件 {item['name']} 跨过切点，已移位到 {item['start']}–{item['end']}")
            elif raw_s > right and raw_e > left and ((length - raw_s + 1) + left) * 2 >= orig_len:
                item["start"] = raw_s + delta
                item["end"] = left
                features.append(item)
                warnings.append(f"载体元件 {item['name']} 跨过切点，已截到 {left} bp")
            else:
                warnings.append(f"载体元件 {item['name']} 基本落在被切除区间，已从图谱移除")
            continue
        span = clamp_span(raw_s, raw_e, length)
        if span is None:
            continue
        s, e = span
        item = {
            "name": el.get("name") or "feature",
            "type": el.get("type") or "other",
            "start": s,
            "end": e,
            "strand": el.get("strand") or "+",
            "description": el.get("description") or "",
        }
        if left == right and s <= left < e:
            # 纯插入点落在元件内部（Gibson 常在 MCS 中间线性化）：元件被撑开，
            # 起点不变、终点后移——不能当成「跨过切点」截断
            item["end"] = e + delta
            features.append(item)
        elif e <= left:
            features.append(item)
        elif s > right:
            item["start"] = s + delta
            item["end"] = e + delta
            features.append(item)
        elif s <= left and (left - s + 1) * 2 >= (e - s + 1):
            # 跨过切点但大部分仍在载体上：截到切点
            item["end"] = left
            features.append(item)
            warnings.append(f"载体元件 {item['name']} 跨过切点，已截到 {left} bp")
        elif e > right and (e - right) * 2 >= (e - s + 1):
            item["start"] = right + 1 + delta
            item["end"] = e + delta
            features.append(item)
            warnings.append(f"载体元件 {item['name']} 跨过切点，已移位到 "
                            f"{item['start']}–{item['end']}")
        elif s < left and right < e and ((left - s) + (e - right)) * 2 >= (e - s + 1):
            # 小切除区间落在元件正中（左右单侧各接近一半但合计保留 ≥50%）：保留较长侧
            if (left - s) >= (e - right):
                item["end"] = left
                features.append(item)
                warnings.append(f"载体元件 {item['name']} 跨过切点，已截到 {left} bp")
            else:
                item["start"] = right + 1 + delta
                item["end"] = e + delta
                features.append(item)
                warnings.append(f"载体元件 {item['name']} 跨过切点，已移位到 "
                                f"{item['start']}–{item['end']}")
        else:
            # 与切除区间重叠的部分太大（如整个 MCS 被切掉）→ 直接移除，
            # 截成 1–2 bp 的碎片只会让图谱更难读
            warnings.append(f"载体元件 {item['name']} 基本落在被切除区间，已从图谱移除")
    return construct, features, insert_start, insert_end, warnings

# ==================== 表达方向判定 ====================
#
# 基因该读哪条链，是载体表达盒的物理事实，不该由用户填的「5'/3' 端」决定：
# pET-30a 的 T7 promoter 在负链、位于 NdeI 一侧，基因只能 NdeI → XhoI。
# 两端酶填反了照样拼得出构建体，只是转录出一条反义 RNA——图上箭头反了，
# 而结果页原先一声不响（用户靠把导出的 .gb 拖进 SnapGene 才发现）。
#
# 判定顺序：紧邻插入区间的启动子（首选）→ RBS / 终止子等方向性特征（双向时
# 用来打破平局）→ 都没有就让用户按预览图自己选。判定只在证据唯一时给结论。


def is_promoter(element: Dict) -> bool:
    """元件是不是启动子（GenBank 里可能标成 promoter/regulatory，名字里也常带）"""
    kind = str(element.get("type") or "").strip().lower()
    if kind == "promoter":
        return True
    name = str(element.get("name") or "").lower()
    return "promoter" in name or "启动子" in name


def _is_rbs(element: Dict) -> bool:
    """核糖体结合位点：紧贴基因起始端的强方向性证据"""
    kind = str(element.get("type") or "").strip().lower()
    if kind in ("rbs", "ribosome_binding_site"):
        return True
    name = str(element.get("name") or "").lower()
    return "rbs" in name or "核糖体结合" in name or "shine" in name


def _is_terminator(element: Dict) -> bool:
    """转录终止子：紧贴基因 3' 端，用来确认另一端"""
    kind = str(element.get("type") or "").strip().lower()
    if kind in ("terminator", "stop_codon"):
        return True
    name = str(element.get("name") or "").lower()
    return "terminator" in name or "终止" in name


_MARKER_PROMOTER_TOKENS = (
    "ampr", "bla ", "bla_", "kanr", "cmr", "chloramphenicol",
    "tetr", "gmr", "hygr", "puror", "neor", "zeor", "laci", "repressor", "rop",
)


def _is_marker_promoter(element: Dict) -> bool:
    name = str(element.get("name") or "").strip().lower()
    return any(tok in name for tok in _MARKER_PROMOTER_TOKENS)


def cassette_hint(
    elements: Optional[Sequence[Dict]],
    left_cut: int,
    right_cut: int,
    *,
    max_gap: int = 3000,
    rbs_gap: int = 120,
    terminator_gap: int = 800,
    plasmid_length: int = 0,
    circular: bool = True,
) -> Dict:
    """按载体注释推断基因该读哪条链 → 判定结果

    插入片段占据被切走的区间 (left_cut, right_cut]。正链启动子在区间**上游**
    （end <= left_cut）时转录向正方向读进区间，基因 5' 端必须贴 left_cut；
    负链启动子在区间**下游**（start > right_cut）时基因 5' 端必须贴 right_cut。
    两侧都有启动子（双向表达盒）时用 RBS / 终止子的位置打破平局：

    * RBS 贴在某一侧 → 该侧是表达盒（+2）；
    * 终止子贴在某一侧 → 转录从该侧读出去，属另一侧（+2）。

    max_gap 取 3000：启动子与插入位点之间常隔大标签/MCS/接头（pET 系列的
    His-tag、 thrombin、 dozens bp 的 MCS），1500 会把合法表达盒判成
    「无证据」→ 方向回落默认正链（实测用户载体启动子距切点 ~1600bp 时
    方向判定失效）。返回 {"strand", "score", "promoter", "evidence",
    "ambiguous"}。strand 为 None 表示证据不唯一或不足——调用方此时应让
    用户手选，不要瞎猜。
    """
    hint: Dict = {"strand": None, "score": {"+": 0, "-": 0}, "promoter": None,
                  "evidence": [], "ambiguous": False}
    if not elements or right_cut <= left_cut:
        return hint

    def _promoter_weight(gap: int) -> int:
        """启动子按邻近度加权：贴着插入位点的启动子是表达盒主证（3），
        隔了大标签/长 MCS 的仍是强证据（2），窗口边缘的只能算弱证据（1）。

        没有权重时，窗口内一个**无关表达盒**的启动子（恰好朝插入区读）
        与真正的近处表达盒平票甚至压过它——3000 窗口放宽后这不再是
        理论风险。权重差 ≥2 的对立证据不再触发歧义，近处启动子稳定胜出；
        近邻对近邻（3 对 3）仍然歧义、交给用户手选。
        """
        if gap <= 300:
            return 3
        if gap <= 1000:
            return 2
        return 1

    def _span(element: Dict) -> Optional[Tuple[int, int]]:
        try:
            start = int(element.get("start") or 0)
            end = int(element.get("end") or 0)
        except (TypeError, ValueError):
            return None
        return (start, end) if start > 0 and end > 0 else None

    plus_promoters: List[Tuple[int, Dict]] = []
    minus_promoters: List[Tuple[int, Dict]] = []
    for element in elements:
        span = _span(element)
        if span is None:
            continue
        start, end = span
        if is_promoter(element):
            if _is_marker_promoter(element):
                continue
            if str(element.get("strand") or "+") == "-":
                gap = start - right_cut
                if gap <= 0 and circular and plasmid_length > 0 and end <= left_cut:
                    gap = (start - right_cut) % plasmid_length
                if 0 < gap <= max_gap:
                    minus_promoters.append((gap, element))
            else:
                gap = left_cut - end
                if gap < 0 and circular and plasmid_length > 0 and start > right_cut:
                    gap = (left_cut - end) % plasmid_length
                if 0 <= gap <= max_gap:
                    plus_promoters.append((gap, element))
        elif _is_rbs(element):
            if min(abs(start - right_cut), abs(end - right_cut)) <= rbs_gap:
                hint["score"]["-"] += 2
                hint["evidence"].append({"kind": "rbs", "side": "-",
                                         "name": element.get("name") or "RBS"})
            elif min(abs(start - left_cut), abs(end - left_cut)) <= rbs_gap:
                hint["score"]["+"] += 2
                hint["evidence"].append({"kind": "rbs", "side": "+",
                                         "name": element.get("name") or "RBS"})
        elif _is_terminator(element):
            # 终止子在基因 3' 端之后：贴在 left 外 → 转录从 left 读出去 → 负链
            if end <= left_cut and left_cut - end <= terminator_gap:
                hint["score"]["-"] += 2
                hint["evidence"].append({"kind": "terminator", "side": "-",
                                         "name": element.get("name") or "terminator"})
            elif start >= right_cut and start - right_cut <= terminator_gap:
                hint["score"]["+"] += 2
                hint["evidence"].append({"kind": "terminator", "side": "+",
                                         "name": element.get("name") or "terminator"})

    for gap, element in plus_promoters:
        hint["score"]["+"] += _promoter_weight(gap)
        hint["evidence"].append({"kind": "promoter", "side": "+", "gap": gap,
                                 "name": element.get("name") or "promoter",
                                 "start": element.get("start"), "end": element.get("end"),
                                 "strand": str(element.get("strand") or "+")})
    for gap, element in minus_promoters:
        hint["score"]["-"] += _promoter_weight(gap)
        hint["evidence"].append({"kind": "promoter", "side": "-", "gap": gap,
                                 "name": element.get("name") or "promoter",
                                 "start": element.get("start"), "end": element.get("end"),
                                 "strand": str(element.get("strand") or "+")})

    plus, minus = hint["score"]["+"] , hint["score"]["-"]
    if plus or minus:
        if plus and minus and abs(plus - minus) < 2:
            # 两侧证据相当：双向表达盒或注释打架，交给用户判断
            hint["ambiguous"] = True
            return hint
        chosen = "+" if plus > minus else "-"
        hint["strand"] = chosen
        if chosen == "+" and plus_promoters:
            hint["promoter"] = min(plus_promoters, key=lambda item: item[0])[1]
        elif chosen == "-" and minus_promoters:
            hint["promoter"] = min(minus_promoters, key=lambda item: item[0])[1]
    return hint


def cassette_direction(
    elements: Optional[Sequence[Dict]],
    left_cut: int,
    right_cut: int,
    *,
    max_gap: int = 1500,
) -> Tuple[Optional[str], Optional[Dict]]:
    """兼容入口：→ (strand, 起决定作用的启动子元件)，口径见 cassette_hint"""
    hint = cassette_hint(elements, left_cut, right_cut, max_gap=max_gap)
    return hint["strand"], hint["promoter"]


# ==================== 公开化别名（跨层契约原为私有名）====================
_is_promoter = is_promoter  # 公开化前的私有名（历史引用兼容）


def _plan_from_pair(
    sequence: str, enzyme_5: str, enzyme_3: str,
    left: int, right: int, left_enzyme: str, *,
    length: int, circular: bool, warnings: List[str],
    join: str, keep_sites: bool,
    site5: str, k5: int, site3: str, k3: int,
    auto_score: Optional[Tuple[int, int, int]] = None,
) -> Optional[AssemblyPlan]:
    """按既定切点对构建 AssemblyPlan（自动选择与用户指定片段共用）。

    左切点属于哪把酶决定粘端配对方向：左切点是 enzyme_3 时两个连接处的
    粘端「反着」配，基因只能以反向互补形式插入（pET-28a 的表达盒在负链上，
    BamHI 5' / XhoI 3' 正是这种情况）——这不是可选排布，是物理结果。
    auto_score 仅在自动选择路径传入，用于区间在 MCS 之外的告警判断。"""
    cut_length = _forward_dist(left, right, length, circular)
    # 左切点属于哪把酶：引物把 enzyme_5 的位点放在基因 5' 端。左切点是
    # enzyme_3 时，两个连接处的粘端是「反着」配的——基因只能以**反向互补**
    # 的形式插进去（pET-28a 的表达盒在负链上，BamHI 5' / XhoI 3' 的基因
    # 正是这种情况）。这不是可选的排布，是粘端配对的物理结果。
    reverse = left_enzyme != enzyme_5
    if not reverse:
        head, tail = site5[k5:], site3[:k3]
    else:
        head, tail = site3[k3:], site5[:k5]
        if join == "gibson":
            warnings.append(
                f"载体上 {enzyme_3} 的切点在前、{enzyme_5} 的切点在后：插入片段按"
                "负链（-）组装。Gibson 的基因取向由同源臂设计决定，请确认引物"
                "同源臂使基因 5′ 端位于该端；如需反义构建请勾选「反向」重新设计")
        else:
            warnings.append(
                f"载体上 {enzyme_3} 的切点在前、{enzyme_5} 的切点在后：插入片段按"
                "负链（-）插入构建体（粘端只在同一位点间互补）；如需反义构建，"
                "请勾选「反向」后重新设计")

    seamless = join == "gibson" and not keep_sites
    if seamless:
        # 无缝连接：同源臂越过位点、重组把位点碱基消费掉——切点各向外扩到
        # 完整位点边界，构建体里不再出现位点序列（head/tail 置空）。
        # 切点定义域是 [1..length]（0 ≡ length ≡ 原点），外扩是裸算术，
        # 跨原点位点扩完会越界（负数 / 超过 length）；不归一的话 apply_plan
        # 的 Python 切片会静默产出错误构建体（实测多出上百 bp）
        k_left, site_left = (k5, site5) if not reverse else (k3, site3)
        k_right, site_right = (k3, site3) if not reverse else (k5, site5)
        left -= k_left
        right += len(site_right) - k_right
        if circular:
            if length:
                left = ((left - 1) % length) + 1
                right = ((right - 1) % length) + 1
        elif left < 0 or right > length:
            warnings.append(
                f"{enzyme_5}/{enzyme_3} 位点紧贴载体末端，无缝外扩越界："
                "已按 MCS 区间替换构建体")
            return None
        head, tail = "", ""
        cut_length = _forward_dist(left, right, length, circular)
        warnings.append(
            f"酶切位点已从构建体去除（无缝连接）：连接处不再保留 "
            f"{enzyme_5}/{enzyme_3} 位点序列，位点无法再次酶切")

    if seamless:
        junction = (f"双酶切线性化（切除 {cut_length} bp，"
                    f"{enzyme_5}/{enzyme_3} 位点已去除，无缝连接，Gibson 同源臂连接"
                    + ("，插入片段在负链" if reverse else "") + "）")
    else:
        junction = (f"{left_enzyme} 切点 {left} / 另一端切点 {right}"
                    f"（切除 {cut_length} bp，位点在连接处复原"
                    + ("，插入片段在负链" if reverse else "")
                    + ("，Gibson 同源臂连接）" if join == "gibson" else "）"))

    return AssemblyPlan(
        "restriction", left, right, head=head, tail=tail,
        insert_reverse=reverse, removed_bp=cut_length,
        seamless=seamless,
        junction=junction,
        warnings=warnings,
    )

