import { useState } from 'react'
import { Loader2, Sparkles } from 'lucide-react'

import type { GenerationSettings } from '@/api/types'
import { ConstraintChips } from '@/components/generation/constraint-chips'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

interface GenerationBriefDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  presetOptions: readonly string[]
  initialPresets: string[]
  defaults: GenerationSettings | null
  isGenerating: boolean
  onGenerate: (settings: GenerationSettings) => void
  /** 故事事实不展示风格预设；文风/画风卡展示。 */
  showPresets?: boolean
  /** 紧凑版：无 chips、无折叠、无分隔线；仅故事事实使用。 */
  compact?: boolean
}

function inheritedConstraintText(
  defaults: GenerationSettings | null,
): string {
  if (!defaults) {
    return ''
  }
  const raw = defaults.constraints
    ? defaults.constraints
    : [defaults.rules, defaults.limits].filter(Boolean).join('\n')
  return raw
    .split(/[\n；;]+/)
    .map((line) => line.trim())
    .filter(Boolean)
    .join('\n')
}

function lineCount(value: string): number {
  return value
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean).length
}

/** 生成前 Brief：默认值自动带上，这里只加“本次不同的部分”。 */
export function GenerationBriefDialog({
  open,
  onOpenChange,
  title,
  presetOptions,
  initialPresets,
  defaults,
  isGenerating,
  onGenerate,
  showPresets = true,
  compact = false,
}: GenerationBriefDialogProps) {
  const [presets, setPresets] = useState<string[]>(() => {
    if (initialPresets.length > 0) return initialPresets
    return defaults?.presets ?? []
  })
  const [delta, setDelta] = useState('')
  const [referenceText, setReferenceText] = useState('')
  const [referenceOpen, setReferenceOpen] = useState(false)

  const inheritedConstraints = inheritedConstraintText(defaults)
  const inheritedConstraintCount = lineCount(inheritedConstraints)
  const inheritedNodes = defaults?.reference_node_ids?.length ?? 0
  const inheritedSettings = defaults?.reference_setting_ids?.length ?? 0
  const inheritedReference = defaults?.reference_text?.trim() ? 1 : 0
  const hasInherited =
    inheritedConstraintCount > 0 ||
    inheritedNodes > 0 ||
    inheritedSettings > 0 ||
    inheritedReference > 0

  function togglePreset(value: string) {
    setPresets((current) =>
      current.includes(value)
        ? current.filter((item) => item !== value)
        : [...current, value],
    )
  }

  function handleGenerate() {
    const mergedConstraints = [inheritedConstraints, delta.trim()]
      .filter(Boolean)
      .join('\n')
    onGenerate({
      ...(defaults ?? {}),
      presets: showPresets ? presets : [],
      constraints: mergedConstraints || null,
      rules: null,
      limits: null,
      reference_text: referenceText.trim() || defaults?.reference_text || null,
      reference_node_ids: defaults?.reference_node_ids ?? [],
      reference_setting_ids: defaults?.reference_setting_ids ?? [],
      granularity: defaults?.granularity ?? 'scene',
    })
  }

  const options = Array.from(
    new Set([...presetOptions, ...initialPresets, ...(defaults?.presets ?? [])]),
  )

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      description={
        compact
          ? undefined
          : '项目默认已自动带上；这里只加本次不同的部分，全部可留空。'
      }
      className="max-w-2xl"
    >
      <div className={cn('space-y-5', compact && 'space-y-4')}>
        {compact ? (
          hasInherited ? (
            <p className="text-xs text-muted-foreground">
              已沿用项目默认：
              {[
                inheritedConstraintCount > 0
                  ? `${inheritedConstraintCount} 条约束`
                  : null,
                inheritedReference > 0 ? '1 段参考文字' : null,
                inheritedNodes > 0 ? `${inheritedNodes} 个节点` : null,
                inheritedSettings > 0 ? `${inheritedSettings} 张设定卡` : null,
              ]
                .filter(Boolean)
                .join('、')}
            </p>
          ) : null
        ) : hasInherited ? (
          <div className="rounded-md border bg-muted/20 px-3 py-2 text-xs">
            <p className="font-medium">已沿用项目默认</p>
            <div className="mt-1 flex flex-wrap gap-2">
              {inheritedConstraintCount > 0 ? (
                <Badge variant="secondary">
                  {inheritedConstraintCount} 条约束
                </Badge>
              ) : null}
              {inheritedReference > 0 ? (
                <Badge variant="secondary">1 段参考文字</Badge>
              ) : null}
              {inheritedNodes > 0 ? (
                <Badge variant="secondary">{inheritedNodes} 个节点</Badge>
              ) : null}
              {inheritedSettings > 0 ? (
                <Badge variant="secondary">
                  {inheritedSettings} 张设定卡
                </Badge>
              ) : null}
            </div>
          </div>
        ) : null}

        {showPresets ? (
          <section className="space-y-2">
            <Label>风格预设</Label>
            <div className="flex flex-wrap gap-2">
              {options.map((option) => (
                <Button
                  key={option}
                  type="button"
                  size="sm"
                  variant={presets.includes(option) ? 'default' : 'outline'}
                  aria-pressed={presets.includes(option)}
                  onClick={() => togglePreset(option)}
                >
                  {option}
                </Button>
              ))}
            </div>
          </section>
        ) : null}

        {compact ? (
          <div className="space-y-2">
            <Label htmlFor="brief-delta">内容边界（可选）</Label>
            <Textarea
              id="brief-delta"
              aria-label="内容边界"
              rows={3}
              placeholder="不新增主要人物；结局保持开放"
              value={delta}
              onChange={(event) => setDelta(event.target.value)}
            />
          </div>
        ) : (
          <section className="border-t pt-4">
            <ConstraintChips
              value={delta}
              onChange={setDelta}
              label="本次补充"
              placeholder="在项目默认之外，本次额外加…"
              showCount={false}
            />
          </section>
        )}

        {compact ? (
          <div className="space-y-2">
            <Label htmlFor="brief-reference">内容素材（可选）</Label>
            <Textarea
              id="brief-reference"
              aria-label="内容素材"
              rows={3}
              placeholder="贴一段梗概或世界观说明"
              value={referenceText}
              onChange={(event) => setReferenceText(event.target.value)}
            />
          </div>
        ) : (
          <section className="space-y-2 border-t pt-4">
            <div className="flex items-center justify-between gap-2">
              <Label>本次参考文字</Label>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => setReferenceOpen((current) => !current)}
              >
                {referenceOpen ? '收起' : referenceText ? '编辑' : '添加'}
              </Button>
            </div>
            {referenceOpen ? (
              <Textarea
                aria-label="本次参考文字"
                rows={3}
                placeholder="贴一段这次的语感或场景；留空则沿用项目默认。"
                value={referenceText}
                onChange={(event) => setReferenceText(event.target.value)}
              />
            ) : null}
          </section>
        )}

        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            取消
          </Button>
          <Button type="button" disabled={isGenerating} onClick={handleGenerate}>
            {isGenerating ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <Sparkles aria-hidden="true" />
            )}
            {isGenerating ? '生成中…' : '开始生成'}
          </Button>
        </div>
      </div>
    </Dialog>
  )
}