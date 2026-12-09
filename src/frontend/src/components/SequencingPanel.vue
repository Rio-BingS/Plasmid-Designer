<script setup lang="ts">
/**
 * Sanger 测序全自动分析面板
 * 参考序列文件（.gb/.fasta/.dna）与 .ab1 放同一文件夹一起导入 →
 * 一键分析 → 总览结论 / 覆盖率 / 突变表 / 峰图 / 共识序列导出
 */
import { ref, computed, watch, nextTick } from 'vue'
import {
  analyzeSequencingFiles, confirmReview, downloadEvidencePack, exportConsensus, formatApiError,
  deleteScopeMemory, parseSequencingReference, recomputeVerdict, rejudgePolyThresholds,
  type SequencingAnalysis, type SequencingReferenceParse
} from '@/api'
import { downloadTextFile } from '@/utils/download'
import { shortName } from '@/utils/seqPanelModel'
import { useSeqViz } from '@/composables/useSeqViz'
import ConclusionCards from '@/components/sequencing/ConclusionCards.vue'
import MatchMap from '@/components/sequencing/MatchMap.vue'
import EvidencePackPanel from '@/components/sequencing/EvidencePackPanel.vue'
import ReviewQueuePanel from '@/components/sequencing/ReviewQueuePanel.vue'
import SequencingUploadSection from '@/components/sequencing/SequencingUploadSection.vue'
import SequencingWorkbenchHeader from '@/components/sequencing/SequencingWorkbenchHeader.vue'
import SequencingDetailDrawers, { type DrawerKey } from '@/components/sequencing/SequencingDetailDrawers.vue'
import type { PolyThresholds } from '@/utils/polyThresholds'
import { DEFAULT_RELIABLE_ZONE, reliableZoneFormValue, validateReliableZone, type ReliableZone } from '@/utils/reliableZone'
import { cdsCoverageSummary, findCdsTarget } from '@/utils/cdsMode'

const props = defineProps<{
  /** 深链预填的参考序列文件（如从设计结果页跳转时自动带入） */
  initialReference?: File | null
  /** 外部注入的已完成分析（历史回看），注入后直接展示结果 */
  preset?: SequencingAnalysis | null
}>()

const emit = defineEmits<{
  (e: 'analyzed', analysis: SequencingAnalysis): void
}>()

// ==================== 文件导入与分类 ====================
const REFERENCE_EXTS = ['gb', 'gbk', 'genbank', 'fasta', 'fa', 'fna', 'dna']

const referenceFile = ref<File | null>(null)
const autoFilledRef = ref(false)     // 当前参考是否为深链自动带入（用户显式选择可随时顶掉）
const replacedAutoName = ref('')     // 被用户文件替换掉的深链参考名（提示用）
const reads = ref<File[]>([])
const ignoredNames = ref<string[]>([])   // 既非参考也非 .ab1 的文件
const conflictNames = ref<string[]>([])  // 多余的参考文件

function fileExt(name: string): string {
  const i = name.lastIndexOf('.')
  return i >= 0 ? name.slice(i + 1).toLowerCase() : ''
}

function addFiles(list: File[] | FileList | null | undefined) {
  if (!list) return
  ignoredNames.value = []
  conflictNames.value = []
  replacedAutoName.value = ''
  for (const f of Array.from(list)) {
    const ext = fileExt(f.name)
    if (ext === 'ab1') {
      reads.value.push(f)
    } else if (REFERENCE_EXTS.includes(ext)) {
      if (referenceFile.value && !autoFilledRef.value) {
        conflictNames.value.push(f.name)
      } else {
        // 深链自动带入的参考让位给用户文件里的参考（显式操作优先，无需手动清除）
        if (autoFilledRef.value) replacedAutoName.value = referenceFile.value?.name || ''
        referenceFile.value = f
        autoFilledRef.value = false
      }
    } else {
      ignoredNames.value.push(f.name)
    }
  }
}

/** 深链进入时自动带入；深链消失（如点导航回普通 /sequencing）时清掉自动带入的，手动选择的不受影响 */
watch(() => props.initialReference, (f) => {
  if (f) {
    referenceFile.value = f
    autoFilledRef.value = true
  } else if (autoFilledRef.value) {
    referenceFile.value = null
    autoFilledRef.value = false
  }
}, { immediate: true })

function removeRead(f: File) {
  const i = reads.value.indexOf(f)
  if (i >= 0) reads.value.splice(i, 1)
}
function clearReads() { reads.value = [] }
function clearReference() { referenceFile.value = null; autoFilledRef.value = false }

// ==================== 分析 ====================
const minQ = ref(20)
const allowDecompose = ref(true)
// read 可信区边界（首端硬区/灰区、尾端灰区/硬区），高级参数里可调
const reliableZone = ref<ReliableZone>({ ...DEFAULT_RELIABLE_ZONE })
const analyzing = ref(false)
const analysis = ref<SequencingAnalysis | null>(null)
const errorMsg = ref('')

/** 阈值合法范围 0-60（与后端校验一致），失焦时就近钳制避免 422 */
function normalizeMinQ() {
  if (!Number.isFinite(minQ.value)) { minQ.value = 20; return }
  minQ.value = Math.max(0, Math.min(60, Math.round(minQ.value)))
}

const canAnalyze = computed(() => !!referenceFile.value && reads.value.length > 0
  && !validateReliableZone(reliableZone.value)
  && (scopeKind.value === 'custom'
      ? !!customScope.value.trim()
      : !!scopePreset.value))

// ==================== 验证范围选择（goal v3 W13；§8 决策 4） ====================
// 目的基因模式开关并入范围预设：预设=某 CDS ⇔ cds_mode=true + cds_name
// （范围 = CDS + 接合区，W8 起全质粒比对不裁参考）；「全质粒」不声明 CDS；
// 「自定义」= Form scope 文本（元件名 / 数字区间 / 关键字）。预设与默认项
// 来自 parse-reference（W10 scope_presets/default_preset，默认项附 reason）。
// 用户手动选过预设后 read 增减不再自动重解析（不顶掉手动选择）；
// 换参考才重置。
const scopePresets = ref<NonNullable<SequencingReferenceParse['scope_presets']>>([])
const scopeDefault = ref<SequencingReferenceParse['default_preset']>(null)
const scopeKind = ref<'preset' | 'custom'>('preset')
const scopePreset = ref('全质粒')
const customScope = ref('')
const scopeLoading = ref(false)
const scopeError = ref('')
const scopeManual = ref(false)
const scopeLastRefName = ref('')

/** 选中的 CDS 预设 ⇔ 目的基因模式（W8 全质粒比对 + cds_target 范围） */
const cdsMode = computed(() => scopeKind.value === 'preset' && scopePreset.value !== '全质粒')

const cdsReadsKey = computed(() => reads.value.map((f) => f.name).join('\n'))

// 报告侧的 read↔CDS 关系（匹配引物）：目标 CDS 特征与覆盖汇总从分析结果
// 推导——伪 CDS 特征 description 以「目的基因模式」开头（见 utils/cdsMode.ts），
// 非该模式/旧记录为 null，列与汇总行自动隐藏
const cdsTargetFeature = computed(() => findCdsTarget(analysis.value?.features))
const cdsCoverageLine = computed(() => analysis.value && cdsTargetFeature.value
  ? cdsCoverageSummary(analysis.value.reads, cdsTargetFeature.value) : '')

// 参考解析请求代次防竞态：快速增删 read 时并发请求，乱序回包不得用旧
// read 名单算出的默认预设覆盖新结果
let scopePresetGen = 0

