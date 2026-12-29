/** 只提可见文字变化形成的候选，不臆断作者为何改稿；本人确认前不写入记忆。 */
export function suggestPreference(before:string, after:string):string {
  if (!before.trim() || !after.trim() || before === after) return ''
  const patterns = [
    {re:/仿佛|犹如|宛如|像是/g, threshold:2, text:'少用反复比喻和抽象比照，优先具体动作与物件。'},
    {re:/终于明白|心中涌起|意识到|这就是|前所未有的|感受到/g, threshold:2, text:'避免反复直说情绪或总结主题，让行动与情境传达感受。'},
  ]
  for(const p of patterns){
    const count=(s:string)=>(s.match(p.re)??[]).length
    if(count(before)>=p.threshold && count(after)<count(before))return p.text
  }
  if(before.length>=180 && after.length<before.length*.65)return '倾向简洁表达，删除重复或无推进的段落。'
  return ''
}
