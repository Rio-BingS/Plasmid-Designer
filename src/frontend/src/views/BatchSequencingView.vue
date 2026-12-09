<script setup lang="ts">
/**
 * 批量测序分析 — 独立入口（单样品分析见 /sequencing）
 * 测序公司交付常为「Excel 信息表 + 一批 .ab1/.dna」：整个文件夹一次上传，
 * 按质粒归组（信息表引物列/质粒名，缺省时按图谱文件名包含关系）逐个跑
 * 全自动管线，一句话结论速览；详情深链到 /sequencing?history=<analysis_id>
 */
import { ref, computed } from 'vue'
import { designEnzymes, saveDesignEnzymes, normalizeEnzymes } from '@/utils/designEnzymes'
import { useRouter } from 'vue-router'
import { analyzeSequencingBatchChunked, downloadBatchSequencingReport, formatApiError, type SequencingBatchItem, type SequencingBatchResult } from '@/api'
import { UploadCancelledError, type ChunkedProgress } from '@/utils/chunkedUpload'
import { useAuthStore } from '@/stores/auth'
import ReliableZoneInputs from '@/components/sequencing/ReliableZoneInputs.vue'
import PolyThresholdInputs from '@/components/sequencing/PolyThresholdInputs.vue'
import { DEFAULT_RELIABLE_ZONE, reliableZoneFormValue, validateReliableZone, type ReliableZone } from '@/utils/reliableZone'

const router = useRouter()
const authStore = useAuthStore()

// 本账号的批量 read 上限（site-config 下发，随登录状态刷新；旧后端无此字段则不显示）
const readLimits = computed(() => authStore.siteConfig?.batch_read_limits ?? null)

// ==================== 文件导入（支持整个文件夹拖入） ====================
const files = ref<File[]>([])
const excelFile = ref<File | null>(null)
const skippedNames = ref<string[]>([])
const errorMsg = ref('')
const dragOver = ref(false)

function fileExt(name: string): string {
  const i = name.lastIndexOf('.')
  return i >= 0 ? name.slice(i + 1).toLowerCase() : ''
}

// Excel/WPS 打开表格时会留下 ~$ 开头的锁文件（按名称排序常排在正主前面，
// 选择整个文件夹会被一起选中，还可能因被占用而读不了）；连同系统垃圾文件一并跳过
const JUNK_NAMES = new Set(['desktop.ini', 'thumbs.db', '.ds_store'])

function isTempOrJunk(name: string): boolean {
  return name.startsWith('~$') || JUNK_NAMES.has(name.toLowerCase())
}

function addFiles(list: File[] | FileList | null | undefined) {
  if (!list) return
  skippedNames.value = []
  errorMsg.value = ''
  for (const f of Array.from(list)) {
    if (isTempOrJunk(f.name)) {
      skippedNames.value.push(f.name)
      continue
    }
    if (fileExt(f.name) === 'xlsx') {
      if (!excelFile.value) excelFile.value = f
      continue
    }
    files.value.push(f)
  }
}

function clearFiles() { files.value = []; skippedNames.value = [] }
function clearExcel() { excelFile.value = null; skippedNames.value = [] }

// 拖入文件夹时浏览器给的是目录句柄，需要递归枚举成 File 列表
interface FsEntry {
  isFile: boolean
  isDirectory: boolean
  file: (cb: (f: File) => void, err?: (e: unknown) => void) => void
  createReader: () => { readEntries: (cb: (entries: FsEntry[]) => void, err?: (e: unknown) => void) => void }
}

function onDrop(e: DragEvent) {
  dragOver.value = false
  const dt = e.dataTransfer
  if (!dt) return
  // webkitGetAsEntry 必须在事件处理同步阶段调用，先收集再异步遍历
  const entries: FsEntry[] = []
  const plainFiles: File[] = []
  for (const item of Array.from(dt.items || [])) {
    const entry = (item as unknown as { webkitGetAsEntry?: () => FsEntry | null }).webkitGetAsEntry?.()
    if (entry) entries.push(entry)
    else {
      const f = item.getAsFile()
      if (f) plainFiles.push(f)
    }
  }
  if (entries.length) {
    walkEntries(entries).then((fs) => addFiles(fs))
  } else {
    addFiles(dt.files)
  }
}

async function walkEntries(entries: FsEntry[]): Promise<File[]> {
  const out: File[] = []
  async function walk(entry: FsEntry) {
    if (entry.isFile) {
      const f = await new Promise<File | null>((res) => entry.file(res, () => res(null)))
      if (f) out.push(f)
    } else if (entry.isDirectory) {
      const reader = entry.createReader()
      let batch: FsEntry[] = []
      do {
        batch = await new Promise<FsEntry[]>((res) => reader.readEntries(res, () => res([])))
        for (const child of batch) await walk(child)
      } while (batch.length)
    }
  }
  for (const e of entries) await walk(e)
  return out
}

function onFilePick(e: Event) {
  addFiles((e.target as HTMLInputElement).files)
  ;(e.target as HTMLInputElement).value = ''
}
function onExcelPick(e: Event) {
  const f = (e.target as HTMLInputElement).files?.[0]
  if (f) {
    if (isTempOrJunk(f.name)) {
      skippedNames.value = [f.name]
      errorMsg.value = '所选信息表是 Excel 临时文件（~$ 开头），请选择正式的信息表 .xlsx'
    } else {
      excelFile.value = f
    }
  }
  ;(e.target as HTMLInputElement).value = ''
}

