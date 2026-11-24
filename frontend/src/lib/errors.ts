import { ApiError } from '@/api/http'

/** 把接口错误转成可直接展示的中文提示；其他异常使用兜底文案。 */
export function readableError(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback
}