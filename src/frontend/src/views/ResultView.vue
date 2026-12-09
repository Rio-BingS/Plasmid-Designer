<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch, defineAsyncComponent } from 'vue'
import { useRouter } from 'vue-router'
import type { DesignResult } from '@/types'
import { getDesign, downloadGenbank, downloadPrimers, formatApiError } from '@/api'
import { splitWarning } from '@/utils/warning'
import type { MapDocument } from '@/map/types'
import { getDesignMap } from '@/map/api'
// 图谱查看器只在点"查看质粒图谱"后才需要：单独拆包
const MapViewer = defineAsyncComponent(() => import('@/map/components/MapViewer.vue'))

const props = defineProps<{
  designId: string
}>()

const router = useRouter()
const result = ref<DesignResult | null>(null)
const mapDoc = ref<MapDocument | null>(null)
const showMap = ref(false)
const mapLoading = ref(false)
const mapError = ref('')
const loading = ref(true)
const error = ref('')
// 下载失败的就近提示（替代阻塞式 alert），与图谱错误同一呈现方式
const downloadError = ref('')
// U-X22：从批量结果进入时只做纯导航返回，不携带、不恢复任何任务状态。
// 读 router.currentRoute 而非 useRoute()：现有单测会在「无 router 插件 / 只 mock useRouter」
// 的条件下挂载本页，缺 useRoute 导出的模块 mock 会直接抛错；这里全程可选链，两种环境都安全。
const fromBatch = computed(() => router?.currentRoute?.value?.query?.from === 'batch')

/**
 * 插入片段落在哪条链：后端按酶切粘端算出来的物理结果，不是排布偏好。
 * 反向插入（负链）在图上就是箭头朝左；用户填反 5'/3' 两端酶时这里会显示正链。
 */
const insertStrand = computed(() => {
  const r = result.value
  if (!r) return ''
  // 覆盖式匹配而非坐标全等：位点 ATG 充当起始密码子时后端会把 CDS 注释
  // 扩展几 bp（insert_start/end 仍是克隆坐标），全等匹配会漏掉这条特征，
  // 链向卡片静默消失。扩展只朝外扩一端，覆盖判断两种方向都成立
  const hit = (r.construct_features ?? []).find(
    (f) => (f.type || '').toUpperCase() === 'CDS'
      && f.start <= (r.insert_start ?? NaN) && f.end >= (r.insert_end ?? NaN),
  )
  if (hit?.strand === '-') return '负链（-）'
  if (hit?.strand === '+') return '正链（+）'
  return ''
})

const isGeneSynthesis = computed(() => {
  const r = result.value
  if (!r) return false
  return r.insert_source === 'gene_synthesis'
    || r.cloning_method === 'gene_synthesis'
    || (r.primers ?? []).some((p) => p.target_start != null)
})

/** 「插入方向和载体启动子相反」/「CDS 方向与启动子相反」这类告警要顶到结果最上面，别埋在页尾 */
const orientationAlert = computed(
  () => (result.value?.warnings ?? []).find(
    (w) => w.includes('插入方向和载体启动子相反') || w.includes('CDS 方向与启动子相反')
  ) ?? '',
)

function goToSequencing() {
  router.push({ path: '/sequencing', query: { mode: 'design', ref: props.designId } })
}

let pollInterval: number | null = null
let unmounted = false

function apiError(e: any): string {
  return formatApiError(e, '请求失败')
}

async function fetchResult() {
  const reqId = props.designId
  try {
    const data = await getDesign(reqId)
    if (unmounted || props.designId !== reqId) return
    result.value = data

    if (data.status === 'pending' || data.status === 'running') {
      if (!pollInterval && !unmounted) {
        pollInterval = window.setInterval(fetchResult, 2000)
      }
    } else if (pollInterval) {
      clearInterval(pollInterval)
      pollInterval = null
    }

    loading.value = false
  } catch (e: any) {
    if (unmounted || props.designId !== reqId) return
    error.value = apiError(e)
    loading.value = false
    if (pollInterval) {
      clearInterval(pollInterval)
      pollInterval = null
    }
  }
}

async function handleDownloadGenbank() {
  downloadError.value = ''
  try {
    await downloadGenbank(props.designId)
  } catch (e: any) {
    downloadError.value = '下载失败: ' + apiError(e)
  }
}

