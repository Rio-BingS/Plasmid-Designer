<script setup lang="ts">
/**
 * 证据包面板（goal T22；A 5.4）
 *
 * 点击变体/未决位点/混合位点行时多 read 堆叠对齐显示：该位 ±10 峰的四通道
 * 小图（后端纯 Python 生成 SVG）+ 调用/Q/峰强比/评分/伪迹表与判定理由。
 * Markdown 证据包可整包下载（单样品，脱离系统后仍可核对）。
 */
import { ref, watch } from 'vue'
import {
  downloadEvidencePack, getEvidencePack,
  type EvidencePackData,
} from '@/api'

const props = defineProps<{
  analysisId: string
  sampleName: string
  focusRefPos: number | null
}>()

const emit = defineEmits<{ (e: 'close'): void }>()

const pack = ref<EvidencePackData | null>(null)
const loading = ref(false)
const downloading = ref(false)
const errorMsg = ref('')
const lastFailedAction = ref<'load' | 'download'>('load')
const current = ref<number | null>(null)   // 当前展示的位点 ref_pos

async function loadPack(): Promise<void> {
  loading.value = true
  errorMsg.value = ''
  lastFailedAction.value = 'load'
  try {
    pack.value = await getEvidencePack(props.analysisId)
  } catch (e) {
    errorMsg.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

watch(() => props.focusRefPos, async (pos) => {
  if (pos == null) return
  current.value = pos
  if (!pack.value) {
    await loadPack()
  }
}, { immediate: true })

function kindText(kind: string): string {
  if (kind.startsWith('variant_')) return kind === 'variant_resequence' ? '建议重测' : '建议核对峰图'
  const map: Record<string, string> = {
    confirmed_variant: '确证差异', unresolved_variant: '未决差异',
    unresolved_site: '未决位点', overlap_discordance: '重叠区分歧',
    primer_mismatch: '引物校验', orf_annotation_suspect: 'ORF 标注疑点',
    critical_element_variant: '关键元件差异', junction_variant: '接合区差异',
    unaligned_hq_segment: '端部未比对', structural_breakpoint: '结构断点',
  }
  return map[kind] ?? kind
}

/** 可信度三档（goal v3 W15，PL G2）：旧记录无 tier 时降级显示 '-' */
const TIER_ZH: Record<string, string> = { high: '高', medium: '中', low: '低' }

function artifactText(a: string | null | undefined): string {
  const map: Record<string, string> = {
    compression: '压缩区', dye_blob: '染料团', short_slippage: '短滑移',
  }
  return a ? (map[a] ?? a) : '-'
}

async function download(): Promise<void> {
  // 下载失败写进既有 errorMsg 展示位（pack-error），不再静默无反馈
  downloading.value = true
  errorMsg.value = ''
  lastFailedAction.value = 'download'
  try {
    await downloadEvidencePack(props.analysisId, props.sampleName)
  } catch (e) {
    errorMsg.value = e instanceof Error ? e.message : String(e)
  } finally {
    downloading.value = false
  }
}

async function retry(): Promise<void> {
  if (lastFailedAction.value === 'download' && pack.value) {
    await download()
    return
  }
  await loadPack()
}
</script>

<template>
  <div class="pack-overlay" @click.self="emit('close')">
    <div class="pack-panel">
      <div class="pack-head">
        <h4 class="section-title">证据包{{ current ? `：位点 ${current}` : '' }}</h4>
        <div class="pack-actions">
          <button class="btn btn-sm" :disabled="loading || downloading" @click="download">下载 Markdown 证据包</button>
          <button class="btn btn-sm" @click="emit('close')">关闭</button>
        </div>
      </div>
      <div v-if="errorMsg" class="pack-error">
        <span>{{ errorMsg }}</span>
        <button class="btn btn-sm pack-retry-btn" :disabled="loading || downloading" @click="retry">重试</button>
      </div>
      <div v-if="loading" class="pack-loading">正在生成证据包…</div>
      <template v-else-if="pack">
        <div class="pack-sites">
          <button v-for="s in pack.sites" :key="`${s.ref_pos}-${s.kind}`"
                  class="chip" :class="{ active: s.ref_pos === current }"
                  @click="current = s.ref_pos">
            {{ s.ref_pos }} · {{ kindText(s.kind) }}
          </button>
          <span v-if="!pack.sites.length" class="pack-empty">无需要出图的位点</span>
        </div>
        <template v-for="s in pack.sites" :key="`body-${s.ref_pos}-${s.kind}`">
          <div v-if="s.ref_pos === current" class="pack-body">
            <p class="pack-detail">{{ s.detail || s.label }}</p>
            <table class="seq-table">
              <thead>
                <tr><th>read</th><th>read 位</th><th>调用</th><th>Q</th>
                    <th>峰强比</th><th title="可信度三档——p_real 未完成真实数据校准，不作为概率使用">可信度</th><th>伪迹</th></tr>
              </thead>
              <tbody>
                <tr v-for="r in s.reads" :key="r.read">
                  <td>{{ r.read }}</td>
                  <td>{{ r.read_pos ?? '-' }}</td>
                  <td class="mono">{{ r.call || '-' }}</td>
                  <td>{{ r.q ?? '-' }}</td>
                  <td>{{ r.mutant_pct ?? '-' }}</td>
                  <td>{{ TIER_ZH[r.tier ?? ''] ?? '-' }}</td>
                  <td>{{ artifactText(r.artifact) }}</td>
                </tr>
              </tbody>
            </table>
            <div v-for="r in s.reads" :key="`svg-${r.read}`" class="pack-svg">
              <div class="pack-read-name">{{ r.read }}（位点 ±10 峰，A 绿 / C 蓝 / G 黑 / T 红）</div>
              <div v-if="r.svg" class="pack-svg-box" v-html="r.svg"></div>
              <div v-else class="pack-nosvg">该 read 无峰图数据</div>
            </div>
          </div>
        </template>
      </template>
    </div>
  </div>
</template>

<style scoped>
.pack-overlay { position: fixed; inset: 0; background: color-mix(in srgb, var(--color-surface-inverse) 35%, transparent); z-index: var(--z-modal);
  display: flex; align-items: center; justify-content: center; }
.pack-panel { background: var(--color-surface-card); border-radius: var(--radius-sm); max-width: 860px;
  width: min(92vw, 860px); max-height: 86vh; overflow: auto; padding: var(--space-4) var(--space-4); }
.pack-head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); }
.pack-actions { display: flex; gap: var(--space-2); }
.pack-sites { display: flex; flex-wrap: wrap; gap: var(--space-2); margin: var(--space-3) 0; }
.chip { border: 1px solid var(--color-border-subtle); background: transparent; border-radius: var(--radius-pill);
  padding: var(--space-1) var(--space-3); cursor: pointer; font-size: var(--font-size-xs); }
.chip.active { background: var(--color-info); color: var(--color-on-accent); border-color: transparent; }
.pack-body { margin-top: var(--space-2); }
.pack-detail { color: var(--color-text-secondary); margin: var(--space-1) 0 var(--space-3); }
.pack-svg { margin: var(--space-3) 0; }
.pack-read-name { font-size: var(--font-size-xs); color: var(--color-text-secondary); margin-bottom: var(--space-1); }
.pack-svg-box :deep(svg) { width: 100%; height: auto; border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-xs); }
.pack-nosvg, .pack-empty, .pack-loading { color: var(--color-text-muted); font-size: var(--font-size-sm); }
.pack-error { color: var(--color-danger); font-size: var(--font-size-sm); display: flex; align-items: center; gap: var(--space-3); margin: var(--space-2) 0; }
.pack-retry-btn { flex-shrink: 0; }
</style>
