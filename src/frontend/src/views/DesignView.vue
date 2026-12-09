<script setup lang="ts">
import { ref, computed, onBeforeUnmount, onMounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import type { DesignRequest, DesignVectorPayload, VectorInfo, CodonTable } from '@/types'
import {
  submitDesign, getVectors, getCodonTables, getEnzymes, getRestrictionPreview, formatApiError
} from '@/api'
import type { InsertDirection, RestrictionPreview } from '@/types'
import DesignSequenceAndVectorSection from '@/components/design/DesignSequenceAndVectorSection.vue'
import DesignCloningStrategySection from '@/components/design/DesignCloningStrategySection.vue'
import DesignOptimizationSection from '@/components/design/DesignOptimizationSection.vue'
import DesignPreviewSection from '@/components/design/DesignPreviewSection.vue'
import {
  AMINO_ACID_CHARS, cleanSequence, DEFINITE_DNA_CHARS, describeUnsupportedChars,
  findUnsupportedChars, normalizeSequenceInput, parseNamedSequence,
} from '@/utils/sequence'
import { clearDesignDraft, loadDesignDraft, saveDesignDraft } from '@/utils/designDraft'

const router = useRouter()

// 表单状态
const sequenceType = ref<'amino_acid' | 'dna'>('amino_acid')
const sequence = ref('')
const sequenceName = ref('insert')
// 5′ 前置 / 3′ 尾随固定 DNA 接头（基因方向）：Kozak、标签编码区等既定序列，
// 后端原样拼进插入序列，不参与密码子优化
const upstreamFlank = ref('')
const downstreamFlank = ref('')
const showFlanks = ref(false)
const vectorId = ref('pET-28a')
// 载体来源：载体库（共享库）/ 本地上传 / 在线导入。后两者的一次性载体只随
// 本次设计提交，不写载体库（见 components/DesignVectorPicker.vue）
const vectorMode = ref<'library' | 'upload' | 'online'>('library')
const adhocVector = ref<DesignVectorPayload | null>(null)
const cloningMethod = ref<'gibson' | 'golden_gate' | 'restriction'>('gibson')
// 插入片段来源与克隆方法正交
const insertSource = ref<'pcr' | 'gene_synthesis'>('pcr')
const protocolLanguage = ref<'zh' | 'en'>('zh')

// 密码子优化
const optimizeCodons = ref(true)
const targetSpecies = ref('ecoli')
const gcMin = ref(40)
const gcMax = ref(60)

// 克隆参数
const homologyArm = ref(20)
const enzyme = ref('BsaI')
// 双酶切：5'/3' 端分别选择限制酶
const enzyme5 = ref('BamHI')
const enzyme3 = ref('EcoRI')
// 插入方向：默认由载体表达盒判定（auto）。用户要反义构建时勾「反向」，
// 自动判不出来（双向启动子/无注释）时用「正链/负链」手动指定。
const reverseInsert = ref(false)
const manualStrand = ref<'' | 'plus' | 'minus'>('')
const insertDirection = computed<InsertDirection>(() =>
  manualStrand.value || (reverseInsert.value ? 'reverse' : 'auto')
)
// NdeI/NcoI 这类位点自带 ATG（充当起始密码子）：默认自动去掉插入序列
// 开头的冗余 ATG，避免蛋白 N 端出现连续两个 Met（第一个 M 由位点提供）
const autoTrimStartCodon = ref(true)
// Gibson 线性化方式：双酶切（默认，主流实践）或单位点（旧模型）
const gibsonLinearization = ref<'double_digest' | 'single_site' | 'custom_arms'>('double_digest')
// 双酶切线性化时是否把位点重建回连接处（默认保留；关闭 = 无缝连接）
const keepRestrictionSites = ref(true)
// 自定义同源臂（custom_arms）：两条臂按同一方向粘贴，工具自动判取向
const customArm5 = ref('')
const customArm3 = ref('')
const designBackbonePrimers = ref(false)
// 质粒命名：序列名（默认）或加载体名前缀；预览 = 占位基因跑真实组装画成品构建体
const vectorNamePrefix = ref(false)
const preview = ref<RestrictionPreview | null>(null)
/** 酶在成品构建体上的切点数（预览响应带）：多切点酶输入时就看见，别等图谱猜 */
const enzymeCountBadges = computed<Record<string, number>>(() => preview.value?.enzyme_counts ?? {})
const previewLoading = ref(false)
const previewError = ref('')
const allowBackboneCuts = ref(false)  // 多切点知情确认（防抖 watch 里重置）
const selectedCutPair = ref<[number, number] | null>(null)  // 回收片段（null=自动推荐）
let previewTimer: ReturnType<typeof setTimeout> | null = null
let previewGen = 0
// 250ms 防抖取预览，别每次按键都打后端
const schedulePreview = () => {
  clearTimeout(previewTimer!)
  previewTimer = setTimeout(() => { previewTimer = null; fetchPreview() }, 250)
}

/** 基因长度估计：氨基酸按 aa×3，DNA 按碱基数（提交后以优化结果为准） */
const estimatedInsertLength = computed(() => {
  const raw = cleanSequence(sequence.value)
  if (!raw) return undefined
  const length = sequenceType.value === 'amino_acid'
    ? raw.replace(/\*/g, '').length * 3
    : raw.length
  return length >= 30 ? length : undefined
})

const previewApplicable = computed(() => {
  if (!(vectorMode.value !== 'library' ? !!adhocVector.value : !!vectorId.value)) return false
  // 限制性克隆、Gibson 双酶切线性化、自定义同源臂都有实时预览；
  // 单位点没有切点几何，不出图
  if (cloningMethod.value === 'restriction') {
    return !!enzyme5.value && !!enzyme3.value && enzyme5.value !== enzyme3.value
  }
  if (cloningMethod.value === 'gibson' && gibsonLinearization.value === 'double_digest') {
    return !!enzyme5.value && !!enzyme3.value && enzyme5.value !== enzyme3.value
  }
  // 自定义同源臂：两条臂都有内容就请求预览（定位判定在预览里直接给出）
  if (cloningMethod.value === 'gibson' && gibsonLinearization.value === 'custom_arms') {
    return customArm5.value.trim().length >= 15 && customArm3.value.trim().length >= 15
  }
  return false
})

async function fetchPreview() {
  const gen = ++previewGen
  if (!previewApplicable.value) {
    preview.value = null; previewError.value = ''; previewLoading.value = false
    return
  }
  previewLoading.value = true; previewError.value = ''
  const isGibson = cloningMethod.value === 'gibson' && gibsonLinearization.value === 'double_digest'
  const isArms = cloningMethod.value === 'gibson' && gibsonLinearization.value === 'custom_arms'
  try {
    const res = await getRestrictionPreview({
      ...(selectedCutPair.value && { cut_pair: selectedCutPair.value }),
      ...(isArms
        ? { homology_arm_5: customArm5.value.trim(), homology_arm_3: customArm3.value.trim() }
        : { enzymes: [enzyme5.value, enzyme3.value] }),
      ...(adhocVector.value
        ? { vector: { ...adhocVector.value } }  // 上传载体原样内联
        : { vector_id: vectorId.value }),
      insert_length: estimatedInsertLength.value,
      direction: insertDirection.value,
      cloning_method: isArms ? 'custom_arms' : isGibson ? 'gibson' : 'restriction',
      ...(isGibson ? { keep_restriction_sites: keepRestrictionSites.value } : {}),
    })
    if (gen !== previewGen) return
    preview.value = res
  } catch (e: any) {
    if (gen !== previewGen) return
    preview.value = null; previewError.value = formatApiError(e, '预览失败，不影响提交')
  } finally {
    if (gen === previewGen) previewLoading.value = false
  }
}

// 改酶/换载体/改方向/改序列长度都会让图变；重置输入时顺手清掉片段选择
// （标志位防止这次清空又触发下面的片段监听）
let pairResetByInputs = false
watch([cloningMethod, enzyme5, enzyme3, vectorId, adhocVector, estimatedInsertLength,
       insertDirection, gibsonLinearization, keepRestrictionSites, customArm5, customArm3],
  () => {
    allowBackboneCuts.value = false   // 输入变了，旧的知情确认/片段选择不再成立
    pairResetByInputs = selectedCutPair.value !== null
    selectedCutPair.value = null
    schedulePreview()
  })
// 选了别的回收片段 = 切除几何变了，预览必须重算（图/风险提示随片段变）
watch(selectedCutPair, () => {
  if (pairResetByInputs) { pairResetByInputs = false; return }
  schedulePreview()
})
// Gibson：定位同源重组位置的酶切位点（缺省 MCS 起点）
const gibsonSite = ref('')
// 全基因合成：需从优化序列排除的限制酶（多选）
const excludeEnzymes = ref<string[]>([])
// 排除位点只能靠同义密码子实现：只对「氨基酸输入 + 启用密码子优化」有意义。
// DNA 输入无法沉默突变，关闭优化时只是反翻译——两种情况都不展示、不提交该参数。
const excludeEnzymesApplicable = computed(() =>
  sequenceType.value === 'amino_acid'
  && optimizeCodons.value
)
const oligoLengthMin = ref(40)
const oligoLengthMax = ref(80)
const overlapLength = ref(20)

// 当前载体可供 Gibson 定位的酶：
// - 载体库载体 = 其 MCS 上的唯一酶位点
// - 一次性载体 = 全序列的唯一位点（后端按扫描结果给出；没有 MCS 注释时也能定位）
const currentVectorMcsEnzymes = computed(() =>
  adhocVector.value
    ? adhocVector.value.unique_enzymes || []
    : availableVectors.value.find(v => v.id === vectorId.value)?.mcs_enzymes || []
)

function setVectorMode(mode: 'library' | 'upload' | 'online') {
  if (mode === vectorMode.value) return
  vectorMode.value = mode
  // 换来源一律重选：否则切回载体库后仍会带着上一次的一次性载体提交
  adhocVector.value = null
}


// ==================== 表单草稿（切页/刷新不丢） ====================
// 用户报障：切到别的页面再回来，整张表单被清空。草稿存 sessionStorage
// （同标签页有效、关标签页即清除），读写都做形状校验，旧草稿不会把页面带坏。
function currentDraft() {
  return {
    sequenceType: sequenceType.value,
    sequence: sequence.value,
    sequenceName: sequenceName.value,
    upstreamFlank: upstreamFlank.value,
    downstreamFlank: downstreamFlank.value,
    vectorId: vectorId.value,
    vectorMode: vectorMode.value,
    adhocVector: adhocVector.value,
    cloningMethod: cloningMethod.value,
    insertSource: insertSource.value,
    protocolLanguage: protocolLanguage.value,
    optimizeCodons: optimizeCodons.value,
    targetSpecies: targetSpecies.value,
    gcMin: gcMin.value,
    gcMax: gcMax.value,
    homologyArm: homologyArm.value,
    enzyme: enzyme.value,
    enzyme5: enzyme5.value,
    enzyme3: enzyme3.value,
    reverseInsert: reverseInsert.value,
    manualStrand: manualStrand.value,
    autoTrimStartCodon: autoTrimStartCodon.value,
    gibsonSite: gibsonSite.value,
    gibsonLinearization: gibsonLinearization.value,
    customArm5: customArm5.value,
    customArm3: customArm3.value,
    designBackbonePrimers: designBackbonePrimers.value,
    keepRestrictionSites: keepRestrictionSites.value,
    vectorNamePrefix: vectorNamePrefix.value,
    excludeEnzymes: [...excludeEnzymes.value],
    oligoLengthMin: oligoLengthMin.value,
    oligoLengthMax: oligoLengthMax.value,
    overlapLength: overlapLength.value
  }
}

function isAdhocVectorDraft(v: any): v is DesignVectorPayload {
  return !!v && typeof v === 'object'
    && typeof v.id === 'string' && typeof v.name === 'string'
    && typeof v.sequence === 'string' && v.sequence.length > 0
    && Array.isArray(v.features)
    && (v.topology === 'circular' || v.topology === 'linear')
}

function applyDraft(d: Record<string, any>) {
  const oneOf = <T extends string>(v: any, allowed: readonly T[], fallback: T): T =>
    allowed.includes(v) ? (v as T) : fallback
  const num = (v: any, fallback: number) =>
    (typeof v === 'number' && Number.isFinite(v) ? v : fallback)

  sequenceType.value = oneOf(d.sequenceType, ['amino_acid', 'dna'] as const, 'amino_acid')
  if (typeof d.sequence === 'string') sequence.value = d.sequence
  if (typeof d.sequenceName === 'string' && d.sequenceName) sequenceName.value = d.sequenceName
  if (typeof d.upstreamFlank === 'string') upstreamFlank.value = d.upstreamFlank
  if (typeof d.downstreamFlank === 'string') downstreamFlank.value = d.downstreamFlank
  if (upstreamFlank.value || downstreamFlank.value) showFlanks.value = true
  if (typeof d.vectorId === 'string' && d.vectorId) vectorId.value = d.vectorId
  vectorMode.value = oneOf(d.vectorMode, ['library', 'upload', 'online'] as const, 'library')
  adhocVector.value = isAdhocVectorDraft(d.adhocVector) ? d.adhocVector : null
  // 恢复的是一次性载体但来源模式丢了：按载体来源兜底，避免「选了载体却当载体库」
  if (adhocVector.value && vectorMode.value === 'library') vectorMode.value = 'upload'
  cloningMethod.value = oneOf(d.cloningMethod, ['gibson', 'golden_gate', 'restriction'] as const, 'gibson')
  insertSource.value = oneOf(d.insertSource, ['pcr', 'gene_synthesis'] as const, 'pcr')
  protocolLanguage.value = oneOf(d.protocolLanguage, ['zh', 'en'] as const, 'zh')
  if (typeof d.optimizeCodons === 'boolean') optimizeCodons.value = d.optimizeCodons
  if (typeof d.targetSpecies === 'string' && d.targetSpecies) targetSpecies.value = d.targetSpecies
  gcMin.value = num(d.gcMin, gcMin.value)
  gcMax.value = num(d.gcMax, gcMax.value)
  homologyArm.value = num(d.homologyArm, homologyArm.value)
  if (typeof d.enzyme === 'string' && d.enzyme) enzyme.value = d.enzyme
  if (typeof d.enzyme5 === 'string' && d.enzyme5) enzyme5.value = d.enzyme5
  if (typeof d.enzyme3 === 'string' && d.enzyme3) enzyme3.value = d.enzyme3
  if (typeof d.reverseInsert === 'boolean') reverseInsert.value = d.reverseInsert
  manualStrand.value = oneOf(d.manualStrand, ['', 'plus', 'minus'] as const, '')
  if (typeof d.autoTrimStartCodon === 'boolean') autoTrimStartCodon.value = d.autoTrimStartCodon
  if (typeof d.gibsonSite === 'string') gibsonSite.value = d.gibsonSite
  gibsonLinearization.value = oneOf(d.gibsonLinearization,
    ['double_digest', 'single_site', 'custom_arms'] as const, 'double_digest')
  if (typeof d.customArm5 === 'string') customArm5.value = d.customArm5
  if (typeof d.customArm3 === 'string') customArm3.value = d.customArm3
  designBackbonePrimers.value = d.designBackbonePrimers === true
  keepRestrictionSites.value = d.keepRestrictionSites !== false
  vectorNamePrefix.value = d.vectorNamePrefix === true
  if (Array.isArray(d.excludeEnzymes)) {
    excludeEnzymes.value = d.excludeEnzymes.filter((x: any) => typeof x === 'string')
  }
  oligoLengthMin.value = num(d.oligoLengthMin, oligoLengthMin.value)
  oligoLengthMax.value = num(d.oligoLengthMax, oligoLengthMax.value)
  overlapLength.value = num(d.overlapLength, overlapLength.value)
}

const restoredDraft = loadDesignDraft()
if (restoredDraft) applyDraft(restoredDraft as Record<string, any>)

let draftTimer: ReturnType<typeof setTimeout> | null = null

// 输入频繁（粘贴长序列）时不必每次按键都写存储，400ms 合并一次
watch(currentDraft, (draft) => {
  if (draftTimer) clearTimeout(draftTimer)
  draftTimer = setTimeout(() => {
    draftTimer = null
    saveDesignDraft(draft)
  }, 400)
})

onBeforeUnmount(() => {
  // 离开页面时按当前值补写一次：Vue 的 watch 默认在下一帧批处理，
  // 「输完立刻点别的页面」时 watcher 可能还没跑，只靠计时器会丢掉最后几个字符
  if (draftTimer) {
    clearTimeout(draftTimer)
    draftTimer = null
  }
  if (previewTimer) {
    clearTimeout(previewTimer)
    previewTimer = null
  }
  saveDesignDraft(currentDraft())
})

function requestClearForm() {
  // 第一次点击只进入确认态，避免误触清空整张已保存草稿。
  if (!clearConfirm.value) {
    clearConfirm.value = true
    return
  }
  clearConfirm.value = false
  clearForm()
}

function clearForm() {
  clearDesignDraft()
  sequence.value = ''
  sequenceName.value = 'insert'
  upstreamFlank.value = ''
  downstreamFlank.value = ''
  showFlanks.value = false
  sequenceType.value = 'amino_acid'
  vectorMode.value = 'library'
  vectorId.value = availableVectors.value[0]?.id || 'pET-28a'
  adhocVector.value = null
  cloningMethod.value = 'gibson'
  insertSource.value = 'pcr'
  optimizeCodons.value = true
  targetSpecies.value = 'ecoli'
  gcMin.value = 40
  gcMax.value = 60
  homologyArm.value = 20
  enzyme.value = Object.keys(ggEnzymeMap.value)[0] || 'BsaI'
  enzyme5.value = 'BamHI'
  enzyme3.value = 'EcoRI'
  reverseInsert.value = false
  manualStrand.value = ''
  autoTrimStartCodon.value = true
  preview.value = null
  previewError.value = ''
  allowBackboneCuts.value = false
  selectedCutPair.value = null
  gibsonSite.value = ''
  gibsonLinearization.value = 'double_digest'
  customArm5.value = ''; customArm3.value = ''
  keepRestrictionSites.value = true
  vectorNamePrefix.value = false
  excludeEnzymes.value = []
  oligoLengthMin.value = 40; oligoLengthMax.value = 80; overlapLength.value = 20
  error.value = ''
  errorStep.value = 0
  activeStep.value = 1
}

// ==================== 序列字符归一与前置校验 ====================
/** 全角/异体星号 → '*'，并自动提取 FASTA 头行名称避免 >Header 被当成序列字符拦截 */
function normalizeSequence() {
  let fixed = normalizeSequenceInput(sequence.value)
  const parsed = parseNamedSequence(fixed)
  if (parsed.name) {
    fixed = parsed.sequence
    if (!sequenceName.value.trim() || sequenceName.value === 'insert') {
      sequenceName.value = parsed.name
    }
  }
  if (sequenceType.value === 'dna') {
    fixed = fixed.replace(/u/g, 't').replace(/U/g, 'T')
  }
  if (fixed !== sequence.value) sequence.value = fixed
}

// 提交状态
// 动态选项
const availableVectors = ref<VectorInfo[]>([])
const codonTables = ref<CodonTable[]>([])
const availableEnzymes = ref<string[]>([])
const availableEnzymeMap = ref<Record<string, { recognition_sequence?: string; is_type_iis?: boolean }>>({})

// API 不可用时的兜底酶表（名称 → 识别序列）
const FALLBACK_ENZYME_MAP: Record<string, { recognition_sequence: string }> = {
  EcoRI: { recognition_sequence: 'GAATTC' }, BamHI: { recognition_sequence: 'GGATCC' },
  HindIII: { recognition_sequence: 'AAGCTT' }, XhoI: { recognition_sequence: 'CTCGAG' },
  NcoI: { recognition_sequence: 'CCATGG' }, SalI: { recognition_sequence: 'GTCGAC' },
  NotI: { recognition_sequence: 'GCGGCCGC' }, XbaI: { recognition_sequence: 'TCTAGA' },
  PstI: { recognition_sequence: 'CTGCAG' }, SmaI: { recognition_sequence: 'CCCGGG' },
  NdeI: { recognition_sequence: 'CATATG' }, NdeII: { recognition_sequence: 'GATC' },
  SpeI: { recognition_sequence: 'ACTAGT' }, KpnI: { recognition_sequence: 'GGTACC' },
  SacI: { recognition_sequence: 'GAGCTC' },
  BsaI: { recognition_sequence: 'GGTCTC' }, BsmBI: { recognition_sequence: 'CGTCTC' },
  BbsI: { recognition_sequence: 'GAAGAC' },
}

// 全局酶表（API 失败时回退兜底表）
const enzymeMap = computed(() =>
  Object.keys(availableEnzymeMap.value).length ? availableEnzymeMap.value : FALLBACK_ENZYME_MAP
)

// Golden Gate：后端给出的候选酶（REBASE 数据驱动，BsaI/BsmBI/BbsI 在前）；
// 旧后端没有该字段时回退到酶表里标了 is_type_iis 的酶
const goldenGateEnzymes = ref<{ name: string; recognition_sequence: string }[]>([])
const ggEnzymeMap = computed(() => {
  const out: Record<string, { recognition_sequence: string }> = {}
  for (const e of goldenGateEnzymes.value) out[e.name] = { recognition_sequence: e.recognition_sequence }
  if (Object.keys(out).length) return out
  for (const [name, meta] of Object.entries(enzymeMap.value)) {
    if (meta.is_type_iis) out[name] = { recognition_sequence: meta.recognition_sequence || '' }
  }
  if (!Object.keys(out).length) {
    for (const k of ['BsaI', 'BsmBI', 'BbsI']) out[k] = { ...FALLBACK_ENZYME_MAP[k] }
  }
  return out
})

// Gibson 定位：仅当前载体 MCS 上存在的酶
const gibsonMcsMap = computed(() => {
  const out: Record<string, { recognition_sequence: string }> = {}
  for (const name of currentVectorMcsEnzymes.value) {
    out[name] = { recognition_sequence: enzymeMap.value[name]?.recognition_sequence || '' }
  }
  return out
})

const isSubmitting = ref(false)
const error = ref('')
const clearConfirm = ref(false)

// ==================== 步骤导航 / 就地报错 / 设计摘要 ====================
// 阶段 3：长表单按「序列与载体 → 克隆策略 → 优化与高级参数 → 预览与提交」分四步，
// 页内导航只做滚动定位（不拆成多页，不改提交请求）。校验错误落在对应步骤下面。
const DESIGN_STEPS = [
  { n: 1, label: '序列与载体' },
  { n: 2, label: '克隆策略' },
  { n: 3, label: '优化与高级参数' },
  { n: 4, label: '预览与提交' },
] as const
const activeStep = ref<number>(1)
/** 错误归属步骤：0 = 不属于任何步骤（接口/提交期错误，显示在提交按钮旁） */
const errorStep = ref<number>(0)

function stepError(n: number) {
  return error.value && errorStep.value === n ? error.value : ''
}

function goToStep(n: number) {
  activeStep.value = n
  if (typeof document === 'undefined') return
  const el = document.getElementById(`design-step-${n}`)
  // happy-dom / 老浏览器没有 scrollIntoView，守卫一下
  if (el && typeof el.scrollIntoView === 'function') el.scrollIntoView({ block: 'start' })
}

/** 预览为什么不出图：缺什么、怎么补，直接写出来（U-X05） */
const previewUnavailableReason = computed(() => {
  const hasVector = vectorMode.value !== 'library' ? !!adhocVector.value : !!vectorId.value
  if (!hasVector) {
    return vectorMode.value === 'upload'
      ? '还没有上传载体文件——上传后即可出图。'
      : vectorMode.value === 'online'
        ? '还没有导入在线载体——导入后即可出图。'
        : '还没有选择载体。'
  }
  if (cloningMethod.value === 'golden_gate') {
    return 'Golden Gate 走 Type IIS 酶切加 overhang 连接，示意图模型暂不支持；提交后可在结果页看构建体图谱。'
  }
  if (cloningMethod.value === 'gibson' && gibsonLinearization.value === 'single_site') {
    return 'Gibson 单位点线性化没有「双切点」几何，示意图模型暂不支持；改用「双酶切」或「自定义同源臂」即可出图。'
  }
  if (cloningMethod.value === 'gibson' && gibsonLinearization.value === 'custom_arms') {
    return '自定义同源臂需要 5′ 与 3′ 两条臂都填满 15 bp 以上才出图。'
  }
  return '请选择两把不同的限制酶（5′ 端与 3′ 端不能是同一把酶）。'
})

const vectorLabel = computed(() => {
  if (vectorMode.value !== 'library') {
    return adhocVector.value
      ? `${adhocVector.value.name}（${vectorMode.value === 'upload' ? '本地上传' : '在线导入'}）`
      : '未选择载体'
  }
  const v = availableVectors.value.find(x => x.id === vectorId.value)
  return v ? (v.name || v.id) : (vectorId.value || '未选择载体')
})

const cloningMethodLabel = computed(() => ({
  gibson: 'Gibson Assembly',
  golden_gate: 'Golden Gate',
  restriction: '限制性酶切（双酶切）',
}[cloningMethod.value]))

const enzymeLabel = computed(() => {
  if (cloningMethod.value === 'golden_gate') return enzyme.value || '未选择'
  if (cloningMethod.value === 'restriction' || gibsonLinearization.value === 'double_digest') {
    return `${enzyme5.value || '未选'} / ${enzyme3.value || '未选'}`
  }
  if (gibsonLinearization.value === 'single_site') {
    return gibsonSite.value ? `单位点线性化（${gibsonSite.value}）` : '单位点线性化（自动定位 MCS 起点）'
  }
  return '自定义同源臂'
})

const directionLabel = computed(() => ({
  auto: '自动（由载体表达盒判定）',
  reverse: '反向（反义构建）',
  plus: '正链（手动指定）',
  minus: '负链（手动指定）',
}[insertDirection.value]))

const designSummary = computed(() => [
  { label: '序列类型', value: sequenceType.value === 'amino_acid' ? '氨基酸' : 'DNA' },
  { label: '预计长度', value: estimatedInsertLength.value ? `${estimatedInsertLength.value} bp（预估）` : '待输入（≥30 bp 才预估）' },
  { label: '载体', value: vectorLabel.value },
  { label: '克隆方法', value: cloningMethodLabel.value },
  { label: '酶', value: enzymeLabel.value },
  { label: '插入方向', value: directionLabel.value },
])

/** 提交前就能看到的关键警告（缺项/矛盾组合），不等后端 422 */
const designWarnings = computed(() => {
  const out: string[] = []
  if (!sequence.value.trim()) out.push('还没有输入序列')
  if (!estimatedInsertLength.value && sequence.value.trim()) out.push('序列过短（<30 bp），暂不预估长度')
  if (vectorMode.value !== 'library' && !adhocVector.value) out.push('还没有上传/导入载体')
  const needTwoEnzymes = cloningMethod.value === 'restriction'
    || (cloningMethod.value === 'gibson' && gibsonLinearization.value === 'double_digest')
  if (needTwoEnzymes && (!enzyme5.value.trim() || !enzyme3.value.trim())) out.push('双酶切需要两把限制酶')
  if (needTwoEnzymes && enzyme5.value && enzyme5.value === enzyme3.value) out.push('双酶切的两把酶不能相同')
  if (cloningMethod.value === 'golden_gate' && !enzyme.value.trim()) out.push('Golden Gate 需要选一把 Type IIS 酶')
  if (cloningMethod.value === 'gibson' && gibsonLinearization.value === 'custom_arms'
      && (customArm5.value.trim().length < 15 || customArm3.value.trim().length < 15)) {
    out.push('自定义同源臂两条臂都需 ≥15 bp')
  }
  if (previewError.value) out.push(previewError.value)
  return out
})

// 提交设计
async function handleSubmit() {
  // 先做字符归一与前置校验：把「哪个字符、第几位」直接告诉用户，
  // 而不是让后端在密码子优化阶段抛「无效的氨基酸代码」
  normalizeSequence()
  if (!sequence.value.trim()) {
    error.value = '请输入序列'
    errorStep.value = 1
    return
  }
  const isAa = sequenceType.value === 'amino_acid'
  const bad = findUnsupportedChars(sequence.value, isAa ? AMINO_ACID_CHARS : DEFINITE_DNA_CHARS)
  if (bad.length) {
    error.value = describeUnsupportedChars(bad, isAa ? 'amino_acid' : 'dna')
    errorStep.value = 1
    return
  }
  // 接头会直接拼入合成引物/寡核苷酸：只接受确定碱基 A/T/G/C（含自动转 T 的 U），与后端一致
  for (const [label, flank] of [['5′ 前置', upstreamFlank.value], ['3′ 尾随', downstreamFlank.value]] as const) {
    const flankBad = findUnsupportedChars(flank, DEFINITE_DNA_CHARS)
    if (flankBad.length) {
      error.value = `${label}序列含无法识别或简并的字符「${flankBad[0].char}」（第 ${flankBad[0].index} 位）；固定接头只接受确定碱基 A/T/G/C`
      errorStep.value = 1
      return
    }
  }
  const needTwoEnzymes = cloningMethod.value === 'restriction'
    || (cloningMethod.value === 'gibson' && gibsonLinearization.value === 'double_digest')
  if (needTwoEnzymes) {
    if (!enzyme5.value.trim() || !enzyme3.value.trim()) {
      error.value = '请选择两个限制酶切位点'
      errorStep.value = 2
      return
    }
    if (enzyme5.value === enzyme3.value) {
      error.value = '双酶切请选择两种不同的限制酶'
      errorStep.value = 2
      return
    }
  }
  if (cloningMethod.value === 'golden_gate' && !enzyme.value.trim()) {
    error.value = '请选择 Golden Gate 使用的 Type IIS 酶'
    errorStep.value = 2
    return
  }
  if (vectorMode.value !== 'library' && !adhocVector.value) {
    error.value = vectorMode.value === 'upload'
      ? '请先上传载体文件，或切回「载体库」选择载体'
      : '请先在线导入载体，或切回「载体库」选择载体'
    errorStep.value = 1
    return
  }

  isSubmitting.value = true
  error.value = ''
  errorStep.value = 0

  try {
    const request: DesignRequest = {
      sequence: sequence.value,
      sequence_type: sequenceType.value,
      sequence_name: sequenceName.value,
      vector_id: vectorId.value,
      cloning_method: cloningMethod.value,
      insert_source: insertSource.value,
      optimize_codons: optimizeCodons.value,
      target_species: targetSpecies.value,
      gc_min: gcMin.value,
      gc_max: gcMax.value,
      homology_arm: homologyArm.value,
      ...(cloningMethod.value === 'golden_gate' ? { enzyme: enzyme.value } : {}),
      oligo_length_min: oligoLengthMin.value,
      oligo_length_max: oligoLengthMax.value,
      overlap_length: overlapLength.value,
      include_report: true,
      protocol_language: protocolLanguage.value
    }
    if (cloningMethod.value === 'restriction') {
      request.enzyme_5 = enzyme5.value; request.enzyme_3 = enzyme3.value
      request.insert_direction = insertDirection.value
      request.trim_redundant_start = autoTrimStartCodon.value
      if (preview.value?.backbone_cut_risk && allowBackboneCuts.value) request.allow_backbone_cuts = true
      if (selectedCutPair.value) request.cut_pair = selectedCutPair.value
    }
    request.vector_name_prefix = vectorNamePrefix.value
    if (upstreamFlank.value.trim()) request.upstream_flank = upstreamFlank.value.trim()
    if (downstreamFlank.value.trim()) request.downstream_flank = downstreamFlank.value.trim()
    if (cloningMethod.value === 'gibson') {
      request.trim_redundant_start = autoTrimStartCodon.value
      request.insert_direction = insertDirection.value
      request.gibson_linearization = gibsonLinearization.value
      if (gibsonLinearization.value === 'double_digest') {
        request.keep_restriction_sites = keepRestrictionSites.value
        request.enzyme_5 = enzyme5.value; request.enzyme_3 = enzyme3.value
        if (preview.value?.backbone_cut_risk && allowBackboneCuts.value) request.allow_backbone_cuts = true
        if (selectedCutPair.value) request.cut_pair = selectedCutPair.value
      } else if (gibsonLinearization.value === 'single_site') {
        if (gibsonSite.value) request.gibson_site = gibsonSite.value
      } else {
        request.homology_arm_5 = customArm5.value.trim(); request.homology_arm_3 = customArm3.value.trim()
        if (designBackbonePrimers.value) request.design_backbone_primers = true
      }
    }
    if (excludeEnzymesApplicable.value && excludeEnzymes.value.length) {
      request.exclude_enzymes = excludeEnzymes.value
    }
    if (adhocVector.value) {
      // 一次性载体：随请求内联提交，后端现场构造 Vector（不写载体库）
      request.vector_id = adhocVector.value.id
      request.vector = {
        id: adhocVector.value.id,
        name: adhocVector.value.name,
        sequence: adhocVector.value.sequence,
        topology: adhocVector.value.topology,
        features: adhocVector.value.features,
        source: adhocVector.value.source
      }
    }

    const result = await submitDesign(request)
    router.push(`/result/${result.design_id}`)

  } catch (e: any) {
    error.value = formatApiError(e, '提交失败，请重试')
  } finally {
    isSubmitting.value = false
  }
}

// 示例序列
onMounted(async () => {
  try {
    availableVectors.value = await getVectors()
    if (availableVectors.value.length && !availableVectors.value.find(v => v.id === vectorId.value)) {
      vectorId.value = availableVectors.value[0].id
    }
  } catch (e) { console.warn('Failed to load vectors:', e) }

  try {
    codonTables.value = await getCodonTables()
    if (codonTables.value.length) {
      const match = codonTables.value.find(t =>
        (t.species || t.id || '').toLowerCase().includes(targetSpecies.value)
      )
      if (!match && codonTables.value[0]) {
        const s = (codonTables.value[0].species || codonTables.value[0].id || 'ecoli').toLowerCase()
        if (s.includes('human') || s.includes('homo')) targetSpecies.value = 'human'
        else if (s.includes('yeast') || s.includes('cerevisiae')) targetSpecies.value = 'yeast'
        else if (s.includes('cho')) targetSpecies.value = 'cho'
        else targetSpecies.value = 'ecoli'
      }
    }
  } catch (e) { console.warn('Failed to load codon tables:', e) }

  try {
    const enzymeData = await getEnzymes()
    availableEnzymeMap.value = enzymeData.enzymes || {}
    goldenGateEnzymes.value = Array.isArray(enzymeData.golden_gate_enzymes) ? enzymeData.golden_gate_enzymes : []
    availableEnzymes.value = Object.keys(enzymeData.enzymes || {})
    // enzyme 只用于 Golden Gate：回退须落在 Type IIS 候选内，
    // 退到全酶表首项（如 EcoRI）会让 Golden Gate 提交直接 422
    const ggNames = Object.keys(ggEnzymeMap.value)
    if (ggNames.length && !ggNames.includes(enzyme.value)) {
      enzyme.value = ggNames[0]
    }
  } catch (e) { console.warn('Failed to load enzymes:', e) }
})

function loadExample() {
  sequenceType.value = 'amino_acid'
  sequence.value = 'MKVLWAALLTFLGCAATSGSQAPDRRNRLALASLLRLQGVSSVQIRCRDSDMNADADATIRR'
  sequenceName.value = 'example_protein'
}
</script>

<template>
  <div class="design-page">
    <h1>质粒设计</h1>
    <p class="subtitle">输入序列，自动生成质粒构建方案</p>

    <div class="design-form">
      <!-- 页内步骤导航：只滚动定位，四步仍在同一张表单里 -->
      <nav class="design-steps" aria-label="设计步骤">
        <button
          v-for="s in DESIGN_STEPS"
          :key="s.n"
          type="button"
          class="design-step"
          :class="{ 'design-step--active': activeStep === s.n, 'design-step--error': !!stepError(s.n) }"
          :aria-current="activeStep === s.n ? 'step' : undefined"
          @click="goToStep(s.n)"
        >
          <span class="design-step-index">{{ s.n }}</span>
          <span class="design-step-label">{{ s.label }}</span>
        </button>
      </nav>

      <!-- 步骤 1：序列与载体 -->
      <section id="design-step-1" class="design-step-section">
        <h2 class="design-step-heading"><span class="design-step-badge">1</span>序列与载体</h2>
        <DesignSequenceAndVectorSection
          v-model:sequence-type="sequenceType"
          v-model:sequence="sequence"
          v-model:sequence-name="sequenceName"
          v-model:show-flanks="showFlanks"
          v-model:upstream-flank="upstreamFlank"
          v-model:downstream-flank="downstreamFlank"
          v-model:vector-name-prefix="vectorNamePrefix"
          v-model:vector-id="vectorId"
          v-model:adhoc-vector="adhocVector"
          v-model:insert-source="insertSource"
          v-model:oligo-length-min="oligoLengthMin"
          v-model:oligo-length-max="oligoLengthMax"
          v-model:overlap-length="overlapLength"
          :vector-mode="vectorMode"
          :available-vectors="availableVectors"
          @normalize-sequence="normalizeSequence"
          @load-example="loadExample"
          @set-vector-mode="setVectorMode"
        />
        <div v-if="stepError(1)" class="error-message step-error" role="alert">{{ error }}</div>
      </section>

      <!-- 步骤 2：克隆策略（参数按依赖顺序排：先选方法 → 再选线性化方式 → 再选酶） -->
      <section id="design-step-2" class="design-step-section">
        <h2 class="design-step-heading"><span class="design-step-badge">2</span>克隆策略</h2>
        <DesignCloningStrategySection
          v-model:protocol-language="protocolLanguage"
          v-model:cloning-method="cloningMethod"
          v-model:gibson-linearization="gibsonLinearization"
          v-model:enzyme="enzyme"
          v-model:enzyme5="enzyme5"
          v-model:enzyme3="enzyme3"
          v-model:reverse-insert="reverseInsert"
          v-model:manual-strand="manualStrand"
          v-model:gibson-site="gibsonSite"
          v-model:custom-arm5="customArm5"
          v-model:custom-arm3="customArm3"
          v-model:design-backbone-primers="designBackbonePrimers"
          v-model:keep-restriction-sites="keepRestrictionSites"
          v-model:auto-trim-start-codon="autoTrimStartCodon"
          v-model:homology-arm="homologyArm"
          :enzyme-map="enzymeMap"
          :gg-enzyme-map="ggEnzymeMap"
          :gibson-mcs-map="gibsonMcsMap"
          :enzyme-count-badges="enzymeCountBadges"
          :preview="preview"
        />
        <div v-if="stepError(2)" class="error-message step-error" role="alert">{{ error }}</div>
      </section>

      <!-- 步骤 3：优化与高级参数（DNA 输入没有这一步） -->
      <section v-if="sequenceType === 'amino_acid'" id="design-step-3" class="design-step-section">
        <h2 class="design-step-heading"><span class="design-step-badge">3</span>优化与高级参数</h2>
        <DesignOptimizationSection
          v-model:optimize-codons="optimizeCodons"
          v-model:target-species="targetSpecies"
          v-model:gc-min="gcMin"
          v-model:gc-max="gcMax"
          v-model:exclude-enzymes="excludeEnzymes"
          :sequence-type="sequenceType"
          :enzyme-map="enzymeMap"
          :codon-tables="codonTables"
          :exclude-enzymes-applicable="excludeEnzymesApplicable"
        />
      </section>

      <!-- 步骤 4：预览与提交 -->
      <section id="design-step-4" class="design-step-section">
        <h2 class="design-step-heading"><span class="design-step-badge">4</span>预览与提交</h2>

        <DesignPreviewSection
          v-model:allow-backbone-cuts="allowBackboneCuts"
          v-model:selected-cut-pair="selectedCutPair"
          :preview="preview"
          :preview-loading="previewLoading"
          :preview-error="previewError"
          :applicable="previewApplicable"
          :unavailable-reason="previewUnavailableReason"
        />

        <!-- 设计摘要：提交前把关键决策与警告摆在一起 -->
        <div class="form-section design-summary">
          <h2>设计摘要</h2>
          <dl class="summary-grid">
            <div v-for="item in designSummary" :key="item.label" class="summary-item">
              <dt>{{ item.label }}</dt>
              <dd>{{ item.value }}</dd>
            </div>
          </dl>
          <ul v-if="designWarnings.length" class="summary-warnings">
            <li v-for="(w, i) in designWarnings" :key="i">⚠️ {{ w }}</li>
          </ul>
          <p v-else class="hint-text">当前参数组合没有明显问题。</p>
        </div>

        <!-- 提交期错误（接口返回）显示在按钮旁 -->
        <div v-if="error && errorStep === 0" class="error-message" role="alert">
          {{ error }}
        </div>

        <!-- 提交按钮 -->
        <div class="submit-section">
          <button
            class="btn btn-primary submit-btn"
            :disabled="isSubmitting"
            @click="handleSubmit"
          >
            {{ isSubmitting ? '处理中...' : '开始设计' }}
          </button>
          <button
            type="button"
            class="btn btn-secondary clear-btn"
            :class="{ 'clear-btn--confirm': clearConfirm }"
            :disabled="isSubmitting"
            :aria-pressed="clearConfirm"
            @click="requestClearForm"
            @blur="clearConfirm = false"
          >
            {{ clearConfirm ? '再次点击确认清空' : '清空表单' }}
          </button>
          <p class="hint-text">表单会自动保存：切到其他页面或刷新后再回来，输入的内容仍在。</p>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.design-page {
  max-width: var(--container-content);
  margin: 0 auto;
}

h1 {
  font-size: var(--font-size-3xl);
  margin-bottom: var(--space-2);
}

.subtitle {
  color: var(--color-text-secondary);
  margin-bottom: var(--space-8);
}

.design-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-6);
}

