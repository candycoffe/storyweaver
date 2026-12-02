export interface ProjectStep {
  segment: string
  label: string
  index: number
}

/** 项目内 8 步，与设计说明第 1 节路由一一对应（v0.2 新增叙事台账；12.14 新增大纲）。 */
export const PROJECT_STEPS: readonly ProjectStep[] = [
  { segment: 'setup', label: '项目设置', index: 1 },
  { segment: 'outline', label: '大纲', index: 2 },
  { segment: 'tree', label: '故事树', index: 3 },
  { segment: 'manuscript', label: '正文', index: 4 },
  { segment: 'ledger', label: '叙事台账', index: 5 },
  { segment: 'bible', label: '视觉设定', index: 6 },
  { segment: 'shots', label: '分镜', index: 7 },
  { segment: 'export', label: '导出', index: 8 },
] as const

export function findStepByPath(pathname: string, projectId: string): ProjectStep | undefined {
  return PROJECT_STEPS.find((step) =>
    pathname.startsWith(`/projects/${projectId}/${step.segment}`),
  )
}
