import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import SequencingPanel from '@/components/SequencingPanel.vue'
import type { SequencingAnalysis, AlignmentView, ReadTrace } from '@/api'

vi.mock('@/api', () => ({
  analyzeSequencingFiles: vi.fn(),
  getReadTrace: vi.fn(),
  exportConsensus: vi.fn(),
  parseSequencingReference: vi.fn(),
  formatApiError: vi.fn((_e: unknown, fallback: string) => fallback)
}))

import { analyzeSequencingFiles, getReadTrace, parseSequencingReference } from '@/api'

const mockAnalysis: SequencingAnalysis = {
  analysis_id: 'seq_test1',
  sample_name: 'my_construct',
  created_at: '2026-01-01T00:00:00',
  engine: 'internal+biopython',
  conclusion: '共检出 1 处差异（覆盖 12.0%）',
  reads: [{
    index: 0, filename: 'r1.ab1', raw_length: 500, trimmed_length: 480,
    mean_q: 38, direction: '+', ref_start: 100, ref_end: 580,
    identity: 0.998, mixed_positions: []
  }],
  variants: [{
    ref_pos: 200, type: 'substitution', ref_base: 'A', alt_base: 'G', length: 1,
    read_q: 40, support_reads: 1, features: [{ name: 'GFP', type: 'CDS' }],
    aa_change: 'GFP:K5E', frameshift: false,
    enzyme_sites_lost: ['EcoRI'], enzyme_sites_gained: []
  }],
  consensus: { sequence: 'ACGT'.repeat(25), covered_ranges: [[1, 500]], coverage_percent: 12 },
  coverage_ranges: [[100, 580]],
  mixed_detected: {},
  errors: [],
  reference_length: 5000,
  features: []
}

/** 100 列对齐：col 5 一处错配（参考 A → read G，Q=12 低质量） */
function makeAlignmentView(): AlignmentView {
  const ref = 'ACGTA'.repeat(20)
  const read = ref.split('')
  read[5] = 'G'
  return {
    ref_start: 101,
    ref_aligned: ref,
    read_aligned: read.join(''),
    q_aligned: Array.from({ length: 100 }, (_, i) => (i === 5 ? 12 : 40))
  }
}

const mockTrace: ReadTrace = {
  filename: 'r1.ab1',
  bases: 'ACGTACGTAC',
  quality: [40, 40, 40, 40, 40, 12, 40, 40, 40, 40],
  channels: { A: [], T: [], G: [], C: [] },
  peak_indices: []
}

function makeFile(name: string, content = 'x'): File {
  return new File([content], name, { type: 'application/octet-stream' })
}

