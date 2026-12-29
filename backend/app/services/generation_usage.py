"""按任务/模型给作者看近期真实记录；不读取 prompt、正文或密钥。"""
from __future__ import annotations
from collections import defaultdict
import math
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import LLMCall
from app.llm.model_policy import task_group

def _percentile(rows:list[int],p:float)->int|None:
    if not rows:return None
    values=sorted(rows)
    return values[max(0,math.ceil(len(values)*p)-1)]

def _stats(rows:list[LLMCall])->dict:
    available=[r for r in rows if r.prompt_tokens is not None and r.completion_tokens is not None]
    cost_rows=[r for r in rows if r.cost_estimate is not None]
    times=[r.latency_ms for r in rows if r.latency_ms is not None]
    return {"calls":len(rows),"success":sum(r.status=="success" for r in rows),
        "prompt_tokens":sum(r.prompt_tokens or 0 for r in rows),
        "completion_tokens":sum(r.completion_tokens or 0 for r in rows),
        "usage_known":len(available),"p50_ms":_percentile(times,.5),"p95_ms":_percentile(times,.95),
        "cost_estimate_usd":sum(r.cost_estimate for r in cost_rows) if cost_rows else None,"cost_known":len(cost_rows)}

def recent_usage(session:Session,project_id:str,limit:int=1000)->dict:
    rows=list(session.scalars(select(LLMCall).where(LLMCall.project_id==project_id)
        .order_by(LLMCall.created_at.desc(),LLMCall.id.desc()).limit(limit+1)))
    truncated=len(rows)>limit
    rows=rows[:limit]
    groups=defaultdict(list)
    for row in rows:groups[(task_group(row.endpoint),row.model)].append(row)
    return {"limited":truncated,"limit":limit,"totals":_stats(rows),
            "groups":[dict(task=task,model=model,**_stats(values)) for (task,model),values in sorted(groups.items())]}
