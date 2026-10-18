import type { ReactNode } from 'react'

import { inlineCode } from '@/features/report/mechanism/inlineCode'

/** 旧快照里存着的占位前缀，不是内容。 */
const PLACEHOLDER_PREFIX = /^\s*(?:见原文[:：]\s*\[[^\]]*\]|（含具体数字，请看下方原文）|\(含具体数字，请看下方原文\))\s*(?:(?:&gt;|>)\s*)?/

/** 去掉占位前缀（保留其后的原文句子）；整段只剩占位时返回空串。 */
export function stripPlaceholders(text: string): string {
  let current = text
  for (let i = 0; i < 3; i += 1) {
    const next = current.replace(PLACEHOLDER_PREFIX, '')
    if (next === current) break
    current = next
  }
  return current.trim()
}

/** 卡片/论断文本：先去占位，再把 `标识符` 渲染成行内代码。 */
export function cardText(text: string): ReactNode[] {
  return inlineCode(stripPlaceholders(text))
}