async function loadScopePresets() {
  const ref = referenceFile.value
  if (!ref) return
  const gen = ++scopePresetGen
  scopeLoading.value = true
  scopeError.value = ''
  try {
    const parsed = await parseSequencingReference(ref, reads.value.map((f) => f.name))
    if (gen !== scopePresetGen) return
    scopePresets.value = parsed.scope_presets
      ?? [{ value: '全质粒', label: '全质粒', reason: '整条参考都在需测范围' }]
    scopeDefault.value = parsed.default_preset ?? null
    if (scopeDefault.value) {
      scopePreset.value = scopeDefault.value.value
      scopeKind.value = 'preset'
    }
    if (!parsed.candidates.length && !parsed.scope_presets?.length) {
      scopeError.value = parsed.note || '参考解析未得到可用范围预设'
    }
  } catch (e: any) {
    if (gen !== scopePresetGen) return
    scopePresets.value = []
    scopeDefault.value = null
    scopeError.value = formatApiError(e, '参考解析失败')
  } finally {
    if (gen === scopePresetGen) scopeLoading.value = false
  }
}

watch([() => referenceFile.value, cdsReadsKey], async ([rf]) => {
  if (!rf) {
    scopePresets.value = []
    scopeDefault.value = null
    scopeError.value = ''
    scopeManual.value = false
    scopeLastRefName.value = ''
    return
  }
  // 参考文件换人 → 预设全部重来（手动选择自然失效）
  if (rf.name !== scopeLastRefName.value) {
    scopeManual.value = false
    scopeLastRefName.value = rf.name
  }
  if (scopeManual.value && scopePreset.value) return
  await loadScopePresets()
})

// ==================== 范围重算（goal v3 W11/W13） ====================
// 结果页改范围 → POST /verdict：build_verdict 纯函数重算，不重跑比对。
// 等待返回期间沿用旧 element_verdicts/结论（本地预览），返回后整体刷新
const scopeBusy = ref(false)
const scopeBarError = ref('')
const scopeHistory = ref<unknown[]>([])

async function applyScope(text: string) {
  if (!analysis.value?.analysis_id || scopeBusy.value) return
  const aid = analysis.value.analysis_id
  scopeBusy.value = true
  scopeBarError.value = ''
  try {
    const r = await recomputeVerdict(aid, text)
    if (analysis.value?.analysis_id !== aid) return
    analysis.value = { ...analysis.value, verdict: r.verdict, conclusion: r.conclusion }
    scopeHistory.value = r.scope_history ?? []
  } catch (e: any) {
    if (analysis.value?.analysis_id === aid) scopeBarError.value = formatApiError(e, '范围重算失败')
  } finally {
    scopeBusy.value = false
  }
}

/** 结果页顶栏范围预设：新分析直接用 parse-reference 返回的预设；
 *  历史回看（无 referenceFile）时从分析结果中的 CDS / 声明元件自动派生，保证随时可切换范围 */
const effectiveScopePresets = computed(() => {
  if (scopePresets.value.length) return scopePresets.value
  const a = analysis.value
  if (!a) return []
  const out: { value: string; label: string; reason: string }[] = []
  const seen = new Set<string>()
  const addCds = (name: string, reason: string) => {
    if (!name || seen.has(name)) return
    seen.add(name)
    out.push({ value: name, label: `${name} (CDS)`, reason })
  }
  for (const el of a.verdict?.scope?.elements ?? []) {
    if (el && el !== '全质粒') addCds(el, '已声明目标元件')
  }
  const coveredCds = (a.cds_reports ?? []).filter((c) => c.coverage_status !== 'uncovered')
  for (const c of coveredCds) addCds(c.name, '覆盖中的编码区（目的基因模式）')
  if (!out.length) {
    for (const f of a.features ?? []) {
      const t = (f.type || '').toLowerCase()
      if ((t === 'cds' || t === 'gene') && f.name) addCds(f.name, '参考标注编码区')
      if (out.length >= 2) break
    }
  }
  out.push({ value: '全质粒', label: '全质粒', reason: '整条参考序列都在需测范围' })
  return out.slice(0, 4)
})

const evidenceDownloading = ref(false)
async function exportEvidenceMd() {
  const a = analysis.value
  if (!a?.analysis_id || evidenceDownloading.value) return
  evidenceDownloading.value = true
  try {
    await downloadEvidencePack(a.analysis_id, a.sample_name || '')
  } catch (e: any) {
    errorMsg.value = formatApiError(e, '证据包导出失败')
  } finally {
    evidenceDownloading.value = false
  }
}

/** 清除范围记忆（goal v3.1 X5）：DELETE /sequencing/scope-memory，
 *  成功后重算到未声明口径——与「不声明」按钮同一路径 */
async function clearScopeMemory() {
  const cur = analysis.value
  const aid = cur?.analysis_id
  const hash = cur?.verdict?.scope?.reference_hash
  if (!cur || !aid || !hash || scopeBusy.value) return
  scopeBusy.value = true
  scopeBarError.value = ''
  try {
    await deleteScopeMemory(hash)
    const r = await recomputeVerdict(aid, '')
    if (analysis.value?.analysis_id !== aid) return
    analysis.value = { ...analysis.value, verdict: r.verdict, conclusion: r.conclusion }
    scopeHistory.value = r.scope_history ?? []
  } catch (e: any) {
    if (analysis.value?.analysis_id === aid) scopeBarError.value = formatApiError(e, '清除范围记忆失败')
  } finally {
    scopeBusy.value = false
  }
}

// poly 大量缺失阈值（二期 10d）：改阈值后只重跑判定（不重新比对）
const polyBusy = ref(false)
const polyError = ref('')
async function onPolyRejudge(t: PolyThresholds) {
  if (!analysis.value?.analysis_id || polyBusy.value) return
  const aid = analysis.value.analysis_id
  polyBusy.value = true
  polyError.value = ''
  try {
    const r = await rejudgePolyThresholds(aid, t)
    if (analysis.value?.analysis_id !== aid) return
    analysis.value = { ...analysis.value, verdict: r.verdict, conclusion: r.conclusion }
  } catch (e: any) {
    if (analysis.value?.analysis_id === aid) polyError.value = formatApiError(e, '重新判定失败')
  } finally {
    polyBusy.value = false
  }
}

// 复核队列（goal v3 W14，PL §F）：确证差异/范围内缺口/未决位点——
// 一键确认留痕（by/at）并重算 verdict；「证据」复用证据包面板出峰图
const reviewBusy = ref(false)
const reviewError = ref('')
const reviewQueue = computed(() => analysis.value?.review_queue ?? [])
const reviewedCount = computed(() => analysis.value?.verdict?.reviewed_count ?? 0)

async function onReviewConfirm(refPos: number, decision: 'artifact' | 'mutation') {
  if (!analysis.value?.analysis_id || reviewBusy.value) return
  const aid = analysis.value.analysis_id
  reviewBusy.value = true
  reviewError.value = ''
  try {
    const r = await confirmReview(aid, refPos, decision)
    if (analysis.value?.analysis_id !== aid) return
    analysis.value = {
      ...analysis.value,
      verdict: r.verdict, conclusion: r.conclusion,
      review_queue: r.review_queue ?? [], review_decisions: r.review_decisions ?? [],
    }
  } catch (e: any) {
    if (analysis.value?.analysis_id === aid) reviewError.value = formatApiError(e, '确认失败')
  } finally {
    reviewBusy.value = false
  }
}

