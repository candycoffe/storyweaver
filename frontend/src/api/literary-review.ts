import { useMutation } from '@tanstack/react-query'
import {apiFetch} from './http'
export interface LiterarySuggestion {
  category:'character'|'pace'|'dialogue'|'emotion'
  quote:string
  start:number
  end:number
  reason:string
  replacement:string|null
}
export interface LiteraryReview {
  mode:'rules'|'model'
  content_hash:string
  notices:string[]
  suggestions:LiterarySuggestion[]
}
export function useLiteraryReview(){
  return useMutation({mutationFn:({nodeId,mode,signal,requestId}:{nodeId:string;mode:'rules'|'model';signal?:AbortSignal;requestId:string})=>
     apiFetch<LiteraryReview>('/nodes/'+nodeId+'/literary-review',{method:'POST',body:JSON.stringify({mode,request_id:requestId}),signal})})
}
