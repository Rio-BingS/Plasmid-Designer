<script setup lang="ts">
import type { CodonTable, RestrictionPreview } from '@/types'
import EnzymeAutocomplete from '@/components/EnzymeAutocomplete.vue'
import RestrictionPreviewCard from '@/components/RestrictionPreview.vue'

defineProps<{
  sequenceType: 'amino_acid' | 'dna'
  enzymeMap: Record<string, { recognition_sequence?: string; is_type_iis?: boolean }>
  ggEnzymeMap: Record<string, { recognition_sequence: string }>
  gibsonMcsMap: Record<string, { recognition_sequence: string }>
  enzymeCountBadges: Record<string, number>
  preview: RestrictionPreview | null
  previewLoading: boolean
  previewError: string
  codonTables: CodonTable[]
  excludeEnzymesApplicable: boolean
}>()

const protocolLanguage = defineModel<'zh' | 'en'>('protocolLanguage', { required: true })
const cloningMethod = defineModel<'gibson' | 'golden_gate' | 'restriction'>('cloningMethod', { required: true })
const gibsonLinearization = defineModel<'double_digest' | 'single_site' | 'custom_arms'>('gibsonLinearization', { required: true })
const enzyme = defineModel<string>('enzyme', { required: true })
const enzyme5 = defineModel<string>('enzyme5', { required: true })
const enzyme3 = defineModel<string>('enzyme3', { required: true })
const reverseInsert = defineModel<boolean>('reverseInsert', { required: true })
const manualStrand = defineModel<'' | 'plus' | 'minus'>('manualStrand', { required: true })
const allowBackboneCuts = defineModel<boolean>('allowBackboneCuts', { required: true })
const selectedCutPair = defineModel<[number, number] | null>('selectedCutPair', { required: true })
const gibsonSite = defineModel<string>('gibsonSite', { required: true })
const customArm5 = defineModel<string>('customArm5', { required: true })
const customArm3 = defineModel<string>('customArm3', { required: true })
const designBackbonePrimers = defineModel<boolean>('designBackbonePrimers', { required: true })
const keepRestrictionSites = defineModel<boolean>('keepRestrictionSites', { required: true })
const autoTrimStartCodon = defineModel<boolean>('autoTrimStartCodon', { required: true })
const homologyArm = defineModel<number>('homologyArm', { required: true })
const optimizeCodons = defineModel<boolean>('optimizeCodons', { required: true })
const targetSpecies = defineModel<string>('targetSpecies', { required: true })
const gcMin = defineModel<number>('gcMin', { required: true })
const gcMax = defineModel<number>('gcMax', { required: true })
const excludeEnzymes = defineModel<string[]>('excludeEnzymes', { required: true })
</script>

<template>
  <!-- 克隆方法 -->
  <div class="form-section">
    <h2>克隆方法</h2>

    <div class="form-group" style="margin-bottom: 1rem;">
      <label class="form-label">实验方案语言</label>
      <div class="language-toggle">
        <button
          type="button"
          class="toggle-btn"
          :class="{ active: protocolLanguage === 'zh' }"
          @click="protocolLanguage = 'zh'"
        >中文</button>
        <button
          type="button"
          class="toggle-btn"
          :class="{ active: protocolLanguage === 'en' }"
          @click="protocolLanguage = 'en'"
        >English</button>
      </div>
    </div>

    <div class="method-cards">
      <button
        type="button"
        class="method-card"
        :class="{ active: cloningMethod === 'gibson' }"
        :aria-pressed="cloningMethod === 'gibson'"
        @click="cloningMethod = 'gibson'"
      >
        <h3>Gibson Assembly</h3>
        <p>无疤痕连接，适合多片段组装</p>
      </button>

      <button
        type="button"
        class="method-card"
        :class="{ active: cloningMethod === 'golden_gate' }"
        :aria-pressed="cloningMethod === 'golden_gate'"
        @click="cloningMethod = 'golden_gate'"
      >
        <h3>Golden Gate</h3>
        <p>标准化克隆，适合高通量</p>
      </button>

      <button
        type="button"
        class="method-card"
        :class="{ active: cloningMethod === 'restriction' }"
        :aria-pressed="cloningMethod === 'restriction'"
        @click="cloningMethod = 'restriction'"
      >
        <h3>限制性酶切</h3>
        <p>传统双酶切，定向克隆</p>
      </button>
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
      <RestrictionPreviewCard
        v-model:allow-backbone-cuts="allowBackboneCuts"
        v-model:cut-pair="selectedCutPair"
        :preview="preview"
        :loading="previewLoading"
        :error="previewError"
      />
    </div>
  </div>

  <!-- 密码子优化 -->
  <div v-if="sequenceType === 'amino_acid'" class="form-section">
    <h2>密码子优化</h2>

    <div class="form-group checkbox-group">
      <label class="checkbox-label">
        <input v-model="optimizeCodons" type="checkbox" />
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
</template>

