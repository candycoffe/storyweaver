import { useState } from 'react'

import {
  useCombineInspirations,
  useCreateInspiration,
  useGeneratePremises,
  useBatchCreateInspirations,
  useDraftFromPremise,
  useInspirations,
  useUpdateInspiration,
} from '@/api/inspirations'
import type { InspirationKind, PremiseDraft } from '@/api/types'
import { GenerationPreviewDialog } from '@/components/setup/generation-preview-dialog'
import { InspirationGuideDialog } from '@/components/setup/inspiration-guide-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'

const KIND_LABELS: Record<InspirationKind, string> = {
  seed: '灵感',
  what_if: '如果',
  combo: '组合',
}

const KINDS = Object.keys(KIND_LABELS) as InspirationKind[]

interface InspirationGardenProps {
  projectId: string
  /** 把选中的内容填进「灵感 / 一句话故事」——只回填表单，仍需作者点保存。 */
  onUseAsInspiration: (text: string) => void
  /** 当前「灵感 / 一句话故事」里的原文，用来判断会不会覆盖掉作者写的东西。 */
  currentInspiration: string
  /** 当前表单里的故事事实六字段：作为预览的左列（旧值）。 */
  currentBible: Record<string, string>
  /** 把预览里勾选的六字段写回表单；仍需作者点保存。 */
  onApplyBible: (selected: Record<string, unknown>) => void
  /** 作品类型：决定向导问 5 问还是 6 问。空串按短篇问。 */
  workType: string
}

/**
 * 灵感花园（方案 §3.2）：先记零散点子，再谈结构。
 *
 * 三条边界写在这里，因为界面最容易破坏它们：
 * - 保存即落库（中断不丢），不放在「保存」按钮后面；
 * - 归档而不是删除：默认列表里隐藏，数据留着；
 * - AI 只给候选，选中的前提只回填表单，不直接写故事事实。
 */
