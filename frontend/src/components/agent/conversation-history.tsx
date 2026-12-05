import { Clock3, MessageSquareText, Radio } from 'lucide-react'

import type {
  AgentConversation,
  AgentConversationDetail,
  AgentMessage,
} from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

const statusLabel: Record<string, string> = {
  queued: '排队中',
  running: '执行中',
  waiting_for_user: '待回答',
  completed: '已完成',
  partial: '部分完成',
  failed: '失败',
  cancelled: '已取消',
}

function parseJson(value: string): unknown {
  try {
    return JSON.parse(value)
  } catch {
    return null
  }
}

function messageText(message: AgentMessage): string {
  const content = message.payload.content
  if (typeof content !== 'string') {
    return JSON.stringify(message.payload)
  }
  const parsed = parseJson(content)
  if (!parsed || typeof parsed !== 'object') return content
  const value = parsed as Record<string, unknown>
  if (message.role === 'tool') {
    if (typeof value.summary === 'string') return value.summary
    return '工具已完成'
  }
  if (typeof value.message === 'string' && value.message.trim()) {
    return value.message
  }
  if (typeof value.tool_name === 'string') {
    return `调用工具：${value.tool_name}`
  }
  return content
}

function roleLabel(role: string) {
  if (role === 'user') return '你'
  if (role === 'assistant') return 'Agent'
  if (role === 'tool') return '工具结果'
  return role
}

function formatTime(value: string) {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

export function ConversationHistory({
  conversations,
  selectedId,
  detail,
  currentRunId,
  loading,
  onSelectConversation,
  onSelectRun,
}: {
  conversations: AgentConversation[]
  selectedId: string | null
  detail?: AgentConversationDetail
  currentRunId: string | null
  loading: boolean
  onSelectConversation: (conversationId: string) => void
  onSelectRun: (runId: string) => void
}) {
  return (
    <section className="space-y-3 rounded-xl border bg-muted/20 p-3">
      <div className="flex items-center gap-2">
        <Clock3 className="size-4 text-primary" />
        <div className="min-w-0 flex-1">
          <p className="text-xs font-semibold">持久对话历史</p>
          <p className="text-[11px] text-muted-foreground">
            Run、工具结果和提案确认后会保留在本项目中
          </p>
        </div>
      </div>

      <select
        value={selectedId ?? ''}
        onChange={(event) => onSelectConversation(event.target.value)}
        className="h-9 w-full rounded-md border bg-card px-2 text-xs"
        aria-label="选择 Agent 对话"
      >
        {conversations.length === 0 ? <option value="">尚无对话</option> : null}
        {conversations.map((conversation) => (
          <option key={conversation.id} value={conversation.id}>
            {conversation.title} · {formatTime(conversation.updated_at)}
          </option>
        ))}
      </select>

      {loading ? (
        <p className="text-xs text-muted-foreground">正在读取历史…</p>
      ) : null}

      {detail?.runs.length ? (
        <div className="space-y-1.5">
          <p className="text-[11px] font-medium text-muted-foreground">运行记录</p>
          <div className="space-y-1">
            {detail.runs.map((run) => (
              <Button
                key={run.id}
                type="button"
                variant={run.id === currentRunId ? 'secondary' : 'ghost'}
                size="sm"
                className={cn(
                  'h-auto w-full justify-start gap-2 whitespace-normal px-2 py-2 text-left',
                  run.id === currentRunId && 'border',
                )}
                onClick={() => onSelectRun(run.id)}
              >
                <Radio
                  className={cn(
                    'size-3.5 shrink-0',
                    run.id === currentRunId
                      ? 'text-primary'
                      : 'text-muted-foreground',
                  )}
                />
                <span className="min-w-0 flex-1">
                  <span className="line-clamp-2 block text-xs leading-relaxed">
                    {run.user_goal}
                  </span>
                  <span className="mt-0.5 block text-[10px] text-muted-foreground">
                    {formatTime(run.created_at)}
                  </span>
                </span>
                <Badge variant="outline" className="shrink-0 font-normal">
                  {statusLabel[run.status] ?? run.status}
                </Badge>
              </Button>
            ))}
          </div>
        </div>
      ) : null}

      {detail?.messages.length ? (
        <div className="space-y-2">
          <p className="flex items-center gap-1.5 text-[11px] font-medium text-muted-foreground">
            <MessageSquareText className="size-3.5" />
            完整消息记录
          </p>
          <div className="space-y-2">
            {detail.messages.map((message, index) => (
              <div
                key={`${message.created_at}-${message.run_id ?? 'none'}-${index}`}
                className={cn(
                  'rounded-lg border px-2.5 py-2 text-xs',
                  message.role === 'user'
                    ? 'ml-5 border-primary/15 bg-card'
                    : 'mr-2 bg-muted/35',
                )}
              >
                <div className="mb-1 flex items-center justify-between gap-2 text-[10px] text-muted-foreground">
                  <span>{roleLabel(message.role)}</span>
                  <span>{formatTime(message.created_at)}</span>
                </div>
                <p className="whitespace-pre-wrap break-words leading-relaxed">
                  {messageText(message)}
                </p>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </section>
  )
}
