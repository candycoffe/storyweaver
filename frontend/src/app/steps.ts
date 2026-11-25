export interface ProjectStep {
  segment: string
  label: string
  index: number
}

/** 项目内 6 步，与设计说明第 1 节路由一一对应。 */
export const PROJECT_STEPS: readonly ProjectStep[] = [
  { segment: 'setup', label: '项目设置', index: 1 },
  { segment: 'tree', label: '故事树', index: 2 },
  { segment: 'manuscript', label: '正文', index: 3 },
  { segment: 'bible', label: '设定集', index: 4 },
  { segment: 'shots', label: '分镜', index: 5 },
  { segment: 'export', label: '导出', index: 6 },
] as const

export function findStepByPath(pathname: string, projectId: string): ProjectStep | undefined {
  return PROJECT_STEPS.find((step) =>
    pathname.startsWith(`/projects/${projectId}/${step.segment}`),
  )
}