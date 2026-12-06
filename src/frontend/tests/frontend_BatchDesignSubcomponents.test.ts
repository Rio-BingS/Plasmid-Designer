import { describe, it, expect, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import BatchVectorPoolSection from '@/components/batch/BatchVectorPoolSection.vue'
import BatchSequenceInputSection from '@/components/batch/BatchSequenceInputSection.vue'
import BatchCommonParamsSection from '@/components/batch/BatchCommonParamsSection.vue'
import BatchProgressSection from '@/components/batch/BatchProgressSection.vue'

vi.mock('@/api', async (importOriginal) => ({
  uploadDesignVector: vi.fn(),
  formatApiError: ((await importOriginal()) as typeof import('@/api')).formatApiError,
}))

import { uploadDesignVector } from '@/api'

describe('BatchDesign 拆分子组件契约', () => {
  it('BatchVectorPoolSection 上传同名载体覆盖并支持移除', async () => {
    vi.mocked(uploadDesignVector).mockResolvedValue({
      id: 'v1', name: 'pCustom', sequence: 'ATGCATGC', topology: 'circular', features: [], source: 'upload',
    } as any)

    let pool: any[] = []
    const wrapper = mount(BatchVectorPoolSection, {
      props: {
        modelValue: pool,
        'onUpdate:modelValue': (v: any[]) => { pool = v; wrapper.setProps({ modelValue: v }) },
      },
    })
    const input = wrapper.find('input[type="file"]')
    Object.defineProperty(input.element, 'files', {
      value: [new File(['>pCustom\nATGC'], 'pCustom.fa')],
    })
    await input.trigger('change')
    await flushPromises()

    expect(pool).toHaveLength(1)
    expect(wrapper.find('.pool-name').text()).toBe('pCustom')

    await wrapper.find('.pool-item button').trigger('click')
    expect(pool).toHaveLength(0)
  })

  it('BatchSequenceInputSection 渲染预览表、改名事件与移除事件', async () => {
    const wrapper = mount(BatchSequenceInputSection, {
      props: {
        sequencesText: '>G1\nMKLVAGST',
        sequenceType: 'amino_acid',
        parsedSequences: [
          {
            name: 'G1',
            sequence: 'MKLVAGST',
            fromSheet: true,
            params: {
              vector: 'pET-28a',
              vector_source: 'library',
              upstream_flank: 'GCCACC',
              homology_arm: 25,
              keep_restriction_sites: false,
            },
          },
          { name: 'Bad', sequence: '1234', fromSheet: false },
        ],
        showParamColumns: true,
      },
    })
    expect(wrapper.findAll('.preview-table tbody tr')).toHaveLength(2)
    expect(wrapper.find('.row-invalid .bad').text()).toBe('字符不合法')
    expect(wrapper.text()).toContain('进阶参数')
    expect(wrapper.text()).toContain("5'接头:GCCACC")
    expect(wrapper.text()).toContain('臂长:25bp')
    expect(wrapper.text()).toContain('无缝')

    await wrapper.find('.name-input').setValue('RenamedG1')
    expect(wrapper.emitted('name-edit')?.[0]).toEqual([0, 'RenamedG1'])

    await wrapper.findAll('.preview-table tbody button')[0].trigger('click')
    expect(wrapper.emitted('remove-row')?.[0]).toEqual([0])
  })

  it('BatchCommonParamsSection 按克隆方法与片段来源切换参数区块', async () => {
    const wrapper = mount(BatchCommonParamsSection, {
      props: {
        vectorMode: 'library',
        adhocVector: null,
        vectorId: 'pET-28a',
        insertSource: 'gene_synthesis',
        cloningMethod: 'gibson',
        enzyme: 'BsaI',
        gibsonLinearization: 'custom_arms',
        homologyArm: 20,
        homologyArm5: 'AAAA',
        homologyArm3: 'TTTT',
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
      },
    })
    expect(wrapper.find('.synth-params').exists()).toBe(true)
    expect(wrapper.text()).toContain('5′ 重组臂序列')
    expect(wrapper.text()).toContain('同时产出反向 PCR 载体线性化引物')
  })

  it('BatchProgressSection 展示完成卡片、汇总报告与下载动作', async () => {
    const wrapper = mount(BatchProgressSection, {
      props: {
        progress: {
          batch_id: 'b1', total: 2, completed: 2, failed: 0, pending: 0,
          status: 'completed', progress_percent: 100,
          results: [{ design_id: 'd1', sequence_name: 'Seq1', status: 'completed', warnings_count: 1, cai: 0.91 }],
          errors: [],
        } as any,
        batchReport: { summary: { success_rate: 100, completed: 2, total: 2, failed: 0 } },
      },
    })
    expect(wrapper.find('.warn-badge').text()).toContain('1')
    await wrapper.find('.result-card').trigger('click')
    expect(wrapper.emitted('view-result')?.[0]).toEqual(['d1'])

    const btns = wrapper.findAll('.completion-actions button')
    await btns[0].trigger('click')
    expect(wrapper.emitted('download-primers')).toBeTruthy()
  })
})
