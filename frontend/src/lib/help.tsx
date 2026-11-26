import { useCallback, useState, type ReactNode } from 'react'

import { HelpDialog } from '@/components/help/help-dialog'
import { HelpContext, type HelpRequest } from '@/lib/help-context'

interface HelpState {
  open: boolean
  section?: string
  block?: string
}

/** 全局使用说明的开关；页面与「?」按钮都通过 openHelp 打开同一个弹窗。 */
export function HelpProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<HelpState>({ open: false })

  const openHelp = useCallback((request?: HelpRequest) => {
    setState({
      open: true,
      section: request?.section,
      block: request?.block,
    })
  }, [])

  return (
    <HelpContext.Provider value={{ openHelp }}>
      {children}
      <HelpDialog
        open={state.open}
        initialSection={state.section}
        initialBlock={state.block}
        onOpenChange={(open) =>
          setState((current) => ({ ...current, open }))
        }
      />
    </HelpContext.Provider>
  )
}

