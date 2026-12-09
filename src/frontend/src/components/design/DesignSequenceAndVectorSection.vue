<script setup lang="ts">
import { computed } from 'vue'
import type { DesignVectorPayload, VectorInfo } from '@/types'
import DesignVectorPicker from '@/components/DesignVectorPicker.vue'

const props = defineProps<{
  vectorMode: 'library' | 'upload' | 'online'
  availableVectors: VectorInfo[]
}>()

const emit = defineEmits<{
  (e: 'normalize-sequence'): void
  (e: 'load-example'): void
  (e: 'set-vector-mode', mode: 'library' | 'upload' | 'online'): void
}>()

const sequenceType = defineModel<'amino_acid' | 'dna'>('sequenceType', { required: true })
const sequence = defineModel<string>('sequence', { required: true })
const sequenceName = defineModel<string>('sequenceName', { required: true })
const showFlanks = defineModel<boolean>('showFlanks', { required: true })
const upstreamFlank = defineModel<string>('upstreamFlank', { required: true })
const downstreamFlank = defineModel<string>('downstreamFlank', { required: true })
const vectorNamePrefix = defineModel<boolean>('vectorNamePrefix', { required: true })
const vectorId = defineModel<string>('vectorId', { required: true })
const adhocVector = defineModel<DesignVectorPayload | null>('adhocVector', { required: true })
const insertSource = defineModel<'pcr' | 'gene_synthesis'>('insertSource', { required: true })
const oligoLengthMin = defineModel<number>('oligoLengthMin', { required: true })
const oligoLengthMax = defineModel<number>('oligoLengthMax', { required: true })
const overlapLength = defineModel<number>('overlapLength', { required: true })

const adhocMode = computed<'upload' | 'online'>(() =>
  props.vectorMode === 'online' ? 'online' : 'upload'
)
</script>

<template>
  <!-- 序列输入 -->
  <div class="form-section">
    <h2>序列输入</h2>

    <div class="form-group">
      <label class="form-label">序列类型</label>
      <select v-model="sequenceType" class="form-select">
        <option value="amino_acid">氨基酸序列</option>
        <option value="dna">DNA序列</option>
      </select>
    </div>

    <div class="form-group">
      <label class="form-label">
        {{ sequenceType === 'amino_acid' ? '氨基酸序列' : 'DNA序列' }}
      </label>
      <textarea
        v-model="sequence"
        class="form-input sequence-input"
        :placeholder="sequenceType === 'amino_acid' ? '请输入氨基酸序列（单字母代码，终止符用 *；支持 FASTA 分行粘贴）' : '请输入DNA序列'"
        rows="6"
        @blur="emit('normalize-sequence')"
      ></textarea>
      <button type="button" class="btn btn-secondary example-btn" @click="emit('load-example')">
        加载示例序列
      </button>
    </div>

    <div class="form-group">
      <label class="form-label">序列名称</label>
      <input v-model="sequenceName" class="form-input" placeholder="例如: GFP" />
    </div>
    <div class="form-group">
      <button type="button" class="flank-toggle" @click="showFlanks = !showFlanks">
        {{ showFlanks ? '▾' : '▸' }} 5′ 前置 / 3′ 尾随固定序列（可选）
      </button>
      <template v-if="showFlanks">
        <p class="flank-hint">
          固定 DNA 接头按基因方向拼在插入片段两端（如 Kozak 序列、标签编码区）。
          既定序列不参与密码子优化与排除位点避让；负链插入时随基因一起反向互补，位置自动正确。
        </p>
        <label class="form-label">5′ 前置序列（DNA，基因方向）</label>
        <input v-model="upstreamFlank" class="form-input" placeholder="例如 Kozak: GCCACC" />
        <button
          type="button" class="btn btn-secondary flank-preset"
          @click="upstreamFlank = 'GCCACC'"
        >Kozak（GCCACC）</button>
        <label class="form-label flank-second-label">3′ 尾随序列（DNA，基因方向）</label>
        <input v-model="downstreamFlank" class="form-input" placeholder="例如终止密码子后标签编码区" />
      </template>
    </div>
    <div class="form-group checkbox-group">
      <label class="checkbox-label">
        <input v-model="vectorNamePrefix" type="checkbox" />
        <span>质粒名加载体名前缀（载体名-序列名，用于 GenBank 导出与下载文件名）</span>
      </label>
    </div>
  </div>

  <!-- 载体选择 -->
  <div class="form-section">
    <h2>载体选择</h2>

    <div class="form-group">
      <label class="form-label">目标载体</label>

      <div class="vector-source-toggle">
        <button
          type="button"
          class="toggle-btn"
          :class="{ active: vectorMode === 'library' }"
          @click="emit('set-vector-mode', 'library')"
        >载体库</button>
        <button
          type="button"
          class="toggle-btn"
          :class="{ active: vectorMode === 'upload' }"
          @click="emit('set-vector-mode', 'upload')"
        >本地上传</button>
        <button
          type="button"
          class="toggle-btn"
          :class="{ active: vectorMode === 'online' }"
          @click="emit('set-vector-mode', 'online')"
        >在线导入</button>
      </div>

      <select v-if="vectorMode === 'library'" v-model="vectorId" class="form-select">
        <option v-if="!availableVectors.length" value="pET-28a">pET-28a(+) - E.coli 表达载体</option>
        <option
          v-for="v in availableVectors"
          :key="v.id"
          :value="v.id"
        >
          {{ v.name }}{{ v.host?.length ? ` - ${v.host.join('/')}` : '' }}
        </option>
      </select>
      <DesignVectorPicker
        v-else
        :mode="adhocMode"
        :model-value="adhocVector"
        @update:model-value="adhocVector = $event"
      />
      <p v-if="vectorMode !== 'library'" class="hint-text">
        自己上传/导入的载体只在本次设计中使用，不会写进共享载体库。
      </p>
    </div>
  </div>

  <!-- 插入片段来源 -->
  <div class="form-section">
    <h2>插入片段来源</h2>

    <div class="method-cards">
      <button
        type="button"
        class="method-card"
        :class="{ active: insertSource === 'pcr' }"
        :aria-pressed="insertSource === 'pcr'"
        @click="insertSource = 'pcr'"
      >
        <h3>PCR 引物设计</h3>
        <p>从模板扩增插入片段，引物带克隆末端</p>
      </button>

      <button
        type="button"
        class="method-card"
        :class="{ active: insertSource === 'gene_synthesis' }"
        :aria-pressed="insertSource === 'gene_synthesis'"
        @click="insertSource = 'gene_synthesis'"
      >
        <h3>全基因合成</h3>
        <p>重叠寡核苷酸拼装目标基因</p>
      </button>
    </div>

    <!-- 全基因合成参数 -->
    <div v-if="insertSource === 'gene_synthesis'" class="method-params">
      <div class="form-group">
        <label class="form-label">寡核苷酸长度范围 (bp)</label>
        <div class="range-inputs">
          <input v-model.number="oligoLengthMin" type="number" class="form-input" min="20" max="100" placeholder="最短" />
          <span>—</span>
          <input v-model.number="oligoLengthMax" type="number" class="form-input" min="30" max="120" placeholder="最长" />
        </div>
        <p v-if="oligoLengthMin > oligoLengthMax" class="hint-text warning-text">
          ⚠️ 最短长度不能大于最长长度
        </p>
        <p class="hint-text">算法会在该范围内均衡分片，每片同时给出正链与反义链</p>
      </div>
      <div class="form-group">
        <label class="form-label">重叠区域长度 (bp)</label>
        <input v-model.number="overlapLength" type="number" class="form-input" min="10" max="40" />
        <p class="hint-text">相邻寡核苷酸共享的互补重叠区大小，GC 含量高的基因可适当加大</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* .form-section 的底色/内边距/圆角/阴影由全局 components.css 提供，这里只留页面特有排版。 */

