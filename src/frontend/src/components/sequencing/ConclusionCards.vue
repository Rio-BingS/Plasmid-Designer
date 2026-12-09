<script setup lang="ts">
/**
 * 结论总览卡 + 编码区（CDS）结论卡
 *
 * 从 SequencingPanel.vue 拆出的展示子组件：
 * - 结论文本按组折叠（低置信行 / 逐 read 双峰位点范围行，各带展开钮）；
 * - 覆盖条带图与缺口摘要；
 * - CDS 逐条结论（覆盖状态/SO 后果标签/移码·无义·蛋白长度明细）。
 *
 * showLowConf / showMixedDetail 用 defineModel 与父组件共享：showLowConf
 * 同时控制突变表的低置信行折叠（总览里展开 → 突变表同步展开）；退出历史
 * 回看时父组件 preset watch 会把两者一起复位（行为与拆分前一致）。
 */
import { computed, ref } from 'vue'
import type { CdsReport, SequencingAnalysis, VerdictItem } from '@/api'

const props = defineProps<{
  analysis: SequencingAnalysis
  /** 工作台右侧栏模式：隐藏与顶部 Hero 验收条及 MatchMap 重复的头行/覆盖条/引擎元数据 */
  compactRail?: boolean
}>()

const emit = defineEmits<{
  (e: 'jump-pos', refPos: number): void
  (e: 'open-evidence', refPos: number): void
}>()

// 低置信/双峰折叠态与父组件共享：拆分前是同一个 ref
const showLowConf = defineModel<boolean>('showLowConf', { default: false })
const showMixedDetail = defineModel<boolean>('showMixedDetail', { default: false })

// ==================== 覆盖条带 ====================
const coverageSegments = computed(() => {
  const a = props.analysis
  const L = a.reference_length
  return a.coverage_ranges.map(([s, e]) => ({ left: ((s - 1) / L) * 100, width: ((e - s + 1) / L) * 100 }))
})

/** CDS 坐标：多段（join/跨原点）逐段列出，单段写起止 */
const cdsSpan = (c: CdsReport) =>
  c.segments?.length ? c.segments.map(([s, e]) => `${s}-${e}`).join('、') : `${c.start}-${c.end}`

/** 覆盖缺口摘要（取最长 3 段展示） */
const gapSummary = computed(() => {
  const gs = props.analysis.coverage_gaps ?? []
  // 跨原点缺口按两段写位置（与 read 落点同口径「x-L、1-y」）
  const span = (g: (typeof gs)[number]) =>
    g.ref_segments?.length ? g.ref_segments.map(([s, e]) => `${s}-${e}`).join('、') : `${g.start}-${g.end}`
  const parts = gs.slice(0, 3).map((g) => `${span(g)}（${g.length}bp）`)
  return parts.join('、') + (gs.length > 3 ? ' 等' : '')
})

// 结论文本按组折叠（2026-11-08 复审 R6；W12 按 RV 遗留清除字符串分组）：
// 只消费后端下发的 conclusion_groups 结构化分组（构建端显式标记，判定
// 不依赖文案）；旧记录无该键 → 不折叠、正文整段常驻
const conclusionParts = computed(() => {
  const allLines = (props.analysis.conclusion ?? '').split('\n')
  // 头行由 headLine 单独渲染，正文不再包含（2026-11-05 头行去重）
  const lines = allLines.slice(1)
  const g = props.analysis.conclusion_groups
  // W12（RV 遗留清除）：只消费后端下发的结构化分组，不再按「低置信（」
  // 等文案猜测分组——R6 之后构建端始终下发该键，旧记录无键时正文整段
  // 常驻（不折叠），分组判定彻底不依赖文案
  if (!g) {
    return { main: lines.filter((l) => l.trim() !== '').join('\n'), low: [], mixed: [], resolved: [] }
  }
  const grouped = new Set([...(g.low ?? []), ...(g.mixed_detail ?? []), ...(g.resolved ?? [])])
  // 二期 10e：有结构化 impact 时，范围外附带发现/未评估改由下方专块渲染
  // （确证的关键元件异常标红），正文不再重复这些行
  const impactLine = (l: string) =>
    !!props.analysis.verdict?.impact && IMPACT_PREFIXES.some((p) => l.startsWith(p))
  const main = lines.filter((l) => l.trim() !== '' && !grouped.has(l) && !impactLine(l)).join('\n')
  return { main, low: g.low ?? [], mixed: g.mixed_detail ?? [], resolved: g.resolved ?? [] }
})

/** 结论头判读：优先 verdict.status（goal T2；A 5.2 不做文案匹配），无
 * verdict（旧记录）退回 ✓/✗ 符号推断 */
const headLine = computed(() => {
  const first = (props.analysis.conclusion ?? '').split('\n')[0] ?? ''
  const bySymbol = first.startsWith('✓') ? 'ok' : first.startsWith('✗') ? 'fail' : 'warn'
  const st = props.analysis.verdict?.status
  const kind = st === 'pass' ? 'ok' : st === 'fail' ? 'fail' : st ? 'warn' : bySymbol
  return { text: first, kind }
})

