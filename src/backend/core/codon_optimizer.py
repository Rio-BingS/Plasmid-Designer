"""
密码子优化模块（v2）

在经典「CAI 最大化」基础上，按表达设计文献补齐以下策略：
1. CAI 最大化（密码子适应性）
2. GC 含量控制（全局 + 窗口），平滑按「单位 CAI 损失换取的 GC 调整量」效率进行
3. 5' 翻译起始区（translational ramp，前 ~20 密码子）使用中等频率密码子，
   避免高频/稀有聚集（Verma 2019; Tuller 2013）
4. 5' 端 mRNA 发夹削弱（起始区稳定结构会抑制核糖体装载；Mauro 2014）
5. 隐蔽调控 motif 审查（多聚腺苷化信号 AATAAA/ATTAAA、TATA box、
   细菌 SD 序列 AGGAGG、poly-T 终止子成分）
6. 用户自定义 motif 避让（限制酶位点等）

参考：
- Mauro & Chappell 2014, A critical analysis of codon optimization in human therapeutics
- Verma et al. 2019, A short translational ramp determines the efficiency of protein synthesis
- Tuller et al. 2013, Efficient translation initiation dictates codon usage at gene start
"""

import hashlib
import re
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
import math

from core.seq_utils import CODON_TABLE, CODON_TO_AA as AMINO_ACID_TABLE, gc_fraction, translate, revcomp as _seq_revcomp
from core.seq_input import normalize_sequence_text as _normalize_aa


@dataclass
class CodonOptimizationResult:
    """密码子优化结果"""
    dna_sequence: str
    amino_acid_sequence: str
    cai: float
    gc_content: float
    gc_distribution: List[float]
    warnings: List[str]
    avoided_motifs: List[str]
    codon_table_used: str = ""  # 实际使用的密码子表名（终审 A-05 透明度）
    score: float = 0.0  # 综合评分 (0-100)
    cpb: Optional[float] = None  # 密码子对偏倚 Codon Pair Bias（有义双密码子 CPS 均值）
    tai: Optional[float] = None  # 宿主 tRNA 适应指数 tAI (dos Reis 2004, 0-1)
    harmony_index: Optional[float] = None  # 局部翻译速度协调指数 (0-1)
    mfe_5prime: Optional[float] = None  # 5' 翻译起始区 (60 nt) 最小自由能 (kcal/mol)
    mfe: Optional[float] = None  # 全长 CDS 最小自由能 (kcal/mol，仅安装可选 ViennaRNA 时返回)
    mfe_backend: Optional[str] = None  # "viennarna" | "turner_5p"
    strategy: str = "max_cai"  # "max_cai" | "harmonize"
    profile: str = "genomic"  # "genomic" | "high_expression"


# 5' 翻译起始区参数（translational ramp，文献支持 15-30 密码子）
RAMP_CODONS = 20
FIVE_PRIME_WINDOW = 60   # 5' 结构检查窗口 (nt)
HAIRPIN_STEM = 4         # 发夹茎最短 bp
HAIRPIN_TOLERANCE = 1    # 5' 窗口允许的茎匹配数上限

# CAI 里 w 值的下限：频率表把某密码子记为 0.0 时 w=0 会让 log(0) 崩溃
# （数学上 CAI 对 0 频率密码子无定义，惯例是夹到一个小正数）
_CAI_W_FLOOR = 1e-6

# 隐蔽调控 motif 审查表（按宿主类别）
CENSOR_MOTIFS = {
    "prokaryote": ["AGGAGG", "TATAAT", "TTTTTT"],   # SD 序列 / -10 区 / poly-T
    "eukaryote": ["AATAAA", "ATTAAA", "TATAAA", "TTTTTT"],  # polyA 信号 / TATA / poly-T
}
HOST_CLASS = {
    "ecoli": "prokaryote",
    "human": "eukaryote",
    "cho": "eukaryote",
    "yeast": "eukaryote",
}


# 标准遗传密码表收敛到 core.seq_utils
# AMINO_ACID_TABLE（密码子 → 氨基酸）保留为兼容别名，见文件头部导入


_SPECIES_ALIASES = {
    "ecoli": ["ecoli", "e.coli", "e_coli", "escherichia", "k12", "ecoli_k12"],
    "human": ["human", "homo", "sapiens", "h_sapiens"],
    "yeast": ["yeast", "cerevisiae", "s_cerevisiae", "scerevisiae"],
    "cho": ["cho", "cricetulus", "hamster"],
}


def _codon_tables_dir() -> Optional[Path]:
    """密码子表根目录：CODON_TABLES_DIR 配置（环境变量/.env，见 core.paths）优先，
    其次项目内 data/codon_tables。保持零参签名以兼容单测 monkeypatch。"""
    from core.paths import codon_tables_dir as _configured_dir

    candidates = [_configured_dir()]
    here = Path(__file__).resolve()
    candidates.append(here.parents[3] / "data" / "codon_tables")  # .../project/data
    candidates.append(here.parents[2] / "data" / "codon_tables")
    return next((p for p in candidates if p and p.is_dir()), None)


def resolve_codon_table_file(species: str, profile: str = "genomic") -> Optional[Path]:
    """按物种名与模式（genomic / high_expression）解析将要加载的 YAML 表文件；无可用表返回 None"""
    species_key = (species or "ecoli").lower().strip()
    table_dir = _codon_tables_dir()
    if not table_dir:
        return None
    if (profile or "genomic").strip().lower() == "high_expression":
        sub = table_dir / "high_expression"
        if sub.is_dir():
            table_dir = sub

    files = list(table_dir.glob("*.yaml")) + list(table_dir.glob("*.yml"))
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
    if score_file(ranked[0]) == 0 and norm_species != "ecoli":
        # 无匹配时不强制用错误物种表（避免 trichoderma 因含子串 cho 误撞 CHO 表）
        return None

    target = ranked[0]
    if score_file(target) == 0:
        ecoli_files = [f for f in files if "ecoli" in f.stem.lower() or "coli" in f.stem.lower()]
        target = ecoli_files[0] if ecoli_files else files[0]
    return target


