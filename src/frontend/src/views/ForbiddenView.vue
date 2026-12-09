<script setup lang="ts">
/** 功能未开放 — 管理员未对当前用户组开放该功能时的落地页 */
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const FEATURE_LABELS: Record<string, string> = {
  design: '引物/序列设计',
  batch: '批量设计',
  vectors: '载体库',
  sequencing: '测序分析',
  sequencing_batch: '批量测序分析',
  analysis: '序列工具',
  codon: '密码子表',
  map: '质粒图谱'
}

const label = computed(() => FEATURE_LABELS[String(route.query.feature)] || '该功能')
const loggedIn = computed(() => auth.isAuthenticated)
</script>

<template>
  <div class="forbidden-page">
    <div class="card">
      <div class="icon">🔒</div>
      <h2>{{ label }}未开放</h2>
      <p v-if="!loggedIn">管理员未对未登录访客开放「{{ label }}」。
        <a class="link" @click="router.push('/')">登录</a>
        后可能可以使用，或联系管理员开通。
      </p>
      <p v-else>管理员未对普通账号开放「{{ label }}」，如有需要请联系管理员。</p>
      <button class="btn" @click="router.push('/')">返回首页</button>
    </div>
  </div>
</template>

<style scoped>
.forbidden-page {
  display: flex;
  justify-content: center;
  padding-top: var(--space-12);
}

/* 卡片底板由全局 .card 提供，这里只补居中与宽度 */
.card {
  text-align: center;
  max-width: 420px;
  padding: var(--space-10);
}

.icon {
  font-size: var(--font-size-3xl);
  margin-bottom: var(--space-2);
}

h2 {
  margin: 0 0 var(--space-3);
}

p {
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
  line-height: var(--line-height-base);
}

.link {
  color: var(--color-accent);
  cursor: pointer;
  text-decoration: underline;
}

/* 按钮基础外观来自全局 .btn；无变体 class 时按主操作着色 */
.btn {
  margin-top: var(--space-4);
  border-color: var(--color-accent);
  background: var(--color-accent);
  color: var(--color-on-accent);
}

.btn:hover:not(:disabled) {
  border-color: var(--color-accent-hover);
  background: var(--color-accent-hover);
}
</style>
