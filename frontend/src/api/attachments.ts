import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'
import { settingsQueryKey } from './settings'
import type { AttachmentCleanupResult, AttachmentOrphanPreview } from './types'

export const orphanAttachmentsQueryKey = (projectId: string) =>
  ['projects', projectId, 'attachments', 'orphans'] as const

/** 孤儿附件预览（只读）。
 *
 * `staleTime: 0`：孤儿取决于磁盘与数据库的当前差异，每次打开都要重新扫，
 * 不能拿上次的残留当现状。
 */
export function useOrphanAttachments(projectId: string, enabled = true) {
  return useQuery({
    queryKey: orphanAttachmentsQueryKey(projectId),
    queryFn: () =>
      apiFetch<AttachmentOrphanPreview>(`/projects/${projectId}/attachments:orphans`),
    enabled,
    retry: false,
    staleTime: 0,
  })
}

/** 按预览结果清理孤儿附件；只删勾选的那几条，后端执行时还会重算引用集。 */
export function useCleanupOrphanAttachments(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (paths: string[]) =>
      apiFetch<AttachmentCleanupResult>(
        `/projects/${projectId}/attachments:orphans:cleanup`,
        {
          method: 'POST',
          body: JSON.stringify({ paths, confirm: true }),
        },
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: orphanAttachmentsQueryKey(projectId),
      })
      void queryClient.invalidateQueries({ queryKey: settingsQueryKey(projectId) })
    },
  })
}
