# 交接文档

> **谁该读**：接手本项目的工程师、下一次 AI 会话、以及过一段时间回来的自己。
> **更新**：2026-12-15（分支 `feat/matchmap-focus` `Unreleased`，基于 `v2.37.0-alpha.12`：**Sanger 测序分析四层统一引擎重构（`SANGER_ALGO_VERSION="v20"`）**——以统一逐碱基物理信号模型（`core/sanger/trace_profile.py`：同位共峰判据剔除邻峰拖尾、连续校准 `Q_eff` 消除 700bp 经验硬切）+ Read 级 2-state Viterbi HMM 状态分段（`core/sanger/read_segments.py`：统一 `ReadCall` 与 `mixed_profile` 单一真相源，禁止套峰段向 `mixed_uncorroborated` 泄露）+ 多 read 贝叶斯对数似然联合位点裁决（`core/sanger/joint_caller.py`：平滑连续跨 read 反证取代 30 列悬崖与 20 层串行 `if` 补丁）+ 精简裁决器与长同聚物物理分辨率容差（`polycall.py` / `verdict.py`：参考 ORF 偏移、已被其余引物完整覆盖的少数坏 read 或单引物套峰不再一票否决确定性结论），显著提升确定性结论率并压降假未决阻断；此前 2026-12-10 完成密码子优化高表达双模式、tRNA 局部速度协调 `CODON_OPT_ALGO="v2.7"` 与 5′ MFE 折叠评估，`alpha.12` 前后端五大超长模块拆分、CoCoPUTs CPB/CPS、Golden Gate 合成末端酶切盒与目的基因边界修复）。
> 上一次：2026-11-24 / 2026-11-21（**真实测序数据彻底出库与守卫整改**：含脱敏件一律不入库，
> filter-repo 清历史 + force push，旧线归档清除，审核修复 stash 重挂新线，
> 见 §1 第二段与 §8）。
> 上一次：2026-11-18（**Sanger 分析分阶段重构收口**：一期 S0–S7 结构拆分 +
> 二期口径调整 + 统一酶库，结果口径版本仍 `v17`，见 §1 第二段与 §3 末段）。
> 再往前：2026-11-10（`v2.37.0-alpha.4`：**Sanger scope v3 W0–W16 收口**——
> 三态范围模型/范围重算端点与记忆/三出口统一/Excel 新六列/范围条与三层
> 色带/复核队列与一键确认/p_real 三档/真实 AB1 子集基准，变更明细见
> CHANGELOG 2.37.0-alpha.4；上一版 2026-11-08 `v2.37.0-alpha.3` 复审修复）
> 
> 假 ✓ 三处——整质粒部分覆盖/verified 口径/低 AF 混合静默，加首端硬区
> 连接段上报、p_real 展示改评分、结论分组结构化、基准集独立正例与诚实
> 声明、五条防回潮约束登记），变更明细见 CHANGELOG 2.37.0-alpha.3；
> alpha.2 全量修复史见同文件与 docs/audit/PROGRESS.md）。
>
> 本文只回答「现在在哪、怎么接、下一步做什么」。功能清单、API、环境变量看
> [README.md](../README.md)；工作规范与代码地图看 [AGENTS.md](../AGENTS.md)；
> 约束、挂账与历次审计索引看 [KNOWN_ISSUES.md](KNOWN_ISSUES.md)；
> 逐版本变化看 [CHANGELOG.md](../CHANGELOG.md)；图谱契约看 [MAP.md](MAP.md)。
> 下面凡与这些文档冲突处，以代码与实测为准，并顺手修正对应文档。

## 1. 一句话现状

**2026-12-15 现状（分支 `feat/matchmap-focus`，最新标签 `v2.37.0-alpha.12` + `Unreleased` Sanger 测序四层统一引擎重构 `SANGER_ALGO_VERSION="v20"` + 密码子优化高表达双模式/tRNA 协调/MFE 评估）**：① 质粒设计子系统全链路修复（[goal_plasmid_design_fix_v1.md](audit/goal_plasmid_design_fix_v1.md)，`PD1–PD22` 真值回归集，`alpha.5`）及 2026-11-18 审核修复入库（`alpha.6`）；② 收敛全部 10 项 Sanger `xfail` 至 **0 xfailed**，并拆分 `BatchDesignView.vue` 为 4 个子组件（`alpha.7`）；③ 生产容器实测对齐 `tracy v0.9.1` 1-based `basecallPos` 与 `decompose` 结构，销账 `KNOWN_ISSUES` #2/#5/#17/#20（`alpha.8`）；④ 将目的基因（CDS）范围模式推广至批量测序页并支持历史设计缺图谱自动补全（`alpha.9`）；⑤ 新增服务端批量设计历史与级联删除、剥离测序 `persist_record` 重型并发槽、前端 `tests/` 全目录纳入 `vue-tsc`（销账 `#18/#19`，`alpha.10`）；⑥ 销账全部无湿实验样本阻塞的代码挂账（`KNOWN_ISSUES` #3/#4/#10/#16/#21，`SANGER_ALGO_VERSION="v19"`），落地合成 oligo 3′ 交叉杂交主动规避与 CoCoPUTs 单密码子频率表校准，扩展复杂批量 7 类进阶参数列（`alpha.11`）；⑦ 按职责无损拆分前后端五大超长核心文件（`KNOWN_ISSUES` #7），接入同源 FDA CoCoPUTs `Refseq_Bicod` 四物种 61×61 密码子对偏好评分 CPS/CPB（`ALGORITHM_ROADMAP` #4），补齐 Golden Gate 全基因合成 oligo 一步法末端酶切盒并修复目的基因边界（`alpha.12`，线上 VPS 当前运行版本）；⑧ 落地全基因组/高表达参考集双模式、宿主 `tRNAscan-SE` 反密码子拷贝数 `tAI` 与局部翻译速度协调以及可选 `ViennaRNA` / Turner 2004 5′ TIR MFE 折叠评估（`CODON_OPT_ALGO` `v2.6→v2.7`）；⑨ 本轮对 `core/sanger/` 实施四层架构级重构（`SANGER_ALGO_VERSION` `v19→v20`）：新增 `trace_profile.py`（逐碱基统一信号与同位共峰/连续 `Q_eff`）、`read_segments.py`（2-state Viterbi HMM 单一真相源分段）与 `joint_caller.py`（多 read 贝叶斯对数似然联合位点裁决），并引入超长同聚物（`≥30bp`）物理分辨率容差与 `verdict.py` 去无关一票否决。
本机 Windows 实测（纯公开/合成测试集）：后端 **2398 passed / 49 skipped / 0 failed / 0 xfailed**，前端 Vitest **744 passed**（98 文件），
`vue-tsc --noEmit` **0 error**（覆盖 `src/` 与 `tests/`），文档同步与真实数据守卫全绿。

