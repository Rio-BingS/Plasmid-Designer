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

.pool-note {
  font-size: 0.8rem;
  font-weight: normal;
  color: var(--text-secondary);
}

.pool-list {
  margin-top: 0.75rem;
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
}

.pool-item {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  padding: 0.4rem 0.75rem;
  border: 1px solid var(--border-color, #e5e7eb);
  border-radius: 0.5rem;
}

.pool-name {
  font-weight: 600;
  font-size: 0.875rem;
}

.pool-meta {
  color: var(--text-secondary);
  font-size: 0.8rem;
  flex: 1;
}
</style>
