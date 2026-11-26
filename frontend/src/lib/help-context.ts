import { createContext, useContext } from 'react'

export interface HelpRequest {
  section?: string
  block?: string
}

export interface HelpContextValue {
  openHelp: (request?: HelpRequest) => void
}

export const HelpContext = createContext<HelpContextValue | null>(null)

export function useHelp(): HelpContextValue {
  const context = useContext(HelpContext)
  if (!context) {
    throw new Error('useHelp 必须在 HelpProvider 内使用')
  }
  return context
}