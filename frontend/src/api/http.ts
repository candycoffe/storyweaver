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