async function handleDownloadPrimers() {
  downloadError.value = ''
  try {
    await downloadPrimers(props.designId)
  } catch (e: any) {
    downloadError.value = '下载失败: ' + apiError(e)
  }
}

// ===== 引物复制 =====
const copiedName = ref('')

function copyText(text: string) {
  const fallback = () => {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    try { document.execCommand('copy') } catch { /* 忽略 */ }
    document.body.removeChild(ta)
  }
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(text).catch(fallback)
  } else {
    fallback()
  }
}

function primerRowText(p: any): string {
  return `${p.name}\t${p.full_sequence || p.sequence}`
}

function copyPrimer(p: any) {
  copyText(primerRowText(p))
  copiedName.value = p.name
  setTimeout(() => { if (copiedName.value === p.name) copiedName.value = '' }, 1200)
}

function copyAllPrimers() {
  const primers = result.value?.primers || []
  copyText(primers.map(primerRowText).join('\n'))
  copiedName.value = '__all__'
  setTimeout(() => { if (copiedName.value === '__all__') copiedName.value = '' }, 1200)
}

function formatSequence(seq: string): string {
  if (!seq) return ''
  const lines = []
  for (let i = 0; i < seq.length; i += 60) {
    const chunk = seq.substring(i, i + 60)
    const groups = chunk.match(/.{1,10}/g)
    lines.push((groups || []).join(' '))
  }
  return lines.join('\n')
}

// ===== 序列复制 =====
// 复制内容仍是 optimized_sequence（口径不变），只是复用 copyText 的兜底并补上成功反馈
const copiedSeq = ref(false)

function copySequence() {
  const seq = result.value?.optimized_sequence
  if (!seq) return
  copyText(seq)
  copiedSeq.value = true
  setTimeout(() => { if (copiedSeq.value) copiedSeq.value = false }, 1200)
}

async function fetchMapData() {
  mapLoading.value = true
  mapError.value = ''
  try {
    mapDoc.value = await getDesignMap(props.designId)
    showMap.value = true
  } catch (e: any) {
    mapError.value = `图谱加载失败：${apiError(e)}`
  } finally {
    mapLoading.value = false
  }
}

function goAnalyze() {
  const seq = result.value?.optimized_sequence || result.value?.input_sequence || ''
  router.push({ path: '/analysis', query: seq ? { sequence: seq } : {} })
}

function goRedesign() {
  router.push('/design')
}

// U-X22：回到批量页只是导航，不在批量页自动恢复/轮询任务（属非 UI 事项）
function goBackToBatch() {
  router.push('/batch')
}

// U-X19：页内分区跳转。用 button + scrollIntoView，不写 URL hash（router 未配 scrollBehavior）
function scrollToSection(id: string) {
  const el = document.getElementById(id)
  if (!el) return
  const reduceMotion =
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  el.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' })
  // 让读屏/键盘焦点跟随到目标分区（目标带 tabindex="-1"）
  if (typeof el.focus === 'function') el.focus({ preventScroll: true })
}

// 路由参数变化时组件会被复用（如批量结果页内跳转另一 design），必须重载
watch(() => props.designId, () => {
  if (pollInterval) { clearInterval(pollInterval); pollInterval = null }
  error.value = ''
  showMap.value = false
  mapDoc.value = null
  mapError.value = ''
  downloadError.value = ''
  copiedSeq.value = false
  loading.value = true
  fetchResult()
})

onMounted(() => {
  unmounted = false
  fetchResult()
})

onUnmounted(() => {
  unmounted = true
  if (pollInterval) {
    clearInterval(pollInterval)
    pollInterval = null
  }
})
</script>

