<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { getActivePinia } from 'pinia'
import type { VectorInfo, CodonTable, DesignVectorPayload, BatchProgress } from '@/types'
import {
  submitBatchDesign, getBatchProgress, downloadBatchResults, downloadBatchPrimers,
  parseSpreadsheetFile, downloadBatchTemplate, getBatchReport, getVectors,
  getCodonTables, getEnzymes, formatApiError, type SpreadsheetRow,
} from '@/api'
import { listBatchDesigns, deleteBatchDesign, type BatchHistorySummary } from '@/api/batch'
import { useAuthStore } from '@/stores/auth'
import BatchVectorPoolSection from '@/components/batch/BatchVectorPoolSection.vue'
import BatchSequenceInputSection, { type BatchPreviewRow } from '@/components/batch/BatchSequenceInputSection.vue'
import BatchCommonParamsSection from '@/components/batch/BatchCommonParamsSection.vue'
import BatchProgressSection from '@/components/batch/BatchProgressSection.vue'
import { parseBatchInput, validateParsed } from '@/utils/fastaParse'
import {
  loadBatchHistory, recordBatch, removeFromBatchHistory,
  storageGet, storageSet, type BatchHistoryEntry,
} from '@/utils/batchHistory'

const router = useRouter()
const authStore = getActivePinia() ? useAuthStore() : null
const isLoggedIn = computed(() => !!authStore?.isAuthenticated)

interface MergedBatchHistoryEntry extends BatchHistoryEntry {
  completed?: number
  failed?: number
  status?: string
  sequencePreview?: string[]
  fromServer?: boolean
}

// ==================== 设计模式 ====================
const MODE_KEY = 'plasmid-batch-design-mode'
const designMode = ref<'simple' | 'complex'>(
  storageGet(MODE_KEY) === 'complex' ? 'complex' : 'simple')

function setDesignMode(mode: 'simple' | 'complex') {
  designMode.value = mode
  storageSet(MODE_KEY, mode)
}

// ==================== 序列输入 ====================
const sequencesText = ref('')
const sequenceType = ref<'amino_acid' | 'dna'>('amino_acid')
const nameOverrides = ref<Record<number, string>>({})
const spreadsheetRows = ref<SpreadsheetRow[]>([])

const textRows = computed(() => {
  const rows = parseBatchInput(sequencesText.value)
  return rows.map((r, i) => ({
    ...r,
    name: nameOverrides.value[i]?.trim() || r.name,
  }))
})

const previewRows = computed<BatchPreviewRow[]>(() => [
  ...spreadsheetRows.value.map((r) => ({ ...r, fromSheet: true })),
  ...textRows.value.map((r) => ({ ...r, fromSheet: false })),
])

const parsedSequences = computed(() => previewRows.value)
const hasRowParams = computed(() =>
  previewRows.value.some((r) => r.params && Object.keys(r.params).length))
const showParamColumns = computed(() =>
  designMode.value === 'complex' && hasRowParams.value)
const sequenceCount = computed(() => parsedSequences.value.length)
const invalidRows = computed(() => parsedSequences.value
  .map((r, i) => (validateParsed(r.sequence, sequenceType.value) ? -1 : i))
  .filter((i) => i >= 0))

function onNameEdit(i: number, value: string) {
  const row = previewRows.value[i]
  if (row?.fromSheet) {
    spreadsheetRows.value[i] = { ...spreadsheetRows.value[i], name: value }
  } else {
    nameOverrides.value[i - spreadsheetRows.value.length] = value
  }
}

const isSpreadsheet = (filename: string) =>
  /\.(xlsx|xlsm|csv|tsv)$/i.test(filename)

async function onFileChange(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  try {
    if (isSpreadsheet(file.name)) {
      const res = await parseSpreadsheetFile(file, sequenceType.value)
      spreadsheetRows.value.push(...res.sequences)
    } else {
      const text = await file.text()
      const baked = textRows.value.map((r) => `>${r.name}\n${r.sequence}`).join('\n\n')
      nameOverrides.value = {}
      sequencesText.value = (baked ? baked + '\n\n' : '') + text
    }
  } catch (e: any) {
    error.value = formatApiError(e, '文件读取失败')
  }
  input.value = ''
}

