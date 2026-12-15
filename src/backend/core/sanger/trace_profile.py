"""Layer 1：统一逐碱基物理信号模型（TraceProfile）。

为每条 read 一次扫描四通道峰图，构建逐碱基连续特征与物理掩码，
取代此前 zone_signal / peak_shape / artifacts / mixed_model / evidence
五个模块各自重复扫 trace、各算一套窗、口径相互打架的拼接结构。

核心产出：
- BaseSignal：每碱基（1-based trimmed 坐标）的峰面积、主次峰比 r / AF、
  相对峰高 rel_height（用于区分真实双克隆分流与串扰肩峰）、物理分辨率
  width_ratio = FWHM / spacing、通道对局部自适应背景 (bg_r, bg_mad, mixed_z)、
  pull-up 与物理伪迹标志（dye_blob / compression / poly_merged / slippage / degraded），
  以及融合原始 Q 与物理峰形的连续有效质量 q_eff（无 700bp 经验硬切）。
- TraceProfile：整条 read 的信号视图与 O(1) 位点查询接口。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

from core.sanger import peak_shape
from core.sanger.abif_reader import peak_window
from core.sanger.artifacts import detect_artifacts
from core.sanger.mixed_model import (
    MixedParams,
    PULLUP_HEIGHT_FACTOR,
    PULLUP_MAX_RATIO,
    load_params as load_mixed_params,
)
from core.sanger.reliable_zone import DEFAULT_ZONE, ZoneParams
from core.sanger.signal import peak_heights, peak_widths

_ACGT = ("A", "C", "G", "T")
_ACGT_SET = frozenset(_ACGT)

# 相对峰高局部参考半宽（±8 峰中位数）
_REL_HEIGHT_HALF = 8
# 主峰面积最低相对阈值（与 mixed_model 一致，排除无信号退化窗）
_MAIN_AREA_FLOOR_RATIO = 0.25
# 四通道均衡退化判据（终审 A-19）
_DEGENERATE_4TH_RATIO = 0.80


def _median(vals: Sequence[float]) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    n = len(s)
    return float(s[n // 2]) if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


@dataclass(frozen=True)
class BaseSignal:
    """单个修剪后碱基位点的统一物理信号向量（pos 为 1-based trimmed 坐标）。"""

    pos: int
    raw_pos: int
    called: str
    q_raw: int
    q_eff: float
    primary_base: str
    secondary_base: str
    primary_area: float
    secondary_area: float
    sec_ratio: float
    af: float
    rel_height: float
    width_ratio: Optional[float]
    local_bg_r: Optional[float]
    local_bg_mad: Optional[float]
    mixed_z: Optional[float]
    is_pullup: bool
    sec_colocalized: bool
    core_sec_ratio: float
    call_disagrees: bool
    degenerate: bool
    flags: FrozenSet[str] = field(default_factory=frozenset)

    @property
    def has_artifact_mask(self) -> bool:
        return bool(self.flags & _ARTIFACT_MASK_FLAGS)

    @property
    def is_degraded(self) -> bool:
        return "degraded" in self.flags

    @property
    def is_front_hard(self) -> bool:
        return "front_hard" in self.flags


_ARTIFACT_MASK_FLAGS = frozenset({
    "dye_blob", "poly_merged", "slippage", "degraded",
})


@dataclass
class TraceProfile:
    """单条 read 的统一信号特征视图。"""

    bases: str
    trim_start: int
    raw_length: int
    signals: List[BaseSignal]
    median_spacing: float
    median_width: float
    degraded_ranges: List[List[int]]
    artifact_ranges: List[Dict]
    has_trace: bool

    def __len__(self) -> int:
        return len(self.signals)

    def at(self, read_pos: Optional[int]) -> Optional[BaseSignal]:
        if read_pos is None:
            return None
        i = int(read_pos) - 1
        if 0 <= i < len(self.signals):
            return self.signals[i]
        return None

    def q_eff_at(self, read_pos: Optional[int], default: float = 15.0) -> float:
        s = self.at(read_pos)
        return s.q_eff if s is not None else default

    def flags_at(self, read_pos: Optional[int]) -> FrozenSet[str]:
        s = self.at(read_pos)
        return s.flags if s is not None else frozenset()

    def is_physically_usable(self, read_pos: Optional[int]) -> bool:
        s = self.at(read_pos)
        if s is None:
            return False
        return (
            not s.degenerate
            and not s.is_degraded
            and not s.is_front_hard
            and "poly_merged" not in s.flags
            and s.called in _ACGT_SET
        )


def _compute_spacings(peaks: Sequence[Optional[int]]) -> Tuple[List[float], float]:
    n = len(peaks)
    out = [0.0] * n
    valid_gaps: List[float] = []
    for i in range(n):
        pk = peaks[i]
        if pk is None:
            continue
        if i + 1 < n and peaks[i + 1] is not None and peaks[i + 1] > pk:
            g = float(peaks[i + 1] - pk)
            out[i] = g
            valid_gaps.append(g)
        elif i > 0 and out[i - 1] > 0:
            out[i] = out[i - 1]
    med = _median(valid_gaps) if valid_gaps else 0.0
    if med > 0:
        for i in range(n):
            if out[i] <= 0:
                out[i] = med
    return out, med


def _pair_bg_stats(
    n: int,
    main_bases: List[str],
    ratios_list: List[Optional[Dict[str, float]]],
    params: MixedParams,
) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]], List[str]]:
    """一次遍历预建同主通道索引，计算每个位点 (main->sec) 的局部背景中位数、MAD 与 Z 值。"""
    # 按主通道收集 (pos_idx, ratios_dict)
    by_main: Dict[str, List[Tuple[int, Dict[str, float]]]] = {b: [] for b in _ACGT}
    sec_bases: List[str] = [""] * n
    for i in range(n):
        rdict = ratios_list[i]
        mb = main_bases[i]
        if rdict is None or mb not in by_main:
            continue
        sec = max(rdict, key=rdict.get)
        sec_bases[i] = sec
        by_main[mb].append((i, rdict))

    bg_meds: List[Optional[float]] = [None] * n
    bg_mads: List[Optional[float]] = [None] * n
    z_scores: List[Optional[float]] = [None] * n
    win = params.window
    min_s = params.min_local_samples
    mad_scale = params.mad_scale

    # 全 read 回退缓存：(main, sec) -> (med, mad)
    wide_cache: Dict[Tuple[str, str], Tuple[Optional[float], Optional[float]]] = {}

    for mb, entries in by_main.items():
        m = len(entries)
        if m == 0:
            continue
        idxs = [e[0] for e in entries]
        left = 0
        right = 0
        for k, (i, rdict) in enumerate(entries):
            sec = sec_bases[i]
            if not sec:
                continue
            r_val = rdict[sec]
            while left < m and idxs[left] < i - win:
                left += 1
            while right < m and idxs[right] <= i + win:
                right += 1
            local_vals = [
                entries[j][1][sec]
                for j in range(left, right)
                if j != k and sec in entries[j][1]
            ]
            if len(local_vals) >= min_s:
                med = _median(local_vals)
                mad = _median([abs(x - med) for x in local_vals])
            else:
                ckey = (mb, sec)
                if ckey not in wide_cache:
                    all_v = [e[1][sec] for e in entries if sec in e[1]]
                    if len(all_v) >= min_s:
                        wm = _median(all_v)
                        wmad = _median([abs(x - wm) for x in all_v])
                        wide_cache[ckey] = (wm, wmad)
                    else:
                        wide_cache[ckey] = (None, None)
                med, mad = wide_cache[ckey]
            if med is not None and mad is not None:
                bg_meds[i] = round(med, 4)
                bg_mads[i] = round(mad, 4)
                z_scores[i] = round((r_val - med) / max(mad_scale * mad, 1e-3), 2)

    return bg_meds, bg_mads, z_scores, sec_bases


def _calibrate_q_eff(
    q_raw: int,
    raw_pos: int,
    called: str,
    width_ratio: Optional[float],
    call_disagrees: bool,
    degenerate: bool,
    flags: FrozenSet[str],
    zone_params: ZoneParams,
) -> float:
    """融合原始 Phred Q 与物理峰形/伪迹掩码，计算连续有效质量 Q_eff。

    原则：
    1. 物理上可分辨且干净的高质量碱基（含 >700bp）保持其真实 Q，不再被
       700bp 经验位置硬切人为降级；
    2. 物理分辨率丧失（degraded / FWHM/spacing > 0.90）、染料团、合并压缩、
       滑移、模糊调用或首端爬升区，平滑或显式封顶压低 Q_eff。
    """
    if called not in _ACGT_SET or degenerate:
        return min(float(max(2, q_raw)), 4.0)
    q = float(max(2, min(50, int(q_raw or 0))))

    if "degraded" in flags:
        q = min(q, 6.0)
    elif width_ratio is not None and width_ratio > 0.90:
        # 峰宽接近峰间距时平滑扣分，物理分辨率丧失前连续过渡
        q = max(6.0, q - min(22.0, 25.0 * (width_ratio - 0.90)))

    if "poly_merged" in flags:
        q = min(q, 8.0)
    if "dye_blob" in flags:
        q = min(q, 10.0)
    if "slippage" in flags:
        q = min(q, 12.0)
    if "compression" in flags:
        q = min(q, 18.0)
    if call_disagrees:
        q = min(q, 10.0)
    if raw_pos <= zone_params.front_hard:
        q = min(q, 14.0)

    return round(max(2.0, q), 2)


def build_trace_profile(
    trimmed_bases: str,
    trimmed_quality: Sequence[int],
    trace: Optional[Dict[str, List[int]]],
    trimmed_peaks: Optional[Sequence[Optional[int]]],
    *,
    trim_start: int = 0,
    raw_length: Optional[int] = None,
    zone_params: ZoneParams = DEFAULT_ZONE,
    mixed_params: Optional[MixedParams] = None,
    instrument: Optional[str] = None,
    poly_merged_positions: Optional[Set[int]] = None,
    slippage_positions: Optional[Set[int]] = None,
    artifacts: Optional[List[Dict]] = None,
    degraded_ranges: Optional[List[List[int]]] = None,
) -> TraceProfile:
    """一次遍历构建单条 read 的 TraceProfile。"""
    bases = (trimmed_bases or "").upper()
    n = len(bases)
    raw_len = int(raw_length) if raw_length is not None else (trim_start + n)
    mp = mixed_params or load_mixed_params(instrument)

    n_samples = min((len(v) for v in trace.values()), default=0) if trace else 0
    has_trace = bool(trace) and bool(trimmed_peaks) and n_samples > 0 and len(trimmed_peaks) >= n
    peaks_list: List[Optional[int]] = list(trimmed_peaks[:n]) if trimmed_peaks else [None] * n
    if len(peaks_list) < n:
        peaks_list.extend([None] * (n - len(peaks_list)))

    # 1. 通用伪迹与物理退化区段（调用方已算好时直接复用，避免重复扫描）
    poly_set = set(poly_merged_positions or ())
    slip_set = set(slippage_positions or ())
    if artifacts is not None:
        art_list = list(artifacts)
    elif has_trace:
        art_list = detect_artifacts(trace, peaks_list, bases)
    else:
        art_list = []

    if degraded_ranges is not None:
        degr_list = [list(x) for x in degraded_ranges]
    elif has_trace:
        degr_list = peak_shape.read_degraded(
            trace, peaks_list, exclude=poly_set | slip_set,
        )
    else:
        degr_list = []

    # 展开标志集合（1-based trimmed read 坐标）
    dye_blob_pos: Set[int] = set()
    comp_pos: Set[int] = set()
    short_slip_pos: Set[int] = set()
    for a in art_list:
        kind = a.get("kind")
        ps = a.get("positions") or []
        if kind == "dye_blob":
            for p in ps:
                # 染料团边缘 ±1bp 受拖尾影响
                dye_blob_pos.update((p - 1, p, p + 1))
        elif kind == "compression":
            comp_pos.update(ps)
        elif kind == "short_slippage":
            short_slip_pos.update(ps)

    degr_expanded = peak_shape.expand_runs(degr_list, n)
    degr_pos: Set[int] = set()
    for ds, de in degr_expanded:
        degr_pos.update(range(max(1, ds), min(n, de) + 1))

    # 2. 一次性提取峰高、峰宽、峰间距与四通道峰窗面积
    heights_comp: List[int] = []
    widths: List[float] = []
    spacings: List[float] = [0.0] * n
    med_spacing = 0.0
    med_width = 0.0
    if has_trace:
        safe_peaks = [pk if pk is not None else -1 for pk in peaks_list]
        heights_comp = peak_heights(trace, safe_peaks)
        try:
            widths = peak_widths(trace, safe_peaks, heights=heights_comp)
        except Exception:  # noqa: BLE001
            widths = [0.0] * n
        spacings, med_spacing = _compute_spacings(peaks_list)
        valid_w = [w for w in widths if w > 0]
        med_width = _median(valid_w) if valid_w else 0.0

    windows_areas: List[Optional[Dict[str, float]]] = [None] * n
    windows_heights: List[Optional[Dict[str, float]]] = [None] * n
    windows_bounds: List[Optional[Tuple[int, int]]] = [None] * n
    primary_heights: List[float] = [0.0] * n
    top_areas: List[float] = []

    if has_trace:
        chans = [c for c in _ACGT if c in trace]
        for i in range(n):
            pk = peaks_list[i]
            if pk is None or not (0 <= pk < n_samples):
                continue
            lo, hi = peak_window(peaks_list, i, n_samples)
            windows_bounds[i] = (lo, hi)
            areas = {c: float(sum(trace[c][lo:hi])) for c in chans}
            hts = {c: float(max(trace[c][lo:hi])) if hi > lo else 0.0 for c in chans}
            for c in _ACGT:
                areas.setdefault(c, 0.0)
                hts.setdefault(c, 0.0)
            windows_areas[i] = areas
            windows_heights[i] = hts
            top_a = max(areas.values())
            if top_a > 0:
                top_areas.append(top_a)
            b = bases[i]
            primary_heights[i] = hts[b] if b in _ACGT_SET else max(hts.values())

    main_area_floor = _MAIN_AREA_FLOOR_RATIO * _median(top_areas) if top_areas else 0.0
    called_areas_all = [
        windows_areas[i][bases[i]]
        for i in range(n)
        if windows_areas[i] is not None and bases[i] in _ACGT_SET
        and windows_areas[i][bases[i]] > 0
    ]
    med_called_area = _median(called_areas_all) if called_areas_all else 0.0

    # 3. 通道对面积比表（一次性供自适应背景 Z-score 与混合模型共用）
    main_bases: List[str] = [""] * n
    ratios_list: List[Optional[Dict[str, float]]] = [None] * n
    degenerate_flags: List[bool] = [False] * n
    for i in range(n):
        areas = windows_areas[i]
        b = bases[i]
        if areas is None or b not in _ACGT_SET:
            degenerate_flags[i] = has_trace
            continue
        sorted_a = sorted(areas.values(), reverse=True)
        if sorted_a[0] <= 0 or sorted_a[0] < main_area_floor or sorted_a[3] >= _DEGENERATE_4TH_RATIO * sorted_a[0]:
            degenerate_flags[i] = True
            continue
        main_bases[i] = b
        ratios_list[i] = {c: areas[c] / sorted_a[0] for c in _ACGT if c != b}

    bg_meds, bg_mads, z_scores, sec_bases = _pair_bg_stats(n, main_bases, ratios_list, mp)

    # 4. 构造逐碱基 BaseSignal 列表
    use_real_resolution = has_trace and med_spacing >= peak_shape.MIN_SPACING
    signals: List[BaseSignal] = []

    for i in range(n):
        pos = i + 1
        raw_pos = trim_start + pos
        b = bases[i]
        q_raw = int(trimmed_quality[i]) if i < len(trimmed_quality) else 0
        areas = windows_areas[i]
        degen = degenerate_flags[i]

        if areas is not None:
            sorted_items = sorted(areas.items(), key=lambda kv: kv[1], reverse=True)
            prim_b, prim_a = sorted_items[0]
            if b in _ACGT_SET and ratios_list[i] is not None:
                sec_b = sec_bases[i] or sorted_items[1][0]
                sec_a = areas.get(sec_b, 0.0)
                sec_r = ratios_list[i].get(sec_b, 0.0)
            else:
                sec_b, sec_a = sorted_items[1]
                sec_r = (sec_a / prim_a) if prim_a > 0 else 0.0
            top2 = {sorted_items[0][0], sorted_items[1][0]}
            call_disagrees = (b in _ACGT_SET) and (b not in top2) and (prim_a > 0)
        else:
            prim_b = b if b in _ACGT_SET else "N"
            sec_b = ""
            prim_a = 0.0
            sec_a = 0.0
            sec_r = 0.0
            call_disagrees = False

        af = round(sec_r / (1.0 + sec_r), 4) if sec_r > 0 else 0.0

        # 局部相对峰高：本峰高度 / ±8 峰主峰高中位数（衡量主峰是否被双等位分流压低）
        rel_h = 1.0
        if has_trace and primary_heights[i] > 0:
            lo_h = max(0, i - _REL_HEIGHT_HALF)
            hi_h = min(n, i + _REL_HEIGHT_HALF + 1)
            neigh_h = [primary_heights[j] for j in range(lo_h, hi_h) if primary_heights[j] > 0]
            med_nh = _median(neigh_h)
            if med_nh > 0:
                rel_h = round(primary_heights[i] / med_nh, 3)

        # pull-up（饱和主峰 + 低占比次峰 + 峰顶同期 ±1 采样点）
        # 与同位共峰物理判据（区分真实双等位共迁移与相邻碱基拖尾串扰）
        is_pullup = False
        sec_colocalized = False
        core_sec_ratio = sec_r
        if (
            has_trace
            and not degen
            and b in _ACGT_SET
            and sec_b
            and windows_bounds[i] is not None
        ):
            lo, hi = windows_bounds[i]
            if hi - lo <= 1:
                # 合成 1 采样点/碱基 trace：无峰形宽度维度，默认同位；仍执行饱和 pull-up 判定
                sec_colocalized = sec_r > 0
                core_sec_ratio = sec_r
                if (
                    med_called_area > 0
                    and areas is not None
                    and areas[b] >= PULLUP_HEIGHT_FACTOR * med_called_area
                    and sec_r <= PULLUP_MAX_RATIO
                ):
                    is_pullup = True
            elif b in trace and sec_b in trace:
                m_ch = trace[b]
                s_ch = trace[sec_b]
                main_apex = max(range(lo, hi), key=lambda x: m_ch[x])
                sec_apex = max(range(lo, hi), key=lambda x: s_ch[x])
                main_h = m_ch[main_apex]
                if (
                    med_called_area > 0
                    and areas is not None
                    and areas[b] >= PULLUP_HEIGHT_FACTOR * med_called_area
                    and sec_r <= PULLUP_MAX_RATIO
                ):
                    is_pullup = abs(sec_apex - main_apex) <= 1
                # 同位共峰检验：次通道在窗口边界处不得单调外升（邻峰拖尾），
                # 且其峰尖须落在主峰中心附近（≤ max(3, 0.28*spacing)）
                at_left_edge = (sec_apex == lo and lo > 0 and s_ch[lo - 1] > s_ch[lo])
                at_right_edge = (sec_apex == hi - 1 and hi < n_samples and s_ch[hi] > s_ch[hi - 1])
                c_lo, c_hi = max(0, main_apex - 2), min(n_samples, main_apex + 3)
                area_m_c = float(sum(m_ch[c_lo:c_hi]))
                area_s_c = float(sum(s_ch[c_lo:c_hi]))
                core_sec_ratio = round(area_s_c / area_m_c, 4) if area_m_c > 0 else 0.0
                sec_center_h = float(max(s_ch[c_lo:c_hi])) if c_hi > c_lo else 0.0
                max_apex_dist = max(3, int(round(0.28 * (spacings[i] or 12.0))))
                sec_colocalized = (
                    (not at_left_edge)
                    and (not at_right_edge)
                    and abs(sec_apex - main_apex) <= max_apex_dist
                    and main_h > 0
                    and (sec_center_h / main_h) >= 0.11
                )

        # 物理分辨率 FWHM / spacing
        w_ratio: Optional[float] = None
        if use_real_resolution and i < len(widths) and widths[i] > 0 and spacings[i] > 0:
            w_ratio = round(widths[i] / spacings[i], 3)

        fl: List[str] = []
        if raw_pos <= zone_params.front_hard:
            fl.append("front_hard")
        elif raw_pos <= zone_params.front_gray:
            fl.append("front_gray")
        if pos in degr_pos:
            fl.append("degraded")
        if pos in dye_blob_pos:
            fl.append("dye_blob")
        if pos in comp_pos:
            fl.append("compression")
        if pos in poly_set:
            fl.append("poly_merged")
        if pos in slip_set or pos in short_slip_pos:
            fl.append("slippage")
        flags_fs = frozenset(fl)

        q_eff = _calibrate_q_eff(
            q_raw=q_raw,
            raw_pos=raw_pos,
            called=b,
            width_ratio=w_ratio,
            call_disagrees=call_disagrees,
            degenerate=degen,
            flags=flags_fs,
            zone_params=zone_params,
        )

        signals.append(BaseSignal(
            pos=pos,
            raw_pos=raw_pos,
            called=b,
            q_raw=q_raw,
            q_eff=q_eff,
            primary_base=prim_b,
            secondary_base=sec_b,
            primary_area=round(prim_a, 1),
            secondary_area=round(sec_a, 1),
            sec_ratio=round(sec_r, 4),
            af=af,
            rel_height=rel_h,
            width_ratio=w_ratio,
            local_bg_r=bg_meds[i],
            local_bg_mad=bg_mads[i],
            mixed_z=z_scores[i],
            is_pullup=is_pullup,
            sec_colocalized=sec_colocalized,
            core_sec_ratio=core_sec_ratio,
            call_disagrees=call_disagrees,
            degenerate=degen,
            flags=flags_fs,
        ))

    return TraceProfile(
        bases=bases,
        trim_start=trim_start,
        raw_length=raw_len,
        signals=signals,
        median_spacing=round(med_spacing, 2),
        median_width=round(med_width, 2),
        degraded_ranges=degr_list,
        artifact_ranges=art_list,
        has_trace=has_trace,
    )
