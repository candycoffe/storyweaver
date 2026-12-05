import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Archive,
  ArrowRightLeft,
  Copy,
  Loader2,
  RotateCcw,
  ShieldAlert,
  Upload,
} from 'lucide-react'

import {
  backupDownloadUrl,
  useBackupHint,
  useInspectArchive,
  useRestoreArchive,
  type ArchiveInspect,
} from '@/api/backup'
import { ApiError } from '@/api/http'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/callout'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

/** 表名 → 人话。只列作者看得懂的；其余显示原名（审计表不需要翻译）。 */
const TABLE_LABELS: Record<string, string> = {
  projects: '项目',
  nodes: '章节节点',
  node_revisions: '历史版本',
  outline_items: '大纲',
  setting_items: '视觉设定',
  shots: '分镜',
  narrative_facts: '事实',
  character_relations: '人物关系',
  narrative_events: '伏笔',
  agent_conversations: 'Agent 会话',
  agent_runs: 'Agent 运行',
  agent_proposals: 'Agent 提案',
  agent_context_snapshots: '上下文快照',
  batch_replace_items: '批量替换记录',
  revision_pins: '钉住的版本',
}

function bytesText(value: number): string {
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${(value / (1024 * 1024)).toFixed(1)} MB`
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    const issues = error.details.issues
    if (Array.isArray(issues) && issues.length > 0) {
      const messages = issues
        .map((issue) =>
          issue && typeof issue === 'object' && 'message' in issue
            ? String((issue as { message: unknown }).message)
            : '',
        )
        .filter(Boolean)
      if (messages.length > 0) return messages.join('；')
    }
    return error.message
  }
  return error instanceof Error ? error.message : '操作失败'
}

interface BackupCardProps {
  projectId: string
  /**
   * 当前项目名；项目还没加载完时为空。
   *
   * 覆盖确认要求用户把这串字原样打一遍。如果这里先兜底成「当前项目」之类
   * 的占位文案，占位文案本身就成了确认词——照着抄一遍就能通过，确认也就
   * 失去意义了。所以宁可让覆盖按钮先不可用。
   */
  projectTitle?: string
}

/**
 * 完整备份与恢复（方案 §3.11）。
 *
 * 与页面上方的「交接包」是两件事，所以单独一张卡并显式对照：
 * 交接包给人读但不能恢复，备份能恢复但不该直接甩给外部合作者。
 * 默认「另存为新项目」——覆盖式恢复不可逆，必须走二次确认。
 */
export function BackupCard({ projectId, projectTitle }: BackupCardProps) {
  const navigate = useNavigate()
  const hint = useBackupHint(projectId)
  const inspect = useInspectArchive()
  const restore = useRestoreArchive(projectId)
  const inputRef = useRef<HTMLInputElement>(null)

  // 覆盖不可逆，确认词必须是真项目名；拿不到就只允许「另存为新项目」。
  const confirmWord = projectTitle?.trim() ?? ''

  const [file, setFile] = useState<File | null>(null)
  const [report, setReport] = useState<ArchiveInspect | null>(null)
  const [mode, setMode] = useState<'copy' | 'replace'>('copy')
  const [replaceOpen, setReplaceOpen] = useState(false)
  const [replaceConfirm, setReplaceConfirm] = useState('')
  const [restored, setRestored] = useState<{
    projectId: string
    title: string
    autoBackup: { path: string; bytes: number } | null
    queueResets: number
  } | null>(null)

  const reset = () => {
    setFile(null)
    setReport(null)
    setMode('copy')
    if (inputRef.current) inputRef.current.value = ''
  }

  const handlePick = (picked: File | null) => {
    setRestored(null)
    setReport(null)
    setFile(picked)
    if (!picked) return
    inspect.mutate(picked, { onSuccess: (data) => setReport(data) })
  }

  const runRestore = (nextMode: 'copy' | 'replace') => {
    if (!file) return
    restore.mutate(
      { file, mode: nextMode },
      {
        onSuccess: (data) => {
          setRestored({
            projectId: data.project_id,
            title: data.title,
            autoBackup: data.auto_backup
              ? { path: data.auto_backup.path, bytes: data.auto_backup.bytes }
              : null,
            queueResets: data.queue_resets.length,
          })
          reset()
        },
        onError: (error) => {
          // 保留文件与报告：用户能立刻看到是哪一条校验挂了，而不是从头再传。
          setReport((current) =>
            current
              ? {
                  ...current,
                  compatible: false,
                  issues: [
                    {
                      level: 'error',
                      code: 'RESTORE_FAILED',
                      message: errorText(error),
                      detail: {},
                    },
                    ...current.issues,
                  ],
                }
              : current,
          )
        },
      },
    )
  }

  const errors = report?.issues.filter((issue) => issue.level === 'error') ?? []
  const warnings =
    report?.issues.filter((issue) => issue.level === 'warning') ?? []
  const nonEmptyTables = report?.tables.filter((table) => table.rows > 0) ?? []
  const canRestore = Boolean(report?.compatible) && !restore.isPending

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="text-base">完整备份与恢复</CardTitle>
          <Button asChild size="sm">
            <a href={backupDownloadUrl(projectId)} download>
              <Archive aria-hidden="true" />
              下载完整备份
            </a>
          </Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {/* 两种包并存最容易混用，所以对照表直接放在卡里而不是文档里。 */}
        <div className="grid gap-2 sm:grid-cols-2">
          <div className="rounded-lg border px-3 py-2">
            <p className="flex items-center gap-1.5 text-xs font-medium">
              <ArrowRightLeft aria-hidden="true" className="size-3.5" />
              交接包（本页上方）
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              给外部出图/剪辑的人读；只有当前路径，不能恢复
            </p>
          </div>
          <div className="rounded-lg border border-primary/40 bg-primary/5 px-3 py-2">
            <p className="flex items-center gap-1.5 text-xs font-medium">
              <Archive aria-hidden="true" className="size-3.5" />
              完整备份（左上按钮）
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              含全部分支、历史版本、台账与 Agent 记录；能在本应用里恢复
            </p>
          </div>
        </div>

        {hint.data ? (
          <details className="rounded-lg border px-3 py-2">
            <summary className="cursor-pointer text-xs font-medium">
              包内具体包含什么
            </summary>
            <div className="mt-2 space-y-1.5 text-xs text-muted-foreground">
              <p>· 交接包：{hint.data.export.contents}</p>
              <p>· 完整备份：{hint.data.backup.contents}</p>
              {Object.keys(hint.data.backup.omitted_tables).length > 0 ? (
                <div className="space-y-1">
                  <p>· 备份不含：</p>
                  <ul className="space-y-0.5 pl-3">
                    {Object.entries(hint.data.backup.omitted_tables).map(
                      ([name, reason]) => (
                        <li key={name}>
                          <code className="rounded bg-muted px-1 py-0.5">{name}</code>{' '}
                          {reason}
                        </li>
                      ),
                    )}
                  </ul>
                </div>
              ) : null}
            </div>
          </details>
        ) : null}

        <div className="space-y-2 rounded-lg border border-dashed px-3 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={inspect.isPending}
              onClick={() => inputRef.current?.click()}
            >
              {inspect.isPending ? (
                <Loader2 aria-hidden="true" className="animate-spin" />
              ) : (
                <Upload aria-hidden="true" />
              )}
              选择备份包…
            </Button>
            {file ? (
              <span className="text-xs text-muted-foreground">
                {file.name}（{bytesText(file.size)}）
              </span>
            ) : (
              <span className="text-xs text-muted-foreground">
                先预览，确认无误再恢复
              </span>
            )}
            {file ? (
              <Button variant="ghost" size="sm" onClick={reset}>
                清空
              </Button>
            ) : null}
          </div>
          <input
            ref={inputRef}
            type="file"
            accept=".zip,application/zip"
            className="hidden"
            onChange={(event) => handlePick(event.target.files?.[0] ?? null)}
          />

          {inspect.isError ? (
            <Callout tone="danger">{errorText(inspect.error)}</Callout>
          ) : null}

          {report ? (
            <div className="space-y-3 rounded-md bg-muted/40 p-3">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <Badge variant={report.compatible ? 'secondary' : 'destructive'}>
                  {report.compatible ? '可以恢复' : '不能恢复'}
                </Badge>
                <span className="font-medium">{report.project_title ?? '未知项目'}</span>
                {report.exported_at ? (
                  <span className="text-xs text-muted-foreground">
                    导出于 {report.exported_at.replace('T', ' ').replace('Z', '')}
                  </span>
                ) : null}
              </div>

              <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                <span>
                  归档格式 {report.archive_version ?? '—'} · schema{' '}
                  {report.schema_version ?? '—'}
                  {report.schema_version !== null &&
                  report.schema_version < report.current_schema_version
                    ? ` → ${report.current_schema_version}（会补默认值）`
                    : ''}
                </span>
                <span>
                  参考图 {report.attachments.count} 张（
                  {bytesText(report.attachments.bytes)}）
                </span>
              </div>

              {nonEmptyTables.length > 0 ? (
                <div className="flex flex-wrap gap-1.5">
                  {nonEmptyTables.map((table) => (
                    <Badge key={table.name} variant="outline" className="text-[11px]">
                      {TABLE_LABELS[table.name] ?? table.name} {table.rows}
                    </Badge>
                  ))}
                </div>
              ) : null}

              {errors.length > 0 ? (
                <Callout tone="danger">
                  <p className="font-medium">这些检查没过，恢复会损坏项目：</p>
                  <ul className="mt-1 space-y-1 text-xs">
                    {errors.map((issue, index) => (
                      <li key={`${issue.code}-${index}`}>
                        · {issue.message}
                        <code className="ml-1 rounded bg-background/60 px-1">
                          {issue.code}
                        </code>
                      </li>
                    ))}
                  </ul>
                </Callout>
              ) : null}

              {warnings.length > 0 ? (
                <Callout tone="warning">
                  <ul className="space-y-1 text-xs">
                    {warnings.map((issue, index) => (
                      <li key={`${issue.code}-${index}`}>· {issue.message}</li>
                    ))}
                  </ul>
                </Callout>
              ) : null}

              <div className="space-y-2 border-t pt-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    size="sm"
                    disabled={!canRestore || mode !== 'copy'}
                    onClick={() => runRestore('copy')}
                  >
                    {restore.isPending && mode === 'copy' ? (
                      <Loader2 aria-hidden="true" className="animate-spin" />
                    ) : (
                      <Copy aria-hidden="true" />
                    )}
                    另存为新项目
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    // 没有真项目名就没法做「输入项目名」确认，此时只留另存副本。
                    disabled={!canRestore || confirmWord === ''}
                    title={confirmWord === '' ? '项目信息还没加载完，暂时只能另存副本' : undefined}
                    onClick={() => {
                      setReplaceConfirm('')
                      setReplaceOpen(true)
                    }}
                  >
                    <RotateCcw aria-hidden="true" />
                    覆盖当前项目
                  </Button>
                  <span className="text-xs text-muted-foreground">
                    默认另存副本，确认无误后再删旧项目
                  </span>
                </div>
                {restore.isError ? (
                  <Callout tone="danger">{errorText(restore.error)}</Callout>
                ) : null}
              </div>
            </div>
          ) : null}

          {restored ? (
            <Callout tone="success">
              <p>已恢复为「{restored.title}」。</p>
              {restored.autoBackup ? (
                // 用户点覆盖时往往正觉得「现在这版有问题」，所以退路必须
                // 明确告诉他在哪，而不是藏在一句「已自动备份」里。
                <p className="mt-1 break-all text-xs">
                  覆盖前已自动备份（{bytesText(restored.autoBackup.bytes)}）：
                  <code className="rounded bg-background/60 px-1">
                    {restored.autoBackup.path}
                  </code>
                </p>
              ) : null}
              {restored.queueResets > 0 ? (
                <p className="mt-1 text-xs">
                  有 {restored.queueResets} 条未完成的后台任务没有恢复运行状态
                  （已标为取消）；需要的话请重新触发。
                </p>
              ) : null}
              <Button
                variant="link"
                size="sm"
                className="px-1"
                onClick={() => navigate(`/projects/${restored.projectId}/setup`)}
              >
                打开恢复的项目
                <ArrowRightLeft aria-hidden="true" />
              </Button>
            </Callout>
          ) : null}
        </div>
      </CardContent>

      {/* 覆盖式恢复的二次确认：要求输入项目名，避免「点两下就没了」。 */}
      <Dialog
        open={replaceOpen}
        onOpenChange={setReplaceOpen}
        title="覆盖当前项目？"
        description={`「${confirmWord}」现有的章节、版本、台账与分镜会被备份里的内容整体替换，且无法撤销。`}
      >
        <div className="space-y-4">
          <Callout tone="danger">
            <p className="flex items-center gap-1.5 font-medium">
              <ShieldAlert aria-hidden="true" className="size-4" />
              这个操作不可逆
            </p>
            <p className="mt-1 text-xs">
              如果只是想把稿子拿回来，用「另存为新项目」更安全。
              确实要覆盖时，会先把当前状态自动备份一份，再写入备份内容。
            </p>
          </Callout>
          <div className="space-y-1.5">
            <Label htmlFor="replace-confirm">
              输入项目名 <span className="text-destructive">{confirmWord}</span> 以确认
            </Label>
            <Input
              id="replace-confirm"
              value={replaceConfirm}
              onChange={(event) => setReplaceConfirm(event.target.value)}
              placeholder={confirmWord}
              autoComplete="off"
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" onClick={() => setReplaceOpen(false)}>
              取消
            </Button>
            <Button
              variant="destructive"
              size="sm"
              disabled={
                confirmWord === '' || replaceConfirm.trim() !== confirmWord || restore.isPending
              }
              onClick={() => {
                setMode('replace')
                setReplaceOpen(false)
                runRestore('replace')
              }}
            >
              {restore.isPending ? (
                <Loader2 aria-hidden="true" className="animate-spin" />
              ) : null}
              确认覆盖
            </Button>
          </div>
        </div>
      </Dialog>
    </Card>
  )
}