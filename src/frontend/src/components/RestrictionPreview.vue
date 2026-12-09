<script setup lang="ts">
/**
 * 双酶切示意：画**成品构建体**（被切走的载体片段已经不在真实质粒上）。
 *
 * 坐标全部来自后端预览（它用占位基因跑了一遍真实组装），所以图上基因、
 * 位点、启动子的位置与提交后拿到的结果一致；比例按真实 bp 换算。
 */
import { computed } from 'vue'
import type { RestrictionPreview } from '@/types'

const props = defineProps<{
  preview: RestrictionPreview | null
  loading?: boolean
  error?: string
  /** 多切点酶切知情确认（v-model）：骨架重切风险由用户决定是否接受 */
  allowBackboneCuts?: boolean
  /** 用户选择的骨架片段（v-model）：null = 自动推荐 */
  cutPair?: [number, number] | null
}>()

const emit = defineEmits<{
  'update:allowBackboneCuts': [boolean]
  'update:cutPair': [[number, number] | null]
}>()

const VB_W = 1000
const VB_H = 176
const PAD = 28
const BACKBONE_Y = 96
const GENE_H = 18
const GENE_Y = 68
const MARK_Y = 116

/** 窗口：基因 + 两个位点 + 附近元件，再留一点边距 */
const window0 = computed(() => {
  const p = props.preview
  if (!p) return null
  const points: number[] = [p.gene.start, p.gene.end]
  for (const site of p.sites) points.push(site.position, site.end)
  for (const feat of markerFeatures.value) points.push(feat.start, feat.end)
  const lo = Math.min(...points)
  const hi = Math.max(...points)
  const pad = Math.max(80, Math.round((hi - lo) * 0.3))
  return { start: lo - pad, end: hi + pad }
})

/** 图③是结构示意图，不保真实比例：基因段显示占比夹取在 30%~70%——
 *  极小插入不被画没（junction 芯片分得开、箭头看得清），巨大插入不霸场
 *  （背景永远留得出标签位置）。左右背景按各自 bp 长度分摊剩余空间，
 *  段内线性、整体连续；真值由切点坐标文字与标题长度承载 */
const GENE_SHARE_MIN = 0.3
const GENE_SHARE_MAX = 0.7

function toX(pos: number): number {
  const p = props.preview
  const w = window0.value
  if (!p || !w) return PAD
  const g0 = p.gene.start
  const g1 = Math.max(p.gene.start + 1, p.gene.end)
  const usable = VB_W - PAD * 2
  const trueShare = (g1 - g0) / Math.max(1, w.end - w.start)
  const genePx = usable * Math.min(GENE_SHARE_MAX, Math.max(GENE_SHARE_MIN, trueShare))
  const leftBp = Math.max(0, g0 - w.start)
  const rightBp = Math.max(0, w.end - g1)
  const leftPx = (leftBp / Math.max(1, leftBp + rightBp)) * (usable - genePx)
  const x1 = PAD + leftPx
  const x2 = x1 + genePx
  if (pos <= g0) {
    const t = (pos - w.start) / Math.max(1, g0 - w.start)
    return PAD + t * (x1 - PAD)
  }
  if (pos <= g1) {
    const t = (pos - g0) / Math.max(1, g1 - g0)
    return x1 + t * (x2 - x1)
  }
  const t = (pos - g1) / Math.max(1, w.end - g1)
  return x2 + t * (PAD + usable - x2)
}

const markerTypes = ['promoter', 'terminator', 'rbs', 'regulatory']

/** 切点标签防重叠：全部切点都标「酶 (坐标)」，按 x 排序贪心分行，最多两行
 *  （近距切点如 2136/2208 单行会叠成 "230872"，实测不可读）；超两行的极端
 *  密集场景挤最后一行，保底不省名 */
const SITE_LABEL_MAX_ROWS = 2
const SITE_LABEL_Y = [20, 9]
const siteLabelLayout = computed(() => {
  const p = props.preview
  if (!p) return []
  const items = p.sites.map((site) => {
    const text = `${site.enzyme} (${site.cut})`
    return { site, x: toX(site.cut), text, major: !!site.junction, width: text.length * 6.2 + 8, chipW: textW(text) + 6, color: enzymeColor(site.enzyme) }
  }).sort((a, b) => a.x - b.x)
  const rowEnds: number[] = []
  return items.map((it) => {
    let row = rowEnds.findIndex((end) => it.x - it.width / 2 > end)
    if (row === -1) {
      row = rowEnds.length < SITE_LABEL_MAX_ROWS
        ? rowEnds.push(it.x + it.width / 2) - 1
        : SITE_LABEL_MAX_ROWS - 1
    }
    rowEnds[row] = it.x + it.width / 2
    return { ...it, y: SITE_LABEL_Y[row] }
  })
})

