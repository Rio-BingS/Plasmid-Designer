<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { analyzeSequence, findRestrictionSites, predictORFs, analyzeGC, exportSequence, getExportFormats, checkCompatibility, getEnzymes, simulateDigest } from '@/api'

const OVERHANG_LABELS: Record<string, string> = { '5': "5' 粘性末端", '3': "3' 粘性末端", 'b': '平末端' }
import EnzymeAutocomplete from '@/components/EnzymeAutocomplete.vue'
import { cleanSequence, parseNamedSequence } from '@/utils/sequence'

const route = useRoute()
const sequence = ref('')
const sequenceType = ref('dna')
const loading = ref(false)
const result = ref<any>(null)
const error = ref('')
const activeSection = ref<'overview' | 'restriction' | 'orf' | 'gc'>('overview')

// 限制性位点
const restrictionResult = ref<any>(null)

// ORF
const orfResult = ref<any>(null)

// GC
const gcResult = ref<any>(null)

// 导出格式
const exportFormats = ref<any[]>([])
const compatibilitySeq1 = ref('')
const compatibilitySeq2 = ref('')
const compatibilityEnzymes = ref('')
const compatibilityResult = ref<any>(null)
const compatibilityLoading = ref(false)
const availableAnalysisEnzymes = ref<string[]>([])
const availableAnalysisEnzymeMap = ref<Record<string, { recognition_sequence?: string }>>({})
// 限制性位点：酶筛选（空 = 全部酶）
const selectedRestrictionEnzymes = ref<string[]>([])
// 酶切消化模拟（后端 DigestRequest 限 1-6 个酶）
const DIGEST_MAX_ENZYMES = 6
const digestEnzymes = ref<string[]>([])
const digestResult = ref<any>(null)
const digestLoading = ref(false)
const digestTooMany = computed(() => digestEnzymes.value.length > DIGEST_MAX_ENZYMES)
// 环状（质粒）消化：首尾片段相连。页面拿不到序列拓扑，默认线性（与后端
// 拓扑未知时的默认一致），质粒由用户勾选
const digestCircular = ref(false)
// ORF
const orfMinLength = ref(100)

const isAminoAcid = computed(() => sequenceType.value === 'amino_acid')

/** 输入带 FASTA 头（>DEMO8）时取到的 CDS 名称，用于展示与导出文件名 */
const seqName = computed(() => parseNamedSequence(sequence.value).name)

/** 清洗后的序列：模板长度显示与各分析请求共用，避免每次渲染重跑一遍正则 */
const cleanSeq = computed(() => cleanSequence(sequence.value))

const exportFormat = ref('genbank')
const exportLoading = ref(false)

onMounted(async () => {
  const q = route.query.sequence
  if (typeof q === 'string' && q.trim()) {
    sequence.value = q.trim()
    sequenceType.value = 'dna'
  }
  try { exportFormats.value = await getExportFormats() } catch (e) { /* fallback to hardcoded */ }
  try {
    const enzymeData = await getEnzymes()
    availableAnalysisEnzymeMap.value = enzymeData.enzymes || {}
    availableAnalysisEnzymes.value = Object.keys(enzymeData.enzymes || {})
  } catch (e) { /* fallback */ }
})

// 各分析函数共享 loading/error/activeSection：连点不同按钮时乱序返回的
// 慢响应不得覆盖后发请求的结果或把 loading 卡住（请求代次防竞态）
let analysisGen = 0

async function runAnalysis() {
  if (!sequence.value.trim()) return
  const gen = ++analysisGen
  try {
    loading.value = true
    error.value = ''
    const res = await analyzeSequence(cleanSeq.value, sequenceType.value)
    if (gen !== analysisGen) return
    result.value = res
    activeSection.value = 'overview'
  } catch (e: any) {
    if (gen === analysisGen) error.value = e.response?.data?.detail || e.message
  } finally {
    if (gen === analysisGen) loading.value = false
  }
}