**2026-11-24 现状（真实数据守卫审核整改）**：纠正此前“严格防泄漏”的
过强承诺。审核发现 pre-commit 读工作区而非索引、pre-push/CI 只读 tip、
公开目录整体豁免等问题，已整改：pre-commit 经 `git write-tree` 检查索引
快照；pre-push 对全部待推新提交做完整路径/格式/内容检查（取消 100 提交
截断）；GitHub guard 对 push before..after 和 PR base..head 逐提交检查。
公开基准白名单收窄到三个精确文件 + SHA256，公共载体目录只豁免已知坐标。
守卫支持 worktree/临时克隆，从当前 Git 仓库动态取根目录；解释器由
`setup_hooks.py` 固定到本克隆 `realdata.python`，异常均 fail-closed。
黑盒回归 `tests/test_real_data_absence.py` 覆盖索引错配、中间提交、
>100 提交、公开件替换、工具缺失。**边界不变**：GitHub Actions 是推送后
检查，不回滚、不阻止数据先落远端；真正合并准入需另配分支保护/ruleset。
本机钩子可被本地配置绕过，只作防误操作，非抗恶意行为的安全边界。

**2026-11-22 历史（已被上方 2026-11-24 整改更新）**：首次引入四层检查、
扩展名白名单、ABIF 文件头嗅探与文档登记；当时的“内容只查 tip”与目录级
白名单已被审核否定，不再作为现行设计。远端 81 个 tag 挂在**独立的旧
main 重写谱系**（云端重构时 main 压扁，与 feat 分支线是两条线），该谱系
同样经两轮 filter-repo 处理——两个真实断言测试文件与真实数据文件在全部
远端可达谱系 0 命中，只有 sanger_bench 公开三件。

**2026-11-21 现状（真实测序数据彻底出库 + 工作区整理 + 衍生测试信息出库）**：政策变更——
**真实测序数据一律不入库（含脱敏件），其衍生测试信息（真实样本代号、真实位点
坐标、真实基线）同样不入库不入推送**，W16「入库脱敏子集供 CI 回归」决策
废止：`tests/data/real_ab1/` 6 文件已用 git filter-repo 从 `feat/matchmap-focus`
全部历史移除并 force push（临时克隆操作，72 个提交改写、指向含数据谱系的
tag 同步重写），`.gitignore` 防回潮。同日第二轮（政策延伸「防推送」）：真实
数据专用测试整体移出仓库与数据同放本机 gitignored 目录（pytest 自动收集，
仓库内只留合成场景）；sanger 模块注释、测试、audit 报告与各文档里的真实
标识/坐标/基线全部泛化为「本机基准」级表述；新增守卫
`scripts/check_real_data_absence.py`（路径 + 内容词边界匹配）接入 CI 第一步
阻断（约束第 23 条）。本地同步
处置：旧线 3 分支 bundle 归档到仓库外后删除 + reflog/gc（**12 个数据 blob
SHA——6 个未脱敏原件 + 6 个脱敏件——已实测全部不在本地对象库**）；2026-11-18
审核修复 stash 重挂到新线 `stash@{0}`（适配云端命名，patch 另存仓库
外 `_audit_fixes_20261118.patch`，全量测试绿）；仓库内 5 处
`plasmid-designer V1.01` 硬编码修正为 `plasmid-designer V`（目录改名断链，
含本机回归的清单一致性守卫）。**待办**：MX 批次交付清单
（测序.xlsx 仍是旧码）与重脱敏后文件名（新码）待同步，同步前
本机 5 项真实回归 skip（KNOWN_ISSUES 新条目）。VPS 仍跑旧线 `1e4efb6`，
下次部署**必须重新 clone**（旧哈希已不存在于远端）。

**2026-11-18 现状（Sanger 分析重构）**：`core/sanger/` 已按「S0 参考画像/范围 →
S1 read → S2 合并 → S3 证据 → S4 ReadCall/SiteCall/PolyCall → 影响分级 →
S6 judge 唯一判定 → S7 呈现层」拆成分阶段流水线（架构图与各阶段职责见
[SANGER_ALGORITHM_REPORT.md](SANGER_ALGORITHM_REPORT.md) 第 1 节）。一期只改结构、
行为等价；二期改了一批口径并默认打开：read 级套峰判定、poly 缺失数取 min、
poly 大量缺失报警、低 AF 双峰只看范围内、零散双峰措辞、元件补全与影响分级
（三层报告）、设计酶、位点三态统一、Excel 新增「套峰 read 数」「零散双峰数」两列、
设计酶与图谱统一酶库（逐项见该报告第 2.7 节）。结果口径版本 `SANGER_ALGO_VERSION`
仍是 `v17`。2026-11-18 实测：全量 pytest 2342 通过、13 跳过、10 xfail
（xfail 都是已知口径差，见 KNOWN_ISSUES「未解决」第 14 条）。同日收尾修掉「未解决」
第 8、9、11、12 条（失败样品头行「已测」后为空、⚠ 混合汇总行被 6 行预算折叠、
酶数据合到 `core/enzyme_sites` 一处、`infer_scope` 并入 `resolve_scope`），见
KNOWN_ISSUES 修复历史「Sanger 重构收尾」；仍未解决的是第 10、13、14 条。
下面各段是 2026-11-10 之前的状态，
仍然有效的部分照旧参考。

单用户 / 小团队**自托管**的质粒构建设计与 Sanger 测序验证平台，当前分支
`experiment/preview-visual-tuning` 上 **v2.37.0-alpha.4**（2026-11-10 scope v3 收口；
alpha.2 = 2026-11-07 全量修复收口）：
**Sanger 判读链路全量修复收口**（goal_sanger_full_fix_v2 T0-T25）——证据三态
（rejected/confirmed/unresolved）+ 结构化 verdict 统一四出口、verified 覆盖
口径、可信区信号驱动、校准 P(真实) 四档行动、证据包、引物校验、混合判定
重构（染料肩峰不再误升「疑似混合」）、解析层口径修正（PLOC 峰心原值/峰型
估 Q）与基准集 CI 断言（33/33 对角、FPR=0）；「待定」结论明显增多是预期
（诚实呈现证据不足）。上一版 v2.37.0-alpha.1（2026-11-05：目的基因模式 +
结论覆盖资格门）；**main 仍停在 v2.35.0**，alpha 验收后合回 main 发正式版。
2026-11-08（alpha.3 时点）实测：后端 1975 passed / 46 skipped / 0 failed / 0 xfailed
（约 152 s；46 skipped = 42 deploy 需 bash/sh + 1 snapgene-reader 分支不可
触发 + 3 契约测试对不经 analyze 场景的显式登记），
前端 693 passed，`vue-tsc --noEmit` **0 error**，build/尺寸预算/文档同步
门禁全绿。**当前基线见下方 v3.1 段落。**
线上为 Docker Compose 部署（VPS，ssh 别名 `vps-direct`（直连 23.95.78.18；旧别名 myvps 已不存在；ControlMaster 残留时加 `-o ControlMaster=no -o ControlPath=none`），
`/opt/plasmid-designer`），发版即 `git fetch --tags && git reset --hard <tag>` + 重建
backend/frontend 容器（流程见 §2「线上部署」行）。

