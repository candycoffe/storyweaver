import { useEffect, useMemo } from 'react'
import {
  Background,
  Controls,
  MarkerType,
  MiniMap,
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

/** 节点增删或路径变化后把整棵树重新装进取景框。 */
function FitViewOnTreeChange({ signature }: { signature: string }) {
  const { fitView } = useReactFlow()

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void fitView({ padding: 0.2, duration: 200 })
    }, 0)
    return () => window.clearTimeout(timer)
  }, [signature, fitView])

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
        onNodeClick={(_event, node) => onSelectNode(node.id)}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable
        fitView
        fitViewOptions={{ padding: 0.2 }}
        minZoom={0.55}
        maxZoom={1.5}
      >
        <Background gap={16} />
        <MiniMap
          pannable
          zoomable
          className="!bg-card"
          maskColor="var(--muted)"
          nodeColor={(node: StoryFlowNode) =>
            node.data.onActivePath ? 'var(--primary)' : 'var(--muted-foreground)'
          }
        />
        <Controls showInteractive={false} />
        <FitViewOnTreeChange signature={signature} />
      </ReactFlow>
    </ReactFlowProvider>
  )
}