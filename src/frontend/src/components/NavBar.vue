<script setup lang="ts">
import { ref, onMounted, computed, watch } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { RouterLink, useRouter } from 'vue-router'
import AuthModal from './AuthModal.vue'

const router = useRouter()
const authStore = useAuthStore()
const showAuthModal = ref(false)
// user from store
const user = ref<any>(null)  // will be set from authStore
const showUserMenu = ref(false)
const showMobileMenu = ref(false)

onMounted(() => {
  authStore.initSession()
  user.value = authStore.user
})

// Watch store changes
watch(() => authStore.user, (newUser) => {
  user.value = newUser
})

// 路由变化后收起窄屏导航，避免菜单遮住新页面内容。
watch(() => router.currentRoute.value.fullPath, () => {
  showMobileMenu.value = false
})

// 会话中途失效：收起用户菜单；停留在仅管理员可见的页面时回首页
watch(() => authStore.sessionExpired, (expired) => {
  if (!expired) return
  showUserMenu.value = false
  if (router.currentRoute.value.meta?.adminOnly) router.push('/')
})

function reloginAfterExpiry() {
  authStore.dismissSessionExpired()
  showAuthModal.value = true
}

// 功能导航项：按站点配置过滤（siteConfig 未加载完成时 featureAllowed 放行全部）
const navItems = [
  { to: '/', label: '首页', feature: null },
  { to: '/design', label: '设计', feature: 'design' },
  { to: '/batch', label: '批量设计', feature: 'batch' },
  { to: '/vectors', label: '载体库', feature: 'vectors' },
  { to: '/sequencing', label: '测序分析', feature: 'sequencing' },
  { to: '/sequencing/batch', label: '批量测序', feature: 'sequencing_batch' },
  { to: '/analysis', label: '序列工具', feature: 'analysis' },
  { to: '/map', label: '图谱', feature: 'map' }
]

const visibleNavItems = computed(() =>
  navItems.filter((item) => item.feature === null || authStore.featureAllowed(item.feature))
)

function handleAuthClick() {
  if (user.value) {
    showUserMenu.value = !showUserMenu.value
  } else {
    showAuthModal.value = true
  }
}

function handleAuthenticated(userData: any) {
  user.value = userData
  showAuthModal.value = false
}

// 登出失败时会话仍有效（Cookie 只能由服务端删除），保持登录态并提示重试
const logoutError = ref('')

async function handleLogout() {
  logoutError.value = ''
  try {
    await authStore.logout()
  } catch {
    logoutError.value = '退出登录未完成，请稍后重试'
    return
  }
  user.value = null
  showUserMenu.value = false
  router.push('/')
}

function closeMenus() {
  showMobileMenu.value = false
  showUserMenu.value = false
}

function goToBatch() {
  showUserMenu.value = false
  router.push('/batch')
}
</script>

