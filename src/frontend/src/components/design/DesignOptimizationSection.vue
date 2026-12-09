<script setup lang="ts">
/**
 * 步骤 3「优化与高级参数」：密码子优化（仅氨基酸输入时出现）。
 *
 * 排除酶切位点、GC 范围等只在启用优化后才出现，避免无关控件占位。
 */
import EnzymeAutocomplete from '@/components/EnzymeAutocomplete.vue'
import type { CodonTable } from '@/types'

defineProps<{
  sequenceType: 'amino_acid' | 'dna'
  enzymeMap: Record<string, { recognition_sequence?: string; is_type_iis?: boolean }>
  codonTables: CodonTable[]
  excludeEnzymesApplicable: boolean
}>()

const optimizeCodons = defineModel<boolean>('optimizeCodons', { required: true })
const targetSpecies = defineModel<string>('targetSpecies', { required: true })
const gcMin = defineModel<number>('gcMin', { required: true })
const gcMax = defineModel<number>('gcMax', { required: true })
const excludeEnzymes = defineModel<string[]>('excludeEnzymes', { required: true })
</script>

<template>
  <div v-if="sequenceType === 'amino_acid'" class="form-section">
    <h2>密码子优化</h2>

    <div class="form-group checkbox-group">
      <label class="checkbox-label">
        <input v-model="optimizeCodons" type="checkbox" />
        <span>启用密码子优化</span>
      </label>
      <p class="hint-text">关闭则按输入序列直接反翻译/使用，不做密码子偏好调整。</p>
    </div>

    <div v-if="optimizeCodons" class="optimize-params">
      <div class="form-group">
        <label class="form-label">目标物种</label>
        <select v-model="targetSpecies" class="form-select">
          <option value="ecoli">E. coli</option>
          <option value="human">Human</option>
          <option value="yeast">Yeast</option>
          <option value="cho">CHO</option>
        </select>
        <p v-if="codonTables.length" class="hint-text">
          可用密码子表: {{ codonTables.map(t => t.name || t.id).join(', ') }}
        </p>
      </div>

      <div class="form-group">
        <label class="form-label">GC含量范围: {{ gcMin }}% - {{ gcMax }}%</label>
        <div class="range-inputs">
          <input v-model.number="gcMin" type="range" min="20" max="50" />
          <input v-model.number="gcMax" type="range" min="50" max="80" />
        </div>
      </div>

      <div v-if="excludeEnzymesApplicable" class="form-group">
        <label class="form-label">排除的限制酶位点（可选）</label>
        <EnzymeAutocomplete v-model="excludeEnzymes" :enzymes="enzymeMap" multiple placeholder="输入以搜索要排除的酶…" />
        <p class="hint-text">仅对氨基酸输入且启用密码子优化时生效；DNA 输入或关闭优化时会自动忽略</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.form-section h2 {
  font-size: var(--font-size-lg);
  margin-bottom: var(--space-4);
  color: var(--color-accent);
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

.optimize-params {
  margin-top: var(--space-4);
}

.range-inputs {
  display: flex;
  gap: var(--space-4);
}

.range-inputs input {
  flex: 1;
}

.hint-text {
  font-size: var(--font-size-xs);
  margin-top: 0.35rem;
}
</style>
