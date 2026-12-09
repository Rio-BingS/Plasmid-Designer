<script setup lang="ts">
/**
 * 突变表（差异与位点证据明细）
 *
 * 统一呈现常规变异、未决位点与混合位点的全量科研证据：
 * 1. 按重要度严格排序（范围内/接合区变异与阻断项 > 范围内待核对/高AF双峰 >
 *    范围内低AF提示 > 范围外重要项 > 范围外低风险提示，同档按 AF 降序）。
 * 2. 同位点跨 read / 跨来源合并（同一 ref_pos 由多条 read 报出，或同时出现在
 *    variants / unresolved_sites / mixed_variants 时默认合并为一行，避免重复割裂）。
 * 3. 三合一坐标列：质粒坐标 + 范围归属 + 所在元件及元件内坐标 + 引物 read 内 @bp 位置。
 *
 * T15 / T22 契约兼容：保留互检排除聚合行、待处理优先级、证据包入口与无上下文时的历史行为。
 */
import { computed, ref } from 'vue'
import type {
  ReviewDecision,
  ScopeInfo,
  SequencingAnalysis,
  SequencingVariant,
  VerdictItem,
} from '@/api'
import { buildSeqCols, readSegments, shortName } from '@/utils/seqPanelModel'

export interface SequencingUnresolvedSite {
  ref_pos?: number
  kind?: string
  detail?: string
  reads?: string[]
  af?: number
}

/** 表行：常规变体 / 未决位点 / 混合位点（支持同位点多 read 与跨来源合并） */
export interface VariantTableRow {
  rowKind: 'variant' | 'site' | 'mixed'
  ref_pos: number
  variant?: SequencingVariant
  /** 同位点合并的其他变体（如两条 read 同位报出） */
  extraVariants?: SequencingVariant[]
  /** 同位点合并的未决位点说明/类型 */
  kind?: string
  extraKinds?: string[]
  detail?: string
  refBase?: string
  called?: string
  secondary?: string
  af?: number
  /** 报出该问题的全部去重 read 文件名 */
  reads?: string[]
  readPosMap?: Record<string, number>
  p_real?: number
  /** 被并入本行的同位点记录数（>0 表示已合并） */
  mergedCount?: number
  /** 是否同时带有同位混合双峰信息 */
  mergedMixed?: boolean
}

/** 单点双峰次等位（goal T7 MixedVariant；参考链口径） */
export interface SequencingMixedVariant {
  ref_pos: number
  ref_base?: string
  called_base?: string
  secondary_base?: string
  af?: number
  reads?: string[]
  read_pos?: Record<string, number>
}

interface SiteReadEvidence {
  filename: string
  short: string
  direction: '+' | '-'
  calledBase: string | null
  refBase: string | null
  q: number | null
  readPos: number | null
  zone: 'in' | 'front' | 'tail' | 'none' | 'unknown'
  grade?: string
  reported: boolean
}

type ReadItem = SequencingAnalysis['reads'][number]
type FeatureItem = SequencingAnalysis['features'][number]

const props = defineProps<{
  variants: SequencingVariant[]
  unresolvedSites?: SequencingUnresolvedSite[]
  mixedVariants?: SequencingMixedVariant[]
  /** 可选上下文：传入后自动补全位点 Q、read @bp/可信区、真实元件、CDS/元件内坐标、范围与人工复核态 */
  reads?: ReadItem[]
  features?: FeatureItem[]
  referenceLength?: number
  scope?: ScopeInfo | null
  blocking?: VerdictItem[]
  reviewDecisions?: ReviewDecision[]
}>()

const emit = defineEmits<{
  (e: 'jump', v: SequencingVariant | VariantTableRow): void
  (e: 'open-evidence', refPos: number): void
}>()

// ==================== 筛选与同位合并状态 ====================
type FilterKind = 'all' | 'variant' | 'site' | 'mixed'
const activeFilter = ref<FilterKind>('all')
const scopeOnly = ref(false)
const dedupeSamePos = ref(true)

/** 互检排除的差异（不进表体，聚合为 read 级注记；T15 起唯一被折叠的档） */
const resolvedVariants = computed(() =>
  props.variants.filter((v) => v.cross_read_resolved || v.status === 'rejected'))

const ACTION_RANK: Record<string, number> = { resequence: 0, review_trace: 1, accept: 2 }
function pendingKey(v: SequencingVariant): number[] {
  const rank = v.action ? ACTION_RANK[v.action] ?? 1
    : v.confidence === 'low' ? 0.5 : v.confidence === 'medium' ? 1 : 2
  return [rank, v.p_real ?? 0, v.ref_pos]
}
const shownVariants = computed(() =>
  props.variants.filter((v) => !resolvedVariants.value.includes(v))
    .sort((a, b) => {
      const ka = pendingKey(a)
      const kb = pendingKey(b)
      return (ka[0] - kb[0]) || (ka[1] - kb[1]) || (ka[2] - kb[2])
    }))

const SITE_KIND_LABELS: Record<string, string> = {
  mixed_uncorroborated: '未互检双峰',
  corroboration_conflict: '双链分歧',
  out_of_zone_diff: '区外差异',
  n_call: 'N/模糊调用',
  iupac: '模糊调用',
  poly_undetermined: 'poly 不可判定',
  dropout: '信号骤降',
  overlap_discordance: '重叠区分歧',
  orf_annotation_suspect: 'ORF 标注疑点',
}

function collectVariantReads(v: SequencingVariant): string[] {
  const out: string[] = []
  if (v.read) out.push(v.read)
  for (const ev of v.evidence_by_read ?? []) {
    if (ev.read && !out.includes(ev.read)) out.push(ev.read)
  }
  return out
}

function unionStrings(lists: (string[] | undefined)[]): string[] {
  const out: string[] = []
  for (const list of lists) {
    for (const item of list ?? []) {
      if (item && !out.includes(item)) out.push(item)
    }
  }
  return out
}

function mergeDetails(items: (string | undefined)[]): string | undefined {
  const uniq: string[] = []
  for (const d of items) {
    const s = (d || '').trim()
    if (s && !uniq.includes(s)) uniq.push(s)
  }
  return uniq.length ? uniq.join('；') : undefined
}

/** 原始未合并行（用于统计合并数与展开原始行） */
const rawRows = computed<VariantTableRow[]>(() => {
  const siteRows: VariantTableRow[] = (props.unresolvedSites ?? [])
    .filter((s) => s.ref_pos)
    .map((s) => ({
      rowKind: 'site' as const,
      ref_pos: s.ref_pos!,
      kind: s.kind || 'unresolved_site',
      detail: s.detail,
      af: s.af,
      reads: s.reads ? [...s.reads] : [],
    }))
  const mixedRows: VariantTableRow[] = (props.mixedVariants ?? []).map((m) => ({
    rowKind: 'mixed' as const,
    ref_pos: m.ref_pos,
    refBase: m.ref_base,
    called: m.called_base,
    secondary: m.secondary_base,
    af: m.af,
    reads: m.reads ? [...m.reads] : [],
    readPosMap: m.read_pos ? { ...m.read_pos } : undefined,
  }))
  const varRows: VariantTableRow[] = shownVariants.value.map((v) => ({
    rowKind: 'variant' as const,
    ref_pos: v.ref_pos,
    variant: v,
    refBase: v.ref_base,
    reads: collectVariantReads(v),
    p_real: v.p_real,
  }))
  return [...siteRows, ...mixedRows, ...varRows]
})

