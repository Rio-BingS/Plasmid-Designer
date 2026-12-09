/**
 * UI 阶段 3 结果页回归锁（U-X17 ~ U-X22）
 *
 * 覆盖：
 * 1. U-X17：分析插入序列 / 新建设计 并入首屏 result-actions，旧的 download-section 移除
 * 2. U-X18：质粒图谱后移到长页面末尾，加载中有占位
 * 3. U-X19：分区导航用 button + scrollIntoView，不改 URL hash；reduced-motion 下不做平滑滚动
 * 4. U-X20：失败态给出出路（单条 → 返回修改；批量 → 返回批量任务）
 * 5. U-X21：复制序列有即时反馈并在 1.2s 后复位，clipboard 缺失也不抛
 * 6. U-X22：从批量进入带 from=batch，仅做纯导航返回
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createPinia } from 'pinia'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import ResultView from '@/views/ResultView.vue'
import BatchDesignView from '@/views/BatchDesignView.vue'

const read = (path: string) => readFileSync(resolve(__dirname, '../src', path), 'utf-8')

// vue-router 只提供 push + currentRoute：不装 router 插件也能挂载（与现有单测一致）
const routerMock = vi.hoisted(() => ({
  push: vi.fn(),
  currentRoute: { value: { query: {} as Record<string, unknown> } },
}))
vi.mock('vue-router', () => ({ useRouter: () => routerMock }))

vi.mock('@/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api')>()),
  getDesign: vi.fn(),
  downloadGenbank: vi.fn(),
  downloadPrimers: vi.fn(),
  getVectors: vi.fn(),
  getCodonTables: vi.fn(),
  getEnzymes: vi.fn(),
  submitBatchDesign: vi.fn(),
  getBatchProgress: vi.fn(),
  downloadBatchResults: vi.fn(),
  downloadBatchPrimers: vi.fn(),
  downloadBatchTemplate: vi.fn(),
  parseSpreadsheetFile: vi.fn(),
  getBatchReport: vi.fn(),
}))

vi.mock('@/map/api', () => ({ getDesignMap: vi.fn() }))

import { getDesign, getVectors, getCodonTables, getEnzymes } from '@/api'
import { getDesignMap } from '@/map/api'

const completed = {
  design_id: 'd1',
  status: 'completed',
  input_sequence: 'MKLVAGST*',
  optimized_sequence: 'ATGAAACTGGTTGCAGGTTCTACCTAA',
  vector_id: 'pET-28a',
  vector_name: 'pET-28a(+)',
  cloning_method: 'gibson',
  insert_source: 'pcr',
  validation_passed: true,
  clone_protocol: '1. 载体线性化\n2. 连接',
  cai: 0.8,
  gc_content: 52.1,
  final_length: 5368,
  primers: [
    { name: 'insert_F', sequence: 'ATGAAA', full_sequence: 'ATGAAACTG', tm: 60, gc_content: 50, length: 9, target_start: 0, target_end: 9 },
  ],
  warnings: [],
  errors: [],
  created_at: '2026-12-07T00:00:00Z',
} as any

const failed = {
  ...completed,
  status: 'failed',
  errors: ['酶切位点冲突'],
  optimized_sequence: '',
  clone_protocol: '',
} as any

function setClipboard(value: unknown) {
  Object.defineProperty(navigator, 'clipboard', { value, configurable: true })
}

async function mountResult(data: any) {
  vi.mocked(getDesign).mockResolvedValue(data)
  const wrapper = mount(ResultView, {
    props: { designId: 'd1' },
    // 必须挂到 document：scrollToSection 用 document.getElementById 定位分区
    attachTo: document.body,
    global: {
      plugins: [createPinia()],
      stubs: {
        'router-link': { template: '<a><slot /></a>', props: ['to'] },
        MapViewer: { template: '<div class="mv-stub" />' },
      },
    },
  })
  await flushPromises()
  return wrapper
}

function buttonByText(wrapper: any, text: string) {
  return wrapper.findAll('button').find((b: any) => b.text().includes(text))
}

/** 只在分区导航里找按钮（避免与首屏「查看质粒图谱」等主操作混淆） */
function navButton(wrapper: any, text: string) {
  return wrapper.findAll('.section-nav button').find((b: any) => b.text().trim() === text)
}

let scrollSpy: any
let originalMatchMedia: any

