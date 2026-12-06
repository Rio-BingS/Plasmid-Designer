<script setup lang="ts">
import { ref, computed, onBeforeUnmount, onMounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import type { DesignRequest, DesignVectorPayload, VectorInfo, CodonTable } from '@/types'
import {
  submitDesign, getVectors, getCodonTables, getEnzymes, getRestrictionPreview, formatApiError
} from '@/api'
import type { InsertDirection, RestrictionPreview } from '@/types'
import EnzymeAutocomplete from '@/components/EnzymeAutocomplete.vue'
import DesignVectorPicker from '@/components/DesignVectorPicker.vue'
import RestrictionPreviewCard from '@/components/RestrictionPreview.vue'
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
const adhocMode = computed<'upload' | 'online'>(() =>
  vectorMode.value === 'online' ? 'online' : 'upload'
)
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

// 提交设计
async function handleSubmit() {
  // 先做字符归一与前置校验：把「哪个字符、第几位」直接告诉用户，
  // 而不是让后端在密码子优化阶段抛「无效的氨基酸代码」
  normalizeSequence()
  if (!sequence.value.trim()) {
    error.value = '请输入序列'
    return
  }
  const isAa = sequenceType.value === 'amino_acid'
  const bad = findUnsupportedChars(sequence.value, isAa ? AMINO_ACID_CHARS : DEFINITE_DNA_CHARS)
  if (bad.length) {
    error.value = describeUnsupportedChars(bad, isAa ? 'amino_acid' : 'dna')
    return
  }
  // 接头会直接拼入合成引物/寡核苷酸：只接受确定碱基 A/T/G/C（含自动转 T 的 U），与后端一致
  for (const [label, flank] of [['5′ 前置', upstreamFlank.value], ['3′ 尾随', downstreamFlank.value]] as const) {
    const flankBad = findUnsupportedChars(flank, DEFINITE_DNA_CHARS)
    if (flankBad.length) {
      error.value = `${label}序列含无法识别或简并的字符「${flankBad[0].char}」（第 ${flankBad[0].index} 位）；固定接头只接受确定碱基 A/T/G/C`
      return
    }
  }
  const needTwoEnzymes = cloningMethod.value === 'restriction'
    || (cloningMethod.value === 'gibson' && gibsonLinearization.value === 'double_digest')
  if (needTwoEnzymes) {
    if (!enzyme5.value.trim() || !enzyme3.value.trim()) {
      error.value = '请选择两个限制酶切位点'
      return
    }
    if (enzyme5.value === enzyme3.value) {
      error.value = '双酶切请选择两种不同的限制酶'
      return
    }
  }
  if (cloningMethod.value === 'golden_gate' && !enzyme.value.trim()) {
    error.value = '请选择 Golden Gate 使用的 Type IIS 酶'
    return
  }
  if (vectorMode.value !== 'library' && !adhocVector.value) {
    error.value = vectorMode.value === 'upload'
      ? '请先上传载体文件，或切回「载体库」选择载体'
      : '请先在线导入载体，或切回「载体库」选择载体'
    return
  }

  isSubmitting.value = true
  error.value = ''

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
      <!-- 序列输入 -->
      <div class="form-section">
        <h2>序列输入</h2>
        
        <div class="form-group">
          <label class="form-label">序列类型</label>
          <select v-model="sequenceType" class="form-select">
            <option value="amino_acid">氨基酸序列</option>
            <option value="dna">DNA序列</option>
          </select>
        </div>
        
        <div class="form-group">
          <label class="form-label">
            {{ sequenceType === 'amino_acid' ? '氨基酸序列' : 'DNA序列' }}
          </label>
          <textarea 
            v-model="sequence"
            class="form-input sequence-input"
            :placeholder="sequenceType === 'amino_acid' ? '请输入氨基酸序列（单字母代码，终止符用 *；支持 FASTA 分行粘贴）' : '请输入DNA序列'"
            rows="6"
            @blur="normalizeSequence"
          ></textarea>
          <button @click="loadExample" class="btn btn-secondary example-btn">
            加载示例序列
          </button>
        </div>
        
        <div class="form-group">
          <label class="form-label">序列名称</label>
          <input v-model="sequenceName" class="form-input" placeholder="例如: GFP" />
        </div>
        <div class="form-group">
          <button type="button" class="flank-toggle" @click="showFlanks = !showFlanks">
            {{ showFlanks ? '▾' : '▸' }} 5′ 前置 / 3′ 尾随固定序列（可选）
          </button>
          <template v-if="showFlanks">
            <p class="flank-hint">
              固定 DNA 接头按基因方向拼在插入片段两端（如 Kozak 序列、标签编码区）。
              既定序列不参与密码子优化与排除位点避让；负链插入时随基因一起反向互补，位置自动正确。
            </p>
            <label class="form-label">5′ 前置序列（DNA，基因方向）</label>
            <input v-model="upstreamFlank" class="form-input" placeholder="例如 Kozak: GCCACC" />
            <button
              type="button" class="btn btn-secondary flank-preset"
              @click="upstreamFlank = 'GCCACC'"
            >Kozak（GCCACC）</button>
            <label class="form-label flank-second-label">3′ 尾随序列（DNA，基因方向）</label>
            <input v-model="downstreamFlank" class="form-input" placeholder="例如终止密码子后标签编码区" />
          </template>
        </div>
        <div class="form-group checkbox-group">
          <label class="checkbox-label">
            <input v-model="vectorNamePrefix" type="checkbox" />
            <span>质粒名加载体名前缀（载体名-序列名，用于 GenBank 导出与下载文件名）</span>
          </label>
        </div>
      </div>
      
      <!-- 载体选择 -->
      <div class="form-section">
        <h2>载体选择</h2>
        
        <div class="form-group">
          <label class="form-label">目标载体</label>

          <div class="vector-source-toggle">
            <button
              type="button"
              class="toggle-btn"
              :class="{ active: vectorMode === 'library' }"
              @click="setVectorMode('library')"
            >载体库</button>
            <button
              type="button"
              class="toggle-btn"
              :class="{ active: vectorMode === 'upload' }"
              @click="setVectorMode('upload')"
            >本地上传</button>
            <button
              type="button"
              class="toggle-btn"
              :class="{ active: vectorMode === 'online' }"
              @click="setVectorMode('online')"
            >在线导入</button>
          </div>

          <select v-if="vectorMode === 'library'" v-model="vectorId" class="form-select">
            <option v-if="!availableVectors.length" value="pET-28a">pET-28a(+) - E.coli 表达载体</option>
            <option
              v-for="v in availableVectors"
              :key="v.id"
              :value="v.id"
            >
              {{ v.name }}{{ v.host?.length ? ` - ${v.host.join('/')}` : '' }}
            </option>
          </select>
          <DesignVectorPicker
            v-else
            :mode="adhocMode"
            :model-value="adhocVector"
            @update:model-value="adhocVector = $event"
          />
          <p v-if="vectorMode !== 'library'" class="hint-text">
            自己上传/导入的载体只在本次设计中使用，不会写进共享载体库。
          </p>
        </div>
      </div>
      
      <!-- 插入片段来源 -->
      <div class="form-section">
        <h2>插入片段来源</h2>

        <div class="method-cards">
          <div
            class="method-card"
            :class="{ active: insertSource === 'pcr' }"
            @click="insertSource = 'pcr'"
          >
            <h3>PCR 引物设计</h3>
            <p>从模板扩增插入片段，引物带克隆末端</p>
          </div>

          <div
            class="method-card"
            :class="{ active: insertSource === 'gene_synthesis' }"
            @click="insertSource = 'gene_synthesis'"
          >
            <h3>全基因合成</h3>
            <p>重叠寡核苷酸拼装目标基因</p>
          </div>
        </div>

        <!-- 全基因合成参数 -->
        <div v-if="insertSource === 'gene_synthesis'" class="method-params">
          <div class="form-group">
            <label class="form-label">寡核苷酸长度范围 (bp)</label>
            <div class="range-inputs">
              <input v-model.number="oligoLengthMin" type="number" class="form-input" min="20" max="100" placeholder="最短" />
              <span>—</span>
              <input v-model.number="oligoLengthMax" type="number" class="form-input" min="30" max="120" placeholder="最长" />
            </div>
            <p v-if="oligoLengthMin > oligoLengthMax" class="hint-text warning-text">
              ⚠️ 最短长度不能大于最长长度
            </p>
            <p class="hint-text">算法会在该范围内均衡分片，每片同时给出正链与反义链</p>
          </div>
          <div class="form-group">
            <label class="form-label">重叠区域长度 (bp)</label>
            <input v-model.number="overlapLength" type="number" class="form-input" min="10" max="40" />
            <p class="hint-text">相邻寡核苷酸共享的互补重叠区大小，GC 含量高的基因可适当加大</p>
          </div>
        </div>
      </div>

      <!-- 克隆方法 -->
      <div class="form-section">
        <h2>克隆方法</h2>

    <div class="form-group" style="margin-bottom: 1rem;">
      <label class="form-label">实验方案语言</label>
      <div class="language-toggle">
        <button
          class="toggle-btn"
          :class="{ active: protocolLanguage === 'zh' }"
          @click="protocolLanguage = 'zh'"
        >中文</button>
        <button
          class="toggle-btn"
          :class="{ active: protocolLanguage === 'en' }"
          @click="protocolLanguage = 'en'"
        >English</button>
      </div>
    </div>

    <div class="method-cards">
          <div
            class="method-card"
            :class="{ active: cloningMethod === 'gibson' }"
            @click="cloningMethod = 'gibson'"
          >
            <h3>Gibson Assembly</h3>
            <p>无疤痕连接，适合多片段组装</p>
          </div>

          <div
            class="method-card"
            :class="{ active: cloningMethod === 'golden_gate' }"
            @click="cloningMethod = 'golden_gate'"
          >
            <h3>Golden Gate</h3>
            <p>标准化克隆，适合高通量</p>
          </div>

          <div
            class="method-card"
            :class="{ active: cloningMethod === 'restriction' }"
            @click="cloningMethod = 'restriction'"
          >
            <h3>限制性酶切</h3>
            <p>传统双酶切，定向克隆</p>
          </div>
        </div>

        <!-- Gibson 参数 -->
        <div v-if="cloningMethod === 'gibson'" class="method-params">
          <template v-if="gibsonLinearization === 'double_digest'">
            <div class="form-group">
              <label class="form-label">线性化酶切位点一</label>
              <div class="enzyme-with-count">
                <EnzymeAutocomplete v-model="enzyme5" :enzymes="enzymeMap" placeholder="如 NdeI" />
                <span v-if="(enzymeCountBadges[enzyme5] ?? 1) > 1" class="cut-count-badge warn">
                  {{ enzymeCountBadges[enzyme5] }} 个切点
                </span>
              </div>
            </div>
            <div class="form-group">
              <label class="form-label">线性化酶切位点二</label>
              <div class="enzyme-with-count">
                <EnzymeAutocomplete v-model="enzyme3" :enzymes="enzymeMap" placeholder="如 XhoI" />
                <span v-if="(enzymeCountBadges[enzyme3] ?? 1) > 1" class="cut-count-badge warn">
                  {{ enzymeCountBadges[enzyme3] }} 个切点
                </span>
              </div>
            </div>
            <p v-if="enzyme5 === enzyme3" class="hint-text warning-text">
              ⚠️ 双酶切线性化请选择两种不同的限制酶
            </p>
            <p class="hint-text">
              载体用两把酶切开、两位点之间的片段被切除（与限制性克隆同一几何），
              插入片段以同源臂与载体末端连接。方向由载体表达盒自动判定。
            </p>
            <div class="direction-row">
              <label class="checkbox-label">
                <input v-model="reverseInsert" type="checkbox" />
                <span>反向插入（反义构建：基因与载体启动子反向）</span>
              </label>
              <label
                v-if="manualStrand !== '' || preview?.ambiguous || preview?.source === 'default'"
                class="direction-manual"
              >
                <span>手动指定方向</span>
                <select v-model="manualStrand" class="direction-select">
                  <option value="">自动</option>
                  <option value="plus">正链（5′ 端接上游切点）</option>
                  <option value="minus">负链（5′ 端接下游切点）</option>
                </select>
              </label>
            </div>
            <RestrictionPreviewCard
              v-model:allow-backbone-cuts="allowBackboneCuts"
              v-model:cut-pair="selectedCutPair"
              :preview="preview"
              :loading="previewLoading"
              :error="previewError"
            />
          </template>
          <template v-if="gibsonLinearization === 'single_site'">
            <div class="form-group">
              <label class="form-label">定位酶切位点（可选）</label>
              <EnzymeAutocomplete
                v-model="gibsonSite"
                :enzymes="gibsonMcsMap"
                placeholder="搜索；留空为自动（MCS 起点）"
              />
              <p class="hint-text">选择载体上的酶切位点以定位同源重组位置（载体线性化点），引物同源臂将围绕该位点设计</p>
            </div>
          </template>
          <div class="form-group">
            <label class="form-label">载体线性化方式</label>
            <div class="direction-row">
              <label class="checkbox-label">
                <input v-model="gibsonLinearization" type="radio" value="double_digest" />
                <span>双酶切线性化（默认）</span>
              </label>
              <label class="checkbox-label">
                <input v-model="gibsonLinearization" type="radio" value="single_site" />
                <span>单位点</span>
              </label>
              <label class="checkbox-label">
                <input v-model="gibsonLinearization" type="radio" value="custom_arms" />
                <span>自定义同源臂</span>
              </label>
            </div>
          </div>
          <template v-if="gibsonLinearization === 'custom_arms'">
            <div class="form-group">
              <label class="form-label">同源臂 ①（顺序无关）</label>
              <input v-model="customArm5" class="form-input" placeholder="粘贴载体同源区序列（15-200bp，正反方向均可）" />
            </div>
            <div class="form-group">
              <label class="form-label">同源臂 ②（顺序无关）</label>
              <input v-model="customArm3" class="form-input" placeholder="粘贴载体同源区序列（15-200bp，正反方向均可）" />
            </div>
            <label class="checkbox-label trim-start-row">
              <input v-model="designBackbonePrimers" type="checkbox" />
              <span>同时产出反向 PCR 载体线性化引物（Backbone_F / Backbone_R，用于直接 PCR 线性化环状载体）</span>
            </label>
            <p class="hint-text">
              两条臂的填写顺序与粘贴方向都不影响结果（与填两把酶切位点一样）：
              工具按载体位置自动分左右，按启动子方向自动定装配链向——贴反了会
              自动纠正并在预览里说明。臂必须与载体完全同源（15-200bp）。
            </p>
            <p class="hint-text">
              预览会即时判定拼接定位：两臂各锚定在哪、能否唯一围出插入区间、基因按
              哪条链装配——定位失败或不唯一会直接给出原因，不必提交后再失败。
            </p>
            <RestrictionPreviewCard
              v-model:allow-backbone-cuts="allowBackboneCuts"
              v-model:cut-pair="selectedCutPair"
              :preview="preview"
              :loading="previewLoading"
              :error="previewError"
            />
          </template>
          <label v-if="gibsonLinearization === 'double_digest'" class="checkbox-label trim-start-row">
            <input v-model="keepRestrictionSites" type="checkbox" />
            <span>保留连接处的酶切位点（关闭 = 无缝连接：同源臂越过位点，
              位点碱基被重组去除，构建体不再含 NdeI/XhoI 等位点序列）</span>
          </label>
          <label class="checkbox-label trim-start-row">
            <input v-model="autoTrimStartCodon" type="checkbox" />
            <span>位点/线性化点自带起始密码子时去除冗余 ATG（自动去掉插入序列
              开头的 ATG，避免蛋白 N 端出现连续两个 Met；融合到载体 CDS/tag
              时仅提示读码框，不自动去除）</span>
          </label>
          <div class="form-group">
            <label class="form-label">同源臂长度 (bp)</label>
            <input v-model.number="homologyArm" type="number" class="form-input" min="15" max="40" />
          </div>
        </div>

        <!-- Golden Gate 参数 -->
        <div v-if="cloningMethod === 'golden_gate'" class="method-params">
          <div class="form-group">
            <label class="form-label">Type IIS 酶</label>
            <EnzymeAutocomplete v-model="enzyme" :enzymes="ggEnzymeMap" placeholder="搜索 Type IIS 酶…" />
          </div>
        </div>

        <!-- 限制性酶切参数（双酶切）：只选两个位点，方向由载体定 -->
        <div v-if="cloningMethod === 'restriction'" class="method-params">
          <div class="form-group">
            <label class="form-label">酶切位点一</label>
            <div class="enzyme-with-count">
              <EnzymeAutocomplete v-model="enzyme5" :enzymes="enzymeMap" placeholder="如 NdeI" />
              <span v-if="(enzymeCountBadges[enzyme5] ?? 1) > 1" class="cut-count-badge warn">
                {{ enzymeCountBadges[enzyme5] }} 个切点
              </span>
            </div>
          </div>
          <div class="form-group">
            <label class="form-label">酶切位点二</label>
            <div class="enzyme-with-count">
              <EnzymeAutocomplete v-model="enzyme3" :enzymes="enzymeMap" placeholder="如 XhoI" />
              <span v-if="(enzymeCountBadges[enzyme3] ?? 1) > 1" class="cut-count-badge warn">
                {{ enzymeCountBadges[enzyme3] }} 个切点
              </span>
            </div>
          </div>
          <p v-if="enzyme5 === enzyme3" class="hint-text warning-text">
            ⚠️ 双酶切请选择两种不同的限制酶
          </p>
          <div class="direction-row">
            <label class="checkbox-label">
              <input v-model="reverseInsert" type="checkbox" />
              <span>反向插入（反义构建：基因与载体启动子反向）</span>
            </label>
            <label
              v-if="manualStrand !== '' || preview?.ambiguous || preview?.source === 'default'"
              class="direction-manual"
            >
              <span>手动指定方向</span>
              <select v-model="manualStrand" class="direction-select">
                <option value="">自动</option>
                <option value="plus">正链（5′ 端接上游切点）</option>
                <option value="minus">负链（5′ 端接下游切点）</option>
              </select>
            </label>
          </div>
          <label class="checkbox-label trim-start-row">
            <input v-model="autoTrimStartCodon" type="checkbox" />
            <span>位点自带起始密码子时去除冗余 ATG（NdeI/NcoI 等位点末端的
              ATG 充当起始密码子，自动去掉插入序列开头的 ATG，避免蛋白
              N 端出现连续两个 Met）</span>
          </label>
          <p class="hint-text">
            两把酶的先后顺序不影响结果：基因接哪一端由载体自己的启动子/RBS 判定。
            下面这张图就是提交后拿到的构建体（被切走的片段已经不在里面）。
          </p>
          <RestrictionPreviewCard v-model:allow-backbone-cuts="allowBackboneCuts"
                                  v-model:cut-pair="selectedCutPair" :preview="preview"
                                  :loading="previewLoading" :error="previewError" />
        </div>
      </div>

      <!-- 密码子优化 -->
      <div v-if="sequenceType === 'amino_acid'" class="form-section">
        <h2>密码子优化</h2>
        
        <div class="form-group checkbox-group">
          <label class="checkbox-label">
            <input type="checkbox" v-model="optimizeCodons" />
            <span>启用密码子优化</span>
          </label>
        </div>
        
        <div v-if="optimizeCodons" class="optimize-params">
          <div class="form-group">
            <label class="form-label">目标物种</label>
            <select v-model="targetSpecies" class="form-select">
              <option value="ecoli">E. coli</option>
              <option value="human">Human</option>
              <option value="yeast">Yeast</option>
              <option value="cho">CHO</option>
            </select>
            <p v-if="codonTables.length" class="hint-text">
              可用密码子表: {{ codonTables.map(t => t.name || t.id).join(', ') }}
            </p>
          </div>
          
          <div class="form-group">
            <label class="form-label">GC含量范围: {{ gcMin }}% - {{ gcMax }}%</label>
            <div class="range-inputs">
              <input v-model.number="gcMin" type="range" min="20" max="50" />
              <input v-model.number="gcMax" type="range" min="50" max="80" />
            </div>
          </div>

          <div v-if="excludeEnzymesApplicable" class="form-group">
            <label class="form-label">排除的限制酶位点（可选）</label>
            <EnzymeAutocomplete v-model="excludeEnzymes" :enzymes="enzymeMap" multiple placeholder="输入以搜索要排除的酶…" />
            <p class="hint-text">仅对氨基酸输入且启用密码子优化时生效；DNA 输入或关闭优化时会自动忽略</p>
          </div>
        </div>
      </div>
      
      <!-- 错误提示 -->
      <div v-if="error" class="error-message">
        {{ error }}
      </div>
      
      <!-- 提交按钮 -->
      <div class="submit-section">
        <button 
          @click="handleSubmit" 
          class="btn btn-primary submit-btn"
          :disabled="isSubmitting"
        >
          {{ isSubmitting ? '处理中...' : '开始设计' }}
        </button>
        <button
          type="button"
          class="btn btn-secondary clear-btn"
          :disabled="isSubmitting"
          @click="clearForm"
        >
          清空表单
        </button>
        <p class="hint-text">表单会自动保存：切到其他页面或刷新后再回来，输入的内容仍在。</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.design-page {
  max-width: 900px;
  margin: 0 auto;
}

h1 {
  font-size: 2rem;
  margin-bottom: 0.5rem;
}

.subtitle {
  color: var(--text-secondary);
  margin-bottom: 2rem;
}

.design-form {
  display: flex;
  flex-direction: column;
  gap: 1.5rem;
}

.form-section {
  background: white;
  padding: 1.5rem;
  border-radius: 0.75rem;
  box-shadow: var(--shadow);
}

.form-section h2 {
  font-size: 1.125rem;
  margin-bottom: 1rem;
  color: var(--primary-color);
}

.sequence-input {
  font-family: 'JetBrains Mono', monospace;
  font-size: 0.875rem;
}

.example-btn {
  margin-top: 0.5rem;
  font-size: 0.875rem;
  padding: 0.5rem 1rem;
}

.flank-toggle {
  background: none;
  border: none;
  padding: 0;
  font-size: 0.9375rem;
  font-weight: 600;
  color: var(--primary-color);
  cursor: pointer;
}

.flank-hint {
  margin: 0.5rem 0;
  font-size: 0.8125rem;
  color: var(--text-muted, #666);
}

.flank-preset {
  margin-top: 0.375rem;
  font-size: 0.8125rem;
  padding: 0.25rem 0.75rem;
}

.flank-second-label {
  margin-top: 0.75rem;
}

.enzyme-with-count {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

/* 酶名只有几个字符，全宽输入框把切点数徽标推到行尾、视觉割裂；
   限宽让徽标紧跟在输入框后 */
.enzyme-with-count > :first-child {
  width: 240px;
  flex: 0 1 240px;
}

.cut-count-badge {
  flex-shrink: 0;
  font-size: 0.75rem;
  padding: 0.125rem 0.5rem;
  border-radius: 999px;
  white-space: nowrap;
}

.cut-count-badge.warn {
  background: #fff7ed;
  color: #c2410c;
  border: 1px solid #fdba74;
}

.method-cards {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 1rem;
  margin-bottom: 1rem;
}

.method-card {
  padding: 1rem;
  border: 2px solid var(--border-color);
  border-radius: 0.5rem;
  cursor: pointer;
  transition: all 0.2s;
}

.method-card:hover {
  border-color: var(--primary-color);
}

.method-card.active {
  border-color: var(--primary-color);
  background-color: rgba(79, 70, 229, 0.05);
}

.method-card h3 {
  font-size: 1rem;
  margin-bottom: 0.25rem;
}

.method-card p {
  font-size: 0.75rem;
  color: var(--text-secondary);
}

.method-params {
  margin-top: 1rem;
  padding-top: 1rem;
  border-top: 1px solid var(--border-color);
}

.checkbox-group {
  margin-bottom: 0.5rem;
}

.checkbox-label {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  cursor: pointer;
}

.optimize-params {
  margin-top: 1rem;
}

.range-inputs {
  display: flex;
  gap: 1rem;
}

.range-inputs input {
  flex: 1;
}

.error-message {
  color: var(--error-color);
  padding: 0.75rem;
  background-color: rgba(239, 68, 68, 0.1);
  border-radius: 0.5rem;
}

.submit-section {
  text-align: center;
  padding-top: 1rem;
}

.submit-btn {
  min-width: 200px;
  font-size: 1.125rem;
}

.clear-btn {
  margin-left: 0.75rem;
  font-size: 0.875rem;
  padding: 0.6rem 1.2rem;
}

.language-toggle,
.vector-source-toggle {
  display: inline-flex;
  border: 2px solid var(--border-color);
  border-radius: 0.5rem;
  overflow: hidden;
}

.vector-source-toggle {
  margin-bottom: 0.6rem;
}

.hint-text {
  font-size: 0.75rem;
  color: var(--text-secondary);
  margin-top: 0.35rem;
}

.direction-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.75rem 1.25rem;
  margin-top: 0.5rem;
}

.direction-manual {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  font-size: 0.78rem;
  color: var(--text-secondary);
}

.direction-select {
  padding: 0.25rem 0.4rem;
  border: 1px solid var(--border-color, #d7dbe0);
  border-radius: 0.375rem;
  font-size: 0.78rem;
  background: white;
}

.warning-text {
  color: #b45309;
}

.toggle-btn {
  padding: 0.4rem 1rem;
  border: none;
  background: white;
  cursor: pointer;
  font-size: 0.875rem;
  transition: all 0.2s;
}

.toggle-btn:not(:last-child) {
  border-right: 1px solid var(--border-color);
}

.toggle-btn.active {
  background: var(--primary-color);
  color: white;
}

.toggle-btn:hover:not(.active) {
  background: var(--bg-secondary);
}
</style>