const markerFeatures = computed(() => {
  const p = props.preview
  if (!p) return []
  return (p.features || []).filter((f) => markerTypes.includes((f.type || '').toLowerCase()))
})

/** 元件按类型分色（与结果页环形图 palette 一致）：启动子最醒目——
 *  它决定基因方向，是预览图上最需要看见的元件 */
const MARKER_STYLES: Record<string, { fill: string; label: string; height: number }> = {
  promoter: { fill: '#e05252', label: '#c53030', height: 18 },
  terminator: { fill: '#47b096', label: '#2c7a67', height: 12 },
  rbs: { fill: '#f3ab68', label: '#b5622d', height: 10 },
  regulatory: { fill: '#a0aec0', label: '#718096', height: 10 },
}

function markerStyle(type: string | undefined): { fill: string; label: string; height: number } {
  return MARKER_STYLES[(type || '').toLowerCase()] || MARKER_STYLES.regulatory
}

/** 标注防重叠：按 x 排序从左往右放，与前一标签相交就换下一行
 *  （启动子与 RBS 紧邻时标签会叠在一起，实测 "RBS/promoter" 完全不可读） */
const markerLabelLayout = computed(() => {
  const items = markerFeatures.value.map((feat) => {
    const x = (toX(feat.start) + toX(feat.end)) / 2
    return { feat, x, label: shortName(feat.name) }
  }).sort((a, b) => a.x - b.x)
  const rowEnds: number[] = []
  return items.map((it) => {
    const width = it.label.length * 6.5 + 10
    let row = rowEnds.findIndex((end) => it.x - width / 2 > end)
    if (row === -1) {
      rowEnds.push(it.x + width / 2)
      row = rowEnds.length - 1
    } else {
      rowEnds[row] = it.x + width / 2
    }
    return { ...it, row }
  })
})

const LABEL_ROW_H = 13
const LABEL_Y0 = 134
const MAX_LABEL_ROWS = 3

/** 元件名称太长时截断（图上只留识别用的部分） */
function shortName(name: string, max = 18): string {
  const text = (name || '').trim()
  return text.length > max ? text.slice(0, max - 1) + '…' : text
}

function arrowPath(x1: number, x2: number, y: number, h: number, dir: 1 | -1): string {
  const top = y - h / 2
  const bottom = y + h / 2
  const head = Math.min(Math.max(8, Math.abs(x2 - x1) * 0.25), 18)
  if (dir === 1) {
    const xh = Math.max(x1 + 1, x2 - head)
    return `M${x1},${top} L${xh},${top} L${x2},${y} L${xh},${bottom} L${x1},${bottom} Z`
  }
  const xh = Math.min(x2 - 1, x1 + head)
  return `M${x2},${top} L${xh},${top} L${x1},${y} L${xh},${bottom} L${x2},${bottom} Z`
}

const strand = computed(() => (props.preview?.strand === '-' ? -1 : 1) as 1 | -1)
const strandText = computed(() => (strand.value === -1 ? '负链（-）' : '正链（+）'))

const geneX1 = computed(() => (props.preview ? toX(props.preview.gene.start) : 0))
const geneX2 = computed(() => (props.preview ? toX(props.preview.gene.end) : 0))
const geneLabelFits = computed(() => geneX2.value - geneX1.value > 190)

/** 5′ 端在基因哪一侧：负链基因的 5′ 端在右边 */
const fiveX = computed(() => (strand.value === -1 ? geneX2.value : geneX1.value))
const threeX = computed(() => (strand.value === -1 ? geneX1.value : geneX2.value))

const summary = computed(() => {
  const p = props.preview
  if (!p) return ''
  // 切点数：多切点酶在成品图谱上会有多个切点（如 pcDNA3.1 的 NcoI 4 个），
  // 选择时就看见，避免图谱上「插入看起来落在别的酶之间」的误读
  const count = (name: string) => {
    const n = p.enzyme_counts?.[name]
    return n == null ? '' : n > 1 ? `（${n} 个切点）` : ''
  }
  return `5′ 端接 ${p.gene_5prime_enzyme}${count(p.gene_5prime_enzyme)}`
    + ` · 3′ 端接 ${p.gene_3prime_enzyme}${count(p.gene_3prime_enzyme)} · ${strandText.value}`
})

