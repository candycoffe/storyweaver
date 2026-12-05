/**
 * 确定性行级文本差异（方案 §3.6 / §9.3）。
 *
 * 为什么自己写而不引第三方：
 *
 * 1. 方案 §9.3 要求「草稿恢复与版本比较共用一个差异组件」，而 3.5 的草稿
 *    恢复要对**局部 AI 编辑**做「选区外任何变化都拒绝采纳」的判定。这两种
 *    场景需要的是同一份可重放结果，不是渲染好看的字符级高亮：同样的输入
 *    必须永远得到同样的输出，因此这里不做任何基于时间、随机或 DOM 的决策。
 * 2. 中文正文按「行」切分比按字符切分更贴近作者心智（一段一行），也不会
 *    因为引一个 Myer 实现而产出上万条 DOM 节点。
 *
 * 算法选 LCS（最长公共子序列）而非 Myers：段落数在几十到几百量级，O(n·m)
 * 的 DP 完全够用，且行为更容易推理。为避免极端输入把浏览器卡死，两侧段落
 * 数超过 `MAX_DIFF_LINES` 时退化为「整体删除 + 整体新增」，并在结果里标
 * `degraded`——宁可少给信息，也不能让作者等一个不确定的渲染。
 */

/** 两侧段落数上限；超过就退化，不做 O(n·m) DP。 */
export const MAX_DIFF_LINES = 800

export type DiffOp = 'equal' | 'insert' | 'delete'

export interface DiffLine {
  op: DiffOp
  /** 该行文本（不含换行符）。 */
  text: string
  /** 左侧（旧文本）行号，从 1 开始；新增行为 null。 */
  left: number | null
  /** 右侧（新文本）行号，从 1 开始；删除行为 null。 */
  right: number | null
}

export interface DiffResult {
  lines: DiffLine[]
  added: number
  removed: number
  /** 是否因超长而退化为整体替换；true 时 added/removed 是全文字数。 */
  degraded: boolean
}

/**
 * 把正文切成行。
 *
 * 保留空行的位置：作者靠空行分段，把空行吞掉会让"删掉一个空行"这种改动
 * 无法被发现，而 3.5 的草稿恢复恰恰要判断「有没有动过」。
 * 末尾换行不额外造一行，否则每份正文都会多出一条虚假差异。
 */
export function splitLines(text: string | null | undefined): string[] {
  const value = text ?? ''
  if (value === '') return []
  const normalized = value.replace(/\r\n?/g, '\n')
  const lines = normalized.split('\n')
  if (lines.length > 0 && lines[lines.length - 1] === '') {
    lines.pop()
  }
  return lines
}

interface RawOp {
  op: DiffOp
  text: string
  /** equal 时是左行号，delete 时是左行号，insert 时为 -1（占位）。 */
  leftIndex: number
  /** equal 时是右行号，insert 时是右行号，delete 时为 -1（占位）。 */
  rightIndex: number
}

function pushOp(
  ops: RawOp[],
  op: DiffOp,
  text: string,
  leftIndex: number,
  rightIndex: number,
): void {
  ops.push({ op, text, leftIndex, rightIndex })
}

/**
 * 计算两份正文的行级差异。
 *
 * 返回的 `lines` 按阅读顺序排列（与「旧版在上、新版在下」的并排视图
 * 一致）；删除行紧跟其后的新增行，便于作者看出「这句被改成了什么」。
 */
export function diffLines(
  before: string | null | undefined,
  after: string | null | undefined,
): DiffResult {
  const left = splitLines(before)
  const right = splitLines(after)

  if (left.length === 0 && right.length === 0) {
    return { lines: [], added: 0, removed: 0, degraded: false }
  }

  // 退化路径：不做 DP，直接标成整段替换。
  if (left.length > MAX_DIFF_LINES || right.length > MAX_DIFF_LINES) {
    const lines: DiffLine[] = []
    left.forEach((text, index) => {
      lines.push({ op: 'delete', text, left: index + 1, right: null })
    })
    right.forEach((text, index) => {
      lines.push({ op: 'insert', text, left: null, right: index + 1 })
    })
    return {
      lines,
      added: right.length,
      removed: left.length,
      degraded: true,
    }
  }

  // LCS 长度表：lcs[i][j] = left[i..] 与 right[j..] 的最长公共子序列长度。
  const n = left.length
  const m = right.length
  const lcs: Uint32Array[] = Array.from(
    { length: n + 1 },
    () => new Uint32Array(m + 1),
  )
  for (let i = n - 1; i >= 0; i -= 1) {
    for (let j = m - 1; j >= 0; j -= 1) {
      lcs[i][j] =
        left[i] === right[j]
          ? lcs[i + 1][j + 1] + 1
          : Math.max(lcs[i + 1][j], lcs[i][j + 1])
    }
  }

  // 从前向后走表，遇到相同就输出 equal；否则按表值决定先删还是先增。
  const ops: RawOp[] = []
  let i = 0
  let j = 0
  while (i < n && j < m) {
    if (left[i] === right[j]) {
      pushOp(ops, 'equal', left[i], i + 1, j + 1)
      i += 1
      j += 1
    } else if (lcs[i + 1][j] >= lcs[i][j + 1]) {
      pushOp(ops, 'delete', left[i], i + 1, -1)
      i += 1
    } else {
      pushOp(ops, 'insert', right[j], -1, j + 1)
      j += 1
    }
  }
  while (i < n) {
    pushOp(ops, 'delete', left[i], i + 1, -1)
    i += 1
  }
  while (j < m) {
    pushOp(ops, 'insert', right[j], -1, j + 1)
    j += 1
  }

  // 相邻的「删+增」合并成一组，把新增行紧跟在对应的删除行之后。
  // 这样"这一句被改成了那一句"在视觉上是相邻的，而不是隔着几十行。
  const merged: RawOp[] = []
  let pendingDeletes: RawOp[] = []
  let pendingInserts: RawOp[] = []
  const flush = () => {
    merged.push(...pendingDeletes, ...pendingInserts)
    pendingDeletes = []
    pendingInserts = []
  }
  for (const item of ops) {
    if (item.op === 'delete') {
      if (pendingInserts.length > 0) flush()
      pendingDeletes.push(item)
    } else if (item.op === 'insert') {
      pendingInserts.push(item)
    } else {
      flush()
      merged.push(item)
    }
  }
  flush()

  let added = 0
  let removed = 0
  const lines: DiffLine[] = merged.map((item) => {
    if (item.op === 'insert') added += 1
    if (item.op === 'delete') removed += 1
    return {
      op: item.op,
      text: item.text,
      left: item.op === 'insert' ? null : item.leftIndex,
      right: item.op === 'delete' ? null : item.rightIndex,
    }
  })

  return { lines, added, removed, degraded: false }
}

/** 是否存在任何差异；空对空视为「无变化」。 */
export function hasDiff(result: DiffResult): boolean {
  return result.added > 0 || result.removed > 0
}