<script setup lang="ts">
/**
 * Sanger 测序分析 — 独立模块
 * ① 上传参考序列文件（.gb/.fasta/.dna）+ .ab1（同一文件夹一起导入）一键分析
 *    从设计结果页 / 载体页跳转（?mode=design|vector&ref=ID）时自动带入参考序列
 * ② 历史分析（查看 / 删除）
 */
import { ref, computed, watch, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import {
  fetchDesignGenbankFile, fetchVectorGenbankFile,
  listSequencingAnalyses, getSequencingAnalysis, deleteSequencingAnalysis,
  batchDeleteSequencingAnalyses,
  type SequencingAnalysis, type SequencingAnalysisSummary
} from '@/api'
import SequencingPanel from '@/components/SequencingPanel.vue'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const authStore = useAuthStore()

// 权限拆分（2026-09-19）：「测序分析」与「批量测序分析」独立开关。本页是两者
// 共用的详情回看载体（批量结果深链 ?history=<id>），仅当「测序分析」开放时
// 才显示上传分析区；只有「批量测序分析」权限的用户进入时降级为只读回看
const singleAllowed = computed(() => authStore.featureAllowed('sequencing'))

// ==================== 深链预填参考序列 ====================
// 仅 ?mode=design|vector&ref=ID 时带入；无参数时清空——普通 /sequencing
// 始终是空白状态（组件被路由复用时也不残留上一次的自动参考）
const initialReference = ref<File | null>(null)
const stageError = ref('')
const staging = ref(false)

// 请求序号：响应期间路由已变化时丢弃过期结果（否则迟到的响应会把参考
// 又塞回已清空的普通页——竞态残留）
let loadSeq = 0

async function loadReferenceFromRoute() {
  const seq = ++loadSeq
  const refId = route.query.ref as string
  const mode = route.query.mode as string
  if (!refId) {
    initialReference.value = null
    stageError.value = ''
    staging.value = false
    return
  }
  staging.value = true
  stageError.value = ''
  try {
    const file = mode === 'vector'
      ? await fetchVectorGenbankFile(refId)
      : await fetchDesignGenbankFile(refId)
    if (seq !== loadSeq) return
    initialReference.value = file
  } catch {
    if (seq !== loadSeq) return
    stageError.value = '未能自动带入参考序列（可能已过期），请手动上传参考文件'
  } finally {
    if (seq === loadSeq) staging.value = false
  }
}

onMounted(() => {
  loadReferenceFromRoute()
  refreshHistory()
})

// 组件被复用（如从深链 URL 点导航回普通 /sequencing）时同步清空
watch(() => route.query.ref, () => {
  if (route.path === '/sequencing') loadReferenceFromRoute()
})

// ==================== 历史分析（支持单删 + 全选/多选批量删除） ====================
const history = ref<SequencingAnalysisSummary[]>([])
const historyLoading = ref(false)
const selectedIds = ref<string[]>([])
const batchDeleting = ref(false)
const batchDeleteProgress = ref('')

// U-X27：历史记录检索与排序（纯前端；后端列表接口没有检索/排序参数）
const historyQuery = ref('')
type HistorySortKey = 'created_at' | 'sample_name' | 'read_count' | 'coverage_percent' | 'variant_count'
// 默认不排序：保持后端列表原顺序（已是最新在前），排序只在用户点击后生效
const historySortKey = ref<HistorySortKey | ''>('')
const historySortDir = ref<'asc' | 'desc'>('desc')
const sortOptions: { key: HistorySortKey; label: string }[] = [
  { key: 'created_at', label: '时间' },
  { key: 'sample_name', label: '样品' },
  { key: 'read_count', label: 'reads' },
  { key: 'coverage_percent', label: '覆盖' },
  { key: 'variant_count', label: '差异数' },
]

const filteredHistory = computed(() => {
  const q = historyQuery.value.trim().toLowerCase()
  if (!q) return history.value
  return history.value.filter((h) =>
    [h.sample_name, h.analysis_id, h.conclusion, h.engine]
      .some((v) => String(v ?? '').toLowerCase().includes(q)))
})

const sortedHistory = computed(() => {
  const key = historySortKey.value
  if (!key) return filteredHistory.value
  const dir = historySortDir.value === 'asc' ? 1 : -1
  return [...filteredHistory.value].sort((a, b) => {
    const av = a[key] as unknown
    const bv = b[key] as unknown
    const cmp = typeof av === 'string' && typeof bv === 'string'
      ? av.localeCompare(bv as string)
      : Number(av ?? 0) - Number(bv ?? 0)
    if (cmp !== 0) return cmp * dir
    // 同值时固定按时间倒序，保证顺序稳定
    return String(b.created_at ?? '').localeCompare(String(a.created_at ?? ''))
  })
})

function toggleHistorySort(key: HistorySortKey) {
  if (historySortKey.value === key) {
    historySortDir.value = historySortDir.value === 'desc' ? 'asc' : 'desc'
  } else {
    historySortKey.value = key
    historySortDir.value = key === 'created_at' ? 'desc' : 'asc'
  }
}

function resetHistorySort() {
  historySortKey.value = ''
}

// U-X31：历史上移后默认展开，可折叠以免挡住新分析区
const historyExpanded = ref(true)

// 检索/排序只改变可见行，批量操作也必须限定在当前可见集合，
// 避免「全选」把筛选条件之外的记录静默纳入删除。
const visibleIds = computed(() => sortedHistory.value.map((h) => h.analysis_id))
const visibleSelectedIds = computed(() => {
  const visible = new Set(visibleIds.value)
  return selectedIds.value.filter((id) => visible.has(id))
})
const allSelected = computed(() =>
  visibleIds.value.length > 0 && visibleSelectedIds.value.length === visibleIds.value.length)
const someSelected = computed(() =>
  visibleSelectedIds.value.length > 0 && visibleSelectedIds.value.length < visibleIds.value.length)

function toggleSelectAll() {
  if (allSelected.value) {
    const visible = new Set(visibleIds.value)
    selectedIds.value = selectedIds.value.filter((id) => !visible.has(id))
  } else {
    selectedIds.value = [...new Set([...selectedIds.value, ...visibleIds.value])]
  }
}

function toggleSelectOne(id: string) {
  const idx = selectedIds.value.indexOf(id)
  if (idx >= 0) selectedIds.value.splice(idx, 1)
  else selectedIds.value.push(id)
}

async function refreshHistory() {
  historyLoading.value = true
  try {
    history.value = await listSequencingAnalyses()
    const valid = new Set(history.value.map((h) => h.analysis_id))
    selectedIds.value = selectedIds.value.filter((id) => valid.has(id))
  } catch {
    history.value = []
    selectedIds.value = []
  } finally {
    historyLoading.value = false
  }
}

async function viewHistory(id: string) {
  try {
    preset.value = await getSequencingAnalysis(id)
    viewingHistory.value = true
    window.scrollTo({ top: 0, behavior: 'smooth' })
  } catch (e: any) {
    alert(e.response?.data?.detail || '分析记录不存在（可能已过期）')
    refreshHistory()
  }
}

async function removeHistory(id: string) {
  if (!confirm('确定删除该分析记录？')) return
  try {
    await deleteSequencingAnalysis(id)
    selectedIds.value = selectedIds.value.filter((x) => x !== id)
    if (preset.value?.analysis_id === id) stopHistoryView()
    refreshHistory()
  } catch { /* 忽略 */ }
}

async function removeSelectedHistory() {
  const ids = [...visibleSelectedIds.value]
  if (!ids.length || batchDeleting.value) return
  if (!confirm(`确定批量删除选中的 ${ids.length} 条分析记录？删除后不可恢复。`)) return
  batchDeleting.value = true
  batchDeleteProgress.value = `删除中 (0/${ids.length})…`
  try {
    let deleted = new Set<string>()
    let failedCount = 0
    let usedFallback = false
    try {
      // 优先走后端单事务轻量批量删除接口（不占重型并发闸、不触发上传限流）
      const res = await batchDeleteSequencingAnalyses(ids)
      deleted = new Set(res.deleted_ids ?? [])
      failedCount = (res.failed ?? []).length
    } catch (e: any) {
      const status = e?.response?.status
      // 后端尚未重启加载新路由时（404/405）平滑降级为串行删除，避免并发撞 503
      if (status === 404 || status === 405 || !batchDeleteSequencingAnalyses) {
        usedFallback = true
        for (let i = 0; i < ids.length; i++) {
          batchDeleteProgress.value = `删除中 (${i + 1}/${ids.length})…`
          try {
            await deleteSequencingAnalysis(ids[i])
            deleted.add(ids[i])
          } catch {
            failedCount++
          }
        }
      } else {
        alert(e?.response?.data?.detail || '批量删除失败，请稍后重试')
        return
      }
    }
    if (preset.value?.analysis_id && deleted.has(preset.value.analysis_id)) {
      stopHistoryView()
    }
    selectedIds.value = selectedIds.value.filter((id) => !deleted.has(id))
    await refreshHistory()
    if (failedCount > 0) {
      alert(`已删除 ${deleted.size} 条记录，另有 ${failedCount} 条删除失败${usedFallback ? '（请重启后端以启用轻量批量删除）' : '（可能已过期或无权限）'}`)
    }
  } finally {
    batchDeleting.value = false
    batchDeleteProgress.value = ''
  }
}

// ==================== 面板状态（历史回看 / 新分析切换） ====================
const preset = ref<SequencingAnalysis | null>(null)
const viewingHistory = ref(false)

function stopHistoryView() {
  viewingHistory.value = false
  preset.value = null
}

function onAnalyzed() {
  viewingHistory.value = false
  preset.value = null
  refreshHistory()
}

// 批量测序页「查看详情」深链：/sequencing?history=<analysis_id> 直接载入该记录；
// 参数消失（如点导航回普通 /sequencing）时退出回看状态
watch(() => route.query.history, (hid) => {
  if (route.path !== '/sequencing') return
  if (typeof hid === 'string' && hid) {
    viewHistory(hid)
  } else if (viewingHistory.value) {
    stopHistoryView()
  }
}, { immediate: true })

function formatTime(iso: string): string {
  return (iso || '').replace('T', ' ').slice(0, 16)
}
</script>

<template>
  <div class="sequencing-page">
    <div class="page-header">
      <div class="page-header-main">
        <h1>🔬 Sanger 测序分析</h1>
        <p v-if="!viewingHistory" class="subtitle">
          拖入参考序列与 .ab1 测序文件，一键完成比对、突变判读与双链峰图核对
        </p>
      </div>
      <button v-if="viewingHistory" class="back-analysis-btn" @click="stopHistoryView">← 返回新分析</button>
    </div>

    <!-- ① 历史分析（U-X31：上移到上传区之前——先看已有记录，再决定是否重跑；可折叠） -->
    <div class="history-card">
      <div class="ref-header">
        <span class="step-no">①</span>
        <h2>历史分析</h2>
        <span v-if="history.length" class="history-count mono">共 {{ history.length }} 条</span>
        <span v-if="historyQuery.trim() && history.length" class="history-count mono">匹配 {{ sortedHistory.length }} 条</span>
        <div class="history-actions">
          <template v-if="visibleSelectedIds.length">
            <span class="sel-count">已选 {{ visibleSelectedIds.length }} 条</span>
            <button type="button" class="batch-del-btn" :disabled="batchDeleting" @click="removeSelectedHistory">
              {{ batchDeleting ? (batchDeleteProgress || '删除中…') : `批量删除 (${visibleSelectedIds.length})` }}
            </button>
            <button type="button" class="refresh-btn" :disabled="batchDeleting" @click="selectedIds = []">取消选择</button>
          </template>
          <button v-else-if="history.length" type="button" class="refresh-btn" @click="toggleSelectAll">全选</button>
          <button type="button" class="refresh-btn" @click="refreshHistory">↻ 刷新</button>
          <button type="button" class="refresh-btn" :aria-expanded="historyExpanded"
                  @click="historyExpanded = !historyExpanded">
            {{ historyExpanded ? '收起' : '展开' }}
          </button>
        </div>
      </div>
      <div v-show="historyExpanded">
        <!-- U-X27：检索与排序（纯前端，不改接口） -->
        <div v-if="history.length" class="history-toolbar">
          <input v-model="historyQuery" class="history-search" type="search"
                 placeholder="搜索样品 / 记录 ID / 结论 / 引擎" aria-label="搜索历史分析记录" />
          <span class="history-sort-label">排序</span>
          <button v-for="opt in sortOptions" :key="opt.key" type="button" class="refresh-btn"
                  :class="{ 'sort-active': historySortKey === opt.key }"
                  :aria-pressed="historySortKey === opt.key"
                  @click="toggleHistorySort(opt.key)">
            {{ opt.label }}{{ historySortKey === opt.key ? (historySortDir === 'asc' ? ' ↑' : ' ↓') : '' }}
          </button>
          <button v-if="historySortKey" type="button" class="refresh-btn" @click="resetHistorySort">
            默认顺序
          </button>
        </div>
        <p v-if="historyLoading" class="hint">加载中…</p>
        <p v-else-if="!history.length" class="hint">暂无分析记录（分析结果会持久保存，可随时回看）</p>
        <p v-else-if="!sortedHistory.length" class="hint">没有匹配「{{ historyQuery }}」的历史记录</p>
        <!-- U-L13/U-D06：历史宽表统一放进横向滚动容器（键盘可聚焦滚动）；选择器 .history-table 不变 -->
        <div v-else class="history-table-scroll table-scroll" tabindex="0" role="region" aria-label="历史分析记录表">
        <table class="history-table">
          <thead>
            <tr>
              <th class="col-check">
                <input type="checkbox" aria-label="全选历史记录"
                       :checked="allSelected" :indeterminate="someSelected"
                       @change="toggleSelectAll" />
              </th>
              <th>时间</th>
              <th>样品 / 参考</th>
              <th>reads</th>
              <th>覆盖</th>
              <th>差异数</th>
              <th>结论</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="h in sortedHistory" :key="h.analysis_id"
                :class="{ 'row-selected': selectedIds.includes(h.analysis_id) }">
              <td class="col-check">
                <input type="checkbox" :aria-label="`选择 ${h.sample_name || h.analysis_id}`"
                       :checked="selectedIds.includes(h.analysis_id)"
                       @change="toggleSelectOne(h.analysis_id)" />
              </td>
              <td class="mono">{{ formatTime(h.created_at) }}</td>
              <td>{{ h.sample_name || h.analysis_id }}</td>
              <td>{{ h.read_count }}</td>
              <td>{{ h.coverage_percent }}%</td>
              <td>
                <span :class="h.variant_count ? 'var-badge bad' : 'var-badge ok'">{{ h.variant_count }}</span>
              </td>
              <!-- U-X26：结论不再只截断显示——可展开查看全文（键盘可达，触屏可用） -->
              <td class="conclusion-cell">
                <details v-if="h.conclusion" class="conclusion-fold">
                  <summary class="conclusion-summary">{{ h.conclusion }}</summary>
                  <p class="conclusion-full">{{ h.conclusion }}</p>
                </details>
                <span v-else class="conclusion-empty">—</span>
              </td>
              <td>
                <button class="mini-btn" @click="viewHistory(h.analysis_id)">查看</button>
                <button class="mini-btn danger" @click="removeHistory(h.analysis_id)">删除</button>
              </td>
            </tr>
          </tbody>
        </table>
        </div>
      </div>
    </div>

    <!-- ② 上传并分析（「测序分析」未开放时隐藏——批量用户仅在此回看详情） -->
    <div v-if="singleAllowed" class="panel-card panel-card--frameless">
      <p v-if="staging" class="hint staging-hint">正在带入参考序列…</p>
      <p v-else-if="stageError" class="hint error-hint">{{ stageError }}</p>
      <SequencingPanel
        :initial-reference="initialReference"
        :preset="preset"
        @analyzed="onAnalyzed"
      />
    </div>
    <div v-else class="panel-card readonly-note">
      <p class="hint">
        🔒 单样品测序分析未对当前账户开放。批量测序的结果可通过「查看详情」在本页
        回看比对校验、峰图与共识序列；如需单样品分析请联系管理员开通「测序分析」。
      </p>
    </div>

  </div>
</template>

<style scoped>
.sequencing-page {
  width: 100%;
  max-width: 100%;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.page-header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
}
.page-header-main {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
}
.page-header h1 { font-size: var(--font-size-xl); margin: 0; letter-spacing: -0.01em; }
.subtitle { color: var(--color-text-secondary); font-size: var(--font-size-sm); margin: 0; }

.panel-card, .history-card {
  background: var(--color-surface-card);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-4) var(--space-4);
}
.panel-card--frameless {
  background: transparent;
  border: none;
  border-radius: 0;
  padding: 0;
}

