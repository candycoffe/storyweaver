import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiFetch } from './http'

export type PreferenceScope = 'global' | 'project' | 'scene'
export type PreferenceTask = 'generate' | 'polish' | 'both'
export interface AuthorPreference {
  id: string
  text: string
  scope: PreferenceScope
  project_id: string | null
  node_id: string | null
  task: PreferenceTask
  status: 'pending' | 'confirmed' | 'ignored'
}
type PreferenceInput = Omit<AuthorPreference,'id'|'status'>
const key = ['author-preferences'] as const
export function useAuthorPreferences(enabled = true) {
  return useQuery({queryKey:key,queryFn:()=>apiFetch<AuthorPreference[]>('/author-preferences'),enabled, retry:false})
}
export function useRecordPreference() {
  const cache = useQueryClient()
  return useMutation({
    mutationFn: async (input: PreferenceInput) => {
      const pending = await apiFetch<AuthorPreference>('/author-preferences',{method:'POST',body:JSON.stringify(input)})
      return apiFetch<AuthorPreference>('/author-preferences/'+pending.id,{method:'PATCH',body:JSON.stringify({decision:'confirmed'})})
    },
    onSettled:()=>void cache.invalidateQueries({queryKey:key}),
  })
}
export function usePreferenceDecision() {
  const cache=useQueryClient()
  return useMutation({mutationFn:async ({id,decision}:{id:string;decision:'confirmed'|'ignored'|'delete'}):Promise<void|AuthorPreference>=>
    decision==='delete' ? apiFetch<void>('/author-preferences/'+id,{method:'DELETE'}) :
      apiFetch<AuthorPreference>('/author-preferences/'+id,{method:'PATCH',body:JSON.stringify({decision})}),
    onSettled:()=>void cache.invalidateQueries({queryKey:key})})
}

export interface AuthorSnippetInput {
  title: string
  text: string
  scope: 'project' | 'global'
  project_id: string | null
  own_work: true
}
export interface AuthorSnippet extends AuthorSnippetInput {
  id: string
  created_at: string
}
const snippetKey = ['author-snippets'] as const
export function useAuthorSnippets(enabled = true) {
  return useQuery({queryKey:snippetKey,queryFn:()=>apiFetch<AuthorSnippet[]>('/author-preferences/snippets'),enabled,retry:false})
}
export function useSaveAuthorSnippet() {
  const cache=useQueryClient()
  return useMutation({mutationFn:(input:AuthorSnippetInput)=>apiFetch<AuthorSnippet>('/author-preferences/snippets',{method:'POST',body:JSON.stringify(input)}),
    onSettled:()=>void cache.invalidateQueries({queryKey:snippetKey})})
}
export function useDeleteAuthorSnippet() {
  const cache=useQueryClient()
  return useMutation({mutationFn:(id:string)=>apiFetch<void>('/author-preferences/snippets/'+id,{method:'DELETE'}),
    onSettled:()=>void cache.invalidateQueries({queryKey:snippetKey})})
}