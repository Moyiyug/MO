import type { CodeLocation, UncoveredItem } from '@/types'

import { locationLabel } from './mechanismModel'
import { inlineCode } from './inlineCode'

/** 与 `mechanism_render.py` 的未覆盖原因一致。 */
const UNCOVERED_REASON = {
  cap_files: '超出文件上限',
  cap_functions: '超出函数上限',
  side_branch: '旁支，暂不展开',
  parse_failed: '解析失败',
  binding_unresolved: '未能从 Python 追到实现',
} as const

export function UncoveredList({ items }: { items: Array<{ what: string; reason: UncoveredItem['reason']; hint: CodeLocation | null }> }) {
  if (items.length === 0) return null
  return <details className="mo-mech-uncovered">
    <summary>未覆盖（{items.length} 项）</summary>
    <ul>
      {items.map((item) => <li key={`${item.reason}-${item.what}`}>
        {inlineCode(item.what)} {UNCOVERED_REASON[item.reason]}
        {item.hint && <span> {locationLabel(item.hint)}</span>}
      </li>)}
    </ul>
  </details>
}