<template>
  <div class="result-page">
    <div v-if="loading" class="loading">
      <div class="spinner"></div>
      <p>加载中...</p>
    </div>
    
    <div v-else-if="error" class="error-state">
      <p>{{ error }}</p>
    </div>
    
    <div v-else-if="result" class="result-content">
      <!-- 状态指示 -->
      <div class="status-card" :class="result.status">
        <div class="status-icon">
          <span v-if="result.status === 'pending'">⏳</span>
          <span v-else-if="result.status === 'running'">⚙️</span>
          <span v-else-if="result.status === 'completed'">✅</span>
          <span v-else-if="result.status === 'failed'">❌</span>
        </div>
        <div class="status-text">
          <h2>设计{{ result.status === 'completed' ? '完成' : result.status === 'failed' ? '失败' : '中' }}</h2>
          <p v-if="result.status === 'running'">正在处理序列，请稍候...</p>
          <p v-else-if="result.status === 'completed'">
            <template v-if="result.plasmid_name">质粒名称: {{ result.plasmid_name }}　</template>
            设计 ID: {{ result.design_id }}
          </p>
        </div>
      </div>

      <!-- 完成态主操作置于首屏：下载、图谱与测序验证不再埋在长页面底部 -->
      <div v-if="result.status === 'completed'" class="result-actions" role="group" aria-label="设计结果主要操作">
        <button v-if="fromBatch" class="btn btn-ghost" @click="goBackToBatch">← 返回批量任务</button>
        <button class="btn btn-primary" @click="handleDownloadGenbank">下载 GenBank 文件</button>
        <button class="btn btn-secondary" @click="handleDownloadPrimers">下载引物订单表</button>
        <button v-if="!showMap" class="btn btn-secondary" :disabled="mapLoading" @click="fetchMapData">
          {{ mapLoading ? '加载中…' : '查看质粒图谱' }}
        </button>
        <button class="btn btn-secondary" @click="goToSequencing">前往测序验证</button>
        <button class="btn btn-secondary" @click="goAnalyze">分析插入序列</button>
        <button class="btn btn-secondary" @click="goRedesign">新建设计</button>
        <p v-if="mapError" class="map-error" role="alert">{{ mapError }}</p>
        <p v-if="downloadError" class="map-error" role="alert">{{ downloadError }}</p>
      </div>

      <!-- 分区导航：长结果页的页内跳转（button + scrollIntoView，不改 URL hash） -->
      <nav v-if="result.status === 'completed'" class="section-nav" aria-label="结果分区">
        <button type="button" class="btn btn-ghost btn-small" @click="scrollToSection('result-overview')">概览</button>
        <button v-if="result.optimized_sequence || result.input_sequence" type="button" class="btn btn-ghost btn-small" @click="scrollToSection('result-sequence')">序列</button>
        <button type="button" class="btn btn-ghost btn-small" @click="scrollToSection('result-primers')">{{ isGeneSynthesis ? '寡核苷酸' : '引物' }}</button>
        <button type="button" class="btn btn-ghost btn-small" @click="scrollToSection('result-validation')">验证</button>
        <button v-if="result.clone_protocol" type="button" class="btn btn-ghost btn-small" @click="scrollToSection('result-protocol')">克隆方案</button>
        <button v-if="showMap && mapDoc" type="button" class="btn btn-ghost btn-small" @click="scrollToSection('result-map')">图谱</button>
      </nav>
      
      <!-- 加载中状态 -->
      <div v-if="result.status === 'pending' || result.status === 'running'" class="loading-state">
        <div class="spinner"></div>
        <p>正在处理设计任务...</p>
      </div>
      
      <!-- 失败状态 -->
      <div v-else-if="result.status === 'failed'" class="failed-state alert">
        <h3>错误信息</h3>
        <ul>
          <li v-for="err in result.errors" :key="err">{{ err }}</li>
        </ul>
        <!-- 失败态必须给出路：单条设计回到表单（草稿仍在）；批量项只回批量页，不承诺参数已恢复 -->
        <div class="failed-actions">
          <button v-if="!fromBatch" class="btn btn-primary" @click="goRedesign">返回修改</button>
          <button v-else class="btn btn-primary" @click="goBackToBatch">返回批量任务</button>
        </div>
      </div>
      
      <!-- 完成状态 -->
      <div v-else class="completed-state">
        <!-- 插入方向告警：5'/3' 两端酶填反时只有这里能看出来 -->
        <div v-if="orientationAlert" class="orientation-alert">
          <strong>⚠️ 插入方向需要核对</strong>
          <p>{{ orientationAlert }}</p>
        </div>

        <!-- 优化结果 -->
        <div id="result-overview" tabindex="-1" class="result-section">
          <h2>优化结果</h2>
          <div class="metrics-grid">
            <div class="metric-card">
              <span class="metric-label">CAI 值</span>
              <span class="metric-value">{{ result.cai?.toFixed(3) || 'N/A' }}</span>
            </div>
            <div class="metric-card">
              <span class="metric-label">GC 含量</span>
              <span class="metric-value">{{ result.gc_content?.toFixed(1) || 'N/A' }}%</span>
            </div>
            <div v-if="result.cpb != null" class="metric-card" title="密码子对偏倚（Codon Pair Bias，相邻有义双密码子 CPS 均值；>0 表示富集宿主偏好密码子对）">
              <span class="metric-label">密码子对偏好 (CPB)</span>
              <span class="metric-value">{{ (result.cpb >= 0 ? '+' : '') + result.cpb.toFixed(3) }}</span>
            </div>
            <div class="metric-card">
              <span class="metric-label">构建体长度</span>
              <span class="metric-value">{{ result.final_length?.toLocaleString() || 'N/A' }} bp</span>
            </div>
            <div v-if="result.insert_start && result.insert_end" class="metric-card">
              <span class="metric-label">插入区间</span>
              <span class="metric-value">{{ result.insert_start }}-{{ result.insert_end }}</span>
            </div>
            <div v-if="insertStrand" class="metric-card">
              <span class="metric-label">插入方向</span>
              <span class="metric-value">{{ insertStrand }}</span>
            </div>
          </div>
        </div>
        
            <!-- 序列显示 -->
        <div v-if="result.optimized_sequence || result.input_sequence" id="result-sequence" tabindex="-1" class="result-section">
          <h2>优化后序列</h2>
      <div class="sequence-toolbar">
        <span class="seq-length">{{ (result.optimized_sequence || result.input_sequence).length }} bp</span>
        <button class="btn btn-secondary btn-small" aria-live="polite" @click="copySequence">
          {{ copiedSeq ? '✓ 已复制' : '复制序列' }}
        </button>
      </div>
      <p v-if="result.start_codon_removed" class="seq-trim-note">
        ℹ️ 此处是<b>完整 CDS</b> 的优化序列（与输入蛋白一一对应）。构建体的起始密码子由
        载体位点提供（如 NdeI 的 CATATG），克隆用的工作序列（引物退火区、组装片段）
        已去掉开头的 ATG，比这条序列短 3 bp 属正常现象，蛋白不变。
      </p>
      <div class="sequence-display">
        {{ formatSequence(result.optimized_sequence || result.input_sequence) }}
      </div>
        </div>
        
      <!-- Sanger 测序验证（独立模块） -->
      <div v-if="result.status === 'completed'" class="result-section sequencing-entry">
        <div>
          <h2>Sanger 测序验证</h2>
          <p class="seq-entry-hint">上传 .ab1 测序文件，验证构建体序列是否与设计一致（比对、拼接、突变注释、峰图）</p>
        </div>
        <button class="btn btn-secondary" @click="goToSequencing">前往测序分析 →</button>
      </div>

      <!-- 引物信息 -->
      <div id="result-primers" tabindex="-1" class="result-section">
        <h2 v-if="isGeneSynthesis">寡核苷酸设计</h2>
        <h2 v-else>引物设计</h2>

        <div class="primers-toolbar">
          <span v-if="isGeneSynthesis" class="oligo-summary">
            共 {{ result.primers.length }} 条寡核苷酸（正反链交替重叠组装）
          </span>
          <span v-else class="oligo-summary">共 {{ result.primers.length }} 条引物</span>
          <button class="btn btn-secondary copy-all-btn" @click="copyAllPrimers">
            {{ copiedName === '__all__' ? '✓ 已复制' : '📋 复制全部（名称+序列）' }}
          </button>
        </div>

        <!-- 宽表统一放进横向滚动容器（键盘可聚焦滚动），兼容类名 primers-table 保留 -->
        <div class="primers-table table-scroll" tabindex="0" role="region" aria-label="引物 / 寡核苷酸表">
        <table>
          <thead>
            <tr>
              <th>名称</th>
              <th>序列</th>
              <th>长度</th>
              <th>Tm</th>
              <th>GC%</th>
              <th>备注</th>
              <th>复制</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(primer, i) in result.primers" :key="`${primer.name}-${i}`">
              <td class="name-cell">{{ primer.name }}</td>
              <td class="sequence-cell">{{ primer.full_sequence || primer.sequence }}</td>
              <td>{{ primer.length }} bp</td>
              <td>{{ primer.tm?.toFixed(1) ?? '—' }}°C</td>
              <td>{{ primer.gc_content?.toFixed(1) ?? '—' }}%</td>
              <td class="notes-cell">{{ primer.notes || '' }}</td>
              <td>
                <button
                  class="copy-row-btn"
                  :title="`复制 ${primer.name} 的名称和序列`"
                  :aria-label="`复制 ${primer.name} 的名称和序列`"
                  @click="copyPrimer(primer)"
                >{{ copiedName === primer.name ? '✓' : '📋' }}</button>
              </td>
            </tr>
          </tbody>
        </table>
        </div>
      </div>
        <!-- 验证结果 -->
        <div id="result-validation" tabindex="-1" class="result-section">
          <h2>验证结果</h2>
          <div class="validation-status" :class="{ passed: result.validation_passed }">
            <span v-if="result.validation_passed">✅ 验证通过</span>
            <span v-else>⚠️ 存在警告</span>
          </div>
          
          <div v-if="result.warnings.length" class="warnings">
            <h4>警告</h4>
            <ul>
              <!-- 摘要平铺、详细解释折叠：全句平铺过于冗长（用户反馈） -->
              <li v-for="(warn, wi) in result.warnings" :key="wi">
                <details class="warning-item">
                  <summary>⚠️ {{ splitWarning(warn).summary }}</summary>
                  <p v-if="splitWarning(warn).detail" class="warning-detail">
                    {{ splitWarning(warn).detail }}
                  </p>
                </details>
              </li>
            </ul>
          </div>
        </div>
        
        <!-- 克隆实验方案 -->
      <div v-if="result.clone_protocol" id="result-protocol" tabindex="-1" class="result-section">
        <h2>克隆实验方案</h2>
        <div class="protocol-content">
          <pre>{{ result.clone_protocol }}</pre>
        </div>
      </div>

      <!-- 质粒图谱：放在长页面末尾，加载中先占位，异步插入不再推挤上面的引物/验证区 -->
      <div v-if="mapLoading" class="result-section map-section map-placeholder" role="status">
        <p>图谱加载中…</p>
      </div>
      <div v-if="showMap && mapDoc" id="result-map" tabindex="-1" class="result-section map-section">
        <h2>质粒图谱</h2>
        <MapViewer :doc="mapDoc" />
      </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.result-page {
  max-width: var(--container-content);
  margin: 0 auto;
}

