import {describe,it,expect} from 'vitest'
import {recommendSnippets,mergeSnippetReference,STYLE_REFERENCE_PREFIX} from './snippet-recommendation'
import type {AuthorSnippet} from '@/api/author-preferences'
const row=(id:string,title:string,text:string,project_id:string|null,scope:'global'|'project'='project'):AuthorSnippet=>({id,title,text,scope,project_id,own_work:true,created_at:'2026-12-28T00:00:00Z'})
describe('snippet recommendation and one-shot merge',()=>{
 it('matches explicit local keywords and never recommends other projects',()=>{
   const rows=[row('x','克制对白','对白对白','other'),row('z','雨夜','雨夜窗外','p'),row('g','克制对白','对话自然',null,'global'),row('a','克制对白','对白停顿','p')]
   expect(recommendSnippets(rows,'p','克制对白','对白').map(x=>x.item.id)).toEqual(['a','g'])
   expect(recommendSnippets(rows,'p','金属焊接')).toEqual([])
 })
 it('preserves existing author constraints and references, never truncates to fit',()=>{
   const base={constraints:'保持人物事实',reference_text:'作者旧参考',reference_node_ids:['n'],granularity:'scene' as const,length_mode:'fixed' as const,target_chars:900}
   const merged=mergeSnippetReference(base,'测试片段')!
   expect(merged.constraints).toBe(base.constraints);expect(merged.reference_node_ids).toEqual(['n']);expect(merged.target_chars).toBe(900);expect(merged.reference_text).toContain(base.reference_text);expect(merged.reference_text).toContain(STYLE_REFERENCE_PREFIX);expect(base.reference_text).toBe('作者旧参考')
   expect(mergeSnippetReference({...base,reference_text:'旧'.repeat(1590)},'新片段')).toBeNull()
 })
})
