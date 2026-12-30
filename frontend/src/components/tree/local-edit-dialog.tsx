import { useMemo, useState } from 'react'
import { ClipboardCheck, Loader2, RefreshCw, Scissors, Sparkles } from 'lucide-react'

import {
  LOCAL_EDIT_INTENTS,
  useDiagnose,
  useLocalEdit,
  type LocalDiagnoseResult,
  type LocalEditIntent,
  type LocalEditResult,
} from '@/api/tree'
import { TextDiffView } from '@/components/common/text-diff-view'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/callout'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { readableError } from '@/lib/errors'
import { cn } from '@/lib/utils'
import { countCharacters } from '@/lib/word-count'

interface LocalEditDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  nodeId: string
  baseContentHash: string
  repairInstruction?: string
  /** 打开弹窗时的完整正文；选区是相对它算的。 */
  content: string
  selectionStart: number
  selectionEnd: number
  /** 采纳：把拼回后的完整正文交回编辑器（仍由作者点保存才落库）。 */
  onAdopt: (content: string, hash: string) => void
}

/**
 * 局部 AI 编辑（方案 §3.9）。
 *
 * 打开时就已经有选区了——作者在正文里划了一段才发现想改，不该再让他
 * 重新选一遍。弹窗只负责「这一段改成什么样」，改完回填编辑器，不直接
 * 写服务端：那里还有一次保存确认，作者会看到整篇。
 *
 * 预览刻意用 `TextDiffView` 只比**选中那一段**：整篇 diff 会把选区外的
 * 等长内容也画出来，作者反而看不出模型到底动了什么。
 */
export function LocalEditDialog(props: LocalEditDialogProps) {
  // 用 key 让每次「打开 + 换选区」都得到一个全新的内部状态：比在 effect 里
  // 清空更可靠（关闭动画期间不会闪回上一次的建议），也不会触发级联渲染。
  return (
    <LocalEditDialogInner
      key={props.open ? `${props.selectionStart}-${props.selectionEnd}` : 'closed'}
      {...props}
    />
  )
}

