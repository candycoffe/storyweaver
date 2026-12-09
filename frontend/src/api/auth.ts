import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'

export interface AuthUser {
  id: string
  username: string
  display_name: string
  role: 'admin' | 'member' | 'guest'
  status: 'active' | 'disabled'
}

export interface SitePublic {
  auth_mode: 'local' | 'multi_user'
  site_title: string
  announcement: string
  registration_enabled: boolean
  guest_enabled: boolean
}

export interface MeResponse {
  auth_mode: 'local' | 'multi_user'
  user: AuthUser | null
  site: SitePublic
}

export const meQueryKey = ['auth', 'me'] as const

/** 当前身份与站点开关；staleTime=0，切页/切账号后立即重新确认。 */
export function useMe() {
  return useQuery({
    queryKey: meQueryKey,
    queryFn: () => apiFetch<MeResponse>('/auth/me'),
    staleTime: 0,
    retry: false,
  })
}

function useAuthMutation<TBody>(
  path: string,
  body?: (payload: TBody) => RequestInit,
) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: TBody) =>
      apiFetch<AuthUser>(path, {
        method: 'POST',
        ...(body
          ? body(payload)
          : {
              body: JSON.stringify(payload),
            }),
      }),
    onSuccess: () => {
      // 换账号必须清空全部缓存：项目列表、树、正文都是上一个账号的数据。
      queryClient.clear()
    },
  })
}

export function useLogin() {
  return useAuthMutation<{ username: string; password: string }>('/auth/login')
}

export function useRegister() {
  return useAuthMutation<{
    username: string
    password: string
    display_name?: string
  }>('/auth/register')
}

export function useGuestLogin() {
  return useAuthMutation<Record<string, never>>(
    '/auth/guest',
    () => ({ body: JSON.stringify({}) }),
  )
}

export function useLogout() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => apiFetch<void>('/auth/logout', { method: 'POST' }),
    onSuccess: () => {
      queryClient.clear()
    },
  })
}