function removeRow(i: number) {
  const row = previewRows.value[i]
  if (!row) return
  if (row.fromSheet) {
    spreadsheetRows.value = spreadsheetRows.value.filter((_, idx) => idx !== i)
  } else {
    const idx = i - spreadsheetRows.value.length
    const remaining = textRows.value.filter((_, ridx) => ridx !== idx)
    sequencesText.value = remaining
      .map((r) => `>${r.name}\n${r.sequence}`)
      .join('\n\n')
    nameOverrides.value = {}
  }
}

function loadExamples() {
  spreadsheetRows.value = []
  nameOverrides.value = {}
  sequencesText.value = [
    '>A01-1\nMKVLWAALLTFLGCAATSGSQAPDRRNRLALASLLRLQGVSSVQIRCRDSDMNADADATIRR',
    '>A01-2\nMGVSGAVPKLFVGKTLYFSVFCFVCCFQVVSLSYAYVTLPIAVMVVCTFQQSRQGAAKIF',
    '>A01-3\nMNSLWNSTSSSFFRQIFQSIYLCLLGISSVLSQVYILSSQQNKVFQKAFYYSLLKTFQG',
  ].join('\n\n')
  sequenceType.value = 'amino_acid'
}

// ==================== 设计参数（整批统一） ====================
const vectorMode = ref<'library' | 'upload' | 'online'>('library')
const adhocVector = ref<DesignVectorPayload | null>(null)
const vectorId = ref('pET-28a')
const cloningMethod = ref<'gibson' | 'golden_gate' | 'restriction'>('gibson')
const insertSource = ref<'pcr' | 'gene_synthesis'>('pcr')
const enzyme5 = ref('BamHI')
const enzyme3 = ref('EcoRI')
const enzyme = ref('BsaI')
const gibsonLinearization = ref<'double_digest' | 'single_site' | 'custom_arms'>('double_digest')
const homologyArm5 = ref('')
const homologyArm3 = ref('')
const keepRestrictionSites = ref(true)
const insertDirection = ref<'auto' | 'reverse' | 'plus' | 'minus'>('auto')
const trimRedundantStart = ref(true)
const vectorNamePrefix = ref(false)
const excludeEnzymesText = ref('')

const availableEnzymeMap = ref<Record<string, { recognition_sequence?: string; is_type_iis?: boolean }>>({})
const enzymeMap = computed(() =>
  Object.keys(availableEnzymeMap.value).length ? availableEnzymeMap.value : {
    EcoRI: { recognition_sequence: 'GAATTC' }, BamHI: { recognition_sequence: 'GGATCC' },
    HindIII: { recognition_sequence: 'AAGCTT' }, XhoI: { recognition_sequence: 'CTCGAG' },
    NcoI: { recognition_sequence: 'CCATGG' }, SalI: { recognition_sequence: 'GTCGAC' },
  })

const goldenGateEnzymes = ref<{ name: string; recognition_sequence: string }[]>([])
const ggEnzymeMap = computed(() => {
  const out: Record<string, { recognition_sequence: string }> = {}
  for (const e of goldenGateEnzymes.value) out[e.name] = { recognition_sequence: e.recognition_sequence }
  if (Object.keys(out).length) return out
  for (const [name, meta] of Object.entries(enzymeMap.value)) {
    if (meta.is_type_iis) out[name] = { recognition_sequence: meta.recognition_sequence || '' }
  }
  return out
})

const protocolLanguage = ref<'zh' | 'en'>('zh')
const optimizeCodons = ref(true)
const targetSpecies = ref('ecoli')
const gcMin = ref(40)
const gcMax = ref(60)
const homologyArm = ref(20)
const designBackbonePrimers = ref(false)
const oligoLengthMin = ref(40)
const oligoLengthMax = ref(80)
const overlapLength = ref(20)
const isSubmitting = ref(false)
const availableVectors = ref<VectorInfo[]>([])
const codonTables = ref<CodonTable[]>([])
const batchId = ref('')
const progress = ref<BatchProgress | null>(null)
const error = ref('')
const batchReport = ref<any>(null)
const recentBatches = ref<MergedBatchHistoryEntry[]>([])
const deletingBatchId = ref('')
const confirmDeleteId = ref('')
const showFormAfterSubmit = ref(false)
const vectorPool = ref<DesignVectorPayload[]>([])

