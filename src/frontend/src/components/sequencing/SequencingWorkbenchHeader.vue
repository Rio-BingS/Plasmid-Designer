<script setup lang="ts">
import type { SequencingAnalysis } from '@/api'
import PolyThresholdInputs from '@/components/sequencing/PolyThresholdInputs.vue'
import type { PolyThresholds } from '@/utils/polyThresholds'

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
        <span v-else-if="scopeBarError" class="error-msg">{{ scopeBarError }}</span>
      </div>

      <details v-if="analysis.verdict && analysis.analysis_id" class="poly-th-result">
        <summary>
          poly 阈值
          <template v-if="analysis.verdict.poly_thresholds">（{{
            [
              analysis.verdict.poly_thresholds.count_enabled ? `≥${analysis.verdict.poly_thresholds.count}` : '',
              analysis.verdict.poly_thresholds.pct_enabled ? `≥${analysis.verdict.poly_thresholds.pct}%` : '',
            ].filter(Boolean).join('/') || '关'
          }}）</template>
        </summary>
        <div class="poly-th-pop">
          <PolyThresholdInputs
            :analysis-id="analysis.analysis_id"
            :busy="polyBusy"
            :applied="analysis.verdict.poly_thresholds ?? null"
            @rejudge="(t) => emit('poly-rejudge', t)"
          />
          <p v-if="polyError" class="error-msg">{{ polyError }}</p>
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
        <span v-if="consensusError" class="error-msg">{{ consensusError }}</span>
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
.mono { font-family: Consolas, monospace; font-variant-numeric: tabular-nums; }

.workbench-topbar {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.5rem 0.9rem;
  padding: 0.5rem 0.85rem; background: #FFF; border: 1px solid #E2E8F0; border-radius: 10px;
}
.wtb-left, .wtb-right { display: flex; align-items: center; flex-wrap: wrap; gap: 0.45rem; }
.wtb-dot { width: 8px; height: 8px; border-radius: 50%; flex: none; background: #94A3B8; }
.wtb-dot.ok { background: #16A34A; }
.wtb-dot.fail { background: #DC2626; }
.wtb-dot.warn { background: #D97706; }
.wtb-sample { font-weight: 700; font-size: 0.92rem; color: #0F172A; }
.wtb-chip {
  font-size: 0.74rem; color: #64748B; background: #F8FAFC; border: 1px solid #E2E8F0;
  border-radius: 6px; padding: 0.12rem 0.5rem;
}
.wtb-btn {
  border: 1px solid #CBD5E1; background: #F8FAFC; color: #334155; border-radius: 6px;
  font-size: 0.76rem; padding: 0.2rem 0.55rem; cursor: pointer; transition: background 0.12s, border-color 0.12s;
}
.wtb-btn:hover { background: #FFF; border-color: #94A3B8; color: #0F172A; }
.wtb-exports { display: inline-flex; gap: 0.3rem; padding-left: 0.45rem; border-left: 1px solid #E2E8F0; }

.scope-bar { display: flex; align-items: center; flex-wrap: wrap; gap: 0.3rem 0.45rem; font-size: 0.78rem; }
.scope-bar-label { font-weight: 500; color: #64748B; }
.scope-seg-group {
  display: inline-flex; align-items: center; padding: 2px;
  background: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 7px; gap: 2px;
}
.scope-seg-btn {
  border: none; background: transparent; color: #64748B; border-radius: 5px;
  padding: 0.18rem 0.6rem; font-size: 0.76rem; font-weight: 500; cursor: pointer;
  white-space: nowrap; transition: background 0.12s, color 0.12s, box-shadow 0.12s;
}
.scope-seg-btn:hover:not(:disabled):not(.active) { color: #0F172A; }
.scope-seg-btn.active {
  background: #FFF; color: #0F172A; font-weight: 600;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}
.scope-seg-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.scope-bar-note { font-size: 0.74rem; color: #64748B; display: inline-flex; align-items: center; gap: 0.25rem; }
.scope-btn.sm {
  border: 1px solid #CBD5E1; background: #FFF; color: #334155; border-radius: 4px;
  padding: 0.08rem 0.4rem; font-size: 0.72rem; cursor: pointer;
}
.poly-th-result { position: relative; font-size: 0.76rem; color: #475569; }
.poly-th-result summary {
  cursor: pointer; list-style: none; padding: 0.2rem 0.55rem; border-radius: 6px;
  background: #F8FAFC; border: 1px solid #CBD5E1; user-select: none;
}
.poly-th-result summary:hover { background: #FFF; border-color: #94A3B8; }
.poly-th-pop {
  position: absolute; right: 0; top: calc(100% + 4px); z-index: 25; min-width: 300px;
  padding: 0.65rem 0.75rem; background: #FFF; border: 1px solid #CBD5E1; border-radius: 8px;
  box-shadow: 0 10px 26px rgba(15, 23, 42, 0.12);
}

.hero-signoff {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.75rem 1.25rem;
  padding: 0.7rem 1rem; background: #FFF; border: 1px solid #E2E8F0; border-left: 4px solid #D97706;
  border-radius: 10px;
}
.hero-signoff.ok { border-left-color: #16A34A; background: #F7FCF8; border-color: #C6EBD0; }
.hero-signoff.fail { border-left-color: #DC2626; background: #FEF8F8; border-color: #F5CACA; }
.hero-signoff.warn { border-left-color: #D97706; background: #FFFDF7; border-color: #F5DFB0; }
.hero-left { display: flex; align-items: center; gap: 0.75rem; flex: 1 1 360px; min-width: 0; }
.hero-badge {
  flex: none; padding: 0.28rem 0.7rem; border-radius: 6px; font-size: 0.78rem; font-weight: 700;
  background: #FEF3C7; color: #92400E; border: 1px solid #FDE68A; white-space: nowrap;
}
.hero-badge.ok { background: #DCFCE7; color: #166534; border-color: #BBF7D0; }
.hero-badge.fail { background: #FEE2E2; color: #991B1B; border-color: #FECACA; }
.hero-text { min-width: 0; }
.hero-headline { font-size: 0.92rem; font-weight: 700; color: #0F172A; line-height: 1.35; display: flex; align-items: center; flex-wrap: wrap; gap: 0.45rem; }
.hero-pos-link {
  border: 1px solid #FECACA; background: #FEF2F2; color: #B91C1C; border-radius: 999px;
  font-size: 0.72rem; font-weight: 600; padding: 1px 8px; cursor: pointer;
}
.hero-pos-link:hover { background: #FEE2E2; }
.hero-sub { font-size: 0.77rem; color: #475569; margin-top: 2px; line-height: 1.4; }
.hero-telemetry {
  display: flex; align-items: center; flex-wrap: wrap; gap: 0.6rem 1.25rem;
  padding-left: 1rem; border-left: 1px solid #E2E8F0;
}
.ht-item { display: flex; flex-direction: column; gap: 1px; }
.ht-label { font-size: 0.7rem; color: #64748B; }
.ht-val { font-size: 0.84rem; font-weight: 700; color: #0F172A; white-space: nowrap; }
.ht-val small { font-weight: 400; color: #64748B; font-size: 0.74rem; }
.ht-val.ok { color: #15803D; }
.ht-val.warn { color: #B45309; }

.stage-note { font-size: 0.78rem; color: #B26A00; margin: 0; }
.error-msg { color: #c0392b; font-size: 0.85rem; margin: 0; }
</style>
