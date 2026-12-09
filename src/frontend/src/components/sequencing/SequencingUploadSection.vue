<script setup lang="ts">
import type { SequencingReferenceParse } from '@/api'
import ReliableZoneInputs from '@/components/sequencing/ReliableZoneInputs.vue'
import PolyThresholdInputs from '@/components/sequencing/PolyThresholdInputs.vue'
import { designEnzymes, saveDesignEnzymes, normalizeEnzymes } from '@/utils/designEnzymes'
import { formatPolyThresholds, loadPolyThresholds, type PolyThresholds } from '@/utils/polyThresholds'
import type { ReliableZone } from '@/utils/reliableZone'

const props = defineProps<{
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

// U-X24：分析进行中的过程反馈——只复用已有前端状态（文件数 / 参数 / 范围），
// 不新增后端阶段字段，也不伪造步骤名或进度百分比。
const analyzeStatus = computed(() => {
  const z = reliableZone.value
  const parts = [
    props.referenceFile ? `参考 ${props.referenceFile.name}` : '参考未选择',
    `${props.reads.length} 条 read`,
    `末端修剪 Q ≥ ${minQ.value}`,
    scopeKind.value === 'custom'
      ? `范围 ${customScope.value.trim() || '未填写'}`
      : `范围 ${scopePreset.value}`,
    `可信区 ${z.frontHard}/${z.frontGray}/${z.tailGray}/${z.tailHard}`,
  ]
  if (allowDecompose.value) parts.push('混合样品自动解卷积')
  return parts.join(' · ')
})

// U-X28：当前预设的判定依据可见化（原来只挂在 title 上）
const activePresetReason = computed(
  () => props.scopePresets.find((p) => p.value === scopePreset.value)?.reason || '',
)

// U-X30：上传区只显示 poly 阈值摘要，可编辑入口在分析后的工作台顶栏（共用同一份本地设置）
const polySummary = ref(formatPolyThresholds(loadPolyThresholds()))
function onPolyChange(t: PolyThresholds) { polySummary.value = formatPolyThresholds(t) }

// U-X25：失败信息置顶并播报；滚动到可见处（happy-dom 无 scrollIntoView，需 typeof 守卫）
const errorEl = ref<HTMLElement | null>(null)
watch(() => props.errorMsg, (msg) => {
  if (!msg) return
  nextTick(() => {
    const el = errorEl.value
    if (el && typeof el.scrollIntoView === 'function') el.scrollIntoView({ block: 'nearest' })
  })
})

import { computed, nextTick, ref, watch } from 'vue'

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
    <!-- U-X25：分析失败信息置顶（原位置在整块表单最底部） -->
    <p v-if="errorMsg" ref="errorEl" class="error-msg upload-error" role="alert" aria-live="assertive">{{ errorMsg }}</p>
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
      <p v-if="referenceFile && scopeKind === 'preset' && activePresetReason" class="scope-reason">
        {{ scopePreset }}：{{ activePresetReason }}
      </p>
      <p v-if="!referenceFile" class="stage-note">选择参考序列后显示范围预设</p>
      <p v-else-if="scopeLoading" class="stage-note">正在解析参考特征…</p>
      <p v-else-if="scopeDefault && scopeKind === 'preset'" class="stage-note">
        默认 {{ scopeDefault.value }}——{{ scopeDefault.reason }}；可切换预设或自定义
      </p>
      <p v-if="scopeError" class="error-msg" role="alert">{{ scopeError }}</p>
    </div>

    <details class="advanced">
      <summary>
        高级参数
        <span class="adv-poly">poly 阈值 {{ polySummary }}</span>
      </summary>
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
      <PolyThresholdInputs @change="onPolyChange" />
      <p class="stage-note">
        poly 阈值与分析后的工作台顶栏共用同一份本地设置；分析完成后可在顶栏调整并只重跑判定。
      </p>
    </details>

    <!-- U-X23：主操作区固定在上传区底部可见处，不再被高级参数挤到最深处 -->
    <div class="upload-cta">
      <button class="analyze-btn" :disabled="!canAnalyze || analyzing" @click="emit('analyze')">
        {{ analyzing ? '分析中…' : '开始自动分析' }}
      </button>
      <!-- U-X24：进行中说明本次分析实际用的输入与参数（只复用已有前端状态） -->
      <p v-if="analyzing" class="analyze-status" role="status" aria-live="polite">
        正在解析、修剪、比对与判读，完成后自动展示结论（{{ analyzeStatus }}）
      </p>
      <p v-if="!referenceFile && reads.length" class="hint-missing">
        还差参考序列文件（.gb / .fasta / .dna）
      </p>
      <p v-if="referenceFile && !reads.length" class="hint-missing">
        还差 .ab1 测序文件
      </p>
    </div>
  </div>
</template>

<style scoped>
.upload-area {
  border: 2px dashed var(--color-border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-6);
  text-align: center;
}
.upload-area.drag { border-color: var(--color-info); background: var(--color-info-bg); }
.upload-title { font-weight: var(--font-weight-semibold); margin-bottom: var(--space-1); }
.upload-hint { font-size: var(--font-size-sm); color: var(--color-text-muted); margin-bottom: var(--space-3); }
.upload-btns { display: flex; gap: var(--space-2); justify-content: center; margin-bottom: var(--space-3); }
.upload-btn {
  display: inline-block; padding: var(--space-2) var(--space-5); background: var(--color-info);
  color: var(--color-on-accent); border-radius: var(--radius-sm); cursor: pointer; font-size: var(--font-size-base);
}
.upload-btn.secondary { background: var(--color-text-muted); }

.staged-files {
  display: flex; flex-direction: column; gap: var(--space-2); align-items: flex-start;
  max-width: 640px; margin: 0 auto; text-align: left;
}
.stage-label { flex-shrink: 0; font-size: var(--font-size-sm); color: var(--color-text-muted); margin-right: var(--space-2); }
.ref-staged, .reads-staged { display: flex; flex-wrap: wrap; align-items: center; }
.file-chip.ref { background: var(--color-success-bg); border: 1px solid var(--color-success-border); }
.stage-note { font-size: var(--font-size-xs); color: var(--color-warning); margin: 0; }
.stage-empty { font-size: var(--font-size-sm); color: var(--color-text-muted); margin: var(--space-1) 0 0; }
.hint-missing { font-size: var(--font-size-sm); color: var(--color-warning); margin: var(--space-1) 0 0; }
.file-chip {
  background: var(--color-surface-sunken); padding: var(--space-1) var(--space-2); border-radius: var(--radius-pill);
  font-size: var(--font-size-sm); display: inline-flex; align-items: center; gap: var(--space-1);
}
.file-remove { border: none; background: none; cursor: pointer; font-size: var(--font-size-md); color: var(--color-danger); }
.clear-btn {
  border: 1px solid var(--color-border-subtle); background: var(--color-surface-card); color: var(--color-danger);
  border-radius: var(--radius-pill); font-size: var(--font-size-xs); padding: var(--space-1) var(--space-2); cursor: pointer;
}
.clear-btn:hover { background: var(--color-danger-bg); border-color: var(--color-danger-border); }
.advanced { margin-top: var(--space-3); font-size: var(--font-size-sm); text-align: left; display: inline-block; }
.advanced label { display: block; margin: var(--space-1) 0; }
.cds-mode {
  margin-top: var(--space-4); padding: var(--space-2) var(--space-3); border: 1px dashed var(--color-border-subtle);
  border-radius: var(--radius-sm); font-size: var(--font-size-sm); text-align: left; display: flex;
  flex-direction: column; gap: var(--space-1);
}
.scope-title { display: flex; flex-direction: column; gap: var(--space-1); }
.scope-hint { color: var(--color-text-muted); font-size: var(--font-size-xs); font-weight: var(--font-weight-regular); }
.scope-presets { display: flex; flex-wrap: wrap; gap: var(--space-1); margin-top: var(--space-1); }
.scope-custom-input {
  padding: var(--space-1) var(--space-2); border: 1px solid var(--color-border-strong); border-radius: var(--radius-sm); font-size: var(--font-size-sm);
}
.analyze-btn {
  display: block; margin: var(--space-4) auto 0; padding: var(--space-2) var(--space-8); border: none;
  background: var(--color-success); color: var(--color-text-inverse); border-radius: var(--radius-sm); cursor: pointer; font-size: var(--font-size-md);
}
.analyze-btn:disabled { background: var(--color-text-muted); cursor: not-allowed; }
.error-msg { color: var(--color-danger); font-size: var(--font-size-sm); margin-top: var(--space-2); }
.upload-error {
  margin: 0 auto var(--space-3); max-width: 640px; text-align: left;
  padding: var(--space-2) var(--space-3); border: 1px solid var(--color-danger-border);
  background: var(--color-danger-bg); border-radius: var(--radius-sm);
}
.scope-reason { font-size: var(--font-size-xs); color: var(--color-text-secondary); margin: 0; }
.adv-poly { margin-left: var(--space-2); font-size: var(--font-size-xs); color: var(--color-text-muted); }
.upload-cta {
  position: sticky; bottom: 0; margin-top: var(--space-4); padding-top: var(--space-3);
  background: var(--color-surface-card); text-align: center;
}
.upload-cta .analyze-btn { margin-top: 0; }
.analyze-status { font-size: var(--font-size-sm); color: var(--color-text-secondary); margin: var(--space-2) auto 0; max-width: 640px; }
</style>
