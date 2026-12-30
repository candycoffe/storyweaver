import { useState } from 'react'
import { Download, Loader2, RefreshCw } from 'lucide-react'
import { useParams } from 'react-router-dom'

import {
  exportDownloadUrl,
  useExportCheck,
  useExportPreview,
  type ExportFormat,
} from '@/api/export'
import { useProject } from '@/api/projects'
import { BackupCard } from '@/components/export/backup-card'
import { TextImportCard } from '@/components/export/text-import-card'
import { HelpButton } from '@/components/help/help-button'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/callout'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { PageHeader } from '@/components/ui/page-header'

const FORMATS: { value: ExportFormat; label: string; hint: string }[] = [
  { value: 'md', label: 'Markdown', hint: '阅读或粘贴到写作工具' },
  { value: 'json', label: 'JSON', hint: '导入其他程序' },
  { value: 'zip', label: '交接包 ZIP', hint: '逐镜一页 + 参考图目录' },
]

/** 交接包 v2 的目录骨架，让人知道下载下来会看到什么。 */
const HANDOFF_LAYOUT: { path: string; note: string }[] = [
  { path: 'manifest.json', note: '机器可读索引：镜数、覆盖、阻断' },
  { path: 'README.md', note: '操作顺序与贴图规则' },
  { path: 'story/story.md', note: '当前路径正文' },
  { path: 'bible/settings.md', note: '视觉设定 + 锁定词 + 三视图提示词' },
  { path: 'shots/001-<slug>.md', note: '每镜一页：8 块 + 负向 + 参考图 + 检查结果' },
  { path: 'shots/checks.json', note: '全量自动校验结果' },
  { path: 'reference-images/<LOCK-ID>/', note: '参考图原件，按锁定词分组' },
]