// ==================== 元件状态表（goal v3 W13，PL §E5） ====================
// verdict.element_verdicts（W5 下发）：范围内元件逐行列出；范围外（
// not_assessed）折叠成一行——结论只对声明范围负责，范围外如实说未评估
const showOutOfScope = ref(false)
const elementRows = computed(() => props.analysis.verdict?.element_verdicts ?? [])
const inScopeElements = computed(() => elementRows.value.filter((e) => e.in_scope))
const outScopeCount = computed(() =>
  elementRows.value.filter((e) => !e.in_scope).length)

const ELEMENT_STATUS_LABEL: Record<string, string> = {
  ok: '一致', issue: '有问题', not_assessed: '未评估',
}

/** verdict 徽标文案（T2：状态机可读化；旧记录无 verdict 不显示） */
const statusBadge = computed(() => {
  const labels: Record<string, string> = {
    pass: '通过', fail: '失败', pending: '待定', mixed: '疑似混合',
    partial: '部分验证', insufficient: '证据不足', failed_reads: '读取失败',
  }
  const st = props.analysis.verdict?.status
  return st ? { status: st, label: labels[st] ?? st } : null
})

/** 阻断项按 verdict.blocking 结构化列出（T2；每项给位置/元件与建议动作）。
 * 2026-11-10（cf77c3a 复审 P0-1）：结论卡只列前 CARD_BLOCKING_MAX 项（确证
 * 差异优先），其余交给复核队列——真实子集曾在卡片上铺开 379 行黄条 */
const CARD_BLOCKING_MAX = 5
const allBlocking = computed(() => props.analysis.verdict?.blocking ?? [])
const blockingItems = computed(() =>
  [...allBlocking.value]
    .sort((a, b) => Number(!!b.fail_impact) - Number(!!a.fail_impact))
    .slice(0, CARD_BLOCKING_MAX))
const blockingOverflow = computed(() => allBlocking.value.length - blockingItems.value.length)
const queueCount = computed(() => props.analysis.review_queue?.length ?? 0)

const KIND_LABELS: Record<string, string> = {
  confirmed_variant: '确证差异',
  unresolved_variant: '未决差异',
  unresolved_site: '未决位点',
  n_in_cds: 'CDS 内 N/模糊调用',
  mixed_variant: '混合等位',
  mixed_sample: '疑似混合样品',
  unaligned_hq_segment: '端部高质量未比对',
  structural_breakpoint: '结构断点',
  critical_element_variant: '关键元件差异',
  junction_variant: '接合区差异',
  roi_uncovered: '目标未覆盖',
  roi_unverified: '目标未验证',
  poly_unreliable: 'poly 计数不可信',
  dropout: '信号骤降',
  partial_alignment: '部分比对',
  read_failed: 'read 解析失败',
  primer_mismatch: '引物不符',
  orf_annotation_suspect: 'ORF 校正存疑',
  overlap_discordance: '重叠区分歧',
  allele_mismatch: '等位基因不符',
  // 步骤 8（2026-11-17）：补齐 verdict 产出但此前无标签的 kind
  seq_overlap_peaks: '单 read 套峰',
  poly_large_deletion: 'poly 大量缺失',
  mixed_template: '疑似混合模板',
  structural_breakpoint_unconfirmed: '结构断点（未印证）',
  minor_af_site: '低丰度双峰',
  critical_element_unverified: '关键元件未验证',
  end_junction_unverified: '端部接合未验证',
  roi_insufficient_bp: '目标覆盖不足',
  scope_uncovered: '范围未覆盖',
  scope_beyond_primer: '范围超出引物',
  scope_read_shortfall: '范围 read 不足',
  scope_single_strand: '范围仅单链',
  read_local_mixed: 'read 局部套峰',
  reviewed_artifact: '复核判伪',
  synonymous_variant: '同义突变',
  out_of_scope_variant: '范围外差异',
  out_of_scope_unresolved: '范围外未决',
  unannotated_element: '未注释元件',
  primer_unverified: '引物未验证',
}

