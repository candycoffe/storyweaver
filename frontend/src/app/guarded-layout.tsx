import { Outlet } from 'react-router-dom'

import { RequireAuth } from '@/lib/require-auth'

/** 登录守卫的布局层：整站除 /login 外都在它下面。 */
export function GuardedLayout() {
  return (
    <RequireAuth>
      <Outlet />
    </RequireAuth>
  )
}
