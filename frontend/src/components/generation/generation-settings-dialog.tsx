import { useState } from 'react'
import { Loader2, Settings2, X } from 'lucide-react'

import { usePreviewGenerationSettings } from '@/api/generation'
import { useProject, useUpdateProject } from '@/api/projects'
import { useSettingItems } from '@/api/settings'
import { useStoryTree } from '@/api/tree'
import type { GenerationSettings, Project } from '@/api/types'
import { ConstraintChips } from '@/components/generation/constraint-chips'
import { ReferencePicker } from '@/components/generation/reference-picker'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { useGenerationSettingsActions } from '@/lib/generation-settings'

interface GenerationSettingsDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  projectId: string
}

function constraintText(settings: GenerationSettings | null | undefined): string {
  if (!settings) {
    return ''
  }
  const raw = settings.constraints
    ? settings.constraints
    : [settings.rules, settings.limits].filter(Boolean).join('\n')
  return raw
    .split(/[\n；;]+/)
    .map((line) => line.trim())
    .filter(Boolean)
    .join('\n')
}

/** 顶部「AI 写作设置」：项目默认 / 仅本次；只写内容边界与参考。 */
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
      title="AI 写作设置"
      description="只写内容边界；文风在「文风合同」里设置。"
      className="max-w-2xl"
    >
      {open ? (
        projectQuery.isPending ? (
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
        )
      ) : null}
    </Dialog>
  )
}

