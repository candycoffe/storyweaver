import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Loader2 } from 'lucide-react'

import { useProject } from '@/api/projects'
import { useStoryline } from '@/api/storyline'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { PageHeader } from '@/components/ui/page-header'
import { readableError } from '@/lib/errors'
import { cn } from '@/lib/utils'

/** 按角色筛选：事实看主体，关系看两端，伏笔看关联人物或关键词。
 *
 * 放模块级而不是组件内：写在组件里每次渲染都是新函数，`useMemo` 的依赖
 * 检查会要求把它列进去，结果是「依赖永远在变」——等于没有 memo。
 */
function matchesCharacter(
  character: string | null,
  name: string | undefined,
  related: string[] = [],
): boolean {
  if (!character) return true
  return name === character || related.includes(character)
}

type Filter = 'all' | 'outline' | 'facts' | 'events'

const FILTERS: { value: Filter; label: string }[] = [
  { value: 'all', label: '全部' },
  { value: 'outline', label: '按大纲' },
  { value: 'facts', label: '按人物事实' },
  { value: 'events', label: '按伏笔' },
]

/**
 * 长篇故事线（方案 §3.4）：只读。
 *
 * 三条边界写在这里，因为界面最容易破坏它们：
 * - **只读**：没有一个可编辑控件，时间轴实体本期不建；
 * - **不推断时间线**：每条事实/伏笔只显示它自己记录的来源节点；
 * - **不替作者判断失效**：来源在别的分支的条目默认收起（`on_path=false`），
 *   但可以展开看——`ledger.valid_at_node` 本来就故意让它们继续有效。
 */
