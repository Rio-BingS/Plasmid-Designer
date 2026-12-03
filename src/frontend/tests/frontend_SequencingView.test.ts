import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createRouter, createWebHistory } from 'vue-router'
import { createPinia, setActivePinia } from 'pinia'
import SequencingView from '@/views/SequencingView.vue'
import SequencingPanel from '@/components/SequencingPanel.vue'
import { useAuthStore } from '@/stores/auth'

vi.mock('@/api', () => ({
  fetchDesignGenbankFile: vi.fn(),
  fetchVectorGenbankFile: vi.fn(),
  listSequencingAnalyses: vi.fn().mockResolvedValue([]),
  getSequencingAnalysis: vi.fn(),
  deleteSequencingAnalysis: vi.fn(),
  batchDeleteSequencingAnalyses: vi.fn(),
}))

import {
  fetchDesignGenbankFile, fetchVectorGenbankFile,
  listSequencingAnalyses, deleteSequencingAnalysis, batchDeleteSequencingAnalyses,
} from '@/api'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/sequencing', component: SequencingView },
    { path: '/', component: { template: '<div />' } },
  ],
})

const mounted: ReturnType<typeof mountView>[] = []

function mountView() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const wrapper = mount(SequencingView, {
    global: {
      plugins: [router, pinia],
      // 面板只验证挂载与 props 传递，内部逻辑由 SequencingPanel 自己的用例覆盖
      stubs: { SequencingPanel: true },
    },
  })
  mounted.push(wrapper)
  return wrapper
}