<template>
  <nav class="navbar" @keydown.esc="closeMenus">
    <div class="nav-brand">
      <span class="logo">🧬</span>
      <RouterLink to="/" class="brand-text">Plasmid Designer</RouterLink>
    </div>
    
    <button
      class="nav-toggle"
      type="button"
      aria-label="打开或收起导航菜单"
      aria-controls="primary-navigation"
      :aria-expanded="showMobileMenu"
      @click="showMobileMenu = !showMobileMenu"
    >
      <span aria-hidden="true">{{ showMobileMenu ? '✕' : '☰' }}</span>
    </button>

    <div id="primary-navigation" class="nav-links" :class="{ 'nav-links--open': showMobileMenu }">
      <RouterLink
        v-for="item in visibleNavItems"
        :key="item.to"
        :to="item.to"
        class="nav-link"
        @click="showMobileMenu = false"
      >
        {{ item.label }}
      </RouterLink>
    </div>
    
    <div class="nav-user">
      <!-- 会话核实中：不显示登录按钮也不显示用户菜单，只占位防止布局跳动 -->
      <span
        v-if="authStore.checking"
        class="auth-placeholder"
        role="status"
        aria-label="正在确认登录状态"
      ></span>
      <div v-else-if="user" class="user-section">
        <button
          class="user-btn"
          type="button"
          :aria-expanded="showUserMenu"
          @click="handleAuthClick"
        >
          <span class="user-avatar">{{ user.username?.charAt(0).toUpperCase() || 'U' }}</span>
          <span class="user-name">{{ user.username }}</span>
        </button>
        
        <div v-if="showUserMenu" class="user-dropdown">
          <div class="dropdown-header">
            {{ user.email }}
          </div>
          <div class="dropdown-divider"></div>
          <RouterLink v-if="authStore.isAdmin" to="/admin" class="dropdown-item">
            ⚙️ 站点管理
          </RouterLink>
          <RouterLink v-if="authStore.featureAllowed('batch')" to="/batch" class="dropdown-item" @click="goToBatch">
            📦 批量设计
          </RouterLink>
          <RouterLink v-if="authStore.featureAllowed('sequencing_batch')" to="/sequencing/batch" class="dropdown-item">
            🧬 批量测序
          </RouterLink>
          <button class="dropdown-item logout-btn" @click="handleLogout">
            🚪 退出登录
          </button>
          <div v-if="logoutError" class="logout-error" role="alert">{{ logoutError }}</div>
        </div>
      </div>
      
      <button v-else class="login-btn" @click="showAuthModal = true">
        登录 / 注册
      </button>
    </div>
    
    <div v-if="authStore.sessionExpired && !user" class="session-expired" role="alert">
      <span>登录已过期，请重新登录</span>
      <button class="session-expired-login" @click="reloginAfterExpiry">重新登录</button>
      <button class="session-expired-close" aria-label="关闭提示" @click="authStore.dismissSessionExpired()">×</button>
    </div>

    <AuthModal 
      v-if="showAuthModal" 
      @close="showAuthModal = false"
      @authenticated="handleAuthenticated"
    />
  </nav>
</template>

<style scoped>
.navbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-4) var(--space-8);
  background-color: var(--color-surface-card);
  box-shadow: var(--shadow-sm);
  position: relative;
}

.nav-brand {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.nav-toggle {
  display: none;
  align-items: center;
  justify-content: center;
  flex: 0 0 var(--control-height-lg);
  width: var(--control-height-lg);
  height: var(--control-height-lg);
  border: 1px solid var(--color-border-subtle);
  border-radius: var(--radius-md);
  background: var(--color-surface-card);
  color: var(--color-text-primary);
  font-size: var(--font-size-xl);
}

.nav-toggle:hover {
  background: var(--color-surface-sunken);
}

.logo {
  font-size: var(--font-size-2xl);
}

.brand-text {
  font-size: var(--font-size-xl);
  font-weight: var(--font-weight-semibold);
  color: var(--color-accent);
  text-decoration: none;
  white-space: nowrap;
}

.nav-links {
  display: flex;
  gap: var(--space-6);
}

.nav-link {
  color: var(--color-text-secondary);
  text-decoration: none;
  font-weight: var(--font-weight-medium);
  white-space: nowrap;
  transition: color var(--duration-base) var(--ease-standard);
}

.nav-link:hover,
.nav-link.router-link-active {
  color: var(--color-accent);
}

.nav-user {
  position: relative;
}

.user-section {
  position: relative;
}

.auth-placeholder {
  display: inline-block;
  width: 6.5rem;
  height: 2.25rem;
  border-radius: var(--radius-pill);
  background: var(--color-surface-sunken);
  opacity: 0.6;
}

.user-btn {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-4);
  background: var(--color-surface-sunken);
  border: none;
  border-radius: var(--radius-pill);
  cursor: pointer;
  transition: background-color var(--duration-base) var(--ease-standard);
}

