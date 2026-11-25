import { useState } from 'react'
import { Loader2, Settings2 } from 'lucide-react'

import { useProject, useUpdateProject } from '@/api/projects'
import { useSettingItems } from '@/api/settings'
import { useStoryTree } from '@/api/tree'
import type { GenerationSettings, Project } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { useGenerationSettingsActions } from '@/lib/generation-settings'
import { WRITING_STYLE_PRESETS } from '@/lib/style-presets'

interface GenerationSettingsDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  projectId: string
}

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

function asStringList(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === 'string')
    : []
}

/** 顶部「AI 写作设置」：项目默认 + 本次临时覆盖；所有字段可选。 */
export function GenerationSettingsDialog({
  open,
  onOpenChange,
  projectId,
}: GenerationSettingsDialogProps) {
  const projectQuery = useProject(projectId)
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="AI 写作设置（可选）"
      description="预设、规则、边界和参考都可以留空；留空项不会进入提示词。"
      className="max-w-2xl"
    >
      {projectQuery.isPending ? (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="size-4 animate-spin" aria-hidden="true" />
          正在加载项目设置…
        </div>
      ) : projectQuery.isError || !projectQuery.data ? (
        <p className="text-sm text-destructive">
          {readableError(projectQuery.error, '项目设置加载失败')}
        </p>
      ) : (
        <GenerationSettingsForm
          key={projectQuery.data.id}
          project={projectQuery.data}
          onClose={() => onOpenChange(false)}
        />
      )}
    </Dialog>
  )
}

