# GOAL：质粒构建设计全链路修复与虚拟湿实验闭环（G0–G5）

> **依据**：2026-12-02 质粒设计功能全链路深度审计（覆盖 D1–D8 八大域，共确认 P0×10、P1×11、P2×8、P3×4）。
> **定位准则**：行号仅作线索，一律以模块与函数名定位。

---

## 0. 目标与完成判据

修复完成后，质粒设计全链路（单条设计、批量设计、一次性内联载体、密码子优化、克隆组装、引物与合成 oligo、图谱/导出、下游 Sanger 衔接）必须同时满足以下 7 条硬不变量：

1. **虚拟湿实验闭环零误差（In-Silico Wet-Lab Equivalence）**：
   - **PCR 路径**：产出的正反向引物退火核心区（`PrimerInfo.sequence`）必须 100% 精确匹配克隆工作基因模板（不含载体残留碱基）；经模拟 PCR 扩增后，按对应克隆方法模拟双酶切粘端连接、Gibson 同源重组或 Golden Gate Type IIS 切割连接，所得双链分子与 `result.construct_sequence` 完全同构。
   - **全基因合成路径**：产出的交替重叠 oligo（片数恒偶、奇偶正反交替）经模拟重叠延伸（PCA）还原出的双链分子，与预期组装片段 100% 一致。
2. **单一组装方案真相源（Single Source of Plan Truth）**：
   实时预览（`build_restriction_preview`）、方向推断（`resolve_restriction_ends`）、冗余起始密码子裁剪（`_resolve_redundant_start_codon`）、构建体组装（`assemble_construct`）与引物设计（`design_primers_for_method`）共享同一套切点对（`cut_pair`）、骨架重切守卫（`allow_backbone_cuts`）与插入坐标（`gibson_pos`），绝不出现预览与成品链向相反、引物与构建体锚点错位、或先删 `ATG` 后回退导致丢失起始密码子。
3. **阅读框与起始位点诚实守恒**：
   - `NdeI`（`CATATG`）类末尾 `ATG` 位点按既有口径去重并外扩 CDS；
   - `NcoI`（`CCATGG`）/ `BspHI`（`TCATGA`）/ `PciI`（`ACATGT`）类内置 `ATG` 且紧随第 4 碱基的起始位点：第 2 密码子首碱基匹配时可无损裁去前 4 nt 保框，不匹配时必须显式发出 `+1 bp` 移码告警，绝不静默产出移码蛋白；
   - 固定前置接头（`upstream_flank`）非空时，禁止裁剪接头首端 `ATG`，禁止跨过非编码接头外扩 CDS，且校验阶段只对基因本体做 ORF 3 倍数检查。
4. **载体拓扑与克隆语义端到端贯通**：
   `DesignResult` 显式持久化 `topology`（`"circular"` | `"linear"`）与 `insert_source`（`"pcr"` | `"gene_synthesis"`）；线性载体在图谱、GenBank 导出、分析导出与 Sanger 测序验证中全程保持 `linear`，不再被硬编码为环状。
5. **订购单与多格式导出自洽可解析**：
   - 引物订购表 `length` 恒等于 `len(full_sequence)`；非合成克隆引物的 `target_start/target_end` 保持 `None`，批量 `all_primers.tsv` 正确标注行号与 `Forward`/`Reverse`/`Sense`/`Antisense`；
   - GenBank 导出支持特殊字符转义与 `pd_enzyme` 设计酶注释，可无损经 `parse_file` 往返；`SnapGeneExporter` 输出合法 SnapGene TLV 数据包并通过 `parse_file` 往返解析。
6. **前后端表单与批量模板零静默丢参**：
   复杂批量 Excel 全部 9 类参数列与 `RowParams` 严格对齐并开启 `extra="forbid"`；前端单条/批量 Gibson 双酶切参数、单选酶组件失焦同步、手选链向切换、跨设计路由图谱重置及异步请求代次守卫全部闭合。
7. **网关流式限体、限流分档与事件循环非阻塞**：
   `POST /api/design` 与 `/api/design/batch` 受流式体积上限保护；`/parse-spreadsheet` 命中 `upload` 档；批量路由同步库表/表格/压缩操作全部移交线程池。

---

## 1. 全局硬约束

