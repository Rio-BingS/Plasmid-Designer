# 已知问题与修复历史

> 本文件记录**仍未解决**的已知问题，以及历次审计的**修复索引**。
> 代码注释里的「KNOWN_ISSUES x.y」「终审 X-NN」编号均指向下文对应条目；
> 已修复项只保留一行摘要，逐项细节（复现步骤、回归用例）请看对应提交。
>
> 状态标记：⬜ 未解决 / ✅ 已修复

---

## 未解决 / 挂账 ⬜

1. **poly 内部「缺第几个 A」信息论不可解**：同聚物内的缺失落点无法由峰图唯一
   确定，维持「计数确证但定位存疑」注记即正确答案，非 bug。
2. ~~**Gibson 双酶切 plan 落空时引物与组装语义脱节**~~ ✅ 已修（2026-12-03）：
   `ConstructAssembly` 显式记录骨架左右连接边界（`left_cut`/`right_cut`），Gibson 双酶切因位点缺失等回退 MCS 区间替换时，PCR 引物同源臂与全基因合成 oligo 同步锚定 MCS 左右边界，反向引物不再落入已被切除的 MCS 内部废片段。
3. ~~**custom_arms 负链装配的融合克隆检测不覆盖**~~ ✅ 已修（2026-12-06）：
   `core/construct_assembly.py` 新增 `gibson_junction_fusion_minus`，在 `_resolve_custom_arms_start_codon` 对称检查负链装配连接点（`right_cut + 1`）落入负链 CDS/tag 时的读码框相位（无论是否以 ATG 开头均提示移码）与同框内部 Met，与正链融合逻辑对齐。
4. ~~**custom_arms 模式不产出载体线性化引物**~~ ✅ 已修（2026-12-06）：
   `DesignOptions` 与 `RowParams` 新增默认关闭的可选开关 `design_backbone_primers: bool = False`，开启时由 `PrimerDesigner.design_backbone_linearization_primers` 按环状载体保留区间（兼容跨原点切除）额外生成反向 PCR 骨架线性化引物对 `Backbone_F` / `Backbone_R`，单条设计页与批量设计页同步提供勾选入口。
5. ~~**tracy 产物格式未在真实环境核对**~~ ✅ 已修（2026-12-03）：
   在线上生产容器（`tracy v0.9.1`）用精确高斯合成 `.ab1` 与公开基准 `3730.ab1` 实测核对并修正两处真实差异：① `tracy basecall -f json` 的 `basecallPos` 实为 1-based（与 JSON `pos: 1..N` 同基准），`pipeline._parse_tracy_json` 改为减 `1` 对齐院内 0 基 `PLOC`；② `tracy decompose` 产出的 `dec.json` 实际键为 `alt1align`/`alt2align`（及 `allele1align`/`allele2align`、`allele1fraction`/`allele2fraction`），且 `.align1`/`.align2` 首条等位记录后紧跟 `>ref` 与 ASCII 比对框，`core/sanger/decompose.py` 已按实测结构解析并剥离 gap `'-'` 还原纯 `ACGTN` 序列。
6. **Sanger 基准集阈值为合成语料标定**（2026-11-07，goal T23）：
   `test_sanger_benchmark.py` 的位点级敏感度 ≥0.95 / 特异度 ≥0.99 /
   混合 FPR=0 来自 35 项合成场景 + 3 个无设计参考的 Biopython 真实 AB1
   （真实文件仅参与混合 FPR，位点级真值不可用）。当时实测均为
   1.0/1.0/0.0（见 docs/SANGER_CALIBRATION.md）；换入带设计参考的真实
   数据后需按实测重标定阈值并同步 truth.yaml `thresholds` 与本文档。
7. **大文件重构（推进期不做，2026-11-10 解除行数门禁）**：
   项目处于推进期，为过「单文件 ≤900 行」门禁而先拆分，把资源花在结构
   调整上、拖慢功能推进。门禁已改为**只提示不阻断**（`scripts/check_file_size.py`
   永远退出码 0，`--top N` 看最大的几个；CI 只打印清单）。
   待重构清单（维护期集中处理，那时无功能压力、也能一次看清真实切分线）：

   | 文件 | 行数 | 建议切分线 |
   |---|---|---|
   | `core/sanger/pipeline.py` | 1004（已于 2026-12-07 拆出 `consensus` / `cds_translate` / `confidence_pass`） | 主管线保留 tracy basecall 与 S0–S7 编排 |
   | `app/design_service.py` | 886（已于 2026-12-07 拆出 `design_restriction` / `design_fusion` / `design_primers_flow`） | 主入口保留顶层流水线与 GenBank 组装 |
   | `views/BatchDesignView.vue` | 617（已于 2026-12-03 拆出 4 个子组件） | 载体池 / 序列输入与预览表 / 公共参数 / 进度区 |
   | `views/DesignView.vue` | 732（已于 2026-12-07 拆出 `DesignSequenceAndVectorSection` / `DesignCloningAndOptimizationSection`） | 序列与载体来源 / 克隆与密码子优化 |
   | `components/SequencingPanel.vue` | 1155（已于 2026-12-07 拆出 `SequencingWorkbenchHeader` / `SequencingUploadSection` / `SequencingDetailDrawers`） | 峰图画布宿主保留于主面板，其余抽离至 `components/sequencing/` |
   | `core/primer_designer.py`、`core/clone_strategy.py` | 822 / 1136（`primer_designer` 已于 2026-12-07 拆出 `core/synthesis_oligos.py`） | 策略与全基因合成分离 |

   重构时以「职责边界 + 现有测试不改」为准，不为凑行数而拆。

**2026-11-18 Sanger 分阶段重构收口时的已知问题**（8–14，其中 8、9、11、12 已于同日收尾修复；架构与口径见
SANGER_ALGORITHM_REPORT.md 第 1 节、第 2.7 节）：

8. ~~**个别样品头行「已测」后为空**~~ ✅ 已修（2026-11-18，见修复历史「Sanger 重构收尾」）。
9. ~~**正文 6 行预算会把「疑似混合样品」汇总行挤进折叠组**~~ ✅ 已修（2026-11-18，
   见修复历史「Sanger 重构收尾」）。
10. ~~**主变异行与 poly 子行的 indel 长度可能不同**~~ ✅ 已修（2026-12-06，`SANGER_ALGO_VERSION="v19"`）：
    当同聚物/重复区 `PolyCall` 处于 `COUNT_CONFIRMED` 且增减方向一致时，`render_site.severity_lines` 主变异行（含移码分支）与批量整理包 Markdown 报告统一对齐至多 read 综合计数 `abs(PolyCall.delta)`，并在与单条比对长度不一致时括注「`比对报 Xbp`」；`SANGER_REPEAT_FROM_POLYCALL=0` 可回退旧口径。
11. ~~**酶库仍有两份**~~ ✅ 已修（2026-11-18，见修复历史「Sanger 重构收尾」）。
12. ~~**`infer_scope` 独立于 `resolve_scope`**~~ ✅ 已修（2026-11-18，见修复历史
    「Sanger 重构收尾」）。
13. **样本不足：二、三核苷酸 poly**：现有对照样本里没有这类重复结构的真实数据，
    PolyCall 对它们的计数、缺失数取 min、大量缺失报警目前只靠单元测试兜底。
14. ~~**10 个 xfail 是已知口径差**~~ ✅ 已修（2026-12-03，全量 `xfail` 清零）：
    - 7 项「只有零散双峰、未形成套峰的合成混合样品」（基准集 S14、场景库 2 项、
      pipeline 4 项）：按 2026-11-17 定案将期望更新为现行二期口径（`pending` 待定 +
      正文提示仍可能两克隆混合，同时保留 `SANGER_MIXED_LINES_READCALL=0` 旧口径对照）；
    - 1 项本机未入库真实数据回归（poly(A) 大段缺失约 36%）：确认接受 `poly_large_deletion`
      判 `✗` 并更新本机断言转绿；
    - `CM3` 场景构造修正 `r2` 1bp 偏移（`ref[301:450] → ref[300:450]`）并按双侧接合区各自覆盖构造转绿；
    - `xr1b` 相邻 4bp 不一致单 read 插入修复：在 `_clean_cover_reads` 识别邻近（±5bp）非共享差异并经 `SiteCall` 硬阻断 `UNR_OVERLAP_DISCORDANCE` 降为 `unresolved`（`SANGER_ALGO_VERSION` `v17→v18`）。
15. ~~**MX 批次交付清单与重脱敏文件名脱节**~~ ✅ 已修（2026-12-03）：
    本机仓库外 `sequencing results\测序.xlsx` 已按 `sanitize_mapping.csv` 同步至新脱敏编码（原件备份于外层目录），本机专用 5 项回归随 `v3.2` 核心区（`≤700bp`）双峰基线复核更新后全部真跑通过（本机 16 项真实数据回归 16 passed / 0 skipped / 0 xfailed）。

**2026-11-18 全项目审核挂账**（16–22；确认可修的已于 2026-12-03 去重落地，见「修复历史」，以下为暂不处理的）：

16. ~~**删户后该用户的测序记录仅管理员可见**~~ ✅ 已修（2026-12-06）：`crud.delete_user` 在同一事务内级联物理删除该用户名下的 `SequencingAnalysisDB`（含压缩峰图）、`SequencingScopeMemoryDB` 与 `RevokedTokenDB`，管理端删户同时经 `purge_owner_cache` 清除进程内存 `_ANALYSES`、待落库队列、磁盘批量整理包与分块上传会话及设计/批量内存镜像。
17. ~~**发信端点限额与登录同桶、无按地址冷却**~~ ✅ 已修（2026-12-03）：`verify-email` 与 `resend-verification` 拆入独立于登录的 `auth_verify` / `auth_send` / `auth_email_ip` 配额桶（按 `IP + 验证会话` 计数，与同出口 IP 登录互不挤占），并在受保护键表新增跨 IP、防洪泛淘汰的按目标邮箱发信冷却（`email_send_cooldown`）与日上限（`email_send_daily`），注册首发与重发共用。
18. ~~**`persist_record` 在 heavy 槽内落库**~~ ✅ 已修（2026-12-04）：单样品分析、批量分析与分块上传 `finalize` 改为在 `_heavy_slot` 释放后经独立 `_persist_slot` 线程池执行 `persist_record` 与范围记忆写入，并在 `_PENDING_PERSIST_IDS` 保护下防止容量淘汰在落库前清空峰图，单核 VPS 大批量落库期间不再阻塞后续比对任务进槽。
19. ~~**前端 `tsconfig` 不含 `tests/`**~~ ✅ 已修（2026-12-04）：`src/frontend/tsconfig.json` 已将 `tests/**/*.ts` 纳入检查范围并升级目标库至 `ES2022`，同步修正 `BatchSubmitResponse` / `AuthTokenResponse` 等前后端接口类型漂移与单测夹具，`vue-tsc --noEmit` 全目录零报错。
20. ~~**证据包面板无重试按钮**~~ ✅ 已修（2026-12-03）：`EvidencePackPanel.vue` 在拉取或下载失败时展示内联「重试」按钮，且下载失败时保留已加载的位点证据包内容不被遮蔽。
21. ~~**兼容再导出与双跑期收尾**~~ ✅ 已修（2026-12-06）：业务模块内导入已全部对齐至权威定义模块（`app.schemas`、`core.primer_base`、`core.enzyme_sites`、`core.sanger.clone_match/params/homopolymer`），GenBank 共识导出直接读取 `PolyCall` 正式状态替代 `LEGACY_VERDICT` 反查，清理无外部引用的冗余转发，并将 `pipeline.py` 的一期 `SiteCall` 影子双跑收口至仅在 `SANGER_SITECALL_SHADOW=1` 调试时执行。
22. **`abif_repair` 目录布局假设**：染料团修复按常见 3730/3100 的 ABIF 目录布局处理；非常见仪器/布局的异常文件未在真实数据核对过，遇到时按实测修。

---

## 部署备忘（1 核 2G VPS，非代码问题）

1. **线上实况（2026-10-26 起）是 Docker Compose**：四容器跑在这台 VPS 上
   （`/opt/plasmid-designer`，见 HANDOVER §2「线上部署」），发版 = 按 tag reset +
   `docker compose build backend frontend` + `up -d --force-recreate`。
   `Dockerfile.frontend` 的 `vite build` 峰值内存偏大（曾评估超 1G 有 OOM 风险），
   实际运行正常但**发版时留意构建阶段内存**；若出现 OOM 再回到「本地构建传 dist」。
2. **裸机部署（`deploy/bare/`）是备选路线，线上未采用**：SQLite +
   `REDIS_ENABLED=false` + `--workers 1` 总占用约 500MB 内，内存紧张时是合理的
   退路；此前「推荐裸机」的表述已过时。
3. **瓶颈是 CPU 不是内存**：密码子优化/引物设计为 CPU 密集的 Python 计算，批量任务
   串行执行（对单核反而友好），单条设计秒级、批量明显排队属预期行为。

---

## 防回潮约束（改相关代码前必读）

**Sanger 判读链路的工程约束**（2026-11-07 全量修复 goal §2 沉淀 1-5 条；
2026-11-08 复审 R8 登记为常读项；6-10 条为 v2 goal 的五条防回潮补齐
（RV P1-5）；11-15 条为 goal v3 W15 新增——改 `core/sanger/` 与测序
API 前先逐条对照）：

1. **判定不依赖文案**：禁止用字符串匹配做判定/分组逻辑（`"疑似混合样品"
   in x`、`startswith("合格")`、前端 `includes('低置信（')` 一类）。结论
   折叠分组走 `result["conclusion_groups"]` 结构化标记（R6）；分拣走
   `verdict.status` 直查表；唯一豁免是前端对**旧记录**（无结构化键）的
   文案回退，新代码不得新增匹配点。