function onReviewEvidence(refPos: number) {
  packFocus.value = refPos
  packOpen.value = true
}

/** MatchMap 点击元件 → 加入/移出需测范围（goal W13）：以当前声明元件集合
 * 增删后重组 scope 文本，经 W11 重算端点生效；未声明时从全质粒转入该元件 */
function toggleFeatureScope(name: string) {
  const sc = analysis.value?.verdict?.scope
  const els = (sc?.declared ? sc.elements ?? [] : [])
  const next = els.includes(name)
    ? els.filter((x) => x !== name)
    : [...els, name]
  applyScope(next.join('; ') || '全质粒')
}

/** MatchMap 拖拽框选区间 → 追加进当前声明（与既有元件名并列，; 分隔） */
function addScopeRange([s, e]: [number, number]) {
  const sc = analysis.value?.verdict?.scope
  const parts: string[] = []
  if (sc?.declared && sc.elements?.length) parts.push(...sc.elements)
  // 已声明但无元件名（纯区间/关键字）时保留原区间文本的数字段
  else if (sc?.declared && !sc.elements?.length) {
    for (const [rs, re] of sc.ranges ?? []) parts.push(`${rs}-${re}`)
  }
  parts.push(`${s}-${e}`)
  applyScope(parts.join('; '))
}

/** 初始化峰图视口：带 verdict 的真实分析自动以 18px 舒展列宽聚焦到最高优先异常位点并叠加覆盖该位的全部双链 read；
 *  旧无 verdict 记录保持首条 read + 默认列宽（100% 兼容历史单测断言） */
function initWorkbenchSeqViz(a: SequencingAnalysis) {
  resetSeqViz()
  if (!a.reads.length) return
  const firstMixed = a.mixed_variants?.[0]?.ref_pos
  const firstBlocking = a.verdict?.blocking?.find((b) => b.ref_start)?.ref_start
  const firstVar = a.variants.find((v) => !v.cross_read_resolved && v.status !== 'rejected')?.ref_pos
  const focusPos = a.verdict ? (firstMixed || firstBlocking || firstVar || null) : null

  if (a.verdict) {
    // 真实分析：舒展列宽 18px/bp，默认展开覆盖焦点（或全部已比对）的双链 reads
    seqColW.value = 18
    const targetPos = focusPos ?? a.reads[0].ref_start
    const covering = targetPos
      ? a.reads.filter((r) => r.ref_end > 0 && r.ref_start <= targetPos && r.ref_end >= targetPos)
      : []
    const picks = covering.length ? covering : a.reads.filter((r) => r.ref_end > 0).slice(0, 4)
    const idxs = picks.length ? picks.map((r) => r.index) : [a.reads[0].index]
    visibleReads.value = idxs
    selectedReadIdx.value = idxs[0]
    for (const ri of idxs) void loadSeqTrace(ri)
    nextTick(() => {
      if (focusPos) {
        jumpToRefPosDirect(focusPos)
      } else if (a.reads[0]?.ref_start) {
        scrollToRefPos(a.reads[0].ref_start)
      }
    })
    return
  }

  visibleReads.value = [a.reads[0].index]
  selectedReadIdx.value = 0
  loadSeqTrace(a.reads[0].index)
  nextTick(() => {
    const r0 = a.reads[0]
    if (r0?.ref_start) scrollToRefPos(r0.ref_start)
  })
}

async function runAnalysis() {
  if (!referenceFile.value || !reads.value.length) return
  analyzing.value = true
  errorMsg.value = ''
  analysis.value = null
  try {
    analysis.value = await analyzeSequencingFiles(
      referenceFile.value, reads.value, minQ.value, allowDecompose.value,
      reliableZoneFormValue(reliableZone.value),
      { mode: cdsMode.value, name: cdsMode.value ? scopePreset.value : undefined },
      scopeKind.value === 'custom' ? customScope.value.trim() : ''
    )
    initWorkbenchSeqViz(analysis.value)
    emit('analyzed', analysis.value)
  } catch (e: any) {
    errorMsg.value = formatApiError(e, '分析失败')
  } finally {
    analyzing.value = false
  }
}

// ==================== 比对峰图（SnapGene 式融合视图） ====================
// 状态/交互/绘制全量迁入 composables/useSeqViz.ts（composable 接收
// analysis/errorMsg 两个 ref）；组件侧解构后模板绑定与 wrapper.vm 访问
// 路径与拆分前一致。声明须在下方 preset 的 immediate watch 之前。
const seqviz = useSeqViz({ analysis, errorMsg, workbench: true })
const {
  seqBox, seqCanvas, seqColW, traceGain, visibleReads, seqTraceLoading,
  seqInfo, activeSeqInfo, activeInspector, jumpInput, seqWrapH, seqSpacerW,
  seqViewportRange, seqHeaderMetrics, selectedReadIdx, ovDomain, ovHoverInfo, visibleRowLayouts,
  showTranslation, cdsFeatures, allAlignedShown, isDragging,
  readColor, loadSeqTrace, isReadVisible, toggleRead, toggleAllReads,
  seqZoom, seqFit, stepTraceGain, jumpToRefPos, rowLayouts, jumpToVariant,
  openReadInSeqviz, selectRead, onSeqScroll, onSeqWheel, onSeqClick,
  onSeqMouseDown, onSeqMouseMove, onSeqMouseLeave, resetSeqViz,
  scrollToRefPos,
} = seqviz
// rowLayouts/seqInfo 供测试经 wrapper.vm 访问；seqColW/traceCache/
// selRefPos/seqScrollX 亦由 composable 返回、wrapper.vm 可访问
void rowLayouts
void seqInfo

// 覆盖率条带/缺口摘要/结论分组/CDS 覆盖标签/SO 词表已迁入
// sequencing/ConclusionCards.vue（低置信折叠态经 defineModel 共享）

// ==================== 匹配简图（SnapGene 风格线性图谱） ====================
// 整块（read 箭头分道/刻度轴/参考特征/去重开关/图例）在
// sequencing/MatchMap.vue（基于通用 map/LinearMap 的额外轨道）；点击事件（open-read/jump-variant）回传父组件
// 走峰图联动。shortName 抽到 utils/seqPanelModel（简图标签/字母行芯片/
// 工具栏复选框三处共用）。

// ==================== 峰图数据加载 ====================
// readColor/峰图缓存加载/滚动缩放交互等已迁入 composables/useSeqViz.ts

// 低置信/双峰位点折叠态：结论卡（defineModel 共享）与突变表（defineModel
// 共享）用同一状态——总览里展开 → 突变表同步展开。须在 preset 的 immediate
// watch 之前声明，watch 里退出回看时会复位这两个状态
const showLowConf = ref(false)
const showMixedDetail = ref(false)
// 共识导出默认只取实测覆盖区（状态留在父组件，ConsensusCard 经 defineModel 共享）
const coveredOnly = ref(true)

// 历史回看：注入已完成分析后直接展示（immediate 覆盖挂载时即带 preset 的场景）
watch(() => props.preset, (p) => {
  if (p) {
    analysis.value = p
    errorMsg.value = ''
    initWorkbenchSeqViz(p)
  } else {
    // 退出历史回看：清空上次注入的分析状态，避免面板残留旧结果造成误读
    analysis.value = null
    errorMsg.value = ''
    resetSeqViz()
    showLowConf.value = false
    showMixedDetail.value = false
  }
}, { immediate: true })