const evidenceText = computed(() => {
  const p = props.preview
  if (!p) return ''
  if (p.source === 'user') return '方向由你的填写决定（同源臂定位 / 手动指定方向）'
  const promoter = p.evidence?.find((e) => e.kind === 'promoter')
  const parts: string[] = []
  if (p.ambiguous) {
    parts.push('插入区间两侧都有启动子/RBS 证据，无法自动判定 —— 请手动选择方向')
  }
  if (p.source === 'auto_detected') parts.push('载体没有元件注释，启动子由序列自动识别')
  if (promoter) {
    const where = promoter.start && promoter.end ? `（${promoter.start}..${promoter.end}，${promoter.strand === '-' ? '负链' : '正链'}）` : ''
    parts.push(
      `依据 ${promoter.name}${where}` + (promoter.gap != null ? `，距切点 ${promoter.gap} bp` : ''),
    )
  } else if (!p.ambiguous && p.source === 'default') {
    parts.push('载体上没有可判定的启动子/RBS，按默认方向（5′ 端接上游切点）')
  }
  return parts.join('；')
})

const riskWarnings = computed(() => {
  const noisy = ['推测 MCS', '已按 MCS 区间替换', '基本落在被切除区间', '跨过切点']
  if (props.preview?.backbone_cut_risk) noisy.push('保留骨架')
  return (props.preview?.warnings || []).filter((w) => !noisy.some((n) => w.includes(n))).slice(0, 3)
})

const rulerTicks = computed(() => {
  const w = window0.value
  if (!w) return []
  return [w.start, w.end]
})

// ---- 片段选择图：原载体坐标，按消化带点击选择 ----
const VEC_H = 118
const VEC_Y = 68
const VEC_X1 = 90
const VEC_X2 = VB_W - 60
const vectorLength = computed(() => props.preview?.vector.length ?? 1)

const cutMarks = computed(() => props.preview?.cut_marks ?? [])
const bands = computed(() => props.preview?.cut_options ?? [])

/** 选中带：用户点击优先（cutPair=补集切点对），否则无高亮 */
const activePair = computed<[number, number] | null>(() => props.cutPair ?? props.preview?.cut_pair ?? null)

const linX = (pos: number) => VEC_X1 + ((pos - 1) / Math.max(1, vectorLength.value)) * (VEC_X2 - VEC_X1)

/** 宽度分配（自适应分层 + 1D 弹性约束求解，移植自 V1.01 Iterative Relaxation Solver）：
 *  第一轮——自适应灰轨底池：grayBp^0.38 弱幂基底与带区 bp^0.6 归一化得出灰轨占比，
 *    动态兜底锁死在 20%~35% 安全区间；灰轨内部按纯 bp 比例线性分流，不设保底
 *    （防止超短灰轨挤占带区像素）。
 *  第二轮——1D 弹性约束求解：初始按 bp^0.6×k(k=弹性系数分档) 铺开，迭代松弛
 *    收敛（≤5 轮）：触保底 90px 的段由自由段分摊赤字，触封顶（带区池 45%，
 *    段数太少时放宽到池/n 保可行）的段把盈余反哺给自由段——反哺只按基础幂次
 *    bp^0.6（剥离 k，避免初分配+反哺双重补偿），每轮总宽守恒；约束互斥时
 *    守恒优先，按基础幂次摊平退出。
 *  退化：无带区→纯比例；无灰轨→带区占满。 */
