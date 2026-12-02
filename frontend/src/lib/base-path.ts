/**
 * 部署前缀（子路径）支持。
 *
 * 本地开发 / 单端口部署时为空字符串，行为与原来完全一致；
 * 挂到 `/loom/` 这类子路径时，构建期通过 `VITE_BASE=/loom/` 注入。
 *
 * - `BASE_PATH`：带尾斜杠的前缀，如 `/loom/`
 * - `API_PREFIX`：接口前缀，如 `/loom/api/v1`
 * - `routerBasename`：交给 React Router 的 basename，如 `/loom`
 */
const rawBase = import.meta.env.BASE_URL || '/'

/** 带尾斜杠的前缀，如 `/loom/`；根部署时为 `/`。 */
export const BASE_PATH = rawBase.endsWith('/') ? rawBase : `${rawBase}/`

/** 接口前缀：`/loom/api/v1` 或 `/api/v1`。 */
export const API_PREFIX = `${BASE_PATH.replace(/\/$/, '')}/api/v1`

/** React Router 的 basename：`/loom` 或空字符串。 */
export const ROUTER_BASENAME = BASE_PATH.replace(/\/$/, '')

/**
 * 把后端返回的绝对路径（如 `/uploads/xxx`）转成带前缀的可用地址。
 * 已经是绝对 URL 或已带前缀时原样返回。
 */
export function withBase(path: string): string {
  if (!path) return path
  if (/^(https?:)?\/\//.test(path) || path.startsWith('data:')) return path
  if (path.startsWith(BASE_PATH)) return path
  return `${BASE_PATH.replace(/\/$/, '')}${path.startsWith('/') ? path : `/${path}`}`
}