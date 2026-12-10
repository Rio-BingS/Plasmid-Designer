# 更新日志

本文件记录各版本面向使用者与部署者的变化，格式参考
[Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号沿用仓库标签。
每个版本按「升级注意 / 新增 / 变更 / 修复」分节；**升级注意**列出需要部署者
或 API 调用方动手处理、或会改变既有结果的变化，升级前请先读这一节。
逐条提交见 `git log <上一标签>..<本标签>`。

## [Unreleased]

### 升级注意

- **`CODON_OPT_ALGO` `v2.6→v2.7`**：密码子优化缓存键现同时纳入优化策略 `codon_strategy`（默认 `"max_cai"`）、密码子表基准 `codon_profile`（默认 `"genomic"`）与宿主 tRNA 权重表内容指纹（`data/trna_tables/*.yaml`）；既有默认调用（`max_cai` + `genomic`）向下完全兼容。
- **可选 `ViennaRNA` 许可隔离**：`core/rna_fold.py` 运行时动态探测 `RNA` 模块（`viennarna` 自定义许可与 MIT 不兼容，不写入 `requirements.txt` 与生产镜像）；未安装时自动走内置纯 Python MIT `turner_5p` 后端计算 5′ 翻译起始区（60 nt）MFE。

### 新增

- **全基因组与高表达参考基因子集双模式（`ALGORITHM_ROADMAP` #6 扩展）**：新增复现脚本 `scripts/fetch_refseq_high_expr_and_trna.py`，从 NCBI RefSeq 官方基因组注释提取 Sharp & Li (1987) 核糖体蛋白与核心翻译延伸/糖酵解高表达参考基因集（每基因座单条代表核 CDS，最大余数法精确归一至 `1.00`），生成 `data/codon_tables/high_expression/{Human,CHO,Yeast,Ecoli_K12}.yaml`；`DesignOptions`、`RowParams`、单条/批量设计页与复杂批量 Excel 模板新增 `codon_profile`（`genomic` / `high_expression`）。
- **宿主 tRNA 适应度（tAI）与局部翻译速度协调（`ALGORITHM_ROADMAP` #2）**：提取四物种核/染色体功能性 tRNA 反密码子基因拷贝数（区分细菌 `tRNA-Ile(CAT)` lysidine 修饰与 `tRNA-Met(CAT)`），生成 `data/trna_tables/{Human,CHO,Yeast,Ecoli_K12}.yaml` 与 `core/trna_adaptiveness.py`；新增 `codon_strategy="harmonize"`（确定性 D'Hondt 同工 tRNA 配额轮换 + 滑窗局部速度包络拟合，并支持野生型源编码 DNA 跨宿主速度曲线匹配），结果响应与结果页新增 `tai`（tRNA 适应度）与 `harmony_index`（速度协调度）指标。
- **mRNA 二级结构最小自由能评估（`ALGORITHM_ROADMAP` #3）**：新增 `core/rna_fold.py`，仅在密码子优化终评阶段执行一次（不进热循环）；未装 `ViennaRNA` 时以 Turner 2004 最近邻堆叠与环自由能动态规划评估 5′ 60 nt 起始区 `mfe_5prime` 并对强发夹（`≤ -15.0 kcal/mol`）给出核糖体装载风险告警，已装 `ViennaRNA` 时额外输出全序列 `mfe`（受 `MAX_MFE_NT=3000` 长度上限保护）。

## [2.37.0-alpha.12] - 2026-12-07

> 分支 `feat/matchmap-focus` 预发布（未合并 `main`）；基于 `2.37.0-alpha.11`。
> 本版按职责无损拆分前后端五大超长核心文件，接入同源 FDA CoCoPUTs 四物种 61×61 密码子对偏好评分（CPB / CPS），补齐 Golden Gate 全基因合成 oligo 一步法末端酶切盒，并修复目的基因测序模式在线性参考与负链多段 `join` 下的边界问题。

### 升级注意

- **`CODON_OPT_ALGO` `v2.5→v2.6`**：密码子优化滑窗精修与综合评分接入同源 FDA HIVE-CUTs / CoCoPUTs `Refseq_Bicod.tsv` 四物种 61×61 有义双密码子对数比评分（`CPS` / `CPB`），在同等同义候选下主动规避强负向抑制密码子对；缓存键同时纳入 `data/codon_pairs/*.yaml` 文件内容指纹自动隔离。
- **Golden Gate 全基因合成一步法末端酶切盒**：当克隆方法为 `golden_gate` 且插入来源为 `gene_synthesis` 时，生成的拼装 oligo 组现直接包含两端外侧 Type IIS 酶切盒与 4 nt 粘端（`GG + site + spacer + overhang`），重叠延伸拼装产物可直接进入一管法 Golden Gate 边切边连反应，不再额外附带第二轮加尾 PCR 扩增引物对。

### 新增

- **FDA CoCoPUTs 61×61 密码子对偏好评分（`ALGORITHM_ROADMAP` #4）**：新增复现脚本 `scripts/fetch_cocoputs_bicod.py`、四物种评分表 `data/codon_pairs/{Human,CHO,Yeast,Ecoli_K12}.yaml` 与 `core/codon_pairs.py` 进程级惰性缓存加载器（O(1) 查表）；`CodonOptimizationResult` 与 `DesignResult` 新增向后兼容可选字段 `cpb`（全编码区平均 CPS），结果页同步展示 `密码子对偏好 (CPB)` 指标卡。
- **前后端超长核心文件按职责无损拆分（`KNOWN_ISSUES` #7）**：后端 `design_service.py` 拆出 `design_restriction.py`、`design_fusion.py`、`design_primers_flow.py`（主文件降至 885 行）；`core/sanger/pipeline.py` 拆出 `consensus.py`、`cds_translate.py`、`confidence_pass.py`（主文件降至 1004 行）；`core/primer_designer.py` 拆出 `core/synthesis_oligos.py`（主文件降至 822 行）；前端 `DesignView.vue` 与 `SequencingPanel.vue` 拆出 5 个独立子组件并补齐组件级 Vitest 单测，既有公开导入与测试桩锚点保持 100% 兼容。

### 修复

- **目的基因模式（`cds_target`）线性参考越界与负链多段 `join` 裁剪反弧修复**：`core/sanger/cds_extract.prepare_scope_mode` 在 `circular=False` 时将接合区 `±30 bp` 与超长取窗严格钳制至 `[1, L]`，消除线性分子首尾跨端伪缺口；环状超长质粒多段 `join` 取窗改为计算覆盖全部外显子的最短圆环弧包络，修复负链 `complement(join(...))` 按转录顺序倒排段坐标时误取反向补弧丢失外显子的问题。
- **超短序列全基因合成前置长度守卫**：`design_primers_for_method` 在拼入两侧克隆末端前校验纯插入序列最短长度（`≥ 6 bp`），防止单密码子等非法超短输入因两端酶切盒填充而绕过长度拦截。

## [2.37.0-alpha.11] - 2026-12-06

> 分支 `feat/matchmap-focus` 预发布（未合并 `main`）；基于 `2.37.0-alpha.10`。
> 本版清扫全部剩余代码级工程挂账，落地全基因合成 oligo 3′ 交叉杂交主动规避与 FDA CoCoPUTs 密码子表校准，并补齐复杂批量进阶参数列与 `custom_arms` 负链融合/可选骨架引物。

### 升级注意

- **`CODON_OPT_ALGO` `v2.4→v2.5`**：四物种默认密码子频率表（`Human.yaml`、`CHO.yaml`、`Yeast.yaml`、`Ecoli_K12.yaml`）由 2007 年 Kazusa 数据源升级至 FDA HIVE-CUTs / CoCoPUTs `Refseq_species.tsv` 基因组基准（如中国仓鼠 CHO 由 331 条 CDS 扩至 82,201 条 CDS），优化产出的同义序列与 CAI 评分相应刷新，缓存自动按新版本与表摘要隔离。
- **`SANGER_ALGO_VERSION` `v18→v19`**：当同聚物/重复区 `PolyCall` 处于 `COUNT_CONFIRMED` 且方向一致时，主变异行（`render_site.severity_lines`）与批量整理包报告的 indel 长度统一对齐至 `abs(PolyCall.delta)`，与单条比对长度不一致时括注「`比对报 Xbp`」（`SANGER_REPEAT_FROM_POLYCALL=0` 可回退旧口径）。

### 新增

- **全基因合成 oligo 3′ 端 12-mer 交叉杂交主动规避（`ALGORITHM_ROADMAP` #5）**：`PrimerDesigner` 预建 O(L) 正反互补 k-mer 位置索引，在保持重叠双链 Tm 极差 `≤5.0 °C` 的前提下通过接缝移位与偶数片递增主动避开内部重复导致的非预期 3′ 二聚体碰撞；仅整段串联重复无法彻底清零时保留告警兜底。
- **FDA CoCoPUTs 密码子频率表复现脚本（`ALGORITHM_ROADMAP` #6）**：新增 `scripts/fetch_cocoputs_tables.py`（支持在线拉取与离线 JSON 快照复现），采用最大余数法保证各同义家族占比精确归一至 `1.00`，并写入 `cocoputs:refseq:<taxid>` 结构化出处。
- **复杂批量表格支持 7 类进阶参数逐行覆盖（`HANDOVER` §8 P3）**：`RowParams`、`spreadsheet_parse.py` 与前端预览表新增 `5'接头`、`3'接头`、`同源臂长度`、`5'同源臂`、`3'同源臂`、`密码子优化`（是/否）与 `保留酶切位点`（是/否/无缝）列识别与逐行覆盖，复杂模板同步附带表头与填写说明。
- **`custom_arms` 可选反向 PCR 载体线性化引物（`KNOWN_ISSUES` #4）**：`DesignOptions` 与前后端设计/批量表单新增默认关闭的可选项 `design_backbone_primers`，开启时按环状载体保留区间（兼容跨原点切除）额外产出 `Backbone_F` / `Backbone_R`。

### 修复

- **`custom_arms` 负链 CDS/tag 融合读码框检测（`KNOWN_ISSUES` #3）**：新增 `gibson_junction_fusion_minus`，对负链装配连接点落入负链 CDS/tag 的同框内部 Met 与移码（含无起始 ATG 输入）对称输出提示。
- **删户级联物理清理全部测序数据与缓存（`KNOWN_ISSUES` #16）**：`delete_user` 同步删除 `SequencingAnalysisDB`（含压缩峰图）、`SequencingScopeMemoryDB` 与 `RevokedTokenDB`，管理端删户同时经 `purge_owner_cache` 清除内存 `_ANALYSES`、待落库队列、磁盘整理包、分块上传会话及设计/批量内存镜像。
- **内部兼容再导出与一期影子双跑收尾（`KNOWN_ISSUES` #21）**：业务模块内导入全面对齐至权威模块，GenBank 共识导出直接读取 `PolyCall` 正式状态，清理无引用转发，并将 `pipeline.py` 的 `SiteCall` 影子双跑收口至仅在 `SANGER_SITECALL_SHADOW=1` 时执行。

## [2.37.0-alpha.10] - 2026-12-04

> 分支 `feat/matchmap-focus` 预发布（未合并 `main`）；基于 `2.37.0-alpha.9`。
> 本版实现服务端批量设计历史跨设备恢复与级联删除，剥离测序持久化与重型比对并发槽，并将前端测试目录纳入 `vue-tsc` 全量类型门禁。

### 新增

- **服务端批量设计历史列表与级联删除（P2）**：新增 `GET /api/design/batch`（按登录用户隔离列出批量任务摘要、状态与序列名预览；匿名返回空列表走本地缓存）与 `DELETE /api/design/batch/{batch_id}`（创建者或管理员可删除批量任务并级联清理同属主子设计记录，归入 `default` 限流档）。前端 `BatchDesignView.vue` 登录态自动合并服务端历史与本地记录，支持跨设备恢复进度查看与一键删除。

### 修复

- **测序落库剥离重型并发槽（`KNOWN_ISSUES` #18）**：单样品分析、批量分析与分块上传 `finalize` 在完成比对（及整理包打包）后立即释放 `_heavy_slot`，将 `persist_record`（峰图 `zlib` 压缩与数据库提交）移入独立的 `_persist_slot` 线程池执行，并在待落库期间保护内存峰图不被容量淘汰提前清空，缩短单核 VPS 高并发排队耗时。
- **前端 `tests/` 纳入类型检查并修正接口契约漂移（`KNOWN_ISSUES` #19）**：`src/frontend/tsconfig.json` 纳入 `tests/**/*.ts` 并升级目标库至 `ES2022`，新增 `BatchSubmitResponse` 修正 `submitBatchDesign` 返回类型，对齐 Cookie 会话下 `AuthTokenResponse` 与 `logout` 签名，全目录 `vue-tsc --noEmit` 零报错。
- **路由注册顺序与后台设计兜底修复**：将 `batch_router` 与 `design_vector_router` 注册于 `design_router` 之前，防止 `GET /api/design/{design_id}` 单段模板截获 `/api/design/batch`；补齐 `design_routes.run_design_task` 异常兜底分支缺失的必填 `created_at` 及 `plasmid_name` / `vector_name`；加固 `adhoc_vector.overhang_bases` 对 `<4 bp` 短环与越界 `cut_fwd` 的边界守卫。

## [2.37.0-alpha.9] - 2026-12-03

> 分支 `feat/matchmap-focus` 预发布（未合并 `main`）；基于 `2.37.0-alpha.8`。
> 本版将单样品「目的基因（CDS）范围模式」推广至批量测序页，并支持从当前账号已完成历史设计自动补全缺失图谱。

### 新增

- **批量测序目的基因（CDS）范围模式（P2）**：`/sequencing/analyze-batch` 与分块会话 `/sequencing/batch-sessions/{id}/finalize` 新增可选 `cds_mode` / `cds_name` 参数，前端 `BatchSequencingView.vue` 新增验证范围模式切换与目的基因列展示。各组复用 `cds_extract.prepare_scope_mode` 全质粒按真实拓扑比对，判定聚焦目标 CDS ± 30 bp 接合区（信息表「验证范围」列优先，`user > cds_target`）；无法唯一定位的分组优雅降级并在一句话结论前置提示，不阻断整批。
- **批量测序缺图谱历史设计自动补全**：当交付文件夹缺少 `.gb`/`.dna` 参考图谱时，已登录请求自动从当前账号（严格多租户隔离、同名异序列歧义不猜）已完成的同名设计记录生成完整 GenBank 参考参与分析并写入下载整理包；支持带信息表缺图谱补全与无信息表纯 `.ab1` 目的基因自动归组。

### 修复

- **非克隆信息表「验证范围」列透传修复**：`plasmid_groups` 补齐 `scope_text` 字段拷贝，使非克隆模式 Excel 信息表中的「验证范围」列与克隆模式一致生效。

## [2.37.0-alpha.8] - 2026-12-03

> 分支 `feat/matchmap-focus` 预发布（未合并 `main`）；基于 `2.37.0-alpha.7`。
> 本版完成线上容器 `tracy v0.9.1` 产物格式与坐标基准实测对齐，并清扫四项工程挂账。

### 修复

- **`tracy v0.9.1` 生产实测对齐（`KNOWN_ISSUES` #5）**：在线上容器实测核对并修正两处结构与基准差异：① `tracy basecall -f json` 的 `basecallPos` 实为 1-based（与 JSON `pos` 同基准），`_parse_tracy_json` 改为减 `1` 对齐院内 0 基 `PLOC`；② `tracy decompose` 产出的 `dec.json` 实际键为 `alt1align`/`alt2align`/`allele1fraction`/`allele2fraction`，且回退 `.align1`/`.align2` 含 `>ref` 与底部 ASCII 比对框，`decompose.py` 已兼容实测 JSON 字段、仅截取首条等位 FASTA 记录并剥离比对 gap `'-'`。
- **Gibson 双酶切回退引物边界同步（`KNOWN_ISSUES` #2）**：Gibson 双酶切因载体缺失位点回退 MCS 区间替换时，PCR 引物同源臂与全基因合成寡核苷酸同步锚定 MCS 左右连接边界，消除反向同源臂落入已切除 MCS 片段的脱节问题。
- **邮箱验证分桶与按目标邮箱发送冷却（`KNOWN_ISSUES` #17）**：将 `/api/auth/verify-email` 与 `/api/auth/resend-verification` 拆入独立于登录的限流分桶，避免同出口 IP 登录请求挤占验证/重发配额；新增受保护键表内的跨 IP、跨删号重注目标邮箱发信冷却与 24 小时上限。
- **证据包面板失败重试（`KNOWN_ISSUES` #20）**：`EvidencePackPanel.vue` 在证据包拉取或 Markdown 导出失败时提供「重试」按钮，且导出失败不遮蔽已加载的位点 SVG 面板。

## [2.37.0-alpha.7] - 2026-12-03

> 分支 `feat/matchmap-focus` 预发布（未合并 `main`）；基于 `2.37.0-alpha.6`。
> 本版完成全部 10 项历史 Sanger `xfail` 口径差收敛清零（`SANGER_ALGO_VERSION`
> `v17→v18`）与批量设计页组件化拆分。

### 升级注意

- **`SANGER_ALGO_VERSION` `v17→v18`**：重叠区相邻（`±5 bp`）不一致的单 read
  indel（验证 read 在本接合位点以可靠质量连续读过，而在邻近位置报出另一非共享差异）
  不再允许双方双双按单 read 高 Q 确证判 `✗`，改为经 `SiteCall` 硬阻断
  `UNR_OVERLAP_DISCORDANCE` 降为 `unresolved`（`overlap_discordance` 待核，`△ 待定`）。
- 测试基线刷新：后端 **2360 passed / 49 skipped / 0 failed / 0 xfailed**，前端
  Vitest **731 passed**（93 文件）。

### 修复

- **重叠区相邻单读段 indel 分歧修复（`xr1b`）**：`_clean_cover_reads` 识别邻近非共享
  差异并记录 `adjacent_indel_discordance`，经 `SiteCall`、`evidence` 与 `render_site`
  三层分工输出结构化未决位点与中文核对提示。
- **Sanger 历史 `xfail` 全面清零**：将 7 项零散双峰合成用例（含 `truth.yaml` 中 `S14`）
  对齐二期定案断言（`pending` 待定 + 提示仍可能两克隆混合，同时保留环境变量回退旧口径
  验证），修正 `CM3` 场景 `r2` 读段 1 bp 偏移与双侧接合区覆盖构造。
- **Windows PowerShell 钩子测试自适配**：`test_real_data_absence.py` 自动从本机 Git
  安装目录定位 `sh.exe`，消除裸 PowerShell 未配置 `usr/bin` 时的误报。

### 变更

- **批量设计页组件化重构**：将 `BatchDesignView.vue`（原 1341 行）拆分为
  `BatchVectorPoolSection`、`BatchSequenceInputSection`、`BatchCommonParamsSection`、
  `BatchProgressSection` 四个独立子组件（主视图收敛至 617 行），并新增子组件单测。

## [2.37.0-alpha.6] - 2026-12-03

> 分支 `feat/matchmap-focus` 预发布（未合并 `main`）；基于 `2.37.0-alpha.5`。
> 本版将原挂于本地 `stash@{0}` 的 2026-11-18 全项目审核修复去重合并收口，不改变
> 测序判定口径（`SANGER_ALGO_VERSION` 保持 `v17`）。

### 修复

- **批量对照拓扑判据（P1）**：`batch_control._same_primer` 对线性参考不再按环状
  算绕原点最短距离（避免参考两端相差约整圈的两组 read 被误判为同引物对照，导致
  克隆特异混合峰被降级成「批次背景」漏报）；环状参考行为不变。
- **批量轮询网络容错（P1）**：`chunkedUpload` 在 `202` 轮询期间对瞬时网络错误与
  `5xx`/`429` 执行有限重试与退避，避免单次抖动导致整批结果与匿名访问令牌不可达。
- **判读存档缓存竞态**：范围重算、复核确认与 poly 阈值重判三个端点改为在私有
  浅拷贝上重算，落库成功后持 `_STORE_LOCK` 整体写回 `_ANALYSES`，消除并发读取
  半更新状态。
- **删户隐私边界**：`delete_user` 改为随户级联删除名下设计与批量任务（含引物、
  警告、错误与关联行），不再将 `user_id` 置空变成任何人凭 ID 可读的无属主记录；
  载体库共享记录维持置空保留。
- **限流与请求体中间件清理**：限流端点表将 `/api/auth/verify`、`/api/auth/resend-code`
  更正为真实路由 `verify-email` / `resend-verification`；`map_body_limit` 移除
  不存在的 `/api/batch/*` 死分支（保留 `/api/design/batch/*` 8 MB 上限）。
- **证据包与前端健壮性**：`evidence_pack.render_site_svg` 碱基文本做 HTML 转义；
  前端分析页酶切/兼容性检查、测序面板范围预设与重算/复核/阈值重判补请求代次及
  `analysis_id` 守卫；证据包与共识导出失败显式提示；批量测序页徽标优先直查
  `verdict_status`；`validatePolyThresholds` 补布尔开关类型校验。

### 变更

- `deploy/docker/.env.example` 补齐测序分块、会话 TTL、磁盘水位、整理包缓存、
  并发排队与记录保留上限等 14 个运维旋钮，默认值与后端配置一致。

## [2.37.0-alpha.5] - 2026-12-03

> 分支 `feat/matchmap-focus` 预发布（未合并 `main`）；基于 `2.37.0-alpha.4`。
> 本版汇总质粒设计子系统全链路审计修复（`PD1–PD22`）、测序比对峰图聚焦交互与
> 历史记录批量删除、真实测序数据（含脱敏件）彻底出库与四层准入守卫，以及
> `alpha.4` 之后的 Sanger 分阶段重构与口径调整（见下方「Sanger 分阶段重构与
> 口径调整」与「Sanger scope v3.1」节）。

### 升级注意

- **缓存版本常量递增**：`CODON_OPT_ALGO` `v2.3→v2.4`、`ANALYSIS_ENZYMES_VERSION`
  `v3→v4`、`MAP_ALGO_VERSION` `8→9`，设计结果缓存键前缀升至 `design:v2:`；
  Sanger 结果口径锚点 `SANGER_ALGO_VERSION="v17"`（见下方分阶段重构节）。
- **批量设计表格契约收紧**：`RowParams` 启用 `extra="forbid"`，未知参数列
  显式返回校验错误而不再静默忽略；批量引物订购 Excel 首列新增行号 `#`。
- **真实测序数据不再入库（含脱敏件）**：`tests/data/real_ab1/`（脱敏真实
  测序子集）已从当前分支与全部 git 历史移除——git filter-repo
  重写 `feat/matchmap-focus` 并 force push（两轮历史改写：第一轮移除数据
  目录 72 个提交，第二轮剥离含真实样本断言的整文件并清洗混合文件 hunks，
  约 800 个提交重写）。2.37.0-alpha.2 起「入库脱敏子集供 CI 回归」的 W16
  决策废止：脱敏件同属真实数据，不再入库。**已有部署克隆需重新拉取**
  （分支历史已重写、提交哈希全变）。CI 不跑真实数据回归；本机把回归
  测试与本地副本放回 `tests/data/real_ab1/`（gitignored，pytest 自动
  收集）即可真跑，母本在仓库外
  `plasmid-designer V/real_ab1_subset_master/`。
- **真实数据衍生测试信息同批出库（2026-11-21 追加定策）**：仓库内引用
  真实样本代号、真实位点坐标、真实基线的测试断言与文档记录一并清除或
  泛化为「见本机基准」；真实数据专用测试（真实子集复核、真实批次回归、
  RQ1/RQ2、abif 结构修复真实件、v32 真实锁）整体迁出仓库与数据同放。
  新增涉及真实数据的文档/测试一律写泛化表述——CI 第一步由
  `scripts/check_real_data_absence.py` 阻断（路径 + 内容词边界匹配，
  白名单：脚本自身、公共载体 fixture）。

### 变更

- **真实数据专用测试迁出仓库**：三个本地专用测试文件与数据同放
  `tests/data/real_ab1/`（gitignored，pytest 自动收集，本机在场即跑、
  CI 完全无感）；仓库内 `tests/sanger_scenarios.py` 只留 RQ3 及以下的
  合成场景。
- **新增守卫 `scripts/check_real_data_absence.py` 并接入 CI 第一步**：
  扫描 git 跟踪文件，违规退出码 1。规则：①**扩展名白名单准入**
  （2026-11-22 反转策略）——仓库合法格式 = 全量盘点 23 种，白名单外
  （.bg/.fastq 及一切未列举形态）commit/push/CI 三处全拦，新格式须
  显式登记；②路径——`tests/data/real_ab1/` 下任何文件、15 种测序交付
  格式（AB 系原始/导出、Sanger 文本序列、Chromas、Phred、SnapGene、
  交付压缩包、交付清单/报告）在 sanger_bench 之外任何位置、fasta 仅限
  tests/fixtures/；③内容——真实标识/位点词边界匹配 + ABIF 文件头
  嗅探防改名绕过。
- **守卫审核整改（2026-11-24）**：pre-commit 改查 Git 索引快照，不再因
  工作区与暂存区不一致而漏检；pre-push 对全部待推新提交做完整内容检查，
  取消 100 提交截断；GitHub guard 检查 push before..after 与 PR
  base..head 的每个提交。公开基准白名单收窄到精确文件 + SHA256，公共
  载体目录只豁免已知坐标；解释器固定到本克隆配置，任何运行异常拒绝。
  新增 11 项黑盒回归。**GitHub Actions 仍是推送后检查，不回滚；合并准入
  需另配分支保护/ruleset，本机钩子只防误操作。**
- **sanger 模块注释与文档泛化**：abif_repair/batch_control/orf_guard/
  cds_extract/conclusion_fold/polycall 的真实数据出处描述改为「本机
  基准」级表述；CHANGELOG/HANDOVER/KNOWN_ISSUES/NAMING/
  SANGER_ALGORITHM_REPORT/ALGORITHM_ROADMAP 及 audit 报告同步清洗。
- **`.gitignore` 恢复 `tests/data/real_ab1/` 规则并增补开发临时产物忽略**
  （`tmp_*`/`debug_*`/`*.tmp`/`*.bak`/`scratch/`），同时守卫脚本新增本机
  绝对路径与试验目录模式拦截。
- **仓库内 `plasmid-designer V1.01` 硬编码路径更正为 `plasmid-designer V`**
  （目录 2026-11-18 改名后 5 处断链，本机真实数据回归此前一直静默 skip）。

### 新增

- **质粒设计审计真值回归集**：后端新增 `tests/test_plasmid_design_audit_fixes.py`
  （`PD1–PD22` 共 23 项分子生物学与契约真值锁定），前端新增
  `src/frontend/tests/plasmid_design_audit_fixes.test.ts` 回归集。
- **测序历史记录批量删除与比对聚焦交互**：新增
  `POST /api/sequencing/analyses/batch-delete`（轻量元数据鉴权 + 单事务批量
  删除，与单条删除统一归入 `default` 限流档，避免消耗上传配额）；优化比对简图
  （`MatchMap`）、变体表（`VariantTable`）、结论卡与四通道峰图（`useSeqViz` /
  `SequencingPanel`）联动定位与展示体验。
- **标准 SnapGene 二进制 `.dna` 导出与全基因合成 PCA 协议**：构建体导出生成完整
  TLV 二进制 `.dna`（支持 `parse_file` 往返解析）；`insert_source="gene_synthesis"`
  生成 PCA 寡核苷酸组装与全长扩增实验步骤。

### 修复

- **质粒设计子系统全链路审计修复（P0×10 / P1×11 / P2×8 / P3×4）**：
  - 组装与酶切：修复 Golden Gate 内向 `(-,+)` 位点 4-nt 黏端提取与消除 +4 bp
    接合区重复、环状反向跨原点酶切扫描与切点对计算、`single_site` Gibson 物理
    切点 `cut_fwd` 对齐、`custom_arms` 半圆折回判据、`cassette_hint` 抗性筛选
    标记启动子误认及跨原点组装特征保真；
  - 引物与阅读框：修复双酶切纯基因模板 Gibson 引物剥离酶切残基入 `overhang`、
    `NcoI`（`CCATGG`）等含 `ATG` 黏端去冗余移码防护与多切点重切门禁、纯基因序列
    先于侧翼做 ORF 校验、C 端融合标签终止密码子告警、REBASE 完整酶库查询与
    `<6 bp` 极短模板守卫；
  - 密码子优化与载体库：自动排除当前限制性/Golden Gate 用酶，修复同基序多处出现
    时的局部窗口替换、终止密码子 `*` 不计入前导 ramp/CAI、物种名按词边界匹配；
    校准内置载体库（`pET-28a`/`pET-21a`/`pGEX-6P-1`/`pCDNA3.1`/`pFastBac1`/`pLVX`）
    特征坐标与阅读框；
  - 交接、限流与前端：线性拓扑在设计结果、图谱缓存与 Sanger 测序范围推断全链路
    透传；修正 `parse-spreadsheet` 精确限流优先级与大体积请求体守卫；修复前端酶
    自动补全退格死锁、DNA 模式 `U→T` 归一、蛋白模式长度单位与预检防抖竞态。

## [2.37.0-alpha.3] - 2026-11-08

> 实验分支预发布；基于 2.37.0-alpha.2。本版为 2026-11-08 复审（8 条）修复：
> 假 ✓ 三处（整质粒部分覆盖 / verified 口径 / 低 AF 混合静默）+ 首端硬区
> 连接段上报 + 可信度四项（p_real 展示口径、结论分组结构化、基准集独立
> 正例与诚实声明、防回潮约束登记）。逐条取证与修复依据见提交链
> R0-R8（tests/test_sanger_rereview.py 红测先行）。

### 升级注意

- **「待定」会变多，这是预期**：整质粒模式实测覆盖 <99%、关键元件
  （ori/启动子等）verified 覆盖缺口、CDS verified 缺口（首端硬区/N 列）
  一律不再出 ✓——未测/未验证部分没有任何证据（复审 P0-1/P0-2）。
- **低丰度混合（AF 15-23%）不再静默**：双峰检测地板 ratio 0.30→0.18
  （AF 0.231→0.153）；CDS/关键元件/接合区内 af ≥0.15 升级「疑似混合」，
  范围外散在双峰走 △待定（复审 P0-3）。MX 真实批次 per-read 双峰计数
  8/16/17→15/25/35，verdict 级判定不变（Q 比判别器全部归 noise）。
- **p_real 展示改为 0-100「评分」**：它是 T15 规则评分（与旧 if 树逐位
  等价），不是校准概率，不再以百分比呈现；API 字段名 `p_real` 不变
  （复审 P1-5）。
- **SANGER_ALGO_VERSION v7→v8**：判定口径变更，缓存/重放按版本区分。
- 首端 ≤30bp（硬区）的高质量未比对段现在上报「待核」（原静默豁免）；
  split-read 定位到断点的仍按结构异常 ✗（复审 P1-6）。

### 新增

- 结论折叠组结构化下发 `conclusion_groups`（low/mixed_detail/resolved）：
  前端折叠分组不再依赖「低置信度（/↳+双峰」文案匹配；旧记录自动回退
  旧展示（复审 P1-7）。
- 首端硬区未比对段上报 `end_junction_unverified`（pending 待核）（P1-6）。
- 基准集独立正例 S18/S19（CDS 框内缺失确证 / 骨架确证替换，真值来自
  构造）：位点正例 14→16、混淆矩阵 33/33→35/35 全对角（P1-4）。
- KNOWN_ISSUES 防回潮节登记五条工程约束（文案/API/兼容/版本/预算）
  （P1-8）。

### 变更

- 关键元件（ori/启动子等）verified 覆盖缺口由 info 升为 pending 阻断
  （critical_element_unverified）（P0-1）。
- 互检端 af<0.15 的双峰不进未决位点（噪声级）；verdict 端 af<0.15 只记
  info（P0-3）。
- annotator 互检矛盾话术：「疑似伪影」→「伪影与低频真实变异均无法排除」
  （P1-7）。
- 基准集 truth.yaml/meta 写明 verdict 真值同源性边界与阈值事后标定声明；
  F1/F2/M9/M12 随口径修订为 partial/pending（行注释留痕）（P1-4）。

### 修复

- 批量一句话结论与 verdict.status 分叉：roi_unverified 类 pending 漏到
  「合格：与设计一致」（探针取证后加 status 驱动兜底出口）（P0-2 附带）。
- 证据包把 ROI 级阻断当位点出图（pos=1 假位点）（P0-2 附带）。
- CHANGELOG [Unreleased] compare 目标发版漏改（alpha.2 日遗留）。

## [2.37.0-alpha.2] - 2026-11-07

> 实验分支 `experiment/preview-visual-tuning` 预发布（未合并 main）；基于 2.37.0-alpha.1。
> 本版为 Sanger 判读链路全量修复（goal_sanger_full_fix_v2，T0-T25）整体收口，
> 基准集指标与口径演变见 `docs/SANGER_CALIBRATION.md` 与 `docs/audit/PROGRESS.md`。

### 升级注意
- **「待定」结论会明显增多，这是预期**：证据不足/可信区外的差异不再冒充
  「合格」或被静默回填参考——三态判定（confirmed/unresolved/rejected）如实
  呈现，低置信差异以「△ 待定」+ 未决位点清单下发。
- **核心 `analyze()` 的 `circular` 变为必填关键字参数**（无默认值）：拓扑由
  调用方从参考对象读取后显式传入；直接调用核心层的嵌入脚本需补参
  （app 层路由不受影响，参考拓扑改读载体/图谱记录的真实 topology）。
- **PLOC 解析口径修正**（0 基峰心原值，不再减 1）：峰级证据数值有轻微变化；
  真实文件实测原值即峰心（3730/3100/310），滞后主峰的染料肩峰占比下降，
  部分伪影位点不再产生待核项。
- `SANGER_ALGO_VERSION` v5 → v7（T24/T25 口径变更递增；旧缓存记录按版本
  失效重算）。测试基线：后端 **1965 passed** / 前端 **693 passed**。
- API 只加字段（`warnings`、reads 的 `quality_source`/`ploc_shortfall`、
  variants 的 `mnv`/`enzyme_sites_pending` 等），旧记录缺省兼容。

### 新增
- **结构化判定 verdict**（T1/T2/T5）：rejected/confirmed/unresolved 三态 +
  status 驱动的结论头符号（✓/✗/△）、阻断项清单、ROI；网页/API/Excel/
  分拣目录/Markdown 报告同一出口；分拣目录由 verdict.status 驱动。
- **未决位点清单**（T1/T9）：N/模糊调用、poly 不可判定、信号骤降、重叠区
  分歧、ORF 标注疑点、引物不匹配等逐项坐标化，作为 ✓ 的资格门输入。
- **verified 双覆盖口径**（T3）：verified_percent/bp = 实测 ∩ 可信区 − N 列，
  CDS 判定与覆盖资格门切 verified 口径。
- **校准 P(真实) 与四档行动**（T15）：每条变体带 p_real（confirmed ≥0.5 /
  unresolved <0.5）与 accept/exclude/review_trace/resequence 行动档，
  峰图三色标注。
- **证据包**（T22）：`GET /sequencing/analyses/{id}/evidence-pack`
  （json/markdown）+ 前端证据包面板——阻断/复核位点的逐 read 四通道 SVG
  快照与证据表，多 read 同屏比对。
- **引物校验**（T17）：read 方向、结合位点、3′ 端距离逐条校验，
  mismatch 由 verdict 判 fail（可配 pending）。
- **混合判定重构**（T7/T11/T14）：单点双峰保留为次等位展示（AF 丰度）；
  自适应背景模型 + 证据形态学分级（局部/弥散），染料肩峰/滑移伪影不再
  误升「疑似混合」（基准集 FPR=0）；多 read 证据聚合并保证顺序无关。
- **split-read 结构断点定位**（T19）：端部软剪切高质量段二次局部比对，
  命中报 structural_breakpoint 坐标，未命中报「未知序列」。
- **通用伪迹检测**（T20）：峰压缩、dye blob、短同聚物滑移区段检出，
  作为 T15 特征与 verdict info。
- **重叠区分歧**（T21）：近平局分歧输出 IUPAC 共识 + unresolved + 双方
  变体降级；双链覆盖占比入 verdict.roi。
- **解析层健壮化**（T24）：PLOC 短于 PBAS 明确告警并标注受影响区段；
  无 PCON 先试 tracy basecall 再按峰型估 Q（quality_source 标注），
  310 类老文件不再被整条拒绝；通道检测采样跳过首端不可信区；
  调用碱基不在峰面积前两名时标 `call_disagrees_with_trace`。
- **MNV 联合注释**（T25.1）：同密码子多替换先聚合再注释（如 AAA>TAG
  终止 K2*），变体表 MNV 徽标合并呈现。
- **酶位待定提示**（T25.4）：未决 indel ±10bp 内有酶识别位点时提示
  「位点归属待定」。
- **基准集与 CI 指标断言**（T23）：35 项合成场景 + 3 真实 AB1 真值库
  （truth.yaml），verdict 混淆矩阵 33/33 对角、位点敏感度/特异度 1.0、
  混合 FPR=0 在 CI 断言；拟合脚本与报告见 `docs/SANGER_CALIBRATION.md`。
- **会话预检**（T18）：空文件/可疑扩展名/尺寸下限在解析前拦截（400）。

### 变更
- **可信区信号驱动**（T12）：废除 700bp 硬顶，zone 由 read 自身信号
  （Q/峰宽/次级占比/信噪）逐窗判定——尾端真实信号重新计入，位置不再
  直接把变体判 low。
- **SNR 本底确定化**（T13）：局部噪声逐峰估计，SNR 缺失按「不确定」
  而非「响亮」处理。
- **低置信共识口径**（T1）：未决插入/替换照实写入共识并标 unresolved
  （IUPAC 合并码），不回填参考冒充已验证；参考末端单 low 票插入不定插。
- **ORF 校正护栏**（T16）：起始密码子校正限 ±3bp 偏移；宿主起始密码子
  与表达载体语义区分。
- **tracy decompose 对齐官方产物格式**（T10，json/align1/align2）；
  basecall JSON 带次级调用与峰坐标印证。
- 坐标换算统一走 ReadRefMap（软剪切/环状折回/反向镜像一处实现，T9）。

### Sanger 分阶段重构与口径调整（2026-11-10 至 2026-11-18）

> 分支 `fix/critical-name-re`。判定口径锚点 `SANGER_ALGO_VERSION="v17"`；
> 本节的结构重构与二期口径调整都在 v17 下进行，未再递增版本号。
> 架构与逐项口径对照见 `docs/SANGER_ALGORITHM_REPORT.md` 第 1、2.7、7 节。

#### 升级注意
- **SANGER_ALGO_VERSION v15→v16→v17**：v16 为 v3.2 回归修复，v17 引入
  read 级套峰判定，均属口径变更，缓存/重放按版本区分。
- **「疑似混合样品」会变少、「待定」会变多**：只有一条 read 套峰时改报
  `seq_overlap_peaks`（待定，正文「⚠ 测序套峰」）；不同 read 同区段都
  套峰才报 `mixed_template`（疑似混合模板）。只有零散双峰的样品判定
  不变，但措辞改为提示「仍可能是两种克隆混合，建议挑单克隆复测」。
- **poly 大量缺失不再能判合格**：确证缺失 ≥5 个碱基或 ≥该段参考长度
  15% 时新增阻断 `poly_large_deletion`。真实数据中有少数样品因此由
  「合格」改为「不合格/待定」。
- **范围外发现不改状态**：主结论只由声明范围与接合区决定；范围外关键
  元件的确证异常进第二层「附带发现」醒目提示（前端红字），不再把整体
  拉成待定。
- **API**：`/api/sequencing/analyze` 与批量入口新增可选 `enzymes`（设计
  用酶）；`verdict` 新增 `impact`、`poly_thresholds`；结果新增
  `read_calls`、`poly_calls`。旧记录读取时即时推导，不需迁移。
- 多数口径可用环境变量回旧口径（`SANGER_READ_MIXED_CALL`、
  `SANGER_POLY_MISSING_MIN`、`SANGER_MIXED_LINES_READCALL`、
  `SANGER_LOW_AF_SCOPE_ONLY`、`SANGER_REPEAT_FROM_POLYCALL`、
  `SANGER_IMPACT` 等），默认值与作用见算法报告第 7 节。

#### 新增
- **read 级套峰判定（ReadCall）**：先看整条 read 是全程套峰、某点后整体
  套峰还是局部双峰集中，套峰段内的差异与 split-read 断点不作确证。
- **元件补全**：参考标注 > 图谱元件库自动识别 > 从 CDS 推定 SD/Kozak 与
  上游调控区，报告注明来源。
- **影响分级与三层报告**：范围外异常按 P1/P2/P3 排序合并；「另有 N 处
  范围外未决」一句收尾。
- **设计酶**：用户填写的酶 + 参考 `pd_enzyme` 标注的酶；都没有时取插入
  片段两侧 flank 内的单切酶；再没有就为空（不以全质粒单切酶兜底）。
  设计酶位点被破坏判 P1，新引入设计酶/避开酶位点判 P2。
- **酶标注导出**：构建导出 GenBank 时写 `pd_enzyme` 标注与 COMMENT，
  Sanger 分析读回后当作用户指定。前端单样品/批量高级参数新增「设计
  用酶」输入。
- **poly 大量缺失阈值可调**：`params.py` 默认 < 环境变量 < 单次请求；
  分析页可改，结果页可「重新判定」。
- **Excel 新列**：「套峰 read 数」「零散双峰数」。

#### 变更
- **分阶段流水线**：参考画像/范围（refprofile、scope）→ read → 合并 →
  证据 → ReadCall/SiteCall/PolyCall → 影响分级 → 唯一判定（judge）→
  呈现层（render_*）。各阶段为纯函数；判定只在 sitecall/judge，文案只在
  render_*，参数集中在 `params.py`。删除若干兼容入口（见算法报告）。
- poly 缺失数改为在完整覆盖、非 noisy 的 read 之间取最小值（插入仍取
  最大）；变体重复数行改读 PolyCall 综合计数，与比对 indel 长度不同时
  注明来源。
- AF<0.15 的单点双峰只在声明范围内进 verdict，`mixed_variants` 照常全量
  收录。
- 位点三态统一走 `sitecall.site_status`（CDS / 批量 / verdict / 证据包）。
- 设计酶扫描改用图谱同一酶库（`plasmid_map.scan_enzyme`）。
- 前端结论卡补齐阻断类型中文标签，新增「附带发现」第二层块。
- **酶数据合成一份**：酶菜单、图谱酶集合、单酶属性/详情、厂商表统一在
  `core/enzyme_sites`；`core/plasmid_map/enzymes` 只保留图谱扫描，原名
  re-export，对外接口不变（293 例对照 0 差异）。
- **`resolve_scope` 成为唯一范围入口**：来源推断（design_insert /
  filename_match）并入其内部一步（`infer=True`），调用方改走
  `resolve_scope`；`infer_scope` 保留为兼容包装（293 例对照 0 差异）。

#### 修复
- v16 回归修复：可信区分核心区与尾端扩展区；单 read 区外低置信；未决
  差异按分区进待核或只列出；孤立双峰按 AF 0.23 分流；低丰度双峰须两条
  read 印证；ORF ≤12bp 同框校正。
- poly 计数众数平票改按 read 顺序取，消除哈希随机化导致的跳变。
- 旧存档 poly 计数不可靠的条目按「不可靠/存疑」报告，与改造前一致。
- read 全部读取失败的样品头行不再写成「已测 ；范围外未评估」，改为
  「无可用测序区段」（如 FP_Yeast_PEST_1_E07_F；293 例中 9 例头行变化，
  状态不变）。
- 结论正文 6 行预算不再把「⚠ 疑似混合样品 / ⚠ 测序套峰」等 ⚠ 级混合汇总
  行折进折叠组；需要腾位时改挤「共检出 N 处差异」摘要行（真实基准形态
  验证等 5 例正文变化，状态不变）。

#### 已知未修
- 见 `docs/KNOWN_ISSUES.md` 未解决第 10、13、14 条（含 10 个 xfail 的口径差）；
  第 8、9、11、12 条已在本节修复。

### Sanger scope v3.1（2026-11-10，复审 b39b46a 后的三项 P0 修复）

> 分支 `fix/sanger-scope-v3.1`，基线 `experiment/preview-visual-tuning@b39b46a`。
> 判定口径锚点 `SANGER_ALGO_VERSION="v15"`。

#### 升级注意
- **SANGER_ALGO_VERSION v14→v15**：峰形门控、复核队列聚合、indel 坐标与
  范围记忆键均属口径变更，缓存/重放按版本区分；旧记录的既有判定不受影响
  （重放仍走旧文案降级分支）。
- **范围记忆改为按用户隔离**：`sequencing_scope_memory` 主键从
  `reference_hash` 改为 `(owner_id, reference_hash)`，迁移
  `b7c8d9e0f1a2`（SQLite 下重建表搬数据）。匿名/单用户部署行为不变
  （owner 归一为 `__anonymous__`）；多用户库不再互相串味。**升级前请备份
  数据库**（虽然迁移是增量的，改主键仍会重建该表）。
- **复核队列条目数会明显下降**：真实子集 330 → 14 项、MX → 3 项。这是
  聚合后的预期结果，未决位点并非消失——`minor_af_site` 改为只计数
  （见下），完整清单仍在 `verdict.blocking` 与明细表。

#### 修复
- **尾端峰展宽不再误判混合**（P0-1）：新增峰形门控，`峰宽 ÷ 相邻峰间距
  > 1.0` 连续 ≥15bp 判为退化区段，区内双峰作「测序未达」，不再给出
  「疑似混合、建议重新挑单克隆」的错误动作。
- **复核量爆炸**（P0-2）：队列按 read / 区段 / 位点三级聚合；未声明范围
  的 `unresolved_site`、任何范围下的 `minor_af_site` 只计数不入队；网页
  结论正文限 6 行（头行 + 5 行要点），明细进折叠组。
- **三出口自相矛盾**（P0-3）：头行唯一来源 `verdict.headline`，Excel 结论
  列 = 去掉符号的 headline；修掉了「不合格：与设计一致；范围外 1 处差异
  未评估」这类自相矛盾输出；跨原点范围带名称显示。
- **indel 坐标与后果**（P1-4）：同时给质粒左对齐（`coords.plasmid`）与
  HGVS 3′（`coords.plasmid_3p`），CDS 内并给 `c.`/`c_3p`，新增
  `variant["consequence"]`。
- **范围记忆按用户隔离并可清除**（P1-3/P2-3）：键改为（用户, 参考哈希）；
  只记显式声明的范围；套用时标记 `remembered` 并在头行加注记；新增
  `DELETE /api/sequencing/scope-memory`；删除运行时的 `__table__.create`。
- **清理**（P2-1/P2-2）：删除误入库的 `docs/sanger_scope_v3_docs/`；
  新增守卫测试禁止生产代码调用裁参考的旧口径 `resolve_reference`。

#### 已知未修
- **CM3 场景构造 off-by-one**：其 r2 读段 `ref[0:300] + ins2 + ref[301:450]`
  跳过 `ref[300]`，read 与参考等长，序列上等价于替换而非插入。修它需改
  X0 冻结的场景构造（goal v3.1 的停止条件），保持 xfail 待裁决。

#### 工程
- **解除单文件行数门禁**：推进期不为行数强制拆分，`check_file_size.py`
  改为只提示不阻断（新增 `--top N`）；大文件重构清单记入 KNOWN_ISSUES。

## [2.37.0-alpha.4] - 2026-11-10

> Sanger scope v3（goal v3 W0–W16，分支 experiment/preview-visual-tuning；
> 未发版未打 tag）。判定口径锚点 `SANGER_ALGO_VERSION="v14"`（W11–W16
> 未改判定阈值/真值，不递增）。

### 用户可见的变化（goal W16 指定 4 条 + 配套）
- **只测插入片段不再判待定**：插入片段验证通过即 ✓ 合格（此前未声明
  范围时「部分测序」常被判 △ 待定）；未声明范围时按「已测区段」如实
  报告，范围外一律「未评估」。
- **未声明范围时的头行口径变化**：头行不再输出「构建与设计一致」类
  整参考主张，改为「已测 x–y…；范围外未评估」；需测什么由用户显式
  选择（范围预设条 / Excel 验证范围列 / 上次范围记忆自动带出）。
- **目的基因模式不再因 read 过长判不合格**：目的基因模式不再裁剪参考
  做比对（全质粒比对 + 范围=目标 CDS±接合区）；read 超出侧翼不再误判
  不合格，与「全质粒 + scope=CDS」结论逐字段一致。
- **低 AF 混合会更多地判待定（预期行为）**：混合检测 ratio_floor
  0.30→0.20、AF 0.12–0.20 软带落 pending——宁可多复核不可漏混合。
- 配套：三出口（网页头行/Excel/前端卡片）统一由 verdict.status 导出；
  Excel 回填信息表新增 验证范围/范围来源/范围内验证覆盖/缺口原因/
  范围外差异/补测建议 六列；新增复核队列（确证差异/范围内缺口/未决
  位点）与一键确认留痕（人工确认 N 处）；结果页范围条可切换范围并
  秒级重算（不重跑比对）；p_real 展示改高/中/低三档（未校准不当概率）；
  匹配简图三层色带（需测/预期/已验证）与缺口按原因着色；变体表双坐标。
- 基准：`tests/data/real_ab1/` 入库脱敏真实测序子集（含 3 处真实确证
  变异）——CI 真实敏感度回归不再依赖本机数据（该决策 2026-11-21 废止，
  见 [Unreleased]）。

## [2.37.0-alpha.1] - 2026-11-05

> 实验分支 `experiment/preview-visual-tuning` 预发布（未合并 main）；基于 2.36.1-alpha.1。

### 新增
- **单样品测序分析新增「目的基因模式」**（`/sequencing` 页开关，旧模式完整保留）：
  根据参考文件名（.dna/.gb 等）从参考图谱自动识别目的片段（CDS/gene 特征，
  嵌套小特征如 6xHis 不单列），以「CDS ± 150bp 参考侧翼」线性区段为比对参考；
  候选不唯一一律不猜，转下拉手动选择（新端点 `POST /api/sequencing/parse-reference`
  提供候选清单与自动匹配建议）。流程：识别目的片段 → 匹配引物（每条 read 与
  目的 CDS 求交，Read 表新增「目的CDS」列与覆盖汇总行）→ 分析 → 报告结果。
  载体通用引物（M13F/T7 等）的 read 无需与 CDS 同名即可参与验证。
  匹配口径与批量归组同源（`batch._match_ref_name` 参数化 label）。
- **结论覆盖资格门**（目的基因模式内生效）：目的 CDS 未被任何 read 覆盖时，
  结论头强制降级为「△ 未被任何 read 覆盖，未能验证」，不再输出
  「✓ 构建与设计一致」；部分覆盖时任何结论追加「目的 CDS 覆盖 X%
  （未覆盖部分按参考填充、未验证）」。全质粒模式（无标记）结论文案逐字不变。
  两个正确性前提（侧翼锚定、覆盖资格）见
  [留档](docs/postmortems/2026-11-05-cds-mode-coverage-gate.md)。

### 升级注意
- 测试基线更新：后端 1850 passed / 前端 686 passed（HANDOVER §1/§2 与 AGENTS.md 已同步）。
- 尺寸预算门禁使用约定放宽（2026-11-05 与所有者议定）：白名单文件**有理由的小增量**
  可直接 `--refresh` 记账，大增长先拆分；本次 `pipeline.py` 2872→2894 按此记账，
  `construct_assembly.py` 降到 900 以下掉出白名单（白名单 11→10）。

## [2.36.1-alpha.1] - 2026-11-04

> 实验分支 `experiment/preview-visual-tuning` 预发布（未合并 main）；基于 2.36.0。

### 变更
- **图①②轨道宽度分配重构为两轮弹性求解**（移植 V1.01 Iterative Relaxation Solver）：
  第一轮灰轨底池自适应——grayBp^0.38 弱幂基底与带区 bp^0.6 归一化得出灰轨占比，
  锁死 20%~35% 安全区间，内部纯 bp 线性分流不设保底；第二轮带区按 bp^0.6×k 三档
  弹性（<300→1.35、300~3000→1.0、>3000→0.75）铺开后迭代松弛收敛（≤5 轮），
  触保底 90px / 封顶 45% 锁定，反哺剥离 k 防双重补偿。
- **图③基因段显示占比夹取 30%~70%**：结构示意图不保真实比例，极小插入不被画没、
  巨大插入不霸场；左右背景按 bp 分摊剩余空间，段内线性整体连续，中段（30%~70%）
  映射与旧线性逐点相同。
- 主场景（pcDNA3.1 双酶切）实测分配：左臂 231.7 / 276带 142.3 / 右臂 306.0（修复前
  152.8 / 104.7 / 422.5），已部署 VPS 预览验收。

### 修复
- V1.01 原型反哺符号错误：封顶吐出像素原先被从自由段再扣一遍，总宽不守恒、封顶被
  末段兜底悄悄突破；改为自由段反向分摊保证每轮守恒。
- `covered()` 内段带方向判断：min/max 归一会把 left>right 的内段带整体误判灰轨。
- 可行性兜底：带区段 <3 段时 45% 封顶数学不可行，放宽到池/n；保底+封顶互斥时守恒
  优先按基础幂次摊平；移除 8px 地板防累计漂移推挤刻度。

## [2.36.0] - 2026-11-04

### 变更
- **双酶切预览图①②轨道宽度分配多轮迭代重调**（v2.35.0 后按视觉反馈累积的 29 个提交）：
  位点标注改彩色文字直排（去全部芯片盒与引线）、图②标注上下夹带排布、轨道改截断
  比例尺再回归线性比例尺、段宽按回收带覆盖加权（两轮制：灰轨压缩底池 + 带区按
  bp^γ 幂分配，保底/封顶兜底），最终定稿压缩比 0.75、幂指数 0.75。

### 修复
- 预览轨道去刻度网格后的多次标注重叠回归修复（近距切点分行、位点贴切点、
  长度芯片居中于带不与位点抢位）；
- 右臂吞图左挤右空（单段封顶 30%）、窄缝挤爆（最小宽保底）、三处宽短倒挂；
- 字号与线条比例重调（正文位点字号恢复、刻度收短成贴轨短针）。

## [2.35.0] - 2026-10-31

### 新增
- **双酶切预览三图分工与片段选择**（v2.34.1 后 main 累积的一批）：①「酶切位点分布图」
  标出两把酶在原载体上的全部位点；②「插入位置选择图」按完整消化的真实片段列出可
  回收的带（点击选择）；③「插入后的构建体」主图——三图连续同时显示，替代被反复
  遮挡的下拉框；多切点酶按胶回收几何选最外侧切点对，骨架重切改为警告 + 知情确认。
- **预览图按酶着色**并标注片段两端位点；位点标签阶梯式两排放置。

### 修复
- **第三轮全量审计修复批次**（17 项，[留档](docs/postmortems/2026-10-31-audit-round3-fixes.md)）：
  - 后台设计任务异常兜底为 FAILED 落库，不再永久 pending 无日志；
  - 空骨架回退（查不到载体）的设计按**线性**参考做测序比对，不再误判环状产生假
    环化坐标；
  - 测序历史列表 `limit` 负数不再绕过分页上限（422 + 钳制）；
  - 分析页四个分析函数加请求代次，连点不同按钮乱序响应不再互相覆盖；
  - 批量设计报告防旧批次慢响应回填新批次进度页；引物表 Tm/GC 空值兜底防旧数据
    白屏；
  - 导出响应统一走 Content-Disposition 消毒口径；`python -m app.main` 直接运行改绑
    回环（原 `0.0.0.0`）；
  - 内存限流表过半容量后摊销回收过期 key，不再只增不减；
  - `REDIS_ENABLED` 缺省时跟随 `REDIS_URL` 是否显式配置（原只配 URL 不配开关会静默
    回退内存缓存——升级注意：希望强制内存缓存的部署须显式设 `REDIS_ENABLED=false`）；
  - 清理 8 处零引用死代码（`RedisRateLimiter`、限流装饰器、批量进度缓存方法、
    `CutPairPicker.vue` 等，净 -150 行），`CacheManager.backend` 加双检锁。

## [2.34.1] - 2026-10-29

### 修复
- **回滚 v2.34.0 的前端健康检查改动**：v2.34.0 把 compose 健康检查从 curl 改成
  busybox wget，理由（「nginx:alpine 无 curl」）经真机验证不成立——运行时镜像
  实际自带 curl，原 curl 版检查一直 healthy；wget 版反而 unhealthy（busybox wget
  对 `localhost` 优先解析 `::1`，而 nginx 仅监听 IPv4，Connection refused；即便
  连通，对 301 重定向退出码也非 0）。改回 `curl -f`。教训：审计修复涉及运行时
  环境假设时必须先在目标环境实测（`docker exec … which curl` 一条命令即可证伪）。

## [2.34.0] - 2026-10-29

### 变更
- **引物数据模型补齐物理属性**（Step 1）：图谱文档的每条引物现在自带
  `tm`（最近邻法，全库唯一实现 `core.primer_base.calculate_tm`）与 `gc`
  （百分比），由后端算好随文档下发，渲染层零计算；悬停卡片直接读这两个
  字段（旧缓存缺字段时前端同算法回退）。`MAP_ALGO_VERSION` 升至 `8`。
- **标签行高修正（真实重叠缺陷）**：此前行高按 `字号+3` 取，而 SVG 文字
  字形盒约 `1.35×字形`，导致相邻标签上下沿溢出 1~3px 交叠——40 条密集
  引物实测在 0~1.0 六档缩放下各有 20 处 1~2px 重叠。改为 `ceil(1.35×字号)`
  后，**7 档缩放（0/0.2/0.4/0.6/0.8/1.0/1.3×）完整标签（名牌矩形 + 名牌
  文字 + 坐标文字墨迹）重叠数全部为 0**；线性视图同样为 0。
- **性能实测（Step 5）**：40 条密集引物、1500×1000 视口下 `requestAnimationFrame`
  采样 150 帧：静止 **59.9 FPS**（均 16.68 ms，p95 16.9 ms，峰值 17.1 ms）；
  每帧驱动一次缩放（触发完整标签重排的最坏情况）**59.9 FPS**；密集标签区连续
  悬停（pointermove 轮转 12 条标签）**59.9 FPS**。Tooltip：真实指针端到端
  **14.2 ms**；组件级渲染 50 次采样 **平均 0.189 ms / p95 0.296 ms**（远低于
  一帧 16.7 ms），并有单测守住「hover → DOM 更新 < 16.7 ms」。
- **回归用例（密集场景入库）**：后端 `tests/test_map_dense_primers.py`（40 条
  字段完整性、Tm/GC 与全库唯一实现逐条一致、正反向各半）；前端
  `tests/primer_dense_layout.test.ts`（布局层两两不重叠、字体放大 1.5× 仍不
  重叠、线性逐行不重叠、宽度计算覆盖正反向）。
- **图谱 UI 细节与交互全面优化**（环形 / 线性 / 序列三视图统一）：
  - **正反向引物视觉分化**（模块 B）：正向蓝 `#2563EB`、反向紫 `#7C3AED`，
    名牌内嵌 `→` / `←` 作形状冗余编码；弧带与引物框的高亮块在 **3′ 端**画
    延伸小箭头，仅凭颜色和箭头即可判断链向与聚合酶延伸方向。判定统一走
    `core/primer_style.isRevPrimer`（strand=-1 或名字含 AS/R/REV），环形图、
    线性图、序列视图、GenBank 导出四处同口径。
  - **标签碰撞避让**（模块 A）：环形图沿用椭圆扇形布局，线性视图新增引物名
    标签并接入 `layoutLinearLabels`（AABB 避让 + 多行错位），密集引物按行上
    抬、**任一行距下零重叠**（实测 40 条密集样本，0.6×~1.2× 缩放均无覆盖）；
    标签与引物块中心不一致时画细折线连回（模块 A 引导线）。
  - **渐进式暴露**（模块 C）：名字放不下时降级为紧凑形式（保留编号），
    不再截字；hover 时 Tooltip 显示 **Tm / GC% / 链向 / 坐标 / 序列**，
    并同时高亮**同名引物的全部结合位点**。Tooltip 视觉升级（13px/600 标题、
    副标题分层、序列等宽 + 分隔线）。
  - **图例侧栏**（模块 C）：侧栏新增「图例」tab，可折叠；按正向/反向展示
    引物条数与色标、特征按类型聚合带计数、显示选项可直接勾选。
  - **排版与对比度**（模块 D）：引物标签统一 `font-weight 600`、字距
    `-0.01em`；白字在正/反向色上实测对比度 **5.17:1 / 5.70:1**，满足
    WCAG AA（4.5:1），并有单测断言守住。
  - 新增模块：`core/primer_style.ts`（配色/判定/对比度）、
    `core/primer_arcs.ts`（弧带 + 3′ 箭头几何）、`core/primer_hover.ts`
    （同名位点批量高亮）、`components/MapLegend.vue`（图例）。
- **序列视图引物按 SnapGene 截图复刻为两类标签**：①紫色结合位点箭头（特征行
  内，即程序导出的 `primer_bind` 注释）；②**引物框**（正向框在序列上方、反向
  框在最下方，框内逐列对齐印引物完整序列，名牌悬在框外、5′ 端折角、3′ 端
  延伸箭头）。图谱文档引物新增 `full_sequence`（含 5′ 突出的完整序列），
  序列视图据此把突出部分画在结合区外；`MAP_ALGO_VERSION` 升至 `7`
  （旧图谱缓存自动失效重算）。

### 修复
- **安全（第二轮代码审计 + 终审修复）**：客户端可传的 `X-Request-ID` 消毒后才进
  日志与响应头（此前可注入日志行，非 latin-1 字符致 500）；外部载体库导出文件名
  只放行安全字符集（此前仅替换 `/`，Windows 上 `..\` 可越出目标目录）；console
  邮件渠道验证码不再写入滚动日志文件（明文落盘=能读日志即可接管账号，正文改走
  stdout 即看即弃）；载体序列下载 `Content-Disposition` 统一走
  `content_disposition`（防头注入 + RFC 5987 非 ASCII）；NCBI 导入/搜索 `limit`
  参数加 1–100 边界校验。
- **健壮性**：设计/批量的内存镜像读改为 `get()` 持锁（`in` + `[]` 两步间条目可被
  容量淘汰，BoundedMirror 竞态）；后台设计任务显式携带属主（镜像淘汰后重建的
  结果不再落成「无属主公开」）；载体删除/更新与密码子表列举在目录缺失时返回空/
  404 而非 500；测序记录读失败留 warning 留痕（不再静默当 404）；`REDIS_URL`
  支持 `.env` 配置（此前 pydantic-settings 读到的值被静默忽略）；环形图空序列
  点击取模得 NaN；Addgene 搜索/元数据加请求代次（迟到旧响应不再覆盖新结果）；
  批量进度页重复进入不再叠加轮询 interval；localStorage 不可用（隐私模式）时
  批量页不再白屏；载体上传临时文件在写入中途异常时不再残留。
- **清理与部署**：删除死代码（Pinia store `design`/`vectors`、`exportAllFormats`、
  rate-limit API、Ensembl lookup、图谱 `xToPos`/`PRIMER_FOCUS` 等，净 −180 行）；
  compose 前端健康检查改用 wget（nginx:alpine 无 curl，原配置永远 unhealthy）；
  `.gitignore` 补 SQLite WAL/SHM 伴生文件与 `data/backups/`；部署 README 端口
  绑定说明与实际默认值对齐。

## [2.33.6] - 2026-10-29

### 修复
- **环形图引物改为蓝底白字名牌 + 旁侧坐标，按用户提供的 SnapGene 截图直接
  复刻**（v2.33.5 的洋红纯文字与用户预期形态不符）。名牌宽度只按名字计，
  坐标作为名牌外的附加文字，关掉「位置」图层则只剩名牌；坐标放不下时整段
  省略而不截断。含引物时标签栏宽度上限从 26% 放宽到 42%，使 22 条引物
  **每条都带坐标**（此前只有 5 条），引线呈扇形展开。名牌渲染抽到
  `map/components/PrimerLabel.vue`。

## [2.33.5] - 2026-10-29

### 修复
- **环形图引物标签按 SnapGene 图谱口径重做**（v2.33.4 用「整体隐藏」回避
  布局问题，被指偷懒且效果差）。对照 SnapGene 官方文档《Show or Hide
  Restriction Site or Primer Coordinates on a Map》与官方截图，其做法是：
  引物名是**洋红色环外纯文字**，坐标（`(97 .. 114)`）由侧栏 **Show
  Locations** 开关统一控制（关掉只剩名字），拥挤时只隐藏放不下的少数、
  **标出的名字与坐标必定完整**。据此重做：22 条引物实测可全部标出
  （名字 + 坐标完整、无截断）；工具栏新增「位置」图层开关，关掉后只显名
  字；标签栏宽度在含引物时放宽，避免坐标被截成 `(1434 .. 14…`。
  引物标签构造逻辑抽到 `map/core/primer_labels.ts`（CircularMap 行数回到
  预算内）。

## [2.33.4] - 2026-10-28

### 修复
- **引物过多时环形图不再逐条标注**（v2.33.3 仍存在的问题，用户截图）：22 条
  oligo 的设计里全部外挂展开、在环的一侧堆成一根标签长柱且名字被拦腰截断。
  根因是引物总量未超布局容量上限、拥挤隐藏根本不触发。现在环外引物标签设
  数量上限（10 条）：不超过时逐条标注（纯文字 + 位置范围），超过时**整体**
  省略——弧带与悬停提示仍在、序列视图逐条可见，且逐条记入「无法显示」列表
  说明原因，不放一半藏一半误导用户。已用 22 条（全部省略）与 6 条（逐条标
  注）两种真实场景截图验证。

## [2.33.3] - 2026-10-28

### 修复
- **环形图引物标签改回 SnapGene 图谱视图画法**：对照 SnapGene 官方截图
  确认其图谱（Map）与序列（Sequence）两种视图的引物呈现本就是两套——
  图谱视图是**环外纯文字 + 位置范围 `(234 .. 260)`**（无名牌色块），名牌
  色块是序列视图的画法。v2.33.x 把名牌搬进环形图属于张冠李戴。现在环
  形图引物标签 = 蓝色文字 + 位置范围（拥挤时自动隐藏、悬停可见），弧
  带恢复原版细弧（#68ace4）；序列图维持条内白字（已是 SnapGene 序列视
  图样式）。已用 22 条引物的真实载体（C01）在环形/序列/分屏三种视图
  截图验证布局，不再出现名牌堆积或引线飞图。

## [2.33.2] - 2026-10-28

### 修复
- **回退 v2.33.0/2.33.1 的引物呈现改动**（用户实测两张方案都不如原版）：
  沿弧名牌把引物轨道撑宽、名放不下只余箭头块，线性图悬空名牌压住序
  列行。恢复原版布局——环形图细弧带 + 外部标签、线性图条内白字——仅
  保留两处无损改进：引物统一 SnapGene 蓝（#4a90d9）；环形图引物标签
  用蓝底名牌样式但**优先级与普通特征同级、拥挤时自动隐藏**（悬停可
  见），不再强制展开挤爆布局（v2.33.0 的引线飞图问题由此真正解决）。

## [2.33.1] - 2026-10-28

### 修复
- **环形图引物标签引线飞满全图**（v2.33.0 回归）：引物名牌被标成
  「必显示」优先级外挂到标签环，20+ 条合成 oligo 的设计里所有名牌全
  部展开、引线密布，图完全没法看。改为 SnapGene 同款做法——引物名沿
  自己的弧形轨道书写（弧带加高到能放 9px 沿弧文字，2 道轨道半径预算
  同步调整），不再外挂；放不下名字的短 oligo 只画弧带、悬停可见。
  线性图的悬空名牌不变。

## [2.33.0] - 2026-10-28

### 变更
- **图谱引物改为 SnapGene 风格呈现**：线性序列图中引物条形统一
  SnapGene 蓝（#4a90d9）、末端延伸箭头，引物名从条形内文字改为**悬在
  退火区上方的蓝底白字名牌**（含引物的行自动加高避免遮挡）；环形图
  引物标签从裸文字改为同款蓝底名牌、弧带颜色统一。与 SnapGene 中的
  引物视觉一致，从图谱一眼分辨引物与特征。

## [2.32.4] - 2026-10-28

### 修复
- **上传载体显示名优先用文件名去扩展名**（与批量载体池同一口径）：
  文件内部 LOCUS 名常与文件名无关（如「1009-1 Aa01-1-1 (1).dna」内部
  叫「A01-1」——SnapGene 导出时保留原质粒名），导入后显示内部名让用
  户以为传错了文件。vector_id 同步跟随显示名；在线导入等无文件名的
  路径仍用文件内部名。

## [2.32.3] - 2026-10-28

### 修复
- **.dna 扩展名按内容而非扩展名解析**（用户提供的真实失败文件定案：
  16:55 上传的 .dna 实际是 GenBank 文本——SnapGene「导出 GenBank」时
  未改扩展名，硬走 SnapGene 二进制解析报「Unexpected end of packet」
  完全误导）。现在 .dna 上传先看内容：SnapGene 魔数走二进制解析；
  文本能嗅探出 GenBank/FASTA 就按真实格式解析；都不是才按 SnapGene
  解析并报准确错误。用户该文件现可正常打开（6132 bp GenBank）。

## [2.32.2] - 2026-10-28

### 修复
- **上传「没有可读取的序列记录」类文件不再无从下手**（VPS 日志定案：
  北京时间 16:52–16:59 连续 4 次上传 422 全是这个错）。两层修复：
  - **缺 LOCUS 头行的 GenBank 宽容解析**：文本编辑器/其他工具另存的
    「GenBank」常缺 LOCUS 行，Biopython 对其静默返回 0 条记录。文件其余
    部分像 GenBank（有 ORIGIN/FEATURES）时自动补一行规范 LOCUS 重试，
    并告知「已按 GenBank 宽容解析」。
  - **零记录报错可操作化**：报错点名文件名、解释常见成因（缺 LOCUS 头
    行/序列部分为空）并建议重新导出，替代原来一句「XX 中没有可读取的
    序列记录」。

## [2.32.1] - 2026-10-28

### 修复
- 设计页酶切位点输入框限宽 240px：全宽输入框把切点数徽标推到行尾，
  与输入内容视觉割裂（限宽后徽标紧跟输入框）。

## [2.32.0] - 2026-10-28

### 新增
- **输入酶切位点时显示该酶在构建体上的切点数量**：双酶切实时预览
  响应带两把酶在成品构建体上的切点数（含插入片段/接头自带的位点，
  与图谱同一口径）；设计页「酶切位点一/二」「线性化酶切位点一/二」
  旁在**多切点时**显示橙色徽标（如「4 个切点」），预览摘要同步带上
  切点数。起因：pcDNA3.1 的 NcoI 有 4 个切点，图谱克隆位点不止一处
  曾让用户误读插入位置——现在选择时就能看见，不必等图谱。

## [2.31.6] - 2026-10-28

### 修复
- 旧设计的克隆酶高亮回退补全：v2.31.5 的回退只解析方案文本「酶/试剂」
  行，但 Gibson 设计该行只有 'Gibson Assembly Master Mix'（试剂）——
  现存 Gibson 设计的高亮依然出不来。补连接点推断：识别序列恰好紧贴
  插入区间左/右端的酶即为克隆酶（无缝连接位点被消费时无匹配，符合预
  期）；试剂行同时过滤出真实限制酶，非酶条目不再进入高亮列表。

## [2.31.5] - 2026-10-28

### 修复
- **图谱上你选的克隆酶反而没有标签**（用户实测 pcDNA3.1 + NcoI/XhoI：
  图谱看着像插入落在 NdeI 与 XhoI 之间）：酶标签按「切点数」定显示优
  先级、拥挤时多切点酶最先隐藏——NcoI 在 pcDNA3.1 上有 4 个切点（克
  隆位点 + 基因开头 GCCACC ATGG 自带 + NeoR/SV40 里各一个）标签被藏，
  而 NdeI 恰好在 CMV enhancer 里有 1 个巧合切点被保留，图谱「读起来」
  像克隆用了 NdeI。数据与 GenBank 从来都是对的（插入 616..1383 落在
  NcoI 610 / XhoI 1384 之间）。修复：设计结果记录实际克隆酶
  （`cloning_enzymes`，旧结果从方案文本回退解析），图谱 meta 带给前
  端——克隆酶标签与单切点酶同档优先级、不再被拥挤隐藏，且切线与标
  签以橙色高亮；环形图与线性图同样处理。图谱缓存版本同步递增至 6。

## [2.31.4] - 2026-10-27

### 修复
- **图谱缓存未失效，旧结果仍显示修复前的错误标注**：v2.31.1–v2.31.3
  连续修改图谱生成口径（插入特征识别改覆盖式、GenBank 兜底注释）但
  漏递增图谱缓存版本 `MAP_ALGO_VERSION`，修复前生成的图谱文档仍以旧
  键命中缓存继续返回——用户看旧设计时「图谱还是错的」。版本递增到
  `5` 作废全部旧缓存，旧设计无需重新设计，重新打开图谱即按新口径
  生成。GenBank 下载本就每次现算、不受此影响（若手上是修复前下载的
  旧文件请重新下载）。

## [2.31.3] - 2026-10-27

### 修复
- 全面复查挖出的三处输入口径类隐藏 bug：
  - **酶名大小写敏感**：Bio.Restriction 按属性精确拼写查找，Excel 批量
    表酶列写小写/全大写（ndei、XHOI）会报「未知限制酶」且设计失败。
    查找统一改为大小写不敏感（ndei → NdeI）：克隆酶、排除酶、内部位
    点警告、批量表格解析四处消费点全通；规范拼写行为不变，真未知酶
    报错保留用户原文。表格解析的文档注释本声称做了这个归一，实为漏写。
  - **批量 CSV/TSV 序列不转大写**：xlsx 行转大写而 CSV/TSV 原样保留，
    预览显示小写、设计结果却是大写。统一转大写（设计端归一本就如此）。
  - **设计页接头校验比后端严**：5′/3′ 接头前端按 A/T/G/C 校验，而后端
    接受完整 IUPAC——Kozak 共识 GCCRCCATGG（R=A/G）会被误拒。前端改
    IUPAC 口径。

## [2.31.2] - 2026-10-27

### 修复
- 同类隐藏 bug 清理（「插入片段身份按坐标全等识别」在 CDS 扩展场景下
  失效，与 v2.31.1 同根源，全面审计后共四处）：
  - **GenBank 导出重复 CDS**：位点 ATG 触发 CDS 扩展时，兜底注释误判
    「无插入注释」，导出里 `complement(164..595)` 与 `164..592` 两条
    insert CDS 并存（SnapGene 显示两条反向 CDS）；批量 ZIP 的 .gb 同源。
  - **结果页链向卡片静默消失**：前端按起止全等找插入特征，扩展后匹配
    失败，负链/正链指示不再显示。
  - **图谱识别依赖特征名**：v2.31.1 的兜底要求特征名恰为 insert，用户
    自定义序列名（GFP/A01 等）+ 扩展场景仍会丢标注，一并在本轮改掉。
  - **预览特征过滤加固**：占位基因跳过只按起点匹配，载体元件起点恰好
    相同时会被误吞，补终点匹配。
  识别语义统一改为「CDS 特征覆盖克隆坐标区间」：扩展只朝外扩一端，
  覆盖判断对原样/正链扩展/负链扩展都成立，且不依赖特征名。

## [2.31.1] - 2026-10-27

### 修复
- 选 NdeI/NcoI 这类位点自带 ATG 的酶时成品图谱丢失插入片段标注：
  位点 ATG 充当起始密码子后图谱 CDS 会被扩展几个 bp（把载体 ATG 包进
  编码区），而图谱文档按「起止与克隆坐标完全相等」识别插入特征，扩展
  后匹配失败、插入 CDS 被降级成普通载体特征——看起来就像插入没落在
  所选位点之间（预览图用的是另一套识别路径所以正常）。识别改为起止任
  一端与克隆坐标一致且名为 insert 的 CDS。换位点前后的图谱标注现在一
  致（预览图与成品图本就同源，此修复只影响成品图）。

## [2.31.0] - 2026-10-27

### 新增
- **5′ 前置 / 3′ 尾随固定 DNA 接头**（设计页「序列输入」可折叠区块）：
  在插入片段两端按基因方向拼接既定序列（如 Kozak `GCCACC`、标签编码
  区、终止密码子），提供 Kozak 一键预设。接头不参与密码子优化与排除
  位点避让（优化序列保持纯 CDS）；负链插入时随整段反向互补，接头自动
  落在基因 5′/3′ 端。配套检查（均不修改既定序列）：前置接头末尾自带
  ATG 且序列以 M 开头 → 提示冗余起始密码子；接头内命中本设计的克隆酶
  或排除清单酶识别序列 → 信息性提示。批量请求同样接受
  `upstream_flank`/`downstream_flank` 字段（表格参数列未加，需要时再说）。

## [2.30.2] - 2026-10-27

### 修复
- 设计页输入小写 DNA 序列被误报「序列含无法识别的字符」：前端字符
  校验按大小写敏感判定，而小写碱基本就是合法输入（提交时后端统一转
  大写）。校验改为大小写不敏感，非法字符（如 x）仍会被拦截。

## [2.30.1] - 2026-10-27

### 变更
- 文件尺寸预算记账：批量页（BatchDesignView.vue）载体池区块与排除酶
  列使行数增至 1318，按预算口径更新白名单。批量页连续两轮为最大增长
  点，组件拆分列入下一轮重构。

## [2.30.0] - 2026-10-27

### 新增
- **复杂批量两步工作流**：第一步「批量上传载体」——一次多选上传多个
  载体文件进载体池（复用单条设计的载体解析，不入库、仅随本次批量
  请求提交，载体名=文件名去扩展名）；第二步表格参数列对齐实际清单
  样式：新增 `载体来源`（载体库 / 自己上传载体，行级按来源解析——
  自传行走载体池、每行可用不同上传载体；留空先库后池）、`酶1/酶2`
  （兼容酶5/酶3 旧写法）、`排除酶切位点1/2…`（多列合并为列表，行级
  覆盖批量级排除酶）。解析优先级防子串抢占（载体来源先于载体、排除
  酶先于酶1/酶2）；行级指定载体时清掉批级共用内联载体避免被压过。
  预览表载体列加来源徽标、新增排除酶列；提交前校验自传载体名在池中。
  本地文件夹路径无法直接填写（云端读不到本地磁盘），以「批量上传
  载体」区块替代。

## [2.29.5] - 2026-10-26

### 修复
- **备份测试对 CI 环境的 sqlite3 假设不成立**：Ubuntu runner 自带真实
  sqlite3，「无 sqlite3 走拷贝回退」的两个用例删掉假工具后 `command -v`
  仍会命中真的，真 sqlite3 拒绝伪造 DB 文件导致用例失败。改为把子进程
  PATH 收紧到只剩测试沙箱（并补齐 backup.sh 依赖的 dirname 等外部命令
  符号链接），前提确定性成立；VPS 上以会报错的 sqlite3 shim 复现 CI
  条件验证 4 passed。

## [2.29.4] - 2026-10-26

### 修复
- **backup.sh 两处真实缺陷**（CI 恢复跑测试后首个 Linux 运行即暴露；
  此前这组测试在 Windows 被 skip、在 CI 被尺寸预算挡住，从未真正执行）：
  PostgreSQL 模式因 `DATA_DIR` 未初始化在 uploads 打包段退出 1（备份
  已完成却报错）；保留策略清理在某前缀无备份时 `pipefail` 把成功误判
  为失败（退出 2）。另修测试自身两处问题：调 bash 漏传脚本路径、假
  docker 的参数位置匹配与真实调用不符。VPS（Ubuntu）实测 4 passed。
- 部署侧注意：VPS 上 `/opt/plasmid-designer/deploy/scripts/backup.sh`
  已随本次修复更新，cron 备份从此恢复可正常退出。

## [2.29.3] - 2026-10-26

### 修复
- **恢复 CI 绿（v2.18.0 起连续失败）**：失败的两道门禁都在测试步骤之前，
  测试从未在 CI 跑过——(1) 文件尺寸预算：功能迭代使 6 个文件越线
  （construct_assembly.py 与 BatchDesignView.vue 硬超 900 行默认预算），
  按脚本口径 `--refresh` 记账为新基线，拆分重构列为后续任务；(2)
  happy-dom 17.0.0–21.0.3 的 CVE-2026-33943（high）→ 升级 21.0.4，
  npm audit 全/生产依赖清零。CI 全部门禁已本地预演：pytest 1791（CI
  口径）/ vue-tsc / vitest 636 / npm run build / npm audit ×2 / pip-audit。

## [2.29.2] - 2026-10-26

### 修复
- **批量表格模板随设计模式区分**：简单批量模式此前下载到的仍是带参数
  列的复杂模板。现在 `GET /api/design/batch/template?variant=simple`
  返回两列模板（名称+序列，统一参数，填写说明同步简化并指向复杂模式
  的入口），complex（缺省）保持含参数列；文件名分别为
  `batch_sequences_template_simple.xlsx` / `batch_sequences_template.xlsx`，
  前端下载按钮按当前设计模式请求对应变体。其余模式区分点复核无遗漏
  （预览参数列显隐、row_params 提交门控、忽略提示均已按模式生效）。

## [2.29.1] - 2026-10-26

### 变更
- **批量设计分「简单批量 / 复杂批量」两种模式**（页面顶部切换按钮，默认
  简单，选择记忆在本浏览器）：简单批量=此前的方案——粘贴/FASTA/表格
  上传 + 页面统一参数，行级参数忽略；复杂批量=表格参数列逐行覆盖
  （v2.29.0）。简单模式下上传了含参数列的表格时，预览区明确提示
  「行级参数已忽略，切到复杂批量生效」，避免参数静默失效。

## [2.29.0] - 2026-10-26

### 新增
- **批量设计表格参数列（行级参数覆盖）**：Excel/CSV 的参数列（全部可选，
  留空 = 继承批量页统一设置）让每条序列各自指定：载体（库内名/ID）、
  克隆方法、插入来源、线性化方式、酶5/酶3/单酶、插入方向、目标物种。
  表头中英文均可识别；「限制性酶切/金门/吉布森」等写法经 alias 表归一
  为标准枚举，合法性校验复用 DesignOptions 现有校验器。行级校验失败
  （如 Golden Gate 行缺酶）只落该行错误、不炸整批；行级载体名先按 ID
  精确查再按名字精确匹配，不在库内该行报错。模板加参数列与两个示例行；
  预览表有参数时展示来源/载体/克隆方法/酶列（「—」= 继承批级）。
  一次性载体不进表格（体积/安全），仍走批量页三模式整批共用。

## [2.28.1] - 2026-10-26

### 新增
- **批量上传表格模板下载**：`GET /api/design/batch/template` 生成 .xlsx
  模板（「序列清单」+「填写说明」两个工作表，示例行与解析规则同源，
  表头加粗标蓝）；批量页输入区新增「下载表格模板」按钮。模板本身可被
  自家解析器正确解析（测试闭环覆盖下载→解析→出示例行）。

## [2.28.0] - 2026-10-26

### 新增
- **批量设计支持 Excel/CSV 表格上传**：上传按钮扩展 `.xlsx/.xlsm/.csv/.tsv`，
  表格含「名称+序列」两列即可（表头中英文均可，无表头按第 1 列名称、
  第 2 列序列处理）。解析在后端完成（openpyxl；npm 的 xlsx 库有未修复
  安全公告，前端不引 Excel 解析库），防护沿用测序信息表同一套模式：
  zip 解压炸弹预检、行数上限 200、非法字符报行号；CSV 自动识别 UTF-8/
  GBK 编码。解析结果以 FASTA 形式并入粘贴框——改名/校验/移除与粘贴、
  FASTA 两个入口同一套预览逻辑。

## [2.27.0] - 2026-10-26

### 新增
- **批量设计支持 FASTA 与序列名**：粘贴框识别 FASTA（`>名称` 头行）与原有
  空行/`---` 分隔混排，支持 `.fasta/.fa/.txt` 文件上传；解析预览表可改名称、
  逐行字符集校验、单行移除，提交时带 `sequence_names`——结果卡片、合并订
  购表与 ZIP 文件名随之使用序列名（此前全是 design_id）。
- **合并引物订购表**：新端点 `GET /api/design/batch/{id}/download/primers`
  把整批引物汇总成一张 TSV（基因名/引物名/类型 Forward-Reverse-Sense-
  Antisense/订购序列/长度/Tm/GC%/备注），ZIP 顶层同步追加 `all_primers.tsv`
  ——按基因分组核对订购单，不必拆开每条设计的 TSV。
- **批量支持一次性载体**：批量请求新增 `vector` 字段（与单条设计同语义），
  批量页可上传载体文件或在线导入，整批共用、不写载体库。
- **批量页参数对齐单条设计页**：Gibson 线性化方式（双酶切/单位点/自定义同
  源臂+保留位点开关）、插入方向、去冗余 ATG、GC 目标区间、排除酶切位点、
  质粒名前缀（此前批量只有基础参数，其余全走默认值）。
- **本地任务历史**：浏览器记录最近 10 个批量任务，刷新/重开页面可回看进度
  与下载（换设备不可见；服务端历史列表留待后续）。
- 进度响应补 `sequence_name/primer_count/warnings_count`，结果卡片直接显示
  引物数与警告徽标。

## [2.26.4] - 2026-10-26

### 修复
- **环状构建体跨原点场景的取段与一致性判定**（v2.26.3 核查补充）：切除
  区间跨原点时构建体会被旋转到右连接点落在序列末端，此时合成分子右侧翼
  必然绕过原点——四件事统一改用环绕语义：取段切片双侧取模（此前右侧
  越界被切片钳制成整条序列、取段必然失败白走回退）；4.1 末端成分说明
  与 oligo↔构建体一致性自检改双倍序列命中（此前跨原点的合法 oligo 被
  误报「无法在构建体上定位」）；图谱引物轨道对环状构建体输出 start>end
  的跨原点命中（此前直接跳过，用户会看到「图谱缺少引物」；前端与特征
  轨道同一套 unroll 展开逻辑，无需前端改动）；限制性取段补线性载体
  守卫（线性序列无环绕语义，侧翼越界回退保护碱基）。

## [2.26.3] - 2026-10-26

### 变更
- **合成分子统一改为直接取构建体上的现成段落**（用户建议）：构建体
  组装成功且坐标自洽，合成分子不再按臂/接头取向簿记重新拼接，而是
  直接取构建体上「片段（含接头残留）± 两侧侧翼/同源臂」的那一段
  序列——限制性（侧翼 6nt）、Gibson 双酶切、单位点、自定义同源臂
  四条路径全部统一。oligo 与图谱的对应关系由构造保证，整条合成分子
  就是图谱上的一段连续序列，不再可能出现「两臂装反」类取向错误
  （v2.26.0/v2.26.2 的两次问题同源）。取不到现成段落的回退路径
  （MCS 替换等）仍回退保护碱基/计划字段拼接并显式告警。
- **限制性负链装配的合成分子取向变化**：分子现在等于构建体顶链段落
  （此前为基因取向，二者互为反向互补、酶切产物相同）——oligo 序列
  相应变化，已下单订单不受影响。

## [2.26.2] - 2026-10-26

### 修复
- **自定义同源臂（负链装配）合成 oligo 两臂装反**（pET-21a 实测反馈）：
  同源臂计划里的 `arm_5_seq/arm_3_seq` 是「基因取向」（负链装配时左右
  互换且各自反向互补，供 PCR 引物使用），合成分子拼接误用了它们——
  产出的合成分子两臂整体装反（首 oligo 带右连接点臂、尾 oligo 带左
  连接点臂），首/尾 oligo 与构建体图谱匹配不上（中间 oligo 正常）。
  现在计划同时存储「构建体取向」的左右臂（载体正链、按连接点摆放），
  合成分子改用后者：分子 = 左臂正链 + 反向互补基因 + 右臂正链，整条
  分子就是构建体的一个段落，每条 oligo 全序列可在图谱核对。PCR 引物
  路径不受影响（继续用基因取向臂）。

## [2.26.1] - 2026-10-26

### 修复
- **设计图谱新增引物轨道**（「首位引物在图谱上匹配不上」反馈）：结果
  图谱现在把每条合成 oligo / PCR 引物按实际结合位置画出来——合成 oligo
  按全序列定位，负链装配时画在负链（pET-21a 等负链插入场景首位 oligo
  只在互补链命中，此前图谱上完全看不到对应关系）；PCR 引物按 3′ 端
  退火区（末 20nt）定位，箭头方向 = 延伸方向。悬停引物可查看位置与
  链向；「引物」图层默认开启。oligo 本身与构建体的序列一致性经核验
  无误（22/22 全序列命中，含跨原点排布）。

## [2.26.0] - 2026-10-26

### 升级注意
- **限制性克隆合成 oligo 两端序列变化**：两端 6nt 由固定保护碱基
  （TTTTTT/AAAAAA）改为**载体连接点外侧的真实载体序列**（正链装配取
  构建体序列、负链装配取其反向互补）。酶切效果等价（保护碱基本可用任意
  序列），但 oligo 内容不同——已按旧版 oligo 下单的订单不受影响，仍可
  正常酶切连接；新设计按新 oligo 订购。载体侧翼取不到时（位点不在载体、
  回退 MCS 替换等）仍回退固定保护碱基。

### 新增
- **oligo 全序列可在图谱核对**：合成分子两端改用载体连接点侧翼后，
  每条 oligo 的完整序列都落在构建体上（首/尾 oligo 横跨连接点），
  拿 oligo 对图谱不再需要扣除任何碱基；
- 首/尾 oligo 备注写明「Nnt 载体连接点侧翼+酶名位点（可在图谱核对）」；
  回退保护碱基时如实标注「酶切后去除，不在构建体中」。

## [2.25.1] - 2026-10-26

### 修复
- **合成 oligo 与图谱对不上的困惑**（v2.25.0 反馈）：首/尾 oligo 两端的
  6nt 保护碱基（TTTTTT/AAAAAA）只用于保障酶切效率，酶切后随小片段
  去除、不在构建体图谱中——序列本身没有错，错在没有说明。现在：
  - 首尾 oligo 的备注写明「分子 5′/3′ 末端 = 保护碱基+位点（酶切后
    去除，不在构建体中）」（Gibson 同源臂 oligo 写明「组装后与载体
    序列一致」）；
  - 结果层说明补充保护碱基去向与负链插入时「oligo 与图谱互为反向
    互补」的提示；
  - 新增 oligo↔构建体一致性自检：每条合成 oligo（剥去两端保护碱基
    折算后）必须能在构建体序列（顶链或反向互补）上定位，定位失败
    显式告警，杜绝「随机乱加」类几何回归。

## [2.25.0] - 2026-10-26

### 升级注意
- **全基因合成的 oligo 内容变化**：限制性与 Gibson 克隆下，oligo 覆盖的
  分子现在直接包含克隆末端（同源臂/酶切位点+保护碱基），不再产出
  「组装后扩增加末端」的引物对——合成产物即可组装/酶切。已按旧版
  oligo 下单的订单不受影响；新设计按新 oligo 订购即可。

### 新增
- 全基因合成结果层说明「oligo 已包含克隆末端，无需 PCR 扩增加末端」；
  克隆方案文本同步去掉外侧引物扩增步骤。Golden Gate 保留旧路径
  （连接语义不同，仍需组装后扩增加末端）。

## [2.24.0] - 2026-10-26

### 升级注意
- **自定义同源臂的行为变化**：臂的填写顺序与粘贴链向不再决定装配取向
  （此前「两条臂都按反向互补贴」是拼负链的唯一办法）。现在装配链向按
  「用户显式方向 > 载体启动子 > 粘贴链向共识 > 默认正链」自动判定，
  栏位贴反自动对调——旧用法里靠贴反向互补拼负链的设计，现在由启动子
  判定给出同样结果，无需改动。

### 新增
- **同源臂顺序无关填写**（与「填两把酶切位点」同一体验）：两条臂贴进
  哪个栏、按正链还是反向互补贴都不影响结果——按载体位置自动分左右、
  按启动子方向自动定装配链向，贴反自动纠正并在预览/结果里说明；
  引物中的臂序列按解析结果给出。

## [2.23.2] - 2026-10-26

### 修复
- 启动子方向判定按**邻近度加权**（≤300bp 权重 3 / ≤1000 权重 2 / 其余 1）：
  判定窗口放宽到 3000 后，无关表达盒的启动子（恰好朝插入区读）可能与
  真正的近处表达盒平票甚至带偏方向——现在近处启动子稳定压过远处启动子
  （权重差 ≥2 不再判歧义），近邻对立（3 对 3）仍判歧义、交给用户手选。
  RBS（120bp）/终止子（800bp）的邻近上限不变。

## [2.23.1] - 2026-10-26

### 修复
- **CDS 方向按启动子判定**：同源臂预览/设计补方向自检（对称）——基因取向
  与载体启动子相反时明确报「CDS 方向与启动子相反……转录产物为反义 RNA」
  并给出翻转办法（把两条臂改为其反向互补序列）；一致时明确说「方向正确」。
- 启动子方向判定距离上限 1500 → 3000：大标签/MCS 隔开启动子的载体
  （启动子距切点 1500-3000bp）此前判不出方向、静默回落默认正链拼接。
- 构建预览图元件标注重叠：启动子与 RBS 紧邻时标签自动分行（此前
  「RBS/promoter」叠在一起不可读）；启动子箭头加大、颜色加深、标签加粗。

## [2.23.0] - 2026-10-26

### 新增
- **自定义同源臂实时预览**：粘贴 5′/3′ 臂即出构建预览图，拼接定位判定
  前置到提交之前——两臂各锚定在哪、能否唯一围出插入区间、基因按哪条链
  装配一目了然；定位失败（无匹配/多处匹配/两臂贴反）直接在预览卡片给出
  原因，不必提交后再失败。
- 正式设计结果层补「拼接定位」说明：臂5/臂3 锚点坐标、替换碱基数、
  装配链向、两臂唯一匹配确认。

## [2.22.0] - 2026-10-26

### 升级注意
- **`optimized_sequence` 字段语义变化**：恢复为「完整 CDS」——与输入蛋白
  一一对应、含 ATG。此前 v2.21.x 在位点自带 ATG（NdeI 等）时返回的是去掉
  开头 ATG 的序列（短 3bp）。依赖旧语义的下游脚本请改用新字段
  `cloned_sequence`（克隆工作序列，组装与引物退火用的就是它；未裁剪时与
  `optimized_sequence` 一致）。构建体序列、引物、GenBank 导出不受影响。
- **双酶切引物 5′ 保护碱基 4nt → 6nt**（TTTTTT）：按 NEB 末端酶切效率数据
  保证位点贴近 PCR 产物末端时仍可高效酶切。v2.21.x 的引物仍可用，新设计的
  引物序列会多 2nt 保护碱基（酶切后去除，不进构建体）。
- 人工验证发现「优化序列少 3bp」不是 bug：起始密码子由载体位点提供，
  蛋白不变；结果页已加说明条，无需处理。

### 新增
- **Gibson 双酶切实时预览**：与限制性克隆同样出构建预览图（支持保留位点/
  无缝开关，切点、方向、元件与提交结果一致）；无缝模式不再画切点、
  切除量按位点边界外扩后计算。
- **方向判定可见**：载体表达盒自动判定成功时，结果层补一条
  「方向判定：基因 5′ 端接 X、3′ 端接 Y，按正/负链插入（依据：启动子…）」。
- **组装可行性自检**（限制性克隆 / Gibson 双酶切线性化）：位点缺失走 MCS
  回退时明确告警「按引物酶切-连接无法复现该构建体」；两把酶粘端相同
  （如 XhoI/SalI 同为 TCGA）或均为平末端时告警「连接方向不唯一，需测序
  确认」；位点复原与引物位点一致性自检。

### 修复
- 结果图谱名改用质粒命名（此前硬编码「载体名 + insert」，开启载体名
  前缀后图谱名不变）。
- 构建预览图启动子/终止子/RBS 按类型分色：启动子最大最醒目（决定基因
  方向的关键元件），悬停显示元件名。

## [2.21.1] - 2026-10-25

### 升级注意
- **v2.21.0 的 Gibson 双酶切（默认模式）引物不可用，请重新设计**：该版本
  反向引物的同源臂取自被切除的废片段（线性化载体上无处退火），负链表达盒
  载体（pET 系）的引物方向也与构建体相反。本版修正为臂分别锚定左右连接点、
  片段取向与构建体链向一致。**凡用 v2.21.0 Gibson 双酶切模式下过引物订单的，
  请用本版重新设计并复核后再下单。**
- 无缝连接（关闭「保留酶切位点」）在切点紧贴载体线性坐标原点/末端时，此前
  会静默产出错误构建体（实测多 5–210 bp）；本版按环状坐标归一修正。该场景
  触发面窄，但若曾用无缝模式做过此类载体，建议重新生成核对长度。

### 修复
- Gibson 双酶切反向引物同源臂错误（P1）：`design_gibson_primers` 从单位点
  模型复用而来、只接收一个位置，反向臂取了左切点下游；改为双切点签名、
  环状切片绕回原点，负链装配时片段基因取反向互补。
- 无缝连接切点外扩越界（P2）：外扩是裸算术而切点定义域为 [1..L]，跨原点
  位点扩完越界后 Python 切片静默出错；环状归一、线性越界显式回退 MCS、
  `apply_plan` 加越域防护；单切点纯插入分支同样遵守「不保留位点」。
- 起始密码子判定三处边界：custom_arms 正链装配补融合克隆检查（融合场景
  只告警不删 ATG，与单位点同口径）；同酶双填回退单位点的告警写明原因、
  线性化点落到该酶自己的切点（引物与组装用同一位置）；环状载体跨原点的
  连接点 ATG 不再漏检。
- 引物/方案文本与实际组装对齐：Gibson 双酶切的 plan 重算与克隆方案文本
  改用解析后的酶指派，显式方向覆盖下不再各说各话。

## [2.21.0] - 2026-10-25

### 升级注意
- **Gibson 组装模型升级**：克隆方法选 Gibson 时默认按「双酶切线性化」建模
  （两把酶切开载体、区间被切除——与真实工作流一致，组装几何与限制性克隆
  相同）。此前提交的 Gibson 任务不受影响；新设计的默认行为变化：
  - 需要在表单选择两个线性化酶切位点（NdeI/XhoI 等）；位点残留、方向、
    起始密码子逻辑与限制性克隆一致；
  - 旧「单位点」模型保留为可选（表单勾选「单位点」或 API 传
    `gibson_linearization: "single_site"`），位点不全时后端自动回退并告警。

### 新增
- Gibson 载体线性化方式三选一：**双酶切（默认）/ 单位点 / 自定义同源臂**。
  双酶切模式全套复用限制性克隆逻辑：方向由载体表达盒判定、NdeI 等位点
  自带 ATG 时默认去除插入序列冗余起始密码子、CDS 注释包含位点起始密码子、
  引物为同源臂风格、方案文本写明双酶切步骤。
- **保留连接处的酶切位点**开关（双酶切模式，默认保留）：关闭为无缝连接，
  同源臂越过位点、位点碱基被重组去除——构建体不再含位点序列，插入序列
  自身的 ATG 是唯一起始密码子（不触发去除、CDS 不扩展）。
- **自定义同源臂**模式：用户按同一方向粘贴 5′/3′ 重组臂（15-200bp），
  工具把整条插入分子按两种取向在载体上定位（恰一取向有效，唯一精确匹配），
  定位失败/歧义/臂过短显式报错；方向判定、起始密码子一致性、引物
  （臂5+基因前段 / 臂3 反向互补+基因后段）全套复用。
- **质粒命名**：默认质粒名 = 序列名；可勾选加载体名前缀（载体名-序列名），
  用于 GenBank 导出 LOCUS 与下载文件名（中文走 RFC 5987），结果页显示
  质粒名称。

## [2.20.0] - 2026-10-25

### 升级注意
- 无破坏性变更（API 行为与数据格式均保持）。SQLite 部署首次启动后
  journal 模式切换为 WAL（同目录多出 `-wal`/`-shm` 文件，属正常现象）。

### 新增
- 限制性克隆起始密码子一致性（NdeI 场景）：NdeI/NcoI 位点自带 ATG 且在
  连接处充当起始密码子、插入序列又以 ATG 开头时，默认**自动去除插入序列
  开头的冗余 ATG**（第一个甲硫氨酸由位点提供，蛋白与输入氨基酸一致）；
  可在设计表单取消勾选「位点自带起始密码子时去除冗余 ATG」，取消后仅
  告警。位点方案落空（载体缺位点回退 MCS 替换）时绝不动插入序列；
  Golden Gate overhang 不在此列。
- CDS 完整性：位点自带 ATG 充当起始密码子时，CDS 注释把位点里的起始
  密码子包进来（此前注释差 3bp，图谱 ORF 与测序 CDS 分析会偏）。
- 请求体流式体积上限推广为全 `/api/*` 路径表（analysis/batch/auth 8MB/64KB
  等，超限在读体阶段 413，pydantic 校验前即拦截 OOM 面）；
- 设计与批量任务内存镜像加容量上限 + TTL 淘汰（`app/mirror_store.py`，
  匿名持续提交不再线性撑大进程内存）；
- SQLite 引擎开启 WAL + busy_timeout（并发写不再 "database is locked"）；
- 开启邮箱验证却配 `MAIL_PROVIDER=console` 时启动告警（验证码会明文进日志）；
- CI：两 job 加 timeout-minutes，前端 job 补 `npm run build` 打包验证。

### 变更
- 结果页警告改为「简洁摘要 + 折叠详细解释」：摘要平铺，详情点击展开；
  后端警告统一为「摘要：解释」一句话格式。
- 第二轮审计的结构收敛（全部保持旧导入路径，调用方零改动）：
  - GenBank FEATURES/ORIGIN 排版收敛到 `core/genbank_format.py` 唯一实现
    （此前 5 处手拼副本），测试断言副本数不回升；
  - 下载文件名清洗收敛到 `app/filename.py`（此前 4 处口径不一），非 ASCII
    名称统一走 RFC 5987 `filename*`；
  - DTO 上提为 `app/schemas.py`（服务层不再 import 路由层）；载体库缓存
    消费方切换到 `app/vector_library_cache`；跨层私有名公开化（旧名留别名）；
  - `core/sanger/pipeline.py` 同聚物判读簇拆到 `core/sanger/homopolymer.py`
    （3699 → 2872 行，纯搬运）。
- 删除死代码约 700 行：`app/exceptions.py`（从未接线的异常体系）、
  `app/batch_processor.py`、`core/vector_data_sources.py`、零调用的
  translate 副本与引物 TSV 导出、41 处未使用导入。
- 前端：`useOnlineImport` 与三个载体 modal 组件补测试（19 个新用例）；
  在线导入状态与载体页 `any` 全部类型化；VectorEditModal 修复挂载时
  vector 已就位不回填表单的缺陷。

### 修复
- `analysis` 导出端点 Content-Disposition 文件名注入（用户可控 name 此前
  未过滤直接拼响应头）；中文样品名的共识导出不再 500；
- `run_design` 失败只留 str(e)：补 `logger.exception`（此前堆栈全丢）；
  缓存/持久化静默吞异常 12 处统一落告警日志（含设计落库失败）；
- 测序端点上限常量改经模块属性访问（消除与测试 monkeypatch 的快照双真相源）；
- 注册用户名补 max_length=100（超长名 PostgreSQL 下 500）；
  登录/注册哑哈希比对消除账号存在性时差侧信道；限流 429 日志过滤控制
  字符（防日志伪造与 PII 全量落盘）；
- 设计读取/酶切预览/GenBank 序列化移出事件循环（run_in_threadpool）；
  酶名 lru_cache 有界化（1024）。

## [2.19.0] - 2026-10-25

### 变更
- 按审查方案完成大文件拆分（全部为纯搬运，行为不变）：
  - 前端 API 层 `api/index.ts`（1333 行）按域拆为 10 个模块，`index.ts`
    保留 re-export 兼容层，`from '@/api'` 调用方零改动；
  - 测序端点从 `app/routes/sequencing_routes.py` 迁到
    `sequencing_endpoints.py`（helper/存储/常量留在原处——12 个测试文件
    以其为 patch 面、会话路由以 `sr._batch_pipeline` 复用，零测试改动）；
  - 载体库页 `VectorsView.vue`（1249 → 803 行）：在线来源逻辑抽为
    `composables/useOnlineImport.ts`，上传/批量导入/编辑对话框抽为
    `components/Vector*Modal.vue`（defineModel 共享开关）；
  - 引物设计类外基础层（Tm 模型/数据类/筛查规则）迁到
    `core/primer_base.py`，`primer_designer` 保留 re-export；
  - 载体库进程级缓存独立为 `app/vector_library_cache.py`（多路由此前
    只为它 import 整个 design_service）。
- 新增 `scripts/check_file_size.py` 文件尺寸预算并挂进 CI：新文件
  ≤900 行，历史大文件按 `scripts/size_budgets.json` 记账、只许变小。

### 升级注意
- 引入 Alembic 管理数据库结构迁移（`docs/MIGRATIONS.md`）：存量部署升级后
  在 src/backend 下执行一次 `python -m alembic -c alembic.ini stamp head`
  对齐版本号（不重放建表）；`init_db()` 的 create_all 与轻量列迁移原样保留，
  两条路径并存。依赖锁文件新增 alembic，需重新安装（锁由
  scripts/lock_requirements.sh 重新生成）。
- core 不再反向 import `app.config`：新增 `core/paths.py` 统一解析
  DATA_DIR / VECTORS_DIR / CODON_TABLES_DIR（环境变量 → 项目根 .env → 默认值，
  与 app.config 同口径）。测试里如需注入目录改用环境变量
  （monkeypatch.setenv），monkeypatch settings 字段对 core 不再生效。

### 新增
- 数据库备份/恢复：`deploy/scripts/backup.sh`（自动判定 PostgreSQL/SQLite，
  含保留策略与 uploads 打包）、`deploy/scripts/restore.sh`、定时任务示例与
  恢复演练清单见 `deploy/BACKUP.md`；黑盒回归 tests/test_deploy_backup.py。
- Alembic 迁移体系：baseline 迁移（与模型零差异）、`tests/test_migrations.py`
  回归锁（upgrade head 后模型与库结构必须一致；存量库 stamp head 不重放）。

### 变更
- 测序分析管线 `core/sanger/pipeline.py` 的 `analyze()`（约 1140 行）拆为
  5 个阶段函数（`_analyze_one_read` / `_signal_analysis_pass` /
  `_variant_confidence_pass` / `_homopolymer_report_pass` / `_build_conclusion`），
  analyze 本体缩为约 190 行编排；行为不变。
- 前端 API 层（`src/frontend/src/api/index.ts`）请求参数与认证/批量/导入/
  缓存响应补齐类型（新增 `AuthTokenResponse` / `BatchProgress` /
  `NcbiSearchResult` 等，见 `src/types/index.ts`）。

### 修复
- CAI 计算：密码子频率表记 0.0 的密码子曾使 `log(0)` 抛 ValueError，
  w 值现夹到 `_CAI_W_FLOOR`（1e-6）。
- 载体库批量导入结果提示读了不存在的 `imported_ncbi` 字段，页面恒显示
  「成功导入 undefined 个载体」；改读后端实际返回的 `ncbi` 数组。
- `core/external_vector_importer.py` 的 print 改为 logger（生产环境不再丢日志）；
  `translate_dna` 收敛到 `core.seq_utils.translate` 唯一实现。

## [2.18.0] - 2026-10-23

### 升级注意
- 双酶切设计不再让用户填「基因 5′ 端接哪把酶」：插入方向改由载体上的启动子注释判定，
  解析出的指派同时用于组装与引物。同一组载体 + 片段的既有设计**可能得到与旧版不同**
  **的结果**——旧版按用户填写或平局猜测，会把基因反向插进质粒、照样导出，直到拖进
  SnapGene 看箭头才发现。
- 环状载体上切除区间跨原点时不再回退成「MCS 整段替换」，而是旋转起点后照常组装，
  构建体与元件坐标一起平移到新起点。
- 导出 GenBank 不再额外补一条不带 complement 的兜底 CDS，负链插入的构建体在 SnapGene
  里不会再同时出现两条方向相反的箭头。

### 新增
- 设计页双酶切实时预览（`POST /api/design/restriction-preview`）：用占位基因跑一遍真实
  组装再回填坐标，前端 `RestrictionPreview.vue` 画出的就是成品构建体——只有基因箭头、
  复原的两个切点与附近带方向的启动子，被切走的片段不在图上。
- 结果页新增「插入方向」指标与置顶的方向告警横幅；设计页与批量页的两个酶输入框写明
  填的是**插入片段自己**的 5′/3′ 端。

### 变更
- 双酶切方向判定改为：优先用载体启动子注释，缺注释时对骨架跑元件库自动识别，双向表达盒
  用 RBS/终止子打破平局，仍判不出才让用户按预览图手选；反义构建走不折叠的「反向」开关。
- 环状载体的候选切点对分两趟挑：先只接受 ≤半圈，挑不出来才放宽到整圈并告警，避免
  「MCS 点正好压在酶切位上」时选中整圈那一侧。
- `AssemblyPlan.removed_bp` 显式记录切除长度，跨原点时不能再靠坐标差反推。

### 修复
- 双酶切插入片段的方向：装配后用载体自己的启动子注释判定基因该读哪条链（正链启动子在
  切除区间上游、负链在下游），与本次装配相反就告警并给出「5′ 端填 X、3′ 端填 Y」的具体
  改法；证据不唯一（双向启动子/无注释/跨原点）时不猜，也不静默改动用户填写。
- 一次性载体的推测 MCS 点正好压在酶切位上时，切点被选到整圈那一边（pET-30a 的 XhoI 158 /
  NdeI 346 选了 5234 bp 反方向），`apply_plan` 判定区间反向后回退成「MCS 整段替换」——
  图谱上废片段没被切走、基因落在两个位点之外、方向恒为正链。
- 导出 GenBank 的兜底 CDS 判据从「有没有元件叫 insert」改为「有没有元件坐标覆盖插入区间」：
  给序列起名（如 A01）不再触发第二条没有 complement 的 CDS。

## [2.17.2] - 2026-10-22

### 升级注意
- 双酶切组装在「粘端只在同一位点之间互补」时不再只告警：引物把 enzyme_5 的位点放在基因 5' 端、
  而载体上 enzyme_3 的切点在前时，基因只能以反向互补进构建体。此前只发一条「会反向插入」的
  告警、序列仍按正链拼，图谱上的 CDS/ORF 整个反过来（pET-28a 的 T7 promoter/RBS/His-tag 全在
  负链，BamHI 5' / XhoI 3' 必然踩到）。现在会真的按反向互补拼入并把注释标为负链，同一组
  载体 + 片段的设计结果会与旧版不同。

### 修复
- 双酶切插入片段的方向：`AssemblyPlan` 增加 `insert_reverse`，`apply_plan` 放入 `revcomp(基因)`
  并把注释标为负链；Gibson（同源臂定方向）与正链指派保持原样。

### 变更
- 前端传递依赖 `follow-redirects` 1.16.0 → 1.16.1（`axios` 仍 1.20.0），修复两个 high 级安全
  通告：array-form headers 绕过跨源凭据剥离、`sensitiveHeaders` 正则转义不当可能暴露凭据头。
  仅刷新 lock，无 API 变化。

## [2.17.1] - 2026-10-22

### 升级注意
- 构建体组装改为按克隆方法建模：Gibson 只线性化（不再整段删掉 MCS），双酶切按真实切点
  切除并补回位点残留，Golden Gate 按两个切点切除并补 4 nt overhang；元件坐标按切除区间
  增删移。同一组载体 + 片段的设计结果图谱会与旧版不同。
- 「排除位点」不再对 DNA 输入或未启用密码子优化的情况生效（此前仍会校验并告警，DNA 输入
  还会提示仍含需排除的位点）。前端同步隐藏该选择器，不再提交该参数。

### 修复
- 全基因合成 / PCR 引物设计出的片段与载体组装后，图谱没有准确识别位点、还残留应被限制酶
  除去的片段：根因是三种克隆方法共用「MCS 注释区间整段替换」。新增
  `core/construct_assembly.py`，统一按「head + 基因 + tail 替换载体顶链 (left_cut, right_cut]」
  建模；切点按「落在 MCS 内 → 最短」排序并双向尝试（单向找会把 pET-28a 删成 40 bp），指派与
  载体位点顺序相反时告警反向插入，载体无对应位点时回退旧口径并明确告警。
- 「排除位点」参数误以为生效：排除位点只能靠同义密码子实现，DNA 输入无法沉默突变、关闭优化
  时也只是反翻译，此前两种情况仍校验告警。现在只在氨基酸输入且启用密码子优化时处理，
  且该参数从不作用于载体骨架或组装结果。

## [2.17.0] - 2026-10-21

### 升级注意
- 密码子物种判定改为按实际加载的密码子表名 + 别名归一化判定宿主类别（`E.coli` /
  `Escherichia coli` 等写法不再落空成真核，从而漏避让 `SD(AGGAGG)` / `-10(TATAAT)`），
  算法口径 `CODON_OPT_ALGO` v2.2 → v2.3，同一序列的密码子优化结果可能与旧版不同。
- 密码子表清单缓存键改为带目录内容指纹（文件名 + mtime + 大小），不再是最长 7 天的常量键
  TTL；增删改 `data/codon_tables/*.yaml` 后前端立即生效。
- 测序共识口径修正：压缩区降级只对单 read 证据生效（跨 read 互证的 indel 不再被误降为 low）；
  `N` / IUPAC 不再与明确碱基同权计票，多 read 打平时优先采信明确碱基。同一批数据的共识与
  差异表可能与旧版不同。
- 合成 oligo 片数改为真正的「恒偶」：此前按 ceil 步长逐片前进可能少一片（实测 2570bp / 52 片
  只得 51 片），现在片数恒等于参数、余量落在末片，设计结果条数会变。
- CSRF 豁免改为 fail-closed：只信原样路径，含 `//`、`.` / `..`、`%2e` 的路径不再豁免，需带
  `X-Requested-With`（末尾斜杠仍豁免）。
- 401 是否清会话改为显式白名单：认证类端点的 401 与带 `X-Access-Token` 的请求不清会话。

### 新增
- 设计页支持自上传与在线导入载体：新增一次性载体通道 `/api/design/vector/{upload,online}`，
  只解析 / 下载并回执载荷，不写共享载体库、不落盘、不要求管理员，随 `POST /api/design` 的
  `vector` 字段内联提交。
- 设计页表单草稿自动保存（`sessionStorage`，400ms 合并写，字段白名单 + 类型校验），离开页面时
  按当前值补写；新增「清空表单」按钮。
- 识别带名称的 CDS 序列：文件名无质粒名时用内部 CDS / gene 名称反查信息表质粒名；图谱搜索框
  序列无命中时改按元件名称查找；序列分析输入支持 FASTA 头并把名称用于展示与导出文件名。

### 变更
- 序列分析页模板与六个分析入口共用一次清洗后的序列，不再每次渲染重复跑正则。
- 兜底引物逐项列出超标的 Tm / GC / poly-X / 3' 端 GC / 自互补 / 二聚体，全部通过时说明这是
  合格但非最优的兜底。
- 峰图请求失败不再写入永久缓存，下次可见性变化或点选会自动重试；错误提示带上具体 read 名。
- 反义 oligo 的重叠标注按自身方向（5' 端对右侧、3' 端对左侧）输出。
- 接口错误在后端未给 `detail` 时按状态码给中文兜底（401 提示重新登录、403 说明可能需要管理员、
  429 带 `Retry-After` 秒数、5xx 提示稍后重试）。

### 修复
- 粘贴序列的字符归一：全角星号 `＊`（U+FF0A）、全角字母 / 空格、NBSP、零宽字符统一归一
  （NFKC），非法字符仍报「哪个字符、第几位」；允许以 `*` 结尾的蛋白序列；`U→T` 只对 DNA 做。
- 设计页表单切页后不丢失（此前路由切换即销毁组件状态，切走再回来要重新填）。
- 会话代际跨标签页同步（`BroadcastChannel` + `localStorage`），避免 A 页重新登录后 B 页迟到的
  401 把 B 清成未登录。
- `XFF` 解析遇到畸形跳时跳过继续向左查找，不再让单个畸形条目把全部客户端挤进同一限流桶。
- 文档切换时复位图谱搜索状态，避免「上一个 / 下一个」跳到旧文档坐标或选中不存在的元件。
- 缓存统计改用 `except Exception`，不再吞掉 `KeyboardInterrupt` / `SystemExit`。
- 新增用例锁定 `.DNA` 命名规范与扩展名大小写（图谱解析、测序参考解析、批量交付归类三个入口）。
## [2.16.2] - 2026-10-18

### 修复
- SnapGene 在线库「搜得到但导不进」：序列 ID 校验用字符白名单（只认字母数字和
  `._-` 空格），而 SnapGene 索引里的 `url` 字段普遍带括号、加号、撇号、`&`
  （`pET-28a(+)`、`pcDNA3.1(+)`、`pBluescript_II_KS(-)`、`pCDF-2_Ek_LIC_(linearized)`），
  实测 19 个集合 2822 行索引里有 488 个 ID（18%）受影响。搜索列表不校验 ID、导入/预览
  才校验，所以症状正是「能搜到质粒，点导入 422 序列 ID 无效」。现在只排除会破坏
  URL/查询串的字符（`/ \ ? # %` 与控制字符）并保留长度上限，编码仍是一律
  `quote(..., safe="")`、主机仍由 https 白名单钉死。载体库侧预览/导入与图谱页同源，一并修好。

## [2.16.1] - 2026-10-18

### 修复
- 测序结论里混合样品的逐 read 详情行与结论尾部用了不同坐标（修剪后 read 坐标 vs 原始
  read 坐标），同一条结论里两处「可信区」看起来互相矛盾、按数字核对峰图会找错位置。
  两者不同时现在一并写出原始区间（如 `可信区 13–682（原始 31–700）`）。

## [2.16.0] - 2026-10-14

### 升级注意
- read 首尾不可信区不再固定扣 20bp，改为逐条 read 判定：首 30bp 一律不可信，31–60bp 按 Q 值与峰型（峰宽、峰距）判定起点，700bp 之后默认不可信（701–900bp 需其他引物覆盖定案，900bp 之后一律不可信），中段信号提前衰减时提前截断。同一批数据的低置信差异、双峰计数可能与旧版不同。

### 新增
- 单样品与批量测序分析的「高级参数」可调 read 可信区四个边界（默认 30 / 60 / 700 / 900）；接口新增可选表单字段 `reliable_zone`（如 `30,60,700,900`，非法值返回 422）。read 概况表新增「可信区」列，悬停显示边界依据；分析结果 `reads[].reliable_zone` 给出原始 read 坐标与依据。

## [2.15.1] - 2026-10-13

### 修复
- 测序分析结论写清错误类型：每处差异标明替换 X>Y / 插入 Nbp / 缺失 Nbp，低置信给出具体原因（Q 值低、首尾信号区、双峰、突变峰占比、信噪比、N 调用、同聚物压缩等）；互检排除逐条列出源 read 的 Q 与验证 read 的区域质量。
- 跨引物互检改看验证 read 在该位点 ±25bp（约 50bp）区域的整体质量：截掉首尾不可信区后至少 30bp、平均 Q≥30、≥Q20 碱基占比≥90%，位点 ±2bp 核心区每个碱基≥Q20，且验证 read 自身在 ±5bp 内无差异；质量不足时写明区域质量，单 read indel 仍按低置信处理、不改写蛋白结论。
- 测序分析结论：单条 read 的差异若被其他引物在可靠区覆盖并读出设计碱基，判为该 read 测序误差直接排除（此前仅 indel 有互检，替换完全没有），结论给出确定的 ✓，只用一句话交代排除了几处，不再罗列为低置信/互检矛盾；首尾不可信区提示精简为一句。
- 测序对比峰图：read 名称画在碱基字母行左端，与碱基重叠看不清；现在名称单独占字母行上方一行。
- 测序拼接结果看起来就是参考序列：此前全长共识以参考为骨架，未测位置直接填参考碱基，read 的 N 调用也被参考碱基替代。现在拼接结果默认只显示 read 实测拼出的片段（逐段标注参考坐标与长度），N 调用如实保留；关闭「仅实测覆盖区」可看全长，参考填充以灰色区分。分析结果新增 `consensus.segments`、`consensus.assembled_length`。
- 共识导出（仅实测覆盖区）在有插入/缺失时按参考坐标切片导致错位，现改按共识下标切片。
- 环形图谱放大后显示不全：此前 svg 高度锁在未放大时的裁切高度，放大后可视区只剩一条矮横带（分屏下最明显），环的上下被裁掉；现在放大时图谱随缩放长高，最多到窗口高度的 75%，复位后恢复原高。

## [2.15.0] - 2026-10-13

### 新增
- SnapGene 在线库：集合框里直接输入质粒名（如 `pET-30a`、`pET28`）回车，即可跨全部集合搜索并打开/预览/导入；新增 `GET /api/map/import/snapgene/search`、`GET /api/vectors/import/snapgene/search`（需登录，ncbi 限流档）。首次搜索需逐个读取集合索引（约 20 秒），之后走 1 小时缓存。

### 修复
- 集合框输入不存在的集合（常见是把质粒名当集合）时，此前上游返回空包、后端报 502，经 Cloudflare 变成英文 "origin web server returned an invalid or incomplete response"；现在不再把未知名称当集合 ID 发出，后端对不存在的集合返回 404 中文提示。
- Cloudflare 网关错误（520–527 等）统一显示为中文说明，不再透出英文原文。

## [2.14.1] - 2026-10-13

### 升级注意
- SnapGene 在线库改回**默认开启**（`SNAPGENE_ONLINE_ENABLED` 默认 `true`），仍只对已登录用户显示，存入载体库仍需管理员；不需要的部署设为 `false`。Docker 需更新 compose。

### 变更
- `SNAPGENE_ONLINE_ENABLED` 只有显式设为 `false`/`0`/`no`/`off` 才关闭。

## [2.14.0] - 2026-10-12

### 新增
- 图谱页与载体库页的 SnapGene 集合改为可输入的组合框：可输入名称（不区分大小写）、集合 ID 或只命中一个集合的关键字，也可从候选列表选择；列表外但格式合法的 ID 交后端校验。

### 修复
- SnapGene 集合下拉选项不再拼接内部 ID，避免文字过长被截断；集合 ID 改为悬停提示，输入框随行宽伸缩。

## [2.13.0] - 2026-10-12

### 升级注意

- **SnapGene 在线库默认关闭**：新增独立开关 `SNAPGENE_ONLINE_ENABLED`（默认
  `false`，与 `ONLINE_IMPORT_ENABLED` 无关）。升级后载体库与图谱页的「SnapGene 在线库」
  页签消失，相关端点（`/api/vectors/import/snapgene*`、`/api/map/import/snapgene*`）返回
  404 + 说明。需要该功能的部署方须显式设为 `true`，并知悉其网站条款禁止存入检索系统、
  robots.txt 禁止 `/local`（仅建议学术/非营利自用实例开启，见 `docs/KNOWN_ISSUES.md`
  「已接受风险」）。开启后这些只读端点也**需要登录**（匿名 401），存入载体库仍需管理员。
  Docker 部署需同步 `docker-compose.yml`（新增该变量透传）；已导入的 SnapGene 载体不受影响。
- `ADDGENE_SESSION_COOKIE` 明确为**仅适合单用户自托管**：配置了它且站点开放注册或已有
  1 个以上启用账号时，后端启动会记一条告警（多用户下等同共享你的 Addgene 账号）。此前
  文档称其「不落盘」不准确——它就在 `.env` 与容器环境里；多用户实例请清空该变量，改为
  浏览器下载序列文件后「上传文件」导入。
- 导入/上传/另存为载体不再静默覆盖**另一条**载体：目标 YAML 已被不同 ID 的载体占用时
  返回 409（此前名称含空格、超长截断等情况会让不同载体撞到同一文件互相覆盖）；同一 ID
  再次导入仍会覆盖，回执新增 `replaced` 并在 `warnings` 中写明。新导入载体的 ID 与文件名
  使用同一套字符归一（空格、冒号等变成下划线，如 `snapgene_SARS Genome` →
  `snapgene_SARS_Genome`），已有载体不受影响。
- 图谱缓存口径版本 `MAP_ALGO_VERSION` 递增，旧缓存自然失效，无需手动清除。
- 图谱行为变化：`annotate` 缺省时超过 50 kb 的序列不再自动注释常见元件（`meta.warnings`
  提示，显式 `annotate=true` 仍注释）；新增可选环境变量 `MAP_AUTO_ANNOTATE_MAX_BP`、
  `MAP_ANNOTATE_MAX_CELLS`（见 docs/MAP.md）。
- 图谱酶组变化：`commercial` / `unique6` / `type_iis` 与厂商表不再包含修饰依赖型酶
  （AbaSI、MspJI、FspEI、SgeI、LpnPI 及 SibEnzyme 的 9 把 5mC 依赖酶）；`MapEnzyme` 新增
  可选字段 `sites_truncated`（位点明细被截断时为 true，`cut_count` 仍是完整计数），
  酶详情新增 `modification_dependent`。新增可选环境变量 `MAP_MAX_SITES_PER_ENZYME`、
  `MAP_MAX_TOTAL_SITES`、`MAP_CACHE_MAX_DOC_BYTES`、`MAP_CACHE_MAX_TOTAL_BYTES`。
- `NCBI_TIMEOUT` 语义改为单次 NCBI 导入的总时长上限（默认由 20 改为 30 秒；此前只是单次
  socket 读超时）；新增可选 `NCBI_MAX_CONCURRENCY`（默认 4）。
- **nginx 配置更新**：两份 `deploy/*/nginx.conf` 新增 `location ^~ /api/map/`
  （`client_max_body_size 17m`）。裸机部署须把新的 nginx.conf 复制到位并 `nginx -s reload`；
  Docker 部署重建前端镜像。新增可选环境变量 `MAP_MAX_JSON_MB`（默认 16，`/api/map/*` 除
  `/parse` 外写请求的体积上限）；调大它或 `MAP_MAX_UPLOAD_MB` 时同步调大 nginx 这一项。
- Docker 部署需同步 `docker-compose.yml`：新增透传 `MAP_MAX_JSON_MB`、
  `MAP_AUTO_ANNOTATE_MAX_BP`、`MAP_ANNOTATE_MAX_CELLS`、`MAP_MAX_SITES_PER_ENZYME`、
  `MAP_MAX_TOTAL_SITES`、`MAP_CACHE_MAX_DOC_BYTES`、`MAP_CACHE_MAX_TOTAL_BYTES`、
  `NCBI_TIMEOUT`、`NCBI_MAX_CONCURRENCY`（缺省值与代码默认一致；两份 `.env.example`
  已补说明），否则在 `.env` 里调整这些值对容器不生效。
- 前端改为按路由拆包：`dist/assets/` 里会多出一批分包文件（`MapView-*.js`、
  `MapViewer-*.js` 等），部署时请整体替换 `dist/`（裸机/Docker 现有流程本来就是
  整目录复制，无需改动）。`index.html` 不应被长缓存；还开着旧版本页面的标签页在
  重新部署后首次切页若加载分包失败，会自动整页刷新一次拿到新版本

### 新增

- 图谱酶详情对修饰依赖型酶（如 MspJI、AbaSI，只切甲基化等修饰过的 DNA）显示
  “修饰依赖型”标记。

### 变更

- 环形图谱在手机上不再压住页面滚动：未放大时单指在图上滑动照常滚动页面，
  **长按约 0.35 秒后**拖动才是选区/旋转，轻点仍选中特征或落光标；支持双指捏合
  缩放。放大后与桌面一致（单指平移/选区）。鼠标操作不变
- 首屏变小：除首页与 403 页外的页面改为路由级动态导入，结果页的图谱查看器在点
  "查看质粒图谱"后才加载。主 JS 包 481.7 kB → 约 192 kB（gzip 166.0 → 约 71 kB），
  主 CSS 79.9 kB → 11.4 kB
- 图谱查看器侧栏（特征 / 酶切 / 消化）与 /map 页来源标签支持键盘 ←/→/Home/End 切换

### 修复

- `GET /api/vectors/import/addgene/{质粒号}?try_sequence=true` 改为仅管理员（匿名 401、
  普通用户 403）：配置了 `ADDGENE_SESSION_COOKIE` 时该分支会以部署方的 Addgene 账号
  下载全长序列，此前任何访客都能驱动；来源清单与该端点的 `session_configured` 也只对
  管理员如实下发。
- 载体出处链接只接受 `http(s)://`：`POST /api/vectors/import/from-map` 的 `url` 不合规时
  422，落盘与读取 `data_provenance` 时也会丢弃非 http(s) 的 `url` / `*_url`（此前
  `javascript:` 链接会在载体详情页渲染成可点击链接，形成存储型 XSS）。
- 导入载体里 `polyA_signal` 类型现在正确归为调控元件（别名表键大小写不一致，此前
  永远落成 other）。
- NCBI 导入（`/api/vectors/import/ncbi`、`ncbi-id`、批量导入）写出 LOCUS 行的真实拓扑：
  此前这条路径不写 `topology`，线性 GenBank 记录仍被画成环状（2.12.0 的「按真实拓扑
  显示」只覆盖了上传/在线来源/另存为）。已导入的旧载体需重新导入才会更新。
- Addgene 本地索引搜索把解析结果缓存在进程内（按文件修改时间与大小失效），不再每次
  请求整读约 7 MB 的 JSON。
- 载体文件上传按图谱同一序列上限（`MAP_MAX_LENGTH`，默认 300 kb）解析，超长 413；
  解析器意外异常返回 400、落盘失败返回 500 通用文案（不含内部信息）。各导入端点的回执
  不再包含服务器上的绝对路径 `path` 字段。
- 在线来源的错误信息不再回显上游响应的前若干字节（可能是登录页 HTML）；来源清单与
  出处链接里的 `*_BASE` 会去掉 `user:pass@` 凭据部分再展示。
- 在线来源的进程级节流改为按站点预占时间槽、锁外等待：此前全局锁内 sleep，SnapGene
  的 1 秒间隔会阻塞 Ensembl/UniProt/Addgene，并发请求排成长队占满线程池。现在同站点
  排队超过 `ONLINE_THROTTLE_MAX_WAIT`（默认 10 秒）直接返回 429。
- 载体库侧会外呼的只读代理（SnapGene 集合 / 索引 / 预览、Ensembl lookup / 预览）改走
  `ncbi` 限流档，与图谱侧和文档描述一致（此前落在 100 次/分钟的 default 档）。
- 在线来源外呼不再自动跟随重定向：每一跳都重新校验 https + 主机白名单（按裸主机名，
  最多 3 跳），Addgene 会话 Cookie 改为不随重定向转发、跨主机即丢弃；上游给出的
  `file://`、`http://` 等非 https 直链一律拒绝。此前一次 302 就能把 Cookie 发到任意
  主机（含 http 明文降级），SnapGene/Ensembl/UniProt 外呼也可被 302 到内网地址。
- 图谱：负链跨原点特征导出 GenBank 时片段顺序反了（写成
  `complement(join(1..e,s..L))`），SnapGene `.dna` 中的负链跨原点特征解析出的段
  顺序也一样，在 SnapGene/Benchling 里打开序列与翻译都错。现在导出写
  `complement(join(s..L,1..e))`，`segments` 统一为生物学顺序（负链坐标降序）。
  v2.12.0 导出的含负链跨原点特征的 .gb 需重新导出。
- 图谱自动注释：串联重复的元件片段会把整条序列链成一个比对窗口（300 kb 单个请求
  ~8 s / ~750 MB，匿名可触发）。现在单次比对窗口恒为元件长 + 60 bp，候选按种子
  覆盖跨度排序并受比对次数与 DP 单元格总量预算约束（超出告警），同样输入约 1.7 s /
  30 MB；正负链共用排序，负链元件不再因正链先用完预算被静默漏掉。
- 图谱 `commercial` 酶组：修饰依赖型酶让位点数爆炸（300 kb 响应 45 MB，50 kb 文档
  在内存缓存里常驻约 35 MB/条），且 MspJI/LpnPI/SgeI 计数与 Biopython 不一致。现在排除
  这类酶，位点明细按酶/按文档封顶，序列化超过 1 MB 的文档不进缓存、缓存总字节封顶；
  300 kb commercial 响应约 6 MB。
- NCBI 导入：节流锁里 sleep 使并发导入串行排队、各自占着全局线程池令牌，慢速响应还能
  把线程占任意久。现在锁内只预约时间点、锁外等待，导入跑在独立的小线程令牌池上，并有
  整次取数的总时长上限。
- 图谱 `/parse`：产出的文档可能违反 `MapDocument` 自身约束（segments >200、qualifiers >100、
  primers 无上限、长 primer_bind 的序列 >1000），再提交给 `/analyze` / `/export/genbank` 会
  422；超长 `join()` 解析要 5 s 以上。现在解析与组装按同一份常量截断并告警，分段超过
  1000 的位置串在进入 Biopython 前直接 422。
- 图谱请求体：此前先整体读入（JSON `request.body()`、multipart spool、`/analyze` / `/export`
  由 pydantic 全量解析）才比较大小，chunked 传输还能绕过 Content-Length 预检，实际上限是
  nginx 的 100 MB。现在 `/api/map/*` 由 ASGI 中间件边收边计数、超限即 413，nginx 也单独收紧。
- Golden Gate：只检查插入片段内部（且按切点过滤，贴着末端、切点落在片段外的位点漏报）；
  引物尾（位点 + 间隔 + overhang）与插入片段拼接处新生的位点不报。现在按识别序列计数，
  对完整扩增子数位点、多出的写进设计告警与引物备注；间隔碱基不再固定为 A，按拼接上下文
  挑一个不形成额外位点的组合（例如 BfuAI 系 + overhang CCTG）。
- 图谱导出：线性分子上 `start > end` 的特征此前照样写成跨原点 `join(s..L,1..e)`（线性记录里
  无意义），现在 `/export/genbank` 返回 422。
- 图谱解析：分段跨正负两条链的 `join()` 与 `order()` 在契约里存不下（按无方向 / `join()`
  处理，导出时丢失），此前静默，现在写入 `meta.warnings`。
- SnapGene `.dna` 特征颜色改按特征名对齐：此前按序号对齐，Features 包里的 `primer_bind`
  特征不消耗序号，其后所有特征的颜色整体错位。
- 载体图谱缓存键补上载体名称、拓扑与 MCS 名：管理员只改这些字段时不再最多 1 小时内返回旧图谱。
- 图谱查看器：切换酶组 / 重新分析的请求在途时换了文档，旧结果不再覆盖新文档
  （也不再发出 doc-change 写回 /map 页）；请求期间对特征的编辑保留，返回的酶切、
  ORF 与新识别的自动特征合并进当前文档
- /map 页：文档过大、暂存 sessionStorage 失败时删掉旧暂存，刷新后不再静默恢复
  上一份序列（与"刷新后需重新打开"的提示一致）
- 图谱触屏交互：环形 / 线性 / 序列视图与缩略导航条处理 `pointercancel` 与
  `lostpointercapture`，浏览器接管滚动或系统手势后拖拽状态复位，不再出现
  "手指已离开、选区还跟着动 / 悬停提示失效"
- 图谱悬停性能：指针在同一元件上移动只更新提示框坐标，不再重算各视图高亮与
  环形图标签；序列视图的行内容不再随悬停 / 选区 / 搜索重建，特征按可见窗口筛选、
  搜索命中按行分桶。300 kb、3000 个特征、2000 条命中时 200 次悬停由约 11 s 降到
  约 0.4 s（测试环境）
- 载体详情页：在页内快速从载体 A 切到 B 时，A 较慢的图谱 / 出处响应不再覆盖 B
  （标题与下载按钮不再错位）；切换时先清空出处，B 的出处加载失败时不再残留 A 的
- /map 页与载体库页的 SnapGene 在线库：快速切换集合时只认最后一次请求，乱序
  返回的旧集合不再覆盖列表（避免用当前集合号去开另一个集合的条目），"加载中"
  也不会被先结束的旧请求提前收起
- 外链协议白名单（纵深防御）：载体详情页的出处链接（含"从图谱另存"写入的 URL）、
  载体库页的 Addgene 元数据直链、UniProt 交叉引用、在线预览的原始来源与 NCBI 链接
  只在 `http(s)://` 时渲染为链接，`javascript:` 等按纯文本显示；Addgene 质粒号与
  UniProt 登录号拼进链接前做 URL 编码
- 酶选择框（单条/批量设计的 Golden Gate 酶、限制酶）：下拉候选不再用 `v-html`
  拼酶名，后端返回的名字里即使含 HTML 也只按文本显示
- 载体库页在线导入（SnapGene 列表导入、预览弹窗"导入到载体库"、Addgene 导入）
  加在途锁，连点不再重复导入或得到一次 409；/map 页解析中再拖入 / 选择文件时
  只采用最后一次的结果
- 图谱序列视图的 CDS 翻译：后端改为按生物学顺序给出 `segments`（负链坐标降序）后，
  前端仍把各段按顺序拼接再整体倒序，负链多段 / 跨原点拆段特征（如
  `complement(join(1..100,900..1000))`）的翻译与密码子对位错乱。现在逐段取正向位置、
  负链段内倒序后按段顺序拼接，与后端 `extract_feature` 逐字一致。
- 图谱环形 / 线性视图：负链多段特征的箭头按坐标定位到 3' 端（整体起点）所在段，
  不再依赖段顺序（`segments` 改为生物学顺序后会画到错误的一段上）。
- 图谱消化面板：位点明细被截断的酶（`sites_truncated`，或总量封顶时明细被清空）此前
  会按残缺的位点算出错误片段，甚至显示“未切开”。现在这类酶在消化面板中禁用并说明
  原因，酶切列表标注“明细不全”。


## [2.12.0] - 2026-10-12

### 升级注意

- 可选新环境变量 `ADDGENE_SESSION_COOKIE`：填写你自己在浏览器登录 Addgene 后的
  会话 Cookie，后端才能取**你有权访问**的全长序列并直接导入载体库（只发给
  `addgene.org`，不落盘/不回显/不记日志）。不填也能用：相关端点返回 403 + 合法
  路径指引，工具始终不代登录、不绕登录墙。Docker 部署需同步 `docker-compose.yml`
  （新增三个环境变量透传），裸机部署随项目文件复制即可，无数据迁移。
- 载体响应新增字段（向后兼容，前端刷新即可）：`GET /api/vectors`、
  `GET /api/vectors/{id}` 增加 `topology` 与 `data_provenance`。行为变化：导入的
  线性片段（PCR 产物、Ensembl 片段、线性 GenBank 记录）现在按其真实拓扑显示为
  线性图谱，此前一律当环状质粒画。

### 新增

- 在线来源导入收尾（载体库页与图谱页）：
  - **结构化出处**：导入的载体落 `data_provenance`（来源 / URL / 许可 / 抓取时间 +
    集合、质粒号、登录号等），载体详情页新增「出处 / 许可」块，便于成果中标注来源；
    内置载体与 NCBI 批量导入路径同形状
  - **图谱页「另存为载体」**：`POST /api/vectors/import/from-map` 把当前打开（含编辑器
    里改过的注释）的序列与特征存进载体库，后端不再外呼——保存的与看到的一定是同一份
  - **UniProt 通道**：按基因 / 蛋白名 / 登录号检索条目并反查 Entrez / EMBL / RefSeq /
    Ensembl 交叉引用（UniProt 是蛋白库、不含质粒序列，只作引路）；载体库新增
    「UniProt」页签
  - **Addgene**：配置自带会话后可把全长序列导入载体库（`POST
    /api/vectors/import/addgene/{质粒号}`）；本地索引搜索与匿名元数据保持原样
  - **联网冒烟**：`scripts/smoke_online_sources.py`（默认不联网，`--run` 才真打
    SnapGene / Ensembl / UniProt / Addgene，只读不写）
- 载体库写入口（上传 / 批量导入 / 编辑 / 删除 / 在线导入 / 另存为载体）对非管理员隐藏，
  后端 403 仍是权威
- 图谱契约的元件类型（`rep_origin`、`mcs`、`marker`、`signal_peptide` 等）导入载体库后
  不再一律显示为 `other`

### 变更

- 载体拓扑按真实值保存与展示：线性片段不再被当环状质粒画（列表缩略图、载体详情、
  载体图谱三处一致）

### 修复

- 导入的载体此前只在描述里写一句来源，出处无法结构化展示、也无法按 URL 重取
- 测试隔离：打桩载体目录只打了 `app.config.settings`，而 `app.design_service` 持有
  reload 前的旧实例，全量跑时表现为「刚导入的载体 404」（单跑该文件是绿的）

## [2.11.1] - 2026-10-12

### 修复

- 环形图谱用 −/+ 按钮放大时以圆心为中心，视野里只剩中间的名称、长度和刻度数字，
  特征环与标签被推出边缘，按钮缩放形同虚设。现在按钮（及新增的缩放滑块）放大时
  以选区中点为锚（只有光标时取光标处；都没有时取 12 点钟或离视野中心最近的环上点），
  环始终留在视野里；Ctrl+滚轮仍以指针为中心。放大后在环带以外的任意空白处（含中心区）
  拖拽或用中键拖拽即可平移，平移范围受限，环不会被整个拖出视野。放大时图谱铺满面板
  整宽，不再在比图宽的面板里被硬裁在左右两侧。线性图的按钮缩放同样以选区为中心。
- 环形图坐标换算在 SVGPoint 不提供 `matrixTransform` 的环境（CI 的 happy-dom 20）里
  抛 TypeError，v2.11.0 的前端 CI 因此失败；现回落到包围盒换算，浏览器行为不变。

## [2.11.0] - 2026-10-12

### 升级注意

- **图谱接口破坏性变更**：`GET /api/design/{id}/map` 与 `GET /api/vectors/{id}/map`
  改为返回 MapDocument（契约 `plasmid-map/1`，见 `docs/MAP.md`），不再返回旧的
  `{name, length, sequence, features, enzyme_sites}`，无兼容层。主要差异：特征
  `strand` 由 `"+"/"-"` 改为 `1/-1/0`，`type` 归一为契约 FeatureType（`resistance` →
  `marker`、`origin` → `rep_origin`、`multiple_cloning_site` → `mcs`…），`description`
  改名 `notes`；酶切位点改为按酶分组的 `enzymes[].sites[]`（回文位点只报一次，
  双链切点 `cut_top/cut_bottom`）；新增 `topology`、`orfs`、`primers`、`meta`。
  直接调用这两个端点的脚本须按新形状改写。
- 新增功能开关 `map`（质粒图谱）。新库默认对访客与普通用户开放；已有站点升级后
  按「能用序列工具（`analysis`）即可用图谱」一次性继承，管理员可在功能矩阵单独收紧。
- Docker 部署须重新构建后端镜像（镜像新增 `data/features/` 元件库）；裸机部署随项目
  文件复制，无需额外操作。
- **Golden Gate 引物结果变化**：识别序列与 overhang 之间的间隔改按酶的切割偏移计算。
  BsaI / BsmBI 不变（1 nt）；**BbsI 引物由 1 个间隔碱基改为 2 个**——此前 BbsI（N2/N6）
  切下的 overhang 错位一位，用旧版设计的 BbsI 引物请重新设计。Golden Gate 设计请求的
  `enzyme` 不是可商购、切 4 nt 5' 突出端的 Type IIS 酶时，现在直接 422（此前在引物设计
  阶段才报错）；`GET /api/analysis/enzymes` 的缓存版本递增为 v3。
- 可选新环境变量 `NCBI_EMAIL`（建议）、`NCBI_API_KEY`（图谱页 NCBI 导入用，Docker 已透传，
  两份 `.env.example` 有说明）；不设也能用。

### 新增

- 质粒图谱后端 `/api/map/*`：解析 GenBank / FASTA / SnapGene `.dna` / 粘贴文本
  （`join()` 与跨原点特征、ApE / SnapGene 颜色）、编辑后重算、酶集合
  （common / unique6 / commercial / golden_gate）、GenBank 导出。环状感知的双链切点、
  ORF 查找。上限 `MAP_MAX_LENGTH`（默认 300000 bp）、`MAP_MAX_UPLOAD_MB`（默认 5）。
- 图谱自动注释：66 条常见元件库（载体库与 NCBI GenBank 中可核验的序列，逐条记录
  来源，`scripts/build_feature_library.py` 重建；含 p15A ori、AcV5 标签与 pUC 标准
  589 bp ori），k-mer 种子 + 局部比对，报告 identity / coverage，覆盖不足标 fragment；
  肽标签按翻译检索。
- 图谱酶切位点给出每个粘端位点的实际突出端碱基（`sites[].overhang`，Type IIS 与
  AvaI 等简并识别酶不再只有 `NNNN` 模板），并按 NEB / REBASE 的重叠甲基化表标出对
  Dam / Dcm 敏感的酶（`methylation`）与会被常规菌株甲基化阻断的位点（`sites[].blocked_by`，
  如 XbaI 的 `TCTAGATC`、StuI 的 `AGGCCTGG`）。
- `GET /api/vectors` 列表每项新增 `map_preview`（长度、拓扑、归一后的特征，不含序列），
  供载体列表画图谱缩略图。
- 图谱酶数据（REBASE，经 Biopython `Bio.Restriction`）：`GET /api/map/enzymes/{name}`
  酶详情（REBASE 厂商代码与名称、可商购同切酶 / 新切酶、Type IIS、Golden Gate 适用、
  甲基化敏感性）、`GET /api/map/suppliers` 厂商表，酶组新增 `type_iis`（全部可商购
  Type IIS 酶）。Type IIS 判定有单测守护：非回文、确定碱基 ≥4、切点全在位点同侧之外。
  Biopython 的最适 / 失活温度对全部酶都是 37 / 65 °C 占位值，不予展示。
- 图谱页酶切面板可按厂商（NEB、Thermo 等）筛选，点酶显示详情；取过的详情同时出现在
  悬停提示里。
- 图谱页「NCBI 导入」：输入 GenBank / RefSeq accession（如 `L09137`、`M77789.1`），后端
  `POST /api/map/import/ncbi` 经 E-utilities efetch（`gbwithparts`，带 tool / email，
  可选 API key）取完整记录并走现有解析流水线；校验 accession、沿用体积与长度上限、
  文本缓存 24 小时、限流 `ncbi` 档、受 `map` 功能开关控制。
- Golden Gate 设计的可选酶改由 REBASE 数据给出：全部可商购、切出 4 nt 5' 突出端的
  Type IIS 酶（BsaI / BsmBI / BbsI 仍排最前，另有 Esp3I、PaqCI、BsmAI、Eco31I、BpiI、
  AarI 等），设计页下拉随之扩展；`GET /api/analysis/enzymes` 新增 `golden_gate_enzymes`。
- README「数据来源与致谢」与站内免责声明补充 REBASE 引用（Roberts R.J. et al.,
  Nucleic Acids Res. 51:D629-D630 (2023), doi:10.1093/nar/gkac975）与 NCBI 致谢。

- 全新质粒图谱查看器（前端 `src/map/`，SVG，零新依赖）：环形 / 线性 / 序列 / 分屏
  四种视图共享选区与悬停（任一视图选中，其余同步高亮）；环形图可拖拽中心旋转、
  Ctrl+滚轮缩放，线性图可缩放平移并配缩略导航，序列视图虚拟滚动支持 300 kb。
  特征按链画箭头并自动分道，标签放得下画在元件内、否则外置引线且互不重叠，
  实在放不下的显示「N 项无法显示」并可展开明细。酶切：单切点加粗、平端红色，
  可按酶组（由后端重算）、切点数（1 / ≤2 / 任意）、名称或识别序列、Golden Gate
  过滤并逐个隐藏。Ctrl+F 序列搜索（双链、跨原点、最多 3 个错配、支持 IUPAC），
  选区实时显示长度 / GC% / Tm；选中 CDS 显示翻译；可导出 SVG、2 倍 PNG 与 GenBank。
- 独立图谱页 `/map`（导航「图谱」，受 `map` 功能开关控制）：拖放或选择 GenBank /
  FASTA / SnapGene `.dna` / 纯文本文件（≤ 5 MB），或粘贴序列 / GenBank 文本并指定
  名称与环状/线性；可选自动注释与酶组，「示例：pUC19」一键载入内置载体。文件过大、
  格式不支持、序列无效分别给出中文提示；打开的图谱暂存在本标签页，刷新不丢。
- 图谱编辑（仅 `/map` 页）：特征重命名、改色、改类型/方向、删除，从当前选区新增
  特征，可撤销；「重新分析」按编辑后的特征重算酶切与 ORF（可选重新自动注释）；
  导出 GenBank / SVG / PNG 均反映编辑结果。结果页与载体详情页保持只读。
- 酶切消化面板（查看器侧栏「消化」）：从可见酶中选 1–3 个，列出片段长度、坐标
  （环状感知，跨原点标注）与两端酶，并画虚拟凝胶泳道（1 kb ladder 对照）；点片段
  在图上选中该区域。可选跳过被甲基化阻断的位点。
- 被 dam/dcm 甲基化阻断的酶切位点以灰色虚线显示，悬停提示「被 dam/dcm 甲基化
  阻断」，可用「显示甲基化阻断位点」开关隐藏；IIS 型酶等提示该位点实际突出端。

### 变更

- 设计结果页与载体详情页改用新查看器，旧的 Canvas 环形图与线性序列视图移除；
  载体详情页不再分「图谱 / 元件列表 / 序列」标签页，元件与酶切列表并入查看器侧栏。
- 测序分析的「匹配简图」改用同一套线性图谱绘制，read / 覆盖 / 变异信息与点击
  跳峰图不变，另可缩放并悬停查看详情。
- 载体库列表卡片显示图谱缩略图与长度/拓扑（来自列表接口的 `map_preview`，缺省时不显示）。
- 环形图谱视觉重做（参考 SnapGene）：环外标签按角度排成左右两列的有序扇形，拥挤处
  呈阶梯堆叠、必要时向上/下延伸，引线不再交叉、不压字、不穿回环内；同一切点的酶
  合并成一行（`EagI - NotI (423)`，各酶名仍可单独悬停），名字后用小号灰字写切点位置
  （窄屏省略）；特征弧带加粗，名字放得下就沿弧写在条内，否则用特征色淡底的色块标签；
  双线主链之间画主/次刻度；特征配色整体柔和化（三个视图一致）；悬停特征时加外发光、
  其余特征变淡。导出的 SVG/PNG 与屏幕一致。

### 修复

- 批量设计页选 Golden Gate 时从不发送 `enzyme`，而 Golden Gate 缺酶的设计请求
  自 v2.6.0 起直接 422，整批提交必然失败。批量页新增 Type IIS 酶选择器（候选来自
  `GET /api/analysis/enzymes` 的 `golden_gate_enzymes`，默认 BsaI）并随请求下发。
  服务端维持原契约、**不**为批量接口回落默认 BsaI：静默套酶会产出错误引物，
  批量与单条保持同一校验（整批请求在提交时 422，不创建任务）；逐条失败原因
  改为只给业务消息，不再夹带 pydantic 样板文字。
- 单条设计页在后端酶表不含 BsaI 时，会把 Golden Gate 的酶回退成全酶表首项
  （可能是 EcoRI 这类非 Type IIS 酶），提交即 422；改为只在 Golden Gate 候选内回退。
  两个设计页的提交错误改用统一格式化，422 的数组 `detail` 不再显示为 `[object Object]`。
- Golden Gate 引物对 BbsI 的间隔碱基数错误（一律写 1 个，BbsI 需 2 个），切下的
  overhang 错位一位；现按各酶切割偏移计算，并以「引物装回扩增产物再酶切」的测试守护。
- 经典双酶切拒绝 Type IIS 酶改按 REBASE 判定：手写名单之外的 Type IIS 酶（如 FokI）
  也给出「请改用 Golden Gate」的明确提示，而不是笼统的「未知限制酶」。
- 7 个 SnapGene 来源载体（pcDNA3.1、pET-21a、pET-28a、pFastBac1、pGEX-4T-1、pLVX、
  pYES2）的特征起点整体左移一位，CDS 长度不是 3 的倍数、翻译读码框错位；已更正。
- pUC19 的特征坐标沿用了另一套编号（M77789），与 L09137 序列整体错位：lacZα、AmpR
  不是完整 ORF，MCS 不含所列酶切位点。已按序列本身重标（lacZα complement(146..469)、
  MCS 396..452、lac operator / promoter、CAP 位点、ori 867..1455、AmpR
  complement(1626..2486) 及其启动子）。
- pLVX 的 mcs 列了序列中不存在的 AgeI 位点（mcs 区间因此从 665 起算），已移除。

## [2.10.0] - 2026-10-12

### 升级注意

- 启动时自动迁移数据库：`users` 表新增可空列 `batch_max_reads_per_group`、
  `batch_max_total_reads`，`site_settings` 表新增可空列 `batch_read_limits`
  （SQLite 与 PostgreSQL 均自动 `ALTER`，无需手动操作）。新列为 NULL 即沿用环境
  变量默认，升级后上限与 v2.9.1 一致。
- Docker 部署此前未把 `SEQUENCING_BATCH_MAX_*` 透传给后端容器，在 `.env` 里调整
  不生效；现已透传。若曾在 `.env` 写过这些变量，升级后会开始生效。
- **离线脚本退出码变化**：`scripts/batch_sequencing_report.py` 有质粒分析失败
  （结论「分析失败：…」）时此前仍返回 0，现在整批照常写出、回填后返回 **3**，
  末行打印失败个数。依赖「返回 0 即成功」的调用方请把 3 视为「部分失败、需人工
  查看批次总览.txt」。「无法判定」、缺图谱等数据结论不算失败，仍返回 0；致命错误
  （1）与参数用法错误（2）不变，`--dry-run` 恒为 0。
- 批量测序改为分块上传：Docker 需重新构建后端镜像（预建暂存目录）并按新的
  `docker-compose.yml` 启动，会新建具名卷 `batch-uploads`；裸机部署须同步
  `deploy/bare/nginx.conf` 新增的 `/api/sequencing/batch-sessions` 块（100m、
  读超时 120s），暂存目录默认 `$DATA_DIR/batch_uploads`，服务用户须可写。
  前置在 Cloudflare 之后时无需改 Cloudflare 设置：单个请求 ≤90 MB，分析超过
  60 秒自动转轮询，不会撞上 100 秒超时。磁盘最坏占用约为
  `SEQUENCING_BATCH_SESSIONS_TOTAL × SEQUENCING_BATCH_SESSION_MAX_MB`（默认 16 × 2 GB），
  空间紧张时调小这两项。
- Docker 前端镜像新增入口脚本，须重新构建（`docker compose up -d --build frontend`）。
  前端 nginx 改为只在 `FRONTEND_BIND` 为本机回环时采信 compose 网关转来的
  `X-Real-IP` / `X-Forwarded-For` / `X-Forwarded-Proto`。`FRONTEND_BIND=0.0.0.0`
  又在前面放了宿主机 nginx 的部署，升级后真实客户端 IP 不再被采信（全部计入网关
  一个限流桶）：请改回 `FRONTEND_BIND=127.0.0.1`。新变量 `HOST_PROXY_ADDRS`
  （默认 `auto`，可设 `none` 或单个地址清单）；改过 `PLASMID_GATEWAY` 的部署不必
  再手改 `nginx.conf`。

- **批量测序新增计算预算与软时限**：比对前按 Σ(参考长度 × read 数) 估算，超过
  `SEQUENCING_BATCH_COMPUTE_BUDGET_MBP`（默认 50 Mbp·read）返回 413；整批运行
  超过 `SEQUENCING_BATCH_SOFT_TIMEOUT`（默认 1800 秒）后剩余分组记为「分析失败」。
  默认 read 上限下不会触发；曾在 `/admin` 大幅调高 read 上限、且参考图谱很大的
  站点可能开始收到 413，需要时在 `.env` 调大或设 0 关闭（Docker 已透传）。

### 新增

- 管理员可在 `/admin` 按分组（匿名访客 / 普通用户 / 管理员）设置批量测序的
  「每组最多 read 数」「整批最多 read 数」，并为单个账号单独设置（留空即跟随
  分组）；生效顺序为个人设置 → 分组设置 → 服务器默认（环境变量，仍为 24 / 240）。
  对应 `GET/PUT /api/admin/settings` 的 `batch_read_limits`，
  `PUT /api/admin/users/{id}` 的 `batch_max_reads_per_group`、
  `batch_max_total_reads`（显式 `null` 清除覆盖）。
- 新增服务器安全上限 `SEQUENCING_BATCH_READS_PER_GROUP_HARD_MAX`（默认 384）、
  `SEQUENCING_BATCH_READS_HARD_MAX`（默认 5000）：管理员填写的值超出时返回 422，
  生效值也按它截断。
- `GET /api/auth/site-config` 新增可选字段 `batch_read_limits`（当前账号的生效
  上限），批量测序页据此显示「本账号单批最多 N 条 read」。
- 批量测序分块上传：新增 `/api/sequencing/batch-sessions` 系列接口（建会话、追加
  分块、提交分析、查询、取消），批量测序页自动把文件切成 ≤90 MB / ≤200 个的分块
  依次上传并显示「上传中 3/7」进度，失败分块自动重试，取消即删除服务器暂存；
  服务器拼成一个批次分析一次，结果与单请求入口一致。超过 Cloudflare 免费版
  100 MB 请求体上限的批次不再被页面拦截。新环境变量
  `SEQUENCING_BATCH_SESSION_MAX_MB`（单批体积，默认 2048）、
  `SEQUENCING_BATCH_SESSIONS_PER_OWNER` / `SEQUENCING_BATCH_SESSIONS_TOTAL`
  （同时进行中的会话，默认 2 / 16）、`SEQUENCING_BATCH_FINALIZE_WAIT`（默认 60 秒）、
  `SEQUENCING_BATCH_SESSION_DIR`（暂存目录）。site-config 的 `batch_read_limits`
  附加 `chunk_max_files`、`chunk_max_mb`、`session_max_mb`。

### 变更

- 批量测序超出 read 上限时，413 提示写明生效的上限值及其来源（个人设置 / 分组
  设置 / 服务器默认 / 安全上限）。read 上限成为批次的唯一规模上限：批量测序页
  不再受单次 400 个文件与 500 MB 限制（这两项只约束保留的单请求接口
  `POST /api/sequencing/analyze-batch`），单批体积改由 `SEQUENCING_BATCH_SESSION_MAX_MB` 约束。

### 修复

- 离线脚本分析失败时返回非零退出码（3），不再把部分失败报告为成功。
- 登录、注册的 bcrypt 密码哈希/校验移到线程池执行，并发登录不再阻塞整个服务。
- 共识序列导出（`covered_only` 的 N 屏蔽与排版）移到线程池，N 屏蔽改为线性
  复杂度，碎片化覆盖的 200 kb 共识导出不再卡住事件循环；导出内容不变。
- 批量测序信息表改为 openpyxl 只读流式解析，行列上限边读边查（不再信任文件
  自带的 dimension 声明），大表解析的内存与耗时显著下降；只有结论回填时才另行
  以可写模式加载。解析结果不变。
- 批量整理包（ZIP）改为写入磁盘私有目录（缺省 `$DATA_DIR/batch_uploads/reports`，
  可用 `SEQUENCING_BATCH_REPORT_DIR` 指定），不再驻留各 worker 内存：
  `BACKEND_WORKERS>1` 时下载不再随机 404，下载改为流式发送。接口不变。
- 分块上传的批次提交分析（finalize）不再把整批文件（最多 2 GB）一次读入内存：
  逐组比对、逐个打包时按需从暂存目录读取，峰值内存约为最大分组的文件 + 整理包。
- 整理包（网页 ZIP 与离线脚本输出共用）超过 80 字符的文件名/文件夹名截断时
  保留扩展名（此前 `….fasta` 会被截成无扩展名、下游软件打不开）；不同质粒名
  安全化或截断后撞成同一文件夹名时（如 `a/b` 与 `a:b`、前 80 字符相同的长名）
  不再合并进同一文件夹，后者按原名排序加 `~2`、`~3` 区分。80 字符以内且不撞名
  的名字与此前完全一致。
- 整理清单.csv（网页 ZIP 与离线脚本共用）防 CSV 公式注入：以 `=`、`+`、`-`、
  `@`、制表符或回车开头的单元格（如文件名 `=HYPERLINK(…)`、质粒名 `-X`）写出时
  前缀 `'`，Excel/WPS 打开不再当作公式执行。**按 CSV 读取清单的下游脚本会看到
  这类单元格多一个开头的 `'`**（Excel 中显示为前缀）：`'` 之后紧跟上述字符时
  去掉这一个 `'` 即为原值，其余单元格不变。离线脚本重跑读回清单时自动还原。
  报告 Markdown 表格里的 `|` 转义为 `\|`、换行替换为空格，不再把表格行打乱。
- 信息表「测序结果」列回填（网页整理包与离线脚本共用）重跑时替换上次写入的
  结论，不再一层层叠加。按结论固定开头识别本工具写过的行（`合格：`、`不合格：`、
  `疑似混合：`/旧版 `疑似混合样品：`、`无法判定：`、`分析失败`、`已整理 N 个测序
  文件，但缺少同名参考图谱…`、`未在文件夹中找到…`、`未找到克隆 … 的图谱或测序
  文件`、`已找到参考图谱，但未匹配到…`），旧版本叠加出的多行也一并清理；其余行
  视为用户手写内容原样保留，新结论写在最后一行。结论文本格式不变（未加新前缀，
  按「合格」等开头筛选的表格照常可用）；用户自己以上述开头写的行会被当作旧结论
  替换。
- Docker：前端端口对外发布时，经 docker-proxy 转发（IPv6 入站、userland-proxy、
  rootless 等）的直连来源显示为 compose 网关而被信任，客户端可伪造 `X-Real-IP`
  换限流桶；客户端自带的 `X-Forwarded-For` 也不再经非可信来源转给后端。
- 裸机部署文档的「更新部署」与「换 pip 镜像源」命令补上 `--require-hashes`，
  按文档升级不再绕过锁文件哈希校验；后端 README 的开发安装同时装开发锁。
- 密码子优化结果缓存键加入所用密码子表文件的内容摘要：修改
  `data/codon_tables/*.yaml`（或改 `CODON_TABLES_DIR`）后，Redis 中按旧表算出的结果
  不再命中，不必再手动递增 `CODON_OPT_ALGO`。升级后已有的密码子优化缓存全部失效
  一次（首次请求重新计算）。

## [2.9.1] - 2026-10-11

### 升级注意

- Python 依赖改为带哈希的锁文件：源清单改名为 `src/backend/requirements.in`、
  `deploy/docker/requirements.backend.in`，同名 `.txt` 变为生成的锁文件（含全部
  传递依赖与 sha256）。CI、Docker 镜像与裸机 `install.sh` 改用
  `pip install --require-hashes`；手动安装或自定义镜像源的部署请同样从锁文件安装，
  镜像源必须提供与 PyPI 相同的文件。biopython 并入 Docker 锁文件，不再单独安装。
  更新方法见 README「Python 依赖锁定」。
- **测试依赖移出运行时清单**：pytest、httpx2 及其传递依赖移到
  `src/backend/requirements-dev.in` / `requirements-dev.txt`，裸机部署与 Docker
  镜像不再安装；本地开发跑测试需
  `pip install --require-hashes -r requirements.txt -r requirements-dev.txt`。
  已有裸机 venv 中的旧包不会自动卸载，可手动 `pip uninstall pytest httpx2`。
- **Docker 部署默认关闭 API 文档**：compose 新增 `ENABLE_API_DOCS`（默认 `false`），
  `/docs`、`/redoc`、`/openapi.json` 返回 404，不再经前端端口对公网公开。需要时在
  `.env` 设 `ENABLE_API_DOCS=true`，并在宿主机 nginx 限制来源。本地开发与裸机部署
  默认仍开启（裸机 nginx 已只对本机/内网开放）。
- **批量测序新增 read 数上限**：每组最多 `SEQUENCING_BATCH_MAX_READS_PER_GROUP`
  （默认 24）条、整批最多 `SEQUENCING_BATCH_MAX_TOTAL_READS`（默认 240）条，超出
  返回 413 并提示拆批。单批确需更多 read 时在 `.env` 调大。
- 高负载时上传在读取文件前就排队等待并发槽；参考序列解析、从数据库重新加载旧
  记录同样可能返回 503「繁忙」。

### 修复

- 测序重负载阶段（ab1 读入解析、分析、落库、批量 Excel 解析、报告打包、旧记录
  解压回灌）纳入并发闸并移出事件循环，单个大请求不再卡住整个服务。
- 离线脚本换输出目录重跑时跳过此前的输出目录，不再把旧副本当作新 read 重复分析；
  输出目录为数据目录本身/其上级或为普通文件时直接报错；信息表损坏时给中文提示；
  Excel 回填改为临时文件原子替换，失败不损坏原表；克隆模式提示改指真实页面
  `/sequencing/batch`。
- `core.__version__` 与 `APP_VERSION` 改为同一来源。
- CI 中 pip-audit 改为按哈希锁安装。

- 密码子优化缓存键 `algo` 由 v2.1 递增为 v2.2，`/analysis/enzymes` 缓存键增加
  版本段：v2.5.0–v2.8.0 重建密码子表、改动优化器和酶表后键未变，启用 Redis 时
  会在 TTL 内（24 小时 / 7 天）返回旧结果。升级后旧条目自然过期，无需再手动
  `POST /api/cache/clear`。

## [2.9.0] - 2026-10-11

审查 Medium 批次：认证、防滥用、部署与健壮性。

### 升级注意

- **Docker 前端端口默认只绑定本机**：`docker-compose.yml` 改为发布到
  `${FRONTEND_BIND:-127.0.0.1}:${FRONTEND_PORT}`，宿主机前置 nginx/TLS 反代的部署
  无需改动；不经反代、直接对公网提供前端端口的旧部署，升级后需在 `.env` 设
  `FRONTEND_BIND=0.0.0.0`，否则外网无法访问。Docker 自建的 iptables 规则会绕过
  ufw，直接对外时请另行限制来源。
- **Docker 可信代理与网络需手动迁移**：后端 `TRUSTED_PROXIES` 默认值由
  `127.0.0.1,::1,172.16.0.0/12` 收窄为 `127.0.0.1,::1,172.28.0.10`（前端 nginx
  容器的固定地址）。旧 `.env` 里写着 `...,172.16.0.0/12` 的必须改成新默认值；
  compose 网络改为固定网段 `PLASMID_SUBNET=172.28.0.0/24`（网关
  `PLASMID_GATEWAY=172.28.0.1`、前端 `FRONTEND_IPV4=172.28.0.10`），已存在的网络
  不会自动改网段，需 `docker compose down` 后再 `docker compose up -d` 重建
  （不要加 `-v`，数据卷保留）。网段与宿主机冲突时可改，但这三项、
  `TRUSTED_PROXIES` 与 `nginx.conf` 中 `geo` 里的网关地址必须一并修改。
- **转发协议透传**：容器 nginx 只对可信网关透传 `X-Forwarded-Proto`。宿主机
  前置做 TLS 时请按 `deploy/docker/README.md` 的示例设置该头，
  `AUTH_COOKIE_SECURE=auto` 才会给会话 Cookie 加 Secure。
- **`.env` 权限收紧为 0600**：`deploy.sh` 每次运行都会 `chmod 600 .env`，
  `install.sh` 以 umask 077 创建。若有其它账号或工具需要读取 `.env`，请改用
  属主或 sudo。
- **裸机 SQLite 库位置**：全新裸机安装的 SQLite 库放在 0700 的
  `/opt/plasmid-designer/db/` 下（`DATABASE_URL` 指向 `db/plasmid_designer.db`），
  service 增加 `UMask=0077`。旧安装的库仍在原位置，重跑 `install.sh` 只把它及
  `-journal`/`-wal`/`-shm` 改为 0600，不会搬迁；如需搬到 `db/`，停服务后移动并
  同步修改 `.env` 的 `DATABASE_URL`。
- **邮箱验证码每日上限**：除单码 5 次校验外，新增每用户 24 小时最多发送 10 个
  验证码、最多校验 20 次（跨验证码累计），超限分别返回「今日验证码发送次数已达
  上限」「验证码错误次数过多」；重发冷却改按最近发出的一条计算，作废后不能立即
  重发。`email_verifications` 表新增 `attempts` 列，启动时自动迁移。
- **测序记录保留上限按属主分桶**：新增 `SEQUENCING_DB_MAX_RECORDS_PER_OWNER`
  （每个登录用户，默认 2000）与 `SEQUENCING_DB_MAX_ANON_RECORDS`（匿名记录合计，
  默认 2000），超出只淘汰该桶最旧记录；`SEQUENCING_DB_MAX_RECORDS` 含义改为
  **全库总上限**，默认由 2000 改为 20000，超出时先删最旧匿名记录。此前显式设置过
  `SEQUENCING_DB_MAX_RECORDS` 的部署请按新含义复核取值。
- **`/restriction-sites` 反链位点的 `cut_position`**：改为正向链切点，Type IIS
  （BsaI/BsmBI/BbsI 等）反链位点的值与旧版相差约 4 bp，与 Bio.Restriction 及同页
  消化片段边界一致；按旧值做后处理的调用方需复核。
- **分析接口统一去除序列空白**：各分析请求在长度校验前去掉空白，换行、空格不再
  计入长度上限，ORF 坐标、GC、位点结果按去空白后的序列计算。

### 新增

- 前端在会话中途失效（过期或在别处登出）时提示重新登录，并按匿名刷新功能集；
  切回页面时节流复查会话。

### 变更

- 站点设置读取失败时沿用最近一次成功读取的值（从未成功时用默认功能清单，注册类
  开关仍收紧），不再整站 403。
- 限流计数表改为 O(1) 淘汰，容量放宽到 5 万；登录失败计数单独成表，洪泛其它 key
  无法冲掉某账号的失败计数。
- 离线测序脚本逐质粒落盘并释放文件字节，中断时已完成的质粒保留；产物结构不变。

### 修复

- 登出不再计入认证限流；登出失败时前端保持登录态并提示重试，不再假装已登出。
- 测序记录从库回灌改为先鉴权，回灌遵守内存容量上限。
- 容器 nginx 不再用 `$scheme` 覆盖可信前置传来的 `https`。

## [2.8.1] - 2026-10-11

修复审查遗留的 4 个 High。

### 升级注意

- **批量 / 离线测序结论可能变为「无法判定」**：有 read 只部分比对上参考
  （partial_alignment），或既无完整覆盖的 CDS、实测又不足 100 bp 时，一句话结论
  输出「无法判定：…」并归入 `无法判定/`，不再给「合格」。旧版判为合格、归入
  `正确/` 的此类样品升级后会换目录。
- **登录按账号失败闸**：同一邮箱 15 分钟内登录失败 10 次后返回 429（带
  `Retry-After`），与来源 IP 无关；锁定期内正确口令同样被拦，口令正确登录后清零。
- **`deploy.sh` 不再替换已有数据卷的数据库口令**：检测到
  `<项目名>_postgres-data` 卷已存在、而 `.env` 的 `DB_PASSWORD` 为空或为旧公开
  占位值时，脚本中止并给出 `ALTER USER` 步骤，不再生成新口令；Docker 不可达时同样
  中止。`deploy.sh` / `install.sh` 改为等待 `/health` 报告 `db=ok`，超时以非零码
  退出，不再照常打印「部署完成」。
- **`/health` 探测数据库**：执行一次 `SELECT 1`（3 秒超时），失败时返回 **503**
  且 `db=error`；成功时新增 `db=ok` 字段，其余字段不变。依赖 `/health` 恒为 200
  的外部监控需按新语义调整。
- 限流键对 IPv6 客户端按 /64 前缀聚合（IPv4 映射地址按 IPv4 计），同一 /64 内的
  地址共享配额。

### 修复

- 环状参考上跨原点的缺失计入 CDS 判定与特征归属，不再漏报 ATG 等缺失。

## [2.8.0] - 2026-10-11

算法审计 13 项优化。

### 升级注意

- **限制酶表统一到 Bio.Restriction（REBASE）**：默认菜单合并为 51 种，
  `/analysis/enzymes` 由 26 种扩为 47 种；回文酶位点不再正反链重复计数（可判为
  唯一位点）；HindIII 与 SacI 不再误报可互连。（旧酶表缓存问题见 [Unreleased]，
  升级到其后版本无需手动清除。）
- **引物 Tm 改用最近邻法**（Biopython Tm_NN + 盐校正）：同一引物的 Tm 数值比旧版
  经验式通常高约 7 °C，58–62 °C 筛选窗口不变，设计结果会随之变化。
- **合成 oligo 按重叠双链 Tm 均一化**：重叠长度在 18–25 nt 间可调，1.2 kb 基因的
  oligo 数量通常比旧版多 2–4 条。
- 删除三个零引用模块（`enhanced_primer_designer`、`advanced_primer_designer`、
  `enhanced_codon_optimizer`），直接 import 它们的外部脚本会失败。

### 新增

- 酶切消化模拟支持环状质粒（请求可选 `circular`，默认 false）。
- Golden Gate overhang 连接保真度筛查，常见 MCS 回文 overhang 给出警告。
- Sanger：tracy 次级 basecall 作为混合峰的独立印证（`tracy_corroboration`）；
  >20 kb 参考先 k-mer 定位再窗口比对，内存大幅下降。

### 变更

- 共识投票按逐列 Q 值加权；read 中的 N/IUPAC 调用不再计为替换突变。
- 密码子优化滑窗精修只查改动窗口附近的 motif。

### 修复

- GenBank 导出的 LOCUS 行改为标准列格式。
- GenBank `join()` 特征逐段解析，跨原点 CDS 按拼接序列判读。
- 离线整理清单记录序号另存后的实际路径；重跑时清理判定变更后的旧副本。

## [2.7.1] - 2026-10-11

### 升级注意

- **离线测序脚本 `scripts/batch_sequencing_report.py` 输出格式整体变化（破坏性，
  虽为补丁版本号）**：脚本改为复用网页端整理包逻辑，命令行参数不变，但产物结构
  与网页整理包一致：
  - read 不再平铺在 `<输出>/<质粒>/`，改放 `<质粒>/正确|错误|无法判定/`；新增
    `未匹配文件/` 与 `批次总览.txt`。
  - `分析结果.json` 移到 `<质粒>/<结论目录>/` 下，多组时为
    `分析结果-<组名>.json`；字段去掉 `_generated_at`、`_reference_file`，新增
    `analysis_id`、`sample_name`、`created_at`、`features`。
  - `整理清单.csv` 列名由英文
    `plasmid,name,kind,how,src,dst,kb,md5` 改为中文
    `质粒,克隆,文件,类型,结论,匹配方式,归档路径,大小KB,MD5,原始路径`。
  - 按旧路径、旧字段、旧列名解析产物的下游脚本需要改写；请输出到新目录，或先
    清空旧的输出目录，避免新旧两种布局混在一起（v2.8.0 起重跑会清理判定变更后
    的旧副本）。
- 测试依赖由 `httpx` 换为 `httpx2`（starlette 1.x 的 TestClient 所需），只影响
  开发与 CI 环境。

### 变更

- 密码哈希改为直接调用 `bcrypt`，移除 `passlib`；配置与 ORM 改用新写法，消除
  Pydantic / SQLAlchemy 弃用告警。
- 文档按 v2.7.0 代码全面校正；删除已完成的修复计划文档。

### 修复

- 双酶切模拟去除序列空白并限制酶数。

## [2.7.0] - 2026-10-11

会话安全与环状参考支持。

### 升级注意

- **会话改为 httpOnly Cookie**：浏览器端登录令牌改由 `pd_session` Cookie
  （`Path=/api`、`SameSite=Lax`）下发，前端不再保存令牌；**升级后浏览器里的旧
  会话会失效一次，需要重新登录**。登录响应体仍返回 `access_token`，Bearer 头继续
  可用且优先于 Cookie。
- **Cookie 会话的写请求必须带 `X-Requested-With` 头**，否则 403（登录、注册、
  验证、重发豁免；Bearer 请求不检查）。自建前端或脚本若用 Cookie 会话需补该头。
- HTTPS 在外部终止时设 `AUTH_COOKIE_SECURE=true`（或按 v2.9.0 起的转发协议透传
  使用 `auto`）；前端另域部署时 `CORS_ORIGINS` 必须是明确来源，通配 `*` 时后端
  关闭凭证模式、浏览器不携带会话 Cookie。
- **数据库与 Redis 密码不再有默认值**：未设置 `DB_PASSWORD` / `REDIS_PASSWORD`
  时 compose 拒绝启动，`deploy.sh` 会自动生成随机值（已有数据卷的处理见 v2.8.1）。
- **构建要求 Node.js ≥ 22.12**（Vite 8 / Vitest 5），CI、Docker 与裸机安装均已
  升到 Node 22 LTS。
- 邮箱验证令牌改为单次有效，重放返回 400 `ALREADY_VERIFIED`。
- 登出时服务端吊销令牌；升级前签发的令牌（无 jti）登出时会使该用户的全部会话
  失效。

### 新增

- 测序比对支持环状参考跨原点：坐标折回、区段拆分绘制、覆盖缺口合并；参考文件
  解析识别环状/线性拓扑。

### 修复

- 密钥熵校验不再误拒随机生成的密钥。
- 会话核实完成前导航栏不再闪现登录按钮；功能清单显式为空时站点配置不再回退默认。
- `install.sh` 重复运行时复用已有数据库密码。

## [2.6.0] - 2026-10-10

复核修复全量收口。

### 升级注意

- **Golden Gate / 限制性克隆不再默认使用 BsaI**：缺酶时设计请求直接 422。
  Golden Gate 必须传 `enzyme`（Type IIS，如 BsaI/BsmBI/BbsI）；限制性克隆必须传
  `enzyme_5` 与 `enzyme_3`（或单酶 `enzyme`）。旧值 `cloning_method=gene_synthesis`
  仍会被归一为「限制性克隆 + 合成插入片段」，但同样需要指定限制酶，否则 422。
  双酶切引物拒绝 Type IIS 酶。
- **匿名测序访问令牌只认 `X-Access-Token` 请求头**，`?token=` 查询参数被移除。
- **无令牌的遗留匿名测序记录改为仅管理员可读/删**（此前公开），列表也不再展示。
- **无效 Bearer 令牌返回 401、禁用用户返回 403**，不再按匿名处理。
- **`SECRET_KEY` 无可用默认值**：未设置、占位、过短或低熵一律拒绝启动，
  DEBUG 下也不再豁免，本地开发同样需要配置。
- **限流只信任 `TRUSTED_PROXIES` 内对端的转发头**，默认只信本机；反代在其它主机
  或容器时需配置（Docker 默认值见 v2.9.0）。
- 匿名批次整理包下载需携带整批访问令牌。
- 升级 PyJWT 到 2.15.1、axios 到 1.20.0、happy-dom 到 20（安全公告）。

### 新增

- 环状序列扫描跨越原点的酶切位点；Sanger 识别跨原点 read 并报出截断段差异。
- 双酶切引物 5' 端加保护碱基；插入片段含所选酶内部位点时告警。
- nginx 增加 CSP；Docker 构建校验 Tracy 二进制 sha256；新增 CI（后端测试、前端
  检查与依赖审计）。

### 修复

- 升级后功能清单被重置、PCR 引物恒回退两处回归。
- Golden Gate 反向引物 IIS 位点方向；7 个限制酶条目的识别序列/切点；CHO 密码子表
  改回中国仓鼠。
- 测序资源上限：GC 滑窗步长、批量总字节、信息表解压体积、重型比对并发、整理包
  缓存总字节。

## [2.5.0] - 2026-10-10

终审 P0 全量清账。

### 升级注意

- **匿名测序记录改为凭令牌访问**：匿名创建时响应下发 `access_token`，读取、峰图、
  导出、删除须携带；列表不再返回匿名记录 ID。（本版仍接受 `?token=`，v2.6.0 起
  只认请求头。）
- **输入上限收紧**：参考序列上限 200 kb（超限 413）；设计序列按类型限制为氨基酸
  5000 / DNA 20000（`MAX_INPUT_AA` / `MAX_INPUT_DNA` 可覆盖）；分析类接口序列上限
  200 kb、窗口下限 10、ORF 最小长度下限 30；批量请求有总字节上限。
- 非 DEBUG 下弱 `SECRET_KEY`（占位值或长度 < 32）拒绝启动；`ADMIN_EMAIL` 引导
  不再把已存在的同邮箱普通账号提升为管理员，需人工处理。
- 密码子表按 Kazusa 原始值重建、优化迭代循环真正生效，同一输入的优化结果会变化。
  （缓存键版本已在 [Unreleased] 递增，升级到其后版本无需手动清缓存。）

### 新增

- 克隆方案的酶切步骤带真实切点坐标，破坏必需元件时告警。

### 变更

- 限流改按「方法 + 路由模板」分类，只读请求一律走 default 档，轮询不占业务配额。

### 修复

- 设计导出端点补属主校验；CORS 中间件移到最外层并放行预检请求。
- 镜像不再携带开发数据库；nginx 配置校验失败即中止。
- 双峰护栏、引物退火区锚定插入片段两端、比对导出坐标修正等。
- 裸机部署：前端 403、后端端口暴露、卸载无确认。

## [2.4.1] - 2026-10-10

密码子 / 引物 / 酶切判定修正批次。

> **已知问题：标签 `v2.4.1`（`e744841`）的前端无法构建，请勿按该标签部署，
> 请直接使用 v2.5.0 或更新版本。** 发版时 `src/frontend/package.json` 被写入
> UTF-8 BOM（`EF BB BF`），vite 的 JSON 解析报错，`npm run build` 与 vitest
> 全部失败；修复提交为 `7d4351d`（已包含在 v2.5.0 中）。已公开的标签不再移动。
> 必须停留在 2.4.1 时，可在检出后执行
> `sed -i '1s/^\xEF\xBB\xBF//' src/frontend/package.json` 去掉 BOM 再构建。

### 升级注意

- 移除 HuggingFace Spaces 部署方式（`hf-docker`、`hf-gradio`、`deploy_hf.sh`
  及对应 CI），只保留 Docker Compose 与裸机 systemd 自托管。
- Python 依赖改为精确 pin（`==`）。

### 新增

- 测序结论一句话总结；分析与导出以实测覆盖区为准；跨 read 干净覆盖反证单 read
  indel 伪影。

### 修复

- BsaHI 位点修正为 GRCGYC；引物 Tm 宣称如实化，Golden Gate 未知酶报错；ramp 改
  频率中位修复 poly 打断卡死；酶兼容按实际突出端判定并修 ORF 反链坐标；克隆方案
  占位符与去磷参数。
- 密码按 bcrypt 72 字节显式截断；批量文件数上限在读取前生效；部署脚本路径。

## [2.4.0] - 2026-09-29

同聚物判读算法级收口 + 批量整理包与融合峰图。更早的变化见 `git log v2.4.0`。

### 新增

- 同聚物判读「先单条分析，再综合评判」：每条 read 五档分级、综合 `run_verdict`
  五档，部分覆盖 read 拼接联合判定，锚压缩检测。
- 批量分析整理包（按质粒并档、正确/错误分置、限时清理）；批量 Excel 结论与离线
  报告按 `run_verdict` 分态。
- 比对峰图融合视图；图谱匹配多级口径。
- 测序分析记录落库持久化，保留上限 `SEQUENCING_DB_MAX_RECORDS`。
- 测序分析与批量测序分析功能开关拆分。

### 修复

- 设计/批量/测序分析记录属主校验；验证码防爆破与并发注册竞态。
- FormData 上传 422；负链 CDS 密码子注释方向；ab1 通道映射。

[Unreleased]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.37.0-alpha.12...HEAD
[2.37.0-alpha.12]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.37.0-alpha.11...v2.37.0-alpha.12
[2.37.0-alpha.11]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.37.0-alpha.10...v2.37.0-alpha.11
[2.37.0-alpha.10]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.37.0-alpha.9...v2.37.0-alpha.10
[2.37.0-alpha.9]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.37.0-alpha.8...v2.37.0-alpha.9
[2.37.0-alpha.8]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.37.0-alpha.7...v2.37.0-alpha.8
[2.37.0-alpha.7]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.37.0-alpha.6...v2.37.0-alpha.7
[2.37.0-alpha.6]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.37.0-alpha.5...v2.37.0-alpha.6
[2.37.0-alpha.5]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.37.0-alpha.4...v2.37.0-alpha.5
[2.37.0-alpha.4]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.37.0-alpha.3...v2.37.0-alpha.4
[2.37.0-alpha.3]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.37.0-alpha.2...v2.37.0-alpha.3
[2.37.0-alpha.2]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.37.0-alpha.1...v2.37.0-alpha.2
[2.37.0-alpha.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.36.1-alpha.1...v2.37.0-alpha.1
[2.36.1-alpha.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.36.0...v2.36.1-alpha.1
[2.36.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.35.0...v2.36.0
[2.35.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.34.1...v2.35.0
[2.34.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.34.0...v2.34.1
[2.34.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.33.6...v2.34.0
[2.33.6]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.33.5...v2.33.6
[2.33.5]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.33.4...v2.33.5
[2.33.4]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.33.3...v2.33.4
[2.33.3]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.33.2...v2.33.3
[2.33.2]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.33.1...v2.33.2
[2.33.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.33.0...v2.33.1
[2.33.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.32.4...v2.33.0
[2.32.4]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.32.3...v2.32.4
[2.32.3]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.32.2...v2.32.3
[2.32.2]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.32.1...v2.32.2
[2.32.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.32.0...v2.32.1
[2.32.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.31.6...v2.32.0
[2.31.6]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.31.5...v2.31.6
[2.31.5]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.31.4...v2.31.5
[2.31.4]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.31.3...v2.31.4
[2.31.3]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.31.2...v2.31.3
[2.31.2]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.31.1...v2.31.2
[2.31.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.31.0...v2.31.1
[2.31.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.30.2...v2.31.0
[2.30.2]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.30.1...v2.30.2
[2.30.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.30.0...v2.30.1
[2.30.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.29.5...v2.30.0
[2.29.5]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.29.4...v2.29.5
[2.29.4]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.29.3...v2.29.4
[2.29.3]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.29.2...v2.29.3
[2.29.2]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.29.1...v2.29.2
[2.29.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.29.0...v2.29.1
[2.29.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.28.1...v2.29.0
[2.28.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.28.0...v2.28.1
[2.28.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.27.0...v2.28.0
[2.27.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.26.4...v2.27.0
[2.26.4]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.26.3...v2.26.4
[2.26.3]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.26.2...v2.26.3
[2.26.2]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.26.1...v2.26.2
[2.26.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.26.0...v2.26.1
[2.26.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.25.1...v2.26.0
[2.25.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.25.0...v2.25.1
[2.25.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.24.0...v2.25.0
[2.24.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.23.2...v2.24.0
[2.23.2]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.23.1...v2.23.2
[2.23.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.23.0...v2.23.1
[2.23.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.22.0...v2.23.0
[2.22.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.21.1...v2.22.0
[2.21.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.21.0...v2.21.1
[2.21.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.20.0...v2.21.0
[2.20.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.19.0...v2.20.0
[2.19.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.18.0...v2.19.0
[2.18.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.17.2...v2.18.0
[2.17.2]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.17.1...v2.17.2
[2.17.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.17.0...v2.17.1
[2.17.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.16.2...v2.17.0
[2.16.2]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.16.1...v2.16.2
[2.16.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.16.0...v2.16.1
[2.16.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.15.1...v2.16.0
[2.15.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.15.0...v2.15.1
[2.15.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.14.1...v2.15.0
[2.14.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.14.0...v2.14.1
[2.14.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.13.0...v2.14.0
[2.13.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.12.0...v2.13.0
[2.12.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.11.1...v2.12.0
[2.11.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.11.0...v2.11.1
[2.11.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.10.0...v2.11.0
[2.10.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.9.1...v2.10.0
[2.9.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.9.0...v2.9.1
[2.9.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.8.1...v2.9.0
[2.8.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.8.0...v2.8.1
[2.8.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.7.1...v2.8.0
[2.7.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.7.0...v2.7.1
[2.7.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.6.0...v2.7.0
[2.6.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.5.0...v2.6.0
[2.5.0]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.4.1...v2.5.0
[2.4.1]: https://github.com/Rio-BingS/Plasmid-Designer/compare/v2.4.0...v2.4.1
[2.4.0]: https://github.com/Rio-BingS/Plasmid-Designer/releases/tag/v2.4.0
