import { storageScope as verifiedStorageScope } from '@/api/auth'
import { useEffect, useMemo, useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import {
  Archive,
  ArrowRight,
  Bookmark,
  GitBranch,
  Loader2,
  Plus,
  RotateCcw,
  Search,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { z } from 'zod'

import {
  useCreateProject,
  useDeleteProject,
  useProjectList,
  useUpdateProject,
  type ProjectListFilter,
} from '@/api/projects'
import type { Project, ProjectListItem, ProjectStatus } from '@/api/types'
import { useMe } from '@/api/auth'
import { titleFromIdea } from '@/components/setup/title-from-idea'
import { ProjectCover } from '@/components/project-cover'
import { ThemeToggle } from '@/components/ui/theme-toggle'
import { BASE_PATH } from '@/lib/base-path'
import { UserMenu } from '@/components/auth/user-menu'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/callout'
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { readWritingResume } from '@/lib/writing-resume'
import {
  PROJECT_SORTS,
  PROJECT_STATUSES,
  statusMeta,
  type ProjectSortValue,
} from '@/lib/project-status'
import { GUIDANCES, WORK_TYPES, workTypeMeta } from '@/lib/work-type'
import { cn } from '@/lib/utils'

const createProjectSchema = z.object({
  title: z.string().trim().max(200, '标题最多 200 字'),
  inspiration: z.string(),
  theme: z.string(),
  // 3.1：两个可选分流的当前选择；空串 = 未表态（可跳过）。
  workType: z.string(),
  guidance: z.string(),
})

type CreateProjectValues = z.infer<typeof createProjectSchema>

const dateFormatter = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
})

function formatDate(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : dateFormatter.format(date)
}

/** 字数用「万」压缩，避免卡片被 6 位数字撑开。 */
function formatWords(count: number): string {
  if (count >= 10000) {
    return `${(count / 10000).toFixed(1)} 万字`
  }
  return `${count} 字`
}

interface NewProjectDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onCreated: (project: Project, startOpening: boolean) => void
}

