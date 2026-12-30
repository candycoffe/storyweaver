import { QueryClient } from '@tanstack/react-query'

/** 全局服务端状态缓存；本地工作台不需要频繁重取。 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      // 仅回收已无订阅的查询，不影响当前页面和编辑中的数据。
      gcTime: 60_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
    // 已完成且无订阅的写入无需继续保留整份正文和请求参数。
    mutations: { gcTime: 10_000 },
  },
})