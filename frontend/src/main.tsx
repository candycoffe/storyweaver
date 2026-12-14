import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'

try {
  document.documentElement.classList.toggle('dark', localStorage.getItem('storyweaver.theme') === 'dark')
} catch {
  // 禁用本地存储时使用默认浅色。
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
