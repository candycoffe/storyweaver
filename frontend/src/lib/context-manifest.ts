type ManifestBlock = {
  dropped?: boolean
  reason?: string
  chars?: number
  estimated_tokens?: number
}

/** The row badge and the totals use the same inclusion decision. */
export function contextBlockTone(block: ManifestBlock): 'included' | 'author' | 'budget' | 'empty' {
  if (block.reason === 'excluded_by_author') return 'author'
  if (block.reason === 'empty_source') return 'empty'
  if (block.dropped || block.reason === 'dropped_by_budget' || block.reason === 'out_of_policy_scope' || block.reason === 'omitted_by_limit') return 'budget'
  return 'included'
}

export function contextManifestStats(blocks: ManifestBlock[]) {
  const included = blocks.filter((block) => contextBlockTone(block) === 'included')
  return {
    total: blocks.length,
    included: included.length,
    dropped: blocks.length - included.length,
    tokens: included.reduce((sum, block) => sum + (block.estimated_tokens ?? 0), 0),
    chars: included.reduce((sum, block) => sum + (block.chars ?? 0), 0),
  }
}
