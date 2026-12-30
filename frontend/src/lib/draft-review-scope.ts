import type { GenerationSettings } from '@/api/types'

/** Only request-time author inputs, never content from a draft, manifest, or model result. */
export interface DraftReviewScope {
  instruction: string | null
  direction: string | null
  relaxed_rule_ids: string[]
  settings: GenerationSettings | null
  included_sources?: string[]
  excluded_sources?: string[]
  author_excludes?: string[]
}

interface RequestInputs {
  instruction?: string
  direction?: string
  relaxedRuleIds?: string[]
  roundSettings?: GenerationSettings | null
  includedSources?: string[]
  excludedSources?: string[]
  authorExcludes?: string[]
}

/** Shared by the generation HTTP body and the scope saved with its successful preview. */
export function draftReviewScope(input: RequestInputs): DraftReviewScope {
  return {
    instruction: input.instruction?.trim() || null,
    direction: input.direction?.trim() || null,
    relaxed_rule_ids: [...(input.relaxedRuleIds ?? [])],
    settings: input.roundSettings ? structuredClone(input.roundSettings) : null,
    // Explicit [] and an omitted include list have different server-side semantics.
    ...(input.includedSources !== undefined ? { included_sources: [...input.includedSources] } : {}),
    ...(input.excludedSources !== undefined ? { excluded_sources: [...input.excludedSources] } : {}),
    ...(input.authorExcludes?.length ? { author_excludes: [...input.authorExcludes] } : {}),
  }
}

/** Reconstruct allowed request fields only. A pre-scope snapshot remains a stand-alone recheck. */
export function reviewScopeBody(scope: DraftReviewScope | undefined): Partial<DraftReviewScope> {
  return scope ? draftReviewScope({
    instruction: scope.instruction ?? undefined,
    direction: scope.direction ?? undefined,
    relaxedRuleIds: scope.relaxed_rule_ids,
    roundSettings: scope.settings,
    includedSources: scope.included_sources,
    excludedSources: scope.excluded_sources,
    authorExcludes: scope.author_excludes,
  }) : {}
}
