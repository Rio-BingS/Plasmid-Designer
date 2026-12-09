<script setup lang="ts">
import { RouterLink } from 'vue-router'
</script>

<template>
  <div class="home-page">
    <div class="hero">
      <h1>🧬 Plasmid Designer</h1>
      <p class="hero-subtitle">自动化质粒构建设计平台</p>
      <p class="hero-description">
        从氨基酸或DNA序列开始，自动完成密码子优化、引物设计、克隆策略生成
      </p>
      <RouterLink to="/design" class="btn btn-primary hero-btn">
        开始设计
      </RouterLink>
    </div>
    
    <div class="features">
      <div class="feature-card">
        <div class="feature-icon">⚡</div>
        <h3>密码子优化</h3>
        <p>多物种优化算法，CAI最大化，GC平衡</p>
      </div>
      
      <div class="feature-card">
        <div class="feature-icon">🧪</div>
        <h3>多种克隆方法</h3>
        <p>支持 Gibson Assembly、Golden Gate、限制性酶切克隆</p>
      </div>
      
      <div class="feature-card">
        <div class="feature-icon">📊</div>
        <h3>自动引物设计</h3>
        <p>基于 Primer3 算法，自动设计高质量引物</p>
      </div>
      
      <div class="feature-card">
        <div class="feature-icon">📄</div>
        <h3>完整输出</h3>
        <p>GenBank 文件、引物订单表、实验方案一站式生成</p>
      </div>
    </div>
    
    <div class="workflow">
      <h2>工作流程</h2>
      <div class="workflow-steps">
        <div class="step">
          <div class="step-number">1</div>
          <div class="step-content">
            <h4>输入序列</h4>
            <p>上传氨基酸序列或DNA序列</p>
          </div>
        </div>
        
        <div class="step-arrow">→</div>
        
        <div class="step">
          <div class="step-number">2</div>
          <div class="step-content">
            <h4>选择载体和方法</h4>
            <p>选择目标载体和克隆方法</p>
          </div>
        </div>
        
        <div class="step-arrow">→</div>
        
        <div class="step">
          <div class="step-number">3</div>
          <div class="step-content">
            <h4>自动设计</h4>
            <p>系统自动优化和设计</p>
          </div>
        </div>
        
        <div class="step-arrow">→</div>
        
        <div class="step">
          <div class="step-number">4</div>
          <div class="step-content">
            <h4>下载结果</h4>
            <p>获取完整设计方案</p>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.home-page {
  max-width: 1000px;
  margin: 0 auto;
}

.hero {
  text-align: center;
  padding: 4rem var(--space-8);
  background: var(--color-surface-card);
  border-radius: var(--radius-lg);
  margin-bottom: var(--space-12);
  box-shadow: var(--shadow-sm);
}

.hero h1 {
  font-size: 2.5rem;
  margin-bottom: var(--space-2);
}

.hero-subtitle {
  font-size: var(--font-size-xl);
  color: var(--color-accent);
  margin-bottom: var(--space-4);
}

.hero-description {
  color: var(--color-text-secondary);
  margin-bottom: var(--space-8);
  max-width: 600px;
  margin-left: auto;
  margin-right: auto;
}

.hero-btn {
  font-size: var(--font-size-lg);
  padding: var(--space-4) var(--space-8);
}

.features {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: var(--space-6);
  margin-bottom: var(--space-12);
}

.feature-card {
  background: var(--color-surface-card);
  padding: var(--space-8);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
}

.feature-icon {
  font-size: 2.5rem;
  margin-bottom: var(--space-4);
}

.feature-card h3 {
  font-size: var(--font-size-lg);
  margin-bottom: var(--space-2);
}

.feature-card p {
  color: var(--color-text-secondary);
  font-size: var(--font-size-base);
}

.workflow {
  background: var(--color-surface-card);
  padding: var(--space-8);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
}

.workflow h2 {
  text-align: center;
  margin-bottom: var(--space-8);
}

.workflow-steps {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-4);
}

.step {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  max-width: 150px;
}

.step-number {
  width: 40px;
  height: 40px;
  border-radius: 50%;
  background: var(--color-accent);
  color: var(--color-on-accent);
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: var(--font-weight-semibold);
  margin-bottom: var(--space-3);
}

.step-content h4 {
  font-size: var(--font-size-base);
  margin-bottom: var(--space-1);
}

.step-content p {
  font-size: var(--font-size-xs);
  color: var(--color-text-secondary);
}

.step-arrow {
  font-size: var(--font-size-2xl);
  color: var(--color-text-secondary);
}
</style>