/** 导出页：完整性检查 + Markdown 预览 + md/json/zip 下载（设计说明 2.5）。 */
export function ExportPage() {
  const { projectId = '' } = useParams()
  const check = useExportCheck(projectId)
  const preview = useExportPreview(projectId)
  const project = useProject(projectId)
  const [format, setFormat] = useState<ExportFormat>('md')

  if (check.isPending) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="size-4 animate-spin" />
        正在检查导出内容…
      </div>
    )
  }

  if (check.isError) {
    return (
      <div className="flex min-h-48 flex-col items-center justify-center gap-3 rounded-xl border bg-card text-sm">
        <p className="text-muted-foreground">导出检查失败</p>
        <Button variant="outline" size="sm" onClick={() => void check.refetch()}>
          <RefreshCw aria-hidden="true" />
          重试
        </Button>
      </div>
    )
  }

  const data = check.data
  const counts = data.setting_counts
  const hasBlockers = data.blocking_errors.length > 0
  const downloadDisabled = hasBlockers || check.isFetching

  return (
    <div className="mx-auto max-w-[1080px] space-y-4">
      <PageHeader title="导出" />

      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <CardTitle className="text-base">导出检查</CardTitle>
            <HelpButton section="export" block="check" label="导出检查" />
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="grid gap-2 max-sm:[&>div]:flex max-sm:[&>div]:items-center max-sm:[&>div]:justify-between sm:grid-cols-3">
            <div className="rounded-lg border px-3 py-2">
              <p className="text-xs text-muted-foreground">故事圣经</p>
              <Badge variant={data.story_bible ? 'secondary' : 'outline'}>
                {data.story_bible ? '已包含' : '缺失'}
              </Badge>
            </div>
            <div className="rounded-lg border px-3 py-2">
              <p className="text-xs text-muted-foreground">视觉设定</p>
              <p className="text-sm">
                人物 {counts.character} / 场景 {counts.scene} / 道具 {counts.prop}
              </p>
            </div>
            <div className="rounded-lg border px-3 py-2">
              <p className="text-xs text-muted-foreground">分镜</p>
              <p className="text-sm">{data.shot_count} 个镜头</p>
            </div>
          </div>

          {data.missing_content_nodes.length > 0 ? (
            <Callout tone="warning">
              {data.missing_content_nodes.length} 个节点没有正文，文档会用摘要并标注：
              {data.missing_content_nodes.join('、')}
            </Callout>
          ) : null}

          {data.warnings.length > 0 ? (
            <ul className="space-y-1 text-xs text-muted-foreground">
              {data.warnings.map((warning) => (
                <li key={warning}>· {warning}</li>
              ))}
            </ul>
          ) : null}
          {!hasBlockers && !check.isFetching ? (
            <p className="text-xs text-muted-foreground">没有阻塞项。</p>
          ) : null}

          {/* 阻断项必须显式列出：只有代码（E01_COVERAGE）人看不懂，
              但也别只给一句「有 3 个问题」——要说清是哪些。 */}
          {data.blocking_errors.length > 0 ? (
            <Callout tone="danger">
              <p className="font-medium">
                导出被阻断（{data.blocking_codes.join('、')}）
              </p>
              <ul className="mt-1 space-y-1">
                {data.blocking_errors.map((message) => (
                  <li key={message}>· {message}</li>
                ))}
              </ul>
            </Callout>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">格式与下载</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="grid gap-2 sm:grid-cols-3" role="group" aria-label="导出格式">
            {FORMATS.map((item) => (
              <button
                key={item.value}
                type="button"
                onClick={() => setFormat(item.value)}
                aria-pressed={format === item.value}
                className={`rounded-lg border px-3 py-2 text-left text-sm transition-colors max-sm:flex max-sm:flex-wrap max-sm:items-center max-sm:justify-between sm:space-y-1 ${
                  format === item.value
                    ? 'border-primary bg-primary text-primary-foreground'
                    : 'hover:bg-accent'
                }`}
              >
                <span className="block font-medium">{item.label}</span>
                <span
                  className={`block text-xs ${
                    format === item.value
                      ? 'text-primary-foreground/80'
                      : 'text-muted-foreground'
                  }`}
                >
                  {item.hint}
                </span>
              </button>
            ))}
          </div>
          {downloadDisabled ? (
            <>
              <Button disabled className="max-sm:w-full">
                <Download aria-hidden="true" />
                下载 .{format}
              </Button>
              <p role="status" className="text-xs text-muted-foreground">
                {hasBlockers ? '请先修复上述阻断项再下载。' : '正在重新检查导出内容…'}
              </p>
            </>
          ) : (
            <Button asChild className="max-sm:w-full">
              <a href={exportDownloadUrl(projectId, format)} download>
                <Download aria-hidden="true" />
                下载 .{format}
              </a>
            </Button>
          )}
          <details className="border-t pt-3 text-sm">
            <summary className="cursor-pointer font-medium text-primary">交接包里有什么</summary>
            <ul className="mt-3 space-y-2 text-xs">
              {HANDOFF_LAYOUT.map((entry) => (
                <li key={entry.path} className="flex flex-wrap items-center gap-2">
                  <code className="rounded bg-muted px-1.5 py-0.5 break-all">{entry.path}</code>
                  <span className="text-muted-foreground">{entry.note}</span>
                </li>
              ))}
            </ul>
          </details>
        </CardContent>
      </Card>

      {/* 项目名没加载完时传空串：覆盖确认需要一个真实的名字，不能拿占位文案顶替。 */}
      <BackupCard projectId={projectId} projectTitle={project.data?.title} />

      {/* §3.11 后半段：外部稿件导入。与备份恢复分开摆——一个是「把作品搬回来」，
          一个是「把外面的稿子接进来」，混在一起最容易拿错。 */}
      <TextImportCard projectId={projectId} />

      <Card>
        <CardHeader>
          <div className="flex items-center justify-between gap-2">
            <CardTitle className="text-base">Markdown 预览</CardTitle>
            <Button
              variant="outline"
              size="sm"
              disabled={preview.isFetching}
              onClick={() => void preview.refetch()}
            >
              {preview.isFetching ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : (
                <RefreshCw aria-hidden="true" />
              )}
              刷新预览
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          {preview.isPending ? (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 aria-hidden="true" className="size-4 animate-spin" />
              正在生成预览…
            </div>
          ) : preview.isError ? (
            <p className="text-sm text-destructive">Markdown 预览失败</p>
          ) : (
            <pre className="max-h-[600px] overflow-auto whitespace-pre-wrap rounded-md bg-muted p-4 text-xs leading-relaxed">
              {preview.data}
            </pre>
          )}
        </CardContent>
      </Card>
    </div>
  )
}