// ==================== 分析 ====================
const minQ = ref(20)
// read 可信区边界（首端硬区/灰区、尾端灰区/硬区），高级参数里可调
const reliableZone = ref<ReliableZone>({ ...DEFAULT_RELIABLE_ZONE })
// 目的基因（CDS）模式：全质粒比对，范围聚焦目标 CDS ± 30bp 接合区；缺图谱优先从本账号历史设计补全
const cdsMode = ref(false)
const cdsName = ref('')
const analyzing = ref(false)
const result = ref<SequencingBatchResult | null>(null)

function normalizeMinQ() {
  if (!Number.isFinite(minQ.value)) { minQ.value = 20; return }
  minQ.value = Math.max(0, Math.min(60, Math.round(minQ.value)))
}

const canAnalyze = computed(() => files.value.length > 0 && !analyzing.value
  && !validateReliableZone(reliableZone.value))

// Cloudflare 免费版有 100MB 请求体硬上限：文件按 ≤90 MB / ≤200 个自动切成
// 多个请求依次上传，服务器拼成一个批次再分析（整批体积上限见 site-config）
const progress = ref<ChunkedProgress | null>(null)
let controller: AbortController | null = null

const progressText = computed(() => {
  const p = progress.value
  if (!p) return ''
  if (p.phase === 'analyzing') return '上传完成，分析中…（逐样品运行，请稍候）'
  return `上传中 ${p.done}/${p.total}`
})
const progressPercent = computed(() => {
  const p = progress.value
  if (!p || !p.total) return 0
  return Math.round((p.done / p.total) * 100)
})

function cancelUpload() {
  controller?.abort()
}

const stagedSizeMB = computed(() => {
  const bytes = [...files.value, ...(excelFile.value ? [excelFile.value] : [])]
    .reduce((s, f) => s + f.size, 0)
  return (bytes / 1024 / 1024).toFixed(1)
})

// 文件被占用时（如正被 Excel 打开的表格）浏览器读不出来，XHR 会在发送阶段整体
// 失败且 axios 只报笼统的 Network Error——上传前逐个试读 1 字节，把问题文件挑
// 出来给明确提示
async function fileReadable(f: File): Promise<boolean> {
  try {
    await f.slice(0, 1).text()
    return true
  } catch {
    return false
  }
}

async function runBatch() {
  if (!files.value.length) return
  const staged = [...files.value, ...(excelFile.value ? [excelFile.value] : [])]
  const totalBytes = staged.reduce((s, f) => s + f.size, 0)
  const sessionMaxMB = readLimits.value?.session_max_mb
  if (sessionMaxMB && totalBytes > sessionMaxMB * 1024 * 1024) {
    errorMsg.value = `所选文件总体积 ${stagedSizeMB.value} MB，超过单批上限 ${sessionMaxMB} MB，请拆分为多个批次提交`
    return
  }
  analyzing.value = true
  errorMsg.value = ''
  result.value = null
  try {
    const unreadable: string[] = []
    for (const f of staged) {
      if (!(await fileReadable(f))) unreadable.push(f.name)
    }
    if (unreadable.length) {
      errorMsg.value = `这些文件无法读取（多半正被 Excel/WPS 打开占用）：${unreadable.join('、')}——请关闭占用程序后重试`
      return
    }
    controller = new AbortController()
    progress.value = null
    result.value = await analyzeSequencingBatchChunked(files.value, excelFile.value, minQ.value, {
      signal: controller.signal,
      reliableZone: reliableZoneFormValue(reliableZone.value),
      cdsOptions: cdsMode.value ? { mode: true, name: cdsName.value.trim() || undefined } : undefined,
      onProgress: (p) => { progress.value = p }
    })
    uploadOpen.value = false
    filterCls.value = 'all'
    searchQuery.value = ''
    selectedIdx.value = 0
  } catch (e: any) {
    errorMsg.value = e instanceof UploadCancelledError ? '已取消上传，服务器上的暂存文件已删除' : formatApiError(e, '批量分析失败')
  } finally {
    analyzing.value = false
    progress.value = null
    controller = null
  }
}

// ==================== 结果展示 ====================
interface Badge { label: string; cls: string }

// 徽标按 verdict.status 直查（防回潮约束 1/8：分拣只读 verdict，不猜文案）
const VERDICT_BADGE: Record<string, Badge> = {
  pass: { label: '合格', cls: 'ok' },
  fail: { label: '不合格', cls: 'bad' },
  pending: { label: '待定', cls: 'warn' },
  partial: { label: '部分验证', cls: 'warn' },
  mixed: { label: '疑似混合', cls: 'warn' },
  insufficient: { label: '无法判定', cls: 'warn' },
  failed_reads: { label: '读取失败', cls: 'warn' },
}

