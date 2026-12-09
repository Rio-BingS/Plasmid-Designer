<script setup lang="ts">
import { computed } from 'vue'
import type { SequencingAnalysis } from '@/api'
import PolyThresholdInputs from '@/components/sequencing/PolyThresholdInputs.vue'
import { formatPolyThresholds, type PolyThresholds } from '@/utils/polyThresholds'

const props = defineProps<{
  analysis: SequencingAnalysis
  uploadExpanded: boolean
  effectiveScopePresets: { value: string; label: string; reason: string }[]
  scopeBusy: boolean
  scopeBarError: string
  polyBusy: boolean
  polyError: string
  evidenceDownloading: boolean
  consensusError: string
  heroStatus: {
    kind: string
    label: string
    rawStatus: string
    headline: string
    actionHint: string
    focusPos: number | null
  }
  heroCdsStats: { total: number; ok: number } | null
  heroCoveredRange: string
  meanReadQ: string | null
  reviewQueueLength: number
  reviewedCount: number
}>()

const emit = defineEmits<{
  (e: 'toggle-upload'): void
  (e: 'apply-scope', text: string): void
  (e: 'clear-scope-memory'): void
  (e: 'poly-rejudge', thresholds: PolyThresholds): void
  (e: 'download-consensus', format: string): void
  (e: 'export-evidence-md'): void
  (e: 'jump-pos', pos: number): void
}>()

function scopeMatchesVerdict(value: string): boolean {
  const sc = props.analysis.verdict?.scope
  if (!sc?.declared) return false
  const el = sc.elements ?? []
  return value === '全质粒' ? el.length === 0 : el.includes(value)
}

// U-X28：当前命中的预设，其判定依据从 title 提升为可见文字
const activePresetReason = computed(
  () => props.effectiveScopePresets.find((p) => scopeMatchesVerdict(p.value))?.reason || '',
)

// U-X29：已声明范围但没有 preset 按钮处于高亮时，如实说明是自定义范围（只读提示，
// 不改动 scopeMatchesVerdict 与任何按钮高亮口径）
const customScopeNote = computed(() => {
  const sc = props.analysis.verdict?.scope
  if (!sc?.declared || sc.source === 'measured') return ''
  if (props.effectiveScopePresets.some((p) => scopeMatchesVerdict(p.value))) return ''
  return [...(sc.elements ?? []), ...(sc.ranges ?? []).map(([a, b]) => `${a}-${b}`)].join('、')
})
</script>