const vecScale = computed(() => {
  const cuts = [...new Set(cutMarks.value.map((m) => m.vector_cut))].sort((a, b) => a - b)
  if (cuts.length < 2) return { map: linX }
  const total = vectorLength.value
  const segs: Array<{ p0: number; p1: number; bp: number }> = [
    { p0: 1, p1: cuts[0], bp: cuts[0] - 1 },
    ...cuts.slice(0, -1).map((c, i) => ({ p0: c, p1: cuts[i + 1], bp: cuts[i + 1] - c })),
    { p0: cuts[cuts.length - 1], p1: total, bp: total - cuts[cuts.length - 1] },
  ]
  // 段中点落在任一回收带区间内 → 有效段（带端点都是切点，段内必一致）。
  // 跨原点带（left<right）：kept = [1,left] ∪ (right,total]；内段带（left>right）：
  // kept = (right, left]——必须用原始 left/right 判断方向，min/max 会把内段带判死
  const covered = (p0: number, p1: number) => {
    const mid = (p0 + p1) / 2
    return bands.value.some((o) => {
      if (o.left_cut < o.right_cut) return mid <= o.left_cut || mid > o.right_cut
      return mid > o.right_cut && mid <= o.left_cut
    })
  }
  const span = VEC_X2 - VEC_X1
  const isLive = segs.map((s) => covered(s.p0, s.p1))
  const liveIdx = segs.map((_, i) => i).filter((i) => isLive[i])
  const grayIdx = segs.map((_, i) => i).filter((i) => !isLive[i])
  const grayBp = grayIdx.reduce((t, i) => t + segs[i].bp, 0)

  // 弹性系数分档（V1.01 原型）：极短片段高弹性主动拉伸，巨型片段抗压阻尼
  const getElasticityCoefficient = (bp: number) => {
    if (bp < 300) return 1.35
    if (bp <= 3000) return 1.0
    return 0.75
  }

  // 无带区场景：平滑退化为纯比例
  if (!liveIdx.length) return { map: linX }

  // ===== 第一轮：自适应灰轨底池 =====
  const rawGrayWeight = Math.pow(Math.max(grayBp, 1), 0.38)
  const rawLiveWeight = liveIdx.reduce((t, i) => t + Math.pow(Math.max(segs[i].bp, 1), 0.6), 0)
  const rawGrayRatio = rawGrayWeight / (rawGrayWeight + rawLiveWeight)
  const clampedGrayRatio = Math.max(0.2, Math.min(0.35, rawGrayRatio))
  const grayPoolPx = grayBp > 0 ? span * clampedGrayRatio : 0
  const livePoolPx = span - grayPoolPx

  const widths = segs.map(() => 0)
  // 灰轨内部：纯 bp 比例线性分流，不设保底
  if (grayPoolPx > 0 && grayBp > 0) {
    grayIdx.forEach((i) => { widths[i] = (segs[i].bp / grayBp) * grayPoolPx })
  }

  // ===== 第二轮：1D 弹性约束求解（带区层）=====
  const MIN_PX = 90
  const minPx = Math.min(MIN_PX, livePoolPx / Math.max(liveIdx.length, 1))
  // 封顶：单段 ≤ 带区池 45%；段数太少时 45% 数学上不可行（n 段各 ≤45% 最多
  // 铺满 0.45n·池，n<2.23 必留洞），放宽到池/n 的可行下限（n=2→50%，n=1→整池）
  const maxPx = Math.max(livePoolPx * 0.45, livePoolPx / liveIdx.length)
  const baseW = new Map<number, number>() // 基础幂次（反哺用，剥离 k）
  const rawW = new Map<number, number>() // 初分配权重（含弹性系数 k）
  liveIdx.forEach((i) => {
    baseW.set(i, Math.pow(Math.max(segs[i].bp, 1), 0.6))
    rawW.set(i, baseW.get(i)! * getElasticityCoefficient(segs[i].bp))
  })
  const rawSum = liveIdx.reduce((t, i) => t + rawW.get(i)!, 0) || 1
  liveIdx.forEach((i) => { widths[i] = (rawW.get(i)! / rawSum) * livePoolPx })

  const MAX_ITERATIONS = 5
  for (let iter = 0; iter < MAX_ITERATIONS; iter++) {
    // lockedDelta：锁定段净吸收的像素（触保底为正、触封顶为负）；自由段反向分摊保证总宽守恒
    let lockedDelta = 0
    let freeBase = 0
    const locked = new Set<number>()
    liveIdx.forEach((i) => {
      if (widths[i] < minPx) {
        lockedDelta += minPx - widths[i]
        widths[i] = minPx
        locked.add(i)
      } else if (widths[i] > maxPx) {
        lockedDelta -= widths[i] - maxPx
        widths[i] = maxPx
        locked.add(i)
      } else {
        freeBase += baseW.get(i)!
      }
    })
    if (Math.abs(lockedDelta) < 0.5) break
    if (freeBase === 0) {
      // 约束互斥（保底+封顶铺不满池，如两小带区抬保底+巨段封顶）：守恒优先，
      // 把净差额按基础幂次摊回全部段（允许越界），避免轨道尾端留无映射空洞
      const totalBase = liveIdx.reduce((t, i) => t + baseW.get(i)!, 0) || 1
      liveIdx.forEach((i) => { widths[i] -= (baseW.get(i)! / totalBase) * lockedDelta })
      break
    }
    // 溢出反哺：封顶吐出的盈余补给自由段、保底吃掉的赤字由自由段分摊；
    // 只按基础幂次分摊（剥离 k，防止初分配+反哺双重补偿）
    liveIdx.forEach((i) => {
      if (!locked.has(i)) widths[i] -= (baseW.get(i)! / freeBase) * lockedDelta
    })
  }

  const breaks: Array<{ p0: number; p1: number; q0: number; q1: number }> = []
  let acc = VEC_X1
  segs.forEach((s, i) => {
    breaks.push({ p0: s.p0, p1: s.p1, q0: acc, q1: acc + widths[i] })
    acc += widths[i]
  })
  const map = (pos: number) => {
    if (pos <= 1 || pos >= total) return pos <= 1 ? VEC_X1 : VEC_X2
    const seg = breaks.find((s2) => pos >= s2.p0 && pos <= s2.p1) ?? breaks[breaks.length - 1]
    const t = (pos - seg.p0) / (seg.p1 - seg.p0 || 1)
    return seg.q0 + t * (seg.q1 - seg.q0)
  }
  return { map }
})