`feature/snapgene-primer-view` 已快进合入 `main` 并随 v2.34.0 发版部署（序列视图引物
按 SnapGene 截图复刻、`full_sequence`、`MAP_ALGO_VERSION=8`、审计修复批次全量上线）。
v2.35.0（2026-10-31）= 限制性克隆预览三图分工（v2.34.1 后 main 累积的一批前端）
+ 第三轮全量审计修复（17 项，含 REDIS_ENABLED 缺省语义变化，见 CHANGELOG 升级注意）。

**批量页体量已收敛（2026-12-03）**：`src/frontend/src/views/BatchDesignView.vue` 已从 1341 行拆分为载体池、序列输入与预览表、公共参数、任务进度四个独立子组件（`components/batch/`），主视图降至 **617 行**。

goal v3（scope 报告）**W0–W16 全部收口**（2026-11-10）：范围三态模型
（declared/measured，范围外「未评估」）、范围重算端点与范围记忆表
（`sequencing_scope_memory`，alembic a1b2c3d4e5f6）、三出口统一（网页头行/
Excel/前端卡片全部由 verdict.status 导出）、Excel 回填新六列（验证范围/
范围来源/范围内验证覆盖/缺口原因/范围外差异/补测建议）、范围预设条与
MatchMap 三层色带（W13 前端）、复核队列三类收口与一键确认留痕（W14，
headline「人工确认 N 处」）、p_real 三档展示（W15）、KNOWN_ISSUES 防回潮
约束 15 条（W15）、真实 AB1 子集入仓（W16，`tests/data/real_ab1/`，3 处
真实确证变异敏感度锁定；该决策 2026-11-21 废止，见 §1 首段）。场景库 72 场景全绿（xfail 清零）；Windows
全量 2070 passed / 0 failed / 46 skipped；SANGER_ALGO_VERSION 保持 v14
（W11–W16 未改判定阈值/真值）。逐阶段数字与刻意未做事项见
docs/audit/PROGRESS_v3.md 与 goal 终版汇报。

**v3.1（scope 复审修复，2026-11-10，分支 `fix/sanger-scope-v3.1`）**：
复审 b39b46a 的 3 个 P0 + 7 个 P1 + 3 个 P2 逐条落地（X0–X7）。核心三处：
①**峰形门控**（`core/sanger/peak_shape.py` + `params/peak_shape.json`）——
尾端峰展宽不再误判混合（判据 `FWHM ÷ 相邻峰间距 > 1.0` 连续 ≥15bp）；
②**复核队列三级聚合 + 结论行预算**（`review.py` / `conclusion_fold.py`）——
真实子集队列 330→14 项、MX→3 项，网页结论限 6 行；
③**头行唯一来源 `verdict.headline`**——Excel 结论列 = 去符号的 headline，
三出口逐字同源。另有 indel 双坐标（左对齐 + HGVS 3′，`indel_norm.py`）、
范围记忆按用户隔离 + DELETE 端点（`mutual_support.py` 处理接合区双侧
独立 indel 互证）。**SANGER_ALGO_VERSION v14→v15**。
实测（两平台同分支同用例集）：
- **Windows** 后端 **2093 passed / 0 failed / 46 skipped / 1 xfailed**（约 247 s，
  46 skipped = 42 deploy 需 bash/sh + 1 snapgene-reader 分支 + 3 契约测试显式登记）
- **Linux**（VPS，`/tmp/pdtest/repo`，含真实 V1.01 数据）后端 **2135 passed /
  0 failed / 4 skipped / 1 xfailed**（约 521 s；多出的 42 项是部署 shell 测试与
  真实数据回归在 Linux 上真正执行）

场景库 67 个场景（88 个测试函数）**87 passed / 1 xfailed**，两平台一致；唯一
xfail 是 CM3——其 r2 读段构造 `ref[0:300] + ins2 + ref[301:450]` 跳过 `ref[300]`，
read 与参考等长，序列上等价于替换而非插入；修它必须改 X0 冻结的场景构造
（goal 的停止条件），**待所有者裁决**。逐项取证见 docs/audit/PROGRESS_v3.1.md。

**门禁调整（2026-11-10）**：解除「单文件 ≤900 行」限制。推进期不为行数
强制拆分——`scripts/check_file_size.py` 改为只提示不阻断（`--top N` 看
最大的几个），CI 只打印清单。大文件重构清单见 KNOWN_ISSUES「未解决」第 7 条。

## 2. 事实清单（2026-10-26/27 实测，可直接引用）

