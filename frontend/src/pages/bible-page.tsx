import { useEffect, useMemo, useState } from 'react'
import type { ChangeEvent } from 'react'
import {
  Layers,
  ListPlus,
  Loader2,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import { useParams } from 'react-router-dom'

import { ApiError } from '@/api/http'
import {
  useBulkCreateSettingItems,
  useCreateSettingItem,
  useDeleteSettingItem,
  useDeleteSettingReference,
  useGenerateSettingItem,
  useSettingCandidates,
  useSettingItems,
  useUpdateSettingItem,
  useUploadSettingReference,
} from '@/api/settings'
import type {
  ReferenceImage,
  SettingBulkItem,
  SettingCandidate,
  SettingItem,
} from '@/api/types'
import { withBase } from '@/lib/base-path'
import { ImportCandidatesDialog } from '@/components/settings/import-candidates-dialog'
import { OrphanAttachmentsDialog } from '@/components/settings/orphan-attachments-dialog'
import { HelpButton } from '@/components/help/help-button'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Callout, EmptyState } from '@/components/ui/callout'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PageHeader } from '@/components/ui/page-header'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

const TYPE_META = {
  character: { label: '人物', hint: '角色定位 / 外貌 / 服装 / 标志特征' },
  scene: { label: '场景', hint: '内外景 / 时间天气 / 布局 / 光线 / 色板' },
  prop: { label: '道具', hint: '用途 / 外观 / 出现镜头' },
} as const

type ItemType = keyof typeof TYPE_META

const EMPTY_ITEMS: SettingItem[] = []
const EMPTY_CANDIDATES: SettingCandidate[] = []

const TRAITS_PLACEHOLDER: Record<ItemType, string> = {
  character: '{\n  "age": "",\n  "gender": "",\n  "signature": ""\n}',
  scene:
    '{\n  "interior_exterior": "",\n  "time_weather": "",\n  "layout": "",\n  "key_props": "",\n  "lighting": "",\n  "palette": ""\n}',
  prop: '{\n  "purpose": "",\n  "shots": ""\n}',
}

interface Draft {
  name: string
  role: string
  description: string
  appearance: string
  outfit: string
  traitsText: string
  threeViewPrompt: string
  viewPromptsText: string
  tagsText: string
}

function toDraft(item: SettingItem): Draft {
  return {
    name: item.name,
    role: item.role ?? '',
    description: item.description ?? '',
    appearance: item.appearance ?? '',
    outfit: item.outfit ?? '',
    traitsText: item.traits ? JSON.stringify(item.traits, null, 2) : '',
    threeViewPrompt: item.three_view_prompt ?? '',
    viewPromptsText: item.view_prompts
      ? JSON.stringify(item.view_prompts, null, 2)
      : '',
    tagsText: item.tags.join('，'),
  }
}

function parseJsonObject(text: string, label: string): Record<string, unknown> | null {
  const trimmed = text.trim()
  if (!trimmed) return null
  const parsed: unknown = JSON.parse(trimmed)
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error(`${label}必须是 JSON 对象`)
  }
  return parsed as Record<string, unknown>
}

/** 视觉设定页：人物/场景/道具的视觉卡列表 + 编辑（设计说明 2.3）。
 *
 * 12.15：本页只管「长什么样」。人物是谁、经历过什么归故事事实（setup 页），
 * 此刻在哪/持有什么归叙事台账。三者分工在帮助文案里写清，避免同一信息两处维护。
 */
