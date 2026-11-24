import { QueryClient } from '@tanstack/react-query'

/** 全局服务端状态缓存；本地工作台不需要频繁重取。 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})