2. **API 契约只加不改**：不改路径、不改已有字段语义；新增返回字段必须
   同步 `src/frontend/src/api/sequencing.ts` 类型，并在
   `sequencing_routes._summary` 下发白名单显式登记（该文件 958 行预算，
   加行要合并相邻行找补）。
3. **向后兼容旧记录**：旧分析记录没有新字段，读取/重放/前端展示必须
   正常（`tests/test_sequencing_rehydrate.py` 保持绿）；新字段全部可选，
   前端缺字段降级为旧展示。
4. **口径变更必须递增 `SANGER_ALGO_VERSION`**（`core/sanger/pipeline.py`，
   写入 result["algo_version"]），并在 HANDOVER §2 版本常量处登记；
   判定口径/阈值/真值修订的提交正文要写清依据（复审 R1-R4 先例）。
5. ~~**尺寸预算**~~（**2026-11-10 解除**）：推进期不为行数强制拆分——
   `scripts/check_file_size.py` 只提示不阻断。但**新逻辑仍应放新模块**
   （按职责切分，而不是把什么都塞进 pipeline.py）；大文件重构清单见
   「未解决 / 挂账」第 7 条。
6. **unresolved/N/坏文件不得出 ✓**：N 调用、IUPAC 模糊、解析失败的
   read 永远不构成验证证据——✓（pass）的资格门（✓ 资格门输入）必须
   把这些位点算作未验证；别在解析端「宽容豁免」把它们洗成可信碱基。
7. **覆盖判定只用 verified**：verified=可信区内的碱基才算验证（首尾
   不可信区、N 列、Q 低于门槛的列不构成验证）；measured（测到的 raw
   覆盖）只用于「已测范围」陈述，两者不得混用或互相替代。
8. **判定只读 verdict**：一切出口（网页头行、Excel、前端卡片、批量
   分拣、复核队列）从 `result["verdict"]` 的 status/blocking 派生，
   不得绕过 verdict 直接读 variants/coverage 自行下结论。
9. **坐标换算只走 ReadRefMap**：read↔ref 双向换算统一走
   `core.sanger.alignment.ReadRefMap`（含环状跨原点/插入缺失形态），
   禁止散点重算 `ref_start + offset` 一类算术——跨原点会立刻错位。
10. **混合互检与变异互检同一标准**：混合双峰（mixed_variant）与普通
    变异（confirmed/unresolved）走同一套跨 read 互检与三态裁决；混合
    侧不得有更宽松的「直接判真」捷径。
11. **判定只对 scope 负责**（goal v3 W15）：范围外一律「未评估」
    （out_of_scope info），任何出口不得对范围外位点给出 pass/fail/
    pending 判词——「测了哪里说哪里」。
12. **未声明范围不得输出「构建与设计一致」**（goal v3 W15）：measured
    口径下头行/Excel/前端都不得出现整参考一致性主张；「已测区段与
    设计一致（范围外未评估）」是唯一允许的措辞形态。
13. **目的基因模式不得以裁剪后的参考做未比对判定**（goal v3 W15，
    CM P0-A/P0-B）：cds_mode 只改范围与展示，比对始终全质粒；裁窗
    只允许 MAX_REF_BP 兜底（full_ref 窗口外 located_outside），禁止
    把「read 落在窗外的未比对」误判成「与 CDS 一致」。
14. **缺口必须归因**（goal v3 W15）：coverage.gaps 每条带 cause
    （beyond_primer=引物够不到 / read_shortfall=应测未测 / unknown=
    归因不明）；新增缺口路径必须三选一归因，不得回退到无 cause 的
    裸缺口（前端按 cause 着色/入队依赖它）。
15. **修改 scope 不得触发重新比对**（goal v3 W15）：范围变更一律走
    `build_verdict` 纯函数重算（W11 重算端点契约，analyze 打桩计数
    为 0 锁定）；任何把 scope 变更接到 analyze 重跑的改动都是契约破坏。

**v3.1 新增（2026-11-10，X7 沉淀；改 Sanger 判读链路前逐条对照）**

16. **峰形退化区段内的双峰不得判混**（X1 / RB P0-1）：退化判据是
    `峰宽 FWHM ÷ 相邻峰间距 > resolution(1.0)` 连续 ≥15bp（`peak_shape.py`，
    参数在 `params/peak_shape.json`）。区段内的双峰一律作「测序未达」
    （unresolved），不进 `mixed_positions`、不进 widespread 计数、不进
    af 分带。**不得**为了让某个场景过而放宽 resolution、加回窗口平滑
    （`smooth_window>1` 会在真实数据上虚构退化段）或加大 `pad_bp`
    （相邻峰窗必然重叠，>1 会误杀正常位点）——三者在 X1 都实测过并回退，
    依据与分布见 PROGRESS_v3.1「X1 峰形阈值来源与分布」。
17. **头行唯一来源是 `verdict.headline`**（X3 / RB P0-3）：网页结论首行、
    Excel 结论列（`verdict.excel_conclusion`，= headline 去符号）、前端卡片
    三者逐字同源。任何出口都不得自行拼接头行或另行判断状态/区间；
    没有 verdict 的旧记录走 `_conclusion_summary` 降级分支（保留旧文案）。
    新增出口时先问「这个串是否等于 headline」。
18. **复核队列按 read / 区段 / 位点三级聚合**（X2 / RB P0-2）：read 已判
    mixed（widespread/local）、整体低质量或退化 ≥30% 时折成一项「read 问题」，
    其位点收在下面；同类相邻 ≤20bp 合并为区段项；位点级只收确证差异与
    范围内孤立未决位点。**未声明范围的 `unresolved_site`/`minor_af_site`
    只计数不入队**，且 `minor_af_site` 任何范围下都不入队（它是丰度判据
    结论，不是「读不清」的未决位点）。网页结论正文限 6 行（头行 + 5 行要点，
    `conclusion_fold.py`），折叠优先级见该模块 docstring——确证差异行、
    差异摘要、变异注记（↳ 酶切位点）、CDS 结论**永不折叠**。
19. **X0 之后不得修改场景构造或断言**（goal v3.1 第三条）：`tests/sanger_scenarios.py`
    的构造与 `tests/test_sanger_scenarios.py` 的断言在 X0（628e3b1）后冻结。
    实现做不到时停下汇报，不得为过测试放宽断言或改构造。自检：
    `git log -p 628e3b1..HEAD -- tests/sanger_scenarios.py` 应只有注释改动。

**分阶段重构新增（2026-11-18；改 `core/sanger/` 前逐条对照）**

20. **判定只在 SiteCall 与 judge**：位点状态只由 `sitecall.decide_variant` 定，硬阻断
    只登记在 `sitecall.HARD_BLOCKS`；verdict 只由 `judge.judge` 调用 `build_verdict`
    （范围重算、人工复核、decompose 后重建都走 `judge.rejudge`）。下游读状态一律经
    `sitecall.site_status`、`polycall.poly_calls_of`、`ReadCalls.from_result`，不得
    各自从旧字段推导。
21. **文案只在 `render_*`**：分析阶段只产结构化字段（`low_cause`、`mixed_summary`、
    `cds_facts`、`poly_dropouts`、`verdict.impact` 等），中文结论行只在
    `render_site` / `render_poly` / `render_mixed` / `render_cds` / `render_impact`
    里生成；`_build_conclusion` 只排序与折叠。
22. **参数集中在 `params.py`**：新阈值按阶段登记到 `STAGE_PARAMS`；只有 S1–S3 参数
    进缓存键，S6 阈值（如 poly 大量缺失）不进。口径调整要带环境变量开关，便于回旧
    口径对照（开关表见 SANGER_ALGORITHM_REPORT.md 第 7 节）。
23. **真实测序数据及其衍生信息一律不入库**（2026-11-21 政策，CI 阻断）：真实数据
    **含脱敏件**同属真实数据，连同其衍生测试信息（真实样本代号、真实位点坐标、
    真实基线数字）一律不进 git 仓库，文档里只许写「见本机基准」级别的泛化表述；
    真实数据回归测试文件与数据同放本机 gitignored 目录（`tests/data/real_ab1/`，
    pytest 自动收集），GitHub CI 不跑真实数据回归。守卫
    `scripts/check_real_data_absence.py` 检查**索引快照**（`--index`，与
    commit 对象一致）及**每个待推送提交**（`--tree`，内容不只看 tip）。
    规则三层：①扩展名白名单准入（白名单外一律拦，加新格式须显式登记）；
    ②路径：real_ab1 整目录、15 种测序交付格式、fasta 仅限 tests/fixtures/；
    ③内容：真实标识/位点词边界 + ABIF 文件头嗅探防改名。公开基准只认
    三个精确文件及 SHA256，公共载体目录只豁免已知坐标、不能豁免标识。
    commit 前 `githooks/pre-commit`、推送前 `githooks/pre-push` 均失败
    默认拒绝；新克隆/重建 venv 跑 `python scripts/setup_hooks.py`，固定
    当前 Python 绝对路径并做索引自检。GitHub `guard.yml` 对 push 的
    before..after 与 PR 的 base..head 每提交完整检查，**但它是推送后检查，
    不回滚、不阻止先落远端**；真正的合并准入须另配分支保护/ruleset。
    本机钩子可被配置或 --no-verify 绕过，作用是防误操作，不是对恶意改写
    的安全边界。黑盒回归见 `tests/test_real_data_absence.py`（索引/工作区
    错配、中间提交、>100 提交、公开件替换、工具缺失）。新增涉及真实数据
    的文档/测试时写泛化表述，不要把守卫当过滤网往里塞真实信息，更不要
    绕过守卫。

- **测试里改 site_settings 状态必须用 `app.database.SessionLocal`**（真实
  文件库），不是测试模块自己的内存库；用例结束必须恢复默认设置并
  `invalidate_cache()`，否则污染同进程后续模块（设计端点会 403）。
- 匿名 sequencing 记录的行为契约：创建响应下发 `access_token`（批量整批
  共用），前端存 sessionStorage 自动带头；列表不返回任何匿名记录 ID
  （含持令牌者）；改造前无 token 的遗留记录仅管理员可读/删、列表不展示
  （v2.6.0 起，4e769ae；不要改回公开）。
- 前端 read↔ref 映射用 `query_start/query_end`（比对块绝对坐标，终审 A-20），
  不要回退到 `L-1-qi` 镜像式。
- 真实 .ab1 回归集随 2026-11-21 政策迁到本机 gitignored 目录（与数据同放，
  不在仓库）；其中 MX 批次的「疑似混合样品」是该批数据的真实判定，不是误报，
  勿按理想断言改。
- **PLOC 是 0 基峰心采样点索引，解析端不要减 1**（T24.1，2026-11-07 实测
  3730/3100/310 三个真实 ab1：原值即落在峰心，减 1 反而系统性偏左一格）。
  合成器 `tests/abif_utils.py`（make_ab1/make_trace_ab1）同口径直写峰心
  索引；「峰窗以峰心对称取面积」后，滞后主峰的染料 blob 肩峰占比实测下降
  （MX 快照 work/after_T24.json：混合计数 9/18/19→8/16/17，核心判定不变），
  F1/F2/M12 truth 由此从 pending 转 pass——别把 −1 加回去「修」回归基线。
  tracy basecallPos 同口径（基准核对挂账见上 #5）。
- 在线序列来源（`core/online_sources.py`）：SnapGene 在线库只做低频、单次、人工触发的
  读取（进程级限速 + 结果缓存），**不要加定时同步/批量镜像/对外再分发 zip**；其
  `robots.txt` 明确 `Disallow: /local`，商业用途须先获 GraphPad Software, LLC 许可。
  SnapGene 在线库受独立开关 `SNAPGENE_ONLINE_ENABLED` 约束（**默认 true**，设 false → 404），
  开启后只读端点也须登录（`app/online_import.require_snapgene_user`，匿名 401），落库仍
  管理员；不要把它并回 `ONLINE_IMPORT_ENABLED`、不要放开匿名（见下「已接受风险」）。
  Addgene 全长序列 2026-08 起需登录：无凭据时 `addgene_sequence_bytes` **必须**抛
  `AddgeneLoginRequired`（403 + 指引），任何情况下不得代登录/绕登录墙；有
  `ADDGENE_SESSION_COOKIE`（用户自备，仅单用户自托管适用）时也只以 https 发给
  `addgene.org`：`_http_get` 禁用 urllib 自动重定向、逐跳校验 https + 主机白名单
  （裸主机名），Cookie 用 `add_unredirected_header` 且跨主机即永久丢弃；取序列的
  `try_sequence` 分支仅管理员；不得写入响应/日志。不要改回 `urlopen` 或普通请求头。
- UniProt 是**蛋白库**：`core/online_sources.py` 只允许用它反查 Entrez/EMBL/RefSeq/
  Ensembl 交叉引用（`nucleotide_candidates`）再把用户引到核酸来源；不要把蛋白序列
  当质粒/图谱序列导入（`ENSEMBL_SEQ_TYPES` 拒绝 protein 是同一原则）。
- **`validate_set_id` / `validate_plasmid_id` 不要退回字符白名单**：SnapGene 索引里
  的 `url` 与集合 `path` 实际带 `( ) + ' &`（`pET-28a(+)`、`pcDNA3.1(+)`、
  `pBluescript_II_KS(-)`、`pCDF-2_Ek_LIC_(linearized)`；19 个集合 2822 行里 488 个
  ID 如此），这两个值只拼进查询串且一律 `quote(..., safe="")`、主机由 https 白名单
  钉死，所以只排除 `/ \ ? # %` 与控制字符即可。白名单时代的症状是**搜索能列出、
  点导入/预览 422「序列 ID 无效」**——搜索不校验 ID、导入才校验，两者口径必须一致。
  新增/调整校验时，拿真实索引（`src.snapgene_set_index` 全量跑一遍）回归，别只看样例。