| 项 | 值 |
|---|---|
| 版本 / 标签 | 分支 `feat/matchmap-focus`：最新标签 `v2.37.0-alpha.12`（线上 VPS 当前运行版本；分支 `HEAD` 另含 2026-12-10 `Unreleased` 密码子优化全基因组/高表达参考集双模式 + 宿主 tRNA 反密码子拷贝数 `tAI` 与局部翻译速度协调 Harmonization `CODON_OPT_ALGO=v2.7` + 可选 `ViennaRNA` / Turner 2004 5′ TIR MFE 折叠评估）；`v2.37.0-alpha.12`（2026-12-07：前后端五大超长模块按职责无损拆分 + FDA CoCoPUTs `Refseq_Bicod` 61×61 密码子对偏好 CPB/CPS `CODON_OPT_ALGO=v2.6` + Golden Gate 全基因合成 oligo 一步法末端酶切盒 + 目的基因模式线性/负链多段 `join` 边界修复）、`v2.37.0-alpha.11`（2026-12-06：删户级联清理全部测序数据 + Sanger 主从 indel 长度统一 `SANGER_ALGO_VERSION=v19` + 内部兼容再导出收尾 + 合成 oligo 3′ 交叉杂交主动规避 + FDA CoCoPUTs 密码子表校准 `CODON_OPT_ALGO=v2.5` + 复杂批量进阶列与 `custom_arms` 负链融合/可选骨架引物）、`v2.37.0-alpha.10`（2026-12-04：服务端批量设计历史列表与级联删除 + 测序落库剥离 `_heavy_slot` + 前端 `tests/` 纳入 `vue-tsc`）、`v2.37.0-alpha.9`（2026-12-03：批量测序目的基因模式与历史设计缺图谱补全）、`v2.37.0-alpha.8`（2026-12-03：`tracy v0.9.1` 容器实测对齐 + 挂账清扫）、`v2.37.0-alpha.7`（2026-12-03：10 项 Sanger `xfail` 清零 `SANGER_ALGO_VERSION=v18` + `BatchDesignView.vue` 四子组件拆分 + 线上 VPS 重克隆同步）、`v2.37.0-alpha.6`（2026-12-03：2026-11-18 全项目审核修复去重落地）、`v2.37.0-alpha.5`（2026-12-03：质粒设计全链路审计修复 PD1–PD22 + 测序峰图聚焦与历史批量删除 + 真实数据出库四层守卫 + Sanger S0–S7 重构收口）、`v2.37.0-alpha.4`（2026-11-10：Sanger scope v3 W0–W16 收口）、分支 `experiment/preview-visual-tuning`：`v2.37.0-alpha.3`（2026-11-08：复审修复 8 条——覆盖闸收紧/双峰地板 0.18/首端连接段上报/结论分组结构化/基准集诚实化）。此前 `v2.37.0-alpha.2`（2026-11-07：Sanger 判读链路全量修复 T0-T25）。此前 v2.37.0-alpha.1（2026-11-05：目的基因模式 + 结论覆盖资格门）、v2.36.1-alpha.1（2026-11-04：轨道宽度两轮弹性求解）、v2.36.0（2026-11-04：预览三图分工）。**main 停在 v2.35.0**（2026-10-31：预览三图分工 + 第三轮审计修复。此前 v2.34.1：v2.34.0 引物视图+审计批次、v2.34.1 回滚健康检查误改。更早的 v2.33.x 引物名牌复刻系列见 CHANGELOG） |
| 后端测试 | **Windows 2398 passed / 49 skipped / 0 failed / 0 xfailed**（2026-12-15 分支 `feat/matchmap-focus` 实测，纯公开/合成套件共收集 2447 项；Windows 的 49 skipped 含 42 项需 Linux bash 部署脚本测试 + 显式登记项；全部 Sanger `xfail` 已清零） |
| 前端测试 | **744 passed**（98 个测试文件）；`vue-tsc --noEmit` **0 error**（含 `src/` 与 `tests/`）（2026-12-15） |
| 运行时 | Python **3.12**（仓库根 `.venv`）+ Node 22+；FastAPI + Vue3/Vite |
| 本机后端启动前提 | **没有 `src/backend/.env`**：起服务前必须自己在环境变量里给 `SECRET_KEY`（`openssl rand -hex 32`），低熵值会被拒绝启动 |
| 依赖 | 只改 `requirements*.in`，再 `bash scripts/lock_requirements.sh` 生成 `--require-hashes` 锁文件 |
| 缓存版本常量 | `CODON_OPT_ALGO="v2.7"`、`ANALYSIS_ENZYMES_VERSION="v4"`（`app/cache.py`）、`MAP_ALGO_VERSION="9"`（`app/routes/map_routes.py`）、`SANGER_ALGO_VERSION="v20"`（`core/sanger/pipeline.py`，T1 起 v1→v2、T11 v2→v3、T12 v3→v4、T15 v4→v5、T24 v5→v6、T25 v6→v7、复审 R1-R4 v7→v8、goal v3 W1/W2 v8→v9、W3-W5 v9→v10（pass 契约、af 分带、同义可配、headline/element_verdicts）、W6/W7 v10→v11（缺口 cause 归因、scope_* 拆分、引物逐 read 映射）、W8 v11→v12（cds_mode 全质粒+scope、junctions 入需测范围）、W9 v12→v13（resolve_auto 歧义、显式选择未去重、变体 coords 双坐标）、W10 v13→v14（scope 来源推断 infer_scope、parse-reference 预设、Form scope、批量验证范围列）、v3.1 v14→v15（峰形门控、队列三级聚合、头行唯一来源、indel 双坐标、范围记忆按用户隔离）、v15→v16（可信区分核心区/尾端扩展区、单 read 区外低置信、孤立双峰按 AF 分流等回归修复）、v16→v17（read 级套峰判定 ReadCall；2026-11-12 起的分阶段重构与二期口径调整在 v17 下）、v17→v18（2026-12-03 重叠区相邻 ±5bp 不一致单 read indel 互检分歧降为 unresolved `overlap_discordance`）、v18→v19（2026-12-06 同聚物 `COUNT_CONFIRMED` 主变异行 indel 长度与 poly 子行 `abs(PolyCall.delta)` 对齐并括注比对长度）、v19→v20（2026-12-15 四层统一引擎重构：TraceProfile 同位共峰与连续 `Q_eff`、Viterbi HMM 单一真相源分段、JointSiteCaller 多 read 贝叶斯对数似然联合裁决、超长 poly 物理分辨率容差与 VerdictEngine 去无关一票否决）写入 result `algo_version`，口径变更递增）；与代码的一致性由 `scripts/check_docs_sync.py` 门禁校验 |
| 业务数据 | `data/vectors/` 载体 YAML（带 `data_provenance`）、`data/codon_tables/` 4 物种全基因组及 `high_expression/` 高表达单密码子表、`data/codon_pairs/` 4 物种 61×61 密码子对 CPS 表、`data/trna_tables/` 4 物种核/染色体 tRNA 反密码子拷贝数与 tAI 权重表、`data/features/common_features.json`（图谱元件库） |
| 真实测序数据 | **一律不入库（含脱敏件，2026-11-21 政策）**。MX 批次在仓库外 `..\plasmid-designer V\sequencing results`；real_ab1 子集母本在 `..\plasmid-designer V\real_ab1_subset_master\`（worktree 本地副本放 `tests/data/real_ab1/`，gitignored，在场则回归真跑）；旧线历史归档与审核修复补丁也在 V 目录根。清单同步待办见 KNOWN_ISSUES。**验证策略（2026-11-21 用户定策）：真实数据回归靠本机（数据在场即跑）+ VPS 部署实测即够，GitHub CI 不跑真实数据回归——不再谋求恢复 CI 真实数据覆盖；数据不随仓库分发，VPS 如需跑真实回归需单独 scp（不入库）** |
| CI | `.github/workflows/ci.yml`（push main / PR 触发）：文件尺寸**统计**（`scripts/check_file_size.py`，2026-11-10 起只提示不阻断）→ `pytest tests -q` → pip-audit；前端 `vue-tsc` + `vitest` + **build** + `npm audit` ×2 全阻断。**本地只跑测试不够，动代码后要把门禁本地预演一遍**（[ci-red-chain 留档](postmortems/2026-10-26-ci-red-chain-and-backup.md) 教训） |
| 线上部署 | **Docker Compose on VPS**（`ssh vps-direct`，`/opt/plasmid-designer`）：`git fetch --tags && git reset --hard <tag>` → `cd deploy/docker && docker compose build backend frontend` → `up -d --force-recreate backend frontend`（前端必须 force-recreate）；四容器 plasmid-backend(127.0.0.1:18000)/frontend(80)/db/redis，版本横幅 `🧬 Plasmid Designer API vX.Y.Z`（`docker logs plasmid-backend`）。cron 备份 `deploy/scripts/backup.sh`（v2.29.4 修复后恢复正常退出）。**有迁移的版本要先迁移再重建容器**，见下方「数据库迁移」 |
| 远程仓库 | `https://github.com/Rio-BingS/Plasmid-Designer.git`（2026-10 用户改了 GitHub 用户名，旧地址 `gui123a1/...` 已失效，勿再引用） |

## 3. 版本主线（v2.12 之后）

