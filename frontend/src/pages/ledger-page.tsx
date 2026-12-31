import { useState } from 'react'
import { useUnsavedNavigationGuard } from '@/lib/unsaved-navigation'
import { Loader2, Plus, RefreshCw, Save } from 'lucide-react'
import { useParams } from 'react-router-dom'

import {
  useLedger,
  useLedgerSyncJobs,
  useResolveLedger,
  useRetryLedgerSyncJob,
  useUpdateLedger,
} from '@/api/ledger'
import { useStoryTree } from '@/api/tree'
import type {
  LedgerEvent,
  LedgerFact,
  LedgerKind,
  LedgerRelation,
  LedgerSyncJob,
} from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/callout'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PageHeader } from '@/components/ui/page-header'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { UNSYNCED_LABELS, ledgerSyncPartialHint } from '@/lib/ledger-sync'
import { cn } from '@/lib/utils'

type TabKey = LedgerKind

const TAB_META: Record<TabKey, string> = {
  fact: '事实',
  relation: '关系',
  event: '伏笔',
}

const SUBJECT_TYPES = [
  ['character', '人物'],
  ['scene', '场景'],
  ['prop', '道具'],
  ['world', '世界'],
] as const

const EVENT_KINDS = [
  ['foreshadow', '伏笔'],
  ['twist', '转折'],
  ['reveal', '揭示'],
  ['payoff', '回收'],
] as const

const EVENT_STATES = [
  ['planned', '计划'],
  ['planted', '已埋'],
  ['recovered', '已回收'],
] as const

const FILTER_OPTIONS: Record<
  TabKey,
  ReadonlyArray<readonly [string, string]>
> = {
  fact: [
    ['all', '全部'],
    ['valid', '当前有效'],
    ['inferred', '推断'],
    ['superseded', '已覆盖'],
  ],
  relation: [
    ['all', '全部'],
    ['valid', '当前有效'],
    ['facade', '演戏中'],
  ],
  event: [
    ['all', '全部'],
    ['planned', '计划'],
    ['planted', '已埋'],
    ['recovered', '已回收'],
  ],
}

interface DraftState {
  subject_type: string
  subject_name: string
  predicate: string
  value: string
  confidence: string
  evidence: string
  valid_from_node: string
  valid_to_node: string
  a_name: string
  b_name: string
  surface: string
  true_relation: string
  known_by_text: string
  facade: boolean
  kind: string
  description: string
  keywords_text: string
  related_text: string
  state: string
  planned_reveal_node: string
}

function emptyDraft(): DraftState {
  return {
    subject_type: 'character',
    subject_name: '',
    predicate: '',
    value: '',
    confidence: 'fact',
    evidence: '',
    valid_from_node: '',
    valid_to_node: '',
    a_name: '',
    b_name: '',
    surface: '',
    true_relation: '',
    known_by_text: '{"读者": true}',
    facade: false,
    kind: 'foreshadow',
    description: '',
    keywords_text: '',
    related_text: '',
    state: 'planned',
    planned_reveal_node: '',
  }
}

function factToDraft(fact: LedgerFact): DraftState {
  return {
    ...emptyDraft(),
    subject_type: fact.subject_type,
    subject_name: fact.subject_name,
    predicate: fact.predicate,
    value: fact.value,
    confidence: fact.confidence,
    evidence: fact.evidence ?? '',
    valid_from_node: fact.valid_from_node ?? '',
    valid_to_node: fact.valid_to_node ?? '',
  }
}

function relationToDraft(relation: LedgerRelation): DraftState {
  return {
    ...emptyDraft(),
    a_name: relation.a_name,
    b_name: relation.b_name,
    surface: relation.surface ?? '',
    true_relation: relation.true_relation ?? '',
    known_by_text: JSON.stringify(relation.known_by, null, 2),
    facade: relation.facade,
    evidence: relation.evidence ?? '',
    valid_from_node: relation.valid_from_node ?? '',
    valid_to_node: relation.valid_to_node ?? '',
  }
}

