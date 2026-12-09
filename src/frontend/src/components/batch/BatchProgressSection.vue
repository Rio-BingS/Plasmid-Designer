<script setup lang="ts">
import { computed } from 'vue'
import type { BatchProgress } from '@/types'

const props = defineProps<{
  progress: BatchProgress
  batchReport: any
}>()

const emit = defineEmits<{
  'view-result': [designId: string]
  'download-primers': []
  'download-batch': []
  'reset': []
  'go-home': []
}>()

/** 失败项逐条列出（只展示后端已返回的状态，不引入任何重试语义） */
const failedItems = computed(() =>
  (props.progress.errors ?? []).map((err, i) => ({
    key: `${i}`,
    label: err.sequence_name
      ? err.sequence_name
      : err.index !== undefined
        ? `第 ${err.index + 1} 条序列`
        : `第 ${i + 1} 条序列`,
    message: err.error || '未知错误',
  })),
)

const progressColor = computed(() => {
  if (props.progress.status === 'completed') return 'var(--color-success)'
  if (props.progress.failed > 0) return 'var(--color-danger)'
  return 'var(--color-accent)'
})
</script>

<template>
  <div class="progress-section">
    <h2>设计进度</h2>

    <div class="progress-bar-container">
      <div class="progress-info">
        <span>已完成: {{ progress.completed }} / {{ progress.total }}</span>
        <span v-if="progress.failed > 0" class="failed-count">
          失败: {{ progress.failed }}
        </span>
      </div>
      <div class="progress-bar">
        <div
          class="progress-fill"
          :style="{
            width: progress.progress_percent + '%',
            backgroundColor: progressColor,
          }"
        ></div>
      </div>
      <div class="progress-percent">
        {{ Number(progress.progress_percent ?? 0).toFixed(1) }}%
      </div>
    </div>

    <!-- 结果列表 -->
    <div v-if="progress.results?.length" class="results-list">
      <h3>已完成</h3>
      <div class="result-cards">
        <button
          v-for="result in progress.results"
          :key="result.design_id"
          type="button"
          class="result-card"
          @click="emit('view-result', result.design_id)"
        >
          <div class="result-header">
            <span class="result-name">{{ result.sequence_name || result.design_id }}</span>
            <span class="result-status" :class="result.status">{{ result.status }}</span>
          </div>
          <div class="result-meta">
            <span class="result-id">{{ result.design_id }}</span>
            <span v-if="(result.warnings_count ?? 0) > 0" class="warn-badge"
                  title="有需要人工核对的警告">⚠ {{ result.warnings_count }}</span>
          </div>
          <div class="result-metrics">
            <span v-if="result.cai">CAI: {{ result.cai.toFixed(3) }}</span>
            <span v-if="result.gc_content">GC: {{ result.gc_content.toFixed(1) }}%</span>
            <span v-if="result.primer_count">引物: {{ result.primer_count }}</span>
          </div>
        </button>
      </div>
    </div>

    <!-- 失败项：逐条列出序列名与原因 -->
    <div v-if="failedItems.length" class="errors-list">
      <h3>失败项（{{ failedItems.length }}）</h3>
      <p class="hint-text">以下序列未产出设计结果；修正后请重新提交整批任务。</p>
      <ol class="failed-items">
        <li v-for="item in failedItems" :key="item.key" class="error-item">
          <strong>{{ item.label }}：</strong>{{ item.message }}
        </li>
      </ol>
    </div>

    <!-- 汇总报告 -->
    <div v-if="batchReport" class="report-section">
      <h3>汇总报告</h3>
      <div class="report-stats">
        <span>成功率: {{ batchReport.summary.success_rate.toFixed(1) }}%</span>
        <span>完成: {{ batchReport.summary.completed }} / {{ batchReport.summary.total }}</span>
        <span v-if="batchReport.summary.failed > 0">失败: {{ batchReport.summary.failed }}</span>
      </div>
    </div>

    <!-- 完成操作 -->
    <div v-if="progress.status === 'completed'" class="completion-actions">
      <button type="button" class="btn btn-secondary" @click="emit('download-primers')">
        下载引物订购表 (TSV)
      </button>
      <button type="button" class="btn btn-primary" @click="emit('download-batch')">
        下载所有结果 (ZIP)
      </button>
      <button type="button" class="btn btn-secondary" @click="emit('reset')">
        新建批量任务
      </button>
      <button type="button" class="btn btn-secondary" @click="emit('go-home')">
        返回首页
      </button>
    </div>
  </div>
</template>

<style scoped>
.progress-section h2 {
  margin-bottom: var(--space-4);
  color: var(--color-accent);
  font-size: var(--font-size-lg);
}

.progress-bar-container {
  padding: var(--space-5);
  border-radius: var(--radius-lg);
  background: var(--color-surface-card);
  box-shadow: var(--shadow-sm);
}

.progress-info {
  display: flex;
  justify-content: space-between;
  margin-bottom: var(--space-2);
  font-size: var(--font-size-base);
}

.failed-count {
  color: var(--color-danger);
}

.progress-bar {
  height: var(--space-3);
  overflow: hidden;
  border-radius: var(--radius-pill);
  background: var(--color-surface-sunken);
}

.progress-fill {
  height: 100%;
  transition: width var(--duration-base) var(--ease-standard);
}

.progress-percent {
  margin-top: var(--space-2);
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
  text-align: right;
}

.results-list {
  margin-top: var(--space-6);
}

.results-list h3 {
  margin-bottom: var(--space-3);
  font-size: var(--font-size-md);
}

.result-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr));
  gap: var(--space-3);
}

.result-card {
  width: 100%;
  padding: var(--space-3);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-md);
  background: var(--color-surface-card);
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: border-color var(--duration-base) var(--ease-standard);
}

.result-card:hover {
  border-color: var(--color-accent);
}

.result-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.result-name {
  font-weight: var(--font-weight-semibold);
}

.result-status {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--color-success-bg);
  color: var(--color-success-ink);
  font-size: var(--font-size-xs);
}

.result-status.failed {
  background: var(--color-danger-bg);
  color: var(--color-danger-ink);
}

.result-meta {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-1);
}

.result-id {
  color: var(--color-text-secondary);
  font-family: var(--font-mono);
  font-size: var(--font-size-xs);
}

.warn-badge {
  padding: 0 var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--color-warning-bg);
  color: var(--color-warning-ink);
  font-size: var(--font-size-xs);
}

.result-metrics {
  display: flex;
  gap: var(--space-3);
  margin-top: var(--space-2);
  color: var(--color-text-secondary);
  font-size: var(--font-size-sm);
}

.errors-list {
  margin-top: var(--space-6);
}

.failed-items {
  margin: 0;
  padding-left: 1.4rem;
}

.error-item {
  margin-bottom: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-left: 3px solid var(--color-danger);
  border-radius: 0 var(--radius-xs) var(--radius-xs) 0;
  background: var(--color-danger-bg);
  font-size: var(--font-size-base);
}

.report-section {
  margin-top: var(--space-6);
  padding: var(--space-5);
  border-radius: var(--radius-lg);
  background: var(--color-surface-card);
  box-shadow: var(--shadow-sm);
}

.report-stats {
  display: flex;
  gap: var(--space-6);
  font-size: var(--font-size-base);
}

.completion-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: var(--space-3);
  margin-top: var(--space-6);
}
</style>