| 版本 | 主题 | 关键点 |
|---|---|---|
| v2.12.0 | 在线序列来源导入 | SnapGene 在线库 / Ensembl / UniProt 反查 / Addgene；结构化出处、拓扑保真、写入口限管理员 |
| v2.13.0 | v2.12 审查修复 + 能力增强 | 在线来源 Cookie/重定向加固、`SNAPGENE_ONLINE_ENABLED` 独立开关、落盘撞车 409、前端**路由级拆包**（主包 481→192 kB） |
| v2.14.0 / 2.14.1 | SnapGene 集合选择体验 | 集合改为可输入组合框；开关**改回默认开启**（仍仅登录可用、落库管理员） |
| v2.15.0 | 跨集合按质粒名搜索 | 19 个集合按质粒名检索（首查 ~20 s，之后 1 小时缓存）；未知集合名不再误报 502，Cloudflare 520–527 统一中文提示 |
| v2.15.1 | 测序结论与图谱显示修复 | 结论写清差异类型、互检改看 ±25 bp 区域质量、单 read 差异可判为测序误差直接排除、拼接只显示实测片段（参考填充灰显）、环形图谱放大不再被裁 |
| v2.16.0 | read 首尾可信区逐条判定 | 首 30 bp 恒不可信、31–60 bp 按 Q 值/峰型判定、700 bp 后默认不可信（701–900 灰区）；「高级参数」可调四个边界（`reliable_zone`），read 概况表新增「可信区」列 |
| v2.16.1 | 测序结论坐标口径统一 | 混合双峰详情行（修剪后 read 坐标）与结论尾部（原始 read 坐标）不一致，同一条结论里两处「可信区」自相矛盾；不同时一并写出原始区间（`可信区 13–682（原始 31–700）`） |
| v2.16.2 | SnapGene 在线库「搜得到、导不进」 | 序列 ID 校验是字符白名单，而索引里 18%（488/2822）的 `url` 带 `( ) + ' &`；搜索不校验 ID、导入才校验，症状就是「列表里有、点了 422」。改为排除法，编码与主机白名单不变（详见 [snapgene-search-import-mismatch 留档](postmortems/2026-10-18-snapgene-search-import-mismatch.md)） |

> **v2.17–v2.30 不在本表**（逐版变化见 [CHANGELOG.md](../CHANGELOG.md)）：批量设计
> 大升级（FASTA/Excel 上传、合并引物订购表、简单/复杂模式、载体池与行级参数）、
> 合成分子取构建体段落根治、CI 红灯链清理（[ci-red-chain 留档](postmortems/2026-10-26-ci-red-chain-and-backup.md)）。本表的「主线规律」总结写于
> v2.16 时代，v2.27 起批量功能线是「用户工作流驱动的新增」，规律已不适用。

主线规律：**v2.13 之后几乎全是「真实数据驱动的精修」**——测序口径、图谱边界、SnapGene
操作体验。新增功能少、改行为多，所以**每次动口径都要同时处理缓存版本与回归断言**；
而「搜得到、导不进」这类问题的共性是**两条路径的校验口径不一致**（[snapgene 留档](postmortems/2026-10-18-snapgene-search-import-mismatch.md)）。

**Sanger 判读主线（v2.37.0-alpha.4 之后，已随 v2.37.0-alpha.5 预发布）**：

| 时间 | 主题 | 做了什么 |
|---|---|---|
| 2026-11-10 | 回归修复（结果口径 v16） | 可信区分核心区与尾端扩展区、单 read 区外低置信、孤立双峰按 AF 分流、低丰度双峰须两条 read 印证 |
| 2026-11-12 | read 级套峰（结果口径 v17） | 新增 ReadCall：整条 read 全程/某点后/局部套峰分开判；单条 read 套峰报待定，不同 read 同区段套峰才报疑似混合模板 |
| 2026-11-12 至 11-17 | 一期：分阶段重构（行为等价） | SiteCall 成为唯一判定方（先双跑比对 0 差异再切换）；PolyCall 独立；judge 成为 verdict 唯一调用点；文案全部移到 `render_*`；S0 参考画像与唯一范围入口；S1/S2 阶段函数与 `params.py`；硬阻断显式列表；删除一批兼容入口。验收：结论全文、Excel 列逐字 0 差异 |
| 2026-11-17 至 11-18 | 二期：口径调整（默认开） | read 级套峰行与头行同源、poly 缺失取 min、poly 大量缺失报警（阈值 UI 可改）、低 AF 双峰只看范围内、零散双峰措辞、元件补全 + 影响分级 + 三层报告、设计酶与酶标注导出、变体重复数改读 PolyCall、位点三态统一、S3 置信改纯函数、Excel 两列、统一酶库 |

这一轮刻意**没有递增结果口径版本**：`SANGER_ALGO_VERSION` 保持 `v17`。二期的
每项口径都可用环境变量回旧口径对照（开关表见 [SANGER_ALGORITHM_REPORT.md](SANGER_ALGORITHM_REPORT.md) 第 7 节）。

## 4. 代码从哪看起（按任务选入口）

1. **设计流水线**：`app/design_service.py`（单条与批量共用：密码子优化 → 引物/oligo → 组装 → 存储）
2. **密码子与引物算法**：`core/codon_optimizer.py`、`core/primer_designer.py`（口径与暂缓项见 `docs/ALGORITHM_ROADMAP.md`）
3. **质粒图谱**：后端 `core/plasmid_map/` + `app/routes/map_routes.py`（缓存键在 `map_routes.py`），前端 `src/map/`（契约 `plasmid-map/1`，见 `docs/MAP.md`）
4. **Sanger 测序**：`core/sanger/`，网页端点、批量与离线脚本共用。按阶段找入口：
   - 总编排：`pipeline.analyze`（S1 `read_stage`、S2 `merge_variants_stage` 也在这里）
   - S0：`refprofile.build_reference_profile`（参考画像）、`elements.complete_elements`（元件补全）、
     `design_enzymes.build_design_enzymes`（设计酶）、`scope.resolve_scope`（唯一范围入口）
   - S4 裁决：`readcall.build_read_calls`、`sitecall.decide_variant` / `site_status` / `HARD_BLOCKS`、
     `polycall.build_poly_calls` / `poly_calls_of`
   - 影响分级：`impact.build_impact_items`
   - S6 判定：`judge.judge` / `judge.rejudge`（唯一调用 `verdict.build_verdict` 的地方）
   - S7 呈现：`render_site`、`render_poly`、`render_mixed`、`render_cds`、`render_impact`、`conclusion_fold`
   - 参数与缓存：`params.py`（按阶段分组）、`stage_cache.py`（S1 缓存，默认关）
   - 底层：`reliable_zone` 可信区、`aligner` 双向判向与环状折回、`annotator`、`batch` 归组
