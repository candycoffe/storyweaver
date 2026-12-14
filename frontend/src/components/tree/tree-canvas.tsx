import { useEffect, useMemo, useRef } from 'react'
import {
  Background,
  Controls,
  MarkerType,
  Panel,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'

import { LocateFixed } from 'lucide-react'

import { Button } from '@/components/ui/button'
import type { StoryNode } from '@/api/types'
import { layoutStoryTree, type StoryFlowNode } from '@/lib/tree-graph'

import { StoryNodeCard } from './story-node'

const NODE_TYPES = { story: StoryNodeCard }
// 为底部缩放和定位控件留空，避免遮住最下方的节点。
const CANVAS_PADDING = { top: '22px', bottom: '68px', left: '18px', right: '18px' } as const

interface TreeCanvasProps {
  nodes: StoryNode[]
  activePath: string[]
  activeNodeId: string | null
  selectedNodeId: string | null
  onSelectNode: (nodeId: string) => void
}

function edgeId(parentId: string, childId: string): string {
  return `${parentId}->${childId}`
}

interface TreeViewportControllerProps {
  nodes: StoryNode[]
  signature: string
  selectedNodeId: string | null
}

/** 短篇直接展示全树，长篇先对准所选章节，保留手动平移和缩放。 */
function TreeViewportController({ nodes, signature, selectedNodeId }: TreeViewportControllerProps) {
  const { fitView, viewportInitialized } = useReactFlow()
  const framed = useRef(false)
  const previousRef = useRef<{ ids: Set<string>; signature: string } | null>(null)

  useEffect(() => {
    if (!viewportInitialized || framed.current) return
    // 等画布和节点都完成首轮布局，避免在容器宽高仍为 0 时取景。
    const frame = window.requestAnimationFrame(() => {
      framed.current = true
      const large = nodes.length > (window.matchMedia('(max-width: 48rem)').matches ? 2 : 4)
      void fitView({
        nodes: large && selectedNodeId ? [{ id: selectedNodeId }] : undefined,
        padding: CANVAS_PADDING,
        maxZoom: 1.06,
      })
    })
    return () => window.cancelAnimationFrame(frame)
  }, [viewportInitialized, fitView, nodes.length, selectedNodeId])

  useEffect(() => {
    const currentIds = new Set(nodes.map((node) => node.id))
    const previous = previousRef.current
    previousRef.current = { ids: currentIds, signature }

    // 首次挂载交给上面的取景，避免与结构变化逻辑重复。
    if (previous === null) {
      return
    }

    const added = nodes.filter((node) => !previous.ids.has(node.id))
    const removed = Array.from(previous.ids).some((id) => !currentIds.has(id))
    const hasOldNodes = nodes.some((node) => previous.ids.has(node.id))

    // 保存、标记结束等无关 refetch：节点集合与 signature 都没变，不取景。
    if (added.length === 0 && !removed && signature === previous.signature) {
      return
    }

    if (added.length > 0 && hasOldNodes) {
      // 新增分支：只框住新节点和它们的父节点，避免整树缩放把新分支拉远。
      const focusIds = new Set(added.map((node) => node.id))
      for (const node of added) {
        if (node.parent_id !== null && currentIds.has(node.parent_id)) {
          focusIds.add(node.parent_id)
        }
      }
      const targetNodes = Array.from(focusIds).map((id) => ({ id }))
      const timer = window.setTimeout(() => {
        void fitView({ nodes: targetNodes, padding: CANVAS_PADDING, duration: 300, maxZoom: 1 })
      }, 0)
      return () => window.clearTimeout(timer)
    }

    // 路径改变或节点移除后，仍要能看清详情对应的节点。
    const timer = window.setTimeout(() => {
      void fitView({
        nodes: nodes.length > 4 && selectedNodeId ? [{ id: selectedNodeId }] : undefined,
        padding: CANVAS_PADDING,
        duration: 200,
        maxZoom: 1.06,
      })
    }, 0)
    return () => window.clearTimeout(timer)
  }, [nodes, signature, fitView, selectedNodeId])

  return selectedNodeId ? (
    <Panel position="bottom-right">
      <Button
        size="sm"
        variant="outline"
        className="bg-card/95 text-primary"
        onClick={() => void fitView({ nodes: [{ id: selectedNodeId }], padding: CANVAS_PADDING, maxZoom: 1.15 })}
      >
        <LocateFixed aria-hidden="true" />
        定位所选
      </Button>
    </Panel>
  ) : null
}

/** React Flow 画布：dagre 自动布局、当前路径高亮、定位所选节点。 */
export function TreeCanvas({
  nodes,
  activePath,
  activeNodeId,
  selectedNodeId,
  onSelectNode,
}: TreeCanvasProps) {
  // 选择已有节点只改变样式，不需要再次运行 dagre。
  const positions = useMemo(() => layoutStoryTree(nodes), [nodes])
  const { flowNodes, flowEdges } = useMemo(() => {
    const pathSet = new Set(activePath)
    const pathEdges = new Set<string>()
    for (let index = 1; index < activePath.length; index += 1) {
      pathEdges.add(edgeId(activePath[index - 1], activePath[index]))
    }

    const nextNodes: StoryFlowNode[] = nodes.map((node) => {
      const position = positions.get(node.id) ?? { x: 0, y: 0 }
      return {
        id: node.id,
        type: 'story',
        position,
        selected: node.id === selectedNodeId,
        data: {
          title: node.title,
          summary: node.summary,
          status: node.status,
          onActivePath: pathSet.has(node.id),
          isActive: node.id === activeNodeId,
          isEnding: node.is_ending,
        },
      }
    })

    const nextEdges: Edge[] = nodes.flatMap((node) => {
      if (node.parent_id === null) {
        return []
      }
      const id = edgeId(node.parent_id, node.id)
      const onPath = pathEdges.has(id)
      return [
        {
          id,
          source: node.parent_id,
          target: node.id,
          type: 'smoothstep',
          markerEnd: {
            type: MarkerType.ArrowClosed,
            width: 14,
            height: 14,
            color: onPath ? 'var(--primary)' : 'var(--muted-foreground)',
          },
          style: onPath
            ? { stroke: 'var(--primary)', strokeWidth: 2 }
            : { stroke: 'var(--muted-foreground)', strokeDasharray: '4 4', opacity: 0.6 },
        },
      ]
    })

    return { flowNodes: nextNodes, flowEdges: nextEdges }
  }, [nodes, positions, activePath, activeNodeId, selectedNodeId])

  const signature = `${nodes.length}:${activePath.length}:${activeNodeId ?? ''}`

  return (
    <ReactFlowProvider>
      <ReactFlow
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={NODE_TYPES}
        // 容器高度由外面的卡片决定，这里用绝对定位铺满：
        // 百分比高度在「父级只有 min-height」时解析不出来，会导致画布 0 高。
        className="!absolute inset-0"
        onNodeClick={(_event, node) => onSelectNode(node.id)}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable
        fitView
        fitViewOptions={{ padding: CANVAS_PADDING, maxZoom: 1.06 }}
        ariaLabelConfig={{
          'controls.ariaLabel': '画布操作',
          'controls.zoomIn.ariaLabel': '放大',
          'controls.zoomOut.ariaLabel': '缩小',
          'controls.fitView.ariaLabel': '查看全树',
        }}
        minZoom={0.002}
        maxZoom={1.5}
      >
        <Background gap={16} />
        <Controls orientation="horizontal" showInteractive={false} fitViewOptions={{ padding: CANVAS_PADDING, maxZoom: 1.1 }} />
        <TreeViewportController nodes={nodes} signature={signature} selectedNodeId={selectedNodeId} />
      </ReactFlow>
    </ReactFlowProvider>
  )
}