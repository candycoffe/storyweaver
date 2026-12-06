import { useRef, useState } from 'react'
import { FileText, Loader2, Upload } from 'lucide-react'

import {
  useApplyTextImport,
  useImportLedgerSync,
  usePreviewTextImport,
} from '@/api/text-import'
import type { ImportApplyResult, ImportChapter } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/callout'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { readableError } from '@/lib/errors'

interface EditableChapter extends ImportChapter {
  include: boolean
}

/**
 * 外部稿件导入（方案 §3.11 后半段）。
 *
 * 两步走：先解析出章节让作者核对边界与标题，再整批落库。
 * 不做「上传即导入」——切章规则对排版很敏感，猜错一次要删一堆节点。
 */
export function TextImportCard({ projectId }: { projectId: string }) {
  const previewMutation = usePreviewTextImport(projectId)
  const applyMutation = useApplyTextImport(projectId)
  const inputRef = useRef<HTMLInputElement | null>(null)
  const [chapters, setChapters] = useState<EditableChapter[]>([])
  const [detected, setDetected] = useState('')
  const [warnings, setWarnings] = useState<string[]>([])
  const [mode, setMode] = useState<'append' | 'branch'>('append')
  const [fileName, setFileName] = useState('')
  const [error, setError] = useState<string | null>(null)
  // 导入成功后停在「要不要纳入台账」这一步：这是方案要求的显式确认点。
  const [applied, setApplied] = useState<ImportApplyResult | null>(null)
  const [syncNote, setSyncNote] = useState<string | null>(null)
  const ledgerSync = useImportLedgerSync(projectId)

  async function handleFile(file: File | undefined) {
    if (!file) return
    setError(null)
    setApplied(null)
    setSyncNote(null)
    setFileName(file.name)
    const lower = file.name.toLowerCase()
    const format = lower.endsWith('.md') ? 'md' : lower.endsWith('.txt') ? 'txt' : 'auto'
    try {
      const result = await previewMutation.mutateAsync({ file, format })
      setChapters(result.chapters.map((item) => ({ ...item, include: true })))
      setDetected(result.detected)
      setWarnings(result.warnings)
    } catch (caught) {
      setChapters([])
      setError(readableError(caught, '解析稿件失败，请确认文件编码与格式'))
    }
  }

  async function handleApply() {
    const picked = chapters.filter((item) => item.include)
    if (picked.length === 0) return
    setError(null)
    try {
      const result = await applyMutation.mutateAsync({
        chapters: picked.map((item) => ({
          title: item.title.trim(),
          content: item.content ?? '',
        })),
        mode,
      })
      setApplied(result)
      setSyncNote(null)
      setChapters([])
      setWarnings([])
      if (inputRef.current) inputRef.current.value = ''
    } catch (caught) {
      setError(readableError(caught, '导入失败；没有写入任何节点'))
    }
  }

  async function handleLedgerSync() {
    if (!applied) return
    setError(null)
    setSyncNote(null)
    try {
      const result = await ledgerSync.mutateAsync({
        nodeIds: applied.node_ids,
      })
      const skipped = result.skipped
      setSyncNote(
        skipped.length === 0
          ? `已排入 ${result.queued} 章，预计 ${result.calls} 次调用；后台会逐章提取事实与伏笔。`
          : `已排入 ${result.queued} 章；` +
              skipped
                .map((item) => `${item.title || item.node_id}：${item.reason}`)
                .join('；'),
      )
    } catch (caught) {
      setError(readableError(caught, '排队失败；没有写入任何台账数据'))
    }
  }

  const included = chapters.filter((item) => item.include).length

  return (
    <Card>
      <CardHeader>
        <CardTitle>导入外部稿件（TXT / Markdown）</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={inputRef}
            type="file"
            accept=".txt,.md,text/plain,text/markdown"
            aria-label="选择稿件文件"
            className="sr-only"
            onChange={(event) => void handleFile(event.target.files?.[0])}
          />
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={previewMutation.isPending}
            onClick={() => inputRef.current?.click()}
          >
            {previewMutation.isPending ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <Upload aria-hidden="true" />
            )}
            {previewMutation.isPending ? '解析中…' : '选择文件'}
          </Button>
          {fileName ? (
            <span className="text-xs text-muted-foreground">{fileName}</span>
          ) : null}
          {detected ? (
            <Badge variant="outline">
              切章方式：
              {detected === 'markdown_heading'
                ? 'Markdown 标题'
                : detected === 'chapter_keyword'
                  ? '章节关键字'
                  : '按空行与长度'}
            </Badge>
          ) : null}
        </div>

        {warnings.length > 0 ? (
          <Callout tone="warning">
            <ul className="space-y-1 text-xs">
              {warnings.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </Callout>
        ) : null}

        {chapters.length > 0 ? (
          <div className="space-y-2">
            <p className="text-xs text-muted-foreground">
              共 {chapters.length} 章；可改标题、也可取消勾选跳过。确认后才会写入。
            </p>
            <ul className="max-h-72 space-y-1.5 overflow-y-auto pr-1">
              {chapters.map((item, index) => (
                <li key={item.index} className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    className="mt-2"
                    aria-label={`导入第 ${item.index} 章`}
                    checked={item.include}
                    onChange={(event) =>
                      setChapters((current) =>
                        current.map((row, position) =>
                          position === index
                            ? { ...row, include: event.target.checked }
                            : row,
                        ),
                      )
                    }
                  />
                  <div className="min-w-0 flex-1 space-y-1">
                    <Input
                      aria-label={`第 ${item.index} 章标题`}
                      value={item.title}
                      maxLength={200}
                      onChange={(event) =>
                        setChapters((current) =>
                          current.map((row, position) =>
                            position === index
                              ? { ...row, title: event.target.value }
                              : row,
                          ),
                        )
                      }
                    />
                    <p className="text-xs text-muted-foreground">
                      {item.chars} 字 · {item.preview}
                      {item.truncated ? ' · 已截断' : ''}
                    </p>
                  </div>
                </li>
              ))}
            </ul>

            <div className="flex flex-wrap items-center gap-3">
              <Label className="text-xs">接到哪儿</Label>
              <label className="flex items-center gap-1 text-xs">
                <input
                  type="radio"
                  name="import-mode"
                  checked={mode === 'append'}
                  onChange={() => setMode('append')}
                />
                当前路径后面
              </label>
              <label className="flex items-center gap-1 text-xs">
                <input
                  type="radio"
                  name="import-mode"
                  checked={mode === 'branch'}
                  onChange={() => setMode('branch')}
                />
                另起一条旁支
              </label>
            </div>

            <Button
              type="button"
              size="sm"
              disabled={applyMutation.isPending || included === 0}
              onClick={() => void handleApply()}
            >
              {applyMutation.isPending ? (
                <Loader2 aria-hidden="true" className="animate-spin" />
              ) : (
                <FileText aria-hidden="true" />
              )}
              导入所选（{included}）
            </Button>
          </div>
        ) : null}

        {applied ? (
          <div className="space-y-2 rounded-md border border-warning/35 bg-warning-soft/40 px-2.5 py-2">
            <p className="text-xs leading-relaxed">
              已导入 {applied.node_ids.length} 章：
              <strong>没有写历史版本，也没有纳入台账</strong>。
            </p>
            <p className="text-xs leading-relaxed text-muted-foreground">
              纳入台账会逐章跑一次模型提取（事实 / 关系 / 伏笔），预计{' '}
              {applied.node_ids.length} 次调用；稿子长时建议分批。
              不纳入也能写，只是检索与 Agent 看不到这些章节的事实。
            </p>
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                size="sm"
                disabled={ledgerSync.isPending || Boolean(syncNote)}
                onClick={() => void handleLedgerSync()}
              >
                {ledgerSync.isPending ? (
                  <Loader2 aria-hidden="true" className="animate-spin" />
                ) : null}
                现在纳入台账（{applied.node_ids.length} 章）
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => setApplied(null)}
              >
                稍后
              </Button>
            </div>
            {syncNote ? (
              <p className="text-xs leading-relaxed">{syncNote}</p>
            ) : null}
          </div>
        ) : null}
        {error ? <p className="text-xs text-destructive">{error}</p> : null}
      </CardContent>
    </Card>
  )
}