5. **载体库与外部导入**：`core/vector_library.py` + `app/vector_import.py`（落盘形状**唯一入口**）+ `app/online_import.py`（来源清单/许可/缓存）+ 两个路由模块（载体库侧 `online_source_routes`、图谱侧 `map_online_routes`）
6. **在线来源取字节层**：`core/online_sources.py`（限速 + 体积上限 + https 主机白名单 + 逐跳校验；ID 校验在这里，见 [snapgene 留档](postmortems/2026-10-18-snapgene-search-import-mismatch.md)）
7. **横切**：`app/gating.py`（功能开关）、`app/rate_limit.py`（按「方法 + 路由模板」分档）、`app/cache.py`（内存/Redis 自动降级）、`app/auth/`（httpOnly Cookie + CSRF）

## 5. 怎么跑 / 怎么验 / 怎么发

```bash
# 后端（仓库根 .venv；改 app/core 代码必须重启——没开 --reload）
# 本机没有 .env，SECRET_KEY 自己给（低熵值会被拒绝启动）
cd src/backend && ../../.venv/Scripts/python -m uvicorn app.main:app --port 8000

# 测试
cd tests && ../.venv/Scripts/python -m pytest -q                  # 后端：约 100 s
cd src/frontend && npx vitest run && npx vue-tsc --noEmit         # 前端：约 15 s + 类型检查

# 冒烟（需后端在跑；20 项，覆盖注册/登录/设计/图谱/测序主链路）
powershell -ExecutionPolicy Bypass -File smoke_test.ps1

# 联网冒烟（默认不跑；真打 SnapGene/Ensembl/UniProt/Addgene，只读不写）
.venv/Scripts/python scripts/smoke_online_sources.py --run
```

**发布**（**用户明确说「发版」才做**；日常提交不碰版本号）：

1. 升版本号：`src/backend/core/_version.py`、`src/frontend/package.json`、
   `package-lock.json`（2 处）——共 4 个字符串，全部要改
2. 补 `CHANGELOG.md` 的 `## [x.y.z] - 日期` 与链接引用（`[Unreleased]` 的 compare 目标一并改）
   - **同步外围文档，防再挂账**：CHANGELOG 新增的链接引用行（缺了整条 compare 链会静默断链，
     v2.18–v2.30 曾断 13 个版本）；改了测试基线要 HANDOVER §1 与 AGENTS.md 两处同改；
     改缓存常量要同步 §2「缓存版本常量」行。**一致性由 `scripts/check_docs_sync.py`
     门禁机器校验（发版前必跑，红灯照提示修）**；工作区外壳 `../AGENTS.md`
     不维护版本号，无需改动（版本事实只收敛在 HANDOVER §1/§2）
3. `git commit -m "chore: 发布 vX.Y.Z"` → `git tag -a vX.Y.Z -F <说明文件>` → `git push --follow-tags`
4. `tests/test_version_sync.py` 会校验三处版本号一致，漏改必红

**推送**（这台机器上的真实情况，2026-10-19 验证）：

- 直连 `github.com` 的 TLS 是通的，但 git 全局配置 `http.proxy=127.0.0.1:7890`，而该代理的
  GitHub 路由经常不可用 → 表现为 `schannel: failed to receive handshake`；绕开代理又会撞上
  Windows 离线取不到 CRL 的 `0x80092013`。实测可用的组合：

```bash
git -c http.proxy= -c https.proxy= -c http.schannelCheckRevoke=false push --follow-tags origin main
```

- 只用 `http.schannelCheckRevoke=false` 关掉吊销查询，证书链校验仍在；不要改用
  `http.sslVerify=false`。推送前照例 `git pull --rebase` 并先看 `git log --oneline origin/main..HEAD`。

**部署**（细节见 `deploy/*/README.md`；线上现状见 §2「线上部署」行）：

- 线上是 **Docker Compose on VPS**（`ssh vps-direct`，`/opt/plasmid-designer`）。发版：
  `git fetch --tags && git reset --hard <tag>` → `cd deploy/docker && docker compose
  build backend frontend` → `up -d --force-recreate backend frontend`（前端必须
  force-recreate）；验 `docker logs plasmid-backend | grep 'Plasmid Designer API'`。
- 裸机 systemd（`deploy/bare/`）只是备选路线，线上未采用；旧流程「本地 build 传
  dist/ + systemctl restart」已废弃。
- nginx：`deploy/*/nginx.conf` 有 `location ^~ /api/map/`（请求体 17 m）等更新，改过
  就要一起上。新增环境变量要同步 `docker-compose.yml` 透传。

**数据库迁移（有 alembic 版本时必读）**

生产的表由 `init_db()` 的 `create_all` 建立，`alembic_version` 长期停在基线
`35a49b81767c`——**老库不重放建表迁移，只对齐版本号**。因此带新迁移的版本要按
下面的顺序走，否则会撞「relation already exists」或漏掉主键变更：

```bash
cd /opt/plasmid-designer/deploy/docker
# .env 里 MAIL_FROM 这类值带空格和尖括号，`source .env` 会语法错——用 compose 解析
DB=$(docker compose config --format json | python3 -c "import json,sys;print(json.load(sys.stdin)['services']['backend']['environment']['DATABASE_URL'])" | sed 's/@db:/@127.0.0.1:/')
SK=$(docker compose config --format json | python3 -c "import json,sys;print(json.load(sys.stdin)['services']['backend']['environment']['SECRET_KEY'])")
run() { docker run --rm --network host -e ALEMBIC_DATABASE_URL="$DB" -e SECRET_KEY="$SK" \
  --workdir /app/backend -v /opt/plasmid-designer/src/backend:/app/backend:ro \
  --entrypoint alembic docker-backend "$@"; }

pg_dump -U plasmid plasmid_designer > /root/pd-backup/pre-$(date +%Y%m%d).sql   # 先备份
run stamp <上一个 head>   # 老库：把新迁移的父版本标记为已应用（表已存在）
run upgrade head          # 只跑新增的那一条
```

- `stamp` 用**新迁移的父 revision**，不是 `head`。当前链：
  `35a49b81767c`（基线）→ `a1b2c3d4e5f6`（scope_memory 建表）→
  `b7c8d9e0f1a2`（加 owner_id）。v3.1 部署时是
  `stamp a1b2c3d4e5f6` 再 `upgrade head`。
- `--network host` + 把 `@db:` 换成 `@127.0.0.1:`：临时容器不在 plasmid-network 上，
  `--link` 对先有的旧容器已不可靠。
- 迁移在 PG 上必须显式 drop/create 主键：`batch_alter_table` 的 `copy_from` 只在
  SQLite 重建表时生效，PG 上走原生 ALTER——只写 `alter_column` 会「列加上了、
  主键没变」，多用户范围记忆互相覆盖。
- 迁移做完整轮 up→down→up 演练（v3.1 已在真实备份副本上跑过 3 轮）。

## 6. 一碰就容易出事的约束（Top 10）

