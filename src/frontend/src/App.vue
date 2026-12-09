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
  max-width: var(--container-workbench);
  min-width: 0;
  margin: 0 auto;
  padding: clamp(var(--space-4), 2.5vw, var(--space-8));
}

/* 宽屏科研工作台页面（测序分析 / 批量测序）：释放两侧空白，提升图谱、峰图与验收表空间利用率 */
.main-content--wide {
  max-width: min(var(--container-ultrawide), 98vw);
  padding: clamp(var(--space-3), 1.5vw, var(--space-5)) clamp(var(--space-3), 2vw, var(--space-5))
    clamp(var(--space-4), 2vw, var(--space-6));
}

.app-footer {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border-top: 1px solid var(--color-border-subtle);
  font-size: var(--font-size-xs);
  /* 浅灰字在近白底上对比度不足，改为现有次要文本色。 */
  color: var(--color-text-secondary);
  background: var(--color-surface-card);
}

.footer-badge {
  padding: 1px var(--space-2);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-pill);
  background: var(--color-surface-sunken);
  color: var(--color-text-muted);
  font-size: var(--font-size-2xs);
}

.footer-link {
  border: none;
  background: none;
  padding: 0;
  font-size: var(--font-size-xs);
  color: var(--color-accent);
  cursor: pointer;
}

.footer-link:hover {
  text-decoration: underline;
}

@media (max-width: 640px) {
  .main-content,
  .main-content--wide {
    padding-inline: var(--space-3);
  }

  .app-footer {
    padding-inline: var(--space-3);
    text-align: center;
  }
}
</style>