function eventToDraft(event: LedgerEvent): DraftState {
  return {
    ...emptyDraft(),
    kind: event.kind,
    description: event.description,
    keywords_text: event.keywords.join('、'),
    related_text: event.related.join('、'),
    state: event.state,
    planned_reveal_node: event.planned_reveal_node ?? '',
    evidence: event.evidence ?? '',
  }
}

function splitList(value: string): string[] {
  return value
    .split(/[、,，]/)
    .map((item) => item.trim())
    .filter(Boolean)
}

function searchText(
  tab: TabKey,
  entry: LedgerFact | LedgerRelation | LedgerEvent,
): string {
  if (tab === 'fact') {
    const fact = entry as LedgerFact
    return [
      fact.subject_name,
      fact.predicate,
      fact.value,
      fact.evidence ?? '',
    ].join(' ')
  }
  if (tab === 'relation') {
    const relation = entry as LedgerRelation
    return [
      relation.a_name,
      relation.b_name,
      relation.surface ?? '',
      relation.true_relation ?? '',
      relation.evidence ?? '',
    ].join(' ')
  }
  const event = entry as LedgerEvent
  return [
    event.description,
    event.keywords.join(' '),
    event.related.join(' '),
    event.evidence ?? '',
  ].join(' ')
}

function entryMeta(
  tab: TabKey,
  entry: LedgerFact | LedgerRelation | LedgerEvent,
): string {
  if (tab === 'fact') {
    const fact = entry as LedgerFact
    return `来源：${fact.source}｜创建：${fact.created_at}｜更新：${fact.updated_at}`
  }
  if (tab === 'relation') {
    const relation = entry as LedgerRelation
    return `创建：${relation.created_at}｜更新：${relation.updated_at}`
  }
  const event = entry as LedgerEvent
  return `创建：${event.created_at}｜更新：${event.updated_at}｜已评估未回收：${event.review_count} 次`
}

