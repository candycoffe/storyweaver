import { useState } from 'react'
import { Loader2, Sparkles } from 'lucide-react'

import type { GenerationSettings } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'

interface StyleCardGenerateDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  kind: 'writing' | 'visual'
  presetOptions: readonly string[]
  initialPresets: string[]
  defaults: GenerationSettings | null
  isGenerating: boolean
  onGenerate: (settings: GenerationSettings) => void
}

/** 生成文风卡/画风卡前的可选设置；空项不参与生成。 */
export function StyleCardGenerateDialog({
  open,
  onOpenChange,
  kind,
  presetOptions,
  initialPresets,
  defaults,
  isGenerating,
  onGenerate,
}: StyleCardGenerateDialogProps) {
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

  // 项目默认里可能有卡片自定义预设，确保它们也能显示、取消和重新选中。
  const options = Array.from(
    new Set([...presetOptions, ...initialPresets, ...(defaults?.presets ?? [])]),
  )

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

  const title = kind === 'writing' ? '生成文风卡' : '生成画风卡'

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
            <Label htmlFor="style-generate-rules">规则（可选）</Label>
            <Textarea
              id="style-generate-rules"
              rows={3}
              placeholder="例：短句为主；不解释主题；保留口语停顿。"
              value={rules}
              onChange={(event) => setRules(event.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="style-generate-limits">限制（可选）</Label>
            <Textarea
              id="style-generate-limits"
              rows={3}
              placeholder="例：第一人称；样例 200–500 字；不要出现新角色。"
              value={limits}
              onChange={(event) => setLimits(event.target.value)}
            />
          </div>
        </div>

        <section className="space-y-2">
          <Label htmlFor="style-generate-reference">参考（可选）</Label>
          <Textarea
            id="style-generate-reference"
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