const vecX = (pos: number) => vecScale.value.map(pos)
/** 酶名 → 稳定配色（图①刻度/标签与图②带端刻度同色，便于对应） */
const ENZYME_COLORS = ['#2b6cb0', '#2f855a', '#b7791f', '#c05621', '#6b46c1', '#2c7a7b', '#b83280', '#4a5568']
const enzymeColorCache = new Map<string, string>()
const enzymeColor = (name: string) => {
  let c = enzymeColorCache.get(name)
  if (!c) {
    c = ENZYME_COLORS[enzymeColorCache.size % ENZYME_COLORS.length]
    enzymeColorCache.set(name, c)
  }
  return c
}

/** 标注文本宽度估算：CJK 按 10px，其余按 6.4px */
const textW = (t: string) => [...t].reduce((w, ch) => w + (ch.charCodeAt(0) > 0x2e7f ? 11 : 7.2), 0) + 8

/** 点了某条带：把带换算成补集切点对回写（回收=切走补集）；再点已选中的带 = 取消 */
function pickBand(i: number) {
  const b = bands.value[i]
  if (!b) return
  const pair: [number, number] = [b.left_cut, b.right_cut]
  const cur = props.cutPair ?? props.preview?.cut_pair ?? null
  emit('update:cutPair', cur && cur[0] === pair[0] && cur[1] === pair[1] ? null : pair)
}

/** 带在图上的区间（原载体线性展开，跨原点带拆两段） */
function bandSegs(o: { left_cut: number; right_cut: number; removed_bp: number; kept_bp: number }) {
  // cut_pair (l,r) 切走 (l→r]；回收的带 = 补集 (r→l]
  const l = o.left_cut, r = o.right_cut
  return l < r
    ? [{ x1: vecX(r), x2: VEC_X2 }, { x1: VEC_X1, x2: vecX(l) }]
    : [{ x1: vecX(r), x2: vecX(l) }]
}
const isActive = (o: { left_cut: number; right_cut: number }) => {
  const p = activePair.value
  return !!p && p[0] === o.left_cut && p[1] === o.right_cut
}

/** 图②长度标签：带下方一行（彩色文字直排，无盒），居中于各自带 */
const bandLabels = computed(() => {
  const out = bands.value.map((b) => {
    const active = isActive(b)
    const text = active ? `插入位置 · ${b.kept_bp.toLocaleString()} bp` : `回收 ${b.kept_bp.toLocaleString()} bp`
    const segs = bandSegs(b)
    const widest = segs.reduce((a, s2) => (s2.x2 - s2.x1 > a.x2 - a.x1 ? s2 : a), segs[0])
    return { text, active, anchorX: (widest.x1 + widest.x2) / 2, width: textW(text), x: 0, y: VEC_Y + 27 }
  })
  let cur = VEC_X1 - 6
  for (const lb of out.sort((a, b) => a.anchorX - b.anchorX)) {
    const left = Math.min(Math.max(lb.anchorX - lb.width / 2, cur), VEC_X2 - lb.width)
    cur = left + lb.width + 12
    lb.x = left + lb.width / 2
  }
  return out
})

/** 位点标签（图①/图②共用）：彩色文字直排于短刻度上方，近轴一行放不下才抬阶 */
const markLayout = computed(() => {
  const items = cutMarks.value.map((m) => {
    const text = `${m.enzyme} ${m.vector_cut}`
    return { m, x: vecX(m.vector_cut), text, width: textW(text), cx: 0, y: 0, lifted: false }
  }).sort((a, b) => a.x - b.x)
  const rows = [{ cursor: VEC_X1 - 6, y: VEC_Y - 13 }, { cursor: VEC_X1 - 6, y: VEC_Y - 31 }]
  return items.map((it) => {
    const want = it.x - it.width / 2
    // 两排各算让位距离，位移小者优先；平手选近轴排
    const cands = rows
      .map((r, i) => ({ i, left: Math.max(want, r.cursor) }))
      .sort((a, b) => ((a.left - want) - (a.i === 0 ? 14 : 0)) - ((b.left - want) - (b.i === 0 ? 14 : 0)) || a.i - b.i)
    const pick = cands[0]
    const left = Math.min(Math.max(pick.left, VEC_X1 - 6), VEC_X2 - it.width)
    rows[pick.i].cursor = left + it.width + 10
    it.cx = left + it.width / 2
    it.y = rows[pick.i].y
    it.lifted = pick.i === 1
    return { ...it, color: enzymeColor(it.m.enzyme) }
  })
})
</script>

