# P6-01 中文排版：字体栈、行高、数字

> 整体方案：[../2026-10-17-frontend-redesign.md](../2026-10-17-frontend-redesign.md)。分支 `feature/p6-frontend`。目录 `apps/web/`。
> 对应建议 7。前置：无。规模：S（1 个提交，约半天）。
> **只改样式变量和全局基础样式，不改组件结构。** 测试规则见 [P6-MASTER-PROMPT.md](P6-MASTER-PROMPT.md) §1：只跑 §6 的命令。

## 1. 目标
1. 全站正文使用中文友好的字体栈（现在 `body` 没有指定 `font-family`，只有 mono 指定了）。
2. `<html lang>` 改成 `zh-CN`，让浏览器选中文字形。
3. 报告正文行高 1.8、界面行高 1.5；数字用等宽数字；中文不加负字距。
4. 不引入任何网络字体（国内加载不稳）。

## 2. 背景（已核对的事实）
- `src/index.css` 里 `@layer base { body { @apply bg-background text-foreground antialiased; ... } }` 没有 `font-family` 和 `line-height`。
- `index.html` 第 2 行是 `<html lang="en">`。
- `.mo-report-article-markdown { font-size: 1rem; line-height: 1.85; ... }` 已经有行高（约 2192 行），本任务只统一变量。
- 欢迎页和 agent 页有 `letter-spacing: -.065em` 之类的负字距，还有 `font-family: ui-serif, Georgia, serif; font-style: italic`（约 1142 行 `.mo-agent-title-lockup h1 strong`）。这两处属于欢迎/入口页，**本任务不动**，只在 §5 里说明。
- Tailwind 4：`@theme inline { ... }` 里可以加 `--font-sans`，让 `font-sans` 类生效。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/index.html` | `lang="en"` → `lang="zh-CN"` |
| `apps/web/src/index.css` | 加字体变量、body 字体与行高、`.mo-num` 工具类 |
| `apps/web/src/lib/typography.test.ts` | 新建，读 css 文本做契约测试 |

## 4. 步骤（提交 1）
1. `index.html`：`<html lang="en">` 改为 `<html lang="zh-CN">`。
2. `src/index.css`，在 `:root {` 块里（`--mo-radius-panel` 那一行之后）加：
```css
  --mo-font-sans: system-ui, -apple-system, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Noto Sans SC", "Microsoft YaHei", sans-serif;
  --mo-font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
  --mo-leading-ui: 1.5;
  --mo-leading-reading: 1.8;
```
3. 在 `@theme inline { ... }` 末尾加两行：`--font-sans: var(--mo-font-sans);` 和 `--font-mono: var(--mo-font-mono);`。
4. 在 `@layer base` 的 `body { ... }` 里**追加**（保留已有属性）：
```css
    font-family: var(--mo-font-sans);
    line-height: var(--mo-leading-ui);
    letter-spacing: 0;
    font-variant-numeric: normal;
    text-rendering: optimizeLegibility;
```
5. 在 `@layer components` 里（任意位置，建议紧跟 `.mo-eyebrow` 那一行之后）加：
```css
  .mo-num { font-variant-numeric: tabular-nums; font-feature-settings: "tnum" 1; }
  .mo-reading { line-height: var(--mo-leading-reading); }
```
6. 把 `.mo-report-article-markdown { ... line-height: 1.85; ...}` 里的 `line-height: 1.85` 改为 `line-height: var(--mo-leading-reading)`。
7. 把 `.mo-score { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; ...}`（约 807 行）加上 `font-variant-numeric: tabular-nums;`，字体保持不变。
8. `rg -n "letter-spacing: *-" src/index.css` 逐条看：属于应用内页面（`mo-report-*`、`mo-task-*`、`mo-mech-*`、`mo-dim-*`）的负字距改为 `letter-spacing: 0`；属于欢迎页/agent 入口页（`mo-welcome-*`、`mo-agent-*`）的**不改**。
9. 新建 `src/lib/typography.test.ts`：
```ts
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
const css = readFileSync(new URL('../index.css', import.meta.url), 'utf8')
const html = readFileSync(new URL('../../index.html', import.meta.url), 'utf8')
describe('typography contract', () => {
  it('declares a CJK-friendly sans stack', () => {
    expect(css).toMatch(/--mo-font-sans:[^;]*"PingFang SC"[^;]*"Microsoft YaHei"/)
  })
  it('applies it to body', () => {
    expect(css).toMatch(/body\s*\{[^}]*font-family:\s*var\(--mo-font-sans\)/s)
  })
  it('uses zh-CN lang', () => { expect(html).toContain('<html lang="zh-CN">') })
  it('has no web font imports', () => {
    expect(css).not.toMatch(/@import\s+url\(|fonts\.googleapis/)
  })
})
```

## 5. 不要碰
- 不改 `.mo-agent-title-lockup`、欢迎页（`features/welcome/**`）的字体和字距。
- 不改字号（字号在 P6-03）。不新增 npm 依赖，不加 `@font-face`。
- 不改任何 `.tsx`。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/lib/typography.test.ts
node --test tests/ornament-contract.test.mjs tests/visual-ornament-contract.test.mjs
npx vitest run src/features/report/components/ReportArticle.test.tsx
```
手动（`npm run dev`，打开任意任务的报告页和计划页）：
- [ ] 中文不再是宋体/衬线；开发者工具里 `body` 的 computed font-family 以 `system-ui` 开头。
- [ ] 报告正文行距明显松于界面按钮和表格。
- [ ] 数字列（综合分、权重）上下对齐。
- [ ] 欢迎页（`/welcome`）外观没有变化。

## 7. 验收
- [ ] §6 命令全部通过。
- [ ] `git diff --stat` 只涉及 §3 的 3 个文件（外加 8 里允许的 css 负字距）。

## 8. 回滚
`git revert` 该提交。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-01：按 docs/maintenance/refactor-tasks/P6-01-typography-font-stack.md 改 index.html、src/index.css，并新建 src/lib/typography.test.ts。只跑 §6 的命令。提交 "P6-01: CJK font stack, line heights and tabular numbers"。
```
