import { useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm } from 'react-hook-form'
import { BookOpen, Loader2, Plus } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { z } from 'zod'

import { useCreateProject, useDeleteProject, useProjectList } from '@/api/projects'
import type { Project, ProjectListItem } from '@/api/types'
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
import { cn } from '@/lib/utils'

const createProjectSchema = z.object({
  title: z.string().trim().min(1, '请输入项目标题').max(200, '标题最多 200 字'),
  inspiration: z.string(),
  theme: z.string(),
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
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<CreateProjectValues>({
    resolver: zodResolver(createProjectSchema),
    defaultValues: { title: '', inspiration: '', theme: '' },
  })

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

/** 删除项目二次确认；级联清理由后端外键完成。 */
function DeleteProjectDialog({ project, onOpenChange, onDeleted }: DeleteProjectDialogProps) {
  const deleteProject = useDeleteProject()
  const [deleteError, setDeleteError] = useState<string | null>(null)

  function handleOpenChange(nextOpen: boolean) {
    if (!nextOpen) {
      setDeleteError(null)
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
      onDeleted(project.id)
    } catch (error) {
      setDeleteError(readableError(error, '删除失败，请稍后重试'))
    }
  }

  return (
    <Dialog
      open={project !== null}
      onOpenChange={handleOpenChange}
      title="删除项目"
      description={`将删除「${project?.title ?? ''}」及其全部节点、视觉设定和分镜，无法恢复。`}
    >
      <div className="space-y-4">
        {deleteError ? <Callout tone="danger">{deleteError}</Callout> : null}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => handleOpenChange(false)}>
            取消
          </Button>
          <Button
            type="button"
            variant="destructive"
            disabled={deleteProject.isPending}
            onClick={() => void handleDelete()}
          >
            {deleteProject.isPending ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : null}
            确认删除
          </Button>
        </div>
      </div>
    </Dialog>
  )
}

function ProjectCard({
  project,
  onDelete,
}: {
  project: ProjectListItem
  onDelete: (project: ProjectListItem) => void
}) {
  const logline = project.inspiration?.trim() || project.theme?.trim() || '暂无灵感描述'

  return (
    <Card className="group relative gap-4 py-5 transition-colors hover:border-foreground/15">
      <CardHeader className="gap-1.5">
        <CardTitle className="line-clamp-1 text-base tracking-tight" title={project.title}>
          {project.title}
        </CardTitle>
        <CardDescription className="line-clamp-2 min-h-10 leading-6">{logline}</CardDescription>
      </CardHeader>

      <CardContent className="space-y-3.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-xs text-muted-foreground">
          <Badge variant="secondary">{project.node_count} 节点</Badge>
          <Badge variant="outline">{project.shot_count} 镜</Badge>
          <span className="tabular-nums">更新于 {formatDate(project.updated_at)}</span>
        </div>

        <div className="flex items-center justify-between gap-2">
          <Button asChild size="sm">
            <Link to={`/projects/${project.id}/setup`}>打开项目</Link>
          </Button>
          <Button
            size="sm"
            variant="ghost"
            className="text-muted-foreground hover:text-destructive"
            onClick={() => onDelete(project)}
          >
            删除
          </Button>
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

/** 项目列表入口（设计说明 2.0）：加载、空态、新建、打开、删除。 */
export function ProjectListPage() {
  const navigate = useNavigate()
  const { data, isPending, isError, error, refetch } = useProjectList()
  const [createOpen, setCreateOpen] = useState(false)
  const [projectToDelete, setProjectToDelete] = useState<ProjectListItem | null>(null)

  const projects = data?.items ?? []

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
                <h1 className="text-xl font-semibold tracking-tight">故事编织机</h1>
              </div>
              <p className="mt-2 text-sm text-muted-foreground">
                人机共创故事 → 视觉设定 → 分镜 → 交接文档
              </p>
            </div>
            <Button onClick={() => setCreateOpen(true)}>
              <Plus aria-hidden="true" />
              新建项目
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1440px] space-y-4 px-4 py-6 sm:px-6 sm:py-8">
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

        {!isPending && !isError && projects.length === 0 ? (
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

        {!isPending && !isError && projects.length > 0 ? (
          <div className={cn('grid gap-4 sm:grid-cols-2 xl:grid-cols-3')}>
            {projects.map((project) => (
              <ProjectCard key={project.id} project={project} onDelete={setProjectToDelete} />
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