beforeEach(() => {
  vi.clearAllMocks()
  routerMock.currentRoute.value = { query: {} }
  localStorage.clear()
  scrollSpy = vi.fn()
  ;(Element.prototype as any).scrollIntoView = scrollSpy
  originalMatchMedia = window.matchMedia
  setClipboard(undefined)
  vi.mocked(getVectors).mockResolvedValue([{ id: 'pET-28a', name: 'pET-28a(+)' } as any])
  vi.mocked(getCodonTables).mockResolvedValue([] as any)
  vi.mocked(getEnzymes).mockResolvedValue({ total: 0, enzymes: {}, golden_gate_enzymes: [] } as any)
})

afterEach(() => {
  window.matchMedia = originalMatchMedia
  setClipboard(undefined)
  vi.useRealTimers()
  document.body.innerHTML = ''
})

describe('U-X17 结果主操作收尾', () => {
  it('源码层面：次要操作并入 result-actions，旧 download-section 移除', () => {
    const source = read('views/ResultView.vue')
    expect(source).toContain('class="result-actions"')
    expect(source).toContain('@click="goAnalyze"')
    expect(source).toContain('@click="goRedesign"')
    expect(source).not.toContain('download-section')
    expect(source).not.toContain('更多操作')
    expect(source).not.toContain('download-buttons')
    // 主操作仍在指标区之前（阶段 1 锁）
    expect(source.indexOf('class="result-actions"')).toBeLessThan(source.indexOf('class="metrics-grid"'))
  })

  it('挂载后首屏就能拿到全部主操作，且页面不再有第二个下载区', async () => {
    const wrapper = await mountResult(completed)
    for (const label of ['下载 GenBank 文件', '下载引物订单表', '前往测序验证', '分析插入序列', '新建设计']) {
      expect(buttonByText(wrapper, label), label).toBeTruthy()
    }
    expect(wrapper.find('.download-section').exists()).toBe(false)
    expect(wrapper.find('.result-actions').text()).toContain('分析插入序列')
  })
})