async function runRestrictionAnalysis() {
  if (!sequence.value.trim() || isAminoAcid.value) return
  const gen = ++analysisGen
  try {
    loading.value = true
    const res = await findRestrictionSites(
      cleanSeq.value,
      selectedRestrictionEnzymes.value.length ? selectedRestrictionEnzymes.value : undefined
    )
    if (gen !== analysisGen) return
    restrictionResult.value = res
    activeSection.value = 'restriction'
  } catch (e: any) {
    if (gen === analysisGen) error.value = e.response?.data?.detail || e.message
  } finally {
    if (gen === analysisGen) loading.value = false
  }
}

async function runORFPrediction() {
  if (!sequence.value.trim() || isAminoAcid.value) return
  const gen = ++analysisGen
  try {
    loading.value = true
    const res = await predictORFs(cleanSeq.value, orfMinLength.value)
    if (gen !== analysisGen) return
    orfResult.value = res
    activeSection.value = 'orf'
  } catch (e: any) {
    if (gen === analysisGen) error.value = e.response?.data?.detail || e.message
  } finally {
    if (gen === analysisGen) loading.value = false
  }
}

// FastAPI 校验失败（422）的 detail 是对象数组，直接显示会变成 [object Object]
function errorText(e: any): string {
  const detail = e?.response?.data?.detail
  if (Array.isArray(detail)) return detail.map((d: any) => d?.msg || String(d)).join('；')
  return detail || e?.message || '请求失败'
}

let digestGen = 0

async function runDigest() {
  if (!sequence.value.trim() || isAminoAcid.value || !digestEnzymes.value.length) return
  if (digestTooMany.value) return
  const gen = ++digestGen
  try {
    digestLoading.value = true
    // 先清掉上一次结果：失败时不应继续展示旧酶组合的片段
    digestResult.value = null
    const res = await simulateDigest(cleanSeq.value, digestEnzymes.value, digestCircular.value)
    if (gen !== digestGen) return
    digestResult.value = res
  } catch (e: any) {
    if (gen === digestGen) error.value = errorText(e)
  } finally {
    if (gen === digestGen) digestLoading.value = false
  }
}

async function runGCAnalysis() {
  if (!sequence.value.trim()) return
  const gen = ++analysisGen
  try {
    loading.value = true
    const res = await analyzeGC(cleanSeq.value)
    if (gen !== analysisGen) return
    gcResult.value = res
    activeSection.value = 'gc'
  } catch (e: any) {
    if (gen === analysisGen) error.value = e.response?.data?.detail || e.message
  } finally {
    if (gen === analysisGen) loading.value = false
  }
}

let compatGen = 0

async function handleCompatibilityCheck() {
  if (!compatibilitySeq1.value.trim() || !compatibilitySeq2.value.trim()) return
  const gen = ++compatGen
  try {
    compatibilityLoading.value = true
    const enzymes = compatibilityEnzymes.value.split(',').map(s => s.trim()).filter(Boolean)
    const res = await checkCompatibility(cleanSequence(compatibilitySeq1.value), cleanSequence(compatibilitySeq2.value), enzymes)
    if (gen !== compatGen) return
    compatibilityResult.value = res
  } catch (e: any) {
    if (gen === compatGen) error.value = e.response?.data?.detail || e.message
  } finally {
    if (gen === compatGen) compatibilityLoading.value = false
  }
}

