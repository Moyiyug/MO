# P6-02 视觉：去掉背景网格，建立设计令牌

> 对应建议 6（前半）。前置：P6-01。规模：S（1 个提交）。
> **只改全局背景和令牌，不动组件结构、不动欢迎页。**

## 1. 目标
1. 应用内页面（除欢迎页外）去掉 `body` 的 3.5rem 网格线背景，改为纯纸色。
2. 去掉任务工作区的竖向坐标线背景（`.mo-task-workspace`）。
3. 新增一组"安静纸面"令牌：文字字号、间距、边框、阴影，供后续任务使用。
4. 欢迎页保留蓝图风格（它自己带背景，见 §2）。

## 2. 背景（已核对）
- `src/index.css`：`body { background: linear-gradient(var(--mo-grid) 1px, transparent 1px), linear-gradient(90deg, ...), var(--mo-paper); background-size: 3.5rem 3.5rem; }`（约 120–124 行）。
- `.mo-task-workspace { background: linear-gradient(90deg, transparent 0 13rem, var(--mo-line) ...), color-mix(...) }`（约 296–302 行）。
- 欢迎页：`features/welcome/WelcomeStaticBackdrop.tsx`、`WelcomeArtworkStage.tsx` 自带背景；`src/features/welcome/WelcomeArtworkStage.css.test.ts` 会检查它的 css，**别动那部分 css**。
- `tests/ornament-contract.test.mjs`、`tests/visual-ornament-contract.test.mjs` 检查 `.mo-ornament-*` 类与 `--mo-ornament-*` 变量，必须保留。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/index.css` | body 背景、`.mo-task-workspace` 背景、新令牌 |
| `apps/web/src/lib/tokens.test.ts` | 新建，契约测试 |

## 4. 步骤（提交 1）
1. `:root` 里（P6-01 加的字体变量之后）新增令牌：
```css
  --mo-text-xs: 0.75rem;     /* 12px：最小字号，只用于辅助说明 */
  --mo-text-sm: 0.875rem;    /* 14px：表格、卡片、按钮 */
  --mo-text-base: 0.9375rem; /* 15px：界面正文 */
  --mo-text-reading: 1rem;   /* 16px：报告正文 */
  --mo-text-lg: 1.125rem;
  --mo-text-xl: 1.375rem;
  --mo-space-1: 0.25rem; --mo-space-2: 0.5rem; --mo-space-3: 0.75rem;
  --mo-space-4: 1rem; --mo-space-6: 1.5rem; --mo-space-8: 2rem;
  --mo-card-border: 1px solid var(--mo-line);
  --mo-card-radius: 0.5rem;
  --mo-card-shadow: 0 1px 2px oklch(0.3 0.03 245 / 6%);
  --mo-amber-bg: oklch(0.975 0.04 85);
  --mo-amber-line: oklch(0.8 0.12 80);
```
2. `body { ... }`：删掉 `background: linear-gradient(...)…;` 和 `background-size: 3.5rem 3.5rem;` 两处，改成 `background: var(--mo-paper);`（`@apply bg-background` 已有，可以直接保留，只删多余的）。
3. 找到欢迎页是否依赖 body 网格：`rg -n "mo-grid" src/features src/components`。如果欢迎页组件用到了 `--mo-grid` 变量，变量**保留**（只是 body 不再用）。
4. 在 `.mo-task-workspace` 里把 `background: ... ;` 改为 `background: var(--mo-paper);`（保留 `position`、`isolation`、`min-height`）。
5. 新建 `src/lib/tokens.test.ts`（读 css 文本）：
```ts
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
const css = readFileSync(new URL('../index.css', import.meta.url), 'utf8')
const body = css.match(/body\s*\{[^}]*\}/s)?.[0] ?? ''
describe('visual tokens', () => {
  it('body has no grid background', () => {
    expect(body).not.toMatch(/linear-gradient/)
    expect(body).not.toMatch(/3\.5rem/)
  })
  it('defines text scale with 12px minimum', () => {
    expect(css).toMatch(/--mo-text-xs:\s*0\.75rem/)
    expect(css).toMatch(/--mo-text-reading:\s*1rem/)
  })
  it('keeps ornament tokens', () => { expect(css).toMatch(/--mo-ornament-blue:/) })
})
```

## 5. 不要碰
不删 `--mo-grid`、`--mo-grid-dot` 变量；不改 `.mo-ornament-*`、欢迎页 css、`.mo-blueprint-panel`；不改任何 `.tsx`。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/lib/tokens.test.ts src/features/welcome/WelcomeArtworkStage.css.test.ts src/components/common/visual/BlueprintPanel.test.tsx
node --test tests/ornament-contract.test.mjs tests/visual-ornament-contract.test.mjs
```
手动：
- [ ] 计划/进度/报告页背景是纯色，没有网格线，也没有左侧 13rem 处的竖线。
- [ ] `/welcome` 页面外观不变。
- [ ] 卡片和文字对比度没有变差（背景只是少了线）。

## 7. 验收
§6 全部通过；`git diff --stat` 只有 §3 两个文件。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-02：按 docs/maintenance/refactor-tasks/P6-02-visual-tokens-and-background.md 改 src/index.css 并新建 src/lib/tokens.test.ts。只跑 §6。提交 "P6-02: remove grid background and add calm-paper tokens"。
```
