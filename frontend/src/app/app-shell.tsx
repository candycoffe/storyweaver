import { ArrowLeft } from 'lucide-react'
import { Link, NavLink, Outlet, useLocation, useParams } from 'react-router-dom'

import { useProject } from '@/api/projects'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

import { findStepByPath, PROJECT_STEPS } from './steps'

function SaveStatus({
  isPending,
  isError,
  isFetching,
}: {
  isPending: boolean
  isError: boolean
  isFetching: boolean
}) {
  if (isPending) {
    return <Badge variant="outline">加载中…</Badge>
  }
  if (isError) {
    return <Badge variant="destructive">项目不可用</Badge>
  }
  if (isFetching) {
    return <Badge variant="secondary">同步中…</Badge>
  }
  return <Badge variant="secondary">已保存</Badge>
}

/** 项目内页面共用壳：返回列表、项目名、当前步骤、保存状态。 */
export function AppShell() {
  const { projectId = '' } = useParams()
  const location = useLocation()
  const { data: project, isPending, isError, isFetching } = useProject(projectId)
  const currentStep = findStepByPath(location.pathname, projectId)

  return (
    <div className="flex min-h-full flex-col bg-muted/30">
      <header className="sticky top-0 z-10 border-b bg-card/90 backdrop-blur">
        <div className="mx-auto flex h-14 w-full max-w-[1400px] items-center gap-4 px-4">
          <Link
            to="/"
            className="inline-flex shrink-0 items-center gap-1 text-sm text-muted-foreground transition-colors hover:text-foreground"
          >
            <ArrowLeft aria-hidden="true" className="size-4" />
            项目列表
          </Link>

          <div className="min-w-0 border-l pl-4">
            <p className="truncate text-sm font-medium">
              {project?.title ?? (isError ? '项目不可用' : '加载中…')}
            </p>
            <p className="text-xs text-muted-foreground">
              {currentStep
                ? `步骤 ${currentStep.index}/${PROJECT_STEPS.length} · ${currentStep.label}`
                : '项目概览'}
            </p>
          </div>

          <nav className="ml-auto hidden items-center gap-1 md:flex" aria-label="项目步骤">
            {PROJECT_STEPS.map((step) => (
              <NavLink
                key={step.segment}
                to={`/projects/${projectId}/${step.segment}`}
                className={({ isActive }) =>
                  cn(
                    'rounded-md px-2.5 py-1.5 text-sm transition-colors',
                    isActive
                      ? 'bg-primary text-primary-foreground'
                      : 'text-muted-foreground hover:bg-accent hover:text-accent-foreground',
                  )
                }
              >
                {step.index}. {step.label}
              </NavLink>
            ))}
          </nav>

          <SaveStatus isPending={isPending} isError={isError} isFetching={isFetching} />
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1400px] flex-1 px-4 py-6">
        <Outlet />
      </main>
    </div>
  )
}