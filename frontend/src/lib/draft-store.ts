/**
 * 正文草稿的本地持久化（方案 §3.5 / §9.3）。
 *
 * 方案原文：「草稿存 IndexedDB，key 为 project_id + node_id + tab_session_id；
 * 多标签页草稿隔离，冲突时都保留供作者选择；配额异常要提示并降级，节点/
 * 项目删除时清理孤儿草稿。」
 *
 * 几个刻意的选择：
 *
 * 1. **用 IndexedDB 而不是 localStorage**。正文动辄几千字，localStorage 只有
 *    约 5 MB 且同步阻塞主线程，写一次正文会卡输入。
 * 2. **tab_session_id 放在 key 里**。同一节点在两个标签页各写一半时，两边都
 *    不能覆盖对方——所以不是「后写覆盖」，而是两条记录并存，由 UI 让作者
 *    选。sessionStorage 存 tab id：刷新后仍是同一个标签页，新开标签页才是
 *    新的。
 * 3. **不存 hash，存原文**。hash 用来做比对，但要能「比较/恢复」就必须有
 *    原文；比对在读取时算，避免存了两份数据却不一致。
 * 4. **所有失败都降级为「不可用」而不是抛错**。隐私模式或配额满时
 *    IndexedDB 可能整个不可用，此时正文编辑必须照常能存到服务端，不能因为
 *    本地草稿失败就挡住保存。
 */

import { isLocalStorageScope } from '@/api/auth'
const LEGACY_DB_NAME = 'storyweaver-drafts'
const DB_PREFIX = 'storyweaver-drafts-v2:'
const DB_VERSION = 1
const STORE = 'drafts'
const TAB_KEY = 'storyweaver-tab-session'

/** 单条草稿超过这个长度就不再本地暂存：多半是误粘贴，存了也没用。 */
export const MAX_DRAFT_CHARS = 200_000

export type DraftStatus = 'saved' | 'unavailable' | 'too-large' | 'quota'

export interface DraftRecord {
  /** 主键：project_id + node_id + tab_session_id 的确定性拼接。 */
  key: string
  scope?: string  // absent only in quarantined v1 history
  projectId: string
  nodeId: string
  tabSessionId: string
  content: string
  /** 写入时刻（毫秒），用于展示"什么时候的草稿"。 */
  updatedAt: number
  /** 写入时服务端正式正文的 hash（可能为空：节点还没保存过）。 */
  baseContentHash: string | null
  /** 写入时正式正文的长度，用于「比现在多了多少字」的粗略提示。 */
  baseChars: number
}

export interface DraftWriteResult {
  status: DraftStatus
  /** 落库的完整记录；status 不是 saved 时为 null。 */
  record: DraftRecord | null
  message: string | null
}

export function draftKey(
  projectId: string,
  nodeId: string,
  tabSessionId: string,
): string {
  return `${projectId}::${nodeId}::${tabSessionId}`
}

/**
 * 取当前标签页的会话 id。
 *
 * 用 sessionStorage 而不是每次随机：刷新页面后作者期望"刚才的草稿还在"，
 * 如果每次刷新都换 id，草稿就会变成一堆孤儿记录。
 */