- **不发版**：不修改 `core/_version.py` 与 `package.json` 版本号，不打 git tag。
- **向后兼容旧记录**：`DesignResult` 新增字段均带安全默认值，旧数据库存档反序列化与前端展示正常。
- **真值先行**：在 G0 阶段先行落地 `tests/test_plasmid_design_audit_fixes.py`（PD1–PD22），先验证红灯复现，再逐波修复转绿，严禁为迁就错误实现削弱测试断言。
- **缓存版本同步递增**：
  - 密码子优化口径变更：`CODON_OPT_ALGO` `"v2.3"` → `"v2.4"`（`src/backend/app/cache.py`）；
  - 酶数据/分析口径变更：`ANALYSIS_ENZYMES_VERSION` `"v3"` → `"v4"`（`src/backend/app/cache.py`）；
  - 图谱构建体拓扑与引物延伸修复：`MAP_ALGO_VERSION` `"8"` → `"9"`（`src/backend/app/routes/map_routes.py`）；
  - 设计响应缓存键前缀升级为 `design:v2:`，并在 G5 同步更新 `docs/HANDOVER.md` §2 缓存版本常量表。
- **工作区隔离与纯粹性**：不触碰当前工作树内无关的测序模块未提交改动；严禁带入任何本机路径或真实测序衍生标识，全流程通过 `scripts/check_real_data_absence.py` 与 `scripts/check_docs_sync.py`。

---

## 2. 真值场景清单（G0 锁定于 `tests/test_plasmid_design_audit_fixes.py`）

| 编号 | 对应审计项 | 场景描述与硬断言 |
| :--- | :--- | :--- |
| **PD1** | P0-1 | Golden Gate 标准目的载体（内向双 `BsaI`，粘端 `CCAT`/`TACG`）：`construct_sequence` 右端无双倍粘端（无 `+4 bp` 重复）、成品 `BsaI` 位点数为 `0`、引物粘端自动提取为 `CCAT`/`TACG`，模拟 `BsaI` 切割扩增子与载体连接后严格等于 `construct_sequence` |
| **PD2** | P0-1 | Golden Gate 外向双 `BsaI` 载体：成品残留识别序列时必须产生显式重切风险告警；单 `BsaI` 位点载体回退 MCS 替换并告警 |
| **PD3** | P0-2 | Gibson `single_site` 指定 `gibson_site="BamHI"`（`pET-28a`）：PCR 与 `gene_synthesis` 两种模式下 `insert_start` 均锚定在 `BamHI` 切点而非 `XhoI`，引物/oligo 同源臂与构建体连接点 100% 一致 |
| **PD4** | P0-3 | Gibson `double_digest`（`pET-28a` `BamHI + XhoI`）PCR 引物：`PrimerInfo.sequence` 100% 精确匹配克隆工作基因模板（不含 `"TCGAG"` 等载体粘端残留），模拟 PCR + 同源重组还原 `construct_sequence` |
| **PD5** | P0-4 | `pET-28a` `NcoI + XhoI`：次位氨基酸密码子以 `G` 开头（如 `MA...`）时默认裁去 `"ATGG"` 无缝保框；次位不以 `G` 开头（如 `MK...`）时必须发出显式 `+1 bp` 移码告警 |
| **PD6** | P0-5 | 双 `NdeI` 载体（MCS 1 个 + 骨架 1 个）默认 `allow_backbone_cuts=False` 回退 MCS 替换时：不得提前裁掉基因首端 `ATG`，成品插入基因保留完整 `ATG` 起始密码子 |
| **PD7** | P0-6 | 多切点酶显式指定 `cut_pair`：限制性克隆 `run_design` 与 `build_restriction_preview` 产出的 `strand`、5'/3' 酶指派及 `final_length` 完全一致；Gibson `double_digest` 同样生效 `cut_pair` |
| **PD8** | P0-7 | 复杂批量表格解析与 `RowParams`：`线性化`、`方向`、`物种` 三列经 `parse_spreadsheet` → `BatchDesignRequest` 执行后全部生效；`RowParams` 对未知键直接报错拒绝 |
| **PD9** | P0-10 | `plan_custom_arms` 环状跨原点短区间替换（如 `4951..4970` 与 `21..40`）：切除跨原点的 `50 bp` 短弧而非 `4910 bp` 主链 |
| **PD10** | P1-1 | `api_body_limit("/api/design")` 返回非空字节上限，`/api/design/batch` 命中 `BATCH_JSON_BYTES` |
| **PD11** | P1-2 | 线性内联载体（`topology="linear"`）设计：`DesignResult.topology == "linear"`、GenBank `LOCUS` 为 `linear`、`/map` 文档为 `linear`、`POST /api/designs/{id}/sequencing/analyze` 按线性参考比对 |
| **PD12** | P1-3 | `/api/analysis/design/{id}/export` 导出完整 `construct_sequence`；`SnapGeneExporter` 导出的 `.dna` 字节流经 `parse_file("out.dna", ...)` 无损还原序列、拓扑与特征；GenBank 导出含 `pd_enzyme` 注释 |
| **PD13** | P1-4 | 批量 `all_primers.tsv` 首列为递增序号，PCR 正反向引物标为 `Forward`/`Reverse`、合成 oligo 标为 `Sense`/`Antisense`；所有克隆方法的 `PrimerInfo.length == len(full_sequence)` |
| **PD14** | P1-5 | 固定接头：5 bp Kozak `upstream_flank="CCACC"` 设计成功（不报非 3 倍数错误）；信号肽 `upstream_flank="ATGAAAAAACTG"` 遇 `NdeI` 不被误裁 `ATG`；非编码 `upstream_flank="GCCACC"` 遇 `NdeI` 不外扩 CDS；含简并碱基 `R` 在请求校验阶段 422 拦截 |
| **PD15** | P1-6 | 47 默认酶外的商业酶（`BsiWI + EcoRI` 双酶切、`exclude_enzymes=["Esp3I", "PaqCI"]`）在 `run_design` 与密码子避让中正常工作 |
| **PD16** | P1-7 | 线性序列 `find_enzyme_sites(..., circular=False)` 不将末端越界 Type IIS 切点绕回对端，首碱基 `MluCI`（`^AATT`）正常提取 `overhang_bases == "AATT"`；线性载体 `enumerate_cut_pairs` 返回正向切点对 |
| **PD17** | P1-8 | `resolve_gibson_insert_pos` 对 `pYES2` `KpnI` 精确定位在真实切点 `cut_fwd`（无 1 bp 偏移），对 `pET-28a` `EcoRI` 精确定位在 `193` |
| **PD18** | P1-9 | `insert_source="gene_synthesis"` 生成的 `clone_protocol` 包含寡核苷酸组装/直接克隆说明而非模板 PCR 步骤；`< 15 bp` 极短模板在 PCR 与合成模式下均明确报错失败 |
| **PD19** | P1-10 | `classify_endpoint("POST", "/api/design/batch/parse-spreadsheet") == "upload"`（不被 `batch` 档遮蔽） |
| **PD20** | P2-1 | 氨基酸输入开启密码子优化时自动避让当前限制性/Golden Gate 克隆酶；短肽 `"MKLV*"` 在 `ecoli` 下终止密码子选 `TAA` 且 `CAI` 不被 `*` 拉低；未知物种 `"trichoderma"` 抛 `ValueError` 不误命中 `CHO` |
| **PD21** | P2-2 | Gibson 双酶切不误报「插入序列含酶切位点会被切断」及粘端无方向告警；`HindIII + SacI` 不误报粘端相同；单酶切 `BamHI` 发出自连与无方向告警 |
| **PD22** | P2-4 | 内置 9 个载体 YAML 自检：`NotI`/`NdeI` overhang 准确、无虚标标签、无零位点 `BsaI` 推荐、负链 RBS 链向正确 |

