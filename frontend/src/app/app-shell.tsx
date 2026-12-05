import { useState } from 'react'
import {
  ArrowLeft,
  Bot,
  BookOpen,
  ChevronDown,
  Circle,
  Settings2,
} from 'lucide-react'
import {
  Link,
  NavLink,
  Outlet,
  useLocation,
  useNavigate,
  useParams,
} from 'react-router-dom'

import { useProject } from '@/api/projects'
import { AgentPanel } from '@/components/agent/agent-panel'
import { GenerationSettingsDialog } from '@/components/generation/generation-settings-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  GenerationSettingsProvider,
  useGenerationSettingsActions,
} from '@/lib/generation-settings'
import { HelpProvider } from '@/lib/help'
import { useHelp } from '@/lib/help-context'
import { sectionForPath } from '@/lib/help-content'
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
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
        <Circle aria-hidden="true" className="size-1.5 animate-pulse fill-current" />
        加载中
      </span>
    )
  }
  if (isError) {
    return (
      <Badge variant="destructive" className="font-normal">
        项目不可用
      </Badge>
    )
  }
  if (isFetching) {
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
        <Circle aria-hidden="true" className="size-1.5 animate-pulse fill-current" />
        同步中
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
      <span
        aria-hidden="true"
        className="size-1.5 rounded-full bg-success/70"
      />
      已保存
    </span>
  )
}

/** 窄屏步骤选择器：8 步在手机上放不进头部，收成下拉。 */
function StepSelect({
  projectId,
  currentIndex,
}: {
  projectId: string
  currentIndex: number | null
}) {
  const navigate = useNavigate()
  const current = PROJECT_STEPS.find((step) => step.index === currentIndex)

  return (
    <div className="relative md:hidden">
      <select
        aria-label="切换步骤"
        className="h-8 max-w-[10.5rem] appearance-none truncate rounded-md border border-input bg-transparent pr-7 pl-2.5 text-xs font-medium text-foreground outline-none focus-visible:ring-[3px] focus-visible:ring-ring/40"
        value={current?.segment ?? ''}
        onChange={(event) => {
          if (event.target.value) {
            navigate(`/projects/${projectId}/${event.target.value}`)
          }
        }}
      >
        {PROJECT_STEPS.map((step) => (
          <option key={step.segment} value={step.segment}>
            {step.index}. {step.label}
          </option>
        ))}
      </select>
      <ChevronDown
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 right-2 size-3.5 -translate-y-1/2 text-muted-foreground"
      />
    </div>
  )
}

/** 项目内页面共用壳：返回列表、项目名、当前步骤、保存状态。 */
export function AppShell() {
  const { projectId = '' } = useParams()
  return (
    <HelpProvider>
      <GenerationSettingsProvider key={projectId}>
        <ProjectShell />
      </GenerationSettingsProvider>
    </HelpProvider>
  )
}

function ProjectShell() {
  const { projectId = '' } = useParams()
  const location = useLocation()
  const { data: project, isPending, isError, isFetching } = useProject(projectId)
  const { override } = useGenerationSettingsActions()
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [agentOpen, setAgentOpen] = useState(false)
  const { openHelp } = useHelp()
  const currentStep = findStepByPath(location.pathname, projectId)

  return (
    <div className="flex min-h-full flex-col bg-background">
      <header className="sticky top-0 z-20 border-b bg-card/85 backdrop-blur-md">
        <div className="mx-auto w-full max-w-[1440px] px-4 sm:px-6">
          {/* 第一行：项目身份与全局操作 */}
          <div className="flex h-14 items-center gap-3">
            <Link
              to="/"
              aria-label="返回项目列表"
              className="-ml-1 inline-flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              <ArrowLeft aria-hidden="true" className="size-4" />
            </Link>

            <div className="min-w-0 flex-1">
              <p className="truncate text-sm leading-tight font-medium">
                {project?.title ?? (isError ? '项目不可用' : '加载中…')}
              </p>
              <p className="truncate text-xs leading-tight text-muted-foreground">
                {currentStep
                  ? `步骤 ${currentStep.index}/${PROJECT_STEPS.length} · ${currentStep.label}`
                  : '项目概览'}
              </p>
            </div>

            <StepSelect projectId={projectId} currentIndex={currentStep?.index ?? null} />

            <div className="flex shrink-0 items-center gap-0.5">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setAgentOpen((value) => !value)}
                aria-label="打开创作 Agent"
                aria-expanded={agentOpen}
                className="px-2 text-primary"
              >
                <Bot aria-hidden="true" />
                <span className="hidden lg:inline">创作 Agent</span>
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setSettingsOpen(true)}
                aria-label="AI 写作设置"
                className="px-2"
              >
                <Settings2 aria-hidden="true" />
                <span className="hidden lg:inline">AI 写作设置</span>
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => openHelp({ section: sectionForPath(location.pathname) })}
                aria-label="使用说明"
                className="px-2"
              >
                <BookOpen aria-hidden="true" />
                <span className="hidden lg:inline">使用说明</span>
              </Button>
            </div>

            <div className="hidden shrink-0 items-center gap-2 border-l pl-3 sm:flex">
              {override ? (
                <Badge variant="outline" className="font-normal">
                  临时设置
                </Badge>
              ) : null}
              <SaveStatus isPending={isPending} isError={isError} isFetching={isFetching} />
            </div>
          </div>

          {/* 第二行：步骤轨道（桌面端）。编号只在这里出现，不再和按钮抢位置。 */}
          <nav aria-label="项目步骤" className="hidden md:block">
            <div className="flex items-stretch gap-0.5 pb-0">
              {PROJECT_STEPS.map((step) => (
                <NavLink
                  key={step.segment}
                  to={`/projects/${projectId}/${step.segment}`}
                  className={({ isActive }) =>
                    cn(
                      'group relative -mb-px shrink-0 px-2.5 pt-1.5 pb-2.5 text-[13px] transition-colors',
                      isActive
                        ? 'text-foreground'
                        : 'text-muted-foreground hover:text-foreground',
                    )
                  }
                >
                  {({ isActive }) => (
                    <>
                      <span
                        className={cn(
                          'mr-1 text-[11px] tabular-nums transition-colors',
                          isActive ? 'text-primary' : 'text-muted-foreground/60',
                        )}
                      >
                        {step.index}
                      </span>
                      {step.label}
                      <span
                        aria-hidden="true"
                        className={cn(
                          'absolute inset-x-1.5 -bottom-px h-0.5 rounded-full transition-colors',
                          isActive ? 'bg-primary' : 'bg-transparent',
                        )}
                      />
                    </>
                  )}
                </NavLink>
              ))}
            </div>
          </nav>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6 sm:py-8">
        <Outlet />
      </main>

      {settingsOpen ? (
        <GenerationSettingsDialog
          open={settingsOpen}
          onOpenChange={setSettingsOpen}
          projectId={projectId}
        />
      ) : null}
      <AgentPanel
        projectId={projectId}
        open={agentOpen}
        onOpenChange={setAgentOpen}
      />
    </div>
  )
}