.ref-header {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
}

.ref-header h2 { font-size: var(--font-size-md); margin: 0; }
.step-no { color: var(--color-info); font-weight: var(--font-weight-bold); }
.history-count { font-size: var(--font-size-xs); color: var(--color-text-muted); background: var(--color-surface-sunken); padding: var(--space-1) var(--space-2); border-radius: var(--radius-pill); }
.history-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); margin-bottom: var(--space-3); }
.history-search {
  flex: 1 1 220px; max-width: 360px;
  border: 1px solid var(--color-border-strong); border-radius: var(--radius-sm);
  background: var(--color-surface-card); color: inherit;
  font-size: var(--font-size-sm); padding: var(--space-1) var(--space-2);
}
.history-sort-label { font-size: var(--font-size-xs); color: var(--color-text-muted); }
.sort-active { border-color: var(--color-info); font-weight: var(--font-weight-semibold); }
.history-actions { margin-left: auto; display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
.sel-count { font-size: var(--font-size-sm); color: var(--color-info); font-weight: var(--font-weight-semibold); }
.batch-del-btn {
  border: 1px solid var(--color-danger-border); background: var(--color-danger-bg); color: var(--color-danger); border-radius: var(--radius-sm);
  padding: var(--space-1) var(--space-3); font-size: var(--font-size-sm); font-weight: var(--font-weight-semibold); cursor: pointer;
}
.batch-del-btn:hover:not(:disabled) { background: color-mix(in srgb, var(--color-danger) 12%, var(--color-danger-bg)); border-color: var(--color-danger-border); }
.batch-del-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.col-check { width: 32px; text-align: center; }
.col-check input { cursor: pointer; vertical-align: middle; }
.history-table tbody tr.row-selected { background: var(--color-info-bg); }

.hint { color: var(--color-text-muted); font-size: var(--font-size-sm); }
.staging-hint { margin: 0 0 var(--space-2); }
.error-hint { color: var(--color-danger); margin: 0 0 var(--space-2); }

.history-table-scroll:focus-visible {
  outline: 2px solid var(--color-info);
  outline-offset: 2px;
}
.history-table { width: 100%; min-width: 860px; border-collapse: collapse; font-size: var(--font-size-sm); }
.history-table th { white-space: nowrap; }
.history-table th, .history-table td { padding: var(--space-2) var(--space-2); border-bottom: 1px solid var(--color-border-subtle); text-align: left; }
.history-table th { background: var(--color-surface-sunken); }
.conclusion-cell { max-width: 320px; min-width: 180px; }
.conclusion-fold { max-width: 320px; }
.conclusion-summary {
  max-width: 320px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: pointer;
  list-style-position: outside;
}
.conclusion-fold[open] .conclusion-summary { margin-bottom: var(--space-1); }
.conclusion-full {
  white-space: pre-wrap;
  margin: 0;
  padding-left: var(--space-2);
  border-left: 2px solid var(--color-border-subtle);
  white-space: normal;
  word-break: break-word;
  line-height: var(--line-height-base);
  color: var(--color-text-secondary);
}
.conclusion-empty { color: var(--color-text-muted); }

.var-badge { display: inline-block; min-width: 1.6rem; text-align: center; padding: var(--space-1) var(--space-2); border-radius: var(--radius-pill); font-size: var(--font-size-xs); }
.var-badge.bad { background: var(--color-danger-bg); color: var(--color-danger); }
.var-badge.ok { background: var(--color-success-bg); color: var(--color-success); }

.mini-btn {
  border: 1px solid var(--color-border-subtle);
  background: var(--color-surface-card);
  border-radius: var(--radius-xs);
  font-size: var(--font-size-xs);
  padding: var(--space-1) var(--space-2);
  cursor: pointer;
  margin-right: var(--space-1);
}

.mini-btn:hover { background: var(--color-surface-sunken); }
.mini-btn.danger { color: var(--color-danger); }
.refresh-btn, .back-analysis-btn {
  border: 1px solid var(--color-border-subtle);
  background: var(--color-surface-card);
  border-radius: var(--radius-sm);
  padding: var(--space-1) var(--space-3);
  font-size: var(--font-size-sm);
  cursor: pointer;
}
.back-analysis-btn { margin-left: auto; }
</style>
