import { useId } from 'react'

import { useStyleOptions } from '@/api/style'
import type { ShotSlot } from '@/api/types'
import { Label } from '@/components/ui/label'

/** 分镜受控槽位：与后端 `shot_slots` 单一真相保持一致。
 *
 * 这里不写死任何选项——写死就跑偏。门禁 E03 用后端枚举判定，
 * 前端若能自由输入，用户填了「中近景偏特写」再保存必然被拒，
 * 但他不知道为什么。下拉从 `/style-options` 取，天然同源。
 */
export const SLOT_FALLBACKS: Record<string, string[]> = {
  shot_type: ['大远景', '远景', '全景', '中景', '中近景', '特写'],
  angle: ['平视', '俯视', '仰视'],
  camera_motion: ['固定', '推', '拉', '摇', '移', '跟'],
  focal_length: ['24mm', '35mm', '50mm', '85mm'],
  lighting: ['顺光', '侧光', '逆光'],
  composition: ['三分', '中心对称', '对角线'],
  beat: ['establish', 'turn', 'react', 'action', 'insert', 'silent'],
}

export function useShotSlots(): Map<string, ShotSlot> {
  const query = useStyleOptions()
  const map = new Map<string, ShotSlot>()
  for (const slot of query.data?.shot_slots ?? []) {
    map.set(slot.id, slot)
  }
  return map
}

interface ShotSlotSelectProps {
  slotId: string
  label: string
  value: string
  slots?: Map<string, ShotSlot>
  disabled?: boolean
  onChange: (value: string) => void
}

/** 单槽下拉。空值表示「未定」，不是错误——E03 只校验非空值。 */
export function ShotSlotSelect({
  slotId,
  label,
  value,
  slots,
  disabled,
  onChange,
}: ShotSlotSelectProps) {
  const id = useId()
  const slot = slots?.get(slotId)
  const options = slot?.options ?? SLOT_FALLBACKS[slotId] ?? []
  // 值不在枚举内（老数据或手工填的）要保留显示，否则一打开就被静默清空。
  const stray = value !== '' && !options.includes(value)
  const note = slot?.note ?? ''

  return (
    <div className="space-y-1">
      <Label htmlFor={id}>{label}</Label>
      <select
        id={id}
        className={`h-9 w-full rounded-md border bg-transparent px-3 text-sm ${
          stray ? 'border-warning/60' : ''
        }`}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">未定</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
        {stray ? <option value={value}>{value}（不在枚举内）</option> : null}
      </select>
      {stray ? (
        <p className="text-xs text-warning-foreground">
          「{value}」不在受控词表内，导出会被门禁阻断。请从列表中重选。
        </p>
      ) : note ? (
        <p className="text-xs text-muted-foreground">{note}</p>
      ) : null}
    </div>
  )
}

/** 值是否在槽位枚举内；供页面在保存前做一次本地提示。 */
export function slotAccepts(slotId: string, value: string, slots?: Map<string, ShotSlot>) {
  if (!value) return true
  const options = slots?.get(slotId)?.options ?? SLOT_FALLBACKS[slotId] ?? []
  return options.length === 0 || options.includes(value)
}