.user-btn:hover {
  background: var(--color-border-subtle);
}

.user-avatar {
  width: 28px;
  height: 28px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--color-accent);
  color: var(--color-on-accent);
  border-radius: 50%;
  font-weight: var(--font-weight-semibold);
  font-size: var(--font-size-base);
}

.user-name {
  font-weight: var(--font-weight-medium);
  color: var(--color-text-primary);
}

.login-btn {
  padding: var(--space-2) var(--space-5);
  background: var(--color-accent);
  color: var(--color-on-accent);
  border: none;
  border-radius: var(--radius-pill);
  cursor: pointer;
  font-weight: var(--font-weight-medium);
  transition: background-color var(--duration-base) var(--ease-standard);
}

.login-btn:hover {
  background: var(--color-accent-hover);
}

.user-dropdown {
  position: absolute;
  top: calc(100% + var(--space-2));
  right: 0;
  background: var(--color-surface-card);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-md);
  min-width: 200px;
  overflow: hidden;
  z-index: var(--z-dropdown);
}

.dropdown-header {
  padding: var(--space-3) var(--space-4);
  font-size: var(--font-size-xs);
  color: var(--color-text-muted);
  border-bottom: 1px solid var(--color-border-subtle);
}

.dropdown-divider {
  height: 1px;
  background: var(--color-border-subtle);
}

.dropdown-item {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: var(--space-3) var(--space-4);
  background: none;
  border: none;
  text-align: left;
  cursor: pointer;
  color: var(--color-text-primary);
  text-decoration: none;
  transition: background-color var(--duration-base) var(--ease-standard);
}

.dropdown-item:hover {
  background: var(--color-surface-sunken);
}

.session-expired {
  position: absolute;
  top: 100%;
  right: var(--space-8);
  z-index: var(--z-sticky);
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-4);
  background: var(--color-warning-bg);
  border: 1px solid var(--color-warning-border);
  border-radius: var(--radius-sm);
  color: var(--color-warning-ink);
  font-size: var(--font-size-base);
}

.session-expired button {
  border: none;
  background: none;
  cursor: pointer;
  color: inherit;
}

.session-expired-login {
  font-weight: var(--font-weight-semibold);
  text-decoration: underline;
}

.logout-error {
  padding: var(--space-2) var(--space-4);
  color: var(--color-danger);
  font-size: var(--font-size-base);
}

.logout-btn {
  color: var(--color-danger);
}

/* 窄屏：保留全部入口与门控结果，通过可访问按钮折叠。 */
@media (max-width: 1180px) {
  .navbar {
    flex-wrap: wrap;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
  }

  .nav-brand {
    flex: 1 1 auto;
  }

  .brand-text {
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .nav-toggle {
    display: inline-flex;
  }

  .nav-user {
    margin-left: 0;
  }

  .nav-links {
    display: none;
    order: 4;
    flex: 0 0 100%;
    flex-direction: column;
    gap: var(--space-1);
    padding-top: var(--space-3);
    border-top: 1px solid var(--color-border-subtle);
  }

  .nav-links--open {
    display: flex;
  }

  .nav-link {
    display: block;
    padding: var(--space-3);
    border-radius: var(--radius-md);
  }

  .nav-link:hover,
  .nav-link.router-link-active {
    background: var(--color-surface-sunken);
  }

  .session-expired {
    top: calc(100% + var(--space-2));
    right: var(--space-4);
    left: var(--space-4);
    flex-wrap: wrap;
  }
}

@media (max-width: 480px) {
  .navbar {
    gap: var(--space-2);
    padding-inline: var(--space-3);
  }

  .brand-text {
    font-size: var(--font-size-md);
  }

  .logo {
    font-size: var(--font-size-xl);
  }

  .user-name {
    display: none;
  }

  .login-btn {
    padding-inline: var(--space-3);
    white-space: nowrap;
  }
}
</style>
