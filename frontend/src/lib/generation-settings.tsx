import { createContext, useContext, useMemo, useState, type ReactNode } from 'react'

import type { GenerationSettings } from '@/api/types'

interface GenerationSettingsContextValue {
  override: GenerationSettings | null
  setOverride: (settings: GenerationSettings | null) => void
  clearOverride: () => void
}

const GenerationSettingsContext = createContext<GenerationSettingsContextValue>({
  override: null,
  setOverride: () => {},
  clearOverride: () => {},
})

/** 本次会话的临时设置；不写回项目，刷新后消失。 */
export function GenerationSettingsProvider({ children }: { children: ReactNode }) {
  const [override, setOverride] = useState<GenerationSettings | null>(null)
  const value = useMemo(
    () => ({
      override,
      setOverride,
      clearOverride: () => setOverride(null),
    }),
    [override],
  )
  return (
    <GenerationSettingsContext.Provider value={value}>
      {children}
    </GenerationSettingsContext.Provider>
  )
}

// oxlint-disable-next-line react/only-export-components
export function useGenerationSettingsOverride(): GenerationSettings | null {
  return useContext(GenerationSettingsContext).override
}

// oxlint-disable-next-line react/only-export-components
export function useGenerationSettingsActions(): GenerationSettingsContextValue {
  return useContext(GenerationSettingsContext)
}