"""全基因合成寡核苷酸分片、DNAWorks 重叠双链 Tm 均一化与 3' 12-mer 交叉杂交主动规避。

从 core/primer_designer.py 按职责拆出（KNOWN_ISSUES #7）：
PrimerDesigner 经 SynthesisOligoMixin 继承本模块全部方法，对外 API 与内部辅助方法签名保持完全兼容。
"""

import math
from typing import Dict, List, Optional, Tuple

from core.primer_base import (
    OLIGO_TILE_ESCALATIONS,
    OVERLAP_LENGTH_MAX,
    OVERLAP_LENGTH_MIN,
    OVERLAP_TM_SPREAD_TARGET,
    Primer,
    PrimerType,
    calculate_tm,
)
from core.seq_utils import gc_percent, revcomp


class SynthesisOligoMixin:
    """全基因合成寡核苷酸设计职责混入类（由 PrimerDesigner 组合继承）。"""

    def _calculate_tm(self, seq: str) -> float:
        return calculate_tm(seq)

    def _calculate_gc(self, seq: str) -> float:
        return gc_percent(seq)

    def _reverse_complement(self, seq: str) -> str:
        return revcomp(seq)

    @staticmethod
    def _equal_step_tiles(seq_len: int, n_tiles: int, overlap: int) -> List[List[int]]:
        """等步长初始分片（均一化前的起点）：片数恒等于 n_tiles。

        此前按 ceil 步长逐片前进（step = ceil((len-overlap)/n)），会在第 n
        片之前就到达末尾——实测 2570bp/52 片只得 51 片，而「片数恒偶」是
        错位交替（无完全互补对）的前提。改为按比例分配边界：片数由参数
        决定，取整余量全部落在末片。
        """
        if n_tiles <= 0 or seq_len <= 0:
            return []
        if n_tiles == 1:
            return [[0, seq_len]]
        span = max(1.0, (seq_len - overlap) / n_tiles)
        tiles: List[List[int]] = []
        for i in range(n_tiles):
            start = int(round(i * span))
            start = max(0, min(start, seq_len - 1))
            end = seq_len if i == n_tiles - 1 else int(round((i + 1) * span)) + overlap
            end = min(max(end, start + 1), seq_len)
            tiles.append([start, end])
        return tiles

    def _overlap_tm_spread(self, tiles: List[List[int]], sequence: str) -> float:
        """相邻 oligo 重叠双链的 Tm 极差（组装 PCR 退火同步性指标）"""
        tms = [
            self._calculate_tm(sequence[tiles[i + 1][0]:tiles[i][1]])
            for i in range(len(tiles) - 1)
        ]
        return max(tms) - min(tms) if tms else 0.0

    @staticmethod
    def _build_kmer_cross_index(
        sequence: str,
        stem: int = 12,
    ) -> Tuple[List[Tuple[int, ...]], List[Tuple[int, ...]], List[bool]]:
        """预建序列正/反向互补 k-mer 位置索引（O(L)），供分片阶段快速评估 3' 交叉杂交。"""
        seq_len = len(sequence)
        n_pos = seq_len - stem + 1
        if n_pos <= 0:
            return [], [], []
        occ: Dict[str, List[int]] = {}
        for idx in range(n_pos):
            occ.setdefault(sequence[idx:idx + stem], []).append(idx)
        occ_tuples = {k: tuple(v) for k, v in occ.items()}
        empty: Tuple[int, ...] = ()
        same_hits: List[Tuple[int, ...]] = [empty] * n_pos
        rc_hits: List[Tuple[int, ...]] = [empty] * n_pos
        has_repeat: List[bool] = [False] * n_pos
        for idx in range(n_pos):
            w = sequence[idx:idx + stem]
            sh = occ_tuples[w]
            rh = occ_tuples.get(revcomp(w), empty)
            same_hits[idx] = sh
            rc_hits[idx] = rh
            if len(sh) > 1 or rh:
                has_repeat[idx] = True
        return same_hits, rc_hits, has_repeat

    @classmethod
    def _tile_3prime_collisions(
        cls,
        tile_idx: int,
        p_i: int,
        e_i: int,
        tiles: List[List[int]],
        same_hits: List[Tuple[int, ...]],
        rc_hits: List[Tuple[int, ...]],
        has_repeat: List[bool],
        stem: int = 12,
    ) -> int:
        """计算单条分片 oligo i 的 3' 端 stem-mer 与全部非重叠分片的互补碰撞数。"""
        if e_i - p_i < stem or not has_repeat:
            return 0
        is_sense_i = (tile_idx % 2 == 0)
        u = (e_i - stem) if is_sense_i else p_i
        if u < 0 or u >= len(has_repeat) or not has_repeat[u]:
            return 0
        sense_targets = rc_hits[u] if is_sense_i else same_hits[u]
        antisense_targets = same_hits[u] if is_sense_i else rc_hits[u]
        hits = 0
        for k, (p_k, e_k) in enumerate(tiles):
            if k == tile_idx or (p_i < e_k and p_k < e_i):
                continue
            cand_pos = sense_targets if (k % 2 == 0) else antisense_targets
            for m in cand_pos:
                if p_k <= m and m + stem <= e_k:
                    hits += 1
                    break
        return hits

    @classmethod
    def _tiles_cross_hyb_count(
        cls,
        tiles: List[List[int]],
        same_hits: List[Tuple[int, ...]],
        rc_hits: List[Tuple[int, ...]],
        has_repeat: List[bool],
        stem: int = 12,
    ) -> int:
        """整套分片的非重叠 3' 端 stem-mer 交叉杂交总数（与 cross_hybridization_count 等价）。"""
        if not has_repeat:
            return 0
        return sum(
            cls._tile_3prime_collisions(
                idx, t[0], t[1], tiles, same_hits, rc_hits, has_repeat, stem
            )
            for idx, t in enumerate(tiles)
        )

    def design_synthesis_oligos(
        self,
        sequence: str,
        oligo_length_min: int = 40,
        oligo_length_max: int = 80,
        overlap_length: int = 20,
        primer_name: str = "synth",
    ) -> List[Primer]:
        """设计全基因合成寡核苷酸（错位交替重叠，无完全互补对）"""
        sequence = sequence.upper()
        seq_len = len(sequence)
        max_span = oligo_length_max - overlap_length
        if max_span <= 0:
            raise ValueError("oligo_length_max 必须大于 overlap_length")
        if seq_len < 6:
            raise ValueError(f"序列过短 ({seq_len}bp)，无法切分重叠合成寡核苷酸")

        n_min = max(2, math.ceil((seq_len - overlap_length) / max_span))
        if n_min % 2 == 1:
            n_min += 1

        if OVERLAP_LENGTH_MIN <= overlap_length <= OVERLAP_LENGTH_MAX:
            ov_lo, ov_hi = OVERLAP_LENGTH_MIN, OVERLAP_LENGTH_MAX
        else:
            ov_lo = ov_hi = overlap_length

        xh_index = self._build_kmer_cross_index(sequence, stem=12)

        best_tiles: Optional[List[List[int]]] = None
        best_rank: Optional[Tuple] = None
        for n_tiles in range(n_min, n_min + 2 * OLIGO_TILE_ESCALATIONS + 1, 2):
            tiles = self._equal_step_tiles(seq_len, n_tiles, overlap_length)
            tiles = self._tm_homogenize_boundaries(
                tiles, sequence, oligo_length_min, oligo_length_max,
                overlap_min=ov_lo, overlap_max=ov_hi,
                xh_index=xh_index,
            )
            spread = self._overlap_tm_spread(tiles, sequence)
            xh = self._tiles_cross_hyb_count(tiles, *xh_index)
            tm_ok = spread <= OVERLAP_TM_SPREAD_TARGET
            rank = (0, xh, n_tiles, round(spread, 6)) if tm_ok else (1, round(spread, 6), xh, n_tiles)
            if best_rank is None or rank < best_rank:
                best_tiles, best_rank = tiles, rank
            if tm_ok and xh == 0:
                break
        tiles = best_tiles

        oligos = []
        oligo_num = 1
        for idx, (pos, end) in enumerate(tiles):
            left_ov = tiles[idx - 1][1] - pos if idx > 0 else 0
            right_ov = end - tiles[idx + 1][0] if idx + 1 < len(tiles) else 0
            sense = sequence[pos:end]

            is_sense = oligo_num % 2 == 1
            oligo_seq = sense if is_sense else self._reverse_complement(sense)
            ov5, ov3 = (left_ov, right_ov) if is_sense else (right_ov, left_ov)

            oligos.append(Primer(
                name=f"{primer_name}_{'S' if is_sense else 'AS'}{oligo_num:02d}",
                sequence=oligo_seq,
                primer_type=PrimerType.SYNTHESIS_OLIGO,
                tm=self._calculate_tm(oligo_seq),
                gc_content=self._calculate_gc(oligo_seq),
                length=len(oligo_seq),
                target_start=pos,
                target_end=end,
                notes=f"{'Sense' if is_sense else 'Antisense'} strand oligo, "
                      f"region {pos + 1}-{end}, "
                      f"overlap: 5'{ov5}bp/3'{ov3}bp",
            ))
            oligo_num += 1

        return oligos

    def _tm_homogenize_boundaries(
        self,
        tiles: List[List[int]],
        sequence: str,
        length_min: int,
        length_max: int,
        rounds: int = 3,
        overlap_min: int = OVERLAP_LENGTH_MIN,
        overlap_max: int = OVERLAP_LENGTH_MAX,
        xh_index: Optional[Tuple[List[Tuple[int, ...]], List[Tuple[int, ...]], List[bool]]] = None,
    ) -> List[List[int]]:
        """DNAWorks 式边界均一化 + 3' 12-mer 交叉杂交主动规避。"""
        tiles = [list(t) for t in tiles]
        n = len(tiles)
        if n < 2 or overlap_max < overlap_min:
            return tiles

        if xh_index is None:
            xh_index = self._build_kmer_cross_index(sequence, stem=12)
        same_hits, rc_hits, has_repeat = xh_index
        any_repeats = any(has_repeat)

        tm_cache: Dict[Tuple[int, int], float] = {}

        def ov_tm(start: int, end: int) -> float:
            key = (start, end)
            if key not in tm_cache:
                tm_cache[key] = self._calculate_tm(sequence[start:end])
            return tm_cache[key]

        def tile_len_ok(length: int, original: int) -> bool:
            if length > length_max:
                return False
            if length < length_min:
                return length >= min(length_min, original)
            return True

        orig_len = [t[1] - t[0] for t in tiles]
        shift_range = 12

        def candidates(j: int, ts: List[List[int]]) -> List[Tuple[int, int, float]]:
            e0 = tiles[j][1]
            out = []
            for e in range(e0 - shift_range, e0 + shift_range + 1):
                if e > ts[j + 1][1] or e <= ts[j][0]:
                    continue
                if not tile_len_ok(e - ts[j][0], orig_len[j]):
                    continue
                for ov in range(overlap_min, overlap_max + 1):
                    s_pos = e - ov
                    if s_pos <= ts[j][0] or s_pos >= ts[j + 1][1]:
                        continue
                    if not tile_len_ok(ts[j + 1][1] - s_pos, orig_len[j + 1]):
                        continue
                    if j > 0 and s_pos < ts[j - 1][1]:
                        continue
                    if j + 2 < n and e > ts[j + 2][0]:
                        continue
                    out.append((s_pos, e, ov_tm(s_pos, e)))
            return out

        def spread(ts: List[List[int]]) -> float:
            tms = [ov_tm(ts[i + 1][0], ts[i][1]) for i in range(len(ts) - 1)]
            return max(tms) - min(tms) if tms else 0.0

        def junction_xh(j: int, s_pos: int, e: int, ts: List[List[int]],
                        active_srcs: List[int]) -> int:
            old_e, old_s = ts[j][1], ts[j + 1][0]
            ts[j][1], ts[j + 1][0] = e, s_pos
            try:
                c = (self._tile_3prime_collisions(j, ts[j][0], e, ts, same_hits, rc_hits, has_repeat)
                     + self._tile_3prime_collisions(j + 1, s_pos, ts[j + 1][1], ts, same_hits, rc_hits, has_repeat))
                for q in active_srcs:
                    if q != j and q != j + 1:
                        c += self._tile_3prime_collisions(
                            q, ts[q][0], ts[q][1], ts, same_hits, rc_hits, has_repeat
                        )
                return c
            finally:
                ts[j][1], ts[j + 1][0] = old_e, old_s

        reachable = [[c[2] for c in candidates(j, tiles)] for j in range(n - 1)]
        pool = sorted(t for lst in reachable for t in lst)
        if not pool:
            return tiles
        targets = sorted({pool[int(q * (len(pool) - 1))]
                          for q in (0.2, 0.35, 0.5, 0.65, 0.8)})

        penalties = (0.0, 4.0, 12.0) if any_repeats else (0.0,)

        def rank_solution(ts: List[List[int]]) -> Tuple:
            sp = spread(ts)
            xh = self._tiles_cross_hyb_count(ts, same_hits, rc_hits, has_repeat) if any_repeats else 0
            if sp <= OVERLAP_TM_SPREAD_TARGET:
                return (0, xh, round(sp, 6))
            return (1, round(sp, 6), xh)

        best_tiles = tiles
        best_rank = rank_solution(tiles)
        for penalty in penalties:
            for target in targets:
                trial = [list(t) for t in tiles]
                for _ in range(rounds):
                    moved = False
                    active_srcs: List[int] = []
                    if penalty > 0.0:
                        for q_idx, (p_q, e_q) in enumerate(trial):
                            if e_q - p_q >= 12:
                                u_q = (e_q - 12) if (q_idx % 2 == 0) else p_q
                                if 0 <= u_q < len(has_repeat) and has_repeat[u_q]:
                                    active_srcs.append(q_idx)
                    for j in range(n - 1):
                        cand = candidates(j, trial)
                        if not cand:
                            continue
                        if penalty > 0.0 and ((j % 2 == 0) or active_srcs):
                            s_pos, e, _tm = min(
                                cand,
                                key=lambda c: (
                                    abs(c[2] - target) + penalty * junction_xh(j, c[0], c[1], trial, active_srcs),
                                    abs(c[1] - trial[j][1]),
                                ),
                            )
                        else:
                            s_pos, e, _tm = min(
                                cand,
                                key=lambda c: (abs(c[2] - target), abs(c[1] - trial[j][1])),
                            )
                        if (s_pos, e) != (trial[j + 1][0], trial[j][1]):
                            trial[j][1] = e
                            trial[j + 1][0] = s_pos
                            moved = True
                            if penalty > 0.0:
                                for idx_chk in (j, j + 1):
                                    p_q, e_q = trial[idx_chk]
                                    if e_q - p_q >= 12:
                                        u_q = (e_q - 12) if (idx_chk % 2 == 0) else p_q
                                        is_rep = 0 <= u_q < len(has_repeat) and has_repeat[u_q]
                                        if is_rep and idx_chk not in active_srcs:
                                            active_srcs.append(idx_chk)
                                        elif not is_rep and idx_chk in active_srcs:
                                            active_srcs.remove(idx_chk)
                    if not moved:
                        break
                rk = rank_solution(trial)
                if rk < best_rank:
                    best_tiles, best_rank = trial, rk
        return best_tiles

    def cross_hybridization_count(
        self,
        oligos: List[Primer],
        stem: int = 12,
    ) -> int:
        """交叉杂交计数：检查每条 oligo 的 3' 端 stem-mer 是否与其他非重叠 oligo 互补匹配。"""
        trans = str.maketrans("ATGC", "TACG")
        seqs = [o.sequence.upper() for o in oligos]
        count = 0
        for i, s in enumerate(seqs):
            tail = s[-stem:]
            rc_tail = tail.translate(trans)[::-1]
            for j, t in enumerate(seqs):
                if i == j:
                    continue
                ti, tj = oligos[i], oligos[j]
                ts_i, te_i = getattr(ti, "target_start", None), getattr(ti, "target_end", None)
                ts_j, te_j = getattr(tj, "target_start", None), getattr(tj, "target_end", None)
                if None not in (ts_i, te_i, ts_j, te_j) and ts_i < te_j and ts_j < te_i:
                    continue
                if rc_tail in t:
                    count += 1
        return count
