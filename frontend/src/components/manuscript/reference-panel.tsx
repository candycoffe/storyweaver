import { useMemo, useState } from 'react'
import { ListTree, Lock, PanelRightClose } from 'lucide-react'

import { useOutline } from '@/api/outline'
import type { OutlineItem, StoryNode } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  REFERENCE_MAX_WIDTH,
  REFERENCE_MIN_WIDTH,
  REFERENCE_DEFAULT_WIDTH,
} from '@/lib/focus-prefs'
import { STORY_BIBLE_FIELD_KEYS, STORY_BIBLE_FIELD_LABELS } from '@/lib/story-bible'
import { cn } from '@/lib/utils'

export interface ReferencePanelProps {
  projectId: string
  /** 正在编辑的章节；决定「当前条大纲」是哪一条。 */
  node: StoryNode | null
  /** 当前路径上的章节，用于给大纲条目标注「已写到第几章」。 */
  pathNodes: StoryNode[]
  /** 故事事实（`project.story_bible`），只读展示。 */
  storyBible: Record<string, unknown> | null | undefined
  width: number
  onWidthChange: (width: number) => void
  onClose: () => void
  /**
   * 窄屏是抽屉：true 时铺满、不显示拖拽手柄。
   * 宽度只对宽屏有意义，窄屏靠 CSS 覆盖。
   */
  variant: 'sidebar' | 'drawer'
  onFocusChapter?: (nodeId: string) => void
}

function textValue(value: unknown): string {
  if (typeof value === 'string') {
    return value.trim()
  }
  if (Array.isArray(value)) {
    return value
      .map((item) => (typeof item === 'string' ? item : ''))
      .filter(Boolean)
      .join('\n')
  }
  return ''
}

/**
 * 只读参考栏（方案 §3.8）。
 *
 * 核心约束是**只读**：这里没有任何输入框、没有保存按钮，也没有「一键应用」。
 * 参考栏存在的意义是「写作时能看见设定」，一旦可编辑，它就会变成第二份
 * 需要同步的故事事实——而项目已经明确「设定只有一份，在设置页」。
 *
 * 展示三块，按写作时的查看频率排序：
 *   1. 本章在大纲里的位置（前后条），决定「这章该写到哪」；
 *   2. 故事事实六字段，决定「人物/世界是什么样」；
 *   3. 前几章标题（只给标题，不给正文——正文在左边目录里）。
 */
