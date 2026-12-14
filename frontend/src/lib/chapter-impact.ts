import { diffLines } from './text-diff'

type Chapter = { id: string; content?: string | null }

export interface ImpactHit {
  id: string
  start: number
  end: number
  evidence: string
  term: string
  before: string
  after: string
  advice: string
}

// 词组只产生待核对线索，不推断谁生还、谁掌握了秘密。
const themes = [
  { pattern: /死亡|去世|死了|身亡|遇难|丧生|牺牲|离世|葬礼|遗产|遗体|下葬|墓碑|追悼|遗书|死讯/, advice: '核对生死状态和后续丧葬、继承情节。' },
  { pattern: /失踪|失联|下落不明|寻人启事|音讯全无|杳无音信/, advice: '核对失踪的时间和后续搜寻线索。' },
  { pattern: /结婚|离婚|订婚|婚礼|婚戒|未婚妻|未婚夫|夫妻|丈夫|妻子/, advice: '核对关系变化、称谓和时间顺序。' },
  { pattern: /失明|失聪|受伤|骨折|伤口|绷带|轮椅|拐杖|住院|出院/, advice: '核对伤情、行动能力和恢复时间。' },
]

function sentenceLines(text: string) {
  return text.replace(/([。！？!?；])/gu, '$1\n').split(/\r?\n/).map((s) => s.trim()).filter(Boolean)
}

function changedPairs(before: string, after: string) {
  const oldLines = sentenceLines(before)
  const newLines = sentenceLines(after)
  const diff = diffLines(oldLines.join('\n'), newLines.join('\n'))
  const pairs: { before: string; after: string }[] = []
  let removed: string[] = []
  let added: string[] = []
  function flush() {
    for (let i = 0; i < Math.max(removed.length, added.length); i++) {
      const left = removed[i] ?? ''
      const right = added[i] ?? ''
      if (left !== right) pairs.push({ before: left, after: right })
    }
    removed = []
    added = []
  }
  for (const line of diff.lines) {
    if (line.op === 'delete') removed.push(line.text)
    else if (line.op === 'insert') added.push(line.text)
    else flush()
  }
  flush()
  return pairs
}

function changedWords(before: string, after: string) {
  let start = 0
  let end = 0
  while (start < before.length && before[start] === after[start]) start++
  while (end < Math.min(before.length, after.length) - start &&
    before[before.length - 1 - end] === after[after.length - 1 - end]) end++
  const middle = before.slice(start, before.length - end)
  const terms: string[] = middle.match(/[\p{L}\p{N}]{2,}/gu) ?? []
  return terms.filter((word) => word.length <= 12 && !after.includes(word))
}

function excerpt(content: string, index: number, length: number) {
  // 限定在命中句附近，偏移始终指向原文，不对正文做 trim / 换行转换。
  const left = content.slice(Math.max(0, index - 160), index)
  const right = content.slice(index + length, index + length + 160)
  const prefix = left.split(/[。！？!?\n]/u).pop() ?? ''
  const stop = right.search(/[。！？!?\n]/u)
  const start = index - prefix.length
  const end = index + length + (stop < 0 ? right.length : stop + 1)
  return { start, end, evidence: content.slice(start, end) }
}

/** 只接受按当前路径排列的章节。每章一处优先线索，允许用手动关键词复查。 */
export function checkImpact(path: Chapter[], sourceId: string, before: string, search = '') {
  const index = path.findIndex((node) => node.id === sourceId)
  if (index < 0) return []
  const after = path[index].content ?? ''
  const changes = changedPairs(before, after)
  const custom = search.trim()
  const rules: { pattern: RegExp; before: string; after: string; advice: string }[] = []
  const cues = new Set<string>()
  for (const pair of changes) {
    for (const theme of themes) {
      if (cues.has(theme.advice)) continue
      const old = pair.before.match(theme.pattern)?.[0]
      const next = pair.after.match(theme.pattern)?.[0]
      if (old === next) continue
      rules.push({ ...pair, ...theme })
      cues.add(theme.advice)
    }
  }
  for (const pair of changes) {
    if (rules.length >= 24) break
    for (const term of changedWords(pair.before, pair.after)) {
      if (cues.has(term) || rules.length >= 24) continue
      cues.add(term)
      // term 仅含字母和数字。手动输入一律用 indexOf，不作为正则。
      rules.push({ ...pair, pattern: new RegExp(term, 'u'), advice: '核对原来的用词、名称或设定是否仍然适用。' })
    }
  }
  const hits: ImpactHit[] = []
  for (const node of path.slice(index + 1)) {
    const content = node.content ?? ''
    if (custom) {
      const pos = content.indexOf(custom)
      if (pos < 0) continue
      const pair = changes.find((p) => p.before.includes(custom) || p.after.includes(custom))
      hits.push({
        id: node.id, ...excerpt(content, pos, custom.length), term: custom,
        before: pair?.before ?? '', after: pair?.after ?? '',
        advice: '核对这处关键词与前章改动的关系。',
      })
      continue
    }
    for (const { pattern, ...rule } of rules) {
      const match = pattern.exec(content)
      if (!match) continue
      hits.push({ id: node.id, ...excerpt(content, match.index, match[0].length), term: match[0], ...rule })
      break
    }
  }
  return hits
}