.loading,
.loading-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 18.75rem;
  gap: var(--space-4);
}

.status-card {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  margin-bottom: var(--space-8);
  padding: var(--space-6);
  border-radius: var(--radius-lg);
  background: var(--color-surface-card);
  box-shadow: var(--shadow-sm);
}

.status-card.completed {
  border-left: var(--space-1) solid var(--color-success);
}

.status-card.running {
  border-left: var(--space-1) solid var(--color-info);
}

.status-card.failed {
  border-left: var(--space-1) solid var(--color-danger);
}

.status-icon {
  font-size: var(--font-size-3xl);
}

.status-text h2 {
  margin-bottom: var(--space-1);
  font-size: var(--font-size-xl);
}

.status-text p {
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
}

.orientation-alert {
  margin-bottom: var(--space-6);
  padding: var(--space-4) var(--space-5);
  border: 1px solid var(--color-warning-border);
  border-left: var(--space-1) solid var(--color-warning);
  border-radius: var(--radius-md);
  background: var(--color-warning-bg);
  color: var(--color-warning-ink);
}

.orientation-alert strong {
  display: block;
  margin-bottom: var(--space-1);
  font-size: var(--font-size-md);
}

.orientation-alert p {
  margin: 0;
  font-size: var(--font-size-base);
  line-height: var(--line-height-base);
}

