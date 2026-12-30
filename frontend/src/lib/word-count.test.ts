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
  it('aligns with Python str.split() for uncommon Unicode whitespace and preserves actual code points', () => {
    const sample = '甲\u001c\u001d\u001e\u001f\u0085\u00a0乙\ufeff\u200b🌙e\u0301'
    // Python backend uses sum(map(len, text.split())); result is 7.
    expect(countCharacters(sample)).toBe(7)
    expect(countCharacters('e\u0301')).toBe(2)
  })
  it('excludes the complete Python isspace() code point set', () => {
    const whitespaces = [
      9, 10, 11, 12, 13, 28, 29, 30, 31, 32, 0x85, 0xa0, 0x1680,
      ...Array.from({ length: 11 }, (_, i) => 0x2000 + i),
      0x2028, 0x2029, 0x202f, 0x205f, 0x3000,
    ]
    expect(countCharacters('中' + String.fromCodePoint(...whitespaces) + '🌙')).toBe(2)
  })

})