def codon_tables_digest() -> str:
    """codon_tables 目录（含 high_expression 子目录）的内容指纹（相对路径 + mtime + 大小）。

    表清单缓存按它分键：新增/删除/改动 YAML 后键随即变化，不会在 7 天 TTL
    内继续返回旧清单（此前是常量键且无失效入口，改表后前端选不到新表）。"""
    table_dir = _codon_tables_dir()
    if not table_dir:
        return "none"
    scan_files = list(table_dir.glob("*.yaml")) + list(table_dir.glob("*.yml"))
    he_dir = table_dir / "high_expression"
    if he_dir.is_dir():
        scan_files += list(he_dir.glob("*.yaml")) + list(he_dir.glob("*.yml"))
    parts = []
    for path in sorted(scan_files, key=lambda p: str(p.relative_to(table_dir))):
        try:
            st = path.stat()
        except OSError:
            continue
        rel = str(path.relative_to(table_dir)).replace("\\", "/")
        parts.append(f"{rel}:{st.st_mtime_ns}:{st.st_size}")
    if not parts:
        return "none"
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]


# (路径, mtime_ns, 大小) -> 内容摘要。表文件不变时不重复读盘；改表后
# mtime/大小变化即重算，缓存键随之变化（审查 10 M6）
_TABLE_DIGESTS: Dict[Tuple[str, int, int], str] = {}
_TABLE_DIGESTS_LOCK = threading.Lock()


def codon_table_fingerprint(species: str, profile: str = "genomic") -> str:
    """物种所用密码子表文件的内容摘要（结果缓存键的一部分）。

    改动 data/codon_tables/**/*.yaml 后，旧表算出的缓存结果自动失效，
    不再依赖手动递增 CODON_OPT_ALGO。无可用表时返回 "none"。
    """
    path = resolve_codon_table_file(species, profile=profile)
    if path is None:
        return "none"
    try:
        st = path.stat()
    except OSError:
        return "none"
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    with _TABLE_DIGESTS_LOCK:
        digest = _TABLE_DIGESTS.get(key)
    if digest is not None:
        return digest
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return "none"
    with _TABLE_DIGESTS_LOCK:
        # 同一路径只留最新一条，长期运行反复改表也不会累积
        for old in [k for k in _TABLE_DIGESTS if k[0] == key[0]]:
            del _TABLE_DIGESTS[old]
        _TABLE_DIGESTS[key] = digest
    return digest