---

## 3. 分波次实施顺序（G0 → G5）

1. **G0**：提交本方案文档与 `tests/test_plasmid_design_audit_fixes.py`，确认新增用例按预期红灯复现各审计问题。
2. **G1（核心几何与引物层）**：修复 `enzyme_sites.py`、`adhoc_vector.py`、`cut_pairs.py`、`construct_assembly.py`、`primer_base.py`、`primer_designer.py`、`design_service.py`（组装/方向/起始密码子/引物核心边界）。
3. **G2（接头、拓扑、导出与测序交接层）**：升级 `schemas.py`、`design_service.py`（接头与 GenBank）、`genbank_format.py`、`export_formats.py`（含合法 SnapGene TLV 导出器）、`analysis_routes.py`、`map_documents.py`、`sequencing_endpoints.py`、`scope.py`、`clone_strategy.py`。
4. **G3（密码子优化、批量网关、限流与内置载体层）**：修复 `codon_optimizer.py`、`spreadsheet_parse.py`、`map_body_limit.py`、`rate_limit.py`、`batch_routes.py`、`cache.py`、9 个 `data/vectors/*.yaml` 及清理零引用坏死模块 `core/output_generator.py`。
5. **G4（前端交互与契约同步层）**：修复 `EnzymeAutocomplete.vue`、`DesignView.vue`、`BatchDesignView.vue`、`ResultView.vue`、`RestrictionPreview.vue`、`fastaParse.ts`、`sequence.ts`、`api/design.ts`、`types/index.ts`、`designDraft.ts`，并补齐前端 Vitest 回归测试。
6. **G5（全量门禁与文档收口）**：运行全量 `pytest`、`vitest`、`vue-tsc --noEmit`、`npm run build`、`scripts/check_docs_sync.py`、`scripts/check_real_data_absence.py`，同步更新 `docs/HANDOVER.md`、`AGENTS.md` 与 `docs/KNOWN_ISSUES.md`。
