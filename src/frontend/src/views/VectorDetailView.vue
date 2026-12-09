<script setup lang="ts">
import { ref, onMounted, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { VectorInfo } from '@/types'
import type { MapDocument } from '@/map/types'
import { getVectorMap } from '@/map/api'
import MapViewer from '@/map/components/MapViewer.vue'
import { getVectorSequence, getVector, formatApiError } from '@/api'
import { downloadTextFile } from '@/utils/download'
import { safeHttpUrl } from '@/utils/safeUrl'

const route = useRoute()
const router = useRouter()
const mapDoc = ref<MapDocument | null>(null)
const loading = ref(true)
const error = ref('')
const vectorInfo = ref<VectorInfo | null>(null)
const copied = ref(false)

const vectorId = computed(() => route.params.id as string)

// 结构化出处（data_provenance）：除 source/url/license/fetched_at 外的键按原名列出
const PROV_LABELS: Record<string, string> = {
  source: '来源', url: '原始链接', license: '许可', fetched_at: '抓取时间',
  citation: '引用要求', set: '集合', plasmid: '质粒号', identifier: '标识',
  seq_type: '序列类型', filename: '文件名', format: '格式', origin: '打开方式',
  credential: '凭据来源',
}
const provenanceRows = computed(() => {
  const prov = vectorInfo.value?.data_provenance || {}
  return Object.entries(prov)
    .filter(([, v]) => !!v)
    // url 只有 http(s) 才渲染成链接，其余（如 javascript:）按纯文本显示
    .map(([k, v]) => ({ key: k, label: PROV_LABELS[k] || k, value: v, href: k === 'url' ? safeHttpUrl(v) : null }))
})

function goToSequencing() {
  router.push({ path: '/sequencing', query: { mode: 'vector', ref: vectorId.value } })
}

// 请求代次：快速 A→B 切换时，A 的慢响应回来不得覆盖 B（图谱、出处、加载态都按代次判断）
let loadGen = 0

async function loadVectorMap(gen: number, id: string) {
  try {
    loading.value = true
    error.value = ''
    const doc = await getVectorMap(id)
    if (gen !== loadGen) return
    mapDoc.value = doc
  } catch (e: any) {
    if (gen !== loadGen) return
    error.value = formatApiError(e, '载体数据加载失败')
  } finally {
    if (gen === loadGen) loading.value = false
  }
}

async function loadVectorInfo(gen: number, id: string) {
  try {
    const info = await getVector(id)
    if (gen === loadGen) vectorInfo.value = info
  } catch (e) {
    if (gen === loadGen) console.warn('Failed to load vector info:', e)
  }
}

function loadAll() {
  const gen = ++loadGen
  const id = vectorId.value
  // 先清掉上一个载体的出处，B 的 info 失败时不会继续显示 A 的
  vectorInfo.value = null
  void loadVectorMap(gen, id)
  void loadVectorInfo(gen, id)
}

onMounted(loadAll)

// 路由参数变化时组件会被复用（页内从载体 A 导航到 B），必须重载
watch(vectorId, loadAll)

async function copySequence() {
  try {
    await navigator.clipboard.writeText(mapDoc.value?.sequence || '')
    copied.value = true
    setTimeout(() => { copied.value = false }, 1200)
  } catch { /* 剪贴板不可用时静默 */ }
}

async function downloadSeq(format: string) {
  try {
    const data = await getVectorSequence(vectorId.value, format)
    const ext = format === 'genbank' ? 'gb' : 'fasta'
    downloadTextFile(data, `${vectorId.value}.${ext}`)
  } catch (e: any) {
    alert('下载失败: ' + (e.message || '未知错误'))
  }
}
</script>

<template>
  <div class="vector-detail-page">
    <div v-if="loading" class="loading">
      <div class="spinner"></div>
      <p>加载中...</p>
    </div>

    <div v-else-if="error" class="error-state">
      <p>{{ error }}</p>
      <router-link to="/vectors" class="btn btn-secondary">返回载体库</router-link>
    </div>

    <div v-else-if="mapDoc" class="content">
      <div class="header">
        <router-link to="/vectors" class="back-link">← 返回载体库</router-link>
        <div class="header-row">
          <h1>{{ mapDoc.name }}</h1>
          <button class="btn btn-secondary seq-link-btn" @click="goToSequencing">🔬 测序验证</button>
        </div>
        <p class="subtitle">{{ mapDoc.length.toLocaleString() }} bp · {{ mapDoc.topology === 'circular' ? '环状' : '线性' }} · {{ mapDoc.features.length }} 个元件</p>
        <div v-if="vectorInfo" class="vector-meta">
          <span v-if="vectorInfo.vector_type" class="meta-tag">{{ vectorInfo.vector_type }}</span>
          <span v-for="h in vectorInfo.host" :key="'h' + h" class="meta-tag">{{ h }}</span>
          <span v-for="a in vectorInfo.antibiotic_resistance" :key="'a' + a" class="meta-tag">{{ a }}</span>
          <span v-if="vectorInfo.description" class="vector-description">{{ vectorInfo.description }}</span>
        </div>
        <div v-if="provenanceRows.length" class="provenance">
          <p class="provenance-title">出处 / 许可</p>
          <ul class="provenance-list">
            <li v-for="row in provenanceRows" :key="row.key">
              <span class="provenance-key">{{ row.label }}</span>
              <a v-if="row.href" :href="row.href" target="_blank" rel="noopener" class="provenance-value">{{ row.value }} ↗</a>
              <span v-else class="provenance-value">{{ row.value }}</span>
            </li>
          </ul>
          <p class="provenance-tip">序列与注释版权归原数据源所有，请按上表许可使用并保留出处。</p>
        </div>
        <div class="seq-actions">
          <button class="btn btn-small" @click="copySequence">{{ copied ? '✓ 已复制' : '📋 复制序列' }}</button>
          <button class="btn btn-small" @click="downloadSeq('fasta')">🧬 FASTA</button>
          <button class="btn btn-small" @click="downloadSeq('genbank')">📄 GenBank</button>
        </div>
      </div>

      <MapViewer :doc="mapDoc" />
    </div>
  </div>
</template>

<style scoped>
.vector-detail-page { max-width: var(--container-wide); margin: 0 auto; }
.loading { display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 400px; gap: var(--space-4); }
/* 错误框外观来自全局 .error-state，这里只补居中 */
.error-state { text-align: center; }
.header { margin-bottom: var(--space-5); }
.header-row { display: flex; align-items: center; gap: var(--space-4); flex-wrap: wrap; }
.seq-link-btn { white-space: nowrap; }
.back-link { color: var(--color-text-secondary); text-decoration: none; font-size: var(--font-size-base); }
.back-link:hover { color: var(--color-accent); }
.header h1 { font-size: var(--font-size-3xl); margin: var(--space-2) 0; }
.subtitle { color: var(--color-text-secondary); }
.seq-actions { display: flex; gap: var(--space-2); margin-top: var(--space-3); flex-wrap: wrap; }
.vector-meta { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-2); align-items: center; }
.meta-tag { padding: var(--space-1) var(--space-3); background: var(--color-surface-sunken); border: 1px solid var(--color-border-subtle); border-radius: var(--radius-pill); font-size: var(--font-size-xs); color: var(--color-text-secondary); }
.vector-description { width: 100%; font-size: var(--font-size-base); color: var(--color-text-secondary); margin-top: var(--space-2); line-height: var(--line-height-base); }
.provenance { margin-top: var(--space-3); padding: var(--space-3); background: var(--color-surface-sunken); border-radius: var(--radius-md); }
.provenance-title { font-size: var(--font-size-sm); font-weight: var(--font-weight-semibold); color: var(--color-text-secondary); margin-bottom: var(--space-1); }
.provenance-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--space-1); }
.provenance-list li { display: flex; gap: var(--space-2); font-size: var(--font-size-sm); line-height: var(--line-height-base); }
.provenance-key { flex: 0 0 5rem; color: var(--color-text-secondary); }
.provenance-value { color: var(--color-text-primary); word-break: break-all; }
.provenance-tip { font-size: var(--font-size-xs); color: var(--color-text-secondary); margin-top: var(--space-1); }
@media (max-width: 640px) { .header h1 { font-size: var(--font-size-2xl); } }
</style>
