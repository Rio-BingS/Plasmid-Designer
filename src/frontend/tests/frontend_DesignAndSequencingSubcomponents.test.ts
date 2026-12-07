import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import DesignSequenceAndVectorSection from '@/components/design/DesignSequenceAndVectorSection.vue'
import DesignCloningAndOptimizationSection from '@/components/design/DesignCloningAndOptimizationSection.vue'
import SequencingUploadSection from '@/components/sequencing/SequencingUploadSection.vue'
import SequencingWorkbenchHeader from '@/components/sequencing/SequencingWorkbenchHeader.vue'
import SequencingDetailDrawers from '@/components/sequencing/SequencingDetailDrawers.vue'
import { DEFAULT_RELIABLE_ZONE } from '@/utils/reliableZone'

describe('DesignView 与 SequencingPanel 拆分子组件契约', () => {
  it('DesignSequenceAndVectorSection 渲染序列接头与载体来源切换事件', async () => {
    const wrapper = mount(DesignSequenceAndVectorSection, {
      props: {
        sequenceType: 'amino_acid',
        sequence: 'MKVLWAALLTF',
        sequenceName: 'GFP',
        showFlanks: false,
        upstreamFlank: '',
        downstreamFlank: '',
        vectorNamePrefix: false,
        vectorId: 'pET-28a',
        adhocVector: null,
        insertSource: 'gene_synthesis',
        oligoLengthMin: 40,
        oligoLengthMax: 80,
        overlapLength: 20,
        vectorMode: 'library',
        availableVectors: [{ id: 'pET-28a', name: 'pET-28a(+)', host: ['E.coli'] } as any],
      },
    })
    expect(wrapper.text()).toContain('寡核苷酸长度范围')
    await wrapper.find('.example-btn').trigger('click')
    expect(wrapper.emitted('load-example')).toBeTruthy()
    const uploadToggle = wrapper.findAll('.vector-source-toggle .toggle-btn')[1]
    await uploadToggle.trigger('click')
    expect(wrapper.emitted('set-vector-mode')?.[0]).toEqual(['upload'])
  })

  it('DesignCloningAndOptimizationSection 支持克隆方法与 custom_arms 骨架引物选项', async () => {
    const wrapper = mount(DesignCloningAndOptimizationSection, {
      props: {
        sequenceType: 'amino_acid',
        protocolLanguage: 'zh',
        cloningMethod: 'gibson',
        gibsonLinearization: 'custom_arms',
        enzyme: 'BsaI',
        enzyme5: 'BamHI',
        enzyme3: 'EcoRI',
        reverseInsert: false,
        manualStrand: '',
        allowBackboneCuts: false,
        selectedCutPair: null,
        gibsonSite: '',
        customArm5: 'ATGCGTACCTGATCGAT',
        customArm3: 'GCTAGCTAGCGATCGAT',
        designBackbonePrimers: false,
        keepRestrictionSites: true,
        autoTrimStartCodon: true,
        homologyArm: 20,
        optimizeCodons: true,
        targetSpecies: 'human',
        gcMin: 40,
        gcMax: 60,
        excludeEnzymes: [],
        enzymeMap: { BamHI: { recognition_sequence: 'GGATCC' } },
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
    expect(wrapper.text()).toContain('同时产出反向 PCR 载体线性化引物')
    expect(wrapper.text()).toContain('密码子优化')
  })

  it('SequencingUploadSection 触发范围预设与分析事件', async () => {
    const refFile = new File(['>ref\nATGC'], 'ref.fa')
    const readFile = new File(['ab1'], 's1.ab1')
    const wrapper = mount(SequencingUploadSection, {
      props: {
        visible: true,
        referenceFile: refFile,
        reads: [readFile],
        conflictNames: [],
        replacedAutoName: '',
        ignoredNames: [],
        scopePresets: [
          { value: 'GFP', label: 'GFP (CDS)', reason: '目标基因' },
          { value: '全质粒', label: '全质粒', reason: '全参考' },
        ],
        scopeDefault: { value: 'GFP', reason: '自动匹配' },
        scopeLoading: false,
        scopeError: '',
        canAnalyze: true,
        analyzing: false,
        errorMsg: '',
        scopeKind: 'preset',
        scopePreset: 'GFP',
        customScope: '',
        minQ: 20,
        allowDecompose: true,
        reliableZone: { ...DEFAULT_RELIABLE_ZONE },
      },
    })
    expect(wrapper.text()).toContain('ref.fa')
    expect(wrapper.text()).toContain('s1.ab1')
    await wrapper.find('.analyze-btn').trigger('click')
    expect(wrapper.emitted('analyze')).toBeTruthy()
  })

  it('SequencingWorkbenchHeader 与 SequencingDetailDrawers 正确联动范围与抽屉切换', async () => {
    const mockAnalysis = {
      analysis_id: 'a_test_1',
      sample_name: 'Construct-01',
      reference_length: 5400,
      circular: true,
      engine: 'builtin',
      conclusion: '✓ 结论：构建与设计一致',
      verdict: { status: 'pass', blocking: [], scope: { declared: true, source: 'cds_target', elements: ['GFP'] } },
      consensus: { sequence: 'ATGC', coverage_percent: 100, covered_ranges: [[1, 5400]] },
      reads: [{ index: 0, filename: 'r1.ab1', direction: '+', ref_start: 1, ref_end: 800, mean_q: 42 }],
      variants: [],
      unresolved_sites: [],
      mixed_variants: [],
      features: [],
      errors: [],
      homopolymers: [],
      coverage_ranges: [[1, 800]],
    } as any

    const header = mount(SequencingWorkbenchHeader, {
      props: {
        analysis: mockAnalysis,
        uploadExpanded: false,
        effectiveScopePresets: [{ value: 'GFP', label: 'GFP (CDS)', reason: '目标' }],
        scopeBusy: false,
        scopeBarError: '',
        polyBusy: false,
        polyError: '',
        evidenceDownloading: false,
        consensusError: '',
        heroStatus: { kind: 'ok', label: '通过', rawStatus: 'pass', headline: '✓ 结论：构建与设计一致', actionHint: '无需补测', focusPos: 120 },
        heroCdsStats: { total: 1, ok: 1 },
        heroCoveredRange: '1-800',
        meanReadQ: '42.0',
        reviewQueueLength: 0,
        reviewedCount: 0,
      },
    })
    expect(header.text()).toContain('Construct-01')
    await header.find('.hero-pos-link').trigger('click')
    expect(header.emitted('jump-pos')?.[0]).toEqual([120])

    let drawer: any = null
    const drawers = mount(SequencingDetailDrawers, {
      props: {
        analysis: mockAnalysis,
        variantBadgeCount: 0,
        cdsTargetFeature: null,
        cdsCoverageLine: '',
        consensusError: '',
        activeDrawer: drawer,
        coveredOnly: true,
        'onUpdate:activeDrawer': (v: any) => { drawer = v },
      },
    })
    await drawers.findAll('.drawer-tab')[0].trigger('click')
    expect(drawer).toBe('reads')
  })
})