// 低置信/差异明细过滤与置信度徽章悬停说明已迁入
// 证据包面板（goal T22）：点击差异表「证据包」或复核队列「证据」打开多 read 堆叠小图；
// 点击差异行本身直接平滑定位主峰图，避免全屏遮罩打断峰图浏览
const packFocus = ref<number | null>(null)
const packOpen = ref(false)
function onVariantJump(v: { ref_pos: number }) {
  jumpToVariant(v as never)
}
function openEvidenceAt(pos: number) {
  if (!pos) return
  packFocus.value = pos
  packOpen.value = true
}
function jumpToRefPosDirect(pos: number) {
  if (!pos) return
  jumpToVariant({ ref_pos: pos } as never)
}

// 有分析结果时默认折叠上传区（v-show 保持 DOM 挂载，随时一键展开换文件）
const uploadExpanded = ref(false)
// 底部二级工程明细抽屉（v-show 保持 DOM 挂载与所有单测兼容，平时只展开当前选中项，消除长瀑布流）
const activeDrawer = ref<DrawerKey>(null)
function selectScopePreset(val: string) {
  scopeKind.value = 'preset'
  scopePreset.value = val
  scopeManual.value = true
}

watch(analysis, (val) => {
  if (val) {
    uploadExpanded.value = false
    const hasDiffs = (val.variants?.length ?? 0) > 0
      || (val.unresolved_sites?.length ?? 0) > 0
      || (val.mixed_variants?.length ?? 0) > 0
    activeDrawer.value = hasDiffs ? 'variants' : null
  }
}, { immediate: true })

// 工作台顶部验收条所需结构化摘要
const STATUS_LABELS: Record<string, string> = {
  pass: '通过', fail: '失败', pending: '待定', mixed: '疑似混合',
  partial: '部分验证', insufficient: '证据不足', failed_reads: '读取失败',
}
const heroStatus = computed(() => {
  const a = analysis.value
  if (!a) return { kind: 'warn', label: '', rawStatus: '', headline: '', actionHint: '', focusPos: null as number | null }
  const first = (a.conclusion ?? '').split('\n')[0] ?? ''
  const st = a.verdict?.status ?? ''
  const kind = st === 'pass' ? 'ok' : st === 'fail' ? 'fail' : st ? 'warn'
    : first.startsWith('✓') ? 'ok' : first.startsWith('✗') ? 'fail' : 'warn'
  const label = st ? (STATUS_LABELS[st] ?? st) : (kind === 'ok' ? '通过' : kind === 'fail' ? '失败' : '需核对')
  // 提炼更符合实验验收直觉的副行建议与首个焦点坐标
  const topBlock = [...(a.verdict?.blocking ?? [])]
    .sort((x, y) => Number(!!y.fail_impact) - Number(!!x.fail_impact))[0]
  const focusPos = a.mixed_variants?.[0]?.ref_pos ?? topBlock?.ref_start ?? null
  const actionHint = topBlock
    ? `首要关注：${topBlock.detail}${topBlock.action ? ' → ' + topBlock.action : ''}`
    : (a.verdict?.scope?.reason || `引擎：${a.engine}`)
  return { kind, label, rawStatus: st, headline: first, actionHint, focusPos }
})
const heroCdsStats = computed(() => {
  const list = (analysis.value?.cds_reports ?? []).filter((c) => c.coverage_status !== 'uncovered')
  if (!list.length) return null
  const ok = list.filter((c) => c.protein_identical === true).length
  return { total: list.length, ok }
})
const heroCoveredRange = computed(() => {
  const rs = analysis.value?.coverage_ranges ?? []
  if (!rs.length) return ''
  if (rs.length === 1) return `${rs[0][0]}–${rs[0][1]}`
  return `${rs[0][0]}–${rs[rs.length - 1][1]} (${rs.length}段)`
})
const meanReadQ = computed(() => {
  const rs = analysis.value?.reads ?? []
  if (!rs.length) return null
  const avg = rs.reduce((s, r) => s + (r.mean_q || 0), 0) / rs.length
  return avg.toFixed(1)
})
const variantBadgeCount = computed(() => {
  const a = analysis.value
  if (!a) return 0
  const posSet = new Set<number>()
  for (const v of a.variants ?? []) {
    if (!v.cross_read_resolved && v.status !== 'rejected') posSet.add(v.ref_pos)
  }
  for (const s of a.unresolved_sites ?? []) if (s.ref_pos) posSet.add(s.ref_pos)
  for (const m of a.mixed_variants ?? []) if (m.ref_pos) posSet.add(m.ref_pos)
  return posSet.size
})
const quickJumpSites = computed(() => {
  const a = analysis.value
  if (!a) return [] as { pos: number; label: string; kind: 'mixed' | 'site' | 'variant' }[]
  const seen = new Set<number>()
  const out: { pos: number; label: string; kind: 'mixed' | 'site' | 'variant' }[] = []
  for (const m of a.mixed_variants ?? []) {
    if (!m.ref_pos || seen.has(m.ref_pos)) continue
    seen.add(m.ref_pos)
    out.push({ pos: m.ref_pos, label: `${m.ref_pos} 双峰`, kind: 'mixed' })
  }
  for (const s of a.unresolved_sites ?? []) {
    if (!s.ref_pos || seen.has(s.ref_pos)) continue
    seen.add(s.ref_pos)
    out.push({ pos: s.ref_pos, label: `${s.ref_pos} 未决`, kind: 'site' })
  }
  for (const v of a.variants ?? []) {
    if (!v.ref_pos || v.cross_read_resolved || v.status === 'rejected' || seen.has(v.ref_pos)) continue
    seen.add(v.ref_pos)
    const chg = v.type === 'substitution' ? `${v.ref_base}>${v.alt_base}` : v.type === 'insertion' ? 'ins' : 'del'
    out.push({ pos: v.ref_pos, label: `${v.ref_pos} ${chg}`, kind: 'variant' })
  }
  return out.slice(0, 6)
})

// sequencing/VariantTable.vue（showLowConf 经 defineModel 共享）

// —— 峰图融合视图的其余逻辑（CHANNEL_COLORS/READ_COLORS/loadSeqTrace/
//    toggleRead/scrollTo/jump/selectRead/rowLayouts/交互事件/composeSeqInfo/
//    绘制 drawSeq 全家/重绘 watch/resize 生命周期）全部迁入
//    composables/useSeqViz.ts，本文件只保留模板用到的解构绑定 ——

// ==================== 共识序列 ====================
// 分段渲染（差异位高亮）与 coveredOnly 状态已迁入
// sequencing/ConsensusCard.vue（coveredOnly 经 defineModel 共享）

// 导出失败不再静默：按钮无反馈会让用户反复点击（错误同步显示在顶栏与共识抽屉）
const consensusError = ref('')

async function downloadConsensus(format: string) {
  consensusError.value = ''
  try {
    const text = await exportConsensus(analysis.value!.analysis_id, format, coveredOnly.value)
    const ext = format === 'genbank' ? 'gb' : 'fasta'
    downloadTextFile(text, `consensus.${ext}`)
  } catch (e: any) {
    consensusError.value = formatApiError(e, '共识导出失败')
  }
}
</script>