<template>
  <!-- 紧凑工作台顶栏（样品信息 + 范围切换 + poly 阈值 + 快速导出 + 导入切换） -->
  <div class="workbench-topbar">
    <div class="wtb-left">
      <span class="wtb-dot" :class="heroStatus.kind"></span>
      <span class="wtb-sample">{{ analysis.sample_name || '当前分析结果' }}</span>
      <span class="wtb-chip mono">
        {{ analysis.reference_length.toLocaleString() }} bp - {{ analysis.circular === false ? '线性' : '环状' }}
      </span>
      <button type="button" class="wtb-btn" @click="emit('toggle-upload')">
        {{ uploadExpanded ? '▾ 收起导入区' : '▸ 导入新文件 / 调参数' }}
      </button>
    </div>

    <div class="wtb-right">
      <div v-if="analysis.verdict" class="scope-bar">
        <span class="scope-bar-label">范围:</span>
        <div class="scope-seg-group">
          <button
            type="button"
            class="scope-seg-btn"
            :disabled="scopeBusy"
            :class="{ active: !(analysis.verdict?.scope?.declared) }"
            title="不声明范围：结论只对已测区段负责（范围外未评估）"
            @click="emit('apply-scope', '')"
          >按实测</button>
          <button
            v-for="p in effectiveScopePresets"
            :key="p.value"
            type="button"
            class="scope-seg-btn"
            :class="{
              active: analysis.verdict?.scope?.declared
                && analysis.verdict.scope.source !== 'measured'
                && scopeMatchesVerdict(p.value)
            }"
            :title="p.reason"
            :disabled="scopeBusy"
            @click="emit('apply-scope', p.value)"
          >{{ p.label }}</button>
        </div>
        <span v-if="!analysis.verdict.scope?.declared" class="scope-bar-reason">
          结论只对已测区段负责，范围外未评估
        </span>
        <span v-else-if="activePresetReason" class="scope-bar-reason">{{ activePresetReason }}</span>
        <span v-if="customScopeNote" class="scope-bar-reason">
          当前范围：自定义（{{ customScopeNote }}）
        </span>
        <span v-if="analysis.verdict.scope?.declared && analysis.verdict.scope.remembered" class="scope-bar-note">
          已记忆
          <button
            type="button"
            class="scope-btn sm"
            :disabled="scopeBusy"
            title="清除这条参考上的范围记忆，之后分析回到未声明口径"
            @click="emit('clear-scope-memory')"
          >清除</button>
        </span>
        <span v-if="scopeBusy" class="stage-note">重算中…</span>
        <span v-else-if="scopeBarError" class="error-msg" role="alert">{{ scopeBarError }}</span>
      </div>

      <details v-if="analysis.verdict && analysis.analysis_id" class="poly-th-result">
        <summary>
          poly 阈值
          <template v-if="analysis.verdict.poly_thresholds">（{{ formatPolyThresholds(analysis.verdict.poly_thresholds) }}）</template>
        </summary>
        <div class="poly-th-pop">
          <PolyThresholdInputs
            :analysis-id="analysis.analysis_id"
            :busy="polyBusy"
            :applied="analysis.verdict.poly_thresholds ?? null"
            @rejudge="(t) => emit('poly-rejudge', t)"
          />
          <p v-if="polyError" class="error-msg" role="alert">{{ polyError }}</p>
        </div>
      </details>

      <div class="wtb-exports">
        <button type="button" class="wtb-btn" @click="emit('download-consensus', 'fasta')">导出 FASTA</button>
        <button type="button" class="wtb-btn" @click="emit('download-consensus', 'genbank')">GenBank</button>
        <button
          v-if="analysis.analysis_id"
          type="button"
          class="wtb-btn"
          :disabled="evidenceDownloading"
          title="下载单样品完整 Markdown 证据包（含异常位点峰图矢量图与逐 read 判定表）"
          @click="emit('export-evidence-md')"
        >{{ evidenceDownloading ? '生成中…' : '证据包 MD' }}</button>
        <span v-if="consensusError" class="error-msg" role="alert">{{ consensusError }}</span>
      </div>
    </div>
  </div>

  <!-- 全宽实验验收条（Hero Lab Sign-Off Ribbon） -->
  <section class="hero-signoff" :class="heroStatus.kind">
    <div class="hero-left">
      <span class="hero-badge" :class="heroStatus.kind">{{ heroStatus.label }}</span>
      <div class="hero-text">
        <div class="hero-headline">
          {{ heroStatus.headline }}
          <button
            v-if="heroStatus.focusPos"
            type="button"
            class="hero-pos-link mono"
            @click="emit('jump-pos', heroStatus.focusPos)"
          >
            定位 pos {{ heroStatus.focusPos }} →
          </button>
        </div>
        <div class="hero-sub">{{ heroStatus.actionHint }}</div>
      </div>
    </div>
    <div class="hero-telemetry">
      <div class="ht-item">
        <span class="ht-label">实测覆盖</span>
        <span class="ht-val mono">
          {{ analysis.consensus.coverage_percent }}%
          <small v-if="heroCoveredRange">({{ heroCoveredRange }})</small>
        </span>
      </div>
      <div class="ht-item">
        <span class="ht-label">Reads 质量</span>
        <span class="ht-val mono ok">
          {{ analysis.reads.length }} 条<small v-if="meanReadQ"> / Q{{ meanReadQ }}</small>
        </span>
      </div>
      <div v-if="heroCdsStats" class="ht-item">
        <span class="ht-label">已覆盖 CDS</span>
        <span class="ht-val mono">{{ heroCdsStats.ok }}/{{ heroCdsStats.total }} <small>蛋白一致</small></span>
      </div>
      <div class="ht-item">
        <span class="ht-label">{{ reviewQueueLength || reviewedCount ? '人工复核' : '检出差异' }}</span>
        <span class="ht-val mono" :class="(reviewQueueLength || analysis.variants.length) ? 'warn' : 'ok'">
          <template v-if="reviewQueueLength || reviewedCount">
            {{ reviewedCount }}/{{ reviewQueueLength + reviewedCount }} 已确认
          </template>
          <template v-else>{{ analysis.variants.length }} 处</template>
        </span>
      </div>
    </div>
  </section>