// 与后端 render_impact._PREFIXES 一致
const IMPACT_PREFIXES = ['⚠ 范围外发现 ', '  ↳ 附带发现 ', '注意：另有 ', '注意：范围外未完整覆盖']
const IMPACT_CAT: Record<string, string> = {
  ori: '复制原点', resistance: '抗性基因', marker: '筛选标记', promoter: '启动子', rbs: 'SD/Kozak',
  recomb: '重组位点', cds: 'CDS', terminator: '终止子', polya: 'polyA 信号', tag: '标签',
  primer_bind: '引物结合区', regulatory_inferred: '推定调控区', other: '元件', enzyme: '设计酶位点',
  backbone: '骨架',
}
const impact = computed(() => props.analysis.verdict?.impact ?? null)
const impactRows = computed(() => {
  const imp = impact.value
  if (!imp) return []
  const adv = new Set(imp.advisories)
  const byId = new Map(imp.items.map((i) => [i.item_id, i]))
  return imp.shown.map((id) => byId.get(id)).filter((i): i is NonNullable<typeof i> => !!i).map((i) => ({
    key: i.item_id,
    level: i.level,
    // 范围外关键元件确证出错 → 红字（用户 2026-11-17 23:27）
    red: adv.has(i.item_id),
    name: i.target.name,
    cat: IMPACT_CAT[i.target.category] ?? i.target.category,
    sites: i.consequences.slice(0, 3).map((c) =>
      `位置 ${c.ref_pos}${c.consequence ? ' ' + c.consequence : ''}（${c.status === 'confirmed' ? '确证' : '未决'}）`,
    ).join('；') + (i.consequences.length > 3 ? ` 等 ${i.consequences.length} 处` : ''),
    note: [i.coverage === 'partial' ? '部分覆盖' : '', i.cap_applied ? '来源未确证，封顶 P2' : ''].filter(Boolean).join('，'),
  }))
})

const blockingPos = (b: VerdictItem) =>
  b.ref_start ? (b.ref_end && b.ref_end !== b.ref_start ? `${b.ref_start}–${b.ref_end}` : `${b.ref_start}`) : ''

/** 区间裁决行拆分：裁决词（高质量覆盖排除…无需核对）绿色强调，其余正常色 */
const resolvedParts = (l: string) => {
  const i = l.indexOf('高质量覆盖排除')
  return i >= 0 ? { head: l.slice(0, i), tail: l.slice(i) } : { head: l, tail: '' }
}

/** 结构化裁决行（T2）：resolved_regions 存在时优先结构化渲染，
 *  文本行匹配只作为旧记录的回退 */
const resolvedRegionList = computed(() => props.analysis.resolved_regions ?? [])

/** CDS 结论卡的覆盖标签 */
function cdsCoverageLabel(c: { coverage_status: string; covered_percent: number }): string {
  if (c.coverage_status === 'uncovered') return '未覆盖'
  if (c.coverage_status === 'full') return '完整覆盖'
  return `覆盖 ${c.covered_percent}%`
}

// 未覆盖的 CDS 不进卡片：部分测序是常规策略，未测区域按设计序列对待，
// 列一堆“未覆盖”条目只会稀释真正有判读结果的编码区
const judgedCdsReports = computed(() =>
  (props.analysis.cds_reports ?? []).filter((c) => c.coverage_status !== 'uncovered'))

/** 元件名+起点 → 对应 CDS 蛋白判读（工作台右侧栏合并渲染，消除 CDS 与元件重复列两遍） */
const cdsByKey = computed(() => {
  const m = new Map<string, CdsReport>()
  for (const c of judgedCdsReports.value) {
    m.set(`${c.name}:${c.start}`, c)
    if (!m.has(c.name)) m.set(c.name, c)
  }
  return m
})
function matchedCds(e: { name: string; start: number }): CdsReport | undefined {
  return cdsByKey.value.get(`${e.name}:${e.start}`) ?? cdsByKey.value.get(e.name)
}
/** 工作台模式下已被元件验收矩阵吸收的 CDS 不再另起第二张大卡；未被吸收的（如无 element_verdicts 的记录）照常显示 */
const standaloneCdsReports = computed(() => {
  if (!props.compactRail || !inScopeElements.value.length) return judgedCdsReports.value
  const shownNames = new Set(inScopeElements.value.map((e) => e.name))
  return judgedCdsReports.value.filter((c) => !shownNames.has(c.name))
})

// SO 标准后果词表 → 中文标签与影响等级（VEP/snpEff 同款分级）
const SO_LABELS: Record<string, string> = {
  stop_gained: '无义突变',
  stop_lost: '终止丢失',
  start_lost: '起始丢失',
  frameshift_variant: '移码',
  inframe_insertion: '框内插入',
  inframe_deletion: '框内缺失',
  missense_variant: '错义',
  synonymous_variant: '同义',
}
const SO_HIGH = new Set(['stop_gained', 'stop_lost', 'start_lost', 'frameshift_variant'])
const SO_MID = new Set(['inframe_insertion', 'inframe_deletion', 'missense_variant'])
function soLevel(t: string): string {
  if (SO_HIGH.has(t)) return 'high'
  if (SO_MID.has(t)) return 'mid'
  return 'low'
}
</script>

