import { useGenerationSettingsOverride } from '@/lib/generation-settings'
import { useEffect, useMemo, useState } from 'react'
import { useBlocker, Link, useParams } from 'react-router-dom'
import {
  ArrowDown,
  ArrowUp,
  LayoutTemplate,
  ListOrdered,
  Loader2,
  Plus,
  Save,
  Sparkles,
  Trash2,
} from 'lucide-react'

import { useGenerateOutline, useOutline, useSaveOutline } from '@/api/outline'
import { useProject } from '@/api/projects'
import { useStoryTree } from '@/api/tree'
import type { GenerationSettings, OutlineGeneratedItem, OutlineList } from '@/api/types'
import { HelpButton } from '@/components/help/help-button'
import { GenerationBriefDialog } from '@/components/generation/generation-brief-dialog'
import { OutlinePreviewDialog } from '@/components/outline/outline-preview-dialog'
import {
  OutlineTemplateDialog,
  TemplateNotice,
} from '@/components/outline/outline-template-dialog'
import { Badge } from '@/components/ui/badge'
import { PageHeader } from '@/components/ui/page-header'
import { Button } from '@/components/ui/button'
import { Callout, EmptyState } from '@/components/ui/callout'
import { Toast } from '@/components/ui/toast'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { findTemplate } from '@/lib/outline-templates'

const OUTLINE_ITEM_MAX_CHARS = 200
const OUTLINE_MAX_ITEMS = 60

interface DraftNode {
  id: string
  title: string
  onActivePath: boolean
}

/** 草稿行：`id` 为空表示还没保存过的新条目。 */
interface DraftRow {
  key: string
  id: string | null
  text: string
  nodes: DraftNode[]
}

function rowsFromServer(list: OutlineList): DraftRow[] {
  return list.items.map((item) => ({
    key: item.id,
    id: item.id,
    text: item.text,
    nodes: (item.nodes ?? []).map((node) => ({
      id: node.id,
      title: node.title,
      onActivePath: node.on_active_path,
    })),
  }))
}

function rowsFromGenerated(items: OutlineGeneratedItem[]): DraftRow[] {
  return items.map((item) => ({
    key: crypto.randomUUID(),
    id: null,
    text: item.text,
    nodes: (item.node_ids ?? []).map((id, index) => ({
      id,
      title: item.node_titles?.[index] ?? '',
      onActivePath: true,
    })),
  }))
}

function signature(rows: DraftRow[]): string {
  return JSON.stringify(
    rows.map((row) => [row.id, row.text.trim(), row.nodes.map((node) => node.id)]),
  )
}

/** 大纲页（设计说明 12.14）：一条大纲一句话，由多个故事树节点共同完成。 */
export function OutlinePage() {
  const { projectId = '' } = useParams()
  const outlineQuery = useOutline(projectId)
  const projectQuery = useProject(projectId)

  if (outlineQuery.isPending || projectQuery.isPending) {
    return (
      <div className="flex h-64 items-center justify-center text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="mr-2 size-4 animate-spin" />
        正在加载大纲…
      </div>
    )
  }

  if (outlineQuery.isError || projectQuery.isError || !outlineQuery.data || !projectQuery.data) {
    return (
      <div className="flex h-64 flex-col items-center justify-center gap-3 rounded-xl border bg-card text-sm">
        <p className="text-muted-foreground">
          {readableError(outlineQuery.error ?? projectQuery.error, '大纲加载失败')}
        </p>
        <Button variant="outline" size="sm" onClick={() => void outlineQuery.refetch()}>
          重试
        </Button>
      </div>
    )
  }

  return <OutlineEditor key={projectQuery.data.id} projectId={projectId} />
}

