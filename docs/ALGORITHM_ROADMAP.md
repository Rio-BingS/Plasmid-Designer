# 密码子优化与合成 oligo 算法路线图

> **状态（截至 v2.9.0）**：「已实现」项均在主流程生效；「暂缓项」为数据/依赖门槛
> 较高的可选增强——**短期无实施计划，按需启动**。启动任何一项前请先阅读
> 对应的「门槛与建议方案」。

## 已实现（主流程）

| 策略 | 位置 | 依据 |
|---|---|---|
| translational ramp：5' 前 20 密码子使用中等频率密码子 | `core/codon_optimizer.py` | Verma 2019 (Nat Commun)；Tuller 2013 (Mol Syst Biol) |
| 5' 端 mRNA 发夹削减（60nt 窗口发夹计数 + 同义替换削弱） | `core/codon_optimizer.py` | Mauro 2014 (PMCID: PMC4253638) |
| 隐蔽调控 motif 审查：polyA 信号 AATAAA/ATTAAA、TATA box、细菌 SD 序列 AGGAGG、poly-T（按宿主分类） | `core/codon_optimizer.py`（CENSOR_MOTIFS） | GenScript / Synbio Technologies 设计指南 |
| GC 效率平滑（单位 CAI 损失换取 GC 调整量，单点贪心） | `core/codon_optimizer.py` | — |
| 变窗多参数精修（滑窗枚举同义变体，窗口 CAI + GC 贴近度择优，跳过 5' 区） | `core/codon_optimizer.py`（_sliding_window_refinement） | GeneOptimizer，Raab 2010 (PMCID: PMC2955205) |
| 合成 oligo 错位交替排列（无完全互补对、片数恒偶） | `core/primer_designer.py` | — |
| DNAWorks 式 Tm 均一化分片（v2.8.0 起均一化的是相邻片**重叠双链**的 Tm，边界位置与重叠长度 18-25nt 共同作为自由变量；1.2 kb 基因实测极差中位数 1.8-2.6°C，代价是多 2-4 条 oligo） | `core/primer_designer.py`（_tm_homogenize_boundaries） | Hoover & Lubkowski 2002 (NAR, e43) |
| 交叉杂交主动规避（预建 O(L) 正反互补 12-mer 位置索引，在保持重叠双链 Tm 极差 ≤5°C 前提下通过边界移位与偶数片递增主动避开非重叠片 3' 碰撞，串联重复兜底告警） | `core/primer_designer.py`（`_build_kmer_cross_index` / `_tm_homogenize_boundaries`） | Thachuk & Condon 2007 (BIBE) |
| 四物种密码子频率表升级至 FDA CoCoPUTs（HIVE-CUTs `Refseq_species.tsv` 基因组基准）与 NCBI RefSeq 高表达核糖体/核心翻译参考集双模式（`codon_profile: genomic / high_expression`，最大余数法归一化，脚本 `scripts/fetch_cocoputs_tables.py`、`scripts/fetch_refseq_high_expr_and_trna.py`） | `data/codon_tables/**/*.yaml`、`app/cache.py` | Alexaki 2019 (J Mol Biol)；Sharp & Li 1987 (NAR) |
| 宿主 tRNA 适应度 tAI 与局部翻译速度协调 Codon Harmonization（NCBI RefSeq / GtRNAdb `tRNAscan-SE` 核/染色体反密码子拷贝数 + dos Reis 摆动矩阵 + D'Hondt 同工 tRNA 配额轮换与滑窗速度平滑，支持野生型源 CDS 跨宿主局部速度拟合，输出 `tai` 与 `harmony_index`） | `core/trna_adaptiveness.py`、`data/trna_tables/*.yaml`、`core/codon_optimizer.py`（`CODON_OPT_ALGO="v2.7"`） | dos Reis 2004 (NAR)；Angov 2008 (PLoS ONE)；Cannarozzi 2010 (Cell) |
| mRNA 折叠最小自由能评估 MFE（终评单次调用：已装可选 `ViennaRNA` 时输出 5' TIR 与全序列 37°C Zuker MFE 并受 `MAX_MFE_NT` 保护；默认 MIT 环境采用纯 Python Turner 2004 最近邻动态规划计算 5' 60nt 起始区 `mfe_5prime`） | `core/rna_fold.py`、`core/codon_optimizer.py` | Mathews & Turner 2004 (PNAS)；Kudla 2009 (Science) |
| 密码子对偏好 CPB / CPS（同源 FDA CoCoPUTs `Refseq_Bicod.tsv` 四物种 61×61 有义双密码子对数比评分，滑窗精修主动规避强负向抑制对并在结果中输出 `cpb`，脚本 `scripts/fetch_cocoputs_bicod.py`） | `core/codon_pairs.py`、`data/codon_pairs/*.yaml`、`app/cache.py` | Coleman 2008 (Science)；Alexaki 2019 |
| 综合评分 score (0-100)：CAI + GC + 5' 结构 + motif + CPB | `core/codon_optimizer.py`（_optimization_score） | — |
| 排除限制酶位点（密码子优化 avoid_motifs 避让，缓存键纳入） | `app/design_service.py` | — |
| 引物 Tm 最近邻法（SantaLucia DNA_NN4 + 盐校正，v2.8.0 收敛为单一实现） | `core/primer_designer.py`（Bio.SeqUtils.MeltingTemp.Tm_NN） | SantaLucia 1998 (PNAS) |
| 限制酶参数统一取自 Bio.Restriction（REBASE），v2.8.0 起为唯一来源 | `core/enzyme_sites.py` | REBASE |
| Golden Gate overhang 连接保真度筛查（v2.8.0） | `core/primer_designer.py`（screen_gg_overhang_pair） | Potapov 2018 (ACS Synth Biol) |

