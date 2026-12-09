import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const read = (path: string) => readFileSync(resolve(__dirname, '../src', path), 'utf-8')

function parseVariables(css: string): Record<string, string> {
  const out: Record<string, string> = {}
  for (const match of css.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/gi)) out[match[1]] = match[2].trim()
  return out
}

function resolveValue(name: string, vars: Record<string, string>, seen = new Set<string>()): string {
  const raw = vars[name]
  if (!raw) throw new Error(`缺少 token: ${name}`)
  if (seen.has(name)) throw new Error(`token 循环引用: ${name}`)
  seen.add(name)
  const ref = raw.match(/^var\((--[a-z0-9-]+)\)$/i)
  return ref ? resolveValue(ref[1], vars, seen) : raw
}

function luminance(hex: string): number {
  const clean = hex.replace('#', '')
  const full = clean.length === 3 ? clean.split('').map((c) => c + c).join('') : clean
  const channels = [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
}

function contrast(a: string, b: string): number {
  const la = luminance(a)
  const lb = luminance(b)
  const [hi, lo] = la > lb ? [la, lb] : [lb, la]
  return (hi + 0.05) / (lo + 0.05)
}

describe('UI 设计 token', () => {
  const tokens = parseVariables(read('styles/tokens.css'))

  it('提供完整的颜色、排版、间距、圆角、阴影、层级与动效 token', () => {
    const required = [
      '--color-surface-page', '--color-surface-card', '--color-surface-sunken',
      '--color-text-primary', '--color-text-secondary', '--color-text-muted',
      '--color-border-subtle', '--color-border-strong', '--color-border-focus',
      '--color-accent', '--color-accent-hover', '--color-accent-tint', '--color-accent-ink',
      '--color-success-bg', '--color-warning-bg', '--color-danger-bg', '--color-info-bg',
      '--font-sans', '--font-mono', '--font-size-base', '--line-height-base',
      '--space-1', '--space-2', '--space-3', '--space-4', '--space-6', '--space-8',
      '--radius-sm', '--radius-md', '--radius-lg', '--radius-pill',
      '--shadow-sm', '--shadow-md', '--shadow-lg',
      '--z-dropdown', '--z-modal', '--z-tooltip',
      '--duration-fast', '--duration-base', '--ease-standard', '--focus-ring',
    ]
    for (const name of required) expect(tokens[name], name).toBeTruthy()
  })

  it('旧变量继续指向新的语义 token', () => {
    expect(tokens['--primary-color']).toBe('var(--color-accent)')
    expect(tokens['--primary-hover']).toBe('var(--color-accent-hover)')
    expect(tokens['--success-color']).toBe('var(--color-success)')
    expect(tokens['--warning-color']).toBe('var(--color-warning)')
    expect(tokens['--error-color']).toBe('var(--color-danger)')
    expect(tokens['--text-primary']).toBe('var(--color-text-primary)')
    expect(tokens['--text-secondary']).toBe('var(--color-text-secondary)')
    expect(tokens['--bg-primary']).toBe('var(--color-surface-card)')
    expect(tokens['--bg-secondary']).toBe('var(--color-surface-sunken)')
    expect(tokens['--border-color']).toBe('var(--color-border-subtle)')
  })

  it('正文、状态与主操作满足 WCAG AA 对比度', () => {
    const value = (name: string) => resolveValue(name, tokens)
    const pairs: [string, string][] = [
      ['--color-text-primary', '--color-surface-card'],
      ['--color-text-secondary', '--color-surface-card'],
      ['--color-text-muted', '--color-surface-card'],
      ['--color-text-secondary', '--color-surface-page'],
      ['--color-on-accent', '--color-accent'],
      ['--color-success-ink', '--color-success-bg'],
      ['--color-warning-ink', '--color-warning-bg'],
      ['--color-danger-ink', '--color-danger-bg'],
      ['--color-info-ink', '--color-info-bg'],
    ]
    for (const [fg, bg] of pairs) {
      expect(contrast(value(fg), value(bg)), `${fg} on ${bg}`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('全局入口按 tokens、base、components 顺序加载', () => {
    const entry = read('style.css')
    const order = ['./styles/tokens.css', './styles/base.css', './styles/components.css']
    expect(order.map((path) => entry.indexOf(path))).toEqual([...order.map((path) => entry.indexOf(path))].sort((a, b) => a - b))
    expect(entry.match(/@import/g)).toHaveLength(3)
  })

  it('载体库窄屏筛选与来源页签只在容器内滚动', () => {
    const source = read('views/VectorsView.vue')
    expect(source).toMatch(/\.filters\s*\{[\s\S]*flex-wrap:\s*wrap/)
    expect(source).toMatch(/\.source-tabs\s*\{[\s\S]*overflow-x:\s*auto/)
    expect(source).toMatch(/\.source-tab\s*\{[\s\S]*flex:\s*0 0 auto/)
  })

  it('基础层与组件层不再使用 transition: all', () => {
    expect(read('styles/base.css')).not.toMatch(/transition\s*:\s*all/)
    expect(read('styles/components.css')).not.toMatch(/transition\s*:\s*all/)
  })
})