describe('U-X18 图谱后移与占位', () => {
  it('源码层面：图谱分区位于克隆方案之后，且带占位与最小高度', () => {
    const source = read('views/ResultView.vue')
    expect(source).toContain('id="result-map"')
    expect(source).toContain('class="result-section map-section map-placeholder"')
    expect(source.indexOf('id="result-map"')).toBeGreaterThan(source.indexOf('id="result-protocol"'))
    expect(source.indexOf('id="result-map"')).toBeGreaterThan(source.indexOf('id="result-primers"'))
    expect(source).toMatch(/\.map-section\s*\{[\s\S]*min-height/)
    // 死样式已清
    expect(source).not.toContain('map-toggle-section')
  })

  it('点击查看质粒图谱后，图谱渲染在页面末尾（引物区之后）', async () => {
    vi.mocked(getDesignMap).mockResolvedValue({ version: 'plasmid-map/1', length: 100, features: [] } as any)
    const wrapper = await mountResult(completed)
    expect(wrapper.find('#result-map').exists()).toBe(false)
    await buttonByText(wrapper, '查看质粒图谱').trigger('click')
    await flushPromises()
    const html = wrapper.html()
    expect(html).toContain('result-map')
    expect(html.indexOf('result-map')).toBeGreaterThan(html.indexOf('result-primers'))
    expect(html.indexOf('result-map')).toBeGreaterThan(html.indexOf('result-protocol'))
  })
})

describe('U-X19 分区导航（不改 hash）', () => {
  it('源码层面：六个分区 id 齐备、导航有 aria-label，且不写 hash 链接', () => {
    const source = read('views/ResultView.vue')
    for (const id of ['result-overview', 'result-sequence', 'result-primers', 'result-validation', 'result-protocol', 'result-map']) {
      expect(source, id).toContain(`id="${id}"`)
    }
    expect(source).toContain('aria-label="结果分区"')
    expect(source).toContain('scrollIntoView')
    expect(source).not.toContain('href="#result-')
    expect(source).not.toContain('location.hash')
    // 导航夹在主操作与指标区之间
    expect(source.indexOf('class="section-nav"')).toBeGreaterThan(source.indexOf('class="result-actions"'))
    expect(source.indexOf('class="section-nav"')).toBeLessThan(source.indexOf('class="metrics-grid"'))
  })

  it('点击分区按钮滚动到目标分区且不改 URL hash、不触发路由跳转', async () => {
    const wrapper = await mountResult(completed)
    const nav = wrapper.find('.section-nav')
    expect(nav.attributes('aria-label')).toBe('结果分区')
    const overview = navButton(wrapper, '概览')
    expect(overview).toBeTruthy()
    await overview.trigger('click')
    expect(scrollSpy).toHaveBeenCalledTimes(1)
    expect(scrollSpy.mock.calls[0][0]).toEqual({ behavior: 'smooth', block: 'start' })
    expect(window.location.hash).toBe('')
    expect(routerMock.push).not.toHaveBeenCalled()
    // 目标分区存在且可被聚焦
    expect(wrapper.find('#result-overview').attributes('tabindex')).toBe('-1')
  })

  it('prefers-reduced-motion 下不做平滑滚动', async () => {
    ;(window as any).matchMedia = vi.fn(() => ({ matches: true }))
    const wrapper = await mountResult(completed)
    await navButton(wrapper, '概览').trigger('click')
    expect(scrollSpy.mock.calls[0][0]).toEqual({ behavior: 'auto', block: 'start' })
  })

  it('缺失的分区不出现在导航里（无克隆方案、未加载图谱时）', async () => {
    const wrapper = await mountResult({ ...completed, clone_protocol: '' })
    expect(navButton(wrapper, '克隆方案')).toBeFalsy()
    expect(navButton(wrapper, '图谱')).toBeFalsy()
    expect(navButton(wrapper, '概览')).toBeTruthy()
    expect(navButton(wrapper, '验证')).toBeTruthy()
  })
})

describe('U-X20 失败态给出路', () => {
  it('单条设计失败：返回修改跳到设计页', async () => {
    const wrapper = await mountResult(failed)
    expect(wrapper.find('.failed-state').classes()).toContain('alert')
    const btn = buttonByText(wrapper, '返回修改')
    expect(btn).toBeTruthy()
    await btn.trigger('click')
    expect(routerMock.push).toHaveBeenCalledWith('/design')
  })

  it('批量项失败：只回批量页，不承诺参数已恢复', async () => {
    routerMock.currentRoute.value = { query: { from: 'batch' } }
    const wrapper = await mountResult(failed)
    expect(buttonByText(wrapper, '返回修改')).toBeFalsy()
    const btn = buttonByText(wrapper, '返回批量任务')
    expect(btn).toBeTruthy()
    await btn.trigger('click')
    expect(routerMock.push).toHaveBeenCalledWith('/batch')
  })
})

describe('U-X21 复制反馈', () => {
  it('复制后显示已复制，1.2s 后复位；复制内容仍是优化后序列', async () => {
    vi.useFakeTimers()
    const writeText = vi.fn().mockResolvedValue(undefined)
    setClipboard({ writeText })
    const wrapper = await mountResult(completed)
    const btn = buttonByText(wrapper, '复制序列')
    expect(btn).toBeTruthy()
    await btn.trigger('click')
    expect(writeText).toHaveBeenCalledWith(completed.optimized_sequence)
    expect(wrapper.text()).toContain('✓ 已复制')
    vi.advanceTimersByTime(1200)
    await nextTick()
    expect(wrapper.text()).not.toContain('✓ 已复制')
    expect(buttonByText(wrapper, '复制序列')).toBeTruthy()
  })

  it('navigator.clipboard 缺失时走兜底，不抛错也照样给反馈', async () => {
    setClipboard(undefined)
    const wrapper = await mountResult(completed)
    let threw = false
    try {
      await buttonByText(wrapper, '复制序列').trigger('click')
    } catch {
      threw = true
    }
    expect(threw).toBe(false)
    expect(wrapper.text()).toContain('✓ 已复制')
  })
})

describe('U-X22 从批量进入的纯导航返回', () => {
  it('完成态带 from=batch 时首屏出现返回批量任务入口', async () => {
    routerMock.currentRoute.value = { query: { from: 'batch' } }
    const wrapper = await mountResult(completed)
    const btn = buttonByText(wrapper, '返回批量任务')
    expect(btn).toBeTruthy()
    await btn.trigger('click')
    expect(routerMock.push).toHaveBeenCalledWith('/batch')
  })

  it('非批量来源不出现该入口', async () => {
    const wrapper = await mountResult(completed)
    expect(buttonByText(wrapper, '返回批量任务')).toBeFalsy()
  })

  it('BatchDesignView.viewResult 只带 from=batch 标记，不带任务状态', async () => {
    const wrapper = mount(BatchDesignView, {
      global: {
        plugins: [createPinia()],
        stubs: { 'router-link': { template: '<a><slot /></a>', props: ['to'] } },
      },
    })
    await flushPromises()
    const vm = wrapper.vm as any
    vm.batchId = 'b1'
    vm.viewResult('d1')
    expect(routerMock.push).toHaveBeenCalledWith({ path: '/result/d1', query: { from: 'batch' } })
    routerMock.push.mockClear()
    vm.batchId = ''
    vm.viewResult('d2')
    expect(routerMock.push).toHaveBeenCalledWith({ path: '/result/d2', query: {} })
  })
})