function itemBadge(it: SequencingBatchItem): Badge {
  if (it.status === 'failed') return { label: '失败', cls: 'bad' }
  if (it.status === 'no_reference') return { label: '缺图谱', cls: 'warn' }
  if (it.status === 'no_reads') return { label: '缺 reads', cls: 'warn' }
  if (it.status === 'not_found') return { label: '无文件', cls: 'idle' }
  // 新批次按后端下发的 verdict_status 直查；旧批次无该键时回退文案前缀
  const byVerdict = it.verdict_status ? VERDICT_BADGE[it.verdict_status] : undefined
  if (byVerdict) return byVerdict
  if (it.conclusion.startsWith('不合格')) return { label: '不合格', cls: 'bad' }
  if (it.conclusion.startsWith('合格')) return { label: '合格', cls: 'ok' }
  return { label: '已分析', cls: 'ok' }
}

const summary = computed(() => {
  const items = result.value?.items ?? []
  const n = (cls: string) => items.filter((it) => itemBadge(it).cls === cls).length
  return { ok: n('ok'), bad: n('bad'), warn: n('warn'), idle: n('idle') }
})

// 复核汇总（goal v3 W14，PL F4）：需复核 X 个样品、Y 个位点——按
// fail > read_shortfall > pending 优先级排序（表行保持上传顺序， chips
// 提供复核动线，点击跳详情）
const REVIEW_PRIO_ORDER = { fail: 0, read_shortfall: 1, pending: 2 } as const
const reviewSummary = computed(() => {
  const items = (result.value?.items ?? []).filter(
    (it) => (it.review_count ?? 0) > 0 && REVIEW_PRIO_ORDER[it.review_prio as 'fail'] !== undefined)
  const sorted = [...items].sort((a, b) =>
    (REVIEW_PRIO_ORDER[a.review_prio as 'fail'] ?? 9) - (REVIEW_PRIO_ORDER[b.review_prio as 'fail'] ?? 9))
  return { samples: sorted.length, sites: sorted.reduce((s, it) => s + (it.review_count ?? 0), 0), sorted }
})

// 克隆模式：信息表带「克隆号」列，同一质粒的每个克隆独立成行
const cloneMode = computed(() => (result.value?.items ?? []).some((it) => !!it.clone))
const hasTargetCds = computed(() => Boolean(result.value?.cds_mode || (result.value?.items ?? []).some((it) => !!it.target_cds)))
const plasmidCount = computed(() => new Set((result.value?.items ?? []).map((it) => it.plasmid)).size)

// 宽屏筛选、搜索与快速预检状态
const uploadOpen = ref(true)
const filterCls = ref<'all' | 'ok' | 'bad' | 'warn'>('all')
const searchQuery = ref('')
const selectedIdx = ref(0)

const filteredItems = computed(() => {
  const items = result.value?.items ?? []
  const q = searchQuery.value.trim().toLowerCase()
  return items.filter((it) => {
    if (filterCls.value !== 'all' && itemBadge(it).cls !== filterCls.value) return false
    if (!q) return true
    return (it.plasmid || '').toLowerCase().includes(q)
      || (it.clone || '').toLowerCase().includes(q)
      || (it.target_cds || '').toLowerCase().includes(q)
      || (it.conclusion || '').toLowerCase().includes(q)
      || (it.reference_name || '').toLowerCase().includes(q)
  })
})

const selectedItem = computed(() => filteredItems.value[selectedIdx.value] ?? filteredItems.value[0] ?? null)

function selectRow(idx: number) {
  selectedIdx.value = idx
}

function viewDetail(it: SequencingBatchItem) {
  if (!it.analysis_id) return
  router.push({ path: '/sequencing', query: { history: it.analysis_id } })
}

// 整理包：服务器按上传原始字节打包（归档副本 + 各组分析报告 + 回填信息表），
// 与分析记录一样 15 分钟后自动清理
const downloading = ref(false)
async function downloadReport() {
  if (!result.value?.batch_id || downloading.value) return
  downloading.value = true
  try {
    await downloadBatchSequencingReport(result.value.batch_id)
  } catch (e: any) {
    errorMsg.value = formatApiError(e, '整理包下载失败')
  } finally {
    downloading.value = false
  }
}
</script>

