import { useState } from 'react'
import { BookOpen, Loader2 } from 'lucide-react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'

import { useGuestLogin, useLogin, useMe, useRegister } from '@/api/auth'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { readableError } from '@/lib/errors'
import { cn } from '@/lib/utils'

type Mode = 'login' | 'register'

/**
 * 登录 / 注册 / 游客入口。
 *
 * 三个入口共用一张卡：登录是最常用路径，注册与游客按站点开关显示。
 * 已登录用户访问这里会直接回首页（local 模式也走这条）。
 */
export function LoginPage() {
  const me = useMe()
  const navigate = useNavigate()
  const location = useLocation()
  const from = (location.state as { from?: string } | null)?.from || '/'

  const login = useLogin()
  const register = useRegister()
  const guest = useGuestLogin()

  const [mode, setMode] = useState<Mode>('login')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')

  if (me.isPending) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="mr-2 size-4 animate-spin" />
        正在确认身份…
      </div>
    )
  }

  if (me.data?.user) {
    return <Navigate to={from} replace />
  }

  if (me.data?.auth_mode === 'local') {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3">
        <p className="text-sm text-muted-foreground">
          当前是本地模式，不需要登录。
        </p>
        <Button onClick={() => navigate('/')}>回到作品库</Button>
      </div>
    )
  }

  const site = me.data?.site
  const pending = login.isPending || register.isPending || guest.isPending
  const error = login.error ?? register.error ?? guest.error

  function submit(event: React.FormEvent) {
    event.preventDefault()
    if (mode === 'register') {
      register.mutate(
        {
          username: username.trim(),
          password,
          display_name: displayName.trim() || undefined,
        },
        { onSuccess: () => navigate(from, { replace: true }) },
      )
      return
    }
    login.mutate(
      { username: username.trim(), password },
      { onSuccess: () => navigate(from, { replace: true }) },
    )
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4 py-10">
      <div className="w-full max-w-[420px] space-y-4">
        <div className="flex items-center gap-2.5">
          <span
            aria-hidden="true"
            className="flex size-9 items-center justify-center rounded-lg bg-primary text-primary-foreground"
          >
            <BookOpen className="size-4" />
          </span>
          <div>
            <h1 className="text-lg leading-tight font-semibold tracking-tight">
              {site?.site_title || '故事编织机'}
            </h1>
            <p className="text-xs text-muted-foreground">
              人机共创故事 → 视觉设定 → 分镜 → 交接文档
            </p>
          </div>
        </div>

        {site?.announcement ? (
          <p className="rounded-lg border bg-card/60 px-3 py-2 text-xs leading-relaxed text-muted-foreground">
            {site.announcement}
          </p>
        ) : null}

        <Card>
          <CardHeader>
            <div className="flex items-center gap-1">
              <Button
                type="button"
                size="sm"
                variant={mode === 'login' ? 'secondary' : 'ghost'}
                className="h-7 px-2.5 text-xs"
                onClick={() => setMode('login')}
              >
                登录
              </Button>
              {site?.registration_enabled ? (
                <Button
                  type="button"
                  size="sm"
                  variant={mode === 'register' ? 'secondary' : 'ghost'}
                  className="h-7 px-2.5 text-xs"
                  onClick={() => setMode('register')}
                >
                  注册
                </Button>
              ) : null}
              <span className="ml-auto text-[11px] text-muted-foreground">
                {mode === 'login' ? '已有账号' : '新账号'}
              </span>
            </div>
            <CardTitle className="pt-1">
              {mode === 'login' ? '登录后继续写作' : '创建一个账号'}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <form className="space-y-3.5" onSubmit={submit}>
              <div className="grid gap-1.5">
                <Label htmlFor="auth-username">用户名</Label>
                <Input
                  id="auth-username"
                  autoComplete="username"
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  placeholder="2-20 位，中英文/数字/下划线"
                  required
                />
              </div>
              {mode === 'register' ? (
                <div className="grid gap-1.5">
                  <Label htmlFor="auth-display">显示名（可选）</Label>
                  <Input
                    id="auth-display"
                    value={displayName}
                    onChange={(event) => setDisplayName(event.target.value)}
                    placeholder="作品库右上角显示的名字"
                  />
                </div>
              ) : null}
              <div className="grid gap-1.5">
                <Label htmlFor="auth-password">密码</Label>
                <Input
                  id="auth-password"
                  type="password"
                  autoComplete={
                    mode === 'login' ? 'current-password' : 'new-password'
                  }
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder={mode === 'register' ? '至少 6 位' : ''}
                  required
                />
              </div>

              {error ? (
                <p className="text-xs text-destructive">
                  {readableError(error, '操作失败，请重试')}
                </p>
              ) : null}

              <Button type="submit" className="w-full" disabled={pending}>
                {pending ? (
                  <Loader2 aria-hidden="true" className="animate-spin" />
                ) : null}
                {mode === 'login' ? '登录' : '注册并进入'}
              </Button>
            </form>

            {site?.guest_enabled ? (
              <>
                <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
                  <span className="h-px flex-1 bg-border" />
                  或者
                  <span className="h-px flex-1 bg-border" />
                </div>
                <Button
                  type="button"
                  variant="outline"
                  className={cn('w-full')}
                  disabled={pending}
                  onClick={() =>
                    guest.mutate(
                      {},
                      {
                        onSuccess: () => navigate(from, { replace: true }),
                      },
                    )
                  }
                >
                  以游客身份试用
                </Button>
                <p className="text-center text-[11px] text-muted-foreground">
                  游客有自己的独立作品库，无需注册。
                </p>
              </>
            ) : null}
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