/* .error-message 的底色/边框/内边距由全局 components.css 提供，这里不再重复定义。 */

.submit-section {
  text-align: center;
  padding-top: var(--space-4);
}

.submit-btn {
  min-width: 200px;
  font-size: var(--font-size-lg);
}

.clear-btn {
  margin-left: var(--space-3);
  font-size: var(--font-size-base);
  padding: var(--space-2) var(--space-5);
}

.clear-btn--confirm {
  border-color: var(--color-danger-border);
  color: var(--color-danger);
  background: var(--color-danger-bg);
}

.hint-text {
  font-size: var(--font-size-xs);
  margin-top: 0.35rem;
}

/* ==================== 步骤导航与分步容器 ==================== */
.design-steps {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  position: sticky;
  top: 0;
  z-index: 5;
  padding: var(--space-2) 0;
  background: var(--color-bg, #fff);
}

.design-step {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md, 6px);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--font-size-sm);
  cursor: pointer;
}

.design-step:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.design-step--active {
  border-color: var(--color-primary);
  color: var(--color-primary);
  font-weight: 600;
}

.design-step--error {
  border-color: var(--color-danger-border);
  color: var(--color-danger);
}

.design-step-index {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1.4rem;
  height: 1.4rem;
  border-radius: 50%;
  background: var(--color-bg-secondary, #f1f5f9);
  font-size: var(--font-size-xs);
}

.design-step-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  scroll-margin-top: 4rem;
}

.design-step-heading {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--font-size-xl);
  margin: 0;
}

.design-step-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1.6rem;
  height: 1.6rem;
  border-radius: 50%;
  background: var(--color-primary);
  color: #fff;
  font-size: var(--font-size-sm);
}

.step-error {
  margin-top: var(--space-2);
}

/* ==================== 设计摘要 ==================== */
.summary-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: var(--space-3);
  margin: var(--space-3) 0;
}

.summary-item dt {
  font-size: var(--font-size-xs);
  color: var(--color-text-secondary);
}

.summary-item dd {
  margin: 0.15rem 0 0;
  font-size: var(--font-size-base);
  word-break: break-word;
}

.summary-warnings {
  margin: 0;
  padding-left: 1.2rem;
  color: var(--color-danger);
  font-size: var(--font-size-sm);
}
</style>
