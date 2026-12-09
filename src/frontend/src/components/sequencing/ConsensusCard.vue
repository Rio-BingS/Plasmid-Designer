<script setup lang="ts">
/**
 * 共识序列卡（拼接结果 + 导出）
 *
 * 从 SequencingPanel.vue 拆出的子组件：共识序列分段渲染（与参考差异
 * 位黄色高亮）与 FASTA/GenBank 导出。导出走父组件注入的回调——
 * exportConsensus 需要 analysis_id，下载动作与后端调用细节留在父组件，
 * 本组件只管「仅导出实测覆盖区」开关（coveredOnly 由父组件持有默认值）。
 *
 * 拼接结果默认只显示 read 实测拼出的片段（consensus.segments）：全长共识为了
 * 坐标对齐，用参考碱基填充了未测位置，整段显示时看起来就是参考序列。
 * 关掉「仅实测覆盖区」时显示全长，未测的参考填充以灰色区分。
 */
import { computed } from 'vue'
import type { SequencingAnalysis } from '@/api'

const props = defineProps<{
  analysis: SequencingAnalysis
  /** 默认 true（部分测序是常规策略：只导出 read 实测覆盖区域） */
  coveredOnly?: boolean
}>()

const coveredOnly = defineModel<boolean>('coveredOnly', { default: true })

const emit = defineEmits<{
  (e: 'download', format: string): void
}>()

type Piece = { text: string; diff: boolean; filled: boolean }

/** 共识下标 → 是否为 read 实测（旧记录无 segments 时全部视为实测，保持原显示） */
const segments = computed(() => props.analysis.consensus.segments ?? null)
const measured = computed(() => {
  const segs = segments.value
  if (!segs) return null
  const mask = new Uint8Array(props.analysis.consensus.sequence.length)
  for (const g of segs) mask.fill(1, g.cons_start - 1, g.cons_end)
  return mask
})
const assembledLen = computed(() =>
  props.analysis.consensus.assembled_length
  ?? segments.value?.reduce((n, g) => n + g.sequence.length, 0)
  ?? props.analysis.consensus.sequence.length)

const diffAt = computed(() => {
  const s = new Set<number>()
  for (const d of props.analysis.consensus.diffs || []) {
    if (d.cons_index != null) s.add(d.cons_index)
  }
  return s
})

/** 把共识序列 [from, to)（0 起始）切成高亮/填充分段 */
function pieces(from: number, to: number): Piece[] {
  const seq = props.analysis.consensus.sequence
  const mask = measured.value
  const out: Piece[] = []
  for (let i = from; i < to; i++) {
    const d = diffAt.value.has(i)
    const f = mask ? mask[i] === 0 : false
    const last = out[out.length - 1]
    if (last && last.diff === d && last.filled === f) last.text += seq[i]
    else out.push({ text: seq[i], diff: d, filled: f })
  }
  return out
}

/** 仅实测：每个片段一块；否则全长一块 */
const blocks = computed(() => {
  const segs = segments.value
  if (coveredOnly.value && segs) {
    return segs.map((g, i) => ({
      key: `${g.cons_start}`,
      title: `片段 ${i + 1}/${segs.length} · 参考 ${g.ref_start}–${g.ref_end} · ${g.sequence.length} bp`,
      pieces: pieces(g.cons_start - 1, g.cons_end),
    }))
  }
  return [{ key: 'all', title: '', pieces: pieces(0, props.analysis.consensus.sequence.length) }]
})
const hasFilled = computed(() => !!measured.value && measured.value.includes(0))
</script>

<template>
  <div class="consensus-box">
    <div class="trace-toolbar">
      <h4 class="section-title">
        拼接结果（测序实测 {{ assembledLen }} bp<template v-if="segments">，{{ segments.length }} 段</template>）
      </h4>
      <div>
        <label class="cov-only-toggle" title="只显示/导出 read 实测拼出的区域（FASTA 按段、GenBank 未测位置 N 屏蔽）；关闭后显示全长，未测位置为参考填充">
          <input type="checkbox" v-model="coveredOnly">仅实测覆盖区
        </label>
        <button class="mini-btn" @click="emit('download', 'fasta')">导出 FASTA</button>
        <button class="mini-btn" @click="emit('download', 'genbank')">导出 GenBank</button>
      </div>
    </div>
    <p v-if="segments && !segments.length" class="hint">没有 read 比对到参考上，无法拼接。</p>
    <div v-for="b in blocks" :key="b.key" class="cons-block">
      <div v-if="b.title" class="cons-seg-title">{{ b.title }}</div>
      <pre class="consensus-pre"><span v-for="(s, i) in b.pieces" :key="i" :class="{ 'cons-diff': s.diff, 'cons-filled': s.filled }">{{ s.text }}</span></pre>
    </div>
    <p v-if="!coveredOnly && hasFilled" class="hint cons-hint">
      灰色 = 未测位置，用参考序列填充以保持坐标对齐，不是测序结果
    </p>
    <p v-if="analysis.consensus.diffs?.length" class="hint cons-hint">
      黄色高亮 = 共识序列与参考不同的位点（由测序证据投票写入，点击上方差异明细可核对峰图与比对）
    </p>
  </div>
</template>

<style scoped>
/* 共识卡样式：随模板从 SequencingPanel.vue 迁入 */
.consensus-box { background: transparent; border: none; border-radius: 0; padding: 0; }
.trace-toolbar { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: var(--space-1); }
.section-title { margin-bottom: var(--space-2); }
.hint { color: var(--color-text-muted); font-size: var(--font-size-sm); }
.mini-btn {
  border: 1px solid var(--color-border-subtle); background: var(--color-surface-card); border-radius: var(--radius-xs);
  font-size: var(--font-size-xs); padding: var(--space-1) var(--space-2); cursor: pointer; margin-left: var(--space-1);
}
.mini-btn:hover { background: var(--color-surface-sunken); }
.cov-only-toggle {
  font-size: var(--font-size-xs); margin-right: var(--space-2); cursor: pointer;
  display: inline-flex; align-items: center; gap: var(--space-1);
  vertical-align: middle; color: var(--color-text-secondary);
}
.cons-block + .cons-block { margin-top: var(--space-2); }
.cons-seg-title { font-size: var(--font-size-xs); color: var(--color-text-secondary); margin-bottom: var(--space-1); }
.consensus-pre {
  font-family: var(--font-mono); font-size: var(--font-size-xs); line-height: var(--line-height-base);
  background: var(--color-surface-sunken); padding: var(--space-3); border-radius: var(--radius-sm);
  max-height: 260px; overflow: auto; white-space: pre-wrap; word-break: break-all;
}
.cons-diff { background: #FFF3B8; border-radius: var(--radius-xs); padding: 0 1px; }
.cons-filled { color: #c0c4cc; }
.cons-hint { margin-top: var(--space-2); }
</style>
