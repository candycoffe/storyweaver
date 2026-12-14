import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'
import { projectListQueryKey } from './projects'
import { treeQueryKey } from './tree'
import type {
  ReplaceApplyResult,
  ReplaceBatch,
  ReplacePreviewResult,
  TextSearchResult,
} from './types'

export const searchQueryKey = (projectId: string) =>
  ['projects', projectId, 'search'] as const

export interface SearchParams {
  query: string
  scope: 'path' | 'all' | 'history'
  includeHistory?: boolean
}

/**
 * 全文搜索（方案 §3.7）。
 *
 * `enabled` 由调用方控制：空关键词不发请求（后端 `min_length=1` 会 422，
 * 每次输入都报错反而干扰作者）。
 */
export function useTextSearch(projectId: string, params: SearchParams) {
  const query = params.query.trim()
  return useQuery({
    queryKey: [...searchQueryKey(projectId), params.scope, params.includeHistory, query],
    queryFn: () => {
      const search = new URLSearchParams({
        q: query,
        scope: params.scope,
        include_history: String(Boolean(params.includeHistory)),
      })
      return apiFetch<TextSearchResult>(
        `/projects/${projectId}/search?${search.toString()}`,
      )
    },
    enabled: query.length > 0,
    retry: false,
    // 搜索是显式的"我按了一下"，不需要窗口聚焦就重跑。
    refetchOnWindowFocus: false,
  })
}

export interface PreviewPayload {
  find: string
  replace: string
  nodeIds: string[]
}

/** 替换预览：只读，不写库。 */
export function usePreviewReplace(projectId: string) {
  return useMutation({
    mutationFn: (payload: PreviewPayload) =>
      apiFetch<ReplacePreviewResult>(
        `/projects/${projectId}/search/preview`,
        {
          method: 'POST',
          body: JSON.stringify({
            find: payload.find,
            replace: payload.replace,
            node_ids: payload.nodeIds,
          }),
        },
      ),
  })
}

export interface ApplyPayload {
  find: string
  replace: string
  items: { nodeId: string; beforeHash: string; expectedHits: number }[]
}

/**
 * 应用替换：逐章保存，任一失败即停下。
 *
 * 把预览得到的 hash 与命中数一起带回，后端据此判断"预览后有没有被改过"。
 * 不带这两项也能调通，但那就失去了防覆盖的保护，前端不应省略。
 */
export function useApplyReplace(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: ApplyPayload) =>
      apiFetch<ReplaceApplyResult>(
        `/projects/${projectId}/search/replace`,
        {
          method: 'POST',
          body: JSON.stringify({
            find: payload.find,
            replace: payload.replace,
            items: payload.items.map((item) => ({
              node_id: item.nodeId,
              before_hash: item.beforeHash,
              expected_hits: item.expectedHits,
            })),
          }),
        },
      ),
    onSuccess: () => {
      // 正文变了：树、项目详情、搜索缓存都要失效。
      void queryClient.invalidateQueries({ queryKey: projectListQueryKey, refetchType: 'none' })
      void queryClient.invalidateQueries({ queryKey: treeQueryKey(projectId) })
      void queryClient.invalidateQueries({ queryKey: searchQueryKey(projectId) })
    },
  })
}

/** 一键撤销：写回替换前正文，创建新 revision。 */
export function useRevertBatch(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (batchId: string) =>
      apiFetch<ReplaceApplyResult>(
        `/projects/${projectId}/search/batches/${batchId}:revert`,
        { method: 'POST' },
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: projectListQueryKey, refetchType: 'none' })
      void queryClient.invalidateQueries({ queryKey: treeQueryKey(projectId) })
      void queryClient.invalidateQueries({ queryKey: searchQueryKey(projectId) })
      void queryClient.invalidateQueries({ queryKey: batchListQueryKey(projectId) })
    },
  })
}

export const batchListQueryKey = (projectId: string) =>
  ['projects', projectId, 'search', 'batches'] as const

export function useReplaceBatches(projectId: string) {
  return useQuery({
    queryKey: batchListQueryKey(projectId),
    queryFn: () =>
      apiFetch<ReplaceBatch[]>(`/projects/${projectId}/search/batches`),
    retry: false,
  })
}