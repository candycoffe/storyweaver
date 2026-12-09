import { Fragment, useState } from 'react'
import {
  ArrowLeft,
  ChevronDown,
  ChevronRight,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Users,
} from 'lucide-react'
import { Link } from 'react-router-dom'

import {
  useAdminDeleteProject,
  useAdminMetrics,
  useAdminOverview,
  useAdminProjects,
  useAdminSite,
  useAdminUsers,
  useDeleteUser,
  useUpdateSite,
  useUpdateUser,
  type AdminUser,
} from '@/api/admin'
import { useLogout, useMe } from '@/api/auth'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PageHeader } from '@/components/ui/page-header'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { statusMeta } from '@/lib/project-status'

const dateFormatter = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
})

const dateTimeFormatter = new Intl.DateTimeFormat('zh-CN', {
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
})

const countFormatter = new Intl.NumberFormat('zh-CN')

function formatDateTime(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : dateTimeFormatter.format(date)
}

function formatDuration(seconds: number): string {
  if (seconds < 60) return seconds + ' 秒'
  if (seconds < 3600) return Math.floor(seconds / 60) + ' 分'
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  if (hours < 24) return minutes ? hours + ' 时 ' + minutes + ' 分' : hours + ' 时'
  return Math.floor(hours / 24) + ' 天 ' + (hours % 24) + ' 时'
}

function formatMs(value: number | null): string {
  return value === null ? '—' : value + ' ms'
}

function formatDate(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : dateFormatter.format(date)
}

const ROLE_LABEL: Record<string, string> = {
  admin: '管理员',
  member: '注册用户',
  guest: '游客',
}

type Tab = 'users' | 'projects' | 'metrics' | 'site'

/** 管理页：所有账号、所有项目、站点开关。仅管理员可见。 */
export function AdminPage() {
  const me = useMe()
  const logout = useLogout()
  const [tab, setTab] = useState<Tab>('users')

  if (me.data?.user?.role !== 'admin') {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3">
        <p className="text-sm text-muted-foreground">需要管理员权限。</p>
        <Button asChild variant="outline">
          <Link to="/">回到作品库</Link>
        </Button>
      </div>
    )
  }

  return (
    <div className="min-h-full bg-background">
      <header className="border-b bg-card/70">
        <div className="mx-auto flex w-full max-w-[1240px] flex-wrap items-center gap-3 px-4 py-4 sm:px-6">
          <Button asChild variant="ghost" size="sm" className="px-2">
            <Link to="/" aria-label="返回作品库">
              <ArrowLeft aria-hidden="true" />
              作品库
            </Link>
          </Button>
          <div className="flex items-center gap-2">
            <ShieldCheck aria-hidden="true" className="size-4 text-primary" />
            <span className="text-sm font-medium">站点管理</span>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <span className="text-xs text-muted-foreground">
              {me.data?.user?.display_name || me.data?.user?.username}
            </span>
            <Button
              variant="ghost"
              size="sm"
              className="px-2 text-xs"
              onClick={() => logout.mutate()}
            >
              退出
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1240px] space-y-5 px-4 py-6 sm:px-6">
        <PageHeader title="站点管理" description="账号、作品与站点开关。" />
        <Overview />
        <div className="flex flex-wrap items-center gap-1">
          {(
            [
              ['users', '账号'],
              ['projects', '全部项目'],
              ['metrics', '运行状态'],
              ['site', '站点设置'],
            ] as const
          ).map(([value, label]) => (
            <Button
              key={value}
              size="sm"
              variant={tab === value ? 'secondary' : 'ghost'}
              className="h-7 px-2.5 text-xs"
              onClick={() => setTab(value)}
            >
              {label}
            </Button>
          ))}
        </div>
        {tab === 'users' ? <UsersPanel /> : null}
        {tab === 'projects' ? <ProjectsPanel /> : null}
        {tab === 'metrics' ? <MetricsPanel /> : null}
        {tab === 'site' ? <SitePanel /> : null}
      </main>
    </div>
  )
}

