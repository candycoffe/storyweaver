import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useEffect, useSyncExternalStore } from 'react'
import { API_PREFIX } from '@/lib/base-path'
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
  storage_instance?: string | null
}

export const meQueryKey = ['auth', 'me'] as const
const AUTH_EPOCH_KEY = 'storyweaver.auth.epoch.' + API_PREFIX
const AUTH_EVENT = 'storyweaver:auth-changed'
let memoryEpoch = 'initial'
function readEpoch(): string {
  try { return window.localStorage.getItem(AUTH_EPOCH_KEY) ?? memoryEpoch }
  catch { return memoryEpoch }
}
function subscribeEpoch(listener: () => void) {
  const storageListener = (event: StorageEvent) => {
    if (event.key===AUTH_EPOCH_KEY || event.key===null) listener()
  }
  window.addEventListener('storage', storageListener)
  window.addEventListener(AUTH_EVENT, listener)
  return () => {
    window.removeEventListener('storage', storageListener)
    window.removeEventListener(AUTH_EVENT, listener)
  }
}
function publishAuthChange() {
  memoryEpoch = typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : Date.now().toString()
  try { window.localStorage.setItem(AUTH_EPOCH_KEY,memoryEpoch) } catch { /* same tab event still works */ }
  window.dispatchEvent(new Event(AUTH_EVENT))
}

/** Explicit verified identity, tied to deployment database and API base. */
export function storageScope(me: MeResponse | undefined, deploymentPrefix = API_PREFIX): string | null {
  if (!me?.storage_instance || !me.user?.id || me.user.status!=='active') return null
  if (!['local','multi_user'].includes(me.auth_mode)) return null
  if (me.auth_mode==='local' && me.user.id!=='local') return null
  if (me.auth_mode==='multi_user' && me.user.id==='local') return null
  return JSON.stringify([me.auth_mode, me.storage_instance, deploymentPrefix, me.user.id])
}
export function isLocalStorageScope(scope: string | null): boolean {
  if (!scope) return false
  try { const parsed:unknown=JSON.parse(scope); return Array.isArray(parsed) && parsed[0]==='local' && parsed[3]==='local' }
  catch { return false }
}

/** 当前身份与站点开关；staleTime=0，切页/切账号后立即重新确认。 */
export function useMe() {
  const epoch=useSyncExternalStore(subscribeEpoch,readEpoch,()=> 'initial')
  const queryClient=useQueryClient()
  useEffect(()=>{
    // A login/logout in another tab also invalidates project caches.
    const listener=(event:StorageEvent)=>{
      if(event.key===AUTH_EPOCH_KEY || event.key===null) queryClient.clear()
    }
    window.addEventListener('storage',listener)
    return ()=>window.removeEventListener('storage',listener)
  },[queryClient])
  return useQuery({
    queryKey: [...meQueryKey,epoch],
    queryFn: () => apiFetch<MeResponse>('/auth/me'),
    staleTime: 0,
    retry: false,
  })
}

export function useStorageScope(): string | null {
  const me=useMe()
  return me.isError ? null : storageScope(me.data)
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
      publishAuthChange()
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
      publishAuthChange()
    },
  })
}