<template>
  <!-- 1. 元件与编码区（CDS）红绿灯验收矩阵（工作台模式合并渲染，彻底消除同一基因列两遍） -->
  <div class="conclusion-card rail-panel elements-card" v-if="inScopeElements.length || outScopeCount">
    <div class="rail-panel-head">
      <h4 class="section-title">元件验收矩阵</h4>
      <span class="map-sub">点击定位峰图</span>
    </div>
    <div class="rail-panel-body compact-list">
      <div v-for="e in inScopeElements" :key="e.name + e.start" class="cds-row clickable-row elem-row"
           :title="`点击定位到 ${e.name}（${e.start}–${e.end}）`"
           @click="e.start && emit('jump-pos', e.start)">
        <span class="cds-dot" :class="e.status === 'ok' ? 'pass' : (matchedCds(e)?.protein_identical === true ? 'mid' : 'fail')"></span>
        <div class="cds-main">
          <div class="elem-top">
            <span class="cds-name">{{ e.name }}</span>
            <span class="cds-cov" :class="e.status === 'ok' ? 'full' : 'partial'">
              <template v-if="compactRail && matchedCds(e)">
                {{ matchedCds(e)!.protein_identical === false ? '蛋白改变'
                   : matchedCds(e)!.pending_low_confidence ? `蛋白一致 · ${matchedCds(e)!.pending_low_confidence} 处待核`
                   : '蛋白一致' }}
              </template>
              <template v-else>{{ ELEMENT_STATUS_LABEL[e.status] ?? e.status }} · {{ e.coverage ?? 0 }}%</template>
            </span>
          </div>
          <div class="elem-meta">
            <span class="cds-coord">{{ e.start }}–{{ e.end }} · {{ e.type === 'junction' ? '接合区' : e.type }} · {{ e.coverage ?? 0 }}%<template v-if="compactRail && matchedCds(e)?.ref_protein_length"> · {{ matchedCds(e)!.ref_protein_length }} aa</template></span>
            <span v-for="t in (compactRail ? matchedCds(e)?.consequences ?? [] : [])" :key="t" class="cds-so" :class="soLevel(t)">{{ SO_LABELS[t] ?? t }}</span>
            <span v-if="e.issues && !(compactRail && matchedCds(e)?.pending_low_confidence)" class="cds-so mid">{{ e.issues }} 处问题</span>
          </div>
        </div>
      </div>
      <div v-if="outScopeCount" class="out-scope-bar">
        <button class="out-scope-btn" @click="showOutOfScope = !showOutOfScope">
          {{ showOutOfScope ? '▾ 收起范围外元件' : `▸ ${outScopeCount} 个范围外元件未评估（声明包含后重算）` }}
        </button>
        <div v-if="showOutOfScope" class="out-scope-names">
          {{ elementRows.filter((e) => !e.in_scope).map((e) => e.name).join(' · ') }}
        </div>
      </div>
    </div>
  </div>

  <!-- 2. CDS 编码区测序结论（仅显示未被元件矩阵吸收的 CDS，避免右侧栏重复刷屏） -->
  <div class="conclusion-card rail-panel cds-card" v-if="standaloneCdsReports.length">
    <div class="rail-panel-head">
      <h4 class="section-title">编码区（CDS）测序结论</h4>
      <span class="map-sub">{{ standaloneCdsReports.length }} 个已覆盖</span>
    </div>
    <div class="rail-panel-body compact-list">
      <div v-for="c in standaloneCdsReports" :key="c.name + c.start" class="cds-row clickable-row"
           :title="`点击定位到 ${c.name} 起点 ${c.start}`"
           @click="c.start && emit('jump-pos', c.start)">
        <span class="cds-dot" :class="c.protein_identical === null ? 'na' : (c.protein_identical ? 'pass' : 'fail')"></span>
        <div class="cds-main">
          <p class="cds-name">
            {{ c.name }}
            <span class="cds-coord">{{ cdsSpan(c) }}（{{ c.strand === '-' ? '反向' : '正向' }}）</span>
            <span class="cds-cov" :class="c.coverage_status">{{ cdsCoverageLabel(c) }}</span>
            <span v-for="t in c.consequences ?? []" :key="t" class="cds-so" :class="soLevel(t)">{{ SO_LABELS[t] ?? t }}</span>
            <span v-if="c.pending_low_confidence" class="cds-so mid"
                  title="未决变异（伪影与低频真实变异均无法排除）未计入本结论，见结论末尾待复核说明">待复核 {{ c.pending_low_confidence }} 处</span>
          </p>
          <p class="cds-verdict">{{ c.verdict }}</p>
          <p class="cds-detail" v-if="c.protein_identical === false">
            <span v-if="c.premature_stop_aa">无义突变：翻译提前终止于第 {{ c.premature_stop_aa }} aa</span>
            <span v-if="c.frameshift_count">移码 {{ c.frameshift_count }} 处</span>
            <span v-if="c.ref_protein_length != null && c.alt_protein_length != null && c.ref_protein_length !== c.alt_protein_length">蛋白长度 {{ c.ref_protein_length }} → {{ c.alt_protein_length }} aa</span>
            <span v-if="c.aa_changes?.length">氨基酸替换（{{ c.aa_changes.slice(0, 5).join('、') }}{{ c.aa_changes.length > 5 ? '…' : '' }}）</span>
          </p>
        </div>
      </div>
    </div>
  </div>

  <!-- 3. 异常行动清单与结论明细卡 -->
  <div class="conclusion-card rail-panel" :class="{ fail: headLine.kind === 'fail' }">
    <div class="rail-panel-head">
      <template v-if="compactRail && blockingItems.length">
        <h4 class="section-title">
          异常与行动清单
          <span class="verdict-badge" :class="statusBadge?.status ?? 'pending'">{{ allBlocking.length }} 项</span>
        </h4>
        <span class="map-sub">点击卡片定位峰图</span>
      </template>
      <p v-else class="conclusion-head" :class="headLine.kind">
        {{ headLine.text }}
        <span v-if="statusBadge" class="verdict-badge" :class="statusBadge.status">{{ statusBadge.label }}</span>
      </p>
    </div>
    <div class="rail-panel-body">
      <!-- 解析层告警 -->
      <ul v-if="analysis.warnings?.length" class="parse-warnings">
        <li v-for="(w, i) in analysis.warnings" :key="i" class="parse-warning">⚠ {{ w }}</li>
      </ul>

      <!-- 阻断项按 verdict.blocking 竖排行动卡片化（点击定位左侧峰图） -->
      <ul v-if="blockingItems.length" class="verdict-blocking">
        <li v-for="(b, i) in blockingItems" :key="i" class="verdict-blocking-item"
            :class="[b.kind, { clickable: !!b.ref_start }]"
            :title="b.ref_start ? `点击定位到参考位置 ${b.ref_start}` : undefined"
            @click="b.ref_start && emit('jump-pos', b.ref_start)">
          <div class="vb-top">
            <span class="vb-kind">{{ KIND_LABELS[b.kind] ?? b.kind }}</span>
            <span v-if="blockingPos(b)" class="vb-pos">{{ blockingPos(b) }}</span>
            <span v-if="b.element" class="vb-element">{{ b.element }}</span>
            <span v-if="b.ref_start" class="vb-ops">
              <button type="button" class="vb-ev-btn" title="打开该位点 ±10bp 证据包"
                      @click.stop="emit('open-evidence', b.ref_start!)">证据包</button>
              <span class="vb-jump">定位 →</span>
            </span>
          </div>
          <div class="vb-detail">{{ b.detail }}</div>
          <div v-if="b.action" class="vb-action">{{ b.action }}</div>
        </li>
        <li v-if="blockingOverflow > 0" class="verdict-blocking-more">
          另 {{ blockingOverflow }} 项未展开<template v-if="queueCount">，复核队列已合并为 {{ queueCount }} 项</template>
        </li>
      </ul>

      <!-- 区间裁决行 -->
      <div v-if="resolvedRegionList.length || conclusionParts.resolved.length" class="resolved-regions">
        <div v-for="(r, i) in resolvedRegionList" :key="'sr' + i" class="resolved-region-line"
             :title="`源 read ${r.source_read}（${r.direction === '-' ? '反向' : '正向'}）报出 ${r.variant_count} 处差异，由 ${r.verifier_reads.join('、') || '其他引物'} 高质量覆盖排除${r.verifier_quality ? '（' + r.verifier_quality + '）' : ''}`">
          差异区间 {{ r.ref_range }}：{{ r.source_read }}（{{ r.direction === '-' ? '反向' : '正向' }}<template v-if="r.primer_range"> | 引物内坐标 {{ r.primer_range }}</template>）报出 {{ r.variant_count }} 处差异 →
          已被 {{ r.verifier_reads.join('、') || '其他引物' }} <span class="resolved-verdict">高质量覆盖排除{{ r.verifier_quality ? '，' + r.verifier_quality : '' }}，无需核对</span>
        </div>
        <template v-if="!resolvedRegionList.length">
          <div v-for="(l, i) in conclusionParts.resolved" :key="i" class="resolved-region-line"
               :title="`旧记录无结构化裁决行，位置与互检证据见变体清单（cross_read_resolved 标注）`">
            {{ resolvedParts(l).head }}<span class="resolved-verdict">{{ resolvedParts(l).tail }}</span>
          </div>
        </template>
      </div>

      <!-- 范围外附带发现 -->
      <div v-if="impactRows.length || impact?.full_ok || impact?.unassessed?.length" class="impact-layer">
        <p class="impact-title">附带发现（需测范围外，不影响本次判定）</p>
        <ul v-if="impactRows.length" class="impact-list">
          <li v-for="r in impactRows" :key="r.key" class="impact-item" :class="{ red: r.red }">
            <span class="impact-level">{{ r.level }}</span>
            <span class="impact-name">{{ r.name }}（{{ r.cat }}）</span>
            <span class="impact-sites">{{ r.sites }}</span>
            <span v-if="r.note" class="impact-note">{{ r.note }}</span>
          </li>
        </ul>
        <p v-if="impact?.full_ok" class="impact-tail">另有 {{ impact.full_ok }} 个元件完整覆盖，未见异常</p>
        <p v-if="impact?.unassessed?.length" class="impact-tail">
          未评估（范围外、未完整覆盖）：{{ impact.unassessed.map((u) => u.name).join('、') }}
        </p>
      </div>

      <!-- 当已有结构化 blocking 时，原始纯文本结论收入折叠抽屉避免重复刷屏；旧记录直接展示 -->
      <details v-if="blockingItems.length && conclusionParts.main" class="raw-prose-fold">
        <summary>▸ 查看算法原始结论全文（审计/复制用）</summary>
        <p class="conclusion-text raw-prose-body">{{ conclusionParts.main }}</p>
      </details>
      <p v-else-if="conclusionParts.main" class="conclusion-text">{{ conclusionParts.main }}</p>

      <button v-if="conclusionParts.low.length" class="lowconf-toggle" @click="showLowConf = !showLowConf">
        {{ showLowConf ? '▾ 收起未决差异' : `▸ ${conclusionParts.low.filter((l) => !l.trimStart().startsWith('↳')).length} 处未决差异已折叠（需人工核对峰图，展开逐条核对）` }}
      </button>
      <p v-if="showLowConf && conclusionParts.low.length" class="conclusion-text lowconf-lines">{{ conclusionParts.low.join('\n') }}</p>
      <button v-if="conclusionParts.mixed.length" class="lowconf-toggle" @click="showMixedDetail = !showMixedDetail">
        {{ showMixedDetail ? '▾ 收起双峰位点范围' : `▸ ${conclusionParts.mixed.length} 条 read 的双峰位点范围已折叠（read 坐标，展开核对是否落在首尾）` }}
      </button>
      <p v-if="showMixedDetail && conclusionParts.mixed.length" class="conclusion-text lowconf-lines">{{ conclusionParts.mixed.join('\n') }}</p>

      <!-- 紧凑覆盖概览与缺口摘要（工作台右侧栏模式隐藏与 MatchMap/顶栏重复的绿条与引擎行，仅留缺口提醒） -->
      <div v-if="!compactRail || analysis.coverage_gaps?.length" class="cov-compact">
        <template v-if="!compactRail">
          <div class="conclusion-meta">
            <span>引擎: {{ analysis.engine }}</span>
            <span>共识覆盖率: {{ analysis.consensus.coverage_percent }}%</span>
            <span>差异: {{ analysis.variants.length }} 处</span>
          </div>
          <div class="coverage-bar">
            <div
              v-for="(seg, i) in coverageSegments"
              :key="i"
              class="coverage-seg"
              :style="{ left: seg.left + '%', width: seg.width + '%' }"
            ></div>
          </div>
          <div class="coverage-labels"><span>1</span><span>{{ analysis.reference_length }} bp</span></div>
        </template>
        <p class="coverage-gaps" v-if="analysis.coverage_gaps?.length">
          覆盖缺口 {{ analysis.coverage_gaps.length }} 段（按长度排序）：{{ gapSummary }}（未测区域按设计序列对待）
        </p>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 科研仪器风格右侧栏面板 */
