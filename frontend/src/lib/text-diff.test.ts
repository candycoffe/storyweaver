import { describe, expect, it } from 'vitest'

import {
  MAX_DIFF_LINES,
  diffLines,
  hasDiff,
  splitLines,
} from './text-diff'

describe('splitLines', () => {
  it('空文本没有行', () => {
    expect(splitLines('')).toEqual([])
    expect(splitLines(null)).toEqual([])
  })

  it('末尾换行不额外造一行', () => {
    expect(splitLines('a\n')).toEqual(['a'])
    expect(splitLines('a\n\n')).toEqual(['a', ''])
  })

  it('空行保留位置', () => {
    expect(splitLines('a\n\nb')).toEqual(['a', '', 'b'])
  })

  it('CRLF 归一化成 LF', () => {
    expect(splitLines('a\r\nb\r\n')).toEqual(['a', 'b'])
  })
})

describe('diffLines', () => {
  it('完全相同时全是 equal', () => {
    const result = diffLines('a\nb', 'a\nb')
    expect(result.lines.map((line) => line.op)).toEqual(['equal', 'equal'])
    expect(result.added).toBe(0)
    expect(result.removed).toBe(0)
    expect(result.degraded).toBe(false)
    expect(hasDiff(result)).toBe(false)
  })

  it('改一行输出「先删后增」，且行号各归一侧', () => {
    const result = diffLines('a\nb\nc', 'a\nB\nc')
    expect(result.lines.map((line) => line.op)).toEqual([
      'equal',
      'delete',
      'insert',
      'equal',
    ])
    expect(result.lines.map((line) => line.text)).toEqual(['a', 'b', 'B', 'c'])
    expect(result.lines[1]).toMatchObject({ left: 2, right: null })
    expect(result.lines[2]).toMatchObject({ left: null, right: 2 })
    expect(result.added).toBe(1)
    expect(result.removed).toBe(1)
  })

  it('末尾新增一行', () => {
    const result = diffLines('a', 'a\nb')
    expect(result.lines.map((line) => line.op)).toEqual(['equal', 'insert'])
    expect(result.lines[1]).toMatchObject({ text: 'b', right: 2 })
    expect(result.added).toBe(1)
    expect(result.removed).toBe(0)
  })

  it('开头删除一行', () => {
    const result = diffLines('a\nb', 'b')
    expect(result.lines.map((line) => line.op)).toEqual(['delete', 'equal'])
    expect(result.lines[0]).toMatchObject({ text: 'a', left: 1 })
    expect(result.removed).toBe(1)
  })

  it('空文本到有内容：全是 insert，左侧行号为 null', () => {
    const result = diffLines('', 'a\nb')
    expect(result.lines).toEqual([
      { op: 'insert', text: 'a', left: null, right: 1 },
      { op: 'insert', text: 'b', left: null, right: 2 },
    ])
  })

  it('有内容到空文本：全是 delete', () => {
    const result = diffLines('a\nb', '')
    expect(result.lines.map((line) => line.op)).toEqual(['delete', 'delete'])
    expect(result.removed).toBe(2)
    expect(hasDiff(result)).toBe(true)
  })

  it('CRLF 与 LF 视为同一份文本', () => {
    expect(hasDiff(diffLines('a\r\nb\r\n', 'a\nb'))).toBe(false)
  })

  it('超过上限退化为整体替换并标记 degraded', () => {
    const before = Array.from({ length: MAX_DIFF_LINES + 1 }, (_, i) => '旧' + i).join('\n')
    const after = Array.from({ length: 2 }, (_, i) => '新' + i).join('\n')
    const result = diffLines(before, after)
    expect(result.degraded).toBe(true)
    expect(result.lines).toHaveLength(MAX_DIFF_LINES + 3)
    expect(result.removed).toBe(MAX_DIFF_LINES + 1)
    expect(result.added).toBe(2)
    expect(result.lines.every((line) => line.op !== 'equal')).toBe(true)
  })
})
