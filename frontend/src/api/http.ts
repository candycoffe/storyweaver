const API_BASE = '/api/v1'

interface ApiErrorPayload {
  error?: {
    code?: string
    message?: string
    retryable?: boolean
  }
}

/** 后端统一错误响应（设计说明第 5 节）。 */
export class ApiError extends Error {
  readonly code: string
  readonly status: number
  readonly retryable: boolean

  constructor(message: string, code: string, status: number, retryable = false) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.retryable = retryable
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
    let code = 'HTTP_ERROR'
    let message = `请求失败（HTTP ${response.status}）`
    let retryable = false

    try {
      const payload = (await response.json()) as ApiErrorPayload
      code = payload.error?.code ?? code
      message = payload.error?.message ?? message
      retryable = payload.error?.retryable ?? retryable
    } catch {
      // 响应不是 JSON 时保留默认错误信息。
    }

    throw new ApiError(message, code, response.status, retryable)
  }

  if (response.status === 204) {
    return undefined as T
  }

  return (await response.json()) as T
}