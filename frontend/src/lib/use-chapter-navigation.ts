import { useCallback, useEffect, useRef, useState } from 'react'

/** 目录、深链接和参考栏共用的定位。短章到达页底时仍保留用户明确选择的章节。 */
export function useChapterNavigation(pathKey: string, target: string | null) {
  const [activeChapterId, setActiveChapterId] = useState<string | null>(null)
  const jumpedTo = useRef<string | null>(null)
  const contentsRef = useRef<HTMLOListElement>(null)

  const scrollToChapter = useCallback((id: string) => {
    const chapter = document.getElementById(`chapter-${id}`)
    if (!chapter) return
    chapter.scrollIntoView({ block: 'start', behavior: 'instant' })
    jumpedTo.current = id
    setActiveChapterId(id)
  }, [])

  useEffect(() => {
    if (!pathKey) return
    jumpedTo.current = null
    const ids = pathKey.split('|')
    const chapters = ids.map((id) => document.getElementById(`chapter-${id}`))

    const update = () => {
      // 保存、收起编辑器及浏览器滚动锚点可能改变 scrollY；
      // 这些都不是作者主动滚动，不应把明确点击的目标章改成别的章。
      if (jumpedTo.current !== null) return
      const atEnd = window.scrollY > 0 &&
        window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 1
      // 只读对数次布局信息，避免长篇滚动时逐章测量。
      let low = atEnd ? ids.length - 1 : 0
      let high = ids.length
      const threshold = window.innerHeight * 0.15 + 95
      while (low + 1 < high) {
        const mid = Math.floor((low + high) / 2)
        if ((chapters[mid]?.getBoundingClientRect().top ?? Infinity) <= threshold) {
          low = mid
        } else {
          high = mid
        }
      }
      setActiveChapterId(ids[low])
    }

    const frame = window.requestAnimationFrame(() => {
      if (target && ids.includes(target)) scrollToChapter(target)
      else update()
    })
    const release = () => { jumpedTo.current = null }
    const releaseByKey = (event: KeyboardEvent) => {
      if (!['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '].includes(event.key)) return
      const element = event.target
      if (element instanceof HTMLElement && (element.matches('input, textarea, select, button') || element.isContentEditable)) return
      release()
    }
    const releaseByScrollbar = (event: PointerEvent) => {
      if (event.clientX >= document.documentElement.clientWidth - 15) release()
    }
    window.addEventListener('scroll', update, { passive: true })
    window.addEventListener('resize', update)
    window.addEventListener('wheel', release, { passive: true })
    window.addEventListener('touchmove', release, { passive: true })
    window.addEventListener('keydown', releaseByKey)
    window.addEventListener('pointerdown', releaseByScrollbar)
    return () => {
      window.cancelAnimationFrame(frame)
      window.removeEventListener('scroll', update)
      window.removeEventListener('resize', update)
      window.removeEventListener('wheel', release)
      window.removeEventListener('touchmove', release)
      window.removeEventListener('keydown', releaseByKey)
      window.removeEventListener('pointerdown', releaseByScrollbar)
    }
  }, [pathKey, target, scrollToChapter])

  useEffect(() => {
    const list = contentsRef.current
    const row = list?.querySelector<HTMLElement>('[aria-current="location"]')
    if (!list || !row || !list.clientHeight) return
    const top = row.getBoundingClientRect().top - list.getBoundingClientRect().top
    if (top < 0) list.scrollTop += top
    else if (top + row.offsetHeight > list.clientHeight) {
      list.scrollTop += top + row.offsetHeight - list.clientHeight
    }
  }, [activeChapterId])

  return { activeChapterId, scrollToChapter, contentsRef }
}
