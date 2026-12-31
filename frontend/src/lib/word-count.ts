/** 与 Python 后端 sum(map(len, text.split())) 的 Unicode 空白判定完全一致。
 * JS 的 \\s 缺 U+0085、U+001C–001F，且误排除 U+FEFF；这些字符在导入
 * 稿件中可能出现。空白全部在 BMP，for...of 则按 Unicode 码点迭代正文。
 */
function isPythonWhitespace(code: number): boolean {
  return (code >= 0x09 && code <= 0x0d) ||
    (code >= 0x1c && code <= 0x20) ||
    code === 0x85 || code === 0xa0 || code === 0x1680 ||
    (code >= 0x2000 && code <= 0x200a) ||
    code === 0x2028 || code === 0x2029 || code === 0x202f ||
    code === 0x205f || code === 0x3000
}

export function countCharacters(text: string | null | undefined): number {
  let count = 0
  for (const char of text ?? '') {
    if (!isPythonWhitespace(char.charCodeAt(0))) count += 1
  }
  return count
}
