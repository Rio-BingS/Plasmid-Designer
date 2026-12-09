<script setup lang="ts">
/** 上传载体文件对话框（从 VectorsView.vue 迁出，纯搬运） */
import { ref } from 'vue'
import { uploadVectorFile } from '@/api'

const show = defineModel<boolean>({ default: false })
const emit = defineEmits<{ uploaded: [] }>()

const uploadFile = ref<File | null>(null)
const uploading = ref(false)
const uploadResult = ref('')

function handleFileSelect(event: Event) {
  const input = event.target as HTMLInputElement
  if (input.files && input.files.length > 0) {
    uploadFile.value = input.files[0]
  }
}

async function handleUpload() {
  if (!uploadFile.value) return
  try {
    uploading.value = true
    uploadResult.value = ''
    const result = await uploadVectorFile(uploadFile.value)
    uploadResult.value = `导入成功: ${result.vector.name} (${result.vector.length} bp, ${result.vector.features} 个特征)`
    emit('uploaded')
  } catch (e: any) {
    uploadResult.value = `导入失败: ${e.response?.data?.detail || e.message}`
  } finally {
    uploading.value = false
  }
}
</script>

<template>
  <div v-if="show" class="modal-overlay" @click.self="show = false">
    <div class="modal">
      <div class="modal-header">
        <h2>上传载体文件</h2>
        <button class="btn-close" @click="show = false">✕</button>
      </div>
      <div class="modal-body">
        <p class="hint">支持 GenBank (.gb, .gbk) 格式文件</p>
        <input type="file" accept=".gb,.gbk,.dna" @change="handleFileSelect" class="file-input" />
        <div v-if="uploadResult" :class="['result-msg', uploadResult.includes('成功') ? 'success' : 'error']">
          {{ uploadResult }}
        </div>
      </div>
      <div class="modal-footer">
        <button class="btn btn-secondary" @click="show = false">取消</button>
        <button class="btn btn-primary" :disabled="!uploadFile || uploading" @click="handleUpload">
          {{ uploading ? '上传中...' : '导入' }}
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
.file-input {
  width: 100%;
  padding: var(--space-2);
  border: 1px dashed var(--color-border-strong);
  border-radius: var(--radius-md);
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