.result-section {
  margin-bottom: var(--space-6);
  padding: var(--space-6);
  border-radius: var(--radius-lg);
  background: var(--color-surface-card);
  box-shadow: var(--shadow-sm);
}

.result-section h2 {
  margin-bottom: var(--space-4);
  color: var(--color-accent);
  font-size: var(--font-size-lg);
}

.sequencing-entry {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
}

.seq-entry-hint {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
}

.metrics-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: var(--space-4);
}

.metric-card {
  display: flex;
  flex-direction: column;
  padding: var(--space-4);
  border-radius: var(--radius-md);
  background: var(--color-surface-sunken);
}

.metric-label {
  margin-bottom: var(--space-1);
  color: var(--color-text-secondary);
  font-size: var(--font-size-xs);
}

.metric-value {
  font-size: var(--font-size-2xl);
  font-weight: var(--font-weight-semibold);
}

/* U-D01/U-L12：兼容类名保留；滚动能力由全局 .table-scroll 提供，
   这里仅保留页面特有的最小宽度与表格外观。 */
.primers-table {
  width: 100%;
  max-width: 100%;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}

.primers-table table {
  width: 100%;
  min-width: 47.5rem;
  border-collapse: collapse;
}

.primers-table th,
.primers-table td {
  padding: var(--space-3);
  border-bottom: 1px solid var(--color-border-subtle);
  text-align: left;
}