const isArmsMode = computed(() =>
  cloningMethod.value === 'gibson' && gibsonLinearization.value === 'custom_arms')

const excludeEnzymes = computed(() =>
  excludeEnzymesText.value.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean))

// ==================== 提交与轮询 ====================
let pollInterval: number | null = null
let pollFailures = 0
const MAX_POLL_FAILURES = 5

async function startPolling(id: string) {
  stopPolling()
  batchId.value = id
  showFormAfterSubmit.value = false
  pollFailures = 0
  const poll = async () => {
    try {
      const data = await getBatchProgress(id)
      if (!data || batchId.value !== id) return
      pollFailures = 0
      progress.value = data
      if (data.status === 'completed') {
        fetchBatchReport()
        if (pollInterval) { clearInterval(pollInterval); pollInterval = null }
      }
    } catch (e: any) {
      console.error('Poll error:', e)
      if (++pollFailures >= MAX_POLL_FAILURES) {
        stopPolling()
        error.value = '进度查询连续失败，请刷新页面重试'
      }
    }
  }
  poll()
  pollInterval = window.setInterval(poll, 2000)
}

function stopPolling() {
  if (pollInterval) { clearInterval(pollInterval); pollInterval = null }
}

async function handleSubmit() {
  if (sequenceCount.value === 0) { error.value = '请输入至少一个序列'; return }
  if (invalidRows.value.length) {
    error.value = `第 ${invalidRows.value.map((i) => i + 1).join('、')} 行序列含所选类型的非法字符`
    return
  }
  const needTwoEnzymes = cloningMethod.value === 'restriction'
    || (cloningMethod.value === 'gibson' && gibsonLinearization.value === 'double_digest')
  if (needTwoEnzymes) {
    if (!enzyme5.value.trim() || !enzyme3.value.trim()) {
      error.value = '请选择两个限制酶切位点'; return
    }
    if (enzyme5.value === enzyme3.value) {
      error.value = '双酶切请选择两种不同的限制酶'; return
    }
  }
  if (cloningMethod.value === 'golden_gate' && !enzyme.value.trim()) {
    error.value = '请选择 Golden Gate 使用的 Type IIS 酶'; return
  }
  const allRowsOverrideArms = designMode.value === 'complex'
    && parsedSequences.value.every((r) => !!(r.params?.homology_arm_5 && r.params?.homology_arm_3))
  if (isArmsMode.value && !allRowsOverrideArms && (!homologyArm5.value.trim() || !homologyArm3.value.trim())) {
    error.value = '自定义同源臂模式需填写两条重组臂序列'; return
  }
  const allRowsOverrideVector = designMode.value === 'complex'
    && parsedSequences.value.every((r) => !!r.params?.vector)
  if (vectorMode.value !== 'library' && !adhocVector.value && !allRowsOverrideVector) {
    error.value = vectorMode.value === 'upload'
      ? '请先上传载体文件，或切回「载体库」选择载体'
      : '请先在线导入载体，或切回「载体库」选择载体'
    return
  }
  if (designMode.value === 'complex') {
    const poolNames = new Set(vectorPool.value.map((v) => v.name))
    const missing = parsedSequences.value
      .filter((r) => r.params?.vector_source === 'inline' && r.params.vector
              && !poolNames.has(r.params.vector))
      .map((r) => r.name)
    if (missing.length) {
      error.value = `以下行引用了自己上传载体但不在载体池里：${missing.join('、')}——请先在「批量上传载体」区块上传对应文件`
      return
    }
  }
  isSubmitting.value = true
  error.value = ''
  try {
    const result = await submitBatchDesign({
      sequences: parsedSequences.value.map((r) => r.sequence),
      sequence_names: parsedSequences.value.map((r) => r.name),
      sequence_type: sequenceType.value,
      cloning_method: cloningMethod.value,
      insert_source: insertSource.value,
      optimize_codons: optimizeCodons.value,
      target_species: targetSpecies.value,
      gc_min: gcMin.value,
      gc_max: gcMax.value,
      homology_arm: homologyArm.value,
      protocol_language: protocolLanguage.value,
      oligo_length_min: oligoLengthMin.value,
      oligo_length_max: oligoLengthMax.value,
      overlap_length: overlapLength.value,
      insert_direction: insertDirection.value,
      trim_redundant_start: trimRedundantStart.value,
      vector_name_prefix: vectorNamePrefix.value,
      ...(excludeEnzymes.value.length ? { exclude_enzymes: excludeEnzymes.value } : {}),
      ...(cloningMethod.value === 'gibson' ? {
        gibson_linearization: gibsonLinearization.value,
        keep_restriction_sites: keepRestrictionSites.value,
        ...(gibsonLinearization.value === 'double_digest' ? {
          enzyme_5: enzyme5.value, enzyme_3: enzyme3.value,
        } : {}),
        ...(gibsonLinearization.value === 'custom_arms' ? {
          homology_arm_5: homologyArm5.value, homology_arm_3: homologyArm3.value,
          ...(designBackbonePrimers.value ? { design_backbone_primers: true } : {}),
        } : {}),
      } : {}),
      ...(cloningMethod.value === 'restriction' ? { enzyme_5: enzyme5.value, enzyme_3: enzyme3.value } : {}),
      ...(cloningMethod.value === 'golden_gate' ? { enzyme: enzyme.value } : {}),
      ...(vectorMode.value !== 'library' && adhocVector.value
        ? { vector: {
            id: adhocVector.value.id,
            name: adhocVector.value.name,
            sequence: adhocVector.value.sequence,
            topology: adhocVector.value.topology,
            features: adhocVector.value.features,
            source: adhocVector.value.source,
          }, vector_id: adhocVector.value.id }
        : { vector_id: vectorId.value }),
      ...(designMode.value === 'complex' && hasRowParams.value ? {
        row_params: parsedSequences.value.map((r) => r.params ?? null),
      } : {}),
      ...(designMode.value === 'complex' && vectorPool.value.length ? {
        vectors: vectorPool.value.map((v) => ({
          id: v.id, name: v.name, sequence: v.sequence,
          topology: v.topology, features: v.features, source: v.source,
        })),
      } : {}),
    })
    recordBatch({ batchId: result.batch_id, submittedAt: Date.now(), total: result.total })
    void refreshRecentBatches()
    isSubmitting.value = false
    startPolling(result.batch_id)
  } catch (e: any) { error.value = formatApiError(e, '提交失败'); isSubmitting.value = false }
}

