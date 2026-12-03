import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import VariantTable from '@/components/sequencing/VariantTable.vue'
import type { SequencingVariant } from '@/api'

// T22（goal A 5.4）：unresolved_sites 与 MixedVariant 进差异明细列表可跳转
//（rowKind='site'/'mixed' 行）；点击行上报整行给父组件（跳峰图+证据包同位出图）

const variant: SequencingVariant = {
  ref_pos: 500, type: 'substitution', ref_base: 'C', alt_base: 'A',
  length: 1, confidence: 'high', status: 'confirmed', action: 'accept',
  p_real: 0.997,
}

const base = {
  variants: [variant],
  unresolvedSites: [
    { ref_pos: 300, kind: 'n_call', reads: ['r1.ab1'], detail: 'read 调用 N（未解析）' },
  ],
  mixedVariants: [
    { ref_pos: 700, ref_base: 'A', called_base: 'G', secondary_base: 'T', af: 0.35, reads: ['r2.ab1'] },
  ],
}

describe('VariantTable T22 rows', () => {
  it('未决位点与混合位点出现在列表中，类型/变化列可辨', () => {
    const w = mount(VariantTable, { props: base })
    const rows = w.findAll('tbody tr')
    expect(rows).toHaveLength(3)
    const text = rows.map((r) => r.text()).join('\n')
    expect(text).toContain('N/模糊调用')
    expect(text).toContain('混合位点')
    expect(text).toContain('G / T（AF 0.35）')
  })

  it('点击未决/混合行上报整行（ref_pos + rowKind），点击变体行照旧', async () => {
    const w = mount(VariantTable, { props: base })
    const rows = w.findAll('tbody tr')
    await rows[0].trigger('click')   // 未决位点 300
    expect(w.emitted('jump')![0][0]).toMatchObject({ rowKind: 'site', ref_pos: 300 })
    await rows[1].trigger('click')   // 混合位点 700
    expect(w.emitted('jump')![1][0]).toMatchObject({ rowKind: 'mixed', ref_pos: 700 })
    await rows[2].trigger('click')   // 变体 500
    expect(w.emitted('jump')![2][0]).toMatchObject({ rowKind: 'variant', ref_pos: 500 })
  })

  it('旧记录无未决/混合数据时只显示变体行（向后兼容）', () => {
    const w = mount(VariantTable, { props: { variants: [variant] } })
    expect(w.findAll('tbody tr')).toHaveLength(1)
  })

  it('传入上下文后自动合并同位双峰，并回填精确 Q、read 位置/可信区、元件与最近 CDS 距离', async () => {
    const w = mount(VariantTable, {
      props: {
        variants: [],
        unresolvedSites: [
          { ref_pos: 100, kind: 'mixed_uncorroborated', reads: ['r_fwd.ab1'], detail: '双峰位点无其他引物覆盖，无法互检', af: 0.42 },
        ],
        mixedVariants: [
          { ref_pos: 100, ref_base: 'T', called_base: 'T', secondary_base: 'A', af: 0.42, reads: ['r_fwd.ab1'] },
          { ref_pos: 115, ref_base: 'G', called_base: 'G', secondary_base: 'C', af: 0.14, reads: ['r_fwd.ab1'] },
        ],
        reads: [
          {
            index: 0, filename: 'r_fwd.ab1', raw_length: 800, trimmed_length: 700,
            mean_q: 48, direction: '+', ref_start: 90, ref_end: 200, identity: 0.99,
            mixed_positions: [100, 115],
            reliable_zone: { start: 30, end: 600, raw_start: 40, raw_end: 610 },
            alignment_view: {
              ref_start: 90,
              ref_aligned: 'A'.repeat(10) + 'T' + 'A'.repeat(14) + 'G' + 'A'.repeat(20),
              read_aligned: 'A'.repeat(10) + 'T' + 'A'.repeat(14) + 'G' + 'A'.repeat(20),
              q_aligned: Array.from({ length: 46 }, (_, i) => (i === 10 ? 52 : i === 25 ? 26 : 45)),
            },
          },
        ],
        features: [
          { name: 'RBS_SYN', type: 'RBS', start: 95, end: 105, strand: '+' },
          { name: 'GENE_X', type: 'CDS', start: 110, end: 400, strand: '+' },
        ],
        scope: { ranges: [[110, 400]], junctions: [[80, 109]], source: 'cds_target', declared: true, elements: ['GENE_X'] },
        blocking: [
          { kind: 'unresolved_site', ref_start: 100, ref_end: 100, detail: '双峰位点无其他引物覆盖', action: '核对峰图或换引物补测' },
        ],
      },
    })

    // pos 100 同位双峰默认合并去重：仅 2 行（pos 100 未互检双峰 + pos 115 混合位点）
    const rows = w.findAll('tbody tr')
    expect(rows).toHaveLength(2)

    const r0 = rows[0].text()
    expect(r0).toContain('100')
    expect(r0).toContain('接合区')
    expect(r0).toContain('未互检双峰')
    expect(r0).toContain('T / A（AF 0.42）')
    expect(r0).toContain('RBS_SYN')
    expect(r0).toContain('6/11 bp')
    expect(r0).toContain('r_fwd.ab1')
    expect(r0).toContain('@11bp')
    expect(r0).toContain('首端区外')
    expect(r0).toContain('Q52')
    expect(r0).toContain('阻断项')

    const r1 = rows[1].text()
    expect(r1).toContain('115')
    expect(r1).toContain('范围内')
    expect(r1).toContain('GENE_X')
    expect(r1).toContain('c.6 · aa 2')
    expect(r1).toContain('Q26')
    expect(r1).toContain('低比例次峰')

    // 点击「已合并 1 条同位记录」可切回展开原始 3 行
    const dedupeBtn = w.findAll('.vt-toggle').find((b) => b.text().includes('同位记录'))!
    await dedupeBtn.trigger('click')
    expect(w.findAll('tbody tr')).toHaveLength(3)
  })

  it('按重要度排序（范围内变异置顶、范围外低峰垫底）并合并两条 read 同位报出的记录', async () => {
    const avFwd = {
      ref_start: 100,
      ref_aligned: 'A'.repeat(10) + 'C' + 'A'.repeat(20),
      read_aligned: 'A'.repeat(10) + 'A' + 'A'.repeat(20),
      q_aligned: Array.from({ length: 31 }, () => 50),
    }
    const avRev = {
      ref_start: 100,
      ref_aligned: 'A'.repeat(10) + 'C' + 'A'.repeat(20),
      read_aligned: 'A'.repeat(10) + 'A' + 'A'.repeat(20),
      q_aligned: Array.from({ length: 31 }, () => 44),
    }
    const w = mount(VariantTable, {
      props: {
        variants: [
          {
            ref_pos: 110, type: 'substitution', ref_base: 'C', alt_base: 'A', length: 1,
            confidence: 'medium', status: 'unresolved', action: 'review_trace',
            read: 'r_fwd.ab1', aa_change: 'GENE_X:P1T',
          },
          {
            ref_pos: 110, type: 'substitution', ref_base: 'C', alt_base: 'A', length: 1,
            confidence: 'medium', status: 'unresolved', action: 'review_trace',
            read: 'r_rev.ab1',
          },
        ],
        unresolvedSites: [
          { ref_pos: 60, kind: 'mixed_uncorroborated', reads: ['r_fwd.ab1'], detail: '范围外双峰', af: 0.45 },
        ],
        mixedVariants: [
          { ref_pos: 110, ref_base: 'C', called_base: 'A', secondary_base: 'C', af: 0.48, reads: ['r_fwd.ab1', 'r_rev.ab1'] },
          { ref_pos: 60, ref_base: 'T', called_base: 'T', secondary_base: 'A', af: 0.45, reads: ['r_fwd.ab1'] },
          { ref_pos: 120, ref_base: 'G', called_base: 'G', secondary_base: 'T', af: 0.14, reads: ['r_fwd.ab1'] },
        ],
        reads: [
          {
            index: 0, filename: 'r_fwd.ab1', raw_length: 400, trimmed_length: 300,
            mean_q: 50, direction: '+', ref_start: 100, ref_end: 130, identity: 0.99,
            mixed_positions: [110, 120], alignment_view: avFwd,
          },
          {
            index: 1, filename: 'r_rev.ab1', raw_length: 400, trimmed_length: 300,
            mean_q: 44, direction: '-', ref_start: 100, ref_end: 130, identity: 0.99,
            mixed_positions: [110], alignment_view: avRev,
          },
        ],
        features: [
          { name: 'GENE_X', type: 'CDS', start: 105, end: 200, strand: '+' },
        ],
        scope: { ranges: [[105, 200]], junctions: [], source: 'cds_target', declared: true, elements: ['GENE_X'] },
      },
    })

    // 原始 6 条记录合并为 3 个唯一坐标（110, 120, 60），按重要度排序：
    // 第 1 行：pos 110（范围内变异 + 双链双峰合并）
    // 第 2 行：pos 120（范围内混合位点）
    // 第 3 行：pos 60（范围外未决位点）
    const rows = w.findAll('tbody tr')
    expect(rows).toHaveLength(3)
    expect(rows[0].text()).toContain('110')
    expect(rows[0].text()).toContain('2 条同报')
    expect(rows[0].text()).toContain('C → A')
    expect(rows[0].text()).toContain('双峰 A / C（AF 0.48）')
    expect(rows[0].text()).toContain('r_fwd.ab1')
    expect(rows[0].text()).toContain('@11bp')
    expect(rows[0].text()).toContain('r_rev.ab1')
    expect(rows[0].text()).toContain('@290bp')
    expect(rows[0].text()).toContain('Q50 / Q44')
    expect(rows[0].text()).toContain('P1T')
    expect(rows[1].text()).toContain('120')
    expect(rows[2].text()).toContain('60')
  })
})
