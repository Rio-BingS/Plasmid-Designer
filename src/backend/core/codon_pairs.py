"""密码子对偏好（Codon Pair Score / Codon Pair Bias）加载与 O(1) 评分模块。

基于 FDA HIVE-CUTs / CoCoPUTs（Refseq_Bicod.tsv）计算的 61×61 有义双密码子对数比评分
（Coleman et al., Science 2008, 320:1784；ALGORITHM_ROADMAP #4）。
表文件按 (路径, mtime_ns, 大小) 在进程内惰性缓存，零第三方新依赖、查表开销 O(1)。
"""

from __future__ import annotations

import hashlib
import re
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.seq_utils import CODON_TO_AA

_SPECIES_ALIASES = {
    "ecoli": ["ecoli", "e.coli", "e_coli", "escherichia", "k12", "ecoli_k12"],
    "human": ["human", "homo", "sapiens", "h_sapiens"],
    "yeast": ["yeast", "cerevisiae", "s_cerevisiae", "scerevisiae"],
    "cho": ["cho", "cricetulus", "hamster"],
}

_STOP_CODONS = {"TAA", "TAG", "TGA"}

_PAIR_DIGESTS: Dict[Tuple[str, int, int], str] = {}
_PAIR_TABLES: Dict[Tuple[str, int, int], Dict[str, float]] = {}
_PAIR_LOCK = threading.Lock()


def _codon_pairs_dir() -> Optional[Path]:
    """密码子对评分表目录：CODON_PAIRS_DIR 配置优先，其次项目内 data/codon_pairs。"""
    from core.paths import codon_pairs_dir as _configured_dir

    candidates = [_configured_dir()]
    here = Path(__file__).resolve()
    candidates.append(here.parents[3] / "data" / "codon_pairs")
    candidates.append(here.parents[2] / "data" / "codon_pairs")
    return next((p for p in candidates if p and p.is_dir()), None)


def resolve_codon_pair_file(species: str) -> Optional[Path]:
    """按物种名解析 data/codon_pairs/*.yaml；未知物种或目录缺失返回 None。"""
    species_key = (species or "ecoli").lower().strip()
    pair_dir = _codon_pairs_dir()
    if not pair_dir:
        return None

    files = list(pair_dir.glob("*.yaml")) + list(pair_dir.glob("*.yml"))
    if not files:
        return None

    def _norm_id(s: str) -> str:
        return re.sub(r"[\s._\-()/]+", "", s.lower())

    tokens = {t for t in re.split(r"[\s._\-()/]+", species_key) if t}
    norm_species = _norm_id(species_key)

    def _matches_alias(alias: str) -> bool:
        na = _norm_id(alias)
        return bool(na) and (norm_species == na or alias.lower() in tokens or na in tokens)

    def score_file(path: Path) -> int:
        stem = path.stem.lower()
        stem_tokens = {t for t in re.split(r"[\s._\-()/]+", stem) if t}
        norm_stem = _norm_id(stem)
        for key, names in _SPECIES_ALIASES.items():
            if _matches_alias(key) or any(_matches_alias(a) for a in names):
                if norm_stem == _norm_id(key) or key in stem_tokens or any(
                    _norm_id(a) == norm_stem or a.lower() in stem_tokens or a.lower() in stem
                    for a in names
                ):
                    return 100
        if norm_species and (norm_species == norm_stem or species_key in stem_tokens):
            return 50
        return 0

    ranked = sorted(files, key=score_file, reverse=True)
    if score_file(ranked[0]) == 0:
        return None
    return ranked[0]


def codon_pair_fingerprint(species: str) -> str:
    """物种所用密码子对评分表的内容指纹（用于密码子优化缓存键自动失效）。"""
    path = resolve_codon_pair_file(species)
    if path is None:
        return "none"
    try:
        st = path.stat()
    except OSError:
        return "none"
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    with _PAIR_LOCK:
        digest = _PAIR_DIGESTS.get(key)
    if digest is not None:
        return digest
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return "none"
    with _PAIR_LOCK:
        for old in [k for k in _PAIR_DIGESTS if k[0] == key[0]]:
            del _PAIR_DIGESTS[old]
        _PAIR_DIGESTS[key] = digest
    return digest


def _parse_pair_yaml_fast(text: str) -> Dict[str, float]:
    """轻量解析标准 `pairs:` 下的 `ABCDEF: -0.1234` 映射，若为任意嵌套格式则回退 PyYAML。"""
    scores: Dict[str, float] = {}
    in_pairs = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if not in_pairs:
            if line == "pairs:":
                in_pairs = True
            continue
        if not raw_line.startswith((" ", "\t")):
            in_pairs = False
            continue
        k, sep, val = line.partition(":")
        if not sep:
            continue
        key = k.strip().upper()
        if len(key) == 6:
            v_str = val.split("#", 1)[0].strip()
            try:
                scores[key] = float(v_str)
            except ValueError:
                continue
    if scores:
        return scores
    try:
        import yaml

        data = yaml.safe_load(text) or {}
        raw_pairs = data.get("pairs") if isinstance(data.get("pairs"), dict) else data
        if isinstance(raw_pairs, dict):
            for k, v in raw_pairs.items():
                if isinstance(k, str) and len(k) == 6:
                    try:
                        scores[k.upper()] = float(v)
                    except (TypeError, ValueError):
                        continue
    except Exception:
        return {}
    return scores


def load_codon_pair_scores(species: str) -> Dict[str, float]:
    """按物种懒加载 61×61 密码子对 CPS 字典（进程内按文件指纹缓存）。"""
    path = resolve_codon_pair_file(species)
    if path is None:
        return {}
    try:
        st = path.stat()
    except OSError:
        return {}
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    with _PAIR_LOCK:
        cached = _PAIR_TABLES.get(key)
    if cached is not None:
        return cached
    try:
        scores = _parse_pair_yaml_fast(path.read_text(encoding="utf-8"))
    except OSError:
        return {}
    with _PAIR_LOCK:
        for old in [k for k in _PAIR_TABLES if k[0] == key[0]]:
            del _PAIR_TABLES[old]
        _PAIR_TABLES[key] = scores
    return scores


def calculate_cpb(dna_seq: str, pair_scores: Dict[str, float]) -> Optional[float]:
    """计算编码序列的密码子对偏倚 CPB（全部相邻有义双密码子 CPS 的算术均值）。

    终止密码子不参与有义双密码子评分（与 Coleman 2008 及 Sharp & Li CAI 口径一致）；
    若有效相邻有义对不足 1 对或无可用评分表，返回 None。
    """
    if not dna_seq or not pair_scores or len(dna_seq) < 6:
        return None
    seq = dna_seq.upper()
    n_codons = len(seq) // 3
    if n_codons < 2:
        return None
    codons: List[str] = [seq[i * 3:(i + 1) * 3] for i in range(n_codons)]
    vals: List[float] = []
    for i in range(n_codons - 1):
        c1, c2 = codons[i], codons[i + 1]
        if c1 in _STOP_CODONS or c2 in _STOP_CODONS:
            continue
        if c1 not in CODON_TO_AA or c2 not in CODON_TO_AA:
            continue
        score = pair_scores.get(c1 + c2)
        if score is not None:
            vals.append(score)
    if not vals:
        return None
    return sum(vals) / len(vals)