/** 新建作品可以直接开始，也保留只起标题、稍后补写的入口。 */
function NewProjectDialog({ open, onOpenChange, onCreated }: NewProjectDialogProps) {
  const createProject = useCreateProject()
  const [submitError, setSubmitError] = useState<string | null>(null)
  const {
    control,
    register,
    handleSubmit,
    reset,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<CreateProjectValues>({
    resolver: zodResolver(createProjectSchema),
    defaultValues: {
      title: '',
      inspiration: '',
      theme: '',
      workType: '',
      guidance: '',
    },
  })

  const title = useWatch({ control, name: 'title' })
  const autoTitle = titleFromIdea(useWatch({ control, name: 'inspiration' }))
  const workType = useWatch({ control, name: 'workType' }) ?? ''
  const guidance = useWatch({ control, name: 'guidance' }) ?? ''
  const selectedWorkType = workTypeMeta(workType)

  function handleOpenChange(nextOpen: boolean) {
    if (isSubmitting) return
    if (!nextOpen) {
      reset()
      setSubmitError(null)
    }
    onOpenChange(nextOpen)
  }

  const create = (startOpening: boolean) => handleSubmit(async (values) => {
    const name = values.title || titleFromIdea(values.inspiration)
    if (!name || (startOpening && !values.inspiration.trim())) {
      setSubmitError('请写下一句灵感')
      return
    }
    setSubmitError(null)
    try {
      const project = await createProject.mutateAsync({
        title: name,
        inspiration: values.inspiration.trim() || null,
        theme: values.theme.trim() || null,
        // 显式给默认状态：openapi-typescript 把带 default 的字段生成成了
        // 必填（defaultNonNullable），与其改生成器影响全仓类型，不如这里写明。
        status: 'writing',
        // 空串不发送：后端把「没传」与「传空串」都当未表态，但少传一个
        // 字段能让请求体更干净，也避免以后有人误以为用户真选了什么。
        ...(values.workType ? { work_type: values.workType } : {}),
        ...(values.guidance ? { guidance: values.guidance } : {}),
      })
      reset()
      onCreated(project, startOpening)
    } catch (error) {
      setSubmitError(readableError(error, '创建项目失败，请稍后重试'))
    }
  })

  return (
    <Dialog
      open={open}
      onOpenChange={handleOpenChange}
      title="新建项目"
      description="写一句灵感，AI 就可以试写开篇。"
    >
      <form className="space-y-4" onSubmit={create(false)} noValidate>
        <div className="space-y-1.5">
          <Label htmlFor="new-project-inspiration">灵感</Label>
          <Textarea
            id="new-project-inspiration"
            rows={3}
            className="min-h-24 text-base"
            placeholder="例如，一间只在雨夜开门的旧书店"
            {...register('inspiration')}
          />
        </div>
        <div className="flex items-center gap-3">
          <Label htmlFor="new-project-title" className="shrink-0">标题</Label>
          <Input
            id="new-project-title"
            placeholder={autoTitle || '留空时从灵感中提取'}
            aria-invalid={errors.title ? true : undefined}
            {...register('title')}
          />
        </div>
        {errors.title ? (
          <p className="text-xs text-destructive">{errors.title.message}</p>
        ) : null}
        <details className="border-t pt-2" key={String(open)}>
          <summary className="cursor-pointer py-1 text-sm text-muted-foreground">
            更多设置 · 主旨、篇幅与引导
          </summary>
          <div className="mt-3 space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="new-project-theme">主旨</Label>
              <Textarea
                id="new-project-theme"
                placeholder="想表达什么，例如：告别与重逢"
                {...register('theme')}
              />
            </div>

            <div className="space-y-2 rounded-lg border bg-muted/30 p-3">
              <div className="flex items-baseline justify-between gap-2">
                <p className="text-xs font-medium">这是多长的故事？</p>
                <span className="text-[11px] text-muted-foreground">可跳过</span>
              </div>
              <div className="flex flex-wrap gap-1.5" role="group" aria-label="作品类型">
                {WORK_TYPES.map((meta) => (
                  <Button
                    key={meta.value}
                    type="button"
                    size="sm"
                    variant={workType === meta.value ? 'default' : 'outline'}
                    aria-pressed={workType === meta.value}
                    title={meta.hint}
                    onClick={() =>
                      setValue('workType', workType === meta.value ? '' : meta.value, {
                        shouldDirty: true,
                      })
                    }
                  >
                    {meta.label}
                  </Button>
                ))}
              </div>
              {selectedWorkType ? (
                <p className="text-[11px] leading-relaxed text-muted-foreground">
                  {selectedWorkType.hint}
                </p>
              ) : null}
            </div>

            <div className="space-y-2 rounded-lg border bg-muted/30 p-3">
              <div className="flex items-baseline justify-between gap-2">
                <p className="text-xs font-medium">需要我提示下一步吗？</p>
                <span className="text-[11px] text-muted-foreground">可跳过</span>
              </div>
              <div className="flex flex-wrap gap-1.5" role="group" aria-label="创作经验">
                {GUIDANCES.map((meta) => (
                  <Button
                    key={meta.value}
                    type="button"
                    size="sm"
                    variant={guidance === meta.value ? 'default' : 'outline'}
                    aria-pressed={guidance === meta.value}
                    title={meta.hint}
                    onClick={() =>
                      setValue('guidance', guidance === meta.value ? '' : meta.value, {
                        shouldDirty: true,
                      })
                    }
                  >
                    {meta.label}
                  </Button>
                ))}
              </div>
              <p className="text-[11px] leading-relaxed text-muted-foreground">
                {GUIDANCES.find((meta) => meta.value === guidance)?.hint ??
                  '默认不提示。'}
              </p>
            </div>
          </div>
        </details>

        {submitError ? <Callout tone="danger">{submitError}</Callout> : null}

        <div className="sticky -bottom-5 -mx-1 flex flex-wrap justify-end gap-2 border-t bg-card px-1 py-3 sm:-bottom-6">
          <Button type="submit" variant="outline" disabled={isSubmitting || (!autoTitle && !title.trim())} className="max-sm:flex-1">
            创建并进入设置
          </Button>
          <Button
            type="button"
            disabled={!autoTitle || isSubmitting}
            onClick={create(true)}
            className="max-sm:flex-1"
          >
            {isSubmitting ? <Loader2 aria-hidden="true" className="animate-spin" /> : <Sparkles aria-hidden="true" />}
            直接写开篇
          </Button>
          <Button type="button" variant="ghost" disabled={isSubmitting} onClick={() => handleOpenChange(false)}>
            取消
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

interface DeleteProjectDialogProps {
  project: ProjectListItem | null
  onOpenChange: (open: boolean) => void
  onDeleted: (projectId: string) => void
}

/** 永久删除二次确认；级联清理由后端外键完成。 */
function DeleteProjectDialog({ project, onOpenChange, onDeleted }: DeleteProjectDialogProps) {
  const deleteProject = useDeleteProject()
  const [deleteError, setDeleteError] = useState<string | null>(null)
  // 二次确认：要求手输项目标题。3.10 把「归档」与「永久删除」并列放在卡片上，
  // 两者相邻时误点代价不对称，所以删除这一步比归档多一道闸。
  const [typed, setTyped] = useState('')

  function handleOpenChange(nextOpen: boolean) {
    if (!nextOpen) {
      setDeleteError(null)
      setTyped('')
    }
    onOpenChange(nextOpen)
  }

  async function handleDelete() {
    if (!project) {
      return
    }
    setDeleteError(null)
    try {
      await deleteProject.mutateAsync(project.id)
      setTyped('')
      onDeleted(project.id)
    } catch (error) {
      setDeleteError(readableError(error, '删除失败，请稍后重试'))
    }
  }

  const matched = project !== null && typed.trim() === project.title.trim()

  return (
    <Dialog
      open={project !== null}
      onOpenChange={handleOpenChange}
      title="永久删除项目"
      description={`将删除「${project?.title ?? ''}」及其全部节点、视觉设定和分镜，无法恢复。若只是想先收起来，请用「归档」。`}
    >
      <div className="space-y-4">
        <div className="space-y-1.5">
          <Label htmlFor="delete-confirm-title">
            输入项目标题「{project?.title ?? ''}」以确认
          </Label>
          <Input
            id="delete-confirm-title"
            value={typed}
            autoComplete="off"
            onChange={(event) => setTyped(event.target.value)}
          />
        </div>
        {deleteError ? <Callout tone="danger">{deleteError}</Callout> : null}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => handleOpenChange(false)}>
            取消
          </Button>
          <Button
            type="button"
            variant="destructive"
            disabled={deleteProject.isPending || !matched}
            onClick={() => void handleDelete()}
          >
            {deleteProject.isPending ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : null}
            确认永久删除
          </Button>
        </div>
      </div>
    </Dialog>
  )
}

/** 「继续上次创作」的落点：有末章就直达该章，否则回项目设置。 */
function continueHref(project: ProjectListItem,scope:string|null): string {
  if (project.last_node_id) {
    const node = readWritingResume(scope,project.id)?.nodeId ?? project.last_node_id
    return `/projects/${project.id}/manuscript?node=${encodeURIComponent(node)}`
  }
  return `/projects/${project.id}/setup`
}

function continueLabel(project: ProjectListItem): string {
  if (project.last_node_id) {
    return '继续写作'
  }
  return '开始创作'
}

function ProjectCard({
  project,
  onDelete,
  onStatusChange,
  isStatusPending,
  storageScope,
}: {
  storageScope:string|null
  project: ProjectListItem
  onDelete: (project: ProjectListItem) => void
  onStatusChange: (project: ProjectListItem, status: ProjectStatus) => void
  isStatusPending: boolean
}) {
  const logline = project.inspiration?.trim() || project.theme?.trim() || '还没有写下灵感。'
  const meta = statusMeta(project.status)
  const archived = project.status === 'archived'

  return (
    <Card
      className={cn(
        'min-w-0 gap-4 pt-5 pb-3 transition-[box-shadow,border-color] hover:border-primary/30 hover:shadow-md focus-within:border-primary/40',
        archived && 'bg-muted/40',
      )}
    >
      <div className="flex items-start gap-4 px-4 sm:px-5">
        <ProjectCover id={project.id} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <CardTitle className="min-w-0 text-lg">
              <Link
                to={continueHref(project,storageScope)}
                title={project.title}
                className="block truncate rounded-sm hover:text-primary focus-visible:ring-2 focus-visible:outline-none"
              >
                {project.title}
              </Link>
            </CardTitle>
            <Badge
              variant={meta.tone}
              title={meta.hint}
              className={cn('rounded-full px-2', project.status === 'writing' && 'bg-accent text-primary')}
            >
              {meta.label}
            </Badge>
          </div>
          <p className="mt-1.5 line-clamp-2 min-h-11 text-sm leading-[1.55] break-words text-muted-foreground">
            {logline}
          </p>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs tabular-nums text-muted-foreground">
            <span>{formatWords(project.word_count)}</span>
            <span aria-hidden="true">·</span>
            <span>{project.node_count} 节点</span>
            <span aria-hidden="true">·</span>
            <span>{project.shot_count} 镜</span>
          </div>
        </div>
      </div>

      <CardContent className="mt-auto space-y-3 px-4 sm:px-5">
        {project.tags.length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {project.tags.map((tag) => (
              <Badge key={tag} variant="secondary" className="max-w-full font-normal">
                <span className="truncate">{tag}</span>
              </Badge>
            ))}
          </div>
        ) : null}

        <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
          {project.last_node_title ? (
            <p className="flex min-w-0 items-center gap-1" title={project.last_node_title}>
              <Bookmark aria-hidden="true" className="size-3.5 shrink-0 text-primary" />
              <span className="shrink-0">上次写到</span>
              <span className="truncate text-foreground">{project.last_node_title}</span>
            </p>
          ) : null}
          <span className="shrink-0 tabular-nums">{formatDate(project.updated_at)} 更新</span>
        </div>

        <div className="flex flex-wrap items-center gap-1 border-t pt-3">
          <Button asChild size="sm" variant={project.last_node_id && !archived ? 'default' : 'outline'}>
            <Link to={continueHref(project,storageScope)}>
              {continueLabel(project)}
              <ArrowRight aria-hidden="true" />
            </Link>
          </Button>
          <Button asChild size="sm" variant="ghost">
            <Link to={`/projects/${project.id}/tree`}>
              <GitBranch aria-hidden="true" />
              故事树
            </Link>
          </Button>

          <div className="-mr-2 ml-auto flex items-center">
            <Button
              size="icon"
              variant="ghost"
              className="text-muted-foreground"
              disabled={isStatusPending}
              aria-label={archived ? '恢复' : '归档'}
              title={archived ? '恢复到作品库' : '归档后可随时恢复'}
              onClick={() => onStatusChange(project, archived ? 'writing' : 'archived')}
            >
              {archived ? <RotateCcw aria-hidden="true" /> : <Archive aria-hidden="true" />}
            </Button>
            <Button
              size="icon"
              variant="ghost"
              className="text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
              aria-label="删除"
              title="永久删除"
              onClick={() => onDelete(project)}
            >
              <Trash2 aria-hidden="true" />
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  )
}

function ProjectListSkeleton() {
  return (
    <div className="grid gap-4 md:grid-cols-2 min-[73rem]:grid-cols-3" aria-hidden="true">
      {[0, 1, 2].map((key) => (
        <Card key={key} className="gap-4 py-5">
          <CardHeader className="gap-2">
            <div className="h-5 w-2/3 animate-pulse rounded bg-muted" />
            <div className="h-4 w-full animate-pulse rounded bg-muted" />
            <div className="h-4 w-4/5 animate-pulse rounded bg-muted" />
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="h-4 w-1/2 animate-pulse rounded bg-muted" />
            <div className="h-8 w-24 animate-pulse rounded bg-muted" />
          </CardContent>
        </Card>
      ))}
    </div>
  )
}

function nativeSelectClass(): string {
  return 'h-9 min-w-0 max-w-36 rounded-lg border border-input bg-card px-2 text-[13px] font-medium text-foreground outline-none focus-visible:ring-[3px] focus-visible:ring-ring/40'
}

/** 作品库入口（设计说明 2.0 + 3.10）：加载、空态、新建、筛选排序、归档、删除。 */
export function ProjectListPage() {
  const navigate = useNavigate()
  const me = useMe()
  const storageScope=me.isError?null:verifiedStorageScope(me.data)
  const [status, setStatus] = useState<ProjectStatus | null>(null)
  const [tag, setTag] = useState<string | null>(null)
  const [sort, setSort] = useState<ProjectSortValue>('updated_desc')
  const [keyword, setKeyword] = useState('')
  const [query, setQuery] = useState('')
  // 输入法组词时避免每个按键都刷新整个书架。
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(keyword.trim()), 220)
    return () => window.clearTimeout(timer)
  }, [keyword])

  const [createOpen, setCreateOpen] = useState(false)
  const [projectToDelete, setProjectToDelete] = useState<ProjectListItem | null>(null)

  const filter = useMemo<ProjectListFilter>(
    () => ({
      // 选「已归档」时不需要再传 includeArchived：status 精确筛选本身就包含它。
      status: status ?? undefined,
      tag: tag ?? undefined,
      q: query || undefined,
      sort,
    }),
    [status, tag, query, sort],
  )

  const { data, isPending, isError, error, refetch, isFetching } = useProjectList(filter)
  const updateProject = useUpdateProject()

  const projects = data?.items ?? []
  const statusCounts = data?.status_counts ?? {}
  const tagCatalog = data?.tags ?? []
  const totalAll = Object.values(statusCounts).reduce((sum, value) => sum + value, 0)
  const hasFilter = status !== null || tag !== null || keyword.trim().length > 0 || Boolean(query)
  const onlyArchived = !hasFilter && totalAll > 0 && totalAll === statusCounts.archived

  function clearFilters() {
    setStatus(null)
    setTag(null)
    setKeyword('')
    setQuery('')
  }

  function handleStatusChange(project: ProjectListItem, next: ProjectStatus) {
    updateProject.mutate({
      projectId: project.id,
      payload: { status: next },
    })
  }

  return (
    <div className="min-h-full bg-background">
      <header className="border-b bg-card">
        <div className="mx-auto flex min-h-16 max-w-[1264px] flex-wrap items-center justify-between gap-2 px-4 py-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <img aria-hidden="true" alt="" src={`${BASE_PATH}favicon.svg`} className="size-8" />
            <h1 className="truncate text-lg font-semibold tracking-wide">
              {me.data?.site.site_title || '故事编织机'}
            </h1>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <ThemeToggle />
            <UserMenu />
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1264px] space-y-5 px-4 py-5 sm:px-6 sm:py-9">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-2xl font-semibold tracking-tight sm:text-[1.75rem]">作品库</h2>
          <Button className="h-10 rounded-lg" onClick={() => setCreateOpen(true)}>
            <Plus aria-hidden="true" />
            新建项目
          </Button>
        </div>

        {/* 筛选条：状态分段 + 标签 + 排序 + 关键词。状态计数用全库口径。 */}
        {data && totalAll > 0 ? (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div
              role="tablist"
              aria-label="按状态筛选"
              onKeyDown={(event) => {
                const tabs = Array.from(event.currentTarget.querySelectorAll('button'))
                const index = tabs.indexOf(event.target as HTMLButtonElement)
                if (index < 0) return
                const next = {
                  ArrowRight: (index + 1) % tabs.length,
                  ArrowLeft: (index + tabs.length - 1) % tabs.length,
                  Home: 0,
                  End: tabs.length - 1,
                }[event.key]
                if (next === undefined) return
                event.preventDefault()
                tabs[next].focus()
                tabs[next].click()
              }}
              className="flex max-w-full items-center rounded-xl border bg-card p-1 max-sm:w-full"
            >
              {[null, ...PROJECT_STATUSES].map((meta) => {
                const value = meta?.value ?? null
                const selected = status === value
                return (
                  <Button
                    key={value ?? 'all'}
                    size="sm"
                    variant="ghost"
                    className={cn(
                      'h-8 gap-1 rounded-lg px-1 text-xs text-muted-foreground max-sm:flex-1 sm:gap-1.5 sm:px-3 sm:text-sm',
                      selected && 'bg-accent font-semibold text-primary',
                    )}
                    role="tab"
                    aria-selected={selected}
                    tabIndex={selected ? 0 : -1}
                    title={meta?.hint ?? '计数包含已归档项目，列表仅显示未归档项目'}
                    onClick={() => setStatus(value)}
                  >
                    {meta?.label ?? '全部'}
                    <span className="text-xs font-normal tabular-nums max-[24rem]:sr-only">
                      {meta ? statusCounts[meta.value] ?? 0 : totalAll}
                    </span>
                  </Button>
                )
              })}
            </div>

            <div className="flex min-w-0 flex-wrap items-center gap-2 max-sm:w-full">
              <div className="relative min-w-0 max-sm:flex-[1_0_9rem] sm:w-52">
                <Search
                  aria-hidden="true"
                  className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
                />
                <Input
                  aria-label="搜索项目"
                  placeholder="搜标题、灵感或主旨"
                  className={cn('rounded-lg pl-9 shadow-none max-sm:placeholder:text-sm', keyword && 'pr-8')}
                  value={keyword}
                  onChange={(event) => setKeyword(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.nativeEvent.isComposing) return
                    if (event.key === 'Escape') {
                      setKeyword('')
                      setQuery('')
                    } else if (event.key === 'Enter') {
                      setQuery(keyword.trim())
                    }
                  }}
                />
                {keyword && (
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label="清空关键词"
                    className="absolute top-0 right-0 text-muted-foreground"
                    onClick={() => {
                      setKeyword('')
                      setQuery('')
                    }}
                  >
                    <X aria-hidden="true" />
                  </Button>
                )}
              </div>
              {tagCatalog.length > 0 ? (
                <select
                  aria-label="按标签筛选"
                  className={nativeSelectClass()}
                  value={tag ?? ''}
                  onChange={(event) => setTag(event.target.value || null)}
                >
                  <option value="">全部标签</option>
                  {tagCatalog.map((item) => (
                    <option key={item} value={item}>
                      {item}
                    </option>
                  ))}
                </select>
              ) : null}

              <select
                aria-label="排序"
                className={nativeSelectClass()}
                value={sort}
                onChange={(event) => setSort(event.target.value as ProjectSortValue)}
              >
                {PROJECT_SORTS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
        ) : null}

        {hasFilter && projects.length > 0 ? (
          <div className="flex items-center gap-3 text-sm text-muted-foreground">
            <span role="status">{isFetching ? '筛选中…' : `找到 ${projects.length} 个项目`}</span>
            <Button variant="ghost" size="sm" onClick={clearFilters}>
              <X aria-hidden="true" />
              清除筛选
            </Button>
          </div>
        ) : null}

        {updateProject.isError ? (
          <Callout tone="danger">{readableError(updateProject.error, '更新项目状态失败，请重试')}</Callout>
        ) : null}

        {isPending ? <ProjectListSkeleton /> : null}

        {isError ? (
          <Callout
            tone="danger"
            action={
              <Button variant="outline" size="sm" onClick={() => void refetch()}>
                重试
              </Button>
            }
          >
            <p className="font-medium">项目列表加载失败</p>
            <p className="mt-0.5 text-destructive/80">
              {readableError(error, '请确认后端服务正在运行')}
            </p>
          </Callout>
        ) : null}

        {!isPending && !isError && totalAll === 0 ? (
          <div className="flex flex-col items-center justify-center gap-5 rounded-2xl border bg-card px-6 py-16 text-center sm:py-24">
            <div aria-hidden="true" className="flex items-end pb-2">
              <div className="translate-x-5 translate-y-1 -rotate-12"><ProjectCover id="2" /></div>
              <div className="z-10"><ProjectCover id="0" /></div>
              <div className="-translate-x-5 translate-y-1 rotate-12"><ProjectCover id="1" /></div>
            </div>
            <div className="space-y-2">
              <p className="text-xl font-semibold">还没有项目</p>
              <p className="text-sm leading-relaxed text-muted-foreground">
                给故事取个名字，就能开始写正文、梳理大纲或探索故事分支。
              </p>
            </div>
            <Button onClick={() => setCreateOpen(true)}>
              <Plus aria-hidden="true" />
              新建项目
            </Button>
          </div>
        ) : null}

        {/* 有项目但筛选后为空：与「一个项目都没有」必须区分，否则用户会以为数据丢了。 */}
        {!isPending && !isError && totalAll > 0 && projects.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-dashed bg-card/60 px-6 py-16 text-center">
            <p className="text-base font-medium">
              {onlyArchived ? '所有项目都已归档' : '没有符合条件的项目'}
            </p>
            {onlyArchived ? (
              <Button variant="outline" size="sm" onClick={() => setStatus('archived')}>
                查看已归档项目
              </Button>
            ) : (
              <Button variant="outline" size="sm" onClick={clearFilters}>清除筛选</Button>
            )}
          </div>
        ) : null}

        {projects.length > 0 ? (
          <div
            className={cn(
              'grid gap-4 md:grid-cols-2 min-[73rem]:grid-cols-3',
              // 切换筛选时轻微变淡，避免「看起来点了没反应」。
              isFetching && !isPending && 'opacity-60 transition-opacity',
            )}
          >
            {projects.map((project) => (
              <ProjectCard
                key={project.id}
                project={project}
                storageScope={storageScope}
                onDelete={setProjectToDelete}
                onStatusChange={handleStatusChange}
                isStatusPending={updateProject.isPending}
              />
            ))}
          </div>
        ) : null}
      </main>

      <NewProjectDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        onCreated={(project, startOpening) => {
          setCreateOpen(false)
          if (startOpening) {
            navigate(`/projects/${project.id}/tree?start=opening`, { state: { startOpening: true } })
            return
          }
          navigate(`/projects/${project.id}/setup`)
        }}
      />

      <DeleteProjectDialog
        project={projectToDelete}
        onOpenChange={(open) => {
          if (!open) {
            setProjectToDelete(null)
          }
        }}
        onDeleted={() => setProjectToDelete(null)}
      />
    </div>
  )
}
