import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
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

const mounted: VueWrapper[] = []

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
    vi.unstubAllGlobals()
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

  it('U-X31：历史分析卡片位于上传分析区之前，且可折叠', async () => {
    vi.mocked(listSequencingAnalyses).mockResolvedValue([
      {
        analysis_id: 'seq_h1', sample_name: 'SampleA', created_at: '2026-12-01T10:00:00',
        engine: 'internal', conclusion: '通过', read_count: 2, variant_count: 0,
        coverage_percent: 100, reference_length: 3000,
      },
    ])
    const wrapper = mountView()
    await flushPromises()
    const html = wrapper.html()
    expect(html.indexOf('history-card')).toBeGreaterThan(-1)
    expect(html.indexOf('history-card')).toBeLessThan(html.indexOf('sequencing-panel-stub'))

    // 默认展开；点「收起」后表格仍在 DOM 里但被隐藏
    expect(wrapper.find('.history-table').exists()).toBe(true)
    const toggle = wrapper.findAll('.history-actions button').at(-1)!
    expect(toggle.text()).toContain('收起')
    await toggle.trigger('click')
    expect(toggle.text()).toContain('展开')
    expect(wrapper.find('.history-table').exists()).toBe(true)
  })

  it('U-X27：历史支持前端检索与排序，默认保持后端顺序', async () => {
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
    vi.mocked(listSequencingAnalyses).mockResolvedValue(rows)

    const wrapper = mountView()
    await flushPromises()

    // 默认顺序 = 后端返回顺序（不擅自重排）
    const ids = () => wrapper.findAll('.history-table tbody tr').map((tr) => tr.text())
    expect(ids()).toHaveLength(3)
    expect(ids()[0]).toContain('SampleA')

    // 检索：按结论匹配，不区分大小写
    const search = wrapper.find('input.history-search')
    await search.setValue('待核对')
    expect(wrapper.findAll('.history-table tbody tr')).toHaveLength(1)
    expect(wrapper.text()).toContain('匹配 1 条')
    await search.setValue('sampleb')
    expect(wrapper.findAll('.history-table tbody tr')).toHaveLength(1)
    await search.setValue('没有这个样品')
    expect(wrapper.find('.history-table').exists()).toBe(false)
    expect(wrapper.text()).toContain('没有匹配')
    await search.setValue('')
    expect(wrapper.findAll('.history-table tbody tr')).toHaveLength(3)

    // 排序：点「样品」升序，再点一次降序；「默认顺序」恢复后端顺序
    const sortBtn = wrapper.findAll('.history-toolbar button').find((b) => b.text().includes('样品'))!
    await sortBtn.trigger('click')
    expect(ids()[0]).toContain('SampleA')
    await sortBtn.trigger('click')
    expect(ids()[0]).toContain('SampleC')
    const resetBtn = wrapper.findAll('.history-toolbar button').find((b) => b.text().includes('默认顺序'))!
    await resetBtn.trigger('click')
    expect(ids()[0]).toContain('SampleA')
  })

  it('U-X27：检索后的全选与批量删除只作用于当前可见记录', async () => {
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
    vi.mocked(listSequencingAnalyses).mockResolvedValueOnce(rows).mockResolvedValueOnce([rows[0], rows[2]])
    vi.mocked(batchDeleteSequencingAnalyses).mockResolvedValueOnce({
      deleted_ids: ['seq_h2'], deleted_count: 1, failed: [],
    })
    vi.stubGlobal('confirm', vi.fn(() => true))

    const wrapper = mountView()
    await flushPromises()

    await wrapper.find('input.history-search').setValue('sampleb')
    expect(wrapper.findAll('.history-table tbody tr')).toHaveLength(1)
    await wrapper.find('.history-table thead input[type="checkbox"]').trigger('change')

    expect(wrapper.find('.sel-count').text()).toContain('已选 1 条')
    expect(wrapper.find('.batch-del-btn').text()).toContain('批量删除 (1)')
    await wrapper.find('.batch-del-btn').trigger('click')
    await flushPromises()

    expect(batchDeleteSequencingAnalyses).toHaveBeenCalledWith(['seq_h2'])
    expect(deleteSequencingAnalysis).not.toHaveBeenCalled()
  })
})