<template>
  <div class="rp">
    <p v-if="error" class="rp-error">⚠️ {{ error }}</p>
    <p v-else-if="loading && !preview" class="rp-loading">正在计算构建体…</p>

    <template v-if="preview && !error">
      <p class="rp-summary" :class="{ 'rp-summary-minus': strand === -1 }">{{ summary }}</p>

      <div v-if="preview.backbone_cut_risk" class="rp-recut" role="alert">
        <p v-for="w in preview.warnings.filter((x) => x.includes('保留骨架'))" :key="w" class="rp-warn rp-recut-text">⚠️ {{ w }}</p>
        <label class="rp-recut-ack">
          <input
            type="checkbox"
            :checked="allowBackboneCuts"
            data-testid="allow-backbone-cuts"
            @change="emit('update:allowBackboneCuts', ($event.target as HTMLInputElement).checked)"
          />
          我了解该酶会把载体骨架切成多段，有意使用多切点酶切方案
        </label>
      </div>


      <!-- 位点分布：两把酶在原载体上的全部位点（只看分布，不可点） -->
      <svg v-if="cutMarks.length" class="rp-svg rp-vector-svg" :viewBox="`0 0 ${VB_W} ${VEC_H}`"
           role="img" aria-label="酶切位点分布">
        <text :x="PAD" y="14" class="rp-fig-title">酶切位点分布（原载体 {{ vectorLength.toLocaleString() }} bp）</text>
        <rect :x="VEC_X1" :y="VEC_Y - 3" :width="VEC_X2 - VEC_X1" height="6" rx="3" fill="#cbd5e0" />
        <g v-for="(m, i) in markLayout" :key="`vec-mark-${i}`">
          <line v-if="m.lifted" :x1="m.cx" :x2="m.x" :y1="m.y + 3" :y2="VEC_Y - 7"
                :stroke="m.color" stroke-width="1.2" opacity="0.7" />
          <line :x1="m.x" :x2="m.x" :y1="VEC_Y - 7" :y2="VEC_Y + 7"
                :stroke="m.color" stroke-width="3" stroke-linecap="round" />
          <text :x="m.cx" :y="m.y" class="rp-vec-label" :style="{ fill: m.color }" text-anchor="middle">{{ m.text }}</text>
        </g>
        <text :x="VEC_X1" :y="VEC_Y + 44" class="rp-ruler" text-anchor="start">1</text>
        <text :x="VEC_X2" :y="VEC_Y + 44" class="rp-ruler" text-anchor="end">{{ vectorLength.toLocaleString() }}</text>
      </svg>

      <!-- 插入位置选择：可回收的消化带常显（浅绿），点击选中（深绿+「插入位置」），再点取消 -->
      <svg v-if="bands.length" class="rp-svg rp-vector-svg" :viewBox="`0 0 ${VB_W} ${VEC_H}`"
           role="img" aria-label="插入位置选择">
        <text :x="PAD" y="14" class="rp-fig-title">选择插入位置（点击要回收的片段，再点一次取消）</text>
        <rect :x="VEC_X1" :y="VEC_Y - 3" :width="VEC_X2 - VEC_X1" height="6" rx="3" fill="#cbd5e0" />
        <g v-for="(o, i) in bands" :key="`band-${i}`" class="rp-band" @click="pickBand(i)">
          <title>回收 {{ o.kept_bp.toLocaleString() }} bp（{{ o.left_enzyme }}({{ o.left_cut }}) × {{ o.right_enzyme }}({{ o.right_cut }})）</title>
          <!-- 热区 = 该带自身区间（跨原点拆两段），两条带互不遮挡 -->
          <rect v-for="(seg, si) in bandSegs(o)" :key="`bh-${i}-${si}`"
                :x="seg.x1" :y="VEC_Y - 16" :width="Math.max(seg.x2 - seg.x1, 6)" height="34" fill="transparent" />
          <!-- 带本体常显：浅绿 = 可选，深绿 = 已选中 -->
          <rect v-for="(seg, si) in bandSegs(o)" :key="`bs-${i}-${si}`"
                :x="seg.x1" :y="VEC_Y - 6" :width="Math.max(seg.x2 - seg.x1, 2)" height="12" rx="6"
                :fill="isActive(o) ? '#38a169' : '#a2d5ab'" opacity="0.9" />
        </g>

        <!-- 位点标签：与图①同位同色（画在带之上） -->
        <g v-for="(m, i) in markLayout" :key="`vec2-mark-${i}`">
          <line v-if="m.lifted" :x1="m.cx" :x2="m.x" :y1="m.y + 3" :y2="VEC_Y - 7"
                :stroke="m.color" stroke-width="1.2" opacity="0.7" />
          <line :x1="m.x" :x2="m.x" :y1="VEC_Y - 7" :y2="VEC_Y + 7"
                :stroke="m.color" stroke-width="3" stroke-linecap="round" />
          <text :x="m.cx" :y="m.y" class="rp-vec-label" :style="{ fill: m.color }" text-anchor="middle">{{ m.text }}</text>
        </g>

        <!-- 长度：带下方彩色文字直排 -->
        <text v-for="(lb, i) in bandLabels" :key="`bl-${i}`" :x="lb.x" :y="lb.y"
              :class="['rp-band-len', { 'rp-band-len-active': lb.active }]" text-anchor="middle">{{ lb.text }}</text>
        <text :x="VEC_X1" :y="VEC_Y + 44" class="rp-ruler" text-anchor="start">1</text>
        <text :x="VEC_X2" :y="VEC_Y + 44" class="rp-ruler" text-anchor="end">{{ vectorLength.toLocaleString() }}</text>
      </svg>

      <!-- 拼接完成的构建体（提交后拿到的成品；被切走的片段已不在里面） -->
      <svg class="rp-svg" :viewBox="`0 0 ${VB_W} ${VB_H + 12}`" role="img" :aria-label="summary">
        <text :x="PAD" y="12" class="rp-fig-title">插入后的构建体（{{ preview.construct_length.toLocaleString() }} bp）</text>
        <g transform="translate(0, 14)">
        <!-- 载体骨架 -->
        <line :x1="PAD - 8" :x2="VB_W - PAD + 8" :y1="BACKBONE_Y" :y2="BACKBONE_Y"
              stroke="#4a5568" stroke-width="2" />
        <line :x1="PAD - 8" :x2="VB_W - PAD + 8" :y1="BACKBONE_Y + 4" :y2="BACKBONE_Y + 4"
              stroke="#cbd5e0" stroke-width="1" />

        <!-- 切点：竖线 + 酶名/坐标。junction（决定末端的那一个）加粗强调 -->
        <g v-for="(item, i) in siteLabelLayout"
           :key="`${item.site.role}-${item.site.enzyme}-${item.site.cut}-${i}`">
          <line :x1="item.x" :x2="item.x" y1="30" :y2="BACKBONE_Y - 2"
                :stroke="item.color" :stroke-width="item.major ? 2.5 : 1.5"
                :opacity="item.major ? 1 : 0.55" stroke-linecap="round" />
          <rect :x="item.x - item.chipW / 2" :y="item.y - 11" :width="item.chipW" height="16" rx="8"
                :fill="item.color" fill-opacity="0.13" :stroke="item.color" :stroke-opacity="item.major ? 0.55 : 0.4" />
          <text :x="item.x" :y="item.y" class="rp-site" :style="{ fill: item.color }"
                :class="{ 'rp-site-minor': !item.major }" text-anchor="middle">
            {{ item.text }}
          </text>
        </g>

        <!-- 基因：箭头方向 = 插入链 -->
        <path :d="arrowPath(geneX1, geneX2, GENE_Y, GENE_H, strand)" fill="#6b46c1" opacity="0.92" />
        <text v-if="geneLabelFits" :x="(geneX1 + geneX2) / 2" :y="GENE_Y + 4"
              class="rp-gene-label" text-anchor="middle">
          基因 {{ preview.gene.length }} bp{{ preview.gene.estimated ? '（估算）' : '' }}
        </text>
        <text v-else :x="(geneX1 + geneX2) / 2" y="52" class="rp-gene-label" text-anchor="middle">
          基因 {{ preview.gene.length }} bp{{ preview.gene.estimated ? '（估算）' : '' }}
        </text>

        <!-- 5′ / 3′ 端标注 -->
        <text :x="fiveX" :y="GENE_Y + GENE_H / 2 + 30" class="rp-end" text-anchor="middle">5′</text>
        <text :x="threeX" :y="GENE_Y + GENE_H / 2 + 30" class="rp-end" text-anchor="middle">3′</text>

        <!-- 附近元件（启动子/终止子/RBS）：按类型分色，启动子最大最红；
             箭头方向 = 元件自身 strand；标签防重叠自动分行 -->
        <g v-for="(item, i) in markerLabelLayout" :key="`${item.feat.name}-${item.feat.start}-${i}`">
          <path
            :d="arrowPath(toX(item.feat.start), toX(item.feat.end), MARK_Y, markerStyle(item.feat.type).height, item.feat.strand === '-' ? -1 : 1)"
            :fill="markerStyle(item.feat.type).fill" opacity="0.92"
          >
            <title>{{ item.feat.name }}（{{ item.feat.type }}）</title>
          </path>
          <text
            v-if="item.row < MAX_LABEL_ROWS"
            :x="item.x" :y="LABEL_Y0 + item.row * LABEL_ROW_H"
            class="rp-marker" :fill="markerStyle(item.feat.type).label" text-anchor="middle"
            :font-weight="item.feat.type?.toLowerCase() === 'promoter' ? 700 : 400"
          >
            {{ item.label }}
          </text>
        </g>

        <!-- 窗口刻度 -->
        <g>
          <line :x1="PAD" :x2="VB_W - PAD" y1="168" y2="168" stroke="#a0aec0" stroke-width="1" />
          <text :x="PAD" y="164" class="rp-ruler" text-anchor="start">{{ rulerTicks[0] }}</text>
          <text :x="VB_W - PAD" y="164" class="rp-ruler" text-anchor="end">{{ rulerTicks[1] }}</text>
        </g>
        </g>
      </svg>

      <p class="rp-meta">
        切除 {{ preview.removed_bp }} bp 载体片段 · 构建体 {{ preview.construct_length.toLocaleString() }} bp
        <span v-if="preview.gene.estimated">（按当前输入估算基因长度，提交后以实际优化序列为准）</span>
      </p>
      <p v-if="evidenceText" class="rp-evidence" :class="{ 'rp-warn': preview.ambiguous }">{{ evidenceText }}</p>
      <p v-for="warn in riskWarnings" :key="warn" class="rp-warn">⚠️ {{ warn }}</p>
      <p v-if="loading" class="rp-loading">更新中…</p>
    </template>
  </div>
