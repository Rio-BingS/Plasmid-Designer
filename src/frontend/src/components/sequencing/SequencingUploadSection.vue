<script setup lang="ts">
import type { SequencingReferenceParse } from '@/api'
import ReliableZoneInputs from '@/components/sequencing/ReliableZoneInputs.vue'
import PolyThresholdInputs from '@/components/sequencing/PolyThresholdInputs.vue'
import { designEnzymes, saveDesignEnzymes, normalizeEnzymes } from '@/utils/designEnzymes'
import type { ReliableZone } from '@/utils/reliableZone'

defineProps<{
  visible: boolean
  referenceFile: File | null
  reads: File[]
  conflictNames: string[]
  replacedAutoName: string
  ignoredNames: string[]
  scopePresets: NonNullable<SequencingReferenceParse['scope_presets']>
  scopeDefault: SequencingReferenceParse['default_preset']
  scopeLoading: boolean
  scopeError: string
  canAnalyze: boolean
  analyzing: boolean
  errorMsg: string
}>()

const emit = defineEmits<{
  (e: 'add-files', files: File[] | FileList | null | undefined): void
  (e: 'remove-read', file: File): void
  (e: 'clear-reads'): void
  (e: 'clear-reference'): void
  (e: 'normalize-min-q'): void
  (e: 'select-preset', value: string): void
  (e: 'analyze'): void
}>()

const scopeKind = defineModel<'preset' | 'custom'>('scopeKind', { required: true })
const scopePreset = defineModel<string>('scopePreset', { required: true })
const customScope = defineModel<string>('customScope', { required: true })
const minQ = defineModel<number>('minQ', { required: true })
const allowDecompose = defineModel<boolean>('allowDecompose', { required: true })
const reliableZone = defineModel<ReliableZone>('reliableZone', { required: true })

import { ref } from 'vue'

const dragOver = ref(false)

interface FsEntry {
  isFile: boolean
  isDirectory: boolean
  file: (cb: (f: File) => void, err?: (e: unknown) => void) => void
  createReader: () => { readEntries: (cb: (entries: FsEntry[]) => void, err?: (e: unknown) => void) => void }
}

async function walkEntries(entries: FsEntry[]): Promise<File[]> {
  const out: File[] = []
  async function walk(entry: FsEntry) {
    if (entry.isFile) {
      const f = await new Promise<File | null>((res) => entry.file(res, () => res(null)))
      if (f) out.push(f)
    } else if (entry.isDirectory) {
      const reader = entry.createReader()
      let batch: FsEntry[] = []
      do {
        batch = await new Promise<FsEntry[]>((res) => reader.readEntries(res, () => res([])))
        for (const child of batch) await walk(child)
      } while (batch.length)
    }
  }
  for (const e of entries) await walk(e)
  return out
}

function onDrop(e: DragEvent) {
  dragOver.value = false
  const dt = e.dataTransfer
  if (!dt) return
  const entries: FsEntry[] = []
  for (const item of Array.from(dt.items || [])) {
    const entry = (item as unknown as { webkitGetAsEntry?: () => FsEntry | null }).webkitGetAsEntry?.()
    if (entry) entries.push(entry)
  }
  if (entries.length) {
    walkEntries(entries).then((files) => emit('add-files', files))
  } else {
    emit('add-files', dt.files)
  }
}

function onFilePick(e: Event) {
  emit('add-files', (e.target as HTMLInputElement).files)
  ;(e.target as HTMLInputElement).value = ''
}

function onFolderPick(e: Event) {
  emit('add-files', (e.target as HTMLInputElement).files)
  ;(e.target as HTMLInputElement).value = ''
}
</script>

