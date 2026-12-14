import { useCallback, useEffect, useRef, useState } from 'react'

/** 目录、深链接和参考栏共用的定位。短章到达页底时仍保留用户明确选择的章节。 */
export function useChapterNavigation(pathKey: string, target: string | null) {
  const [activeChapterId, setActiveChapterId] = useState<string | null>(null)
  const jumpedTo = useRef<number | null>(null)
  const contentsRef = useRef<HTMLOListElement>(null)

  const scrollToChapter = useCallback((id: string) => {
    const chapter = document.getElementById(`chapter-${id}`)
    if (!chapter) return
    chapter.scrollIntoView({ block: 'start', behavior: 'instant' })
    jumpedTo.current = window.scrollY
    setActiveChapterId(id)
  }, [])

  useEffect(() => {
    if (!pathKey) return
    jumpedTo.current = null
    const ids = pathKey.split('|')
    const chapters = ids.map((id) => document.getElementById(`chapter-${id}`))

    const update = () => {
      if (jumpedTo.current === window.scrollY) return
      jumpedTo.current = null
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
    window.addEventListener('scroll', update, { passive: true })
    window.addEventListener('resize', update)
    return () => {
      window.cancelAnimationFrame(frame)
      window.removeEventListener('scroll', update)
      window.removeEventListener('resize', update)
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
