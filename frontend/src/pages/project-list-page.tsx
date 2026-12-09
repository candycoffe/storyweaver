import { useMemo, useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import {
  Archive,
  ArrowRight,
  BookOpen,
  Loader2,
  Plus,
  RotateCcw,
  Search,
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
import { UserMenu } from '@/components/auth/user-menu'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/callout'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import {
  PROJECT_SORTS,
  PROJECT_STATUSES,
  statusMeta,
  type ProjectSortValue,
} from '@/lib/project-status'
import { GUIDANCES, WORK_TYPES, workTypeMeta } from '@/lib/work-type'
import { cn } from '@/lib/utils'

const createProjectSchema = z.object({
  title: z.string().trim().min(1, '请输入项目标题').max(200, '标题最多 200 字'),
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
  onCreated: (project: Project) => void
}

/** 新建项目弹窗：只填标题、灵感、主旨（设计说明 2.0）。 */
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

  const workType = useWatch({ control, name: 'workType' }) ?? ''
  const guidance = useWatch({ control, name: 'guidance' }) ?? ''
  const selectedWorkType = workTypeMeta(workType)

  function handleOpenChange(nextOpen: boolean) {
    if (!nextOpen) {
      reset()
      setSubmitError(null)
    }
    onOpenChange(nextOpen)
  }

  const onSubmit = handleSubmit(async (values) => {
    setSubmitError(null)
    try {
      const project = await createProject.mutateAsync({
        title: values.title.trim(),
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
      onCreated(project)
    } catch (error) {
      setSubmitError(readableError(error, '创建项目失败，请稍后重试'))
    }
  })

  return (
    <Dialog
      open={open}
      onOpenChange={handleOpenChange}
      title="新建项目"
      description="先给故事一个标题，灵感和主旨可以稍后再补。"
    >
      <form className="space-y-4" onSubmit={onSubmit} noValidate>
        <div className="space-y-1.5">
          <Label htmlFor="new-project-title">标题</Label>
          <Input
            id="new-project-title"
            placeholder="例如：雨夜旧书店"
            aria-invalid={errors.title ? true : undefined}
            {...register('title')}
          />
          {errors.title ? (
            <p className="text-xs text-destructive">{errors.title.message}</p>
          ) : null}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="new-project-inspiration">灵感</Label>
          <Textarea
            id="new-project-inspiration"
            placeholder="一句话灵感，例如：一个只在雨夜开门的旧书店"
            {...register('inspiration')}
          />
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="new-project-theme">主旨</Label>
          <Textarea
            id="new-project-theme"
            placeholder="想表达什么，例如：告别与重逢"
            {...register('theme')}
          />
        </div>

        {/* 3.1 起步入口：两个可选分流。都可以不选——
            方案要求「全部选项可跳过」，所以这里没有默认选中项，
            并且每个选择器都带一个显式的「先不选」。 */}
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
                variant={workType === meta.value ? 'secondary' : 'outline'}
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
              {selectedWorkType.hint}先想清
              {selectedWorkType.checklist.join(' / ')}；{selectedWorkType.nextStep}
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
                variant={guidance === meta.value ? 'secondary' : 'outline'}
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
              '不选就不提示，直接进项目设置。'}
          </p>
        </div>

        {submitError ? <Callout tone="danger">{submitError}</Callout> : null}

        <div className="flex justify-end gap-2 pt-1">
          <Button type="button" variant="outline" onClick={() => handleOpenChange(false)}>
            取消
          </Button>
          <Button type="submit" disabled={isSubmitting}>
            {isSubmitting ? <Loader2 aria-hidden="true" className="animate-spin" /> : null}
            创建并进入设置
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
function continueHref(project: ProjectListItem): string {
  if (project.last_node_id) {
    return `/projects/${project.id}/manuscript?node=${project.last_node_id}`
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
}: {
  project: ProjectListItem
  onDelete: (project: ProjectListItem) => void
  onStatusChange: (project: ProjectListItem, status: ProjectStatus) => void
  isStatusPending: boolean
}) {
  const logline = project.inspiration?.trim() || project.theme?.trim() || '暂无灵感描述'
  const meta = statusMeta(project.status)
  const archived = project.status === 'archived'

  return (
    <Card
      className={cn(
        'group relative gap-4 py-5 transition-colors hover:border-foreground/15',
        archived && 'bg-muted/30',
      )}
    >
      <CardHeader className="gap-1.5">
        <div className="flex items-start justify-between gap-2">
          <CardTitle
            className={cn('line-clamp-1 text-base tracking-tight', archived && 'text-muted-foreground')}
            title={project.title}
          >
            {project.title}
          </CardTitle>
          <Badge variant={meta.tone} title={meta.hint}>
            {meta.label}
          </Badge>
        </div>
        <CardDescription className="line-clamp-2 min-h-10 leading-6">{logline}</CardDescription>
      </CardHeader>

      <CardContent className="space-y-3.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-xs text-muted-foreground">
          <Badge variant="secondary">{project.node_count} 节点</Badge>
          <Badge variant="outline">{project.shot_count} 镜</Badge>
          {project.word_count > 0 ? (
            <span className="tabular-nums">{formatWords(project.word_count)}</span>
          ) : null}
          <span className="tabular-nums">更新于 {formatDate(project.updated_at)}</span>
        </div>

        {project.last_node_title ? (
          <p className="line-clamp-1 text-xs text-muted-foreground">
            上次写到
            <span className="mx-1 text-foreground/80">{project.last_node_title}</span>
          </p>
        ) : null}

        {project.tags.length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {project.tags.map((tag) => (
              <Badge key={tag} variant="outline" className="font-normal">
                {tag}
              </Badge>
            ))}
          </div>
        ) : null}

        <div className="flex items-center justify-between gap-2">
          <Button asChild size="sm">
            <Link to={continueHref(project)}>
              {continueLabel(project)}
              <ArrowRight aria-hidden="true" />
            </Link>
          </Button>

          <div className="flex items-center gap-0.5">
            {/* 归档与恢复是同一个按钮的两种状态，避免用户在两处找。 */}
            <Button
              size="sm"
              variant="ghost"
              className="text-muted-foreground"
              disabled={isStatusPending}
              title={archived ? '恢复到作品库' : '归档：从作品库收起，可随时恢复'}
              onClick={() =>
                onStatusChange(project, archived ? 'writing' : 'archived')
              }
            >
              {archived ? (
                <RotateCcw aria-hidden="true" />
              ) : (
                <Archive aria-hidden="true" />
              )}
              {archived ? '恢复' : '归档'}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="text-muted-foreground hover:text-destructive"
              title="永久删除"
              onClick={() => onDelete(project)}
            >
              <Trash2 aria-hidden="true" />
              删除
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  )
}

function ProjectListSkeleton() {
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3" aria-hidden="true">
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
  return 'h-8 appearance-none rounded-md border border-input bg-transparent px-2.5 pr-7 text-xs font-medium text-foreground outline-none focus-visible:ring-[3px] focus-visible:ring-ring/40'
}

/** 作品库入口（设计说明 2.0 + 3.10）：加载、空态、新建、筛选排序、归档、删除。 */
export function ProjectListPage() {
  const navigate = useNavigate()
  const me = useMe()
  const [status, setStatus] = useState<ProjectStatus | null>(null)
  const [tag, setTag] = useState<string | null>(null)
  const [sort, setSort] = useState<ProjectSortValue>('updated_desc')
  const [keyword, setKeyword] = useState('')
  const [createOpen, setCreateOpen] = useState(false)
  const [projectToDelete, setProjectToDelete] = useState<ProjectListItem | null>(null)

  const filter = useMemo<ProjectListFilter>(
    () => ({
      // 选「已归档」时不需要再传 includeArchived：status 精确筛选本身就包含它。
      status: status ?? undefined,
      tag: tag ?? undefined,
      q: keyword.trim() || undefined,
      sort,
    }),
    [status, tag, keyword, sort],
  )

  const { data, isPending, isError, error, refetch, isFetching } = useProjectList(filter)
  const updateProject = useUpdateProject()

  const projects = data?.items ?? []
  const statusCounts = data?.status_counts ?? {}
  const tagCatalog = data?.tags ?? []
  const totalAll = Object.values(statusCounts).reduce((sum, value) => sum + value, 0)
  const hasFilter = status !== null || tag !== null || keyword.trim().length > 0

  function clearFilters() {
    setStatus(null)
    setTag(null)
    setKeyword('')
  }

  function handleStatusChange(project: ProjectListItem, next: ProjectStatus) {
    updateProject.mutate({
      projectId: project.id,
      payload: { status: next },
    })
  }

  return (
    <div className="min-h-full bg-background">
      <header className="border-b bg-card/70">
        <div className="mx-auto w-full max-w-[1440px] px-4 py-7 sm:px-6 sm:py-9">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <div className="flex items-center gap-2.5">
                <span
                  aria-hidden="true"
                  className="flex size-8 items-center justify-center rounded-lg bg-primary text-primary-foreground"
                >
                  <BookOpen className="size-4" />
                </span>
                <h1 className="text-xl font-semibold tracking-tight">
                  {me.data?.site.site_title || '故事编织机'}
                </h1>
              </div>
              <p className="mt-2 text-sm text-muted-foreground">
                人机共创故事 → 视觉设定 → 分镜 → 交接文档
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <UserMenu />
              <Button onClick={() => setCreateOpen(true)}>
                <Plus aria-hidden="true" />
                新建项目
              </Button>
            </div>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1440px] space-y-4 px-4 py-6 sm:px-6 sm:py-8">
        {/* 筛选条：状态分段 + 标签 + 排序 + 关键词。状态计数用全库口径。 */}
        {data && totalAll > 0 ? (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border bg-card/60 px-3 py-2.5">
            <div
              role="tablist"
              aria-label="按状态筛选"
              className="flex flex-wrap items-center gap-1"
            >
              <Button
                size="sm"
                variant={status === null ? 'secondary' : 'ghost'}
                className="h-7 px-2.5 text-xs"
                role="tab"
                aria-selected={status === null}
                onClick={() => setStatus(null)}
              >
                全部
                <span className="tabular-nums text-muted-foreground">
                  {totalAll}
                </span>
              </Button>
              {PROJECT_STATUSES.map((meta) => {
                const count = statusCounts[meta.value] ?? 0
                const selected = status === meta.value
                return (
                  <Button
                    key={meta.value}
                    size="sm"
                    variant={selected ? 'secondary' : 'ghost'}
                    className="h-7 px-2.5 text-xs"
                    role="tab"
                    aria-selected={selected}
                    title={meta.hint}
                    onClick={() => setStatus(selected ? null : meta.value)}
                  >
                    {meta.label}
                    <span className="tabular-nums text-muted-foreground">
                      {count}
                    </span>
                  </Button>
                )
              })}
            </div>

            <div className="ml-auto flex flex-wrap items-center gap-2">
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

              <div className="relative">
                <Search
                  aria-hidden="true"
                  className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground"
                />
                <Input
                  aria-label="搜索项目"
                  placeholder="搜标题 / 灵感"
                  className="h-8 w-40 pl-7 text-xs"
                  value={keyword}
                  onChange={(event) => setKeyword(event.target.value)}
                />
              </div>

              {hasFilter ? (
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-8 px-2 text-xs text-muted-foreground"
                  onClick={clearFilters}
                >
                  <X aria-hidden="true" />
                  清除
                </Button>
              ) : null}
            </div>
          </div>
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
          <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-dashed bg-card/60 px-6 py-20 text-center">
            <span
              aria-hidden="true"
              className="flex size-12 items-center justify-center rounded-full bg-muted text-muted-foreground"
            >
              <BookOpen className="size-5" />
            </span>
            <div className="space-y-1">
              <p className="text-base font-medium">还没有项目</p>
              <p className="text-sm text-muted-foreground">
                从一个标题开始，让故事慢慢长出来。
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
            <p className="text-base font-medium">没有符合条件的项目</p>
            <p className="text-sm text-muted-foreground">
              {status === 'archived' || tag || keyword.trim()
                ? '试试放宽筛选条件，或清除筛选看全部。'
                : '换个排序或清除筛选看全部。'}
            </p>
            {hasFilter ? (
              <Button variant="outline" size="sm" onClick={clearFilters}>
                清除筛选
              </Button>
            ) : null}
          </div>
        ) : null}

        {projects.length > 0 ? (
          <div
            className={cn(
              'grid gap-4 sm:grid-cols-2 xl:grid-cols-3',
              // 切换筛选时轻微变淡，避免「看起来点了没反应」。
              isFetching && !isPending && 'opacity-60 transition-opacity',
            )}
          >
            {projects.map((project) => (
              <ProjectCard
                key={project.id}
                project={project}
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
        onCreated={(project) => {
          setCreateOpen(false)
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