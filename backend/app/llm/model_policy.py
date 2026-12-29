"""显式可配置的任务路由与保守费用估算；没有配置就保持原模型，不自动升级。"""
from __future__ import annotations
import math

GROUPS = ("draft", "polish", "planning", "ledger_audit", "visual", "literary", "agent", "other")

def task_group(endpoint: str) -> str:
    value=endpoint.lower()
    if "literary" in value:
        return "literary"
    if "agent" in value:
        return "agent"
    if any(part in value for part in ("ledger", "audit", "diagnose", "semantic", "consistency")):
        return "ledger_audit"
    if any(part in value for part in ("shots", "shot:", "setting-items", "style-cards:visual")):
        return "visual"
    if any(part in value for part in ("polish","local-edit")):
        return "polish"
    if "content:generate" in value:
        return "draft"
    # style-cards:both 是综合规划调用；早期无 kind 的历史记录无法重分。
    if any(part in value for part in ("outline", "candidate", "opening", "inspiration", "premise", "story-bible", "style-cards", "beats", "direction", "brief")):
        return "planning"
    return "other"

def select_model(endpoint: str, default: str, routes: dict[str,str]) -> str:
    model=routes.get(task_group(endpoint),"").strip()
    # 不将普通用户文本解析成模型名；只读管理员配置中的每类明确映射。
    return model if 0<len(model)<=120 else default

def estimate_upper_cost(provider: str, model: str, prompt: int|None, output: int|None,
                        unit_prices: dict[str,tuple[float,float]]) -> float|None:
    """可选的未缓存上界，不是账单。模拟模型/未知用量或价格一律无估算。"""
    if provider != "deepseek" or prompt is None or output is None or min(prompt,output)<0:
        return None
    price=unit_prices.get(model)
    if not price or len(price)!=2 or not all(math.isfinite(v) and v>=0 for v in price):return None
    return (prompt*price[0]+output*price[1])/1_000_000
