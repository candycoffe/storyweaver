import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'

/** 常用内容边界；点一下追加一行，再点一下移除。 */
export const DEFAULT_CONSTRAINTS = [
  '不新增主要人物',
  '不出现集中暴力',
  '对白不超过 3 轮',
  '单章不超过 800 字',
  '只写当前节点的一件事',
] as const

interface ConstraintChipsProps {
  value: string
  onChange: (next: string) => void
  label?: string
  placeholder?: string
  showCount?: boolean
}

function linesOf(value: string) {
  return value
    .split(/[\n；;]+/)
    .map((line) => line.trim())
    .filter(Boolean)
}

/** 预设 chips + 自由文本，合并成一份“内容约束”字符串。 */
export function ConstraintChips({
  value,
  onChange,
  label = '内容约束',
  placeholder = '例：不新增主要人物；不出现集中暴力；对白不超过 3 轮。',
  showCount = true,
}: ConstraintChipsProps) {
  const lines = linesOf(value)

  function toggle(text: string) {
    if (lines.includes(text)) {
      onChange(lines.filter((line) => line !== text).join('\n'))
      return
    }
    onChange([...lines, text].join('\n'))
  }

  return (
    <div className="space-y-2">
      <Label>{label}</Label>
      <div className="flex flex-wrap gap-2">
        {DEFAULT_CONSTRAINTS.map((text) => {
          const active = lines.includes(text)
          return (
            <Button
              key={text}
              type="button"
              size="sm"
              variant={active ? 'default' : 'outline'}
              aria-pressed={active}
              onClick={() => toggle(text)}
            >
              {text}
            </Button>
          )
        })}
      </div>
      <Textarea
        aria-label={label}
        rows={3}
        placeholder={placeholder}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
      {showCount ? (
        <p className="text-right text-xs text-muted-foreground">{lines.length} 条</p>
      ) : null}
    </div>
  )
}