<template>
  <div class="batch-seq-page">
    <div class="page-header">
      <h1>🧬 批量测序分析</h1>
      <p class="subtitle">
        测序公司交付的「信息表 + 一批 .ab1/.dna」整个文件夹一次上传，按质粒归组逐个分析，
        一句话结论速览；单样品的峰图级核对在
        <router-link to="/sequencing" class="inline-link">测序分析</router-link> 页
      </p>
    </div>

    <!-- ① 上传（有结果后可一键收起，将首屏留给批量验收工作台） -->
    <div class="panel-card">
      <div class="ref-header">
        <span class="step-no">①</span>
        <h2>导入测序结果文件夹</h2>
        <button v-if="result" type="button" class="toggle-upload-btn" @click="uploadOpen = !uploadOpen">
          {{ uploadOpen ? '▾ 收起上传区' : '▸ 重新上传 / 调整参数' }}
        </button>
      </div>
      <div v-show="!result || uploadOpen">
      <div
        class="upload-area"
        :class="{ drag: dragOver }"
        @dragover.prevent="dragOver = true"
        @dragleave="dragOver = false"
        @drop.prevent="onDrop"
      >
        <p class="upload-hint">
          拖入<b>整个交付文件夹</b>（.ab1 测序文件 + .dna/.gb/.fasta 图谱，可多质粒混在一起）
        </p>
        <div class="upload-btns">
          <label class="upload-btn">
            选择文件
            <input type="file" multiple @change="onFilePick" hidden />
          </label>
          <label class="upload-btn secondary">
            选择文件夹
            <input type="file" multiple webkitdirectory @change="onFilePick" hidden />
          </label>
          <label class="upload-btn secondary">
            {{ excelFile ? '更换信息表' : '信息表（可选）' }}
            <input type="file" accept=".xlsx" @change="onExcelPick" hidden />
          </label>
        </div>
        <p class="excel-note">
          信息表（.xlsx，表头含「质粒名称/测序引物/测序结果」，引物列填测序文件名，多个用中英文分号分隔均可）可精确定匹归组；
          带「克隆号」列时按克隆分组——一个质粒多个克隆每行一个、独立分析（ab1 文件名 = 克隆号-引物），
          质粒名称写全名或两段式名称的任一段（如 "123-1 AB2C" 只写 "123-1" 或 "AB2C"）均可识别；
          不上传信息表时按「测序文件名包含图谱文件名」自动归组
        </p>

        <p v-if="readLimits" class="excel-note limit-note" data-testid="read-limit-note">
          本账号单批最多 {{ readLimits.max_total_reads }} 条 read（每组最多 {{ readLimits.max_reads_per_group }} 条），
          文件会自动分批上传<template v-if="readLimits.session_max_mb">（单批总体积上限 {{ readLimits.session_max_mb }} MB）</template>；
          read 数超出请拆分批次或联系管理员调整
        </p>
        <div v-if="files.length || excelFile" class="staged">
          <p class="staged-line">
            <span>测序/图谱文件 × {{ files.length }} · 共 {{ stagedSizeMB }} MB</span>
            <span v-if="excelFile" class="file-chip ref">📊 {{ excelFile.name }}<button class="file-remove" title="移除信息表" @click="clearExcel">×</button></span>
            <button class="clear-btn" title="清空全部文件" @click="clearFiles">一键清除</button>
          </p>
          <p v-if="skippedNames.length" class="note-line muted">
            已自动跳过临时/系统文件：{{ skippedNames.slice(0, 5).join('、') }}{{ skippedNames.length > 5 ? ' 等' : '' }}
          </p>
        </div>
        <p v-else class="stage-empty">尚未选择文件</p>
        <p v-if="errorMsg" class="error-msg">{{ errorMsg }}</p>
      </div>

      <div class="cds-mode-bar" data-testid="batch-cds-mode-bar">
        <div class="cds-mode-row">
          <span class="cds-mode-title">验证范围模式：</span>
          <button type="button" class="scope-mode-pill" :class="{ active: !cdsMode }"
                  data-testid="batch-default-mode-btn" @click="cdsMode = false">
            默认（信息表范围列 / 实测区段）
          </button>
          <button type="button" class="scope-mode-pill" :class="{ active: cdsMode }"
                  data-testid="batch-cds-mode-btn" @click="cdsMode = true">
            目的基因（CDS）模式
          </button>
        </div>
        <div v-if="cdsMode" class="cds-mode-detail">
          <label class="cds-name-label">
            统一指定目的 CDS 名（可选）：
            <input v-model="cdsName" type="text" class="cds-name-input"
                   data-testid="batch-cds-name-input"
                   placeholder="留空则按各质粒名 / 图谱名 / read 名自动定位" />
          </label>
          <p class="cds-mode-hint">
            全质粒比对、不裁剪参考，判定聚焦目标 CDS ± 30 bp 接合区（信息表填写了「验证范围」列的行优先采用该列）；文件夹缺图谱时自动尝试从当前账号同名历史设计补全参考。
          </p>
        </div>
      </div>

      <details class="advanced">
        <summary>高级参数</summary>
        <label>末端修剪 Q 阈值（0-60，默认 20）<input type="number" v-model.number="minQ" min="0" max="60" @change="normalizeMinQ" /></label>
        <ReliableZoneInputs v-model="reliableZone" />
        <label>设计用酶（可选，整批共用，逗号分隔；留空各组自动推断）
          <input type="text" :value="designEnzymes" placeholder="如 EcoRI,BamHI"
                 @change="saveDesignEnzymes(normalizeEnzymes(($event.target as HTMLInputElement).value))" /></label>
      </details>
      <PolyThresholdInputs />
      <button class="analyze-btn" :disabled="!canAnalyze" @click="runBatch">
        {{ analyzing ? (progressText || '准备上传…') : '开始批量分析' }}
      </button>
      <div v-if="analyzing && progress" class="upload-progress" data-testid="upload-progress">
        <div class="progress-track"><div class="progress-bar" :style="{ width: progressPercent + '%' }" /></div>
        <span class="progress-text">{{ progressText }}</span>
        <button v-if="progress.phase === 'uploading'" class="clear-btn cancel-btn" @click="cancelUpload">取消上传</button>
      </div>
      </div>
    </div>

    <!-- ② 结果（宽屏主从验收工作台：左高密度扫描表 + 右快速预检侧栏） -->
    <template v-if="result">
      <div class="panel-card">
        <div class="ref-header">
          <span class="step-no">②</span>
          <h2>结论总览</h2>
          <span class="mode-chip">
            {{ result.clone_mode ? '信息表 · 克隆模式' : result.excel_mode ? '按信息表归组' : '按文件名归组' }}{{ result.cds_mode ? ' · 目的基因模式' : '' }}
          </span>
        </div>

        <div class="batch-toolbar">
          <div class="batch-toolbar-left">
            <p class="summary-line">
              <template v-if="cloneMode">
                共 {{ plasmidCount }} 个质粒 / {{ result.items.length }} 个克隆：
              </template>
              <template v-else>共 {{ result.items.length }} 个质粒：</template>
              <span class="count ok">合格 {{ summary.ok }}</span> ·
              <span class="count bad">不合格/失败 {{ summary.bad }}</span> ·
              <span class="count warn">待补 {{ summary.warn }}</span>
            </p>
            <div class="filter-pills">
              <button type="button" class="filter-pill" :class="{ active: filterCls === 'all' }" @click="filterCls = 'all'; selectedIdx = 0">全部 {{ result.items.length }}</button>
              <button type="button" class="filter-pill ok" :class="{ active: filterCls === 'ok' }" @click="filterCls = 'ok'; selectedIdx = 0">合格 {{ summary.ok }}</button>
              <button type="button" class="filter-pill bad" :class="{ active: filterCls === 'bad' }" @click="filterCls = 'bad'; selectedIdx = 0">不合格/失败 {{ summary.bad }}</button>
              <button type="button" class="filter-pill warn" :class="{ active: filterCls === 'warn' }" @click="filterCls = 'warn'; selectedIdx = 0">待补 {{ summary.warn }}</button>
              <input v-model="searchQuery" type="text" class="batch-search" placeholder="筛选质粒 / 克隆 / 结论…" @input="selectedIdx = 0" />
            </div>
          </div>

          <div class="report-row">
            <button v-if="result.report_ready" class="report-btn" :disabled="downloading" @click="downloadReport">
              {{ downloading ? '整理包准备中…' : '⬇ 下载整理包（按质粒归档 + 分析报告 + 回填信息表）' }}
            </button>
            <span class="report-note">整理包内是原始文件副本（未改动）+ 各组分析报告 + 整理清单；与分析记录一样 15 分钟后自动清理</span>
          </div>
        </div>

        <!-- 复核汇总（goal v3 W14，PL F4）：按 fail > 缺口 > pending 排序 -->
        <p v-if="reviewSummary.samples" class="summary-line review-line">
          需复核 {{ reviewSummary.samples }} 个样品、{{ reviewSummary.sites }} 个位点：
          <span v-for="it in reviewSummary.sorted" :key="it.analysis_id || it.plasmid"
                class="review-chip" :class="it.review_prio"
                :title="it.conclusion"
                @click="viewDetail(it)">
            {{ it.plasmid }}<template v-if="it.clone">·{{ it.clone }}</template>
            （{{ it.review_count }}）
          </span>
        </p>

        <div class="batch-workspace" v-if="result.items.length">
          <div class="batch-table-wrap">
            <table class="seq-table">
              <thead>
                <tr><th>质粒</th><th v-if="cloneMode">克隆</th><th>图谱</th><th v-if="hasTargetCds">目的基因</th><th>reads</th><th>覆盖</th><th>确证差异</th><th>一句话结论</th><th>操作</th></tr>
              </thead>
              <tbody>
                <tr v-for="(it, i) in filteredItems" :key="`${it.plasmid}-${it.clone || ''}-${i}`"
                    :class="{ 'row-selected': selectedItem === it }"
                    @click="selectRow(i)">
                  <td class="plasmid-cell">
                    <span class="badge" :class="itemBadge(it).cls">{{ itemBadge(it).label }}</span>
                    {{ it.plasmid }}
                  </td>
                  <td v-if="cloneMode" class="mono">{{ it.clone }}</td>
                  <td class="mono">
                    {{ it.reference_name || '—' }}
                    <span v-if="it.reference_from_design" class="design-rescue-tag" :title="it.reference_source || '由本账号历史设计自动补全'">设计补全</span>
                  </td>
                  <td v-if="hasTargetCds" class="mono">
                    <span v-if="it.target_cds" class="target-cds-tag">{{ it.target_cds }}</span>
                    <span v-else>—</span>
                  </td>
                  <td class="mono">{{ it.read_count }}</td>
                  <td class="cov-cell">
                    <template v-if="it.coverage_percent != null">
                      <span class="cov-bar"><span class="cov-fill" :style="{ width: Math.min(100, it.coverage_percent) + '%' }"></span></span>
                      <span class="mono">{{ it.coverage_percent }}%</span>
                    </template>
                    <span v-else>—</span>
                  </td>
                  <td class="mono">
                    {{ it.variant_count }}
                    <span v-if="it.pending_count" class="pending-note" title="低置信（疑似测序噪声）未计入结论">+{{ it.pending_count }} 待复核</span>
                  </td>
                  <td class="conclusion-cell">{{ it.conclusion }}</td>
                  <td>
                    <button v-if="it.analysis_id" class="mini-btn" @click.stop="viewDetail(it)">查看详情</button>
                    <span v-else>—</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <!-- 右侧快速预检侧栏（不离页查看完整结论与覆盖概况） -->
          <aside v-if="selectedItem" class="batch-preview-card">
            <div class="bp-head">
              <div>
                <div class="bp-sub">快速预检</div>
                <div class="bp-title mono">
                  {{ selectedItem.plasmid }}<template v-if="selectedItem.clone"> · {{ selectedItem.clone }}</template>
                </div>
              </div>
              <span class="badge" :class="itemBadge(selectedItem).cls">{{ itemBadge(selectedItem).label }}</span>
            </div>
            <div class="bp-metrics">
              <div class="bp-metric">
                <span class="bp-label">参考图谱</span>
                <span class="bp-val mono" :title="selectedItem.reference_source || undefined">
                  {{ selectedItem.reference_name || '缺失' }}<template v-if="selectedItem.reference_from_design">（设计补全）</template>
                </span>
              </div>
              <div v-if="selectedItem.target_cds" class="bp-metric">
                <span class="bp-label">目的基因（CDS）</span>
                <span class="bp-val mono">{{ selectedItem.target_cds }}</span>
              </div>
              <div class="bp-metric">
                <span class="bp-label">Reads / 覆盖</span>
                <span class="bp-val mono">{{ selectedItem.read_count }} 条 · {{ selectedItem.coverage_percent != null ? selectedItem.coverage_percent + '%' : '—' }}</span>
              </div>
              <div class="bp-metric">
                <span class="bp-label">确证差异</span>
                <span class="bp-val mono">{{ selectedItem.variant_count }} 处</span>
              </div>
              <div class="bp-metric">
                <span class="bp-label">待复核位点</span>
                <span class="bp-val mono">{{ selectedItem.review_count ?? selectedItem.pending_count ?? 0 }} 处</span>
              </div>
            </div>
            <div class="bp-conclusion">
              <div class="bp-label">诊断结论</div>
              <p class="bp-conclusion-text">{{ selectedItem.conclusion }}</p>
            </div>
            <button v-if="selectedItem.analysis_id" type="button" class="preview-open-btn" @click="viewDetail(selectedItem)">
              进入单样品阅片工作台 →
            </button>
            <p v-else class="bp-disabled-note">该条目缺少完整比对结果，无法打开单样品峰图视图</p>
          </aside>
        </div>

        <div v-if="result.unmatched.length" class="note-box">
          <p class="note-title">未匹配文件（{{ result.unmatched.length }} 个，未参与分析）</p>
          <p v-for="u in result.unmatched" :key="u.filename" class="note-line">
            {{ u.filename }} — {{ u.reason }}
          </p>
        </div>
        <p v-if="result.ignored_files.length" class="note-line muted">
          已忽略无关文件：{{ result.ignored_files.slice(0, 5).join('、') }}{{ result.ignored_files.length > 5 ? ' 等' : '' }}
        </p>
        <p class="hint">
          「查看详情」跳转到测序分析页逐碱基核对（比对校验 / 峰图 / 共识序列）；
          本地大批量处理仍可离线运行 <code>scripts/batch_sequencing_report.py</code>
        </p>
      </div>
    </template>
  </div>
