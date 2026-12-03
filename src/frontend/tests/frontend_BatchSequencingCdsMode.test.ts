import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import BatchSequencingView from '@/views/BatchSequencingView.vue'
import { runChunkedBatch, type ChunkedTransport } from '@/utils/chunkedUpload'
import type { SequencingBatchResult } from '@/api'

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('@/api', async (importOriginal) => ({
  analyzeSequencingBatchChunked: vi.fn(),
  downloadBatchSequencingReport: vi.fn(),
  formatApiError: ((await importOriginal()) as typeof import('@/api')).formatApiError,
}))

import { analyzeSequencingBatchChunked } from '@/api'

describe('BatchSequencingView 目的基因（CDS）模式与分块参数透传', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('开启目的基因模式并填写可选 CDS 名时透传 cdsOptions，且正确渲染目的基因列与设计补全标签', async () => {
    const mockRes: SequencingBatchResult = {
      batch_id: 'seqbatch_cds1',
      created_at: '2026-12-03T23:00:00',
      min_q: 20,
      excel_mode: true,
      cds_mode: true,
      items: [
        {
          plasmid: 'pET28a-AlphaGene',
          status: 'analyzed',
          verdict_status: 'pass',
          conclusion: '合格：目的基因 AlphaGene 及接合区与设计一致',
          analysis_id: 'seq_alpha1',
          reference_name: 'pET28a-AlphaGene.gb',
          reference_source: '历史设计补全（精确匹配）',
          reference_from_design: true,
          reference_length: 5600,
          read_count: 2,
          variant_count: 0,
          pending_count: 0,
          coverage_percent: 100,
          target_cds: 'AlphaGene',
          scope_source: 'cds_target',
        },
      ],
      unmatched: [],
      ignored_files: [],
    }
    vi.mocked(analyzeSequencingBatchChunked).mockResolvedValueOnce(mockRes)

    const wrapper = mount(BatchSequencingView, {
      global: { stubs: { 'router-link': true } },
    })
    // 默认未开启 CDS 模式
    expect(wrapper.find('[data-testid="batch-cds-name-input"]').exists()).toBe(false)

    // 切换到目的基因模式并输入显式名称
    await wrapper.find('[data-testid="batch-cds-mode-btn"]').trigger('click')
    const nameInput = wrapper.find('[data-testid="batch-cds-name-input"]')
    expect(nameInput.exists()).toBe(true)
    await nameInput.setValue('  AlphaGene  ')

    // 选择一个测序文件并提交分析
    const fileInput = wrapper.find('input[type="file"]')
    const fakeAb1 = new File([new Uint8Array([65, 66, 73, 70])], 'Alpha_F.ab1')
    Object.defineProperty(fileInput.element, 'files', { value: [fakeAb1] })
    await fileInput.trigger('change')

    await wrapper.find('.analyze-btn').trigger('click')
    await flushPromises()

    expect(analyzeSequencingBatchChunked).toHaveBeenCalledTimes(1)
    const callOpts = vi.mocked(analyzeSequencingBatchChunked).mock.calls[0][3]
    expect(callOpts?.cdsOptions).toEqual({ mode: true, name: 'AlphaGene' })

    // 结果区展示模式徽章、目的基因列、设计补全标记与右侧预检指标
    expect(wrapper.find('.mode-chip').text()).toContain('目的基因模式')
    expect(wrapper.find('.target-cds-tag').text()).toBe('AlphaGene')
    expect(wrapper.find('.design-rescue-tag').text()).toBe('设计补全')
    expect(wrapper.find('.batch-preview-card').text()).toContain('AlphaGene')
    expect(wrapper.find('.batch-preview-card').text()).toContain('设计补全')
  })

  it('runChunkedBatch 仅在启用 cdsOptions 时向 finalize 传递第 5 参数，保持默认 3 参数兼容', async () => {
    const f = new File(['abcd'], 'a.ab1')
    const transport: ChunkedTransport<{ ok: boolean }> = {
      create: vi.fn().mockResolvedValue({ session_id: 's1', access_token: 'tok1' }),
      upload: vi.fn().mockResolvedValue({}),
      finalize: vi.fn().mockResolvedValue({ status: 200, data: { ok: true } }),
      status: vi.fn(),
      abort: vi.fn(),
    }

    await runChunkedBatch([f], null, 20, transport)
    expect(transport.finalize).toHaveBeenLastCalledWith('s1', 20, 'tok1')

    await runChunkedBatch([f], null, 20, transport, {
      cdsOptions: { mode: true, name: 'TargetA' },
    })
    expect(transport.finalize).toHaveBeenLastCalledWith('s1', 20, 'tok1', undefined, {
      mode: true,
      name: 'TargetA',
    })
  })
})
