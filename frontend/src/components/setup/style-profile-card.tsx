import { useState } from 'react'
import { ChevronDown, ChevronRight, Loader2, Sparkles } from 'lucide-react'

import { useMatchStyleProfile } from '@/api/style'
import type { Project, StyleOptions } from '@/api/types'
import { HelpButton } from '@/components/help/help-button'
import { PresetChips } from '@/components/setup/preset-chips'
import { StyleMatchDialog } from '@/components/setup/style-match-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import {
  STYLE_REFERENCE_LIMIT,
  STYLE_SAMPLE_LIMIT,
  conflictMessages,
  profileSummary,
} from '@/lib/style-profile'

interface StyleProfileCardProps {
  project: Project
  lastChapter?: string | null
  options: StyleOptions | undefined
  optionsError: string | null
  onOptionsRetry?: () => void
  profile: Record<string, string>
  custom: Record<string, string[]>
  reference: string
  sample: string
  sampleSource: 'human' | 'ai' | null
  prohibitions: string[]
  onProfileChange: (next: Record<string, string>) => void
  onCustomChange: (next: Record<string, string[]>) => void
  onReferenceChange: (next: string) => void
  onSampleChange: (next: string, source: 'human' | 'ai' | null) => void
  onProhibitionsChange: (next: string[]) => void
}

