import { describe, expect, it } from 'vitest'
import { checkImpact } from './chapter-impact'

const before = '雨一直下。林舟在海上遇难了。'
const path = [
  { id: 'past', content: '她参加过一场葬礼。' },
  { id: 'source', content: '雨一直下。林舟在海上失踪了。' },
  { id: 'other', content: '雨一直下。' },
  { id: 'later', content: '天黑了。🕯️她没去葬礼。那封信上写着遗产的事。' },
  { id: 'last', content: '他听到了死讯。' },
]

describe('后文核对', () => {
  it('只从当前节点之后给出原句，每章一条，并保留 DOM 选区', () => {
    const hits = checkImpact(path, 'source', before)
    expect(hits.map((h) => h.id)).toEqual(['later', 'last'])
    const [hit] = hits
    expect(hit.evidence).toBe('🕯️她没去葬礼。')
    expect(path[3].content.slice(hit.start, hit.end)).toBe(hit.evidence)
    expect(hit.after).toBe('林舟在海上失踪了。')
    expect(hit.before).toBe('林舟在海上遇难了。')
  })

  it('改名后能找出仍然沿用旧称呼的章节', () => {
    const renamed = [{ id: 'a', content: '雨舟进门了。' }, { id: 'b', content: '她喊了一声林海。' }]
    expect(checkImpact(renamed, 'a', '林海进门了。')[0].term).toBe('林海')
  })

  it('不将用户输入的符号当正则，支持没有修订历史的作品', () => {
    expect(checkImpact(path, 'source', '', '.*')).toEqual([])
    expect(checkImpact(path, 'source', '', '那封信')[0].id).toBe('later')
  })

  it('空路径、无改动和切到别的分支不报影响', () => {
    expect(checkImpact([], 'source', before)).toEqual([])
    expect(checkImpact(path, 'source', path[1].content)).toEqual([])
    expect(checkImpact(path, 'another', before)).toEqual([])
  })
})
