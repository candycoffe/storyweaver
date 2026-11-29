import { useEffect, useMemo, useState } from 'react'
import {
  GripVertical,
  Loader2,
  Merge,
  Plus,
  RefreshCw,
  Scissors,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { useParams } from 'react-router-dom'

import { useProject } from '@/api/projects'
import { useSettingItems } from '@/api/settings'
import {
  useCreateShot,
  useDeleteShot,
  useGenerateShotPrompt,
  useGenerateShots,
  useMergeShots,
  useReorderShots,
  useRewriteNarration,
  useShots,
  useSplitShot,
  useUpdateShot,
} from '@/api/shots'
import type { Shot } from '@/api/types'
import { HelpButton } from '@/components/help/help-button'
import {
  VisualStyleDialog,
  hasVisualStyle,
} from '@/components/shots/visual-style-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'

const SHOT_MODES = [
  { value: 'prompt', label: '模式 2 · 提示词' },
  { value: 'handoff', label: '模式 3 · 交接文档' },
  { value: 'api', label: '模式 1 · API（V1 占位）' },
] as const

interface ShotDraft {
  narration: string
  visualDescription: string
  shotType: string
  angle: string
  composition: string
  lighting: string
  mood: string
  characterIds: string[]
  sceneId: string
  positivePrompt: string
  negativePrompt: string
  mode: 'prompt' | 'handoff' | 'api'
  continuityNote: string
}

function toDraft(shot: Shot): ShotDraft {
  return {
    narration: shot.narration ?? '',
    visualDescription: shot.visual_description ?? '',
    shotType: shot.shot_type ?? '',
    angle: shot.angle ?? '',
    composition: shot.composition ?? '',
    lighting: shot.lighting ?? '',
    mood: shot.mood ?? '',
    characterIds: [...shot.character_ids],
    sceneId: shot.scene_id ?? '',
    positivePrompt: shot.positive_prompt ?? '',
    negativePrompt: shot.negative_prompt ?? '',
    mode: shot.mode,
    continuityNote: shot.continuity_note ?? '',
  }
}

/** 分镜页：镜头表 + 排序 + 详情（设计说明 2.4）。 */
export function ShotsPage() {
  const { projectId = '' } = useParams()
  const projectQuery = useProject(projectId)
  const project = projectQuery.data
  const shotsQuery = useShots(projectId)
  const settingsQuery = useSettingItems(projectId)
  const createShot = useCreateShot(projectId)
  const updateShot = useUpdateShot(projectId)
  const deleteShot = useDeleteShot(projectId)
  const generateShots = useGenerateShots(projectId)
  const reorderShots = useReorderShots(projectId)
  const rewriteNarration = useRewriteNarration(projectId)
  const generatePrompt = useGenerateShotPrompt(projectId)
  const splitShot = useSplitShot(projectId)
  const mergeShots = useMergeShots(projectId)

  const shots = shotsQuery.data?.items ?? []
  const settings = settingsQuery.data?.items ?? []
  const characters = settings.filter((item) => item.type === 'character')
  const scenes = settings.filter((item) => item.type === 'scene')
  const characterName = useMemo(
    () => new Map(characters.map((item) => [item.id, item.name])),
    [characters],
  )
  const sceneName = useMemo(
    () => new Map(scenes.map((item) => [item.id, item.name])),
    [scenes],
  )

  const [selectedId, setSelectedId] = useState<string | null>(null)
  const selected = shots.find((shot) => shot.id === selectedId) ?? shots[0] ?? null
  const [draft, setDraft] = useState<ShotDraft | null>(null)
  const [mergeSelection, setMergeSelection] = useState<string[]>([])
  const [draggingId, setDraggingId] = useState<string | null>(null)
  const [generateMode, setGenerateMode] = useState<'prompt' | 'handoff'>('handoff')
  const [generateChoiceOpen, setGenerateChoiceOpen] = useState(false)
  const [visualOpen, setVisualOpen] = useState(false)
  const hasVisual = hasVisualStyle(project)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)

  useEffect(() => {
    if (selected) {
      setDraft(toDraft(selected))
    }
  }, [selected])

  function updateDraft<K extends keyof ShotDraft>(key: K, value: ShotDraft[K]) {
    setDraft((current) => (current ? { ...current, [key]: value } : current))
  }

  async function handleCreate() {
    setError(null)
    try {
      const shot = await createShot.mutateAsync({ narration: '新镜头', mode: 'prompt' })
      setSelectedId(shot.id)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '新增镜头失败')
    }
  }

  async function runGenerate(replaceExisting: boolean) {
    setGenerateChoiceOpen(false)
    setError(null)
    setMessage(null)
    try {
      const result = await generateShots.mutateAsync({
        mode: generateMode,
        replaceExisting,
      })
      setSelectedId(result.shots[0]?.id ?? null)
      setMessage(
        replaceExisting
          ? `已替换为 ${result.shots.length} 个镜头`
          : `已追加 ${result.shots.length} 个镜头`,
      )
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '生成分镜失败')
    }
  }

  function handleGenerate() {
    if (shots.length === 0) {
      void runGenerate(true)
      return
    }
    setGenerateChoiceOpen(true)
  }

  async function handleSave() {
    if (!selected || !draft) return
    setError(null)
    setMessage(null)
    try {
      const shot = await updateShot.mutateAsync({
        shotId: selected.id,
        payload: {
          narration: draft.narration.trim() || null,
          visual_description: draft.visualDescription.trim() || null,
          shot_type: draft.shotType.trim() || null,
          angle: draft.angle.trim() || null,
          composition: draft.composition.trim() || null,
          lighting: draft.lighting.trim() || null,
          mood: draft.mood.trim() || null,
          character_ids: draft.characterIds,
          scene_id: draft.sceneId || null,
          positive_prompt: draft.positivePrompt.trim() || null,
          negative_prompt: draft.negativePrompt.trim() || null,
          mode: draft.mode,
          continuity_note: draft.continuityNote.trim() || null,
        },
      })
      setDraft(toDraft(shot))
      setMessage('已保存')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '保存镜头失败')
    }
  }

  async function handleRewriteNarration() {
    if (!selected) return
    setError(null)
    try {
      const shot = await rewriteNarration.mutateAsync({ shotId: selected.id })
      setDraft(toDraft(shot))
      setMessage('旁白已改写')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '旁白改写失败')
    }
  }

  async function handleGeneratePrompt() {
    if (!selected) return
    setError(null)
    try {
      const shot = await generatePrompt.mutateAsync({ shotId: selected.id })
      setDraft(toDraft(shot))
      setMessage('提示词已生成')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '提示词生成失败')
    }
  }

  async function handleSplit() {
    if (!selected) return
    setError(null)
    try {
      const result = await splitShot.mutateAsync({ shotId: selected.id })
      setSelectedId(result.shots[1]?.id ?? selected.id)
      setMessage('已拆分为两个镜头')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '拆分失败')
    }
  }

  async function handleMerge() {
    if (mergeSelection.length !== 2) return
    setError(null)
    try {
      const shot = await mergeShots.mutateAsync(mergeSelection)
      setSelectedId(shot.id)
      setMergeSelection([])
      setMessage('已合并两个镜头')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '合并失败')
    }
  }

  async function handleDelete() {
    if (!selected) return
    if (!window.confirm(`删除镜头 ${selected.order_index}？`)) return
    setError(null)
    try {
      await deleteShot.mutateAsync(selected.id)
      setSelectedId(null)
      setDraft(null)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '删除失败')
    }
  }

  function handleDrop(targetId: string) {
    if (!draggingId || draggingId === targetId) return
    const ids = shots.map((shot) => shot.id)
    const from = ids.indexOf(draggingId)
    const to = ids.indexOf(targetId)
    if (from < 0 || to < 0) return
    ids.splice(to, 0, ids.splice(from, 1)[0])
    setDraggingId(null)
    reorderShots.mutate(ids, {
      onError: (caught) =>
        setError(caught instanceof Error ? caught.message : '排序失败'),
    })
  }

  function toggleMergeSelection(shotId: string) {
    setMergeSelection((current) =>
      current.includes(shotId)
        ? current.filter((id) => id !== shotId)
        : [...current, shotId].slice(-2),
    )
  }

  if (shotsQuery.isPending) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="size-4 animate-spin" />
        正在加载分镜…
      </div>
    )
  }

  if (shotsQuery.isError) {
    return (
      <div className="flex min-h-48 flex-col items-center justify-center gap-3 rounded-xl border bg-card text-sm">
        <p className="text-muted-foreground">分镜加载失败</p>
        <Button variant="outline" size="sm" onClick={() => void shotsQuery.refetch()}>
          <RefreshCw aria-hidden="true" />
          重试
        </Button>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start gap-3">
        <div className="mr-auto">
          <h2 className="text-xl font-semibold">分镜</h2>
        </div>
        <Button
          size="sm"
          variant="outline"
          onClick={() => setVisualOpen(true)}
        >
          画风
          <Badge variant={hasVisual ? 'secondary' : 'outline'}>
            {hasVisual ? '已设置' : '未设置'}
          </Badge>
        </Button>
        <HelpButton section="shots" block="visual-style" label="画风" />
        <select
          className="h-9 rounded-md border bg-transparent px-3 text-sm"
          value={generateMode}
          onChange={(event) =>
            setGenerateMode(event.target.value as 'prompt' | 'handoff')
          }
        >
          <option value="handoff">模式 3 · 交接文档</option>
          <option value="prompt">模式 2 · 提示词</option>
        </select>
        <div className="flex items-center gap-1">
          <Button
            size="sm"
            disabled={generateShots.isPending}
            onClick={() => void handleGenerate()}
          >
            {generateShots.isPending ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <Sparkles aria-hidden="true" />
            )}
            {generateShots.isPending ? '生成中…' : '从当前路径生成分镜'}
          </Button>
          <HelpButton
            section="shots"
            block="generate"
            label="从当前路径生成分镜"
          />
        </div>
        <Button size="sm" variant="outline" onClick={() => void handleCreate()}>
          <Plus aria-hidden="true" />
          新增镜头
        </Button>
      </div>

      {!hasVisual ? (
        <div className="flex flex-wrap items-center gap-2 rounded-md border bg-muted/30 px-3 py-2 text-sm text-muted-foreground">
          <span>还没设置画风，分镜提示词会缺少统一视觉语言。</span>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setVisualOpen(true)}
          >
            去设置画风
          </Button>
        </div>
      ) : null}

      {error ? (
        <p className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {error}
        </p>
      ) : null}
      {message ? (
        <p className="rounded-md border bg-muted px-3 py-2 text-sm text-muted-foreground">
          {message}
        </p>
      ) : null}

      {shots.length === 0 ? (
        <div className="flex min-h-48 flex-col items-center justify-center gap-3 rounded-xl border border-dashed bg-card px-6 py-12 text-center">
          <h3 className="text-base font-semibold">还没有镜头</h3>
          <p className="max-w-md text-sm text-muted-foreground">
            点「从当前路径生成分镜」让 AI 拆分镜头，或先手动新增一个。
          </p>
          <Button size="sm" onClick={() => void handleGenerate()}>
            <Sparkles aria-hidden="true" />
            从当前路径生成分镜
          </Button>
        </div>
      ) : (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_420px]">
          <Card className="min-w-0">
            <CardHeader>
              <div className="flex flex-wrap items-center gap-2">
                <CardTitle className="text-base">镜头表</CardTitle>
                <Badge variant="secondary">{shots.length} 镜</Badge>
                <div className="ml-auto flex gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={mergeSelection.length !== 2 || mergeShots.isPending}
                    onClick={() => void handleMerge()}
                  >
                    <Merge aria-hidden="true" />
                    合并选中
                  </Button>
                </div>
              </div>
            </CardHeader>
            <CardContent className="p-0">
              <table className="w-full text-sm">
                <thead className="border-y bg-muted/40 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="w-8 px-2 py-2" />
                    <th className="w-8 px-2 py-2">#</th>
                    <th className="px-2 py-2">旁白摘要</th>
                    <th className="px-2 py-2">角色</th>
                    <th className="px-2 py-2">场景</th>
                    <th className="px-2 py-2">模式</th>
                    <th className="w-8 px-2 py-2">合</th>
                  </tr>
                </thead>
                <tbody>
                  {shots.map((shot) => (
                    <tr
                      key={shot.id}
                      draggable
                      onDragStart={() => setDraggingId(shot.id)}
                      onDragOver={(event) => event.preventDefault()}
                      onDrop={() => handleDrop(shot.id)}
                      onClick={() => setSelectedId(shot.id)}
                      className={`cursor-pointer border-b transition-colors ${
                        selected?.id === shot.id ? 'bg-accent' : 'hover:bg-accent/60'
                      }`}
                    >
                      <td className="px-2 py-2 text-muted-foreground">
                        <GripVertical className="size-3" aria-hidden="true" />
                      </td>
                      <td className="px-2 py-2">{shot.order_index}</td>
                      <td className="max-w-[280px] truncate px-2 py-2">
                        {shot.narration || '（暂无旁白）'}
                      </td>
                      <td className="max-w-[120px] truncate px-2 py-2 text-xs">
                        {shot.character_ids
                          .map((id) => characterName.get(id) ?? id)
                          .join('、') || '—'}
                      </td>
                      <td className="max-w-[100px] truncate px-2 py-2 text-xs">
                        {shot.scene_id
                          ? sceneName.get(shot.scene_id) ?? shot.scene_id
                          : '—'}
                      </td>
                      <td className="px-2 py-2 text-xs">{shot.mode}</td>
                      <td className="px-2 py-2">
                        <input
                          type="checkbox"
                          checked={mergeSelection.includes(shot.id)}
                          onClick={(event) => event.stopPropagation()}
                          onChange={() => toggleMergeSelection(shot.id)}
                          aria-label={`选择镜头 ${shot.order_index} 用于合并`}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>

          {selected && draft ? (
            <Card className="h-fit">
              <CardHeader>
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-base">
                    镜头 {String(selected.order_index).padStart(2, '0')}
                  </CardTitle>
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={splitShot.isPending}
                      onClick={() => void handleSplit()}
                    >
                      <Scissors aria-hidden="true" />
                      拆分
                    </Button>
                    <Button
                      size="sm"
                      disabled={updateShot.isPending}
                      onClick={() => void handleSave()}
                    >
                      保存
                    </Button>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <Label htmlFor="shot-narration">旁白</Label>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={rewriteNarration.isPending}
                      onClick={() => void handleRewriteNarration()}
                    >
                      {rewriteNarration.isPending ? (
                        <Loader2 className="animate-spin" aria-hidden="true" />
                      ) : (
                        <Sparkles aria-hidden="true" />
                      )}
                      AI 改写
                    </Button>
                  </div>
                  <Textarea
                    id="shot-narration"
                    rows={3}
                    value={draft.narration}
                    onChange={(event) => updateDraft('narration', event.target.value)}
                  />
                </div>

                <div className="space-y-2">
                  <Label htmlFor="shot-visual">画面描述</Label>
                  <Textarea
                    id="shot-visual"
                    rows={3}
                    value={draft.visualDescription}
                    onChange={(event) =>
                      updateDraft('visualDescription', event.target.value)
                    }
                  />
                </div>

                <div className="grid grid-cols-2 gap-3">
                  {(
                    [
                      ['shotType', '景别'],
                      ['angle', '角度'],
                      ['composition', '构图'],
                      ['lighting', '光线'],
                      ['mood', '氛围'],
                    ] as const
                  ).map(([key, label]) => (
                    <div key={key} className="space-y-1">
                      <Label htmlFor={`shot-${key}`}>{label}</Label>
                      <Input
                        id={`shot-${key}`}
                        value={draft[key]}
                        onChange={(event) => updateDraft(key, event.target.value)}
                      />
                    </div>
                  ))}
                  <div className="space-y-1">
                    <Label htmlFor="shot-mode">模式</Label>
                    <select
                      id="shot-mode"
                      className="h-9 w-full rounded-md border bg-transparent px-3 text-sm"
                      value={draft.mode}
                      onChange={(event) =>
                        updateDraft('mode', event.target.value as ShotDraft['mode'])
                      }
                    >
                      {SHOT_MODES.map((mode) => (
                        <option key={mode.value} value={mode.value}>
                          {mode.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="space-y-2">
                  <Label>角色引用</Label>
                  <div className="flex flex-wrap gap-3 text-sm">
                    {characters.length === 0 ? (
                      <span className="text-xs text-muted-foreground">
                        设定集里还没有人物卡
                      </span>
                    ) : (
                      characters.map((character) => (
                        <label key={character.id} className="flex items-center gap-1">
                          <input
                            type="checkbox"
                            checked={draft.characterIds.includes(character.id)}
                            onChange={(event) =>
                              updateDraft(
                                'characterIds',
                                event.target.checked
                                  ? [...draft.characterIds, character.id]
                                  : draft.characterIds.filter(
                                      (id) => id !== character.id,
                                    ),
                              )
                            }
                          />
                          {character.name}
                        </label>
                      ))
                    )}
                  </div>
                </div>

                <div className="space-y-1">
                  <Label htmlFor="shot-scene">场景引用</Label>
                  <select
                    id="shot-scene"
                    className="h-9 w-full rounded-md border bg-transparent px-3 text-sm"
                    value={draft.sceneId}
                    onChange={(event) => updateDraft('sceneId', event.target.value)}
                  >
                    <option value="">无</option>
                    {scenes.map((scene) => (
                      <option key={scene.id} value={scene.id}>
                        {scene.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <Label htmlFor="shot-positive">正向提示词</Label>
                    <div className="flex items-center gap-1">
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={generatePrompt.isPending}
                        onClick={() => void handleGeneratePrompt()}
                      >
                        {generatePrompt.isPending ? (
                          <Loader2 className="animate-spin" aria-hidden="true" />
                        ) : (
                          <Sparkles aria-hidden="true" />
                        )}
                        生成提示词
                      </Button>
                      <HelpButton
                        section="shots"
                        block="prompt"
                        label="生成提示词"
                      />
                    </div>
                  </div>
                  <Textarea
                    id="shot-positive"
                    rows={3}
                    value={draft.positivePrompt}
                    onChange={(event) =>
                      updateDraft('positivePrompt', event.target.value)
                    }
                  />
                </div>

                <div className="space-y-2">
                  <Label htmlFor="shot-negative">负向提示词</Label>
                  <Textarea
                    id="shot-negative"
                    rows={2}
                    value={draft.negativePrompt}
                    onChange={(event) =>
                      updateDraft('negativePrompt', event.target.value)
                    }
                  />
                </div>

                <div className="space-y-2">
                  <Label htmlFor="shot-continuity">连续性备注</Label>
                  <Textarea
                    id="shot-continuity"
                    rows={2}
                    value={draft.continuityNote}
                    onChange={(event) =>
                      updateDraft('continuityNote', event.target.value)
                    }
                  />
                </div>

                <div className="flex justify-end border-t pt-3">
                  <Button
                    size="sm"
                    variant="outline"
                    className="text-destructive"
                    disabled={deleteShot.isPending}
                    onClick={() => void handleDelete()}
                  >
                    <Trash2 aria-hidden="true" />
                    删除镜头
                  </Button>
                </div>
              </CardContent>
            </Card>
          ) : null}
        </div>
      )}

      <Dialog
        open={generateChoiceOpen}
        onOpenChange={setGenerateChoiceOpen}
        title="重新生成分镜"
        description={`当前已有 ${shots.length} 个镜头。替换会删除旧镜头；追加会保留旧镜头并排在后面。`}
      >
        <div className="flex flex-wrap justify-end gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => setGenerateChoiceOpen(false)}
          >
            取消
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={generateShots.isPending}
            onClick={() => void runGenerate(false)}
          >
            追加到现有镜头
          </Button>
          <Button
            type="button"
            disabled={generateShots.isPending}
            onClick={() => void runGenerate(true)}
          >
            替换现有镜头
          </Button>
        </div>
      </Dialog>

      {visualOpen && project ? (
        <VisualStyleDialog
          open={visualOpen}
          onOpenChange={setVisualOpen}
          projectId={projectId}
          project={project}
        />
      ) : null}
    </div>
  )
}