/** 按参考坐标 ref_pos 全量聚合：多条 read 或跨来源（变异/未决/混合）同位问题合为一行 */
const mergedRows = computed<VariantTableRow[]>(() => {
  const byPos = new Map<number, {
    variants: SequencingVariant[]
    sites: SequencingUnresolvedSite[]
    mixed: SequencingMixedVariant[]
  }>()
  const ensure = (pos: number) => {
    let g = byPos.get(pos)
    if (!g) { g = { variants: [], sites: [], mixed: [] }; byPos.set(pos, g) }
    return g
  }
  for (const v of shownVariants.value) ensure(v.ref_pos).variants.push(v)
  for (const s of props.unresolvedSites ?? []) {
    if (s.ref_pos) ensure(s.ref_pos).sites.push(s)
  }
  for (const m of props.mixedVariants ?? []) {
    if (m.ref_pos) ensure(m.ref_pos).mixed.push(m)
  }

  const out: VariantTableRow[] = []
  for (const [pos, g] of byPos.entries()) {
    const totalEntries = g.variants.length + g.sites.length + g.mixed.length
    const mergedCount = Math.max(0, totalEntries - 1)

    // 同位混合信息（取 AF 最大者为主，合并全部 reads 与 read_pos）
    const bestMixed = [...g.mixed].sort((a, b) => (b.af ?? 0) - (a.af ?? 0))[0]
    const mixedReadPos: Record<string, number> = {}
    for (const m of g.mixed) {
      if (m.read_pos) Object.assign(mixedReadPos, m.read_pos)
    }
    const maxAf = Math.max(
      -1,
      ...g.mixed.map((m) => m.af ?? -1),
      ...g.sites.map((s) => s.af ?? -1),
    )
    const afVal = maxAf >= 0 ? maxAf : undefined

    const allReads = unionStrings([
      ...g.variants.map(collectVariantReads),
      ...g.sites.map((s) => s.reads),
      ...g.mixed.map((m) => m.reads),
    ])
    const siteKinds = unionStrings([g.sites.map((s) => s.kind || 'unresolved_site')])
    const siteDetail = mergeDetails(g.sites.map((s) => s.detail))

    if (g.variants.length) {
      const sortedV = [...g.variants].sort((a, b) => {
        const ka = pendingKey(a), kb = pendingKey(b)
        return (ka[0] - kb[0]) || (ka[1] - kb[1])
      })
      const primary = sortedV[0]
      out.push({
        rowKind: 'variant',
        ref_pos: pos,
        variant: primary,
        extraVariants: sortedV.slice(1),
        kind: siteKinds[0],
        extraKinds: siteKinds.slice(1),
        detail: siteDetail,
        refBase: primary.ref_base || bestMixed?.ref_base,
        called: bestMixed?.called_base,
        secondary: bestMixed?.secondary_base,
        af: afVal,
        reads: allReads,
        readPosMap: Object.keys(mixedReadPos).length ? mixedReadPos : undefined,
        p_real: primary.p_real,
        mergedCount,
        mergedMixed: !!bestMixed,
      })
    } else if (g.sites.length) {
      out.push({
        rowKind: 'site',
        ref_pos: pos,
        kind: siteKinds[0] || 'unresolved_site',
        extraKinds: siteKinds.slice(1),
        detail: siteDetail,
        refBase: bestMixed?.ref_base,
        called: bestMixed?.called_base,
        secondary: bestMixed?.secondary_base,
        af: afVal,
        reads: allReads,
        readPosMap: Object.keys(mixedReadPos).length ? mixedReadPos : undefined,
        mergedCount,
        mergedMixed: !!bestMixed,
      })
    } else if (bestMixed) {
      out.push({
        rowKind: 'mixed',
        ref_pos: pos,
        refBase: bestMixed.ref_base,
        called: bestMixed.called_base,
        secondary: bestMixed.secondary_base,
        af: afVal,
        reads: allReads,
        readPosMap: Object.keys(mixedReadPos).length ? mixedReadPos : undefined,
        mergedCount,
      })
    }
  }
  return out
})

const mergedHiddenCount = computed(() => Math.max(0, rawRows.value.length - mergedRows.value.length))

const baseRows = computed<VariantTableRow[]>(() =>
  dedupeSamePos.value ? mergedRows.value : rawRows.value)

// ==================== 范围 / 元件 / 阻断 / 覆盖上下文索引 ====================

function posInFeature(pos: number, f: FeatureItem): boolean {
  if (f.start <= f.end) return pos >= f.start && pos <= f.end
  return pos >= f.start || pos <= f.end
}

function posInRanges(pos: number, ranges?: [number, number][]): boolean {
  if (!ranges?.length) return false
  return ranges.some(([s, e]) => (s <= e ? pos >= s && pos <= e : pos >= s || pos <= e))
}

function scopeTagFor(pos: number): { kind: 'in' | 'junction' | 'out'; label: string } | null {
  const sc = props.scope
  if (!sc?.declared) return null
  if (posInRanges(pos, sc.ranges)) return { kind: 'in', label: '范围内' }
  if (posInRanges(pos, sc.junctions)) return { kind: 'junction', label: '接合区' }
  return { kind: 'out', label: '范围外' }
}

const blockingByPos = computed(() => {
  const map = new Map<number, VerdictItem>()
  const list = props.blocking ?? []
  if (!list.length) return map
  for (const r of baseRows.value) {
    const pos = r.ref_pos
    if (map.has(pos)) continue
    const exact = list.find((b) => b.ref_start === pos && (!b.ref_end || b.ref_end === pos))
      ?? list.find((b) => b.ref_start != null && pos >= b.ref_start && pos <= (b.ref_end ?? b.ref_start))
    if (exact) map.set(pos, exact)
  }
  return map
})

const decisionByPos = computed(() => {
  const map = new Map<number, ReviewDecision>()
  for (const d of props.reviewDecisions ?? []) map.set(d.ref_pos, d)
  return map
})

/**
 * 重要度排序键（科研验收直觉优先）：
 * - 已声明范围时：
 *   Tier 0: 范围内/接合区 变异或 fail_impact 阻断项（最重要，排最前）
 *   Tier 1: 范围内/接合区 阻断未决位点 / 高比例双峰 (AF ≥ 25%) / ORF 疑点
 *   Tier 3: 范围内/接合区 中低比例混合位点（按 AF 降序）
 *   Tier 4: 范围外 变异 / 阻断项 / 高比例双峰 (AF ≥ 25%)
 *   Tier 5: 范围外 低比例未决与混合位点（按 AF 降序，再按坐标升序）
 * - 未声明范围时（含极简测试）：
 *   Tier 0: fail_impact 阻断 / resequence / 移码 / 错义变异
 *   Tier 1: review_trace 变异
 *   Tier 2: 未决位点 > 混合位点（保持 T22 单测口径）
 *   Tier 3: 普通采信变异
 */
function importanceRank(row: VariantTableRow): number[] {
  const sc = scopeTagFor(row.ref_pos)
  const isInOrJunc = sc?.kind === 'in' || sc?.kind === 'junction'
  const blk = blockingByPos.value.get(row.ref_pos)
  const v = row.variant
  const af = row.af ?? 0
  const multiReadBonus = (row.reads?.length ?? 0) >= 2 ? 0 : 1

  if (sc != null) {
    // 已声明验证范围：范围内/接合区一律优先于范围外
    if (isInOrJunc) {
      if (blk?.fail_impact || row.rowKind === 'variant') {
        const sub = blk?.fail_impact ? 0
          : v?.frameshift ? 1
          : v?.action === 'resequence' ? 2
          : v?.aa_change ? 3
          : v?.action === 'review_trace' ? 4 : 5
        return [0, sub, multiReadBonus, -af, row.ref_pos]
      }
      if (row.rowKind === 'site' || blk || af >= 0.25) {
        const sub = blk ? 0 : row.kind === 'corroboration_conflict' ? 1
          : row.kind === 'orf_annotation_suspect' ? 2
          : row.rowKind === 'site' ? 3 : 4
        return [1, sub, multiReadBonus, -af, row.ref_pos]
      }
      return [3, multiReadBonus, 0, -af, row.ref_pos]
    }
    // 范围外
    if (blk?.fail_impact || row.rowKind === 'variant' || blk || af >= 0.25) {
      const sub = row.rowKind === 'variant' ? 0 : blk ? 1 : row.rowKind === 'site' ? 2 : 3
      return [4, sub, multiReadBonus, -af, row.ref_pos]
    }
    return [5, row.rowKind === 'site' ? 0 : 1, multiReadBonus, -af, row.ref_pos]
  }

  // 未声明范围（无 scope 时的自然临床优先序，同时与 T15/T22 单测兼容）
  if (row.rowKind === 'variant' && v) {
    const pk = pendingKey(v)
    if (blk?.fail_impact || v.frameshift || v.action === 'resequence') {
      return [0, pk[0], pk[1], -af, row.ref_pos]
    }
    if (v.action === 'review_trace' || v.confidence === 'low' || v.aa_change || row.mergedMixed) {
      return [1, pk[0], multiReadBonus, -af, row.ref_pos]
    }
    return [3, pk[0], pk[1], -af, row.ref_pos]
  }
  if (row.rowKind === 'site') {
    const sub = blk?.fail_impact ? 0 : blk ? 1 : 2
    return [2, 0, sub, -af, row.ref_pos]
  }
  return [2, 1, multiReadBonus, -af, row.ref_pos]
}