1. **改结果口径必须递增缓存版本**：`ANALYSIS_ENZYMES_VERSION`（分析/酶表，现 `v3`）、
   `MAP_ALGO_VERSION`（图谱，现 `8`，在 `map_routes.py`）、`CODON_OPT_ALGO`（现 `v2.3`）。
   否则用户命中旧缓存、以为改动没生效。只改 `data/codon_tables/*.yaml` 时内容摘要自动变化。
2. **载体 YAML 契约**：`features[]` 必须带 `name`；出处写结构化 `data_provenance`
   （描述里那句可读标注不算）；拓扑按真实值落 `topology`；落盘撞车 409，同 ID 重导入才覆盖。
   形状统一由 `app/vector_import.py` 决定。
3. **外部数据源合规边界**：SnapGene（默认开启、只读须登录、落库须管理员、只低频单次读取）、
   Addgene（无凭据不绕登录，凭据仅单用户自托管、仅 https 发往 addgene.org、禁自动重定向）、
   UniProt 只做「反查核酸入口」。**不要为了"顺手"改成匿名/批量/定时同步**。
4. **在线来源的 ID 校验用排除法，不要写字符白名单**：索引里的 `url` 与集合 `path` 真实取
   值带 `( ) + ' &`（`pET-28a(+)` 等 18%）；只禁 `/ \ ? # %` 与控制字符 + 限长。
   搜索/列表路径与导入路径的口径必须一致，否则又是「搜得到、点不开」（[snapgene 留档](postmortems/2026-10-18-snapgene-search-import-mismatch.md)）。
5. **测序口径不可随手改**：可靠区默认 `30/60/700/900`、次要克隆 = r/(1+r)、共识只取实测
   覆盖区、单 read indel 降级、MX 批次「疑似混合样品」是真实判定。改口径必须同时更新
   本机真实回归测试的断言（与数据同放本机 gitignored 目录，不入仓库；先按旧口径
   跑一遍取证，再改）。
6. **测试隔离**：`tests/test_config_cors.py` 会 `reload(app.config)` → 打桩要同时打
   `app.config.settings` 与 `app.design_service.settings`，并清 `cache.backend.clear_pattern("vector:*")`；
   改 `site_settings` 必须用真实 `app.database.SessionLocal` 并在结束时恢复。
7. **匿名测序记录的 `access_token` 契约**：创建响应下发、前端 sessionStorage 带头、
   列表永不返回匿名 ID、遗留无 token 记录仅管理员可见。不要改回公开。
8. **前端 API 层即契约**：后端字段/路径变化要同步 `src/frontend/src/api/index.ts`（以及
   `src/map/api.ts`），否则表现为「点了没反应」。
9. **Windows 上的测试红先怀疑测试自己**：权限位断言（POSIX 才有）、用 `/` 拆路径、
   `--reload` 没开导致「改了没生效」。三条都已踩过，见 [windows-test-reds 留档](postmortems/2026-10-18-windows-test-reds.md) 与 AGENTS「已知坑」。
10. **Sanger 分阶段的分工不能混**：判定只在 `sitecall`（位点状态、硬阻断）与
    `judge`（verdict 唯一调用点）里做，其他模块只读 `site_status` / `poly_calls_of` /
    verdict；**文案只在 `render_*`**，分析阶段只产结构化字段（`low_cause`、
    `mixed_summary`、`cds_facts`、`poly_dropouts` 等），不拼中文；**参数集中在
    `params.py`**，新阈值按阶段登记到 `STAGE_PARAMS`，别散落在各模块。改口径时
    按「做了什么、口径怎么变」写提交说明，并加环境变量开关便于回旧口径对照。

## 7. 已修问题留档（索引）

逐篇留档（现象/根因/修法/验证/教训）在 [postmortems/](postmortems/) 目录，2026-10-27
从本节拆出，本节只留索引；新留档直接在该目录建文件（命名 `YYYY-MM-DD-主题.md`），这里加一行。

| 日期 | 留档 | 一句话教训 |
|---|---|---|
| 2026-10-18 | [windows-test-reds](postmortems/2026-10-18-windows-test-reds.md) | POSIX 权限位断言等平台相关测试，写入时就该在目标平台跑一次 |
| 2026-10-18 | [real-data-baseline-shift](postmortems/2026-10-18-real-data-baseline-shift.md) | 回归基线要随口径更新钉住新口径本身，别锁旧口径 |
| 2026-10-18 | [snapgene-search-import-mismatch](postmortems/2026-10-18-snapgene-search-import-mismatch.md) | 「列出来」和「打开」两条路径的校验口径必须一致；ID 校验拿真实索引全量回归 |
| 2026-10-26 | [ci-red-chain-and-backup](postmortems/2026-10-26-ci-red-chain-and-backup.md) | 本地绿 ≠ CI 绿；被 skip 的测试等于不存在的测试；连续红灯要有「推完看一眼 CI」的收尾 |
| 2026-10-26 | [synthetic-oligo-orientation](postmortems/2026-10-26-synthetic-oligo-orientation.md) | 凡是「从既成结果反推」的场景，直接取既成结果的段落，别重建——簿记迟早左右互换 |
| 2026-10-29 | [audit-round2-fixes](postmortems/2026-10-29-audit-round2-fixes.md) | 可控字符串进日志/头/路径前必须过白名单（4 处同型）；双层读取 `in`+`[]` 非原子一律 `get()`；静默降级必须留 warning |
| 2026-10-31 | [audit-round3-fixes](postmortems/2026-10-31-audit-round3-fixes.md) | 审计报告逐条复核再动手（agent 自报 15 项有 4 项不成立）；死代码要查「有没有人用」不只「有没有错」；re-export 块是死导入重灾区 |
| 2026-11-05 | [cds-mode-coverage-gate](postmortems/2026-11-05-cds-mode-coverage-gate.md) | 截段当参考必须带边界上下文锚定（零侧翼吞边界变异）；结论头 ✓ 是资格判定不是默认值（目标没测到不给 ✓） |
| 2026-11-06 | [SANGER_AUDIT_2026-11-06.md](SANGER_AUDIT_2026-11-06.md) | Sanger 全链路只读审计（P0×5 复现 + P1×8 + P2×8）：证据模型缺「未决」第三态导致系统性漏报——已于 2026-11-07 `goal_sanger_full_fix_v2`（T0–T25，`alpha.2`）全量修复落地（复核见 [VERIFY_2026-11-07](audit/VERIFY_2026-11-07.md)） |

## 8. 建议的下一步（按优先级）

