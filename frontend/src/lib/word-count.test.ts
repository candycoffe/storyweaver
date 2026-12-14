import { describe, expect, it } from 'vitest'

import { countCharacters } from './word-count'

describe('countCharacters', () => {
  it('空值返回 0', () => {
    expect(countCharacters(null)).toBe(0)
    expect(countCharacters(undefined)).toBe(0)
    expect(countCharacters('')).toBe(0)
  })

  it('不数空白字符', () => {
    expect(countCharacters('  a b\n\t')).toBe(2)
  })

  it('中文标点也算字符（当前口径）', () => {
    expect(countCharacters('你好，世界。')).toBe(6)
  })

  it('段落缩进、空行和表情符号与作品库计数一致', () => {
    expect(countCharacters('　开端\n\n🌙 夜')).toBe(4)
  })

  it('中英混排按字符累加', () => {
    expect(countCharacters('Hi 你好')).toBe(4)
  })
})