</template>

<style scoped>
.batch-seq-page {
  width: 100%;
  max-width: 100%;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 0.9rem;
}

.page-header h1 { font-size: 1.3rem; margin-bottom: 0.2rem; }
.subtitle { color: var(--text-secondary, #6b7280); font-size: 0.85rem; }
.inline-link { color: var(--primary-color, #4E79C7); }

.panel-card {
  background: #fff;
  border: 1px solid var(--border-color, #E5E7EB);
  border-radius: 10px;
  padding: 0.95rem 1.15rem;
}

.ref-header { display: flex; align-items: center; gap: 0.55rem; margin-bottom: 0.75rem; }
.ref-header h2 { font-size: 1rem; margin: 0; }
.step-no { color: var(--primary-color, #4E79C7); font-weight: 700; }
.toggle-upload-btn {
  margin-left: auto; border: 1px solid #CBD5E1; background: #F8FAFC; color: #334155;
  border-radius: 6px; padding: 0.22rem 0.65rem; font-size: 0.78rem; cursor: pointer;
}
.toggle-upload-btn:hover { background: #F1F5F9; }
.mode-chip {
  margin-left: auto; font-size: 0.75rem; padding: 2px 10px; border-radius: 999px;
  background: #EDF2EE; color: #5E7A64;
}

.batch-toolbar {
  display: flex; align-items: flex-start; justify-content: space-between; flex-wrap: wrap;
  gap: 0.6rem 1rem; margin-bottom: 0.7rem; padding: 0.65rem 0.8rem;
  background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px;
}
.batch-toolbar-left { display: flex; flex-direction: column; gap: 0.45rem; }
.filter-pills { display: flex; align-items: center; flex-wrap: wrap; gap: 0.35rem; }
.filter-pill {
  border: 1px solid #CBD5E1; background: #FFF; color: #334155; border-radius: 6px;
  padding: 0.2rem 0.6rem; font-size: 0.78rem; cursor: pointer;
}
.filter-pill.active { background: #1D4ED8; border-color: #1D4ED8; color: #FFF; font-weight: 600; }
.filter-pill.ok.active { background: #15803D; border-color: #15803D; }
.filter-pill.bad.active { background: #B91C1C; border-color: #B91C1C; }
.filter-pill.warn.active { background: #B45309; border-color: #B45309; }
.batch-search {
  border: 1px solid #CBD5E1; background: #FFF; border-radius: 6px;
  padding: 0.2rem 0.55rem; font-size: 0.78rem; width: 190px;
}
.batch-search:focus:not(:focus-visible) { outline: none; border-color: #3B82F6; }

.batch-workspace {
  display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.9rem; align-items: start;
}
@media (min-width: 1180px) {
  .batch-workspace { grid-template-columns: minmax(0, 1fr) 360px; }
  .batch-preview-card { position: sticky; top: 0.75rem; }
}
.batch-table-wrap { width: 100%; overflow-x: auto; border: 1px solid #E5E7EB; border-radius: 8px; }
.seq-table tbody tr { cursor: pointer; transition: background 0.1s; }
.seq-table tbody tr:hover { background: #F8FAFC; }
.seq-table tbody tr.row-selected { background: #EFF6FF; }
.cov-cell { white-space: nowrap; }
.cov-bar {
  display: inline-block; width: 44px; height: 6px; border-radius: 999px;
  background: #E2E8F0; overflow: hidden; vertical-align: middle; margin-right: 5px;
}
.cov-fill { display: block; height: 100%; background: #2E9E44; border-radius: 999px; }

.batch-preview-card {
  background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 10px;
  padding: 0.9rem 1rem; display: flex; flex-direction: column; gap: 0.75rem;
}
.bp-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 0.5rem; border-bottom: 1px solid #E2E8F0; padding-bottom: 0.6rem; }
.bp-sub { font-size: 0.72rem; color: #64748B; }
.bp-title { font-size: 0.95rem; font-weight: 700; color: #0F172A; word-break: break-all; }
.bp-metrics { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.45rem; }
.bp-metric { background: #FFF; border: 1px solid #E2E8F0; border-radius: 6px; padding: 0.4rem 0.55rem; display: flex; flex-direction: column; gap: 2px; }
.bp-label { font-size: 0.72rem; color: #64748B; }
.bp-val { font-size: 0.8rem; font-weight: 600; color: #1E293B; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bp-conclusion { background: #FFF; border: 1px solid #E2E8F0; border-radius: 6px; padding: 0.55rem 0.65rem; }
.bp-conclusion-text { margin: 0.25rem 0 0; font-size: 0.82rem; color: #334155; line-height: 1.5; white-space: pre-wrap; }
.preview-open-btn {
  width: 100%; padding: 0.5rem 0.8rem; border: none; border-radius: 6px;
  background: #1D4ED8; color: #FFF; font-size: 0.84rem; font-weight: 600; cursor: pointer;
}
.preview-open-btn:hover { background: #1E40AF; }
.bp-disabled-note { margin: 0; font-size: 0.76rem; color: #94A3B8; text-align: center; }

.upload-area {
  border: 2px dashed var(--border-color, #ddd);
  border-radius: 10px;
  padding: 1.5rem;
  text-align: center;
}
.upload-area.drag { border-color: var(--primary-color, #45B7D1); background: rgba(69,183,209,0.05); }
.upload-hint { font-size: 0.9rem; margin-bottom: 0.75rem; }
.upload-btns { display: flex; gap: 0.6rem; justify-content: center; margin-bottom: 0.6rem; flex-wrap: wrap; }
.upload-btn {
  display: inline-block; padding: 0.5rem 1.2rem; background: var(--primary-color, #45B7D1);
  color: #fff; border-radius: 6px; cursor: pointer; font-size: 0.9rem;
}
.upload-btn.secondary { background: var(--text-secondary, #8aa0b4); }
.excel-note { font-size: 0.78rem; color: var(--text-secondary, #999); margin: 0 0 0.5rem; }

.staged { margin-top: 0.5rem; }
.staged-line { display: flex; flex-wrap: wrap; align-items: center; gap: 0.6rem; justify-content: center; font-size: 0.85rem; }
.file-chip {
  background: var(--bg-secondary, #f5f5f5); padding: 0.25rem 0.6rem; border-radius: 999px;
  font-size: 0.8rem; display: inline-flex; align-items: center; gap: 0.35rem;
}
.file-chip.ref { background: #F0FAF2; border: 1px solid #BFE5C8; }
.file-remove { border: none; background: none; cursor: pointer; font-size: 1rem; color: #c00; }
.clear-btn {
  border: 1px solid var(--border-color, #ddd); background: #fff; color: #c0392b;
  border-radius: 999px; font-size: 0.72rem; padding: 0.1rem 0.55rem; cursor: pointer;
}
.clear-btn:hover { background: #FDE8E8; border-color: #E8A5A5; }
.stage-empty { font-size: 0.85rem; color: var(--text-secondary, #999); margin: 0.25rem 0 0; }
.error-msg { color: #c0392b; font-size: 0.85rem; margin-top: 0.5rem; }

.cds-mode-bar {
  margin-top: 0.75rem; padding: 0.6rem 0.85rem; border-radius: 8px;
  background: #F8FAFC; border: 1px solid #E2E8F0;
}
.cds-mode-row { display: flex; align-items: center; flex-wrap: wrap; gap: 0.45rem; }
.cds-mode-title { font-size: 0.83rem; font-weight: 600; color: #334155; }
.scope-mode-pill {
  border: 1px solid #CBD5E1; background: #FFF; color: #475569; border-radius: 999px;
  padding: 0.22rem 0.75rem; font-size: 0.79rem; cursor: pointer; transition: all 0.15s;
}
.scope-mode-pill.active {
  background: #EFF6FF; border-color: #2563EB; color: #1D4ED8; font-weight: 600;
}
.cds-mode-detail { margin-top: 0.5rem; display: flex; flex-direction: column; gap: 0.3rem; }
.cds-name-label { display: flex; align-items: center; flex-wrap: wrap; gap: 0.45rem; font-size: 0.82rem; color: #334155; }
.cds-name-input {
  border: 1px solid #CBD5E1; border-radius: 6px; padding: 0.22rem 0.55rem;
  font-size: 0.8rem; min-width: 260px; background: #FFF;
}
.cds-mode-hint { margin: 0; font-size: 0.76rem; color: #64748B; line-height: 1.45; }
.design-rescue-tag {
  display: inline-block; margin-left: 4px; padding: 0 6px; border-radius: 4px;
  font-size: 0.7rem; background: #FEF3C7; color: #92400E; border: 1px solid #FDE68A;
}
.target-cds-tag {
  display: inline-block; padding: 1px 7px; border-radius: 5px;
  font-size: 0.76rem; font-weight: 600; color: #1D4ED8; background: #EFF6FF; border: 1px solid #DBEAFE;
}

.advanced { margin-top: 0.75rem; font-size: 0.85rem; text-align: left; display: inline-block; }
.advanced label { display: block; margin: 0.35rem 0; }
.analyze-btn {
  display: block; margin: 1rem auto 0; padding: 0.6rem 2rem; border: none;
  background: #2E9E44; color: #fff; border-radius: 6px; cursor: pointer; font-size: 1rem;
}
.analyze-btn:disabled { background: #aaa; cursor: not-allowed; }
.upload-progress {
  display: flex; align-items: center; justify-content: center; gap: 0.6rem;
  margin: 0.6rem auto 0; max-width: 32rem; font-size: 0.85rem;
}
.progress-track { flex: 1; height: 8px; background: #eee; border-radius: 999px; overflow: hidden; }
.progress-bar { height: 100%; background: #2E9E44; transition: width 0.2s; }
.progress-text { white-space: nowrap; color: var(--text-secondary, #666); }

.summary-line { font-size: 0.95rem; margin: 0 0 0.75rem; }
.count.ok { color: #2E9E44; font-weight: 600; }
.count.bad { color: #C0392B; font-weight: 600; }
.count.warn { color: #9A6D00; font-weight: 600; }

/* 复核汇总条（goal v3 W14，PL F4）：样品 chips 按优先级排序、点击跳详情 */
.review-line { font-size: 0.88rem; display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.review-chip { border: 1px solid var(--border, #ddd); border-radius: 999px;
  padding: 2px 10px; cursor: pointer; font-size: 0.8rem; }
.review-chip.fail { border-color: #C0392B; color: #C0392B; background: #FDECEA; }
.review-chip.read_shortfall { border-color: #E67E22; color: #B26A00; background: #FFF3E0; }
.review-chip.pending { border-color: #9A6D00; color: #9A6D00; background: #FFF8E1; }

.report-row { display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap; margin: 0 0 0.9rem; }
.report-btn {
  padding: 0.45rem 1.1rem; border: none; background: var(--primary-color, #4E79C7);
  color: #fff; border-radius: 6px; cursor: pointer; font-size: 0.88rem;
}
.report-btn:disabled { background: #aaa; cursor: not-allowed; }
.report-note { font-size: 0.76rem; color: var(--text-secondary, #999); }

.seq-table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
.seq-table th, .seq-table td { padding: 0.5rem 0.6rem; border-bottom: 1px solid var(--border-color, #eee); text-align: left; }
.seq-table th { background: var(--bg-secondary, #f7f7f7); }
.plasmid-cell { font-weight: 600; white-space: nowrap; }
.mono { font-family: Consolas, monospace; }
.conclusion-cell { max-width: 420px; }
.pending-note { font-size: 0.72rem; color: #9A6D00; }

.badge {
  display: inline-block; min-width: 2.4rem; text-align: center; padding: 1px 8px;
  border-radius: 999px; font-size: 0.72rem; font-weight: 400; margin-right: 4px; vertical-align: 1px;
}
.badge.ok { background: #E8F6EC; color: #2E9E44; }
.badge.bad { background: #FDE8E8; color: #C0392B; }
.badge.warn { background: #FCF3DC; color: #9A6D00; }
.badge.idle { background: #EEE; color: #777; }

.note-box { background: var(--bg-secondary, #f9f9f9); border-radius: 8px; padding: 0.6rem 0.9rem; margin-top: 0.75rem; }
.note-title { font-size: 0.8rem; font-weight: 600; color: #9A6D00; margin: 0 0 0.25rem; }
.note-line { font-size: 0.78rem; color: #888; margin: 0.1rem 0; }
.note-line.muted { margin-top: 0.5rem; }

.hint { color: #999; font-size: 0.8rem; margin-top: 0.75rem; }
.hint code { background: var(--bg-secondary, #f5f5f5); padding: 1px 5px; border-radius: 4px; }
</style>
