<script setup lang="ts">
import { computed } from 'vue'
import type { VectorInfo, DesignVectorPayload } from '@/types'
import EnzymeAutocomplete from '@/components/EnzymeAutocomplete.vue'
import DesignVectorPicker from '@/components/DesignVectorPicker.vue'

const vectorMode = defineModel<'library' | 'upload' | 'online'>('vectorMode', { required: true })
const adhocVector = defineModel<DesignVectorPayload | null>('adhocVector', { required: true })
const vectorId = defineModel<string>('vectorId', { required: true })
const insertSource = defineModel<'pcr' | 'gene_synthesis'>('insertSource', { required: true })
const cloningMethod = defineModel<'gibson' | 'golden_gate' | 'restriction'>('cloningMethod', { required: true })
const enzyme = defineModel<string>('enzyme', { required: true })
const gibsonLinearization = defineModel<'double_digest' | 'single_site' | 'custom_arms'>('gibsonLinearization', { required: true })
const homologyArm = defineModel<number>('homologyArm', { required: true })
const homologyArm5 = defineModel<string>('homologyArm5', { required: true })
const homologyArm3 = defineModel<string>('homologyArm3', { required: true })
const designBackbonePrimers = defineModel<boolean>('designBackbonePrimers', { default: false })
const keepRestrictionSites = defineModel<boolean>('keepRestrictionSites', { required: true })
const enzyme5 = defineModel<string>('enzyme5', { required: true })
const enzyme3 = defineModel<string>('enzyme3', { required: true })
const insertDirection = defineModel<'auto' | 'reverse' | 'plus' | 'minus'>('insertDirection', { required: true })
const targetSpecies = defineModel<string>('targetSpecies', { required: true })
const codonStrategy = defineModel<'max_cai' | 'harmonize'>('codonStrategy', { default: 'max_cai' })
const codonProfile = defineModel<'genomic' | 'high_expression'>('codonProfile', { default: 'genomic' })
const gcMin = defineModel<number>('gcMin', { required: true })
const gcMax = defineModel<number>('gcMax', { required: true })
const optimizeCodons = defineModel<boolean>('optimizeCodons', { required: true })
const excludeEnzymesText = defineModel<string>('excludeEnzymesText', { required: true })
const trimRedundantStart = defineModel<boolean>('trimRedundantStart', { required: true })
const vectorNamePrefix = defineModel<boolean>('vectorNamePrefix', { required: true })
const protocolLanguage = defineModel<'zh' | 'en'>('protocolLanguage', { required: true })
const oligoLengthMin = defineModel<number>('oligoLengthMin', { required: true })
const oligoLengthMax = defineModel<number>('oligoLengthMax', { required: true })
const overlapLength = defineModel<number>('overlapLength', { required: true })

defineProps<{
  sequenceType: 'amino_acid' | 'dna'
  availableVectors: VectorInfo[]
  enzymeMap: Record<string, { recognition_sequence?: string; is_type_iis?: boolean }>
  ggEnzymeMap: Record<string, { recognition_sequence: string }>
}>()

const adhocMode = computed<'upload' | 'online'>(() =>
  vectorMode.value === 'online' ? 'online' : 'upload',
)
</script>

