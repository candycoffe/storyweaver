import { useEffect, useMemo, useState } from 'react'
import {
  ArrowRight,
  Bot,
  CircleStop,
  FileText,
  History,
  Loader2,
  MessageSquareText,
  Plus,
  RefreshCw,
  Send,
  SlidersHorizontal,
  X,
} from 'lucide-react'
import { useSearchParams } from 'react-router-dom'

import {
  useAgentConversation,
  useAgentConversations,
  useAgentRun,
  useApplyAgentProposal,
  useCancelAgentRun,
  useContinueAgentRun,
  useCreateAgentConversation,
  useEnsureAgentConversation,
  useProjectHandoffs,
  useRejectAgentProposal,
  useResumeAgentRun,
  useStartAgentTurn,
} from '@/api/agent'
import { ApiError } from '@/api/http'
import { useStoryTree } from '@/api/tree'
import type { AgentRun } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

import { AgentHandoffDialog } from './agent-handoff-dialog'
import { ConversationHistory } from './conversation-history'
import { ContextSnapshotToggle } from './context-snapshot-panel'
import { SnapshotDiffToggle } from './snapshot-diff-panel'
import { ProposalCard } from './proposal-card'
import { RunTimeline } from './run-timeline'

const runStatusLabel: Record<string, string> = {
  queued: '排队中',
  running: '执行中',
  waiting_for_user: '等待回答',
  completed: '已完成',
  partial: '部分完成',
  failed: '失败',
  cancelled: '已取消',
}

