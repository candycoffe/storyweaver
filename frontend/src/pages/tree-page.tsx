import { useState } from 'react'
import { Flag, Loader2, Plus, RefreshCw, Sparkles } from 'lucide-react'
import { useParams } from 'react-router-dom'

import { ApiError } from '@/api/http'
import {
  useDeleteNode,
  useGenerateCandidates,
  useSelectNode,
  useSetEnding,
  useStoryTree,
} from '@/api/tree'
import type { StoryNode } from '@/api/types'
import { CandidatePanel } from '@/components/tree/candidate-panel'
import { GenerateCandidatesDialog, NewNodeDialog } from '@/components/tree/node-dialogs'
import { NodeDetailPanel } from '@/components/tree/node-detail-panel'
import { TreeCanvas } from '@/components/tree/tree-canvas'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'

function readableError(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback
}

/** 故事树页：React Flow 画布 + 节点详情 + 候选分支（设计说明 2.2）。 */
export function TreePage() {
  const { projectId = '' } = useParams()
  const treeQuery = useStoryTree(projectId)
  const selectNode = useSelectNode(projectId)
  const setEnding = useSetEnding(projectId)
  const deleteNode = useDeleteNode(projectId)
  const generateCandidates = useGenerateCandidates(projectId)

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [newNodeOpen, setNewNodeOpen] = useState(false)
  const [newNodeParent, setNewNodeParent] = useState<StoryNode | null>(null)
  const [generateOpen, setGenerateOpen] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<StoryNode | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  const nodes = treeQuery.data?.nodes ?? []
  const activePath = treeQuery.data?.active_path ?? []
  const activeNodeId = treeQuery.data?.active_node_id ?? null
  const nodeCount = treeQuery.data?.node_count ?? 0

  // 没有主动选中（或选中的节点已被删）时，详情面板回落到当前路径末端。
  const selectedNode =
    nodes.find((node) => node.id === selectedNodeId) ??
    nodes.find((node) => node.id === activeNodeId)
  const targetNode = selectedNode
  const candidates = selectedNode
    ? nodes.filter((node) => node.parent_id === selectedNode.id && node.status === 'candidate')
    : []

  function openNewNode(parent: StoryNode | null) {
    setNewNodeParent(parent)
    setNewNodeOpen(true)
  }

  async function handleSelectNode(nodeId: string) {
    setActionError(null)
    try {
      await selectNode.mutateAsync(nodeId)
    } catch (error) {
      setActionError(readableError(error, '切换路径失败，请重试'))
    }
  }

  async function handleToggleEnding() {
    if (!targetNode) {
      return
    }
    setActionError(null)
    try {
      await setEnding.mutateAsync({
        nodeId: targetNode.id,
        isEnding: !targetNode.is_ending,
      })
    } catch (error) {
      setActionError(readableError(error, '标记结束失败，请重试'))
    }
  }

  async function handleRegenerate() {
    if (!selectedNode) {
      return
    }
    setActionError(null)
    try {
      await generateCandidates.mutateAsync({
        nodeId: selectedNode.id,
        payload: { count: 3 },
      })
    } catch (error) {
      setActionError(readableError(error, '生成候选失败，请重试'))
    }
  }

  async function handleDelete() {
    if (!deleteTarget) {
      return
    }
    setActionError(null)
    try {
      await deleteNode.mutateAsync(deleteTarget.id)
      setSelectedNodeId(null)
      setDeleteTarget(null)
    } catch (error) {
      setActionError(readableError(error, '删除节点失败，请重试'))
    }
  }

  if (treeQuery.isPending) {
    return (
      <div className="flex h-64 items-center justify-center text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="mr-2 size-4 animate-spin" />
        正在加载故事树…
      </div>
    )
  }

  if (treeQuery.isError) {
    return (
      <div className="flex h-64 flex-col items-center justify-center gap-3 rounded-xl border bg-card text-sm">
        <p className="text-muted-foreground">
          {readableError(treeQuery.error, '故事树加载失败')}
        </p>
        <Button variant="outline" size="sm" onClick={() => void treeQuery.refetch()}>
          <RefreshCw aria-hidden="true" />
          重试
        </Button>
      </div>
    )
  }

  const toolbar = (
    <div className="flex flex-wrap items-center gap-2">
      <Badge variant="secondary">当前 {nodeCount} 节点</Badge>
      {nodeCount > 500 ? (
        <span className="text-xs text-muted-foreground">节点较多，建议折叠分支或使用搜索。</span>
      ) : null}
      <div className="ml-auto flex gap-2">
        <Button
          type="button"
          size="sm"
          disabled={!targetNode}
          onClick={() => setGenerateOpen(true)}
        >
          <Sparkles aria-hidden="true" />
          生成分支
        </Button>
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={!targetNode || setEnding.isPending}
          onClick={() => void handleToggleEnding()}
        >
          <Flag aria-hidden="true" />
          {targetNode?.is_ending ? '取消结束' : '标记结束'}
        </Button>
      </div>
    </div>
  )

  return (
    <div className="space-y-4">
      {toolbar}

      {actionError ? (
        <p className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {actionError}
        </p>
      ) : null}

      {nodes.length === 0 ? (
        <div className="flex min-h-64 flex-col items-center justify-center gap-3 rounded-xl border border-dashed bg-card px-6 py-12 text-center">
          <h2 className="text-base font-semibold">还没有根节点</h2>
          <p className="max-w-md text-sm text-muted-foreground">
            W1 先手动写下故事的开场；AI 开篇候选在 W2 接入。根节点会自动进入当前路径。
          </p>
          <Button type="button" size="sm" onClick={() => openNewNode(null)}>
            <Plus aria-hidden="true" />
            写第一个节点
          </Button>
        </div>
      ) : (
        <>
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
            <div className="h-[520px] overflow-hidden rounded-xl border bg-card">
              <TreeCanvas
                nodes={nodes}
                activePath={activePath}
                activeNodeId={activeNodeId}
                selectedNodeId={selectedNode?.id ?? null}
                onSelectNode={setSelectedNodeId}
              />
            </div>
            <div className="h-[520px] overflow-hidden rounded-xl border bg-card">
              <NodeDetailPanel
                key={selectedNode?.id ?? 'empty'}
                projectId={projectId}
                node={selectedNode}
                isActiveNode={Boolean(selectedNode && selectedNode.id === activeNodeId)}
                onBranch={openNewNode}
                onDelete={setDeleteTarget}
              />
            </div>
          </div>

          <CandidatePanel
            parent={selectedNode}
            candidates={candidates}
            isGenerating={generateCandidates.isPending}
            selectingId={selectNode.isPending ? (selectNode.variables ?? null) : null}
            onRegenerate={() => void handleRegenerate()}
            onWriteOwn={() => openNewNode(selectedNode ?? null)}
            onEditCandidate={(node) => setSelectedNodeId(node.id)}
            onSelectCandidate={(node) => void handleSelectNode(node.id)}
          />
        </>
      )}

      <NewNodeDialog
        open={newNodeOpen}
        onOpenChange={setNewNodeOpen}
        projectId={projectId}
        parent={newNodeParent}
        onCreated={(node) => setSelectedNodeId(node.id)}
      />

      <GenerateCandidatesDialog
        open={generateOpen}
        onOpenChange={setGenerateOpen}
        projectId={projectId}
        node={targetNode ?? null}
      />

      <Dialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) {
            setDeleteTarget(null)
          }
        }}
        title="删除节点"
        description={
          deleteTarget
            ? `将删除「${deleteTarget.title}」及其所有子分支，不能撤销。`
            : undefined
        }
      >
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => setDeleteTarget(null)}>
            取消
          </Button>
          <Button
            type="button"
            variant="destructive"
            disabled={deleteNode.isPending}
            onClick={() => void handleDelete()}
          >
            {deleteNode.isPending ? <Loader2 aria-hidden="true" className="animate-spin" /> : null}
            确认删除
          </Button>
        </div>
      </Dialog>
    </div>
  )
}