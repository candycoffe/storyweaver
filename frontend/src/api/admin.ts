import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'

export interface AdminOverview {
  users_total: number
  members: number
  guests: number
  admins: number
  disabled: number
  projects_total: number
  nodes_total: number
  shots_total: number
  site_title: string
}

export interface AdminUser {
  id: string
  username: string
  display_name: string
  role: 'admin' | 'member' | 'guest'
  status: 'active' | 'disabled'
  created_at: string
  last_login_at: string | null
  project_count: number
}

export interface AdminProject {
  id: string
  title: string
  owner_id: string | null
  owner_username: string | null
  owner_role: string | null
  status: string
  work_type: string
  updated_at: string
  created_at: string
}

export interface AdminSite {
  site_title: string
  announcement: string
  registration_enabled: boolean
  guest_enabled: boolean
}

export interface AdminMetrics {
  process: {
    pid: number
    started_at: string
    uptime_seconds: number
    requests_total: number
    server_errors: number
    sample_size: number
    p50_ms: number | null
    p95_ms: number | null
  }
  llm: {
    window_hours: number
    calls: number
    succeeded: number
    failed: number
    prompt_tokens: number
    completion_tokens: number
    cost_estimate: number
    latency_p50_ms: number | null
    latency_p95_ms: number | null
  }
  ledger_jobs: {
    pending: number
    running: number
    failed: number
    partial: number
    succeeded: number
  }
}

const key = ['admin'] as const

export function useAdminOverview() {
  return useQuery({
    queryKey: [...key, 'overview'],
    queryFn: () => apiFetch<AdminOverview>('/admin/overview'),
    staleTime: 0,
  })
}

export function useAdminUsers(q: string) {
  return useQuery({
    queryKey: [...key, 'users', q],
    queryFn: () => apiFetch<AdminUser[]>(
      q.trim() ? `/admin/users?q=${encodeURIComponent(q.trim())}` : '/admin/users',
    ),
    staleTime: 0,
  })
}

export function useUpdateUser() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      userId,
      payload,
    }: {
      userId: string
      payload: {
        display_name?: string
        role?: string
        status?: string
        password?: string
      }
    }) =>
      apiFetch<AdminUser>(`/admin/users/${userId}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: key })
    },
  })
}

export function useDeleteUser() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (userId: string) =>
      apiFetch<void>(`/admin/users/${userId}`, { method: 'DELETE' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: key })
    },
  })
}

export function useAdminProjects(q: string, ownerId?: string) {
  const params = new URLSearchParams()
  if (q.trim()) params.set('q', q.trim())
  if (ownerId) params.set('owner_id', ownerId)
  const query = params.toString()
  return useQuery({
    queryKey: [...key, 'projects', q, ownerId ?? ''],
    queryFn: () =>
      apiFetch<AdminProject[]>(
        query ? `/admin/projects?${query}` : '/admin/projects',
      ),
    staleTime: 0,
  })
}

export function useAdminDeleteProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (projectId: string) =>
      apiFetch<void>(`/admin/projects/${projectId}`, { method: 'DELETE' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: key })
    },
  })
}

export function useAdminMetrics() {
  return useQuery({
    queryKey: [...key, 'metrics'],
    queryFn: () => apiFetch<AdminMetrics>('/admin/metrics'),
    staleTime: 0,
  })
}

export function useAdminSite() {
  return useQuery({
    queryKey: [...key, 'site'],
    queryFn: () => apiFetch<AdminSite>('/admin/site'),
    staleTime: 0,
  })
}

export function useUpdateSite() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: Partial<AdminSite>) =>
      apiFetch<AdminSite>('/admin/site', {
        method: 'PUT',
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: key })
      void queryClient.invalidateQueries({ queryKey: ['auth', 'me'] })
    },
  })
}
