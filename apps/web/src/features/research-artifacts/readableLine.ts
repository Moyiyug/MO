const VALUE_WORDS: Record<string, string> = {
  true: '是',
  false: '否',
  zh: '中文',
  'zh-cn': '中文',
  en: '英文',
  none: '无',
  null: '无',
}

/** “允许克隆仓库: True” → “允许克隆仓库：是”；其余行原样返回。 */
export function readableLine(line: string): string {
  const match = line.match(/^([^:：]{1,24})[:：]\s*(.+)$/)
  if (!match) return line
  const word = VALUE_WORDS[match[2].trim().toLowerCase()]
  return word ? `${match[1].trim()}：${word}` : line
}
