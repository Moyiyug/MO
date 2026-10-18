import { describe, expect, it } from 'vitest'

import { readableLine } from './readableLine'

describe('readableLine', () => {
  it.each([
    ['输出语言: zh', '输出语言：中文'],
    ['允许克隆仓库: True', '允许克隆仓库：是'],
    ['允许联网调研: False', '允许联网调研：否'],
    ['待调研仓库数量: 2', '待调研仓库数量: 2'],
    ['https://github.com/a/b', 'https://github.com/a/b'],
  ])('%s', (input, output) => expect(readableLine(input)).toBe(output))
})