const allRows = computed<VariantTableRow[]>(() =>
  [...baseRows.value].sort((a, b) => {
    const ka = importanceRank(a)
    const kb = importanceRank(b)
    for (let i = 0; i < ka.length; i++) {
      if (ka[i] !== kb[i]) return ka[i] - kb[i]
    }
    return 0
  }))

/** 视觉重要度级别：用于行左侧状态色条，一眼识别最关键行 */
function rowUrgency(row: VariantTableRow): 'critical' | 'warn' | 'muted' {
  const sc = scopeTagFor(row.ref_pos)
  const blk = blockingByPos.value.get(row.ref_pos)
  if (blk?.fail_impact) return 'critical'
  if (row.rowKind === 'variant' && sc?.kind !== 'out') return 'critical'
  if (sc?.kind === 'out' && !blk && (row.af ?? 0) < 0.25) return 'muted'
  if (blk || row.rowKind === 'site' || (row.af ?? 0) >= 0.25) return 'warn'
  return 'muted'
}

// ==================== 逐位 Read 覆盖、元件内坐标与 Q 富索引 ====================

const readEvidenceByPos = computed(() => {
  const map = new Map<number, SiteReadEvidence[]>()
  const reads = props.reads ?? []
  if (!reads.length || !allRows.value.length) return map

  const needed = new Set<number>(allRows.value.map((r) => r.ref_pos))
  for (const pos of needed) map.set(pos, [])
  const refLen = props.referenceLength ?? 0

  for (const r of reads) {
    const dir: '+' | '-' = r.direction === '-' ? '-' : '+'
    const rz = r.reliable_zone
    const cols = buildSeqCols(r, refLen)

    if (cols && cols.length) {
      const seenForRead = new Set<number>()
      for (const c of cols) {
        if (c.ins || !needed.has(c.refPos) || seenForRead.has(c.refPos)) continue
        seenForRead.add(c.refPos)
        const readPos = c.origIdx >= 0 ? c.origIdx + 1 : null
        let zone: SiteReadEvidence['zone'] = 'unknown'
        if (rz) {
          if (rz.start > rz.end) zone = 'none'
          else if (readPos != null && readPos < rz.start) zone = 'front'
          else if (readPos != null && readPos > rz.end) zone = 'tail'
          else if (readPos != null) zone = 'in'
        }
        map.get(c.refPos)!.push({
          filename: r.filename,
          short: shortName(r.filename),
          direction: dir,
          calledBase: c.read !== '-' ? c.read : null,
          refBase: c.ref !== '-' ? c.ref : null,
          q: Number.isFinite(c.q) && c.q > 0 ? c.q : null,
          readPos,
          zone,
          grade: r.grade,
          reported: false,
        })
      }
    } else {
      const segs = readSegments(r)
      for (const pos of needed) {
        if (segs.some(([s, e]) => pos >= s && pos <= e)) {
          map.get(pos)!.push({
            filename: r.filename,
            short: shortName(r.filename),
            direction: dir,
            calledBase: null,
            refBase: null,
            q: null,
            readPos: null,
            zone: 'unknown',
            grade: r.grade,
            reported: false,
          })
        }
      }
    }
  }
  return map
})

const cdsFeatures = computed(() =>
  (props.features ?? []).filter((f) => {
    const t = (f.type || '').toLowerCase()
    return (t === 'cds' || t === 'gene') && f.end > f.start + 2
  }))

function featuresAtPos(row: VariantTableRow): FeatureItem[] {
  const fromProps = (props.features ?? [])
    .filter((f) => posInFeature(row.ref_pos, f))
    .sort((a, b) => {
      const rank = (t: string) => {
        const k = t.toLowerCase()
        if (k === 'cds' || k === 'gene') return 0
        if (k === 'rbs' || k === 'promoter' || k === 'terminator') return 1
        return 2
      }
      return rank(a.type) - rank(b.type)
    })
  if (fromProps.length) return fromProps
  if (row.rowKind === 'variant' && row.variant?.features?.length) {
    return row.variant.features.map((f) => ({ name: f.name, type: f.type, start: 0, end: 0, strand: '+' }))
  }
  return []
}

/** 元件内精确位置（CDS 给 c./p. 或 c./aa；其他功能元件给「元件名 (类型) · 第 N/M bp」） */
function elementCoordLines(row: VariantTableRow): { name: string; type: string; rel: string; isCds: boolean }[] {
  const out: { name: string; type: string; rel: string; isCds: boolean }[] = []
  const backendCds = row.variant?.coords?.cds
  if (backendCds) {
    out.push({
      name: backendCds.name,
      type: 'CDS',
      rel: `${backendCds.c}${backendCds.p ? ' · ' + backendCds.p : ''}`,
      isCds: true,
    })
  }
  const hits = featuresAtPos(row)
  for (const f of hits) {
    if (backendCds && f.name === backendCds.name) continue
    const t = (f.type || '').toLowerCase()
    const isCds = t === 'cds' || t === 'gene'
    let rel = ''
    if (f.start > 0 && f.end > 0) {
      const len = f.end >= f.start
        ? (f.end - f.start + 1)
        : ((props.referenceLength ?? f.start) - f.start + 1 + f.end)
      const offset = f.end >= f.start
        ? (f.strand === '-' ? (f.end - row.ref_pos + 1) : (row.ref_pos - f.start + 1))
        : (row.ref_pos >= f.start ? (row.ref_pos - f.start + 1) : ((props.referenceLength ?? 0) - f.start + 1 + row.ref_pos))
      if (offset >= 1) {
        if (isCds) {
          const aaIdx = Math.floor((offset - 1) / 3) + 1
          rel = `c.${offset} · aa ${aaIdx}`
        } else {
          rel = `${offset}/${len} bp`
        }
      }
    }
    out.push({ name: f.name, type: f.type || '元件', rel, isCds })
    if (out.length >= 2) break
  }
  return out
}

function nearestCdsNote(pos: number, hitFeatures: FeatureItem[]): string {
  if (hitFeatures.some((f) => ['cds', 'gene'].includes((f.type || '').toLowerCase()))) return ''
  let best: { name: string; dist: number; side: '上游' | '下游' } | null = null
  for (const c of cdsFeatures.value) {
    if (pos >= c.start && pos <= c.end) return ''
    const isRev = c.strand === '-'
    const dist = pos < c.start ? c.start - pos : pos - c.end
    if (dist > 150) continue
    const side: '上游' | '下游' = pos < c.start
      ? (isRev ? '下游' : '上游')
      : (isRev ? '上游' : '下游')
    if (!best || dist < best.dist) best = { name: c.name, dist, side }
  }
  return best ? `距 ${best.name} ${best.side} ${best.dist} bp` : ''
}

function rowReadEvidence(row: VariantTableRow): SiteReadEvidence[] {
  const raw = readEvidenceByPos.value.get(row.ref_pos) ?? []
  const reportedSet = new Set<string>(row.reads ?? [])
  if (row.variant) {
    for (const rn of collectVariantReads(row.variant)) reportedSet.add(rn)
  }
  for (const ev of row.extraVariants ?? []) {
    for (const rn of collectVariantReads(ev)) reportedSet.add(rn)
  }
  const list = raw.map((ev) => ({
    ...ev,
    readPos: ev.readPos ?? row.readPosMap?.[ev.filename] ?? null,
    reported: reportedSet.has(ev.filename),
  }))
  list.sort((a, b) => Number(b.reported) - Number(a.reported))
  return list
}

function reportedReadCount(row: VariantTableRow, evs: SiteReadEvidence[]): number {
  const fromEv = evs.filter((e) => e.reported).length
  if (fromEv > 0) return fromEv
  return row.reads?.length || (row.variant?.support_reads ?? 0)
}