class CodonOptimizer:
    """密码子优化器"""
    
    def __init__(
        self,
        species: str = "ecoli",
        custom_codon_table: Optional[Dict[str, float]] = None,
        profile: str = "genomic",
    ):
        """
        初始化密码子优化器
        
        Args:
            species: 目标物种 (ecoli, human, yeast, cho)
            custom_codon_table: 自定义密码子频率表
            profile: 密码子表模式 ("genomic" 全基因组基准 | "high_expression" 高表达参考集)
        """
        self.species = species
        self.profile = "high_expression" if (profile or "").strip().lower() == "high_expression" else "genomic"
        self.codon_freq = self._load_codon_frequency(species, profile=self.profile)
        self.codon_table_used = self._resolved_table_name
        if custom_codon_table:
            self.codon_freq.update(custom_codon_table)
            self.codon_table_used = "custom"
            self.codon_pair_scores: Dict[str, float] = {}
            self.tai_weights: Dict[str, float] = {}
            self.family_rel_tai: Dict[str, float] = {}
        else:
            from core.codon_pairs import load_codon_pair_scores
            from core.trna_adaptiveness import load_trna_weights

            self.codon_pair_scores = load_codon_pair_scores(species)
            self.tai_weights, self.family_rel_tai = load_trna_weights(species)

    def calculate_cpb(self, dna_seq: str) -> Optional[float]:
        """计算编码序列的密码子对偏倚 CPB（相邻有义双密码子 CPS 算术均值）。"""
        from core.codon_pairs import calculate_cpb as _calc_cpb

        return _calc_cpb(dna_seq, self.codon_pair_scores)

    def calculate_tai(self, dna_seq: str) -> Optional[float]:
        """计算编码序列的宿主 tRNA 适应指数 tAI（dos Reis 2004）。"""
        from core.trna_adaptiveness import calculate_tai as _calc_tai

        return _calc_tai(dna_seq, self.tai_weights)
    
    def _load_codon_frequency(self, species: str, profile: str = "genomic") -> Dict[str, float]:
        """从 data/codon_tables 加载物种特异性密码子使用频率表；未知物种显式报错。"""
        yaml_freq, table_name = self._load_codon_frequency_from_yaml(species, profile=profile)
        if yaml_freq:
            if profile == "high_expression" and table_name:
                self._resolved_table_name = f"{table_name}:high_expression"
            else:
                self._resolved_table_name = table_name
            return yaml_freq
        # 终审 A-05：未知物种曾静默回退大肠杆菌表（pichia/insect/bacillus/
        # martian 全部静默返回 COMPLETED 且无任何告警）——用户拿到「看起来
        # 有 CAI 数值、实际是错误物种偏好」的序列。改为显式报错，调用方
        # API 层转 400。
        self._resolved_table_name = None
        raise ValueError(
            f"未知目标物种: {species!r}。可用物种: ecoli, human, yeast, cho"
            "（或通过 custom_codon_table 传入自定义频率表）"
        )

    def _load_codon_frequency_from_yaml(
        self, species: str, profile: str = "genomic"
    ) -> Tuple[Optional[Dict[str, float]], Optional[str]]:
        """从 data/codon_tables 加载 YAML 频率表，返回 (freq, 表名)。"""
        try:
            import yaml
        except ImportError:
            return None, None

        target = resolve_codon_table_file(species, profile=profile)
        if target is None:
            return None, None

        try:
            data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
        except Exception:
            return None, None

        freq: Dict[str, float] = {}
        for k, v in data.items():
            if isinstance(k, str) and len(k) == 3 and k.upper() in AMINO_ACID_TABLE:
                try:
                    freq[k.upper()] = float(v)
                except (TypeError, ValueError):
                    continue
        if not freq:
            return None, None
        # 终审 A-05：返回实际命中的表名（codon_table_used 透传给用户）
        return freq, target.stem

    def back_translate(self, amino_acid_sequence: str) -> str:
        """不进行迭代优化，仅按频率表选最优密码子反翻译。"""
        amino_acid_sequence = _normalize_aa(amino_acid_sequence)
        self._check_aa(amino_acid_sequence)
        return self._initial_optimization(amino_acid_sequence)

    @staticmethod
    def _check_aa(amino_acid_sequence: str) -> None:
        """校验单字母代码；报错要指明「哪个字符、第几位」

        此前只在报文里塞一个字符，全角＊这类不可见差异下用户完全看不出问题
        在哪（「* 无法识别」的实际来源）。
        """
        valid_aa = set(CODON_TABLE.keys())  # '*' 是终止符，表里有对应终止密码子
        for i, aa in enumerate(amino_acid_sequence):
            if aa not in valid_aa:
                raise ValueError(
                    f"无效的氨基酸代码「{aa}」(第 {i + 1} 位)；"
                    "支持 ACDEFGHIKLMNPQRSTVWY 与终止符 *")
    
    def optimize(
        self,
        amino_acid_sequence: str,
        avoid_motifs: Optional[List[str]] = None,
        gc_target: Tuple[float, float] = (0.40, 0.60),
        optimize_level: str = "balanced",
        strategy: str = "max_cai",
        source_dna: Optional[str] = None,
        source_species: Optional[str] = None,
    ) -> CodonOptimizationResult:
        """
        执行密码子优化
        
        Args:
            amino_acid_sequence: 氨基酸序列（单字母代码）
            avoid_motifs: 需要避免的序列motif（如限制性酶切位点）
            gc_target: 目标GC含量范围 (min, max)
            optimize_level: 优化级别 (aggressive, balanced, conservative)
            strategy: 优化策略 ("max_cai" 全局最大适应度 | "harmonize" 局部翻译速度协调)
            source_dna: 可选野生型源编码 DNA（仅 strategy="harmonize" 且翻译产物一致时用于跨宿主速度拟合）
            source_species: 可选源物种名（与 source_dna 配合计算源宿主局部速度曲线）
        
        Returns:
            CodonOptimizationResult 优化结果
        """
        if avoid_motifs is None:
            avoid_motifs = []
        eff_strategy = "harmonize" if (strategy or "").strip().lower() == "harmonize" else "max_cai"

        # 验证输入（字符归一同 core.seq_input：全角＊/异体星号/各类空白）
        amino_acid_sequence = _normalize_aa(amino_acid_sequence)
        self._check_aa(amino_acid_sequence)

        from core.trna_adaptiveness import (
            build_host_adaptiveness_map,
            calculate_harmony_index,
            harmonize_initial_codons,
            local_speed_profile,
        )
        host_adapt = build_host_adaptiveness_map(self.codon_freq, self.family_rel_tai)
        ref_speed_profile: Optional[List[float]] = None
        target_pos_speeds: Optional[List[float]] = None

        # 隐蔽调控 motif 审查：与用户自定义 motif 合并去重。
        # 终审 A-03：motif 匹配此前只扫正链——非回文 Type IIS 位点
        # （BsaI GGTCTC/GAGACC、BsmBI CGTCTC/GAGACG、BbsI GAAGAC/GTCTTC）
        # 的反向互补形式在反链残留（实测 100 条随机蛋白 3 条带反链 BsaI）。
        # 每个避让 motif 同时加入其反向互补序列。
        censor = self._censor_motifs()
        expanded: List[str] = []
        for m in avoid_motifs:
            m = m.upper()
            expanded.extend((m, _seq_revcomp(m)))
        all_avoid = list(dict.fromkeys(expanded + censor))

        if eff_strategy == "harmonize":
            src_codons: Optional[List[str]] = None
            src_adapt: Optional[Dict[str, float]] = None
            if source_dna:
                clean_src = re.sub(r"\s+", "", source_dna.upper()).replace("U", "T")
                if len(clean_src) == len(amino_acid_sequence) * 3 and translate(clean_src, stop_at_stop=False) == amino_acid_sequence:
                    src_codons = [clean_src[i:i + 3] for i in range(0, len(clean_src), 3)]
                    try:
                        src_opt = CodonOptimizer(species=source_species or self.species, profile=self.profile)
                        src_adapt = build_host_adaptiveness_map(src_opt.codon_freq, src_opt.family_rel_tai)
                    except ValueError:
                        src_adapt = host_adapt
                    ref_speed_profile = local_speed_profile(clean_src, src_adapt, window=10)
            dna_sequence, target_pos_speeds = harmonize_initial_codons(
                amino_acid_sequence,
                self.codon_freq,
                host_adapt,
                ramp_codons=RAMP_CODONS,
                source_codons=src_codons,
                source_adapt=src_adapt,
            )
        else:
            # 初始优化：5' 翻译起始区用中等频率密码子（translational ramp），其余位置选最高频密码子
            dna_sequence = self._initial_optimization(amino_acid_sequence, use_ramp=True)

        # 告警收集：统一在精修与收尾平滑之后按最终序列评估一次，避免精修前后重复/矛盾告警
        warnings: List[str] = []

        # 迭代优化
        dna_sequence, _ = self._iterative_optimization(
            dna_sequence,
            amino_acid_sequence,
            all_avoid,
            gc_target,
            optimize_level
        )

        # GeneOptimizer 式变窗多参数精修（跳过 5' 起始区，保持 ramp 设计）
        dna_sequence = self._sliding_window_refinement(
            dna_sequence,
            amino_acid_sequence,
            all_avoid,
            gc_target,
            strategy=eff_strategy,
            host_adapt=host_adapt if eff_strategy == "harmonize" else None,
            target_speeds=target_pos_speeds,
        )

        # 精修可能轻微移动 GC，做一次收尾平滑
        gc_after = self._calculate_gc_content(dna_sequence)
        if gc_after < gc_target[0] or gc_after > gc_target[1]:
            dna_sequence = ''.join(self._smooth_gc(
                list(dna_sequence), amino_acid_sequence, gc_target, all_avoid
            ))

        # 计算指标（MFE 仅在终评阶段调用一次，绝不进入热循环）
        cai = self._calculate_cai(dna_sequence, amino_acid_sequence)
        gc_content = self._calculate_gc_content(dna_sequence)
        gc_distribution = self._calculate_gc_distribution(dna_sequence)

        # 检查并记录最终警告
        final_motifs = self._find_motifs(dna_sequence, all_avoid)
        if final_motifs:
            warnings.append(f"警告：序列中仍存在需要避免的motif: {final_motifs}")

        if gc_content < gc_target[0] or gc_content > gc_target[1]:
            warnings.append(f"警告：GC含量 {gc_content:.1%} 超出目标范围 {gc_target[0]:.0%}-{gc_target[1]:.0%}")

        if self._has_poly_x(dna_sequence, 4):
            warnings.append("警告：序列中仍存在 ≥4 连续同聚碱基（poly-X）")

        from core.rna_fold import STRONG_5P_HAIRPIN_KCAL, evaluate_mrna_folding

        fold_report = evaluate_mrna_folding(dna_sequence)
        if (
            fold_report is not None
            and fold_report.mfe_5prime is not None
            and fold_report.mfe_5prime <= STRONG_5P_HAIRPIN_KCAL
        ):
            warnings.append(
                f"警告：5' 翻译起始区二级结构较稳定（ΔG = {fold_report.mfe_5prime:.1f} kcal/mol），可能影响核糖体装载"
            )

        cpb_val = self.calculate_cpb(dna_sequence)
        tai_val = self.calculate_tai(dna_sequence)
        hi_val = calculate_harmony_index(
            dna_sequence,
            host_adapt,
            reference_profile=ref_speed_profile,
            ramp_codons=RAMP_CODONS,
        )
        score = self._optimization_score(
            dna_sequence, cai, gc_content, gc_target, final_motifs, cpb=cpb_val
        )

        return CodonOptimizationResult(
            dna_sequence=dna_sequence,
            amino_acid_sequence=amino_acid_sequence,
            cai=cai,
            gc_content=gc_content,
            gc_distribution=gc_distribution,
            warnings=warnings,
            avoided_motifs=[m for m in all_avoid if m not in final_motifs],
            score=score,
            codon_table_used=self.codon_table_used or "",
            cpb=round(cpb_val, 4) if cpb_val is not None else None,
            tai=round(tai_val, 4) if tai_val is not None else None,
            harmony_index=hi_val,
            mfe_5prime=fold_report.mfe_5prime if fold_report is not None else None,
            mfe=fold_report.mfe_full if fold_report is not None else None,
            mfe_backend=fold_report.backend if fold_report is not None else None,
            strategy=eff_strategy,
            profile=self.profile,
        )

    def _sliding_window_refinement(
        self,
        dna_seq: str,
        aa_seq: str,
        avoid_motifs: List[str],
        gc_target: Tuple[float, float],
        window: int = 4,
        strategy: str = "max_cai",
        host_adapt: Optional[Dict[str, float]] = None,
        target_speeds: Optional[List[float]] = None,
    ) -> str:
        """GeneOptimizer (Raab 2010) 式变窗多参数精修。

        长度为 window 的密码子窗口沿编码区滑动，每个窗口枚举同义变体
        组合（当前位置 + 每位置频率前 2 的备选），按策略取最优：
        - max_cai：窗口 CAI + GC 窗口贴近度 + 双密码子 CPS；
        - harmonize：局部速度包络拟合度 + 同工密码子轮换 + GC 贴近度 + 双密码子 CPS。
        不触碰 5' 翻译起始区（保持 translational ramp）。
        """
        from itertools import product as iproduct
        from core.trna_adaptiveness import harmonize_window_score

        dna = dna_seq
        n = len(aa_seq)
        if n <= window:
            return dna
        ramp_end = RAMP_CODONS
        margin = max((len(m) for m in avoid_motifs), default=0) + 3
        is_harm = (strategy == "harmonize" and host_adapt is not None and target_speeds is not None)

        def _eval_win(seq_str: str, st: int) -> float:
            if is_harm:
                assert host_adapt is not None and target_speeds is not None
                return harmonize_window_score(
                    seq_str, st, window, gc_target, host_adapt, target_speeds, self.codon_pair_scores
                )
            return self._window_score(seq_str, st, window, gc_target)

        for start in range(ramp_end, n - window + 1):
            pool = []
            for i in range(start, start + window):
                aa = aa_seq[i]
                cur = dna[i * 3:(i + 1) * 3]
                if aa == '*':
                    pool.append([cur])
                    continue
                ranked = sorted(CODON_TABLE[aa], key=lambda c: -self.codon_freq.get(c, 0))
                max_f = self.codon_freq.get(ranked[0], 0.0) if ranked else 0.0
                if is_harm and max_f > 0:
                    viable = [c for c in ranked if c != cur and self.codon_freq.get(c, 0.0) >= 0.15 * max_f]
                    alts = viable[:2] if viable else [c for c in ranked if c != cur][:1]
                else:
                    alts = [c for c in ranked if c != cur][:2]
                pool.append([cur] + alts)

            best_dna = dna
            best_score = _eval_win(dna, start)
            for combo in iproduct(*pool):
                candidate = dna[:start * 3] + ''.join(combo) + dna[(start + window) * 3:]
                if candidate == dna:
                    continue
                lo = max(0, start * 3 - margin)
                hi = min(len(candidate), (start + window) * 3 + margin)
                local = candidate[lo:hi]
                if any(m in local for m in avoid_motifs):
                    continue
                if self._has_poly_x(local, 4):
                    continue
                s = _eval_win(candidate, start)
                if s > best_score + 1e-9:
                    best_dna, best_score = candidate, s
            dna = best_dna
        return dna

    def _window_score(
        self,
        dna: str,
        start: int,
        window: int,
        gc_target: Tuple[float, float]
    ) -> float:
        """窗口评分：局部 CAI + GC 向目标中值的贴近度 + 相邻有义双密码子 CPS 偏好。"""
        seq = dna[start * 3:(start + window) * 3]
        ws = []
        for i in range(0, len(seq), 3):
            codon = seq[i:i + 3]
            aa = AMINO_ACID_TABLE.get(codon)
            if aa and aa != '*':
                ws.append(self._w_value(codon, aa))
        local_cai = (
            math.exp(sum(math.log(max(w, 0.01)) for w in ws) / len(ws)) if ws else 1.0
        )
        gc = self._calculate_gc_content(seq)
        mid = (gc_target[0] + gc_target[1]) / 2
        gc_part = max(0.0, 1.0 - abs(gc - mid) / mid) if mid > 0 else 0.0
        cpb_bonus = 0.0
        if self.codon_pair_scores:
            n_codons = len(dna) // 3
            p_lo = max(0, start - 1)
            p_hi = min(n_codons - 1, start + window)
            pair_vals = []
            for idx in range(p_lo, p_hi):
                sc = self.codon_pair_scores.get(dna[idx * 3:(idx + 2) * 3].upper())
                if sc is not None:
                    pair_vals.append(sc)
            if pair_vals:
                cpb_bonus = 0.15 * (sum(pair_vals) / len(pair_vals))
        return local_cai + 0.3 * gc_part + cpb_bonus

    def _host_class(self) -> str:
        """目标宿主类别（prokaryote / eukaryote）。

        以实际加载的密码子表名为准，再看物种名：两者都可能是 "E. coli"、
        "Escherichia coli"、"S. cerevisiae" 这类别名（选表本身走
        _SPECIES_ALIASES 的模糊匹配），拿原始串直接查 HOST_CLASS 会落空、
        被默认判成真核——于是漏避让 SD/TATAAT，反去避让 polyA 信号。"""
        for raw in (self.codon_table_used or "", self.species or ""):
            key = re.sub(r"[\s._-]+", "", str(raw).lower())
            if not key:
                continue
            for name, cls in HOST_CLASS.items():
                if name in key:
                    return cls
            for name, aliases in _SPECIES_ALIASES.items():
                if any(re.sub(r"[\s._-]+", "", a) in key for a in aliases):
                    return HOST_CLASS.get(name, "eukaryote")
        return "eukaryote"

    def _censor_motifs(self) -> List[str]:
        """按目标宿主返回需要审查的隐蔽调控 motif。"""
        host_class = self._host_class()
        return list(CENSOR_MOTIFS.get(host_class, CENSOR_MOTIFS["eukaryote"]))
    
    def _initial_optimization(self, aa_sequence: str, use_ramp: bool = False) -> str:
        """初始密码子选择。

        use_ramp=True 时，5' 翻译起始区（前 RAMP_CODONS 个密码子）使用
        中等频率密码子（translational ramp：起始区避免高频/稀有聚集），
        其余位置选最高频密码子。

        中等频率按**频率中位**取：在该氨基酸同义密码子家族的频率值中位数
        附近选密码子。对双密码子家族（如 Lys 0.74/0.26）排序取中位会选到
        低频密码子，与 ramp「避开稀有密码子」的目标相反——改为选频率最接近
        频率中位数的密码子（并列取更高频，避免滑向稀有端）。
        """
        codons = []
        for idx, aa in enumerate(aa_sequence):
            available_codons = CODON_TABLE.get(aa, [])
            if not available_codons:
                raise ValueError(f"无法找到氨基酸 {aa} 的密码子")

            ranked = sorted(available_codons, key=lambda c: -self.codon_freq.get(c, 0))
            if use_ramp and aa != '*' and idx < RAMP_CODONS and len(ranked) > 1:
                freqs = sorted(self.codon_freq.get(c, 0.0) for c in ranked)
                mid = (len(freqs) - 1) // 2
                freq_median = (freqs[mid] + freqs[mid + 1]) / 2 \
                    if len(freqs) % 2 == 0 else freqs[mid]
                # 频率最接近中位者；并列取更高频（ranked 已按频率降序，先出现者胜）
                codon = min(ranked, key=lambda c: abs(
                    self.codon_freq.get(c, 0.0) - freq_median))
            else:
                codon = ranked[0]
            codons.append(codon)

        return ''.join(codons)
    
    def _iterative_optimization(
        self,
        dna_seq: str,
        aa_seq: str,
        avoid_motifs: List[str],
        gc_target: Tuple[float, float],
        level: str
    ) -> str:
        """
        迭代优化序列

        策略（每轮按顺序）：
        1. 移除 motif 冲突（用户自定义 + 隐蔽调控 motif）
        2. 削弱 5' 端 mRNA 发夹（翻译起始区结构）
        3. GC 平滑（效率导向的单点替换）
        4. 打断 poly-X 连续碱基
        """
        dna_list = list(dna_seq)

        max_iterations = {
            'aggressive': 100,
            'balanced': 50,
            'conservative': 20
        }.get(level, 50)

        for iteration in range(max_iterations):
            improved = False

            # 1. 检查并移除需要避免的motif（支持同一 motif 在序列中多处出现时逐个消除）
            for motif in avoid_motifs:
                guards = 0
                while guards < len(aa_seq) + 5:
                    guards += 1
                    cur_dna = ''.join(dna_list)
                    motif_pos = self._find_motif_position(cur_dna, motif)
                    if motif_pos == -1:
                        break
                    new_seq = self._replace_codon_at_motif(
                        dna_list, aa_seq, motif_pos, motif, avoid_motifs
                    )
                    if not new_seq or new_seq == cur_dna:
                        break
                    dna_list = list(new_seq)
                    improved = True

            # 2. 5' 端发夹削弱（起始区稳定结构抑制翻译）
            if self._five_prime_hairpin_count(''.join(dna_list)) > HAIRPIN_TOLERANCE:
                new_list = self._reduce_five_prime_hairpins(dna_list, aa_seq, avoid_motifs)
                # 终审 A-01：部分子例程原地改 list 并返回同一对象，
                # 对象不等式恒 False——必须按「内容」比较才能感知进展
                if new_list != dna_list or ''.join(new_list) != ''.join(dna_list):
                    dna_list = list(new_list)
                    improved = True

            # 3. GC 平滑（如果需要）
            gc = self._calculate_gc_content(''.join(dna_list))
            if gc < gc_target[0] or gc > gc_target[1]:
                before = ''.join(dna_list)
                new_list = self._smooth_gc(dna_list, aa_seq, gc_target, avoid_motifs)
                if ''.join(new_list) != before:
                    dna_list = list(new_list)
                    improved = True

            # 4. 避免poly-X (4个以上连续相同碱基)
            if self._has_poly_x(''.join(dna_list), 4):
                before = ''.join(dna_list)
                new_list = self._break_poly_x(dna_list, aa_seq, avoid_motifs)
                if ''.join(new_list) != before:
                    dna_list = list(new_list)
                    improved = True

            # 终审 A-01：某一轮四处修正都没有任何改动即收敛退出（原来
            # improved 恒 False 使循环第一轮就退出，三档输出完全相同）
            if not improved:
                break

        # 收敛后结构化写出未满足的约束（静默失败比失败更危险——终审总评）
        unsatisfied: List[str] = []
        final_dna = ''.join(dna_list)
        residual_motifs = self._find_motifs(final_dna, avoid_motifs)
        if residual_motifs:
            unsatisfied.append(
                f"警告：迭代优化收敛后仍存在需要避免的 motif: {residual_motifs}"
            )
        gc_final = self._calculate_gc_content(final_dna)
        if gc_final < gc_target[0] or gc_final > gc_target[1]:
            unsatisfied.append(
                f"警告：迭代优化收敛后 GC 含量 {gc_final:.1%} 仍超出目标范围 "
                f"{gc_target[0]:.0%}-{gc_target[1]:.0%}"
            )
        if self._has_poly_x(final_dna, 4):
            unsatisfied.append("警告：迭代优化收敛后仍存在 ≥4 连续同聚碱基（poly-X）")
        return final_dna, unsatisfied

    def _five_prime_hairpin_count(
        self,
        dna: str,
        window: int = FIVE_PRIME_WINDOW,
        stem: int = HAIRPIN_STEM
    ) -> int:
        """5' 端简化发夹计数：窗口内长度为 stem 的片段与其后
        出现的反向互补序列的匹配数（0-based，翻译起始区近似结构打分）。"""
        w = dna[:window]
        trans = str.maketrans("ATGC", "TACG")
        count = 0
        for i in range(0, len(w) - stem + 1):
            seg = w[i:i + stem]
            rc = seg.translate(trans)[::-1]
            if rc in w[i + stem:]:
                count += 1
        return count

    def _reduce_five_prime_hairpins(
        self,
        dna_list: List[str],
        aa_seq: str,
        avoid_motifs: List[str]
    ) -> List[str]:
        """尝试在 5' 区域做单点同义替换以降低发夹计数（取降低最多者）。"""
        dna = ''.join(dna_list)
        best_dna = dna
        best_score = self._five_prime_hairpin_count(dna)

        codon_span = min(len(aa_seq), FIVE_PRIME_WINDOW // 3 + 2)
        for idx in range(codon_span):
            aa = aa_seq[idx]
            start = idx * 3
            current = dna[start:start + 3]
            for alt in CODON_TABLE.get(aa, []):
                if alt == current:
                    continue
                candidate = dna[:start] + alt + dna[start + 3:]
                s = self._five_prime_hairpin_count(candidate)
                if s >= best_score:
                    continue
                if any(m in candidate for m in avoid_motifs):
                    continue
                if self._has_poly_x(candidate, 4):
                    continue
                best_dna, best_score = candidate, s

        if best_score < self._five_prime_hairpin_count(dna):
            return list(best_dna)
        return dna_list
    
    def _find_motif_position(self, dna: str, motif: str) -> int:
        """查找motif位置，-1表示未找到"""
        return dna.upper().find(motif.upper())
    
    def _replace_codon_at_motif(
        self,
        dna_list: List[str],
        aa_seq: str,
        pos: int,
        motif: str,
        avoid_motifs: Optional[List[str]] = None,
    ) -> Optional[str]:
        """在 motif 命中处替换同义密码子（按局部窗口判定该处已消除且不新引入其他禁用位点）"""
        start_codon = pos // 3
        end_codon = (pos + len(motif) - 1) // 3
        all_m = [m.upper() for m in (avoid_motifs or [motif])]
        margin = max((len(m) for m in all_m), default=len(motif)) + 3
        orig_str = ''.join(dna_list).upper()
        lo = max(0, start_codon * 3 - margin)
        hi = min(len(orig_str), (end_codon + 1) * 3 + margin)
        orig_local = orig_str[lo:hi]
        target_m = motif.upper()

        for codon_idx in range(start_codon, min(end_codon + 1, len(aa_seq))):
            aa = aa_seq[codon_idx]
            if aa == '*':
                continue
            current_codon = ''.join(dna_list[codon_idx * 3:(codon_idx + 1) * 3])
            alternatives = [c for c in CODON_TABLE[aa] if c != current_codon]

            for alt_codon in sorted(alternatives, key=lambda c: -self.codon_freq.get(c, 0)):
                test_seq = dna_list.copy()
                for i, nt in enumerate(alt_codon):
                    test_seq[codon_idx * 3 + i] = nt
                cand_str = ''.join(test_seq)
                cand_local = cand_str[lo:hi].upper()
                # 该处 target_m 计数严格下降，且未在局部新引入其他需避让的 motif
                if cand_local.count(target_m) >= orig_local.count(target_m):
                    continue
                if any(cand_local.count(m) > orig_local.count(m) for m in all_m if m != target_m):
                    continue
                return cand_str

        return None
    
    def _smooth_gc(
        self,
        dna_list: List[str],
        aa_seq: str,
        gc_target: Tuple[float, float],
        avoid_motifs: List[str] = ()
    ) -> List[str]:
        """GC 平滑：每次选「单位 CAI 损失换取的 GC 调整量」最高的单个
        同义替换，直到进入目标范围或无可行替换。相比一次全量替换，
        该贪心策略把 CAI 损失控制到最小。"""
        max_steps = min(len(aa_seq), 400)
        motifs = [m.upper() for m in avoid_motifs]

        for _ in range(max_steps):
            dna = ''.join(dna_list)
            gc = self._calculate_gc_content(dna)
            if gc_target[0] <= gc <= gc_target[1]:
                break
            need_increase = gc < gc_target[0]

            best = None  # (efficiency, codon_idx, alt)
            for i, aa in enumerate(aa_seq):
                if aa == '*':
                    continue
                start = i * 3
                current = dna[start:start + 3]
                cur_gc = (current.count('G') + current.count('C')) / 3
                cur_w = self._w_value(current, aa)
                for alt in CODON_TABLE.get(aa, []):
                    if alt == current:
                        continue
                    alt_gc = (alt.count('G') + alt.count('C')) / 3
                    if need_increase and alt_gc <= cur_gc:
                        continue
                    if not need_increase and alt_gc >= cur_gc:
                        continue
                    candidate = dna[:start] + alt + dna[start + 3:]
                    if any(m in candidate for m in motifs):
                        continue
                    if self._has_poly_x(candidate, 4):
                        continue
                    alt_w = self._w_value(alt, aa)
                    cai_loss = max(0.0, cur_w - alt_w)
                    gc_gain = abs(alt_gc - cur_gc) / max(1, len(dna) // 3)
                    eff = gc_gain / (cai_loss + 0.02)
                    if best is None or eff > best[0]:
                        best = (eff, i, alt)

            if best is None:
                break
            _, idx, alt = best
            dna_list[idx * 3:idx * 3 + 3] = list(alt)

        return dna_list

    def _w_value(self, codon: str, aa: str) -> float:
        """密码子的相对适应性 w = freq / max_freq(同义密码子)"""
        max_f = max(self.codon_freq.get(c, 0) for c in CODON_TABLE.get(aa, [codon]))
        if max_f <= 0:
            return 0.01
        return self.codon_freq.get(codon, 0.0) / max_f

    def _optimization_score(
        self,
        dna: str,
        cai: float,
        gc: float,
        gc_target: Tuple[float, float],
        final_motifs: List[str],
        cpb: Optional[float] = None,
    ) -> float:
        """综合评分 (0-100)：CAI、GC 达标度、5' 结构、motif 干净度与 CPB 加权。"""
        mid = (gc_target[0] + gc_target[1]) / 2
        half = max(1e-6, (gc_target[1] - gc_target[0]) / 2)
        gc_part = max(0.0, 1.0 - abs(gc - mid) / (half * 1.5))
        hair_part = max(0.0, 1.0 - self._five_prime_hairpin_count(dna) / 8)
        motif_part = 1.0 / (1 + len(final_motifs))
        if cpb is None and self.codon_pair_scores:
            cpb = self.calculate_cpb(dna)
        if cpb is not None:
            cpb_part = min(1.0, max(0.0, 0.5 + 2.0 * cpb))
            return round(
                100 * (0.42 * cai + 0.25 * gc_part + 0.18 * hair_part + 0.10 * motif_part + 0.05 * cpb_part),
                1,
            )
        return round(100 * (0.45 * cai + 0.25 * gc_part + 0.2 * hair_part + 0.1 * motif_part), 1)
    
    def _has_poly_x(self, dna: str, threshold: int) -> bool:
        """检查是否有连续相同碱基"""
        for nt in 'ATGC':
            if nt * threshold in dna:
                return True
        return False

    @staticmethod
    def _longest_homopolymer_run(dna: str) -> int:
        """最长同聚 run 长度（任意碱基）"""
        best = cur = 1
        for a, b in zip(dna, dna[1:]):
            cur = cur + 1 if a == b else 1
            if cur > best:
                best = cur
        return best if dna else 0

    def _break_poly_x(
        self,
        dna_list: List[str],
        aa_seq: str,
        avoid_motifs: Optional[List[str]] = None
    ) -> List[str]:
        """尝试替换覆盖同聚核苷酸区的同义密码子，并保证算法终止。

        进展判据是「最长同聚 run 缩短或消除」而非「count(4-mer) 减少」：
        对长度 ≥8 的 run，3 倍步长的密码子平移会让 count(4-mer) 保持不变
        （窗口滑动），旧判据会在原地卡死、poly 区永远无法被打破。

        终审 A-02：接受候选前检查 avoid_motifs——打断同聚物可能重新引入
        用户要求排除的限制酶位点（实测曾引入 HindIII），此类替换必须拒绝。
        """
        motifs = [m.upper() for m in (avoid_motifs or [])]
        for nt in 'ATGC':
            pattern = nt * 4
            max_replacements = max(1, len(aa_seq) * 2)
            base_run = self._longest_homopolymer_run(''.join(dna_list))

            for _ in range(max_replacements):
                dna = ''.join(dna_list)
                pos = dna.find(pattern)
                if pos < 0:
                    break

                run_end = pos
                while run_end < len(dna) and dna[run_end] == nt:
                    run_end += 1

                first_codon = pos // 3
                last_codon = min(len(aa_seq) - 1, (run_end - 1) // 3)
                changed = False

                for codon_idx in range(first_codon, last_codon + 1):
                    aa = aa_seq[codon_idx]
                    start = codon_idx * 3
                    current = ''.join(dna_list[start:start + 3])
                    alternatives = sorted(
                        (c for c in CODON_TABLE[aa] if c != current),
                        key=lambda c: self.codon_freq.get(c, 0),
                        reverse=True,
                    )
                    for alternative in alternatives:
                        candidate = dna[:start] + alternative + dna[start + 3:]
                        # 接受条件：不引入需避让的 motif（终审 A-02），
                        # 且 poly 总数下降或最长 run 缩短
                        if any(m in candidate for m in motifs):
                            continue
                        if (candidate.count(pattern) < dna.count(pattern)
                                or self._longest_homopolymer_run(candidate)
                                < self._longest_homopolymer_run(dna)):
                            # 只替换同义密码子，保持翻译产物
                            dna_list[start:start + 3] = list(alternative)
                            changed = True
                            break
                    if changed:
                        break

                if not changed:
                    break

        return dna_list
    
    # CAI 里 w 值的下限：频率表把某密码子记为 0.0 时 w=0 会让 log(0) 崩溃
    # （数学上 CAI 对 0 频率密码子无定义，惯例是夹到一个小正数；
    #  常量定义在模块顶部 _CAI_W_FLOOR）
    def _calculate_cai(self, dna_seq: str, aa_seq: str) -> float:
        """
        计算CAI (Codon Adaptation Index)

        CAI = (Π(w_i))^(1/L)
        其中 w_i 是每个密码子的相对适应性，L是密码子数量
        """
        if not dna_seq or not aa_seq:
            return 0.0

        # 计算每个氨基酸的最优密码子频率
        max_freq = {}
        for aa, codons in CODON_TABLE.items():
            if aa != '*':
                max_freq[aa] = max(self.codon_freq.get(c, 0) for c in codons)

        # 计算每个密码子的w值（终止符 * 不计入编码密码子 CAI，遵循 Sharp & Li 1987 标准）
        w_values = []
        for i, aa in enumerate(aa_seq):
            if aa == '*':
                continue
            codon = dna_seq[i*3:(i+1)*3]
            freq = self.codon_freq.get(codon, 0.01)
            max_f = max_freq.get(aa, 1)
            w = freq / max_f if max_f > 0 else 0.01
            w_values.append(max(w, _CAI_W_FLOOR))

        if not w_values:
            return 1.0

        # 计算几何平均
        log_sum = sum(math.log(w) for w in w_values)
        cai = math.exp(log_sum / len(w_values))

        return cai

    def _calculate_gc_content(self, dna_seq: str) -> float:
        """计算GC含量（0-1 比例，收敛到 core.seq_utils）"""
        return gc_fraction(dna_seq)
    
    def _calculate_gc_distribution(self, dna_seq: str, window: int = 50) -> List[float]:
        """计算GC分布（滑动窗口）"""
        if len(dna_seq) < window:
            return [self._calculate_gc_content(dna_seq)]
        
        distribution = []
        for i in range(0, len(dna_seq) - window + 1, window // 2):
            segment = dna_seq[i:i+window]
            distribution.append(self._calculate_gc_content(segment))
        
        return distribution
    
    def _find_motifs(self, dna: str, motifs: List[str]) -> List[str]:
        """查找序列中的目标motif"""
        found = []
        for motif in motifs:
            if motif.upper() in dna.upper():
                found.append(motif)
        return found


def translate_dna(dna_sequence: str) -> str:
    """将DNA序列翻译为氨基酸序列（收敛到 core.seq_utils.translate 唯一实现）"""
    return translate(dna_sequence, stop_at_stop=False)


def reverse_translate(aa_sequence: str, species: str = "ecoli") -> str:
    """将氨基酸序列反向翻译为DNA序列（物种最优密码子，不做额外优化）。"""
    optimizer = CodonOptimizer(species)
    return optimizer.back_translate(aa_sequence)
