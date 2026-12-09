import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const read = (path: string) => readFileSync(resolve(__dirname, '../src', path), 'utf-8')

describe('UI 阶段 1 回归锁', () => {
  it('全局提供可见键盘焦点环与 reduced-motion', () => {
    const css = read('styles/base.css')
    expect(css).toMatch(/:focus-visible\s*\{/)
    expect(css).toContain('outline: 3px solid var(--color-border-focus)')
    expect(css).toMatch(/@media\s*\(prefers-reduced-motion:\s*reduce\)/)
  })

  it('键盘焦点不会被组件的鼠标聚焦样式覆盖', () => {
    expect(read('styles/components.css')).toContain('.form-input:focus:not(:focus-visible)')
    expect(read('components/AuthModal.vue')).toContain('.form-input:focus:not(:focus-visible)')
    expect(read('components/EnzymeAutocomplete.vue')).toContain('.es-input:focus:not(:focus-visible)')
    expect(read('views/BatchSequencingView.vue')).toContain('.batch-search:focus:not(:focus-visible)')
    expect(read('views/MapView.vue')).not.toMatch(/\.map-drop[^\n]*outline:\s*none/)
  })

  it('结果页引物表使用可聚焦的横向滚动容器', () => {
    const source = read('views/ResultView.vue')
    expect(source).toContain('class="primers-table table-scroll"')
    expect(source).toContain('aria-label="引物 / 寡核苷酸表"')
    expect(source).toMatch(/\.primers-table\s*\{[\s\S]*overflow-x:\s*auto/)
  })

  it('分析页四张宽表都放进滚动容器', () => {
    const source = read('views/AnalysisView.vue')
    expect(source.match(/class="table-scroll/g)).toHaveLength(4)
    expect(source).not.toMatch(/<div[^>]*style="[^"]*overflow-x:\s*auto/)
  })

  it('测序历史结论可展开查看全文', () => {
    const source = read('views/SequencingView.vue')
    expect(source).toContain('class="history-table-scroll table-scroll"')
    expect(source).toContain('<details v-if="h.conclusion" class="conclusion-fold">')
    expect(source).toContain('class="conclusion-full"')
  })

  it('hover-only 操作提供键盘与触屏回退', () => {
    const vectors = read('views/VectorsView.vue')
    const sequencing = read('components/SequencingPanel.vue')
    expect(vectors).toContain('.vector-card:focus-within .card-actions')
    expect(vectors).toContain('@media (hover: none), (pointer: coarse)')
    expect(sequencing).toContain('.gt-track:focus-within .gt-hide')
    expect(sequencing).toContain('@media (hover: none), (pointer: coarse)')
  })

  it('缺失的兼容工具类提升为全局样式', () => {
    const css = read('styles/components.css')
    for (const selector of ['.btn-small', '.btn-sm', '.mono', '.section-title', '.hint-text', '.seq-table']) {
      expect(css).toContain(selector)
    }
  })

  it('限制性克隆预览在窄屏保持最小可读宽度', () => {
    const source = read('components/RestrictionPreview.vue')
    expect(source).toMatch(/\.rp\s*\{[\s\S]*overflow-x:\s*auto/)
    expect(source).toMatch(/\.rp-svg\s*\{[\s\S]*min-width:\s*720px/)
  })

  it('核心可点击卡片使用原生按钮或显式入口', () => {
    const insertSource = read('components/design/DesignSequenceAndVectorSection.vue')
    const cloningSource = read('components/design/DesignCloningAndOptimizationSection.vue')
    const batchProgress = read('components/batch/BatchProgressSection.vue')
    const vectors = read('views/VectorsView.vue')
    expect(insertSource.match(/<button\s+type="button"\s+class="method-card"/g)).toHaveLength(2)
    expect(cloningSource.match(/<button\s+type="button"\s+class="method-card"/g)).toHaveLength(3)
    expect(batchProgress).toContain('<button\n          v-for="result in progress.results"')
    expect(vectors).toContain('class="vector-title-btn"')
    expect(vectors).not.toContain('class="vector-card" @click')
  })

  it('图谱与测序列表项提供键盘入口', () => {
    const digest = read('map/components/DigestPanel.vue')
    const viewer = read('map/components/MapViewer.vue')
    const matchMap = read('components/sequencing/MatchMap.vue')
    expect(digest).toContain('@keydown.enter.prevent="selectFragment(f)"')
    expect(viewer).toContain('@keydown.enter.prevent="store.selectFeature(r.f.id)"')
    expect(viewer).toContain('@keydown.enter.prevent="selectEnzyme(r.e.name)"')
    expect(matchMap).toContain('@keydown.enter.prevent="jumpTo(p.mark)"')
    expect(matchMap).toContain('@keydown.enter.prevent="jumpTo(m)"')
  })

  it('设计清空与批量删除均需要第二次点击确认', () => {
    expect(read('views/DesignView.vue')).toContain('再次点击确认清空')
    expect(read('views/BatchDesignView.vue')).toContain('再次点击确认删除')
  })

  it('批量提交后进度优先于表单展示', () => {
    const source = read('views/BatchDesignView.vue')
    expect(source).toContain('class="active-batch-toolbar"')
    expect(source).toContain('v-show="!batchId || showFormAfterSubmit" class="batch-form-fields"')
    expect(source.indexOf('<BatchProgressSection')).toBeLessThan(source.indexOf('class="batch-form-fields"'))
  })

  it('结果主操作与测序错误信息位于操作按钮附近', () => {
    const result = read('views/ResultView.vue')
    const upload = read('components/sequencing/SequencingUploadSection.vue')
    expect(result).toContain('class="result-actions"')
    expect(result.indexOf('class="result-actions"')).toBeLessThan(result.indexOf('class="metrics-grid"'))
    expect(upload.indexOf('v-if="errorMsg"')).toBeLessThan(upload.indexOf('class="analyze-btn"'))
  })
})
