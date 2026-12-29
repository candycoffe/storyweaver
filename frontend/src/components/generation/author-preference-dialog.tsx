import { useState,useMemo } from 'react'
import { useAuthorPreferences, usePreferenceDecision, useRecordPreference, type PreferenceScope, type PreferenceTask } from '@/api/author-preferences'
import { useAuthorSnippets, useSaveAuthorSnippet, useDeleteAuthorSnippet, type AuthorSnippet } from '@/api/author-preferences'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Dialog } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { useProject } from '@/api/projects'
import { useGenerationSettingsActions } from '@/lib/generation-settings'
import { recommendSnippets,mergeSnippetReference,STYLE_REFERENCE_PREFIX } from '@/lib/snippet-recommendation'

export function PreferenceRecorder({projectId,nodeId,suggested='',onDone}:{projectId:string;nodeId?:string;suggested?:string;onDone?:()=>void}){
  const [text,setText]=useState(suggested)
  const [scope,setScope]=useState<PreferenceScope>('project')
  const [task,setTask]=useState<PreferenceTask>('both')
  const [error,setError]=useState('')
  const record=useRecordPreference()
  async function confirm(){
    if(!text.trim() || record.isPending)return
    setError('')
    try {
      await record.mutateAsync({text:text.trim(),scope,task,project_id:scope==='global'?null:projectId,node_id:scope==='scene'?nodeId??null:null})
      setText('');onDone?.()
    } catch(e){setError(readableError(e,'偏好尚未确认，请重试'))}
  }
  return <div className="space-y-2 rounded-md border p-3">
    <p className="text-xs text-muted-foreground">{suggested?'这是根据文字变化提出的候选，可能只适用于本章；请确认或修改。':'只记录你真正想长期沿用的表达偏好。'}</p>
    <Textarea aria-label="偏好内容" rows={2} maxLength={400} value={text} onChange={e=>setText(e.target.value)} placeholder="例如：用动作表现情绪，少解释主题"/>
    <div className="flex flex-wrap gap-2 items-center text-xs">
      <label>作用范围 <select aria-label="偏好作用范围" className="border rounded p-1" value={scope} onChange={e=>setScope(e.target.value as PreferenceScope)}>
        <option value="project">本作品</option><option value="global">我的所有作品</option>{nodeId?<option value="scene">仅本章场景</option>:null}
      </select></label>
      <label>适用任务 <select aria-label="偏好适用任务" className="border rounded p-1" value={task} onChange={e=>setTask(e.target.value as PreferenceTask)}>
        <option value="both">起草和润色</option><option value="generate">仅起草</option><option value="polish">仅润色</option>
      </select></label>
      <Button type="button" size="sm" disabled={record.isPending || !text.trim()} onClick={()=>void confirm()}>{record.isPending?'保存中…':'确认并记住偏好'}</Button>
    </div>
    {error?<p role="alert" className="text-destructive text-sm">{error}</p>:record.isSuccess?<p role="status" className="text-sm">偏好已确认，下次适用时自动参考。</p>:null}
  </div>
}

