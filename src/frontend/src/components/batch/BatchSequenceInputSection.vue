<script setup lang="ts">
import { computed, ref } from 'vue'
import type { SpreadsheetRow } from '@/api'
import { validateParsed } from '@/utils/fastaParse'

export interface BatchPreviewRow extends SpreadsheetRow {
  fromSheet: boolean
  named?: boolean
}

const sequencesText = defineModel<string>('sequencesText', { required: true })
const sequenceType = defineModel<'amino_acid' | 'dna'>('sequenceType', { required: true })

const props = defineProps<{
  parsedSequences: BatchPreviewRow[]
  showParamColumns: boolean
}>()

function formatExtraParams(p: SpreadsheetRow['params']): string {
  if (!p) return ''
  const parts: string[] = []
  if (p.upstream_flank) parts.push(`5'接头:${p.upstream_flank.slice(0, 8)}${p.upstream_flank.length > 8 ? '…' : ''}`)
  if (p.downstream_flank) parts.push(`3'接头:${p.downstream_flank.slice(0, 8)}${p.downstream_flank.length > 8 ? '…' : ''}`)
  if (p.homology_arm !== undefined) parts.push(`臂长:${p.homology_arm}bp`)
  if (p.homology_arm_5 || p.homology_arm_3) parts.push('自定义臂')
  if (p.optimize_codons !== undefined) parts.push(`优化:${p.optimize_codons ? '是' : '否'}`)
  if (p.codon_strategy) parts.push(p.codon_strategy === 'harmonize' ? '策略:协调' : '策略:MaxCAI')
  if (p.codon_profile) parts.push(p.codon_profile === 'high_expression' ? '高表达表' : '全基因组表')
  if (p.keep_restriction_sites !== undefined) parts.push(p.keep_restriction_sites ? '保留位点' : '无缝')
  return parts.join(' / ')
}

const hasExtraColumns = computed(() =>
  props.showParamColumns && props.parsedSequences.some((r) => !!formatExtraParams(r.params))
)

const emit = defineEmits<{
  'file-change': [ev: Event]
  'download-template': []
  'load-examples': []
  'name-edit': [index: number, value: string]
  'remove-row': [index: number]
}>()

const fileInput = ref<HTMLInputElement | null>(null)

function pickFile() {
  fileInput.value?.click()
}
</script>

