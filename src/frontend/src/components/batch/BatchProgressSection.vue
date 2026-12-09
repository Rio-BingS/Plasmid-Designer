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

const progressColor = computed(() => {
  if (props.progress.status === 'completed') return '#10B981'
  if (props.progress.failed > 0) return '#EF4444'
  return '#4F46E5'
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

    <!-- 错误列表 -->
    <div v-if="progress.errors?.length" class="errors-list">
      <h3>错误</h3>
      <div v-for="(err, i) in progress.errors" :key="i" class="error-item">
        <strong>{{ err.sequence_name }}:</strong> {{ err.error }}
      </div>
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
  font-size: 1.125rem;
  margin-bottom: 1rem;
  color: var(--primary-color);
}

.progress-bar-container {
  background: white;
  padding: 1.25rem;
  border-radius: 0.75rem;
  box-shadow: var(--shadow);
}

.progress-info {
  display: flex;
  justify-content: space-between;
  margin-bottom: 0.5rem;
  font-size: 0.875rem;
}

.failed-count {
  color: #ef4444;
}

.progress-bar {
  height: 0.625rem;
  background: #e5e7eb;
  border-radius: 999px;
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  transition: width 0.4s ease;
}

.progress-percent {
  margin-top: 0.5rem;
  text-align: right;
  font-size: 0.875rem;
  color: var(--text-secondary);
}

.results-list {
  margin-top: 1.5rem;
}

.results-list h3 {
  font-size: 1rem;
  margin-bottom: 0.75rem;
}

.result-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 0.75rem;
}

.result-card {
  width: 100%;
  background: white;
  color: inherit;
  font: inherit;
  text-align: left;
  border: 1px solid #e5e7eb;
  border-radius: 0.5rem;
  padding: 0.75rem;
  cursor: pointer;
  transition: border-color 0.2s;
}

.result-card:hover {
  border-color: var(--primary-color);
}

.result-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.result-name {
  font-weight: 600;
}

.result-status {
  font-size: 0.75rem;
  padding: 0.1rem 0.5rem;
  border-radius: 999px;
  background: #d1fae5;
  color: #059669;
}

.result-status.failed {
  background: #fee2e2;
  color: #dc2626;
}

.result-meta {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin-top: 0.25rem;
}

.result-id {
  color: var(--text-secondary);
  font-size: 0.75rem;
  font-family: 'JetBrains Mono', monospace;
}

.warn-badge {
  color: #b45309;
  background: #fef3c7;
  border-radius: 999px;
  padding: 0 0.5rem;
  font-size: 0.75rem;
}

.result-metrics {
  display: flex;
  gap: 0.75rem;
  margin-top: 0.5rem;
  font-size: 0.8rem;
  color: var(--text-secondary);
}

.errors-list {
  margin-top: 1.5rem;
}

.error-item {
  background: #fef2f2;
  border-left: 3px solid #ef4444;
  padding: 0.5rem 0.75rem;
  margin-bottom: 0.5rem;
  font-size: 0.875rem;
  border-radius: 0 0.25rem 0.25rem 0;
}

.report-section {
  margin-top: 1.5rem;
  background: white;
  padding: 1.25rem;
  border-radius: 0.75rem;
  box-shadow: var(--shadow);
}

.report-stats {
  display: flex;
  gap: 1.5rem;
  font-size: 0.875rem;
}

.completion-actions {
  margin-top: 1.5rem;
  display: flex;
  gap: 0.75rem;
  justify-content: center;
  flex-wrap: wrap;
}
</style>
