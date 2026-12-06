import { useMutation, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'
import { treeQueryKey } from './tree'
import type {
  ImportApplyResult,
  ImportLedgerResult,
  ImportPreview,
} from './types'

/**
 * 外部稿件导入（方案 §3.11）：先预览章节映射，再由作者确认落库。
 *
 * 上传用 FormData：`apiFetch` 只在 body 不是 FormData 时设 JSON
 * Content-Type，所以这里直接传即可，不要手工设 header（会把 multipart
 * 的 boundary 覆盖掉）。
 */
export function usePreviewTextImport(projectId: string) {
  return useMutation({
    mutationFn: async (payload: { file: File; format: 'auto' | 'txt' | 'md' }) => {
      const body = new FormData()
      body.append('file', payload.file)
      return apiFetch<ImportPreview>(
        `/projects/${projectId}/import:text:preview?format=${payload.format}`,
        { method: 'POST', body },
      )
    },
  })
}

export function useApplyTextImport(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: {
      chapters: { title: string; content: string }[]
      mode: 'append' | 'branch'
    }) =>
      apiFetch<ImportApplyResult>(
        `/projects/${projectId}/import:text:apply`,
        {
          method: 'POST',
          body: JSON.stringify(payload),
        },
      ),
    onSuccess: () => {
      // 树变了：路径、节点数、目录都要重取。
      void queryClient.invalidateQueries({ queryKey: treeQueryKey(projectId) })
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId, 'outline'],
      })
    },
  })
}

/** 把导入的章节纳入台账（逐章一次提取；显式触发，带成本提示）。 */
export function useImportLedgerSync(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: { nodeIds: string[] }) =>
      apiFetch<ImportLedgerResult>(
        `/projects/${projectId}/import:text:ledger`,
        { method: 'POST', body: JSON.stringify({ node_ids: payload.nodeIds }) },
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['projects', projectId, 'ledger'] })
      void queryClient.invalidateQueries({ queryKey: treeQueryKey(projectId) })
    },
  })
}
