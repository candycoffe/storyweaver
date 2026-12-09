/**
 * SSE 增量解析：把一段已经收到的文本里「完整的」data 事件切出来。
 *
 * 为什么单独成模块：流式解析最容易错在跨 chunk 的边界——浏览器一次 read
 * 可能只给半个 JSON，也可能一次给三条事件加一行注释。这里只做纯字符串
 * 处理，不碰 fetch/DOM，可以脱离浏览器直接单测。
 *
 * 与后端约定：每条事件是一行 data: {json} 加一个空行；没有 event 字段，
 * 事件类型在 JSON 的 type 里（见 backend/app/routers/tree.py 的 _sse_event）。
 */

export interface StreamEvent {
  type: string
  [key: string]: unknown
}

export interface ParsedSseChunk {
  /** 本次能解析出来的完整事件，按到达顺序。 */
  events: StreamEvent[]
  /** 还没凑够一个空行的剩余文本，要留到下一次拼接。 */
  rest: string
}

/** 解析一段 SSE 文本；返回事件与未完成的尾巴。 */
export function parseSseEvents(chunk: string): ParsedSseChunk {
  const events: StreamEvent[] = []
  // 统一换行：服务端发 LF，经过某些代理可能变成 CRLF。
  let rest = chunk.replace(/\r\n/g, '\n')
  let boundary = rest.indexOf('\n\n')

  while (boundary >= 0) {
    const frame = rest.slice(0, boundary)
    rest = rest.slice(boundary + 2)
    for (const line of frame.split('\n')) {
      if (!line.startsWith('data:')) continue
      const text = line.slice(5).trim()
      if (!text) continue
      try {
        events.push(JSON.parse(text) as StreamEvent)
      } catch {
        // 半截 JSON 或非 JSON 的 data：丢弃这一条，不能让整条流失败。
      }
    }
    boundary = rest.indexOf('\n\n')
  }

  return { events, rest }
}
