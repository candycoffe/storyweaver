import { useState } from 'react'
import { Loader2, Sparkles } from 'lucide-react'

import type { GenerationSettings } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'

interface GenerationBriefDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  presetOptions: readonly string[]
  initialPresets: string[]
  defaults: GenerationSettings | null
  isGenerating: boolean
  onGenerate: (settings: GenerationSettings) => void
}

/** 故事圣经与风格卡共用的生成前设置窗；所有字段可空。 */
export function GenerationBriefDialog({
  open,
  onOpenChange,
  title,
  presetOptions,
  initialPresets,
  defaults,
  isGenerating,
  onGenerate,
}: GenerationBriefDialogProps) {
  const [presets, setPresets] = useState<string[]>(() => {
    if (initialPresets.length > 0) return initialPresets
    return defaults?.presets ?? []
  })
  const [rules, setRules] = useState(defaults?.rules ?? '')
  const [limits, setLimits] = useState(defaults?.limits ?? '')
  const [referenceText, setReferenceText] = useState(defaults?.reference_text ?? '')

  function togglePreset(value: string) {
    setPresets((current) =>
      current.includes(value)
        ? current.filter((item) => item !== value)
        : [...current, value],
    )
  }

  function handleGenerate() {
    onGenerate({
      presets,
      rules: rules.trim() || null,
      limits: limits.trim() || null,
      reference_text: referenceText.trim() || null,
      reference_node_ids: defaults?.reference_node_ids ?? [],
      reference_setting_ids: defaults?.reference_setting_ids ?? [],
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
      description="下面都可以留空；留空项不会参与本次生成。"
      className="max-w-2xl"
    >
      <div className="space-y-5">
        <section className="space-y-2">
          <div className="flex items-center gap-2">
            <Label>预设（可选）</Label>
            <span className="text-xs text-muted-foreground">可多选</span>
          </div>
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

        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="brief-rules">规则（可选）</Label>
            <Textarea
              id="brief-rules"
              rows={3}
              placeholder="例：短句为主；不解释主题；保留口语停顿。"
              value={rules}
              onChange={(event) => setRules(event.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="brief-limits">限制（可选）</Label>
            <Textarea
              id="brief-limits"
              rows={3}
              placeholder="例：第一人称；样例 200–500 字；不要出现新角色。"
              value={limits}
              onChange={(event) => setLimits(event.target.value)}
            />
          </div>
        </div>

        <section className="space-y-2">
          <Label htmlFor="brief-reference">参考（可选）</Label>
          <Textarea
            id="brief-reference"
            rows={3}
            placeholder="贴一段想要的语感或场景；不会替换你已写的内容。"
            value={referenceText}
            onChange={(event) => setReferenceText(event.target.value)}
          />
          {defaults?.reference_node_ids?.length || defaults?.reference_setting_ids?.length ? (
            <p className="text-xs text-muted-foreground">
              已沿用项目 AI 写作设置中的参考节点/设定卡。
            </p>
          ) : null}
        </section>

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
            {isGenerating ? '生成中…' : '生成预览'}
          </Button>
        </div>
      </div>
    </Dialog>
  )
}