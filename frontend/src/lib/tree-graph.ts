import dagre from '@dagrejs/dagre'
import type { Node } from '@xyflow/react'

import type { StoryNode } from '@/api/types'

/** 画布节点固定尺寸；dagre 需要尺寸才能计算间距。 */
export const STORY_NODE_WIDTH = 224
export const STORY_NODE_HEIGHT = 104

export interface StoryNodeData extends Record<string, unknown> {
  title: string
  summary: string
  status: StoryNode['status']
  onActivePath: boolean
  isActive: boolean
  isEnding: boolean
}

export type StoryFlowNode = Node<StoryNodeData, 'story'>

export interface Point {
  x: number
  y: number
}

/**
 * 用 dagre 自上而下排布整棵树（设计说明 2.2）。
 * 父节点被删导致悬空时忽略该边，节点仍然显示。
 */
export function layoutStoryTree(nodes: StoryNode[]): Map<string, Point> {
  const graph = new dagre.graphlib.Graph()
  graph.setDefaultEdgeLabel(() => ({}))
  graph.setGraph({ rankdir: 'TB', nodesep: 40, ranksep: 64 })

  const knownIds = new Set(nodes.map((node) => node.id))
  for (const node of nodes) {
    graph.setNode(node.id, { width: STORY_NODE_WIDTH, height: STORY_NODE_HEIGHT })
  }
  for (const node of nodes) {
    if (node.parent_id !== null && knownIds.has(node.parent_id)) {
      graph.setEdge(node.parent_id, node.id)
    }
  }

  dagre.layout(graph)

  const positions = new Map<string, Point>()
  for (const node of nodes) {
    const laidOut = graph.node(node.id)
    positions.set(node.id, {
      x: laidOut.x - STORY_NODE_WIDTH / 2,
      y: laidOut.y - STORY_NODE_HEIGHT / 2,
    })
  }
  return positions
}