function parseServerTimestamp(iso: string | null | undefined, fallback: number): number {
  if (!iso) return fallback
  const normalized = /[zZ]|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`
  const ts = Date.parse(normalized)
  return Number.isFinite(ts) ? ts : fallback
}

function mergeBatchHistory(
  serverItems: BatchHistorySummary[],
  localItems: BatchHistoryEntry[],
): MergedBatchHistoryEntry[] {
  const localById = new Map(localItems.map((item) => [item.batchId, item]))
  const merged = new Map<string, MergedBatchHistoryEntry>()
  for (const s of serverItems) {
    const local = localById.get(s.batch_id)
    merged.set(s.batch_id, {
      batchId: s.batch_id,
      submittedAt: parseServerTimestamp(s.created_at, local?.submittedAt ?? Date.now()),
      total: s.total,
      completed: s.completed,
      failed: s.failed,
      status: s.status,
      sequencePreview: s.sequence_preview || [],
      fromServer: true,
    })
  }
  for (const l of localItems) {
    if (!merged.has(l.batchId)) {
      merged.set(l.batchId, { ...l, fromServer: false })
    }
  }
  return Array.from(merged.values()).sort((a, b) => b.submittedAt - a.submittedAt)
}

async function refreshRecentBatches() {
  const localItems = loadBatchHistory()
  if (!isLoggedIn.value) {
    recentBatches.value = localItems
    return
  }
  if (!recentBatches.value.length && localItems.length) {
    recentBatches.value = localItems
  }
  try {
    const serverItems = await listBatchDesigns(20)
    recentBatches.value = mergeBatchHistory(serverItems, loadBatchHistory())
  } catch {
    recentBatches.value = localItems
  }
}

watch(isLoggedIn, () => {
  void refreshRecentBatches()
})

async function resumeBatch(entry: MergedBatchHistoryEntry) {
  error.value = ''
  batchReport.value = null
  progress.value = null
  await startPolling(entry.batchId)
}

async function requestDeleteHistory(entry: MergedBatchHistoryEntry) {
  // 第一次点击只进入确认态；再次点击才真正删除。
  if (confirmDeleteId.value !== entry.batchId) {
    confirmDeleteId.value = entry.batchId
    return
  }
  confirmDeleteId.value = ''
  await handleDeleteHistory(entry)
}

async function handleDeleteHistory(entry: MergedBatchHistoryEntry) {
  deletingBatchId.value = entry.batchId
  error.value = ''
  try {
    if (entry.fromServer && isLoggedIn.value) {
      await deleteBatchDesign(entry.batchId)
    }
    removeFromBatchHistory(entry.batchId)
    recentBatches.value = recentBatches.value.filter((item) => item.batchId !== entry.batchId)
  } catch (e: any) {
    if (e?.response?.status === 404) {
      removeFromBatchHistory(entry.batchId)
      recentBatches.value = recentBatches.value.filter((item) => item.batchId !== entry.batchId)
    } else {
      error.value = formatApiError(e, '删除历史任务失败')
    }
  } finally {
    deletingBatchId.value = ''
    if (confirmDeleteId.value === entry.batchId) confirmDeleteId.value = ''
  }
}

function formatBatchStatus(status?: string): string {
  if (status === 'completed') return '已完成'
  if (status === 'running') return '运行中'
  if (status === 'pending') return '排队中'
  return ''
}

onMounted(async () => {
  void refreshRecentBatches()
  try {
    try {
      const enzymeData = await getEnzymes()
      availableEnzymeMap.value = enzymeData.enzymes || {}
      goldenGateEnzymes.value = Array.isArray(enzymeData.golden_gate_enzymes) ? enzymeData.golden_gate_enzymes : []
      const ggNames = Object.keys(ggEnzymeMap.value)
      if (ggNames.length && !ggNames.includes(enzyme.value)) enzyme.value = ggNames[0]
    } catch { /* 兜底表 */ }
    availableVectors.value = await getVectors()
    if (availableVectors.value.length && !availableVectors.value.find((v) => v.id === vectorId.value)) {
      vectorId.value = availableVectors.value[0].id
    }
  } catch (e) { console.warn('Failed to load vectors:', e) }
  try { codonTables.value = await getCodonTables() } catch (e) { console.warn('Failed to load codon tables:', e) }
})

function viewResult(designId: string) {
  // 仅标记「从批量进入」供结果页显示返回入口；不携带任务状态，结果页也不据此恢复轮询
  router.push({ path: '/result/' + designId, query: batchId.value ? { from: 'batch' } : {} })
}

async function handleDownloadBatch() {
  try { await downloadBatchResults(batchId.value) }
  catch (e: any) { error.value = '下载失败: ' + (e.message || '未知错误') }
}

async function handleDownloadPrimers() {
  try { await downloadBatchPrimers(batchId.value) }
  catch (e: any) { error.value = '下载失败: ' + (e.message || '未知错误') }
}

async function handleDownloadTemplate() {
  try { await downloadBatchTemplate(designMode.value) }
  catch (e: any) { error.value = '下载失败: ' + (e.message || '未知错误') }
}

async function fetchBatchReport() {
  try { const id = batchId.value, r = await getBatchReport(id); if (batchId.value === id) batchReport.value = r }
  catch (e) { console.warn('Failed to fetch batch report:', e) }
}

function resetBatch() {
  stopPolling()
  batchId.value = ''
  progress.value = null
  batchReport.value = null
  isSubmitting.value = false
  showFormAfterSubmit.value = false
  error.value = ''
  void refreshRecentBatches()
}

onUnmounted(() => {
  stopPolling()
})
</script>

<template>
  <div class="batch-design-page">
    <h1>批量设计</h1>
    <p class="subtitle">一次提交多个序列，批量生成质粒构建方案与引物订购表</p>

    <div v-show="!batchId || showFormAfterSubmit" class="mode-section">
      <div class="mode-toggle">
        <button type="button" class="mode-btn" :class="{ active: designMode === 'simple' }"
                @click="setDesignMode('simple')">简单批量</button>
        <button type="button" class="mode-btn" :class="{ active: designMode === 'complex' }"
                @click="setDesignMode('complex')">复杂批量</button>
      </div>
      <p class="hint-text mode-hint">
        {{ designMode === 'simple'
          ? '所有序列用同一套参数（页面上设置）：粘贴或上传序列清单即可'
          : '表格参数列逐行覆盖：每条序列可各自指定载体/克隆方法/酶等（参数列留空仍用统一设置）' }}
      </p>
      <p v-if="designMode === 'simple' && hasRowParams" class="hint-text ignored-hint">
        已上传的表格含参数列：简单批量会忽略行级参数，需要每行不同参数请切换到「复杂批量」
      </p>
    </div>

    <div class="batch-form">
      <div v-if="batchId" class="active-batch-toolbar">
        <span>批量任务 {{ batchId }} 正在处理或已完成</span>
        <button type="button" class="btn btn-secondary btn-small" @click="showFormAfterSubmit = !showFormAfterSubmit">
          {{ showFormAfterSubmit ? '收起表单' : '展开表单' }}
        </button>
      </div>

      <BatchProgressSection
        v-if="progress"
        :progress="progress"
        :batch-report="batchReport"
        @view-result="viewResult"
        @download-primers="handleDownloadPrimers"
        @download-batch="handleDownloadBatch"
        @reset="resetBatch"
        @go-home="router.push('/')"
      />

      <div v-show="!batchId || showFormAfterSubmit" class="batch-form-fields">
      <BatchVectorPoolSection
        v-if="designMode === 'complex'"
        v-model="vectorPool"
        @error="error = $event"
      />

      <BatchSequenceInputSection
        v-model:sequences-text="sequencesText"
        v-model:sequence-type="sequenceType"
        :parsed-sequences="parsedSequences"
        :show-param-columns="showParamColumns"
        @file-change="onFileChange"
        @download-template="handleDownloadTemplate"
        @load-examples="loadExamples"
        @name-edit="onNameEdit"
        @remove-row="removeRow"
      />

      <BatchCommonParamsSection
        v-model:vector-mode="vectorMode"
        v-model:adhoc-vector="adhocVector"
        v-model:vector-id="vectorId"
        v-model:insert-source="insertSource"
        v-model:cloning-method="cloningMethod"
        v-model:enzyme="enzyme"
        v-model:gibson-linearization="gibsonLinearization"
        v-model:homology-arm="homologyArm"
        v-model:homology-arm5="homologyArm5"
        v-model:homology-arm3="homologyArm3"
        v-model:design-backbone-primers="designBackbonePrimers"
        v-model:keep-restriction-sites="keepRestrictionSites"
        v-model:enzyme5="enzyme5"
        v-model:enzyme3="enzyme3"
        v-model:insert-direction="insertDirection"
        v-model:target-species="targetSpecies"
        v-model:gc-min="gcMin"
        v-model:gc-max="gcMax"
        v-model:optimize-codons="optimizeCodons"
        v-model:exclude-enzymes-text="excludeEnzymesText"
        v-model:trim-redundant-start="trimRedundantStart"
        v-model:vector-name-prefix="vectorNamePrefix"
        v-model:protocol-language="protocolLanguage"
        v-model:oligo-length-min="oligoLengthMin"
        v-model:oligo-length-max="oligoLengthMax"
        v-model:overlap-length="overlapLength"
        :sequence-type="sequenceType"
        :available-vectors="availableVectors"
        :enzyme-map="enzymeMap"
        :gg-enzyme-map="ggEnzymeMap"
      />

      <div v-if="!batchId" class="submit-section">
        <div v-if="error" class="error-message">{{ error }}</div>
        <button
          type="button"
          @click="handleSubmit"
          class="btn btn-primary submit-btn"
          :disabled="isSubmitting || sequenceCount === 0 || invalidRows.length > 0"
        >
          {{ isSubmitting ? '提交中...' : `开始批量设计 (${sequenceCount} 个序列)` }}
        </button>
      </div>
      </div>

      <!-- 历史任务：提交后仍然保留在页面下方，便于回看/切换其他任务（U-X10） -->
      <div v-if="recentBatches.length" class="form-section">
        <h2>最近任务</h2>
        <p class="hint">
          {{ isLoggedIn
            ? '已同步账号服务端历史记录，跨设备可见'
            : '当前未登录：仅保存在本浏览器，登录后支持跨设备同步' }}
        </p>
        <div class="recent-list">
          <div v-for="entry in recentBatches" :key="entry.batchId" class="recent-item">
            <span class="recent-id">{{ entry.batchId }}</span>
            <span v-if="entry.status" class="recent-status" :class="`status-${entry.status}`">
              {{ formatBatchStatus(entry.status) }}
            </span>
            <span class="recent-meta">
              {{ entry.completed !== undefined
                ? `${entry.completed}/${entry.total} 完成${entry.failed ? ` (${entry.failed} 失败)` : ''}`
                : `${entry.total} 条` }}
              <template v-if="entry.sequencePreview?.length">
                / {{ entry.sequencePreview.join('、') }}
              </template>
              / {{ new Date(entry.submittedAt).toLocaleString() }}
            </span>
            <button type="button" class="btn btn-small btn-secondary" @click="resumeBatch(entry)">查看进度</button>
            <button
              type="button"
              class="btn btn-small btn-danger-outline"
              :disabled="deletingBatchId === entry.batchId"
              :aria-pressed="confirmDeleteId === entry.batchId"
              @click="requestDeleteHistory(entry)"
              @blur="confirmDeleteId = ''"
            >
              {{ deletingBatchId === entry.batchId
                ? '删除中...'
                : confirmDeleteId === entry.batchId ? '再次点击确认删除' : '删除' }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.batch-design-page {
  max-width: var(--container-content);
  margin: 0 auto;
}

h1 {
  margin-bottom: var(--space-2);
  font-size: var(--font-size-3xl);
}

.subtitle {
  margin-bottom: var(--space-8);
  color: var(--color-text-secondary);
}

.batch-form,
.batch-form-fields {
  display: flex;
  flex-direction: column;
  gap: var(--space-6);
}

.active-batch-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-lg);
  background: var(--color-surface-card);
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
}

.form-section h2 {
  margin-bottom: var(--space-4);
  color: var(--color-accent);
  font-size: var(--font-size-lg);
}

.hint {
  margin-bottom: var(--space-4);
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
}

.hint-text {
  margin-top: var(--space-1);
}

.submit-section {
  padding: var(--space-4) 0;
  text-align: center;
}

.submit-btn {
  min-width: 17.5rem;
}

.error-message {
  margin-bottom: var(--space-4);
}

.mode-section {
  padding: var(--space-4) var(--space-6);
  border-radius: var(--radius-lg);
  background: var(--color-surface-card);
  box-shadow: var(--shadow-sm);
}

.mode-toggle {
  display: inline-flex;
  overflow: hidden;
  border: 1px solid var(--color-border-strong);
  border-radius: var(--radius-md);
}

.mode-btn {
  padding: var(--space-2) var(--space-6);
  border: 0;
  background: var(--color-surface-card);
  color: var(--color-text-primary);
  font-size: var(--font-size-base);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
    color var(--duration-fast) var(--ease-standard);
}

.mode-btn.active {
  background: var(--color-accent);
  color: var(--color-on-accent);
}

.mode-hint {
  margin-top: var(--space-2);
}

.ignored-hint {
  color: var(--color-warning-ink);
}

.recent-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.recent-item {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-md);
}

.recent-id {
  font-family: var(--font-mono);
  font-size: var(--font-size-base);
}

.recent-meta {
  flex: 1;
  color: var(--color-text-secondary);
  font-size: var(--font-size-sm);
}

.recent-status {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--color-surface-sunken);
  color: var(--color-text-secondary);
  font-size: var(--font-size-xs);
}

.recent-status.status-completed {
  background: var(--color-success-bg);
  color: var(--color-success-ink);
}

.recent-status.status-running,
.recent-status.status-pending {
  background: var(--color-info-bg);
  color: var(--color-info-ink);
}
</style>