<template>
  <div class="seq-panel">
    <SequencingWorkbenchHeader
      v-if="analysis"
      :analysis="analysis"
      :upload-expanded="uploadExpanded"
      :effective-scope-presets="effectiveScopePresets"
      :scope-busy="scopeBusy"
      :scope-bar-error="scopeBarError"
      :poly-busy="polyBusy"
      :poly-error="polyError"
      :evidence-downloading="evidenceDownloading"
      :consensus-error="consensusError"
      :hero-status="heroStatus"
      :hero-cds-stats="heroCdsStats"
      :hero-covered-range="heroCoveredRange"
      :mean-read-q="meanReadQ"
      :review-queue-length="reviewQueue.length"
      :reviewed-count="reviewedCount"
      @toggle-upload="uploadExpanded = !uploadExpanded"
      @apply-scope="applyScope"
      @clear-scope-memory="clearScopeMemory"
      @poly-rejudge="onPolyRejudge"
      @download-consensus="downloadConsensus"
      @export-evidence-md="exportEvidenceMd"
      @jump-pos="jumpToRefPosDirect"
    />

    <SequencingUploadSection
      v-model:scope-kind="scopeKind"
      v-model:scope-preset="scopePreset"
      v-model:custom-scope="customScope"
      v-model:min-q="minQ"
      v-model:allow-decompose="allowDecompose"
      v-model:reliable-zone="reliableZone"
      :visible="!analysis || uploadExpanded"
      :reference-file="referenceFile"
      :reads="reads"
      :conflict-names="conflictNames"
      :replaced-auto-name="replacedAutoName"
      :ignored-names="ignoredNames"
      :scope-presets="scopePresets"
      :scope-default="scopeDefault"
      :scope-loading="scopeLoading"
      :scope-error="scopeError"
      :can-analyze="canAnalyze"
      :analyzing="analyzing"
      :error-msg="errorMsg"
      @add-files="addFiles"
      @remove-read="removeRead"
      @clear-reads="clearReads"
      @clear-reference="clearReference"
      @normalize-min-q="normalizeMinQ"
      @select-preset="selectScopePreset"
      @analyze="runAnalysis"
    />

    <template v-if="analysis">
      <!-- 宽屏双栏科研阅片工作台：左主画布（图谱 + 真实峰图 + 单行二级抽屉）| 右常驻验收栏 -->
      <div class="workbench-grid">
        <div class="workbench-main">
          <MatchMap
            v-if="analysis.reads.length"
            :reads="analysis.reads"
            :variants="analysis.variants"
            :features="analysis.features"
            :coverage-ranges="analysis.coverage_ranges"
            :reference-length="analysis.reference_length"
            :circular="analysis.circular"
            :scope="analysis.verdict?.scope ?? null"
            :expected-ranges="analysis.coverage?.expected_ranges ?? []"
            :verified-ranges="analysis.coverage?.verified_ranges ?? []"
            :coverage-gaps="analysis.coverage_gaps ?? []"
            :verdict="analysis.verdict ?? null"
            :unresolved-sites="analysis.unresolved_sites ?? []"
            :viewport-lens="seqViewportRange"
            :hide-problems-list="true"
            @open-read="openReadInSeqviz"
            @jump-variant="jumpToVariant"
            @jump-site="(s) => jumpToVariant(s as never)"
            @toggle-feature-scope="toggleFeatureScope"
            @add-scope-range="addScopeRange"
          />

          <!-- 比对峰图紧贴图谱下方 -->
          <div v-if="analysis.reads.length" class="seqviz-box">
            <div class="trace-toolbar">
              <div class="trace-head-left">
                <h4 class="section-title">比对峰图</h4>
                <div v-if="quickJumpSites.length" class="quick-jumps">
                  <button
                    v-for="s in quickJumpSites"
                    :key="`${s.kind}-${s.pos}`"
                    type="button"
                    class="jump-pill"
                    :class="s.kind"
                    @click="jumpToRefPosDirect(s.pos)"
                  >
                    ● {{ s.label }}
                  </button>
                </div>
              </div>
              <div class="seqviz-controls">
                <div class="ctrl-group" title="横向碱基密度缩放（也可 Ctrl+滚轮）">
                  <span class="ctrl-tag">X</span>
                  <button type="button" class="ctrl-btn" title="缩小" @click="seqZoom(0.8)">−</button>
                  <span class="zoom-readout mono">{{ Math.round(seqColW) }}px</span>
                  <button type="button" class="ctrl-btn" title="放大" @click="seqZoom(1.25)">＋</button>
                  <button type="button" class="ctrl-btn" title="适应全宽" @click="seqFit">适应</button>
                </div>
                <div class="ctrl-group" title="纵向峰高增益（放大观察低比例双峰次峰）">
                  <span class="ctrl-tag">峰高</span>
                  <button type="button" class="ctrl-btn" title="降低峰高" :disabled="traceGain <= 0.5" @click="stepTraceGain(-0.25)">−</button>
                  <span class="zoom-readout mono">{{ traceGain.toFixed(1) }}×</span>
                  <button type="button" class="ctrl-btn" title="提高峰高" :disabled="traceGain >= 3" @click="stepTraceGain(0.25)">＋</button>
                </div>
                <label v-if="cdsFeatures.length" class="ctrl-toggle" title="在参考序列上方显示 CDS 氨基酸翻译框">
                  <input v-model="showTranslation" type="checkbox" />翻译
                </label>
                <button
                  v-if="analysis.reads.length > 1"
                  type="button"
                  class="mini-btn"
                  :title="allAlignedShown ? '收起为仅显示当前选中 read' : '叠加显示全部已比对 read（双链峰图同列对照）'"
                  @click="toggleAllReads"
                >
                  {{ allAlignedShown ? '仅单条' : '全部叠加' }}
                </button>
                <input v-model="jumpInput" class="seqviz-jump mono" placeholder="坐标 bp" @keydown.enter="jumpToRefPos" />
                <button type="button" class="mini-btn" @click="jumpToRefPos">跳转</button>
                <details class="seqviz-help">
                  <summary title="查看峰图操作说明">?</summary>
                  <p class="seqviz-help-body">
                    拖拽顶部全景条蓝框快速定位，左键按住峰图拖动平移，滚轮左右滑动，Ctrl+滚轮缩放，调节「峰高」放大低比例次峰；反向链已自动反向互补为参考方向（峰色与碱基一致）。
                  </p>
                </details>
              </div>
            </div>

            <!-- Read 显隐药丸条 -->
            <div class="trace-reads-bar">
              <div class="seqviz-picks">
                <label
                  v-for="r in analysis.reads"
                  :key="r.index"
                  class="seqviz-pick"
                  :class="{ active: isReadVisible(r.index), selected: selectedReadIdx === r.index }"
                  :style="{ '--rc': readColor(r.index) }"
                >
                  <input type="checkbox" :checked="isReadVisible(r.index)" @change="toggleRead(r.index)" />
                  <span class="rp-dot" :style="{ background: readColor(r.index) }"></span>
                  <span class="rp-dir">{{ r.direction === '-' ? '←' : '→' }}</span>
                  <span class="rp-name">{{ shortName(r.filename) }}</span>
                  <span v-if="r.grade" class="rp-meta mono">{{ r.grade }}/Q{{ r.mean_q }}</span>
                </label>
              </div>
              <span v-if="seqTraceLoading" class="trace-loading-pill">加载峰图…</span>
            </div>

            <!-- 峰图主舞台：左侧固定轨道标牌列 + 右侧可滚动 Canvas -->
            <div class="seqviz-stage">
              <div class="seqviz-gutter">
                <div class="gt-slot gt-ov-reads" :style="{ height: seqHeaderMetrics.ovReadsCovH + 'px' }">
                  <span class="gt-title">测序 Reads</span>
                  <span class="gt-sub mono">{{ ovDomain.lo }}–{{ ovDomain.hi }}</span>
                </div>
                <div v-if="seqHeaderMetrics.ovFeatH" class="gt-slot gt-ov-feat" :style="{ height: seqHeaderMetrics.ovFeatH + 'px' }">
                  <span class="gt-feat-title">元件 / 范围</span>
                </div>
                <div class="gt-slot gt-ov-axis" :style="{ height: seqHeaderMetrics.ovAxisTotalH + 'px' }">
                  <span>刻度 / 边界</span>
                </div>
                <div class="gt-slot gt-axis" :style="{ height: seqHeaderMetrics.rulerH + 'px' }">参考坐标</div>
                <div v-if="seqHeaderMetrics.aaH" class="gt-slot gt-aa" :style="{ height: seqHeaderMetrics.aaH + 'px' }">CDS 翻译</div>
                <div class="gt-slot gt-ref" :style="{ height: seqHeaderMetrics.refH + 'px' }">参考序列</div>
                <div
                  v-for="L in visibleRowLayouts"
                  :key="L.ri"
                  class="gt-track"
                  :class="{ selected: selectedReadIdx === L.ri }"
                  :style="{ height: L.rowTotalH + 'px', '--rc': readColor(L.ri) }"
                  :title="`${analysis.reads[L.ri]?.filename}（${analysis.reads[L.ri]?.direction === '-' ? '反向互补' : '正向链'} ${analysis.reads[L.ri]?.ref_start}–${analysis.reads[L.ri]?.ref_end} bp）`"
                  @click="selectRead(L.ri)"
                >
                  <div class="gt-tr-head">
                    <span class="gt-dir" :class="analysis.reads[L.ri]?.direction === '-' ? 'rev' : 'fwd'">
                      {{ analysis.reads[L.ri]?.direction === '-' ? '←' : '→' }}
                    </span>
                    <span class="gt-rname">{{ shortName(analysis.reads[L.ri]?.filename || '') }}</span>
                    <button type="button" class="gt-hide" title="隐藏此条峰图" @click.stop="toggleRead(L.ri)">×</button>
                  </div>
                  <div class="gt-tr-meta mono">
                    <span v-if="analysis.reads[L.ri]?.grade" class="gt-grade" :class="'g-' + analysis.reads[L.ri]?.grade">
                      {{ analysis.reads[L.ri]?.grade }}
                    </span>
                    <span>Q{{ analysis.reads[L.ri]?.mean_q ?? '-' }}</span>
                  </div>
                  <div class="gt-tr-strand">
                    {{ analysis.reads[L.ri]?.direction === '-' ? '反向互补' : '正向链' }}
                  </div>
                  <div class="gt-tr-span mono">
                    {{ analysis.reads[L.ri]?.ref_start }}–{{ analysis.reads[L.ri]?.ref_end }}
                  </div>
                </div>
                <div class="gt-bottom-pad"></div>
              </div>

              <div class="seqviz-canvas-col">
                <div
                  ref="seqBox"
                  class="seqviz-wrap"
                  :class="{ dragging: isDragging }"
                  :style="{ height: seqWrapH + 'px' }"
                  @scroll="onSeqScroll"
                  @wheel="onSeqWheel"
                  @click="onSeqClick"
                  @mousedown="onSeqMouseDown"
                  @mousemove="onSeqMouseMove"
                  @mouseleave="onSeqMouseLeave"
                >
                  <div class="seqviz-spacer" :style="{ width: seqSpacerW + 'px' }"></div>
                  <canvas ref="seqCanvas" class="seqviz-canvas"></canvas>
                </div>
                <div
                  v-if="ovHoverInfo"
                  class="ov-hover-tip"
                  :style="{
                    left: Math.max(8, Math.min((seqBox?.clientWidth ?? 600) - 230, ovHoverInfo.x + 14)) + 'px',
                    top: Math.max(4, ovHoverInfo.y + 12) + 'px',
                  }"
                >
                  <div class="ov-tip-head"><b class="mono">{{ ovHoverInfo.bp }} bp</b> / {{ ovHoverInfo.zone }}</div>
                  <div v-if="ovHoverInfo.feature" class="ov-tip-line">元件：{{ ovHoverInfo.feature }}</div>
                  <div class="ov-tip-line">覆盖：{{ ovHoverInfo.reads.length ? ovHoverInfo.reads.join(' + ') : '无' }}</div>
                </div>
              </div>
            </div>

            <!-- 结构化底部仪器读数栏 -->
            <div class="seqviz-footer">
              <div v-if="activeSeqInfo" class="seqviz-info">
                <template v-if="activeInspector && !activeSeqInfo.startsWith('已选中')">
                  <span class="ins-pos mono">参考位置 {{ activeInspector.refPos }}</span>
                  <span v-if="activeInspector.refBase" class="ins-ref mono" :class="'b-' + activeInspector.refBase.toUpperCase()">
                    参考 {{ activeInspector.refBase }}
                  </span>
                  <span v-if="activeInspector.cds" class="ins-cds mono">
                    {{ activeInspector.cds.name }} c.{{ activeInspector.cds.cPos }} / aa {{ activeInspector.cds.aaIdx }}
                  </span>
                  <span
                    v-for="ir in activeInspector.reads"
                    :key="ir.ri"
                    class="ins-read"
                    :class="{ 'is-mm': ir.mismatch, 'is-mixed': !!ir.secondaryBase }"
                  >
                    <span class="ins-dot" :style="{ background: ir.color }"></span>
                    <template v-if="ir.calledBase">
                      <span class="mono">{{ ir.short }} <b :class="'b-' + ir.calledBase.toUpperCase()">{{ ir.calledBase }}</b>（Q{{ ir.q ?? '?' }}）</span>
                      <span v-if="ir.secondaryBase" class="ins-sec mono">双峰 {{ ir.secondaryBase }} {{ ir.secondaryPct }}%</span>
                      <span v-if="ir.readPos != null" class="ins-rpos mono">@{{ ir.readPos }}</span>
                      <span v-if="ir.zone === 'front'" class="ins-zone out">首端区外</span>
                      <span v-else-if="ir.zone === 'tail'" class="ins-zone out">尾端区外</span>
                      <span v-else-if="ir.zone === 'in'" class="ins-zone in">区内</span>
                    </template>
                    <template v-else>
                      <span class="ins-uncov">{{ ir.short }} 未覆盖{{ ir.insertionNearby ? '（邻近插入）' : '' }}</span>
                    </template>
                  </span>
                  <span v-if="activeInspector.variantText" class="ins-var">差异：{{ activeInspector.variantText }}</span>
                </template>
                <template v-else>{{ activeSeqInfo }}</template>
              </div>
              <p v-else class="hint compact-hint">点任意列查看各 read 在该位的碱基/质量/双峰证据；左键拖拽平移，拖拽顶部蓝框快速定位，Ctrl+滚轮缩放</p>
            </div>
          </div>

          <SequencingDetailDrawers
            v-model:active-drawer="activeDrawer"
            v-model:covered-only="coveredOnly"
            :analysis="analysis"
            :variant-badge-count="variantBadgeCount"
            :cds-target-feature="cdsTargetFeature"
            :cds-coverage-line="cdsCoverageLine"
            :consensus-error="consensusError"
            @jump-variant="onVariantJump"
            @open-evidence="openEvidenceAt"
            @open-read="openReadInSeqviz"
            @download-consensus="downloadConsensus"
          />
        </div>

        <!-- 右侧常驻实验验收栏 -->
        <aside class="workbench-rail">
          <ConclusionCards
            v-model:show-low-conf="showLowConf"
            :analysis="analysis"
            :compact-rail="true"
            @jump-pos="jumpToRefPosDirect"
            @open-evidence="openEvidenceAt"
          />

          <ReviewQueuePanel
            :queue="reviewQueue"
            :reviewed-count="reviewedCount"
            :busy="reviewBusy"
            @confirm="onReviewConfirm"
            @open-evidence="onReviewEvidence"
            @jump-pos="jumpToRefPosDirect"
          />
          <p v-if="reviewError" class="stage-note">{{ reviewError }}</p>
        </aside>
      </div>

      <EvidencePackPanel
        v-if="packOpen"
        :analysis-id="analysis.analysis_id"
        :sample-name="analysis.sample_name || ''"
        :focus-ref-pos="packFocus"
        @close="packOpen = false"
      />
    </template>
  </div>
