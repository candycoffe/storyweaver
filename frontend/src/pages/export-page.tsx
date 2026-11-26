import { useState } from 'react'
import { Download, Loader2, RefreshCw } from 'lucide-react'
import { useParams } from 'react-router-dom'

import {
  exportDownloadUrl,
  useExportCheck,
  useExportPreview,
  type ExportFormat,
} from '@/api/export'
import { HelpButton } from '@/components/help/help-button'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'

const FORMATS: { value: ExportFormat; label: string; hint: string }[] = [
  { value: 'md', label: 'Markdown', hint: '人读 / 贴豆包' },
  { value: 'json', label: 'JSON', hint: '程序读' },
  { value: 'zip', label: 'ZIP', hint: 'Markdown + JSON + 参考图' },
]

/** 导出页：完整性检查 + Markdown 预览 + md/json/zip 下载（设计说明 2.5）。 */
export function ExportPage() {
  const { projectId = '' } = useParams()
  const check = useExportCheck(projectId)
  const preview = useExportPreview(projectId)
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

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-xl font-semibold">导出</h2>
      </div>

      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <CardTitle className="text-base">导出检查</CardTitle>
            <HelpButton section="export" block="check" label="导出检查" />
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg border px-3 py-2">
              <p className="text-xs text-muted-foreground">故事圣经</p>
              <Badge variant={data.story_bible ? 'secondary' : 'outline'}>
                {data.story_bible ? '已包含' : '缺失'}
              </Badge>
            </div>
            <div className="rounded-lg border px-3 py-2">
              <p className="text-xs text-muted-foreground">设定集</p>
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
            <p className="rounded-md border border-amber-500/40 bg-amber-500/5 px-3 py-2 text-xs text-amber-700">
              {data.missing_content_nodes.length} 个节点没有正文，文档会用摘要并标注：
              {data.missing_content_nodes.join('、')}
            </p>
          ) : null}

          {data.warnings.length > 0 ? (
            <ul className="space-y-1 text-xs text-muted-foreground">
              {data.warnings.map((warning) => (
                <li key={warning}>· {warning}</li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-muted-foreground">没有阻塞项，可以导出。</p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">格式与下载</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap gap-2">
            {FORMATS.map((item) => (
              <button
                key={item.value}
                type="button"
                onClick={() => setFormat(item.value)}
                className={`rounded-md border px-3 py-2 text-left text-sm transition-colors ${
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
          <Button asChild>
            <a href={exportDownloadUrl(projectId, format)} download>
              <Download aria-hidden="true" />
              下载 .{format}
            </a>
          </Button>
        </CardContent>
      </Card>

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