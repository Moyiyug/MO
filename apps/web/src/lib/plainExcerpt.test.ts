import { describe, expect, it } from 'vitest'

import { shortPlain, toPlainText } from './plainExcerpt'

describe('toPlainText', () => {
  it('strips html, images, link urls and bare hashes', () => {
    const raw = '<details open><summary>结果</summary>\n![fig](https://cdn.ul.run/i/0123456789abcdef0123456789abcdef.avif)\n见 [文档](https://a.b/c) **粗体** id 0123456789abcdef0123456789abcdef</details>'
    const text = toPlainText(raw)
    expect(text).toBe('结果 见 文档 粗体 id')
    expect(text).not.toMatch(/<|cdn\.ul\.run|[0-9a-f]{32}/)
  })
  it('drops an orphan image url and truncates', () => {
    expect(toPlainText('x https://cdn.ul.run/i/abc.avif y')).toBe('x y')
    expect(shortPlain('a'.repeat(300), 10)).toBe('aaaaaaaaaa…')
  })
})
