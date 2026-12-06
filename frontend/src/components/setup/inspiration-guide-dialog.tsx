import { useState } from 'react'

import { guideQuestionsFor } from '@/lib/inspiration-guide'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'

interface InspirationGuideDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  workType: string
  isSaving: boolean
  /** 把非空答案一次存成灵感卡；由调用方关闭弹窗。 */
  onSubmit: (answers: { content: string; kind: string; note: string }[]) => void
}

/**
 * 灵感向导（方案 §3.2）：一轮 5–7 个问题，全部可以不答。
 *
 * 刻意不做成「必答问卷」：作者常常只答得出其中一两问，逼他填完就会
 * 得到一堆凑数的答案，那些答案留在灵感卡里比不写更碍事。
 */
export function InspirationGuideDialog({
  open,
  onOpenChange,
  workType,
  isSaving,
  onSubmit,
}: InspirationGuideDialogProps) {
  if (!open) {
    return null
  }
  return (
    <GuideSession
      onOpenChange={onOpenChange}
      workType={workType}
      isSaving={isSaving}
      onSubmit={onSubmit}
    />
  )
}

interface GuideSessionProps {
  onOpenChange: (open: boolean) => void
  workType: string
  isSaving: boolean
  onSubmit: (answers: { content: string; kind: string; note: string }[]) => void
}

/** 单次打开期间的答案：关掉就丢，不留下半答状态。 */
function GuideSession({
  onOpenChange,
  workType,
  isSaving,
  onSubmit,
}: GuideSessionProps) {
  const questions = guideQuestionsFor(workType)
  const [answers, setAnswers] = useState<Record<string, string>>({})

  const filled = questions
    .map((question) => ({
      question,
      text: (answers[question.id] ?? '').trim(),
    }))
    .filter((item) => item.text)

  return (
    <Dialog
      open
      onOpenChange={onOpenChange}
      title={`用 ${questions.length} 个问题理一理`}
      description="答得出来的就写，答不出来就留空——留空的不会变成一张空卡。"
      className="max-w-2xl"
    >
      <div className="space-y-4">
        <ol className="space-y-3">
          {questions.map((question, index) => (
            <li key={question.id} className="space-y-1.5">
              <label
                htmlFor={`guide-${question.id}`}
                className="block text-sm font-medium"
              >
                {index + 1}. {question.label}
              </label>
              <Textarea
                id={`guide-${question.id}`}
                aria-label={question.label}
                rows={1}
                maxLength={300}
                placeholder={question.placeholder}
                value={answers[question.id] ?? ''}
                onChange={(event) =>
                  setAnswers((current) => ({
                    ...current,
                    [question.id]: event.target.value,
                  }))
                }
              />
            </li>
          ))}
        </ol>

        <div className="flex flex-wrap justify-end gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
          >
            先不问
          </Button>
          <Button
            type="button"
            disabled={isSaving || filled.length === 0}
            onClick={() =>
              onSubmit(
                filled.map((item) => ({
                  content: item.text,
                  kind: item.question.kind,
                  note: `来自问题：${item.question.label}`,
                })),
              )
            }
          >
            存成灵感卡（{filled.length}）
          </Button>
        </div>
      </div>
    </Dialog>
  )
}
