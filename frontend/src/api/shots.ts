import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useTakeGenerationSettings } from '@/lib/generation-settings'

import { apiFetch } from './http'
import type {
  Shot,
  ShotChecksResult,
  ShotCreate,
  ShotGenerate,
  ShotList,
  ShotLockResult,
  ShotPlanJob,
  ShotPlanRequest,
  ShotUpdate,
  StoryTree,
} from './types'

export const shotsQueryKey = (projectId: string, pathKey?: string | null) =>
  pathKey === undefined
    ? ['projects', projectId, 'shots'] as const
    : ['projects', projectId, 'shots', 'current', pathKey] as const

export const shotChecksQueryKey = (projectId: string, pathKey?: string | null) =>
  pathKey === undefined
    ? ['projects', projectId, 'shots', 'checks'] as const
    : ['projects', projectId, 'shots', 'checks', 'current', pathKey] as const

function expectedLeafQuery(pathKey: string | null, scoped = false) {
  if (pathKey === null) throw new Error('当前路径尚未加载，请刷新后操作。')
  const expected = 'expected_active_leaf=' + encodeURIComponent(pathKey)
  return scoped ? '?current_path=true&' + expected : '?' + expected
}

/** Take a fresh, exact leaf from the actual tree rather than an old project cache. */
export function useShotActivePath(projectId: string) {
  return useQuery({
    queryKey: ['projects',projectId,'shots-path-snapshot'],
    queryFn: () => apiFetch<StoryTree>(`/projects/${projectId}/tree?include_content=false`),
    staleTime: 0,
    refetchOnMount:'always',
    retry:false,
  })
}

function useInvalidateShots(projectId: string) {
  const queryClient = useQueryClient()
  return () => {
    void queryClient.invalidateQueries({ queryKey: shotsQueryKey(projectId) })
    void queryClient.invalidateQueries({ queryKey: shotChecksQueryKey(projectId) })
    void queryClient.invalidateQueries({ queryKey: ['projects', projectId] })
  }
}

export function useShots(projectId: string, pathKey: string | null) {
  return useQuery({
    queryKey: shotsQueryKey(projectId, pathKey),
    queryFn: () => apiFetch<ShotList>(`/projects/${projectId}/shots${expectedLeafQuery(pathKey,true)}`),
    enabled: pathKey !== null,
    retry: false,
  })
}

/** 分镜门禁结果：只读，打开检查面板时跑一次（不写库）。 */
export function useShotChecks(projectId: string, pathKey: string | null, enabled = true) {
  return useQuery({
    queryKey: shotChecksQueryKey(projectId, pathKey),
    queryFn: () =>
      apiFetch<ShotChecksResult>(`/projects/${projectId}/shots/checks${expectedLeafQuery(pathKey)}`),
    enabled: enabled && pathKey !== null,
    retry: false,
    staleTime: 5_000,
  })
}

export function useCreateShot(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: (payload: ShotCreate) =>
      apiFetch<Shot>(`/projects/${projectId}/shots`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: invalidate,
  })
}

interface UpdateVariables {
  shotId: string
  payload: ShotUpdate
  expectedRevision?: string
}