<template>
  <div class="form-section">
    <h2>公共参数</h2>
    <p class="hint">这些参数将应用于所有序列</p>

    <div class="form-group">
      <label class="form-label">目标载体</label>
      <div class="vector-mode-row">
        <select v-model="vectorMode" class="form-select mode-select">
          <option value="library">载体库</option>
          <option value="upload">上传载体文件</option>
          <option value="online">在线导入</option>
        </select>
        <select v-if="vectorMode === 'library'" v-model="vectorId" class="form-select">
          <option v-if="!availableVectors.length" value="pET-28a">pET-28a(+)</option>
          <option v-for="v in availableVectors" :key="v.id" :value="v.id">{{ v.name }}</option>
        </select>
      </div>
      <DesignVectorPicker
        v-if="vectorMode !== 'library'"
        :mode="adhocMode" :model-value="adhocVector"
        @update:model-value="adhocVector = $event"
      />
      <p v-if="vectorMode !== 'library'" class="hint-text">
        一次性载体整批共用，不写入共享载体库
      </p>
    </div>

    <div class="params-grid">
      <div class="form-group">
        <label class="form-label">插入片段来源</label>
        <select v-model="insertSource" class="form-select">
          <option value="pcr">PCR 引物设计</option>
          <option value="gene_synthesis">全基因合成</option>
        </select>
      </div>

      <div class="form-group">
        <label class="form-label">克隆方法</label>
        <select v-model="cloningMethod" class="form-select">
          <option value="gibson">Gibson Assembly</option>
          <option value="golden_gate">Golden Gate</option>
          <option value="restriction">限制性酶切</option>
        </select>
      </div>

      <div class="form-group" v-if="cloningMethod === 'golden_gate'">
        <label class="form-label">Type IIS 酶</label>
        <EnzymeAutocomplete v-model="enzyme" :enzymes="ggEnzymeMap" placeholder="搜索 Type IIS 酶…" />
      </div>

      <div class="form-group" v-if="cloningMethod === 'gibson'">
        <label class="form-label">载体线性化方式</label>
        <select v-model="gibsonLinearization" class="form-select">
          <option value="double_digest">双酶切线性化（推荐）</option>
          <option value="single_site">单位点线性化</option>
          <option value="custom_arms">自定义同源臂</option>
        </select>
      </div>

      <div class="form-group" v-if="cloningMethod === 'gibson' && (gibsonLinearization === 'double_digest' || gibsonLinearization === 'single_site')">
        <label class="form-label">同源臂长度 (bp)</label>
        <input v-model.number="homologyArm" type="number" class="form-input" min="15" max="40" />
      </div>

      <template v-if="cloningMethod === 'gibson' && gibsonLinearization === 'custom_arms'">
        <div class="form-group">
          <label class="form-label">5′ 重组臂序列</label>
          <input v-model="homologyArm5" type="text" class="form-input" placeholder="载体左连接点外侧序列" />
        </div>
        <div class="form-group">
          <label class="form-label">3′ 重组臂序列</label>
          <input v-model="homologyArm3" type="text" class="form-input" placeholder="载体右连接点外侧序列" />
        </div>
        <div class="form-group">
          <label class="checkbox-label">
            <input type="checkbox" v-model="designBackbonePrimers" />
            <span>同时产出反向 PCR 载体线性化引物（Backbone_F / Backbone_R）</span>
          </label>
        </div>
      </template>

      <div class="form-group" v-if="cloningMethod === 'gibson' && gibsonLinearization === 'double_digest'">
        <label class="checkbox-label">
          <input type="checkbox" v-model="keepRestrictionSites" />
          <span>保留连接处酶切位点（关闭为无缝连接）</span>
        </label>
      </div>

      <div class="form-group" v-if="cloningMethod === 'restriction' || (cloningMethod === 'gibson' && gibsonLinearization === 'double_digest')">
        <label class="form-label">酶切位点一</label>
        <EnzymeAutocomplete v-model="enzyme5" :enzymes="enzymeMap" placeholder="如 NdeI" />
      </div>

      <div class="form-group" v-if="cloningMethod === 'restriction' || (cloningMethod === 'gibson' && gibsonLinearization === 'double_digest')">
        <label class="form-label">酶切位点二</label>
        <EnzymeAutocomplete v-model="enzyme3" :enzymes="enzymeMap" placeholder="如 XhoI" />
      </div>

      <div class="form-group">
        <label class="form-label">插入方向</label>
        <select v-model="insertDirection" class="form-select">
          <option value="auto">自动判定（按载体启动子/RBS）</option>
          <option value="reverse">反向（反义构建）</option>
          <option value="plus">正链</option>
          <option value="minus">负链</option>
        </select>
      </div>

      <div class="form-group" v-if="sequenceType === 'amino_acid'">
        <label class="form-label">目标物种</label>
        <select v-model="targetSpecies" class="form-select">
          <option value="ecoli">E. coli</option>
          <option value="human">Human</option>
          <option value="yeast">Yeast</option>
          <option value="cho">CHO</option>
        </select>
      </div>

      <div class="form-group" v-if="sequenceType === 'amino_acid'">
        <label class="form-label">GC 含量目标 (%)</label>
        <div class="range-inputs">
          <input v-model.number="gcMin" type="number" class="form-input" min="20" max="50" />
          <span>—</span>
          <input v-model.number="gcMax" type="number" class="form-input" min="50" max="80" />
        </div>
      </div>

      <div class="form-group" v-if="sequenceType === 'amino_acid'">
        <label class="checkbox-label">
          <input type="checkbox" v-model="optimizeCodons" />
          <span>启用密码子优化</span>
        </label>
      </div>

      <div class="form-group" v-if="sequenceType === 'amino_acid' && optimizeCodons">
        <label class="form-label">密码子表基准</label>
        <select v-model="codonProfile" class="form-select">
          <option value="genomic">全基因组基准（默认）</option>
          <option value="high_expression">高表达参考基因集</option>
        </select>
      </div>

      <div class="form-group" v-if="sequenceType === 'amino_acid' && optimizeCodons">
        <label class="form-label">优化策略</label>
        <select v-model="codonStrategy" class="form-select">
          <option value="max_cai">全局最大适应度（Max CAI）</option>
          <option value="harmonize">局部翻译速度协调（Harmonization）</option>
        </select>
      </div>

      <div class="form-group" v-if="sequenceType === 'amino_acid'">
        <label class="form-label">排除酶切位点（逗号分隔，可选）</label>
        <input v-model="excludeEnzymesText" type="text" class="form-input" placeholder="如 EcoRI, BamHI" />
      </div>

      <div class="form-group">
        <label class="checkbox-label">
          <input type="checkbox" v-model="trimRedundantStart" />
          <span>位点自带起始密码子时去除冗余 ATG</span>
        </label>
      </div>

      <div class="form-group">
        <label class="checkbox-label">
          <input type="checkbox" v-model="vectorNamePrefix" />
          <span>质粒名加载体名前缀（载体名-序列名）</span>
        </label>
      </div>

      <div class="form-group">
        <label class="form-label">实验方案语言</label>
        <div class="language-toggle">
          <button type="button" class="toggle-btn" :class="{ active: protocolLanguage === 'zh' }" @click="protocolLanguage = 'zh'">中文</button>
          <button type="button" class="toggle-btn" :class="{ active: protocolLanguage === 'en' }" @click="protocolLanguage = 'en'">English</button>
        </div>
      </div>
    </div>

    <p v-if="cloningMethod === 'restriction'" class="hint-text">
      两把酶的先后顺序不影响结果：基因接哪一端由载体自己的启动子/RBS 判定。
    </p>

    <!-- 全基因合成参数 -->
    <div v-if="insertSource === 'gene_synthesis'" class="synth-params">
      <div class="form-group">
        <label class="form-label">寡核苷酸长度范围 (bp)</label>
        <div class="range-inputs">
          <input v-model.number="oligoLengthMin" type="number" class="form-input" min="20" max="100" placeholder="最短" />
          <span>—</span>
          <input v-model.number="oligoLengthMax" type="number" class="form-input" min="30" max="120" placeholder="最长" />
        </div>
        <p class="hint-text">算法会在该范围内均衡分片，每片同时给出正链与反义链</p>
      </div>
      <div class="form-group">
        <label class="form-label">重叠区域长度 (bp)</label>
        <input v-model.number="overlapLength" type="number" class="form-input" min="10" max="40" />
      </div>
    </div>
  </div>
</template>

<style scoped>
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

.hint {
  font-size: 0.875rem;
  color: var(--text-secondary);
  margin-bottom: 1rem;
}

.hint-text {
  font-size: 0.8rem;
  color: var(--text-secondary);
  margin-top: 0.25rem;
}

.params-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 1rem;
}

.checkbox-label {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  cursor: pointer;
}

.vector-mode-row {
  display: flex;
  gap: 0.75rem;
}

.vector-mode-row .mode-select {
  max-width: 180px;
}

.language-toggle {
  display: flex;
  gap: 0;
  border: 1px solid #d1d5db;
  border-radius: 0.5rem;
  overflow: hidden;
  width: fit-content;
}

.toggle-btn {
  padding: 0.4rem 1rem;
  border: none;
  background: white;
  cursor: pointer;
  font-size: 0.85rem;
}

.toggle-btn.active {
  background: var(--primary-color);
  color: white;
}

.range-inputs {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

.range-inputs .form-input {
  width: 90px;
}

.synth-params {
  margin-top: 1rem;
  padding-top: 1rem;
  border-top: 1px dashed #e5e7eb;
}
</style>
