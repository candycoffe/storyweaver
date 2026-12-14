import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Loader2, RotateCcw, Search, Undo2 } from 'lucide-react'

import {
  useApplyReplace,
  usePreviewReplace,
  useReplaceBatches,
  useRevertBatch,
  useTextSearch,
} from '@/api/search'
import type {
  ReplaceBatch,
  ReplacePreviewResult,
  TextSearchHit,
} from '@/api/types'
import { TextDiffView } from '@/components/common/text-diff-view'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/callout'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PageHeader } from '@/components/ui/page-header'
import { readableError } from '@/lib/errors'

type Scope = 'path' | 'all' | 'history'

const SCOPE_LABEL: Record<Scope, string> = {
  path: '当前路径',
  all: '所有分支',
  history: '全部（含历史版本）',
}

/**
 * 全文搜索与安全替换（方案 §3.7）。
 *
 * 界面刻意分成两块而不是一个"搜索并替换"表单：
 *
 * 1. **搜索是只读的**，点结果跳到正文对应章节；
 * 2. **替换必须单独预览**，预览里逐章显示 diff，作者勾选后才写入。
 *
 * 合并成一个表单的风险是"改完才发现改错了 30 处"。方案要求「替换必须预览，
 * 避免跨版本静默改写」，所以这里把"看"和"改"做成两步，中间有一次明确的确认。
 */