| 优先 | 事项 | 为什么 |
|---|---|---|
| **已完成** | ~~**2026-11-18 审核修复落地与线上 VPS 重克隆部署**~~（2026-12-03） | 修复已随 `alpha.6`/`alpha.7` 入库；VPS 已完成 PG 备份（`/root/pd-backup/`）与 Git 仓库重克隆，四容器健康运行 |
| **已完成** | ~~**MX 批次交付清单同步**~~（2026-12-03） | 本机 `测序.xlsx` 已按 `sanitize_mapping.csv` 同步新码（原件备份），16 项本机真实回归全部恢复真跑并全绿 |
| **已完成** | ~~**Sanger 重构遗留问题**（KNOWN_ISSUES「未解决」第 8、9、10、11、12 条）~~ | 第 8、9、11、12 条于 2026-11-18 收尾已修，第 10 条（同聚物 `COUNT_CONFIRMED` 主变异行与 poly 子行 indel 长度统一）已于 2026-12-06 `alpha.11` 修复（`SANGER_ALGO_VERSION="v19"`） |
| **已完成** | ~~**10 个 xfail 的口径差逐个定案**~~（2026-12-03 全量 `xfail` 清零） | 7 项二期零散双峰与 1 项本机 poly 大段缺失已更新为定案断言，`CM3` 修正 1bp 偏移转绿，`xr1b` 相邻不一致单 read indel 修复降 `unresolved`（`SANGER_ALGO_VERSION="v18"`） |
| **P2** | **补样本**：二、三核苷酸 poly 的真实数据 | 现有对照样本里没有，PolyCall 对这类 poly 的计数与报警只靠单元测试兜底 |
| **已完成** | ~~**拆分 BatchDesignView.vue**~~（2026-12-03，1341→617 行） | 已拆出 `BatchVectorPoolSection`、`BatchSequenceInputSection`、`BatchCommonParamsSection`、`BatchProgressSection` 四个独立子组件并补齐单测 |
| **已完成** | ~~**Sanger 审计修复**（[SANGER_AUDIT_2026-11-06.md](SANGER_AUDIT_2026-11-06.md)）~~（2026-11-07 `alpha.2` 已修，2026-12-03 核对销账） | 即 [VERIFY_2026-11-07](audit/VERIFY_2026-11-07.md)「审计 B」21 项，已随 `goal_sanger_full_fix_v2`（T0–T25）全量修复并纳入回归；生产镜像 `tracy v0.9.1` 基准与 `decompose` 结构差异亦于 2026-12-03 实测对齐（`KNOWN_ISSUES` #5 销账） |
| **已解除** | 尺寸预算纪律（2026-11-10） | 项目处于**推进期**：为过行数门禁而先拆分，把资源花在结构调整上，反而拖慢功能推进。门禁改为**只提示不阻断**（`check_file_size.py` 永远退出码 0，`--top N` 看最大的几个）。大文件（pipeline.py 2871、design_service.py 2328、BatchDesignView.vue 1318 等）重构留到维护期集中做 |
| **已完成** | ~~**目的基因模式推广到批量测序页**~~（2026-12-03，`alpha.9`） | 已打通单请求与分块 `finalize` 批量目的基因模式（复用 `prepare_scope_mode` 全质粒比对与 `cds_target` 范围，支持信息表「验证范围」列优先、共享图谱 CDS 反查与当前登录账号历史设计缺图谱自动补全归档） |
| P3 | 多段 CDS（GenBank join）在目的基因模式下暂不加侧翼（纯编码序列拼接），接缝边界效应留观察 | 真实多段 CDS 数据出现后再议 |
| **已完成** | ~~**服务端批量历史列表与删除 API**~~（2026-12-04，`alpha.10`） | 已新增按属主隔离的 `GET /api/design/batch` 与级联删除 `DELETE /api/design/batch/{id}`，前端 `BatchDesignView.vue` 登录态支持跨设备恢复与一键删除 |
| **已完成** | ~~**批量二期候选与算法高优增强**~~（2026-12-06，`alpha.11`） | 复杂批量表格已支持 5′/3′ 接头、同源臂长度、5′/3′ 自定义同源臂、密码子优化与保留酶切位点逐行覆盖；`custom_arms` 负链融合检测（`#3`）、可选反向 PCR 骨架引物（`#4`）、删户级联测序清理（`#16`）、内部再导出收口（`#21`）、合成 oligo 交叉杂交主动规避（路线图 `#5`）与 FDA CoCoPUTs 密码子表校准（路线图 `#6`）均已落地 |
| **已完成** | ~~**白名单历史大文件拆分收敛**~~（2026-12-07，`alpha.12`） | `design_service.py`（2575→885 行）、`pipeline.py`（2634→1004 行）、`primer_designer.py`（1254→822 行）、`DesignView.vue`（1320→732 行）与 `SequencingPanel.vue`（1570→1155 行）均已按职责无损拆出独立子模块/子组件，既有测试零篡改全绿 |
| P3 | 批量执行并发度（现为串行逐条，100 条上限） | 常规基因每条 ~1s，单核 VPS 串行更友好 |
| **已完成** | ~~**第三轮审计观察项与工程挂账收口**~~（2026-12-04，`alpha.10`） | 设计缓存已带 `design:v2:` 版本前缀（`alpha.5`）；`adhoc_vector.overhang_bases` 已加固 `<4 bp` 与越界 `cut_fwd` 守卫并补单测；`run_design_task` 兜底 `FAILED` 已补齐必填 `created_at` 与 `plasmid_name` / `vector_name`；测序 `persist_record` 已剥离 `_heavy_slot`（`KNOWN_ISSUES` #18）；前端 `tests/` 已纳入 `vue-tsc`（`KNOWN_ISSUES` #19） |

**明确不要主动做的事**（用户已表态或已定案）：扩展酶表（「不需要，已有在线导入」）、
SnapGene 批量镜像/定时同步、Addgene 代登录、iGEM Registry 接入（用户未表态）、
把仓库外侧的 `docs/` 与 `seqdemo_tmp/` 归档清理（用户要求保持原样）。

**挂账但非 bug**：同聚物内部「缺第几个 A」信息论不可解，维持「计数确证、定位存疑」；
Gibson 单位点恒正链组装（模型限制）。

## 9. 接手第一天 checklist

1. 读 `AGENTS.md`（规范与坑）→ 本文 → `KNOWN_ISSUES.md` 的「防回潮约束」与「已接受风险」。
2. 配 `SECRET_KEY`，起后端与前端，登录后点一遍：设计 → 图谱 → 载体库 → 测序。
3. 跑三套测试并**记录本机基线**；与 §2 不一致就先查原因，别直接改断言。
4. 跑 `smoke_test.ps1`（后端需在跑）与（可选）`scripts/smoke_online_sources.py --run`。
5. 向所有者确认 §10 的问题（尤其线上主机与 `dist/` 由谁构建）。
6. 动手前看 `git log --oneline -20`：近两周的提交标题基本就是当前工作重心。

## 10. 需要向项目所有者确认的事

- 线上主机、SSH 方式、Cloudflare 配置（仓库里没有，也不该有）。
- 线上实例现在跑的是哪个版本？`dist/` 由谁构建、何时上传（决定 §8 P1 怎么做）。
- SnapGene 在线库是否保持默认开启（涉及网站条款，见 KNOWN_ISSUES 决策记录）。
- 线上实例是不是**单用户**自托管（若是多用户，应清空 `ADDGENE_SESSION_COOKIE`）。
- 下一次发版的节奏：日常修复先在 `main` 累积，还是每次修复都出补丁版。