describe('SequencingView', () => {
  beforeEach(async () => {
    vi.clearAllMocks()
    await router.push('/sequencing')
    await router.isReady()
  })

  // 视图监听 route.query：不卸载的话旧实例的 watcher 会在后续用例里重复请求
  afterEach(() => {
    while (mounted.length) mounted.pop()?.unmount()
  })

  it('直接打开即显示分析面板，无参考选择区', () => {
    const wrapper = mountView()
    expect(wrapper.findComponent(SequencingPanel).exists()).toBe(true)
    expect(wrapper.find('.history-card').exists()).toBe(true)
    // 旧版「选择参考序列」区块应已移除
    expect(wrapper.find('.mode-tabs').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('输入设计任务 ID')
  })

  it('深链 mode=design&ref=… 自动带入设计 GenBank 作为参考', async () => {
    const refFile = new File(['LOCUS'], 'design_x.gb')
    vi.mocked(fetchDesignGenbankFile).mockResolvedValue(refFile)
    await router.push({ path: '/sequencing', query: { mode: 'design', ref: 'design_x' } })
    const wrapper = mountView()
    await flushPromises()

    expect(fetchDesignGenbankFile).toHaveBeenCalledWith('design_x')
    const panel = wrapper.findComponent(SequencingPanel)
    expect((panel.props('initialReference') as File | null)?.name).toBe('design_x.gb')
    expect(wrapper.text()).not.toContain('未能自动带入参考序列')
  })

  it('深链 mode=vector&ref=… 走载体 GenBank 带入', async () => {
    const refFile = new File(['LOCUS'], 'pET-28a.gb')
    vi.mocked(fetchVectorGenbankFile).mockResolvedValue(refFile)
    await router.push({ path: '/sequencing', query: { mode: 'vector', ref: 'pET-28a' } })
    const wrapper = mountView()
    await flushPromises()

    expect(fetchVectorGenbankFile).toHaveBeenCalledWith('pET-28a')
    expect((wrapper.findComponent(SequencingPanel).props('initialReference') as File | null)?.name)
      .toBe('pET-28a.gb')
  })

  it('深链带入失败时给出提示且不阻塞手动上传', async () => {
    vi.mocked(fetchDesignGenbankFile).mockRejectedValue(new Error('gone'))
    await router.push({ path: '/sequencing', query: { mode: 'design', ref: 'design_gone' } })
    const wrapper = mountView()
    await flushPromises()

    expect(wrapper.text()).toContain('未能自动带入参考序列')
    expect(wrapper.findComponent(SequencingPanel).exists()).toBe(true)
  })

  it('从深链跳回普通 /sequencing 时不残留自动参考', async () => {
    const refFile = new File(['LOCUS'], 'pET-21a.gb')
    vi.mocked(fetchVectorGenbankFile).mockResolvedValue(refFile)
    await router.push({ path: '/sequencing', query: { mode: 'vector', ref: 'pET-21a' } })
    const wrapper = mountView()
    await flushPromises()
    expect((wrapper.findComponent(SequencingPanel).props('initialReference') as File)?.name)
      .toBe('pET-21a.gb')

    // 点导航回普通 /sequencing（组件复用）：自动带入的参考应被清空，且不重复请求
    await router.push('/sequencing')
    await flushPromises()
    expect(wrapper.findComponent(SequencingPanel).props('initialReference')).toBeNull()
    expect(fetchVectorGenbankFile).toHaveBeenCalledTimes(1)
  })

  it('深链请求返回前路由已离开：迟到的响应被丢弃不残留', async () => {
    let resolveFetch!: (f: File) => void
    vi.mocked(fetchVectorGenbankFile).mockImplementation(
      () => new Promise<File>((res) => { resolveFetch = res })
    )
    await router.push({ path: '/sequencing', query: { mode: 'vector', ref: 'pET-21a' } })
    const wrapper = mountView()
    await flushPromises()

    // 响应仍在途中就跳回普通页
    await router.push('/sequencing')
    await flushPromises()
    resolveFetch(new File(['LOCUS'], 'pET-21a.gb'))  // 迟到的响应
    await flushPromises()

    expect(wrapper.findComponent(SequencingPanel).props('initialReference')).toBeNull()
  })

  it('仅有批量测序权限时降级为只读回看：隐藏上传分析区，保留历史', () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    // featureAllowed 以 site-config 的 effective_features 为唯一依据
    auth.siteConfig = {
      registration_open: true,
      email_verification_required: false,
      tier: 'user',
      features: { anonymous: [], user: ['sequencing_batch'] },
      effective_features: ['sequencing_batch'],
    } as never
    const wrapper = mount(SequencingView, {
      global: { plugins: [router, pinia], stubs: { SequencingPanel: true } },
    })
    mounted.push(wrapper)
    expect(wrapper.findComponent(SequencingPanel).exists()).toBe(false)
    expect(wrapper.text()).toContain('未对当前账户开放')
    expect(wrapper.find('.history-card').exists()).toBe(true)
  })

  it('历史分析支持勾选部分记录、全选与批量删除', async () => {
    const rows = [
      {
        analysis_id: 'seq_h1', sample_name: 'SampleA', created_at: '2026-12-01T10:00:00',
        engine: 'internal', conclusion: '通过', read_count: 2, variant_count: 0,
        coverage_percent: 100, reference_length: 3000,
      },
      {
        analysis_id: 'seq_h2', sample_name: 'SampleB', created_at: '2026-12-01T11:00:00',
        engine: 'internal', conclusion: '待核对', read_count: 2, variant_count: 1,
        coverage_percent: 98, reference_length: 3000,
      },
      {
        analysis_id: 'seq_h3', sample_name: 'SampleC', created_at: '2026-12-01T12:00:00',
        engine: 'internal', conclusion: '通过', read_count: 1, variant_count: 0,
        coverage_percent: 80, reference_length: 3000,
      },
    ]
    vi.mocked(listSequencingAnalyses).mockResolvedValueOnce(rows).mockResolvedValueOnce([rows[2]])
    vi.mocked(batchDeleteSequencingAnalyses).mockResolvedValueOnce({
      deleted_ids: ['seq_h1', 'seq_h2'], deleted_count: 2, failed: [],
    })
    vi.stubGlobal('confirm', vi.fn(() => true))

    const wrapper = mountView()
    await flushPromises()

    // 勾选前两条并点击批量删除 → 优先走单次轻量批量接口
    const rowChecks = wrapper.findAll('.history-table tbody input[type="checkbox"]')
    expect(rowChecks).toHaveLength(3)
    await rowChecks[0].trigger('change')
    await rowChecks[1].trigger('change')
    expect(wrapper.find('.batch-del-btn').text()).toContain('批量删除 (2)')

    await wrapper.find('.batch-del-btn').trigger('click')
    await flushPromises()

    expect(batchDeleteSequencingAnalyses).toHaveBeenCalledWith(['seq_h1', 'seq_h2'])
    expect(deleteSequencingAnalysis).not.toHaveBeenCalled()
    expect(wrapper.findAll('.history-table tbody tr')).toHaveLength(1)

    // 全选剩余一条；若后端尚未重启返回 404 → 自动降级串行删除
    vi.mocked(batchDeleteSequencingAnalyses).mockRejectedValueOnce({ response: { status: 404 } })
    vi.mocked(deleteSequencingAnalysis).mockResolvedValueOnce(undefined)
    vi.mocked(listSequencingAnalyses).mockResolvedValueOnce([])
    await wrapper.find('.history-table thead input[type="checkbox"]').trigger('change')
    expect(wrapper.find('.batch-del-btn').text()).toContain('批量删除 (1)')
    await wrapper.find('.batch-del-btn').trigger('click')
    await flushPromises()
    expect(deleteSequencingAnalysis).toHaveBeenCalledWith('seq_h3')
    vi.unstubAllGlobals()
  })
})
