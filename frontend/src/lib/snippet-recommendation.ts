import type {AuthorSnippet} from '@/api/author-preferences'
import type {GenerationSettings} from '@/api/types'

export const STYLE_REFERENCE_PREFIX='【本次仅风格参考，不是故事事实】只参考下列文字的节奏、句式与叙述手法；不复制原句，不沿用人物、地点、设定或情节；本次作者要求与既定故事事实优先。'
const HARD_REFERENCE_LIMIT=1600 // backend generation_settings.MAX_TEXT_CHARS
const STOP=new Set(['一个','这个','那个','我们','他们','她们','可以','以及','故事','当前','这里','内容','本章','片段'])
function terms(value:string):Set<string>{
  const out=new Set<string>()
  for(const part of value.toLowerCase().match(/[\p{Script=Han}]+|[a-z0-9]{3,}/gu)??[]){
    if(/^[a-z0-9]+$/.test(part)){if(!STOP.has(part))out.add(part);continue}
    const chars=[...part];for(let i=0;i<chars.length-1;i++){const word=chars.slice(i,i+2).join('');if(!STOP.has(word))out.add(word)}
  }
  return out
}
/** 纯本地解释性相关性；低相关无推荐、不跨作品、不会自动选中或传给模型。 */
export function recommendSnippets(items:readonly AuthorSnippet[],projectId:string,context:string,focus:string=''){
  const desired=terms(context+' '+focus),emphasis=terms(focus)
  return items.filter(item=>item.scope==='global'||item.project_id===projectId).flatMap(item=>{
    const title=terms(item.title),body=terms(item.text)
    const matched=[...desired].filter(term=>title.has(term)||body.has(term))
    if(!matched.length)return []
    const score=matched.reduce((n,term)=>n+(title.has(term)?3:1)+(emphasis.has(term)?2:0),0)
    return [{item,score,matched:matched.sort((a,b)=>Number(title.has(b))-Number(title.has(a))||a.localeCompare(b)).slice(0,4)}]
  }).sort((a,b)=>b.score-a.score||Number(b.item.scope==='project')-Number(a.item.scope==='project')||a.item.id.localeCompare(b.item.id)).slice(0,3)
}
/** 保留已有作者设置，不截断已有素材或把引用保存为永久默认。 */
export function mergeSnippetReference(base:GenerationSettings|null|undefined,text:string):GenerationSettings|null{
  const prior=base?.reference_text?.trim()??''
  const reference=[prior,STYLE_REFERENCE_PREFIX+'\n'+text.trim()].filter(Boolean).join('\n\n')
  if(!text.trim()||[...reference].length>HARD_REFERENCE_LIMIT)return null
  return {...(base??{presets:[],reference_node_ids:[],granularity:'scene',length_mode:'auto',target_chars:null}),reference_text:reference}
}