export function StorylinePage() {
  const { projectId = '' } = useParams()
  const projectQuery = useProject(projectId)
  const storylineQuery = useStoryline(projectId)
  const [filter, setFilter] = useState<Filter>('all')
  const [showOffPath, setShowOffPath] = useState(false)
  const [character, setCharacter] = useState<string | null>(null)

  const data = storylineQuery.data
  const counts = data?.counts


  const facts = useMemo(
    () =>
      (data?.facts ?? []).filter(
        (item) =>
          (showOffPath || item.on_path) &&
          matchesCharacter(character, item.subject_name),
      ),
    [data, showOffPath, character],
  )
  const relations = useMemo(
    () =>
      (data?.relations ?? []).filter(
        (item) =>
          (showOffPath || item.on_path) &&
          matchesCharacter(character, undefined, [item.a_name, item.b_name]),
      ),
    [data, showOffPath, character],
  )
  const events = useMemo(
    () =>
      (data?.events ?? []).filter(
        (item) =>
          (showOffPath || item.on_path) &&
          matchesCharacter(character, undefined, [
            ...item.related,
            ...item.keywords,
          ]),
      ),
    [data, showOffPath, character],
  )

  if (storylineQuery.isPending) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="size-4 animate-spin" />
        加载故事线…
      </div>
    )
  }

  if (storylineQuery.isError || !data) {
    return (
      <Card className="border-destructive/40">
        <CardHeader>
          <CardTitle>故事线加载失败</CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">
          {readableError(storylineQuery.error, '请稍后重试')}
        </CardContent>
      </Card>
    )
  }

  const nodeLink = (nodeId: string | null | undefined, label: string) =>
    nodeId ? (
      <Link
        to={`/projects/${projectId}/tree?node=${nodeId}`}
        className="text-primary underline-offset-2 hover:underline"
      >
        {label}
      </Link>
    ) : (
      <span className="text-muted-foreground">{label}</span>
    )

  return (
    <div className="space-y-4">
      <PageHeader
        title="故事线"
        description={projectQuery.data?.title ?? undefined}
      />

      {/* 覆盖面板 */}
      <Card>
        <CardHeader>
          <CardTitle>写到哪儿了</CardTitle>
        </CardHeader>
        <CardContent className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
          <div>
            <p className="text-xs text-muted-foreground">路径节点</p>
            <p className="text-lg font-semibold">{counts?.nodes ?? 0}</p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">缺正文</p>
            <p className="text-lg font-semibold">
              {counts?.nodes_without_content ?? 0}
            </p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">大纲未覆盖</p>
            <p className="text-lg font-semibold">
              {counts?.uncovered_outline_items ?? 0}
            </p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">未回收伏笔</p>
            <p className="text-lg font-semibold">
              {counts?.open_events ?? 0}
              {(counts?.due_events ?? 0) > 0 ? (
                <span className="ml-1 text-xs font-normal text-warning-foreground">
                  （{(counts?.due_events ?? 0)} 条到期）
                </span>
              ) : null}
            </p>
          </div>
        </CardContent>
      </Card>

      <div className="flex flex-wrap items-center gap-2">
        {FILTERS.map((item) => (
          <button
            key={item.value}
            type="button"
            aria-pressed={filter === item.value}
            onClick={() => setFilter(item.value)}
            className={cn(
              'rounded-md border px-2.5 py-1 text-xs transition-colors',
              filter === item.value
                ? 'border-primary bg-primary/10'
                : 'hover:bg-accent/60',
            )}
          >
            {item.label}
          </button>
        ))}
        {(data.characters ?? []).length > 0 ? (
          <div className="flex w-full flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">按角色</span>
            {(data.characters ?? []).map((name) => (
              <button
                key={name}
                type="button"
                aria-label={`按角色筛选 ${name}`}
                aria-pressed={character === name}
                onClick={() => setCharacter(character === name ? null : name)}
                className={cn(
                  'rounded-md border px-2.5 py-1 text-xs transition-colors',
                  character === name
                    ? 'border-primary bg-primary/10'
                    : 'hover:bg-accent/60',
                )}
              >
                {name}
              </button>
            ))}
          </div>
        ) : null}
        {(counts?.off_path_facts ?? 0) + (counts?.off_path_events ?? 0) > 0 ? (
          <label className="ml-auto flex items-center gap-1.5 text-xs text-muted-foreground">
            <input
              type="checkbox"
              checked={showOffPath}
              onChange={(event) => setShowOffPath(event.target.checked)}
            />
            显示其他分支的条目（{(counts?.off_path_facts ?? 0) +
              (counts?.off_path_events ?? 0)}
            ）
          </label>
        ) : null}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        {/* 大纲泳道 */}
        {filter === 'all' || filter === 'outline' ? (
          <Card>
            <CardHeader>
              <CardTitle>大纲覆盖</CardTitle>
            </CardHeader>
            <CardContent>
              {data.outline.length === 0 ? (
                <p className="text-xs text-muted-foreground">还没有大纲</p>
              ) : (
                <ol className="max-h-80 space-y-1.5 overflow-y-auto pr-1 text-sm">
                  {data.outline.map((item) => (
                    <li key={item.id} className="flex items-start gap-2">
                      <span className="w-6 shrink-0 text-right text-xs tabular-nums text-muted-foreground">
                        {item.index}
                      </span>
                      <span
                        className={cn(
                          'min-w-0 flex-1 break-words',
                          item.covered ? '' : 'text-muted-foreground',
                        )}
                      >
                        {item.text}
                      </span>
                      <Badge variant={item.covered ? 'success' : 'outline'}>
                        {item.covered ? `已写 ${item.node_count}` : '未写'}
                      </Badge>
                    </li>
                  ))}
                </ol>
              )}
            </CardContent>
          </Card>
        ) : null}

        {/* 路径 */}
        {filter === 'all' || filter === 'outline' ? (
          <Card>
            <CardHeader>
              <CardTitle>当前分支</CardTitle>
            </CardHeader>
            <CardContent>
              <ol className="max-h-80 space-y-1.5 overflow-y-auto pr-1 text-sm">
                {data.path.map((node) => (
                  <li key={node.id} className="flex items-start gap-2">
                    <span className="w-6 shrink-0 text-right text-xs tabular-nums text-muted-foreground">
                      {node.index}
                    </span>
                    <span className="min-w-0 flex-1">
                      {nodeLink(node.id, node.title)}
                      {node.outline_index ? (
                        <span className="ml-1 text-xs text-muted-foreground">
                          （第 {node.outline_index} 条大纲）
                        </span>
                      ) : null}
                      {/* C2：摘要是派生内容，只在这里标状态；生成入口在节点详情。 */}
                      {node.chapter_summary && node.summary_status === 'active' ? (
                        <span className="mt-0.5 block text-xs text-muted-foreground">
                          {node.chapter_summary}
                        </span>
                      ) : null}
                    </span>
                    {node.summary_status === 'active' ? (
                      <Badge variant="success">摘要</Badge>
                    ) : node.summary_status === 'stale' ? (
                      <Badge variant="warning">摘要已过期</Badge>
                    ) : (
                      <Badge variant="outline">未生成摘要</Badge>
                    )}
                    {node.has_content ? null : (
                      <Badge variant="warning">缺正文</Badge>
                    )}
                  </li>
                ))}
              </ol>
            </CardContent>
          </Card>
        ) : null}

        {/* 事实与关系 */}
        {filter === 'all' || filter === 'facts' ? (
          <Card>
            <CardHeader>
              <CardTitle>
                有效事实与关系（{facts.length + relations.length}）
                {character ? (
                  <span className="ml-1 text-xs font-normal text-muted-foreground">
                    仅 {character}
                  </span>
                ) : null}
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {facts.length + relations.length === 0 ? (
                <p className="text-xs text-muted-foreground">还没有事实</p>
              ) : null}
              <ul className="max-h-80 space-y-1.5 overflow-y-auto pr-1 text-sm">
                {facts.map((fact) => (
                  <li key={fact.id} className="flex flex-wrap items-start gap-2">
                    <Badge
                      variant={fact.confidence === 'inferred' ? 'warning' : 'secondary'}
                    >
                      {fact.confidence === 'inferred' ? '推断' : '已确认'}
                    </Badge>
                    <span className="min-w-0 flex-1 break-words">
                      {fact.subject_name}｜{fact.predicate}：{fact.value}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {fact.valid_from_node
                        ? `来自第 ${fact.valid_from_index ?? '?'} 章`
                        : '来源未知'}
                      {fact.on_path ? null : '（其他分支）'}
                    </span>
                  </li>
                ))}
                {relations.map((relation) => (
                  <li key={relation.id} className="flex flex-wrap items-start gap-2">
                    <Badge variant={relation.facade ? 'outline' : 'secondary'}>
                      {relation.facade ? '演戏中' : '真实关系'}
                    </Badge>
                    <span className="min-w-0 flex-1 break-words">
                      {relation.a_name} → {relation.b_name}
                      {relation.surface ? `｜表面：${relation.surface}` : ''}
                      {relation.facade ? '' : `｜${relation.true_relation}`}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {relation.valid_from_node
                        ? `来自第 ${relation.valid_from_index ?? '?'} 章`
                        : '来源未知'}
                    </span>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        ) : null}

        {/* 伏笔 */}
        {filter === 'all' || filter === 'events' ? (
          <Card>
            <CardHeader>
              <CardTitle>未回收伏笔（{events.length}）</CardTitle>
            </CardHeader>
            <CardContent>
              {events.length === 0 ? (
                <p className="text-xs text-muted-foreground">没有未回收的伏笔</p>
              ) : (
                <ul className="max-h-80 space-y-1.5 overflow-y-auto pr-1 text-sm">
                  {events.map((event) => (
                    <li key={event.id} className="flex flex-wrap items-start gap-2">
                      <Badge variant={event.due ? 'warning' : 'outline'}>
                        {event.state === 'planted' ? '已埋' : '计划'}
                        {event.due ? ' · 到期' : ''}
                      </Badge>
                      <span className="min-w-0 flex-1 break-words">
                        {event.description}
                      </span>
                      <span className="text-xs text-muted-foreground">
                        {event.planted_node
                          ? `埋于第 ${event.planted_index ?? '?'} 章`
                          : '未记录埋设'}
                        {event.planned_reveal_node
                          ? ` · 计划第 ${event.planned_reveal_index ?? '?'} 章回收`
                          : ''}
                        {event.on_path ? '' : '（其他分支）'}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        ) : null}
      </div>
    </div>
  )
}
