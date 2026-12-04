import { ImagePlus, Trash2 } from 'lucide-react'

import type { Shot } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'

interface PromptBindingsPanelProps {
  shot: Shot
  characterName: Map<string, string>
  disabled?: boolean
  onRemove: (index: number) => void
  /** 点「加参考图」时由调用方弹出选择器——这里只负责表达意图。 */
  onAdd: () => void
}

const ROLE_LABELS: Record<string, string> = {
  character: '人物',
  scene: '场景',
  prop: '道具',
  reference: '参考',
}

/**
 * 参考图绑定面板。
 *
 * 顺序就是贴图顺序，所以列表不排序、不折叠——顺序本身就是信息。
 * `derived` 的条目会在重装配时被刷新，`manual` 的保留；这个区别要标出来，
 * 否则用户改完绑定又装配一次，会以为系统把手工改动吞了。
 */
export function PromptBindingsPanel({
  shot,
  characterName,
  disabled = false,
  onRemove,
  onAdd,
}: PromptBindingsPanelProps) {
  const bindings = shot.reference_bindings ?? []

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <Label>参考图绑定</Label>
        <Button size="sm" variant="outline" disabled={disabled} onClick={onAdd}>
          <ImagePlus aria-hidden="true" />
          加一张
        </Button>
      </div>

      {bindings.length === 0 ? (
        <p className="rounded-md border border-dashed px-3 py-2 text-xs text-muted-foreground">
          还没有绑定参考图。装配时会按角色/场景引用自动推导，也可以手动加。
        </p>
      ) : (
        <ol className="space-y-1 text-xs">
          {bindings.map((binding, index) => (
            <li
              key={`${binding.image}-${index}`}
              className="flex flex-wrap items-center gap-2 rounded-md border px-2 py-1.5"
            >
              <span className="w-5 shrink-0 text-muted-foreground">
                {binding.order}
              </span>
              <span className="shrink-0">
                {characterName.get(binding.setting_item_id) ??
                  ROLE_LABELS[binding.role] ??
                  binding.role}
              </span>
              <code className="min-w-0 flex-1 truncate text-muted-foreground">
                {binding.image}
              </code>
              {binding.controls.length > 0 ? (
                <span className="shrink-0 text-muted-foreground">
                  控制：{binding.controls.join('、')}
                </span>
              ) : null}
              <span
                className={`shrink-0 rounded px-1 ${
                  binding.source === 'manual'
                    ? 'bg-warning-soft text-warning-foreground'
                    : 'bg-muted text-muted-foreground'
                }`}
                title={
                  binding.source === 'manual'
                    ? '手工添加：重装配时会保留'
                    : '按引用推导：重装配时会按当前引用刷新'
                }
              >
                {binding.source === 'manual' ? '手工' : '推导'}
              </span>
              <Button
                size="sm"
                variant="ghost"
                disabled={disabled}
                onClick={() => onRemove(index)}
                aria-label={`删除第 ${binding.order} 张参考图`}
              >
                <Trash2 aria-hidden="true" className="text-destructive" />
              </Button>
            </li>
          ))}
        </ol>
      )}
      <p className="text-xs text-muted-foreground">
        列表顺序就是贴图顺序：主体先贴、环境后贴。
      </p>
    </div>
  )
}