## 暂缓项（短期不做，按需启动）

### 1. CodonTransformer / 深度学习优化后端

- **价值**：164 物种训练的 BigBird transformer，生成「自然样」密码子分布，
  多项基准表现 SOTA（Fallahpour 2025，PMCID: PMC11968976）
- **门槛**：torch 级重依赖，与本项目轻量部署路线（1 核 2G VPS、依赖全部为预编译 wheel）冲突
- **建议方案**：作为可选依赖接入（`pip install codontransformer`），提供
  species→model 的后端接口，未安装时自动降级到现有 v2 确定性算法；
  也可参考同类产品把模型封装为独立微服务
- **核查（2026-10）**：包仍为 Apache-2.0，最新版 1.6.7（2025-04 发布，此后无新版）；
  模型 89.6M 参数 F32（权重约 360MB），依赖链含 torch / transformers /
  pytorch_lightning / scikit-learn。1 核 2G VPS 上与后端同机常驻不可行；
  上游 pyproject 已带 onnxruntime，真要落地应走 ONNX 导出 + 独立微服务

### 2. ~~Codon harmonization / harmony index（局部翻译速度协调）~~ ✅ 已实现（2026-12-10）

- **落地实现**：新增 `scripts/fetch_refseq_high_expr_and_trna.py`，从 NCBI RefSeq / GtRNAdb `tRNAscan-SE` 提取四物种核/染色体功能性 tRNA 反密码子基因拷贝数（区分原核 `tRNA-Ile(CAT)` lysidine 修饰与 `tRNA-Met(CAT)`），生成 `data/trna_tables/{Human,CHO,Yeast,Ecoli_K12}.yaml`；在 `core/trna_adaptiveness.py` 实现 dos Reis (2004) `tAI` 计算、确定性 D'Hondt 同工 tRNA 配额分配、局部翻译速度滑窗精修及可选野生型源 CDS 跨宿主局部速度拟合（`codon_strategy: "max_cai" | "harmonize"`，输出 `tai` 与 `harmony_index`）。

### 3. ~~完整 mRNA 折叠评估（MFE）~~ ✅ 已实现（2026-12-10）

- **落地实现**：新增 `core/rna_fold.py`，仅在优化终评阶段调用一次（不进入迭代或滑窗热路径）。自托管环境自行安装可选依赖 `viennarna`（不写入 `requirements.txt` 与生产镜像，保持本仓纯 MIT 合规）时自动启用 `viennarna` 后端，输出 5' 翻译起始区（60 nt）与全序列（`≤ MAX_MFE_NT`，默认 3000 nt）37°C MFE；默认未安装环境下走纯 Python MIT `turner_5p` 后端，基于 Turner 2004 最近邻堆叠与环自由能动态规划评估 5' 起始区 `mfe_5prime` 并对强发夹（`≤ -15.0 kcal/mol`）给出核糖体装载风险告警。

### 4. ~~密码子对偏好（CPB）/ 密码子上下文（CC）~~ ✅ 已实现（2026-12-07）

- **落地实现**：新增可复现脚本 `scripts/fetch_cocoputs_bicod.py`，基于同源 FDA HIVE-CUTs / CoCoPUTs `Refseq_Bicod.tsv`（`objId=537`，`plen=6`，`Organelle=genomic`）按 Coleman et al. 2008 (*Science*) 公式计算四物种 61×61=3,721 对有义双密码子对数比 `CPS` 表（`data/codon_pairs/{Human,CHO,Yeast,Ecoli_K12}.yaml`）；在 `core/codon_pairs.py` 进程内惰性缓存 `O(1)` 查表，并接入 `CodonOptimizer` 滑窗精修 `_window_score`、综合评分与 `DesignResult.cpb`（`CODON_OPT_ALGO="v2.6"`）。

