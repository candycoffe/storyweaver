import { useEffect, useMemo, useRef } from 'react'
import {
  Background,
  Controls,
  MarkerType,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'

import type { StoryNode } from '@/api/types'
import { layoutStoryTree, type StoryFlowNode } from '@/lib/tree-graph'

import { StoryNodeCard } from './story-node'

const NODE_TYPES = { story: StoryNodeCard }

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
}

/**
 * 取景控制：新增节点时只把新分支装进取景框，不走整树缩放；
 * 路径切换/选中/删除等结构变化才整树取景；无关 refetch 不动镜头。
 * 首屏由 ReactFlow 的 fitView prop 处理，这里首次挂载不额外取景。
 */
function TreeViewportController({ nodes, signature }: TreeViewportControllerProps) {
  const { fitView } = useReactFlow()
  const previousRef = useRef<{ ids: Set<string>; signature: string } | null>(null)

  // 首屏取景：容器宽度可能在挂载后才测量出来（窄屏/侧栏折叠时尤其明显），
  // 所以挂载后再补一次取景，避免出现“画布空白、节点跑到视口外”。
  useEffect(() => {
    const timer = window.setTimeout(() => {
      void fitView({ padding: 0.28, duration: 0, maxZoom: 0.9 })
    }, 80)
    return () => window.clearTimeout(timer)
    // 只在挂载时补一次，后续由下面的结构变化逻辑接管。
  }, [fitView])

  useEffect(() => {
    const currentIds = new Set(nodes.map((node) => node.id))
    const previous = previousRef.current
    previousRef.current = { ids: currentIds, signature }

    // 首次挂载交给上面的补取景，避免与结构变化逻辑重复。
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
        void fitView({ nodes: targetNodes, padding: 0.35, duration: 300, maxZoom: 1 })
      }, 0)
      return () => window.clearTimeout(timer)
    }

    // 路径切换、选中、删除或整树替换：沿用整树取景。
    const timer = window.setTimeout(() => {
      void fitView({ padding: 0.2, duration: 200 })
    }, 0)
    return () => window.clearTimeout(timer)
  }, [nodes, signature, fitView])

  return null
}

/** React Flow 画布：dagre 自动布局、当前路径高亮、minimap（设计说明 2.2）。 */
export function TreeCanvas({
  nodes,
  activePath,
  activeNodeId,
  selectedNodeId,
  onSelectNode,
}: TreeCanvasProps) {
  const { flowNodes, flowEdges } = useMemo(() => {
    const positions = layoutStoryTree(nodes)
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
          markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14 },
          style: onPath
            ? { strokeWidth: 2 }
            : { strokeDasharray: '4 4', opacity: 0.6 },
          className: onPath ? 'stroke-primary' : 'stroke-muted-foreground',
        },
      ]
    })

    return { flowNodes: nextNodes, flowEdges: nextEdges }
  }, [nodes, activePath, activeNodeId, selectedNodeId])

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
        fitViewOptions={{ padding: 0.28 }}
        minZoom={0.45}
        maxZoom={1.5}
      >
        <Background gap={16} />
        <Controls showInteractive={false} />
        <TreeViewportController nodes={nodes} signature={signature} />
      </ReactFlow>
    </ReactFlowProvider>
  )
}