function strandSummary(row: VariantTableRow, evs: SiteReadEvidence[]): { text: string; cls: string } | null {
  if (!evs.length) return null
  const fwd = evs.filter((e) => e.direction === '+').length
  const rev = evs.filter((e) => e.direction === '-').length
  const rep = reportedReadCount(row, evs)
  const base = fwd > 0 && rev > 0
    ? `双链 ${evs.length}× (${fwd}+/${rev}−)`
    : evs.length > 1 ? `同向 ${evs.length}×` : '单链 1×'
  if (rep >= 2) return { text: `${base} · ${rep} 条同报`, cls: 'cov-multi-hit' }
  if (evs.length > 1 && rep === 1) return { text: `${base} · 1 条报出`, cls: 'cov-dual' }
  return {
    text: base,
    cls: fwd > 0 && rev > 0 ? 'cov-dual' : evs.length > 1 ? 'cov-same' : 'cov-single',
  }
}

const ZONE_LABELS: Record<SiteReadEvidence['zone'], { text: string; cls: string }> = {
  in: { text: '区内', cls: 'z-in' },
  front: { text: '首端区外', cls: 'z-out' },
  tail: { text: '尾端区外', cls: 'z-out' },
  none: { text: '无可靠区', cls: 'z-out' },
  unknown: { text: '', cls: '' },
}

function rowQSummary(row: VariantTableRow): { primary: number | null; text: string; cls: string; tip: string } {
  const evs = rowReadEvidence(row)
  const qs = evs.filter((e) => e.q != null)
  const vq = row.variant?.read_q
  const primary = vq ?? (qs.length ? qs[0].q : null)
  if (primary == null) return { primary: null, text: '-', cls: 'q-none', tip: '该位点无可用质量值' }
  const text = qs.length > 1
    ? qs.slice(0, 2).map((e) => `Q${e.q}`).join(' / ')
    : `Q${primary}`
  const cls = primary >= 30 ? 'q-hi' : primary >= 20 ? 'q-mid' : 'q-lo'
  const tip = qs.length
    ? qs.map((e) => `${e.direction === '-' ? '←' : '→'} ${e.filename}：${e.calledBase ?? '?'} (Q${e.q}${e.readPos != null ? ` @${e.readPos}bp` : ''})`).join('\n')
    : `位点 Phred Q = ${primary}`
  return { primary, text, cls, tip }
}

function afBarClass(af?: number): string {
  if (af == null) return 'af-lo'
  if (af >= 0.3) return 'af-hi'
  if (af >= 0.15) return 'af-mid'
  return 'af-lo'
}

function afTierLabel(af?: number): { text: string; cls: string } {
  if (af == null) return { text: '双峰', cls: 'st-warn' }
  if (af >= 0.3) return { text: '高比例双峰', cls: 'st-bad' }
  if (af >= 0.15) return { text: '中比例双峰', cls: 'st-warn' }
  return { text: '低比例次峰', cls: 'st-muted' }
}

function rowActionSummary(row: VariantTableRow): { label: string; cls: string; tip: string } {
  const blk = blockingByPos.value.get(row.ref_pos)
  if (row.rowKind === 'site') {
    if (row.kind === 'orf_annotation_suspect') {
      return { label: '核对边界', cls: 'act-review', tip: blk?.action || '请核对参考图谱中的特征边界或起始密码子' }
    }
    if (blk?.action) {
      const shortAct = blk.action.length > 10 ? blk.action.slice(0, 9) + '…' : blk.action
      return { label: shortAct, cls: blk.fail_impact ? 'act-reseq' : 'act-review', tip: blk.action }
    }
    if (row.kind === 'mixed_uncorroborated') {
      return { label: '核对/补测', cls: 'act-review', tip: '核对峰图或换反向引物补测互检' }
    }
    return { label: '核对峰图', cls: 'act-review', tip: '点击行定位峰图核对原始波形' }
  }
  const calledDiffRef = !!(row.refBase && row.called && row.refBase !== row.called)
  if (calledDiffRef || (row.af ?? 0) >= 0.2) {
    return { label: '核对峰图', cls: 'act-review', tip: '次峰占比较高或主峰偏离参考，建议核对峰图确认是否混合克隆' }
  }
  return { label: '低峰观察', cls: 'act-exclude', tip: '次峰占比偏低且主峰与参考一致，多为端区背景或轻度杂峰' }
}

function variantPeakNote(v: SequencingVariant): string {
  const ev = v.peak_evidence
  if (ev?.mutant_pct != null) {
    return `突变峰 ${ev.mutant_pct}%${ev.snr != null ? ` · SNR ${ev.snr}` : ''}`
  }
  if (ev?.insertion_peak_ratio != null) {
    return `插入峰比 ${Math.round(ev.insertion_peak_ratio * 100)}%`
  }
  return ''
}

function mergedVariantAlts(row: VariantTableRow): string {
  const v = row.variant!
  const alts = [v.alt_base]
  for (const ev of row.extraVariants ?? []) {
    if (ev.alt_base && !alts.includes(ev.alt_base)) alts.push(ev.alt_base)
  }
  return `${v.ref_base} → ${alts.join(' / ')}`
}

function mixedExplainText(row: VariantTableRow, evs: SiteReadEvidence[]): string {
  const parts: string[] = []
  if (row.refBase && row.called) {
    parts.push(row.called === row.refBase ? '主峰与参考一致' : `主峰 ${row.called} 偏离参考 ${row.refBase}`)
  }
  const hasOutZone = evs.some((e) => e.zone === 'front' || e.zone === 'tail')
  if (hasOutZone) {
    parts.push(evs.some((e) => e.zone === 'front') ? '落于首端低稳区' : '落于尾端衰减区')
  }
  const rep = reportedReadCount(row, evs)
  if (rep >= 2) {
    parts.push(`${rep} 条 read 同位检出双峰`)
  } else if (evs.length > 1) {
    const otherClean = Math.max(0, evs.length - rep)
    if (otherClean > 0) parts.push(`另有 ${otherClean} 条 read 覆盖可互检`)
  } else if (evs.length === 1) {
    parts.push('单 read 覆盖，无其他引物互检')
  }
  return parts.join(' · ')
}

// ==================== 计数与筛选后的可见行 ====================
const counts = computed(() => {
  let variant = 0, site = 0, mixed = 0, inScope = 0, outScope = 0
  for (const r of allRows.value) {
    if (r.rowKind === 'variant') variant++
    else if (r.rowKind === 'site') site++
    else mixed++
    const st = scopeTagFor(r.ref_pos)
    if (st?.kind === 'out') outScope++
    else if (st) inScope++
  }
  return { total: allRows.value.length, variant, site, mixed, inScope, outScope }
})

const filteredRows = computed(() =>
  allRows.value.filter((r) => {
    if (activeFilter.value !== 'all' && r.rowKind !== activeFilter.value) return false
    if (scopeOnly.value && scopeTagFor(r.ref_pos)?.kind === 'out') return false
    return true
  }))

const showFilterBar = computed(() =>
  allRows.value.length > 1 || mergedHiddenCount.value > 0 || counts.value.outScope > 0)

// ==================== 原有口径文案与互检聚合 ====================
const ACTION_LABELS: Record<string, { label: string; cls: string }> = {
  accept: { label: '采信', cls: 'act-accept' },
  exclude: { label: '排除', cls: 'act-exclude' },
  review_trace: { label: '核对峰图', cls: 'act-review' },
  resequence: { label: '建议重测', cls: 'act-reseq' },
}
function actionText(v: SequencingVariant): string {
  const a = v.action ?? (v.confidence === 'low' ? 'review_trace' : 'accept')
  return ACTION_LABELS[a]?.label ?? a
}
const TIER_ZH: Record<string, string> = { high: '高', medium: '中', low: '低' }
function pRealText(v: SequencingVariant): string {
  return v.p_real != null ? (TIER_ZH[v.confidence ?? ''] ?? '-') : ''
}

const resolvedNotes = computed(() => {
  const byRead = new Map<string, SequencingVariant[]>()
  for (const v of resolvedVariants.value) {
    const key = v.read || '?'
    if (!byRead.has(key)) byRead.set(key, [])
    byRead.get(key)!.push(v)
  }
  return Array.from(byRead.entries()).map(([read, vs]) => {
    const pos = [...new Set(vs.map((v) => v.ref_pos))].sort((a, b) => a - b)
    const ranges: string[] = []
    let rs = pos[0], re = pos[0]
    for (const p of pos.slice(1)) {
      if (p - re <= 50) re = p
      else { ranges.push(rs === re ? `${rs}` : `${rs}-${re}`); rs = p; re = p }
    }
    ranges.push(rs === re ? `${rs}` : `${rs}-${re}`)
    const verifiers = [...new Set(vs.flatMap((v) => v.cross_read_conflict?.reads || []))]
    return {
      read,
      count: vs.length,
      ranges: ranges.join('、'),
      verifiers: verifiers.join('、') || '其他引物',
    }
  })
})

