/** 正文字数：去掉所有空白字符后计数，中英文都按字符算。 */
export function countCharacters(text: string | null | undefined): number {
  // 与作品库一致，按 Unicode 码点计数，避免将一个代理对算两次。
  const compact = (text ?? '').replace(/\s/g, '')
  const pairs = compact.match(/[\uD800-\uDBFF][\uDC00-\uDFFF]/g)
  return compact.length - (pairs?.length ?? 0)
}
