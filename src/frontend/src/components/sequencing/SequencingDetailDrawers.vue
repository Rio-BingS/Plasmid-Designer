<script setup lang="ts">
import type { SequencingAnalysis } from '@/api'
import type { CdsTarget } from '@/utils/cdsMode'
import PolyCard from '@/components/sequencing/PolyCard.vue'
import ReadTable from '@/components/sequencing/ReadTable.vue'
import VariantTable from '@/components/sequencing/VariantTable.vue'
import AlleleCard from '@/components/sequencing/AlleleCard.vue'
import ConsensusCard from '@/components/sequencing/ConsensusCard.vue'

export type DrawerKey = 'variants' | 'reads' | 'poly' | 'consensus' | 'alleles' | null

defineProps<{
  analysis: SequencingAnalysis
  variantBadgeCount: number
  cdsTargetFeature: CdsTarget | null
  cdsCoverageLine: string
  consensusError: string
}>()

const emit = defineEmits<{
  (e: 'jump-variant', v: { ref_pos: number }): void
  (e: 'open-evidence', pos: number): void
  (e: 'open-read', readIdx: number): void
  (e: 'download-consensus', format: string): void
}>()

const activeDrawer = defineModel<DrawerKey>('activeDrawer', { required: true })
const coveredOnly = defineModel<boolean>('coveredOnly', { required: true })

function toggleDrawer(key: Exclude<DrawerKey, null>) {
  activeDrawer.value = activeDrawer.value === key ? null : key
}
</script>

<template>
  <section class="drawer-shell">
    <div class="drawer-bar">
      <div class="drawer-tabs">
        <span class="drawer-label">明细抽屉</span>
        <button
          v-if="analysis.variants.length || analysis.unresolved_sites?.length || analysis.mixed_variants?.length"
          type="button"
          class="drawer-tab"
          :class="{ active: activeDrawer === 'variants' }"
          @click="toggleDrawer('variants')"
        >
          差异与位点 <span class="dt-cnt mono">{{ variantBadgeCount }}</span>
        </button>
        <button
          v-if="analysis.reads.length || analysis.errors.length"
          type="button"
          class="drawer-tab"
          :class="{ active: activeDrawer === 'reads' }"
          @click="toggleDrawer('reads')"
        >
          Reads 质控 <span class="dt-cnt mono">{{ analysis.reads.length }}</span>
        </button>
        <button
          v-if="analysis.homopolymers?.length"
          type="button"
          class="drawer-tab"
          :class="{ active: activeDrawer === 'poly' }"
          @click="toggleDrawer('poly')"
        >
          Poly / 重复区 <span class="dt-cnt mono">{{ analysis.homopolymers.length }}</span>
        </button>
        <button
          v-if="analysis.decomposed_alleles"
          type="button"
          class="drawer-tab"
          :class="{ active: activeDrawer === 'alleles' }"
          @click="toggleDrawer('alleles')"
        >
          解卷积等位
        </button>
        <button
          type="button"
          class="drawer-tab"
          :class="{ active: activeDrawer === 'consensus' }"
          @click="toggleDrawer('consensus')"
        >
          共识序列与导出
        </button>
      </div>
      <span class="drawer-tip">{{ activeDrawer ? '再次点击当前标签收起' : '点击标签展开明细' }}</span>
    </div>

    <div v-show="activeDrawer === 'variants'" class="drawer-pane">
      <VariantTable
        :variants="analysis.variants"
        :unresolved-sites="analysis.unresolved_sites"
        :mixed-variants="analysis.mixed_variants"
        :reads="analysis.reads"
        :features="analysis.features"
        :reference-length="analysis.reference_length"
        :scope="analysis.verdict?.scope ?? null"
        :blocking="analysis.verdict?.blocking ?? []"
        :review-decisions="analysis.review_decisions ?? []"
        @jump="(v) => emit('jump-variant', v)"
        @open-evidence="(pos) => emit('open-evidence', pos)"
      />
    </div>

    <div v-show="activeDrawer === 'reads'" class="drawer-pane">
      <p v-if="cdsTargetFeature" class="cds-coverage-line">
        🎯 {{ cdsCoverageLine }}；未覆盖的 read 不参与目的 CDS 结论
      </p>
      <ReadTable
        v-if="analysis.reads.length || analysis.errors.length"
        :reads="analysis.reads"
        :errors="analysis.errors"
        :cds-feature="cdsTargetFeature"
        @view="(idx) => emit('open-read', idx)"
      />
    </div>

    <div v-show="activeDrawer === 'poly'" class="drawer-pane">
      <PolyCard :homopolymers="analysis.homopolymers ?? []" />
    </div>

    <div v-if="analysis.decomposed_alleles" v-show="activeDrawer === 'alleles'" class="drawer-pane">
      <AlleleCard :decomposed-alleles="analysis.decomposed_alleles" />
    </div>

    <div v-show="activeDrawer === 'consensus'" class="drawer-pane">
      <p v-if="consensusError" class="error-msg">{{ consensusError }}</p>
      <ConsensusCard
        v-model:covered-only="coveredOnly"
        :analysis="analysis"
        @download="(fmt) => emit('download-consensus', fmt)"
      />
    </div>
  </section>
</template>

<style scoped>
.mono { font-family: Consolas, monospace; font-variant-numeric: tabular-nums; }

.drawer-shell {
  background: #FFF; border: 1px solid #E2E8F0; border-radius: 10px; overflow: hidden;
}
.drawer-bar {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.5rem;
  padding: 0.5rem 0.85rem; background: #F8FAFC; border-bottom: 1px solid #E2E8F0;
}
.drawer-tabs { display: flex; align-items: center; flex-wrap: wrap; gap: 0.35rem; }
.drawer-label { font-size: 0.76rem; color: #64748B; font-weight: 600; margin-right: 0.2rem; }
.drawer-tab {
  border: 1px solid #CBD5E1; background: #FFF; color: #334155; border-radius: 6px;
  padding: 0.24rem 0.65rem; font-size: 0.78rem; cursor: pointer; transition: all 0.12s;
}
.drawer-tab:hover { border-color: #3B82F6; color: #1D4ED8; }
.drawer-tab.active { background: #1D4ED8; border-color: #1D4ED8; color: #FFF; font-weight: 600; }
.drawer-tab.active .dt-cnt { background: rgba(255,255,255,0.22); color: #FFF; }
.dt-cnt {
  display: inline-block; margin-left: 4px; padding: 0 5px; border-radius: 999px;
  background: #F1F5F9; color: #475569; font-size: 0.7rem;
}
.drawer-tip { font-size: 0.74rem; color: #94A3B8; }
.drawer-pane { padding: 0.75rem 0.9rem; }
.cds-coverage-line {
  margin: 0 0 0.5rem; font-size: 0.85rem; color: var(--primary-color, #4E79C7);
  background: var(--bg-secondary, #F5F8FC); border-radius: 8px; padding: 0.45rem 0.75rem;
}
.error-msg { color: #c0392b; font-size: 0.85rem; margin-top: 0.5rem; }
</style>
