import { useState } from 'react'
import {
  ArrowLeft,
  Bot,
  BookOpen,
  BookText,
  ChevronDown,
  Clapperboard,
  Download,
  GitBranch,
  Images,
  ListTree,
  Menu,
  NotebookTabs,
  Route,
  Search,
  Settings,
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

import { useQuery } from '@tanstack/react-query'
import { apiFetch } from '@/api/http'
import { useProject } from '@/api/projects'
import { AgentPanel } from '@/components/agent/agent-panel'
import { GenerationSettingsDialog } from '@/components/generation/generation-settings-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ThemeToggle } from '@/components/ui/theme-toggle'
import {
  GenerationSettingsProvider,
  useGenerationSettingsActions,
} from '@/lib/generation-settings'
import { HelpProvider } from '@/lib/help'
import { useHelp } from '@/lib/help-context'
import { sectionForPath } from '@/lib/help-content'
import { cn } from '@/lib/utils'

import { findStepByPath, PROJECT_STEPS } from './steps'

const stepIcons: Record<string, typeof Settings> = {
  setup: Settings,
  outline: ListTree,
  tree: GitBranch,
  manuscript: BookText,
  search: Search,
  storyline: Route,
  ledger: NotebookTabs,
  bible: Images,
  shots: Clapperboard,
  export: Download,
}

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
    <div className="relative shrink-0 md:hidden">
      <Menu aria-hidden="true" className="pointer-events-none absolute top-2.5 left-2.5 hidden size-4 max-[23rem]:block" />
      <select
        aria-label="切换步骤"
        className="h-9 max-w-[10.5rem] appearance-none max-[23rem]:w-9 max-[23rem]:px-0 max-[23rem]:text-transparent max-[23rem]:[&_option]:text-foreground truncate rounded-md border border-input bg-transparent pr-7 pl-2.5 text-xs font-medium text-foreground outline-none focus-visible:ring-[3px] focus-visible:ring-ring/40"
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
        className="pointer-events-none absolute top-1/2 right-2 size-3.5 -translate-y-1/2 text-muted-foreground max-[23rem]:hidden"
      />
    </div>
  )
}

/** 项目内页面共用壳：返回列表、项目名、当前步骤与全局工具。 */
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
  const { data: config } = useQuery({
    queryKey: ['config'],
    queryFn: () => apiFetch<{ llm_provider: string }>('/config'),
    staleTime: 300_000,
  })
  const { projectId = '' } = useParams()
  const location = useLocation()
  const { data: project, isError, isFetching } = useProject(projectId)
  const { override,overrideKind } = useGenerationSettingsActions()
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [agentOpen, setAgentOpen] = useState(false)
  const { openHelp } = useHelp()
  const currentStep = findStepByPath(location.pathname, projectId)

  return (
    <div className="project-shell flex min-h-full flex-col bg-background">
      <header className="sticky top-0 z-20 border-b bg-card/95 backdrop-blur-md">
        <div className="mx-auto w-full max-w-[1440px] px-2 sm:px-6">
          {/* 第一行：项目身份与全局操作 */}
          <div className="flex h-14 items-center gap-1 sm:gap-3">
            <Link
              to="/"
              aria-label="返回项目列表"
              title="返回作品库"
              className="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2 text-sm text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none sm:-ml-2"
            >
              <ArrowLeft aria-hidden="true" className="size-4" />
              <span className="hidden md:inline">作品库</span>
            </Link>
            <span className="hidden h-4 border-l md:block" aria-hidden="true" />
            <p title={project?.title} className="min-w-0 flex-1 truncate text-sm font-semibold sm:text-base">
              {project?.title ?? (isError ? '项目不可用' : '加载中…')}
            </p>

            <StepSelect projectId={projectId} currentIndex={currentStep?.index ?? null} />

            <div className="flex shrink-0 items-center sm:gap-0.5 [&>button]:h-9 max-lg:[&>button]:w-9 max-[23rem]:[&>button]:w-8">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setAgentOpen((value) => !value)}
                title="创作 Agent"
                aria-label="打开创作 Agent"
                aria-expanded={agentOpen}
                className="bg-accent px-2 text-primary"
              >
                <Bot aria-hidden="true" />
                <span className="hidden lg:inline">创作 Agent</span>
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setSettingsOpen(true)}
                title="AI 写作设置"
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
                title="使用说明"
                aria-label="使用说明"
                className="px-2"
              >
                <BookOpen aria-hidden="true" />
                <span className="hidden lg:inline">使用说明</span>
              </Button>
              <ThemeToggle />
            </div>

            <div className="hidden shrink-0 items-center gap-2 border-l pl-3 empty:border-0 empty:pl-0 sm:flex">
              {override ? (
                <Badge variant="outline" className="font-normal">
                  {overrideKind==='writing'?'待试写片段':'临时设置'}
                </Badge>
              ) : null}
              {config?.llm_provider === 'fake' ? (
                <Badge variant="warning" title="当前使用模拟内容，未调用真实模型">模拟模型</Badge>
              ) : null}
              {isError ? (
                <Badge variant="destructive">项目不可用</Badge>
              ) : isFetching ? (
                <span className="text-xs text-muted-foreground">加载中…</span>
              ) : null}
            </div>
          </div>

          <nav aria-label="项目步骤" className="hidden h-10 items-stretch gap-1 md:flex">
            {PROJECT_STEPS.map((step) => {
              const Icon = stepIcons[step.segment]
              return (
                <NavLink
                  key={step.segment}
                  to={`/projects/${projectId}/${step.segment}`}
                  title={`第 ${step.index} 步 · ${step.label}`}
                  className={({ isActive }) =>
                    cn(
                      'relative -mb-px inline-flex items-center gap-1.5 rounded-t-lg px-2 text-[13px] transition-colors hover:bg-accent/60 focus-visible:ring-2 focus-visible:outline-none xl:px-4 xl:text-sm',
                      isActive
                        ? 'bg-accent/70 font-semibold text-primary after:absolute after:inset-x-0 after:bottom-0 after:h-0.5 after:bg-primary'
                        : 'text-muted-foreground hover:text-foreground',
                    )
                  }
                >
                  <Icon aria-hidden="true" className="hidden size-4 lg:block" />
                  {step.label}
                </NavLink>
              )
            })}
          </nav>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-4 has-[[data-writing-focus]]:pt-0 sm:px-6 sm:py-6">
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