### 5. ~~合成 oligo 交叉杂交完全规避~~ ✅ 已实现（2026-12-06）

- **落地实现**：在 `core/primer_designer.py` 预建 O(L) 12-mer 正反互补位置索引（`_build_kmer_cross_index`），在 `_tm_homogenize_boundaries` 接缝评分与 `design_synthesis_oligos` 的 `+2` 片递增循环中优先选择「重叠双链 Tm 极差 ≤5°C 且零 3' 12-mer 交叉杂交」的分片；仅在整段串联重复无法消解时保留告警兜底。

### 6. ~~密码子使用数据源更新及高表达子集双模式~~ ✅ 已实现（2026-12-06 / 2026-12-10）

- **落地实现**：`scripts/fetch_cocoputs_tables.py` 基于 FDA CoCoPUTs `Refseq_species.tsv`（`objId=537`）校准四物种全基因组基准表 `data/codon_tables/{Human,CHO,Yeast,Ecoli_K12}.yaml`；`scripts/fetch_refseq_high_expr_and_trna.py` 进一步从同基因组 NCBI RefSeq `cds_from_genomic` 提取 Sharp & Li (1987) 核糖体蛋白与核心翻译延伸/糖酵解高表达参考基因集（每基因座单条代表核 CDS），生成 `data/codon_tables/high_expression/{Human,CHO,Yeast,Ecoli_K12}.yaml`，通过 `codon_profile: "genomic" | "high_expression"` 提供全基因组与高表达双模式切换（`CODON_OPT_ALGO="v2.7"`）。

## 优先级评估（2026-10）

评估口径：部署目标为 1 核 2G VPS（见 `docs/KNOWN_ISSUES.md`「部署备忘」，瓶颈是 CPU），
依赖要求为预编译 wheel + 许可可与本仓 MIT 共存。工作量 S ≈ 1 天内，M ≈ 2-4 天，
L ≈ 1 周以上。

| # | 项 | 用户价值 | 工作量（触达） | 依赖 / 许可 | 运行时风险 | 测试策略 |
|---|---|---|---|---|---|---|
| 5 | oligo 交叉杂交主动规避 | 高：直接影响全基因合成组装成功率，当前只给告警、用户无法自行消解 | **S-M**：`core/primer_designer.py`（`_tm_homogenize_boundaries` + `cross_hybridization_count`）、`app/design_service.py` 告警文案、`tests/test_primer_designer.py` | 无新依赖 | 中：v2.8.0 的坐标下降已同时搜索边界与重叠长度，再内嵌交叉杂交评分会进一步放大搜索开销，需对 12mer 建索引并缓存，必要时设迭代上限 | 构造已知冲突序列断言计数降为 0；保留现有重叠 Tm 极差 ≤5°C 与「片数恒偶、无完全互补对」回归断言 |
| 6 | 密码子使用数据源更新 | 高：CAI/评分的输入质量，影响全部优化结果；Kazusa 数据停在 2007 | **S**：`data/codon_tables/*.yaml`、`tests/test_codon_tables_data.py`、导出脚本 | 仅数据（CoCoPUTs / HIVE-CUTs 公开下载）；需在 `data_provenance` 注明来源与抓取日期 | 低：纯数据替换，无运行时开销 | 频率和归一化校验（每个氨基酸家族和为 1）、与现表的差异报告、本机真实回归（仓库外，2026-11-21 政策）固定序列 CAI 基线更新 |
| 3 | 完整 mRNA 折叠（MFE） | 中-高：把 5' 发夹计数近似升级为全序列能量，报告可信度明显提升 | **M**：新增 `core/rna_fold.py` 可选封装、`core/codon_optimizer.py::_optimization_score`、报告/导出层 | ViennaRNA（自定义许可，禁收费再分发）→ 只能可选安装，不进 `requirements.txt` | 中：O(n³) 时间 / O(n²) 内存，1-2 kb 量级在单核上约亚秒到数秒、内存十 MB 级可接受；必须只在终评调用一次，禁止进迭代热路径，并对超长序列设长度上限 | 未安装 ViennaRNA 时走降级分支的用例（CI 默认环境）；安装后对已知序列断言 MFE 落在参考区间 |
| 4 | 密码子对偏好 CPB / 上下文 CC | 中：独立于 CAI 的评分维度，但对普通用户是「分数多一项」，不改变主序列质量感知 | **M**：新增 `data/codon_pairs/<species>.yaml`（3721 对/物种）、`core/codon_optimizer.py`（`_window_score` / `_optimization_score`）、新测试 | 仅数据（CoCoPUTs 提供 codon pair 表） | 中：滑窗精修已是 CPU 热点，窗口评分再加一项需保持 O(1) 查表，评分权重重标定会牵动既有基线 | 人工构造高/低 CPS 序列断言排序正确；综合 score 权重变更需同步刷新回归基线 |
| 2 | Codon harmonization / harmony index | 中：对难表达蛋白（共翻译折叠敏感）有价值，但收益需湿实验才能验证，离线无法证伪 | **L**：`data/codon_tables` schema 扩列 + tRNA GCN 导入、`core/codon_optimizer.py` 优化目标重写（`_initial_optimization` / `_iterative_optimization` / 评分） | GtRNAdb（Release 22, 2024-09）tRNA 基因拷贝数，免费可下载 | 中-高：目标函数从「最大 CAI」改为「曲线拟合」，会推翻现有全部分数基线与缓存键语义 | 先做零数据近似（滑窗 CAI 平滑）并以「局部速度曲线方差下降」为可测指标；全量回归 + 缓存失效验证 |
| 1 | CodonTransformer / 深度学习后端 | 中：论文基准 SOTA，但评估为 in silico，且用户拿到的是「黑盒序列」，与本项目可解释评分路线冲突 | **L**：新增后端适配层 + 降级逻辑；若走微服务还需部署/运维 | torch + transformers（Apache-2.0，许可无碍），模型 89.6M 参数约 360MB | **高**：1 核 2G VPS 无法与后端同机常驻；即使 ONNX 单条推理也占满单核数秒，批量任务串行会直接拖垮现有排队 | 只能对适配层做 mock 单测 + 「未安装自动降级」用例；模型本身无法在 CI 内跑 |