/** 叙事台账页：三类台账 + 手动新增/编辑/作废/回收（设计说明 2.2.2）。 */
export function LedgerPage() {
  const { projectId = '' } = useParams()
  const [showSuperseded, setShowSuperseded] = useState(false)
  const treeQuery = useStoryTree(projectId, true)
  const activeNodeId = treeQuery.data?.active_node_id ?? null
  const ledgerQuery = useLedger(
    projectId,
    activeNodeId,
    showSuperseded,
    treeQuery.isSuccess,
  )
  const syncJobsQuery = useLedgerSyncJobs(projectId)
  const retrySyncJob = useRetryLedgerSyncJob(projectId)
  const updateLedger = useUpdateLedger(projectId)
  const resolveLedger = useResolveLedger(projectId)

  const [tab, setTab] = useState<TabKey>('fact')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [draft, setDraft] = useState<DraftState>(emptyDraft())
  const [baseline, setBaseline] = useState<DraftState>(emptyDraft())
  const dirty = JSON.stringify(draft) !== JSON.stringify(baseline)
  const saving = updateLedger.isPending || resolveLedger.isPending
  useUnsavedNavigationGuard(dirty, saving, '叙事台账')
  function installDraft(next: DraftState) {
    setBaseline(next)
    setDraft(next)
  }
  function allowReplaceDraft() {
    if (saving) { window.alert('台账正在保存，请等待保存结果。'); return false }
    return !dirty || window.confirm('当前台账有未保存修改，确定放弃这些修改？')
  }
  const [isNew, setIsNew] = useState(false)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)

  const facts = ledgerQuery.data?.facts ?? []
  const relations = ledgerQuery.data?.relations ?? []
  const events = ledgerQuery.data?.events ?? []
  const counts = {
    fact: facts.length,
    relation: relations.length,
    event: events.length,
  }
  const entries =
    tab === 'fact' ? facts : tab === 'relation' ? relations : events
  const filteredEntries = entries.filter((entry) => {
    const keyword = query.trim()
    if (keyword && !searchText(tab, entry).includes(keyword)) {
      return false
    }
    if (tab === 'fact') {
      const fact = entry as LedgerFact
      if (filter === 'valid') {
        return fact.valid_at_node
      }
      if (filter === 'inferred') return fact.confidence === 'inferred'
      if (filter === 'superseded') return fact.status === 'superseded'
    } else if (tab === 'relation') {
      const relation = entry as LedgerRelation
      if (filter === 'valid') {
        return relation.valid_at_node
      }
      if (filter === 'facade') return relation.facade
    } else if (filter !== 'all') {
      return (entry as LedgerEvent).state === filter
    }
    return true
  })
  const selected = entries.find((entry) => entry.id === selectedId) ?? null
  const nodes = treeQuery.data?.nodes ?? []
  const unsyncedJobs = syncJobsQuery.data?.jobs ?? []
  const pendingReviews = ledgerQuery.data?.pending_review ?? []

  async function confirmPending(kind: LedgerKind, id: string, global: boolean) {
    if (dirty || saving) { setError('请先保存或重置当前台账的修改。'); return }
    const scope = global ? '全局（所有章节）' : '当前章节及其后续支线'
    if (!window.confirm(`你正在由作者重新认领旧台账，确认其在${scope}有效吗？原始待核记录会保留。`)) return
    setError(null)
    setMessage(null)
    try {
      await resolveLedger.mutateAsync({
        kind, id,
        action: global ? 'confirm_origin_global' : 'confirm_origin_here',
        node_id: global ? undefined : (activeNodeId ?? undefined),
      })
      setMessage('已确认生效范围，原始历史记录已保留。')
    } catch (caught) {
      setError(readableError(caught, '来源确认失败，请先核对关联章节'))
    }
  }

  async function handleRetrySyncJob(job: LedgerSyncJob) {
    setError(null)
    setMessage(null)
    try {
      await retrySyncJob.mutateAsync(job.id)
      setMessage('已重新开始同步；完成后再刷新任务状态。')
    } catch (caught) {
      setError(readableError(caught, '重试同步失败，请重试'))
    }
  }

  /** 手动补录：切到新增事实并预选该章节，作者填写内容后保存。 */
  function startManualEntry(job: LedgerSyncJob) {
    if (!switchTab('fact')) return
    setSelectedId(null)
    setIsNew(true)
    installDraft({ ...emptyDraft(), valid_from_node: job.node_id })
    setMessage(
      `已切到新增事实，并预选章节「${job.node_title ?? '本节点'}」。`,
    )
  }

  function switchTab(next: TabKey) {
    if (!allowReplaceDraft()) return false
    setTab(next)
    setSelectedId(null)
    setIsNew(false)
    installDraft(emptyDraft())
    setQuery('')
    setFilter('all')
    setError(null)
    setMessage(null)
    return true
  }

  function selectEntry(entry: LedgerFact | LedgerRelation | LedgerEvent) {
    if (!allowReplaceDraft()) return
    setSelectedId(entry.id)
    setIsNew(false)
    setError(null)
    setMessage(null)
    if (tab === 'fact') installDraft(factToDraft(entry as LedgerFact))
    else if (tab === 'relation') {
      installDraft(relationToDraft(entry as LedgerRelation))
    } else {
      installDraft(eventToDraft(entry as LedgerEvent))
    }
  }

  function startNew() {
    if (!allowReplaceDraft()) return
    setSelectedId(null)
    setIsNew(true)
    installDraft(emptyDraft())
    setError(null)
    setMessage(null)
  }

  function update<K extends keyof DraftState>(key: K, value: DraftState[K]) {
    if (!saving) setDraft((current) => ({ ...current, [key]: value }))
  }

  async function handleSave() {
    if (saving) return
    setError(null)
    setMessage(null)
    try {
      let data: Record<string, unknown>
      if (tab === 'fact') {
        if (!draft.subject_name.trim() || !draft.predicate.trim() || !draft.value.trim()) {
          throw new Error('主体、谓词、值不能为空')
        }
        data = {
          subject_type: draft.subject_type,
          subject_name: draft.subject_name.trim(),
          predicate: draft.predicate.trim(),
          value: draft.value.trim(),
          confidence: draft.confidence,
          evidence: draft.evidence.trim() || null,
          valid_from_node: draft.valid_from_node || null,
          valid_to_node: draft.valid_to_node || null,
        }
      } else if (tab === 'relation') {
        if (!draft.a_name.trim() || !draft.b_name.trim()) {
          throw new Error('关系两端人物不能为空')
        }
        const known: unknown = draft.known_by_text.trim()
          ? JSON.parse(draft.known_by_text)
          : {}
        if (!known || typeof known !== 'object' || Array.isArray(known)) {
          throw new Error('知情状态必须是 JSON 对象；值可为 true、false 或 partial（部分知情）')
        }
        data = {
          a_name: draft.a_name.trim(),
          b_name: draft.b_name.trim(),
          surface: draft.surface.trim() || null,
          true_relation: draft.true_relation.trim() || null,
          known_by: known,
          facade: draft.facade,
          evidence: draft.evidence.trim() || null,
          valid_from_node: draft.valid_from_node || null,
          valid_to_node: draft.valid_to_node || null,
        }
      } else {
        if (!draft.description.trim()) {
          throw new Error('伏笔描述不能为空')
        }
        data = {
          kind: draft.kind,
          description: draft.description.trim(),
          keywords: splitList(draft.keywords_text),
          related: splitList(draft.related_text),
          state: draft.state,
          planned_reveal_node: draft.planned_reveal_node || null,
          evidence: draft.evidence.trim() || null,
        }
      }

      await updateLedger.mutateAsync({
        kind: tab,
        id: isNew ? undefined : (selected?.id ?? undefined),
        node_id: activeNodeId ?? undefined,
        data,
      })
      setBaseline(draft)
      setMessage(isNew ? '已新增' : '已保存')
      if (isNew) {
        setIsNew(false)
        setSelectedId(null)
        installDraft(emptyDraft())
      }
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : '保存台账失败，请重试',
      )
    }
  }

  async function handleResolve(action: string) {
    if (!selected || saving) return
    if (dirty) { setError('请先保存或重置当前台账的修改。'); return }
    setError(null)
    setMessage(null)
    try {
      const reason =
        action === 'defer'
          ? window.prompt('这次评估未回收的原因？（可留空）')
          : undefined
      if (reason === null) return
      await resolveLedger.mutateAsync({
        kind: tab,
        id: selected.id,
        action,
        node_id: activeNodeId ?? undefined,
        reason,
      })
      setMessage('已更新')
    } catch (caught) {
      setError(readableError(caught, '更新台账失败，请重试'))
    }
  }

  if (ledgerQuery.isPending) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="size-4 animate-spin" />
        正在加载叙事台账…
      </div>
    )
  }

  if (ledgerQuery.isError) {
    return (
      <div className="flex min-h-48 flex-col items-center justify-center gap-3 rounded-xl border bg-card text-sm">
        <p className="text-muted-foreground">叙事台账加载失败</p>
        <Button variant="outline" size="sm" onClick={() => void ledgerQuery.refetch()}>
          <RefreshCw aria-hidden="true" />
          重试
        </Button>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="叙事台账"
        meta={<Badge variant="secondary">共 {counts.fact + counts.relation + counts.event} 条</Badge>}
        actions={
          <Button size="sm" variant="outline" onClick={startNew}>
            <Plus aria-hidden="true" />
            新增{TAB_META[tab]}
          </Button>
        }
      />

      {syncJobsQuery.isError ? (
        <Callout
          tone="warning"
          action={
            <Button
              variant="outline"
              size="sm"
              onClick={() => void syncJobsQuery.refetch()}
            >
              <RefreshCw aria-hidden="true" />
              重试
            </Button>
          }
        >
          同步状态获取失败，轮询已停止。
        </Callout>
      ) : null}

      {error ? <Callout tone="danger">{error}</Callout> : null}
      {message ? <Callout>{message}</Callout> : null}

      {pendingReviews.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">旧台账待核（{pendingReviews.length}）</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            <p className="text-sm text-muted-foreground">原始资料已保留，但历史来源不明确，不会进入写作。只有核实生效范围后才认领。</p>
            {pendingReviews.map((entry) => (
              <div key={`${entry.kind}:${entry.id}`} className="rounded-md border px-3 py-2">
                <div className="text-sm font-medium">{TAB_META[entry.kind]}｜{entry.summary}</div>
                <div className="text-xs text-muted-foreground">待核原因：{({
                  legacy_ambiguous_author_scope: '原作者条目缺失可证明的生效章节',
                  legacy_unknown_origin: '缺失历史来源',
                  legacy_unverified_manuscript: '旧正文版本无法核实',
                  legacy_invalid_reference: '关联章节不存在或不属于本项目',
                  legacy_cross_branch: '关联章节跨越支线',
                } as Record<string, string>)[entry.reason] ?? entry.reason}</div>
                {entry.can_confirm ? (
                  <div className="mt-2 flex flex-wrap gap-2">
                    <Button size="sm" variant="outline" disabled={!activeNodeId || resolveLedger.isPending}
                      onClick={() => void confirmPending(entry.kind, entry.id, false)}>确认从当前章生效</Button>
                    <Button size="sm" variant="outline" disabled={resolveLedger.isPending}
                      onClick={() => void confirmPending(entry.kind, entry.id, true)}>确认全局有效</Button>
                  </div>
                ) : <p className="text-xs text-muted-foreground">关联或历史状态有歧义，请核对后手动补录，不自动恢复。</p>}
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}

      {unsyncedJobs.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              未同步章节（{unsyncedJobs.length}）
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {unsyncedJobs.map((job) => (
              <div
                key={job.id}
                className="flex flex-wrap items-center gap-2 rounded-md border px-3 py-2"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="truncate text-sm font-medium">
                      {job.node_title ?? '未知章节'}
                    </span>
                    <Badge
                      variant={
                        job.status === 'failed' ? 'destructive' : 'outline'
                      }
                    >
                      {UNSYNCED_LABELS[job.status] ?? job.status}
                    </Badge>
                    <span className="text-xs text-muted-foreground">
                      尝试 {job.attempts} 次
                      {job.skipped > 0 ? ` · 跳过 ${job.skipped} 条` : ''}
                    </span>
                  </div>
                  {ledgerSyncPartialHint(job) ? (
                    <p className="mt-0.5 text-xs text-muted-foreground">{ledgerSyncPartialHint(job)}</p>
                  ) : null}
                  {job.last_error_message ? (
                    <p
                      className="mt-0.5 truncate text-xs text-muted-foreground"
                      title={job.last_error_message}
                    >
                      {job.last_error_code}：{job.last_error_message}
                    </p>
                  ) : null}
                </div>
                <div className="flex shrink-0 gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={retrySyncJob.isPending}
                    onClick={() => void handleRetrySyncJob(job)}
                  >
                    重试
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => startManualEntry(job)}
                  >
                    手动补录
                  </Button>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-[300px_minmax(0,1fr)]">
        <Card className="h-fit">
          <CardHeader className="space-y-3">
            <CardTitle className="text-base">台账分类</CardTitle>
            <div className="flex gap-1">
              {(Object.keys(TAB_META) as TabKey[]).map((key) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => switchTab(key)}
                  className={cn(
                    'flex-1 rounded-md border px-2 py-1.5 text-xs transition-colors',
                    tab === key ? 'border-primary bg-accent' : 'hover:bg-accent',
                  )}
                >
                  {TAB_META[key]} ({counts[key]})
                </button>
              ))}
            </div>
          </CardHeader>
          <CardContent className="space-y-2">
            <Input
              aria-label="搜索台账"
              placeholder="搜索主体、关键词、证据…"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="筛选台账"
                className="h-8 flex-1 rounded-md border bg-transparent px-2 text-xs"
                value={filter}
                onChange={(event) => setFilter(event.target.value)}
              >
                {FILTER_OPTIONS[tab].map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
              {tab !== 'event' ? (
                <label className="flex items-center gap-1 text-xs text-muted-foreground">
                  <input
                    type="checkbox"
                    checked={showSuperseded}
                    onChange={(event) =>
                      setShowSuperseded(event.target.checked)
                    }
                  />
                  含已覆盖
                </label>
              ) : null}
            </div>
            {entries.length === 0 ? (
              <p className="rounded-md border border-dashed px-3 py-6 text-center text-xs text-muted-foreground">
                暂无{TAB_META[tab]}。保存正文后会自动提取，也可以手动新增。
              </p>
            ) : filteredEntries.length === 0 ? (
              <p className="rounded-md border border-dashed px-3 py-6 text-center text-xs text-muted-foreground">
                没有符合筛选的条目。
              </p>
            ) : (
              filteredEntries.map((entry) => (
                <button
                  key={entry.id}
                  type="button"
                  onClick={() => selectEntry(entry)}
                  className={cn(
                    'w-full rounded-md border px-3 py-2 text-left transition-colors',
                    selectedId === entry.id
                      ? 'border-primary bg-accent'
                      : 'hover:bg-accent',
                  )}
                >
                  {tab === 'fact' ? (
                    <FactSummary fact={entry as LedgerFact} />
                  ) : tab === 'relation' ? (
                    <RelationSummary relation={entry as LedgerRelation} />
                  ) : (
                    <EventSummary event={entry as LedgerEvent} />
                  )}
                </button>
              ))
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              {isNew
                ? `新增${TAB_META[tab]}`
                : selected
                  ? `编辑${TAB_META[tab]}`
                  : TAB_META[tab]}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {selected ? (
              <p className="rounded-md border bg-muted/20 px-3 py-2 text-xs text-muted-foreground">
                {entryMeta(tab, selected)}
              </p>
            ) : null}
            {!selected && !isNew ? (
              <p className="rounded-md border border-dashed px-4 py-10 text-center text-sm text-muted-foreground">
                选一条查看，或点「新增」。
              </p>
            ) : tab === 'fact' ? (
              <FactForm draft={draft} update={update} nodes={nodes} />
            ) : tab === 'relation' ? (
              <RelationForm draft={draft} update={update} nodes={nodes} />
            ) : (
              <EventForm draft={draft} update={update} nodes={nodes} />
            )}

            {selected || isNew ? (
              <>
                <div className="flex flex-wrap justify-end gap-2 border-t pt-3">
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => {
                      if (selected) selectEntry(selected)
                      else startNew()
                    }}
                  >
                    重置
                  </Button>
                  <Button
                    type="button"
                    disabled={updateLedger.isPending}
                    onClick={() => void handleSave()}
                  >
                    {updateLedger.isPending ? (
                      <Loader2 className="animate-spin" aria-hidden="true" />
                    ) : (
                      <Save aria-hidden="true" />
                    )}
                    保存
                  </Button>
                </div>
                {selected ? (
                  <div className="flex flex-wrap gap-2 border-t pt-3">
                    {tab === 'event' ? (
                      <>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void handleResolve('plant')}
                        >
                          标记已埋
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void handleResolve('recover')}
                        >
                          标记回收
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void handleResolve('defer')}
                        >
                          评估未回收
                        </Button>
                      </>
                    ) : (
                      <>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void handleResolve('void')}
                        >
                          作废
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void handleResolve('restore')}
                        >
                          恢复
                        </Button>
                      </>
                    )}
                  </div>
                ) : null}
              </>
            ) : null}
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

function FactSummary({ fact }: { fact: LedgerFact }) {
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="truncate text-sm font-medium">
          {fact.subject_name} · {fact.predicate}
        </span>
        {fact.confidence === 'inferred' ? (
          <Badge variant="outline">推断</Badge>
        ) : null}
        {fact.valid_at_node ? (
          <Badge variant="secondary">{fact.status==='superseded'?'该章有效 · 后文已更新':'有效'}</Badge>
        ) : fact.status === 'superseded' ? (
          <Badge variant="secondary">已覆盖</Badge>
        ) : (
          <Badge variant="outline">当前无效</Badge>
        )}
      </div>
      <p className="truncate text-xs text-muted-foreground">{fact.value}</p>
    </div>
  )
}

function RelationSummary({ relation }: { relation: LedgerRelation }) {
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="truncate text-sm font-medium">
          {relation.a_name} → {relation.b_name}
        </span>
        {relation.facade ? <Badge>演戏中</Badge> : null}
        {relation.valid_at_node && relation.status==='superseded'?<Badge variant="secondary">该章有效 · 后文已更新</Badge>:null}
      </div>
      <p className="truncate text-xs text-muted-foreground">
        {relation.surface || '表面未填'}｜{relation.true_relation || '真实未填'}
      </p>
    </div>
  )
}

function EventSummary({ event }: { event: LedgerEvent }) {
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="truncate text-sm font-medium">{event.description}</span>
        <Badge variant="outline">
          {EVENT_KINDS.find(([value]) => value === event.kind)?.[1] ?? event.kind}
        </Badge>
        <Badge variant="secondary">
          {EVENT_STATES.find(([value]) => value === event.state)?.[1] ?? event.state}
        </Badge>
      </div>
      <p className="truncate text-xs text-muted-foreground">
        {event.keywords.join('、') || '无关键词'}
      </p>
    </div>
  )
}