export function BiblePage() {
  const { projectId = '' } = useParams()
  const query = useSettingItems(projectId)
  const createItem = useCreateSettingItem(projectId)
  const updateItem = useUpdateSettingItem(projectId)
  const deleteItem = useDeleteSettingItem(projectId)
  const deleteReference = useDeleteSettingReference(projectId)
  const generateItem = useGenerateSettingItem(projectId)
  const uploadReference = useUploadSettingReference(projectId)
  const bulkCreate = useBulkCreateSettingItems(projectId)

  const items = query.data?.items ?? EMPTY_ITEMS
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const activeId = selectedId ?? items[0]?.id ?? null
  const selected = items.find((item) => item.id === activeId) ?? items[0] ?? null
  const [draft, setDraft] = useState<Draft | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [createOpen, setCreateOpen] = useState(false)
  const [createType, setCreateType] = useState<ItemType>('character')
  const [createName, setCreateName] = useState('')
  const [importOpen, setImportOpen] = useState(false)
  const [cleanupOpen, setCleanupOpen] = useState(false)
  // 只在打开对话框时请求：候选是台账的投影，页面上没有常驻的必要。
  const candidatesQuery = useSettingCandidates(projectId, importOpen)

  useEffect(() => {
    if (selected) {
      setDraft(toDraft(selected))
    }
  }, [selected])

  const grouped = useMemo(
    () => ({
      character: items.filter((item) => item.type === 'character'),
      scene: items.filter((item) => item.type === 'scene'),
      prop: items.filter((item) => item.type === 'prop'),
    }),
    [items],
  )

  function updateDraft<K extends keyof Draft>(key: K, value: Draft[K]) {
    setDraft((current) => (current ? { ...current, [key]: value } : current))
  }

  async function handleBulkCreate(payload: SettingBulkItem[]) {
    setError(null)
    setMessage(null)
    try {
      const result = await bulkCreate.mutateAsync(payload)
      const skipped = result.skipped.length
      setMessage(
        `已建 ${result.created.length} 张卡${skipped > 0 ? `，跳过 ${skipped} 张（已存在）` : ''}`,
      )
      setImportOpen(false)
    } catch (caught) {
      // 失败时保持对话框打开、保留勾选；单事务已回滚，不会有残留。
      throw caught instanceof Error ? caught : new Error('批量建卡失败')
    }
  }

  async function handleCreate() {
    setError(null)
    setMessage(null)
    try {
      const item = await createItem.mutateAsync({
        type: createType,
        name: createName.trim(),
      })
      setSelectedId(item.id)
      setCreateOpen(false)
      setCreateName('')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '新增设定卡失败')
    }
  }

  async function handleSave() {
    if (!selected || !draft) return
    setError(null)
    setMessage(null)
    try {
      const traits = parseJsonObject(draft.traitsText, '特征')
      const viewPrompts = parseJsonObject(draft.viewPromptsText, '视角提示词')
      const tags = draft.tagsText
        .split(/[，,]/)
        .map((tag) => tag.trim())
        .filter(Boolean)
      const item = await updateItem.mutateAsync({
        itemId: selected.id,
        payload: {
          name: draft.name.trim(),
          role: draft.role.trim() || null,
          description: draft.description.trim() || null,
          appearance: draft.appearance.trim() || null,
          outfit: draft.outfit.trim() || null,
          traits,
          three_view_prompt: draft.threeViewPrompt.trim() || null,
          view_prompts: viewPrompts,
          tags,
        },
      })
      setDraft(toDraft(item))
      setMessage('已保存')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '保存失败')
    }
  }

  async function handleGenerate() {
    if (!selected) return
    setError(null)
    setMessage(null)
    try {
      const result = await generateItem.mutateAsync({ itemId: selected.id })
      setDraft(toDraft(result.item))
      setMessage(
        `AI 已生成（${result.meta.model}，${result.meta.completion_tokens ?? 0} tokens）`,
      )
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '生成失败')
    }
  }

  async function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (!selected || !file) return
    setError(null)
    setMessage(null)
    try {
      const item = await uploadReference.mutateAsync({
        itemId: selected.id,
        file,
      })
      setDraft(toDraft(item))
      setMessage('参考图已上传')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '上传失败')
    } finally {
      event.target.value = ''
    }
  }

  async function handleDeleteReference(image: ReferenceImage) {
    if (!selected) return
    const filename = image.path.split('/').pop() ?? ''
    if (!filename) return
    if (!window.confirm(`删除参考图「${image.name}」？该操作不能撤销。`)) return
    setError(null)
    setMessage(null)
    try {
      const result = await deleteReference.mutateAsync({
        itemId: selected.id,
        filename,
      })
      setDraft(toDraft(result.item))
      setMessage(
        result.unbound_shots.length > 0
          ? `参考图已删除，已解除 ${result.unbound_shots.length} 个镜头的绑定`
          : '参考图已删除',
      )
    } catch (caught) {
      // 被镜头引用：分镜贴图顺序是交付内容，要连绑定一起解除必须让人点头。
      if (caught instanceof ApiError && caught.code === 'REFERENCE_IN_USE') {
        const shots = Array.isArray(caught.details.shots)
          ? caught.details.shots
          : []
        const confirmed = window.confirm(
          `这张图被 ${shots.length} 个镜头引用。继续删除会同时解除这些绑定。`,
        )
        if (!confirmed) return
        try {
          const result = await deleteReference.mutateAsync({
            itemId: selected.id,
            filename,
            force: true,
          })
          setDraft(toDraft(result.item))
          setMessage(
            `参考图已删除，已解除 ${result.unbound_shots.length} 个镜头的绑定`,
          )
        } catch (retry) {
          setError(retry instanceof Error ? retry.message : '删除失败')
        }
        return
      }
      setError(caught instanceof Error ? caught.message : '删除失败')
    }
  }

  async function handleDelete() {
    if (!selected) return
    if (!window.confirm(`删除「${selected.name}」？该操作不能撤销。`)) return
    setError(null)
    try {
      await deleteItem.mutateAsync(selected.id)
      setSelectedId(null)
      setDraft(null)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '删除失败')
    }
  }

  const openCreate = (type: ItemType) => {
    setCreateType(type)
    setCreateName('')
    setCreateOpen(true)
  }

  if (query.isPending) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="size-4 animate-spin" />
        正在加载设定集…
      </div>
    )
  }

  if (query.isError) {
    return (
      <div className="flex min-h-48 flex-col items-center justify-center gap-3 rounded-xl border bg-card text-sm">
        <p className="text-muted-foreground">设定集加载失败</p>
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          <RefreshCw aria-hidden="true" />
          重试
        </Button>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="视觉设定"
        meta={<Badge variant="secondary">共 {items.length} 张</Badge>}
        actions={
          <>
            <Button size="sm" variant="outline" onClick={() => openCreate('character')}>
              <Plus aria-hidden="true" />
              人物
            </Button>
            <Button size="sm" variant="outline" onClick={() => openCreate('scene')}>
              <Plus aria-hidden="true" />
              场景
            </Button>
            <Button size="sm" variant="outline" onClick={() => openCreate('prop')}>
              <Plus aria-hidden="true" />
              道具
            </Button>
            <Button size="sm" variant="outline" onClick={() => setImportOpen(true)}>
              <ListPlus aria-hidden="true" />
              从台账导入
            </Button>
            <Button size="sm" variant="outline" onClick={() => setCleanupOpen(true)}>
              <Trash2 aria-hidden="true" />
              清理孤儿附件
            </Button>
          </>
        }
      />

      {error ? <Callout tone="danger">{error}</Callout> : null}
      {message ? <Callout>{message}</Callout> : null}

      {items.length === 0 ? (
        <EmptyState
          icon={Layers}
          title="还没有视觉设定"
          description="先建一个人物或场景。"
        >
          <Button size="sm" onClick={() => openCreate('character')}>
            <Plus aria-hidden="true" />
            新建人物
          </Button>
        </EmptyState>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
          <Card className="h-fit">
            <CardHeader>
              <CardTitle className="text-base">设定卡列表</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {(Object.keys(TYPE_META) as ItemType[]).map((type) =>
                grouped[type].length > 0 ? (
                  <div key={type} className="space-y-2">
                    <p className="text-xs font-medium text-muted-foreground">
                      {TYPE_META[type].label}
                    </p>
                    {grouped[type].map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => setSelectedId(item.id)}
                        className={cn(
                          'w-full rounded-md border px-3 py-2 text-left transition-colors',
                          selected?.id === item.id
                            ? 'border-primary bg-accent'
                            : 'hover:bg-accent',
                        )}
                      >
                        <span className="flex items-center justify-between gap-2">
                          <span className="truncate text-sm font-medium">{item.name}</span>
                          <Badge variant="outline">{TYPE_META[item.type].label}</Badge>
                        </span>
                        <span className="mt-1 block truncate text-xs text-muted-foreground">
                          {item.role || item.description || '暂无描述'}
                        </span>
                      </button>
                    ))}
                  </div>
                ) : null,
              )}
            </CardContent>
          </Card>

          {selected && draft ? (
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <CardTitle className="flex items-center gap-2 text-base">
                      {selected.name}
                      <Badge variant="outline">{TYPE_META[selected.type].label}</Badge>
                    </CardTitle>
                                      </div>
                  <div className="flex gap-2">
                    <div className="flex items-center gap-1">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={generateItem.isPending}
                        onClick={() => void handleGenerate()}
                      >
                        {generateItem.isPending ? (
                          <Loader2 className="animate-spin" aria-hidden="true" />
                        ) : (
                          <Sparkles aria-hidden="true" />
                        )}
                        {generateItem.isPending ? '生成中…' : 'AI 生成设定'}
                      </Button>
                      <HelpButton
                        section="bible"
                        block="ai-generate"
                        label="AI 生成设定"
                      />
                    </div>
                    <Button
                      type="button"
                      size="sm"
                      disabled={updateItem.isPending}
                      onClick={() => void handleSave()}
                    >
                      {updateItem.isPending ? (
                        <Loader2 className="animate-spin" aria-hidden="true" />
                      ) : null}
                      保存修改
                    </Button>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid gap-4 md:grid-cols-2">
                  <div className="space-y-2">
                    <Label htmlFor="setting-name">名称</Label>
                    <Input
                      id="setting-name"
                      value={draft.name}
                      onChange={(event) => updateDraft('name', event.target.value)}
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="setting-role">定位 / 用途</Label>
                    <Input
                      id="setting-role"
                      value={draft.role}
                      onChange={(event) => updateDraft('role', event.target.value)}
                    />
                  </div>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="setting-description">描述</Label>
                  <Textarea
                    id="setting-description"
                    rows={3}
                    value={draft.description}
                    onChange={(event) =>
                      updateDraft('description', event.target.value)
                    }
                  />
                </div>

                <div className="grid gap-4 md:grid-cols-2">
                  <div className="space-y-2">
                    <Label htmlFor="setting-appearance">外貌 / 外观</Label>
                    <Textarea
                      id="setting-appearance"
                      rows={3}
                      value={draft.appearance}
                      onChange={(event) =>
                        updateDraft('appearance', event.target.value)
                      }
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="setting-outfit">服装</Label>
                    <Textarea
                      id="setting-outfit"
                      rows={3}
                      value={draft.outfit}
                      onChange={(event) => updateDraft('outfit', event.target.value)}
                    />
                  </div>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="setting-traits">特征（JSON 对象）</Label>
                  <Textarea
                    id="setting-traits"
                    rows={5}
                    placeholder={TRAITS_PLACEHOLDER[selected.type]}
                    value={draft.traitsText}
                    onChange={(event) => updateDraft('traitsText', event.target.value)}
                  />
                </div>

                <div className="space-y-2">
                  <Label htmlFor="setting-three-view">
                    三视图 / 多视角提示词
                  </Label>
                  <Textarea
                    id="setting-three-view"
                    rows={4}
                    value={draft.threeViewPrompt}
                    onChange={(event) =>
                      updateDraft('threeViewPrompt', event.target.value)
                    }
                  />
                </div>

                <div className="space-y-2">
                  <Label htmlFor="setting-views">各视角提示词（JSON 对象）</Label>
                  <Textarea
                    id="setting-views"
                    rows={4}
                    value={draft.viewPromptsText}
                    onChange={(event) =>
                      updateDraft('viewPromptsText', event.target.value)
                    }
                  />
                </div>

                <div className="space-y-2">
                  <Label htmlFor="setting-tags">一致性标签（逗号分隔）</Label>
                  <Input
                    id="setting-tags"
                    value={draft.tagsText}
                    onChange={(event) => updateDraft('tagsText', event.target.value)}
                  />
                </div>

                <div className="space-y-2">
                  <Label>参考图</Label>
                  <div className="flex flex-wrap items-center gap-3">
                    {selected.reference_images.map((image) => (
                      <div key={image.path} className="relative">
                        <img
                          src={withBase(image.path)}
                          alt={image.name}
                          className="size-20 rounded-md border object-cover"
                        />
                        <button
                          type="button"
                          aria-label={`删除参考图 ${image.name}`}
                          disabled={deleteReference.isPending}
                          onClick={() => void handleDeleteReference(image)}
                          className="absolute -top-1.5 -right-1.5 rounded-full border bg-background p-1 text-muted-foreground shadow-sm transition-colors hover:text-destructive disabled:opacity-50"
                        >
                          <X className="size-3" aria-hidden="true" />
                        </button>
                      </div>
                    ))}
                    <label className="flex cursor-pointer items-center gap-1 rounded-md border border-dashed px-3 py-2 text-xs text-muted-foreground hover:bg-accent">
                      {uploadReference.isPending ? (
                        <Loader2 className="size-3 animate-spin" aria-hidden="true" />
                      ) : (
                        <Upload className="size-3" aria-hidden="true" />
                      )}
                      上传参考图
                      <input
                        type="file"
                        accept="image/jpeg,image/png,image/webp"
                        className="sr-only"
                        disabled={uploadReference.isPending}
                        onChange={(event) => void handleUpload(event)}
                      />
                    </label>
                  </div>
                </div>

                <div className="flex justify-end border-t pt-3">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="text-destructive"
                    disabled={deleteItem.isPending}
                    onClick={() => void handleDelete()}
                  >
                    <Trash2 aria-hidden="true" />
                    删除设定卡
                  </Button>
                </div>
              </CardContent>
            </Card>
          ) : null}
        </div>
      )}

      <ImportCandidatesDialog
        open={importOpen}
        onOpenChange={setImportOpen}
        candidates={candidatesQuery.data?.items ?? EMPTY_CANDIDATES}
        isPending={candidatesQuery.isPending}
        isError={candidatesQuery.isError}
        onRetry={() => void candidatesQuery.refetch()}
        onSubmit={handleBulkCreate}
        submitting={bulkCreate.isPending}
      />

      <OrphanAttachmentsDialog
        open={cleanupOpen}
        onOpenChange={setCleanupOpen}
        projectId={projectId}
      />

      <Dialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        title="新增设定卡"
        description="先填名称，其余可以稍后再补。"
      >
        <div className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="new-setting-type">类型</Label>
            <select
              id="new-setting-type"
              className="h-9 w-full rounded-md border bg-transparent px-3 text-sm"
              value={createType}
              onChange={(event) => setCreateType(event.target.value as ItemType)}
            >
              {(Object.keys(TYPE_META) as ItemType[]).map((type) => (
                <option key={type} value={type}>
                  {TYPE_META[type].label}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-2">
            <Label htmlFor="new-setting-name">名称</Label>
            <Input
              id="new-setting-name"
              value={createName}
              onChange={(event) => setCreateName(event.target.value)}
              placeholder="例如：林默 / 旧书店 / 铜铃"
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button
              type="button"
              disabled={createItem.isPending || !createName.trim()}
              onClick={() => void handleCreate()}
            >
              {createItem.isPending ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : null}
              创建
            </Button>
          </div>
        </div>
      </Dialog>
    </div>
  )
}