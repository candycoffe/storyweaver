import { useEffect, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Loader2 } from 'lucide-react'
import { Navigate, useLocation } from 'react-router-dom'

import { meQueryKey, useMe } from '@/api/auth'
import { Button } from '@/components/ui/button'

/**
 * 登录守卫。
 *
 * - auth_mode=local（本地单用户）直接放行，V1 的使用方式不变；
 * - multi_user 且没有有效会话时回 /login，并记住原地址；
 * - 任意接口返回 401（会话过期、账号被停用）都会重新确认身份。
 */
export function RequireAuth({ children }: { children: ReactNode }) {
  const me = useMe()
  const location = useLocation()
  const queryClient = useQueryClient()

  useEffect(() => {
    const handler = () => {
      void queryClient.invalidateQueries({ queryKey: meQueryKey })
    }
    window.addEventListener('auth:unauthorized', handler)
    return () => window.removeEventListener('auth:unauthorized', handler)
  }, [queryClient])

  if (me.isPending) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="mr-2 size-4 animate-spin" />
        正在确认身份…
      </div>
    )
  }

  if (me.isError) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 text-sm">
        <p className="text-muted-foreground">无法连接后端，请确认服务已启动。</p>
        <Button variant="outline" size="sm" onClick={() => me.refetch()}>
          重试
        </Button>
      </div>
    )
  }

  if (me.data?.auth_mode === 'multi_user' && !me.data.user) {
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: `${location.pathname}${location.search}` }}
      />
    )
  }

  return <>{children}</>
}
