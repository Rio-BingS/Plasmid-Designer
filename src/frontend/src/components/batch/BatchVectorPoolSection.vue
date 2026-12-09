<script setup lang="ts">
import { ref } from 'vue'
import type { DesignVectorPayload } from '@/types'
import { formatApiError, uploadDesignVector } from '@/api'

const vectorPool = defineModel<DesignVectorPayload[]>({ required: true })
const emit = defineEmits<{
  error: [message: string]
}>()

const poolUploading = ref(false)
const poolInput = ref<HTMLInputElement | null>(null)

function pickPoolFiles() {
  poolInput.value?.click()
}

async function onPoolFilesChange(ev: Event) {
  const input = ev.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  if (!files.length) return
  poolUploading.value = true
  emit('error', '')
  const failed: string[] = []
  for (const f of files) {
    try {
      const payload = await uploadDesignVector(f)
      // 同名覆盖（重新上传更新版本）
      vectorPool.value = [
        ...vectorPool.value.filter((v) => v.name !== payload.name),
        payload,
      ]
    } catch (e: any) {
      failed.push(`${f.name}: ${formatApiError(e, '解析失败')}`)
    }
  }
  if (failed.length) emit('error', `部分载体解析失败——${failed.join('；')}`)
  poolUploading.value = false
  input.value = ''
}

function removeFromPool(name: string) {
  vectorPool.value = vectorPool.value.filter((v) => v.name !== name)
}
</script>

<template>
  <div class="form-section pool-section">
    <h2>第一步：批量上传载体 <span class="pool-note">（自己上传载体，不入库，仅本次批量使用）</span></h2>
    <div class="input-actions">
      <button type="button" @click="pickPoolFiles" class="btn btn-secondary btn-small" :disabled="poolUploading">
        {{ poolUploading ? '解析中...' : '选择载体文件（可多选）' }}
      </button>
      <input
        ref="poolInput" type="file" multiple
        accept=".gb,.gbk,.genbank,.gbff,.fa,.fasta,.fna,.dna"
        style="display: none" @change="onPoolFilesChange"
      />
      <span class="sequence-count">已上传 {{ vectorPool.length }} 个载体（载体名 = 文件名去扩展名）</span>
    </div>
    <div v-if="vectorPool.length" class="pool-list">
      <div v-for="v in vectorPool" :key="v.id + v.name" class="pool-item">
        <span class="pool-name">{{ v.name }}</span>
        <span class="pool-meta">{{ v.sequence.length }} bp · {{ v.topology === 'circular' ? '环状' : '线性' }}</span>
        <button type="button" class="btn btn-small btn-secondary" @click="removeFromPool(v.name)">移除</button>
      </div>
    </div>
    <p class="hint-text">表格参数列「载体来源=自己上传载体」的行按这里的载体名引用；「载体库」的行不依赖本区块</p>
  </div>
</template>

<style scoped>
.form-section h2 {
  margin-bottom: var(--space-4);
  color: var(--color-accent);
  font-size: var(--font-size-lg);
}

.input-actions {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  margin-top: var(--space-2);
}

.sequence-count {
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
}

.hint-text {
  margin-top: var(--space-1);
}

.pool-note {
  color: var(--color-text-secondary);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-regular);
}

.pool-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin-top: var(--space-3);
}

.pool-item {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-md);
}

.pool-name {
  font-size: var(--font-size-base);
  font-weight: var(--font-weight-semibold);
}

.pool-meta {
  flex: 1;
  color: var(--color-text-secondary);
  font-size: var(--font-size-sm);
}
</style>