function GenerationSettingsForm({
  project,
  onClose,
}: {
  project: Project
  onClose: () => void
}) {
  const updateProject = useUpdateProject()
  const treeQuery = useStoryTree(project.id)
  const settingsQuery = useSettingItems(project.id)
  const { override, setOverride, clearOverride } = useGenerationSettingsActions()
  const initial: GenerationSettings =
    override ?? project.generation_settings ?? {}

  const customWritingPresets = asStringList(
    (project.writing_style as Record<string, unknown> | null)?.custom_presets,
  )
  const presetOptions = Array.from(
    new Set([...WRITING_STYLE_PRESETS, ...customWritingPresets]),
  )

  const [presets, setPresets] = useState<string[]>(initial.presets ?? [])
  const [rules, setRules] = useState(initial.rules ?? '')
  const [limits, setLimits] = useState(initial.limits ?? '')
  const [referenceText, setReferenceText] = useState(initial.reference_text ?? '')
  const [nodeIds, setNodeIds] = useState<string[]>(initial.reference_node_ids ?? [])
  const [settingIds, setSettingIds] = useState<string[]>(
    initial.reference_setting_ids ?? [],
  )
  const [onlyThisTime, setOnlyThisTime] = useState(Boolean(override))
  const [error, setError] = useState<string | null>(null)

  const nodes = treeQuery.data?.nodes ?? []
  const settingItems = settingsQuery.data?.items ?? []
  const nodeMap = new Map(nodes.map((node) => [node.id, node]))
  const settingMap = new Map(settingItems.map((item) => [item.id, item]))

  function togglePreset(value: string) {
    setPresets((current) =>
      current.includes(value)
        ? current.filter((item) => item !== value)
        : [...current, value],
    )
  }

  function toggleNode(id: string) {
    setNodeIds((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
    )
  }

  function toggleSetting(id: string) {
    setSettingIds((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
    )
  }

  function clearAll() {
    setPresets([])
    setRules('')
    setLimits('')
    setReferenceText('')
    setNodeIds([])
    setSettingIds([])
    setError(null)
  }

  async function handleApply() {
    setError(null)
    const payload: GenerationSettings = {
      presets,
      rules: rules.trim() || null,
      limits: limits.trim() || null,
      reference_text: referenceText.trim() || null,
      reference_node_ids: nodeIds,
      reference_setting_ids: settingIds,
    }
    const isEmpty =
      presets.length === 0 &&
      !payload.rules &&
      !payload.limits &&
      !payload.reference_text &&
      nodeIds.length === 0 &&
      settingIds.length === 0

    if (onlyThisTime) {
      setOverride(isEmpty ? null : payload)
      onClose()
      return
    }

    try {
      await updateProject.mutateAsync({
        projectId: project.id,
        payload: { generation_settings: isEmpty ? null : payload },
      })
      clearOverride()
      onClose()
    } catch (caught) {
      setError(readableError(caught, '保存 AI 写作设置失败，请重试'))
    }
  }

  return (
    <div className="space-y-5">
      <section className="space-y-2">
        <div className="flex items-center gap-2">
          <Label>预设</Label>
          <span className="text-xs text-muted-foreground">可多选</span>
        </div>
        <div className="flex flex-wrap gap-2">
          {presetOptions.map((option) => (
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
        {presetOptions.length === 0 ? (
          <p className="text-xs text-muted-foreground">还没有可选预设。</p>
        ) : null}
      </section>

      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="generation-rules">规则（可选）</Label>
          <Textarea
            id="generation-rules"
            rows={3}
            placeholder="例：不解释主题；段落结尾不升华；对白允许打断。"
            value={rules}
            onChange={(event) => setRules(event.target.value)}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="generation-limits">边界（可选）</Label>
          <Textarea
            id="generation-limits"
            rows={3}
            placeholder="例：第一人称过去时；单章不超过 800 字；不新增主要人物。"
            value={limits}
            onChange={(event) => setLimits(event.target.value)}
          />
        </div>
      </div>

      <section className="space-y-2">
        <Label htmlFor="generation-reference-text">参考文字（可选）</Label>
        <Textarea
          id="generation-reference-text"
          rows={3}
          placeholder="贴一段想要的语感、场景或参考文字；不会改动原文。"
          value={referenceText}
          onChange={(event) => setReferenceText(event.target.value)}
        />
      </section>

      <div className="grid gap-4 md:grid-cols-2">
        <section className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <Label>参考故事节点（可选）</Label>
            {nodeIds.length > 0 ? <Badge variant="outline">{nodeIds.length} 个</Badge> : null}
          </div>
          <div className="max-h-36 space-y-1 overflow-y-auto rounded-md border p-2">
            {treeQuery.isPending ? (
              <p className="p-1 text-xs text-muted-foreground">加载节点中…</p>
            ) : nodes.length === 0 ? (
              <p className="p-1 text-xs text-muted-foreground">还没有节点。</p>
            ) : (
              nodes.map((node) => (
                <label
                  key={node.id}
                  className="flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 text-xs hover:bg-accent"
                >
                  <input
                    type="checkbox"
                    checked={nodeIds.includes(node.id)}
                    onChange={() => toggleNode(node.id)}
                  />
                  <span className="min-w-0 flex-1 truncate">{node.title}</span>
                  <span className="shrink-0 text-muted-foreground">
                    {NODE_STATUS_LABELS[node.status] ?? node.status}
                  </span>
                </label>
              ))
            )}
          </div>
          {nodeIds.length > 0 ? (
            <p className="text-xs text-muted-foreground">
              已选：{nodeIds.map((id) => nodeMap.get(id)?.title ?? id).join('、')}
            </p>
          ) : null}
        </section>

        <section className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <Label>参考设定卡（可选）</Label>
            {settingIds.length > 0 ? (
              <Badge variant="outline">{settingIds.length} 个</Badge>
            ) : null}
          </div>
          <div className="max-h-36 space-y-1 overflow-y-auto rounded-md border p-2">
            {settingsQuery.isPending ? (
              <p className="p-1 text-xs text-muted-foreground">加载设定卡中…</p>
            ) : settingItems.length === 0 ? (
              <p className="p-1 text-xs text-muted-foreground">还没有设定卡。</p>
            ) : (
              settingItems.map((item) => (
                <label
                  key={item.id}
                  className="flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 text-xs hover:bg-accent"
                >
                  <input
                    type="checkbox"
                    checked={settingIds.includes(item.id)}
                    onChange={() => toggleSetting(item.id)}
                  />
                  <span className="min-w-0 flex-1 truncate">{item.name}</span>
                  <span className="shrink-0 text-muted-foreground">
                    {SETTING_TYPE_LABELS[item.type] ?? item.type}
                  </span>
                </label>
              ))
            )}
          </div>
          {settingIds.length > 0 ? (
            <p className="text-xs text-muted-foreground">
              已选：{settingIds.map((id) => settingMap.get(id)?.name ?? id).join('、')}
            </p>
          ) : null}
        </section>
      </div>

      <div className="rounded-md border bg-muted/20 px-3 py-2">
        <label className="flex cursor-pointer items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={onlyThisTime}
            onChange={(event) => setOnlyThisTime(event.target.checked)}
          />
          仅本次使用（不写回项目）
        </label>
        <p className="mt-1 text-xs text-muted-foreground">
          {onlyThisTime
            ? '当前项目默认值不变；本次会话的生成都使用这份临时设置。'
            : '保存为项目默认值，下次打开项目仍生效。'}
        </p>
      </div>

      {error ? <p className="text-sm text-destructive">{error}</p> : null}

      <div className="flex flex-wrap items-center justify-end gap-2">
        {override ? (
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              clearOverride()
              onClose()
            }}
          >
            清除临时设置
          </Button>
        ) : null}
        <Button type="button" variant="outline" onClick={clearAll}>
          清空
        </Button>
        <Button type="button" variant="outline" onClick={onClose}>
          取消
        </Button>
        <Button
          type="button"
          disabled={updateProject.isPending}
          onClick={() => void handleApply()}
        >
          {updateProject.isPending ? (
            <Loader2 className="animate-spin" aria-hidden="true" />
          ) : (
            <Settings2 aria-hidden="true" />
          )}
          {onlyThisTime ? '应用临时设置' : '保存并应用'}
        </Button>
      </div>
    </div>
  )
}