.conclusion-card {
  flex: 0 0 auto;
  background: var(--color-surface-card); border: 1px solid var(--color-border-subtle); border-radius: var(--radius-md); overflow: hidden;
}
.conclusion-card.fail { border-color: var(--color-danger-border); }
.rail-panel-head {
  display: flex; align-items: center; justify-content: space-between; gap: var(--space-2);
  padding: var(--space-2) var(--space-3); background: var(--color-surface-page); border-bottom: 1px solid var(--color-border-subtle);
}
.conclusion-card.fail .rail-panel-head { background: var(--color-danger-bg); border-bottom-color: var(--color-danger-border); }
.rail-panel-body { padding: var(--space-3) var(--space-3); }
.rail-panel-body.compact-list { padding: var(--space-1) var(--space-2); }

.section-title { font-size: var(--font-size-sm); }
.map-sub { font-size: var(--font-size-xs); color: var(--color-text-muted); font-weight: var(--font-weight-regular); }

.conclusion-head { font-weight: var(--font-weight-bold); font-size: var(--font-size-sm); line-height: var(--line-height-tight); white-space: pre-wrap; margin: 0; }
.conclusion-head.ok { color: var(--color-success-ink); }
.conclusion-head.fail { color: var(--color-danger); }
.conclusion-head.warn { color: var(--color-warning-ink); }

