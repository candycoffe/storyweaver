import { useEffect, useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import { Flag, GitBranch, Loader2, Save, Sparkles, Trash2 } from 'lucide-react'
import { z } from 'zod'

import { useProject, useUpdateProject } from '@/api/projects'
import {
  useGenerateCandidates,
  useGenerateNodeContent,
  usePolishNodeContent,
  useSelectNode,
  useSetEnding,
  useUpdateNode,
} from '@/api/tree'
import type { StoryNode, TextAudit } from '@/api/types'
import { ContentDirectionFields } from '@/components/generation/content-direction-fields'
import {
  ContentAuditPanel,
  auditRewriteInstruction,
} from '@/components/tree/content-audit-panel'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'

const nodeSchema = z.object({
  title: z.string().trim().min(1, '请输入标题'),
  summary: z.string().trim().min(1, '请输入一句话事件'),
  core: z.string().trim().min(1, '请输入核心内容'),
  content: z.string(),
})

type NodeFormValues = z.infer<typeof nodeSchema>


function toFormValues(node: StoryNode): NodeFormValues {
  return {
    title: node.title,
    summary: node.summary,
    core: node.core ?? '',
    content: node.content ?? '',
  }
}

interface NodeDetailPanelProps {
  projectId: string
  node: StoryNode | undefined
  isActiveNode: boolean
  onDelete: (node: StoryNode) => void
}

/** 右侧节点详情：编辑字段、AI 起草/润色、选中/生成分支/删除（设计说明 2.2）。 */
export function NodeDetailPanel({
  projectId,
  node,
  isActiveNode,
  onDelete,
}: NodeDetailPanelProps) {
  const updateNode = useUpdateNode(projectId)
  const projectQuery = useProject(projectId)
  const updateProject = useUpdateProject()
  const selectNode = useSelectNode(projectId)
  const setEnding = useSetEnding(projectId)
  const generateContent = useGenerateNodeContent(projectId)
  const polishContent = usePolishNodeContent(projectId)
  const generateCandidates = useGenerateCandidates(projectId)
  const [actionError, setActionError] = useState<string | null>(null)
  const [pendingAiKind, setPendingAiKind] = useState<'generate' | 'polish' | null>(
    null,
  )
  const [briefKind, setBriefKind] = useState<'generate' | 'polish' | null>(null)
  const [audit, setAudit] = useState<TextAudit | null>(null)
  const [sampleMessage, setSampleMessage] = useState<string | null>(null)
  const [rewriteInstruction, setRewriteInstruction] = useState<string | undefined>(
    undefined,
  )

  useEffect(() => {
    setAudit(null)
    setRewriteInstruction(undefined)
  }, [node?.id])

  const {
    control,
    register,
    handleSubmit,
    getValues,
    reset,
    formState: { errors, isDirty, isSubmitting },
  } = useForm<NodeFormValues>({
    resolver: zodResolver(nodeSchema),
    defaultValues: node ? toFormValues(node) : undefined,
  })
  const contentValue = useWatch({ control, name: 'content' })

  if (!node) {
    return (
      <div className="flex min-h-40 items-center justify-center p-6 text-center text-sm text-muted-foreground">
        点击画布上的节点查看并编辑详情。
      </div>
    )
  }

  function nodePayload(values: NodeFormValues) {
    return {
      title: values.title.trim(),
      summary: values.summary.trim(),
      core: values.core.trim(),
      content: values.content.trim() || null,
    }
  }

  const onSave = handleSubmit(async (values) => {
    setActionError(null)
    try {
      await updateNode.mutateAsync({
        nodeId: node.id,
        payload: nodePayload(values),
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

  /** 「从此分支」不再打开手动新建，而是直接为该节点生成 3 个候选。 */
  async function handleBranch() {
    setActionError(null)
    try {
      await generateCandidates.mutateAsync({
        nodeId: node.id,
        payload: { count: 3 },
      })
    } catch (error) {
      setActionError(readableError(error, '生成候选失败，请重试'))
    }
  }

  async function generateWithBrief(payload: {
    direction: string
    relaxedRuleIds: string[]
  }) {
    const kind = briefKind
    if (!kind) {
      return
    }
    setActionError(null)
    try {
      const result =
        kind === 'polish'
          ? await polishContent.mutateAsync({
              nodeId: node.id,
              instruction: rewriteInstruction,
              direction: payload.direction,
              relaxedRuleIds: payload.relaxedRuleIds,
            })
          : await generateContent.mutateAsync({
              nodeId: node.id,
              instruction: rewriteInstruction,
              direction: payload.direction,
              relaxedRuleIds: payload.relaxedRuleIds,
            })
      reset(toFormValues(result.node))
      setAudit(result.audit ?? null)
      setRewriteInstruction(undefined)
      setBriefKind(null)
    } catch (error) {
      setActionError(
        readableError(error, kind === 'polish' ? '润色失败，请重试' : '生成正文失败，请重试'),
      )
    }
  }

  function handleAuditRewrite() {
    if (!audit) {
      return
    }
    setRewriteInstruction(auditRewriteInstruction(audit))
    requestGenerateContent('generate')
  }

  function requestGenerateContent(kind: 'generate' | 'polish') {
    setActionError(null)
    if (isDirty) {
      setPendingAiKind(kind)
      return
    }
    setBriefKind(kind)
  }

  async function handleSetSample() {
    const content = contentValue.trim()
    const project = projectQuery.data
    if (!content || !project) {
      return
    }
    if (
      !window.confirm(
        '只把你亲手改过的段落设为样例；AI 原稿会污染文风。确定继续吗？',
      )
    ) {
      return
    }
    setSampleMessage(null)
    try {
      await updateProject.mutateAsync({
        projectId,
        payload: {
          writing_style: {
            ...(project.writing_style ?? {}),
            sample: content.slice(0, 500),
            sample_source: 'human',
          },
        },
      })
      setSampleMessage('已设为语感样例')
    } catch (error) {
      setActionError(readableError(error, '设为样例失败，请重试'))
    }
  }

  async function saveThenGenerate() {
    const kind = pendingAiKind
    if (!kind) {
      return
    }
    setActionError(null)
    try {
      const values = getValues()
      await updateNode.mutateAsync({
        nodeId: node.id,
        payload: nodePayload(values),
      })
      reset(values)
      setPendingAiKind(null)
      setBriefKind(kind)
    } catch (error) {
      setActionError(readableError(error, '保存失败，请重试'))
    }
  }

  function discardThenGenerate() {
    const kind = pendingAiKind
    if (!kind) {
      return
    }
    reset(toFormValues(node))
    setPendingAiKind(null)
    setBriefKind(kind)
  }

  return (
    <div className="flex flex-col">
      <div className="sticky top-0 z-10 flex items-center justify-between gap-2 border-b bg-card px-4 py-3">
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

      <form onSubmit={onSave} className="space-y-4 px-4 py-4">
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
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Label htmlFor="node-content">正文（可选）</Label>
            <div className="flex items-center gap-1">
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={!contentValue.trim() || updateProject.isPending}
                onClick={() => void handleSetSample()}
              >
                设为样例
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={generateContent.isPending || polishContent.isPending}
                onClick={() => requestGenerateContent('generate')}
              >
                {generateContent.isPending ? (
                  <Loader2 className="animate-spin" aria-hidden="true" />
                ) : (
                  <Sparkles aria-hidden="true" />
                )}
                {generateContent.isPending
                  ? '生成中…'
                  : contentValue.trim()
                    ? 'AI 重新起草'
                    : 'AI 起草'}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={
                  generateContent.isPending ||
                  polishContent.isPending ||
                  !contentValue.trim()
                }
                onClick={() => requestGenerateContent('polish')}
              >
                {polishContent.isPending ? (
                  <Loader2 className="animate-spin" aria-hidden="true" />
                ) : null}
                {polishContent.isPending ? '润色中…' : '润色'}
              </Button>
            </div>
          </div>
          <Textarea id="node-content" rows={6} {...register('content')} />
          {sampleMessage ? (
            <p className="text-xs text-emerald-700">{sampleMessage}</p>
          ) : null}
          <ContentAuditPanel
            audit={audit}
            onRewrite={handleAuditRewrite}
            isRewriting={generateContent.isPending || polishContent.isPending}
          />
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
            disabled={generateCandidates.isPending}
            onClick={() => void handleBranch()}
          >
            {generateCandidates.isPending ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <GitBranch aria-hidden="true" />
            )}
            {generateCandidates.isPending ? '生成中…' : '从此分支'}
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

      <Dialog
        open={briefKind !== null}
        onOpenChange={(open) => {
          if (!open) {
            setBriefKind(null)
          }
        }}
        title="写作方向"
        className="max-w-3xl"
      >
        {briefKind ? (
          <ContentDirectionFields
            key={`${node.id}-${briefKind}`}
            node={node}
            mode={briefKind}
            onConfirm={generateWithBrief}
            isGenerating={generateContent.isPending || polishContent.isPending}
            error={actionError}
            confirmLabel="按这个方向生成"
          />
        ) : null}
      </Dialog>

      <Dialog
        open={pendingAiKind !== null}
        onOpenChange={(open) => {
          if (!open) {
            setPendingAiKind(null)
          }
        }}
        title="节点有未保存修改"
        description="先保存或放弃这些修改，然后进入写作方向页；AI 会基于已保存版本生成。"
      >
        <div className="space-y-3">
          {actionError ? <p className="text-sm text-destructive">{actionError}</p> : null}
          <div className="flex flex-wrap justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => setPendingAiKind(null)}
            >
              取消
            </Button>
            <Button
              type="button"
              variant="outline"
              className="text-destructive"
              onClick={discardThenGenerate}
            >
              放弃修改并选方向
            </Button>
            <Button
              type="button"
              disabled={updateNode.isPending}
              onClick={() => void saveThenGenerate()}
            >
              {updateNode.isPending ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : null}
              保存后选方向
            </Button>
          </div>
        </div>
      </Dialog>
    </div>
  )
}