function makeKey() {
  return crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`
}

/**
 * 可在启动前排除的来源块。`id` 必须与后端装配出的块 id 一致——这些值
 * 会被当作 author_excludes 传给后端，匹配不上就等于没排除。
 */
const EXCLUDABLE_SOURCES = [
  { id: 'adjacent_chapters', label: '前几章全文' },
  { id: 'generation_settings', label: '生成设置' },
  { id: 'outline', label: '本章大纲' },
  { id: 'style_contract', label: '文风合同' },
] as const

const agentRunStorageKey = (projectId: string) => `storyweaver:agent-run:${projectId}`
const agentConversationStorageKey = (projectId: string) =>
  `storyweaver:agent-conversation:${projectId}`

export function AgentPanel({
  projectId,
  open,
  onOpenChange,
}: {
  projectId: string
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const tree = useStoryTree(projectId, true)
  const conversations = useAgentConversations(projectId)
  const ensureConversation = useEnsureAgentConversation(projectId)
  const createConversation = useCreateAgentConversation(projectId)
  const startTurn = useStartAgentTurn(projectId)
  const cancelRun = useCancelAgentRun(projectId)
  const resumeRun = useResumeAgentRun(projectId)
  const continueRun = useContinueAgentRun(projectId)
  const applyProposalMutation = useApplyAgentProposal(projectId)
  const rejectProposalMutation = useRejectAgentProposal(projectId)
  const [searchParams] = useSearchParams()
  const [goal, setGoal] = useState('')
  const [clarification, setClarification] = useState('')
  const [historyOpen, setHistoryOpen] = useState(false)
  const [handoffOpen, setHandoffOpen] = useState(false)
  const [conversationId, setConversationId] = useState<string | null>(() =>
    window.localStorage.getItem(agentConversationStorageKey(projectId)),
  )
  const [runId, setRunId] = useState<string | null>(() =>
    window.localStorage.getItem(agentRunStorageKey(projectId)),
  )
  const [error, setError] = useState<string | null>(null)
  // 本次 Run 的上下文策略：作者主动排除的来源与检索范围（方案 §4.3 / C1）。
  const [excludedSources, setExcludedSources] = useState<string[]>([])
  // C1：固定的来源在预算裁剪时保住内容（仍受来源硬过滤约束）。
  const [pinnedSources, setPinnedSources] = useState<string[]>([])
  const [scope, setScope] = useState('target_path')
  // C3：引用哪一轮的交接单（同一对话里通常就是上一轮）。
  const [handoffRunId, setHandoffRunId] = useState('')
  const handoffs = useProjectHandoffs(projectId)
  const routeNodeId = searchParams.get('node') || tree.data?.active_node_id || ''
  const [targetNodeId, setTargetNodeId] = useState(routeNodeId)
  const selectableNodes = useMemo(
    () => (tree.data?.nodes ?? []).filter((node) => !node.is_placeholder),
    [tree.data?.nodes],
  )
  const conversationItems = conversations.data?.items
  const conversationListReady =
    conversations.isSuccess && !conversations.isFetching
  const conversationIsKnown =
    conversationItems?.some((item) => item.id === conversationId) ?? false
  const conversationIsJustCreated =
    !conversationId || createConversation.data?.id === conversationId
  const effectiveConversationId =
    conversationId &&
    (!conversationListReady || conversationIsKnown || conversationIsJustCreated)
      ? conversationId
      : conversationItems?.[0]?.id ?? null
  const effectiveTargetNodeId = selectableNodes.some(
    (node) => node.id === targetNodeId,
  )
    ? targetNodeId
    : routeNodeId || selectableNodes[0]?.id || ''
  const conversationQuery = useAgentConversation(
    projectId,
    effectiveConversationId,
  )
  const runQuery = useAgentRun(projectId, runId)
  const run = runQuery.data
  const visibleRun =
    run && run.conversation_id === effectiveConversationId ? run : undefined
  const currentNode = selectableNodes.find(
    (node) => node.id === effectiveTargetNodeId,
  )
  const busy =
    startTurn.isPending ||
    ensureConversation.isPending ||
    createConversation.isPending
  const active = Boolean(
    visibleRun && ['queued', 'running'].includes(visibleRun.status),
  )

  useEffect(() => {
    if (effectiveConversationId) {
      window.localStorage.setItem(
        agentConversationStorageKey(projectId),
        effectiveConversationId,
      )
    } else {
      window.localStorage.removeItem(agentConversationStorageKey(projectId))
    }
  }, [effectiveConversationId, projectId])

  useEffect(() => {
    if (visibleRun) {
      // Persist the latest visible run so a refresh can resume polling.
      window.localStorage.setItem(agentRunStorageKey(projectId), visibleRun.id)
    } else if (runQuery.isSuccess && runId) {
      // 恢复的 Run 属于其他对话时，清除无效恢复指针。
      window.localStorage.removeItem(agentRunStorageKey(projectId))
    }
  }, [projectId, runId, runQuery.isSuccess, visibleRun])

  const submit = async () => {
    const text = goal.trim()
    if (!text) return
    setError(null)
    try {
      const conversation = effectiveConversationId
        ? { id: effectiveConversationId }
        : await ensureConversation.mutateAsync()
      setConversationId(conversation.id)
      const turn = await startTurn.mutateAsync({
        conversationId: conversation.id,
        goal: text,
        nodeId: effectiveTargetNodeId || undefined,
        idempotencyKey: makeKey(),
        authorExcludes: excludedSources,
        authorPins: pinnedSources,
        scope,
        handoffRunId: handoffRunId || undefined,
      })
      setRunId(turn.run_id)
      setGoal('')
      // 排除与交接都只对本次生效，启动后清空，避免误以为会延续。
      setExcludedSources([])
      setPinnedSources([])
      setScope('target_path')
      setHandoffRunId('')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '任务未能启动')
    }
  }

  const startConversation = async () => {
    setError(null)
    try {
      const created = await createConversation.mutateAsync()
      setConversationId(created.id)
      setRunId(null)
      window.localStorage.removeItem(agentRunStorageKey(projectId))
      setGoal('')
      setHistoryOpen(true)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '无法新建对话')
    }
  }

  const answer = async () => {
    if (!visibleRun || !clarification.trim()) return
    setError(null)
    try {
      await continueRun.mutateAsync({
        runId: visibleRun.id,
        message: clarification.trim(),
      })
      setClarification('')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '回答未能提交')
    }
  }

  const applyProposal = async (proposalId: string) => {
    setError(null)
    try {
      await applyProposalMutation.mutateAsync(proposalId)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '无法应用正文提案')
    }
  }

  const rejectProposal = async (proposalId: string) => {
    setError(null)
    try {
      await rejectProposalMutation.mutateAsync(proposalId)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '无法拒绝正文提案')
    }
  }

  return (
    <aside
      className={cn(
        'fixed inset-y-0 right-0 z-40 flex w-full max-w-[28rem] flex-col border-l bg-card transition-transform duration-200',
        open ? 'translate-x-0 shadow-2xl' : 'pointer-events-none translate-x-full',
      )}
      aria-label="创作 Agent"
      aria-hidden={!open}
      inert={!open}
    >
      <div className="flex items-center gap-2 border-b px-4 py-3">
        <span className="flex size-8 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Bot className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold">创作 Agent</h2>
          <p className="truncate text-[11px] text-muted-foreground">
            {currentNode ? `当前目标：${currentNode.title}` : '围绕整部作品执行创作任务'}
          </p>
        </div>
        <Button
          variant={historyOpen ? 'secondary' : 'ghost'}
          size="icon"
          onClick={() => setHistoryOpen((value) => !value)}
          aria-label="打开持久对话历史"
          title="持久对话历史"
        >
          <History />
        </Button>
        <Button
          variant="ghost"
          size="icon"
          onClick={() => void startConversation()}
          disabled={busy}
          aria-label="新建 Agent 对话"
          title="新建对话"
        >
          <Plus />
        </Button>
        <Button
          variant="ghost"
          size="icon"
          onClick={() => onOpenChange(false)}
          aria-label="关闭 Agent 面板"
        >
          <X />
        </Button>
      </div>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4">
        {historyOpen ? (
          <ConversationHistory
            conversations={conversations.data?.items ?? []}
            selectedId={effectiveConversationId}
            detail={conversationQuery.data}
            currentRunId={visibleRun?.id ?? null}
            loading={conversations.isLoading || conversationQuery.isLoading}
            onSelectConversation={(nextConversationId) => {
              setConversationId(nextConversationId)
              setRunId(null)
              window.localStorage.removeItem(agentRunStorageKey(projectId))
              setError(null)
            }}
            onSelectRun={(nextRunId) => {
              setRunId(nextRunId)
              setError(null)
            }}
          />
        ) : null}
        {!visibleRun ? (
          <div className="space-y-3">
            <div className="rounded-xl border bg-muted/20 p-3">
              <p className="flex items-center gap-2 text-sm font-medium">
                <MessageSquareText className="size-4 text-primary" />
                直接说出你想完成的创作目标
              </p>
              <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground">
                Agent 会先查项目状态，再生成、检查和修订。正式正文只有在你确认提案后才会保存。
              </p>
            </div>
            <label className="block space-y-1.5">
              <span className="text-xs font-medium">目标章节或分支</span>
              <select
                value={effectiveTargetNodeId}
                onChange={(event) => setTargetNodeId(event.target.value)}
                className="h-9 w-full rounded-md border bg-card px-2 text-xs"
                disabled={selectableNodes.length === 0}
              >
                {selectableNodes.length === 0 ? (
                  <option value="">项目中还没有可选章节</option>
                ) : null}
                {selectableNodes.map((node) => (
                  <option key={node.id} value={node.id}>
                    {node.title}
                    {node.id === tree.data?.active_node_id ? '（当前路径）' : '（其他分支）'}
                  </option>
                ))}
              </select>
            </label>
            <Textarea
              value={goal}
              onChange={(event) => setGoal(event.target.value)}
              placeholder="例如：按当前大纲续写第一章，约 1500 字，保留铜铃线索，不要提前揭示来客身份。"
              className="min-h-36"
              disabled={busy}
            />
            {(handoffs.data?.items ?? []).length > 0 ? (
              <label className="block space-y-1.5">
                <span className="text-xs font-medium">引用上一轮交接（可选）</span>
                <select
                  aria-label="引用上一轮交接"
                  value={handoffRunId}
                  onChange={(event) => setHandoffRunId(event.target.value)}
                  className="h-9 w-full rounded-md border bg-card px-2 text-xs"
                  disabled={busy}
                >
                  <option value="">不引用</option>
                  {(handoffs.data?.items ?? []).map((item) => (
                    <option key={item.run_id} value={item.run_id}>
                      {item.goal.slice(0, 24)}
                      {item.stale ? '（来源已变）' : ''}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
            <details className="rounded-md border bg-muted/20 px-3 py-2">
              <summary className="flex cursor-pointer items-center gap-1.5 text-xs font-medium">
                <SlidersHorizontal className="size-3.5" />
                本次读取范围
                {excludedSources.length > 0 || scope !== 'target_path' ? (
                  <Badge variant="secondary" className="font-normal">
                    已调整
                  </Badge>
                ) : null}
              </summary>
              <div className="mt-2 space-y-2">
                <div className="space-y-1">
                  <p className="text-[11px] text-muted-foreground">
                    排除来源（只影响本次，不跨任务延续）
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {EXCLUDABLE_SOURCES.map((item) => {
                      const active = excludedSources.includes(item.id)
                      return (
                        <button
                          key={item.id}
                          type="button"
                          aria-label={`排除 ${item.label}`}
                          disabled={busy}
                          onClick={() =>
                            setExcludedSources((prev) =>
                              active
                                ? prev.filter((value) => value !== item.id)
                                : [...prev, item.id],
                            )
                          }
                          className={cn(
                            'rounded-full border px-2.5 py-1 text-[11px] transition',
                            active
                              ? 'border-destructive/40 bg-destructive/10 text-destructive'
                              : 'bg-card text-muted-foreground hover:text-foreground',
                          )}
                        >
                          {active ? `已排除 ${item.label}` : item.label}
                        </button>
                      )
                    })}
                  </div>
                </div>
                <div className="space-y-1">
                  <p className="text-[11px] text-muted-foreground">
                    固定来源（预算不足也保住内容；与排除互斥时排除优先）
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {EXCLUDABLE_SOURCES.map((item) => {
                      const active = pinnedSources.includes(item.id)
                      return (
                        <button
                          key={item.id}
                          type="button"
                          aria-label={`固定 ${item.label}`}
                          disabled={busy}
                          onClick={() =>
                            setPinnedSources((prev) =>
                              active
                                ? prev.filter((value) => value !== item.id)
                                : [...prev, item.id],
                            )
                          }
                          className={cn(
                            'rounded-full border px-2.5 py-1 text-[11px] transition',
                            active
                              ? 'border-primary/40 bg-primary/10 text-foreground'
                              : 'bg-card text-muted-foreground hover:text-foreground',
                          )}
                        >
                          {active ? `已固定 ${item.label}` : item.label}
                        </button>
                      )
                    })}
                  </div>
                </div>
                <label className="flex items-center gap-2 text-[11px] text-muted-foreground">
                  <input
                    type="checkbox"
                    checked={scope !== 'target_path'}
                    disabled={busy}
                    onChange={(event) =>
                      setScope(event.target.checked ? 'project_search' : 'target_path')
                    }
                  />
                  允许跨分支检索（默认只在当前路径内）
                </label>
              </div>
            </details>
            <Button
              className="w-full"
              onClick={() => void submit()}
              disabled={!goal.trim() || !effectiveTargetNodeId || busy}
            >
              {busy ? <Loader2 className="animate-spin" /> : <Send />}
              开始任务
            </Button>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="rounded-lg border bg-paper p-3">
              <p className="text-[11px] font-medium text-muted-foreground">目标</p>
              <p className="mt-1 text-sm leading-relaxed">
                {visibleRun.user_goal}
              </p>
            </div>
            <RunSummary run={visibleRun} />
            {visibleRun.plan.length > 0 ? (
              <div className="space-y-1.5">
                <p className="text-xs font-medium">执行计划</p>
                <ol className="space-y-1 text-xs text-muted-foreground">
                  {visibleRun.plan.map((item, index) => (
                    <li key={`${item}-${index}`} className="flex gap-2">
                      <span className="tabular-nums text-primary/75">{index + 1}.</span>
                      <span>{item}</span>
                    </li>
                  ))}
                </ol>
              </div>
            ) : null}
            <RunTimeline steps={visibleRun.steps} />
            {/* 上下文检查：只在已有草稿（即已有快照）时有内容，收起时不占版面。 */}
            <ContextSnapshotToggle
              projectId={projectId}
              runId={visibleRun.id}
            />
            {/* 上下文变化：两次生成到底差在哪；只有一次快照时说明为什么比不了。 */}
            <SnapshotDiffToggle projectId={projectId} runId={visibleRun.id} />
            {visibleRun.status === 'waiting_for_user' ? (
              <div className="space-y-2 rounded-lg border border-warning/35 bg-warning-soft/55 p-3">
                <p className="text-xs font-medium text-warning-foreground">需要你确认一个创作方向</p>
                <p className="text-xs leading-relaxed">
                  {visibleRun.waiting_reason}
                </p>
                <Textarea
                  value={clarification}
                  onChange={(event) => setClarification(event.target.value)}
                  placeholder="说明你的选择或补充约束…"
                  className="min-h-20 bg-card"
                />
                <Button
                  size="sm"
                  onClick={() => void answer()}
                  disabled={!clarification.trim() || continueRun.isPending}
                >
                  {continueRun.isPending ? <Loader2 className="animate-spin" /> : <ArrowRight />}
                  回答并继续
                </Button>
              </div>
            ) : null}
            {visibleRun.proposals.map((proposal) => (
              <ProposalCard
                key={proposal.id}
                proposal={proposal}
                applying={applyProposalMutation.isPending}
                rejecting={rejectProposalMutation.isPending}
                onApply={() => void applyProposal(proposal.id)}
                onReject={() => void rejectProposal(proposal.id)}
              />
            ))}
            {visibleRun.status === 'completed' &&
            visibleRun.proposals.length === 0 ? (
              visibleRun.final_answer ? (
                // `final` 结束：Agent 直接回答了问题，没有产生正文提案。
                // 这段文本必须显示——否则用户点完发送只看到一个空状态，
                // 会以为任务什么都没做。
                <div className="space-y-1 rounded-lg border bg-muted/20 p-3">
                  <p className="text-xs font-medium text-muted-foreground">回答</p>
                  <p className="whitespace-pre-wrap text-xs leading-relaxed">
                    {visibleRun.final_answer}
                  </p>
                </div>
              ) : (
                <p className="rounded-lg border bg-muted/20 p-3 text-xs leading-relaxed text-muted-foreground">
                  本轮已完成，没有待确认的正文提案。你可以继续提出新任务。
                </p>
              )
            ) : null}
            {visibleRun.error_message ? (
              <p className="rounded-lg border border-destructive/25 bg-destructive/5 p-3 text-xs leading-relaxed text-destructive">
                {visibleRun.error_message}
              </p>
            ) : null}
            <div className="flex flex-wrap gap-2">
              {active ? (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => cancelRun.mutate(visibleRun.id)}
                  disabled={cancelRun.isPending || visibleRun.cancel_requested}
                >
                  <CircleStop />
                  {visibleRun.cancel_requested ? '取消中…' : '取消任务'}
                </Button>
              ) : null}
              {['partial', 'failed'].includes(visibleRun.status) ? (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => resumeRun.mutate(visibleRun.id)}
                  disabled={resumeRun.isPending}
                >
                  <RefreshCw />
                  继续运行
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="outline"
                onClick={() => setHandoffOpen(true)}
              >
                <FileText />
                交接单
              </Button>
              {!active ? (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setRunId(null)
                    window.localStorage.removeItem(agentRunStorageKey(projectId))
                    setGoal('')
                    setError(null)
                  }}
                >
                  新任务
                </Button>
              ) : null}
            </div>
          </div>
        )}
        {error ? <p className="text-xs text-destructive">{error}</p> : null}
      </div>
      <AgentHandoffDialog
        projectId={projectId}
        runId={visibleRun?.id ?? null}
        open={handoffOpen}
        onOpenChange={setHandoffOpen}
      />
    </aside>
  )
}

function RunSummary({ run }: { run: AgentRun }) {
  const total = run.prompt_tokens + run.completion_tokens
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Badge
        variant={
          run.status === 'completed'
            ? 'success'
            : run.status === 'failed' || run.status === 'stale'
              ? 'destructive'
              : run.status === 'waiting_for_user' || run.status === 'partial'
                ? 'warning'
                : 'secondary'
        }
        className="font-normal"
      >
        {runStatusLabel[run.status] ?? run.status}
      </Badge>
      <span className="text-[11px] text-muted-foreground">
        {run.agent_decisions}/{run.max_agent_decisions} 轮 · {run.tool_calls}/{run.max_tool_calls} 工具 · {total} tokens
      </span>
    </div>
  )
}