- 导入载体的出处一律写结构化 `data_provenance`（`app/vector_import.provenance_block`，
  形状与内置载体 YAML 一致：source/url/fetched_at/license + 来源特有字段），描述里那句
  可读标注**不能替代**它；新增导入通道时同步写。
- 载体拓扑按真实值落盘（`topology: circular|linear`）：线性片段（PCR 产物、Ensembl 片段、
  线性 GenBank 记录）不要再用「一律环状」画图谱（`app/map_documents._vector_topology`）。
- 载体 YAML 的 `features[]` **必须带 `name`**（缺省回退到 type）：解析入口用
  `core/plasmid_map/parsers`，落盘入口用 `app/vector_import.py`；不要再用
  `external_vector_importer.GenBankImporter` 那种正则解析（.dna 会变空序列）。
- 路由模块里取配置一律写 `config.settings.X`（调用时解析），不要
  `from app.config import settings`——`tests/test_config_cors.py` 会 `reload(app.config)`
  换掉实例，旧引用会让测试打桩失效并写进真实 `data/`。
- **测试要把载体目录指到 tmp 时必须打两处**：`app.config.settings`（路由用）**和**
  `app.design_service.settings`（`get_vector_library` 用，module 级 `from app.config
  import settings` 拿到的是 reload 前的旧对象）；只打前者会出现「刚导入的载体 404」。
  另外载体响应缓存 `vector:<id>` 会跨用例命中，用例开始/结束都要
  `cache.backend.clear_pattern("vector:*")`（`tests/test_online_sources.py::vectors_dir`）。
- **401 只清会话**：接口若要拿 401 表达业务错误（凭据/验证码无效），必须加进
  前端 `api/index.ts` 的 `SESSION_401_EXEMPT_PATHS`；带 `X-Access-Token` 的请求
  一律不清会话。CSRF 豁免只认原样路径（含 `//`、`.`、`..`、`%2e` 的一律不豁免）。
- **核心 `analyze()` 的 `circular` 是必填关键字参数，没有默认值**（T25.2/M9）：
  拓扑是判定语义的一部分，核心层不猜测——调用方从参考对象读取真实拓扑后
  显式传入（图谱/载体记录走 `parse_reference_topology` + `reference_circular`
  「明确标 linear 才线性，未标明默认环状」；设计流走载体记录的
  `_vector_is_circular`）。新调用点不要给 `circular` 补回默认值，更不要在
  核心层用 insert_start 之类对齐产物反推拓扑。
- **共识投票**：明确碱基优先于 N/IUPAC（`pipeline._pick_base_vote`），单 read 覆盖
  仍如实保留 N；压缩区降级只降 `support_reads < 2` 的单 read 证据
  （`pipeline._merged_zone_artifact`）——这两条是「N 不进共识 / 互证不被单 read 拖累」
  的执行点，别再退回同权计票或无条件降级。
- **合成 oligo 片数恒偶**由 `_equal_step_tiles` 保证（返回片数 == 传入 n_tiles）；
  不要再按 `ceil` 步长逐片推进，那会少返回一片、把错位交替退化成奇数片。

---

## 修复历史 ✅
### 2026-11-21 真实测序数据彻底出库（政策变更：含脱敏件一律不入库）

- **背景**：云端重构（11-18~20）按 W16 决策把脱敏真实子集（约 1.5MB）
  重新入库供 CI 回归；用户 2026-11-21 定策——
  脱敏件同属真实数据，一律不入库（CHANGELOG [Unreleased] 有升级注意）。
- **处置**：临时克隆 + git filter-repo 从 `feat/matchmap-focus` 全部历史移除
  `tests/data/real_ab1/` 并 force push（72 提交改写、指向含数据谱系的 tag
  同步重写，分支 cf5b976→acfc3f9）；本地旧线 3 分支 bundle 归档到仓库外
  （`plasmid-designer V/old-line-history-20261121.bundle`）后删除 + reflog/gc，
  12 个数据 blob SHA（6 个未脱敏原件 + 6 个脱敏件）实测全部不在本地对象库。
  GitHub 服务端对历史 force-push 残留对象仍可按 SHA 取回，彻底清除需联系
  GitHub Support 请求 GC（用户后续自行决定）。
- **代码**：`.gitignore` 恢复 `tests/data/real_ab1/`；RQ1/RQ2 场景测试补
  skip-if-missing（此前数据缺席会 FileNotFoundError 红灯）；仓库内 5 处
  `plasmid-designer V1.01` 硬编码修正为 `plasmid-designer V`（11-18 目录改名
  断链，本机真实回归此前一直静默 skip）+ test_real_data_regression 补
  「清单与文件名不同步」守卫（见未解决第 15 条）。
- **验证**：全量 pytest 2310 通过 / 55 跳过 / 10 xfail；隐藏数据模拟 CI
  （real_ab1 改名移走）92 通过 / 11 skip / 0 ERROR。
- **关联**：2026-11-18 审核修复（批控 `_same_primer` 线性参考、chunkedUpload
  轮询、delete_user 级联、缓存竞态等 P1×2+P2 批量）原 stash 挂在旧线上，已
  重挂到净化新线 `stash@{0}` 并适配云端命名（补丁另存
  `plasmid-designer V/_audit_fixes_20261118.patch`），全量测试绿；落地待用户
  确认（HANDOVER §8 P0）。

### 2026-11-21（续） 真实数据衍生测试信息同批出库（政策延伸：防推送）

- **背景**：数据出库后用户追加定策——**防止相关测试信息被推送**：仓库里引用
  真实样本代号、真实位点坐标、真实基线的测试断言与文档记录，同属真实数据
  衍生信息，一并清除（上文防回潮约束第 23 条由此而来）。
- **处置**：
  - 真实数据专用测试（真实子集复核、真实批次回归、RQ1/RQ2、abif_repair
    真实损坏件、v32 真实锁）整体移出仓库，与数据同放本机 gitignored 目录，
    pytest 自动收集（仓库内留 RQ3 及以下的合成场景，不受影响）；
  - sanger 六个模块与测试、audit 报告、CHANGELOG/HANDOVER/NAMING/ROADMAP
    里所有真实标识与坐标泛化为「本机基准」级表述；
  - 新增守卫 `scripts/check_real_data_absence.py`（路径 + 内容词边界匹配，
    白名单：脚本自身、公共载体 fixture），接入 CI checkout 后第一步阻断。
- **验证**：守卫自检 OK；本地真实回归（数据在场）10 通过 / 1 xfail /
  5 skip（本机 xlsx 旁证与重脱敏件名不同步，见未解决第 15 条）。

### 2026-11-18 全项目审核修复（2026-12-03 去重落地）

两个审计子代理扫全库后确认的修复（原挂于 `stash@{0}`，2026-12-03 与质粒设计全链路修复去重合并入库；未修挂账见「未解决」第 16–22 条，`SANGER_ALGO_VERSION` 保持 `v17`）：

| 项 | 一句话 |
|---|---|
| 批量对照拓扑判据 | `batch_control._same_primer` 对线性参考不再按环状算绕原点最短距离（避免参考两端两组 read 误判同引物对照而漏报克隆特异混合峰），环状参考行为不变；新增线性/环状回归用例 |
| 批量轮询重试 | `chunkedUpload` 轮询期间瞬时网络错误改为有限重试与退避，不再一次失败导致整批结果与匿名令牌不可达 |
| 判读缓存竞态 | `recompute_verdict` / `confirm_review` / `rejudge_poly_thresholds` 三端点改在私有浅拷贝上重算，`persist` 后持锁整体写回 `_ANALYSES`，防止并发读取看到半更新状态 |
| 删户级联 | `delete_user` 改为随户级联删除名下设计（含引物/警告/错误）与批量任务（含关联行），不再置空成无属主公开记录；载体库共享记录维持置空保留 |
| 限流与请求体死条目清理 | `rate_limit` 中 `/api/auth/verify`、`/api/auth/resend-code` 更正为真实路由 `verify-email` / `resend-verification`；`map_body_limit` 移除不存在的 `/api/batch/*` 死分支（保留 `/api/design/batch/*` 8 MB 上限） |
| 证据包 SVG 转义 | `evidence_pack.render_site_svg` 碱基文本做 HTML 转义（防注入纵深） |
| 前端竞态与容错 | 分析页酶切/兼容性检查、测序面板范围预设解析及重算/复核/阈值重判补请求代次与 `analysis_id` 守卫；证据包与共识导出失败显式报错不再静默；批量页徽标优先直查 `verdict_status`；`validatePolyThresholds` 补布尔开关校验 |
| `.env.example` 补全 | 补齐测序分块、会话 TTL、磁盘水位、整理包缓存、并发排队与记录保留上限等 14 个运维旋钮 |

### 2026-11-12 至 11-18 Sanger 分析分阶段重构（一期结构 + 二期口径 + 统一酶库）

结果口径版本保持 `v17`。一期每一步都做到「结论全文、Excel 列、verdict 逐字
0 差异」才往下走；二期每项口径先加开关、出新旧对照，确认后才改默认。架构
与口径细节见 SANGER_ALGORITHM_REPORT.md 第 1 节、第 2.7 节、第 7 节。

| 项 | 一句话 | 提交 |
|---|---|---|
| poly 计数平票 | 宽度法众数平票改按 read 顺序取先出现者，消除哈希随机导致的跳变 | 56e35d9 |
| SiteCall 双跑 | 位点唯一判定表先影子双跑，适配层反写旧字段，0 差异 | d5ec2de |
| read 级套峰 | ReadCall：全程/某点后/局部套峰分开判，套峰段内差异不作确证 | b085135 |
| SiteCall 判定方 | SiteCall 成为判定方，ReadCall 解耦为独立阶段 | 741056d |
| PolyCall + 唯一判定入口 | PolyCall 独立阶段；`judge` 成为 verdict 唯一调用点，修复「重算只换头行」两处缺陷 | e1ddea9 |
| 呈现层四片 | poly、位点低置信原因、双峰行、CDS 判读与 dropout 文案移到 `render_*`，分析侧只产结构化字段 | b7e36e8 / d7eebf1 / edbcf09 / 9bd9ff9 |
| 兼容入口清理 + 定向单测 | 删除旧文案入口，补互检矛盾、合并压缩、Excel poly 尾注等定向测试 | d23ea67 / 74d1829 |
| S5 只读 S4 | poly 下游统一 `poly_calls_of`，位点三态统一 `site_status`；旧存档兼容 | 46dae6c / ac40b0d |
| S0 参考画像与范围 | `build_reference_profile` 纯函数；`resolve_scope` 唯一范围入口 | feb42f7 |
| S1/S2 阶段与参数 | `read_stage` / `merge_variants_stage`；`params.py` 按阶段集中；S1 阶段缓存（默认关） | 1728e08 |
| 硬阻断显式化 | 合并压缩区、跨 read 互检矛盾、染料团进 `HARD_BLOCKS` | 4355e9c |
| 前端阻断标签 | 结论卡补齐 19 项阻断类型中文标签 | 3e061bf |
| 二期：poly 缺失取 min | 完整覆盖、非 noisy 的 read 之间取 min | 033631c |
| 二期：混合行读 ReadCall | 「疑似混合」行与头行改读 ReadCall；单条 read 套峰写「测序套峰」、头行待定 | fa4f10a / 3b2d7a3 |
| 二期：低 AF 只看范围内 | AF<0.15 单点双峰只在声明范围内进 verdict | e9e05e8 |
| 二期：poly 大量缺失报警 | ≥5 个或 ≥15% 判 ✗，阈值 UI 可改、可重新判定 | 9c05a29 |
| 二期：元件补全 + 影响分级 | 三级元件补全、P1/P2/P3、三层报告、设计酶与酶标注导出 | 13f2d03 / 0d061b7 |
| 二期：零散双峰措辞 | 判定不变，提示仍可能两克隆混合、建议挑单克隆复测；前端「附带发现」块 | a8edbd1 |
| 二期收尾 | 变体重复数改读 PolyCall、位点三态全统一、Excel「套峰 read 数」「零散双峰数」两列、S3 置信改纯函数、设计酶与图谱统一扫描口径 | 245e706 |
| poly 子行注明来源 | 综合计数与比对 indel 长度不同时写明来源 | 033cdd2 |
| 设计酶去兜底 | 只取用户/`pd_enzyme` 标注的酶，没有则取范围两端 flank 内单切酶，再没有就为空 | 1e8c03e |

验证（2026-11-18）：全量 pytest 2342 通过、13 跳过、10 xfail（口径差见「未解决」
第 14 条）。

#### Sanger 重构收尾（2026-11-18，原「未解决」第 8、9、11、12 条）

结果口径版本仍 `v17`。验收：293 例结论全文、Excel 列、verdict 与基线逐字对照，
酶库合并与范围入口收敛两项 0 差异；下面两项显示修复共 14 例有意变化（头行 9 例、
正文 5 例），verdict status 全部不变，Excel 结论列不变。

