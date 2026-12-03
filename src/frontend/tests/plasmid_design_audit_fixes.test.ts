/**
 * 质粒设计前端审计修复回归测试集
 *
 * 覆盖：
 * 1. EnzymeAutocomplete 单选失焦精确匹配自动提交、非精确输入回退旧值
 * 2. DesignView FASTA 头行自动剥离并回填序列名、固定接头拒绝简并碱基
 * 3. DesignView 预览异步代次守卫（慢旧请求不覆盖新预览）与手动方向下拉常驻可回退
 * 4. DesignView Gibson 双酶切提交携带 cut_pair / allow_backbone_cuts / insert_direction，且不混带 Golden Gate enzyme
 * 5. BatchDesignView Gibson 双酶切携带 enzyme_5 / enzyme_3、loadExamples 清空旧改名覆盖、未上传内联载体时拦截提交
 * 6. ResultView 全基因合成（insert_source='gene_synthesis'）正确显示寡核苷酸表头
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createPinia } from 'pinia'
import EnzymeAutocomplete from '@/components/EnzymeAutocomplete.vue'
import DesignView from '@/views/DesignView.vue'
import BatchDesignView from '@/views/BatchDesignView.vue'
import ResultView from '@/views/ResultView.vue'

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('@/api', async (importOriginal) => ({
  submitDesign: vi.fn(),
  submitBatchDesign: vi.fn(),
  getBatchProgress: vi.fn(),
  downloadBatchResults: vi.fn(),
  downloadBatchPrimers: vi.fn(),
  parseSpreadsheetFile: vi.fn(),
  downloadBatchTemplate: vi.fn(),
  getBatchReport: vi.fn(),
  getDesign: vi.fn(),
  downloadGenbank: vi.fn(),
  downloadPrimers: vi.fn(),
  getVectors: vi.fn(),
  getCodonTables: vi.fn(),
  getEnzymes: vi.fn(),
  getRestrictionPreview: vi.fn(),
  uploadDesignVector: vi.fn(),
  importDesignVectorOnline: vi.fn(),
  searchDesignVectorSnapgene: vi.fn(),
  getDesignVectorSources: vi.fn(),
  formatApiError: ((await importOriginal()) as typeof import('@/api')).formatApiError,
}))

vi.mock('@/map/api', () => ({
  getDesignMap: vi.fn(),
}))

import {
  submitDesign,
  submitBatchDesign,
  getDesign,
  getVectors,
  getCodonTables,
  getEnzymes,
  getRestrictionPreview,
} from '@/api'

describe('质粒设计前端审计修复回归', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    sessionStorage.clear()
    localStorage.clear()
    vi.mocked(getVectors).mockResolvedValue([{ id: 'pET-28a', name: 'pET-28a(+)', mcs_enzymes: ['BamHI', 'XhoI'] } as any])
    vi.mocked(getCodonTables).mockResolvedValue([] as any)
    vi.mocked(getEnzymes).mockResolvedValue({
      total: 3,
      enzymes: {
        BamHI: { recognition_sequence: 'GGATCC', is_type_iis: false },
        NdeI: { recognition_sequence: 'CATATG', is_type_iis: false },
        XhoI: { recognition_sequence: 'CTCGAG', is_type_iis: false },
      },
      golden_gate_enzymes: [{ name: 'BsaI', recognition_sequence: 'GGTCTC' }],
    } as any)
    vi.mocked(submitDesign).mockResolvedValue({ design_id: 'design_audit_1', status: 'pending' } as any)
    vi.mocked(submitBatchDesign).mockResolvedValue({ batch_id: 'batch_audit_1', total: 3 } as any)
  })

  it('EnzymeAutocomplete 单选失焦：精确拼写提交规范名，残缺拼写回退已选值', async () => {
    const w = mount(EnzymeAutocomplete, {
      props: {
        enzymes: ['BamHI', 'NdeI', 'XhoI'],
        modelValue: 'BamHI',
      },
    })
    const input = w.find('input')
    await input.setValue('ndei')
    await input.trigger('blur')
    expect(w.emitted('update:modelValue')?.at(-1)).toEqual(['NdeI'])

    await w.setProps({ modelValue: 'NdeI' })
    await input.setValue('xh')
    await input.trigger('blur')
    expect((input.element as HTMLInputElement).value).toBe('NdeI')
  })

  it('DesignView 自动剥离 FASTA 头并回填名称，且拒绝简并固定接头', async () => {
    const wrapper = mount(DesignView, {
      global: {
        plugins: [createPinia()],
        stubs: { 'router-link': { template: '<a><slot /></a>', props: ['to'] } },
      },
    })
    await flushPromises()
    const vm = wrapper.vm as any
    vm.sequence = '>MyTargetGene\nMKLVAGST*'
    vm.normalizeSequence()
    expect(vm.sequenceName).toBe('MyTargetGene')
    expect(vm.sequence).toBe('MKLVAGST*')

    vm.upstreamFlank = 'GCCRCC'
    await vm.handleSubmit()
    expect(vm.error).toContain('A/T/G/C')
    expect(submitDesign).not.toHaveBeenCalled()
  })

  it('DesignView 预览代次守卫丢弃过期慢响应，且手动指定方向后下拉仍可切回自动', async () => {
    let resolveSlow!: (v: any) => void
    const slowPromise = new Promise((r) => { resolveSlow = r })
    const fastPreview = {
      vector: { name: 'pET-28a(+)', length: 5369, topology: 'circular' },
      sites: [],
      gene: { start: 164, end: 223, length: 60, estimated: false },
      removed_bp: 40,
      construct_length: 5395,
      strand: '+',
      source: 'user',
      ambiguous: false,
      gene_5prime_enzyme: 'NdeI',
      gene_3prime_enzyme: 'XhoI',
      enzyme_counts: { NdeI: 2, XhoI: 1 },
      backbone_cut_risk: true,
      cut_options: [],
      cut_pair: [158, 239],
      cut_marks: [],
      evidence: [],
      features: [],
      junctions: { five: '', three: '' },
      warnings: [],
    }
    vi.mocked(getRestrictionPreview)
      .mockImplementationOnce(() => slowPromise as any)
      .mockResolvedValueOnce(fastPreview as any)

    const wrapper = mount(DesignView, {
      global: {
        plugins: [createPinia()],
        stubs: { 'router-link': { template: '<a><slot /></a>', props: ['to'] } },
      },
    })
    await flushPromises()
    const vm = wrapper.vm as any
    vm.cloningMethod = 'gibson'
    vm.gibsonLinearization = 'double_digest'
    vm.enzyme5 = 'BamHI'
    vm.enzyme3 = 'XhoI'
    const p1 = vm.fetchPreview()
    vm.enzyme5 = 'NdeI'
    vm.manualStrand = 'plus'
    const p2 = vm.fetchPreview()
    await p2
    resolveSlow({ ...fastPreview, gene_5prime_enzyme: 'BamHI', source: 'annotation' })
    await p1
    await nextTick()

    expect(vm.preview.gene_5prime_enzyme).toBe('NdeI')
    expect(wrapper.find('.direction-select').exists()).toBe(true)

    vm.sequence = 'MKLVAGST*'
    vm.allowBackboneCuts = true
    vm.selectedCutPair = [158, 239]
    await vm.handleSubmit()
    await flushPromises()
    const req = vi.mocked(submitDesign).mock.calls[0][0] as any
    expect(req.enzyme).toBeUndefined()
    expect(req.allow_backbone_cuts).toBe(true)
    expect(req.cut_pair).toEqual([158, 239])
    expect(req.insert_direction).toBe('plus')
  })

  it('BatchDesignView Gibson 双酶切携带两把酶，loadExamples 清空改名覆盖，且拦截空上传载体', async () => {
    const wrapper = mount(BatchDesignView, {
      global: {
        plugins: [createPinia()],
        stubs: { 'router-link': { template: '<a><slot /></a>', props: ['to'] } },
      },
    })
    await flushPromises()
    const vm = wrapper.vm as any
    vm.sequencesText = '>Old\nMKLVAGST'
    vm.nameOverrides = { 0: 'CustomRenamed' }
    vm.loadExamples()
    expect(vm.parsedSequences[0].name).toBe('A01-1')

    vm.vectorMode = 'upload'
    vm.adhocVector = null
    await vm.handleSubmit()
    expect(vm.error).toContain('上传载体')
    expect(submitBatchDesign).not.toHaveBeenCalled()

    vm.vectorMode = 'library'
    vm.cloningMethod = 'gibson'
    vm.gibsonLinearization = 'double_digest'
    vm.enzyme5 = 'NdeI'
    vm.enzyme3 = 'XhoI'
    await vm.handleSubmit()
    await flushPromises()
    const payload = vi.mocked(submitBatchDesign).mock.calls[0][0] as any
    expect(payload.enzyme_5).toBe('NdeI')
    expect(payload.enzyme_3).toBe('XhoI')
  })

  it('ResultView 对 insert_source=gene_synthesis 显示寡核苷酸设计标题', async () => {
    vi.mocked(getDesign).mockResolvedValue({
      design_id: 'd_syn',
      status: 'completed',
      input_sequence: 'MKLVAGST*',
      optimized_sequence: 'ATGAAACTGGTTGCAGGTTCTACCTAA',
      vector_id: 'pET-28a',
      vector_name: 'pET-28a(+)',
      cloning_method: 'gibson',
      insert_source: 'gene_synthesis',
      validation_passed: true,
      primers: [
        { name: 'insert_S1', sequence: 'ATGAAA', full_sequence: 'ATGAAA', tm: 60, gc_content: 50, length: 6, target_start: 0, target_end: 6 },
      ],
      warnings: ['警告：插入片段的 CDS 方向与启动子相反'],
      errors: [],
      created_at: '2026-12-03T00:00:00Z',
    } as any)
    const wrapper = mount(ResultView, {
      props: { designId: 'd_syn' },
      global: {
        plugins: [createPinia()],
        stubs: { 'router-link': { template: '<a><slot /></a>', props: ['to'] } },
      },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('寡核苷酸设计')
    expect(wrapper.find('.orientation-alert').exists()).toBe(true)
  })
})