### 推荐顺序

1. **#5 交叉杂交主动规避（S-M）**——唯一「纯本地实现、无依赖、直接提升产出可用性」的项，
   把现有告警变成用户不必自己处理的结果。
2. **#6 数据源更新（S）**——成本最低、收益面最广；Kazusa 停更在 2007 是已证实的事实，
   换 CoCoPUTs 能同时为 #4 准备好同源数据。
3. **#3 MFE（M）**——技术上最成熟，受限只在许可，按可选依赖做即可；放在 #6 之后
   以免评分基线连续变动两次。
4. **#4 CPB/CC（M）**——数据随 #6 一并取得后再做，边际成本最低，但属锦上添花。
5. **#2 harmonization（L）**——先只做零数据近似版本验证方向，确认有效再引入 tRNA 数据。
6. **#1 深度学习后端（L）**——与当前部署目标硬冲突，继续挂起；若确有需求，
   走独立 GPU/大内存微服务，而非塞进本服务依赖。

## 参考资料

- GenSmart™ 专利：WO2020024917A1（多目标遗传算法：harmony index + CAI + mRNA 稳定性）
- OptimumGene™：PSO 粒子群（GenScript）
- GeneOptimizer：Raab 2010, Bioinformatics（PMCID: PMC2955205）——滑窗多参数
- DNAWorks：Hoover & Lubkowski 2002, NAR 30:e43——Tm 均一性评分；GitHub: davidhoover/DNAWorks
- DNA Chisel：Edinburgh Genome Foundry, Bioinformatics 2020——spec 组合优化框架（MIT）
- Thachuk & Condon 2007, IEEE BIBE——oligo 设计 DP 形式化
- CodonTransformer：Fallahpour 2025（PMCID: PMC11968976）；GitHub: adibvafa/CodonTransformer
- 对比综述：J Microbiol Biotechnol 2025（PMCID: PMC12010093）——10 工具多准则对比
- Mauro 2014（PMCID: PMC4253638）——治疗性基因密码子优化的批判性分析
- Verma 2019（Nat Commun）——translational ramp
- Twist 白皮书——LLM harmonization 基准；ATUM GeneGPS——实验数据驱动 ML

---

## Sanger 判读链路（goal_sanger_full_fix_v2，2026-11-07 收口）

> 与密码子优化无关，随 Sanger 全量修复一并落地的算法项状态标记；
> 细节见 docs/audit/PROGRESS.md 与 docs/SANGER_CALIBRATION.md。

### 已实现（主流程生效）

