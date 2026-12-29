import { describe, expect, it } from 'vitest'

import { titleFromIdea } from './title-from-idea'

describe('从灵感提取暂定标题', () => {
  it('先取书名，未给书名时只取开头的短句', () => {
    expect(titleFromIdea('《五点叫我》女儿明早要离家学戏。')).toBe('五点叫我')
    expect(titleFromIdea('  明早要离家学戏。父亲反对。  ')).toBe('明早要离家学戏')
    expect(titleFromIdea('书店\n故事从下雨的晚上开始')).toBe('书店')
    expect(titleFromIdea('  ')).toBe('')
  })

  it('限制列表中的长度，不拆开字符或只留下标点', () => {
    expect(titleFromIdea('🌧'.repeat(30))).toBe('🌧'.repeat(16))
    expect(titleFromIdea('……')).toBe('未命名故事')
    expect(titleFromIdea('“只有一夜。”')).toBe('只有一夜')
  })
})
