/**
 * 批量设计历史记录跨设备同步与删除回归测试
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import BatchDesignView from '@/views/BatchDesignView.vue'
import { useAuthStore } from '@/stores/auth'
import { recordBatch, loadBatchHistory } from '@/utils/batchHistory'

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('@/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api')>()
  return {
    ...actual,
    submitBatchDesign: vi.fn(),
    getBatchProgress: vi.fn(),
    getBatchReport: vi.fn(),
    getVectors: vi.fn(),
    getCodonTables: vi.fn(),
    getEnzymes: vi.fn(),
  }
})

vi.mock('@/api/batch', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/batch')>()
  return {
    ...actual,
    listBatchDesigns: vi.fn(),
    deleteBatchDesign: vi.fn(),
  }
})

import { getVectors, getCodonTables, getEnzymes } from '@/api'
import { listBatchDesigns, deleteBatchDesign } from '@/api/batch'

describe('BatchDesignView 历史同步与删除', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    vi.mocked(getVectors).mockResolvedValue([{ id: 'pET-28a', name: 'pET-28a(+)' } as any])
    vi.mocked(getCodonTables).mockResolvedValue([])
    vi.mocked(getEnzymes).mockResolvedValue({ total: 0, enzymes: {}, golden_gate_enzymes: [] })
    vi.mocked(listBatchDesigns).mockResolvedValue([])
    vi.mocked(deleteBatchDesign).mockResolvedValue({ deleted: true, batch_id: '', deleted_designs: 0 })
  })

  it('未登录态仅展示本地缓存历史，删除只清本地不调服务端', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    recordBatch({ batchId: 'batch_local_1', submittedAt: 1700000000000, total: 3 })

    const wrapper = mount(BatchDesignView, {
      global: {
        plugins: [pinia],
        stubs: { 'router-link': { template: '<a><slot /></a>', props: ['to'] } },
      },
    })
    await flushPromises()

    expect(listBatchDesigns).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('batch_local_1')
    expect(wrapper.text()).toContain('当前未登录')

    const delBtn = wrapper.findAll('.recent-item button').find((b) => b.text() === '删除')
    expect(delBtn).toBeTruthy()
    await delBtn!.trigger('click')
    await flushPromises()

    // 第一次点击只进入确认态，不删除任何记录。
    expect(deleteBatchDesign).not.toHaveBeenCalled()
    expect(loadBatchHistory()).toHaveLength(1)
    expect(wrapper.findAll('.recent-item')).toHaveLength(1)
    expect(wrapper.findAll('.recent-item button').some((b) => b.text() === '再次点击确认删除')).toBe(true)

    await wrapper.findAll('.recent-item button').find((b) => b.text() === '再次点击确认删除')!.trigger('click')
    await flushPromises()

    expect(deleteBatchDesign).not.toHaveBeenCalled()
    expect(loadBatchHistory()).toEqual([])
    expect(wrapper.findAll('.recent-item')).toHaveLength(0)
  })

  it('登录态拉取并合并服务端历史，删除服务端任务时同步调用 DELETE 接口与清理本地缓存', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const authStore = useAuthStore()
    authStore.user = { id: 'u1', email: 'u1@example.org', username: 'u1' }

    recordBatch({ batchId: 'batch_srv_1', submittedAt: 1700000000000, total: 2 })
    recordBatch({ batchId: 'batch_local_only', submittedAt: 1690000000000, total: 1 })
    vi.mocked(listBatchDesigns).mockResolvedValue([
      {
        batch_id: 'batch_srv_1',
        total: 2,
        completed: 2,
        failed: 0,
        status: 'completed',
        created_at: '2026-12-03T15:00:00',
        completed_at: '2026-12-03T15:01:00',
        sequence_preview: ['GeneA', 'GeneB'],
      },
    ])

    const wrapper = mount(BatchDesignView, {
      global: {
        plugins: [pinia],
        stubs: { 'router-link': { template: '<a><slot /></a>', props: ['to'] } },
      },
    })
    await flushPromises()

    expect(listBatchDesigns).toHaveBeenCalledWith(20)
    expect(wrapper.text()).toContain('已同步账号服务端历史记录')
    const items = wrapper.findAll('.recent-item')
    expect(items).toHaveLength(2)
    expect(items[0].text()).toContain('batch_srv_1')
    expect(items[0].text()).toContain('已完成')
    expect(items[0].text()).toContain('2/2 完成')
    expect(items[0].text()).toContain('GeneA、GeneB')
    expect(items[1].text()).toContain('batch_local_only')

    // 删除服务端记录：调 DELETE /design/batch/batch_srv_1 并同步从 localStorage 移除
    const srvDelBtn = items[0].findAll('button').find((b) => b.text() === '删除')!
    await srvDelBtn.trigger('click')
    await flushPromises()
    expect(deleteBatchDesign).not.toHaveBeenCalled()

    await items[0].findAll('button').find((b) => b.text() === '再次点击确认删除')!.trigger('click')
    await flushPromises()

    expect(deleteBatchDesign).toHaveBeenCalledWith('batch_srv_1')
    expect(loadBatchHistory().map((x) => x.batchId)).toEqual(['batch_local_only'])
    expect(wrapper.findAll('.recent-item')).toHaveLength(1)
  })
})