function Stat({ label, value }: { label: string; value: number | string }) {
  return (
    <div className="rounded-xl border bg-card px-4 py-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-1 text-xl leading-none font-semibold tabular-nums">
        {value}
      </p>
    </div>
  )
}

function Overview() {
  const overview = useAdminOverview()
  if (overview.isPending) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="size-4 animate-spin" />
        加载概览…
      </div>
    )
  }
  if (!overview.data) return null
  const data = overview.data
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
      <Stat label="账号" value={data.users_total} />
      <Stat label="注册用户" value={data.members} />
      <Stat label="游客" value={data.guests} />
      <Stat label="已停用" value={data.disabled} />
      <Stat label="项目" value={data.projects_total} />
      <Stat label="节点" value={data.nodes_total} />
      <Stat label="分镜" value={data.shots_total} />
    </div>
  )
}

function MetricsPanel() {
  const metrics = useAdminMetrics()

  if (metrics.isPending) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="size-4 animate-spin" />
        读取运行状态…
      </div>
    )
  }
  if (metrics.error) {
    return (
      <p className="text-xs text-destructive">
        {readableError(metrics.error, '读取运行状态失败')}
      </p>
    )
  }
  const data = metrics.data
  if (!data) return null
  const { process: proc, llm, ledger_jobs: jobs } = data

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <span>
          PID {proc.pid} · 启动于 {formatDateTime(proc.started_at)} · 已运行{' '}
          {formatDuration(proc.uptime_seconds)}
        </span>
        <Button
          size="sm"
          variant="ghost"
          className="h-7 px-2 text-xs"
          onClick={() => metrics.refetch()}
        >
          <RefreshCw aria-hidden="true" />
          刷新
        </Button>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>本进程</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
            <Stat label="请求数" value={countFormatter.format(proc.requests_total)} />
            <Stat label="5xx" value={countFormatter.format(proc.server_errors)} />
            <Stat label="p50" value={formatMs(proc.p50_ms)} />
            <Stat label="p95" value={formatMs(proc.p95_ms)} />
            <Stat label="样本" value={countFormatter.format(proc.sample_size)} />
            <Stat label="运行时长" value={formatDuration(proc.uptime_seconds)} />
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>模型调用 · 最近 {llm.window_hours} 小时</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
            <Stat label="调用" value={countFormatter.format(llm.calls)} />
            <Stat label="成功" value={countFormatter.format(llm.succeeded)} />
            <Stat label="失败" value={countFormatter.format(llm.failed)} />
            <Stat label="p50" value={formatMs(llm.latency_p50_ms)} />
            <Stat label="p95" value={formatMs(llm.latency_p95_ms)} />
            <Stat
              label="tokens"
              value={countFormatter.format(llm.prompt_tokens + llm.completion_tokens)}
            />
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>台账同步任务</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
            <Stat label="待处理" value={countFormatter.format(jobs.pending)} />
            <Stat label="运行中" value={countFormatter.format(jobs.running)} />
            <Stat label="失败" value={countFormatter.format(jobs.failed)} />
            <Stat label="部分成功" value={countFormatter.format(jobs.partial)} />
            <Stat label="已完成" value={countFormatter.format(jobs.succeeded)} />
          </div>
        </CardContent>
      </Card>
    </div>
  )
}