export function ReferencePanel({
  projectId,
  node,
  pathNodes,
  storyBible,
  width,
  onWidthChange,
  onClose,
  variant,
  onFocusChapter,
}: ReferencePanelProps) {
  const outlineQuery = useOutline(projectId)
  const [dragging, setDragging] = useState(false)
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})

  // `?? []` 每次渲染都是新数组，会让下面三个 memo 全部失效；
  // 先把它自己 memo 住，依赖才是稳定的。
  const outlineItems = useMemo(
    () => outlineQuery.data?.items ?? [],
    [outlineQuery.data?.items],
  )

  /** 本章属于第几条大纲；节点上直接带 `outline_item_id`。 */
  const currentIndex = useMemo(() => {
    const outlineItemId = node?.outline_item_id
    if (!outlineItemId) {
      return -1
    }
    return outlineItems.findIndex((item) => item.id === outlineItemId)
  }, [node?.outline_item_id, outlineItems])

  const around = useMemo<Array<{ item: OutlineItem; offset: number }>>(() => {
    if (currentIndex < 0) {
      // 本章没归属大纲时不硬猜，改为展示前三条，让作者知道大纲存在。
      return outlineItems.slice(0, 3).map((item, index) => ({ item, offset: index }))
    }
    const start = Math.max(0, currentIndex - 1)
    const end = Math.min(outlineItems.length, currentIndex + 2)
    return outlineItems
      .slice(start, end)
      .map((item, index) => ({ item, offset: start + index - currentIndex }))
  }, [currentIndex, outlineItems])

  /** 当前路径上已经写到第几章（大纲条目 -> 章节序号）。 */
  const chapterForOutline = useMemo(() => {
    const map = new Map<string, { id: string; title: string; index: number }>()
    pathNodes.forEach((chapter, index) => {
      if (!chapter.outline_item_id) {
        return
      }
      // 多条节点可能属于同一条大纲，取最后一次（即最靠后的进度）。
      map.set(chapter.outline_item_id, {
        id: chapter.id,
        title: chapter.title,
        index: index + 1,
      })
    })
    return map
  }, [pathNodes])

  const bibleRows = useMemo(
    () =>
      STORY_BIBLE_FIELD_KEYS.map((key) => ({
        key,
        label: STORY_BIBLE_FIELD_LABELS[key] ?? key,
        value: textValue((storyBible ?? {})[key]),
      })).filter((row) => row.value.length > 0),
    [storyBible],
  )

  function startResize(event: React.PointerEvent<HTMLDivElement>) {
    if (variant === 'drawer') {
      return
    }
    event.preventDefault()
    const startX = event.clientX
    const startWidth = width
    setDragging(true)

    const handleMove = (moveEvent: PointerEvent) => {
      // 参考栏在右侧，往左拖变宽。
      const next = startWidth - (moveEvent.clientX - startX)
      onWidthChange(
        Math.min(REFERENCE_MAX_WIDTH, Math.max(REFERENCE_MIN_WIDTH, Math.round(next))),
      )
    }
    const handleUp = () => {
      setDragging(false)
      window.removeEventListener('pointermove', handleMove)
      window.removeEventListener('pointerup', handleUp)
    }
    window.addEventListener('pointermove', handleMove)
    window.addEventListener('pointerup', handleUp)
  }

  const body = (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between gap-2 border-b px-3 py-2">
        <div className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
          <Lock aria-hidden="true" className="size-3" />
          参考（只读）
        </div>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="h-7 px-2 text-muted-foreground"
          aria-label="关闭参考栏"
          onClick={onClose}
        >
          <PanelRightClose aria-hidden="true" />
        </Button>
      </div>

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain px-3 py-3">
        {/* 1. 本章在大纲里的位置 */}
        <section>
          <div className="flex items-center gap-1.5">
            <ListTree aria-hidden="true" className="size-3.5 text-muted-foreground" />
            <h3 className="text-xs font-medium">大纲位置</h3>
            {outlineQuery.isPending ? (
              <span className="text-[11px] text-muted-foreground">加载中…</span>
            ) : null}
          </div>

          {!outlineQuery.isPending && outlineItems.length === 0 ? (
            <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground">
              还没有大纲。
            </p>
          ) : null}

          {currentIndex < 0 && outlineItems.length > 0 ? (
            <p className="mt-1.5 text-[11px] text-muted-foreground">
              本章还没有归属大纲，下面是大纲开头。
            </p>
          ) : null}

          <ol className="mt-2 space-y-1.5">
            {around.map(({ item, offset }) => {
              const isCurrent = offset === 0 && currentIndex >= 0
              const progress = chapterForOutline.get(item.id)
              return (
                <li
                  key={item.id}
                  className={cn(
                    'rounded-md border px-2 py-1.5 text-xs leading-relaxed',
                    isCurrent
                      ? 'border-primary/40 bg-primary/5'
                      : 'border-transparent bg-muted/40',
                  )}
                >
                  <div className="mb-0.5 flex items-center gap-1.5 text-[11px] text-muted-foreground">
                    <span className="tabular-nums">
                      第 {(currentIndex >= 0 ? currentIndex : 0) + offset + 1} 条
                    </span>
                    {isCurrent ? (
                      <Badge variant="secondary" className="h-4 px-1 text-[10px]">
                        本章
                      </Badge>
                    ) : null}
                  </div>
                  <p className={cn(isCurrent && 'text-foreground')}>{item.text}</p>
                  {progress && onFocusChapter ? (
                    <button
                      type="button"
                      className="mt-1 text-[11px] text-primary hover:underline"
                      onClick={() => onFocusChapter(progress.id)}
                    >
                      已写到第 {progress.index} 章
                    </button>
                  ) : progress ? (
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      已写到第 {progress.index} 章
                    </p>
                  ) : null}
                </li>
              )
            })}
          </ol>
        </section>

        {/* 2. 故事事实 */}
        <section className="border-t pt-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-xs font-medium">故事事实</h3>
            {bibleRows.length > 1 ? (
              <button
                type="button"
                className="text-[11px] text-muted-foreground hover:text-foreground"
                onClick={() => setCollapsed((prev) => ({ ...prev, bible: !prev.bible }))}
              >
                {collapsed.bible ? '展开' : '收起'}
              </button>
            ) : null}
          </div>
          {bibleRows.length === 0 ? (
            <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground">
              还没写故事事实。可以在「项目设置」里生成。
            </p>
          ) : collapsed.bible ? null : (
            <dl className="mt-2 space-y-2">
              {bibleRows.map((row) => (
                <div key={row.key}>
                  <dt className="text-[11px] text-muted-foreground">{row.label}</dt>
                  <dd className="mt-0.5 text-xs leading-relaxed whitespace-pre-wrap break-words">
                    {row.value}
                  </dd>
                </div>
              ))}
            </dl>
          )}
        </section>

        {/* 3. 前情：只到本章之前，避免提前看见后续章节的走向 */}
        {node ? (
          <section className="border-t pt-3">
            <h3 className="text-xs font-medium">前情标题</h3>
            {(() => {
              const index = pathNodes.findIndex((chapter) => chapter.id === node.id)
              const previous = index > 0 ? pathNodes.slice(0, index) : []
              if (previous.length === 0) {
                return (
                  <p className="mt-1.5 text-xs text-muted-foreground">
                    这是第一章。
                  </p>
                )
              }
              const shown = previous.slice(-5)
              return (
                <ul className="mt-2 space-y-1">
                  {shown.map((chapter, offset) => {
                    const chapterIndex = previous.length - shown.length + offset + 1
                    return (
                      <li key={chapter.id}>
                        <button
                          type="button"
                          className="flex w-full items-baseline gap-1.5 rounded px-1 py-0.5 text-left text-xs hover:bg-muted/60"
                          onClick={() => onFocusChapter?.(chapter.id)}
                          disabled={!onFocusChapter}
                        >
                          <span className="shrink-0 tabular-nums text-muted-foreground">
                            {chapterIndex}
                          </span>
                          <span className="min-w-0 truncate">{chapter.title}</span>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              )
            })()}
          </section>
        ) : (
          <p className="border-t pt-3 text-[11px] leading-relaxed text-muted-foreground">
            进入编辑后，这里会显示本章所在的大纲条目与前情。
          </p>
        )}
      </div>
    </div>
  )

  if (variant === 'drawer') {
    return (
      <div className="fixed inset-0 z-40 flex justify-end bg-foreground/30 backdrop-blur-[1px]">
        <button
          type="button"
          aria-label="收起参考面板"
          className="flex-1 cursor-default"
          onClick={onClose}
        />
        <div className="h-full w-[min(22rem,88vw)] border-l bg-card shadow-xl">{body}</div>
      </div>
    )
  }

  return (
    <aside
      aria-label="参考栏"
      className={cn(
        'relative h-[calc(100dvh-8rem)] shrink-0 rounded-xl border bg-card',
        dragging && 'select-none',
      )}
      style={{ width: `${width}px` }}
    >
      {/* 拖拽手柄：3px 太难点，做 8px 的可点区域但只画 1px 线。 */}
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="调整参考栏宽度"
        aria-valuenow={width}
        aria-valuemin={REFERENCE_MIN_WIDTH}
        aria-valuemax={REFERENCE_MAX_WIDTH}
        tabIndex={0}
        onPointerDown={startResize}
        onKeyDown={(event) => {
          if (event.key === 'ArrowLeft') {
            event.preventDefault()
            onWidthChange(Math.min(REFERENCE_MAX_WIDTH, width + 16))
          } else if (event.key === 'ArrowRight') {
            event.preventDefault()
            onWidthChange(Math.max(REFERENCE_MIN_WIDTH, width - 16))
          }
        }}
        className="absolute inset-y-0 -left-1 w-2 cursor-col-resize focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      />
      {body}
    </aside>
  )
}

/** 参考栏宽度的默认值再导出一次，正文页保存偏好时用。 */
export { REFERENCE_DEFAULT_WIDTH }