import { API_PREFIX } from '@/lib/base-path'

const API_BASE = API_PREFIX

interface ApiErrorPayload {
  error?: {
    code?: string
    message?: string
    retryable?: boolean
    [key: string]: unknown
  }
}

/** 后端统一错误响应（设计说明第 5 节）。 */
export class ApiError extends Error {
  readonly code: string
  readonly status: number
  readonly retryable: boolean
  /** 结构化补充字段，如台账同步失败的 attempts / last_error_code。 */
  readonly details: Record<string, unknown>

  constructor(
    message: string,
    code: string,
    status: number,
    retryable = false,
    details: Record<string, unknown> = {},
  ) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.retryable = retryable
    this.details = details
  }
}

/** 通知后端停止某个 AI 请求；失败静默（用户已取消，不阻塞 UI）。 */
export function cancelAiRequest(requestId: string | null | undefined): void {
  if (!requestId) return
  void fetch(`${API_BASE}/ai-cancel/${requestId}`, {
    method: 'POST',
    keepalive: true,
  }).catch(() => undefined)
}

export interface StreamEvent {
  type: string
  [key: string]: unknown
}

/**
 * 读取 SSE 响应。
 *
 * 不用 EventSource：生成请求是 POST、要带 Cookie/请求体，EventSource 只支持 GET。
 * 这里用 fetch + ReadableStream 自己按空行切事件，行为与后端 `data: ...\n\n` 对齐。
 */
export async function apiStream(
  path: string,
  init: RequestInit,
  onEvent: (event: StreamEvent) => void,
): Promise<void> {
  const headers = new Headers(init.headers)
  if (
    init.body !== undefined &&
    !headers.has('Content-Type') &&
    !(init.body instanceof FormData)
  ) {
    headers.set('Content-Type', 'application/json')
  }

  const response = await fetch(`${API_BASE}${path}`, { ...init, headers })

  if (!response.ok) {
    if (response.status === 401 && !path.startsWith('/auth/')) {
      window.dispatchEvent(new Event('auth:unauthorized'))
    }
    let code = 'HTTP_ERROR'
    let message = `请求失败（HTTP ${response.status}）`
    let retryable = false
    let details: Record<string, unknown> = {}
    try {
      const payload = (await response.json()) as ApiErrorPayload
      const error = payload.error ?? {}
      code = typeof error.code === 'string' ? error.code : code
      message = typeof error.message === 'string' ? error.message : message
      retryable = typeof error.retryable === 'boolean' ? error.retryable : retryable
      details = { ...error }
    } catch {
      // 非 JSON 错误响应保留默认文案。
    }
    throw new ApiError(message, code, response.status, retryable, details)
  }

  if (!response.body) {
    throw new ApiError('浏览器不支持流式响应', 'STREAM_UNSUPPORTED', 0)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      buffer = buffer.replace(/\r\n/g, '\n')

      let boundary = buffer.indexOf('\n\n')
      while (boundary >= 0) {
        const raw = buffer.slice(0, boundary)
        buffer = buffer.slice(boundary + 2)
        for (const line of raw.split('\n')) {
          if (!line.startsWith('data:')) continue
          const text = line.slice(5).trim()
          if (!text) continue
          let event: StreamEvent
          try {
            event = JSON.parse(text) as StreamEvent
          } catch {
            continue
          }
          onEvent(event)
        }
        boundary = buffer.indexOf('\n\n')
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined)
  }
}

/** 调用 `/api/v1` 下的接口；错误转成 `ApiError`。 */
export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (
    init?.body !== undefined &&
    !headers.has('Content-Type') &&
    !(init.body instanceof FormData)
  ) {
    headers.set('Content-Type', 'application/json')
  }

  const response = await fetch(`${API_BASE}${path}`, { ...init, headers })

  if (!response.ok) {
    // 会话过期/被停用：通知路由守卫重新确认身份并回登录页。
    // 登录接口自身的 401 是「密码错误」，不能触发这个信号。
    if (response.status === 401 && !path.startsWith('/auth/')) {
      window.dispatchEvent(new Event('auth:unauthorized'))
    }
    let code = 'HTTP_ERROR'
    let message = `请求失败（HTTP ${response.status}）`
    let retryable = false
    let details: Record<string, unknown> = {}

    try {
      const payload = (await response.json()) as ApiErrorPayload
      const error = payload.error ?? {}
      code = typeof error.code === 'string' ? error.code : code
      message = typeof error.message === 'string' ? error.message : message
      retryable = typeof error.retryable === 'boolean' ? error.retryable : retryable
      details = { ...error }
    } catch {
      // 响应不是 JSON 时保留默认错误信息。
    }

    throw new ApiError(message, code, response.status, retryable, details)
  }

  if (response.status === 204) {
    return undefined as T
  }

  return (await response.json()) as T
}