.verdict-badge { font-size: var(--font-size-2xs); font-weight: var(--font-weight-semibold); padding: var(--space-1) var(--space-2); border-radius: var(--radius-pill); margin-left: var(--space-2); vertical-align: 1px; background: var(--color-border-subtle); color: var(--color-text-muted); }
.verdict-badge.pass { background: var(--color-success-bg); color: var(--color-success-ink); }
.verdict-badge.fail { background: var(--color-danger-bg); color: var(--color-danger-ink); }
.verdict-badge.pending, .verdict-badge.mixed, .verdict-badge.partial,
.verdict-badge.insufficient, .verdict-badge.failed_reads { background: var(--color-warning-bg); color: var(--color-warning-ink); }

/* 竖排行动卡片（彻底告别挤在一起的横排杂乱列表） */
.verdict-blocking { list-style: none; margin: 0 0 var(--space-2); padding: 0; display: flex; flex-direction: column; gap: var(--space-2); }
.verdict-blocking-item {
  padding: var(--space-2) var(--space-3); border: 1px solid var(--color-border-subtle); border-radius: var(--radius-sm); background: var(--color-surface-page);
  display: flex; flex-direction: column; gap: var(--space-1); font-size: var(--font-size-xs); transition: border-color var(--duration-fast) var(--ease-standard), background-color var(--duration-fast) var(--ease-standard);
}
.verdict-blocking-item.clickable { cursor: pointer; }
.verdict-blocking-item.clickable:hover { border-color: var(--color-info-border); background: var(--color-info-bg); }
.verdict-blocking-item.confirmed_variant, .verdict-blocking-item.mixed_variant { border-left: 3px solid #DC2626; }
.verdict-blocking-item.unresolved_site, .verdict-blocking-item.unresolved_variant,
.verdict-blocking-item.critical_element_unverified { border-left: 3px solid #D97706; }
.vb-top { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-1); }
.vb-kind {
  font-weight: var(--font-weight-bold); font-size: var(--font-size-xs); padding: var(--space-1) var(--space-2); border-radius: var(--radius-xs);
  background: #FEF3C7; color: #92400E;
}
.verdict-blocking-item.confirmed_variant .vb-kind,
.verdict-blocking-item.mixed_variant .vb-kind { background: #FEE2E2; color: #B91C1C; }
.vb-pos { font-family: var(--font-mono); font-weight: var(--font-weight-bold); color: var(--color-text-primary); font-size: var(--font-size-xs); }
.vb-element { color: var(--color-info); font-weight: var(--font-weight-semibold); font-size: var(--font-size-xs); }
.vb-ops { margin-left: auto; display: inline-flex; align-items: center; gap: var(--space-2); }
.vb-ev-btn {
  border: 1px solid var(--color-border-strong); background: var(--color-surface-card); color: var(--color-text-secondary); border-radius: var(--radius-xs);
  font-size: var(--font-size-2xs); padding: 0 var(--space-1); line-height: var(--line-height-base); cursor: pointer;
}
.vb-ev-btn:hover { border-color: var(--color-info-border); color: var(--color-info); }
.vb-jump { color: var(--color-info); font-size: var(--font-size-xs); font-weight: var(--font-weight-medium); }
.vb-detail { color: var(--color-text-secondary); line-height: var(--line-height-tight)5; }
.vb-action { color: var(--color-text-muted); font-size: var(--font-size-xs); }
.vb-action::before { content: '→ '; color: var(--color-text-muted); }
.verdict-blocking-more { padding: var(--space-1) var(--space-1); color: var(--color-text-muted); font-size: var(--font-size-xs); }

/* 元件 & CDS 验收红绿灯行 */
.cds-card, .elements-card { margin-top: 0; }
.cds-row { display: flex; gap: var(--space-2); padding: var(--space-2) var(--space-1); border-top: 1px solid var(--color-surface-sunken); align-items: flex-start; }
.cds-row:first-child { border-top: none; }
.clickable-row { cursor: pointer; border-radius: var(--radius-sm); transition: background-color var(--duration-fast) var(--ease-standard); }
.clickable-row:hover { background: var(--color-surface-page); }
.cds-dot { width: 9px; height: 9px; border-radius: 50%; margin-top: var(--space-1); flex: none; }
.cds-dot.pass { background: #16A34A; }
.cds-dot.fail { background: #DC2626; }
.cds-dot.na { background: #94A3B8; }
.cds-dot.mid { background: #D97706; }
.cds-main { flex: 1; min-width: 0; }
.elem-top { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); }
.elem-meta { display: flex; align-items: center; gap: var(--space-2); margin-top: var(--space-1); }
.cds-name { font-weight: var(--font-weight-semibold); font-size: var(--font-size-sm); color: var(--color-text-primary); margin: 0; }
.cds-coord { font-weight: var(--font-weight-regular); color: var(--color-text-muted); font-size: var(--font-size-xs); font-family: var(--font-mono); }
.cds-cov { font-size: var(--font-size-2xs); font-weight: var(--font-weight-semibold); padding: var(--space-1) var(--space-2); border-radius: var(--radius-pill); white-space: nowrap; }
.cds-cov.full { background: #DCFCE7; color: #166534; }
.cds-cov.partial { background: #FEF3C7; color: #92400E; }
.cds-cov.uncovered { background: #F1F5F9; color: #64748B; }
.cds-so { font-size: var(--font-size-2xs); padding: var(--space-1) var(--space-2); border-radius: var(--radius-pill); margin-left: var(--space-1); }
.cds-so.high { background: #FEE2E2; color: #991B1B; }
.cds-so.mid { background: #FEF3C7; color: #92400E; }
.cds-so.low { background: #EDF2EE; color: #475569; }
.cds-verdict { margin: var(--space-1) 0 0; font-size: var(--font-size-xs); color: var(--color-text-secondary); line-height: var(--line-height-tight)5; }
.cds-detail { margin: var(--space-1) 0 0; font-size: var(--font-size-xs); color: var(--color-danger); display: flex; flex-wrap: wrap; gap: var(--space-1) var(--space-3); }

.out-scope-bar { border-top: 1px solid var(--color-surface-sunken); padding: var(--space-2) var(--space-1) var(--space-1); }
.out-scope-btn { border: none; background: none; padding: 0; color: var(--color-text-muted); font-size: var(--font-size-xs); cursor: pointer; }
.out-scope-btn:hover { color: var(--color-text-primary); }
.out-scope-names { margin-top: var(--space-1); font-size: var(--font-size-xs); color: var(--color-text-muted); line-height: var(--line-height-base); }

.raw-prose-fold { margin: var(--space-2) 0; border: 1px solid var(--color-border-subtle); border-radius: var(--radius-sm); background: var(--color-surface-page); }
.raw-prose-fold summary { cursor: pointer; list-style: none; padding: var(--space-1) var(--space-2); font-size: var(--font-size-xs); color: var(--color-text-muted); }
.raw-prose-fold summary:hover { color: var(--color-text-primary); }
.raw-prose-body {
  margin: 0; padding: var(--space-2) var(--space-2); border-top: 1px solid var(--color-border-subtle); background: var(--color-surface-card);
  font-weight: var(--font-weight-regular); font-size: var(--font-size-xs); color: var(--color-text-secondary); line-height: var(--line-height-base);
}
.conclusion-text { font-weight: var(--font-weight-medium); font-size: var(--font-size-sm); color: var(--color-text-secondary); white-space: pre-wrap; margin: 0 0 var(--space-2); line-height: var(--line-height-base); }

.impact-layer { margin: var(--space-1) 0 var(--space-2); padding: var(--space-2) var(--space-2); border-left: 3px solid var(--color-border-strong); background: var(--color-surface-page); border-radius: 0 var(--radius-sm) var(--radius-sm) 0; }
.impact-title { font-size: var(--font-size-xs); font-weight: var(--font-weight-semibold); color: var(--color-text-secondary); margin: 0 0 var(--space-1); }
.impact-list { list-style: none; margin: 0; padding: 0; }
.impact-item { font-size: var(--font-size-xs); margin: var(--space-1) 0; color: var(--color-text-secondary); }
.impact-item.red { color: #B91C1C; font-weight: var(--font-weight-semibold); }
.impact-level { display: inline-block; min-width: 1.6rem; margin-right: var(--space-1); font-weight: var(--font-weight-bold); }
.impact-sites { margin-left: var(--space-1); }
.impact-note { margin-left: var(--space-1); color: var(--color-text-muted); font-weight: var(--font-weight-regular); }
.impact-tail { font-size: var(--font-size-xs); color: var(--color-text-muted); margin: var(--space-1) 0 0; }

.parse-warnings { list-style: none; margin: 0 0 var(--space-2); padding: 0; }
.parse-warning {
  font-size: var(--font-size-xs); color: var(--color-warning-ink); background: var(--color-warning-bg);
  border: 1px solid var(--color-warning-border); border-left: 3px solid var(--color-warning-border);
  border-radius: var(--radius-sm); padding: var(--space-1) var(--space-2); margin-bottom: var(--space-1);
}
.resolved-regions { margin: var(--space-1) 0 var(--space-2); }
.resolved-region-line {
  font-size: var(--font-size-xs); color: #475569; background: #F0FDF4;
  border: 1px solid #BBF7D0; border-left: 3px solid #16A34A;
  border-radius: var(--radius-sm); padding: var(--space-1) var(--space-2); margin-bottom: var(--space-1);
}
.resolved-verdict { color: #166534; font-weight: var(--font-weight-semibold); }
.lowconf-toggle {
  display: inline-block; margin: var(--space-1) 0 var(--space-1); padding: var(--space-1) var(--space-2);
  font-size: var(--font-size-xs); color: #92400E; background: #FFFBEB;
  border: 1px solid #FDE68A; border-radius: var(--radius-sm); cursor: pointer;
}
.lowconf-toggle:hover { background: #FEF3C7; }
.lowconf-lines { font-weight: var(--font-weight-regular); font-size: var(--font-size-xs); color: #92400E; }

.cov-compact { margin-top: var(--space-2); padding-top: var(--space-2); border-top: 1px solid var(--color-surface-sunken); }
.conclusion-meta { display: flex; flex-wrap: wrap; gap: var(--space-1) var(--space-4); font-size: var(--font-size-xs); color: var(--color-text-muted); margin-bottom: var(--space-1); }
.coverage-bar { position: relative; height: 6px; background: var(--color-border-subtle); border-radius: var(--radius-pill); overflow: hidden; }
.coverage-seg { position: absolute; top: 0; bottom: 0; background: #16A34A; }
.coverage-labels { display: flex; justify-content: space-between; font-size: var(--font-size-2xs); color: var(--color-text-muted); margin-top: var(--space-1); font-family: var(--font-mono); }
.coverage-gaps { margin: var(--space-1) 0 0; font-size: var(--font-size-xs); color: #92400E; line-height: var(--line-height-tight); }
</style>