export function currentTabSessionId(): string {
  try {
    const existing = window.sessionStorage.getItem(TAB_KEY)
    if (existing) return existing
    const created =
      typeof crypto !== 'undefined' && 'randomUUID' in crypto
        ? crypto.randomUUID()
        : `tab-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
    window.sessionStorage.setItem(TAB_KEY, created)
    return created
  } catch {
    // sessionStorage 被禁用时退化为内存态：本次页面生命周期内仍可用。
    return `ephemeral-${Math.random().toString(36).slice(2, 10)}`
  }
}

export function draftDatabaseName(scope: string | null): string | null {
  return scope ? DB_PREFIX + scope : null
}
function openDbByName(name: string): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    if (typeof indexedDB === 'undefined') {
      reject(new Error('IndexedDB unavailable'))
      return
    }
    const request = indexedDB.open(name, DB_VERSION)
    request.onupgradeneeded = () => {
      const db = request.result
      if (!db.objectStoreNames.contains(STORE)) {
        const store = db.createObjectStore(STORE, { keyPath: 'key' })
        // 按项目+节点查全部标签页的草稿；按项目清理孤儿也走这个索引。
        store.createIndex('byNode', ['projectId', 'nodeId'], { unique: false })
        store.createIndex('byProject', 'projectId', { unique: false })
      }
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error ?? new Error('open failed'))
    // 某些浏览器（隐私模式）会静默挂起，超时后主动放弃。
    request.onblocked = () => reject(new Error('db blocked'))
  })
}

function openDb(scope: string | null): Promise<IDBDatabase> {
  const name=draftDatabaseName(scope)
  return name ? openDbByName(name) : Promise.reject(new Error('Storage identity unavailable'))
}

/** No v1 read for authenticated users. Explicit local-only recovery; no writes or deletion. */
export async function loadLegacyDrafts(scope: string | null, projectId: string, nodeId: string): Promise<DraftRecord[]> {
  if (!isLocalStorageScope(scope)) return []
  try {
    const db=await openDbByName(LEGACY_DB_NAME)
    const rows=await new Promise<DraftRecord[]>((resolve,reject)=>{
      const request=db.transaction(STORE,'readonly').objectStore(STORE).index('byNode').getAll([projectId,nodeId])
      request.onsuccess=()=>resolve((request.result as DraftRecord[])??[])
      request.onerror=()=>reject(request.error)
    })
    db.close()
    return rows.filter(row=>!row.scope && row.projectId===projectId && row.nodeId===nodeId)
  } catch { return [] }
}

function isQuotaError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false
  const name = (error as { name?: string }).name ?? ''
  return name === 'QuotaExceededError' || name === 'NS_ERROR_DOM_QUOTA_REACHED'
}

/** 写入草稿；任何失败都返回状态，不抛错。 */
export async function saveDraft(input: {
  scope: string | null
  projectId: string
  nodeId: string
  content: string
  tabSessionId?: string
  baseContentHash?: string | null
  baseChars?: number
}): Promise<DraftWriteResult> {
  if (!input.scope) return {status:"unavailable",record:null,message:"身份尚未确认，未暂存到其他账号；请稍后重试。"}
  if (input.content.length > MAX_DRAFT_CHARS) {
    return {
      status: 'too-large',
      record: null,
      message: `正文超过 ${MAX_DRAFT_CHARS.toLocaleString('zh-CN')} 字，已停止本地暂存；请直接保存，避免丢失。`,
    }
  }
  const tabSessionId = input.tabSessionId ?? currentTabSessionId()
  const record: DraftRecord = {
    key: draftKey(input.projectId, input.nodeId, tabSessionId),
    scope: input.scope,
    projectId: input.projectId,
    nodeId: input.nodeId,
    tabSessionId,
    content: input.content,
    updatedAt: Date.now(),
    baseContentHash: input.baseContentHash ?? null,
    baseChars: input.baseChars ?? 0,
  }
  try {
    const db = await openDb(input.scope)
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(STORE, 'readwrite')
      tx.objectStore(STORE).put(record)
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error ?? new Error('put failed'))
      tx.onabort = () => reject(tx.error ?? new Error('put aborted'))
    })
    db.close()
    return { status: 'saved', record, message: null }
  } catch (error) {
    if (isQuotaError(error)) {
      return {
        status: 'quota',
        record: null,
        message: '本地存储空间不足，草稿未暂存；请先保存到服务端。',
      }
    }
    return {
      status: 'unavailable',
      record: null,
      message: '浏览器未启用本地暂存，草稿只在当前页面有效。',
    }
  }
}

/** 读取某节点在本标签页的草稿。 */
export async function loadDraft(
  scope: string | null,
  projectId: string,
  nodeId: string,
  tabSessionId?: string,
): Promise<DraftRecord | null> {
  const tab = tabSessionId ?? currentTabSessionId()
  try {
    const db = await openDb(scope)
    const record = await new Promise<DraftRecord | null>((resolve, reject) => {
      const tx = db.transaction(STORE, 'readonly')
      const request = tx.objectStore(STORE).get(draftKey(projectId, nodeId, tab))
      request.onsuccess = () =>
        resolve((request.result as DraftRecord | undefined) ?? null)
      request.onerror = () => reject(request.error ?? new Error('get failed'))
    })
    db.close()
    return record?.scope === scope ? record : null
  } catch {
    return null
  }
}

/**
 * 读取某节点在**所有**标签页的草稿（不含当前标签页）。
 *
 * 方案要求「多标签页草稿隔离，冲突时都保留供作者选择」，所以要能看到别人
 * 写的那一份；当前标签页自己的单独返回，UI 不必重复展示。
 */
export async function loadOtherTabDrafts(
  scope: string | null,
  projectId: string,
  nodeId: string,
  tabSessionId?: string,
): Promise<DraftRecord[]> {
  const tab = tabSessionId ?? currentTabSessionId()
  try {
    const db = await openDb(scope)
    const rows = await new Promise<DraftRecord[]>((resolve, reject) => {
      const tx = db.transaction(STORE, 'readonly')
      const index = tx.objectStore(STORE).index('byNode')
      const request = index.getAll([projectId, nodeId])
      request.onsuccess = () => resolve((request.result as DraftRecord[]) ?? [])
      request.onerror = () => reject(request.error ?? new Error('getAll failed'))
    })
    db.close()
    return rows.filter((row) => row.scope === scope && row.tabSessionId !== tab)
  } catch {
    return []
  }
}

/** 删除一条草稿；保存成功或作者选择丢弃时调用。 */
export async function clearDraft(
  scope: string | null,
  projectId: string,
  nodeId: string,
  tabSessionId?: string,
): Promise<void> {
  const tab = tabSessionId ?? currentTabSessionId()
  try {
    const db = await openDb(scope)
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(STORE, 'readwrite')
      tx.objectStore(STORE).delete(draftKey(projectId, nodeId, tab))
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error ?? new Error('delete failed'))
    })
    db.close()
  } catch {
    // 删不掉只是残留一条本地记录，不影响正确性，不打扰作者。
  }
}

/**
 * 清理孤儿草稿（方案 §9.3：节点/项目删除时清理）。
 *
 * `liveProjectIds` 与 `liveNodeIdsByProject` 由调用方从服务端读取后传入——
 * 这里不猜，避免把"暂时没加载到"误判成"已删除"从而删掉作者的草稿。
 *
 * 节点清单**按项目分开给**，而不是一张全局表：调用方通常只知道当前项目的
 * 节点。若把别的项目也按「节点不在清单里」判成孤儿，打开任意项目的树页都会
 * 把其他项目的草稿删掉——那不是清理孤儿，是跨项目丢稿。没给清单的项目只按
 * 「项目还在不在」判断。
 */
export async function pruneOrphanDrafts(
  scope: string | null,
  liveProjectIds: readonly string[],
  liveNodeIdsByProject: Readonly<Record<string, readonly string[]>>,
): Promise<number> {
  const projects = new Set(liveProjectIds)
  const nodesByProject = new Map(
    Object.entries(liveNodeIdsByProject).map(([id, ids]) => [id, new Set(ids)]),
  )
  try {
    const db = await openDb(scope)
    const rows = await new Promise<DraftRecord[]>((resolve, reject) => {
      const tx = db.transaction(STORE, 'readonly')
      const request = tx.objectStore(STORE).getAll()
      request.onsuccess = () => resolve((request.result as DraftRecord[]) ?? [])
      request.onerror = () => reject(request.error ?? new Error('getAll failed'))
    })
    const doomed = rows.filter((row) => {
      // 权限变化/转让/不同服务不能证明删除；保留缺席项目的草稿。
      if (row.scope !== scope || !projects.has(row.projectId)) return false
      const nodes = nodesByProject.get(row.projectId)
      // 给了清单才按节点判；没给就只按项目判，不猜。
      return Boolean(nodes) && !nodes.has(row.nodeId)
    })
    if (doomed.length === 0) {
      db.close()
      return 0
    }
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(STORE, 'readwrite')
      const store = tx.objectStore(STORE)
      for (const row of doomed) store.delete(row.key)
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error ?? new Error('prune failed'))
    })
    db.close()
    return doomed.length
  } catch {
    return 0
  }
}

/** 仅当当前账号通过界面明确确认永久删除项目且服务端成功后清理。 */
export async function clearConfirmedProjectDrafts(scope:string|null,projectId:string):Promise<void>{
  if(!scope)return
  try{
    const db=await openDb(scope)
    await new Promise<void>((resolve,reject)=>{
      const tx=db.transaction(STORE,'readwrite'),store=tx.objectStore(STORE)
      const cursor=store.index('byProject').openCursor(IDBKeyRange.only(projectId))
      cursor.onsuccess=()=>{const row=cursor.result;if(!row)return;if((row.value as DraftRecord).scope===scope)row.delete();row.continue()}
      cursor.onerror=()=>reject(cursor.error);tx.oncomplete=()=>resolve();tx.onerror=()=>reject(tx.error)
    });db.close()
  }catch{/* 无法清理时保留比误删更安全 */}
}

/** 草稿与正式正文是否一致；用来决定"要不要提示可恢复"。 */
export function draftDiffersFrom(
  draft: DraftRecord,
  officialContent: string | null | undefined,
): boolean {
  const official = (officialContent ?? '').trim()
  return draft.content.trim() !== official
}

/**
 * 编辑器内容与正式正文相同时，本地草稿是否已经过时可以删除。
 *
 * 这里的坑：进入编辑态时编辑器会被填成正式正文，若把"编辑器 == 正文"
 * 直接当作"作者已保存"就会删掉上次会话留下的草稿。只有当**草稿本身**
 * 也与正文一致时，它才是真的过时。
 *
 * @param hasDraft 本地是否已有草稿
 * @param draftContent 已有草稿的内容；无草稿时传 null
 * @param officialContent 服务端正式正文
 */
export function isDraftStale(
  hasDraft: boolean,
  draftContent: string | null,
  officialContent: string | null | undefined,
): boolean {
  if (!hasDraft || draftContent === null) return false
  return draftContent.trim() === (officialContent ?? '').trim()
}