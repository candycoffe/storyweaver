import { useRef, useState } from 'react'
import { FileText, Loader2, Upload } from 'lucide-react'

import { useApplyTextImport, usePreviewTextImport } from '@/api/text-import'
import type { ImportChapter } from '@/api/types'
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
  const [done, setDone] = useState<string | null>(null)

  async function handleFile(file: File | undefined) {
    if (!file) return
    setError(null)
    setDone(null)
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
      setDone(
        `已导入 ${result.node_ids.length} 章；未写历史版本、未排队台账同步——需要时在正文页手动保存一次。`,
      )
      setChapters([])
      setWarnings([])
      if (inputRef.current) inputRef.current.value = ''
    } catch (caught) {
      setError(readableError(caught, '导入失败；没有写入任何节点'))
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

        {done ? <p className="text-xs text-success-foreground">{done}</p> : null}
        {error ? <p className="text-xs text-destructive">{error}</p> : null}
      </CardContent>
    </Card>
  )
}
