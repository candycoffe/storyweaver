import { useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import { Flag, GitBranch, Loader2, Save, Sparkles, Trash2 } from 'lucide-react'
import { z } from 'zod'

import {
  useGenerateNodeContent,
  usePolishNodeContent,
  useSelectNode,
  useSetEnding,
  useUpdateNode,
} from '@/api/tree'
import type { StoryNode } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { cn } from '@/lib/utils'

const nodeSchema = z.object({
  title: z.string().trim().min(1, '请输入标题'),
  summary: z.string().trim().min(1, '请输入一句话事件'),
  core: z.string().trim().min(1, '请输入核心内容'),
  content: z.string(),
  writingMode: z.enum(['ai', 'human', 'polish']),
})

type NodeFormValues = z.infer<typeof nodeSchema>

const WRITING_MODES: { value: NodeFormValues['writingMode']; label: string }[] = [
  { value: 'ai', label: 'AI 起草' },
  { value: 'human', label: '我来写' },
  { value: 'polish', label: 'AI 润色' },
]


function toFormValues(node: StoryNode): NodeFormValues {
  return {
    title: node.title,
    summary: node.summary,
    core: node.core ?? '',
    content: node.content ?? '',
    writingMode: node.writing_mode,
  }
}

interface NodeDetailPanelProps {
  projectId: string
  node: StoryNode | undefined
  isActiveNode: boolean
  onBranch: (node: StoryNode) => void
  onDelete: (node: StoryNode) => void
}

/** 右侧节点详情：编辑字段、切换写作模式、选中/分支/删除（设计说明 2.2）。 */
export function NodeDetailPanel({
  projectId,
  node,
  isActiveNode,
  onBranch,
  onDelete,
}: NodeDetailPanelProps) {
  const updateNode = useUpdateNode(projectId)
  const selectNode = useSelectNode(projectId)
  const setEnding = useSetEnding(projectId)
  const generateContent = useGenerateNodeContent(projectId)
  const polishContent = usePolishNodeContent(projectId)
  const [actionError, setActionError] = useState<string | null>(null)

  const {
    control,
    register,
    handleSubmit,
    reset,
    setValue,
    formState: { errors, isDirty, isSubmitting },
  } = useForm<NodeFormValues>({
    resolver: zodResolver(nodeSchema),
    defaultValues: node ? toFormValues(node) : undefined,
  })
  const writingMode = useWatch({ control, name: 'writingMode' })
  const contentValue = useWatch({ control, name: 'content' })

  if (!node) {
    return (
      <div className="flex h-full min-h-40 items-center justify-center p-6 text-center text-sm text-muted-foreground">
        点击画布上的节点查看并编辑详情。
      </div>
    )
  }

  const onSave = handleSubmit(async (values) => {
    setActionError(null)
    try {
      await updateNode.mutateAsync({
        nodeId: node.id,
        payload: {
          title: values.title.trim(),
          summary: values.summary.trim(),
          core: values.core.trim(),
          content: values.content.trim() || null,
          writing_mode: values.writingMode,
        },
      })
      reset(values)
    } catch (error) {
      setActionError(readableError(error, '保存失败，请重试'))
    }
  })

  async function handleSelect() {
    setActionError(null)
    try {
      await selectNode.mutateAsync(node.id)
    } catch (error) {
      setActionError(readableError(error, '切换路径失败，请重试'))
    }
  }

  async function handleToggleEnding() {
    setActionError(null)
    try {
      await setEnding.mutateAsync({ nodeId: node.id, isEnding: !node.is_ending })
    } catch (error) {
      setActionError(readableError(error, '标记结束失败，请重试'))
    }
  }

  async function handleGenerateContent(kind: 'generate' | 'polish') {
    setActionError(null)
    try {
      const result =
        kind === 'polish'
          ? await polishContent.mutateAsync({ nodeId: node.id, writingMode })
          : await generateContent.mutateAsync({ nodeId: node.id, writingMode })
      reset(toFormValues(result.node))
    } catch (error) {
      setActionError(
        readableError(error, kind === 'polish' ? '润色失败，请重试' : '生成正文失败，请重试'),
      )
    }
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between gap-2 border-b px-4 py-3">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold">节点详情</h2>
          <Badge variant="outline">
            {node.status === 'selected'
              ? '当前路径'
              : node.status === 'candidate'
                ? '候选'
                : '旧分支'}
          </Badge>
          {node.is_ending ? <Badge variant="secondary">已标记结束</Badge> : null}
        </div>
        {isDirty ? <span className="text-xs text-muted-foreground">未保存修改</span> : null}
      </div>

      <form onSubmit={onSave} className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
        <div className="space-y-1.5">
          <Label htmlFor="node-title">标题</Label>
          <Input id="node-title" aria-invalid={Boolean(errors.title)} {...register('title')} />
          {errors.title ? <p className="text-xs text-destructive">{errors.title.message}</p> : null}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="node-summary">一句话事件</Label>
          <Textarea
            id="node-summary"
            rows={2}
            aria-invalid={Boolean(errors.summary)}
            {...register('summary')}
          />
          {errors.summary ? (
            <p className="text-xs text-destructive">{errors.summary.message}</p>
          ) : null}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="node-core">核心 / 作用</Label>
          <Textarea
            id="node-core"
            rows={2}
            aria-invalid={Boolean(errors.core)}
            {...register('core')}
          />
          {errors.core ? <p className="text-xs text-destructive">{errors.core.message}</p> : null}
        </div>

        <div className="space-y-1.5">
          <Label>写作模式</Label>
          <div className="flex rounded-md border p-0.5" role="group" aria-label="写作模式">
            {WRITING_MODES.map((mode) => (
              <button
                key={mode.value}
                type="button"
                aria-pressed={writingMode === mode.value}
                onClick={() => {
                  setValue('writingMode', mode.value, { shouldDirty: true })
                }}
                className={cn(
                  'flex-1 rounded px-2 py-1 text-xs transition-colors',
                  writingMode === mode.value
                    ? 'bg-primary text-primary-foreground'
                    : 'text-muted-foreground hover:bg-accent hover:text-accent-foreground',
                )}
              >
                {mode.label}
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <Label htmlFor="node-content">正文（可选）</Label>
            {writingMode === 'human' ? (
              <span className="text-xs text-muted-foreground">我来写模式，不调用模型</span>
            ) : (
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={
                  generateContent.isPending ||
                  polishContent.isPending ||
                  (writingMode === 'polish' && !contentValue.trim())
                }
                onClick={() =>
                  void handleGenerateContent(
                    writingMode === 'polish' ? 'polish' : 'generate',
                  )
                }
              >
                {generateContent.isPending || polishContent.isPending ? (
                  <Loader2 className="animate-spin" aria-hidden="true" />
                ) : (
                  <Sparkles aria-hidden="true" />
                )}
                {generateContent.isPending || polishContent.isPending
                  ? '生成中…'
                  : writingMode === 'polish'
                    ? 'AI 润色'
                    : contentValue.trim()
                      ? 'AI 重新起草'
                      : 'AI 起草'}
              </Button>
            )}
          </div>
          <Textarea id="node-content" rows={6} {...register('content')} />
          <p className="text-xs text-muted-foreground">
            正文为空时，后续生成只用摘要。AI 生成/润色会自动保存，并把旧正文记入历史版本。
          </p>
        </div>

        {actionError ? <p className="text-sm text-destructive">{actionError}</p> : null}

        <Button type="submit" size="sm" disabled={isSubmitting || !isDirty}>
          {isSubmitting ? (
            <Loader2 aria-hidden="true" className="animate-spin" />
          ) : (
            <Save aria-hidden="true" />
          )}
          保存修改
        </Button>
      </form>

      <div className="space-y-2 border-t px-4 py-3">
        <Button
          type="button"
          size="sm"
          className="w-full"
          disabled={isActiveNode || selectNode.isPending}
          onClick={() => void handleSelect()}
        >
          {selectNode.isPending ? (
            <Loader2 aria-hidden="true" className="animate-spin" />
          ) : null}
          {isActiveNode ? '已是当前节点' : '选中此节点'}
        </Button>
        <div className="flex gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="flex-1"
            onClick={() => onBranch(node)}
          >
            <GitBranch aria-hidden="true" />
            从此分支
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="flex-1"
            disabled={setEnding.isPending}
            onClick={() => void handleToggleEnding()}
          >
            <Flag aria-hidden="true" />
            {node.is_ending ? '取消结束' : '标记结束'}
          </Button>
        </div>
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="w-full text-destructive"
          onClick={() => onDelete(node)}
        >
          <Trash2 aria-hidden="true" />
          删除节点及子分支
        </Button>
      </div>
    </div>
  )
}