<template>
  <div
    v-show="visible"
    class="upload-area"
    :class="{ drag: dragOver }"
    @dragover.prevent="dragOver = true"
    @dragleave="dragOver = false"
    @drop.prevent="onDrop"
  >
    <p class="upload-title">🔬 Sanger 测序结果验证</p>
    <p class="upload-hint">
      把<b>参考序列文件</b>（图谱 .gb / .fasta / .dna）与 <b>.ab1 测序文件</b>放在同一个文件夹，
      拖入文件夹或选择文件，系统自动识别并完成解析、修剪、比对、拼接与突变注释
    </p>
    <div class="upload-btns">
      <label class="upload-btn">
        选择文件
        <input type="file" multiple accept=".ab1,.gb,.gbk,.genbank,.fasta,.fa,.fna,.dna" hidden @change="onFilePick" />
      </label>
      <label class="upload-btn secondary">
        选择文件夹
        <input type="file" multiple webkitdirectory hidden @change="onFolderPick" />
      </label>
    </div>

    <div v-if="referenceFile || reads.length" class="staged-files">
      <div v-if="referenceFile" class="ref-staged">
        <span class="stage-label">参考序列</span>
        <span class="file-chip ref">
          🧬 {{ referenceFile.name }}
          <button class="file-remove" title="移除参考" aria-label="移除参考序列" @click="emit('clear-reference')">×</button>
        </span>
      </div>
      <div v-if="reads.length" class="reads-staged">
        <span class="stage-label">测序文件 × {{ reads.length }}</span>
        <button class="clear-btn" title="清空全部 .ab1 测序文件" aria-label="清空全部 AB1 测序文件" @click="emit('clear-reads')">一键清除</button>
        <span v-for="f in reads" :key="f.name + f.size" class="file-chip">
          {{ f.name }} ({{ (f.size / 1024).toFixed(0) }}KB)
          <button class="file-remove" :title="`移除 ${f.name}`" :aria-label="`移除测序文件 ${f.name}`" @click="emit('remove-read', f)">×</button>
        </span>
      </div>
      <p v-if="conflictNames.length" class="stage-note">
        已忽略多余的参考文件：{{ conflictNames.join('、') }}（一次只能分析一个参考序列）
      </p>
      <p v-if="replacedAutoName" class="stage-note">
        已用文件里的参考替换深链带入的 {{ replacedAutoName }}
      </p>
      <p v-if="ignoredNames.length" class="stage-note">
        已忽略无关文件：{{ ignoredNames.slice(0, 5).join('、') }}{{ ignoredNames.length > 5 ? ' 等' : '' }}
      </p>
    </div>
    <p v-else class="stage-empty">尚未选择文件：需要 1 个参考序列文件 + 至少 1 个 .ab1</p>

    <div class="cds-mode scope-picker">
      <label class="scope-title">
        <b>验证范围</b>
        <span class="scope-hint">
          结论只对声明的范围负责；选中 CDS 预设即目的基因模式（范围 = CDS + 两端接合区，全质粒比对不裁参考），通用引物（M13F/T7 等）无需与 CDS 同名
        </span>
      </label>
      <div v-if="referenceFile" class="scope-presets">
        <button
          v-for="p in scopePresets"
          :key="p.value"
          type="button"
          class="scope-btn"
          :class="{ active: scopeKind === 'preset' && scopePreset === p.value }"
          :title="p.reason"
          @click="emit('select-preset', p.value)"
        >
          {{ p.label }}
        </button>
        <button
          type="button"
          class="scope-btn"
          :class="{ active: scopeKind === 'custom' }"
          title="输入元件名 / 数字区间 / 多段（; 分隔）/ 「全质粒」「插入片段」「接合区」"
          @click="scopeKind = 'custom'"
        >自定义…</button>
      </div>
      <input
        v-if="scopeKind === 'custom'"
        v-model="customScope"
        class="scope-custom-input"
        type="text"
        placeholder="元件名 / 301-900 / 多段用 ; 分隔 / 「插入片段」「接合区」"
      />
      <p v-if="!referenceFile" class="stage-note">选择参考序列后显示范围预设</p>
      <p v-else-if="scopeLoading" class="stage-note">正在解析参考特征…</p>
      <p v-else-if="scopeDefault && scopeKind === 'preset'" class="stage-note">
        默认 {{ scopeDefault.value }}——{{ scopeDefault.reason }}；可切换预设或自定义
      </p>
      <p v-if="scopeError" class="error-msg">{{ scopeError }}</p>
    </div>

    <details class="advanced">
      <summary>高级参数</summary>
      <label>
        末端修剪 Q 阈值（0-60，默认 20）
        <input v-model.number="minQ" type="number" min="0" max="60" @change="emit('normalize-min-q')" />
      </label>
      <label><input v-model="allowDecompose" type="checkbox" /> 混合样品自动解卷积（需 tracy）</label>
      <ReliableZoneInputs v-model="reliableZone" />
      <label>
        设计用酶（可选，逗号分隔，如 EcoRI,BamHI；留空自动推断）
        <input
          type="text"
          :value="designEnzymes"
          placeholder="留空：参考标注 → 插入片段两端单切酶 → 全质粒单切酶"
          @change="saveDesignEnzymes(normalizeEnzymes(($event.target as HTMLInputElement).value))"
        />
      </label>
    </details>
    <PolyThresholdInputs />
    <p v-if="errorMsg" class="error-msg" role="alert">{{ errorMsg }}</p>
    <button class="analyze-btn" :disabled="!canAnalyze || analyzing" @click="emit('analyze')">
      {{ analyzing ? '分析中…' : '开始自动分析' }}
    </button>
    <p v-if="!referenceFile && reads.length" class="hint-missing">
      还差参考序列文件（.gb / .fasta / .dna）
    </p>
    <p v-if="referenceFile && !reads.length" class="hint-missing">
      还差 .ab1 测序文件
    </p>
  </div>