export function AuthorPreferencesDialog({open,onOpenChange,projectId,nodeId,contextText=''}:{open:boolean;onOpenChange:(open:boolean)=>void;projectId:string;nodeId?:string;contextText?:string}){
  const query=useAuthorPreferences(open)
  const change=usePreferenceDecision()
  const [error,setError]=useState('')
  const items=(query.data??[]).filter(item=>item.scope==='global'||item.project_id===projectId)
  async function decide(id:string,decision:'confirmed'|'ignored'|'delete'){
    setError('')
    try{await change.mutateAsync({id,decision})}catch(e){setError(readableError(e,'操作失败'))}
  }
  if(!open)return null
  return <Dialog open onOpenChange={onOpenChange} title="作者偏好" description="只有你确认的偏好会作为写作或润色的参考，不改变故事事实，也不会自动应用别人的偏好。">
    <div className="space-y-3">
      <PreferenceRecorder projectId={projectId} nodeId={nodeId}/>
      {query.isPending?<p>加载偏好…</p>:query.isError?<p role="alert">偏好列表加载失败</p>:items.length?items.map(item=><div key={item.id} className="border rounded p-3 space-y-2">
        <p className="text-sm">{item.text}</p>
        <p className="text-xs text-muted-foreground">{item.scope==='global'?'本人全局':item.scope==='project'?'本作品':item.node_id===nodeId?'当前章场景':'本作品其他场景'} · {item.status==='confirmed'?'已确认':item.status==='ignored'?'已忽略':'待确认'}</p>
        <div className="flex gap-2">
          {item.status!=='confirmed'?<Button size="sm" variant="outline" disabled={change.isPending} onClick={()=>void decide(item.id,'confirmed')}>确认</Button>:null}
          {item.status!=='ignored'?<Button size="sm" variant="outline" disabled={change.isPending} onClick={()=>void decide(item.id,'ignored')}>忽略</Button>:null}
          <Button size="sm" variant="ghost" disabled={change.isPending} onClick={()=>void decide(item.id,'delete')}>删除</Button>
        </div>
      </div>):<p className="text-sm text-muted-foreground">还没有保存过偏好。</p>}
      {error?<p role="alert" className="text-destructive">{error}</p>:null}
      <SnippetLibrary projectId={projectId} contextText={contextText}/>
      <div className="flex justify-end"><Button variant="outline" onClick={()=>onOpenChange(false)}>关闭</Button></div>
    </div>
  </Dialog>
}

