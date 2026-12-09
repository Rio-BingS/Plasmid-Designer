<script setup lang="ts">
/**
 * 步骤 4「预览与提交」的预览部分：构建体示意图 + 不可用时的原因说明。
 *
 * 预览不可用（缺载体 / 缺两把不同的酶 / 单位点无切点几何 / 同源臂不足 15bp）
 * 时不渲染空卡片，直接告诉用户缺什么、怎么补——不让人对着空白猜。
 */
import RestrictionPreviewCard from '@/components/RestrictionPreview.vue'
import type { RestrictionPreview } from '@/types'

defineProps<{
  preview: RestrictionPreview | null
  previewLoading: boolean
  previewError: string
  /** 当前参数组合是否支持预览 */
  applicable: boolean
  /** 不可用原因（applicable 为 false 时展示） */
  unavailableReason: string
}>()

const allowBackboneCuts = defineModel<boolean>('allowBackboneCuts', { required: true })
const selectedCutPair = defineModel<[number, number] | null>('selectedCutPair', { required: true })
</script>

<template>
  <div class="form-section preview-section">
    <h2>构建体预览</h2>
    <p class="hint-text">
      预览用占位基因跑一遍真实组装：图上的基因、位点、启动子位置就是提交后拿到的构建体
      （被切走的片段已经不在里面）。预览失败不影响提交。
    </p>

    <RestrictionPreviewCard
      v-if="applicable"
      v-model:allow-backbone-cuts="allowBackboneCuts"
      v-model:cut-pair="selectedCutPair"
      :preview="preview"
      :loading="previewLoading"
      :error="previewError"
    />
    <p v-else class="preview-unavailable" role="status">
      <strong>当前参数暂不出预览图：</strong>{{ unavailableReason }}
    </p>
  </div>
</template>

<style scoped>
.form-section h2 {
  font-size: var(--font-size-lg);
  margin-bottom: var(--space-4);
  color: var(--color-accent);
}

.hint-text {
  font-size: var(--font-size-xs);
  margin-top: 0.35rem;
  margin-bottom: var(--space-3);
}

.preview-unavailable {
  margin-top: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border: 1px dashed var(--color-border-strong);
  border-radius: var(--radius-md);
  background: var(--color-surface-sunken);
  font-size: var(--font-size-sm);
  color: var(--color-text-secondary);
}

.preview-unavailable strong {
  color: var(--color-text-primary);
}
</style>
