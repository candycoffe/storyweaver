import { describe, expect, it } from 'vitest'

import { parseSseEvents } from './sse-parser'

describe('parseSseEvents', () => {
  it('解析一条完整事件并清空剩余', () => {
    const parsed = parseSseEvents('data: {"type":"delta","text":"a"}\n\n')
    expect(parsed.events).toEqual([{ type: 'delta', text: 'a' }])
    expect(parsed.rest).toBe('')
  })

  it('一次给多条事件，注释行与非 data 行被忽略', () => {
    const parsed = parseSseEvents(
      ': connected\n\ndata: {"type":"meta"}\n\ndata: {"type":"delta","text":"嗨"}\n\n',
    )
    expect(parsed.events.map((event) => event.type)).toEqual(['meta', 'delta'])
    expect(parsed.rest).toBe('')
  })

  it('跨 chunk 的半截 JSON 留到下一次，不丢也不报错', () => {
    const first = parseSseEvents('data: {"type":"del')
    expect(first.events).toHaveLength(0)
    expect(first.rest).toBe('data: {"type":"del')

    const second = parseSseEvents(first.rest + 'ta","text":"a"}\n\n')
    expect(second.events).toEqual([{ type: 'delta', text: 'a' }])
    expect(second.rest).toBe('')
  })

  it('兼容 CRLF', () => {
    const parsed = parseSseEvents('data: {"type":"done"}\r\n\r\n')
    expect(parsed.events).toEqual([{ type: 'done' }])
    expect(parsed.rest).toBe('')
  })

  it('坏的 data 丢弃，且不影响后面的正常事件', () => {
    const parsed = parseSseEvents(
      'data: {oops}\n\ndata: {"type":"done"}\n\n',
    )
    expect(parsed.events).toEqual([{ type: 'done' }])
  })

  it('空 data 与只有冒号的行忽略', () => {
    const parsed = parseSseEvents('data:   \n\ndata:\n\n')
    expect(parsed.events).toHaveLength(0)
    expect(parsed.rest).toBe('')
  })

  it('没有空行的尾巴一直留在 rest 里', () => {
    const parsed = parseSseEvents('data: {"type":"x"}')
    expect(parsed.events).toHaveLength(0)
    expect(parsed.rest).toBe('data: {"type":"x"}')
  })
})
