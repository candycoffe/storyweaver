import {useRef,useState,useEffect} from 'react'
import {useLiteraryReview,type LiterarySuggestion} from '@/api/literary-review'
import type {StoryNode} from '@/api/types'
import {Button} from '@/components/ui/button'
import {Dialog} from '@/components/ui/dialog'
import {Textarea} from '@/components/ui/textarea'
import {readableError} from '@/lib/errors'
import {cancelAiRequest} from '@/api/http'

const categories={character:'人物可信度',pace:'情节推进',dialogue:'对白自然度',emotion:'情感表达'}

export function LiteraryReviewDialog({open,onOpenChange,node,onAdopt}:{open:boolean;onOpenChange:(open:boolean)=>void;node:StoryNode;onAdopt:(replacement:string)=>void}){
  const review=useLiteraryReview()
  const [edits,setEdits]=useState<Record<number,string>>({})
  const [error,setError]=useState('')
  const controller=useRef<AbortController|null>(null)
  const currentRequest=useRef<string|null>(null)
  function stop(){ controller.current?.abort(); if(currentRequest.current) cancelAiRequest(currentRequest.current); currentRequest.current=null }
  useEffect(()=>()=>stop(),[])
  async function run(mode:'rules'|'model'){
    stop()
    controller.current=new AbortController()
    currentRequest.current=crypto.randomUUID()
    setError('');setEdits({})
    try{await review.mutateAsync({nodeId:node.id,mode,signal:controller.current.signal,requestId:currentRequest.current})}
    catch(e){if(!controller.current?.signal.aborted)setError(readableError(e,'审稿失败'))}
    finally{currentRequest.current=null}
  }
  function adopt(item:LiterarySuggestion,index:number){
    const content=node.content??''
    if(review.data?.content_hash!==node.content_hash||content.slice(item.start,item.end)!==item.quote){
      setError('正文版本已变化，请重新检查；未覆盖正文。');return
    }
    const replacement=edits[index]??item.replacement
    if(replacement==null){setError('先填写你希望采用的局部改写。'); return}
    onAdopt(content.slice(0,item.start)+replacement+content.slice(item.end))
  }
  if(!open)return null
  return <Dialog open onOpenChange={next=>{if(!next)stop();onOpenChange(next)}} title="文学审稿" description="审阅当前已保存章节，最多展示三处建议。不自动修改正文。">
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Button size="sm" disabled={review.isPending} onClick={()=>void run('rules')}>{review.isPending?'检查中…':'免费规则检查'}</Button>
        <Button size="sm" variant="outline" disabled={review.isPending} onClick={()=>void run('model')}>AI 文学审稿（模型调用）</Button>
      </div>
      <p className="text-xs text-muted-foreground">规则只检查可观察的重复句，不代表文学质量。AI 审稿使用项目已有模型配置，可能产生模型费用。</p>
      {(node.content?.length??0)>16000?<p className="text-xs text-muted-foreground">长章将逐段审查（单段至多16000字、最多8段），可能多次调用模型；全部完成才汇总最多三处建议，超预算不调用。免费规则仍查全文。</p>:null}
      {review.isPending?<Button size="sm" variant="outline" onClick={()=>{stop();review.reset();setError('已取消审稿，未获得完整结果。')}}>取消审稿</Button>:null}
      {review.data&&<><p className="text-sm font-medium">{review.data.mode==='rules'?'规则检查':'AI 审稿'} · {review.data.suggestions.length} 处建议</p>
        {review.data.notices.map((notice,i)=><p key={i} className="text-xs text-muted-foreground">{notice}</p>)}
        {review.data.suggestions.map((item,index)=><section key={index} className="rounded-md border p-3 space-y-2">
          <h3 className="font-medium text-sm">{categories[item.category]}</h3>
          <blockquote className="bg-muted/50 rounded p-2 text-sm">「{item.quote}」</blockquote>
          <p className="text-sm">{item.reason}</p>
          <Textarea aria-label={`第${index+1}处替换建议`} rows={2} value={edits[index]??item.replacement??item.quote} onChange={e=>setEdits(prev=>({...prev,[index]:e.target.value}))}/>
          <Button size="sm" variant="outline" disabled={review.data.content_hash!==node.content_hash} onClick={()=>adopt(item,index)}>采用到本章草稿</Button>
        </section>)}
      </>}
      {error?<p role="alert" className="text-sm text-destructive">{error}</p>:null}
      <div className="flex justify-end"><Button variant="outline" onClick={()=>onOpenChange(false)}>关闭</Button></div>
    </div>
  </Dialog>
}