</template>

<style scoped>
.seq-panel { display: flex; flex-direction: column; gap: 0.75rem; }
.mono { font-family: Consolas, monospace; font-variant-numeric: tabular-nums; }
.stage-note { font-size: 0.78rem; color: #B26A00; margin: 0; }

/* 宽屏双栏科研阅片工作台 */
.workbench-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 0.85rem;
  align-items: start;
}
@media (min-width: 1180px) {
  .workbench-grid {
    grid-template-columns: minmax(0, 1fr) 410px;
  }
  .workbench-rail {
    position: sticky;
    top: 0.75rem;
    max-height: calc(100vh - 1.5rem);
    overflow-y: auto;
    overscroll-behavior: contain;
    scrollbar-gutter: stable;
    scrollbar-width: thin;
    scrollbar-color: #CBD5E1 transparent;
    padding-right: 4px;
    padding-bottom: 0.5rem;
  }
  .workbench-rail::-webkit-scrollbar { width: 6px; }
  .workbench-rail::-webkit-scrollbar-track { background: transparent; }
  .workbench-rail::-webkit-scrollbar-thumb { background: #CBD5E1; border-radius: 999px; }
  .workbench-rail::-webkit-scrollbar-thumb:hover { background: #94A3B8; }
}
.workbench-main { display: flex; flex-direction: column; gap: 0.8rem; min-width: 0; }
.workbench-rail { display: flex; flex-direction: column; gap: 0.75rem; min-width: 0; }
.workbench-rail > :deep(*) { flex: 0 0 auto; }

.trace-head-left { display: flex; align-items: center; flex-wrap: wrap; gap: 0.4rem 0.6rem; }
.trace-head-left .section-title { margin: 0; font-size: 0.88rem; color: #0F172A; }
.quick-jumps { display: flex; align-items: center; flex-wrap: wrap; gap: 0.3rem; }
.jump-pill {
  border-radius: 999px; font-size: 0.72rem; padding: 0.12rem 0.55rem; cursor: pointer;
  font-family: Consolas, monospace; border: 1px solid #E2E8F0; background: #FFF; color: #334155;
  transition: background 0.12s, border-color 0.12s;
}
.jump-pill.mixed { background: #FEF2F2; border-color: #FECACA; color: #B91C1C; font-weight: 600; }
.jump-pill.site { background: #FFFBEB; border-color: #FDE68A; color: #92400E; font-weight: 600; }
.jump-pill.variant { background: #EFF6FF; border-color: #BFDBFE; color: #1D4ED8; }
.jump-pill:hover { filter: brightness(0.95); }
.seqviz-help { position: relative; font-size: 0.72rem; color: #64748B; }
.seqviz-help summary {
  cursor: pointer; list-style: none; padding: 0.12rem 0.46rem; border-radius: 6px;
  border: 1px solid #CBD5E1; background: #FFF; font-weight: 700; color: #64748B;
}
.seqviz-help-body {
  position: absolute; right: 0; top: calc(100% + 4px); z-index: 25; width: min(460px, 85vw);
  margin: 0; padding: 0.6rem 0.75rem; background: #FFF; border: 1px solid #CBD5E1; border-radius: 8px;
  box-shadow: 0 10px 26px rgba(15, 23, 42, 0.12); color: #475569; line-height: 1.5;
}
.seqviz-footer { padding: 0.45rem 0.85rem; background: #F8FAFC; border-top: 1px solid #E2E8F0; }
.compact-hint { margin: 0; font-size: 0.76rem; color: #64748B; }
.section-title { font-size: 0.95rem; margin: 0 0 0.5rem; }
.seqviz-box { background: #fff; border: 1px solid #E2E8F0; border-radius: 10px; overflow: hidden; }
.trace-toolbar {
  display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.4rem 0.6rem;
  padding: 0.5rem 0.85rem; background: #F8FAFC; border-bottom: 1px solid #E2E8F0;
}
.hint { color: #999; font-size: 0.85rem; }
.mini-btn {
  border: 1px solid #CBD5E1; background: #fff; border-radius: 4px;
  font-size: 0.76rem; padding: 0.16rem 0.52rem; cursor: pointer; margin-left: 0.2rem;
}
.mini-btn:hover { background: #F1F5F9; }

.seqviz-controls { display: flex; flex-wrap: wrap; gap: 0.35rem; align-items: center; justify-content: flex-end; }
.ctrl-group {
  display: inline-flex; align-items: center; background: #FFF; border: 1px solid #CBD5E1;
  border-radius: 6px; padding: 1px 2px; gap: 1px;
}
.ctrl-tag { font-size: 0.7rem; font-weight: 600; color: #64748B; padding: 0 4px; user-select: none; }
.ctrl-btn {
  border: none; background: transparent; color: #334155; font-size: 0.74rem;
  padding: 1px 5px; border-radius: 4px; cursor: pointer; line-height: 1.3;
}
.ctrl-btn:hover:not(:disabled) { background: #F1F5F9; color: #0F172A; }
.ctrl-btn:disabled { opacity: 0.35; cursor: not-allowed; }
.ctrl-toggle {
  display: inline-flex; align-items: center; gap: 3px; font-size: 0.75rem; color: #334155;
  padding: 0.14rem 0.48rem; background: #FFF; border: 1px solid #CBD5E1; border-radius: 6px;
  cursor: pointer; user-select: none;
}
.ctrl-toggle input { margin: 0; }
.trace-reads-bar {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.4rem;
  padding: 0.36rem 0.85rem; background: #FFF; border-bottom: 1px solid #E2E8F0;
}
.seqviz-picks { display: flex; flex-wrap: wrap; align-items: center; gap: 0.35rem; }
.seqviz-pick {
  display: inline-flex; align-items: center; gap: 4px;
  font-size: 0.74rem; color: #475569; white-space: nowrap; user-select: none; cursor: pointer;
  padding: 2px 8px; border-radius: 999px; border: 1px solid #E2E8F0; background: #F8FAFC;
  transition: all 0.12s;
}
.seqviz-pick input { margin: 0; width: 12px; height: 12px; accent-color: var(--rc, #2563EB); }
.seqviz-pick.active { background: #FFF; border-color: color-mix(in srgb, var(--rc, #2563EB) 55%, #CBD5E1); color: #0F172A; }
.seqviz-pick.selected { box-shadow: 0 0 0 1.5px var(--rc, #2563EB); font-weight: 600; }
.rp-dot { width: 7px; height: 7px; border-radius: 50%; flex: none; }
.rp-dir { font-weight: 700; font-size: 0.75rem; }
.rp-name { max-width: 150px; overflow: hidden; text-overflow: ellipsis; }
.rp-meta { font-size: 0.68rem; color: #64748B; }
.trace-loading-pill { font-size: 0.72rem; color: #2563EB; background: #EFF6FF; padding: 1px 8px; border-radius: 999px; }
.seqviz-jump {
  width: 68px; padding: 0.16rem 0.42rem; font-size: 0.75rem;
  border: 1px solid #CBD5E1; border-radius: 6px; background: #FFF;
}

.seqviz-stage { display: flex; align-items: stretch; background: #FFF; }
.seqviz-gutter {
  width: 126px; flex: none; background: #F8FAFC; border-right: 1px solid #CBD5E1;
  display: flex; flex-direction: column; user-select: none;
}
.gt-slot {
  box-sizing: border-box; padding: 0 8px; display: flex; align-items: center; justify-content: flex-end;
  font-size: 0.7rem; font-weight: 600; color: #64748B; border-bottom: 1px solid #E2E8F0;
}
.gt-slot.gt-ov-reads {
  flex-direction: column; align-items: flex-end; justify-content: center; gap: 1px;
  background: #FAFBFC; border-bottom: 1px solid #E2E8F0;
}
.gt-slot.gt-ov-feat { background: #F8FAFC; color: #312E81; border-bottom: 1px solid #E2E8F0; }
.gt-slot.gt-ov-axis { background: #F8FAFC; color: #64748B; font-size: 0.65rem; border-bottom: 5px solid #E2E8F0; }
.gt-title { font-size: 0.71rem; font-weight: 700; color: #334155; }
.gt-feat-title { font-size: 0.7rem; font-weight: 700; color: #3730A3; }
.gt-sub { font-size: 0.64rem; color: #64748B; }
.seqviz-canvas-col { flex: 1; min-width: 0; position: relative; }
.ov-hover-tip {
  position: absolute; pointer-events: none; z-index: 15;
  background: rgba(15, 23, 42, 0.92); color: #F8FAFC;
  font-size: 0.72rem; line-height: 1.45; padding: 5px 9px; border-radius: 7px;
  box-shadow: 0 8px 20px rgba(15, 23, 42, 0.22); white-space: nowrap;
}
.ov-tip-head { color: #FFF; }
.ov-tip-line { color: #CBD5E1; font-size: 0.69rem; }
.gt-slot.gt-axis { background: #FFF; border-bottom: none; }
.gt-slot.gt-aa { background: #F8FAFC; border-bottom: none; color: #475569; }
.gt-slot.gt-ref { background: #F8FAFC; color: #0F172A; font-weight: 700; border-bottom-color: #CBD5E1; }

.gt-track {
  box-sizing: border-box; padding: 7px 7px 6px 9px; border-bottom: 1px solid #E2E8F0;
  border-left: 3px solid var(--rc, #6366F1); background: #F8FAFC;
  display: flex; flex-direction: column; justify-content: center; gap: 3px; cursor: pointer;
  transition: background 0.12s;
}
.gt-track:hover { background: #F1F5F9; }
.gt-track.selected { background: #EFF6FF; }
.gt-tr-head { display: flex; align-items: center; gap: 3px; min-width: 0; }
.gt-dir { font-weight: 700; font-size: 0.76rem; flex: none; }
.gt-dir.fwd { color: #2563EB; }
.gt-dir.rev { color: #7C3AED; }
.gt-rname {
  font-size: 0.73rem; font-weight: 700; color: #0F172A; flex: 1; min-width: 0;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.gt-hide {
  border: none; background: transparent; color: #94A3B8; cursor: pointer; font-size: 0.85rem;
  line-height: 1; padding: 0 2px; opacity: 0; transition: opacity 0.12s;
}
/* U-D05/U-A14：隐藏单条峰图的按钮原本只在 hover 时出现，键盘与触屏不可见。
   按钮本身可聚焦 → 自身 :focus-visible 与轨道 focus-within 都显示；触屏常显 */
.gt-track:hover .gt-hide,
.gt-track:focus-within .gt-hide,
.gt-hide:focus-visible { opacity: 1; }
.gt-hide:hover { color: #DC2626; }
.gt-hide:focus-visible { outline: 2px solid #2563EB; outline-offset: 1px; border-radius: 3px; color: #DC2626; }
@media (hover: none), (pointer: coarse) {
  .gt-hide { opacity: 1; }
}
.gt-tr-meta { display: flex; align-items: center; gap: 5px; font-size: 0.7rem; color: #475569; }
.gt-grade { display: inline-block; padding: 0 5px; border-radius: 4px; font-weight: 700; font-size: 0.66rem; }
.gt-grade.g-A { background: #DCFCE7; color: #166534; }
.gt-grade.g-B { background: #FEF3C7; color: #92400E; }
.gt-grade.g-C { background: #FEE2E2; color: #B91C1C; }
.gt-tr-strand { font-size: 0.67rem; color: #64748B; }
.gt-tr-span { font-size: 0.66rem; color: #94A3B8; }
.gt-bottom-pad { flex: 1; min-height: 26px; background: #F8FAFC; }

.seqviz-wrap {
  flex: 1; min-width: 0;
  position: relative; overflow-x: auto; overflow-y: hidden;
  border: none; border-radius: 0; background: #fff; cursor: grab; user-select: none;
}
.seqviz-wrap.dragging { cursor: grabbing; }
.zoom-readout { font-size: 0.71rem; color: #334155; padding: 0 3px; min-width: 30px; text-align: center; }
.seqviz-spacer { position: absolute; top: 0; left: 0; height: 1px; pointer-events: none; }
.seqviz-canvas { position: sticky; left: 0; top: 0; display: block; }

.seqviz-info {
  display: flex; align-items: center; flex-wrap: wrap; gap: 0.38rem 0.55rem;
  font-size: 0.76rem; color: #334155; margin: 0;
}
.ins-pos { font-weight: 700; color: #0F172A; background: #E2E8F0; padding: 1px 7px; border-radius: 5px; }
.ins-ref { font-weight: 700; background: #FFF; border: 1px solid #CBD5E1; padding: 1px 7px; border-radius: 5px; }
.ins-cds { color: #1D4ED8; background: #EFF6FF; border: 1px solid #DBEAFE; padding: 1px 7px; border-radius: 5px; font-weight: 600; }
.ins-read {
  display: inline-flex; align-items: center; gap: 4px; padding: 1px 7px; border-radius: 5px;
  background: #FFF; border: 1px solid #E2E8F0;
}
.ins-read.is-mm { border-color: #FECACA; background: #FEF2F2; }
.ins-read.is-mixed { border-color: #FDE68A; background: #FFFBEB; }
.ins-dot { width: 6px; height: 6px; border-radius: 50%; flex: none; }
.ins-sec { color: #B45309; font-weight: 700; background: #FEF3C7; padding: 0 5px; border-radius: 4px; font-size: 0.71rem; }
.ins-rpos { color: #64748B; font-size: 0.7rem; }
.ins-zone { font-size: 0.67rem; font-weight: 600; padding: 0 4px; border-radius: 3px; }
.ins-zone.in { background: #DCFCE7; color: #166534; }
.ins-zone.out { background: #FEF3C7; color: #92400E; }
.ins-uncov { color: #94A3B8; font-size: 0.73rem; }
.ins-var { color: #B91C1C; background: #FEE2E2; padding: 1px 7px; border-radius: 5px; font-weight: 600; }
.b-A { color: #15803D; }
.b-C { color: #1D4ED8; }
.b-G { color: #1E293B; }
.b-T { color: #DC2626; }
</style>
