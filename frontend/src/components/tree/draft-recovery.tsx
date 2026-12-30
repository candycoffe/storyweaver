import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, Clock, HardDriveDownload } from 'lucide-react'

import { TextDiffView } from '@/components/common/text-diff-view'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { clearDraft, draftDiffersFrom, loadLegacyDrafts, type DraftRecord } from '@/lib/draft-store'
import { isLocalStorageScope, useStorageScope } from '@/api/auth'
import { cn } from '@/lib/utils'
import { countCharacters } from '@/lib/word-count'

interface DraftRecoveryProps {
  projectId: string
  nodeId: string
  /** 服务端当前正式正文；用于判断草稿是否还值得恢复。 */
  officialContent: string | null | undefined
  /**
   * 服务端正式正文当前的 hash。草稿写入时记了 `baseContentHash`，两者不一致
   * 说明正文在草稿之后被改过（另一个标签页或设备保存了）。
   */
  officialHash?: string | null
  /** 本标签页草稿，由调用方提供的 hook 刷新。 */
  draft: DraftRecord | null
  /** 其他标签页的草稿；多标签隔离要求都保留给作者选。 */
  otherTabs?: DraftRecord[]
  /** 作者选择恢复：把草稿写回编辑器（不直接覆盖服务端）。 */
  onRecover: (content: string) => void
  /** 丢弃后通知上层刷新。 */
  onDiscarded?: () => void
  /** 本地暂存不可用时的提示（配额满/隐私模式）。 */
  storageNotice?: string | null
  className?: string
}