| 项 | 位置 | 说明 |
|---|---|---|
| 双峰自适应背景模型 + 证据形态学分级 | `core/sanger/mixed_model.py` | 局部中位+MAD 阈值；FPR=0 硬约束下参数经网格拟合确认为最优（并列） |
| 可信区信号驱动逐窗判定 | `core/sanger/zone_signal.py` | Q/峰宽/次级占比/信噪四指标，700 硬顶废除 |
| 校准 P(真实) logistic 锚点+权重 | `core/sanger/scoring.py` + `params/variant_score.json` | hard tier（含位置特征）先分层、层内 logistic 修正；真值行 AUC 1.0 |
| 局部噪声 SNR | `core/sanger/noise.py` | 逐峰本底，None=不确定不按响亮 |
| ORF 校正护栏 | `core/sanger/orf_guard.py` | ±3bp 约束 |
| split-read 端部剪切段二次定位 | `core/sanger/split_read.py` | 复用 local 比对；先测量（6 组合错位率 0.0）后按结论不改比对打分 |
| 通用伪迹检测（压缩/dye blob/短滑移） | `core/sanger/artifacts.py` | 只作证据特征与 info，不进判定分支 |
| 重叠区分歧 IUPAC 共识 | `core/sanger/overlap.py` | 近平局分歧不静默取边 |
| 证据包 SVG 渲染 | `core/sanger/evidence_pack.py` | 逐位点四通道快照 |

### 已实现（scope v3，goal v3 W0–W16，2026-11-10 收口）

| 项 | 位置 | 说明 |
|---|---|---|
| 三态范围模型与来源推断 | `core/sanger/scope.py` | declared/measured；来源优先级 user>design_insert>cds_target>filename_match>primer_window>measured（infer_scope） |
| 范围记忆（参考指纹→上次声明范围） | `app/sequencing_store.py` + `sequencing_scope_memory` 表 | 增量迁移 a1b2c3d4e5f6；带出时 reason=沿用上次范围 |
| 缺口三分类归因 | `core/sanger/coverage.py` + `primer_check.py` | beyond_primer/read_shortfall/unknown；Excel 列/前端色带/复核队列共用 |
| 判定内核纯函数化 + 三出口同源 | `core/sanger/verdict.py` | build_verdict 换范围重算不重比对；pass⇒blocking 空；STATUS_SYMBOLS/EXCEL_WORDS 单一真相源 |
| 引物逐 read 映射与 E 带 | `core/sanger/primer_check.py` | 信息表引物列→逐 read；理论覆盖 expected_ranges |
| 低 AF 混合软带 | `core/sanger/verdict.py`（minor_af_site） | ratio_floor 0.30→0.20；AF 0.12–0.20 落 pending（宁可复核不可漏） |
| 目的基因模式不裁参考 | `core/sanger/pipeline.py`（cds_mode） | 全质粒比对+scope=CDS±接合区；junctions 入需测范围；变体双坐标（c./p.） |
| 复核队列与一键确认 | `core/sanger/review.py` + 端点 | 确证差异/范围内缺口/未决位点三类；artifact/mutation 留痕 by/at；headline「人工确认 N 处」 |
| 范围可视化 | 前端 MatchMap/Panel/BatchView | 三层色带（需测/预期/已验证）+缺口着色+范围条重算；批量页需复核汇总 |
| 真实 AB1 子集基准 | 本机专用测试（随数据放 gitignored 的 `tests/data/real_ab1/`，pytest 自动收集；母本在仓库外 `plasmid-designer V/real_ab1_subset_master/`） | 3 处真实确证变异敏感度锁定（位点见本机基准） |

### 暂缓项（按需启动）

0. **p_real 数值校准**：W15 起对外展示为 高/中/低 三档（数值不当概率
   使用）；待真实数据校准集建立后再评估连续值展示（见 3）。
1. **p_real 作为唯一裁决线**：基准集实测 p_real 分布双峰、判别力在分档
   不在连续阈值（SANGER_CALIBRATION §2），位置级上下文（分歧/互检）按
   设计覆盖证据分——单阈值化无增益，维持 hard tier + 层内修正结构。
2. **比对打分质量感知**（审计 A 2.3）：T19 先测量结论为「已评估无需改动」
   （错位率 0.0）；待真实数据积累后再评估 mismatch 打分随 Q 调制。
3. **带设计参考的真实数据基准扩充**：现 3 个真实 AB1 无设计参考，位点级
   真值不可用（KNOWN_ISSUES #6 阈值标定口径）；取得后重跑
   scripts/fit_variant_score.py --benchmark 与 fit_mixed_params.py 复核。
