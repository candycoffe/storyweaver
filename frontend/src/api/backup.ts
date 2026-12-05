import { useMutation, useQuery } from '@tanstack/react-query'

import { API_PREFIX } from '@/lib/base-path'

import { apiFetch } from './http'

export const backupHintKey = (projectId: string) =>
  ['projects', projectId, 'backup-hint'] as const

/** 完整备份与交接包的区别（文案来自后端，避免两端各写一套）。 */
export interface BackupHint {
  export: {
    label: string
    path: string
    purpose: string
    recoverable: boolean
    contents: string
  }
  backup: {
    label: string
    path: string
    purpose: string
    recoverable: boolean
    contents: string
    omitted_tables: Record<string, string>
  }
}

export function useBackupHint(projectId: string) {
  return useQuery({
    queryKey: backupHintKey(projectId),
    queryFn: () => apiFetch<BackupHint>(`/projects/${projectId}/backup/hint`),
    retry: false,
    // 内容是固定的说明文字，不需要反复取。
    staleTime: Infinity,
  })
}

export function backupDownloadUrl(projectId: string): string {
  return `${API_PREFIX}/projects/${projectId}/backup`
}

export type ArchiveIssueLevel = 'error' | 'warning'

export interface ArchiveIssue {
  level: ArchiveIssueLevel
  code: string
  message: string
  detail: Record<string, unknown>
}

export interface ArchiveTable {
  name: string
  rows: number
}

/** 备份包预览结果：先看清楚，再决定要不要真恢复。 */
export interface ArchiveInspect {
  format: string | null
  archive_version: string | null
  schema_version: number | null
  current_schema_version: number
  app_version: string | null
  exported_at: string | null
  project_title: string | null
  project_id: string | null
  compatible: boolean
  tables: ArchiveTable[]
  omitted_tables: Record<string, string>
  attachments: { count: number; bytes: number }
  issues: ArchiveIssue[]
}

export interface ArchiveQueueReset {
  table: string
  id: string | null
  from_status: string
  to_status: string
}

export interface ArchiveAutoBackup {
  path: string
  bytes: number
  note: string
}

export interface ArchiveRestore {
  project_id: string
  mode: string
  title: string
  tables: Record<string, number>
  total_rows: number
  attachments: { restored: number; declared: number }
  exported_at: string | null
  source_schema_version: number | null
  warnings: ArchiveIssue[]
  /** 执行队列（台账同步、拆镜、Agent Run）没有恢复运行态的那些行。 */
  queue_resets: ArchiveQueueReset[]
  /** 覆盖式恢复前自动写下的备份；copy 模式为 null。 */
  auto_backup: ArchiveAutoBackup | null
}

/** 上传备份包做预览。只读：后端不写库，失败也不改任何数据。 */
export function useInspectArchive() {
  return useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData()
      form.append('file', file)
      return apiFetch<ArchiveInspect>('/archive:inspect', {
        method: 'POST',
        body: form,
      })
    },
  })
}

export interface RestorePayload {
  file: File
  /** copy（默认，另存为新项目）/ replace（覆盖当前项目）。 */
  mode: 'copy' | 'replace'
  title?: string
}

/**
 * 恢复备份。
 *
 * `mode` 走 Form 而不是 query：这是有副作用、且 replace 不可逆的操作，
 * 参数放在请求体里能和文件一起提交，避免「URL 被复制后重放」这种误触。
 */
export function useRestoreArchive(projectId: string) {
  return useMutation({
    mutationFn: async (payload: RestorePayload) => {
      const form = new FormData()
      form.append('file', payload.file)
      form.append('mode', payload.mode)
      if (payload.title) form.append('title', payload.title)
      return apiFetch<ArchiveRestore>(
        `/projects/${projectId}/backup:restore`,
        { method: 'POST', body: form },
      )
    },
  })
}