function LocalEditDialogInner({
  open,
  onOpenChange,
  nodeId,
  baseContentHash: initialHash,
  repairInstruction,
  content: initialContent,
  selectionStart,
  selectionEnd,
  onAdopt,
}: LocalEditDialogProps) {
  const [content] = useState(initialContent)
  const [baseContentHash] = useState(initialHash)
  const [intent, setIntent] = useState<LocalEditIntent>(repairInstruction ? 'continuity' : 'polish')
  const [instruction, setInstruction] = useState(repairInstruction ?? '')
  const [mode, setMode] = useState<'rewrite' | 'diagnose'>('rewrite')
  const [result, setResult] = useState<LocalEditResult | null>(null)
  const [diagnosis, setDiagnosis] = useState<LocalDiagnoseResult | null>(null)
  const edit = useLocalEdit()
  const diagnose = useDiagnose()

  /** 切换模式必须清空旧结果：两种模式的产物不能混着显示。 */
  const switchMode = (next: 'rewrite' | 'diagnose') => {
    setMode(next)
    setResult(null)
    setDiagnosis(null)
    setRejected([])
  }

  const selected = content.slice(selectionStart, selectionEnd)

  const suggestion = result?.suggestion ?? ''
  // 逐段采纳：哪些段落用 AI 版本。默认全用；段数对不上时后端返回空数组，
  // 这时退回整段替换（不做「一半」的假选项）。
  const segments = result?.segments ?? []
  const [rejected, setRejected] = useState<number[]>([])

  // 依赖 `result` 而不是 `segments`：后者是每次渲染新建的数组字面量，
  // 依赖它会让 memo 永远失效。
  const composed = useMemo(() => {
    const list = result?.segments ?? []
    if (list.length === 0) return result?.suggestion ?? ''
    return list
      .map((item) =>
        rejected.includes(item.index) ? item.original : item.suggestion,
      )
      .join('\n\n')
  }, [result, rejected])

  const changed = useMemo(
    () => Boolean(result) && composed !== selected,
    [result, composed, selected],
  )

  const busy = edit.isPending || diagnose.isPending

  const run = () => {
    // DOM 使用 UTF-16 偏移，Python 接口使用 Unicode 码点。
    const range = {
      baseContentHash,
      selectionStart: Array.from(content.slice(0, selectionStart)).length,
      selectionEnd: Array.from(content.slice(0, selectionEnd)).length,
    }
    if (mode === 'diagnose') {
      diagnose.mutate(
        { nodeId, ...range, intent, instruction },
        { onSuccess: (data) => setDiagnosis(data) },
      )
      return
    }
    edit.mutate(
      {
        nodeId,
        ...range,
        intent,
        instruction,
        preview: true,
      },
      {
        onSuccess: (data) => {
          setResult(data)
          // 重新生成时清空「忽略」，否则上一轮的段号会套到新稿上。
          setRejected([])
        },
      },
    )
  }

  const errorText = edit.isError
    ? readableError(edit.error, '局部改写失败，请稍后重试')
    : diagnose.isError
      ? readableError(diagnose.error, '诊断失败，请稍后重试')
      : null

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="改这一段"
      description={`选中 ${countCharacters(selected)} 字。只改这一段，前后文一个字符都不会动。`}
      className="max-w-3xl"
    >
      <div className="space-y-4">
        {/* 先选「诊断 / 改写」（方案 §3.9 的第一步）。诊断不改稿，
            所以它不需要选区外的任何保证——两种语义各走各的端点。 */}
        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            type="button"
            size="sm"
            variant={mode === 'rewrite' ? 'default' : 'outline'}
            onClick={() => switchMode('rewrite')}
          >
            改写
          </Button>
          <Button
            type="button"
            size="sm"
            variant={mode === 'diagnose' ? 'default' : 'outline'}
            onClick={() => switchMode('diagnose')}
          >
            诊断
          </Button>
          <span className="text-xs text-muted-foreground">
            {mode === 'rewrite' ? '改这一段，回填编辑器' : '只给意见，不改正文'}
          </span>
        </div>

        <div className="space-y-2">
          <Label>{mode === 'rewrite' ? '改法' : '看什么'}</Label>
          <div className="flex flex-wrap gap-1.5">
            {LOCAL_EDIT_INTENTS.filter((item) => item.value !== 'continuity' || repairInstruction).map((item) => (
              <Button
                key={item.value}
                type="button"
                size="sm"
                variant={intent === item.value ? 'default' : 'outline'}
                onClick={() => setIntent(item.value)}
                title={item.hint}
              >
                {item.label}
              </Button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">
            {mode === 'rewrite'
              ? LOCAL_EDIT_INTENTS.find((item) => item.value === intent)?.hint
              : LOCAL_EDIT_INTENTS.find((item) => item.value === intent)
                  ?.hintDiagnose}
          </p>
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="local-edit-instruction">补充要求（可选）</Label>
          <Input
            id="local-edit-instruction"
            value={instruction}
            onChange={(event) => setInstruction(event.target.value)}
            placeholder="例如：去掉重复的「忽然」，把最后一句压短"
            maxLength={500}
          />
        </div>

        <div className="flex items-center gap-2">
          <Button type="button" size="sm" onClick={run} disabled={busy}>
            {busy ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : mode === 'diagnose' ? (
              <ClipboardCheck aria-hidden="true" />
            ) : result ? (
              <RefreshCw aria-hidden="true" />
            ) : (
              <Sparkles aria-hidden="true" />
            )}
            {mode === 'diagnose'
              ? diagnosis
                ? '重新诊断'
                : '生成诊断'
              : result
                ? '换一个改法'
                : '生成建议'}
          </Button>
          <span className="text-xs text-muted-foreground">
            {mode === 'diagnose'
              ? '诊断只给意见，正文一个字都不会变'
              : '建议只回填编辑器，不会直接写入正文'}
          </span>
        </div>

        {errorText ? (
          <Callout tone="danger">
            <p>{errorText}</p>
            {mode === 'rewrite' ? (
              <p className="mt-1 text-xs">
                局部编辑只在选区内改动。出现这个提示通常是模型多改了选区外、
                或把上下文一起返回了——换个改法或缩小选区再试。
              </p>
            ) : null}
          </Callout>
        ) : null}

        {mode === 'diagnose' && diagnosis ? (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="secondary" className="font-normal">
                诊断意见 {diagnosis.issues.length} 条
              </Badge>
              <span className="text-xs text-muted-foreground">
                选中 {countCharacters(selected)} 字
              </span>
              {diagnosis.droppedIssues > 0 ? (
                <span className="text-xs text-muted-foreground">
                  · {diagnosis.droppedIssues} 条没有引用原文，已略过
                </span>
              ) : null}
            </div>
            {diagnosis.summary ? (
              <p className="rounded-md border bg-muted/25 px-2.5 py-2 text-xs leading-relaxed">
                {diagnosis.summary}
              </p>
            ) : null}
            <ul className="max-h-80 space-y-1.5 overflow-y-auto pr-1">
              {diagnosis.issues.map((issue, index) => (
                <li
                  key={issue.kind + '-' + String(index)}
                  className={cn(
                    'rounded-md border px-2.5 py-2 text-xs',
                    issue.quoteMatched ? 'bg-card' : 'border-dashed bg-muted/25',
                  )}
                >
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge variant="outline" className="font-normal">
                      {issue.kind}
                    </Badge>
                    {issue.quoteMatched ? null : (
                      <Badge variant="warning">引用没对上原文</Badge>
                    )}
                  </div>
                  <blockquote className="mt-1 border-l-2 pl-2 text-[11px] leading-relaxed text-muted-foreground">
                    「{issue.quote}」
                  </blockquote>
                  <p className="mt-1 leading-relaxed">{issue.comment}</p>
                  {issue.fix ? (
                    <p className="mt-0.5 text-[11px] text-muted-foreground">
                      怎么改：{issue.fix}
                    </p>
                  ) : null}
                </li>
              ))}
            </ul>
            <p className="text-[11px] text-muted-foreground">
              诊断不改正文。想按意见改，切到「改写」再生成一次。
            </p>
          </div>
        ) : null}

        {mode === 'rewrite' && result ? (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={changed ? 'success' : 'secondary'} className="font-normal">
                {changed ? '有改动' : '与原文相同'}
              </Badge>
              <span className="text-xs text-muted-foreground">
                {countCharacters(selected)} → {countCharacters(suggestion)} 字
              </span>
              {result.echoedContext ? (
                <span className="text-xs text-muted-foreground">
                  · 已自动去掉模型回带的上下文
                </span>
              ) : null}
            </div>
            {segments.length > 0 ? (
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-medium">
                    逐段采纳（{segments.length - rejected.length}/{segments.length} 段用建议）
                  </span>
                  <div className="flex gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="h-7 px-2"
                      onClick={() => setRejected([])}
                    >
                      全部采用
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="h-7 px-2"
                      onClick={() => setRejected(segments.map((item) => item.index))}
                    >
                      全部保留原文
                    </Button>
                  </div>
                </div>
                <ul className="max-h-60 space-y-1.5 overflow-y-auto pr-1 text-sm">
                  {segments.map((item) => {
                    const keepOriginal = rejected.includes(item.index)
                    const same = item.original === item.suggestion
                    return (
                      <li
                        key={item.index}
                        className="flex items-start gap-2 rounded-md border px-2 py-1.5"
                      >
                        <input
                          type="checkbox"
                          className="mt-1"
                          aria-label={`第 ${item.index + 1} 段采用建议`}
                          checked={!keepOriginal}
                          disabled={same}
                          onChange={(event) =>
                            setRejected((current) =>
                              event.target.checked
                                ? current.filter((value) => value !== item.index)
                                : [...current, item.index],
                            )
                          }
                        />
                        <div className="min-w-0 flex-1 space-y-0.5">
                          <p className="text-xs text-muted-foreground">
                            第 {item.index + 1} 段
                            {same ? ' · 与原文相同' : ''}
                            {keepOriginal ? ' · 保留原文' : ''}
                          </p>
                          <p className="break-words">
                            {keepOriginal ? item.original : item.suggestion}
                          </p>
                        </div>
                      </li>
                    )
                  })}
                </ul>
              </div>
            ) : result ? (
              <p className="text-xs text-muted-foreground">
                建议稿与原文的分段对不上（段数不同，或原文不是空行分段），只能整段替换。
              </p>
            ) : null}

            <div className="max-h-80 overflow-y-auto rounded-md border bg-paper p-3">
              <TextDiffView
                before={selected}
                after={composed}
                beforeLabel="原文"
                afterLabel="建议"
              />
            </div>
          </div>
        ) : null}

        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" size="sm" onClick={() => onOpenChange(false)}>
            取消
          </Button>
          {mode === 'rewrite' ? (
          <Button
            type="button"
            size="sm"
            disabled={!result || !changed}
            onClick={() => {
              if (!result) return
              // 服务端保证选区外原样保留，逐段采纳也使用同一份原稿和 DOM 偏移。
              onAdopt(
                segments.length === 0
                  ? result.content
                  : content.slice(0, selectionStart) + composed + content.slice(selectionEnd),
                result.baseContentHash,
              )
              onOpenChange(false)
            }}
          >
            <Scissors aria-hidden="true" />
            采纳并回到编辑器
          </Button>
          ) : null}
        </div>
      </div>
    </Dialog>
  )
}