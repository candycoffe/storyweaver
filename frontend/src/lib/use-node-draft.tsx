import { useCallback, useEffect, useRef, useState } from 'react'
import { useStorageScope } from '@/api/auth'

import {
  clearDraft,
  currentTabSessionId,
  isDraftStale,
  loadDraft,
  loadOtherTabDrafts,
  pruneOrphanDrafts,
  saveDraft,
  type DraftRecord,
} from '@/lib/draft-store'

/** 停止输入多久后落本地草稿。太短会频繁写 IndexedDB，太长丢了会遗憾。 */
const AUTOSAVE_DEBOUNCE_MS = 800

interface UseNodeDraftOptions {
  projectId: string
  nodeId: string | null | undefined
  /** 编辑器里当前正文。 */
  content: string
  /** 服务端正式正文；草稿与它一致时不必提示恢复。 */
  officialContent: string | null | undefined
  /** 服务端正式正文的 hash，随草稿一起存，用于判断草稿基于哪一版。 */
  officialHash?: string | null
  /** 为 false 时完全不写本地（如节点不可编辑）。 */
  enabled?: boolean
}

export interface NodeDraftState {
  draft: DraftRecord | null
  otherTabs: DraftRecord[]
  storageNotice: string | null
  /** 保存成功后清除本地草稿。 */
  clear: () => Promise<void>
  /** 丢弃后重新读取，让 UI 立刻收起提示。 */
  refresh: () => void
}

/**
 * 正文草稿的自动暂存（方案 §3.5 / §9.3）。
 *
 * 只在「作者真的改过」时才写：与正式正文相同的内容不落库，否则每打开一个
 * 节点都会凭空生成一份草稿，恢复提示会变成噪声。
 *
 * 切换节点时必须先把上一个节点的最后输入落盘再读新节点，否则快速切换会
 * 丢掉最后的输入——所以这里用 ref 记住「上一个节点待写的正文」，在 nodeId
 * 变化的清理函数里补写一次。
 */
