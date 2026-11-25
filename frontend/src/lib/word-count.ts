/** 正文字数：去掉所有空白字符后计数，中英文都按字符算。 */
export function countCharacters(text: string | null | undefined): number {
  return (text ?? '').replace(/\s/g, '').length
}