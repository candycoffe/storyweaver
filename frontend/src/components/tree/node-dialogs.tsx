import { useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm } from 'react-hook-form'
import { Loader2, Sparkles } from 'lucide-react'
import { z } from 'zod'

import { ApiError } from '@/api/http'
import { useCreateNode, useGenerateCandidates } from '@/api/tree'
import type { StoryNode } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

function readableError(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback
}

const newNodeSchema = z.object({
  title: z.string().trim().min(1, '请输入标题'),
  summary: z.string().trim().min(1, '请输入一句话事件'),
  core: z.string().trim().min(1, '请输入核心内容'),
})

type NewNodeValues = z.infer<typeof newNodeSchema>

interface NewNodeDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  projectId: string
  /** 为空即新建根节点（W1 手动创建，决策 D3）。 */
  parent: StoryNode | null
  onCreated: (node: StoryNode) => void
}

/** 新建根节点 / 子节点（「从此分支」「自己写一个」共用）。 */
export function NewNodeDialog({
  open,
  onOpenChange,
  projectId,
  parent,
  onCreated,
}: NewNodeDialogProps) {
  const createNode = useCreateNode(projectId)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<NewNodeValues>({
    resolver: zodResolver(newNodeSchema),
    defaultValues: { title: '', summary: '', core: '' },
  })

  function handleOpenChange(nextOpen: boolean) {
    if (!nextOpen) {
      reset()
      setSubmitError(null)
    }
    onOpenChange(nextOpen)
  }

  const onSubmit = handleSubmit(async (values) => {
    setSubmitError(null)
    try {
      const node = await createNode.mutateAsync({
        title: values.title.trim(),
        summary: values.summary.trim(),
        core: values.core.trim(),
        parent_id: parent?.id ?? null,
        writing_mode: 'ai',
      })
      handleOpenChange(false)
      onCreated(node)
    } catch (error) {
      setSubmitError(readableError(error, '新建节点失败，请重试'))
    }
  })

  return (
    <Dialog
      open={open}
      onOpenChange={handleOpenChange}
      title={parent ? '从此分支' : '新建根节点'}
      description={
        parent
          ? `在「${parent.title}」下新建分支节点；选中后当前路径才会切过去。`
          : 'W1 先手动写根节点；AI 开篇候选在 W2 接入。'
      }
    >
      <form onSubmit={onSubmit} className="space-y-4">
        <div className="space-y-1.5">
          <Label htmlFor="new-node-title">标题</Label>
          <Input id="new-node-title" autoFocus aria-invalid={Boolean(errors.title)} {...register('title')} />
          {errors.title ? <p className="text-xs text-destructive">{errors.title.message}</p> : null}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="new-node-summary">一句话事件</Label>
          <Textarea
            id="new-node-summary"
            rows={2}
            aria-invalid={Boolean(errors.summary)}
            {...register('summary')}
          />
          {errors.summary ? (
            <p className="text-xs text-destructive">{errors.summary.message}</p>
          ) : null}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="new-node-core">核心 / 作用</Label>
          <Textarea
            id="new-node-core"
            rows={2}
            aria-invalid={Boolean(errors.core)}
            {...register('core')}
          />
          {errors.core ? <p className="text-xs text-destructive">{errors.core.message}</p> : null}
        </div>

        {submitError ? <p className="text-sm text-destructive">{submitError}</p> : null}

        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => handleOpenChange(false)}>
            取消
          </Button>
          <Button type="submit" disabled={isSubmitting}>
            {isSubmitting ? <Loader2 aria-hidden="true" className="animate-spin" /> : null}
            新建节点
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

const CANDIDATE_COUNTS = [3, 4, 5] as const

interface GenerateCandidatesDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  projectId: string
  node: StoryNode | null
}

/** 生成分支弹窗：候选数 3–5 + 附加指令（设计说明 3.2 / 5.6）。 */
export function GenerateCandidatesDialog({
  open,
  onOpenChange,
  projectId,
  node,
}: GenerateCandidatesDialogProps) {
  const generate = useGenerateCandidates(projectId)
  const [count, setCount] = useState<3 | 4 | 5>(3)
  const [instruction, setInstruction] = useState('')
  const [submitError, setSubmitError] = useState<string | null>(null)

  function handleOpenChange(nextOpen: boolean) {
    if (!nextOpen) {
      setInstruction('')
      setSubmitError(null)
      setCount(3)
    }
    onOpenChange(nextOpen)
  }

  async function handleGenerate() {
    if (!node) {
      return
    }
    setSubmitError(null)
    try {
      await generate.mutateAsync({
        nodeId: node.id,
        payload: {
          count,
          instruction: instruction.trim() || null,
        },
      })
      handleOpenChange(false)
    } catch (error) {
      setSubmitError(readableError(error, '生成候选失败，请重试'))
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={handleOpenChange}
      title="生成分支"
      description={
        node
          ? `以「${node.title}」为父节点生成候选；未选的候选会保留，可随时回来选。`
          : '先选中一个节点。'
      }
    >
      <div className="space-y-4">
        <div className="space-y-1.5">
          <Label>候选数量</Label>
          <div className="flex gap-2" role="group" aria-label="候选数量">
            {CANDIDATE_COUNTS.map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={count === value}
                onClick={() => setCount(value)}
                className={cn(
                  'flex-1 rounded-md border px-2 py-1.5 text-sm transition-colors',
                  count === value
                    ? 'bg-primary text-primary-foreground'
                    : 'hover:bg-accent hover:text-accent-foreground',
                )}
              >
                {value} 个
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="candidate-instruction">附加指令（可选）</Label>
          <Textarea
            id="candidate-instruction"
            rows={2}
            placeholder="例如：更悬疑一点，不要出现新角色"
            value={instruction}
            onChange={(event) => setInstruction(event.target.value)}
          />
          <p className="text-xs text-muted-foreground">
            W1 使用 mock provider 返回固定模板，指令暂不参与生成；W2 接入真实模型后生效。
          </p>
        </div>

        {submitError ? <p className="text-sm text-destructive">{submitError}</p> : null}

        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => handleOpenChange(false)}>
            取消
          </Button>
          <Button type="button" disabled={!node || generate.isPending} onClick={() => void handleGenerate()}>
            {generate.isPending ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <Sparkles aria-hidden="true" />
            )}
            生成
          </Button>
        </div>
      </div>
    </Dialog>
  )
}