</template>

<style scoped>
.rp {
  border: 1px solid #e2e8f0;
  border-radius: 0.5rem;
  padding: 0.75rem 0.9rem 0.6rem;
  background: #fbfcfe;
  margin-top: 0.5rem;
  /* 窄屏保持 SVG 最小可读宽度，溢出只在预览容器内滚动。 */
  overflow-x: auto;
}

.rp-svg {
  width: 100%;
  min-width: 720px;
  height: auto;
  display: block;
}

.rp-summary {
  margin: 0 0 0.35rem;
  font-size: 0.9rem;
  font-weight: 600;
  color: #2d3748;
}

.rp-summary-minus {
  color: #553c9a;
}

.rp-site {
  font-size: 11px;
  fill: #2d3748;
  font-weight: 600;
}

.rp-site-minor {
  font-size: 10px;
  fill: #718096;
  font-weight: 400;
}

.rp-gene-label {
  font-size: 11px;
  fill: #fff;
  font-weight: 600;
}

.rp-end {
  font-size: 11px;
  fill: #4a5568;
  font-weight: 600;
}

.rp-marker {
  font-size: 10px;
  fill: #276749;
}

.rp-ruler {
  font-size: 10px;
  fill: #718096;
}

.rp-vector-svg {
  margin-top: 0.2rem;
  border-top: 1px dashed #e2e8f0;
}

