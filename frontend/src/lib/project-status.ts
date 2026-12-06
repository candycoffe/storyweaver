import type { ProjectStatus } from '@/api/types'

/**
 * 3.10 作品库状态的前端单一真相。
 *
 * 为什么状态文案写在前端而不是后端：它是纯展示映射（颜色、措辞、顺序），
 * 后端只负责校验取值。两边各写一份枚举是必要的，但**「四个状态是什么、
 * 谁排在前面」只能有一处**——所以这里导出有序数组，筛选条与下拉都从它生成。
 */
export interface ProjectStatusMeta {
  value: ProjectStatus
  label: string
  /** 卡片徽标的样式变体；与 `Badge` 的 variant 一一对应。 */
  tone: 'default' | 'secondary' | 'outline' | 'success' | 'warning'
  /** 筛选条上的简短说明，鼠标悬停可见。 */
  hint: string
}

export const PROJECT_STATUSES: readonly ProjectStatusMeta[] = [
  {
    value: 'writing',
    label: '写作中',
    tone: 'default',
    hint: '正在推进的项目',
  },
  {
    value: 'paused',
    label: '搁置',
    tone: 'warning',
    hint: '暂时放下，还想回来写',
  },
  {
    value: 'done',
    label: '已完成',
    tone: 'success',
    hint: '正文已经写完',
  },
  {
    value: 'archived',
    label: '已归档',
    tone: 'outline',
    hint: '从作品库收起来，随时可以恢复',
  },
] as const

const STATUS_BY_VALUE = new Map(PROJECT_STATUSES.map((meta) => [meta.value, meta]))

export function statusMeta(value: string | null | undefined): ProjectStatusMeta {
  // 未知状态不抛错：老库/新版本 App 都可能给出这里没有的值，
  // 显示成原文比让整个列表崩掉好。
  const known = value ? STATUS_BY_VALUE.get(value as ProjectStatus) : undefined
  if (known) {
    return known
  }
  return {
    value: (value as ProjectStatus) ?? 'writing',
    label: value || '未设置',
    tone: 'secondary',
    hint: '',
  }
}

/** 排序选项：顺序即下拉里的顺序，默认项排第一。 */
export const PROJECT_SORTS = [
  { value: 'updated_desc', label: '最近编辑' },
  { value: 'created_desc', label: '最近创建' },
  { value: 'words_desc', label: '字数最多' },
  { value: 'title_asc', label: '标题' },
] as const

export type ProjectSortValue = (typeof PROJECT_SORTS)[number]['value']