export function InspirationGarden({
  projectId,
  onUseAsInspiration,
  currentInspiration,
  currentBible,
  onApplyBible,
  workType,
}: InspirationGardenProps) {
  const cardsQuery = useInspirations(projectId)
  const createCard = useCreateInspiration(projectId)
  const updateCard = useUpdateInspiration(projectId)
  const combine = useCombineInspirations(projectId)
  const generatePremises = useGeneratePremises(projectId)
  const draftFromPremise = useDraftFromPremise(projectId)
  const batchCreate = useBatchCreateInspirations(projectId)

  const [content, setContent] = useState('')
  const [kind, setKind] = useState<InspirationKind>('seed')
  const [combo, setCombo] = useState<string | null>(null)
  const [premises, setPremises] = useState<PremiseDraft[]>([])
  const [warnings, setWarnings] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [draft, setDraft] = useState<Record<string, unknown> | null>(null)
  const [draftLabel, setDraftLabel] = useState('前提 → 故事事实草稿')
  const [guideOpen, setGuideOpen] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editContent, setEditContent] = useState('')
  const [editNote, setEditNote] = useState('')

  const cards = cardsQuery.data?.items ?? []
  const archived = cardsQuery.data?.archived ?? 0

  /**
   * 把一段文字填进「灵感 / 一句话故事」。
   *
   * 会覆盖作者已经写下的内容时先确认——方案把「AI 覆盖原始点子」列为本节
   * 首要风险，而这里一次点击就能把整段灵感替换掉，且替换只发生在表单里、
   * 不点保存就还能撤回，但作者未必知道这一点。
   */
  function applyInspiration(text: string, label: string) {
    const existing = currentInspiration.trim()
    if (existing && existing !== text.trim()) {
      const ok = window.confirm(
        `${label}会替换现在的「灵感 / 一句话故事」。确定替换吗？（不点保存可以撤回）`,
      )
      if (!ok) return
    }
    onUseAsInspiration(text)
  }

  async function handleAdd() {
    const text = content.trim()
    if (!text) return
    setError(null)
    try {
      await createCard.mutateAsync({ content: text, kind })
      setContent('')
    } catch (caught) {
      setError(readableError(caught, '保存灵感失败，请重试'))
    }
  }

  /** 保存行内编辑；内容清空到空白直接拒，交给 readError 提示。 */
  /** 向导答案一次落库：整批一个事务，缺一条就整批不写。 */
  async function handleGuideSubmit(
    answers: { content: string; kind: string; note: string }[],
  ) {
    setError(null)
    try {
      await batchCreate.mutateAsync(
        answers.map((item) => ({
          content: item.content,
          kind: item.kind as 'seed' | 'what_if' | 'combo',
          note: item.note,
        })),
      )
      setGuideOpen(false)
    } catch (caught) {
      setError(readableError(caught, '保存向导答案失败，请重试'))
    }
  }

  /**
   * 把一条前提展开成六字段草稿，再交给现有的逐字段预览。
   *
   * 这里刻意不自己造一套确认界面：方案要求「从任一候选进入现有
   * 预览/应用/保存流程」，复用同一条路才不会出现两套勾选语义。
   */
  async function handleDraft(item: PremiseDraft, index: number) {
    setError(null)
    setBusy(true)
    try {
      const result = await draftFromPremise.mutateAsync({
        premise: item.premise,
        goal: item.goal,
        obstacle: item.obstacle,
        cost: item.cost,
      })
      setDraft(result.draft)
      setDraftLabel(`前提 ${index + 1} → 故事事实草稿`)
    } catch (caught) {
      setError(readableError(caught, '把前提展开成故事事实失败，请重试'))
    } finally {
      setBusy(false)
    }
  }

  async function handleSaveEdit(id: string) {
    const text = editContent.trim()
    if (!text) {
      setError('灵感内容不能为空')
      return
    }
    setError(null)
    try {
      await updateCard.mutateAsync({ id, content: text, note: editNote.trim() })
      setEditingId(null)
    } catch (caught) {
      setError(readableError(caught, '保存灵感失败，请重试'))
    }
  }

  async function handleArchive(id: string, status: 'active' | 'archived') {
    setError(null)
    try {
      await updateCard.mutateAsync({ id, status })
    } catch (caught) {
      setError(readableError(caught, '归档失败，请重试'))
    }
  }

  async function handleCombine() {
    setError(null)
    setBusy(true)
    try {
      const result = await combine.mutateAsync()
      setCombo(result.content)
    } catch (caught) {
      setError(readableError(caught, '组合灵感失败，请重试'))
    } finally {
      setBusy(false)
    }
  }

  /** 只换第 index 条：把这条和其余候选一起传给模型当「已给过的方向」。 */
  async function handleReplacePremise(index: number) {
    setError(null)
    setBusy(true)
    try {
      const avoid = premises.map((item) => item.premise)
      const result = await generatePremises.mutateAsync({ avoid })
      const next = result.items[0]
      if (!next) return
      setPremises((current) =>
        current.map((item, position) => (position === index ? next : item)),
      )
    } catch (caught) {
      setError(readableError(caught, '换这条失败，请重试'))
    } finally {
      setBusy(false)
    }
  }

  async function handlePremises() {
    setError(null)
    setBusy(true)
    try {
      const result = await generatePremises.mutateAsync({})
      setPremises(result.items)
      setWarnings(result.warnings)
    } catch (caught) {
      setError(readableError(caught, '生成前提失败，请重试'))
    } finally {
      setBusy(false)
    }
  }

  async function handleKeepCombo() {
    if (!combo) return
    setError(null)
    try {
      await createCard.mutateAsync({ content: combo, kind: 'combo' })
      setCombo(null)
    } catch (caught) {
      setError(readableError(caught, '保存组合失败，请重试'))
    }
  }

  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="灵感类型"
            className="h-9 rounded-md border bg-transparent px-2 text-sm"
            value={kind}
            onChange={(event) => setKind(event.target.value as InspirationKind)}
          >
            {KINDS.map((item) => (
              <option key={item} value={item}>
                {KIND_LABELS[item]}
              </option>
            ))}
          </select>
          <Textarea
            aria-label="灵感内容"
            className="min-h-9 flex-1 text-sm"
            rows={1}
            maxLength={300}
            placeholder="一句话、一个画面、一个词都行"
            value={content}
            onChange={(event) => setContent(event.target.value)}
          />
          <Button
            type="button"
            size="sm"
            disabled={createCard.isPending || !content.trim()}
            onClick={() => void handleAdd()}
          >
            记下
          </Button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => setGuideOpen(true)}
          >
            用几个问题理一理
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy || cards.length <= 1}
            onClick={() => void handleCombine()}
          >
            随机组合
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy || cards.length === 0}
            onClick={() => void handlePremises()}
          >
            AI 给几个前提
          </Button>
          {archived !== 0 ? (
            <span className="text-xs text-muted-foreground">
              另有 {archived} 条已归档
            </span>
          ) : null}
        </div>
      </div>

      {combo ? (
        <div className="space-y-2 rounded-lg border border-dashed px-3 py-2">
          <p className="text-sm">{combo}</p>
          <div className="flex gap-2">
            <Button type="button" size="sm" onClick={() => void handleKeepCombo()}>
              存成一张卡
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => setCombo(null)}
            >
              不要
            </Button>
          </div>
        </div>
      ) : null}

      {cards.length === 0 ? (
        <p className="text-xs text-muted-foreground">还没有灵感卡</p>
      ) : (
        <ul className="space-y-2">
          {cards.map((card) => (
            <li key={card.id} className="space-y-1 rounded-md border px-3 py-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="outline">{KIND_LABELS[card.kind]}</Badge>
                <span className="min-w-0 flex-1 break-words text-sm">
                  {card.content}
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="h-7 px-2"
                  aria-label={`编辑灵感 ${card.content.slice(0, 12)}`}
                  onClick={() => {
                    setEditingId(card.id)
                    setEditContent(card.content)
                    setEditNote(card.note ?? '')
                  }}
                >
                  编辑
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="h-7 px-2"
                  aria-label={`把「${card.content.slice(0, 12)}」设为灵感`}
                  onClick={() => applyInspiration(card.content, '这张灵感卡')}
                >
                  设为灵感
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="h-7 px-2"
                  aria-label={`归档灵感 ${card.content.slice(0, 12)}`}
                  onClick={() => void handleArchive(card.id, 'archived')}
                >
                  归档
                </Button>
              </div>
              {editingId === card.id ? (
                <div className="space-y-1.5">
                  <Textarea
                    aria-label="编辑灵感内容"
                    className="min-h-9 text-sm"
                    rows={1}
                    maxLength={300}
                    value={editContent}
                    onChange={(event) => setEditContent(event.target.value)}
                  />
                  <Textarea
                    aria-label="编辑灵感备注"
                    className="min-h-8 text-xs"
                    rows={1}
                    maxLength={200}
                    placeholder="备注（可选）"
                    value={editNote}
                    onChange={(event) => setEditNote(event.target.value)}
                  />
                  <div className="flex gap-2">
                    <Button
                      type="button"
                      size="sm"
                      disabled={updateCard.isPending}
                      onClick={() => void handleSaveEdit(card.id)}
                    >
                      保存
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      onClick={() => setEditingId(null)}
                    >
                      取消
                    </Button>
                  </div>
                </div>
              ) : card.note ? (
                <p className="text-xs text-muted-foreground">{card.note}</p>
              ) : null}
            </li>
          ))}
        </ul>
      )}

      {premises.length !== 0 ? (
        <div className="space-y-2 rounded-lg border px-3 py-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-sm font-medium">
              AI 给的前提（{premises.length}）
            </span>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => setPremises([])}
            >
              收起
            </Button>
          </div>
          {premises.map((item, index) => {
            // 三行合并成一句：嵌套列表在 TSX 里既难读也容易触发解析歧义。
            const detail = [
              item.goal ? `想要：${item.goal}` : '',
              item.obstacle ? `阻碍：${item.obstacle}` : '',
              item.cost ? `代价：${item.cost}` : '',
            ]
              .filter(Boolean)
              .join('　·　')
            return (
              <div
                key={index}
                className="space-y-1 rounded-md border px-3 py-2"
              >
                <p className="text-sm">{item.premise}</p>
                {detail ? (
                  <p className="text-xs text-muted-foreground">{detail}</p>
                ) : null}
                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="h-7 px-2"
                    aria-label={`采用第 ${index + 1} 条前提`}
                    onClick={() => applyInspiration(item.premise, '这条 AI 前提')}
                  >
                    填进一句话故事
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="h-7 px-2"
                    disabled={busy}
                    aria-label={`把第 ${index + 1} 条前提展开成故事事实`}
                    onClick={() => void handleDraft(item, index)}
                  >
                    展开成故事事实
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="h-7 px-2"
                    disabled={busy}
                    aria-label={`换掉第 ${index + 1} 条前提`}
                    onClick={() => void handleReplacePremise(index)}
                  >
                    换这条
                  </Button>
                </div>
              </div>
            )
          })}
          {warnings.length !== 0 ? (
            <ul className="space-y-1 text-xs text-muted-foreground">
              {warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          ) : null}
          <p className="text-xs text-muted-foreground">
            采用后只填进表单，点页面的保存才会写入。
          </p>
        </div>
      ) : null}

      {error ? <p className="text-xs text-destructive">{error}</p> : null}

      <InspirationGuideDialog
        open={guideOpen}
        onOpenChange={setGuideOpen}
        workType={workType}
        isSaving={batchCreate.isPending}
        onSubmit={(answers) => void handleGuideSubmit(answers)}
      />

      {/* 复用故事事实的逐字段预览：左旧右新、只写回勾选的字段。 */}
      <GenerationPreviewDialog
        open={draft !== null}
        onOpenChange={(next) => {
          if (!next) setDraft(null)
        }}
        title={draftLabel}
        data={draft ?? {}}
        oldData={currentBible}
        onApply={(selected) => {
          onApplyBible(selected)
          setDraft(null)
        }}
      />
    </div>
  )
}
