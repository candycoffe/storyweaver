import { useEffect } from 'react'
import { useBlocker } from 'react-router-dom'

/** Shared route/reload guard for mutable module editors. Explicit discard is required. */
export function useUnsavedNavigationGuard(dirty: boolean, saving: boolean, label: string) {
  const blocker = useBlocker(dirty || saving)
  useEffect(() => {
    if (blocker.state !== 'blocked') return
    if (saving) {
      window.alert('正在保存，请等待保存结果后再离开。')
      blocker.reset()
    } else if (window.confirm(label + '有未保存的修改，离开会丢弃这些修改。确定离开？')) {
      blocker.proceed()
    } else {
      blocker.reset()
    }
  }, [blocker, saving, label])
  useEffect(() => {
    if (!dirty && !saving) return
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', handler)
    return () => window.removeEventListener('beforeunload', handler)
  }, [dirty, saving])
}
