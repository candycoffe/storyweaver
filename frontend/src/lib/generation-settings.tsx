import { createContext, useContext, useMemo, useState, useRef, useCallback, type ReactNode } from 'react'
import type { GenerationSettings } from '@/api/types'

type OverrideKind = 'general' | 'writing'
interface WritingSnippetSelection { id:string; title:string; base:GenerationSettings|null }
interface PendingSetting {settings:GenerationSettings; kind:OverrideKind; snippet?:WritingSnippetSelection}
interface GenerationSettingsContextValue {
  override: GenerationSettings | null
  overrideKind: OverrideKind | null
  writingSnippet: WritingSnippetSelection | null
  setOverride: (settings: GenerationSettings | null, kind?:OverrideKind, snippet?:WritingSnippetSelection) => void
  clearOverride: () => void
  takeOverride: (kind?:OverrideKind) => GenerationSettings | null
}
const GenerationSettingsContext = createContext<GenerationSettingsContextValue>({override:null,overrideKind:null,writingSnippet:null,setOverride:()=>{},clearOverride:()=>{},takeOverride:()=>null})

/** 只用于下一轮；同一项目同步领取，按任务隔离写作专用片段。 */
export function GenerationSettingsProvider({children}:{children:ReactNode}) {
  const [state,setState]=useState<PendingSetting|null>(null)
  const pending=useRef<PendingSetting|null>(null)
  const setOverride=useCallback((settings:GenerationSettings|null,kind:OverrideKind='general',snippet?:WritingSnippetSelection)=>{
    const value=settings===null?null:{settings,kind,snippet}
    pending.current=value;setState(value)
  },[])
  const clearOverride=useCallback(()=>setOverride(null),[setOverride])
  const takeOverride=useCallback((kind:OverrideKind='general')=>{
    const value=pending.current
    if(value===null || (value.kind==='writing'&&kind!=='writing'))return null
    clearOverride();return value.settings
  },[clearOverride])
  const value=useMemo(()=>({override:state?.settings??null,overrideKind:state?.kind??null,writingSnippet:state?.snippet??null,setOverride,clearOverride,takeOverride}),[state,setOverride,clearOverride,takeOverride])
  return <GenerationSettingsContext.Provider value={value}>{children}</GenerationSettingsContext.Provider>
}

// oxlint-disable-next-line react/only-export-components
export function useGenerationSettingsOverride(): GenerationSettings | null {
  const state=useContext(GenerationSettingsContext)
  return state.overrideKind==='general'?state.override:null
}
// oxlint-disable-next-line react/only-export-components
export function useGenerationSettingsActions(): GenerationSettingsContextValue {return useContext(GenerationSettingsContext)}
// oxlint-disable-next-line react/only-export-components
export function useTakeGenerationSettings(): (kind?:OverrideKind)=>GenerationSettings|null {return useContext(GenerationSettingsContext).takeOverride}
