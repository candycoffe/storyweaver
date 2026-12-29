/** 仅作为标题留空时的本地默认值，保留用户的完整灵感。 */
export function titleFromIdea(idea: string): string {
  const text = idea.trim()
  if (!text) return ''
  const book = text.match(/^《([^》\r\n]+)》/)?.[1].trim()
  const first = text
    .replace(/^[\p{P}\s]+/u, '')
    .split(/[。！？!?，,；;：:\r\n]/, 1)[0]
    .replace(/[\p{P}\s]+$/u, '')
  return Array.from(book || first || '未命名故事').slice(0, 16).join('').trim()
}
