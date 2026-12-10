import { describe, it, expect, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import DesignCloningAndOptimizationSection from '@/components/design/DesignCloningAndOptimizationSection.vue'
import BatchSequenceInputSection from '@/components/batch/BatchSequenceInputSection.vue'

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('@/api', async () => {
  const actual = await vi.importActual<typeof import('@/api')>('@/api')
  return {
    ...actual,
    getDesign: vi.fn().mockResolvedValue({
      design_id: 'des_adv_01',
      status: 'completed',
      plasmid_name: 'pET28-Harm',
      input_sequence: 'MKVLWAALLTFLGCAAT',
      optimized_sequence: 'ATGAAAGTTCTGTGGGCGGCGCTGCTGACCTTTCTGGGCTGCGCGGCGACC',
      vector_id: 'pET-28a',
      vector_name: 'pET-28a(+)',
      final_length: 5420,
      cai: 0.842,
      gc_content: 54.5,
      cpb: 0.081,
      tai: 0.437,
      harmony_index: 0.912,
      mfe_5prime: -6.4,
      mfe: -128.5,
      mfe_backend: 'viennarna',
      codon_strategy: 'harmonize',
      codon_profile: 'high_expression',
      primers: [],
      cloning_method: 'restriction',
      validation_passed: true,
      warnings: [],
      errors: [],
      created_at: '2026-12-10T12:00:00Z',
    }),
  }
})

import ResultView from '@/views/ResultView.vue'

describe('密码子优化进阶选项与结果指标（ALGORITHM_ROADMAP #2/#3/#6）', () => {
  it('DesignCloningAndOptimizationSection 双向绑定密码子表基准与优化策略', async () => {
    const wrapper = mount(DesignCloningAndOptimizationSection, {
      props: {
        sequenceType: 'amino_acid',
        protocolLanguage: 'zh',
        cloningMethod: 'restriction',
        gibsonLinearization: 'double_digest',
        enzyme: 'BsaI',
        enzyme5: 'BamHI',
        enzyme3: 'EcoRI',
        reverseInsert: false,
        manualStrand: '',
        allowBackboneCuts: false,
        selectedCutPair: null,
        gibsonSite: '',
        customArm5: '',
        customArm3: '',
        designBackbonePrimers: false,
        keepRestrictionSites: true,
        autoTrimStartCodon: true,
        homologyArm: 20,
        optimizeCodons: true,
        targetSpecies: 'ecoli',
        codonStrategy: 'max_cai',
        codonProfile: 'genomic',
        gcMin: 40,
        gcMax: 60,
        excludeEnzymes: [],
        enzymeMap: { BamHI: { recognition_sequence: 'GGATCC' }, EcoRI: { recognition_sequence: 'GAATTC' } },
        ggEnzymeMap: { BsaI: { recognition_sequence: 'GGTCTC' } },
        gibsonMcsMap: {},
        enzymeCountBadges: {},
        preview: null,
        previewLoading: false,
        previewError: '',
        codonTables: [],
        excludeEnzymesApplicable: true,
      },
    })

    expect(wrapper.text()).toContain('密码子表基准')
    expect(wrapper.text()).toContain('优化策略')
    const selects = wrapper.findAll('.optimize-params select.form-select')
    expect(selects.length).toBeGreaterThanOrEqual(3)
    await selects[1].setValue('high_expression')
    await selects[2].setValue('harmonize')
    expect(wrapper.emitted('update:codonProfile')?.[0]).toEqual(['high_expression'])
    expect(wrapper.emitted('update:codonStrategy')?.[0]).toEqual(['harmonize'])
  })

  it('BatchSequenceInputSection 进阶参数列展示行级协调策略与高表达表摘要', () => {
    const wrapper = mount(BatchSequenceInputSection, {
      props: {
        sequencesText: '',
        sequenceType: 'amino_acid',
        showParamColumns: true,
        parsedSequences: [
          {
            name: 'G1',
            sequence: 'MKVLWAALLTFLGCAAT',
            fromSheet: true,
            params: {
              codon_strategy: 'harmonize',
              codon_profile: 'high_expression',
            },
          },
        ],
      },
    })
    expect(wrapper.text()).toContain('策略:协调')
    expect(wrapper.text()).toContain('高表达表')
  })

  it('ResultView 展示 tAI、速度协调度与 5′/全序列 MFE 指标卡', async () => {
    const wrapper = mount(ResultView, {
      props: { designId: 'des_adv_01' },
    })
    await flushPromises()
    const txt = wrapper.text()
    expect(txt).toContain('tRNA 适应度 (tAI)')
    expect(txt).toContain('0.437')
    expect(txt).toContain('速度协调度 (Harmony)')
    expect(txt).toContain('0.912')
    expect(txt).toContain('5′ 起始区 MFE')
    expect(txt).toContain('-6.4 kcal/mol')
    expect(txt).toContain('全序列 MFE')
    expect(txt).toContain('-128.5 kcal/mol')
  })
})