export function useUpdateShot(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: ({ shotId, payload, expectedRevision }: UpdateVariables) =>
      apiFetch<Shot>(`/shots/${shotId}${expectedRevision ? `?expected_revision=${encodeURIComponent(expectedRevision)}` : ''}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }),
    onSuccess: invalidate,
  })
}

export function useDeleteShot(projectId: string, pathKey: string | null) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: (shotId: string) =>
      apiFetch<void>(`/shots/${shotId}${expectedLeafQuery(pathKey)}`, { method: 'DELETE' }),
    onSuccess: invalidate,
  })
}

interface GenerateVariables {
  mode: 'prompt' | 'handoff'
  instruction?: string
  replaceExisting?: boolean
}

export function useGenerateShots(projectId: string, pathKey?: string | null) {
  const invalidate = useInvalidateShots(projectId)
  const takeSettings = useTakeGenerationSettings()
  return useMutation({
    mutationFn: ({ mode, instruction, replaceExisting }: GenerateVariables) =>
      apiFetch<ShotGenerate>(`/projects/${projectId}/shots:generate${pathKey===undefined?'':expectedLeafQuery(pathKey)}`, {
        method: 'POST',
        body: JSON.stringify({
          mode,
          instruction: instruction?.trim() || null,
          settings: takeSettings(),
          replace_existing: replaceExisting ?? true,
        }),
      }),
    onSuccess: invalidate,
  })
}

export function useReorderShots(projectId: string, pathKey: string | null) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: (order: string[]) =>
      apiFetch<ShotList>(`/projects/${projectId}/shots/reorder${expectedLeafQuery(pathKey,true)}`, {
        method: 'POST',
        body: JSON.stringify({ order }),
      }),
    onSuccess: invalidate,
  })
}

export function useRewriteNarration(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  const takeSettings = useTakeGenerationSettings()
  return useMutation({
    mutationFn: ({
      shotId,
      instruction,
      preview = false,
    }: {
      shotId: string
      instruction?: string
      preview?: boolean
    }) =>
      apiFetch<Shot>(`/shots/${shotId}/narration:rewrite`, {
        method: 'POST',
        body: JSON.stringify({
          instruction: instruction?.trim() || null,
          settings: takeSettings(),
          preview,
        }),
      }),
    onSuccess: (_result,variables) => {if(!variables.preview)invalidate()},
  })
}

export function useApplyNarration(projectId:string) {
  const invalidate=useInvalidateShots(projectId)
  return useMutation({mutationFn:({shotId,revision,narration}:{shotId:string;revision:string;narration:string|null})=>
    apiFetch<Shot>(`/shots/${shotId}/narration:apply`,{method:'POST',body:JSON.stringify({base_revision:revision,narration})}),onSuccess:invalidate})
}

/** 创建后台拆镜任务；立即返回，进度靠轮询。 */
export function usePlanShots(projectId: string, pathKey: string | null) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: (payload: Partial<ShotPlanRequest>) =>
      apiFetch<ShotPlanJob>(`/projects/${projectId}/shots:plan${expectedLeafQuery(pathKey)}`, {
        method: 'POST',
        // 后端每个字段都有默认值；这里补齐是为了满足生成的类型，
        // 也避免因省略字段而让后端行为随默认值变化而悄悄改变。
        body: JSON.stringify({
          replace_existing: payload.replace_existing ?? true,
          preview: payload.preview ?? false,
          mode: payload.mode ?? 'handoff',
          instruction: payload.instruction ?? null,
          token_budget: payload.token_budget ?? 60_000,
        }),
      }),
    onSuccess: invalidate,
  })
}

const ACTIVE_PLAN_STATUSES = new Set(['pending', 'running'])

/** 轮询拆镜进度；任务终态后自动停止。 */
export function usePlanJobs(projectId: string, pathKey: string | null) {
  return useQuery({ queryKey: ['projects',projectId,'shots-jobs','current',pathKey],
    queryFn: () => apiFetch<ShotPlanJob[]>(`/projects/${projectId}/shots-jobs${expectedLeafQuery(pathKey,true)}`),
    enabled: pathKey !== null, staleTime:0, retry:false })
}

export function usePlanJob(projectId: string, jobId: string | null) {
  return useQuery({
    queryKey: ['projects', projectId, 'shots-job', jobId],
    queryFn: () => apiFetch<ShotPlanJob>(`/shots-jobs/${jobId}`),
    enabled: Boolean(jobId),
    // 终态不再轮询，否则会一直打接口
    refetchInterval: (query) => {
      const status = query.state.data?.status
      return status && ACTIVE_PLAN_STATUSES.has(status) ? 1500 : false
    },
    retry: false,
  })
}

export function useCancelPlan(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (jobId: string) =>
      apiFetch<ShotPlanJob>(`/shots-jobs/${jobId}/cancel`, { method: 'POST' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId, 'shots-job'],
      })
    },
  })
}

export function usePlanPreviewAction(projectId:string, pathKey:string|null) {
  const queryClient=useQueryClient()
  const invalidate=useInvalidateShots(projectId)
  return useMutation({mutationFn:({jobId,action}:{jobId:string;action:'apply'|'discard'|'undo'})=>
    apiFetch<ShotPlanJob>(`/shots-jobs/${jobId}/preview/${action}${expectedLeafQuery(pathKey)}`,{method:'POST'}),
    onSuccess:job=>{
      queryClient.setQueryData(['projects',projectId,'shots-job',job.id],job)
      void queryClient.invalidateQueries({queryKey:['projects',projectId,'shots-jobs']})
      invalidate()
    }})
}

/** 纯代码装配 8 块提示词；不传 block 时整镜重装。 */
export function useAssemblePrompt(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: ({ shotId, block }: { shotId: string; block?: string }) => {
      const query = block ? `?block=${encodeURIComponent(block)}` : ''
      return apiFetch<Shot>(`/shots/${shotId}/prompt:assemble${query}`, {
        method: 'POST',
      })
    },
    onSuccess: invalidate,
  })
}

/** 手工给一镜加一张参考图；加进去的标为 manual，装配不会覆盖。 */
export function useAddBinding(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: ({
      shotId,
      settingItemId,
      image,
      controls,
    }: {
      shotId: string
      settingItemId: string
      image: string
      controls?: string[]
    }) =>
      apiFetch<Shot>(`/shots/${shotId}/bindings`, {
        method: 'POST',
        body: JSON.stringify({
          setting_item_id: settingItemId,
          image,
          controls: controls ?? [],
        }),
      }),
    onSuccess: invalidate,
  })
}

/** 按位置删一张绑定；后端会把后续 order 补齐。 */
export function useRemoveBinding(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: ({ shotId, index }: { shotId: string; index: number }) =>
      apiFetch<Shot>(`/shots/${shotId}/bindings/${index}`, { method: 'DELETE' }),
    onSuccess: invalidate,
  })
}

/** 锁定一镜：锁定后不再接受任何内容改动与重生成覆盖。 */
export function useLockShot(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: (shotId: string) =>
      apiFetch<Shot>(`/shots/${shotId}/lock`, { method: 'POST' }),
    onSuccess: invalidate,
  })
}

/** 解锁；必须显式传 confirm，否则后端回 422。 */
export function useUnlockShot(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: (shotId: string) =>
      apiFetch<Shot>(`/shots/${shotId}/unlock`, {
        method: 'POST',
        body: JSON.stringify({ confirm: true }),
      }),
    onSuccess: invalidate,
  })
}

/** 批量锁定当前路径里可锁的镜头（无阻断错误且有旁白）。 */
export function useLockAllShots(projectId: string, pathKey: string | null) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: () =>
      apiFetch<ShotLockResult>(`/projects/${projectId}/shots:lock${expectedLeafQuery(pathKey,true)}`, {
        method: 'POST',
        body: JSON.stringify({}),
      }),
    onSuccess: invalidate,
  })
}

export function useSplitShot(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: ({
      shotId,
      narration,
      visualDescription,
    }: {
      shotId: string
      narration?: string
      visualDescription?: string
    }) =>
      apiFetch<{ shots: Shot[] }>(`/shots/${shotId}/split`, {
        method: 'POST',
        body: JSON.stringify({
          narration: narration ?? null,
          visual_description: visualDescription ?? null,
        }),
      }),
    onSuccess: invalidate,
  })
}

export function useMergeShots(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: (shotIds: string[]) =>
      apiFetch<Shot>('/shots:merge', {
        method: 'POST',
        body: JSON.stringify({ shot_ids: shotIds }),
      }),
    onSuccess: invalidate,
  })
}