</template>

<style scoped>

.workbench-topbar {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: var(--space-2) var(--space-4);
  padding: var(--space-2) var(--space-3); background: var(--color-surface-card); border: 1px solid var(--color-border-subtle); border-radius: var(--radius-md);
}
.wtb-left, .wtb-right { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); }
.wtb-dot { width: 8px; height: 8px; border-radius: 50%; flex: none; background: var(--color-text-muted); }
.wtb-dot.ok { background: var(--color-success); }
.wtb-dot.fail { background: var(--color-danger); }
.wtb-dot.warn { background: var(--color-warning-border); }
.wtb-sample { font-weight: var(--font-weight-bold); font-size: var(--font-size-base); color: var(--color-text-primary); }
.wtb-chip {
  font-size: var(--font-size-xs); color: var(--color-text-muted); background: var(--color-surface-page); border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-sm); padding: var(--space-1) var(--space-2);
}
.wtb-btn {
  border: 1px solid var(--color-border-strong); background: var(--color-surface-page); color: var(--color-text-secondary); border-radius: var(--radius-sm);
  font-size: var(--font-size-xs); padding: var(--space-1) var(--space-2); cursor: pointer; transition: background-color var(--duration-fast) var(--ease-standard), border-color var(--duration-fast) var(--ease-standard);
}
.wtb-btn:hover { background: var(--color-surface-card); border-color: var(--color-text-muted); color: var(--color-text-primary); }
.wtb-exports { display: inline-flex; gap: var(--space-1); padding-left: var(--space-2); border-left: 1px solid var(--color-border-subtle); }

.scope-bar { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-1) var(--space-2); font-size: var(--font-size-xs); }
.scope-bar-label { font-weight: var(--font-weight-medium); color: var(--color-text-muted); }
.scope-seg-group {
  display: inline-flex; align-items: center; padding: var(--space-1);
  background: var(--color-surface-sunken); border: 1px solid var(--color-border-strong); border-radius: var(--radius-sm); gap: var(--space-1);
}
.scope-seg-btn {
  border: none; background: transparent; color: var(--color-text-muted); border-radius: var(--radius-sm);
  padding: var(--space-1) var(--space-2); font-size: var(--font-size-xs); font-weight: var(--font-weight-medium); cursor: pointer;
  white-space: nowrap; transition: background-color var(--duration-fast) var(--ease-standard), color var(--duration-fast) var(--ease-standard), box-shadow var(--duration-fast) var(--ease-standard);
}
.scope-seg-btn:hover:not(:disabled):not(.active) { color: var(--color-text-primary); }
.scope-seg-btn.active {
  background: var(--color-surface-card); color: var(--color-text-primary); font-weight: var(--font-weight-semibold);
  box-shadow: var(--shadow-sm);
}
.scope-seg-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.scope-bar-note { font-size: var(--font-size-xs); color: var(--color-text-muted); display: inline-flex; align-items: center; gap: var(--space-1); }
.scope-bar-reason { font-size: var(--font-size-xs); color: var(--color-text-secondary); }
.scope-btn.sm { padding: var(--space-1) var(--space-2); border-radius: var(--radius-xs); font-size: var(--font-size-2xs); }
.poly-th-result { position: relative; font-size: var(--font-size-xs); color: var(--color-text-secondary); }
.poly-th-result summary {
  cursor: pointer; list-style: none; padding: var(--space-1) var(--space-2); border-radius: var(--radius-sm);
  background: var(--color-surface-page); border: 1px solid var(--color-border-strong); user-select: none;
}
.poly-th-result summary:hover { background: var(--color-surface-card); border-color: var(--color-text-muted); }
.poly-th-pop {
  position: absolute; right: 0; top: calc(100% + var(--space-1)); z-index: var(--z-dropdown); min-width: 300px;
  padding: var(--space-3) var(--space-3); background: var(--color-surface-card); border: 1px solid var(--color-border-strong); border-radius: var(--radius-sm);
  box-shadow: var(--shadow-md);
}

