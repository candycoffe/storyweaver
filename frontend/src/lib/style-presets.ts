/** 画风卡预设（文风已改为 7 板块固定选项，见 style_options）。 */
export const VISUAL_STYLE_PRESETS = ['国风', '水墨', '赛博', '写实', '动画', '胶片'] as const

/** 主行默认显示的内置预设数量，其余放进「更多」浮层。 */
export const PRESET_MAIN_COUNT = 6

/**
 * AI 应用结果：保留用户已选项，合并 AI 追加项；
 * AI 新造的词条自动进入该卡片的自定义预设库。
 */
export function mergePresetState(
  options: readonly string[],
  selected: readonly string[],
  customPresets: readonly string[],
  generated: readonly string[],
): { presets: string[]; customPresets: string[] } {
  const builtIn = new Set(options)
  const presets = Array.from(new Set(selected))
  const customPresetsNext = Array.from(
    new Set(customPresets.filter((value) => !builtIn.has(value))),
  )

  for (const raw of generated) {
    const value = raw.trim()
    if (!value) {
      continue
    }
    if (!presets.includes(value)) {
      presets.push(value)
    }
    if (!builtIn.has(value) && !customPresetsNext.includes(value)) {
      customPresetsNext.push(value)
    }
  }

  return { presets, customPresets: customPresetsNext }
}