// 回文识别位点正反链各记一条，按 (酶, 位置) 去重避免表格重复行
function dedupeSites(sites: any[]): any[] {
  const seen = new Set<string>()
  return (sites || []).filter(s => {
    const key = `${s.enzyme}|${s.position}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}

async function handleExport() {
  if (!sequence.value.trim()) return
  try {
    exportLoading.value = true
    await exportSequence(cleanSeq.value, [], exportFormat.value,
      seqName.value || 'analysis_result')
  } catch (e: any) {
    error.value = e.response?.data?.detail || e.message
  } finally {
    exportLoading.value = false
  }
}
</script>

<template>
  <div class="analysis-page">
    <h1>序列分析</h1>
    <p class="subtitle">限制性位点、ORF 预测、GC 分析和多格式导出</p>

    <div class="input-section">
      <div class="input-header">
        <select v-model="sequenceType" class="form-select small">
          <option value="dna">DNA</option>
          <option value="amino_acid">氨基酸</option>
        </select>
        <span class="seq-name" v-if="seqName" :title="`序列名称：${seqName}`">🧬 {{ seqName }}</span>
        <span class="seq-length" v-if="sequence">{{ cleanSeq.length }} bp</span>
      </div>
      <textarea
        v-model="sequence"
        placeholder="粘贴 DNA 或氨基酸序列（支持 FASTA，头行名称会用作物件名）..."
        rows="6"
        class="form-textarea"
      ></textarea>

      <div class="action-buttons">
        <button class="btn btn-primary" :disabled="!sequence.trim() || loading" @click="runAnalysis">
          {{ loading ? '分析中...' : '🔍 综合分析' }}
        </button>
        <button class="btn btn-secondary" :disabled="!sequence.trim() || isAminoAcid" title="仅对 DNA 序列可用" @click="runRestrictionAnalysis">✂️ 限制性位点</button>
        <button class="btn btn-secondary" :disabled="!sequence.trim() || isAminoAcid" title="仅对 DNA 序列可用" @click="runORFPrediction">🧬 ORF 预测</button>
        <button class="btn btn-secondary" :disabled="!sequence.trim()" @click="runGCAnalysis">📊 GC 分析</button>
      </div>
      <p v-if="isAminoAcid" class="hint-text warning-text">
        ⚠️ 限制性位点与 ORF 预测仅对 DNA 序列有意义，请将序列类型切换为 DNA
      </p>
    </div>

    <div v-if="error" class="error-msg">{{ error }}</div>

    <!-- 综合分析结果 -->
    <div v-if="result" class="results-section">
      <h2>分析结果</h2>
      <div class="result-cards">
        <div class="stat-card">
          <span class="stat-value">{{ result.sequence_length?.toLocaleString() || '-' }}</span>
          <span class="stat-label">序列长度 (bp)</span>
        </div>
        <!-- 后端返回的 gc_content 已是百分数（如 47.71），不要乘 100 -->
        <div class="stat-card">
          <span class="stat-value">{{ result.gc_content != null ? Number(result.gc_content).toFixed(1) + '%' : '-' }}</span>
          <span class="stat-label">GC 含量</span>
        </div>
        <div class="stat-card">
          <span class="stat-value">{{ result.coding_potential != null ? Number(result.coding_potential).toFixed(1) : '-' }}</span>
          <span class="stat-label">编码潜力 (%)</span>
        </div>
        <!-- 后端无 orf_count 字段，取 orfs 列表长度 -->
        <div class="stat-card">
          <span class="stat-value">{{ result.orfs?.length ?? '-' }}</span>
          <span class="stat-label">ORF 数量</span>
        </div>
        <div class="stat-card">
          <span class="stat-value">{{ result.restriction_sites?.length ?? '-' }}</span>
          <span class="stat-label">限制性位点</span>
        </div>
      </div>

      <div v-if="result.warnings?.length" class="warnings">
        <p v-for="w in result.warnings" :key="w" class="warning-item">⚠️ {{ w }}</p>
      </div>
    </div>

    <!-- 限制性位点结果 -->
    <div v-if="restrictionResult" class="results-section">
      <h2>限制性位点</h2>

      <div class="digest-filter">
        <label class="digest-label">筛选酶（留空 = 全部常用酶）</label>
        <EnzymeAutocomplete
          v-model="selectedRestrictionEnzymes"
          :enzymes="availableAnalysisEnzymeMap"
          multiple
          placeholder="输入以搜索要分析的酶…"
        />
      </div>

      <!-- 单一位点酶（适合克隆） -->
      <div v-if="restrictionResult.unique_sites?.length" class="unique-sites">
        <span class="unique-label">单一位点酶（适合克隆）：</span>
        <span v-for="u in restrictionResult.unique_sites" :key="u" class="unique-chip">{{ u }}</span>
      </div>

      <div v-if="restrictionResult.sites?.length" class="table-scroll" tabindex="0" role="region" aria-label="限制性位点表">
        <table class="data-table">
          <thead>
            <tr><th>酶</th><th>识别序列</th><th>位置</th><th>末端</th></tr>
          </thead>
          <tbody>
            <!-- 后端字段：recognition_sequence / position / overhang_type -->
            <tr v-for="site in dedupeSites(restrictionResult.sites)" :key="site.enzyme + site.position">
              <td>{{ site.enzyme }}</td>
              <td class="mono">{{ site.recognition_sequence }}</td>
              <td>{{ site.position }} - {{ site.end }}</td>
              <td>{{ OVERHANG_LABELS[site.overhang_type] || '未知' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="empty-text">未检测到限制性位点</p>

      <!-- 酶切消化模拟 -->
      <div class="digest-sim">
        <h3>酶切消化模拟</h3>
        <div class="digest-filter">
          <label class="digest-label">消化酶（1-6 个）</label>
          <EnzymeAutocomplete
            v-model="digestEnzymes"
            :enzymes="availableAnalysisEnzymeMap"
            multiple
            placeholder="输入以搜索消化用酶…"
          />
        </div>
        <label class="digest-circular">
          <input v-model="digestCircular" type="checkbox" class="digest-circular-input" />
          环状 DNA（质粒）：首尾片段相连
        </label>
        <button
          class="btn btn-secondary"
          :disabled="digestLoading || !digestEnzymes.length || digestTooMany || isAminoAcid"
          @click="runDigest"
        >{{ digestLoading ? '模拟中...' : '🧪 模拟完全消化' }}</button>
        <p v-if="digestTooMany" class="hint-text warning-text">
          最多选择 {{ DIGEST_MAX_ENZYMES }} 个酶，请移除多余的酶
        </p>

        <div v-if="digestResult?.fragments?.length" class="table-scroll table-scroll--spaced" tabindex="0" role="region" aria-label="酶切片段表">
          <table class="data-table">
            <thead>
              <tr><th>片段</th><th>起</th><th>止</th><th>大小 (bp)</th><th>切割酶</th></tr>
            </thead>
            <tbody>
              <tr v-for="(f, i) in digestResult.fragments" :key="i">
                <td>#{{ i + 1 }}</td>
                <td>{{ f.start }}<span v-if="f.wraps_origin" class="hint-text">（跨原点）</span></td>
                <td>{{ f.end }}</td>
                <td><strong>{{ f.size }}</strong></td>
                <td>{{ f.cut_by?.join(', ') || '—' }}</td>
              </tr>
            </tbody>
          </table>
          <p class="hint-text">片段按{{ digestResult.circular ? '环状' : '线性' }}完全消化计算（粘性末端差异未计入）；各片段大小可用于预测电泳条带</p>
        </div>
        <p v-else-if="digestResult" class="empty-text">{{ digestResult.message || '未产生片段' }}</p>
      </div>
    </div>

    <!-- ORF 结果 -->
    <div v-if="orfResult" class="results-section">
      <h2>ORF 预测</h2>
      <p class="hint-text" style="margin-bottom: 0.75rem;">
        提示：ORF 数为 0 时可尝试调低最小长度（当前 {{ orfMinLength }} bp）
      </p>
      <div v-if="orfResult.orfs?.length" class="table-scroll" tabindex="0" role="region" aria-label="ORF 预测表">
        <table class="data-table">
          <thead>
            <tr><th>起始</th><th>终止</th><th>长度</th><th>起始密码子</th><th>终止密码子</th><th>方向</th><th>完整</th><th>蛋白序列</th></tr>
          </thead>
          <tbody>
            <tr v-for="orf in orfResult.orfs" :key="orf.start + '-' + orf.end">
              <td>{{ orf.start }}</td>
              <td>{{ orf.end }}</td>
              <td>{{ orf.length }} bp</td>
              <td>{{ orf.start_codon }}</td>
              <td>{{ orf.stop_codon || '—' }}</td>
              <td>{{ orf.strand === '-' ? '反向链' : '正向链' }}</td>
              <td>{{ orf.is_complete ? '✓' : '—' }}</td>
              <td class="mono orf-protein" :title="orf.protein_sequence">
                {{ orf.protein_sequence?.slice(0, 40) }}{{ (orf.protein_sequence?.length || 0) > 40 ? '…' : '' }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="empty-text">未预测到 ORF</p>
    </div>

    <!-- GC 结果 -->
    <div v-if="gcResult" class="results-section">
      <h2>GC 分析</h2>
      <!-- 后端结构：total_gc_content(百分数) / total_regions / extreme_regions / distribution[] -->
      <div class="result-cards">
        <div class="stat-card">
          <span class="stat-value">{{ gcResult.total_gc_content != null ? Number(gcResult.total_gc_content).toFixed(1) + '%' : '-' }}</span>
          <span class="stat-label">总体 GC</span>
        </div>
        <div class="stat-card">
          <span class="stat-value">{{ gcResult.total_regions ?? '-' }}</span>
          <span class="stat-label">分析窗口</span>
        </div>
        <div class="stat-card">
          <span class="stat-value">{{ gcResult.extreme_regions ?? '-' }}</span>
          <span class="stat-label">GC 异常区域</span>
        </div>
      </div>
      <div v-if="gcResult.distribution?.length" class="table-scroll table-scroll--spaced" tabindex="0" role="region" aria-label="GC 分布表">
        <table class="data-table">
          <thead>
            <tr><th>窗口位置</th><th>GC 含量</th><th>状态</th></tr>
          </thead>
          <tbody>
            <tr v-for="w in gcResult.distribution" :key="w.start">
              <td>{{ w.start }} - {{ w.end }}</td>
              <td>{{ Number(w.gc_content).toFixed(1) }}%</td>
              <td>{{ w.is_extreme ? '⚠️ 偏离' : '正常' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 导出 -->
    <!-- 兼容性检查 -->
<div v-if="sequence.trim()" class="compatibility-section">
  <h2>克隆兼容性检查</h2>
  <div class="compat-form">
    <div class="form-group">
      <label>插入片段序列</label>
      <textarea v-model="compatibilitySeq1" class="form-textarea" rows="2" placeholder="插入片段 DNA 序列..."></textarea>
    </div>
    <div class="form-group">
      <label>载体序列</label>
      <textarea v-model="compatibilitySeq2" class="form-textarea" rows="2" placeholder="载体 DNA 序列..."></textarea>
    </div>
    <div class="form-group">
      <label>酶列表 (逗号分隔)</label>
      <input v-model="compatibilityEnzymes" class="form-input" placeholder="例如: EcoRI, BamHI, HindIII" />
    </div>
    <button class="btn btn-secondary" :disabled="compatibilityLoading" @click="handleCompatibilityCheck">
      {{ compatibilityLoading ? '检查中...' : '🔬 检查兼容性' }}
    </button>
  </div>
  <div v-if="compatibilityResult" class="compat-result">
    <pre>{{ JSON.stringify(compatibilityResult, null, 2) }}</pre>
  </div>
</div>

<div v-if="sequence.trim()" class="export-section">
      <h2>导出序列</h2>
      <div class="export-row">
        <select v-model="exportFormat" class="form-select small">
          <option value="genbank">GenBank (.gb)</option>
          <option value="fasta">FASTA (.fasta)</option>
          <option value="snapgene">SnapGene (.dna)</option>
          <option value="benchling">Benchling (.json)</option>
          <option value="sbol">SBOL (.json)</option>
        </select>
        <button class="btn btn-primary" :disabled="exportLoading" @click="handleExport">
          {{ exportLoading ? '导出中...' : '📥 导出' }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.analysis-page {
  max-width: var(--container-content);
  margin: 0 auto;
}

h1 {
  margin-bottom: var(--space-1);
  font-size: var(--font-size-3xl);
}

h2 {
  margin-bottom: var(--space-4);
  font-size: var(--font-size-xl);
}

.subtitle {
  margin-bottom: var(--space-8);
  color: var(--color-text-secondary);
}

.input-section {
  margin-bottom: var(--space-8);
}

.input-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--space-2);
}

.form-textarea {
  font-family: var(--font-mono);
}

.form-select.small {
  width: auto;
  min-width: 7.5rem;
}

.seq-length {
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
}

.seq-name {
  max-width: 40%;
  overflow: hidden;
  color: var(--color-text-primary);
  font-size: var(--font-size-base);
  font-weight: var(--font-weight-semibold);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.action-buttons {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-top: var(--space-4);
}

.results-section {
  margin-bottom: var(--space-6);
  padding: var(--space-6);
  border-radius: var(--radius-lg);
  background: var(--color-surface-card);
  box-shadow: var(--shadow-sm);
}

.result-cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(8.75rem, 1fr));
  gap: var(--space-4);
}

.stat-card {
  padding: var(--space-4);
  border-radius: var(--radius-md);
  background: var(--color-surface-sunken);
  text-align: center;
}

.stat-value {
  display: block;
  color: var(--color-accent);
  font-size: var(--font-size-2xl);
  font-weight: var(--font-weight-bold);
}

.stat-label {
  display: block;
  margin-top: var(--space-1);
  color: var(--color-text-secondary);
  font-size: var(--font-size-xs);
}

.warnings {
  margin-top: var(--space-4);
}

.warning-item {
  margin-bottom: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background: var(--color-warning-bg);
  font-size: var(--font-size-base);
}

/* U-L14/U-D06：四张宽表继续使用全局 .table-scroll / .data-table，
   这里只保留分析页特有的最小宽度与间距。 */
.table-scroll--spaced {
  margin-top: var(--space-3);
}

.data-table {
  min-width: 40rem;
}

.orf-protein {
  max-width: 16.25rem;
  word-break: break-all;
}

.digest-filter {
  margin-bottom: var(--space-3);
}

.digest-circular {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
  font-size: var(--font-size-base);
  cursor: pointer;
}

.digest-label {
  display: block;
  margin-bottom: var(--space-2);
  color: var(--color-text-secondary);
  font-size: var(--font-size-sm);
}

.digest-sim {
  margin-top: var(--space-5);
  padding-top: var(--space-4);
  border-top: 1px dashed var(--color-border-subtle);
}

.digest-sim h3 {
  margin-bottom: var(--space-3);
  font-size: var(--font-size-md);
}

.unique-sites {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin: var(--space-2) 0 var(--space-3);
}

.unique-label {
  color: var(--color-text-secondary);
  font-size: var(--font-size-sm);
}

.unique-chip {
  padding: var(--space-1) var(--space-2);
  border: 1px solid var(--color-success-border);
  border-radius: var(--radius-pill);
  background: var(--color-success-bg);
  color: var(--color-success-ink);
  font-size: var(--font-size-xs);
}

/* 全局组件层已有提示与错误卡；这里只保留页面布局。 */
.hint-text {
  margin: var(--space-2) 0 0;
}

.data-table .hint-text {
  display: inline;
  margin: 0;
}

.error-state {
  margin-bottom: var(--space-4);
}

.empty-text {
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
}

.export-section,
.compatibility-section {
  margin-bottom: var(--space-6);
  padding: var(--space-6);
  border-radius: var(--radius-lg);
  background: var(--color-surface-card);
  box-shadow: var(--shadow-sm);
}

.export-section {
  margin-bottom: 0;
}

.export-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.error-msg {
  margin-bottom: var(--space-4);
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--color-danger-border);
  border-radius: var(--radius-md);
  background: var(--color-danger-bg);
  color: var(--color-danger-ink);
  font-size: var(--font-size-base);
  line-height: var(--line-height-base);
}

.compat-form {
  margin-top: var(--space-4);
}

.compat-result {
  margin-top: var(--space-4);
  padding: var(--space-4);
  overflow-x: auto;
  border-radius: var(--radius-md);
  background: var(--color-surface-sunken);
}

.compat-result pre {
  margin: 0;
  font-size: var(--font-size-sm);
  white-space: pre-wrap;
}
</style>