interface FormProps {
  draft: DraftState
  update: <K extends keyof DraftState>(key: K, value: DraftState[K]) => void
  nodes: Array<{ id: string; title: string }>
}

function NodeSelect({
  id,
  label,
  value,
  onChange,
  nodes,
}: {
  id: string
  label: string
  value: string
  onChange: (value: string) => void
  nodes: Array<{ id: string; title: string }>
}) {
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <select
        id={id}
        className="h-9 w-full rounded-md border bg-transparent px-3 text-sm"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">不指定</option>
        {nodes.map((node) => (
          <option key={node.id} value={node.id}>
            {node.title}
          </option>
        ))}
      </select>
    </div>
  )
}

function FactForm({ draft, update, nodes }: FormProps) {
  return (
    <>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="ledger-fact-type">主体类型</Label>
          <select
            id="ledger-fact-type"
            className="h-9 w-full rounded-md border bg-transparent px-3 text-sm"
            value={draft.subject_type}
            onChange={(event) => update('subject_type', event.target.value)}
          >
            {SUBJECT_TYPES.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div className="space-y-2">
          <Label htmlFor="ledger-fact-name">主体名</Label>
          <Input
            id="ledger-fact-name"
            value={draft.subject_name}
            onChange={(event) => update('subject_name', event.target.value)}
            placeholder="林默"
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="ledger-fact-predicate">谓词</Label>
          <Input
            id="ledger-fact-predicate"
            value={draft.predicate}
            onChange={(event) => update('predicate', event.target.value)}
            placeholder="location / status / knows"
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="ledger-fact-value">值</Label>
          <Input
            id="ledger-fact-value"
            value={draft.value}
            onChange={(event) => update('value', event.target.value)}
            placeholder="旧书店"
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="ledger-fact-confidence">置信度</Label>
          <select
            id="ledger-fact-confidence"
            className="h-9 w-full rounded-md border bg-transparent px-3 text-sm"
            value={draft.confidence}
            onChange={(event) => update('confidence', event.target.value)}
          >
            <option value="fact">已确认</option>
            <option value="inferred">推断</option>
          </select>
        </div>
        <NodeSelect
          id="ledger-fact-from"
          label="自节点生效"
          value={draft.valid_from_node}
          onChange={(value) => update('valid_from_node', value)}
          nodes={nodes}
        />
        <NodeSelect
          id="ledger-fact-to"
          label="截止节点"
          value={draft.valid_to_node}
          onChange={(value) => update('valid_to_node', value)}
          nodes={nodes}
        />
      </div>
      <div className="space-y-2">
        <Label htmlFor="ledger-fact-evidence">证据（原文）</Label>
        <Textarea
          id="ledger-fact-evidence"
          rows={3}
          value={draft.evidence}
          onChange={(event) => update('evidence', event.target.value)}
        />
      </div>
    </>
  )
}

function RelationForm({ draft, update, nodes }: FormProps) {
  return (
    <>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="ledger-relation-a">人物 A</Label>
          <Input
            id="ledger-relation-a"
            value={draft.a_name}
            onChange={(event) => update('a_name', event.target.value)}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="ledger-relation-b">人物 B</Label>
          <Input
            id="ledger-relation-b"
            value={draft.b_name}
            onChange={(event) => update('b_name', event.target.value)}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="ledger-relation-surface">表面关系</Label>
          <Input
            id="ledger-relation-surface"
            value={draft.surface}
            onChange={(event) => update('surface', event.target.value)}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="ledger-relation-true">真实关系 / 动机</Label>
          <Input
            id="ledger-relation-true"
            value={draft.true_relation}
            onChange={(event) => update('true_relation', event.target.value)}
          />
        </div>
        <NodeSelect
          id="ledger-relation-from"
          label="自节点生效"
          value={draft.valid_from_node}
          onChange={(value) => update('valid_from_node', value)}
          nodes={nodes}
        />
        <NodeSelect
          id="ledger-relation-to"
          label="截止节点"
          value={draft.valid_to_node}
          onChange={(value) => update('valid_to_node', value)}
          nodes={nodes}
        />
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={draft.facade}
          onChange={(event) => update('facade', event.target.checked)}
        />
        演戏中（禁止提前暴露真实关系）
      </label>
      <div className="space-y-2">
        <Label htmlFor="ledger-relation-known">知情状态（JSON 对象）</Label>
        <Textarea
          id="ledger-relation-known"
          rows={4}
          value={draft.known_by_text}
          onChange={(event) => update('known_by_text', event.target.value)}
          placeholder={'{"读者": true, "林默": "partial", "苏眠": false}'}
        />
      </div>
      <div className="space-y-2">
        <Label htmlFor="ledger-relation-evidence">证据（原文）</Label>
        <Textarea
          id="ledger-relation-evidence"
          rows={3}
          value={draft.evidence}
          onChange={(event) => update('evidence', event.target.value)}
        />
      </div>
    </>
  )
}

function EventForm({ draft, update, nodes }: FormProps) {
  return (
    <>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="ledger-event-kind">类型</Label>
          <select
            id="ledger-event-kind"
            className="h-9 w-full rounded-md border bg-transparent px-3 text-sm"
            value={draft.kind}
            onChange={(event) => update('kind', event.target.value)}
          >
            {EVENT_KINDS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div className="space-y-2">
          <Label htmlFor="ledger-event-state">状态</Label>
          <select
            id="ledger-event-state"
            className="h-9 w-full rounded-md border bg-transparent px-3 text-sm"
            value={draft.state}
            onChange={(event) => update('state', event.target.value)}
          >
            {EVENT_STATES.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="space-y-2">
        <Label htmlFor="ledger-event-description">描述</Label>
        <Input
          id="ledger-event-description"
          value={draft.description}
          onChange={(event) => update('description', event.target.value)}
          placeholder="断剑的来历"
        />
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="ledger-event-keywords">关键词（顿号/逗号分隔）</Label>
          <Input
            id="ledger-event-keywords"
            value={draft.keywords_text}
            onChange={(event) => update('keywords_text', event.target.value)}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="ledger-event-related">关联实体</Label>
          <Input
            id="ledger-event-related"
            value={draft.related_text}
            onChange={(event) => update('related_text', event.target.value)}
          />
        </div>
      </div>
      <NodeSelect
        id="ledger-event-reveal"
        label="计划回收节点"
        value={draft.planned_reveal_node}
        onChange={(value) => update('planned_reveal_node', value)}
        nodes={nodes}
      />
      <div className="space-y-2">
        <Label htmlFor="ledger-event-evidence">证据（原文）</Label>
        <Textarea
          id="ledger-event-evidence"
          rows={3}
          value={draft.evidence}
          onChange={(event) => update('evidence', event.target.value)}
        />
      </div>
    </>
  )
}