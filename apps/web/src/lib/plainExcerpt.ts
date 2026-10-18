const ENTITIES: Record<string, string> = { '&amp;': '&', '&lt;': '<', '&gt;': '>', '&quot;': '"', '&#39;': "'", '&nbsp;': ' ' }

/** 证据摘录 → 可读纯文本：去 HTML 标签、图片、链接地址与裸哈希。 */
export function toPlainText(raw: string): string {
  let text = raw
  text = text.replace(/<!--[\s\S]*?-->/g, ' ')
  text = text.replace(/<(script|style)[\s\S]*?<\/\1>/gi, ' ')
  text = text.replace(/!\[[^\]]*\]\([^)]*\)/g, ' ') // markdown 图片整体丢弃
  text = text.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1') // 链接只留文字
  text = text.replace(/<\/?[a-zA-Z][^>]*>/g, ' ') // HTML 标签
  text = text.replace(/&(?:amp|lt|gt|quot|#39|nbsp);/g, (entity) => ENTITIES[entity])
  text = text.replace(/https?:\/\/\S+\.(?:avif|png|jpe?g|gif|webp|svg)\S*/gi, ' ') // 孤立图片地址
  text = text.replace(/\b[0-9a-f]{32}\b/gi, ' ')
  text = text.replace(/^\s{0,3}#{1,6}\s+/gm, '').replace(/^\s*[-*>]\s+/gm, '')
  text = text.replace(/(\*\*|__|~~)/g, '')
  return text.replace(/\s+/g, ' ').trim()
}

export function shortPlain(raw: string, max = 240): string {
  const text = toPlainText(raw)
  return text.length > max ? `${text.slice(0, max)}…` : text
}
