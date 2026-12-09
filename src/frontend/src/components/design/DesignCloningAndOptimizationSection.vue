<script setup lang="ts">
/**
 * 兼容外壳：阶段 3 把原来的「克隆方法 + 密码子优化 + 预览卡」拆成了
 * DesignCloningStrategySection / DesignOptimizationSection / DesignPreviewSection
 * 三块（对应设计页的步骤 2 / 3 / 4）。本组件保留原有 props 与 v-model 契约，
 * 内部按新结构组合三块，供仍按旧契约挂载的地方使用。
 *
 * @deprecated 新代码请直接使用三个分步组件。
 */
import type { CodonTable, RestrictionPreview } from '@/types'
import DesignCloningStrategySection from '@/components/design/DesignCloningStrategySection.vue'
import DesignOptimizationSection from '@/components/design/DesignOptimizationSection.vue'
import DesignPreviewSection from '@/components/design/DesignPreviewSection.vue'

withDefaults(defineProps<{
  sequenceType: 'amino_acid' | 'dna'
  enzymeMap: Record<string, { recognition_sequence?: string; is_type_iis?: boolean }>
  ggEnzymeMap: Record<string, { recognition_sequence: string }>
  gibsonMcsMap: Record<string, { recognition_sequence: string }>
  enzymeCountBadges: Record<string, number>
  preview: RestrictionPreview | null
  previewLoading: boolean
  previewError: string
  codonTables: CodonTable[]
  excludeEnzymesApplicable: boolean
  previewApplicable?: boolean
  previewUnavailableReason?: string
}>(), {
  previewApplicable: true,
  previewUnavailableReason: '',
})

const protocolLanguage = defineModel<'zh' | 'en'>('protocolLanguage', { required: true })
const cloningMethod = defineModel<'gibson' | 'golden_gate' | 'restriction'>('cloningMethod', { required: true })
const gibsonLinearization = defineModel<'double_digest' | 'single_site' | 'custom_arms'>('gibsonLinearization', { required: true })
const enzyme = defineModel<string>('enzyme', { required: true })
const enzyme5 = defineModel<string>('enzyme5', { required: true })
const enzyme3 = defineModel<string>('enzyme3', { required: true })
const reverseInsert = defineModel<boolean>('reverseInsert', { required: true })
const manualStrand = defineModel<'' | 'plus' | 'minus'>('manualStrand', { required: true })
const allowBackboneCuts = defineModel<boolean>('allowBackboneCuts', { required: true })
const selectedCutPair = defineModel<[number, number] | null>('selectedCutPair', { required: true })
const gibsonSite = defineModel<string>('gibsonSite', { required: true })
const customArm5 = defineModel<string>('customArm5', { required: true })
const customArm3 = defineModel<string>('customArm3', { required: true })
const designBackbonePrimers = defineModel<boolean>('designBackbonePrimers', { required: true })
const keepRestrictionSites = defineModel<boolean>('keepRestrictionSites', { required: true })
const autoTrimStartCodon = defineModel<boolean>('autoTrimStartCodon', { required: true })
const homologyArm = defineModel<number>('homologyArm', { required: true })
const optimizeCodons = defineModel<boolean>('optimizeCodons', { required: true })
const targetSpecies = defineModel<string>('targetSpecies', { required: true })
const gcMin = defineModel<number>('gcMin', { required: true })
const gcMax = defineModel<number>('gcMax', { required: true })
const excludeEnzymes = defineModel<string[]>('excludeEnzymes', { required: true })
</script>

<template>
  <DesignCloningStrategySection
    v-model:protocol-language="protocolLanguage"
    v-model:cloning-method="cloningMethod"
    v-model:gibson-linearization="gibsonLinearization"
    v-model:enzyme="enzyme"
    v-model:enzyme5="enzyme5"
    v-model:enzyme3="enzyme3"
    v-model:reverse-insert="reverseInsert"
    v-model:manual-strand="manualStrand"
    v-model:gibson-site="gibsonSite"
    v-model:custom-arm5="customArm5"
    v-model:custom-arm3="customArm3"
    v-model:design-backbone-primers="designBackbonePrimers"
    v-model:keep-restriction-sites="keepRestrictionSites"
    v-model:auto-trim-start-codon="autoTrimStartCodon"
    v-model:homology-arm="homologyArm"
    :enzyme-map="enzymeMap"
    :gg-enzyme-map="ggEnzymeMap"
    :gibson-mcs-map="gibsonMcsMap"
    :enzyme-count-badges="enzymeCountBadges"
    :preview="preview"
  />

  <DesignOptimizationSection
    v-model:optimize-codons="optimizeCodons"
    v-model:target-species="targetSpecies"
    v-model:gc-min="gcMin"
    v-model:gc-max="gcMax"
    v-model:exclude-enzymes="excludeEnzymes"
    :sequence-type="sequenceType"
    :enzyme-map="enzymeMap"
    :codon-tables="codonTables"
    :exclude-enzymes-applicable="excludeEnzymesApplicable"
  />

  <DesignPreviewSection
    v-model:allow-backbone-cuts="allowBackboneCuts"
    v-model:selected-cut-pair="selectedCutPair"
    :preview="preview"
    :preview-loading="previewLoading"
    :preview-error="previewError"
    :applicable="previewApplicable"
    :unavailable-reason="previewUnavailableReason"
  />
</template>
