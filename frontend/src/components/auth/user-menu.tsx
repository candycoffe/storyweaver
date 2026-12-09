import { ShieldCheck } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'

import { useLogout, useMe } from '@/api/auth'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'

/** 作品库右上角的身份区：显示名、管理入口（仅管理员）、退出。 */
export function UserMenu() {
  const me = useMe()
  const logout = useLogout()
  const navigate = useNavigate()

  if (!me.data?.user) return null
  const user = me.data.user
  if (me.data.auth_mode === 'local') {
    return (
      <Badge variant="outline" className="font-normal">
        本地模式
      </Badge>
    )
  }

  return (
    <div className="flex items-center gap-1.5">
      {user.role === 'admin' ? (
        <Button asChild variant="ghost" size="sm" className="px-2">
          <Link to="/admin">
            <ShieldCheck aria-hidden="true" />
            <span className="hidden sm:inline">站点管理</span>
          </Link>
        </Button>
      ) : null}
      <Badge variant="outline" className="max-w-[10rem] truncate font-normal">
        {user.role === 'guest' ? '游客' : user.display_name || user.username}
      </Badge>
      <Button
        variant="ghost"
        size="sm"
        className="px-2 text-xs"
        onClick={() =>
          logout.mutate(undefined, {
            onSuccess: () => navigate('/login', { replace: true }),
          })
        }
      >
        退出
      </Button>
    </div>
  )
}