function UsersPanel() {
  const me = useMe()
  const selfId = me.data?.user?.id
  const [keyword, setKeyword] = useState('')
  const [applied, setApplied] = useState('')
  // 展开哪个账号的作品；入口放在账号行内，而不是作品库或全局按钮。
  const [expandedUserId, setExpandedUserId] = useState<string | null>(null)
  const users = useAdminUsers(applied)
  const update = useUpdateUser()
  const remove = useDeleteUser()

  function toggleStatus(user: AdminUser) {
    update.mutate({
      userId: user.id,
      payload: { status: user.status === 'active' ? 'disabled' : 'active' },
    })
  }

  function resetPassword(user: AdminUser) {
    const password = window.prompt(
      `为 ${user.username} 设置新密码（至少 6 位）`,
      '',
    )
    if (!password) return
    update.mutate({ userId: user.id, payload: { password } })
  }

  function removeUser(user: AdminUser) {
    if (
      !window.confirm(
        `删除账号 ${user.username}？其作品不会删除，会转交给管理员。`,
      )
    ) {
      return
    }
    remove.mutate(user.id)
  }

  const error = update.error ?? remove.error

  return (
    <Card>
      <CardHeader className="gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle className="flex items-center gap-1.5">
            <Users aria-hidden="true" className="size-4 text-muted-foreground" />
            账号
          </CardTitle>
          <span className="text-xs text-muted-foreground">
            共 {users.data?.length ?? 0} 个
          </span>
          <div className="ml-auto flex items-center gap-2">
            <Input
              className="h-8 w-40 text-xs"
              placeholder="搜索用户名"
              value={keyword}
              onChange={(event) => setKeyword(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') setApplied(keyword)
              }}
            />
            <Button
              size="sm"
              variant="outline"
              className="h-8 px-2 text-xs"
              onClick={() => setApplied(keyword)}
            >
              搜索
            </Button>
          </div>
        </div>
        {error ? (
          <p className="text-xs text-destructive">
            {readableError(error, '操作失败')}
          </p>
        ) : null}
      </CardHeader>
      <CardContent>
        {users.isPending ? (
          <p className="text-sm text-muted-foreground">加载中…</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-sm">
              <thead className="text-xs text-muted-foreground">
                <tr className="border-b">
                  <th className="py-2 pr-3 font-medium">账号</th>
                  <th className="py-2 pr-3 font-medium">角色</th>
                  <th className="py-2 pr-3 font-medium">状态</th>
                  <th className="py-2 pr-3 font-medium">项目</th>
                  <th className="py-2 pr-3 font-medium">最近登录</th>
                  <th className="py-2 font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {(users.data ?? []).map((user) => (
                  <Fragment key={user.id}>
                  <tr className="border-b">
                    <td className="py-2.5 pr-3">
                      <p className="font-medium">{user.username}</p>
                      <p className="text-xs text-muted-foreground">
                        {user.display_name}
                      </p>
                    </td>
                    <td className="py-2.5 pr-3">
                      <select
                        aria-label={`修改 ${user.username} 的角色`}
                        className="h-7 rounded-md border border-input bg-card px-1.5 text-xs"
                        value={user.role}
                        disabled={user.id === selfId}
                        onChange={(event) =>
                          update.mutate({
                            userId: user.id,
                            payload: { role: event.target.value },
                          })
                        }
                      >
                        <option value="admin">管理员</option>
                        <option value="member">注册用户</option>
                        <option value="guest">游客</option>
                      </select>
                    </td>
                    <td className="py-2.5 pr-3">
                      <Badge
                        variant={
                          user.status === 'active' ? 'outline' : 'destructive'
                        }
                        className="font-normal"
                      >
                        {user.status === 'active' ? '正常' : '已停用'}
                      </Badge>
                    </td>
                    <td className="py-2.5 pr-3 tabular-nums">
                      {user.project_count}
                    </td>
                    <td className="py-2.5 pr-3 text-xs text-muted-foreground">
                      {formatDate(user.last_login_at)}
                    </td>
                    <td className="py-2.5">
                      <div className="flex flex-wrap items-center gap-1">
                        <Button
                          size="sm"
                          variant="ghost"
                          className="h-7 px-2 text-xs"
                          aria-expanded={expandedUserId === user.id}
                          aria-label={`查看 ${user.username} 的作品`}
                          onClick={() =>
                            setExpandedUserId(
                              expandedUserId === user.id ? null : user.id,
                            )
                          }
                        >
                          {expandedUserId === user.id ? (
                            <ChevronDown aria-hidden="true" className="size-3.5" />
                          ) : (
                            <ChevronRight aria-hidden="true" className="size-3.5" />
                          )}
                          作品 {user.project_count}
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          className="h-7 px-2 text-xs"
                          disabled={user.id === selfId}
                          title={
                            user.id === selfId ? '不能停用自己的账号' : undefined
                          }
                          onClick={() => toggleStatus(user)}
                        >
                          {user.status === 'active' ? '停用' : '启用'}
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          className="h-7 px-2 text-xs"
                          onClick={() => resetPassword(user)}
                        >
                          改密码
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          className="h-7 px-2 text-xs text-destructive hover:text-destructive"
                          disabled={user.id === selfId}
                          title={
                            user.id === selfId ? '不能删除自己的账号' : undefined
                          }
                          onClick={() => removeUser(user)}
                        >
                          <Trash2 aria-hidden="true" className="size-3.5" />
                          删除
                        </Button>
                      </div>
                    </td>
                  </tr>
                  {expandedUserId === user.id ? (
                    <tr className="border-b bg-muted/20">
                      <td colSpan={6} className="px-3 py-3">
                        <UserProjects userId={user.id} />
                      </td>
                    </tr>
                  ) : null}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

/** 账号行展开后的作品列表：只拉这个账号的项目。 */
function UserProjects({ userId }: { userId: string }) {
  const projects = useAdminProjects('', userId)
  const remove = useAdminDeleteProject()

  if (projects.isPending) {
    return <p className="text-xs text-muted-foreground">加载中…</p>
  }
  const items = projects.data ?? []
  if (items.length === 0) {
    return <p className="text-xs text-muted-foreground">这个账号还没有项目。</p>
  }

  return (
    <div className="space-y-1.5">
      <p className="text-xs text-muted-foreground">该账号的作品（{items.length}）</p>
      <ul className="space-y-1.5">
        {items.map((project) => (
          <li
            key={project.id}
            className="flex flex-wrap items-center gap-2 rounded-md border bg-card px-2.5 py-1.5"
          >
            <Link
              to={`/projects/${project.id}/setup`}
              className="text-sm font-medium text-primary hover:underline"
            >
              {project.title}
            </Link>
            <Badge variant="outline" className="font-normal">
              {statusMeta(project.status).label}
            </Badge>
            <span className="text-xs text-muted-foreground">
              更新 {formatDate(project.updated_at)}
            </span>
            <Button
              size="sm"
              variant="ghost"
              className="ml-auto h-7 px-2 text-xs text-destructive hover:text-destructive"
              onClick={() => {
                if (
                  window.confirm(
                    `删除项目「${project.title}」？该操作不可撤销。`,
                  )
                ) {
                  remove.mutate(project.id)
                }
              }}
            >
              <Trash2 aria-hidden="true" className="size-3.5" />
              删除
            </Button>
          </li>
        ))}
      </ul>
      {remove.error ? (
        <p className="text-xs text-destructive">
          {readableError(remove.error, '删除失败')}
        </p>
      ) : null}
    </div>
  )
}

function ProjectsPanel() {
  const [keyword, setKeyword] = useState('')
  const [applied, setApplied] = useState('')
  const projects = useAdminProjects(applied)
  const remove = useAdminDeleteProject()

  return (
    <Card>
      <CardHeader className="gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle>全部项目</CardTitle>
          <span className="text-xs text-muted-foreground">
            共 {projects.data?.length ?? 0} 个
          </span>
          <div className="ml-auto flex items-center gap-2">
            <Input
              className="h-8 w-40 text-xs"
              placeholder="搜索标题或作者"
              value={keyword}
              onChange={(event) => setKeyword(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') setApplied(keyword)
              }}
            />
            <Button
              size="sm"
              variant="outline"
              className="h-8 px-2 text-xs"
              onClick={() => setApplied(keyword)}
            >
              搜索
            </Button>
          </div>
        </div>
        {remove.error ? (
          <p className="text-xs text-destructive">
            {readableError(remove.error, '删除失败')}
          </p>
        ) : null}
      </CardHeader>
      <CardContent>
        {projects.isPending ? (
          <p className="text-sm text-muted-foreground">加载中…</p>
        ) : (projects.data ?? []).length === 0 ? (
          <p className="text-sm text-muted-foreground">还没有项目。</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] text-left text-sm">
              <thead className="text-xs text-muted-foreground">
                <tr className="border-b">
                  <th className="py-2 pr-3 font-medium">标题</th>
                  <th className="py-2 pr-3 font-medium">作者</th>
                  <th className="py-2 pr-3 font-medium">状态</th>
                  <th className="py-2 pr-3 font-medium">更新</th>
                  <th className="py-2 font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {(projects.data ?? []).map((project) => (
                  <tr key={project.id} className="border-b last:border-b-0">
                    <td className="py-2.5 pr-3">
                      <Link
                        to={`/projects/${project.id}/setup`}
                        className="font-medium text-primary hover:underline"
                      >
                        {project.title}
                      </Link>
                    </td>
                    <td className="py-2.5 pr-3 text-xs">
                      {project.owner_username ?? '无主'}
                      <span className="ml-1 text-muted-foreground">
                        {project.owner_role
                          ? ROLE_LABEL[project.owner_role]
                          : ''}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3 text-xs text-muted-foreground">
                      {statusMeta(project.status).label}
                    </td>
                    <td className="py-2.5 pr-3 text-xs text-muted-foreground">
                      {formatDate(project.updated_at)}
                    </td>
                    <td className="py-2.5">
                      <Button
                        size="sm"
                        variant="ghost"
                        className="h-7 px-2 text-xs text-destructive hover:text-destructive"
                        onClick={() => {
                          if (
                            window.confirm(
                              `删除项目「${project.title}」？该操作不可撤销。`,
                            )
                          ) {
                            remove.mutate(project.id)
                          }
                        }}
                      >
                        <Trash2 aria-hidden="true" className="size-3.5" />
                        删除
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function SitePanel() {
  const site = useAdminSite()
  const update = useUpdateSite()
  const [title, setTitle] = useState<string | null>(null)
  const [announcement, setAnnouncement] = useState<string | null>(null)

  if (site.isPending) {
    return <p className="text-sm text-muted-foreground">加载中…</p>
  }
  if (!site.data) return null
  const currentTitle = title ?? site.data.site_title
  const currentAnnouncement = announcement ?? site.data.announcement

  return (
    <Card>
      <CardHeader>
        <CardTitle>站点设置</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-1.5">
          <Label htmlFor="site-title">站点标题</Label>
          <Input
            id="site-title"
            value={currentTitle}
            onChange={(event) => setTitle(event.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="site-announcement">登录页公告（可选）</Label>
          <Textarea
            id="site-announcement"
            value={currentAnnouncement}
            onChange={(event) => setAnnouncement(event.target.value)}
            placeholder="例如：面试演示站点，数据每日重置。"
          />
        </div>
        <div className="flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="size-4 accent-[var(--primary)]"
              checked={site.data.registration_enabled}
              onChange={(event) =>
                update.mutate({ registration_enabled: event.target.checked })
              }
            />
            开放注册
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="size-4 accent-[var(--primary)]"
              checked={site.data.guest_enabled}
              onChange={(event) =>
                update.mutate({ guest_enabled: event.target.checked })
              }
            />
            游客登录
          </label>
        </div>
        {update.error ? (
          <p className="text-xs text-destructive">
            {readableError(update.error, '保存失败')}
          </p>
        ) : null}
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            disabled={update.isPending}
            onClick={() =>
              update.mutate({
                site_title: currentTitle,
                announcement: currentAnnouncement,
              })
            }
          >
            {update.isPending ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <RefreshCw aria-hidden="true" />
            )}
            保存
          </Button>
          {update.isSuccess ? (
            <span className="text-xs text-muted-foreground">已保存</span>
          ) : null}
        </div>
      </CardContent>
    </Card>
  )
}