export function useNodeDraft({
  projectId,
  nodeId,
  content,
  officialContent,
  officialHash,
  enabled = true,
}: UseNodeDraftOptions): NodeDraftState {
  const verifiedScope = useStorageScope()
  // Do not rebind a mounted editor containing the previous user's text to a
  // different identity. After account switch the authenticated UI remounts.
  const [boundScope,setBoundScope] = useState<string|null>(verifiedScope)
  useEffect(() => { if (!boundScope && verifiedScope) setBoundScope(verifiedScope) },[boundScope,verifiedScope])
  const scope = boundScope === verifiedScope ? boundScope : null
  const [draft, setDraft] = useState<DraftRecord | null>(null)
  const [otherTabs, setOtherTabs] = useState<DraftRecord[]>([])
  const [storageNotice, setStorageNotice] = useState<string | null>(null)
  const [tick, setTick] = useState(0)
  // 惰性初始化：只在首次渲染算一次，之后整个页面生命周期不变。
  // 不用 useRef 是因为"渲染期写 ref"会被 React 视为不安全副作用。
  const [tabId] = useState(currentTabSessionId)

  const pendingRef = useRef<{
    scope: string
    projectId: string
    nodeId: string
    content: string
    baseHash: string | null
    baseChars: number
  } | null>(null)
  /** 本地是否已有该节点草稿；替代把 draft 放进 effect 依赖。 */
  const hasDraftRef = useRef(false)
  /** 已有草稿的内容；同样为了不把 draft 放进依赖数组。 */
  const draftContentRef = useRef<string | null>(null)

  // 读取既有草稿（含其他标签页的），每次切换节点或主动 refresh 时执行。
  useEffect(() => {
    let cancelled = false
    void (async () => {
      if (!scope || !enabled || !nodeId) {
        if (!cancelled) {
          setDraft(null)
          setOtherTabs([])
        }
        return
      }
      const [mine, others] = await Promise.all([
        loadDraft(scope, projectId, nodeId, tabId),
        loadOtherTabDrafts(scope, projectId, nodeId, tabId),
      ])
      if (cancelled) return
      setDraft(mine)
      setOtherTabs(others)
      // 让写盘 effect 知道本地已有草稿，才能在同正文时把它清掉。
      hasDraftRef.current = mine !== null
      draftContentRef.current = mine?.content ?? null
    })()
    return () => {
      cancelled = true
    }
  }, [scope, projectId, nodeId, enabled, tick, tabId])

  // 输入防抖写盘。
  //
  // 注意：`draft` 不能进依赖数组。写盘成功会 setDraft(新对象)，若它在依赖
  // 里就会重跑 effect、重置计时器、再写一次——即使作者停手也会每 800ms
  // 无限写 IndexedDB。是否存在旧草稿改用 ref 判断。
  useEffect(() => {
    if (!scope || !enabled || !nodeId) return
    const official = officialContent ?? ''
    const matchesOfficial =
      content === official || content.trim() === official.trim()
    // 与正式正文完全一致：不写新草稿。
    //
    // 但不能无条件清掉已有草稿：进入编辑态时编辑器被填成正式正文，若此时
    // 把"内容 == 正文"当作"作者已保存"就会删掉上次会话留下的草稿。只有当
    // 已有草稿本身也与正文一致（即真正过时）时才清。
    if (matchesOfficial) {
      pendingRef.current = null
      const draftIsStale = isDraftStale(
        hasDraftRef.current,
        draftContentRef.current,
        official,
      )
      if (draftIsStale) {
        hasDraftRef.current = false
        draftContentRef.current = null
        void clearDraft(scope, projectId, nodeId, tabId).then(() => {
          setDraft(null)
        })
      }
      return
    }
    pendingRef.current = {
      scope,
      projectId,
      nodeId,
      content,
      baseHash: officialHash ?? null,
      baseChars: official.length,
    }
    const timer = window.setTimeout(() => {
      const pending = pendingRef.current
      if (!pending) return
      void saveDraft({
        scope: pending.scope,
        projectId: pending.projectId,
        nodeId: pending.nodeId,
        content: pending.content,
        tabSessionId: tabId,
        baseContentHash: pending.baseHash,
        baseChars: pending.baseChars,
      }).then((result) => {
        setStorageNotice(result.message)
        if (result.record) {
          hasDraftRef.current = true
          draftContentRef.current = result.record.content
          setDraft(result.record)
          // 能写成功就说明本地可用，之前的降级提示已过时。
          setStorageNotice(null)
        }
      })
    }, AUTOSAVE_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [scope, content, enabled, nodeId, projectId, officialContent, officialHash, tabId])

  // 切换节点/卸载时补写最后一次输入，避免快速切换丢字。
  useEffect(() => {
    return () => {
      const pending = pendingRef.current
      pendingRef.current = null
      if (!pending) return
      void saveDraft({
        scope: pending.scope,
        projectId: pending.projectId,
        nodeId: pending.nodeId,
        content: pending.content,
        tabSessionId: tabId,
        baseContentHash: pending.baseHash,
        baseChars: pending.baseChars,
      })
    }
  }, [scope, projectId, nodeId, tabId])

  const clear = useCallback(async () => {
    if (!scope || !nodeId) return
    pendingRef.current = null
    hasDraftRef.current = false
    draftContentRef.current = null
    await clearDraft(scope, projectId, nodeId, tabId)
    setDraft(null)
    setStorageNotice(null)
  }, [scope, projectId, nodeId, tabId])

  const refresh = useCallback(() => setTick((value) => value + 1), [])

  return { draft: scope && draft?.scope===scope ? draft : null, otherTabs: scope ? otherTabs.filter(row=>row.scope===scope) : [], storageNotice, clear, refresh }
}

/**
 * 清理孤儿草稿（方案 §9.3：节点/项目删除时清理）。
 *
 * 只在树加载成功后调用，且必须传"当前真实存在的 id"；不传空数组，
 * 否则一次加载失败就会把作者所有草稿清空。
 *
 * `liveProjectIds` 要给**全部**项目，`liveNodeIdsByProject` 只需给当前项目的
 * 节点清单——别的项目只按「项目还在不在」判断，详见 `pruneOrphanDrafts`。
 */
export function useDraftPrune(
  liveProjectIds: readonly string[] | null,
  liveNodeIdsByProject: Readonly<Record<string, readonly string[]>> | null,
): void {
  const scope = useStorageScope()
  const done = useRef(false)
  useEffect(() => {
    if (done.current || !scope) return
    if (!liveProjectIds || !liveNodeIdsByProject) return
    if (liveProjectIds.length === 0) return
    done.current = true
    void pruneOrphanDrafts(scope, liveProjectIds, liveNodeIdsByProject)
  }, [scope, liveProjectIds, liveNodeIdsByProject])
}