export function SnippetLibrary({projectId,contextText=''}:{projectId:string;contextText?:string}) {
  const project=useProject(projectId)
  const {override,overrideKind,writingSnippet,setOverride,clearOverride}=useGenerationSettingsActions()
  const [focus,setFocus]=useState('')
  const query = useAuthorSnippets()
  const save = useSaveAuthorSnippet()
  const remove = useDeleteAuthorSnippet()
  const [title,setTitle] = useState('')
  const [text,setText] = useState('')
  const [scope,setScope] = useState<'project'|'global'>('project')
  const [own,setOwn] = useState(false)
  const [all,setAll] = useState(false)
  const [status,setStatus] = useState('')
  const [error,setError] = useState('')
  const [fallback,setFallback] = useState('')
  const applicable = (item:AuthorSnippet) => item.scope==='global' || item.project_id===projectId
  const recommendations=useMemo(()=>recommendSnippets(query.data??[],projectId,contextText,focus),[query.data,projectId,contextText,focus])
  const rank=new Map(recommendations.map((r,i)=>[r.item.id,{position:i,...r}]))
  const items=(query.data??[]).filter(item=>all || applicable(item)).sort((a,b)=>(rank.get(a.id)?.position??99)-(rank.get(b.id)?.position??99))
  function queueSnippet(item:AuthorSnippet){
    if(!applicable(item)||!project.data)return
    const base=overrideKind==='writing'?writingSnippet?.base??null:override??project.data.generation_settings??null
    const merged=mergeSnippetReference(base,item.text)
    if(!merged){setError('现有参考文字与该片段合计超出1600字有效参考上限。请先编辑或缩短原参考，不会自动截断或覆盖。');return}
    setOverride(merged,'writing',{id:item.id,title:item.title,base});setError('');setStatus(`已选择「${item.title}」，仅用于下一轮正文试写/润色；不会保存为默认或发送到其他生成。`)
  }
  async function collect() {
    if (!title.trim() || !text.trim() || !own || save.isPending) return
    setError('');setStatus('')
    try {
      await save.mutateAsync({title:title.trim(),text:text.trim(),scope,project_id:scope==='project'?projectId:null,own_work:true})
      setTitle('');setText('');setOwn(false);setStatus('已收藏，仅本人可见，不会自动参考。')
    } catch(e) {setError(readableError(e,'收藏失败'))}
  }
  async function copy(item:AuthorSnippet, styleOnly:boolean) {
    if (!applicable(item)) return
    const value=styleOnly
      ? STYLE_REFERENCE_PREFIX+'\n'+item.text
      : item.text
    setError('');setFallback('')
    try {
      await navigator.clipboard.writeText(value)
      setStatus(styleOnly?'已复制风格参考。打开生成要求 → 参考文字，手动粘贴并勾选仅本次。':'片段已复制。')
    } catch {
      setFallback(value)
      setStatus('自动复制不可用，请手动复制下方文字。')
    }
  }
  async function deleteItem(id:string) {
    setError('');setStatus('')
    try { await remove.mutateAsync(id);if(writingSnippet?.id===id)clearOverride();setStatus('已从收藏删除。') }
    catch(e){setError(readableError(e,'删除失败'))}
  }
  return <section aria-label="优秀片段库" className="space-y-3 border-t pt-4">
    <h3 className="font-semibold">优秀片段库</h3>
    <p className="text-xs text-muted-foreground">收藏自己的优秀表达。按当前章和你补充的关键词本地推荐（不调用模型）；仅本人可见，明确选择才进入下一轮试写/润色，不作为故事事实。</p>
    <Input aria-label="片段推荐关键词" value={focus} onChange={e=>setFocus(e.target.value)} placeholder="可选：对白、节奏、动作、意象…" maxLength={80}/>
    {recommendations.length?<p className="text-xs font-medium">按相关词推荐 {recommendations.length} 个片段，可供选择，不会自动采用。</p>:<p className="text-xs text-muted-foreground">暂无有明确相关词的推荐，可直接挑选收藏。</p>}
    {writingSnippet?<p className="text-xs">待试写：{writingSnippet.title} <Button variant="ghost" size="sm" onClick={clearOverride}>清除本次引用</Button></p>:null}
    <Input aria-label="片段名称" placeholder="例如：雨夜节奏" maxLength={80} value={title} onChange={e=>setTitle(e.target.value)}/>
    <Textarea aria-label="收藏片段" rows={4} maxLength={1200} placeholder="粘贴你自己的原文片段（最多1200字）" value={text} onChange={e=>setText(e.target.value)}/>
    <div className="flex gap-2 flex-wrap items-center text-xs">
      <label>作用范围 <select aria-label="片段作用范围" className="border rounded p-1" value={scope} onChange={e=>setScope(e.target.value as 'project'|'global')}>
        <option value="project">本作品</option><option value="global">本人全局</option>
      </select></label>
      <label className="flex gap-1 items-center"><input type="checkbox" checked={own} onChange={e=>setOwn(e.target.checked)}/>确认这是我的原文或我有权使用的片段</label>
      <Button size="sm" type="button" disabled={!own || !title.trim() || !text.trim() || save.isPending} onClick={()=>void collect()}>收藏片段</Button>
    </div>
    <label className="text-xs flex gap-1 items-center"><input type="checkbox" checked={all} onChange={e=>setAll(e.target.checked)}/>显示其他作品的收藏（仅管理，不能在本作品使用）</label>
    {query.isPending?<p className="text-sm">正在加载片段…</p>:query.isError?<p role="alert" className="text-sm">片段加载失败</p>:!items.length?<p className="text-xs text-muted-foreground">还没有收藏片段。</p>:items.map(item=>
      <article key={item.id} className="rounded-md border p-3 space-y-2">
        <p className="text-sm font-medium">{item.title} <span className="text-xs text-muted-foreground">{item.scope==='global'?'本人全局':applicable(item)?'本作品':'其他作品'}</span></p>
        {rank.has(item.id)?<p className="text-xs text-primary">推荐依据：{rank.get(item.id)?.matched.join('、')}</p>:null}
        <p className="text-sm whitespace-pre-wrap break-words">{item.text}</p>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" disabled={!applicable(item)||!project.data} onClick={()=>queueSnippet(item)}>仅本次试写引用</Button>
          <Button size="sm" variant="outline" disabled={!applicable(item)} onClick={()=>void copy(item,false)}>复制原文</Button>
          <Button size="sm" variant="outline" disabled={!applicable(item)} onClick={()=>void copy(item,true)}>复制为本次风格参考</Button>
          <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={()=>void deleteItem(item.id)}>删除</Button>
        </div>
      </article>)}
    {fallback?<Textarea aria-label="手动复制片段" readOnly value={fallback} rows={5} onFocus={e=>e.target.select()}/>:null}
    {status?<p role="status" className="text-sm">{status}</p>:null}
    {error?<p role="alert" className="text-destructive text-sm">{error}</p>:null}
  </section>
}