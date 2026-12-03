/**
 * Sanger 比对峰图融合视图（SnapGene / Benchling 式）composable
 *
 * 从 SequencingPanel.vue 抽离的状态与逻辑壳：
 * - 顶部全景导航条（聚焦引物实测覆盖域，支持蓝框直接拖拽扫览与点选引物）
 * - 参考坐标刻度 + 可选 CDS 氨基酸翻译轨 + 参考碱基行
 * - 各可见 read 的碱基对齐行 + 独立 Phred Q 柱带 + 独立双峰标注带 + 四通道荧光峰图
 * - 反向链（-）自动反向互补到参考方向（通道 A↔T、C↔G 换色 + 采样窗镜像连接）
 * - 抗尖峰 P96 归一化 + 可调峰高增益（traceGain 0.5×–3.0×）
 * - 工作台模式（workbench=true）配合外置左侧固定轨道标牌列，零遮挡、自然叠加撑高
 */
import { computed, ref, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import type { Ref } from 'vue'
import { getReadTrace, type SequencingAnalysis, type SequencingVariant, type ReadTrace } from '@/api'
import { variantColor } from '@/composables/useVariantColors'
import {
  buildSeqCols, packLanes, readOverlaps, readSegments, readSpanText, shortName, type SeqCol,
} from '@/utils/seqPanelModel'

export interface UseSeqVizOptions {
  /** 分析结果（父组件持有；preset 注入或分析完成时写入） */
  analysis: Ref<SequencingAnalysis | null>
  /** 错误信息 ref（峰图加载失败时写入提示） */
  errorMsg: Ref<string>
  /** 工作台模式：配合外部左侧轨道标牌列使用，轨道加高且画布内不再重复画名字/白框 */
  workbench?: boolean
}

export interface SeqInspectorRead {
  ri: number
  filename: string
  short: string
  direction: '+' | '-'
  color: string
  calledBase: string | null
  refBase: string | null
  mismatch: boolean
  q: number | null
  readPos: number | null
  zone: 'in' | 'front' | 'tail' | 'none' | 'unknown'
  secondaryBase: string | null
  secondaryPct: number | null
  insertionNearby: boolean
}

export interface SeqInspectorData {
  refPos: number
  refBase: string | null
  cds: { name: string; cPos: number; aaIdx: number } | null
  reads: SeqInspectorRead[]
  variantText: string | null
}

export interface OvHoverInfo {
  x: number
  y: number
  bp: number
  zone: string
  feature: string
  reads: string[]
}

interface OvFeatureItem {
  name: string
  type: string
  start: number
  end: number
  strand: string
  isCds: boolean
  isTarget: boolean
  color: string
  bg: string
}

const COMP_BASE: Record<string, string> = { A: 'T', T: 'A', C: 'G', G: 'C' }

/** 反向链通道互补映射（对外导出供单测验证）：参考链展示碱基 → 原始 ABIF 通道键 */
export function resolveTraceChannel(displayBase: string, isReverse: boolean): string {
  const up = displayBase.toUpperCase()
  return isReverse ? (COMP_BASE[up] ?? up) : up
}

export function useSeqViz(options: UseSeqVizOptions) {
  const { analysis, errorMsg, workbench = false } = options

  const seqBox = ref<HTMLElement | null>(null)
  const seqCanvas = ref<HTMLCanvasElement | null>(null)
  const seqColW = ref(12)                 // 每个参考 bp 的像素宽（X 缩放）
  const traceGain = ref(1)                // 波形垂直增益（0.5×–3.0×，便于看清低比例双峰）
  const visibleReads = ref<number[]>([])  // 显示中的 read index（按行序）
  // 峰图缓存按「分析 ID + read 序号」存放：切换分析后旧分析的响应不会顶替新分析
  const traceKey = (aid: string, ri: number) => `${aid}\u0000${ri}`
  const traceStore = ref<Record<string, ReadTrace | null>>({})
  /** 当前分析的峰图缓存视图（按 read 序号，供绘制与测试读取） */
  const traceCache = computed<Record<number, ReadTrace | null>>(() => {
    const out: Record<number, ReadTrace | null> = {}
    const aid = analysis.value?.analysis_id
    if (!aid) return out
    const prefix = traceKey(aid, 0).slice(0, -1)
    for (const [k, v] of Object.entries(traceStore.value)) {
      if (k.startsWith(prefix)) out[Number(k.slice(prefix.length))] = v
    }
    return out
  })
  const seqTraceLoading = ref(false)
  const traceInFlight = new Set<string>()
  let traceEpoch = 0
  const selRefPos = ref<number | null>(null)
  const hoverRefPos = ref<number | null>(null)
  const ovHoverInfo = ref<OvHoverInfo | null>(null)
  const flashRefPos = ref<number | null>(null)
  const seqInfo = ref('')
  const hoverInfo = ref('')
  const activeSeqInfo = computed(() => hoverInfo.value || seqInfo.value)
  const jumpInput = ref('')
  const showTranslation = ref(true)
  const isDragging = ref(false)
  const seqScrollX = ref(0)
  const seqLayoutTick = ref(0)
  let seqRaf = 0
  let flashTimer: ReturnType<typeof setTimeout> | undefined
  let dragMode: 'none' | 'trace' | 'overview' = 'none'
  let dragStartX = 0
  let dragStartScroll = 0
  let dragMovedPx = 0
  let suppressNextClick = false

  const CODON_TABLE: Record<string, string> = {
    TTT: 'F', TTC: 'F', TTA: 'L', TTG: 'L', CTT: 'L', CTC: 'L', CTA: 'L', CTG: 'L',
    ATT: 'I', ATC: 'I', ATA: 'I', ATG: 'M', GTT: 'V', GTC: 'V', GTA: 'V', GTG: 'V',
    TCT: 'S', TCC: 'S', TCA: 'S', TCG: 'S', CCT: 'P', CCC: 'P', CCA: 'P', CCG: 'P',
    ACT: 'T', ACC: 'T', ACA: 'T', ACG: 'T', GCT: 'A', GCC: 'A', GCA: 'A', GCG: 'A',
    TAT: 'Y', TAC: 'Y', TAA: '*', TAG: '*', CAT: 'H', CAC: 'H', CAA: 'Q', CAG: 'Q',
    AAT: 'N', AAC: 'N', AAA: 'K', AAG: 'K', GAT: 'D', GAC: 'D', GAA: 'E', GAG: 'E',
    TGT: 'C', TGC: 'C', TGA: '*', TGG: 'W', CGT: 'R', CGC: 'R', CGA: 'R', CGG: 'R',
    AGT: 'S', AGC: 'S', AGA: 'R', AGG: 'R', GGT: 'G', GGC: 'G', GGA: 'G', GGG: 'G',
  }
  const BASE_COLORS: Record<string, string> = { A: '#15803D', C: '#1D4ED8', G: '#1E293B', T: '#DC2626' }
  const CHANNEL_COLORS: Record<string, string> = { A: '#16A34A', T: '#DC2626', G: '#1E293B', C: '#2563EB' }

  function translateCodon(codon: string, strand: string): string {
    const up = codon.toUpperCase()
    if (up.length !== 3) return '?'
    const seq = strand === '-'
      ? (COMP_BASE[up[2]] || 'N') + (COMP_BASE[up[1]] || 'N') + (COMP_BASE[up[0]] || 'N')
      : up
    return CODON_TABLE[seq] ?? '?'
  }

  const cdsFeatures = computed(() =>
    (analysis.value?.features ?? []).filter((f) => {
      const t = (f.type || '').toLowerCase()
      return (t === 'cds' || t === 'gene') && f.end > f.start + 2
    }))

  // 布局尺寸：工作台模式轨道更舒展且由左侧 HTML 标牌列承载 read 元数据；非工作台模式保持单测历史像素契约
  const AA_ROW_H = workbench ? 18 : 16
  const aaRowHeight = computed(() => (showTranslation.value && cdsFeatures.value.length > 0 ? AA_ROW_H : 0))
  const SEQ_STRIP_H = workbench ? 92 : 62
  const SEL_STRIP_EXTRA = workbench ? 12 : 14
  const SEQ_ROW_H = workbench ? 18 : 16
  const NAME_ROW_H = workbench ? 0 : 13
  const RULER_BAND_H = workbench ? 17 : 14
  const REF_TOP_PAD = workbench ? 0 : 2
  const REF_BOT_GAP = workbench ? 0 : 4
  const OV_ARROW_H = workbench ? 16 : 18
  const OV_LANE_GAP = workbench ? 3 : 4
  const OV_TOP_PAD = workbench ? 4 : 6
  const OV_SEP_H = workbench ? 4 : 0

  const ovLanes = computed(() => packLanes(analysis.value?.reads ?? []))
  const ovLaneCount = computed(() => Math.max(1, ovLanes.value.lanes.length))

  /** 覆盖简图的坐标域：只取引物实际覆盖的区段（四周留 2% 边距） */
  const ovDomain = computed(() => {
    const refLen = analysis.value?.reference_length ?? 0
    const segs = (analysis.value?.reads ?? []).flatMap((r) => readSegments(r))
    if (!segs.length || !refLen) return { lo: 0, hi: Math.max(1, refLen) }
    const lo0 = Math.min(...segs.map(([s]) => s))
    const hi0 = Math.max(...segs.map(([, e]) => e))
    const pad = Math.max(5, Math.round((hi0 - lo0) * 0.02))
    return { lo: Math.max(1, lo0 - 1 - pad), hi: Math.min(refLen, hi0 + pad) }
  })

  /** 覆盖域内展示的全部功能元件（供第 3 层「元件 / 范围」图谱轨与悬停提示共用） */
  const ovFeatures = computed<OvFeatureItem[]>(() => {
    const a = analysis.value
    if (!a) return []
    const { lo, hi } = ovDomain.value
    const refLen = a.reference_length || 1
    const sc = a.verdict?.scope
    const targetNames = new Set((sc?.declared ? (sc.elements ?? []) : []).map((s) => s.toLowerCase()))
    const out: OvFeatureItem[] = []
    for (const f of a.features ?? []) {
      if (!f.name || f.end < lo || f.start > hi) continue
      const t = (f.type || '').toLowerCase()
      if (t === 'source') continue
      // 过滤铺满整条质粒的泛化注释，保留具体功能元件
      if ((f.end - f.start + 1) > refLen * 0.92 && t !== 'cds' && t !== 'gene') continue
      const isCds = t === 'cds' || t === 'gene'
      const isTarget = targetNames.has(f.name.toLowerCase())
      let color = '#475569'
      let bg = 'rgba(100,116,139,0.14)'
      if (isCds) {
        color = isTarget ? '#4F46E5' : '#6366F1'
        bg = isTarget ? 'rgba(79,70,229,0.18)' : 'rgba(99,102,241,0.16)'
      } else if (t === 'rbs') {
        color = '#0D9488'; bg = 'rgba(13,148,136,0.16)'
      } else if (t.includes('promoter')) {
        color = '#059669'; bg = 'rgba(5,150,105,0.16)'
      } else if (t.includes('terminator')) {
        color = '#E11D48'; bg = 'rgba(225,29,72,0.14)'
      } else if (t.includes('tag') || t.includes('his') || t.includes('origin') || t === 'rep_origin') {
        color = '#7C3AED'; bg = 'rgba(124,58,237,0.16)'
      }
      out.push({ name: f.name, type: f.type, start: f.start, end: f.end, strand: f.strand || '+', isCds, isTarget, color, bg })
    }
    // 重要元件（目标 CDS > 其他 CDS > 调控元件）优先绘制在顶层
    out.sort((x, y) => (Number(x.isTarget) - Number(y.isTarget)) || (Number(x.isCds) - Number(y.isCds)))
    return out
  })

  /** 全景导航条范围 / 边界信息：已声明范围优先（含接合区与范围外压暗）；未声明时标出覆盖域内 CDS 起止边界 */
  const ovScopeInfo = computed(() => {
    const a = analysis.value
    if (!a) {
      return {
        spans: [] as { start: number; end: number; label: string; kind: 'scope' | 'cds' | 'junction' }[],
        boundaries: [] as { bp: number; edge: 'start' | 'end'; kind: 'scope' | 'cds'; label: string }[],
        hasSubScope: false,
        summary: '',
      }
    }
    const { lo, hi } = ovDomain.value
    const spans: { start: number; end: number; label: string; kind: 'scope' | 'cds' | 'junction' }[] = []
    const boundaries: { bp: number; edge: 'start' | 'end'; kind: 'scope' | 'cds'; label: string }[] = []
    const sc = a.verdict?.scope
    if (sc?.declared && sc.ranges?.length) {
      const elName = sc.elements?.length ? sc.elements.join('、') : '验证范围'
      const coversAll = sc.ranges.some(([s, e]) => s <= lo + 2 && e >= hi - 2) && (sc.elements?.length ?? 0) === 0
      for (const [s, e] of sc.ranges) {
        if (e >= lo && s <= hi) {
          spans.push({ start: s, end: e, label: `${elName} (${s}–${e})`, kind: 'scope' })
          if (!coversAll) {
            if (s >= lo && s <= hi) boundaries.push({ bp: s, edge: 'start', kind: 'scope', label: `▶ 范围起点 ${s}` })
            if (e >= lo && e <= hi) boundaries.push({ bp: e, edge: 'end', kind: 'scope', label: `■ 范围终点 ${e}` })
          }
        }
      }
      for (const [js, je] of sc.junctions ?? []) {
        if (je >= lo && js <= hi) {
          spans.push({ start: js, end: je, label: '接合区', kind: 'junction' })
        }
      }
      const p0 = sc.ranges[0]
      const summary = coversAll
        ? '全质粒'
        : sc.elements?.length ? `${sc.elements[0]} ${p0[0]}–${p0[1]}` : `范围 ${p0[0]}–${p0[1]}`
      return { spans, boundaries, hasSubScope: !coversAll && spans.some((s) => s.kind === 'scope'), summary }
    }
    for (const f of cdsFeatures.value) {
      if (f.end >= lo && f.start <= hi) {
        spans.push({ start: f.start, end: f.end, label: `${f.name} (${f.start}–${f.end})`, kind: 'cds' })
        if (f.start >= lo && f.start <= hi) boundaries.push({ bp: f.start, edge: 'start', kind: 'cds', label: `▶ CDS 起点 ${f.start}` })
        if (f.end >= lo && f.end <= hi) boundaries.push({ bp: f.end, edge: 'end', kind: 'cds', label: `■ CDS 终点 ${f.end}` })
      }
    }
    const summary = spans.length ? `CDS ${spans[0].start}–${spans[0].end}` : ''
    return { spans, boundaries, hasSubScope: false, summary }
  })

  const ovFeatBandH = computed(() =>
    workbench && (ovFeatures.value.length > 0 || ovScopeInfo.value.spans.length > 0) ? 26 : 0)

  /** 覆盖简图 4 层布局（Reads 泳道 → 双/单链覆盖微轨 → 元件/范围图谱轨 → 整百刻度轴 + 边界钉标） */
  function ovLayoutFor(laneCount: number) {
    const featH = ovFeatBandH.value
    const arrowTop = OV_TOP_PAD
    const arrowBlock = arrowTop + laneCount * (OV_ARROW_H + OV_LANE_GAP)
    if (workbench) {
      const readsH = arrowBlock + (featH > 0 ? 3 : 1)
      const covH = featH > 0 ? 8 : 6
      const ovCovY = readsH + Math.floor((covH - 4) / 2)
      const featTop = readsH + covH
      const axisTop = featTop + featH
      const axisH = featH > 0 ? 20 : 13
      const ovAxisY = axisTop + (featH > 0 ? 15 : 10)
      const ovH = axisTop + axisH
      const sepH = featH > 0 ? 5 : OV_SEP_H
      return { arrowTop, arrowBlock, readsH, covH, ovCovY, featTop, featH, axisTop, axisH, ovAxisY, ovH, sepH }
    }
    return {
      arrowTop: OV_TOP_PAD, arrowBlock, readsH: arrowBlock, covH: 8, ovCovY: arrowBlock + 6,
      featTop: arrowBlock + 14, featH: 0, axisTop: arrowBlock + 14, axisH: 0,
      ovAxisY: arrowBlock + 6, ovH: arrowBlock + 6 + 8, sepH: 0,
    }
  }

  /** 供外置左侧标牌列（.seqviz-gutter）与画布逐像素对齐的纵向高度指标 */
  const seqHeaderMetrics = computed(() => {
    const ov = ovLayoutFor(ovLaneCount.value)
    return {
      ovReadsCovH: ov.readsH + ov.covH,
      ovFeatH: ov.featH,
      ovAxisTotalH: ov.axisH + ov.sepH,
      ovTotalH: ov.ovH + ov.sepH,
      rulerH: RULER_BAND_H,
      aaH: aaRowHeight.value,
      refH: REF_TOP_PAD + SEQ_ROW_H + REF_BOT_GAP,
    }
  })

  const seqWrapH = computed(() => {
    seqLayoutTick.value
    const m = seqHeaderMetrics.value
    const strips = rowLayouts().reduce((s, L) => s + NAME_ROW_H + SEQ_ROW_H + L.stripH, 0)
    return m.ovTotalH + m.rulerH + m.aaH + SEQ_ROW_H + REF_BOT_GAP + strips + 8 + 18
  })
  const seqSpacerW = computed(() => (analysis.value?.reference_length ?? 0) * seqColW.value)

  /** 当前峰图 1-based 视野区间 [startBp, endBp]，供上方 MatchMap 绘制蓝色实时视野框 */
  const seqViewportRange = computed<[number, number] | null>(() => {
    seqLayoutTick.value
    const refLen = analysis.value?.reference_length ?? 0
    const cw = seqBox.value?.clientWidth ?? 0
    if (!refLen || cw <= 0) return null
    const colW = Math.max(1, seqColW.value)
    const s = Math.max(1, Math.floor(seqScrollX.value / colW) + 1)
    const e = Math.min(refLen, Math.ceil((seqScrollX.value + cw) / colW))
    return e >= s ? [s, e] : null
  })

  const selectedReadIdx = ref<number | null>(null)
  const seqColCache: Record<string, SeqCol[] | null> = {}

  function seqColsFor(readIndex: number): SeqCol[] | null {
    const aid = analysis.value?.analysis_id
    if (!aid) return null
    const key = traceKey(aid, readIndex)
    if (!(key in seqColCache)) {
      const r = analysis.value?.reads[readIndex]
      seqColCache[key] = r ? buildSeqCols(r, analysis.value?.reference_length ?? 0) : null
    }
    return seqColCache[key]
  }

  function resetSeqViz() {
    visibleReads.value = []
    traceStore.value = {}
    traceInFlight.clear()
    traceEpoch++
    seqTraceLoading.value = false
    selRefPos.value = null
    hoverRefPos.value = null
    flashRefPos.value = null
    selectedReadIdx.value = null
    seqInfo.value = ''
    hoverInfo.value = ''
    jumpInput.value = ''
    seqColW.value = 12
    traceGain.value = 1
    seqScrollX.value = 0
    for (const k of Object.keys(seqColCache)) delete seqColCache[k]
  }

  function stepTraceGain(delta: number) {
    const next = Math.max(0.5, Math.min(3, Math.round((traceGain.value + delta) * 4) / 4))
    if (next !== traceGain.value) {
      traceGain.value = next
      nextSeqDraw()
    }
  }

  const READ_COLORS = ['#6366F1', '#0EA5E9', '#10B981', '#F59E0B', '#EC4899', '#8B5CF6', '#14B8A6', '#64748B']
  function readColor(i: number): string {
    return READ_COLORS[i % READ_COLORS.length]
  }
  function hexA(hex: string, a: number): string {
    const n = parseInt(hex.slice(1), 16)
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`
  }

  async function loadSeqTrace(ri: number): Promise<ReadTrace | null> {
    if (!analysis.value) return null
    const aid = analysis.value.analysis_id
    const epoch = traceEpoch
    const key = traceKey(aid, ri)
    if (traceStore.value[key] !== undefined || traceInFlight.has(key)) {
      return traceStore.value[key] ?? null
    }
    const stale = () => epoch !== traceEpoch || analysis.value?.analysis_id !== aid
    traceInFlight.add(key)
    seqTraceLoading.value = true
    try {
      const t = await getReadTrace(aid, ri)
      if (stale()) return null
      traceStore.value = { ...traceStore.value, [key]: t ?? null }
      nextSeqDraw()
      return t ?? null
    } catch (e: any) {
      if (stale()) return null
      const read: any = analysis.value?.reads[ri]
      const label = read?.filename || read?.name || `第 ${ri + 1} 条 read`
      errorMsg.value = e.response?.data?.detail || `峰图加载失败（${label}）`
      return null
    } finally {
      if (epoch === traceEpoch) {
        traceInFlight.delete(key)
        seqTraceLoading.value = traceInFlight.size > 0
      }
    }
  }

  function ensureVisible(ri: number) {
    if (ri < 0 || isReadVisible(ri)) return false
    visibleReads.value.push(ri)
    return true
  }

  function isReadVisible(ri: number) {
    return visibleReads.value.includes(ri)
  }

  async function toggleRead(ri: number) {
    const i = visibleReads.value.indexOf(ri)
    if (i >= 0) {
      visibleReads.value.splice(i, 1)
      if (selectedReadIdx.value === ri) {
        selectedReadIdx.value = visibleReads.value.length
          ? visibleReads.value[visibleReads.value.length - 1] : null
      }
      nextSeqDraw()
      return
    }
    visibleReads.value.push(ri)
    selectedReadIdx.value = ri
    await loadSeqTrace(ri)
    nextSeqDraw()
    const read = analysis.value?.reads[ri]
    const wrap = seqBox.value
    if (read && wrap && wrap.clientWidth > 0) {
      const uL = seqScrollX.value / seqColW.value
      const uR = (seqScrollX.value + wrap.clientWidth) / seqColW.value
      if (!readOverlaps(read, uL, uR)) scrollToRefPos(read.ref_start, true)
    }
  }

  function safeScrollTo(left: number, smooth: boolean) {
    const wrap = seqBox.value
    if (!wrap) return
    try {
      wrap.scrollTo({ left, behavior: smooth ? 'smooth' : 'auto' })
    } catch {
      wrap.scrollLeft = left
    }
  }

  function flashRef(refPos: number) {
    flashRefPos.value = refPos
    if (flashTimer) clearTimeout(flashTimer)
    flashTimer = setTimeout(() => {
      flashRefPos.value = null
      nextSeqDraw()
    }, 1600)
  }

  function scrollToRefPos(refPos: number, flash = false) {
    const wrap = seqBox.value
    if (wrap) {
      const target = Math.max(0, (refPos - 0.5) * seqColW.value - wrap.clientWidth / 2)
      safeScrollTo(target, false)
    }
    if (flash) flashRef(refPos)
    nextSeqDraw()
  }

  const allAlignedShown = computed(() => {
    const aligned = (analysis.value?.reads ?? []).filter((r) => r.ref_end > 0)
    return aligned.length > 0 && aligned.every((r) => visibleReads.value.includes(r.index))
  })
  async function toggleAllReads() {
    const aligned = (analysis.value?.reads ?? []).filter((r) => r.ref_end > 0)
    if (!aligned.length) return
    if (allAlignedShown.value) {
      const keep = selectedReadIdx.value != null && visibleReads.value.includes(selectedReadIdx.value)
        ? selectedReadIdx.value : aligned[0].index
      visibleReads.value = [keep]
      selectedReadIdx.value = keep
      nextSeqDraw()
      return
    }
    for (const r of aligned) {
      ensureVisible(r.index)
      void loadSeqTrace(r.index)
    }
    if (selectedReadIdx.value == null) selectedReadIdx.value = aligned[0].index
    nextSeqDraw()
  }

  async function jumpToVariant(v: SequencingVariant) {
    if (!analysis.value) return
    const read = analysis.value.reads.find((r) => r.filename === (v.read || r.filename))
      || analysis.value.reads.find((r) => r.ref_end > 0 && readOverlaps(r, v.ref_pos, v.ref_pos))
      || analysis.value.reads[0]
    if (!read) return
    for (const ev of v.evidence_by_read || []) {
      const idx = analysis.value.reads.find((r) => r.filename === ev.read)?.index ?? -1
      if (ensureVisible(idx)) void loadSeqTrace(idx)
    }
    for (const r of analysis.value.reads) {
      if (r.ref_end > 0 && readOverlaps(r, v.ref_pos, v.ref_pos)) {
        if (ensureVisible(r.index)) void loadSeqTrace(r.index)
      }
    }
    if (ensureVisible(read.index)) await nextTick()
    selectedReadIdx.value = read.index
    await loadSeqTrace(read.index)
    selRefPos.value = v.ref_pos
    seqInfo.value = composeSeqInfo(v.ref_pos)
    seqBox.value?.scrollIntoView?.({ block: 'nearest' })
    scrollToRefPos(v.ref_pos, true)
  }

  function openReadInSeqviz(i: number) {
    const read = analysis.value?.reads[i]
    if (!read) return
    if (ensureVisible(i)) loadSeqTrace(i)
    selectedReadIdx.value = i
    seqBox.value?.scrollIntoView?.({ block: 'nearest' })
    scrollToRefPos(read.ref_start)
  }

  async function selectRead(ri: number, zoom = false) {
    const read = analysis.value?.reads[ri]
    if (!read || read.ref_end <= 0) return
    const first = selectedReadIdx.value !== ri
    selectedReadIdx.value = ri
    if (ensureVisible(ri)) loadSeqTrace(ri)
    seqInfo.value = `已选中 ${shortName(read.filename)}（${read.direction === '-' ? '←' : '→'} ${readSpanText(read)} · Q${read.mean_q}）${first ? '，峰图条带已切换到该引物' : ''}`
    const wrap = seqBox.value
    if (zoom && wrap && wrap.clientWidth > 0) {
      const [zs, ze] = readSegments(read).reduce((m, sg) => (sg[1] - sg[0] > m[1] - m[0] ? sg : m))
      const span = Math.max(1, ze - zs + 1)
      const avail = wrap.clientWidth - 24
      let nu = Math.min(28, avail / span)
      const fits = nu >= 6
      if (!fits) nu = 6
      nu = Math.round(nu * 100) / 100
      if (nu !== seqColW.value) seqColW.value = nu
      if (fits) {
        scrollToRefPos((zs + ze) / 2, true)
      } else {
        seqScrollX.value = Math.max(0, (zs - 1) * nu - 12)
        safeScrollTo(seqScrollX.value, false)
        flashRef(zs)
        nextSeqDraw()
      }
    }
    nextSeqDraw()
  }

  function rowLayouts(win?: { uLeft: number; uRight: number }) {
    const a = analysis.value
    if (!a) return []
    const cw = seqBox.value?.clientWidth ?? 0
    const colW = seqColW.value
    const uLeft = win ? win.uLeft : cw > 0 ? seqScrollX.value / colW : 0
    const uRight = win ? win.uRight
      : cw > 0 ? (seqScrollX.value + cw) / colW : a.reference_length
    const eligible = visibleReads.value
      .filter((ri) => {
        const r = a.reads[ri]
        return r && r.ref_end > 0 && readOverlaps(r, uLeft - 2, uRight + 2)
      })
      .sort((x, y) => a.reads[x].ref_start - a.reads[y].ref_start)
    const layouts: { ri: number; nameY: number; rowY: number; stripTop: number; stripH: number; baseline: number; rowTotalH: number }[] = []
    const m = seqHeaderMetrics.value
    let y0 = m.ovTotalH + m.rulerH + m.aaH + m.refH
    for (const ri of eligible) {
      const stripH = SEQ_STRIP_H + (selectedReadIdx.value === ri ? SEL_STRIP_EXTRA : 0)
      const rowY = y0 + NAME_ROW_H
      const stripTop = rowY + SEQ_ROW_H
      const rowTotalH = NAME_ROW_H + SEQ_ROW_H + stripH
      const baseline = stripTop + stripH - (workbench ? 8 : 10)
      layouts.push({ ri, nameY: y0, rowY, stripTop, stripH, baseline, rowTotalH })
      y0 += rowTotalH
    }
    return layouts
  }

  /** 响应式的当前视野可见行列表（供外置左侧标牌列与画布实时同步渲染） */
  const visibleRowLayouts = computed(() => {
    seqLayoutTick.value
    seqScrollX.value
    seqColW.value
    selectedReadIdx.value
    visibleReads.value.length
    return rowLayouts()
  })

  function jumpToRefPos() {
    const p = parseInt(jumpInput.value, 10)
    if (Number.isNaN(p) || !analysis.value) return
    if (p < 1 || p > analysis.value.reference_length) return
    selRefPos.value = p
    seqInfo.value = composeSeqInfo(p)
    scrollToRefPos(p, true)
  }

  function onSeqScroll() {
    seqScrollX.value = seqBox.value?.scrollLeft ?? 0
    nextSeqDraw()
  }

  function onSeqWheel(e: WheelEvent) {
    if (e.ctrlKey) {
      e.preventDefault()
      seqZoomAt(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.offsetX)
    } else {
      e.preventDefault()
      seqBox.value?.scrollBy?.({ left: e.deltaY })
      onSeqScroll()
    }
  }

  function seqZoomAt(f: number, anchorX?: number) {
    const old = seqColW.value
    const nu = Math.max(1, Math.min(28, Math.round(old * f * 100) / 100))
    if (nu === old) return
    if (anchorX != null) {
      const u = (seqScrollX.value + anchorX) / old
      seqColW.value = nu
      seqScrollX.value = Math.max(0, u * nu - anchorX)
      safeScrollTo(seqScrollX.value, false)
    } else {
      seqColW.value = nu
    }
    nextSeqDraw()
  }

  function seqZoom(f: number) {
    const wrap = seqBox.value
    seqZoomAt(f, wrap ? wrap.clientWidth / 2 : undefined)
  }

  function seqFit() {
    const wrap = seqBox.value
    if (!wrap || !analysis.value) return
    seqColW.value = Math.max(1, Math.min(28, Math.floor(wrap.clientWidth / analysis.value.reference_length)))
    safeScrollTo(0, false)
    nextSeqDraw()
  }

  /** 将全景导航条上的局部像素 x 映射为参考 bp 并居中滚动视野（蓝框拖拽扫览用） */
  function scrubOverviewToClientX(clientX: number) {
    const wrap = seqBox.value
    const a = analysis.value
    if (!wrap || !a) return
    const rect = wrap.getBoundingClientRect()
    const cw = wrap.clientWidth > 0 ? wrap.clientWidth : 1000
    const xLocal = Math.max(0, Math.min(cw, clientX - rect.left))
    const { lo: ovLo, hi: ovHi } = ovDomain.value
    const bp = ovLo + (xLocal / cw) * (ovHi - ovLo)
    const maxScroll = Math.max(0, a.reference_length * seqColW.value - cw)
    const nextLeft = Math.max(0, Math.min(maxScroll, (bp - 0.5) * seqColW.value - cw / 2))
    safeScrollTo(nextLeft, false)
    seqScrollX.value = nextLeft
    nextSeqDraw()
  }

  function onSeqMouseDown(e: MouseEvent) {
    const wrap = seqBox.value
    if (!wrap || e.button !== 0) return
    const rect = wrap.getBoundingClientRect()
    const y = e.clientY - rect.top
    const { ovH } = ovLayoutFor(ovLaneCount.value)
    dragStartX = e.clientX
    dragStartScroll = wrap.scrollLeft
    dragMovedPx = 0
    if (y < ovH) {
      dragMode = 'overview'
      isDragging.value = true
      return
    }
    dragMode = 'trace'
    isDragging.value = true
  }

  function onWindowMouseMove(e: MouseEvent) {
    if (!isDragging.value || !seqBox.value) return
    const dx = e.clientX - dragStartX
    dragMovedPx = Math.max(dragMovedPx, Math.abs(dx))
    if (dragMovedPx <= 3) return
    if (dragMode === 'overview') {
      scrubOverviewToClientX(e.clientX)
      return
    }
    const nextLeft = Math.max(0, dragStartScroll - dx)
    safeScrollTo(nextLeft, false)
    seqScrollX.value = nextLeft
    nextSeqDraw()
  }

  function onWindowMouseUp() {
    if (!isDragging.value) return
    isDragging.value = false
    dragMode = 'none'
    if (dragMovedPx > 4) suppressNextClick = true
  }

  function onSeqMouseMove(e: MouseEvent) {
    if (isDragging.value) {
      ovHoverInfo.value = null
      return
    }
    const wrap = seqBox.value
    const a = analysis.value
    if (!wrap || !a) return
    const rect = wrap.getBoundingClientRect()
    const xLocal = e.clientX - rect.left
    const y = e.clientY - rect.top
    const { ovTotalH } = seqHeaderMetrics.value
    if (y < ovTotalH) {
      if (hoverRefPos.value !== null) {
        hoverRefPos.value = null
        hoverInfo.value = ''
        nextSeqDraw()
      }
      if (workbench && wrap.clientWidth > 0 && xLocal >= 0 && xLocal <= wrap.clientWidth) {
        const { lo: ovLo, hi: ovHi } = ovDomain.value
        const bp = Math.min(Math.max(1, Math.round(ovLo + (xLocal / wrap.clientWidth) * (ovHi - ovLo))), a.reference_length)
        const hitFeat = [...ovFeatures.value].reverse().find((f) => bp >= f.start && bp <= f.end)
        const covReads = a.reads
          .filter((r) => r.ref_end > 0 && readOverlaps(r, bp, bp))
          .map((r) => `${r.direction === '-' ? '←' : '→'} ${shortName(r.filename)}`)
        let zone = '实测区'
        const sc = a.verdict?.scope
        if (sc?.declared) {
          const inR = (sc.ranges ?? []).some(([s, e2]) => bp >= s && bp <= e2)
          const inJ = (sc.junctions ?? []).some(([s, e2]) => bp >= s && bp <= e2)
          zone = inR ? '范围内' : inJ ? '接合区' : '范围外'
        }
        ovHoverInfo.value = {
          x: xLocal,
          y,
          bp,
          zone,
          feature: hitFeat ? `${hitFeat.name} (${hitFeat.type}, ${hitFeat.start}–${hitFeat.end})` : '',
          reads: covReads,
        }
      }
      return
    }
    if (ovHoverInfo.value) ovHoverInfo.value = null
    const x = xLocal + seqScrollX.value
    const refPos = Math.floor(x / seqColW.value) + 1
    if (refPos < 1 || refPos > a.reference_length) {
      if (hoverRefPos.value !== null) {
        hoverRefPos.value = null
        hoverInfo.value = ''
        nextSeqDraw()
      }
      return
    }
    if (hoverRefPos.value !== refPos) {
      hoverRefPos.value = refPos
      hoverInfo.value = composeSeqInfo(refPos)
      nextSeqDraw()
    }
  }

  function onSeqMouseLeave() {
    if (ovHoverInfo.value) ovHoverInfo.value = null
    if (hoverRefPos.value !== null || hoverInfo.value) {
      hoverRefPos.value = null
      hoverInfo.value = ''
      nextSeqDraw()
    }
  }

  function onSeqClick(e: MouseEvent) {
    if (suppressNextClick) {
      suppressNextClick = false
      return
    }
    const wrap = seqBox.value
    const a = analysis.value
    if (!wrap || !a) return
    const rect = wrap.getBoundingClientRect()
    const y = e.clientY - rect.top
    const ov = ovLayoutFor(ovLaneCount.value)
    const { ovTotalH } = seqHeaderMetrics.value

    if (y < ovTotalH) {
      const cw = wrap.clientWidth > 0 ? wrap.clientWidth : 1000
      const xLocal = e.clientX - rect.left
      const { lo: ovLo, hi: ovHi } = ovDomain.value
      const refPos = Math.min(Math.max(1, Math.round(ovLo + (xLocal / cw) * (ovHi - ovLo))),
        a.reference_length)
      // 工作台模式下点击第 3 层「元件 / 范围」轨：命中元件直跳该元件起点，否则跳到点击位点
      if (workbench && ov.featH > 0 && y >= ov.featTop && y < ov.axisTop) {
        const hitFeat = [...ovFeatures.value].reverse().find((f) => refPos >= f.start && refPos <= f.end)
        const target = hitFeat ? hitFeat.start : refPos
        selRefPos.value = target
        seqInfo.value = composeSeqInfo(target)
        scrollToRefPos(target, true)
        return
      }
      // 点击覆盖微轨或刻度轴：仅跳转位点不改缩放
      if (workbench && y >= ov.readsH) {
        selRefPos.value = refPos
        seqInfo.value = composeSeqInfo(refPos)
        scrollToRefPos(refPos, true)
        return
      }
      const { lanes } = ovLanes.value
      const lane = Math.floor((y - ov.arrowTop) / (OV_ARROW_H + OV_LANE_GAP))
      let hit = -1
      if (lane >= 0 && lane < lanes.length) {
        let best = Infinity
        for (const i of lanes[lane]) {
          for (const [rs, re] of readSegments(a.reads[i])) {
            if (refPos < rs - 1 || refPos > re + 1) continue
            const d = refPos < rs ? rs - refPos : refPos > re ? refPos - re : 0
            if (d < best) { best = d; hit = i }
          }
        }
      }
      if (hit >= 0) {
        selectRead(hit, true)
      } else {
        selRefPos.value = refPos
        seqInfo.value = composeSeqInfo(refPos)
        scrollToRefPos(refPos, true)
      }
      return
    }

    for (const L of rowLayouts()) {
      if (y >= L.nameY && y < L.stripTop + L.stripH) {
        if (selectedReadIdx.value !== L.ri) selectedReadIdx.value = L.ri
        break
      }
    }
    const x = e.clientX - rect.left + seqScrollX.value
    const refPos = Math.floor(x / seqColW.value) + 1
    if (refPos < 1 || refPos > a.reference_length) return
    selRefPos.value = refPos
    seqInfo.value = composeSeqInfo(refPos)
    nextSeqDraw()
  }

  function zoneOfReadPos(read: SequencingAnalysis['reads'][number], origIdx: number): SeqInspectorRead['zone'] {
    const rz = read.reliable_zone
    if (!rz || origIdx < 0) return 'unknown'
    if (rz.start > rz.end) return 'none'
    const p1 = origIdx + 1
    if (p1 < rz.start) return 'front'
    if (p1 > rz.end) return 'tail'
    return 'in'
  }

  /** 将混合峰次碱基折算到参考链口径（反向 read 取互补，与波形颜色一致） */
  function refStrandSecondary(sec: string, direction: string): string {
    const up = (sec || '').toUpperCase()
    return direction === '-' ? (COMP_BASE[up] ?? up) : up
  }

  /** 结构化底部仪器读数：供工作台底栏渲染彩色芯片，同时保持纯文本 composeSeqInfo 完全兼容 */
  function buildInspectorData(refPos: number): SeqInspectorData | null {
    const a = analysis.value
    if (!a || refPos < 1 || refPos > a.reference_length) return null
    let refBase: string | null = null
    const hitCds = cdsFeatures.value.find((f) => refPos >= f.start && refPos <= f.end)
    const cds = hitCds ? {
      name: hitCds.name,
      cPos: hitCds.strand === '-' ? (hitCds.end - refPos + 1) : (refPos - hitCds.start + 1),
      aaIdx: Math.floor(((hitCds.strand === '-' ? (hitCds.end - refPos + 1) : (refPos - hitCds.start + 1)) - 1) / 3) + 1,
    } : null
    const reads: SeqInspectorRead[] = []
    for (const ri of visibleReads.value) {
      const cols = seqColsFor(ri)
      const read = a.reads[ri]
      if (!cols || !read) continue
      const hit = cols.find((c) => c.refPos === refPos && c.read !== '-')
      if (hit && !refBase && hit.ref !== '-') refBase = hit.ref
      if (hit) {
        const md = (read.mixed_detail || []).find((d) => d.pos - 1 === hit.origIdx)
        reads.push({
          ri,
          filename: read.filename,
          short: shortName(read.filename),
          direction: read.direction === '-' ? '-' : '+',
          color: readColor(ri),
          calledBase: hit.read,
          refBase: hit.ref !== '-' ? hit.ref : null,
          mismatch: hit.mm,
          q: hit.q > 0 ? hit.q : null,
          readPos: hit.origIdx >= 0 ? hit.origIdx + 1 : null,
          zone: zoneOfReadPos(read, hit.origIdx),
          secondaryBase: md ? refStrandSecondary(md.secondary_base, read.direction) : null,
          secondaryPct: md ? Math.round((md.ratio / (1 + md.ratio)) * 100) : null,
          insertionNearby: false,
        })
      } else {
        const insHere = cols.some((c) => c.ins && Math.floor(c.xu) + 1 === refPos)
        reads.push({
          ri,
          filename: read.filename,
          short: shortName(read.filename),
          direction: read.direction === '-' ? '-' : '+',
          color: readColor(ri),
          calledBase: null,
          refBase: null,
          mismatch: false,
          q: null,
          readPos: null,
          zone: 'unknown',
          secondaryBase: null,
          secondaryPct: null,
          insertionNearby: insHere,
        })
      }
    }
    const v = a.variants.find((x) => x.ref_pos === refPos)
    const variantText = v
      ? `${v.ref_base}→${v.alt_base}（${(v.features || []).map((f) => f.name).join('、') || '非编码区'}${v.aa_change ? '，' + v.aa_change : ''}）`
      : null
    if (!refBase && v?.ref_base) refBase = v.ref_base
    return { refPos, refBase, cds, reads, variantText }
  }

  const activeInspector = computed<SeqInspectorData | null>(() => {
    const p = hoverRefPos.value ?? selRefPos.value
    if (p == null) return null
    visibleReads.value.length
    return buildInspectorData(p)
  })

  function composeSeqInfo(refPos: number): string {
    const a = analysis.value
    if (!a) return ''
    const parts: string[] = [`参考位置 ${refPos}`]
    const hitCds = cdsFeatures.value.find((f) => refPos >= f.start && refPos <= f.end)
    if (hitCds) {
      const cPos = hitCds.strand === '-' ? (hitCds.end - refPos + 1) : (refPos - hitCds.start + 1)
      const aaIdx = Math.floor((cPos - 1) / 3) + 1
      parts.push(`${hitCds.name} c.${cPos} (aa ${aaIdx})`)
    }
    for (const ri of visibleReads.value) {
      const cols = seqColsFor(ri)
      const read = a.reads[ri]
      if (!cols || !read) continue
      const hit = cols.find((c) => c.refPos === refPos && c.read !== '-')
      if (hit) {
        let s = `${shortName(read.filename)} ${hit.read}（Q${hit.q || '?'}`
        const md = (read.mixed_detail || []).find((d) => d.pos - 1 === hit.origIdx)
        if (md) {
          const sec = refStrandSecondary(md.secondary_base, read.direction)
          s += `，双峰：次峰 ${sec} 占 ${Math.round((md.ratio / (1 + md.ratio)) * 100)}%`
        }
        s += '）'
        parts.push(s)
      } else {
        const insHere = cols.some((c) => c.ins && Math.floor(c.xu) + 1 === refPos)
        parts.push(`${shortName(read.filename)} 未覆盖${insHere ? '（此处 read 有插入碱基）' : ''}`)
      }
    }
    const v = a.variants.find((x) => x.ref_pos === refPos)
    if (v) {
      const feats = (v.features || []).map((f) => f.name).join('、')
      parts.push(`差异：${v.ref_base}→${v.alt_base}（${feats || '非编码区'}${v.aa_change ? '，' + v.aa_change : ''}）`)
    }
    return parts.join(' · ')
  }

  // ==================== 融合视图绘制 ====================
  function nextSeqDraw() {
    cancelAnimationFrame(seqRaf)
    seqRaf = requestAnimationFrame(drawSeq)
  }

  function seqX(xu: number): number {
    return xu * seqColW.value - seqScrollX.value
  }

  /** 峰图采样窗：可见列的 apex 与邻峰中点围成本碱基区间；以 P96 峰高抗单点尖峰定标 */
  function buildTraceWins(
    trace: ReadTrace, cols: SeqCol[], uLeft: number, uRight: number,
  ): { wins: { ci: number; lo: number; hi: number; apex: number }[]; scaleV: number } {
    const pk = trace.peak_indices || []
    const trim = trace.trim_start ?? 0
    const wins: { ci: number; lo: number; hi: number; apex: number }[] = []
    const colPeaks: number[] = []
    let maxV = 1
    const ch = trace.channels as Record<string, number[]>
    for (let ci = 0; ci < cols.length; ci++) {
      const c = cols[ci]
      if (c.origIdx < 0) continue
      if (c.xu < uLeft - 2 || c.xu > uRight + 2) continue
      const iRaw = trim + c.origIdx
      const apex = pk[iRaw]
      if (apex == null || apex < 0) continue
      const prevRaw = iRaw > 0 ? pk[iRaw - 1] : null
      const nextRaw = iRaw + 1 < pk.length ? pk[iRaw + 1] : null
      const lo = prevRaw != null ? Math.round((prevRaw + apex) / 2) : Math.max(0, apex - 5)
      const hi = nextRaw != null ? Math.round((apex + nextRaw) / 2) : apex + 5
      wins.push({ ci, lo, hi, apex })
      let colMax = 0
      for (const b of ['A', 'T', 'G', 'C']) {
        const arr = ch[b]
        if (!arr) continue
        for (let s = lo; s <= hi; s++) {
          const val = arr[s] ?? 0
          if (val > colMax) colMax = val
          if (val > maxV) maxV = val
        }
      }
      if (colMax > 0) colPeaks.push(colMax)
    }
    let scaleV = maxV
    if (colPeaks.length >= 8) {
      colPeaks.sort((a, b) => a - b)
      const p96 = colPeaks[Math.min(colPeaks.length - 1, Math.floor(colPeaks.length * 0.96))]
      scaleV = Math.max(p96 * 1.06, maxV * 0.35, 1)
    }
    return { wins, scaleV }
  }

  /** 单条 read 的峰图条带：反向 read 自动按参考链互补换色（A↔T、C↔G）并左右镜像采样窗 */
  function drawSeqTrace(
    ctx: CanvasRenderingContext2D, t: ReadTrace, cols: SeqCol[],
    wins: { ci: number; lo: number; hi: number; apex: number }[],
    scaleV: number, top: number, baseline: number,
    isReverse: boolean,
    lineWidth = 1.6,
  ) {
    const ch = t.channels as Record<string, number[]>
    const denom = Math.max(1, scaleV / traceGain.value)
    const spanH = Math.max(4, baseline - top)

    ctx.save()
    ctx.beginPath()
    ctx.rect(0, top - 1, ctx.canvas.width, spanH + 3)
    ctx.clip()

    for (const b of ['G', 'T', 'C', 'A']) {
      const srcKey = resolveTraceChannel(b, isReverse)
      const arr = ch[srcKey]
      if (!arr) continue
      ctx.beginPath()
      ctx.strokeStyle = CHANNEL_COLORS[b]
      ctx.lineWidth = lineWidth
      ctx.lineCap = 'round'
      ctx.lineJoin = 'round'
      let started = false
      let lastXu = -Infinity
      for (const w of wins) {
        const c = cols[w.ci]
        if (c.xu < lastXu) started = false
        lastXu = c.xu
        let prevXu = w.ci > 0 ? cols[w.ci - 1].xu : c.xu - 1
        let nextXu = w.ci + 1 < cols.length ? cols[w.ci + 1].xu : c.xu + 1
        if (prevXu > c.xu) prevXu = c.xu - 1
        if (nextXu < c.xu) nextXu = c.xu + 1
        const xL = seqX((c.xu + prevXu) / 2)
        const xR = seqX((c.xu + nextXu) / 2)
        const xc = seqX(c.xu)
        const loN = Math.max(0, w.lo), hiN = Math.min(arr.length - 1, w.hi)
        if (isReverse) {
          // 反向 read：屏幕上从左到右对应原始电泳 hi → apex → lo，保证跨碱基边界连续无锯齿
          for (let s = hiN; s >= loN; s--) {
            const v = arr[s]
            if (v == null) continue
            const x = s >= w.apex
              ? xL + (xc - xL) * (w.hi === w.apex ? 1 : (w.hi - s) / Math.max(1, w.hi - w.apex))
              : xc + (xR - xc) * (w.apex === w.lo ? 1 : (w.apex - s) / Math.max(1, w.apex - w.lo))
            const y = baseline - spanH * Math.min(1, v / denom)
            if (!started) { ctx.moveTo(x, y); started = true } else ctx.lineTo(x, y)
          }
        } else {
          for (let s = loN; s <= hiN; s++) {
            const v = arr[s]
            if (v == null) continue
            const x = s <= w.apex
              ? xL + (xc - xL) * (w.apex === w.lo ? 1 : (s - w.lo) / Math.max(1, w.apex - w.lo))
              : xc + (xR - xc) * (w.hi === w.apex ? 1 : (s - w.apex) / Math.max(1, w.hi - w.apex))
            const y = baseline - spanH * Math.min(1, v / denom)
            if (!started) { ctx.moveTo(x, y); started = true } else ctx.lineTo(x, y)
          }
        }
      }
      ctx.stroke()
    }
    ctx.restore()
  }

  /** 计算 read 在参考坐标系下不可信区（首端/尾端）的区间段，供峰图条带与全景简图共用 */
  function untrustedRefSpans(
    read: SequencingAnalysis['reads'][number], cols: SeqCol[],
  ): { lo: number; hi: number; side: 'front' | 'tail' | 'all' }[] {
    const rz = read.reliable_zone
    if (!rz) return []
    const spans: { lo: number; hi: number; side: 'front' | 'tail' | 'all' }[] = []
    let cur: { lo: number; hi: number; side: 'front' | 'tail' | 'all' } | null = null
    for (const c of cols) {
      if (c.origIdx < 0) continue
      const p1 = c.origIdx + 1
      let side: 'front' | 'tail' | 'all' | null = null
      if (rz.start > rz.end) side = 'all'
      else if (p1 < rz.start) side = 'front'
      else if (p1 > rz.end) side = 'tail'
      if (!side) {
        if (cur) { spans.push(cur); cur = null }
        continue
      }
      if (cur && cur.side === side && c.xu >= cur.hi && c.xu - cur.hi <= 2.5) {
        cur.hi = c.xu
      } else {
        if (cur) spans.push(cur)
        cur = { lo: c.xu, hi: c.xu, side }
      }
    }
    if (cur) spans.push(cur)
    return spans
  }

  let diagPatternCache: CanvasPattern | null = null
  function getDiagPattern(ctx: CanvasRenderingContext2D): CanvasPattern | string {
    if (diagPatternCache) return diagPatternCache
    try {
      const pc = document.createElement('canvas')
      pc.width = 8
      pc.height = 8
      const pctx = pc.getContext?.('2d')
      if (!pctx) return 'rgba(148,163,184,0.14)'
      pctx.fillStyle = 'rgba(148,163,184,0.10)'
      pctx.fillRect(0, 0, 8, 8)
      pctx.strokeStyle = 'rgba(148,163,184,0.22)'
      pctx.lineWidth = 1
      pctx.beginPath()
      pctx.moveTo(0, 8); pctx.lineTo(8, 0)
      pctx.stroke()
      diagPatternCache = ctx.createPattern(pc, 'repeat')
      return diagPatternCache || 'rgba(148,163,184,0.14)'
    } catch {
      return 'rgba(148,163,184,0.14)'
    }
  }

  function roundedRectPath(
    ctx: CanvasRenderingContext2D, x: number, y: number, w2: number, h2: number, r: number,
  ) {
    const rr = Math.min(r, w2 / 2, h2 / 2)
    ctx.beginPath()
    ctx.moveTo(x + rr, y)
    ctx.lineTo(x + w2 - rr, y)
    ctx.quadraticCurveTo(x + w2, y, x + w2, y + rr)
    ctx.lineTo(x + w2, y + h2 - rr)
    ctx.quadraticCurveTo(x + w2, y + h2, x + w2 - rr, y + h2)
    ctx.lineTo(x + rr, y + h2)
    ctx.quadraticCurveTo(x, y + h2, x, y + h2 - rr)
    ctx.lineTo(x, y + rr)
    ctx.quadraticCurveTo(x, y, x + rr, y)
    ctx.closePath()
  }

  /** 扫描线计算覆盖深度分段：区分 1× 单链（浅绿）与 ≥2× 双链（深绿） */
  function coverageDepthSpans(reads: SequencingAnalysis['reads']): { s: number; e: number; depth: number }[] {
    const evs: [number, number][] = []
    for (const r of reads) {
      for (const [s, e] of readSegments(r)) {
        if (e >= s) { evs.push([s, 1]); evs.push([e + 1, -1]) }
      }
    }
    if (!evs.length) return []
    evs.sort((a, b) => a[0] - b[0] || a[1] - b[1])
    const out: { s: number; e: number; depth: number }[] = []
    let cur = 0
    let prev = evs[0][0]
    let i = 0
    while (i < evs.length) {
      const pos = evs[i][0]
      if (cur > 0 && pos > prev) {
        const last = out[out.length - 1]
        const bucket = cur >= 2 ? 2 : 1
        if (last && last.depth === bucket && last.e + 1 === prev) last.e = pos - 1
        else out.push({ s: prev, e: pos - 1, depth: bucket })
      }
      while (i < evs.length && evs[i][0] === pos) { cur += evs[i][1]; i++ }
      prev = pos
    }
    return out
  }

  function drawSeq() {
    const canvas = seqCanvas.value
    const wrap = seqBox.value
    if (!canvas || !wrap) return
    const ctx = typeof canvas.getContext === 'function' ? canvas.getContext('2d') : null
    if (!ctx) return
    const a = analysis.value
    if (!a) return
    const dpr = window.devicePixelRatio || 1
    const w = wrap.clientWidth
    const h = wrap.clientHeight
    canvas.width = Math.max(1, Math.round(w * dpr))
    canvas.height = Math.max(1, Math.round(h * dpr))
    canvas.style.width = `${w}px`
    canvas.style.height = `${h}px`
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, w, h)

    const colW = seqColW.value
    const uLeft = seqScrollX.value / colW
    const uRight = (seqScrollX.value + w) / colW
    const ov = ovLayoutFor(ovLaneCount.value)
    const m = seqHeaderMetrics.value
    const rulerTop = m.ovTotalH
    const rulerBottom = rulerTop + m.rulerH
    const aaH = m.aaH
    const aaRowY = rulerBottom
    const refRowY = rulerBottom + aaH + REF_TOP_PAD
    const { lo: ovLo, hi: ovHi } = ovDomain.value
    const ovX = (bp: number) => ((bp - ovLo) / Math.max(1, ovHi - ovLo)) * w
    const sel = selectedReadIdx.value
    const scopeInfo = ovScopeInfo.value
    const ovSpans = workbench ? scopeInfo.spans : []

    // ==================== 0) 4 层全景导航区 ====================
    // 层序（自上而下）：① 测序 Reads 泳道 → ② 双/单链覆盖微轨 → ③ 元件 / 范围图谱轨 → ④ 整百刻度轴 + 边界钉标
    ctx.fillStyle = '#FAFBFC'
    ctx.fillRect(0, 0, w, ov.readsH + ov.covH)
    if (ov.featH > 0) {
      ctx.fillStyle = '#F8FAFC'
      ctx.fillRect(0, ov.featTop, w, ov.featH)
    }
    ctx.fillStyle = '#F8FAFC'
    ctx.fillRect(0, ov.axisTop, w, ov.axisH)

    // 范围外柔和斜纹压暗 + 接合区淡紫底（贯穿 ①~③ 层，范围内纯净亮白，一眼分明）
    if (workbench && scopeInfo.hasSubScope) {
      const scopeRanges = ovSpans.filter((s) => s.kind === 'scope').sort((x, y) => x.start - y.start)
      const maskH = ov.axisTop
      ctx.fillStyle = getDiagPattern(ctx)
      let cursorX = 0
      for (const sp of scopeRanges) {
        const sx1 = Math.max(0, Math.min(w, ovX(sp.start - 1)))
        const sx2 = Math.max(0, Math.min(w, ovX(sp.end)))
        if (sx1 > cursorX) ctx.fillRect(cursorX, 0, sx1 - cursorX, maskH)
        cursorX = Math.max(cursorX, sx2)
      }
      if (cursorX < w) ctx.fillRect(cursorX, 0, w - cursorX, maskH)
      // 接合区浅紫边带
      for (const sp of ovSpans) {
        if (sp.kind !== 'junction') continue
        const jx1 = Math.max(0, ovX(sp.start - 1))
        const jx2 = Math.min(w, ovX(sp.end))
        if (jx2 <= jx1) continue
        ctx.fillStyle = 'rgba(139,92,246,0.11)'
        ctx.fillRect(jx1, 0, jx2 - jx1, maskH)
        ctx.strokeStyle = 'rgba(124,58,237,0.38)'
        ctx.lineWidth = 1
        ctx.setLineDash([2, 2])
        ctx.beginPath()
        ctx.moveTo(jx1, 0); ctx.lineTo(jx1, maskH)
        ctx.moveTo(jx2, 0); ctx.lineTo(jx2, maskH)
        ctx.stroke()
        ctx.setLineDash([])
      }
      // 范围内纯净高亮底
      ctx.fillStyle = 'rgba(255,255,255,0.82)'
      for (const sp of scopeRanges) {
        const sx1 = Math.max(0, ovX(sp.start - 1))
        const sx2 = Math.min(w, ovX(sp.end))
        if (sx2 > sx1) ctx.fillRect(sx1, 0, sx2 - sx1, ov.readsH + ov.covH)
      }
    }

    // 0a) 第 1 层：测序 Reads 泳道箭头（真实可信区首尾淡罩 + 高对比双峰/错配竖线）
    const UNTRUST_FALLBACK = 20
    for (let i = 0; i < a.reads.length; i++) {
      const read = a.reads[i]
      const lane = ovLanes.value.laneOf[i]
      if (lane < 0) continue
      const isSel = sel === i
      const y = ov.arrowTop + lane * (OV_ARROW_H + OV_LANE_GAP) + (isSel ? -0.5 : 0)
      const ah = OV_ARROW_H + (isSel ? 1 : 0)
      const vis = isReadVisible(i)
      const fwd = read.direction !== '-'
      const rc = readColor(i)
      const segs = readSegments(read)
      const ocols = seqColsFor(i)
      const utSpans = ocols ? untrustedRefSpans(read, ocols) : []
      segs.forEach(([ss, se], k) => {
        const isFirst = k === 0
        const isLast = k === segs.length - 1
        const x1 = ovX(ss - 1)
        const x2 = ovX(se)
        const bw = Math.max(x2 - x1, 4)
        const inView = se >= uLeft && ss <= uRight
        const withHead = fwd ? isLast : isFirst
        const head = withHead ? Math.min(11, Math.max(6, bw * 0.09)) : 0
        ctx.beginPath()
        if (fwd) {
          ctx.moveTo(x1, y); ctx.lineTo(x1 + bw - head, y); ctx.lineTo(x1 + bw, y + ah / 2)
          ctx.lineTo(x1 + bw - head, y + ah); ctx.lineTo(x1, y + ah)
        } else {
          ctx.moveTo(x1 + bw, y); ctx.lineTo(x1 + head, y); ctx.lineTo(x1, y + ah / 2)
          ctx.lineTo(x1 + head, y + ah); ctx.lineTo(x1 + bw, y + ah)
        }
        ctx.closePath()
        ctx.fillStyle = isSel ? rc
          : vis ? (inView ? hexA(rc, 0.9) : hexA(rc, 0.56))
          : (inView ? hexA(rc, 0.42) : hexA(rc, 0.25))
        ctx.fill()
        if (isSel) { ctx.strokeStyle = 'rgba(15,23,42,0.52)'; ctx.lineWidth = 1.2; ctx.stroke() }
        ctx.save()
        ctx.clip()
        ctx.fillStyle = 'rgba(255,255,255,0.42)'
        if (utSpans.length) {
          for (const sp of utSpans) {
            const ux1 = ovX(sp.lo - 0.5)
            const ux2 = ovX(sp.hi + 0.5)
            if (ux2 > x1 && ux1 < x1 + bw) {
              ctx.fillRect(Math.max(x1, ux1), y, Math.min(x1 + bw, ux2) - Math.max(x1, ux1), ah)
            }
          }
        } else {
          if (isFirst) {
            const eL = ovX(ss - 1 + UNTRUST_FALLBACK)
            if (eL > x1) ctx.fillRect(x1, y, eL - x1, ah)
          }
          if (isLast) {
            const eR = ovX(se - UNTRUST_FALLBACK)
            if (eR < x1 + bw) ctx.fillRect(eR, y, x1 + bw - eR, ah)
          }
        }
        // 双峰琥珀刻度
        ctx.fillStyle = '#F59E0B'
        if (ocols) {
          for (const d of read.mixed_detail || []) {
            const c = ocols.find((cc) => cc.origIdx === d.pos - 1)
            if (!c || c.ref === '-') continue
            const x = ovX(c.xu)
            if (x >= x1 - 2 && x <= x1 + bw + 2) ctx.fillRect(x - 1, y, 2.2, ah)
          }
        }
        ctx.restore()
        const longest = segs.every(([s2, e2]) => e2 - s2 <= se - ss)
        if (bw >= 56 && longest) {
          ctx.font = '600 9.5px Consolas, monospace'
          ctx.textAlign = 'center'
          ctx.fillStyle = 'rgba(255,255,255,0.96)'
          ctx.fillText(`${fwd ? '→' : '←'} ${shortName(read.filename)}`, (x1 + x2) / 2, y + ah - 4.8, bw - Math.max(head, 7) - 10)
        }
      })
    }

    // 0b) 第 2 层：双链（深绿）vs 单链（浅绿）分级覆盖微轨 + 变异刻度点
    ctx.fillStyle = '#E2E8F0'
    ctx.fillRect(0, ov.ovCovY + 1, w, 2)
    const depthSpans = workbench ? coverageDepthSpans(a.reads) : []
    if (depthSpans.length) {
      for (const ds of depthSpans) {
        ctx.fillStyle = ds.depth >= 2 ? '#16A34A' : '#86EFAC'
        ctx.fillRect(ovX(ds.s - 1), ov.ovCovY, Math.max(1.5, ovX(ds.e) - ovX(ds.s - 1)), 4)
      }
    } else {
      ctx.fillStyle = 'rgba(22,163,74,0.85)'
      for (const [s, e] of a.coverage_ranges ?? []) {
        ctx.fillRect(ovX(s - 1), ov.ovCovY, Math.max(1.5, ovX(e) - ovX(s - 1)), 4)
      }
    }
    for (const v of a.variants) {
      ctx.fillStyle = variantColor(v)
      ctx.fillRect(ovX(v.ref_pos - 0.5) - 1.2, ov.ovCovY - 1.5, 2.6, 7)
    }

    // 0c) 第 3 层：独立「元件 / 范围」图谱轨（位于 Reads 与覆盖条下方；CDS 定向宽箭头 + RBS/标签/终止子圆角块）
    if (workbench && ov.featH > 0) {
      ctx.strokeStyle = '#E2E8F0'
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(0, ov.featTop + 0.5)
      ctx.lineTo(w, ov.featTop + 0.5)
      ctx.stroke()

      const feats = ovFeatures.value
      for (const f of feats) {
        const x1 = Math.max(0, ovX(f.start - 1))
        const x2 = Math.min(w, ovX(f.end))
        const bw = Math.max(5, x2 - x1)
        const isOutFeat = scopeInfo.hasSubScope && !f.isTarget
        const fh = f.isTarget ? 18 : f.isCds ? 16 : 14
        const fy = ov.featTop + Math.round((ov.featH - fh) / 2)
        ctx.save()
        ctx.globalAlpha = isOutFeat ? 0.6 : 1
        if (f.isCds) {
          const head = Math.min(11, Math.max(5, bw * 0.12))
          const isRevCds = f.strand === '-'
          ctx.beginPath()
          if (isRevCds) {
            ctx.moveTo(x1 + bw, fy); ctx.lineTo(x1 + head, fy); ctx.lineTo(x1, fy + fh / 2)
            ctx.lineTo(x1 + head, fy + fh); ctx.lineTo(x1 + bw, fy + fh)
          } else {
            ctx.moveTo(x1, fy); ctx.lineTo(x1 + bw - head, fy); ctx.lineTo(x1 + bw, fy + fh / 2)
            ctx.lineTo(x1 + bw - head, fy + fh); ctx.lineTo(x1, fy + fh)
          }
          ctx.closePath()
          ctx.fillStyle = f.color
          ctx.fill()
          if (f.isTarget) { ctx.strokeStyle = '#312E81'; ctx.lineWidth = 1.2; ctx.stroke() }
          if (bw >= 56) {
            ctx.font = '700 9.5px Consolas, monospace'
            ctx.fillStyle = '#FFFFFF'
            ctx.textAlign = 'center'
            const aaLen = Math.floor((f.end - f.start + 1) / 3)
            const label = bw >= 165 ? `${f.name} (${f.start}–${f.end} · ${aaLen} aa)` : f.name
            ctx.fillText(label, x1 + (isRevCds ? head / 2 : -head / 2) + bw / 2, fy + fh - 5, bw - head - 8)
          }
        } else {
          roundedRectPath(ctx, x1, fy, bw, fh, 3)
          ctx.fillStyle = f.bg
          ctx.fill()
          ctx.strokeStyle = f.color
          ctx.lineWidth = 1
          ctx.stroke()
          if (bw >= 20) {
            ctx.font = '600 9px Consolas, monospace'
            ctx.fillStyle = f.color
            ctx.textAlign = 'center'
            ctx.fillText(f.name, x1 + bw / 2, fy + fh - 3.5, bw - 4)
          }
        }
        ctx.restore()
      }

      // 若声明了无对应特征的自定义数字区间，也清晰画出靛蓝范围框
      if (!feats.some((f) => f.isTarget) && scopeInfo.hasSubScope) {
        for (const sp of ovSpans) {
          if (sp.kind !== 'scope') continue
          const x1 = Math.max(0, ovX(sp.start - 1))
          const x2 = Math.min(w, ovX(sp.end))
          const bw = Math.max(8, x2 - x1)
          const fy = ov.featTop + 5
          roundedRectPath(ctx, x1, fy, bw, 16, 4)
          ctx.fillStyle = 'rgba(79,70,229,0.16)'
          ctx.fill()
          ctx.strokeStyle = '#4F46E5'
          ctx.lineWidth = 1.2
          ctx.stroke()
          if (bw >= 50) {
            ctx.font = '700 9.5px Consolas, monospace'
            ctx.fillStyle = '#3730A3'
            ctx.textAlign = 'center'
            ctx.fillText(sp.label, x1 + bw / 2, fy + 11.5, bw - 8)
          }
        }
      }
    }

    // 0d) 范围 / CDS 精确边界贯穿竖直虚线（贯穿 ①~③ 层，一目了然对齐 Reads 与元件起止）
    if (workbench && scopeInfo.boundaries.length) {
      ctx.save()
      ctx.setLineDash([3, 2])
      for (const b of scopeInfo.boundaries) {
        const bx = ovX(b.edge === 'start' ? b.bp - 1 : b.bp)
        if (bx <= 0 || bx >= w) continue
        ctx.strokeStyle = b.kind === 'scope' ? 'rgba(79,70,229,0.82)' : 'rgba(59,130,246,0.58)'
        ctx.lineWidth = b.kind === 'scope' ? 1.4 : 1.1
        ctx.beginPath()
        ctx.moveTo(bx, 0)
        ctx.lineTo(bx, ov.axisTop + 2)
        ctx.stroke()
      }
      ctx.restore()
    }

    // 0e) 可拖拽蓝色视野框：严格收口在 ① Reads + ② 覆盖微轨高度内（不遮挡元件名和底部刻度！）
    const vx1 = Math.max(0, ovX(uLeft))
    const vx2 = Math.min(w, ovX(uRight))
    const vbw = Math.max(10, vx2 - vx1)
    const lensTop = 2
    const lensH = workbench ? (ov.readsH + ov.covH - 3) : (ov.ovH - 5)
    ctx.fillStyle = 'rgba(37,99,235,0.14)'
    ctx.fillRect(vx1, lensTop, vbw, lensH)
    ctx.strokeStyle = '#2563EB'
    ctx.lineWidth = 1.5
    ctx.strokeRect(vx1 + 0.75, lensTop + 0.75, Math.max(8.5, vbw - 1.5), lensH - 1.5)
    ctx.fillStyle = '#2563EB'
    const midY = lensTop + lensH / 2
    ctx.fillRect(vx1 - 1.2, midY - 5, 2.6, 10)
    ctx.fillRect(vx1 + vbw - 1.4, midY - 5, 2.6, 10)

    // 0f) 第 4 层：规范整百刻度轴 + 范围/CDS 起止靛蓝坐标钉标（自动避让防撞字）
    if (workbench) {
      ctx.strokeStyle = '#E2E8F0'
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(0, ov.axisTop + 0.5)
      ctx.lineTo(w, ov.axisTop + 0.5)
      ctx.stroke()

      const ovSpan = Math.max(1, ovHi - ovLo)
      const roundSteps = [20, 50, 100, 200, 500, 1000, 2000, 5000]
      const tickStep = roundSteps.find((st) => (st / ovSpan) * w >= 74) ?? 5000
      const pinPoints = ov.featH > 0 ? scopeInfo.boundaries : []
      const pinXs = pinPoints.map((b) => ovX(b.edge === 'start' ? b.bp - 1 : b.bp))

      ctx.font = '500 9.5px Consolas, monospace'
      ctx.textAlign = 'center'
      for (let bp = Math.ceil(ovLo / tickStep) * tickStep; bp <= ovHi; bp += tickStep) {
        const tx = ovX(bp)
        if (tx < 18 || tx > w - 18) continue
        ctx.strokeStyle = '#CBD5E1'
        ctx.beginPath()
        ctx.moveTo(tx, ov.axisTop)
        ctx.lineTo(tx, ov.axisTop + 3.5)
        ctx.stroke()
        if (pinXs.some((px) => Math.abs(px - tx) < 42)) continue
        ctx.fillStyle = '#64748B'
        ctx.fillText(String(bp), tx, ov.ovAxisY)
      }

      // 精确边界坐标靛蓝胶囊钉标
      for (const b of pinPoints) {
        const px = ovX(b.edge === 'start' ? b.bp - 1 : b.bp)
        if (px < 0 || px > w) continue
        const label = String(b.bp)
        ctx.font = '700 9.5px Consolas, monospace'
        const tw = ctx.measureText(label).width + 9
        const rx = Math.max(2, Math.min(w - tw - 2, px - tw / 2))
        ctx.fillStyle = b.kind === 'scope' ? '#4F46E5' : '#2563EB'
        ctx.beginPath()
        ctx.moveTo(px, ov.axisTop + 1)
        ctx.lineTo(px - 3, ov.axisTop + 4.5)
        ctx.lineTo(px + 3, ov.axisTop + 4.5)
        ctx.closePath()
        ctx.fill()
        roundedRectPath(ctx, rx, ov.axisTop + 4, tw, 13.5, 3.5)
        ctx.fill()
        ctx.fillStyle = '#FFFFFF'
        ctx.textAlign = 'center'
        ctx.fillText(label, rx + tw / 2, ov.axisTop + 13.8)
      }

      // 清晰分隔带：把全景导航区与下方局部放大峰图区彻底切分
      ctx.fillStyle = '#E2E8F0'
      ctx.fillRect(0, ov.ovH, w, ov.sepH)
    } else {
      ctx.strokeStyle = '#E2E8F0'
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(0, ov.ovH - 0.5)
      ctx.lineTo(w, ov.ovH - 0.5)
      ctx.stroke()
    }

    // 1) 主视图放大刻度尺 + 细纵网格线（若处于子范围模式，主峰图范围外铺极淡灰底）
    if (workbench) {
      ctx.fillStyle = '#FFFFFF'
      ctx.fillRect(0, rulerTop, w, m.rulerH)
      if (scopeInfo.hasSubScope) {
        const scopeRanges = ovSpans.filter((s) => s.kind === 'scope').sort((x, y) => x.start - y.start)
        ctx.fillStyle = 'rgba(148,163,184,0.075)'
        let cx = 0
        for (const sp of scopeRanges) {
          const sx1 = Math.max(0, Math.min(w, seqX(sp.start - 1)))
          const sx2 = Math.max(0, Math.min(w, seqX(sp.end)))
          if (sx1 > cx) ctx.fillRect(cx, rulerTop, sx1 - cx, h - rulerTop)
          cx = Math.max(cx, sx2)
        }
        if (cx < w) ctx.fillRect(cx, rulerTop, w - cx, h - rulerTop)
      }
    }
    const steps = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000]
    const step = steps.find((s) => s * colW >= 62) ?? 10000
    ctx.font = workbench ? '600 10px Consolas, monospace' : '9px Arial'
    ctx.textAlign = 'center'
    for (let p = Math.max(1, Math.ceil(uLeft / step) * step); p <= uRight; p += step) {
      const x = seqX(p - 0.5)
      ctx.fillStyle = '#64748B'
      ctx.fillText(p >= 10000 ? `${Math.round(p / 1000)}k` : String(p), x, rulerBottom - (workbench ? 6 : 4))
      if (workbench) {
        ctx.strokeStyle = '#CBD5E1'
        ctx.lineWidth = 1
        ctx.beginPath()
        ctx.moveTo(x, rulerBottom - 4)
        ctx.lineTo(x, rulerBottom)
        ctx.stroke()
      }
      ctx.strokeStyle = '#F1F5F9'
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(x, rulerBottom)
      ctx.lineTo(x, h)
      ctx.stroke()
    }

    // 2) 参考碱基行（可见 read 的对齐参考并集）+ 可选 CDS 氨基酸翻译轨道
    const refCovered = new Map<number, string>()
    for (const ri of visibleReads.value) {
      const cols = seqColsFor(ri)
      if (!cols) continue
      for (const c of cols) {
        if (c.ref !== '-' && !refCovered.has(c.refPos)) refCovered.set(c.refPos, c.ref)
      }
    }
    if (aaH > 0) {
      ctx.fillStyle = '#F8FAFC'
      ctx.fillRect(0, aaRowY, w, aaH)
      const varPosSet = new Set(a.variants.map((v) => v.ref_pos))
      for (const m2 of a.mixed_variants ?? []) if (m2.ref_pos) varPosSet.add(m2.ref_pos)
      for (const f of cdsFeatures.value) {
        if (f.end < uLeft - 3 || f.start > uRight + 3) continue
        const isRev = f.strand === '-'
        const loC = Math.max(f.start, Math.floor(uLeft) - 3)
        const hiC = Math.min(f.end, Math.ceil(uRight) + 3)
        const baseAnchor = isRev ? f.end : f.start
        const firstStep = isRev
          ? f.end - Math.floor((f.end - hiC) / 3) * 3 - 2
          : f.start + Math.floor((loC - f.start) / 3) * 3
        for (let p = Math.max(f.start, firstStep); p + 2 <= Math.min(f.end, hiC + 2); p += 3) {
          const b0 = refCovered.get(p)
          const b1 = refCovered.get(p + 1)
          const b2 = refCovered.get(p + 2)
          if (!b0 || !b1 || !b2) continue
          const x1 = seqX(p - 1)
          const bw = colW * 3
          if (x1 + bw < 0 || x1 > w) continue
          const aaNum = isRev
            ? Math.floor((baseAnchor - (p + 2)) / 3) + 1
            : Math.floor((p - baseAnchor) / 3) + 1
          const aa = translateCodon(b0 + b1 + b2, f.strand)
          const hasVar = varPosSet.has(p) || varPosSet.has(p + 1) || varPosSet.has(p + 2)
          ctx.fillStyle = hasVar
            ? 'rgba(220,38,38,0.16)'
            : aaNum % 2 === 0 ? 'rgba(37,99,235,0.12)' : 'rgba(100,116,139,0.08)'
          ctx.fillRect(x1 + 0.5, aaRowY + 1, Math.max(1, bw - 1), aaH - 2)
          if (colW >= 8) {
            ctx.font = hasVar ? '700 10px Consolas, monospace' : '600 10px Consolas, monospace'
            ctx.textAlign = 'center'
            ctx.fillStyle = hasVar ? '#B91C1C' : '#334155'
            ctx.fillText(colW >= 13 ? `${aa}${aaNum}` : aa, x1 + bw / 2, aaRowY + aaH - 4.5)
          }
        }
      }
    }

    ctx.fillStyle = '#F8FAFC'
    ctx.fillRect(0, refRowY, w, SEQ_ROW_H)
    ctx.fillStyle = 'rgba(22,163,74,0.07)'
    for (const [p] of refCovered) {
      const x = seqX(p - 1)
      if (x > -colW && x < w + colW) ctx.fillRect(x, refRowY, Math.max(colW, 2), SEQ_ROW_H)
    }
    if (colW >= 7) {
      ctx.font = '700 12px Consolas, monospace'
      ctx.textAlign = 'center'
      for (const [p, b] of refCovered) {
        const x = seqX(p - 0.5)
        if (x > -colW && x < w + colW) {
          ctx.fillStyle = BASE_COLORS[b.toUpperCase()] ?? '#334155'
          ctx.fillText(b, x, refRowY + SEQ_ROW_H - 4)
        }
      }
    }
    ctx.strokeStyle = '#CBD5E1'
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(0, refRowY + SEQ_ROW_H - 0.5)
    ctx.lineTo(w, refRowY + SEQ_ROW_H - 0.5)
    ctx.stroke()

    for (const v of a.variants) {
      const x = seqX(v.ref_pos - 0.5)
      if (x > -4 && x < w + 4) {
        ctx.fillStyle = variantColor(v)
        ctx.fillRect(x - 2, refRowY, 4, 3)
      }
    }

    // 3) 各 read 字母行 + 峰图条带（工作台模式名字已在外置左侧标牌列，画布零遮挡）
    const layouts = rowLayouts()
    if (!layouts.length) {
      ctx.fillStyle = '#94A3B8'
      ctx.font = '12px system-ui, sans-serif'
      ctx.textAlign = 'left'
      ctx.fillText(visibleReads.value.length
        ? '当前视野没有覆盖中的引物——拖拽顶部蓝框或横向滚动到覆盖区'
        : '勾选上方引物或点击全景导航箭头查看峰图', 12, refRowY + SEQ_ROW_H + 28)
    }

    for (const L of layouts) {
      const ri = L.ri
      const read = a.reads[ri]
      if (!read) continue
      const rowY = L.rowY
      const cols = seqColsFor(ri)
      const isSel = sel === ri
      const isRev = read.direction === '-'

      if (!workbench) {
        const chip = `${isRev ? '←' : '→'} ${shortName(read.filename)}${cols ? '' : '（无对齐）'}`
        ctx.font = isSel ? 'bold 10px Arial' : '10px Arial'
        ctx.textAlign = 'left'
        ctx.fillStyle = !cols ? '#BBB' : hexA(readColor(ri), isSel ? 1 : 0.85)
        ctx.fillText(chip, 4, L.nameY + 10, w - 8)
      }

      // 选中轨道极浅蓝底，提升视觉层级
      if (isSel) {
        ctx.fillStyle = 'rgba(37,99,235,0.035)'
        ctx.fillRect(0, rowY, w, SEQ_ROW_H + L.stripH)
      }

      if (!cols) {
        ctx.fillStyle = '#94A3B8'
        ctx.font = '11px system-ui, sans-serif'
        ctx.textAlign = 'left'
        ctx.fillText('该 read 无对齐数据，无法展示峰图', 10, L.stripTop + 24)
        continue
      }

      const mixedMap = new Map<number, { ratio: number; secondary_base: string }>()
      for (const d of read.mixed_detail || []) mixedMap.set(d.pos - 1, d)

      // 3a) 可信区外柔琥珀底色 + 边界虚线（真实 reliable_zone.start..end，覆盖整条轨道）
      const utSpans = untrustedRefSpans(read, cols)
      for (const sp of utSpans) {
        const ux1 = Math.max(0, seqX(sp.lo - 0.5))
        const ux2 = Math.min(w, seqX(sp.hi + 0.5))
        if (ux2 <= 0 || ux1 >= w) continue
        ctx.fillStyle = 'rgba(245,158,11,0.075)'
        ctx.fillRect(ux1, rowY, ux2 - ux1, SEQ_ROW_H + L.stripH)
        ctx.strokeStyle = 'rgba(217,119,6,0.35)'
        ctx.lineWidth = 1
        ctx.setLineDash([3, 3])
        const edgeX = sp.side === 'front' ? (isRev ? ux1 : ux2) : (isRev ? ux2 : ux1)
        if (edgeX > 0 && edgeX < w) {
          ctx.beginPath()
          ctx.moveTo(edgeX, rowY)
          ctx.lineTo(edgeX, L.stripTop + L.stripH)
          ctx.stroke()
        }
        ctx.setLineDash([])
        if (workbench && ux2 - ux1 > 58) {
          ctx.fillStyle = 'rgba(180,83,9,0.72)'
          ctx.font = '600 9px system-ui, sans-serif'
          ctx.textAlign = 'left'
          const tag = sp.side === 'front' ? '首端区外' : sp.side === 'tail' ? '尾端区外' : '无可靠区'
          ctx.fillText(tag, ux1 + 4, L.stripTop + L.stripH - 3)
        }
      }

      // 3b) 合并压缩区灰罩（poly_merged_zones）
      const zoneSpan = new Map<string, { x0: number; x1: number; label: string }>()
      for (const z of read.poly_merged_zones ?? []) {
        let x0 = Infinity, x1 = -Infinity
        for (const p of z.positions || []) {
          const c = cols.find((cc) => cc.origIdx === p - 1)
          if (!c || c.read === '-') continue
          const x = seqX(c.xu)
          if (x < x0) x0 = x
          if (x > x1) x1 = x
        }
        if (x0 === Infinity) continue
        x0 = Math.max(x0 - colW / 2, 0)
        x1 = Math.min(x1 + colW / 2, w)
        if (x1 <= 0 || x0 >= w) continue
        const key = `${z.ref_start}-${z.ref_end}`
        const prev = zoneSpan.get(key)
        if (prev) { prev.x0 = Math.min(prev.x0, x0); prev.x1 = Math.max(prev.x1, x1) }
        else zoneSpan.set(key, { x0, x1, label: `poly(${z.base}) 压缩` })
      }
      for (const z of zoneSpan.values()) {
        if (z.x1 < 0 || z.x0 > w) continue
        ctx.fillStyle = 'rgba(120,120,128,0.13)'
        ctx.fillRect(z.x0, L.stripTop, z.x1 - z.x0, L.stripH)
        ctx.strokeStyle = 'rgba(120,120,128,0.35)'
        ctx.setLineDash([3, 3])
        ctx.strokeRect(z.x0, L.stripTop, z.x1 - z.x0, L.stripH)
        ctx.setLineDash([])
        if (z.x1 - z.x0 > 34 && colW >= 5) {
          ctx.fillStyle = 'rgba(90,90,96,0.85)'
          ctx.font = '9px system-ui, sans-serif'
          ctx.textAlign = 'left'
          ctx.fillText('压缩不可判读', z.x0 + 3, L.stripTop + L.stripH - 4)
        }
      }

      // 3c) 碱基对齐行 + Q 微型柱 + 错配/双峰通栏光柱
      const Q_BAR_H = workbench ? 8 : 7
      const ANNO_BAND_H = workbench ? 13 : 0
      const waveTop = L.stripTop + Q_BAR_H + ANNO_BAND_H + 4

      for (const c of cols) {
        const cx = seqX(c.xu)
        if (cx < -colW * 2 || cx > w + colW * 2) continue
        if (c.read === '-') {
          if (colW >= 7) { ctx.fillStyle = '#CBD5E1'; ctx.fillRect(cx - 1.5, rowY + 7, 3, 4) }
          continue
        }
        const md = mixedMap.get(c.origIdx)
        if (c.mm) {
          ctx.fillStyle = 'rgba(220,38,38,0.08)'
          ctx.fillRect(cx - colW / 2, L.stripTop, Math.max(colW, 6), L.stripH)
          ctx.fillStyle = '#DC2626'
          ctx.fillRect(cx - colW / 2 + 1, rowY + 1, Math.max(colW - 2, 6), SEQ_ROW_H - 2)
        } else if (md) {
          ctx.fillStyle = 'rgba(245,158,11,0.12)'
          ctx.fillRect(cx - Math.max(colW / 2, 3), L.stripTop, Math.max(colW, 6), L.stripH)
          ctx.fillStyle = 'rgba(245,158,11,0.22)'
          ctx.fillRect(cx - Math.max(colW / 2, 3), rowY + 1, Math.max(colW, 6), SEQ_ROW_H - 2)
        }
        if (colW >= 7) {
          ctx.textAlign = 'center'
          ctx.font = c.mm ? '700 12px Consolas, monospace' : '600 12px Consolas, monospace'
          ctx.fillStyle = c.mm ? '#FFFFFF'
            : (c.q > 0 && c.q < 20) ? '#B45309'
            : (BASE_COLORS[c.read.toUpperCase()] ?? (isSel ? '#0F172A' : '#475569'))
          ctx.fillText(c.read, cx, rowY + SEQ_ROW_H - 4)
        }
        if (c.q > 0 && colW >= 5) {
          const qh = Math.max(1.5, Math.min(Q_BAR_H, (c.q / 60) * Q_BAR_H))
          const qw = Math.max(2, Math.min(colW * 0.56, 10))
          ctx.fillStyle = c.q >= 30 ? 'rgba(22,163,74,0.72)' : c.q >= 20 ? 'rgba(217,119,6,0.82)' : 'rgba(220,38,38,0.88)'
          ctx.fillRect(cx - qw / 2, L.stripTop + 2 + (Q_BAR_H - qh), qw, qh)
        }
      }

      // 3d) 波形区柔和参考线（50% 水平辅助线 + 零基线）
      if (workbench) {
        const midWaveY = Math.round((waveTop + L.baseline) / 2) + 0.5
        ctx.strokeStyle = 'rgba(148,163,184,0.16)'
        ctx.lineWidth = 1
        ctx.beginPath()
        ctx.moveTo(0, midWaveY); ctx.lineTo(w, midWaveY)
        ctx.stroke()
      }

      // 3e) 四通道真实荧光峰图 + 独立双峰标注带（绝不压峰尖）
      const trace = traceCache.value[L.ri] ?? null
      if (trace) {
        const { wins, scaleV } = buildTraceWins(trace, cols, uLeft, uRight)
        if (wins.length) {
          drawSeqTrace(ctx, trace, cols, wins, scaleV, waveTop, L.baseline, isRev, workbench ? 1.65 : 1.5)
          if (colW >= 12) {
            ctx.font = '700 9px Consolas, monospace'
            ctx.textAlign = 'center'
            const labelY = workbench ? (L.stripTop + Q_BAR_H + ANNO_BAND_H + 1) : (L.stripTop + Q_BAR_H + 11)
            for (const w2 of wins) {
              const c = cols[w2.ci]
              const md = mixedMap.get(c.origIdx)
              if (!md) continue
              const sec = refStrandSecondary(md.secondary_base, read.direction)
              const pct = Math.round((md.ratio / (1 + md.ratio)) * 100)
              const txt = `${sec}${pct}%`
              const lx = seqX(c.xu)
              if (workbench) {
                const tw = Math.max(colW - 2, 24)
                ctx.fillStyle = 'rgba(254,243,199,0.92)'
                ctx.fillRect(lx - tw / 2, labelY - 9, tw, 11)
                ctx.fillStyle = '#B45309'
              } else {
                ctx.fillStyle = '#D97706'
              }
              ctx.fillText(txt, lx, labelY)
            }
          }
        }
      } else if (traceCache.value[L.ri] === undefined) {
        ctx.fillStyle = '#94A3B8'
        ctx.font = '11px system-ui, sans-serif'
        ctx.textAlign = 'left'
        ctx.fillText('峰图加载中…', 10, waveTop + 20)
      } else {
        ctx.fillStyle = '#94A3B8'
        ctx.font = '11px system-ui, sans-serif'
        ctx.textAlign = 'left'
        ctx.fillText('峰图不可用（加载失败或已过期，可重跑分析）', 10, waveTop + 20)
      }

      // 轨道底部分隔线
      ctx.strokeStyle = '#E2E8F0'
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(0, L.stripTop + L.stripH - 0.5)
      ctx.lineTo(w, L.stripTop + L.stripH - 0.5)
      ctx.stroke()
    }

    // 4.5) 主峰图上的范围 / CDS 起止边界虚线与圆角旗标（滚到 CDS 首尾时一目了然）
    if (workbench && scopeInfo.boundaries.length) {
      ctx.save()
      for (const b of scopeInfo.boundaries) {
        const bx = seqX(b.edge === 'start' ? b.bp - 1 : b.bp)
        if (bx < -2 || bx > w + 2) continue
        const color = b.kind === 'scope' ? '#4F46E5' : '#2563EB'
        ctx.strokeStyle = color
        ctx.lineWidth = 1.4
        ctx.setLineDash([4, 3])
        ctx.beginPath()
        ctx.moveTo(bx, rulerTop)
        ctx.lineTo(bx, h)
        ctx.stroke()
        ctx.setLineDash([])
        ctx.font = '700 9.5px Consolas, monospace'
        const tw = ctx.measureText(b.label).width + 10
        const fx = bx + tw + 4 <= w ? bx + 2 : Math.max(2, bx - tw - 2)
        roundedRectPath(ctx, fx, rulerTop + 1.5, tw, 14, 3.5)
        ctx.fillStyle = color
        ctx.fill()
        ctx.fillStyle = '#FFFFFF'
        ctx.textAlign = 'left'
        ctx.fillText(b.label, fx + 5, rulerTop + 11.5)
      }
      ctx.restore()
    }

    // 5) 悬停实时光柱 + 点选列竖线 + 跳转高亮（从主刻度尺顶部开始，不盖全景导航）
    if (hoverRefPos.value != null && hoverRefPos.value !== selRefPos.value) {
      const hx = seqX(hoverRefPos.value - 1)
      ctx.fillStyle = 'rgba(37, 99, 235, 0.08)'
      ctx.fillRect(hx, rulerTop, Math.max(colW, 6), h - rulerTop)
    }
    if (selRefPos.value != null) {
      const x = seqX(selRefPos.value - 0.5)
      ctx.fillStyle = 'rgba(37, 99, 235, 0.10)'
      ctx.fillRect(seqX(selRefPos.value - 1), rulerTop, Math.max(colW, 6), h - rulerTop)
      ctx.strokeStyle = '#2563EB'
      ctx.lineWidth = 1.25
      ctx.beginPath()
      ctx.moveTo(x, rulerTop)
      ctx.lineTo(x, h)
      ctx.stroke()
    }
    if (flashRefPos.value != null) {
      const x = seqX(flashRefPos.value - 1)
      ctx.fillStyle = 'rgba(250, 204, 21, 0.28)'
      ctx.fillRect(x, rulerTop, Math.max(colW, 6), h - rulerTop)
    }
  }

  watch(
    [visibleReads, seqColW, traceGain, selectedReadIdx, showTranslation, () => analysis.value?.verdict?.scope],
    nextSeqDraw,
    { deep: true },
  )
  watch(visibleReads, (list) => { for (const ri of list) void loadSeqTrace(ri) }, { deep: true })

  function onSeqResize() {
    seqLayoutTick.value++
    nextSeqDraw()
  }
  onMounted(() => {
    window.addEventListener('resize', onSeqResize)
    window.addEventListener('mousemove', onWindowMouseMove)
    window.addEventListener('mouseup', onWindowMouseUp)
    seqLayoutTick.value++
  })
  onBeforeUnmount(() => {
    window.removeEventListener('resize', onSeqResize)
    window.removeEventListener('mousemove', onWindowMouseMove)
    window.removeEventListener('mouseup', onWindowMouseUp)
    cancelAnimationFrame(seqRaf)
    if (flashTimer) clearTimeout(flashTimer)
    traceEpoch++
    traceInFlight.clear()
  })

  return {
    seqBox, seqCanvas, seqColW, traceGain, visibleReads, traceCache, seqTraceLoading,
    selRefPos, hoverRefPos, ovHoverInfo, flashRefPos, seqInfo, activeSeqInfo, activeInspector,
    jumpInput, seqScrollX, seqWrapH, seqSpacerW, seqViewportRange, seqHeaderMetrics,
    selectedReadIdx, ovLanes, ovLaneCount, ovDomain, ovFeatures, ovScopeInfo, visibleRowLayouts,
    showTranslation, cdsFeatures, allAlignedShown, isDragging,
    readColor, loadSeqTrace, isReadVisible, toggleRead, toggleAllReads,
    seqZoom, seqFit, stepTraceGain, jumpToRefPos, rowLayouts, jumpToVariant,
    openReadInSeqviz, selectRead, onSeqScroll, onSeqWheel, onSeqClick,
    onSeqMouseDown, onSeqMouseMove, onSeqMouseLeave, resetSeqViz, scrollToRefPos,
  }
}