<style scoped>
/* .form-section 的底色/内边距/圆角/阴影由全局 components.css 提供，这里只留页面特有排版。 */

.form-section h2 {
  font-size: var(--font-size-lg);
  margin-bottom: var(--space-4);
  color: var(--color-accent);
}

.enzyme-with-count {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.enzyme-with-count > :first-child {
  width: 240px;
  flex: 0 1 240px;
}

.cut-count-badge {
  flex-shrink: 0;
  font-size: var(--font-size-xs);
  padding: 0.125rem var(--space-2);
  border-radius: var(--radius-pill);
  white-space: nowrap;
}

.cut-count-badge.warn {
  background: var(--color-warning-bg);
  color: var(--color-warning);
  border: 1px solid var(--color-warning-border);
}

.method-cards {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--space-4);
  margin-bottom: var(--space-4);
}

.method-card {
  width: 100%;
  padding: var(--space-4);
  background: var(--color-surface-card);
  color: inherit;
  font: inherit;
  text-align: left;
  border: 2px solid var(--color-border-subtle);
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: border-color var(--duration-base) var(--ease-standard),
    background-color var(--duration-base) var(--ease-standard);
}

.method-card:hover {
  border-color: var(--color-accent);
}

.method-card.active {
  border-color: var(--color-accent);
  background-color: var(--color-accent-tint);
}

.method-card h3 {
  font-size: var(--font-size-md);
  margin-bottom: var(--space-1);
}

.method-card p {
  font-size: var(--font-size-xs);
  color: var(--color-text-secondary);
}

.method-params {
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-border-subtle);
}

.checkbox-group {
  margin-bottom: var(--space-2);
}

.checkbox-label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  cursor: pointer;
}

.optimize-params {
  margin-top: var(--space-4);
}

.range-inputs {
  display: flex;
  gap: var(--space-4);
}

.range-inputs input {
  flex: 1;
}

.language-toggle {
  display: inline-flex;
  border: 2px solid var(--color-border-subtle);
  border-radius: var(--radius-md);
  overflow: hidden;
}

.hint-text {
  font-size: var(--font-size-xs);
  margin-top: 0.35rem;
}

.direction-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3) var(--space-5);
  margin-top: var(--space-2);
}

.direction-manual {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  font-size: 0.78rem;
  color: var(--color-text-secondary);
}

.direction-select {
  padding: 0.25rem 0.4rem;
  border: 1px solid var(--color-border-strong);
  border-radius: var(--radius-sm);
  font-size: 0.78rem;
  background: var(--color-surface-card);
}

.warning-text {
  color: var(--color-warning);
}

.toggle-btn {
  padding: 0.4rem var(--space-4);
  border: none;
  background: var(--color-surface-card);
  cursor: pointer;
  font-size: var(--font-size-base);
  transition: background-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard);
}

.toggle-btn:not(:last-child) {
  border-right: 1px solid var(--color-border-subtle);
}

.toggle-btn.active {
  background: var(--color-accent);
  color: var(--color-on-accent);
}

.toggle-btn:hover:not(.active) {
  background: var(--color-surface-sunken);
}

</style>
