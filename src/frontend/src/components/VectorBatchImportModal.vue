<script setup lang="ts">
/** 批量导入载体对话框（从 VectorsView.vue 迁出，纯搬运） */
import { ref } from 'vue'
import { batchImportVectors } from '@/api'

const show = defineModel<boolean>({ default: false })
const emit = defineEmits<{ imported: [] }>()

const batchNcbiIds = ref('')
const batchImporting = ref(false)
const batchResult = ref('')

async function handleBatchImport() {
  const ids = batchNcbiIds.value.split('\n').map(s => s.trim()).filter(Boolean)
  if (ids.length === 0) return
  try {
    batchImporting.value = true
    batchResult.value = ''
    const result = await batchImportVectors(ids)
    batchResult.value = `成功导入 ${result.ncbi.length} 个载体` +
      (result.errors.length > 0 ? `，${result.errors.length} 个失败` : '')
    emit('imported')
  } catch (e: any) {
    batchResult.value = `批量导入失败: ${e.response?.data?.detail || e.message}`
  } finally {
    batchImporting.value = false
  }
}
</script>

<template>
  <div v-if="show" class="modal-overlay" @click.self="show = false">
    <div class="modal">
      <div class="modal-header">
        <h2>批量导入载体</h2>
        <button class="btn-close" @click="show = false">✕</button>
      </div>
      <div class="modal-body">
        <p class="hint">输入 NCBI 序列 ID，每行一个</p>
        <textarea v-model="batchNcbiIds" placeholder="例：&#10;JX185437.1&#10;HQ670549.1" rows="5" class="form-textarea"></textarea>
        <div v-if="batchResult" :class="['result-msg', batchResult.includes('成功') ? 'success' : 'error']">
          {{ batchResult }}
        </div>
      </div>
      <div class="modal-footer">
        <button class="btn btn-secondary" @click="show = false">取消</button>
        <button class="btn btn-primary" :disabled="!batchNcbiIds.trim() || batchImporting" @click="handleBatchImport">
          {{ batchImporting ? '导入中...' : '批量导入' }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 遮罩 / 面板 / 关闭按钮基础外观与其他 modal 保持一致（结构与 class 不变） */
.modal-overlay {
  position: fixed;
  inset: 0;
  display: flex;
  justify-content: center;
  align-items: center;
  background: rgb(15 23 42 / 0.5);
  background: color-mix(in srgb, var(--color-surface-inverse) 50%, transparent);
  z-index: var(--z-modal);
}
.modal {
  background: var(--color-surface-card);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
  width: 90%;
  max-width: 500px;
  max-height: 85vh;
  overflow-y: auto;
}
.modal-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--space-5) var(--space-6);
  border-bottom: 1px solid var(--color-border-subtle);
}
.modal-header h2 {
  font-size: var(--font-size-lg);
  margin: 0;
}
.btn-close {
  background: none;
  border: none;
  cursor: pointer;
  font-size: var(--font-size-xl);
  color: var(--color-text-secondary);
  padding: 0;
}
.btn-close:hover {
  color: var(--color-text-primary);
}
.modal-body {
  padding: var(--space-6);
}
.modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-6);
  border-top: 1px solid var(--color-border-subtle);
}
.hint {
  font-size: var(--font-size-base);
  color: var(--color-text-secondary);
  margin-bottom: var(--space-4);
}
.result-msg {
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  font-size: var(--font-size-base);
  margin-top: var(--space-3);
}
.result-msg.success {
  background: var(--color-success-bg);
  color: var(--color-success-ink);
}
.result-msg.error {
  background: var(--color-danger-bg);
  color: var(--color-danger-ink);
}
</style>