function confTitle(v: SequencingVariant): string {
  const ev = v.peak_evidence
  let peak = ''
  if (ev && ev.mutant_pct != null) {
    peak = `峰级证据：突变峰占比 ${ev.mutant_pct}%，信噪比 ${ev.snr ?? '—'}`
  } else if (ev && ev.insertion_peak_ratio != null) {
    peak = `峰级证据：插入峰强度为邻峰的 ${Math.round(ev.insertion_peak_ratio * 100)}%（≥60% 说明插入峰真实存在，Q 值在峰压缩区偏低属正常）`
  }
  if (v.corroborated_by_basecall) {
    peak += (peak ? '；' : '') + 'tracy 重 basecall 也报出此变异（同一测序信号的两个读出，仅供参考）'
  }
  const extraCodes = (v.reason_codes ?? []).filter((c) => !REASON_LABELS[c])
  if (extraCodes.length) {
    peak += (peak ? '；' : '') + `其他原因码：${extraCodes.join('、')}`
  }
  if (v.confidence === 'low' && v.low_reason) return `低置信：${v.low_reason}${peak ? '；' + peak : ''}，务必人工核对峰图`
  if (v.confidence === 'low') return `低置信：疑似混合峰或 Q 值偏低${peak ? '；' + peak : ''}，务必人工核对峰图`
  if (v.confidence === 'medium') return `中置信：建议核对峰图${peak ? '；' + peak : ''}`
  return `高置信${peak ? '：' + peak : ''}`
}

const REASON_LABELS: Record<string, { label: string; tip: string; warn?: boolean }> = {
  all_evidence_out_of_zone: {
    label: '区外证据', warn: true,
    tip: '该差异的支持证据全部来自 read 可信区之外（首端硬区/灰区或尾端）——判定成立但请核对峰图确认',
  },
  cross_check_clean: { label: '互检排除', tip: '其他引物在可靠区干净读出设计碱基，判为测序误差' },
  n_call: { label: 'N/模糊', tip: '碱基调用为 N/模糊码，未解析' },
  poly_compressed: { label: '峰压缩', tip: '落在同聚物峰合并压缩区，该 read 此处无可分辨峰' },
  mixed_bg_high: { label: '双峰背景', tip: '位点有双峰背景，峰级证据可能被干扰' },
}

function reasonBadges(v: SequencingVariant) {
  const codes = v.reason_codes ?? []
  return codes
    .filter((c) => REASON_LABELS[c])
    .map((c) => ({ ...REASON_LABELS[c], warn: !!REASON_LABELS[c].warn }))
}
</script>