<template>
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
        输入序列（FASTA（&gt;名称 行）或用空行 / --- 分隔多个序列）
      </label>
      <textarea
        v-model="sequencesText"
        class="form-input sequence-input"
        placeholder=">A01-1 + 换行 + 序列，空行分隔下一条；或不用 FASTA 头，直接用空行/---分隔裸序列"
        rows="12"
      ></textarea>
      <div class="input-actions">
        <button type="button" @click="pickFile" class="btn btn-secondary btn-small">
          上传文件（FASTA / Excel / CSV）
        </button>
        <button type="button" @click="emit('download-template')" class="btn btn-secondary btn-small">
          下载表格模板
        </button>
        <input
          ref="fileInput" type="file" accept=".fasta,.fa,.fna,.txt,.xlsx,.xlsm,.csv,.tsv"
          style="display: none" @change="emit('file-change', $event)"
        />
        <button type="button" @click="emit('load-examples')" class="btn btn-secondary btn-small">
          加载示例
        </button>
        <span class="sequence-count">
          已识别 {{ parsedSequences.length }} 个序列
        </span>
      </div>
    </div>

    <!-- 解析预览表：名称可编辑、长度、合法性；任一行带参数列时展示参数 -->
    <div v-if="parsedSequences.length" class="preview-table-wrap">
      <table class="preview-table">
        <thead>
          <tr>
            <th>#</th><th>名称</th><th>长度</th><th>状态</th>
            <th v-if="showParamColumns">来源</th>
            <template v-if="showParamColumns">
              <th>载体</th><th>克隆方法</th><th>酶</th><th>排除酶</th>
              <th v-if="hasExtraColumns">进阶参数</th>
            </template>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, i) in parsedSequences" :key="i"
              :class="{ 'row-invalid': !validateParsed(row.sequence, sequenceType) }">
            <td>{{ i + 1 }}</td>
            <td>
              <input
                class="form-input name-input" :value="row.name"
                :title="row.named ? '来自 FASTA 头行' : '推断名，可修改'"
                @input="emit('name-edit', i, ($event.target as HTMLInputElement).value)"
              />
            </td>
            <td>{{ row.sequence.length }}</td>
            <td>
              <span v-if="validateParsed(row.sequence, sequenceType)" class="ok">✓</span>
              <span v-else class="bad">字符不合法</span>
            </td>
            <template v-if="showParamColumns">
              <td>
                <span v-if="row.fromSheet" class="sheet-badge">表格</span>
                <span v-else class="src-text">粘贴</span>
              </td>
              <td>
                {{ row.params?.vector || '—' }}<span
                  v-if="row.params?.vector_source"
                  class="vec-src-badge">{{ row.params.vector_source === 'inline' ? '自传' : '库' }}</span>
              </td>
              <td>{{ row.params?.cloning_method || '—' }}</td>
              <td>
                {{ row.params?.enzyme_5 || row.params?.enzyme || '—'
                }}{{ row.params?.enzyme_3 ? ' / ' + row.params.enzyme_3 : '' }}
              </td>
              <td>{{ (row.params?.exclude_enzymes || []).join('、') || '—' }}</td>
              <td v-if="hasExtraColumns">{{ formatExtraParams(row.params) || '—' }}</td>
            </template>
            <td>
              <button type="button" class="btn btn-small btn-secondary" @click="emit('remove-row', i)">
                移除
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="showParamColumns" class="hint-text">
        「—」= 该项用批量页统一设置；表格行参数来自上传文件（可在文件里修改后重新上传）
      </p>
    </div>
  </div>
</template>

<style scoped>
.form-section {
  background: white;
  padding: 1.5rem;
  border-radius: 0.75rem;
  box-shadow: var(--shadow);
}

.form-section h2 {
  font-size: 1.125rem;
  margin-bottom: 1rem;
  color: var(--primary-color);
}

.sequence-input {
  font-family: 'JetBrains Mono', monospace;
  font-size: 0.875rem;
  resize: vertical;
}

.input-actions {
  display: flex;
  align-items: center;
  gap: 1rem;
  margin-top: 0.5rem;
}

.sequence-count {
  color: var(--text-secondary);
  font-size: 0.875rem;
}

.hint-text {
  font-size: 0.8rem;
  color: var(--text-secondary);
  margin-top: 0.25rem;
}

.preview-table-wrap {
  margin-top: 1rem;
  overflow-x: auto;
}

.preview-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.875rem;
}

.preview-table th,
.preview-table td {
  border-bottom: 1px solid var(--border-color, #e5e7eb);
  padding: 0.4rem 0.6rem;
  text-align: left;
}

.preview-table .row-invalid td {
  background: #fef2f2;
}

.preview-table .name-input {
  padding: 0.25rem 0.5rem;
  font-size: 0.85rem;
}

.preview-table .ok {
  color: #10b981;
}

.preview-table .bad {
  color: #ef4444;
  font-size: 0.8rem;
}

.sheet-badge {
  background: #dbeafe;
  color: #1d4ed8;
  border-radius: 999px;
  padding: 0 0.5rem;
  font-size: 0.75rem;
}

.src-text {
  color: var(--text-secondary);
  font-size: 0.75rem;
}

.vec-src-badge {
  margin-left: 0.35rem;
  background: #e0e7ff;
  color: #3730a3;
  border-radius: 999px;
  padding: 0 0.4rem;
  font-size: 0.7rem;
}
</style>