export function SearchPage() {
  const { projectId = '' } = useParams()
  const [keyword, setKeyword] = useState('')
  const [scope, setScope] = useState<Scope>('path')
  const [submitted, setSubmitted] = useState('')
  const [find, setFind] = useState('')
  const [replace, setReplace] = useState('')
  const [preview, setPreview] = useState<ReplacePreviewResult | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const search = useTextSearch(projectId, {
    query: submitted,
    scope,
    includeHistory: scope === 'history',
  })
  const previewMutation = usePreviewReplace(projectId)
  const applyMutation = useApplyReplace(projectId)
  const revertMutation = useRevertBatch(projectId)
  const batches = useReplaceBatches(projectId)

  const busy = previewMutation.isPending || applyMutation.isPending || revertMutation.isPending
  const hits = search.data?.hits ?? []
  // 用查询数据本身做依赖，而不是 `?? []` 的结果：后者每次渲染都是新数组，
  // useMemo 永远重算，等于没 memo（lint 也会报 exhaustive-deps）。
  const grouped = useMemo(
    () => groupByNode(search.data?.hits ?? []),
    [search.data?.hits],
  )

  // 只有和当前关键词、范围、替换内容完全一致的预览才能被应用。
  const resetPreview = () => {
    setPreview(null)
    setSelected(new Set())
    setNotice(null)
    setError(null)
  }

  const runSearch = () => {
    const term = keyword.trim()
    if (!term || busy) return
    if (term === submitted) void search.refetch()
    else setSubmitted(term)
    if (!find) setFind(term)
    resetPreview()
  }

  const runPreview = async () => {
    if (busy) return
    resetPreview()
    if (!find.trim()) {
      setError('请先填写要被替换的文字')
      return
    }
    if (find === replace) {
      setError('替换前后相同，没有可改动的内容')
      return
    }
    const nodeIds = [...new Set(hits.map((hit) => hit.node_id))]
    if (nodeIds.length === 0) {
      setError('当前搜索结果为空，没有可替换的章节')
      return
    }
    try {
      const result = await previewMutation.mutateAsync({
        find,
        replace,
        nodeIds,
      })
      setPreview(result)
      // 默认全选：作者点"预览"说明他想改这些。
      setSelected(new Set(result.items.map((item) => item.node_id)))
      if (result.items.length === 0) {
        setNotice('这些章节里没有找到要替换的文字')
      }
    } catch (caught) {
      setError(readableError(caught, '操作失败，请重试'))
    }
  }

  const runApply = async () => {
    if (!preview || busy) return
    setError(null)
    const items = preview.items
      .filter((item) => selected.has(item.node_id))
      .map((item) => ({
        nodeId: item.node_id,
        beforeHash: item.before_hash,
        expectedHits: item.hits,
      }))
    if (items.length === 0) {
      setError('请至少勾选一章')
      return
    }
    try {
      const result = await applyMutation.mutateAsync({
        find: preview.find,
        replace: preview.replace,
        items,
      })
      const succeeded = result.items.filter((i) => i.status === 'succeeded')
      const failed = result.items.filter((i) => i.status === 'failed')
      const replaced = succeeded.reduce((sum, i) => sum + i.replaced, 0)
      setPreview(null)
      setSelected(new Set())
      if (failed.length > 0) {
        setError(
          `已改 ${succeeded.length} 章（${replaced} 处）；` +
            `第 ${succeeded.length + 1} 章起停止：${failed[0].error_message ?? '未知原因'}`,
        )
      } else {
        setNotice(`已替换 ${succeeded.length} 章，共 ${replaced} 处`)
      }
      void batches.refetch()
      void search.refetch()
    } catch (caught) {
      setError(readableError(caught, '操作失败，请重试'))
    }
  }

  const runRevert = async (batchId: string) => {
    if (busy) return
    resetPreview()
    try {
      const result = await revertMutation.mutateAsync(batchId)
      const ok = result.items.filter((i) => i.status === 'succeeded').length
      const failed = result.items.find((i) => i.status === 'failed')
      if (failed) {
        setError(`撤销到第 ${ok + 1} 章时停止：${failed.error_message ?? '未知原因'}`)
      } else {
        setNotice(`已撤销 ${ok} 章`)
      }
      void batches.refetch()
      void search.refetch()
    } catch (caught) {
      setError(readableError(caught, '操作失败，请重试'))
    }
  }

  return (
    <div className="mx-auto max-w-[1080px] space-y-4">
      <PageHeader
        title="全文搜索"
        description="搜索正文、跳转到章节，或预览并批量替换。"
      />

      <Card>
        <CardHeader>
          <CardTitle className="text-sm">搜索</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="grid grid-cols-[minmax(0,1fr)_auto] items-end gap-3 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
            <div className="min-w-0 space-y-1.5 max-sm:col-span-2">
              <Label htmlFor="search-keyword" className="text-xs">
                关键词
              </Label>
              <Input
                id="search-keyword"
                value={keyword}
                placeholder="例如：铜铃"
                disabled={busy}
                onChange={(event) => {
                  setKeyword(event.target.value)
                  if (find === submitted) setFind('')
                  setSubmitted('')
                  resetPreview()
                }}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.nativeEvent.isComposing) runSearch()
                }}
              />
            </div>
            <div className="min-w-0 space-y-1.5">
              <Label htmlFor="search-scope" className="text-xs">
                范围
              </Label>
              <select
                id="search-scope"
                className="h-9 w-full rounded-md border border-input bg-card px-2 text-sm"
                value={scope}
                disabled={busy}
                onChange={(event) => {
                  setScope(event.target.value as Scope)
                  resetPreview()
                }}
              >
                {(Object.keys(SCOPE_LABEL) as Scope[]).map((key) => (
                  <option key={key} value={key}>
                    {SCOPE_LABEL[key]}
                  </option>
                ))}
              </select>
            </div>
            <Button onClick={runSearch} disabled={!keyword.trim() || busy || search.isFetching}>
              {search.isFetching ? (
                <Loader2 className="animate-spin" />
              ) : (
                <Search />
              )}
              搜索
            </Button>
          </div>

          {search.data ? (
            <p className="text-xs text-muted-foreground">
              共 {search.data.total} 处
              {search.data.truncated ? '（只显示前 200 处，请换更具体的词）' : ''}
              ｜扫描 {search.data.scanned_nodes} 个章节
              {search.data.terms.length > 1
                ? `｜检索词：${search.data.terms.join('、')}`
                : ''}
            </p>
          ) : null}
          {search.error ? (
            <Callout tone="danger">{readableError(search.error, '搜索失败')}</Callout>
          ) : null}

          {grouped.length > 0 ? (
            <ul className="max-h-[50dvh] divide-y overflow-y-auto rounded-md border">
              {grouped.map((group) => (
                <li key={group.nodeId} className="px-3 py-2">
                  <div className="flex items-center justify-between gap-2">
                    <Link
                      to={`/projects/${projectId}/manuscript?node=${group.nodeId}`}
                      className="truncate text-sm font-medium text-primary hover:underline"
                    >
                      {group.title}
                    </Link>
                    <Badge variant="outline">{group.total} 处</Badge>
                  </div>
                  <ul className="mt-1 space-y-1">
                    {group.titleHits > 0 ? (
                      <li className="text-xs leading-relaxed text-muted-foreground">
                        <Badge variant="secondary" className="mr-1">
                          标题命中 {group.titleHits} 处
                        </Badge>
                      </li>
                    ) : null}
                    {group.excerpts.slice(0, 3).map((item, index) => (
                      <li
                        key={`${item.text}-${index}`}
                        className="text-xs leading-relaxed text-muted-foreground"
                      >
                        {item.historical ? (
                          <Badge variant="warning" className="mr-1">
                            旧版
                          </Badge>
                        ) : null}
                        <Highlighted text={item.text} needle={item.matched} />
                        {item.count > 1 ? (
                          <span className="ml-1 text-[11px] text-muted-foreground/70">
                            （同段 {item.count} 处）
                          </span>
                        ) : null}
                      </li>
                    ))}
                    {group.excerpts.length > 3 ? (
                      <li className="text-[11px] text-muted-foreground">
                        还有 {group.excerpts.length - 3} 段
                      </li>
                    ) : null}
                  </ul>
                </li>
              ))}
            </ul>
          ) : search.data && submitted ? (
            <p className="text-sm text-muted-foreground">没有找到匹配的内容。</p>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm">替换</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-xs leading-relaxed text-muted-foreground">
            仅在<span className="font-medium">搜索命中的章节</span>中替换。先预览差异，再勾选要保存的章节。每章都会保留原版本。
          </p>
          <div className="grid grid-cols-2 items-end gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]">
            <div className="min-w-0 space-y-1.5">
              <Label htmlFor="replace-find" className="text-xs">
                要替换
              </Label>
              <Input
                id="replace-find"
                value={find}
                placeholder="原文字"
                disabled={busy}
                onChange={(event) => {
                  setFind(event.target.value)
                  resetPreview()
                }}
              />
            </div>
            <div className="min-w-0 space-y-1.5">
              <Label htmlFor="replace-with" className="text-xs">
                替换为
              </Label>
              <Input
                id="replace-with"
                value={replace}
                placeholder="新文字"
                disabled={busy}
                onChange={(event) => {
                  setReplace(event.target.value)
                  resetPreview()
                }}
              />
            </div>
            <Button
              variant="outline"
              onClick={runPreview}
              className="max-sm:col-span-2"
              disabled={busy || search.isFetching || !hits.length}
            >
              {previewMutation.isPending ? <Loader2 className="animate-spin" /> : null}
              预览
            </Button>
          </div>

          {notice ? <Callout tone="success">{notice}</Callout> : null}
          {error ? <Callout tone="danger">{error}</Callout> : null}

          {preview ? (
            <fieldset disabled={busy} className="min-w-0 space-y-3">
              <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                <span>
                  共 {preview.items.length} 章、{preview.total_hits} 处
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() =>
                    setSelected(
                      selected.size === preview.items.length
                        ? new Set()
                        : new Set(preview.items.map((item) => item.node_id)),
                    )
                  }
                >
                  {selected.size === preview.items.length ? '全不选' : '全选'}
                </Button>
              </div>
              <ul className="space-y-2">
                {preview.items.map((item) => (
                  <li key={item.node_id} className="rounded-md border p-2">
                    <label className="flex cursor-pointer items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={selected.has(item.node_id)}
                        onChange={(event) => {
                          const next = new Set(selected)
                          if (event.target.checked) next.add(item.node_id)
                          else next.delete(item.node_id)
                          setSelected(next)
                        }}
                      />
                      <span className="font-medium">{item.node_title}</span>
                      <Badge variant="warning">{item.hits} 处</Badge>
                    </label>
                    {selected.has(item.node_id) ? (
                      <TextDiffView
                        before={item.content_before}
                        after={item.content_after}
                        beforeLabel="替换前"
                        afterLabel="替换后"
                        className="mt-2"
                      />
                    ) : null}
                  </li>
                ))}
              </ul>
              <div className="flex items-center gap-2">
                <Button onClick={runApply} disabled={busy || !selected.size}>
                  {applyMutation.isPending ? <Loader2 className="animate-spin" /> : null}
                  应用替换（{selected.size} 章）
                </Button>
                <Button
                  variant="ghost"
                  onClick={resetPreview}
                >
                  取消
                </Button>
              </div>
            </fieldset>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-sm">
            <RotateCcw className="size-3.5" />
            最近的替换
          </CardTitle>
        </CardHeader>
        <CardContent>
          {batches.isLoading ? (
            <p className="text-xs text-muted-foreground">加载中…</p>
          ) : (batches.data ?? []).length === 0 ? (
            <p className="text-xs text-muted-foreground">还没有进行过替换。</p>
          ) : (
            <ul className="space-y-2">
              {(batches.data ?? []).map((batch) => (
                <BatchRow
                  key={batch.batch_id}
                  batch={batch}
                  onRevert={runRevert}
                  reverting={busy}
                />
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  )
}

function BatchRow({
  batch,
  onRevert,
  reverting,
}: {
  batch: ReplaceBatch
  onRevert: (batchId: string) => void
  reverting: boolean
}) {
  const canRevert = batch.succeeded > batch.reverted
  return (
    <li className="rounded-md border px-3 py-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate text-sm">
            {batch.items.map((item) => item.node_title).join('、')}
          </p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            {batch.created_at.replace('T', ' ').slice(0, 19)}
            ｜成功 {batch.succeeded} 章
            {batch.failed > 0 ? `｜失败 ${batch.failed} 章` : ''}
            {batch.reverted > 0 ? `｜已撤销 ${batch.reverted} 章` : ''}
          </p>
        </div>
        <Button
          size="sm"
          variant="outline"
          disabled={!canRevert || reverting}
          onClick={() => onRevert(batch.batch_id)}
        >
          <Undo2 />
          {canRevert ? '撤销这批' : '已全部撤销'}
        </Button>
      </div>
    </li>
  )
}

/** 把摘录里的命中词标出来；没有命中（标题命中已单独标注）时原样返回。 */
function Highlighted({ text, needle }: { text: string; needle: string }) {
  if (!needle) return <>{text}</>
  const parts = text.split(needle)
  if (parts.length === 1) return <>{text}</>
  return (
    <>
      {parts.map((part, index) => (
        <span key={index}>
          {part}
          {index < parts.length - 1 ? (
            <mark className="rounded-sm bg-warning-soft px-0.5 text-warning-foreground">
              {needle}
            </mark>
          ) : null}
        </span>
      ))}
    </>
  )
}

interface HitGroup {
  nodeId: string
  title: string
  /** 正文命中的摘录，已按文本去重（同一段里的多处命中只显示一次）。 */
  excerpts: { text: string; matched: string; count: number; historical: boolean }[]
  /** 标题命中单独记，显示成徽标而不是列表项。 */
  titleHits: number
  /** 该章命中总数（含标题与历史版本）。 */
  total: number
}

/**
 * 按章节聚合：作者找的是"哪一章里有"，不是"哪一句在哪"。
 *
 * 去重是必要的：摘录窗口是命中点前后各 40/80 字，同一段里两处「铜铃」
 * 会得到两段**完全相同**的文字，界面上看起来像渲染出错。同一段合并成
 * 一条并标「N 处」，比原样列两遍有用得多。
 */
function groupByNode(hits: TextSearchHit[]): HitGroup[] {
  const groups = new Map<string, HitGroup>()
  for (const hit of hits) {
    let group = groups.get(hit.node_id)
    if (!group) {
      group = {
        nodeId: hit.node_id,
        title: hit.node_title || '（无标题）',
        excerpts: [],
        titleHits: 0,
        total: 0,
      }
      groups.set(hit.node_id, group)
    }
    group.total += 1
    if (hit.source_kind === 'title') {
      group.titleHits += 1
      continue
    }
    const existing = group.excerpts.find(
      (item) => item.text === hit.excerpt && item.historical === (hit.source_kind === 'revision'),
    )
    if (existing) {
      existing.count += 1
      continue
    }
    group.excerpts.push({
      text: hit.excerpt,
      matched: hit.matched,
      count: 1,
      historical: hit.source_kind === 'revision',
    })
  }
  return [...groups.values()]
}