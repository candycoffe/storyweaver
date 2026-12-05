import { useMemo, useState } from 'react'
import { Loader2, RefreshCw, Scissors, Sparkles } from 'lucide-react'

import {
  LOCAL_EDIT_INTENTS,
  useLocalEdit,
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

interface LocalEditDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  nodeId: string
  /** 打开弹窗时的完整正文；选区是相对它算的。 */
  content: string
  selectionStart: number
  selectionEnd: number
  /** 采纳：把拼回后的完整正文交回编辑器（仍由作者点保存才落库）。 */
  onAdopt: (content: string) => void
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
  content,
  selectionStart,
  selectionEnd,
  onAdopt,
}: LocalEditDialogProps) {
  const [intent, setIntent] = useState<LocalEditIntent>('polish')
  const [instruction, setInstruction] = useState('')
  const [result, setResult] = useState<LocalEditResult | null>(null)
  const edit = useLocalEdit()

  const selected = content.slice(selectionStart, selectionEnd)

  const suggestion = result?.suggestion ?? ''
  const changed = useMemo(
    () => Boolean(result) && suggestion !== selected,
    [result, suggestion, selected],
  )

  const run = () => {
    edit.mutate(
      {
        nodeId,
        selectionStart,
        selectionEnd,
        intent,
        instruction,
        preview: true,
      },
      { onSuccess: (data) => setResult(data) },
    )
  }

  const errorText = edit.isError
    ? readableError(edit.error, '局部改写失败，请稍后重试')
    : null

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="改这一段"
      description={`选中 ${selected.length} 字。只改这一段，前后文一个字符都不会动。`}
      className="max-w-3xl"
    >
      <div className="space-y-4">
        <div className="space-y-2">
          <Label>改法</Label>
          <div className="flex flex-wrap gap-1.5">
            {LOCAL_EDIT_INTENTS.map((item) => (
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
            {LOCAL_EDIT_INTENTS.find((item) => item.value === intent)?.hint}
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
          <Button type="button" size="sm" onClick={run} disabled={edit.isPending}>
            {edit.isPending ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : result ? (
              <RefreshCw aria-hidden="true" />
            ) : (
              <Sparkles aria-hidden="true" />
            )}
            {result ? '换一个改法' : '生成建议'}
          </Button>
          <span className="text-xs text-muted-foreground">
            建议只回填编辑器，不会直接写入正文
          </span>
        </div>

        {errorText ? (
          <Callout tone="danger">
            <p>{errorText}</p>
            <p className="mt-1 text-xs">
              局部编辑只在选区内改动。出现这个提示通常是模型多改了选区外、
              或把上下文一起返回了——换个改法或缩小选区再试。
            </p>
          </Callout>
        ) : null}

        {result ? (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={changed ? 'success' : 'secondary'} className="font-normal">
                {changed ? '有改动' : '与原文相同'}
              </Badge>
              <span className="text-xs text-muted-foreground">
                {selected.length} → {suggestion.length} 字
              </span>
              {result.echoedContext ? (
                <span className="text-xs text-muted-foreground">
                  · 已自动去掉模型回带的上下文
                </span>
              ) : null}
            </div>
            <div className="max-h-80 overflow-y-auto rounded-md border bg-paper p-3">
              <TextDiffView
                before={selected}
                after={suggestion}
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
          <Button
            type="button"
            size="sm"
            disabled={!result || !changed}
            onClick={() => {
              if (!result) return
              onAdopt(result.content)
              onOpenChange(false)
            }}
          >
            <Scissors aria-hidden="true" />
            采纳并回到编辑器
          </Button>
        </div>
      </div>
    </Dialog>
  )
}