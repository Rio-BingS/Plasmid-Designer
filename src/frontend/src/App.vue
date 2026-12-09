<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterView, useRoute } from 'vue-router'
import NavBar from './components/NavBar.vue'
import DisclaimerModal from './components/DisclaimerModal.vue'

const route = useRoute()
const isWidePage = computed(() => Boolean(route.meta?.wide))
const disclaimerRef = ref<InstanceType<typeof DisclaimerModal> | null>(null)
</script>

<template>
  <div class="app">
    <NavBar />
    <main class="main-content" :class="{ 'main-content--wide': isWidePage }">
      <RouterView />
    </main>
    <footer class="app-footer">
      <span class="footer-badge">个人项目</span>
      <span>仅供学习与科研参考 · 设计结果与数据未经实验验证，不用于临床/诊断 · 序列数据来源见</span>
      <button class="footer-link" @click="disclaimerRef?.open()">免责声明</button>
    </footer>
    <DisclaimerModal ref="disclaimerRef" />
  </div>
</template>

<style scoped>
.app {
  min-height: 100vh;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.main-content {
  flex: 1;
  width: 100%;
  max-width: 1400px;
  min-width: 0;
  margin: 0 auto;
  padding: clamp(1rem, 2.5vw, 2rem);
}

/* 宽屏科研工作台页面（测序分析 / 批量测序）：释放两侧空白，提升图谱、峰图与验收表空间利用率 */
.main-content--wide {
  max-width: min(1760px, 98vw);
  padding: clamp(0.75rem, 1.5vw, 1.25rem) clamp(0.75rem, 2vw, 1.25rem) clamp(1rem, 2vw, 1.5rem);
}

.app-footer {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 0.45rem;
  padding: 0.8rem 1rem;
  border-top: 1px solid #EEF1F5;
  font-size: 0.75rem;
  /* 浅灰字在近白底上对比度不足，改为现有次要文本色。 */
  color: var(--text-secondary);
  background: #FCFDFE;
}

.footer-badge {
  padding: 1px 8px;
  border: 1px solid #DDE3EC;
  border-radius: 999px;
  background: #F4F6FA;
  color: #6B7280;
  font-size: 0.7rem;
}

.footer-link {
  border: none;
  background: none;
  padding: 0;
  font-size: 0.75rem;
  color: #2563EB;
  cursor: pointer;
}

.footer-link:hover {
  text-decoration: underline;
}

@media (max-width: 640px) {
  .main-content,
  .main-content--wide {
    padding-inline: 0.75rem;
  }

  .app-footer {
    padding-inline: 0.75rem;
    text-align: center;
  }
}
</style>