.rp-vec-label {
  font-size: 13px;
  font-weight: 600;
}

.rp-band-len {
  font-size: 13px;
  font-weight: 600;
  fill: #2f855a;
}

.rp-band-len-active {
  fill: #22543d;
}

.rp-band {
  cursor: pointer;
}

.rp-fig-title {
  font-size: 11.5px;
  fill: #2d3748;
  font-weight: 600;
}

.rp-meta {
  margin: 0.15rem 0 0;
  font-size: 0.78rem;
  color: #4a5568;
}

.rp-recut {
  margin: 0.3rem 0 0.1rem;
  padding: 0.45rem 0.6rem;
  border: 1px solid #f6ad55;
  border-radius: 0.375rem;
  background: #fffaf0;
}

.rp-recut-ack {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  margin: 0.3rem 0 0;
  font-size: 0.8rem;
  color: #7b341e;
  font-weight: 600;
  cursor: pointer;
}

.rp-evidence {
  margin: 0.2rem 0 0;
  font-size: 0.78rem;
  color: #2f855a;
}

.rp-warn {
  margin: 0.2rem 0 0;
  font-size: 0.78rem;
  color: #c05621;
}

.rp-error {
  margin: 0;
  font-size: 0.82rem;
  color: #c53030;
}

.rp-loading {
  margin: 0.2rem 0 0;
  font-size: 0.78rem;
  color: #718096;
}
</style>