describe('SequencingPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders upload area initially with nothing staged', () => {
    const wrapper = mount(SequencingPanel)
    expect(wrapper.text()).toContain('Sanger 测序结果验证')
    expect(wrapper.text()).toContain('开始自动分析')
    expect(wrapper.text()).toContain('尚未选择文件')
    expect(wrapper.find('.analyze-btn').attributes('disabled')).toBeDefined()
  })

  it('classifies mixed folder files into reference / reads / ignored', async () => {
    const wrapper = mount(SequencingPanel)
    ;(wrapper.vm as any).addFiles([
      makeFile('r1.ab1'),
      makeFile('construct.gb'),
      makeFile('notes.txt'),
      makeFile('second.dna'),
      makeFile('r2.ab1'),
    ])
    await wrapper.vm.$nextTick()

    const text = wrapper.text()
    expect(text).toContain('construct.gb')      // 参考序列
    expect(text).toContain('测序文件 × 2')       // 两个 .ab1
    expect(text).toContain('r1.ab1')
    expect(text).toContain('r2.ab1')
    expect(text).toContain('已忽略无关文件')      // notes.txt
    expect(text).toContain('已忽略多余的参考文件') // second.dna
    // 参考与 reads 齐备，不应出现缺失提示，分析按钮可用
    expect(text).not.toContain('还差')
    expect(wrapper.find('.analyze-btn').attributes('disabled')).toBeUndefined()
  })

  it('stages initialReference prop automatically (deep link)', async () => {
    const ref = makeFile('design_x.gb')
    const wrapper = mount(SequencingPanel, { props: { initialReference: ref } })
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('design_x.gb')
    expect(wrapper.text()).toContain('还差 .ab1 测序文件')
  })

  it('runs analysis with reference + reads via generic endpoint', async () => {
    vi.mocked(analyzeSequencingFiles).mockResolvedValue(mockAnalysis)
    const wrapper = mount(SequencingPanel)
    ;(wrapper.vm as any).addFiles([makeFile('construct.gb'), makeFile('r1.ab1')])
    ;(wrapper.vm as any).runAnalysis()
    await flushPromises()

    expect(analyzeSequencingFiles).toHaveBeenCalledTimes(1)
    const [ref, reads, minQ, decompose] = vi.mocked(analyzeSequencingFiles).mock.calls[0]
    expect(ref.name).toBe('construct.gb')
    expect(reads.map((f: File) => f.name)).toEqual(['r1.ab1'])
    expect(minQ).toBe(20)
    expect(decompose).toBe(true)

    const text = wrapper.text()
    expect(text).toContain('共检出 1 处差异')
    expect(text).toContain('EcoRI')
    expect(text).toContain('GFP:K5E')
    expect(text).toContain('导出 FASTA')
  })

  it('shows historical analysis when preset injected', async () => {
    const wrapper = mount(SequencingPanel, { props: { preset: mockAnalysis } })
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('共检出 1 处差异')
  })

  it('renders poly homopolymer structures with repeat counts', async () => {
    const analysis = {
      ...mockAnalysis,
      homopolymers: [
        { base: 'A', start: 3993, end: 4062, length: 70, ref_repeat_count: 70, observed_repeat_count: 70,
          count_reliable: true, variant: null, peak_measured: 70, peak_missing: 0, peak_inserted: 0, run_covered: 70 },
        { base: 'T', start: 500, end: 521, length: 22, ref_repeat_count: 22, observed_repeat_count: 20,
          count_reliable: false, peak_measured: 20, peak_missing: 2, peak_inserted: 0, run_covered: 22,
          variant: { ref_pos: 500, type: 'deletion', length: 2, confidence: 'medium' } },
      ],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()

    const text = wrapper.text()
    expect(text).toContain('poly 同聚物 / 重复结构')
    expect(text).toContain('poly(A)')
    expect(text).toContain('3993-4062（参考 70 个 A）')
    expect(text).toContain('poly(A) 碱基类型完整：实测 70 个 A，参考 70 个 A')
    expect(text).toContain('poly(T)')
    expect(text).toContain('缺失 2 个 T：实测 20 个 T，参考 22 个 T')
    expect(text).toContain('峰图证据与调用不一致')
  })

  it('hides sub-threshold repeats by default and labels dinucleotide repeats correctly', async () => {
    const analysis = {
      ...mockAnalysis,
      homopolymers: [
        { base: 'A', start: 3993, end: 4062, length: 70, ref_repeat_count: 70, observed_repeat_count: 70,
          count_reliable: true, variant: null, peak_measured: 70, peak_missing: 0, peak_inserted: 0, run_covered: 70 },
        { base: 'A', start: 700, end: 711, length: 12, tier: 'observed', ref_repeat_count: 12, observed_repeat_count: 12,
          count_reliable: true, variant: null, peak_measured: 12, peak_missing: 0, peak_inserted: 0, run_covered: 12 },
        { base: 'A', unit: 'AT', period: 2, start: 900, end: 907, length: 8, ref_repeat_count: 4, observed_repeat_count: 4,
          count_reliable: true, variant: null },
      ],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()

    let text = wrapper.text()
    expect(text).toContain('poly(A)')
    expect(text).toContain('3993-4062（参考 70 个 A）')
    // 阈值默认 20：观察级 12bp 与 (AT)×4 微卫星默认隐藏，且给出隐藏计数
    expect(text).not.toContain('700-711')
    expect(text).not.toContain('(AT)×4')
    expect(text).toContain('另有 2 条长度 < 20bp 的短同聚物/微卫星重复已默认隐藏')

    // 调低阈值到 8：全部显示，微卫星按 (AT)×4 标注而非 poly(A)
    await wrapper.find('select.poly-thresh').setValue(8)
    text = wrapper.text()
    expect(text).toContain('700-711（参考 12 个 A）')
    expect(text).toContain('(AT)×4 重复')
    expect(text).toContain('900-907（参考 4 个 AT 单元）')
    expect(text).not.toContain('已默认隐藏')
  })

  it('leads with peak-derived verdict and per-primer breakdown (user-specified layout)', async () => {
    const analysis = {
      ...mockAnalysis,
      homopolymers: [{
        base: 'A', start: 3925, end: 4031, length: 107, ref_repeat_count: 107,
        observed_repeat_count: 107, count_reliable: false, variant: null,
        peak_measured: 106, peak_missing: 1, peak_inserted: 0, run_covered: 107,
        length_estimate: 100, length_method: 'width', length_ci: [98, 101] as [number, number],
        read_counts: [
          { filename: 'S00014-40002-1seqF1.ab1', direction: '+', peak_count: 100, coverage: 'partial' as const, covered_span: [3925, 4025] as [number, number], called_count: 100 },
          { filename: 'S00014-M13F-75.ab1', direction: '-', peak_count: 100, coverage: 'partial' as const, covered_span: [3931, 4031] as [number, number], called_count: 101 },
        ],
      }],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()

    const text = wrapper.text()
    // 第一行：以峰图解读开头（缺失几个什么碱基 / 实测 / 参考）
    expect(text).toContain('缺失 1 个 A：实测 106 个 A，参考 107 个 A')
    expect(text).toContain('峰图证据与调用不一致')
    expect(text).toContain('宽度法约 100 个 A（区间 98–101）')
    // 第二行：引物覆盖情况（覆盖段 + 调用/峰）
    expect(text).toContain('引物覆盖：')
    expect(text).toContain('S00014-40002-1seqF1.ab1正向覆盖段3925-4025调用100/峰100')
    expect(text).toContain('S00014-M13F-75.ab1反向覆盖段3931-4031调用101/峰100')
    // 第三行：逐引物判读（调用 vs 可分辨峰 → 出入标记；覆盖情况）
    expect(text).toContain('S00014-40002-1seqF1.ab1（正向）：调用 100，可分辨峰 100 → 峰图与调用一致；仅覆盖该结构 3925-4025，未完整跨过')
    expect(text).toContain('S00014-M13F-75.ab1（反向）：调用 101，可分辨峰 100 → 峰图与调用有出入（差 1），标记矛盾')
    // 证据边界：无完整覆盖 read 时明示合成口径
    expect(text).toContain('无完整覆盖的 read：主判读由各覆盖段峰图合成（缺失取各段最大值）')
  })

  it('T15 低置信行不再折叠：常显并按待处理优先级排前，仅结论文本保留折叠', async () => {
    const analysis = {
      ...mockAnalysis,
      // W12：低置信行文案改「未决（」口径；折叠只消费 conclusion_groups 结构化分组
      conclusion: '共检出 2 处差异（覆盖 12.0%）：\n位置 200 A→G（高置信）\n  ↳ 新增酶切位点: EcoRI\n【DEMOAB CDS】CDS 已完整覆盖\n位置 380 缺失 1bp（非编码区），未决（测序噪声或混合峰无法排除，需人工核对峰图）\n  ↳ 破坏酶切位点: BsaHI',
      conclusion_groups: {
        low: ['位置 380 缺失 1bp（非编码区），未决（测序噪声或混合峰无法排除，需人工核对峰图）', '  ↳ 破坏酶切位点: BsaHI'],
        mixed_detail: [], resolved: [],
      },
      variants: [
        { ...mockAnalysis.variants[0], confidence: 'high', p_real: 0.995, action: 'accept' as const },
        { ...mockAnalysis.variants[0], ref_pos: 380, type: 'deletion', alt_base: '-', confidence: 'low', p_real: 0.006, action: 'resequence' as const },
      ],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()

    const text = wrapper.text()
    // 差异明细：低置信行常显（T15 只折叠 exclude），且待处理优先级排最前
    expect(wrapper.findAll('.seq-table.clickable tbody tr').length).toBe(2)
    const rows = wrapper.findAll('.seq-table.clickable tbody tr')
    expect(rows[0].text()).toContain('380')
    expect(rows[0].text()).toContain('建议重测')
    // W15：p_real 展示为可信度三档（低）——数值不当概率使用
    expect(rows[0].text()).toContain('低')
    expect(rows[1].text()).toContain('采信')
    // 结论文本的低置信折叠保留在结论卡（W12：未决口径文案）
    expect(text).toContain('1 处未决差异已折叠')
    expect(text).not.toContain('破坏酶切位点: BsaHI')
    expect(text).toContain('新增酶切位点: EcoRI')
    expect(text).toContain('【DEMOAB CDS】')
    // 展开：结论文本的低置信子注释出现（差异明细行不受影响）
    await wrapper.find('.lowconf-toggle').trigger('click')
    expect(wrapper.text()).toContain('破坏酶切位点: BsaHI')
    expect(wrapper.findAll('.seq-table.clickable tbody tr').length).toBe(2)
  })

  it('folds per-read mixed double-peak ranges by default with a toggle', async () => {
    const analysis = {
      ...mockAnalysis,
      conclusion: [
        '共检出 7 处差异（覆盖 48.4%）：',
        '⚠ 2 条 read 均疑似混合样品（每条双峰位点 5–8 处，估计次要克隆占比约 30%）——样品为两种质粒的混合，主峰序列按多数碱基判读，建议重新挑单克隆划线培养后复测',
        '  ↳ r1.ab1：双峰 8 处，位于 read 81–140、201–260（read 坐标；首尾 20bp 不可信区未计入）',
        '  ↳ r2.ab1：双峰 5 处，位于 read 90、130（read 坐标；首尾 20bp 不可信区未计入）',
      ].join('\n'),
      // W13：折叠只消费结构化分组——mock 补 conclusion_groups（旧记录回退已删）
      conclusion_groups: {
        low: [],
        mixed_detail: [
          '  ↳ r1.ab1：双峰 8 处，位于 read 81–140、201–260（read 坐标；首尾 20bp 不可信区未计入）',
          '  ↳ r2.ab1：双峰 5 处，位于 read 90、130（read 坐标；首尾 20bp 不可信区未计入）',
        ],
        resolved: [],
      },
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()

    let text = wrapper.text()
    // 聚合主行常显，逐 read 范围子行默认折叠
    expect(text).toContain('均疑似混合样品')
    expect(text).toContain('2 条 read 的双峰位点范围已折叠')
    expect(text).not.toContain('位于 read 81–140')
    expect(text).not.toContain('r2.ab1：双峰 5 处')

    // 展开：逐 read 范围子行出现
    await wrapper.find('.lowconf-toggle').trigger('click')
    text = wrapper.text()
    expect(text).toContain('r1.ab1：双峰 8 处，位于 read 81–140、201–260')
    expect(text).toContain('r2.ab1：双峰 5 处，位于 read 90、130')
  })

  it('deduplicates duplicate reference annotations only when toggled', async () => {
    const analysis = {
      ...mockAnalysis,
      features: [
        // 邻接不相交且异链（厂商图谱常见的重复标注形态之一）
        { name: 'miscellaneous', type: 'misc_feature', start: 300, end: 360, strand: '+' },
        { name: 'miscellaneous', type: 'misc_feature', start: 365, end: 420, strand: '-' },
        // 重叠异链
        { name: '5 UTR', type: 'misc_feature', start: 700, end: 760, strand: '+' },
        { name: '5 UTR', type: 'misc_feature', start: 720, end: 780, strand: '-' },
        // 相距远的同名特征是不同元件，不合并
        { name: '3 UTR', type: 'misc_feature', start: 1200, end: 1260, strand: '+' },
        { name: '3 UTR', type: 'misc_feature', start: 2400, end: 2460, strand: '+' },
        { name: 'GFP', type: 'CDS', start: 1500, end: 1800, strand: '+' },
      ],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()

    // 默认按文件原样显示（含重复注释）：7 条全画
    expect(wrapper.findAll('.lmap-feat').length).toBe(7)

    // 开启去重：同名且位置重叠/相邻的合并为一条（异链也算），
    // 相距远的同名特征（两个 3 UTR）不受影响
    await wrapper.find('.map-dedup-toggle input').setValue(true)
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.lmap-feat').length).toBe(5)
    const doc = (wrapper.findComponent({ name: 'MatchMap' }).vm as any).doc
    const spans = doc.features.map((f: any) => `${f.name}:${f.start}-${f.end}`)
    expect(spans).toContain('miscellaneous:300-420')
    expect(spans).toContain('5 UTR:700-780')
    expect(spans.filter((t: string) => t.startsWith('3 UTR'))).toHaveLength(2)
    expect(wrapper.text()).toContain('已合并 2 条重复注释')
  })

  it('fused alignment-trace panel mounts with first read shown and trace loaded', async () => {
    vi.mocked(getReadTrace).mockResolvedValue(mockTrace)
    const analysis = {
      ...mockAnalysis,
      reads: [{ ...mockAnalysis.reads[0], alignment_view: makeAlignmentView() }],
      variants: [{
        ...mockAnalysis.variants[0],
        ref_pos: 106, // col 5 → 参考位置 101+5
        read: 'r1.ab1',
        read_pos: 6,
      }],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await flushPromises()
    await wrapper.vm.$nextTick()

    expect(wrapper.text()).toContain('比对峰图')
    expect(wrapper.find('.seqviz-wrap').exists()).toBe(true)
    expect(wrapper.find('canvas.seqviz-canvas').exists()).toBe(true)
    // 首条 read 默认勾选显示，且自动加载其峰图
    const box = wrapper.find('.seqviz-pick input').element as HTMLInputElement
    expect(box.checked).toBe(true)
    expect(getReadTrace).toHaveBeenCalledWith('seq_test1', 0)
  })

  it('clicking a variant row jumps the fused panel to that column', async () => {
    vi.mocked(getReadTrace).mockResolvedValue(mockTrace)
    vi.stubGlobal('requestAnimationFrame', () => 0)
    const analysis = {
      ...mockAnalysis,
      reads: [{ ...mockAnalysis.reads[0], alignment_view: makeAlignmentView() }],
      variants: [{
        ...mockAnalysis.variants[0],
        ref_pos: 106,
        read: 'r1.ab1',
        read_pos: 6,
      }],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await flushPromises()

    await wrapper.find('.seq-table.clickable tbody tr').trigger('click')
    await flushPromises()
    await wrapper.vm.$nextTick()

    expect(getReadTrace).toHaveBeenCalledWith('seq_test1', 0)
    // 证据摘要行：参考位置 + 各 read 碱基/Q + 差异注释
    const info = wrapper.find('.seqviz-info').text()
    expect(info).toContain('参考位置 106')
    expect(info).toContain('Q12')
    expect(info).toContain('A→G')
    vi.unstubAllGlobals()
  })

  it('highlights consensus positions that differ from reference', async () => {
    const analysis = {
      ...mockAnalysis,
      consensus: {
        ...mockAnalysis.consensus,
        diffs: [{ ref_pos: 3, ref_base: 'G', cons_base: 'A', cons_index: 2 }],
      },
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()

    expect(wrapper.findAll('.cons-diff').length).toBe(1)
    expect(wrapper.text()).toContain('黄色高亮 = 共识序列与参考不同的位点')
  })

  it('fused panel shows fallback hint, and a column click fills the evidence line', async () => {
    const analysis = {
      ...mockAnalysis,
      reads: [{ ...mockAnalysis.reads[0], alignment_view: makeAlignmentView() }],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await flushPromises()
    expect(wrapper.text()).toContain('点任意列查看各 read 在该位的碱基/质量/双峰证据')

    // col 5 → 参考位置 106（101+5）：x = 105.5 * 列宽 12；clientY 落在主区（顶部
    // 覆盖简图带是独立点击区域，见覆盖简图跳转用例）
    vi.stubGlobal('requestAnimationFrame', () => 0)
    await wrapper.find('.seqviz-wrap').trigger('click', { clientX: Math.round(105.5 * 12), clientY: 100 })
    const info = wrapper.find('.seqviz-info').text()
    expect(info).toContain('参考位置 106')
    expect(info).toContain('r1.ab1 G（Q12）')
    vi.unstubAllGlobals()
  })

  it('overview arrow click selects the read, auto-shows it and zooms to its range', async () => {
    vi.mocked(getReadTrace).mockResolvedValue(mockTrace)
    vi.stubGlobal('requestAnimationFrame', () => 0)
    const reads = [
      { ...mockAnalysis.reads[0], alignment_view: makeAlignmentView() },
      {
        index: 1, filename: 'r2.ab1', raw_length: 500, trimmed_length: 480,
        mean_q: 36, direction: '-', ref_start: 1000, ref_end: 1400,
        identity: 0.99, mixed_positions: [],
      } as SequencingAnalysis['reads'][number],
    ]
    const wrapper = mount(SequencingPanel, { props: { preset: { ...mockAnalysis, reads } } })
    await flushPromises()
    // 默认只显示首条 read
    expect((wrapper.vm as any).visibleReads).toEqual([0])
    expect((wrapper.vm as any).selectedReadIdx).toBe(0)

    // 简图域 = 引物覆盖区（r1 100-580 + r2 1000-1400，2% 边距 → 73–1426）：
    // x=833/1000 → 参考位置 ≈1200（r2 覆盖内，两条 read 不重叠同泳道）；
    // 点击箭头 = 选中该引物并跳到其起点（长 read 不再硬塞一屏）
    await wrapper.find('.seqviz-wrap').trigger('click', { clientX: 833, clientY: 15 })
    await flushPromises()
    await wrapper.vm.$nextTick()

    expect((wrapper.vm as any).visibleReads).toEqual([0, 1])
    expect((wrapper.vm as any).selectedReadIdx).toBe(1)
    expect(getReadTrace).toHaveBeenCalledWith('seq_test1', 1)
    expect(wrapper.find('.seqviz-info').text()).toContain('已选中 r2.ab1')
    vi.unstubAllGlobals()
  })

  it('clicking a read letter row switches the trace band to that read', async () => {
    vi.mocked(getReadTrace).mockResolvedValue(mockTrace)
    vi.stubGlobal('requestAnimationFrame', () => 0)
    const reads = [
      { ...mockAnalysis.reads[0], alignment_view: makeAlignmentView() },
      {
        index: 1, filename: 'r2.ab1', raw_length: 500, trimmed_length: 480,
        mean_q: 36, direction: '-', ref_start: 1000, ref_end: 1400,
        identity: 0.99, mixed_positions: [],
      } as SequencingAnalysis['reads'][number],
    ]
    const wrapper = mount(SequencingPanel, { props: { preset: { ...mockAnalysis, reads } } })
    await flushPromises()

    // 勾选第二条 → 峰图切到它
    await wrapper.find('.seqviz-pick:nth-child(2) input').setValue(true)
    await flushPromises()
    expect((wrapper.vm as any).selectedReadIdx).toBe(1)

    // 点第一条 read 的字母行（简图 ovH=42 + 尺 14 + 参考行 16 + 4 → 字母行 78-94）
    await wrapper.find('.seqviz-wrap').trigger('click', { clientX: 600, clientY: 86 })
    await flushPromises()
    expect((wrapper.vm as any).selectedReadIdx).toBe(0)
    vi.unstubAllGlobals()
  })

  it('each checked read gets its own trace strip and trace data fetched', async () => {
    vi.mocked(getReadTrace).mockResolvedValue(mockTrace)
    vi.stubGlobal('requestAnimationFrame', () => 0)
    const reads = [
      { ...mockAnalysis.reads[0], alignment_view: makeAlignmentView() },
      {
        index: 1, filename: 'r2.ab1', raw_length: 500, trimmed_length: 480,
        mean_q: 36, direction: '-', ref_start: 300, ref_end: 700,
        identity: 0.99, mixed_positions: [],
      } as SequencingAnalysis['reads'][number],
    ]
    const wrapper = mount(SequencingPanel, { props: { preset: { ...mockAnalysis, reads } } })
    await flushPromises()

    // 勾选第二条 → 两条 read 的峰图都被拉取（各自条带）
    await wrapper.find('.seqviz-pick:nth-child(2) input').setValue(true)
    await flushPromises()
    expect(getReadTrace).toHaveBeenCalledWith('seq_test1', 0)
    expect(getReadTrace).toHaveBeenCalledWith('seq_test1', 1)
    expect(getReadTrace).toHaveBeenCalledTimes(2)

    // 每条 read 一条峰图条带：勾选第二条后面板高度按一条条带增长
    const h1 = (wrapper.vm as any).seqWrapH as number
    await wrapper.find('.seqviz-pick:nth-child(2) input').setValue(false)
    await flushPromises()
    const h0 = (wrapper.vm as any).seqWrapH as number
    expect(h1 - h0).toBeGreaterThanOrEqual(62 + 16)

    // 字母行点回第一条 → 选中切换
    await wrapper.find('.seqviz-pick:nth-child(2) input').setValue(true)
    await flushPromises()
    // 两条 read 重叠 → 2 条泳道，ovH=64；行 0 字母行在 y 100-116
    await wrapper.find('.seqviz-wrap').trigger('click', { clientX: 600, clientY: 108 })
    await flushPromises()
    expect((wrapper.vm as any).selectedReadIdx).toBe(0)
    vi.unstubAllGlobals()
  })

  it('only reads covering the viewport get rows (SnapGene-style hiding)', async () => {
    vi.mocked(getReadTrace).mockResolvedValue(mockTrace)
    vi.stubGlobal('requestAnimationFrame', () => 0)
    const reads = [
      { ...mockAnalysis.reads[0], alignment_view: makeAlignmentView() },
      {
        index: 1, filename: 'r2.ab1', raw_length: 500, trimmed_length: 480,
        mean_q: 36, direction: '-', ref_start: 600, ref_end: 900,
        identity: 0.99, mixed_positions: [],
      } as SequencingAnalysis['reads'][number],
    ]
    const wrapper = mount(SequencingPanel, { props: { preset: { ...mockAnalysis, reads } } })
    await flushPromises()
    await wrapper.find('.seqviz-pick:nth-child(2) input').setValue(true)
    await flushPromises()

    // happy-dom clientWidth=0 → 视窗视为全参考，两条都在
    expect((wrapper.vm as any).rowLayouts().map((L: any) => L.ri)).toEqual([0, 1])
    // 视野只落在第二条 read（600-900）→ 第一条（100-580）整组隐藏
    expect((wrapper.vm as any).rowLayouts({ uLeft: 620, uRight: 700 }).map((L: any) => L.ri)).toEqual([1])
    // 行按参考起点排序：即使勾选顺序颠倒
    expect((wrapper.vm as any).rowLayouts({ uLeft: 100, uRight: 900 }).map((L: any) => L.ri)).toEqual([0, 1])
    vi.unstubAllGlobals()
  })

  it('clears all staged reads with one click', async () => {
    const wrapper = mount(SequencingPanel)
    ;(wrapper.vm as any).addFiles([makeFile('a.ab1'), makeFile('b.ab1'), makeFile('c.gb')])
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('测序文件 × 2')

    await wrapper.find('.clear-btn').trigger('click')
    await wrapper.vm.$nextTick()

    // reads 全部清空、参考保留、回到缺 ab1 提示且按钮禁用
    expect(wrapper.text()).toContain('还差 .ab1 测序文件')
    expect(wrapper.text()).toContain('c.gb')
    expect(wrapper.find('.analyze-btn').attributes('disabled')).toBeDefined()
    expect(wrapper.find('.clear-btn').exists()).toBe(false)
  })

  it('clamps minQ into 0-60 before sending analysis request', async () => {
    vi.mocked(analyzeSequencingFiles).mockResolvedValue(mockAnalysis)
    const wrapper = mount(SequencingPanel)
    ;(wrapper.vm as any).addFiles([makeFile('c.gb'), makeFile('a.ab1')])
    await wrapper.vm.$nextTick()

    const input = wrapper.find('.advanced input[type="number"]')
    await input.setValue('100')
    await input.trigger('change')   // 失焦钳制到 60
    ;(wrapper.vm as any).runAnalysis()
    await flushPromises()

    const [, , minQ] = vi.mocked(analyzeSequencingFiles).mock.calls[0]
    expect(minQ).toBe(60)
  })

  it('user reference file replaces the deep-link auto-filled one', async () => {
    const auto = makeFile('pET-21a.gb')
    const wrapper = mount(SequencingPanel, { props: { initialReference: auto } })
    await wrapper.vm.$nextTick()

    ;(wrapper.vm as any).addFiles([makeFile('my_ref.gb'), makeFile('a.ab1')])
    await wrapper.vm.$nextTick()

    // 用户文件里的参考直接顶掉深链带入的，不再要求手动清除
    expect(wrapper.text()).toContain('my_ref.gb')
    expect(wrapper.text()).toContain('已用文件里的参考替换深链带入的 pET-21a.gb')
    expect(wrapper.text()).not.toContain('已忽略多余的参考文件')
    expect(wrapper.text()).not.toContain('还差')
  })

  it('clears auto-filled reference when deep link disappears, keeps manual one', async () => {
    const wrapper = mount(SequencingPanel, { props: { initialReference: makeFile('pET-21a.gb') } })
    await wrapper.vm.$nextTick()
    await wrapper.setProps({ initialReference: null })
    await wrapper.vm.$nextTick()
    // 深链带入的参考随参数消失清空，回到空白状态
    expect(wrapper.text()).toContain('尚未选择文件')
    expect(wrapper.text()).not.toContain('pET-21a.gb')

    // 手动选择的参考不受影响
    const w2 = mount(SequencingPanel)
    ;(w2.vm as any).addFiles([makeFile('mine.gb')])
    await w2.vm.$nextTick()
    await w2.setProps({ initialReference: null })
    await w2.vm.$nextTick()
    expect(w2.text()).toContain('mine.gb')
    expect(w2.text()).not.toContain('还差参考序列文件')
  })

  it('renders SnapGene-style match map with feature arrows and diff dots', async () => {
    const analysis = {
      ...mockAnalysis,
      reads: [
        { ...mockAnalysis.reads[0], alignment_view: makeAlignmentView() },
        { ...mockAnalysis.reads[0], index: 1, filename: 'r2.ab1', direction: '-', ref_start: 300, ref_end: 400, alignment_view: makeAlignmentView() },
      ],
      variants: [{ ...mockAnalysis.variants[0], ref_pos: 106, read: 'r1.ab1', read_pos: 6 }],
      features: [
        { name: 'MX', type: 'CDS', start: 120, end: 1180, strand: '+' },
        { name: 'lacI', type: 'CDS', start: 2600, end: 3500, strand: '-' },
        { name: 'T7 promoter', type: 'promoter', start: 4923, end: 4938, strand: '+' },
      ],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()

    expect(wrapper.find('.map-box').exists()).toBe(true)
    // 默认「突出 read 覆盖」（分段比例尺）：覆盖区撑宽，两条 read 名都画得进箭头，主轴有断裂符
    expect(wrapper.findAll('.lmap-track-name').length).toBe(2)
    expect(wrapper.findAll('.lmap-break').length).toBeGreaterThan(0)
    // 以下断言针对等比例全长视图：关闭「突出 read 覆盖」
    const focusBox = wrapper.findAll('.map-dedup-toggle input').find(i => i.element.parentElement?.textContent?.includes('突出 read 覆盖'))!
    await focusBox.setValue(false)
    expect(wrapper.findAll('.lmap-break').length).toBe(0)
    // read 箭头一正一反；长 read 名字画进箭头内，短 read 画在箭头旁
    expect(wrapper.findAll('path.map-arrow-fwd').length).toBe(1)
    expect(wrapper.findAll('path.map-arrow-rev').length).toBe(1)
    expect(wrapper.findAll('.lmap-track-name').length).toBe(1)
    expect(wrapper.findAll('.lmap-track-label').filter(t => t.text().includes('r2.ab1')).length).toBe(1)
    // 每条 read 的对齐视图各有 1 处错配 → 各 1 个差异点
    expect(wrapper.findAll('.lmap-dot').length).toBe(2)
    // 轴上方的合并变异红块
    expect(wrapper.findAll('.map-var-tick').length).toBe(1)
    // 参考特征箭头：名字放得下的画在箭头内，放不下的引线外置
    expect(wrapper.findAll('.lmap-feat path').length).toBe(3)
    expect(wrapper.findAll('.lmap-feat-label').length).toBe(2)
    expect(wrapper.findAll('.lmap-feat-out').length).toBe(1)
    // 自适应刻度数字
    expect(wrapper.findAll('.lmap-tick-num').length).toBeGreaterThan(0)

    // 点击 read 箭头 → 融合视图显示该 read（复选框勾选 + 峰图请求）
    const rev = wrapper.find('path.map-arrow-rev')
    await rev.trigger('pointerdown', { button: 0, pointerId: 1 })
    await rev.trigger('pointerup', { button: 0, pointerId: 1 })
    await wrapper.vm.$nextTick()
    expect((wrapper.vm as any).visibleReads).toContain(1)
  })

  it('renders CDS-level sequencing verdicts with coverage badges', async () => {
    const analysis = {
      ...mockAnalysis,
      cds_reports: [
        {
          name: 'MX', start: 5007, end: 6929, strand: '+',
          covered_percent: 100, coverage_status: 'full' as const,
          ref_protein_length: 640, alt_protein_length: 640,
          protein_identical: true, premature_stop_aa: null,
          frameshift_count: 0, aa_changes: [],
          consequences: ['synonymous_variant'], synonymous_count: 2,
          verdict: 'CDS 完整覆盖，翻译产物与参考一致（640 aa）',
        },
        {
          name: 'KanR', start: 1200, end: 2066, strand: '-',
          covered_percent: 62.5, coverage_status: 'partial' as const,
          ref_protein_length: 288, alt_protein_length: 271,
          protein_identical: false, premature_stop_aa: 33,
          frameshift_count: 2, aa_changes: ['F11S', 'G12D', 'Y13T', 'A14L', 'F15S', 'T16P'],
          consequences: ['stop_gained', 'frameshift_variant'], synonymous_count: 0,
          verdict: '翻译产物与参考不一致；移码 2 处',
        },
      ],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()

    expect(wrapper.text()).toContain('编码区（CDS）测序结论')
    expect(wrapper.findAll('.cds-dot.pass').length).toBe(1)
    expect(wrapper.findAll('.cds-dot.fail').length).toBe(1)
    // SO 标准后果徽章（按影响分级着色）
    expect(wrapper.find('.cds-so.high').text()).toBe('无义突变')
    expect(wrapper.findAll('.cds-so.high').length).toBe(2)
    expect(wrapper.find('.cds-so.low').text()).toBe('同义')
    expect(wrapper.find('.cds-cov.full').text()).toBe('完整覆盖')
    expect(wrapper.find('.cds-cov.partial').text()).toBe('覆盖 62.5%')
    const detail = wrapper.find('.cds-detail').text()
    expect(detail).toContain('提前终止于第 33 aa')
    expect(detail).toContain('移码 2 处')
    expect(detail).toContain('蛋白长度 288 → 271 aa')
    expect(detail).toContain('F11S、G12D、Y13T、A14L、F15S…')

    // 没有 CDS 报告时整卡隐藏（如 FASTA 参考）
    const w2 = mount(SequencingPanel, { props: { preset: mockAnalysis } })
    await w2.vm.$nextTick()
    expect(w2.text()).not.toContain('编码区（CDS）测序结论')
  })

  it('shows read quality grades, variant confidence and coverage gaps', async () => {
    const analysis = {
      ...mockAnalysis,
      reads: [{ ...mockAnalysis.reads[0], grade: 'A', q20_ratio: 0.98 }],
      variants: [{ ...mockAnalysis.variants[0], confidence: 'low' }],
      coverage_gaps: [{ start: 600, end: 4900, length: 4301 }, { start: 4950, end: 5000, length: 51 }],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()

    // read 表质量评级（含 Q20 tooltip）
    expect(wrapper.find('.grade-chip').text()).toBe('A')
    expect(wrapper.find('.grade-chip').attributes('title')).toContain('98%')
    // 变异表置信度分级（T15：低置信行常显不折叠，直接断言）
    // happy-dom 的 querySelector 对复合类选择器（.a.b）不可靠，用单类选择器断言
    expect(wrapper.find('.conf-low').text()).toBe('低')
    // 覆盖缺口提示（按长度排序，取最长 3 段）
    const gaps = wrapper.find('.coverage-gaps').text()
    expect(gaps).toContain('覆盖缺口 2 段')
    expect(gaps).toContain('600-4900（4301bp）')
  })

  it('环状参考跨原点的覆盖缺口按两段写位置', async () => {
    const analysis = {
      ...mockAnalysis,
      circular: true,
      coverage_gaps: [{
        start: 4951, end: 60, length: 110,
        wraps_origin: true, ref_segments: [[4951, 5000], [1, 60]] as [number, number][]
      }],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()
    const gaps = wrapper.find('.coverage-gaps').text()
    expect(gaps).toContain('覆盖缺口 1 段')
    expect(gaps).toContain('4951-5000、1-60（110bp）')
  })

  it('多段 CDS（跨原点 join）坐标逐段列出', async () => {
    const analysis = {
      ...mockAnalysis,
      circular: true,
      cds_reports: [{
        name: 'ampR', start: 2701, end: 300, strand: '+',
        segments: [[2701, 3000], [1, 300]] as [number, number][],
        covered_percent: 100, coverage_status: 'full' as const,
        ref_protein_length: 199, alt_protein_length: 199,
        protein_identical: true, premature_stop_aa: null,
        frameshift_count: 0, aa_changes: [], consequences: [],
        verdict: 'CDS 已完整覆盖。ampR 蛋白与设计一致（199 aa）',
      }],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.cds-coord').text()).toContain('2701-3000、1-300（正向）')
  })

  it('shows peak evidence in confidence tooltip and pending CDS chip', async () => {
    const analysis = {
      ...mockAnalysis,
      variants: [{
        ...mockAnalysis.variants[0],
        confidence: 'high',
        peak_evidence: { mutant_pct: 99.6, snr: 250 },
      }],
      cds_reports: [{
        ...mockAnalysis.cds_reports?.[0],
        name: 'MX', start: 5075, end: 6877, strand: '+',
        coverage_status: 'full' as const, covered_percent: 100,
        ref_protein_length: 600, alt_protein_length: 600, protein_identical: true,
        premature_stop_aa: null, frameshift_count: 0, aa_changes: [],
        consequences: [], synonymous_count: 1,
        pending_low_confidence: 5,
        verdict: 'CDS 完整覆盖，翻译产物与参考一致；另有 5 处低置信变异未计入判定（经核对其不改变翻译产物判定），建议人工核对峰图',
      }],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()

    // 置信度 tooltip 附峰级证据
    expect(wrapper.find('.conf-high').attributes('title')).toContain('突变峰占比 99.6%')
    expect(wrapper.find('.conf-high').attributes('title')).toContain('信噪比 250')
    // CDS 卡：绿色（一致）+ 待复核徽章
    expect(wrapper.findAll('.cds-dot.pass').length).toBe(1)
    const pending = wrapper.findAll('.cds-so.mid').find((w) => w.text().includes('待复核'))
    expect(pending).toBeTruthy()
    expect(pending!.text()).toContain('5 处')
    expect(wrapper.find('.cds-verdict').text()).toContain('未计入判定')
  })

  it('shows insertion peak ratio in confidence tooltip', async () => {
    const analysis = {
      ...mockAnalysis,
      variants: [{
        ...mockAnalysis.variants[0],
        type: 'insertion', alt_base: 'C', confidence: 'medium',
        peak_evidence: { insertion_peak_ratio: 0.69 },
      }],
    }
    const wrapper = mount(SequencingPanel, { props: { preset: analysis } })
    await wrapper.vm.$nextTick()
    const chip = wrapper.find('.conf-medium')
    expect(chip.text()).toBe('中')
    expect(chip.attributes('title')).toContain('插入峰强度为邻峰的 69%')
    expect(chip.attributes('title')).toContain('真实存在')
  })

  // ==================== 目的基因模式（CDS 对比） ====================

  const mockParse = {
    reference_length: 7039,
    circular: true,
    candidates: [
      { name: 'KanR', start: 559, end: 1374, strand: '+', length: 816 },
      { name: 'MX', start: 5075, end: 6877, strand: '+', length: 1803 },
      { name: '6xHis', start: 6884, end: 6901, strand: '+', length: 18 }
    ],
    auto_match: { name: 'MX', note: '参考文件名匹配（文件名与CDS精确匹配）' },
    note: '',
    // W13：范围预设条数据源（W10 scope_presets/default_preset）
    scope_presets: [
      { value: '全质粒', label: '全质粒', reason: '整条参考都在需测范围' },
      { value: 'KanR', label: 'KanR（559-1374）', reason: '以「KanR」及其接合区为需测范围' },
      { value: 'MX', label: 'MX（5075-6877）', reason: '以「MX」及其接合区为需测范围' },
      { value: '6xHis', label: '6xHis（6884-6901）', reason: '以「6xHis」及其接合区为需测范围' },
    ],
    default_preset: { value: 'MX', reason: '文件名命中目标 CDS' },
  }

  it('范围预设条：参考就绪即解析预设并预选默认项（W13，目的基因模式并入预设）', async () => {
    vi.mocked(parseSequencingReference).mockResolvedValue(mockParse)
    const wrapper = mount(SequencingPanel)
    expect(wrapper.text()).toContain('验证范围')
    expect(wrapper.find('.cds-pick').exists()).toBe(false)
    ;(wrapper.vm as any).addFiles([makeFile('MX.dna'), makeFile('r1.ab1')])
    await flushPromises()
    // 参考+read 就绪即解析（不再挂模式开关）
    expect(parseSequencingReference).toHaveBeenCalledTimes(1)
    // 默认项 = default_preset（文件名命中 MX）自动预选
    expect((wrapper.vm as any).scopePreset).toBe('MX')
    const active = wrapper.find('.scope-btn.active')
    expect(active.text()).toContain('MX')
    expect(wrapper.find('.analyze-btn').attributes('disabled')).toBeUndefined()
  })

  it('选 CDS 预设：提交带 cds_mode 参数；预设按钮带默认项 reason', async () => {
    vi.mocked(parseSequencingReference).mockResolvedValue(mockParse)
    const wrapper = mount(SequencingPanel)
    ;(wrapper.vm as any).addFiles([makeFile('MX.dna'), makeFile('r1.ab1')])
    await flushPromises()

    expect(parseSequencingReference).toHaveBeenCalledTimes(1)
    const [refFile, readNames] = vi.mocked(parseSequencingReference).mock.calls[0]
    expect(refFile.name).toBe('MX.dna')
    expect(readNames).toEqual(['r1.ab1'])

    // 预设按钮列出全部候选（label 带区间），默认项 reason 提示在条下
    expect(wrapper.text()).toContain('KanR')
    expect(wrapper.text()).toContain('默认 MX')
    expect(wrapper.text()).toContain('文件名命中目标 CDS')

    vi.mocked(analyzeSequencingFiles).mockResolvedValue(mockAnalysis)
    ;(wrapper.vm as any).runAnalysis()
    await flushPromises()
    // 默认预设 MX（CDS）→ cds_mode=true + cds_name=MX（§8 决策 4 并入预设）
    const cdsOpts = vi.mocked(analyzeSequencingFiles).mock.calls.at(-1)![5]
    expect(cdsOpts).toEqual({ mode: true, name: 'MX' })
    const scopeArg = vi.mocked(analyzeSequencingFiles).mock.calls.at(-1)![6]
    expect(scopeArg).toBe('')
  })

  it('手动切预设后新增 read 不重解析、不顶掉选择', async () => {
    vi.mocked(parseSequencingReference).mockResolvedValue(mockParse)
    const wrapper = mount(SequencingPanel)
    ;(wrapper.vm as any).addFiles([makeFile('MX.dna'), makeFile('r1.ab1')])
    await flushPromises()
    // 点 KanR 预设按钮（手动选择）
    const kanr = wrapper.findAll('.scope-btn').find((b) => b.text().includes('KanR'))
    await kanr!.trigger('click')
    await flushPromises()

    ;(wrapper.vm as any).addFiles([makeFile('r2.ab1')])
    await flushPromises()
    expect(parseSequencingReference).toHaveBeenCalledTimes(1)
    expect((wrapper.vm as any).scopePreset).toBe('KanR')
    expect((wrapper.vm as any).cdsMode).toBe(true)
  })

  it('参考无 CDS 候选：显示提示，全质粒验证仍可分析（W13 松绑）', async () => {
    vi.mocked(parseSequencingReference).mockResolvedValue({
      ...mockParse,
      candidates: [],
      auto_match: null,
      note: '参考内没有可作目标的 CDS/gene 特征',
      scope_presets: [{ value: '全质粒', label: '全质粒', reason: '整条参考都在需测范围' }],
      default_preset: { value: '全质粒', reason: '文件名未命中目标 CDS，默认按全质粒验证' },
    })
    const wrapper = mount(SequencingPanel)
    ;(wrapper.vm as any).addFiles([makeFile('MX.dna'), makeFile('r1.ab1')])
    await flushPromises()
    // 提示落在默认项 reason 上（后端 note 仅在完全没有预设时才作 scopeError）
    expect(wrapper.text()).toContain('文件名未命中目标 CDS')
    // 无候选不再锁死分析入口：范围条默认全质粒（旧 cds_mode 语义为禁用）
    expect((wrapper.vm as any).scopePreset).toBe('全质粒')
    expect(wrapper.find('.analyze-btn').attributes('disabled')).toBeUndefined()
  })

  it('目的基因模式报告：read↔CDS 覆盖关系列与汇总行（匹配引物）', async () => {
    const cdsAnalysis: SequencingAnalysis = {
      ...mockAnalysis,
      reference_length: 2103,
      features: [
        { name: '5′侧翼', type: 'misc_feature', start: 1, end: 150, strand: '+' },
        { name: 'MX', type: 'CDS', start: 151, end: 1953, strand: '+',
          description: '目的基因模式：分析目标为「MX」（参考内 5075-6877，参考文件名匹配）。两端各保留 150bp 参考侧翼作比对上下文，本特征区间即目标 CDS' },
        { name: '3′侧翼', type: 'misc_feature', start: 1954, end: 2103, strand: '+' }
      ],
      reads: [
        { ...mockAnalysis.reads[0], index: 0, filename: 'r1-seqF1.ab1',
          ref_start: 100, ref_end: 900 },
        { ...mockAnalysis.reads[0], index: 1, filename: 'r2-other.ab1',
          ref_start: 1, ref_end: 150 }
      ],
      variants: []
    }
    const wrapper = mount(SequencingPanel, { props: { preset: cdsAnalysis } })
    await wrapper.vm.$nextTick()

    // 汇总行：覆盖条数统计
    expect(wrapper.text()).toContain('1/2 条 read 覆盖目的 CDS「MX」')
    // ReadTable 新列：覆盖 read 显示百分比徽章，未覆盖 read 明确标注
    const chips = wrapper.findAll('.cds-chip')
    expect(chips.length).toBe(2)
    expect(chips[0].text()).toContain('覆盖')
    expect(chips[0].text()).not.toBe('未覆盖')
    expect(chips[1].text()).toBe('未覆盖')
  })

  it('非目的基因模式的普通分析：不显示覆盖列与汇总行', async () => {
    const wrapper = mount(SequencingPanel, { props: { preset: mockAnalysis } })
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.cds-coverage-line').exists()).toBe(false)
    expect(wrapper.find('.cds-chip').exists()).toBe(false)
  })
})