<template>
  <div v-if="variants.length || rawRows.length" class="vt-root">
    <div class="vt-head-bar">
      <h4 class="section-title">差异明细（按重要度排序：范围内变异/阻断优先；点击行定位峰图）</h4>
      <div v-if="showFilterBar" class="vt-filters">
        <div class="vt-seg">
          <button type="button" class="vt-chip" :class="{ active: activeFilter === 'all' }"
                  @click="activeFilter = 'all'">全部 <span class="mono">{{ counts.total }}</span></button>
          <button v-if="counts.variant" type="button" class="vt-chip" :class="{ active: activeFilter === 'variant' }"
                  @click="activeFilter = 'variant'">变异 <span class="mono">{{ counts.variant }}</span></button>
          <button v-if="counts.site" type="button" class="vt-chip" :class="{ active: activeFilter === 'site' }"
                  @click="activeFilter = 'site'">未决位点 <span class="mono">{{ counts.site }}</span></button>
          <button v-if="counts.mixed" type="button" class="vt-chip" :class="{ active: activeFilter === 'mixed' }"
                  @click="activeFilter = 'mixed'">混合位点 <span class="mono">{{ counts.mixed }}</span></button>
        </div>
        <button v-if="counts.outScope > 0" type="button" class="vt-toggle" :class="{ on: scopeOnly }"
                title="过滤掉验证范围之外的提示项，专注范围内验收"
                @click="scopeOnly = !scopeOnly">
          仅看范围内 ({{ counts.inScope }})
        </button>
        <button v-if="mergedHiddenCount > 0" type="button" class="vt-toggle" :class="{ on: dedupeSamePos }"
                title="同一参考坐标被多条 read 报出或跨类型重复记录时合并为一行展示"
                @click="dedupeSamePos = !dedupeSamePos">
          {{ dedupeSamePos ? `已合并 ${mergedHiddenCount} 条同位记录` : `展开同位记录 (+${mergedHiddenCount})` }}
        </button>
      </div>
    </div>

    <!-- 互检排除注记：判读已完成，不占差异表行 -->
    <div v-if="resolvedVariants.length" class="resolved-notes">
      <div v-for="n in resolvedNotes" :key="n.read" class="resolved-row"
           :title="`逐条位置：${resolvedVariants.filter((v) => v.read === n.read).map((v) => v.ref_pos).join('、')}（点击行可跳峰图核对）`">
        ✓ {{ n.read }} 报出 {{ n.count }} 处差异（参考 {{ n.ranges }}）：均已被 {{ n.verifiers }} 干净覆盖排除，判为该 read 测序误差，无需人工核对
      </div>
    </div>

    <div class="table-scroll" v-if="filteredRows.length">
      <table class="seq-table clickable">
        <thead>
          <tr>
            <th>位置 / 元件 / 引物坐标</th>
            <th>类型</th>
            <th>碱基 / 峰信号</th>
            <th>功能影响与判读依据</th>
            <th>覆盖与支持 Reads</th>
            <th>位点 Q</th>
            <th>可信度 / 状态<small class="th-note">高/中/低三档；p_real 未完成真实数据校准，不作为概率使用</small></th>
            <th>建议行动</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in filteredRows"
              :key="`${row.rowKind}-${row.ref_pos}-${row.kind ?? row.variant?.alt_base ?? ''}-${row.reads?.join(',') ?? ''}`"
              :class="[`urg-${rowUrgency(row)}`, { 'row-out-scope': scopeTagFor(row.ref_pos)?.kind === 'out' }]"
              @click="emit('jump', row)">
            <!-- 1. 三合一坐标：质粒坐标 + 范围归属 + 所在元件及元件内坐标 + 引物 read 内 @bp 位置（轻量无重边框） -->
            <td class="col-pos">
              <div class="pos-main">
                <span class="pos-num mono">{{ row.ref_pos }}</span>
                <span v-if="scopeTagFor(row.ref_pos)" class="scope-pill" :class="'sc-' + scopeTagFor(row.ref_pos)!.kind">
                  {{ scopeTagFor(row.ref_pos)!.label }}
                </span>
              </div>

              <!-- 所在元件与元件内相对位置（同行紧凑排布） -->
              <div v-if="elementCoordLines(row).length" class="el-coords">
                <div v-for="el in elementCoordLines(row)" :key="`${el.type}-${el.name}`" class="el-coord-row"
                     :class="{ 'cds-coord-line': el.isCds }">
                  <span class="el-name" :class="{ 'is-cds': el.isCds }">{{ el.name }}<small v-if="el.type"> {{ el.type }}</small></span>
                  <span v-if="el.rel" class="el-rel mono">{{ el.rel }}</span>
                </div>
              </div>
              <div v-else-if="nearestCdsNote(row.ref_pos, featuresAtPos(row))" class="pos-near">
                {{ nearestCdsNote(row.ref_pos, featuresAtPos(row)) }}
              </div>

              <!-- 引物 / Read 内位置（轻文字行，无厚黄边框） -->
              <div v-if="rowReadEvidence(row).some((e) => e.readPos != null)" class="primer-pos-list mono">
                <span v-for="(ev, idx) in rowReadEvidence(row).filter((e) => e.readPos != null).slice(0, 3)"
                      :key="`p-${ev.filename}`" class="primer-pos-item" :class="{ reported: ev.reported }"
                      :title="`${ev.filename} 第 ${ev.readPos} bp${ZONE_LABELS[ev.zone].text ? '（' + ZONE_LABELS[ev.zone].text + '）' : ''}`">
                  <span v-if="idx > 0" class="pp-sep">·</span>
                  <span :class="ev.direction === '-' ? 'rev' : 'fwd'">{{ ev.direction === '-' ? '←' : '→' }}</span>
                  <span>{{ ev.short }}</span>
                  <span class="pp-at">@{{ ev.readPos }}bp</span>
                </span>
              </div>
            </td>

            <!-- 2. 类型（单行简洁，同位合并以轻副文提示） -->
            <td class="col-type">
              <div class="type-stack">
                <template v-if="row.rowKind === 'variant'">
                  <span class="type-pill tp-var">
                    {{ row.variant!.type === 'substitution' ? '替换' : row.variant!.type === 'insertion' ? '插入' : '缺失' }}
                  </span>
                  <span v-if="row.mergedMixed" class="type-sub">+双峰</span>
                  <span v-if="row.kind" class="type-sub">{{ SITE_KIND_LABELS[row.kind] ?? '未决' }}</span>
                </template>
                <template v-else-if="row.rowKind === 'site'">
                  <span class="badge reason warn nowrap">{{ SITE_KIND_LABELS[row.kind!] ?? '未决位点' }}</span>
                  <span v-for="ek in (row.extraKinds ?? []).slice(0, 1)" :key="ek" class="type-sub">
                    +{{ SITE_KIND_LABELS[ek] ?? ek }}
                  </span>
                </template>
                <template v-else>
                  <span class="badge reason nowrap" :class="{ warn: (row.af ?? 0) >= 0.25 }">混合位点</span>
                </template>
              </div>
            </td>

            <!-- 3. 碱基 / 峰信号（变化 + 同位双峰 AF 比例条 + 峰级证据） -->
            <td class="col-signal mono">
              <template v-if="row.rowKind === 'variant'">
                <div class="sig-main">
                  <template v-if="row.variant!.mnv">
                    {{ row.variant!.mnv.nt_change }}
                    <span class="badge reason" :title="'同密码子 ' + row.variant!.mnv.members.length + ' 处替换联合注释（密码子 ' + row.variant!.mnv.codon + '）'">
                      MNV @{{ row.variant!.mnv.members.join('+') }}
                    </span>
                  </template>
                  <template v-else>{{ mergedVariantAlts(row) }}</template>
                </div>
                <div v-if="row.called && row.secondary" class="sig-mixed-line">
                  <span class="sig-mixed-sub">双峰 {{ row.called }} / {{ row.secondary }}（AF {{ row.af ?? '-' }}）</span>
                  <span v-if="row.af != null" class="af-track" :title="`次峰等位占比 ${(row.af * 100).toFixed(1)}%`">
                    <span class="af-fill" :class="afBarClass(row.af)" :style="{ width: Math.min(100, Math.max(8, Math.round(row.af * 100))) + '%' }"></span>
                  </span>
                </div>
                <div v-if="variantPeakNote(row.variant!)" class="sig-sub">{{ variantPeakNote(row.variant!) }}</div>
              </template>

              <template v-else-if="row.rowKind === 'mixed' || (row.called && row.secondary)">
                <div class="sig-main">
                  {{ row.called || '?' }} / {{ row.secondary || '?' }}（AF {{ row.af ?? '-' }}）
                </div>
                <div class="af-meta">
                  <span v-if="row.af != null" class="af-track" :title="`次峰等位占比 ${(row.af * 100).toFixed(1)}%`">
                    <span class="af-fill" :class="afBarClass(row.af)" :style="{ width: Math.min(100, Math.max(8, Math.round(row.af * 100))) + '%' }"></span>
                  </span>
                  <span v-if="row.refBase" class="sig-ref" :class="{ 'sig-mismatch': row.called && row.called !== row.refBase }">
                    参考 {{ row.refBase }}
                  </span>
                </div>
              </template>

              <template v-else-if="row.af != null">
                <div class="sig-main">双峰 AF {{ row.af }}</div>
                <div class="af-meta">
                  <span class="af-track">
                    <span class="af-fill" :class="afBarClass(row.af)" :style="{ width: Math.min(100, Math.max(8, Math.round(row.af * 100))) + '%' }"></span>
                  </span>
                </div>
              </template>

              <template v-else-if="row.kind === 'orf_annotation_suspect'">
                <span class="sig-muted">CDS 边界疑点</span>
              </template>

              <template v-else>
                <span v-if="rowReadEvidence(row)[0]?.refBase" class="sig-muted">
                  参考 {{ rowReadEvidence(row)[0].refBase }} · 读出 {{ rowReadEvidence(row)[0].calledBase ?? '-' }}
                </span>
                <span v-else class="sig-muted">-</span>
              </template>
            </td>

            <!-- 4. 功能影响与判读依据（去重精炼，不再堆砌冗余徽标） -->
            <td class="col-context">
              <div class="feat-row" v-if="row.rowKind === 'variant' || (!featuresAtPos(row).length && (props.features?.length ?? 0) > 0)">
                <template v-if="row.rowKind === 'variant'">
                  <span v-if="row.variant!.aa_change" class="impact-chip imp-aa">{{ row.variant!.aa_change }}</span>
                  <span v-else-if="row.variant!.type === 'substitution'" class="impact-chip imp-syn">同义</span>
                  <span v-if="row.variant!.frameshift" class="badge bad">移码</span>
                  <span v-if="row.variant!.enzyme_sites_lost?.length" class="badge bad">破坏: {{ row.variant!.enzyme_sites_lost.join(', ') }}</span>
                  <span v-if="row.variant!.enzyme_sites_gained?.length" class="badge">新增: {{ row.variant!.enzyme_sites_gained.join(', ') }}</span>
                  <span v-if="row.variant!.enzyme_sites_pending?.length" class="badge reason warn"
                        title="该 indel 归属未定，±10bp 内酶切位点的有无同样待定">待定: {{ row.variant!.enzyme_sites_pending.join(', ') }}</span>
                  <span v-if="!featuresAtPos(row).length" class="feat-none">非编码区</span>
                </template>
                <span v-else class="feat-none">骨架 / 非编码区</span>
              </div>

              <div v-if="row.detail" class="ctx-detail">{{ row.detail }}</div>
              <div v-else-if="row.rowKind === 'mixed' && mixedExplainText(row, rowReadEvidence(row))" class="ctx-detail">
                {{ mixedExplainText(row, rowReadEvidence(row)) }}
              </div>
              <div v-if="row.rowKind === 'variant' && row.variant!.low_reason" class="ctx-detail">
                {{ row.variant!.low_reason }}
              </div>
              <div v-else-if="row.rowKind === 'variant' && row.mergedMixed && mixedExplainText(row, rowReadEvidence(row))" class="ctx-detail">
                {{ mixedExplainText(row, rowReadEvidence(row)) }}
              </div>
            </td>

            <!-- 5. 覆盖与支持 Reads（集中展示每条 read 读出碱基、可信区与双链同报汇总） -->
            <td class="col-reads">
              <template v-if="rowReadEvidence(row).length">
                <div class="read-chips">
                  <span v-for="ev in rowReadEvidence(row).slice(0, 3)" :key="ev.filename" class="read-chip"
                        :class="{ 'is-reported': ev.reported }"
                        :title="`${ev.filename}（${ev.direction === '-' ? '反向' : '正向'}${ev.calledBase ? ` · 读出 ${ev.calledBase}` : ''}${ev.readPos != null ? ` · 第 ${ev.readPos} bp` : ''}${ev.q != null ? ` · Q${ev.q}` : ''}${ZONE_LABELS[ev.zone].text ? ` · ${ZONE_LABELS[ev.zone].text}` : ''}）`">
                    <span class="rd-dir" :class="ev.direction === '-' ? 'rev' : 'fwd'">{{ ev.direction === '-' ? '←' : '→' }}</span>
                    <span class="rd-name">{{ ev.short }}</span>
                    <span v-if="ev.calledBase" class="rd-base mono">{{ ev.calledBase }}</span>
                    <span v-if="ZONE_LABELS[ev.zone].text" class="rd-zone" :class="ZONE_LABELS[ev.zone].cls">
                      {{ ZONE_LABELS[ev.zone].text }}
                    </span>
                  </span>
                  <span v-if="rowReadEvidence(row).length > 3" class="rd-more">+{{ rowReadEvidence(row).length - 3 }}</span>
                </div>
                <div v-if="strandSummary(row, rowReadEvidence(row))" class="cov-line" :class="strandSummary(row, rowReadEvidence(row))!.cls">
                  {{ strandSummary(row, rowReadEvidence(row))!.text }}
                </div>
              </template>
              <template v-else-if="row.reads?.length">
                <div class="read-chips">
                  <span v-for="rn in row.reads.slice(0, 3)" :key="rn" class="read-chip is-reported">
                    <span class="rd-name">{{ shortName(rn) }}</span>
                    <span v-if="row.readPosMap?.[rn] != null" class="rd-pos mono">@{{ row.readPosMap[rn] }}</span>
                  </span>
                </div>
                <div class="cov-line" :class="row.reads.length >= 2 ? 'cov-multi-hit' : 'cov-single'">
                  {{ row.reads.length >= 2 ? `${row.reads.length} 条同报` : '1 条' }}
                </div>
              </template>
              <template v-else>
                <span class="mono">{{ row.rowKind === 'variant' ? (row.variant!.support_reads || 1) : '-' }}</span>
              </template>
            </td>

            <!-- 6. 位点精确 Phred Q -->
            <td class="col-q mono" :title="rowQSummary(row).tip">
              <span class="q-pill" :class="rowQSummary(row).cls">{{ rowQSummary(row).text }}</span>
              <div v-if="rowQSummary(row).primary != null" class="q-bar-track">
                <span class="q-bar-fill" :class="rowQSummary(row).cls"
                      :style="{ width: Math.min(100, Math.round((rowQSummary(row).primary! / 60) * 100)) + '%' }"></span>
              </div>
            </td>

            <!-- 7. 可信度 / 状态（消除「低 低」重复与无意义噪声徽标） -->
            <td class="col-status">
              <template v-if="row.rowKind === 'variant'">
                <div class="st-row">
                  <span v-if="row.variant!.confidence" class="conf-chip" :class="'conf-' + row.variant!.confidence"
                        :title="confTitle(row.variant!)">
                    {{ row.variant!.confidence === 'high' ? '高' : row.variant!.confidence === 'medium' ? '中' : '低' }}
                  </span>
                  <span v-else-if="row.variant!.p_real != null" class="p-real"
                        :title="'可信度三档（高/中/低）——p_real 未完成真实数据校准，不作为概率使用'">{{ pRealText(row.variant!) }}</span>
                  <span v-else>-</span>
                </div>
                <div v-if="reasonBadges(row.variant!).length" class="st-sub">
                  <span v-for="c in reasonBadges(row.variant!).slice(0, 2)" :key="c.label" class="badge reason" :class="{ warn: c.warn }"
                        :title="c.tip">{{ c.label }}</span>
                </div>
              </template>

              <template v-else-if="row.rowKind === 'site'">
                <div class="st-row">
                  <span v-if="decisionByPos.get(row.ref_pos)" class="st-pill"
                        :class="decisionByPos.get(row.ref_pos)!.decision === 'artifact' ? 'st-ok' : 'st-bad'">
                    {{ decisionByPos.get(row.ref_pos)!.decision === 'artifact' ? '已确认: 伪影' : '已确认: 突变' }}
                  </span>
                  <span v-else-if="blockingByPos.get(row.ref_pos)" class="st-pill"
                        :class="blockingByPos.get(row.ref_pos)!.fail_impact ? 'st-bad' : 'st-warn'">
                    阻断项
                  </span>
                  <span v-else class="st-pill st-warn">待核对</span>
                </div>
              </template>

              <template v-else>
                <div class="st-row">
                  <span class="st-pill" :class="afTierLabel(row.af).cls">{{ afTierLabel(row.af).text }}</span>
                </div>
              </template>
            </td>

            <!-- 8. 建议行动 + 证据包 -->
            <td class="col-act">
              <div class="act-group">
                <template v-if="row.rowKind === 'variant'">
                  <span class="badge action nowrap"
                        :class="row.variant!.action ? ACTION_LABELS[row.variant!.action]?.cls : 'act-review'">
                    {{ actionText(row.variant!) }}
                  </span>
                </template>
                <template v-else>
                  <span class="badge action nowrap" :class="rowActionSummary(row).cls" :title="rowActionSummary(row).tip">
                    {{ rowActionSummary(row).label }}
                  </span>
                </template>
                <button type="button" class="ev-pack-btn nowrap" title="打开该位点 ±10bp 多 read 堆叠证据包"
                        @click.stop="emit('open-evidence', row.ref_pos)">证据包</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="allRows.length" class="vt-empty">当前筛选条件下无匹配位点，点击「全部」恢复显示。</p>
  </div>
