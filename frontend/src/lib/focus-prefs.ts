/**
 * 专注模式与参考栏的本地偏好（方案 §3.8）。
 *
 * 为什么存在 localStorage 而不是后端：这是「这个人希望屏幕长什么样」，
 * 不是项目数据。放进数据库意味着换台机器偏好跟着跑、备份里混进界面状态，
 * 而且每次切换布局都要发一次请求。
 *
 * 三条规矩：
 *
 * 1. **读失败一律退回默认**。localStorage 可能被隐私模式禁用、被上一个版本
 *    写坏、被别的标签页清掉；这些都不该让正文页白屏。
 * 2. **不存草稿正文**。正文草稿走 IndexedDB（`draft-store.ts`），这里只存
 *    「专注开没开、参考栏多宽」这类几个字节的东西。
 * 3. **跨标签页同步**。改了布局，另一个标签页的 `storage` 事件会跟上，
 *    否则同一项目开两个窗口时它们会各显示一套布局。
 */

export const READING_SIZES = [16, 18, 20, 22] as const

export interface FocusPrefs {
  fontSize: number
  /** 专注模式：隐藏目录、页头说明与其他干扰元素。 */
  focus: boolean
  /** 参考栏是否展开。 */
  referenceOpen: boolean
  /** 参考栏在宽屏上的宽度（px）。窄屏是抽屉，不用这个值。 */
  referenceWidth: number
}

export const REFERENCE_MIN_WIDTH = 260
export const REFERENCE_MAX_WIDTH = 460
export const REFERENCE_DEFAULT_WIDTH = 320

export const DEFAULT_FOCUS_PREFS: FocusPrefs = {
  fontSize: 18,
  focus: false,
  referenceOpen: false,
  referenceWidth: REFERENCE_DEFAULT_WIDTH,
}

const STORAGE_KEY = 'storyweaver.focus-prefs'

function clampWidth(value: number): number {
  return Math.min(REFERENCE_MAX_WIDTH, Math.max(REFERENCE_MIN_WIDTH, Math.round(value)))
}

export function loadFocusPrefs(): FocusPrefs {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) {
      return DEFAULT_FOCUS_PREFS
    }
    const parsed = JSON.parse(raw) as Partial<FocusPrefs>
    return {
      fontSize: READING_SIZES.find((size) => size === parsed.fontSize) ?? DEFAULT_FOCUS_PREFS.fontSize,
      focus: parsed.focus === true,
      referenceOpen: parsed.referenceOpen === true,
      referenceWidth:
        typeof parsed.referenceWidth === 'number' && Number.isFinite(parsed.referenceWidth)
          ? clampWidth(parsed.referenceWidth)
          : DEFAULT_FOCUS_PREFS.referenceWidth,
    }
  } catch {
    // 隐私模式/写坏的 JSON：静默退回默认，不要在正文页弹错。
    return DEFAULT_FOCUS_PREFS
  }
}

export function saveFocusPrefs(prefs: FocusPrefs): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs))
  } catch {
    // 配额满或被禁用时只影响「下次还记得」，不影响当前这次使用。
  }
}

export function focusPrefsStorageKey(): string {
  return STORAGE_KEY
}