/** 稳定 reason code → 中文说明；后端只写代码，中文留在这里。 */
export const REASON_LABELS: Record<string, string> = {
  included: '已注入',
  dropped_by_budget: '可删预算不足',
  excluded_by_author: '作者排除',
  out_of_policy_scope: '超出本次范围',
  empty_source: '来源为空',
  truncated_by_limit: '已截断',
}