</template>

<style scoped>
.vt-root { display: flex; flex-direction: column; gap: 0.45rem; }
.vt-head-bar {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.45rem;
}
.section-title { font-size: 0.88rem; font-weight: 700; color: #0F172A; margin: 0; }
.vt-filters { display: flex; align-items: center; flex-wrap: wrap; gap: 0.4rem; }
.vt-seg {
  display: inline-flex; align-items: center; background: #F1F5F9; padding: 2px; border-radius: 7px; gap: 2px;
}
.vt-chip {
  border: none; background: transparent; color: #475569; font-size: 0.74rem;
  padding: 2px 8px; border-radius: 5px; cursor: pointer; display: inline-flex; align-items: center; gap: 4px;
}
.vt-chip:hover { color: #0F172A; }
.vt-chip.active { background: #FFF; color: #0F172A; font-weight: 600; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08); }
.vt-chip .mono { font-size: 0.7rem; color: #64748B; }
.vt-chip.active .mono { color: #2563EB; }
.vt-toggle {
  border: 1px solid #CBD5E1; background: #FFF; color: #475569; font-size: 0.73rem;
  padding: 2px 8px; border-radius: 6px; cursor: pointer;
}
.vt-toggle:hover { border-color: #94A3B8; color: #0F172A; }
.vt-toggle.on { border-color: #93C5FD; background: #EFF6FF; color: #1D4ED8; font-weight: 600; }
.vt-empty { font-size: 0.8rem; color: #64748B; margin: 0.4rem 0; }

.table-scroll { width: 100%; overflow-x: auto; }
.seq-table { width: 100%; border-collapse: collapse; font-size: 0.8rem; font-variant-numeric: tabular-nums; }
.seq-table th, .seq-table td {
  padding: 0.62rem 0.68rem; border-bottom: 1px solid #E2E8F0; text-align: left; vertical-align: top;
  line-height: 1.45;
}
.seq-table th {
  background: #F8FAFC; color: #475569; font-weight: 600; font-size: 0.74rem; white-space: nowrap;
  border-top: 1px solid #E2E8F0; padding-top: 0.48rem; padding-bottom: 0.48rem;
}
.seq-table.clickable tbody tr { cursor: pointer; transition: background 0.12s; }
.seq-table.clickable tbody tr:hover { background: #F8FAFC; }
.seq-table tbody tr.urg-critical { border-left: 3px solid #DC2626; background: #FFFDFD; }
.seq-table tbody tr.urg-warn { border-left: 3px solid #D97706; }
.seq-table tbody tr.row-out-scope { opacity: 0.84; }

.nowrap { white-space: nowrap; }
.mono { font-family: Consolas, monospace; }

/* 1. 三合一坐标列（轻盈层次、去重边框） */
.col-pos { min-width: 190px; max-width: 260px; }
.pos-main { display: flex; align-items: center; gap: 6px; }
.pos-num { font-weight: 700; color: #0F172A; font-size: 0.86rem; }
.scope-pill {
  font-size: 0.66rem; font-weight: 600; padding: 1px 6px; border-radius: 4px; line-height: 1.35; white-space: nowrap;
}
.scope-pill.sc-in { background: #EFF6FF; color: #1D4ED8; }
.scope-pill.sc-junction { background: #EEF2FF; color: #4338CA; }
.scope-pill.sc-out { background: #F1F5F9; color: #64748B; }
.el-coords { display: flex; flex-direction: column; gap: 2px; margin-top: 3px; }
.el-coord-row { display: flex; align-items: baseline; flex-wrap: wrap; gap: 5px; }
.el-name { font-size: 0.74rem; font-weight: 600; color: #3730A3; }
.el-name.is-cds { color: #1E40AF; }
.el-name small { font-size: 0.66rem; color: #64748B; font-weight: 500; }
.el-rel { font-size: 0.7rem; color: #475569; white-space: nowrap; }
.cds-coord-line { font-size: 0.71rem; }
.pos-near { font-size: 0.7rem; color: #64748B; margin-top: 2px; }
.primer-pos-list {
  display: flex; flex-wrap: wrap; align-items: center; gap: 2px 5px;
  margin-top: 3px; font-size: 0.69rem; color: #64748B;
}
.primer-pos-item { display: inline-flex; align-items: center; gap: 2px; white-space: nowrap; }
.primer-pos-item.reported { color: #92400E; font-weight: 600; }
.pp-sep { color: #CBD5E1; margin-right: 2px; }
.pp-at { opacity: 0.85; }
.primer-pos-item .fwd { color: #2563EB; font-weight: 700; }
.primer-pos-item .rev { color: #7C3AED; font-weight: 700; }

/* 2. 类型 */
.col-type { white-space: nowrap; }
.type-stack { display: flex; flex-direction: column; align-items: flex-start; gap: 3px; }
.type-pill {
  display: inline-block; padding: 1px 7px; border-radius: 4px; font-size: 0.73rem; font-weight: 600;
  background: #FEE2E2; color: #B91C1C; white-space: nowrap;
}
.type-sub { font-size: 0.68rem; color: #B45309; font-weight: 600; white-space: nowrap; }

/* 3. 碱基/峰信号 */
.col-signal { white-space: nowrap; min-width: 148px; }
.sig-main { font-weight: 700; color: #0F172A; font-size: 0.8rem; }
.sig-mixed-line { display: flex; align-items: center; gap: 6px; margin-top: 3px; }
.sig-mixed-sub { font-size: 0.72rem; color: #B45309; font-weight: 600; }
.sig-sub { font-size: 0.7rem; color: #64748B; margin-top: 3px; font-family: inherit; }
.sig-muted { color: #64748B; font-family: inherit; font-size: 0.75rem; }
.af-meta { display: flex; align-items: center; gap: 6px; margin-top: 4px; }
.af-track {
  display: inline-block; width: 52px; height: 5px; border-radius: 99px;
  background: #E2E8F0; overflow: hidden; flex: none;
}
.af-fill { display: block; height: 100%; border-radius: 99px; }
.af-fill.af-hi { background: #DC2626; }
.af-fill.af-mid { background: #D97706; }
.af-fill.af-lo { background: #64748B; }
.sig-ref { font-size: 0.7rem; color: #64748B; }
.sig-ref.sig-mismatch { color: #B91C1C; font-weight: 700; }

/* 4. 功能影响与判读依据 */
.col-context { min-width: 190px; max-width: 340px; }
.feat-row { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; margin-bottom: 3px; }
.feat-none { font-size: 0.72rem; color: #64748B; background: #F1F5F9; padding: 1px 6px; border-radius: 4px; }
.impact-chip { font-size: 0.72rem; padding: 1px 7px; border-radius: 4px; font-weight: 600; }
.impact-chip.imp-aa { background: #FEF3C7; color: #92400E; }
.impact-chip.imp-syn { background: #F0FDF4; color: #15803D; }
.ctx-detail { font-size: 0.75rem; color: #475569; line-height: 1.48; }

/* 5. 覆盖与支持 Reads */
.col-reads { white-space: nowrap; min-width: 145px; }
.read-chips { display: flex; flex-direction: column; gap: 2px; }
.read-chip {
  display: inline-flex; align-items: center; gap: 4px; font-size: 0.73rem; color: #475569;
}
.read-chip.is-reported { color: #0F172A; font-weight: 600; }
.rd-dir { font-weight: 700; font-size: 0.76rem; }
.rd-dir.fwd { color: #2563EB; }
.rd-dir.rev { color: #7C3AED; }
.rd-name { max-width: 108px; overflow: hidden; text-overflow: ellipsis; }
.rd-base {
  font-size: 0.69rem; font-weight: 700; color: #334155; background: #F1F5F9;
  padding: 0 4px; border-radius: 3px;
}
.rd-pos { font-size: 0.69rem; color: #64748B; }
.rd-zone { font-size: 0.65rem; padding: 0 4px; border-radius: 3px; font-weight: 600; }
.rd-zone.z-in { background: #DCFCE7; color: #166534; }
.rd-zone.z-out { background: #FEF3C7; color: #92400E; }
.rd-more { font-size: 0.7rem; color: #64748B; }
.cov-line { font-size: 0.69rem; margin-top: 2px; font-weight: 600; }
.cov-line.cov-multi-hit { color: #B91C1C; }
.cov-line.cov-dual { color: #15803D; }
.cov-line.cov-same { color: #0369A1; }
.cov-line.cov-single { color: #B45309; }

/* 6. 位点 Q */
.col-q { white-space: nowrap; min-width: 68px; }
.q-pill { display: inline-block; font-size: 0.75rem; font-weight: 700; }
.q-pill.q-hi { color: #15803D; }
.q-pill.q-mid { color: #B45309; }
.q-pill.q-lo { color: #B91C1C; }
.q-pill.q-none { color: #94A3B8; font-weight: 400; }
.q-bar-track { width: 42px; height: 4px; border-radius: 99px; background: #E2E8F0; overflow: hidden; margin-top: 3px; }
.q-bar-fill { display: block; height: 100%; border-radius: 99px; }
.q-bar-fill.q-hi { background: #16A34A; }
.q-bar-fill.q-mid { background: #D97706; }
.q-bar-fill.q-lo { background: #DC2626; }

/* 7. 可信度/状态 */
.col-status { white-space: nowrap; }
.st-row { display: flex; align-items: center; gap: 4px; }
.st-sub { display: flex; flex-wrap: wrap; gap: 3px; margin-top: 3px; }
.st-pill {
  display: inline-block; padding: 1px 7px; border-radius: 4px; font-size: 0.72rem; font-weight: 600;
}
.st-pill.st-ok { background: #DCFCE7; color: #166534; }
.st-pill.st-warn { background: #FEF3C7; color: #92400E; }
.st-pill.st-bad { background: #FEE2E2; color: #B91C1C; }
.st-pill.st-muted { background: #F1F5F9; color: #475569; }
.st-mini { font-size: 0.67rem; color: #64748B; }
.p-real { font-family: Consolas, monospace; font-size: 0.74rem; color: #475569; }

/* 8. 行动与证据包 */
.col-act { white-space: nowrap; }
.act-group { display: inline-flex; align-items: center; gap: 5px; }
.ev-pack-btn {
  border: 1px solid #CBD5E1; background: #FFF; color: #334155;
  border-radius: 5px; font-size: 0.71rem; padding: 2px 7px; cursor: pointer;
}
.ev-pack-btn:hover { border-color: #3B82F6; color: #1D4ED8; background: #EFF6FF; }

.badge { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 0.72rem; background: #EEE; }
.badge.action { font-weight: 600; }
.badge.act-accept { background: #E5F5E9; color: #227A36; }
.badge.act-exclude { background: #F1F5F9; color: #475569; }
.badge.act-review { background: #FEF3C7; color: #92400E; }
.badge.act-reseq { background: #FEE2E2; color: #B91C1C; }
.badge.reason { background: #EDF2EE; color: #5E7A64; }
.badge.reason.warn { background: #FEF3C7; color: #92400E; }
.badge.bad { background: #FEE2E2; color: #B91C1C; font-weight: 600; }
.conf-chip { display: inline-block; border-radius: 10px; padding: 1px 8px; font-size: 0.74rem; font-weight: 600; }
.conf-high { background: #E5F5E9; color: #227A36; }
.conf-medium { background: #FEF3C7; color: #92400E; }
.conf-low { background: #FEE2E2; color: #B91C1C; }

.resolved-notes { margin: 0; }
.resolved-row {
  font-size: 0.8rem; color: #227A36; background: #F0FAF2;
  border: 1px solid #BFE5C8; border-radius: 6px; padding: 0.3rem 0.6rem; margin-bottom: 0.25rem;
}
/* U-X28：可信度口径从单元格 title 提升为表头可见说明 */
.th-note { display: block; font-weight: var(--font-weight-regular); font-size: var(--font-size-xs); color: var(--color-text-muted); white-space: normal; max-width: 20ch; }
</style>