</template>

<style scoped>
.upload-area {
  border: 2px dashed var(--border-color, #ddd);
  border-radius: 10px;
  padding: 1.5rem;
  text-align: center;
}
.upload-area.drag { border-color: var(--primary-color, #45B7D1); background: rgba(69,183,209,0.05); }
.upload-title { font-weight: 600; margin-bottom: 0.25rem; }
.upload-hint { font-size: 0.85rem; color: var(--text-secondary, #888); margin-bottom: 0.75rem; }
.upload-btns { display: flex; gap: 0.6rem; justify-content: center; margin-bottom: 0.75rem; }
.upload-btn {
  display: inline-block; padding: 0.5rem 1.2rem; background: var(--primary-color, #45B7D1);
  color: #fff; border-radius: 6px; cursor: pointer; font-size: 0.9rem;
}
.upload-btn.secondary { background: var(--text-secondary, #8aa0b4); }

.staged-files {
  display: flex; flex-direction: column; gap: 0.5rem; align-items: flex-start;
  max-width: 640px; margin: 0 auto; text-align: left;
}
.stage-label { flex-shrink: 0; font-size: 0.8rem; color: var(--text-secondary, #888); margin-right: 0.5rem; }
.ref-staged, .reads-staged { display: flex; flex-wrap: wrap; align-items: center; }
.file-chip.ref { background: #F0FAF2; border: 1px solid #BFE5C8; }
.stage-note { font-size: 0.78rem; color: #B26A00; margin: 0; }
.stage-empty { font-size: 0.85rem; color: var(--text-secondary, #999); margin: 0.25rem 0 0; }
.hint-missing { font-size: 0.8rem; color: #B26A00; margin: 0.35rem 0 0; }
.file-chip {
  background: var(--bg-secondary, #f5f5f5); padding: 0.25rem 0.6rem; border-radius: 999px;
  font-size: 0.8rem; display: inline-flex; align-items: center; gap: 0.35rem;
}
.file-remove { border: none; background: none; cursor: pointer; font-size: 1rem; color: #c00; }
.clear-btn {
  border: 1px solid var(--border-color, #ddd); background: #fff; color: #c0392b;
  border-radius: 999px; font-size: 0.72rem; padding: 0.1rem 0.55rem; cursor: pointer;
}
.clear-btn:hover { background: #FDE8E8; border-color: #E8A5A5; }
.advanced { margin-top: 0.75rem; font-size: 0.85rem; text-align: left; display: inline-block; }
.advanced label { display: block; margin: 0.35rem 0; }
.cds-mode {
  margin-top: 0.9rem; padding: 0.6rem 0.75rem; border: 1px dashed var(--border-color, #ddd);
  border-radius: 8px; font-size: 0.82rem; text-align: left; display: flex;
  flex-direction: column; gap: 0.3rem;
}
.scope-title { display: flex; flex-direction: column; gap: 0.2rem; }
.scope-hint { color: var(--text-secondary, #999); font-size: 0.76rem; font-weight: 400; }
.scope-presets { display: flex; flex-wrap: wrap; gap: 0.35rem; margin-top: 0.2rem; }
.scope-btn {
  border: 1px solid #CBD5E1; background: #FFF; color: #334155; border-radius: 6px;
  padding: 0.2rem 0.6rem; font-size: 0.78rem; cursor: pointer;
}
.scope-btn.active { background: #1D4ED8; border-color: #1D4ED8; color: #FFF; font-weight: 600; }
.scope-custom-input {
  padding: 0.3rem 0.55rem; border: 1px solid #CBD5E1; border-radius: 6px; font-size: 0.8rem;
}
.analyze-btn {
  display: block; margin: 1rem auto 0; padding: 0.6rem 2rem; border: none;
  background: #2E9E44; color: #fff; border-radius: 6px; cursor: pointer; font-size: 1rem;
}
.analyze-btn:disabled { background: #aaa; cursor: not-allowed; }
.error-msg { color: #c0392b; font-size: 0.85rem; margin-top: 0.5rem; }
</style>