function OutlineEditor({ projectId }: { projectId: string }) {
  const generationOverride=useGenerationSettingsOverride()
  const outlineQuery = useOutline(projectId)
  const projectQuery = useProject(projectId)
  const treeQuery = useStoryTree(projectId, true)
  const saveOutline = useSaveOutline(projectId)
  const generateOutline = useGenerateOutline()

  const serverRows = useMemo(
    () => (outlineQuery.data ? rowsFromServer(outlineQuery.data) : []),
    [outlineQuery.data],
  )
  const [rows, setRows] = useState<DraftRow[]>(serverRows)
  const [draftBase, setDraftBase] = useState<string | null>((outlineQuery.data as (OutlineList & {revision?: string}) | undefined)?.revision ?? null)
  const [undo, setUndo] = useState<{rows: DraftRow[]; afterVersion: string | null} | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)
  const [briefOpen, setBriefOpen] = useState(false)
  const [templateOpen, setTemplateOpen] = useState(false)
  /** 用过哪个模板（只用于显示提示条，不落库）。 */
  const [templateUsed, setTemplateUsed] = useState<string | null>(null)
  const [preview, setPreview] = useState<{
    items: OutlineGeneratedItem[]
    warnings: string[]
    baseVersion: string | null
  } | null>(null)

  const isDirty = signature(rows) !== signature(serverRows)

  // 服务端数据变化（保存、树页改归属）且本地没有未保存修改时，同步草稿。
  // 在渲染期间按「上一次的服务端数据」对齐，避免 effect 里 setState 的级联渲染。
  const [prevServerRows, setPrevServerRows] = useState(serverRows)
  if (prevServerRows !== serverRows) {
    setPrevServerRows(serverRows)
    if (!isDirty) {
      setRows(serverRows)
      setDraftBase((outlineQuery.data as (OutlineList & {revision?: string}) | undefined)?.revision ?? null)
    }
  }

  useEffect(() => {
    if (!toast) {
      return
    }
    const timer = window.setTimeout(() => setToast(null), 3200)
    return () => window.clearTimeout(timer)
  }, [toast])

  // 未保存离开时提示（与项目设置页一致）。
  const blocker = useBlocker(isDirty)
  useEffect(() => {
    if (blocker.state !== 'blocked') {
      return
    }
    if (window.confirm('有未保存的修改，确定离开大纲页吗？')) {
      blocker.proceed()
    } else {
      blocker.reset()
    }
  }, [blocker])

  useEffect(() => {
    if (!isDirty) {
      return
    }
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', handler)
    return () => window.removeEventListener('beforeunload', handler)
  }, [isDirty])

  // 当前路径上还没有归属的节点：删条目或手动改归属后会出现在这里。
  const activePath = useMemo(
    () => new Set(treeQuery.data?.active_path ?? []),
    [treeQuery.data],
  )
  const unassignedTitles = useMemo(
    () =>
      (treeQuery.data?.nodes ?? [])
        .filter(
          (node) => activePath.has(node.id) && node.outline_item_id == null,
        )
        .map((node) => node.title),
    [treeQuery.data, activePath],
  )

  function updateRow(key: string, text: string) {
    setRows((current) =>
      current.map((row) => (row.key === key ? { ...row, text } : row)),
    )
  }

  function addRow() {
    setRows((current) => [
      ...current,
      { key: crypto.randomUUID(), id: null, text: '', nodes: [] },
    ])
  }

  function removeRow(key: string) {
    const row = rows.find((item) => item.key === key)
    if (!row) {
      return
    }
    if (
      row.nodes.length > 0 &&
      !window.confirm(
        `「${row.text.trim() || '这一条'}」下面有 ${row.nodes.length} 个节点，删除后它们会变成未归属。确定删除吗？`,
      )
    ) {
      return
    }
    setRows((current) => current.filter((item) => item.key !== key))
  }

  function moveRow(index: number, delta: -1 | 1) {
    const target = index + delta
    if (target < 0 || target >= rows.length) {
      return
    }
    setRows((current) => {
      const next = [...current]
      ;[next[index], next[target]] = [next[target], next[index]]
      return next
    })
  }

  async function handleSave() {
    setActionError(null)
    const blank = rows.findIndex((row) => !row.text.trim())
    if (blank >= 0) {
      setActionError(`第 ${blank + 1} 条内容为空；请填写或删除这一条`)
      return
    }
    try {
      const saved = await saveOutline.mutateAsync({
        baseVersion: draftBase,
        items: rows.map((row) => ({
          ...(row.id ? { id: row.id } : {}),
          text: row.text.trim(),
          node_ids: row.nodes.map((node) => node.id),
        })),
      })
      setRows(rowsFromServer(saved))
      setDraftBase((saved as OutlineList & {revision?: string}).revision ?? null)
      setUndo(null)
      // 保存成功后提示条就没有意义了：它说的是「草稿里这些是模板填的」，
      // 一旦落库，这段内容已经是作者确认过的大纲，不再是待处理的草稿。
      setTemplateUsed(null)
      setToast(`大纲已保存（${saved.total} 条）`)
    } catch (error) {
      setActionError(readableError(error, '保存大纲失败，请重试'))
    }
  }

  async function handleGenerate(settings?: GenerationSettings) {
    setBriefOpen(false)
    setActionError(null)
    try {
      const baseVersion = (outlineQuery.data as (OutlineList & {revision?: string}) | undefined)?.revision ?? null
      const result = await generateOutline.mutateAsync({ projectId, settings })
      setPreview({ items: result.items, warnings: result.warnings ?? [], baseVersion })
    } catch (error) {
      setActionError(readableError(error, '生成大纲失败，请稍后重试'))
    }
  }

  function handleApply(selected: OutlineGeneratedItem[]) {
    if (
      isDirty &&
      rows.length > 0 &&
      !window.confirm('应用后当前未保存的草稿会被替换。继续吗？')
    ) {
      return
    }
    setRows(rowsFromGenerated(selected))
    setDraftBase(preview?.baseVersion ?? draftBase)
    setPreview(null)
    setActionError(null)
  }

  async function handleAdopt(selected: OutlineGeneratedItem[]) {
    if (!preview || saveOutline.isPending || !selected.length) return
    if (isDirty && rows.length > 0 && !window.confirm('采用后当前未保存草稿会被替换；确定继续？')) return
    if (selected.some(row => !row.text.trim())) { setActionError('选中的大纲条目不能留空'); return }
    setActionError(null)
    const previous = serverRows
    try {
      const saved = await saveOutline.mutateAsync({
        baseVersion: preview.baseVersion,
        items: selected.map(item => ({ text:item.text.trim(), node_ids:item.node_ids ?? [] })),
      })
      const revision = (saved as OutlineList & {revision?: string}).revision ?? null
      setRows(rowsFromServer(saved))
      setDraftBase(revision)
      setUndo({rows:previous, afterVersion:revision})
      setTemplateUsed(null)
      setPreview(null)
      setToast('已采用并保存，支持撤销本次采用')
    } catch (error) { setActionError(readableError(error,'采用失败，预览仍保留')) }
  }

  async function undoAdoption() {
    if (!undo || saveOutline.isPending || isDirty) return
    setActionError(null)
    try {
      const saved = await saveOutline.mutateAsync({baseVersion:undo.afterVersion, items:undo.rows.map(row => ({
        text:row.text, node_ids:row.nodes.map(node=>node.id),
      }))})
      setRows(rowsFromServer(saved))
      setDraftBase((saved as OutlineList & {revision?: string}).revision ?? null)
      setUndo(null)
      setToast('已恢复采用前的大纲和章节归属')
    } catch (error) { setActionError(readableError(error, '撤销失败，大纲未覆盖')) }
  }

  /**
   * 应用模板：把条目填进草稿，不落库。
   *
   * `replace` 只在原本没有任何行时出现（见 `templateInsertMode`）。有内容时
   * 一律追加——方案验收明确要求「已有大纲/节点归属不被覆盖」，与其在界面上
   * 问「要不要覆盖」再让人误点，不如不提供这条路径。
   */
  function handleApplyTemplate(
    texts: string[],
    mode: 'replace' | 'append',
    templateId: string,
  ) {
    const next: DraftRow[] = texts.map((text) => ({
      key: crypto.randomUUID(),
      id: null,
      text,
      nodes: [],
    }))
    setRows((current) => (mode === 'append' ? [...current, ...next] : next))
    setTemplateOpen(false)
    setTemplateUsed(templateId)
    setActionError(null)
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="大纲"
        help={<HelpButton section="outline" block="outline-generate" label="大纲" />}
        meta={
          <>
            <Badge variant="secondary">{rows.length} 条</Badge>
            {undo ? <Button type="button" variant="ghost" size="sm" disabled={isDirty || saveOutline.isPending} onClick={() => void undoAdoption()}>撤销上次采用</Button> : null}
            {isDirty ? (
              <span className="text-xs text-muted-foreground">未保存</span>
            ) : null}
          </>
        }
        actions={
          rows.length === 0 ? null : (
          <>
            <Button
              type="button"
              size="sm"
              disabled={generateOutline.isPending}
              onClick={() => void handleGenerate()}
            >
              {generateOutline.isPending ? (
                <Loader2 aria-hidden="true" className="animate-spin" />
              ) : (
                <Sparkles aria-hidden="true" />
              )}
              AI 生成
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setBriefOpen(true)}>生成要求</Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setTemplateOpen(true)}
            >
              <LayoutTemplate aria-hidden="true" />
              用模板
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={rows.length >= OUTLINE_MAX_ITEMS}
              onClick={addRow}
            >
              <Plus aria-hidden="true" />
              加一条
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={!isDirty || saveOutline.isPending}
              onClick={() => void handleSave()}
            >
              {saveOutline.isPending ? (
                <Loader2 aria-hidden="true" className="animate-spin" />
              ) : (
                <Save aria-hidden="true" />
              )}
              保存
            </Button>
          </>
          )
        }
      />

      {actionError ? <Callout tone="danger">{actionError}</Callout> : null}

      {templateUsed && isDirty ? (
        <TemplateNotice
          label={findTemplate(templateUsed)?.label ?? '模板'}
          onDismiss={() => setTemplateUsed(null)}
        />
      ) : null}

      {rows.length === 0 ? (
        <EmptyState
          icon={ListOrdered}
          title="还没有大纲"
          description="让 AI 按故事事实排一遍，选个模板起骨架，或自己写第一条。"
        >
          <Button
            type="button"
            size="sm"
            disabled={generateOutline.isPending}
            onClick={() => void handleGenerate()}
          >
            <Sparkles aria-hidden="true" />
            AI 生成大纲
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => setBriefOpen(true)}>生成要求</Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => setTemplateOpen(true)}
          >
            <LayoutTemplate aria-hidden="true" />
            用模板
          </Button>
          <Button type="button" size="sm" variant="outline" onClick={addRow}>
            <Plus aria-hidden="true" />
            自己写一条
          </Button>
        </EmptyState>
      ) : (
        <ol className="space-y-2">
          {rows.map((row, index) => (
            <li key={row.key} className="rounded-lg border bg-card p-3">
              <div className="flex items-start gap-3">
                <span className="mt-2 w-5 shrink-0 text-right text-sm tabular-nums text-muted-foreground">
                  {index + 1}
                </span>
                <Textarea
                  aria-label={`第 ${index + 1} 条大纲`}
                  rows={1}
                  maxHeight="30vh"
                  maxLength={OUTLINE_ITEM_MAX_CHARS}
                  placeholder="一句话：这一段发生什么"
                  className="min-h-10 py-2"
                  value={row.text}
                  onChange={(event) => updateRow(row.key, event.target.value)}
                />
                <div className="flex shrink-0 flex-col gap-1">
                  <Button
                    type="button"
                    size="icon"
                    variant="ghost"
                    className="size-7"
                    aria-label={`上移第 ${index + 1} 条`}
                    disabled={index === 0}
                    onClick={() => moveRow(index, -1)}
                  >
                    <ArrowUp aria-hidden="true" />
                  </Button>
                  <Button
                    type="button"
                    size="icon"
                    variant="ghost"
                    className="size-7"
                    aria-label={`下移第 ${index + 1} 条`}
                    disabled={index === rows.length - 1}
                    onClick={() => moveRow(index, 1)}
                  >
                    <ArrowDown aria-hidden="true" />
                  </Button>
                  <Button
                    type="button"
                    size="icon"
                    variant="ghost"
                    className="size-7 text-destructive"
                    aria-label={`删除第 ${index + 1} 条`}
                    onClick={() => removeRow(row.key)}
                  >
                    <Trash2 aria-hidden="true" />
                  </Button>
                </div>
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-1.5 pl-8 text-xs text-muted-foreground">
                {row.nodes.length === 0 ? (
                  <span>还没写</span>
                ) : (
                  <>
                    <span>已写 {row.nodes.length} 个节点：</span>
                    {row.nodes.map((node, nodeIndex) =>
                      node.title ? (
                        <Link
                          key={`${node.id}-${nodeIndex}`}
                          to={`/projects/${projectId}/tree?node=${node.id}`}
                          className="rounded border bg-background px-1.5 py-0.5 transition-colors hover:bg-accent hover:text-accent-foreground"
                          title={
                            node.onActivePath
                              ? '跳到故事树'
                              : '不在当前路径（旧分支或候选）'
                          }
                        >
                          {node.title}
                        </Link>
                      ) : null,
                    )}
                  </>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}

      {rows.length > 0 && unassignedTitles.length > 0 ? (
        <p className="text-xs text-muted-foreground">
          当前路径上还没有归属的节点：{unassignedTitles.join('、')}
        </p>
      ) : null}

      {briefOpen ? (
        <GenerationBriefDialog
          key="outline"
          open={true}
          onOpenChange={(nextOpen) => {
            if (!nextOpen) {
              setBriefOpen(false)
            }
          }}
          title="AI 生成大纲"
          presetOptions={[]}
          initialPresets={[]}
          defaults={generationOverride ?? projectQuery.data?.generation_settings ?? null}
          isGenerating={generateOutline.isPending}
          showPresets={false}
          compact
          onGenerate={(settings) => void handleGenerate(settings)}
        />
      ) : null}

      <OutlinePreviewDialog
        open={preview !== null}
        onOpenChange={(open) => {
          if (!open) {
            setPreview(null)
          }
        }}
        current={rows.map((row) => ({
          text: row.text,
          nodeTitles: row.nodes.map((node) => node.title),
        }))}
        items={preview?.items ?? []}
        warnings={preview?.warnings ?? []}
        onApply={handleApply}
        onSave={(selected) => void handleAdopt(selected)}
        saving={saveOutline.isPending}
        error={actionError}
      />

      <OutlineTemplateDialog
        open={templateOpen}
        onOpenChange={setTemplateOpen}
        projectTitle={projectQuery.data?.title ?? ''}
        // 用已保存的条数判断追加还是替换：草稿里没保存的新行不算「已有大纲」，
        // 否则删光之后想用模板会被当成「追加到 0 条」，看起来像没反应。
        existingCount={serverRows.length}
        workType={projectQuery.data?.work_type ?? ''}
        onApply={(texts, mode, templateId) =>
          handleApplyTemplate(texts, mode, templateId)
        }
      />

      <Toast message={toast} />
    </div>
  )
}