| 原条目 | 原问题 | 修法 |
|---|---|---|
| 8 | FP_Yeast_PEST_1_E07_F 等「唯一 read 读取失败」的样品头行写成「已测 ；范围外未评估」 | 原因：read 全部失败时既无 verified 区间也无实测区段，`verdict._range_text` 拼出空区间。改为写「无可用测序区段」。共 9 例头行与 verdict.excel_conclusion 变化（sh 2、toad 1、geno 6） |
| 9 | 6 行预算把「⚠ 疑似混合样品 / ⚠ 测序套峰」汇总行折进 `mixed_detail`（真实基准形态，本机验证） | `conclusion_fold`：⚠ 级混合汇总行改为永不折叠；正文有 ⚠ 汇总行、且再挤掉「共检出 N 处差异」摘要行就能回到预算内时，摘要行（第 5 级）移入 `notes`。真实基准形态正文仍 6 行、两条 ⚠ 都在；toad/Fully_albino_1/ALL、geno/AcGFP_M1/ALL、geno/ECFP_M1/ALL 本就超预算，补回 ⚠ 行各多 1 行 |
| 11 | 酶数据两份 | 酶菜单、图谱酶集合、单酶属性/详情、厂商表统一放在 `core/enzyme_sites`；`core/plasmid_map/enzymes` 只保留图谱契约形状的扫描，原名 re-export 这些接口，对外不变 |
| 12 | `infer_scope` 独立于 `resolve_scope` | 推断（design_insert / filename_match）成为 `resolve_scope(..., infer=True, ref_stem, read_names)` 的内部一步；调用方（设计记录测序端点）改走 `resolve_scope`；`infer_scope` 保留为兼容包装（冻结场景仍在用） |


### 2025 功能完整性核查（原 docs/FIXPLAN.md）

analysis 四个 POST 端点改 JSON body；数据库持久化 id 错位与字段回填；
SECRET_KEY 改读环境变量；启动无条件 init_db；批量下载/报告走统一恢复路径；
载体库进程级缓存；移除 `/vectors/import/file` 端点并限制批量导入路径；
接线请求追踪中间件；实现两个 501 导出桩；删除零引用的 `task_queue.py` 与
celery/flower。冒烟脚本 `smoke_test.ps1`（20 项）即当时的验证清单。

### 2026-08-31 代码审计（公网 VPS 场景）