function formatTime(value: number): string {
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

/**
 * 正文草稿恢复提示（方案 §3.5 / §9.3）。
 *
 * 设计要点是「恢复 = 填回编辑器，不是直接覆盖服务端」：
 *
 * - 恢复后作者还能看着差异再决定是否保存，避免把半句话直接写成正式版本；
 * - 因此这里从不调用保存接口，只 `onRecover(content)`，让上层走它自己的
 *   保存通道（含 base_content_hash 乐观锁）。
 *
 * 多标签页草稿并存时都列出来：方案要求"冲突时都保留供作者选择"，
 * 所以不做自动合并，也不按时间"取最新"——那等于替作者丢稿。
 */
export function DraftRecovery({
  projectId,
  nodeId,
  officialContent,
  officialHash,
  draft,
  otherTabs = [],
  onRecover,
  onDiscarded,
  storageNotice,
  className,
}: DraftRecoveryProps) {
  const scope=useStorageScope()
  const local=isLocalStorageScope(scope)
  const [history,setHistory]=useState<{scope:string;projectId:string;nodeId:string;items:DraftRecord[]}|null>(null)
  const legacy=local && history?.scope===scope && history.projectId===projectId && history.nodeId===nodeId ? history.items : null
  const [showDiff, setShowDiff] = useState(false)
  const [busy, setBusy] = useState(false)
  // 记住「已经为哪个草稿自动展开过」，避免每次输入都重置作者的手动选择。
  const autoOpenedFor = useRef<string | null>(null)

  const differs = draft ? draftDiffersFrom(draft, officialContent) : false
  const draftKeyId = draft?.key ?? null
  // 草稿里的 `baseContentHash` 一直存着却没人用：正文在草稿之后被改过时，
  // 恢复再保存会把较新的版本盖掉，而作者看到的只是「有草稿可恢复」。方案
  // §3.5 验收「正文已变化时不覆盖」与 §7 不变量「草稿、恢复…不得覆盖较新
  // 的作者版本」要求这种情况必须让作者明确知道，所以比一次 hash 并二次确认。
  const basedOnOlderVersion = Boolean(
    draft?.baseContentHash &&
      officialHash &&
      draft.baseContentHash !== officialHash,
  )

  useEffect(() => {
    // 草稿内容与正式正文不同时自动展开一次，让作者一眼看到丢了什么；
    // 作者手动收起后不再强制打开。
    if (differs && draftKeyId && autoOpenedFor.current !== draftKeyId) {
      autoOpenedFor.current = draftKeyId
      setShowDiff(true)
    }
  }, [differs, draftKeyId])

  if (!scope || (!draft && otherTabs.length === 0 && !storageNotice && !local)) return null

  async function handleDiscard() {
    if (
      !window.confirm(
        '丢弃本地草稿？\n草稿不在服务端留存，丢弃后无法找回。正式正文不受影响。',
      )
    ) {
      return
    }
    setBusy(true)
    await clearDraft(scope, projectId, nodeId)
    setBusy(false)
    onDiscarded?.()
  }

  /**
   * 恢复只填回编辑器，不删任何一份草稿。
   *
   * 「另一标签页的草稿」也必须能恢复：浏览器重启后 sessionStorage 清空，
   * 旧标签页的草稿会落到那一栏——方案 §3.5 验收要求「重启后可恢复最后一次
   * 落盘草稿」，只列出来不给恢复入口等于没恢复。
   */
  function handleRecover(record: DraftRecord) {
    const stale = Boolean(
      record.baseContentHash &&
        officialHash &&
        record.baseContentHash !== officialHash,
    )
    if (stale) {
      const confirmed = window.confirm(
        '正式正文在这份草稿之后被修改过。\n' +
          '恢复并保存会覆盖之后的修改；被覆盖的版本仍保留在版本历史里。\n\n' +
          '确定恢复吗？',
      )
      if (!confirmed) return
    }
    onRecover(record.content)
  }

  async function inspectLegacy() {
    if (!local || !scope || !window.confirm('旧版草稿未标记账号和服务归属。仅在确认本机该作品旧草稿属于你本人时查看；不会迁移或删除旧草稿。继续？')) return
    const items=await loadLegacyDrafts(scope,projectId,nodeId)
    setHistory({scope,projectId,nodeId,items})
  }

  const delta = draft
    ? countCharacters(draft.content) - countCharacters(officialContent)
    : 0

  return (
    <div
      className={cn(
        'space-y-2 rounded-md border border-warning/35 bg-warning-soft/40 px-2.5 py-2 text-xs',
        className,
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <HardDriveDownload
          aria-hidden="true"
          className="size-3.5 text-warning-foreground"
        />
        <span className="font-medium text-warning-foreground">{draft || otherTabs.length ? "发现本地草稿" : "本地草稿恢复"}</span>
        {draft ? (
          <>
            <span className="text-muted-foreground">
              保存于 {formatTime(draft.updatedAt)}
            </span>
            <Badge variant="outline" className="font-normal">
              {countCharacters(draft.content)} 字
              {delta > 0 ? ` · 比正式正文多 ${delta}` : delta < 0 ? ` · 少 ${-delta}` : ''}
            </Badge>
          </>
        ) : null}
      </div>

      {storageNotice ? (
        <p className="flex items-start gap-1.5 text-[11px] leading-relaxed text-warning-foreground">
          <AlertTriangle aria-hidden="true" className="mt-0.5 size-3 shrink-0" />
          {storageNotice}
        </p>
      ) : null}

      {draft && differs ? (
        <p className="text-[11px] leading-relaxed text-muted-foreground">
          这份草稿与正式正文不同。恢复只会填回编辑器，不会直接覆盖；确认后再
          保存即可。
        </p>
      ) : null}

      {draft && basedOnOlderVersion ? (
        <p className="flex items-start gap-1.5 text-[11px] leading-relaxed text-warning-foreground">
          <AlertTriangle aria-hidden="true" className="mt-0.5 size-3 shrink-0" />
          正式正文在这份草稿之后被修改过。恢复后再保存会覆盖之后的修改；被覆盖的版本仍留在版本历史里。
        </p>
      ) : null}

      {draft && !differs ? (
        <p className="text-[11px] leading-relaxed text-muted-foreground">
          草稿内容与正式正文一致，可以直接丢弃。
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="sm"
          className="h-6 px-2 text-[11px]"
          disabled={!draft || !differs || busy}
          onClick={() => {
            if (!draft) return
            handleRecover(draft)
          }}
        >
          恢复草稿
        </Button>
        {draft && differs ? (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="h-6 px-2 text-[11px]"
            onClick={() => setShowDiff((value) => !value)}
          >
            {showDiff ? '收起差异' : '比较差异'}
          </Button>
        ) : null}
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="h-6 px-2 text-[11px]"
          disabled={!draft || busy}
          onClick={() => void handleDiscard()}
        >
          {busy ? '处理中…' : '丢弃草稿'}
        </Button>
      </div>

      {showDiff && draft ? (
        <TextDiffView
          before={officialContent}
          after={draft.content}
          beforeLabel="正式正文"
          afterLabel="本地草稿"
        />
      ) : null}

      {local ? <div className="space-y-1 border-t pt-1.5">
        <Button size="sm" variant="ghost" className="h-6 px-2 text-[11px]" onClick={()=>void inspectLegacy()}>
          查看旧版本历史草稿（本机单用户）
        </Button>
        {legacy ? legacy.length ? <ul className="space-y-1">{legacy.map(item=>
          <li key={item.key} className="flex items-center gap-2">
            <span>{formatTime(item.updatedAt)} · {countCharacters(item.content)} 字</span>
            <Button size="sm" variant="outline" onClick={()=>handleRecover(item)}>恢复此旧草稿副本</Button>
          </li>)}</ul> : <p>当前章节未找到旧版本草稿。</p> : null}
        <p className="text-[11px] text-muted-foreground">旧记录不会自动归属、迁移或删除。恢复只填到编辑器，确认保存前不覆盖正文。</p>
      </div> : null}

      {otherTabs.length > 0 ? (
        <div className="space-y-1 border-t pt-1.5">
          <p className="flex items-center gap-1.5 text-[11px] font-medium">
            <Clock aria-hidden="true" className="size-3" />
            另一个标签页也在这章留下了草稿（{otherTabs.length} 份）
          </p>
          <p className="text-[11px] leading-relaxed text-muted-foreground">
            互不覆盖，都还在本地。浏览器重启后旧标签页的草稿也会落到这里；恢复只填回编辑器，不会删掉任何一份。
          </p>
          <ul className="space-y-1">
            {otherTabs.map((item) => (
              <li
                key={item.key}
                className="flex flex-wrap items-center gap-2 rounded border bg-card px-2 py-1 text-[11px] text-muted-foreground"
              >
                <span>
                  {formatTime(item.updatedAt)} · {countCharacters(item.content)} 字
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="ml-auto h-6 px-1.5 text-[11px]"
                  disabled={busy}
                  onClick={() => handleRecover(item)}
                >
                  恢复到编辑器
                </Button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  )
}