<script setup lang="ts">
/**
 * 个人项目免责声明：首次访问弹出确认（localStorage 记忆，只弹一次），
 * 页脚入口可随时重新打开完整声明。
 */
import { ref, onMounted } from 'vue'

const STORAGE_KEY = 'disclaimer_ack_v1'
const visible = ref(false)

onMounted(() => {
  try {
    if (!localStorage.getItem(STORAGE_KEY)) visible.value = true
  } catch {
    visible.value = true // 隐身模式等 localStorage 不可用时，每次进入都提示
  }
})

function acknowledge() {
  try {
    localStorage.setItem(STORAGE_KEY, new Date().toISOString())
  } catch { /* 忽略存储失败 */ }
  visible.value = false
}

defineExpose({ open: () => { visible.value = true } })
</script>

<template>
  <Teleport to="body">
    <div v-if="visible" class="disclaimer-overlay" role="dialog" aria-modal="true" aria-label="使用须知">
        <div class="disclaimer-card">
          <div class="disclaimer-icon">🧬</div>
          <h2 class="disclaimer-title">使用须知与免责声明</h2>
          <div class="disclaimer-body">
            <p>
              本站为<strong>个人学习项目</strong>，非专业生物信息学产品，不含任何形式的技术支持与服务承诺。
            </p>
            <ul>
              <li>设计结果、序列与注释<strong>仅供学习与科研参考</strong>，不构成实验操作建议，<strong>严禁用于临床、诊断或生产用途</strong>；</li>
              <li>内置载体数据来自 <a href="https://www.snapgene.com/plasmids" target="_blank" rel="noopener">SnapGene</a>、
                <a href="https://www.ncbi.nlm.nih.gov/" target="_blank" rel="noopener">NCBI</a> 等公开来源并记录出处，
                但<strong>未经独立实验验证</strong>，使用前请自行核对；</li>
              <li class="disclaimer-sources">限制性内切酶数据（识别序列、切点、厂商、同切酶）来自
                <a href="http://rebase.neb.com/rebase/rebase.html" target="_blank" rel="noopener">REBASE</a>（经 Biopython Bio.Restriction）：
                Roberts R.J., Vincze T., Posfai J., Macelis D. REBASE: a database for DNA restriction and modification:
                enzymes, genes and genomes. <em>Nucleic Acids Res.</em> 51:D629-D630 (2023),
                <a href="https://doi.org/10.1093/nar/gkac975" target="_blank" rel="noopener">doi:10.1093/nar/gkac975</a>；
                图谱页的 accession 导入经 <a href="https://www.ncbi.nlm.nih.gov/books/NBK25501/" target="_blank" rel="noopener">NCBI E-utilities</a>
                获取 GenBank 记录，感谢 NCBI 提供公开数据；</li>
              <li>任何实际实验（含克隆、测序、合成）请由具备资质的专业人员<strong>复核确认</strong>后进行，使用本站结果产生的一切后果由使用者自行承担。</li>
            </ul>
          </div>
          <button class="disclaimer-btn" @click="acknowledge">我已阅读并知晓</button>
        </div>
      </div>
  </Teleport>
</template>

<style scoped>
/* 遮罩 / 面板 / 按钮基础外观与其他 modal 保持一致（结构与 class 不变） */
.disclaimer-overlay {
  position: fixed;
  inset: 0;
  background: rgb(15 23 42 / 0.5);
  background: color-mix(in srgb, var(--color-surface-inverse) 50%, transparent);
  backdrop-filter: blur(2px);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: var(--z-modal);
  padding: var(--space-4);
}

.disclaimer-card {
  background: var(--color-surface-card);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
  max-width: 520px;
  width: 100%;
  padding: var(--space-8) var(--space-10) var(--space-6);
  text-align: center;
  max-height: 90vh;
  overflow-y: auto;
}

.disclaimer-icon {
  font-size: var(--font-size-3xl);
  margin-bottom: var(--space-2);
}

.disclaimer-title {
  font-size: var(--font-size-xl);
  margin: 0 0 var(--space-4);
  color: var(--color-text-primary);
}

.disclaimer-body {
  text-align: left;
  font-size: var(--font-size-base);
  line-height: var(--line-height-relaxed);
  color: var(--color-text-secondary);
  background: var(--color-surface-page);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-4);
}

.disclaimer-body p {
  margin: 0 0 var(--space-3);
}

.disclaimer-body ul {
  margin: 0;
  padding-left: var(--space-5);
}

.disclaimer-body li {
  margin-bottom: var(--space-2);
}

.disclaimer-body li:last-child {
  margin-bottom: 0;
}

.disclaimer-body a {
  color: var(--color-accent);
  text-decoration: none;
}

.disclaimer-body a:hover {
  text-decoration: underline;
}

.disclaimer-btn {
  margin-top: var(--space-5);
  padding: var(--space-3) var(--space-10);
  border: 1px solid var(--color-accent);
  border-radius: var(--radius-md);
  background: var(--color-accent);
  color: var(--color-on-accent);
  font-size: var(--font-size-md);
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease-standard),
    border-color var(--duration-fast) var(--ease-standard);
}

.disclaimer-btn:hover {
  border-color: var(--color-accent-hover);
  background: var(--color-accent-hover);
}

.disclaimer-fade-enter-active {
  transition: opacity var(--duration-base) var(--ease-standard);
}

.disclaimer-fade-enter-from {
  opacity: 0;
}
</style>
