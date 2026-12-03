import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import EvidencePackPanel from '@/components/sequencing/EvidencePackPanel.vue'

vi.mock('@/api', () => ({
  getEvidencePack: vi.fn(),
  downloadEvidencePack: vi.fn(),
}))

import { getEvidencePack, downloadEvidencePack } from '@/api'

const samplePack = {
  analysis_id: 'seq_1',
  sites: [
    {
      ref_pos: 120,
      kind: 'unresolved_variant',
      label: '位点 120',
      detail: '重叠区待核',
      reads: [
        { read: 'r1.ab1', read_pos: 85, call: 'A', q: 38, mutant_pct: 42, tier: 'medium', artifact: null, svg: '<svg></svg>' },
      ],
    },
  ],
}

describe('EvidencePackPanel 重试交互（KNOWN_ISSUES #20）', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('拉取证据包失败时显示错误信息与重试按钮，点击重试后正常渲染位点', async () => {
    vi.mocked(getEvidencePack)
      .mockRejectedValueOnce(new Error('网络暂时不可达'))
      .mockResolvedValueOnce(samplePack as any)

    const wrapper = mount(EvidencePackPanel, {
      props: {
        analysisId: 'seq_1',
        sampleName: 'sampleA',
        focusRefPos: 120,
      },
    })
    await flushPromises()

    expect(wrapper.find('.pack-error').text()).toContain('网络暂时不可达')
    const retryBtn = wrapper.find('.pack-retry-btn')
    expect(retryBtn.exists()).toBe(true)

    await retryBtn.trigger('click')
    await flushPromises()

    expect(getEvidencePack).toHaveBeenCalledTimes(2)
    expect(wrapper.find('.pack-error').exists()).toBe(false)
    expect(wrapper.find('.pack-detail').text()).toBe('重叠区待核')
  })

  it('下载失败时保留已加载证据包内容并支持点击重试重新触发下载', async () => {
    vi.mocked(getEvidencePack).mockResolvedValueOnce(samplePack as any)
    vi.mocked(downloadEvidencePack)
      .mockRejectedValueOnce(new Error('下载流中断'))
      .mockResolvedValueOnce(undefined as any)

    const wrapper = mount(EvidencePackPanel, {
      props: {
        analysisId: 'seq_1',
        sampleName: 'sampleA',
        focusRefPos: 120,
      },
    })
    await flushPromises()
    expect(wrapper.find('.pack-detail').exists()).toBe(true)

    await wrapper.find('.pack-actions button').trigger('click')
    await flushPromises()

    expect(wrapper.find('.pack-error').text()).toContain('下载流中断')
    // 已加载的证据包主体不被下载错误遮掉
    expect(wrapper.find('.pack-detail').exists()).toBe(true)

    await wrapper.find('.pack-retry-btn').trigger('click')
    await flushPromises()

    expect(downloadEvidencePack).toHaveBeenCalledTimes(2)
    expect(wrapper.find('.pack-error').exists()).toBe(false)
  })
})