/** 文风卡 v2：默认折叠；展开后是 7 板块 + 禁止项 + 参考片段 + AI 匹配。 */
export function StyleProfileCard({
  project,
  lastChapter,
  options,
  optionsError,
  onOptionsRetry,
  profile,
  custom,
  reference,
  sample,
  sampleSource,
  prohibitions,
  onProfileChange,
  onCustomChange,
  onReferenceChange,
  onSampleChange,
  onProhibitionsChange,
}: StyleProfileCardProps) {
  const [open, setOpen] = useState(false)
  const match = useMatchStyleProfile()
  const [matchOpen, setMatchOpen] = useState(false)
  const [matchError, setMatchError] = useState<string | null>(null)

  const usingChapter = !reference.trim() && Boolean(lastChapter?.trim())
  // 只在作者主动点击匹配时送出文稿，样例或推荐不会直接改写原设置。
  const chapterSample = lastChapter?.trim().slice(-STYLE_REFERENCE_LIMIT) ?? ''
  const matchText = usingChapter ? chapterSample : reference.trim()

  const summary = profileSummary(profile, prohibitions)
  const conflicts = options ? conflictMessages(profile, options.conflicts) : []

  function handleBoardChange(boardId: string, label: string) {
    const next = { ...profile }
    if (label) {
      next[boardId] = label
    } else {
      delete next[boardId]
    }
    onProfileChange(next)
  }

  async function handleMatch() {
    if (!options || !matchText) {
      return
    }
    setMatchError(null)
    try {
      await match.mutateAsync({
        projectId: project.id,
        payload: {
          reference: matchText,
          profile,
          custom,
          prohibitions,
        },
      })
      setMatchOpen(true)
      setMatchError(null)
      // 结果挂在 mutation 上，Dialog 从 data 读取。
    } catch (error) {
      setMatchError(readableError(error, 'AI 匹配失败，请重试'))
    }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            className="flex min-w-0 items-center gap-2 text-left"
            aria-expanded={open}
            onClick={() => setOpen((current) => !current)}
          >
            {open ? (
              <ChevronDown className="size-4 shrink-0" aria-hidden="true" />
            ) : (
              <ChevronRight className="size-4 shrink-0" aria-hidden="true" />
            )}
            <CardTitle>文风</CardTitle>
            <span className="truncate text-xs text-muted-foreground">{summary}</span>
          </button>
          <HelpButton section="setup" block="style-contract" label="文风" />
        </div>
      </CardHeader>

      {open ? (
        <CardContent className="space-y-5">
          {optionsError ? (
            <div className="space-y-2">
              <p className="text-sm text-destructive">{optionsError}</p>
              {onOptionsRetry ? (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={onOptionsRetry}
                >
                  重试
                </Button>
              ) : null}
            </div>
          ) : !options ? (
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" aria-hidden="true" />
              加载文风选项…
            </p>
          ) : (
            <>
              {conflicts.length > 0 ? (
                <p className="text-sm text-destructive">
                  {conflicts.join('；')}；请改掉其中一个再保存。
                </p>
              ) : null}

              <section className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <Label htmlFor="style-reference">参考片段（可选）</Label>
                  <span
                    className={
                      reference.length > STYLE_REFERENCE_LIMIT
                        ? 'text-xs text-destructive'
                        : 'text-xs text-muted-foreground'
                    }
                  >
                    {reference.length}/{STYLE_REFERENCE_LIMIT}
                  </span>
                </div>
                <Textarea
                  id="style-reference"
                  rows={2}
                  maxHeight="24vh"
                  maxLength={STYLE_REFERENCE_LIMIT}
                  value={reference}
                  placeholder={chapterSample ? '留空可直接匹配最近一章，也可粘贴其他片段。' : '贴一小段你喜欢的正文，AI 会据此推荐文风。'}
                  onChange={(event) => onReferenceChange(event.target.value)}
                />
                <div className="flex flex-wrap items-center justify-end gap-2">
                  <Button
                    type="button"
                    size="sm"
                    disabled={!matchText || match.isPending}
                    onClick={() => void handleMatch()}
                  >
                    {match.isPending ? (
                      <Loader2 className="animate-spin" aria-hidden="true" />
                    ) : (
                      <Sparkles aria-hidden="true" />
                    )}
                    {usingChapter ? '用最近一章匹配' : 'AI 匹配'}
                  </Button>
                </div>
                {matchError ? (
                  <p className="text-sm text-destructive">{matchError}</p>
                ) : null}
              </section>

              <details className="space-y-2">
                <summary className="cursor-pointer py-1 text-sm font-medium">语感样例{sample.trim() ? ' · 已填写' : ''}</summary>

                <Textarea
                  id="style-sample"
                  aria-label="语感样例"
                  autoResize={false}
                  rows={3}
                  maxLength={STYLE_SAMPLE_LIMIT}
                  value={sample}
                  placeholder="AI 匹配后自动填入；也可手改。"
                  onChange={(event) =>
                    onSampleChange(event.target.value, 'human')
                  }
                />
                <p className="text-right text-xs text-muted-foreground">
                  {sample.length}/{STYLE_SAMPLE_LIMIT}
                </p>
              </details>
              <details className="space-y-4" open={conflicts.length > 0 || undefined}>
                <summary className="cursor-pointer py-1 text-sm font-medium">
                  自定义文风与禁止项
                </summary>
                <div className="space-y-4">
                  {options.boards.map((board) => (
                    <section key={board.id} className="space-y-2">
                      <div className="flex items-center gap-2">
                        <Label>{board.label}</Label>
                        <Badge
                          variant={board.kind === 'hard' ? 'secondary' : 'outline'}
                        >
                          {board.kind === 'hard' ? '硬约束' : '软倾向'}
                        </Badge>
                      </div>
                      <PresetChips
                        label={board.label}
                        mode="single"
                        options={board.options}
                        selected={profile[board.id] ? [profile[board.id]] : []}
                        customPresets={custom[board.id] ?? []}
                        onChange={(next) => handleBoardChange(board.id, next[0] ?? '')}
                        onCustomPresetsChange={(next) =>
                          onCustomChange({ ...custom, [board.id]: next })
                        }
                      />
                    </section>
                  ))}
                </div>

                <section className="space-y-2 border-t pt-4">
                  <Label>禁止项</Label>
                  <PresetChips
                    label="禁止项"
                    options={options.prohibitions}
                    selected={prohibitions}
                    customPresets={prohibitions.filter(
                      (label) => !options.prohibitions.includes(label),
                    )}
                    onChange={onProhibitionsChange}
                    onCustomPresetsChange={() => {}}
                  />
                </section>
              </details>
            </>
          )}
        </CardContent>
      ) : null}

      {matchOpen && match.data && options ? (
        <StyleMatchDialog
          open={matchOpen}
          onOpenChange={(next) => {
            if (!next) {
              setMatchOpen(false)
              match.reset()
            }
          }}
          result={match.data}
          options={options}
          profile={profile}
          custom={custom}
          prohibitions={prohibitions}
          sample={sample}
          sampleSource={sampleSource}
          onApply={(next) => {
            onProfileChange(next.profile)
            onCustomChange(next.custom)
            onProhibitionsChange(next.prohibitions)
            onSampleChange(next.sample, next.sampleSource)
            setMatchOpen(false)
            match.reset()
          }}
        />
      ) : null}
    </Card>
  )
}