function SelectedChip({
  label,
  onRemove,
}: {
  label: string
  onRemove: () => void
}) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border bg-muted px-2 py-0.5 text-xs">
      <span className="max-w-48 truncate">{label}</span>
      <button
        type="button"
        className="rounded-full p-0.5 text-muted-foreground hover:text-foreground"
        onClick={onRemove}
        aria-label={`移除 ${label}`}
      >
        <X className="size-3" aria-hidden="true" />
      </button>
    </span>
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
  const previewSettings = usePreviewGenerationSettings()
  const { override, setOverride, clearOverride } = useGenerationSettingsActions()
  const initial: GenerationSettings =
    override ??
    project.generation_settings ?? { granularity: 'scene' }

  const [constraints, setConstraints] = useState(constraintText(initial))
  const [granularity, setGranularity] = useState<
    NonNullable<GenerationSettings['granularity']>
  >(initial.granularity ?? 'scene')
  const [referenceText, setReferenceText] = useState(initial.reference_text ?? '')
  const [nodeIds, setNodeIds] = useState<string[]>(initial.reference_node_ids ?? [])
  const [settingIds, setSettingIds] = useState<string[]>(
    initial.reference_setting_ids ?? [],
  )
  const [onlyThisTime, setOnlyThisTime] = useState(Boolean(override))
  const [referenceOpen, setReferenceOpen] = useState(
    Boolean(initial.reference_text),
  )
  const [pickerOpen, setPickerOpen] = useState(false)
  const [preview, setPreview] = useState<{ block: string } | null>(null)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const nodes = treeQuery.data?.nodes ?? []
  const settingItems = settingsQuery.data?.items ?? []
  const nodeMap = new Map(nodes.map((node) => [node.id, node]))
  const settingMap = new Map(settingItems.map((item) => [item.id, item]))
  const constraintCount = constraints
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean).length

  function buildPayload(): GenerationSettings {
    return {
      // 预设已合并到文风卡；这里保持空，避免同一风格在两处重复加权。
      presets: [],
      constraints: constraints.trim() || null,
      rules: null,
      limits: null,
      reference_text: referenceText.trim() || null,
      reference_node_ids: nodeIds,
      reference_setting_ids: settingIds,
      granularity,
    }
  }

  function clearAll() {
    if (
      (constraints.trim() ||
        referenceText.trim() ||
        nodeIds.length ||
        settingIds.length) &&
      !window.confirm('清空全部内容边界与参考？此操作只改当前表单。')
    ) {
      return
    }
    setConstraints('')
    setReferenceText('')
    setNodeIds([])
    setSettingIds([])
    setPreview(null)
    setError(null)
  }

  async function handlePreview() {
    setPreviewError(null)
    try {
      const result = await previewSettings.mutateAsync({
        projectId: project.id,
        settings: buildPayload(),
      })
      setPreview({ block: result.block })
    } catch (caught) {
      setPreviewError(readableError(caught, '预览失败，请稍后重试'))
    }
  }

  async function handleApply() {
    setError(null)
    const payload = buildPayload()
    const isEmpty =
      !payload.constraints &&
      !payload.reference_text &&
      payload.reference_node_ids.length === 0 &&
      payload.reference_setting_ids.length === 0 &&
      payload.granularity === 'scene'

    if (onlyThisTime) {
      // 空设置也要显式覆盖项目默认，不能回落到旧规则。
      setOverride(payload)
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
      {override ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-muted/30 px-3 py-2 text-xs">
          <span>正在使用临时设置，刷新后失效。</span>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={() => {
              clearOverride()
              onClose()
            }}
          >
            清除临时设置
          </Button>
        </div>
      ) : null}

      <section className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant={!onlyThisTime ? 'default' : 'outline'}
            aria-pressed={!onlyThisTime}
            onClick={() => setOnlyThisTime(false)}
          >
            项目默认
          </Button>
          <Button
            type="button"
            size="sm"
            variant={onlyThisTime ? 'default' : 'outline'}
            aria-pressed={onlyThisTime}
            onClick={() => setOnlyThisTime(true)}
          >
            仅本次
          </Button>
          <p className="text-xs text-muted-foreground">
            {onlyThisTime
              ? '不改项目默认；刷新后恢复。'
              : '保存后，本项目所有生成都会遵守。'}
          </p>
        </div>
      </section>

      <section className="space-y-2 border-t pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Label>叙述粒度</Label>
          <div className="flex flex-wrap gap-2">
            {(
              [
                {
                  value: 'summary',
                  label: '概述式',
                  hint: '2–5 句短稿',
                },
                {
                  value: 'scene',
                  label: '场景式',
                  hint: '约 1000–1800 字',
                },
                {
                  value: 'mixed',
                  label: '混合',
                  hint: '800–1400 字',
                },
              ] as const
            ).map((item) => (
              <Button
                key={item.value}
                type="button"
                size="sm"
                variant={granularity === item.value ? 'default' : 'outline'}
                aria-pressed={granularity === item.value}
                onClick={() => setGranularity(item.value)}
              >
                {item.label}
              </Button>
            ))}
          </div>
        </div>
        <p className="text-xs text-muted-foreground">
          {granularity === 'scene'
            ? '场景式：一个完整场景，约 1000–1800 字，按 2–4 个节拍展开。'
            : granularity === 'mixed'
              ? '混合：按节点需要混合概述与场景，约 800–1400 字。'
              : '概述式：2–5 句短稿，约 400–700 字，只推进事件。'}
        </p>
      </section>

      <section className="border-t pt-4">
        <ConstraintChips value={constraints} onChange={setConstraints} />
      </section>

      <section className="space-y-2 border-t pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Label>参考文字</Label>
          <div className="flex items-center gap-2">
            {referenceText ? (
              <Badge variant="secondary">{referenceText.length} 字</Badge>
            ) : (
              <span className="text-xs text-muted-foreground">未添加</span>
            )}
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setReferenceOpen((current) => !current)}
            >
              {referenceOpen ? '收起' : referenceText ? '编辑' : '添加'}
            </Button>
          </div>
        </div>
        {referenceOpen ? (
          <Textarea
            aria-label="参考文字"
            rows={3}
            placeholder="贴一段想要的语感、场景或参考文字；不会改动原文。"
            value={referenceText}
            onChange={(event) => setReferenceText(event.target.value)}
          />
        ) : null}
      </section>

      <section className="space-y-2 border-t pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Label>参考节点与设定卡</Label>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => setPickerOpen(true)}
          >
            选择
          </Button>
        </div>
        {nodeIds.length > 0 || settingIds.length > 0 ? (
          <div className="flex flex-wrap gap-2">
            {nodeIds.map((id) => (
              <SelectedChip
                key={`node-${id}`}
                label={nodeMap.get(id)?.title ?? id}
                onRemove={() => setNodeIds(nodeIds.filter((item) => item !== id))}
              />
            ))}
            {settingIds.map((id) => (
              <SelectedChip
                key={`setting-${id}`}
                label={settingMap.get(id)?.name ?? id}
                onRemove={() =>
                  setSettingIds(settingIds.filter((item) => item !== id))
                }
              />
            ))}
          </div>
        ) : (
          <p className="text-xs text-muted-foreground">
            未选择；生成时只使用故事事实与当前路径。
          </p>
        )}
      </section>

      <section className="space-y-2 border-t pt-4">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium">本次将注入</span>
          <Badge variant="secondary">
            {granularity === 'scene'
              ? '场景式'
              : granularity === 'mixed'
                ? '混合'
                : '概述式'}
          </Badge>
          <Badge variant="secondary">{constraintCount} 条约束</Badge>
          {referenceText.trim() ? <Badge variant="secondary">1 段参考</Badge> : null}
          {nodeIds.length > 0 ? (
            <Badge variant="secondary">{nodeIds.length} 个节点</Badge>
          ) : null}
          {settingIds.length > 0 ? (
            <Badge variant="secondary">{settingIds.length} 张设定卡</Badge>
          ) : null}
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="ml-auto"
            disabled={previewSettings.isPending}
            onClick={() => void handlePreview()}
          >
            {previewSettings.isPending ? '生成中…' : '预览提示词片段'}
          </Button>
        </div>
        {previewError ? (
          <p className="text-xs text-destructive">{previewError}</p>
        ) : null}
        {preview ? (
          <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-md bg-muted p-3 text-xs">
            {preview.block || '（没有可注入的设置）'}
          </pre>
        ) : null}
      </section>

      {error ? <p className="text-sm text-destructive">{error}</p> : null}

      <div className="flex flex-wrap items-center justify-end gap-2">
        <Button
          type="button"
          variant="ghost"
          className="mr-auto"
          onClick={clearAll}
        >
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
          {onlyThisTime ? '应用本次' : '保存为项目默认'}
        </Button>
      </div>

      <ReferencePicker
        open={pickerOpen}
        onOpenChange={setPickerOpen}
        nodes={nodes}
        settings={settingItems}
        nodeIds={nodeIds}
        settingIds={settingIds}
        onNodeIdsChange={setNodeIds}
        onSettingIdsChange={setSettingIds}
      />
    </div>
  )
}