.primers-table th {
  background: var(--color-surface-sunken);
  font-weight: var(--font-weight-semibold);
  white-space: nowrap;
}

/* U-D03：全局组件层已有错误卡与提示文字，这里只保留页面布局。 */
.error-state {
  padding: var(--space-12) var(--space-6);
  box-shadow: var(--shadow-sm);
  text-align: center;
}

.error-state p {
  margin: 0;
}

.sequence-cell {
  max-width: 20rem;
  min-width: 13.75rem;
  font-family: var(--font-mono);
  font-size: var(--font-size-xs);
  word-break: break-all;
}

.primers-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}

.oligo-summary {
  margin-bottom: var(--space-3);
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
}

.copy-row-btn {
  padding: var(--space-1) var(--space-2);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-sm);
  background: var(--color-surface-card);
  color: var(--color-text-primary);
  font-size: var(--font-size-sm);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
    border-color var(--duration-fast) var(--ease-standard);
}

.copy-row-btn:hover {
  background: var(--color-surface-sunken);
}

.name-cell {
  font-family: var(--font-mono);
  font-size: var(--font-size-sm);
  white-space: nowrap;
}

.sequence-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--space-3);
}

.seq-length {
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
}

.seq-trim-note {
  margin: 0 0 var(--space-3);
  padding: var(--space-2) var(--space-3);
  border-left: 3px solid var(--color-info);
  border-radius: var(--radius-xs);
  background: var(--color-surface-sunken);
  color: var(--color-text-secondary);
  font-size: var(--font-size-sm);
  line-height: var(--line-height-base);
}

.sequence-display {
  max-height: 18.75rem;
  overflow-y: auto;
  color: var(--color-text-secondary);
  font-size: var(--font-size-sm);
  line-height: var(--line-height-relaxed);
}

.validation-status {
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--color-danger-bg);
  color: var(--color-danger);
}

.validation-status.passed {
  background: var(--color-success-bg);
  color: var(--color-success);
}

.warnings {
  margin-top: var(--space-4);
}

.warnings h4 {
  margin-bottom: var(--space-2);
  font-size: var(--font-size-base);
}

.warnings ul {
  padding-left: var(--space-6);
  list-style: disc;
}

.warnings li {
  margin-bottom: var(--space-1);
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
}

.warning-item summary {
  cursor: pointer;
  list-style-position: outside;
}

.warning-item[open] summary {
  margin-bottom: var(--space-1);
}

.warning-detail {
  margin: var(--space-1) 0 var(--space-2);
  padding-left: var(--space-3);
  border-left: var(--space-1) solid var(--color-border-subtle);
  color: var(--color-text-secondary);
}

.result-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  margin-bottom: var(--space-6);
  padding: var(--space-4);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-lg);
  background: var(--color-surface-card);
  box-shadow: var(--shadow-sm);
}

.result-actions .map-error {
  flex: 1 1 100%;
  margin: 0;
}

/* 分区导航：次要权重的小按钮，不与顶部主操作争焦点 */
.section-nav {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-bottom: var(--space-6);
}

/* 页内跳转落点留出余量，标题不被上边缘贴住 */
[id^="result-"] {
  scroll-margin-top: var(--space-6);
}

/* 图谱区：加载中先占位，异步插入不推挤上方内容 */
.map-section {
  min-height: 12rem;
}

.map-placeholder {
  color: var(--color-text-secondary);
  text-align: center;
}

.map-placeholder p {
  margin: 0;
}

/* 失败态的出路：按钮与错误列表留出间距 */
.failed-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-top: var(--space-4);
}

.protocol-content {
  max-height: 31.25rem;
  overflow-y: auto;
}

.protocol-content pre {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
  line-height: var(--line-height-base);
  white-space: pre-wrap;
  word-wrap: break-word;
}

.notes-cell {
  max-width: 12.5rem;
  color: var(--color-text-secondary);
  font-size: var(--font-size-xs);
}

.map-error {
  margin-top: var(--space-2);
  color: var(--color-danger);
  font-size: var(--font-size-base);
}
</style>
