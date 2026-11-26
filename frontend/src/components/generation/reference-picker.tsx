import { useMemo, useState } from 'react'

import type { SettingItem, StoryNode } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'

const NODE_STATUS_LABELS: Record<string, string> = {
  selected: '当前路径',
  candidate: '候选',
  branch: '旧分支',
}

const SETTING_TYPE_LABELS: Record<string, string> = {
  character: '人物',
  scene: '场景',
  prop: '道具',
}

const NODE_GROUPS = ['selected', 'candidate', 'branch'] as const

interface ReferencePickerProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  nodes: StoryNode[]
  settings: SettingItem[]
  nodeIds: string[]
  settingIds: string[]
  onNodeIdsChange: (ids: string[]) => void
  onSettingIdsChange: (ids: string[]) => void
}

/** 参考节点/设定卡选择器：搜索 + 分组 + 勾选，不再用双栏滚动列表。 */
export function ReferencePicker({
  open,
  onOpenChange,
  nodes,
  settings,
  nodeIds,
  settingIds,
  onNodeIdsChange,
  onSettingIdsChange,
}: ReferencePickerProps) {
  const [tab, setTab] = useState<'nodes' | 'settings'>('nodes')
  const [search, setSearch] = useState('')

  const keyword = search.trim().toLowerCase()

  const groupedNodes = useMemo(() => {
    const filtered = keyword
      ? nodes.filter((node) => node.title.toLowerCase().includes(keyword))
      : nodes
    const groups: {
      status: string
      label: string
      items: typeof nodes
    }[] = NODE_GROUPS.map((status) => ({
      status,
      label: NODE_STATUS_LABELS[status] ?? status,
      items: filtered.filter((node) => node.status === status),
    }))
    const other = filtered.filter(
      (node) => !NODE_GROUPS.includes(node.status as (typeof NODE_GROUPS)[number]),
    )
    if (other.length > 0) {
      groups.push({ status: 'other', label: '其他', items: other })
    }
    return groups.filter((group) => group.items.length > 0)
  }, [keyword, nodes])

  const filteredSettings = useMemo(() => {
    const filtered = keyword
      ? settings.filter((item) => item.name.toLowerCase().includes(keyword))
      : settings
    return (['character', 'scene', 'prop'] as const)
      .map((type) => ({
        type,
        label: SETTING_TYPE_LABELS[type] ?? type,
        items: filtered.filter((item) => item.type === type),
      }))
      .filter((group) => group.items.length > 0)
  }, [keyword, settings])

  function toggleNode(id: string) {
    onNodeIdsChange(
      nodeIds.includes(id)
        ? nodeIds.filter((item) => item !== id)
        : [...nodeIds, id],
    )
  }

  function toggleSetting(id: string) {
    onSettingIdsChange(
      settingIds.includes(id)
        ? settingIds.filter((item) => item !== id)
        : [...settingIds, id],
    )
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="选择参考资料"
      description="只把这里选中的节点与设定卡注入本次生成。"
      className="max-w-2xl"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="sm"
          variant={tab === 'nodes' ? 'default' : 'outline'}
          aria-pressed={tab === 'nodes'}
          onClick={() => setTab('nodes')}
        >
          故事节点
          {nodeIds.length > 0 ? (
            <Badge variant="secondary">{nodeIds.length}</Badge>
          ) : null}
        </Button>
        <Button
          type="button"
          size="sm"
          variant={tab === 'settings' ? 'default' : 'outline'}
          aria-pressed={tab === 'settings'}
          onClick={() => setTab('settings')}
        >
          设定卡
          {settingIds.length > 0 ? (
            <Badge variant="secondary">{settingIds.length}</Badge>
          ) : null}
        </Button>
        <Input
          className="ml-auto h-9 w-full max-w-56"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="搜索标题或名字"
          aria-label="搜索参考资料"
        />
      </div>

      <div className="max-h-[52vh] space-y-4 overflow-y-auto rounded-md border p-3">
        {tab === 'nodes' ? (
          nodes.length === 0 ? (
            <p className="text-sm text-muted-foreground">还没有故事节点。</p>
          ) : groupedNodes.length === 0 ? (
            <p className="text-sm text-muted-foreground">没有匹配的节点。</p>
          ) : (
            groupedNodes.map((group) => (
              <section key={group.status} className="space-y-1">
                <p className="text-xs font-medium text-muted-foreground">
                  {group.label}
                </p>
                {group.items.map((node) => (
                  <label
                    key={node.id}
                    className="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-accent"
                  >
                    <input
                      type="checkbox"
                      checked={nodeIds.includes(node.id)}
                      onChange={() => toggleNode(node.id)}
                    />
                    <span className="min-w-0 flex-1 truncate">{node.title}</span>
                  </label>
                ))}
              </section>
            ))
          )
        ) : settings.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            还没有设定卡。先在设定集里创建人物、场景或道具。
          </p>
        ) : filteredSettings.length === 0 ? (
          <p className="text-sm text-muted-foreground">没有匹配的设定卡。</p>
        ) : (
          filteredSettings.map((group) => (
            <section key={group.type} className="space-y-1">
              <p className="text-xs font-medium text-muted-foreground">{group.label}</p>
              {group.items.map((item) => (
                <label
                  key={item.id}
                  className="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-accent"
                >
                  <input
                    type="checkbox"
                    checked={settingIds.includes(item.id)}
                    onChange={() => toggleSetting(item.id)}
                  />
                  <span className="min-w-0 flex-1 truncate">{item.name}</span>
                </label>
              ))}
            </section>
          ))
        )}
      </div>

      <div className="flex justify-end">
        <Button type="button" onClick={() => onOpenChange(false)}>
          完成
        </Button>
      </div>
    </Dialog>
  )
}