.form-section h2 {
  font-size: var(--font-size-lg);
  margin-bottom: var(--space-4);
  color: var(--color-accent);
}

.sequence-input {
  font-family: var(--font-mono);
  font-size: var(--font-size-base);
}

.example-btn {
  margin-top: var(--space-2);
  font-size: var(--font-size-base);
  padding: var(--space-2) var(--space-4);
}

.flank-toggle {
  background: none;
  border: none;
  padding: 0;
  font-size: var(--font-size-base);
  font-weight: var(--font-weight-semibold);
  color: var(--color-accent);
  cursor: pointer;
}

.flank-hint {
  margin: var(--space-2) 0;
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}

.flank-preset {
  margin-top: 0.375rem;
  font-size: var(--font-size-sm);
  padding: var(--space-1) var(--space-3);
}

.flank-second-label {
  margin-top: var(--space-3);
}

.method-cards {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--space-4);
  margin-bottom: var(--space-4);
}

.method-card {
  width: 100%;
  padding: var(--space-4);
  background: var(--color-surface-card);
  color: inherit;
  font: inherit;
  text-align: left;
  border: 2px solid var(--color-border-subtle);
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: border-color var(--duration-base) var(--ease-standard),
    background-color var(--duration-base) var(--ease-standard);
}

.method-card:hover {
  border-color: var(--color-accent);
}

.method-card.active {
  border-color: var(--color-accent);
  background-color: var(--color-accent-tint);
}

.method-card h3 {
  font-size: var(--font-size-md);
  margin-bottom: var(--space-1);
}

.method-card p {
  font-size: var(--font-size-xs);
  color: var(--color-text-secondary);
}

.method-params {
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-border-subtle);
}

.checkbox-group {
  margin-bottom: var(--space-2);
}

.checkbox-label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  cursor: pointer;
}

.range-inputs {
  display: flex;
  gap: var(--space-4);
}

.range-inputs input {
  flex: 1;
}

.vector-source-toggle {
  display: inline-flex;
  border: 2px solid var(--color-border-subtle);
  border-radius: var(--radius-md);
  overflow: hidden;
  margin-bottom: 0.6rem;
}

.hint-text {
  font-size: var(--font-size-xs);
  margin-top: 0.35rem;
}

.warning-text {
  color: var(--color-warning);
}

.toggle-btn {
  padding: 0.4rem var(--space-4);
  border: none;
  background: var(--color-surface-card);
  cursor: pointer;
  font-size: var(--font-size-base);
  transition: background-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard);
}

.toggle-btn:not(:last-child) {
  border-right: 1px solid var(--color-border-subtle);
}

.toggle-btn.active {
  background: var(--color-accent);
  color: var(--color-on-accent);
}

.toggle-btn:hover:not(.active) {
  background: var(--color-surface-sunken);
}

</style>