| 编号 | 问题 | 修复 |
|---|---|---|
| 1.1 | compose 把 PostgreSQL/Redis 暴露到公网，Redis 无密码 | 端口改绑 127.0.0.1；Redis `requirepass` |
| 1.2 | 伪造 `X-Forwarded-For` 绕过限流 | 仅可信代理对端采信 `X-Real-IP`/XFF 末段；限流 key 上限回收 |
| 1.3 | CORS 硬编码 `*` + 凭证，`CORS_ORIGINS` 未接线 | 接线 `settings.CORS_ORIGINS`；通配时关闭凭证 |
| 2.1 | NCBI 导入与序列分析阻塞事件循环 | 移交线程池（`run_in_threadpool`） |
| 2.2 | MemoryCache / 限流 key / 内存存储只涨不降 | 写入清理过期项 + 条目上限淘汰 |
| 2.3 | 多 worker 与进程内状态冲突 | `BACKEND_WORKERS` 环境变量，默认 1 |
| 2.4 | `DATABASE_URL` 双来源，`.env` 不生效；STORAGE_MODE 默认值文档与代码相反 | 统一引用 `settings.DATABASE_URL`；默认 `database` |
| 2.5 | nginx 未设 `client_max_body_size` | 已设置（现为 `/api` 100m、测序上传端点 520m） |
| 3.1 | 批量持久化失败被静默吞掉 | 改 `logger.warning` |
| 3.2 | `on_event("startup")` 已弃用；`DEBUG` 默认 True | 改 lifespan；`DEBUG` 默认 False |
| 3.3 | 上传载体文件名未过滤 `\` | `_safe_filename` 白名单 |
| 3.4 | 模块导入即连 Redis，晚就绪则永久回退内存 | 延迟初始化 + 每 60s 重试 |
| 4.1（09-04） | 反向互补映射误用 `maketrans("ATGC","TAGC")` | 改 `"TACG"`；交叉杂交排除预期 overlap 配对 |

### 2026-09-07 第二轮审查（09-11 修复）

| 编号 | 问题 | 修复 |
|---|---|---|
| 5.1 | gene_synthesis 设计 100% 失败（`PrimerInfo` 缺 target 坐标） | `PrimerInfo` 补 `target_start/target_end` |
| 5.2 | 邮箱验证令牌可当登录令牌 | `decode_token` 拒绝带 `purpose` 的令牌 |
| 5.3 | 批量设计丢弃一半设计参数 | `DesignRequest(**request.model_dump(...))` 整体转发 |
| 5.4 | 可选认证不查 `is_active`；401 不清 store；批量任务直接解引用内存字典 | 分别修复 |

### 2026-10-07 真实数据修复批次

| 编号 | 问题 | 提交 |
|---|---|---|
| 6.1 | BsaHI 识别序列误写为 GAYG（应为 GRCGYC） | a3e73d3 |
| 6.2 | 批量文件数上限在读取之后才生效 | df7148d |
| 6.3 | 克隆方案占位符残留、去磷参数被忽略 | 7e241ae |
| 6.4 | 酶兼容按理论而非实际突出端判定；ORF 反链坐标错 | df7cac3 |
| 6.5 | 5' ramp 遇 poly 结构打断时死循环 | 0db5df7 |
| 6.6 | Tm 宣称与算法不符；GoldenGate 未知酶报错不清 | 59058c3（Tm 模型已于 2026-10-11 全面换成最近邻法，见下文「2026-10-11 算法审计」） |
| 6.7 | 密码散列未按 bcrypt 72 字节显式截断 | 7af608e |
| 6.8 | 部署链清理（移除 HuggingFace 部署、deploy.sh/Makefile 路径） | 3dabb27 等 |

### 2026-10-08 遗留清账

| 编号 | 问题 | 修复 |
|---|---|---|
| 7.1 | `peak_count_estimate` 被合并 read 的 0 计数污染 | 仅取 >0 计数，全合并 → None |
| 7.2 | 锚定分级只标注不把关 | accepted 且锚 ≥ marginal 时结论加「定位存疑」注记 |
| 7.3 | 无真实峰型回归 | 新增 `tests/test_real_data_regression.py`（skip-if-missing） |

### 2026-10-09 终审报告 P0（22 项）

| 项 | 修复 |
|---|---|
| G-01/G-02 | conftest 导入期注入 DATA_DIR/DATABASE_URL/日志目录，测试不再写开发库 |
| B-01 | `export_design` 补属主校验 |
| D-04 | design_service 不再丢 warnings |
| A-02/A-03 | motif 避让覆盖反向链 |
| C-08/C-09 | CDS 判读整体兜底；tracy 修剪窗过窄守卫 |
| C-05 | CORS 移到最外层 + OPTIONS 不计限流 |
| B-04 | 占位/过短/低熵 SECRET_KEY 启动即拒绝 |
| B-05 | bootstrap 不再提升既有非管理员账号 |
| H-01/H-02 | Dockerfile 只 COPY data 子目录；.dockerignore 重写；nginx -t 先校验 |
| A-01 | 密码子迭代循环收敛检查 |
| A-04 | 4 物种密码子表按 Kazusa 原始数据重建 |
| A-05 | 未知物种改 ValueError |
| A-07 | Gibson/GoldenGate 引物 anchor 坐标回填 |
| A-19 | 双峰锚判据放宽（0.8×主峰） |
| A-20 | read↔ref 映射改用比对块绝对坐标 |
| B-02/B-03 | 匿名测序记录 access_token；整理包绑 owner |
| C-01 | `MAX_REF_BP=200000` 三入口校验 |
| C-02 | 批量请求级总字节上限 + `_BATCHES` LRU |
| C-03/C-06 | 设计序列按类型收紧上限；分析类模型统一上限 |
| C-04 | 限流按（方法 + 路由模板）分类，轮询不吃业务配额 |
| C-07 | `_ANALYSES/_BATCHES` 全路径 RLock |
| D-01/D-02 | 存储往返补 user_id/clone_protocol；功能清单空集不被默认值覆盖 |
| A-09 | 酶切方案带真实切点坐标 + 破坏必需元件告警 |
| H-03/H-04/H-05、B-08 | 裸机安装目录 751；后端只监听 127.0.0.1、/docs 内网限制；卸载需确认 |

### 2026-10-11 算法审计

| 项 | 修复 |
|---|---|
| 算法 #1 | **Tm 模型换成最近邻法**：`core.primer_designer.calculate_tm` 为全库唯一实现（Biopython `Tm_NN`，DNA_NN4，Na⁺ 50 mM / Mg²⁺ 1.5 mM / dNTP 0.6 mM / 引物 50 nM，Owczarzy 盐校正 saltcorr=7），`PrimerDesigner._calculate_tm` 与 `sequence_validator.predict_tm` 均委托于此。6.6 条「Tm 宣称与算法不符」由此彻底解决 |

**用户可见的行为变化（#1）**：同一条 18–25mer 的 Tm 比旧经验式（Wallace /
Marmur-Doty）系统性高约 7°C，且相同长度与 GC 的不同序列不再得到同一个 Tm。
默认筛选窗口仍是 58–62°C——该窗口本就是最近邻时代的惯例，所以是换模型而不是
改窗口；随机模板实测通过筛选的引物反而更多（回退到「放宽条件」的引物从
216/400 降到 120/400）。已下单的旧引物序列不受影响，只是显示的 Tm 变了，
订单前仍建议用供应商工具按自己的缓冲体系复核。极短序列（约 8nt 以下）最近邻
给出负值，统一钳到 0.0；全简并（N）序列同样返回 0.0。
设计耗时从约 2.6 ms/对 升到约 5.6 ms/对（已对候选序列做 Tm 缓存），仍远低于
单次设计的其他开销。

**同批其他用户可见变化（v2.8.0）**：

- 限制酶：回文酶不再正反链重复计数，可判为唯一位点；三套酶表统一到
  Bio.Restriction（REBASE），默认扫描 51 种、下拉 47 种；HindIII/SacI
  不再误报兼容。（2.9.0 之后的版本酶表缓存键带版本，升级无需手动清缓存。）
- 酶切模拟新增可选 `circular`（默认 false），环状时首尾片段合并。
- 合成 oligo 按重叠双链 Tm 均一化（1.2 kb 基因 spread ≤5 °C），代价是
  oligo 数量通常多 2–4 条。
- Golden Gate overhang 新增保真度筛查；常见 MCS 回文 overhang 会给出警告。
- Sanger：N/IUPAC 不再计为替换；>20 kb 参考改用 k-mer 定位加窗口比对
  （200 kb 约 726 MB → 40 MB，结果一致）；共识按逐列 Q 加权；tracy 次级
  basecall 作为混合峰印证（`tracy_corroboration`）。
- GenBank `join()` 特征逐段解析，跨原点 CDS 按拼接序列判读。
- 密码子优化滑窗精修只查改动窗口附近，残留 motif 时不再整体失效。
- 删除三个零引用模块（enhanced/advanced primer、enhanced codon）。

### 2026-10-12 在线序列来源导入（SnapGene 在线库 / Ensembl / Addgene）

背景：项目此前只有「本地文件上传 + NCBI 导入」两条外部序列通道，参考取证报告
（SnapGene 6.0.2 逆向 + 官网/Ensembl/Addgene 实测 + 逐条许可核对）里另外三条通道缺失。

| 项 | 结果 |
|---|---|
| 新增 `core/online_sources.py` | SnapGene 在线库（`sets.php` / `fetch.php?set=` / `fetch.php?set=&plasmid=` / `&zip`）、Ensembl REST（`lookup/id`、`sequence/id` 的 genomic/cds/cdna）、Addgene 匿名元数据；统一「取字节」层：进程级限速、体积上限、响应嗅探、`MapParseError.status` 映射 HTTP、`opener` 注入点供测试打桩 |
| 新增 `app/routes/online_source_routes.py` | 来源清单 + 集合/索引/预览（只读，缓存）+ 三个导入端点（管理员、走 `/api/vectors/import` 的 upload 限流档）；Addgene 只给索引检索与元数据，`addgene_sequence_bytes` 一律 403 + 指引，**不绕登录** |
| 新增 `app/vector_import.py` | 导入落盘形状唯一入口（= `data/vectors/*.yaml`），并把出处/引用要求写进载体描述 |
| 前端 | `VectorsView` 新增「SnapGene 在线库 / Ensembl / Addgene」三个页签与在线预览弹窗；`api/index.ts` 同步契约；许可文案随来源下发 |
| 开关与部署 | `ONLINE_IMPORT_ENABLED`（默认 true，false 则零外呼）、`ONLINE_TIMEOUT`、`ONLINE_MAX_BYTES`；docker-compose 透传 + 两份 `.env.example` 说明 |

**顺带修掉的两个真 bug（都有回归锁）**

1. **`.dna` 上传产出空序列**：`/api/vectors/import/upload` 声明支持 `.dna`，却用正则版
   `GenBankImporter` 当文本解析 → 序列为空、`features` 恒空；GenBank 上传同样丢光注释。
   现统一走 `core/plasmid_map/parsers.parse_file`（Biopython，含 SnapGene 特征与颜色），
   并接受 `.fa/.fasta/.fna`。
2. **导入的载体静默消失**：导入写出的 YAML 里 `features` 只有 `{type,start,end}`，而
   `VectorLibrary._parse_vector_dict` 要求 `name` → 整份文件加载抛 KeyError，被
   `load_from_directory` 的兜底 `except` 吞掉（NCBI 与批量导入路径同病）。
   现 `_parse_vector_dict` 对缺 `name` 回退到类型名、`external_vector_importer.export_to_yaml`
   补齐 `name/strand`，新导入一律经 `app/vector_import.py`。

**同批顺带**：路由改用 `config.settings.X` 调用时解析——`tests/test_config_cors.py` 会
`reload(app.config)`，旧引用会让测试打桩失效，实测把载体写进了真实 `data/vectors/`。

**实跑验证（本机联网，2026-10-12）**：SnapGene 19 个集合；`coronavirus_resources` 索引 4 条；
`SARS_Genome.dna` 103,295 字节（与取证报告一致）→ 解析 29,751 bp / 49 特征；
Ensembl `lookup ENSG00000139618` → BRCA2/GRCh38，`ENST00000288602` cds → 2,421 bp 线性；
Addgene `244694` 元数据可取、`.gbk` 直链 404 → 按预期 403 指引；本机 Addgene 索引 169,016 条可离线搜索。
`ensembl_ping` 在本机网络下超时（lookup/sequence 正常），故只作诊断用、不要接成健康检查。

**图谱页侧（同批追加）**：`/api/map/import/sources|snapgene/sets|snapgene|ensembl` —— 图谱页新增
「在线导入」页签（SnapGene 在线库按集合选序列 / Ensembl 按 ID 取 genomic·cds·cdna），
直接打开成可编辑的 MapDocument（含自动注释与酶切）。集合/索引与载体库侧**共用同一批缓存**
（`app/online_import`），图谱页的 MapDocument 按「输入摘要 + 选项 + 元件库/算法版本」分键，
命中时不重复下载；集合/索引与导入写端点走 `ncbi` 限流档（外呼代理）。`MAP_MAX_LENGTH`
（300 kb）在解析阶段生效：Ensembl `seq_type=genomic` 给染色体 ID 会 413。

实跑：`POST /api/map/import/snapgene`（coronavirus_resources/SARS_Genome）→
`plasmid-map/1 SARS Genome 29,751 bp linear 49 特征 41 个酶切位点`。

**已知环境问题（非代码缺陷）**：本机网络下 `rest.ensembl.org` 偶发超时——
`ensembl ping` 常常失败、`POST /api/map/import/ensembl` 实测出现过 504（映射正确，重试即可），
而同一时刻 `lookup`/`sequence` 又可能成功；因此不要把 `ensembl_ping` 接成健康检查或门控。

---

### 2026-10-12 在线来源收尾（出处 / 写权限 / 另存为载体 / UniProt / Addgene 凭据）

用户拍板的范围：A 组（在线导入收尾）全做、酶表不动、UniProt 接入、Addgene 允许
「用自己账号的登录态抓全长序列」但不做 SnapGene 批量镜像。

| 项 | 结果 |
|---|---|
| 结构化出处 | 导入载体一律写 `data_provenance`（`provenance_block`：source/url/fetched_at/license + set/plasmid/identifier/filename/origin…），`Vector` 增加 `provenance` 字段、`export_yaml` 回写、`VectorInfo.data_provenance` 下发，载体详情页新增「出处 / 许可」块 |
| 载体拓扑保真 | `Vector.topology` + YAML `topology` + `VectorInfo.topology`；`map_documents._vector_topology` 让线性片段的缩略图/详情/图谱不再画成环状（此前导入的线性记录一律当环状） |
| 图谱类型别名 | `vector_library._TYPE_ALIASES`：`rep_origin/mcs/marker/signal_peptide/polyA_signal/protein_bind/rbs` 不再一律掉成 `other`；仍未列出的（insert/primer_bind/misc_rna…）保持回退 other |
| 写入口按管理员显示 | 载体库的上传/批量导入/编辑/删除、NCBI/SnapGene 预览弹窗的「确认导入」、Addgene 导入按钮都对非管理员隐藏；新增 `composables/useIsAdmin.ts`（无 pinia 宿主如单测降级为非管理员），后端 403 仍是权威 |
| 图谱页「另存为载体」 | 新增 `POST /api/vectors/import/from-map`（仅管理员）：图谱页把**当前文档**（含编辑器里改过的注释）的序列/特征直接提交，后端不再外呼（避免"保存的"与"看到的"不是一份）；落库走 `record_from_parts` + `save_record`，出处记 `origin=<打开方式>` |
| UniProt 通道 | `core/online_sources.py` 增加 `uniprot_search/uniprot_entry/uniprot_fasta/nucleotide_candidates`，路由 `GET /api/vectors/import/uniprot/search|{acc}`（只读外呼，限流 `ncbi` 档），前端载体库新增「UniProt」页签：**只反查** Entrez/EMBL/RefSeq/Ensembl 交叉引用并给跳转，蛋白序列不当质粒序列导入 |
| Addgene 用户凭据 | `ADDGENE_SESSION_COOKIE`（可选，用户自备会话）：`_addgene_session_headers` 只对 `addgene.org`/`*.addgene.org` 附带 Cookie（上游元数据给的直链指向别处绝不带）；成功即可 `POST /api/vectors/import/addgene/{id}?fmt=genbank\|dna` 导入；失败（无凭据或凭据过期）依旧 403 + 指引，**不代登录、不绕登录墙**，凭据不落盘/不回显/不进日志 |
| 联网冒烟 | 新增 `scripts/smoke_online_sources.py`：默认什么都不做（`--run` 或 `ONLINE_SMOKE=1` 才联网），逐个来源打印 ok/FAIL/info，只读不写；Addgene 匿名项按 info 处理（失败属预期） |
| 部署与文档 | `deploy/docker/docker-compose.yml` 透传 `ONLINE_TIMEOUT/ONLINE_MAX_BYTES/ADDGENE_SESSION_COOKIE`，两份 `.env.example` 补 `UNIPROT_BASE`、`ADDGENE_SESSION_COOKIE` 说明 |

**实跑验证（本机联网，2026-10-12）**：`scripts/smoke_online_sources.py --run` 全绿——
SnapGene 19 集合 / `coronavirus_resources` 4 条 / `SARS_Genome.dna` 103,295 字节 → 29,751 bp·49 特征；
Ensembl `lookup ENSG00000139618` → BRCA2、`ENST00000288602` cds 2,421 bp；
UniProt `TP53` 检索命中 P04637（p53/Homo sapiens/141 条核酸交叉引用：EMBL X02469、RefSeq NM_000546.6、Ensembl ENST00000269305…）；
Addgene `52961` 匿名元数据可取（genbankUrl/snapgeneUrl/mapPngUrl），未配会话时按预期跳过序列获取。

**踩到的两个坑（已修，勿回退）**

1. **测试里只打 `app.config.settings.VECTORS_DIR` 不够**：`app.design_service` 是
   module 级 `from app.config import settings`，`tests/test_config_cors.py` reload 过
   `app.config` 后它拿的是旧对象 → 路由把载体写进 tmp、`GET /api/vectors/{id}` 却从
   真实 `data/vectors` 加载，表现为「刚导入的载体 404」（单独跑该文件时是绿的，全量才红）。
   同时载体响应缓存 `vector:<id>` 跨用例命中会让断言读到别的用例的载体。
2. **冒烟脚本不要打印 `↳` 之类字符**：Windows 控制台默认 GBK，`print` 直接
   `UnicodeEncodeError` 让冒烟整体判失败；`_report` 现按 GBK 编码兜底。

---

### 2026-10-12 v2.12.0 审查修复：在线来源（`fix/rv12-online`）

审查报告：v2.12.0 代码审查 01（在线序列来源导入）。

| 项 | 结果 |
|---|---|
| H1 Cookie 随重定向泄露 | `_http_get` 改用自建 opener（`_NoRedirectHandler`），手动跟随 ≤3 跳，每跳校验 https + 主机白名单（`_checked_host`，裸主机名）；Cookie 用 `add_unredirected_header`，跨主机即永久丢弃；上游直链非 https/非 addgene 主机直接拒绝（`UnsafeUrlError`）。测试走真实 OpenerDirector |
| H2 SnapGene 在线库 | 见下「已接受风险」：`SNAPGENE_ONLINE_ENABLED` 默认关、登录可用、落库管理员；前端按开关 + 登录态显示 |
| M1 匿名 try_sequence | 仅管理员（匿名 401、普通用户 403）；`session_configured` 只对管理员如实下发 |
| M2 Cookie 多用户 | 文档改为仅单用户自托管；开放注册或 >1 启用账号时启动告警 |
| M3 节流 | 按站点预占时间槽、锁外 sleep；排队超 `ONLINE_THROTTLE_MAX_WAIT`（默认 10 s）→ 429 |
| M4 限流档 | 载体库侧 SnapGene 集合/索引/预览、Ensembl lookup/预览归入 `ncbi` 档 |
| M5 出处 URL | `SaveMapAsVectorRequest.url` 只收 http(s)；落盘与 `_parse_provenance` 读取时丢弃非 http(s) 的 `url`/`*_url`（前端 href 白名单由图谱前端分支负责） |
| L1–L7 | polyA 别名小写；落盘撞车 409 + 同 ID 覆盖标 `replaced`、ID 与文件名同一归一；NCBI/批量导入写 LOCUS 拓扑；Addgene 本地索引按 mtime 缓存；上传按 `MAP_MAX_LENGTH` 限长、回执去掉 `path`；错误不回显上游字节、`*_BASE` 去 userinfo；Addgene robots 描述更正 |

**已接受风险（决策记录，避免下次审查重复争论）——SnapGene 在线库**

- 事实：SnapGene 网站条款 (a) 禁止 "reproduce or store material from this website in any
  public or private electronic retrieval system"；`snapgene.com/robots.txt` 仍有
  `Disallow: /local`（2026-10-12 复核）；`/local/sets.php`、`/local/fetch.php` 来自对
  SnapGene 客户端的逆向，客户端 EULA 禁止 reverse engineer。v2.12.0 把它做成了「存入
  本地载体库」+ 匿名可触发的代理，且默认开启。
- 用户决定（2026-10-12）：**保留功能，但默认关闭、仅登录用户可用**。新增独立开关
  `SNAPGENE_ONLINE_ENABLED`（默认 false，与 `ONLINE_IMPORT_ENABLED` 无关）；关闭时
  载体库侧集合/索引/预览/导入与图谱页集合/索引/打开全部 404（核心层 `_ensure_snapgene_enabled`
  兜底，零外呼）；开启后只读端点需登录（匿名 401），存入载体库仍需管理员；前端在开关
  关闭或未登录时隐藏 SnapGene 页签。
- 风险归属：开启即视为部署方知悉并接受上述条款冲突；仅建议学术/非营利/政府的自用实例
  开启，须引用 `www.snapgene.com/resources`，商业用途须先获 GraphPad 书面许可。中长期
  方案仍是向 GraphPad 申请接口授权或改用 NCBI 对应记录。
- 用户再决定（2026-10-12 23:56，v2.14.1）：**改回默认开启，仍仅登录用户可用**（匿名 401、
  落库管理员不变）；需要关闭的部署设 `SNAPGENE_ONLINE_ENABLED=false`。
- `scripts/smoke_online_sources.py` 默认不再跑 SnapGene（需 `--only snapgene` 且开关为 true）。

**Addgene 会话 Cookie 模式的定位（审查 M2）**：只适合**单用户自托管**（部署者 = 唯一使用者 =
Addgene 账号持有人）。多用户实例里它等同共享一个人的 Addgene 账号，导入的序列也对全站可见；
启动时若配置了 `ADDGENE_SESSION_COOKIE` 且「开放注册」或已有 >1 个启用账号，
`app/online_import.log_addgene_shared_session_warning` 记一条 WARNING（不回显 Cookie）。此前
文档所说「不落盘」不成立（`.env`、容器环境、`docker inspect` 都能看到），已改为「不写入应用
数据/响应/日志」；推荐替代是浏览器下载后走「上传文件」。

---

### 2026-10-18 测试红灯清账（Windows 误报 + 真实数据基线）

来源：交接文档 `docs/HANDOVER.md` §7 列出的 5 项本机红灯（此前长期被当作「环境问题」挂着）。

| 项 | 结果 |
|---|---|
| 2 项 POSIX 权限位断言 | Windows 不表达 rwx（目录恒 `0o777`、`chmod` 只切只读位）→ 新增 `_assert_private()`，只在 `os.name == "posix"` 时逐位校验，Linux 覆盖不减（`test_batch_report_disk_store`、`test_sequencing_upload_sessions`） |
| 1 项被误判为「线程时序」 | 实为用例自己的 spy 用 `p.rsplit("/", 1)[-1]` 取文件名：`DiskBlob.path` 在 Windows 用反斜杠，取到整条路径 → `names[path]` KeyError 抛在 `analyze` 内、被批次管线记成「分析失败」→ 断言处表现为「analyze 从未调用」；改用 `os.path.basename` |
| 2 项真实数据回归 | 按 v2.16.0 可信区口径更新基线：同批数据旧口径 22/31/16 处双峰 → 新口径 9/10/4（差值全在 700bp 之后的尾部噪声）；结论措辞锁到「互检排除 … 判为该 read 测序误差，不计入判定」并显式断言不再出现「互检矛盾」。新断言额外锁「报出的双峰位点必须落在该 read 可信区内」 |
| 附带显示修正 | 混合双峰详情行（修剪后 read 坐标）与结论尾部 `zone_text`（原始 read 坐标）不一致，同一条结论里两处「可信区」看起来互相矛盾；两者不同时现在一并给出原始区间 |

**教训（防回潮）**：Windows 上的红灯先怀疑「测试自己处理了路径/权限位」，而不是产品逻辑；
真实数据回归必须对照另一套口径跑一遍取证，再决定是改断言还是改算法。


### 2026-10-18 SnapGene 在线库「搜得到、导不进」

用户报告：SnapGene 在线库能搜到质粒，点导入失败（图谱页）。

| 项 | 结果 |
|---|---|
| 现象 | `POST /api/map/import/snapgene` 返回 422「序列 ID 无效：pET-28a(+)」；载体库侧的预览/导入同样 422 |
| 根因 | `core/online_sources.validate_plasmid_id` 用字符白名单 `[A-Za-z0-9_.\- ]`，而 SnapGene 索引 `Plasmid@url` 实际带 `( ) + ' &`（`pET-28a(+)`、`pcDNA3.1(+)`、`pBC_KS(-)`、`pCDF-2_Ek_LIC_(linearized)`）。全量扫 19 个集合 2822 行 → 488 个 ID（18.4%）被拒 |
| 为什么搜索正常 | 搜索/集合索引只校验 `set_id`，从不校验 `plasmid_id`；校验只发生在导入/预览 → 症状恰好是「列表里有，点了就报错」 |
| 修法 | 改为「排除法」：只拒 `/ \ ? # %` 与控制字符，长度上限不变（集合 64 / 序列 120）；拼 URL 仍一律 `quote(..., safe="")`，主机仍由 https 白名单钉死，不新增外呼面 |
| 验证 | 上游实测 `fetch.php?set=..&plasmid=pcDNA3.1%28%2B%29` 等 4 个特殊 ID 均 200 + SnapGene 魔法串；本地解析 3400/2961/3956/5428 bp 图谱正常（`(linearized)` 仍判 linear）；真实网络下 `pET-28a(+)` 经完整路由导入成功（5369 bp / 16 特征） |
| 回归 | 校验参数化用例补 5 个真实 ID + 3 个非法串；新增 `test_snapgene_ids_with_parens_and_plus_import`（搜索 → 图谱页导入 → 载体库预览 → 落库 `snapgene_pET-28a`） |

**教训（防回潮）**：ID 校验要拿真实索引全量回归，不要只按示例写白名单；同一 ID 在
「列出来」和「打开」两条路径上的校验口径必须一致，否则永远是「搜得到、点不开」。

### 2026-10-20 四视角代码审查（安全 / 前端状态 / 后端算法 / 前端渲染）

来源：对本仓库做的一轮只读代码审查（四个互不重叠的视角），逐条复核后修复。
报告里的结论先取证再采信——本轮有 2 条 P1 在核对端点真实状态码后被推翻
（`/auth/verify` 永不 401、`/auth/verify-email` 失败是 400、测序越权是 403），
降级为韧性建议；确认成立的才动手。

| 项 | 结果 |
|---|---|
| 测序共识 | 压缩区降级补 `support_reads >= 2` 豁免；N/IUPAC 不再与明确碱基同权（`a5dd7f0`） |
| 密码子 | 宿主类别按解析后的表名/别名判定（`E.coli` 等别名此前落成真核）；`CODON_OPT_ALGO` v2.2→v2.3；表清单缓存键带目录内容指纹（`af01c47`） |
| 引物 | 兜底引物逐项写明不达标项；反义 oligo 的 5'/3' 重叠标注按自身方向；片数恒偶真正成立（`6b01f87`/`b4b8f23`/`5aa546f`） |
| 前端状态 | 文档切换整体复位搜索与隐藏项；峰图失败不写永久缓存、卸载后迟到响应不再写父组件；403/429/5xx 中文兜底（`80ec842`/`a35c225`/`e0e25dc`） |
| 安全 | CSRF 豁免路径 fail-closed（`//`、`.`、`..`、`%2e` 不豁免）；XFF 畸形跳跳过而非整链作废；401 显式白名单 + `X-Access-Token` 不清会话 |
| 会话代际 | 跨标签页同步（BroadcastChannel + localStorage 兜底）：别的标签页登录/登出后本页重新核实，迟到的 401 不再误清 |
| 其它 | 允许以 `*` 结尾的蛋白（`dcdbd73`）；缓存统计改用 `except Exception`（`e632bfe`）；分析页共用清洗后的序列（`8011c36`） |

**教训（防回潮）**：审查报告与代码现实之间要先取证再采信；每条结论带文件:行号，
修复前先补能失败的用例、修复后跑全量。跨标签页的会话状态必须显式同步，
不能假设「同一浏览器 = 同一份 JS 状态」。


### 2026-10-20 设计页只能从载体库选载体（使用中的缺陷）

用户报告：设计页的「目标载体」只有一个下拉框，只能从载体库选——手里的
`.dna`/`.gb`、或者在线来源（SnapGene 在线库 / NCBI / Ensembl / Addgene）的质粒
完全没法参与设计。而载体库是**共享库**，写入口（`/api/vectors/import/*`）
全部要求管理员，普通用户连「临时用一下」都做不到。

| 项 | 结果 |
|---|---|
| 根因 | 设计页 UI 只有载体库下拉框；`DesignRequest` 只认 `vector_id`（库内 ID），没有「自带载体」的通道；即便有，库里也没有它的序列 |
| 为什么不复用 `/api/vectors/import/*` | 那条路把载体**写进共享库**且需管理员：普通用户的设计需求会污染共享库，也不该为此获得库写权限 |
| 修法 | 新增「一次性载体」通道：`/api/design/vector/{upload,online}` 只解析/下载并回执载荷（序列+元件+MCS 判定+告警，不写 YAML、不落盘），前端把它随 `POST /api/design` 的 `vector` 字段内联提交；`app/adhoc_vector.py` 现场构造 `Vector`（与载体库共用 `VectorLibrary.parse_dict` 的归一口径） |
| MCS 口径 | 文件标了 MCS 元件 → 按注释区间整段替换（与载体库一致）；没标 → 取「唯一位点最密集段」的切点作**纯插入点**（`start=point, end=point-1`：`assemble_construct` 替换的是空区间，骨架一个碱基都不删）；都没有 → 骨架中点 + 明确告警，绝不静默 |
| 顺带修正 | ① `resolve_gibson_insert_pos` 无 MCS 时原先固定返回 100 bp（对真实载体是任意位置），改为骨架中点，并支持「唯一位点表」让线性化点可指定；② `CloningSite.overhang` 必须由序列算真实 4 nt 碱基——扫描结果的 `overhang` 是 `"5prime"` 这类类型标记，直接塞进去会让 Golden Gate overhang 变成 `"5PRI"` |
| 权限与限流 | 上传/在线导入挂 `design` 功能开关（不依赖 `vectors`/`map` 开关）；限流 `upload`/`ncbi` 档（精确规则先于 `POST /api/design` 前缀规则）；SnapGene 需登录、Addgene 仅管理员（沿用载体库侧口径） |
| 回归 | 后端 `tests/test_design_vector_sources.py`（22 项：上传不写库、越界元件丢弃、非法碱基 422、纯插入语义、overhang 取真碱基、在线四来源、限流档、请求体上限）；前端 `frontend_DesignVectorPicker.test.ts` / `frontend_DesignView_inline_vector.test.ts`（11 项） |

**教训（防回潮）**：共享库与「用户自带数据」必须是两条通道——共享库要有写权限与
来源管控，「自带」要能匿名、不落盘、不越权；一次性载体的组装语义（MCS 整段替换 vs
纯插入点）必须写进代码与告警，因为两者对骨架的影响差 100+ bp。

### 2026-10-20 设计页两处使用缺陷（氨基酸 * 与表单被清空）

用户在同一天报告的两个使用问题，都是「设计页」层面的：

| 项 | 结果 |
|---|---|
| 现象 | ① 氨基酸序列里的 `*` 无法被识别；② 切到别的页面再回来，整张表单被清空 |
| ① 根因 | 后端其实早就认 `*`（`CODON_TABLE` 有终止密码子，`dcdbd73` 已放开），真正被拒的是**全角＊（U+FF0A）**——中文输入法下 Shift+8 打出来的就是它，连同 `﹡`（U+FE61）、`∗`（U+2217）都会报「无效的氨基酸代码」，用户看到的就是「`*` 不认」；复制来的序列还常带全角字母、全角空格、NBSP、零宽字符 |
| ① 修法 | 新增 `core/seq_input.py`：NFKC 全角→半角、异体星号→`*`、删各类空白与零宽字符（U→T 只对 DNA 做，蛋白里的 U 是硒代半胱氨酸）。归一只放最外层（`DesignRequest`/`BatchDesignRequest` 的 before 校验器 + `process_sequence`），非法字符仍留到校验阶段报「哪个字符、第几 位」——不在归一阶段静默丢弃。前端同时做失焦归一与提交前字符检查，提示精确到位置 |
| ② 根因 | 表单状态全在组件内 `ref` 里，路由切换即销毁 |
| ② 修法 | `utils/designDraft.ts` + 设计页草稿：写入 sessionStorage（400ms 合并写），**卸载时按当前值补写一次**（`watch` 默认下一帧批处理，「输完立刻点别的页面」会丢最后几个字符）；读取按字段白名单与类型校验，旧/坏草稿不会把页面带进非法状态；新增「清空表单」按钮 |
| 为什么用 sessionStorage | 序列与载体属于用户数据：同标签页有效、关标签页即清除，不用 localStorage 以免多人共用机器时留下上一个人的序列（与 /map 页的文档暂存同一策略） |
| 回归 | `tests/test_sequence_input_normalize.py`（26 项：全部异体星号/空白/零宽归一、请求模型归一、端到端设计产出终止密码子、错误信息带位置）；前端 `frontend_DesignView_persist.test.ts`（7 项：恢复/坏草稿/卸载补写/清空、全角＊归一、非法字符拦截、FASTA 分行不误报） |

**教训（防回潮）**：「用户说某个字符不认」先取实际码点——中文输入法打出的标点
常常不是 ASCII，按 `== '＊'` 的单点修补会在下一个异体字符上复发，应该做一次
NFKC + 变体表归一；表单持久化必须覆盖「输完立刻离开」这条路径，只在 change
或防抖计时器里写存储都会丢最后一次输入。

### 2026-10-22 组装图谱没有按克隆方法拼接（残留应切除的片段）

用户反馈（第 4 项）：全基因合成 / PCR 引物设计出的片段与载体组装后，「图谱上没有
准确识别位点、还残留着应该被限制酶除去的部分」。

| 项 | 结果 |
|---|---|
| 根因 | 三种克隆方法共用同一套 `assemble_construct`：**把 MCS 注释区间整段换成插入片段**。于是 ① Gibson 本应只在线性化点插入、一个碱基都不切掉，却被删掉整段 MCS（pET-28a 少了 144 bp）；② 双酶切的真实切点落在 MCS 注释之外时，该被切走的废片段继续留在图谱里；③ Golden Gate 两个 Type IIS 切点之间的片段同样没被切掉；④ 只把「裸基因」插进切点，连接处的位点残留没补回，图谱上少 5–6 bp、位点也复原不了 |
| 修法 | 新增 `core/construct_assembly.py`，把三种方法统一成「用 head + 基因 + tail 替换载体顶链 (left_cut, right_cut] 这一段」：Gibson 纯插入（left = right）；双酶切用 `find_enzyme_sites` 的真实切点，基因两端补 site5[k5:] / site3[:k3]，连接处位点复原；Golden Gate 切走两个切点之间、两端补 4 nt overhang。`design_service.assemble_construct` 增加 `method` 等参数，无法建模（载体上没有对应酶位点）时**回退**旧的 MCS 区间替换并明确告警 |
| 切点挑选 | 按「切点是否落在 MCS 区间内 → 切除长度」排序，**两个方向都要试**。只按 e5→e3 单向找会把 5.3 kb 主链当废片段——pET-28a（MCS 158–301，BamHI 198 / XhoI 158）用中点做锚点会选中 5329 bp 的切除，实测把质粒删成 40 bp |
| 方向一致性 | 左切点属于哪把酶与引物端 5'/3' 不一致时告警「基因会反向插入，请对调两端酶」——双酶切的粘端只在同一位点间互补，指派反了物理上接不上 |
| 图谱元件 | 落在切除区间的元件移除、跨切点的按保留比例截断/移位、纯插入点落在元件内部时元件被撑开（起点不变、终点后移）；插入片段的图谱坐标只算**基因本身**（不含接头），否则 CDS 从 `GATCC` 开始、ORF 整体平移 |
| 端到端验证 | pET-28a + XhoI/BamHI：构建体 = 5369 − 40 + 5 + 基因 + 1 = 5431 bp，`TCGAG…基因…G|GATCC` 两个位点原样复原，被切走的 158–198 不再出现；图谱的酶切位点从构建体序列重算，XhoI/BamHI 都在。Gibson：构建体 = 5369 + 基因，删掉插入片段后与载体逐碱基相同 |
| 回归 | `tests/test_construct_assembly.py`（15 项：位点去重、切点挑选两个方向、切除区间、位点复原、单切点纯插入、无位点回退告警、方向告警、元件增删移、Gibson 不删碱基、端到端设计+图谱） |

**教训（防回潮）**：「组装」不是「把基因塞进 MCS」——每种克隆方法的切除区间和连接
处碱基都不同，必须按真实切点建模；切点挑选不能拿 MCS 中点当锚点（中点可能根本不在
两个切点之间），要按「区间落在 MCS 内 + 最短」排序并显式支持两个方向；元件坐标要
跟着切除区间增删移，否则图谱会画出已经不存在的东西。

### 2026-10-22 插入片段的方向不对（负链插入被画成正链）

用户反馈：「新的问题好像是插入的方向有问题」。这是上一条修复的后续——切除区间对了，
但插入片段的**链方向**没建模。

| 项 | 结果 |
|---|---|
| 根因 | 双酶切的两个连接处，粘端只在**同一位点**之间互补。引物把 enzyme_5 的位点放在基因 5' 端，若载体上 enzyme_3 的切点在前（enzyme_5 在后），基因只能以**反向互补**进构建体。此前只发了一条「会反向插入」的告警，序列仍按正链拼，导致图谱上的 CDS/ORF 整个反过来 |
| 为什么 pET-28a 必然踩到 | 它的整个表达盒（T7 promoter 368-386、RBS 307-312、6xHis/T7-tag）都在**负链**，MCS 的转录方向是 NcoI(296) → BamHI(198) → XhoI(158)。用 BamHI 做 5'、XhoI 做 3'（教科书做法）时，基因必须反向才与启动子同向；画成正链就是「基因箭头朝反」 |
| 修法 | `AssemblyPlan` 增加 `insert_reverse`：`plan_restriction` 在「左切点属于 enzyme_3」时置位，`apply_plan` 放入 `revcomp(基因)`、注释 `strand = "-"`、描述注明「reverse complement on the minus strand」；图谱与 GenBank 导出都按该 strand 渲染/写 `complement()` |
| 另一种选择 | 对调两端酶（5' 用 XhoI、3' 用 BamHI）则基因落在正链——两种都是物理上成立的构建体，工具按用户选的酶如实建模，并在告警里说清如何切换 |
| 验证 | pET-28a + BamHI/XhoI：正链 span == revcomp(基因)、`doc.features` 中 design 元件 strand=-1、按注释链翻译得到目标蛋白；XhoI/BamHI：span == 基因、strand=+1；Gibson 恒为正链（方向由同源臂决定） |
| 回归 | `tests/test_construct_assembly.py` 增加 4 项（反向互换/正链对照/三条链方向端到端），共 19 项 |

**教训（防回潮）**：「插在哪里」和「朝哪个方向」是两件事。粘端互补关系决定方向，
不能用告警代替建模——图谱上的箭头反了，使用者会照着做错实验。判断依据是**左切点
属于哪把酶**，不是 MCS 中点、也不是「看起来更顺」的排布。

### 2026-10-22 切点选到整圈那一边（废片段没切走、基因落到位点之外）

用户反馈（第 5 项复查）：pET-30a(+) 用 NdeI 5' / XhoI 3'，「两个酶切位点中间的
片段被切除，但片段却插入在了 NdeI 一侧」——重新核对后确认是插入片段方向反了，
同时发现切点挑选本身还有一处会选反方向。

| 项 | 结果 |
|---|---|
| 现象 | 同一条设计在部分载体上表现为：废片段一个碱基都没切走、基因落在两个位点之外、方向恒为正链，告警里出现「切点跨越载体原点，已按 MCS 区间替换构建体」 |
| 根因 | 一次性载体的 MCS 是**推测点**（`start=point, end=point-1`）。`_pair_score` 按「切除区间是否包含该点」给 penalty，而同一对切点反着算就是「整圈减废片段」：pET-30a 的 XhoI 158 / NdeI 346，正方向 188 bp（点 158 不在 (158,346] 内 → penalty 2），反方向 5234 bp（点 158 在圈内 → penalty 1）→ 选中反方向 → `apply_plan` 判 `right < left` 抛 ValueError → 回退 MCS 整段替换 |
| 修法一 | `_candidate_pairs` 两趟挑选：先只考虑**不超过半圈**的切除区间（环状载体上要切掉的废片段必然比半圈短），挑不出来才放宽到整圈并新增告警「切除区间 N bp 超过载体一半」 |
| 修法二 | `apply_plan` 支持跨原点区间：`right < left` 时把载体旋转到切除区间不跨原点、走同一套逻辑（构建体与元件坐标一起转到「旧坐标 right+1」这个新起点；旧编号的 1 号碱基本来就在废片段里，无法保留），不再抛错回退 |
| 附带 | `AssemblyPlan.removed_bp` 显式记录切除长度——跨原点时 `right - left` 是负数，不能靠坐标差反推 |
| 验证 | pET-30a(+) 上传载体（5422 bp，XhoI 158 / NdeI 346，推测 MCS 点 = 158）+ NdeI 5'/XhoI 3'：切除 188 bp、构建体 6006 bp、CDS `complement(164..928)`、按注释链翻译得到目标蛋白；跨原点用例（340 bp 载体转 170 bp）切成 40 bp 废片段后位点复原、基因仍夹在两位点之间 |
| 回归 | `tests/test_construct_assembly.py`（+2：MCS 点压在切点上时仍选短区间、跨原点旋转组装）、`tests/test_design_service.py`（+1：一次性载体推测 MCS 点落在切点上时不回退整段替换），全量 1616 passed |

**教训（防回潮）**：环状载体上「两个切点之间」有两段，只有**短的那段**是废片段。
任何「这个点是否落在区间里」的打分都不能奖励整圈方向——那等于把 5 kb 主链当废片
段扔掉。坐标算术（`right - left`）在环状序列上会失效，切除长度要显式记录；跨原点
是正常情形（上传载体的 ORIGIN 是任意的），必须旋转后照样组装，不能回退。

同轮附带修掉一个导出缺陷：`generate_genbank_from_result` 的兜底 CDS 判据是
「有没有一个元件**叫 insert**」，用户给序列起了名（A01）时就补一条**不带
`complement()` 的正链 CDS**——负链插入的构建体导入 SnapGene 会同时看到两条
方向相反的 CDS，看起来就是「方向还是反的」。判据改成「有没有元件的坐标正好覆盖
插入区间」，`tests/test_design_service.py::test_genbank_does_not_add_a_second_plus_strand_insert_cds` 锁住。

### 2026-10-22 「方向还是反的」——两端酶填反了，工具一声不响

| 项 | 结果 |
|---|---|
| 现象 | 用户第 6 次复查：pET-30a 导出的 .gb 里是 `CDS 164..928`（正链），基因 5' 端贴着 XhoI、3' 端贴着 NdeI；而 T7 表达盒要求反过来（5' 端贴 NdeI） |
| 排查 | 用用户自己导出的构建体反推载体（5422 bp，XhoI 158 / NdeI 346），把两种填法都跑一遍：`enzyme_5=NdeI` → 负链 `complement(164..928)`（正确）；`enzyme_5=XhoI` → 正链，与用户的文件**逐字节一致**。即工具行为与两端酶的指派完全一致——问题在输入 |
| 为什么难发现 | 两个输入框只写了「5' 端限制酶 / 3' 端限制酶」，没说是**插入片段的** 5'/3'；用户按「载体上左边那个位点」填了 XhoI。填反之后粘端照样配得上、构建体照样拼得出来、全程零告警，只有把 .gb 拖进 SnapGene 看箭头才发现；结果页也没有「插入方向」这一项 |
| 修法一（后端） | `core.construct_assembly.cassette_direction`：用载体自己的启动子注释判定基因该读哪条链（正链启动子在切除区间上游 → 5' 端贴左切点；负链启动子在区间下游 → 5' 端贴右切点）。与本次装配相反时 `assemble_construct` 追加告警，直接给出「5′ 端填 X、3′ 端填 Y」。判定只在证据唯一时成立（双向启动子 / 无注释 / 切点跨原点 → 不猜也不告警），**不静默改用户填写** |
| 修法二（前端） | 设计页/批量页两个框改成「5′ 端限制酶（基因起始 / ATG 那一端）」与「3′ 端（基因末尾 / 终止密码子那一端）」并加一句说明；结果页新增「插入方向」指标（正链/负链）与置顶的方向告警横幅——原先告警埋在页尾，很容易漏 |
| 验证 | pET-30a 复现：`enzyme_5=NdeI` → strand=-、无方向告警；`enzyme_5=XhoI` → strand=+、告警含「插入方向和载体启动子相反…把两端酶对调（5′ 端填 NdeI、3′ 端填 XhoI）」；无启动子注释的载体不多给告警 |
| 回归 | `tests/test_construct_assembly.py` +6（cassette_direction 六种情形）、`tests/test_design_service.py` +1（填反时告警 / 填对时不告警 / 无注释时沉默），全量 1624 passed / 39 skipped |

**教训（防回潮）**：一个字段名有两种合理解读，就一定会被填反；而「填反了也能拼出构建体」
是最危险的路径——不报错、不告警，只在产物的语义上错。方向不能只听用户填的 5'/3'
（那是**输入**，不是事实），载体自己的启动子/表达盒才是事实，两者冲突必须说出来。
另外，约束信息（「插入方向」）要摆在用户看结果的地方，不能只体现在导出文件里。

### 2026-10-23 双酶切方向不再让用户填（按载体判定 + 实时预览）

告警版修完，用户反馈「只提醒填错的后果、没帮我填对」。根子在于表单问了一个
用户无法可靠回答的问题：基因 5′ 端接哪把酶，是载体表达盒的物理事实，不是偏好。

| 项 | 结果 |
|---|---|
| 改法 | 表单只留两个位点（名字里不再有 5′/3′），方向由 `resolve_restriction_ends` 判定；解析结果同时喂给组装与引物 |
| 判定顺序 | ① 载体启动子注释（紧邻区间、唯一）→ 定；② 没有启动子注释就对骨架跑元件库自动识别（`core.plasmid_map.annotate`，5 kb ≈130–230 ms，按序列摘要缓存）；③ 两侧都有启动子时用 RBS/终止子位置打破平局（启动子 +3、RBS/终止子 +2，差 <2 记平局）；④ 判不出 → 用户按预览图手选 |
| 覆盖方式 | `insert_direction`：auto（默认）/ reverse（与判定相反，反义构建，表单上不折叠的复选框）/ plus、minus（预览判不出时的手动指定） |
| 预览接口 | `POST /api/design/restriction-preview`（default 限流档）：用占位基因跑一遍真实组装再回坐标，所以画出来的就是**成品构建体**——被切走的片段不在图上（真实质粒上也没有），图上只有基因箭头（方向=链）、两个复原的切点、附近启动子（箭头=自身 strand） |
| 为什么预览要跑真实组装 | 手算坐标迟早和 `apply_plan` 的 head/tail 补碱基对不上；用同一条代码路径出数，图与结果天然一致 |
| 验证 | pET-30a NdeI/XhoI：auto → 负链、5′ 接 NdeI；`plus` → 正链且结果里记「按你的选择」；两把酶填反结果逐字节相同；无注释载体自动识别出 T7（source=auto_detected）；双向启动子 → ambiguous + 提示手选；`(1633 passed / 39 skipped)`、vitest 590、vue-tsc 0 |

**教训（防回潮）**：让用户回答「程序能算出来的事实」是设计错误，补一句告警只治症状。
凡是要用户填一个自己无法验证的字段，先问：这个值我能不能从数据推出来？能推就推；
推不出来才让用户选，而且选择必须配一张「选完会得到什么」的图。预览图要画**产物**，
不要画中间态——用户要看的是拿去构建的那个质粒。

### 2026-10-25 第三轮设计功能审计（Gibson 双酶切引物 / 无缝越界 / 起始密码子边界）

来源：对 v2.20–v2.21 新功能（起始密码子去除、Gibson 双酶切线性化、无缝连接、
custom_arms、质粒命名）做的一轮专注逻辑审查，全部疑点先用探针脚本实证再修。

| 项 | 结果 | 提交 |
|---|---|---|
| P1 Gibson 双酶切反向引物同源臂取自被切除的废片段（锚定左切点下游而非右切点下游，pET-28a 默认参数实测 R 臂 = `revcomp(backbone[left:left+20])`，线性化载体上无处退火） | `design_gibson_primers` 改为接收左右两个切点，臂按连接点锚定、环状切片绕回原点；负链装配时片段基因取反向互补（修复前协议产物质粒与图谱所示链向相反） | a4ce238 |
| P2 无缝连接（keep_sites=False）切点外扩越界：`left -= k_left / right += …` 是裸算术，跨原点位点扩出 [1..L] 域，apply_plan 的 Python 切片静默产出错误构建体（实测分别多 5 bp 与 210 bp） | 环状下扩完归一回定义域、线性越界显式回退 MCS；`apply_plan` 加越域防护（负数/超长切点直接 ValueError 走既有回退）；单切点纯插入分支同样遵守 keep_sites=False | 1f00b83 |
| P3 custom_arms 起始密码子去除缺融合克隆检查（同场景与 Gibson 单点行为不一致：单点只告警、custom_arms 静默删 ATG） | 正链装配先做 `gibson_junction_fusion` 判定，融合场景与单点同口径（告警读码框/内部 Met，不动序列），告警文案抽 `_fusion_frame_warnings` 共用 | d2413d2 |
| P3 同酶双填回退单位点：文案「未提供完整位点」误导（用户填了，只是两把相同），且回退到 MCS 起点而非该酶自己的切点；引物分支还自行重算位置、与被覆盖的组装位置脱节 | 文案写明「两把酶相同」；线性化点取该酶 MCS 窗口内切点；`design_primers_for_method` 接收组装用的 `gibson_insert_pos` | d2413d2 |
| P3 Gibson 单点跨原点连接点 ATG（pos<3）漏检 | 连接点前 3bp 按环状绕回窗口取（`_circular_backbone_window`），线性载体维持无 3bp 可看即不判定 | d2413d2 |
| CDS 扩展的「head/tail 为空 = 无缝」启发式会被平末端酶误伤 | `AssemblyPlan` 新增 `seamless` 标志，判断改用标志位 | 1f00b83 |

**验证**：新增 `tests/test_seamless_boundary.py`（5 项，含两个越界探针场景的构建体
内容级断言）、`tests/test_gibson_double_primers.py`（5 项，两臂锚定/取向一致/无缝/
跨原点臂）、`tests/test_start_codon_edge_cases.py`（5 项）；后端全量 1703 passed /
43 skipped，前端 vue-tsc 0 错误、vitest 613 passed。

**教训（防回潮）**：把「单位点模型」的函数复用到「双切点模型」时，凡是只接收一个
位置的参数都要重审——左右两个连接点一旦分开，所有「取该点邻域」的切片都会 silently
指向错误的一侧；而这类错误用「断言非空/断言前缀」的测试抓不住，必须断言**内容等于
按几何推导的期望值**。环状序列上的所有坐标算术（± 偏移）都要先问一句：结果还在
切点定义域里吗？Python 切片对越界值不报错，这正是静默出错的最佳温床。





### 2026-10-29 第二轮代码审计与终审（安全 + 健壮性批次）

来源：对后端路由/基础设施与前端的一轮全面复审（安全视角为主），全部项均先复核
代码路径确认可触发再修。提交列统一为本批次（2026-10-29，分支
`feature/snapgene-primer-view`，见当日 git log）。

| 项 | 结果 | 提交 |
|---|---|---|
| 客户端可控 `X-Request-ID` 原样进访问日志并回显响应头：可注入日志行；非 latin-1 字符使写响应头抛 `UnicodeEncodeError` → 500 | 白名单消毒（`[A-Za-z0-9._-]`，截断 64）后非空才采用，否则生成 UUID | 本批次 |
| 外部载体库导出文件名仅替换 `/`：LOCUS 名来自外部 GenBank，Windows 上 `..\` 仍可越出目标目录 | 收敛到 `re.sub(r"[^A-Za-z0-9._-]+", "_")` + 去首尾点/空 + 兜底名 | 本批次 |
| console 邮件渠道把含验证码的正文写进滚动日志（5×10MB 长期留存）——能读日志即可接管新注册账号 | 日志只记收件人/主题，正文（含验证码）走 stdout 即看即弃 | 本批次 |
| 载体序列下载 `Content-Disposition` 手工拼接 vector_id（头注入 + 非 ASCII 乱码） | 统一走 `app/filename.content_disposition`（防回潮测试已锁定单实现） | 本批次 |
| NCBI 导入/搜索 `limit` 无上界：可传 10⁹ 让外部请求与 YAML 序列化失控 | `Query(ge=1, le=100)` | 本批次 |
| 载体上传临时文件：`tmp_path` 只在正常写完才赋值，写入中途异常时 `finally` 的 `os.unlink` 抛 `NameError` 且残留临时文件 | 进入 `with` 即记录路径 | 本批次 |
| BoundedMirror 竞态：`_load`/`_load_batch` 用 `in` + `[]` 两步，条目可在两步间被容量/TTL 淘汰 → 落到存储层或误判缺失 | 改 `dict.get()` 一次持锁（design_routes、batch_routes） | 本批次 |
| 后台设计任务属主丢失：镜像淘汰后重建的 result 不带 `user_id` → 落成「无属主公开」 | 创建端点显式把 `user_id` 传入 `run_design_task`（单任务与批量同口径） | 本批次 |
| `REDIS_URL` 只读进程环境变量：pydantic-settings 从 `.env` 读到的值不导出 `os.environ`，裸机部署在 `.env` 单独配的 Redis 被静默忽略 | 环境变量 → `settings.REDIS_URL` → 本地默认 三级回退（与 KNOWN_ISSUES 2.4 的 DATABASE_URL 同型） | 本批次 |
| 载体/密码子表目录缺失（配置错误/未初始化）时 `os.listdir` 直接 500 | 目录读取容错：返回空清单/404 | 本批次 |
| 测序记录/峰图/列表读路径异常静默吞掉 → 用户见 404，无线索排查 | 读失败 `logger.warning(..., exc_info=True)` 留痕（终审 D-01 同型） | 本批次 |
| `export_design` / 设计测序分析的 `_load` 在事件循环里同步走 SQLite/PG | 移交 `run_in_threadpool`（2.1 口径延伸） | 本批次 |
| 前端：环形图空序列（L=0）点击取模得 NaN 进入 caret；Addgene 搜索/元数据迟到旧响应覆盖新结果；批量进度页重复 `startPolling` 叠加 interval；localStorage 不可用（隐私模式）读模式键即白屏 | NaN 加 `L>0` 守卫；Addgene 加请求代次（同 SnapGene `sgIndexGen` 口径）；`startPolling` 先 `stopPolling()`；localStorage 读写收敛到 `utils/batchHistory.storageGet/storageSet` | 本批次 |
| 死代码堆积：Pinia store `design`/`vectors`、`exportAllFormats`、rate-limit API、Ensembl lookup、图谱 `xToPos`/`PRIMER_FOCUS`、config 死键 `UPLOAD_DIR`/`OUTPUT_DIR` 等 | 全量删除，净 −180 行；引用零残留（grep 复核） | 本批次 |
| 部署配置：`.gitignore` 缺 SQLite WAL/SHM 与 `data/backups/`；README 端口绑定与 `FRONTEND_BIND` 默认值漂移；deploy.sh mkdir 不存在的 ssl 目录 | 忽略规则补齐；文档对齐；mkdir 修正。**同批的 compose 健康检查 curl→wget 是误修**（「nginx:alpine 无 curl」前提错误，真机 wget 因 ::1 解析 + 301 反而 unhealthy），v2.34.1 已回滚 curl | 本批次 |

**验证**：后端全量 1823 passed / 43 skipped；前端 vitest 661 passed、`vue-tsc` 0 error、
build 通过、`npm audit --omit=dev` 0 漏洞；尺寸预算门禁与文档同步门禁通过。

**教训（防回潮）**：①一切「客户端可控字符串」进日志/响应头/文件路径前都要过白名单——
本批 4 处同型问题（X-Request-ID、LOCUS 文件名、Content-Disposition、NCBI limit）都是
「能跑通正常输入」的代码，恶意/极端输入才显形；②内存镜像 + 持久层的双层读取，
`in` + `[]` 两步访问在容量淘汰下不是原子操作，一律 `get()`；③后台任务重跑时不能依赖
「镜像里还留着属主」——显式传参；④读路径的 `except: return None` 会把存储故障伪装成
404，至少要留 warning。

---

### 2026-11-07 Sanger 判读链路全量修复（goal_sanger_full_fix_v2，T0-T25）

依据：审计 A 27 条 + 审计 B 21 条（逐条复核见
[VERIFY_2026-11-07](audit/VERIFY_2026-11-07.md)）；三阶段闸门与提交清单见
[PROGRESS](audit/PROGRESS.md)（P0 fb1c05a / P1 84a98bf / P2 dd57e5b）；
指标与拟合报告见 [SANGER_CALIBRATION](SANGER_CALIBRATION.md)；用户可见变化见
CHANGELOG 2.37.0-alpha.2。场景库 36 项全绿（0 xfail / 0 skip）。

| 任务 | 一句话 | 提交 |
|---|---|---|
| T0 | 审计复核表 + 高斯峰合成器 + 36 场景 xfail 红测 | 0194703/e5e7d3c/609645a |
| T1 | 证据三态（rejected/confirmed/unresolved）与 ✓ 资格门；共识不回填 | b6e47ba |
| T2 | 结构化 verdict 统一网页/API/Excel/分拣四出口 | 84e54c2 |
| T3 | measured/verified 双覆盖口径 | c5364d8 |
| T4 | 解析失败 read 进结论（failed_reads） | e536bfd |
| T5 | ROI 覆盖分级、关键元件与接合区判读 | 9879026 |
| T6 | 端部软剪切高质量段进判定（连接/结构异常） | 04d36eb |
| T7 | 单点双峰次等位 MixedVariant（AF 丰度） | aa60717 |
| T8 | 混合互检与变异互检同一标准 | 2edf6cf |
| T9 | ReadRefMap 统一坐标映射（软剪切/环状/反向一处实现） | 99bd50e |
| T10 | tracy decompose 官方产物解析与等位判读 | b3a5709 |
| T11 | 双峰自适应背景模型 + 证据形态学分级（F1/F2 不再误判混合） | 991ef59 |
| T12 | 可信区信号驱动逐窗判定（700 硬顶废除；S1 ✗） | 08d6a7c |
| T13 | 局部噪声本底与 SNR 确定化 | d8d4513 |
| T14 | 多 read 证据聚合与代表 read 择强（顺序无关） | aae3414 |
| T15 | 校准 P(真实) 四档行动 + 峰图三色（v5） | 7ad0a7a |
| T16 | ORF 校正护栏（±3bp）与宿主起始密码子 | 6c3bc03 |
| T17 | 引物库与方向/距离校验 | 095aaae |
| T18 | 会话预检与 finalize 口径一致 | 03e6dea |
| T19 | split-read 端部剪切段二次定位（先测量：错位率 0.0） | 3b4cad8 |
| T20 | 通用伪迹检测——压缩/dye blob/短滑移 | 6f4c54b |
| T21 | 重叠区分歧 IUPAC 共识 + 双链覆盖占比 | e0d844d |
| T22 | 证据包（逐位点四通道 SVG）与多 read 同屏 | 9a59126 |
| T23 | 基准集 35+3 真值库与 CI 指标断言；T11/T15 真拟合（保持现行系数有据） | f51dd3d |
| T24 | 解析层：PLOC 峰心原值（v6）/PLOC<PBAS 告警/峰型估 Q/通道采样/次峰分歧 | 6dd42b4 |
| T25 | MNV 联合注释/拓扑必填（v7）/端插加固/酶位待定提示 | 9d0d948 |

### 真实数据基线（MX 批次，work/ 快照链）

MX 真实批次（仓库外 `..\plasmid-designer V1.01\sequencing results`）三条 read
无设计参考 → 位点级真值不可用，基线锁「混合检测 + 互检 + CDS 判定」形态；
口径演变逐条解释记录在 `tests/test_real_data_regression.py` 注释与各提交说明，
快照链 work/after_T*.json（gitignored，`work/mx_probe_t5.py` 复现）：

| 快照 | 口径变化 | 混合计数（seqF/pET-Up/T7-Term） |
|---|---|---|
| v2.16.0 前 | 只扣首尾 20bp | 22 / 31 / 16 |
| v2.16.0 | 700 硬顶 | 4 / 9 / 10 |
| after_T12 | 可信区信号驱动（zone 975/965/940） | 9 / 18 / 19 |
| after_T24 | PLOC 峰心对称窗：滞后主峰的 blob 肩峰占比下降（0.62→0.45 等），贴 0.30 地板条目不再检出；待核 6873 掉档 | 8 / 16 / 17 |
| after_T25 | 拓扑读参考（环状）：跨原点缺口两段并一段；read 不跨原点与线性等价 | 8 / 16 / 17（不变） |

核心判定零漂移：2 处确证差异（5076 插入移码 + 5269 C>T 同义）、6653/6666
互检排除、CDS「不一致」结论、覆盖 27.3% 全程不变。

---

### 2026-12-03 质粒设计全链路审计与修复（goal_plasmid_design_fix_v1，PD1–PD22）

依据：质粒设计子系统全链路审计（P0×10、P1×11、P2×8、P3×4），规格与分波闸门见
[goal_plasmid_design_fix_v1](audit/goal_plasmid_design_fix_v1.md)，后端真值回归锁见
`tests/test_plasmid_design_audit_fixes.py`（23 项全绿），前端交互回归锁见
`src/frontend/tests/plasmid_design_audit_fixes.test.ts`（全绿）。

| 批次 | 修复要点 |
|---|---|
| G1 组装与引物几何 | Golden Gate 自动提取内向 `(-,+)` 双位点真实 4 nt 粘端并消除右端 +4 bp 重复，单切点回退 MCS、外向位点告警重切；Gibson `single_site` 真正消费 `gibson_site` 真实 `cut_fwd`；Gibson 双酶切 PCR 引物退火区纯化为 100% 基因模板匹配（位点残留移入 `overhang`）；`NcoI`（`CCATGG`）`MA...` 保框裁 `ATGG` / 非 `G` 显式报 +1 移码；多切点回退前禁止提前删基因 `ATG`；`cut_pair` 在限制性与 Gibson 双酶切及预览全链路同源；环状 `custom_arms` 跨原点防删主链；引物/排除酶全面接入 REBASE 商业酶，线性扫描禁越界回绕，拦截超短模板 |
| G2 接头/拓扑/导出/交接 | 固定接头收紧为纯 `ACGT` 且在 ORF 三联体校验后拼接（5 bp Kozak 正常通过、信号肽接头保 `ATG`、非编码接头不外扩 CDS）；`DesignResult` 持久化真实 `topology` 与 `insert_source`；`create_export_data_from_design` 输出完整构建体，`SnapGeneExporter` 重写为标准 TLV 二进制并通过 `parse_file` 往返；订购单 TSV 递增行号并区分 PCR `Forward/Reverse` 与合成 `Sense/Antisense`，`PrimerInfo.length == len(full_sequence)`；全基因合成克隆方案改为 PCA 重叠延伸步骤；Sanger 交接透传 `topology`/`plasmid_name`/`cloning_enzymes` 与环状跨原点接合区 |
| G3 优化器/批量/门禁/载体库 | 氨基酸密码子优化自动避让本次限制性/Golden Gate 克隆酶，修复多处同位点局部消去，终止符 `*` 不入 ramp 与 CAI，物种词边界匹配防误撞 CHO；复杂批量解析对齐 `gibson_linearization`/`insert_direction`/`target_species` 并开启 `RowParams(extra="forbid")`；流式请求体守卫覆盖 `/api/design` 与 `/api/design/batch`，`/parse-spreadsheet` 精确归入 `upload` 档；修正内置载体库 YAML `NotI`/`NdeI` 粘端、`pET` 负链 `RBS`、虚假标签与 `pET-28a` 缺失位点 |
| G4 Vue3 前端同步 | `EnzymeAutocomplete` 单选失焦精确匹配自动提交、残缺输入回退旧值；`DesignView` 自动剥离 FASTA 头并回填名称、预览代次防旧请求覆盖、手动方向下拉选择后常驻可切回自动、Gibson 双酶切透传 `cut_pair`/`allow_backbone_cuts`/`insert_direction`；`BatchDesignView` 补齐 Gibson 双酶切位点输入、清空示例旧改名覆盖、拦截未上传内联载体；`ResultView` 正确识别 `insert_source='gene_synthesis'` 寡核苷酸表头与负链方向警告 |