.hero-signoff {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: var(--space-3) var(--space-5);
  padding: var(--space-3) var(--space-4); background: var(--color-surface-card); border: 1px solid var(--color-border-subtle); border-left: 4px solid var(--color-warning-border);
  border-radius: var(--radius-md);
}
.hero-signoff.ok { border-left-color: var(--color-success); background: var(--color-success-bg); border-color: var(--color-success-border); }
.hero-signoff.fail { border-left-color: var(--color-danger); background: var(--color-danger-bg); border-color: var(--color-danger-border); }
.hero-signoff.warn { border-left-color: var(--color-warning-border); background: var(--color-warning-bg); border-color: var(--color-warning-border); }
.hero-left { display: flex; align-items: center; gap: var(--space-3); flex: 1 1 360px; min-width: 0; }
.hero-badge {
  flex: none; padding: var(--space-1) var(--space-3); border-radius: var(--radius-sm); font-size: var(--font-size-xs); font-weight: var(--font-weight-bold);
  background: var(--color-warning-bg); color: var(--color-warning-ink); border: 1px solid var(--color-warning-border); white-space: nowrap;
}
.hero-badge.ok { background: var(--color-success-bg); color: var(--color-success-ink); border-color: var(--color-success-border); }
.hero-badge.fail { background: var(--color-danger-bg); color: var(--color-danger-ink); border-color: var(--color-danger-border); }
.hero-text { min-width: 0; }
.hero-headline { font-size: var(--font-size-base); font-weight: var(--font-weight-bold); color: var(--color-text-primary); line-height: var(--line-height-tight); display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); }
.hero-pos-link {
  border: 1px solid var(--color-danger-border); background: var(--color-danger-bg); color: var(--color-danger); border-radius: var(--radius-pill);
  font-size: var(--font-size-xs); font-weight: var(--font-weight-semibold); padding: var(--space-1) var(--space-2); cursor: pointer;
}
.hero-pos-link:hover { background: color-mix(in srgb, var(--color-danger) 12%, var(--color-danger-bg)); }
.hero-sub { font-size: var(--font-size-xs); color: var(--color-text-secondary); margin-top: var(--space-1); line-height: var(--line-height-tight); }
.hero-telemetry {
  display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2) var(--space-5);
  padding-left: var(--space-4); border-left: 1px solid var(--color-border-subtle);
}
.ht-item { display: flex; flex-direction: column; gap: var(--space-1); }
.ht-label { font-size: var(--font-size-2xs); color: var(--color-text-muted); }
.ht-val { font-size: var(--font-size-sm); font-weight: var(--font-weight-bold); color: var(--color-text-primary); white-space: nowrap; }
.ht-val small { font-weight: var(--font-weight-regular); color: var(--color-text-muted); font-size: var(--font-size-xs); }
.ht-val.ok { color: var(--color-success); }
.ht-val.warn { color: var(--color-warning); }

.stage-note { font-size: var(--font-size-xs); color: var(--color-warning); margin: 0; }
.error-msg { color: var(--color-danger); font-size: var(--font-size-sm); margin: 0; }
</style>
