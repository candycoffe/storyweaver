import { AlertTriangle, CheckCircle2, Loader2, RefreshCw, XCircle } from 'lucide-react'

import type { ShotChecks, ShotIssue } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'

interface ShotChecksPanelProps {
  checks: ShotChecks | undefined
  pathCovered: number
  pathTotal: number
  pending?: boolean
  errored?: boolean
  onRefresh: () => void
  onFocusShot?: (shotId: string) => void
}

/** 问题码 → 人话。门禁码本身是给程序看的，人看的是这句。 */
const CODE_LABELS: Record<string, string> = {
  E01_COVERAGE: '场次没覆盖',
  E02_UNKNOWN_REF: '引用不存在',
  E03_ENUM: '不在词表内',
  E04_STATE: '缺起止状态',
  E05_BLOCKS: '缺装配块',
  E06_LENGTH: '提示词过长',
  E07_LOCK: '锁定词未原样出现',
  E08_SAME: '相邻镜头四字段全同',
  E09_ORDER: '场次顺序错乱',
  E10_NARRATION: '缺旁白',
  E11_SCENE_LIGHT: '同场光线不统一',
  W01_BREATH: '景别跨度太大',
  W02_CLOSEUP: '特写占比过高',
  W03_INSERT_CHAIN: '连续空镜',
  W04_LONG: '接近长度上限',
  W05_NO_MOOD: '缺氛围',
  W06_BEAT: '节拍不在词表内',
  W07_NEGATIVE: '负向词缺基线',
}

function IssueRow({
  issue,
  onFocusShot,
}: {
  issue: ShotIssue
  onFocusShot?: (shotId: string) => void
}) {
  const isError = issue.level === 'error'
  return (
    <li className="flex items-start gap-2 py-1.5">
      {isError ? (
        <XCircle
          className="mt-0.5 size-3.5 shrink-0 text-destructive"
          aria-hidden="true"
        />
      ) : (
        <AlertTriangle
          className="mt-0.5 size-3.5 shrink-0 text-amber-500"
          aria-hidden="true"
        />
      )}
      <div className="min-w-0 flex-1">
        <p className="text-sm leading-snug">{issue.message}</p>
        {issue.fix_hint ? (
          <p className="text-xs text-muted-foreground">{issue.fix_hint}</p>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        <Badge variant="outline" className="font-mono text-[10px]">
          {CODE_LABELS[issue.code] ?? issue.code}
        </Badge>
        {issue.shot_id && onFocusShot ? (
          <button
            type="button"
            className="text-xs text-muted-foreground underline-offset-2 hover:underline"
            onClick={() => onFocusShot(issue.shot_id as string)}
          >
            第 {issue.shot_index ?? '?'} 镜
          </button>
        ) : issue.shot_index ? (
          <span className="text-xs text-muted-foreground">
            第 {issue.shot_index} 镜
          </span>
        ) : null}
      </div>
    </li>
  )
}

/** 分镜门禁面板：先给结论，再给逐条可执行的修法。 */
export function ShotChecksPanel({
  checks,
  pathCovered,
  pathTotal,
  pending,
  errored,
  onRefresh,
  onFocusShot,
}: ShotChecksPanelProps) {
  const issues = checks?.issues ?? []
  const errors = issues.filter((issue) => issue.level === 'error')
  const warnings = issues.filter((issue) => issue.level === 'warning')
  const coverageGap = Math.max(pathTotal - pathCovered, 0)

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle className="text-base">导出前检查</CardTitle>
          {pending ? (
            <Loader2 className="size-3.5 animate-spin text-muted-foreground" aria-hidden="true" />
          ) : errored ? (
            <Badge variant="outline">检查失败</Badge>
          ) : errors.length > 0 ? (
            <Badge variant="destructive">{errors.length} 项阻断</Badge>
          ) : (
            <Badge variant="secondary" className="gap-1">
              <CheckCircle2 className="size-3" aria-hidden="true" />
              可导出
            </Badge>
          )}
          {warnings.length > 0 ? (
            <Badge variant="outline">{warnings.length} 项建议</Badge>
          ) : null}
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            disabled={pending}
            onClick={onRefresh}
          >
            <RefreshCw aria-hidden="true" />
            重检
          </Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {pathTotal > 0 ? (
          <div className="flex items-center gap-2 text-xs">
            <span className="text-muted-foreground">场次覆盖</span>
            <span className={coverageGap > 0 ? 'text-destructive' : ''}>
              {pathCovered}/{pathTotal}
            </span>
            {coverageGap > 0 ? (
              <span className="text-destructive">
                还有 {coverageGap} 个节点没有镜头
              </span>
            ) : null}
          </div>
        ) : null}

        {errored ? (
          <p className="text-sm text-muted-foreground">
            检查接口没返回结果。这不影响编辑，但导出前请重试一次。
          </p>
        ) : issues.length === 0 ? (
          <p className="flex items-center gap-2 text-sm text-muted-foreground">
            <CheckCircle2 className="size-3.5 text-emerald-500" aria-hidden="true" />
            没有发现问题。
          </p>
        ) : (
          <>
            {errors.length > 0 ? (
              <div>
                <p className="mb-1 text-xs font-medium text-destructive">
                  必须修好才能导出
                </p>
                <ul className="divide-y">
                  {errors.map((issue, index) => (
                    <IssueRow
                      key={`e-${issue.code}-${issue.shot_id ?? 'x'}-${index}`}
                      issue={issue}
                      onFocusShot={onFocusShot}
                    />
                  ))}
                </ul>
              </div>
            ) : null}
            {warnings.length > 0 ? (
              <div>
                <p className="mb-1 text-xs font-medium text-muted-foreground">
                  建议看一下（不阻断导出）
                </p>
                <ul className="divide-y">
                  {warnings.map((issue, index) => (
                    <IssueRow
                      key={`w-${issue.code}-${issue.shot_id ?? 'x'}-${index}`}
                      issue={issue}
                      onFocusShot={onFocusShot}
                    />
                  ))}
                </ul>
              </div>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  )
}