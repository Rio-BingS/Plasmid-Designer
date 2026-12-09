import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import DesignCloningStrategySection from '@/components/design/DesignCloningStrategySection.vue'
import DesignOptimizationSection from '@/components/design/DesignOptimizationSection.vue'
import DesignPreviewSection from '@/components/design/DesignPreviewSection.vue'
import BatchCommonParamsSection from '@/components/batch/BatchCommonParamsSection.vue'
import BatchProgressSection from '@/components/batch/BatchProgressSection.vue'

const read = (path: string) => readFileSync(resolve(__dirname, '../src', path), 'utf-8')

const cloningProps = {
  protocolLanguage: 'zh',
  cloningMethod: 'gibson',
  gibsonLinearization: 'double_digest',
  enzyme: 'BsaI',
  enzyme5: 'BamHI',
  enzyme3: 'EcoRI',
  reverseInsert: false,
  manualStrand: '',
  gibsonSite: '',
  customArm5: '',
  customArm3: '',
  designBackbonePrimers: false,
  keepRestrictionSites: true,
  autoTrimStartCodon: true,
  homologyArm: 25,
  enzymeMap: { BamHI: { recognition_sequence: 'GGATCC' }, EcoRI: { recognition_sequence: 'GAATTC' } },
  ggEnzymeMap: { BsaI: { recognition_sequence: 'GGTCTC' } },
  gibsonMcsMap: { BamHI: { recognition_sequence: 'GGATCC' } },
  enzymeCountBadges: { BamHI: 1, EcoRI: 1 },
  preview: null,
}

describe('UI 阶段 3：单条设计页', () => {
  it('设计页提供四步页内导航与分步容器', () => {
    const source = read('views/DesignView.vue')
    expect(source).toContain('class="design-steps"')
    expect(source).toContain('aria-label="设计步骤"')
    for (const n of [1, 2, 3, 4]) {
      expect(source).toContain(`id="design-step-${n}"`)
    }
    expect(source).toContain('<DesignSequenceAndVectorSection')
    expect(source).toContain('<DesignCloningStrategySection')
    expect(source).toContain('<DesignOptimizationSection')
    expect(source).toContain('<DesignPreviewSection')
  })

  it('校验错误挂在对应步骤内，提交期错误留在按钮旁', () => {
    const source = read('views/DesignView.vue')
    expect(source).toContain('stepError(1)')
    expect(source).toContain('stepError(2)')
    expect(source).toContain('v-if="error && errorStep === 0"')
  })

  it('提交前展示设计摘要与关键警告', () => {
    const source = read('views/DesignView.vue')
    expect(source).toContain('class="form-section design-summary"')
    expect(source).toContain('designSummary')
    expect(source).toContain('designWarnings')
    expect(source).toContain('再次点击确认清空')
  })

  it('克隆策略把少用开关与长说明收进折叠区', () => {
    const wrapper = mount(DesignCloningStrategySection, { props: cloningProps as any })
    expect(wrapper.findAll('.method-card')).toHaveLength(3)
    expect(wrapper.find('details.advanced-params').exists()).toBe(true)
  })

  it('密码子优化单独成步', () => {
    const wrapper = mount(DesignOptimizationSection, {
      props: {
        optimizeCodons: true,
        targetSpecies: 'ecoli',
        gcMin: 40,
        gcMax: 60,
        excludeEnzymes: [],
        sequenceType: 'amino_acid',
        enzymeMap: { BamHI: { recognition_sequence: 'GGATCC' } },
        codonTables: [{ id: 'ecoli', name: 'E. coli' }],
        excludeEnzymesApplicable: true,
      } as any,
    })
    expect(wrapper.text()).toContain('密码子优化')
  })

  it('预览不可用时说明原因而不是留空卡片', () => {
    const wrapper = mount(DesignPreviewSection, {
      props: {
        allowBackboneCuts: false,
        selectedCutPair: null,
        preview: null,
        previewLoading: false,
        previewError: '',
        applicable: false,
        unavailableReason: '请选择两把不同的限制酶（5′ 端与 3′ 端不能是同一把酶）。',
      } as any,
    })
    expect(wrapper.find('.preview-unavailable').exists()).toBe(true)
    expect(wrapper.text()).toContain('当前参数暂不出预览图')
    expect(wrapper.text()).toContain('不能是同一把酶')
  })
})

describe('UI 阶段 3：批量设计页', () => {
  it('提交后历史任务仍可见', () => {
    const source = read('views/BatchDesignView.vue')
    expect(source).not.toContain('v-if="!batchId && recentBatches.length"')
    expect(source).toContain('v-if="recentBatches.length"')
    expect(source).toContain('再次点击确认删除')
  })

  it('公共参数按依赖分组', () => {
    const wrapper = mount(BatchCommonParamsSection, {
      props: {
        vectorMode: 'library',
        adhocVector: null,
        vectorId: 'pET-28a',
        insertSource: 'pcr',
        cloningMethod: 'restriction',
        enzyme: 'BsaI',
        gibsonLinearization: 'double_digest',
        homologyArm: 20,
        homologyArm5: '',
        homologyArm3: '',
        designBackbonePrimers: false,
        keepRestrictionSites: true,
        enzyme5: 'BamHI',
        enzyme3: 'EcoRI',
        insertDirection: 'auto',
        targetSpecies: 'ecoli',
        gcMin: 40,
        gcMax: 60,
        optimizeCodons: true,
        excludeEnzymesText: '',
        trimRedundantStart: true,
        vectorNamePrefix: false,
        protocolLanguage: 'zh',
        oligoLengthMin: 40,
        oligoLengthMax: 80,
        overlapLength: 20,
        sequenceType: 'amino_acid',
        availableVectors: [{ id: 'pET-28a', name: 'pET-28a(+)' } as any],
        enzymeMap: { BamHI: { recognition_sequence: 'GGATCC' } },
        ggEnzymeMap: { BsaI: { recognition_sequence: 'GGTCTC' } },
      } as any,
    })
    const legends = wrapper.findAll('fieldset.param-group > legend').map((l) => l.text())
    expect(legends).toEqual(['载体与克隆方法', '酶与插入方向', '密码子优化与命名'])
  })

  it('失败项逐条列出序列名与原因', () => {
    const wrapper = mount(BatchProgressSection, {
      props: {
        progress: {
          batch_id: 'b1',
          total: 2,
          completed: 0,
          failed: 2,
          pending: 0,
          status: 'completed',
          progress_percent: 100,
          results: [],
          errors: [
            { sequence_name: 'Seq1', error: '序列含非法字符' },
            { index: 1, error: '载体缺少酶切位点' },
          ],
        } as any,
        batchReport: null,
      },
    })
    const items = wrapper.findAll('.error-item')
    expect(items).toHaveLength(2)
    expect(items[0].text()).toContain('Seq1')
    expect(items[0].text()).toContain('序列含非法字符')
    expect(items[1].text()).toContain('第 2 条序列')
    expect(wrapper.text()).toContain('失败项（2）')
  })
})
