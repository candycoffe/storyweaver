import { useState } from 'react'
import { Moon, Sun } from 'lucide-react'

import { Button } from './button'

export function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains('dark'))
  const label = dark ? '切换到浅色模式' : '切换到深色模式'

  function toggle() {
    document.documentElement.classList.toggle('dark', !dark)
    setDark(!dark)
    try {
      localStorage.setItem('storyweaver.theme', dark ? 'light' : 'dark')
    } catch {
      // 存储不可用时，当前页面仍可以切换主题。
    }
  }

  return (
    <Button type="button" size="icon" variant="ghost" aria-label={label} title={label} onClick={toggle}>
      {dark ? <Sun aria-hidden="true" /> : <Moon aria-hidden="true" />}
    </Button>
  )
}
