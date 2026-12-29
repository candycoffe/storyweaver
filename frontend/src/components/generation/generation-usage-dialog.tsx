import {useQuery} from '@tanstack/react-query'
import {apiFetch} from '@/api/http'
import {Dialog} from '@/components/ui/dialog'
import {Button} from '@/components/ui/button'
interface Stats {calls:number;success:number;prompt_tokens:number;completion_tokens:number;usage_known:number;p50_ms:number|null;p95_ms:number|null;cost_estimate_usd:number|null;cost_known:number}
interface Usage {limited:boolean;limit:number;totals:Stats;groups:(Stats&{task:string;model:string})[]}
const names:Record<string,string>={draft:'起草',polish:'润色',planning:'构思/规划',ledger_audit:'台账/检查',visual:'视觉与分镜',literary:'文学审稿',agent:'Agent',other:'其他'}
const seconds=(n:number|null)=>n==null?'未记录':(n/1000).toFixed(2)+'秒'
export function GenerationUsageDialog({open,onOpenChange,projectId}:{open:boolean;onOpenChange:(open:boolean)=>void;projectId:string}){
  const {data,isPending,isError}=useQuery({queryKey:['projects',projectId,'generation-usage'],queryFn:()=>apiFetch<Usage>(`/projects/${projectId}/generation-usage`),enabled:open,staleTime:0,retry:false})
  if(!open)return null
  return <Dialog open onOpenChange={onOpenChange} title="生成记录" description="本作品近期请求、模型报告用量和耗时。模拟模型不计费；未记录价格时不猜测实际账单。">
    <div className="space-y-3">
      {isPending?<p>读取记录…</p>:isError?<p role="alert">记录加载失败</p>:data&&<>
        <div className="rounded border p-3 text-sm space-y-1">
          <p>请求 {data.totals.calls} 次 · 成功 {data.totals.success} 次</p>
          <p>输入 {data.totals.prompt_tokens} / 输出 {data.totals.completion_tokens} token（{data.totals.usage_known} 次有完整用量）</p>
          <p>耗时 p50 {seconds(data.totals.p50_ms)} / p95 {seconds(data.totals.p95_ms)}</p>
          <p>费用估算：{data.totals.cost_estimate_usd==null?'未记录':`$${data.totals.cost_estimate_usd.toFixed(4)}（仅 ${data.totals.cost_known} 次有估算）`}</p>
          {data.limited?<p className="text-xs text-muted-foreground">仅最近 {data.limit} 次。</p>:null}
        </div>
        {data.groups.map(row=><div key={row.task+row.model} className="rounded border p-2 text-xs">
          <p className="font-medium text-sm">{names[row.task]??row.task} · {row.model}</p>
          <p>{row.calls}次 · {row.prompt_tokens}/{row.completion_tokens} token · p50 {seconds(row.p50_ms)}</p>
        </div>)}</>}
      <div className="flex justify-end"><Button variant="outline" onClick={()=>onOpenChange(false)}>关闭</Button></div>
    </div>
  </Dialog>
}
