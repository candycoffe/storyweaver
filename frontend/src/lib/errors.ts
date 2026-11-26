import { ApiError } from '@/api/http'

/** FastAPI/网关偶尔会直接返回英文状态短语；展示前统一换成中文。 */
const ENGLISH_HTTP_MESSAGES: Record<string, string> = {
  'Method Not Allowed': '请求方式不被支持',
  'Not Found': '接口不存在',
  'Internal Server Error': '服务内部错误',
  'Bad Request': '请求参数有误',
  'Unprocessable Entity': '请求参数校验失败',
  'Service Unavailable': '服务暂时不可用',
  'Gateway Timeout': '服务响应超时',
  Unauthorized: '未授权',
  Forbidden: '禁止访问',
  'Too Many Requests': '请求过于频繁',
}

function normalizeMessage(message: string): string {
  const trimmed = message.trim()
  return ENGLISH_HTTP_MESSAGES[trimmed] ?? trimmed
}

/** 把接口错误转成可直接展示的中文提示；其他异常使用兜底文案。 */
export function readableError(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    return normalizeMessage(error.message) || fallback
  }
  return fallback
}