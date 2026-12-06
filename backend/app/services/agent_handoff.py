"""跨 Run 交接摘要（方案 §4.4 第 10 步 / C3）：给下一轮任务一个起点。

三条边界：

1. **不冒充 Canon**：交接记录的是「上一轮怎么干的」，不写正文、不写台账、
   不进 prompt 装配。方案 C1 已决定本期不让 prompt 装配读策略；把交接塞进
   装配会让这条决定被绕开。作者要看时在面板里看，要用时自己复制。
2. **先预览再保存**：生成只返回草稿，作者改完 PUT 才落库（计划关键设计
   决策 2「一切 AI 产出先预览、再应用」）。
3. **失败给确定性草稿**：方案预留 1 次 Provider 调用与 2000 tokens。额度
   不足或调用失败时不报错，改用 RunStep 的 summary 与 source_refs 拼一份，
   并在 fallback_reason 里写明原因——交接是「继续干活的凭据」，
   拿不到模型也不能让作者卡住。

来源失效（stale）按当时记下的 content_hash 与当前正文比对：hash 不同
说明作者改过稿，交接里的结论需要重看；节点已删是另一回事。无法判定时返回
None 而不是谎报有效——与 routers/agent.py 的 _snapshot_stale 同一口径。
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AgentProposal, AgentRun, AgentRunStep, Node
from app.revisions import list_revisions
from app.services.ledger_sync import content_hash

HANDOFF_VERSION = "handoff-v1"
# 方案 §4.4：跨 Run 交接预留 1 次 Provider 调用与 2000 tokens。
HANDOFF_TOKEN_BUDGET = 2000
FALLBACK_AUTHOR = "author_choice"
FALLBACK_BUDGET = "budget_exhausted"
FALLBACK_PROVIDER = "provider_error"
MAX_ITEMS = 8
MAX_ITEM_CHARS = 160

# 工具名 → 人话；未知工具直接显示原名，不猜它的作用。
TOOL_LABELS: dict[str, str] = {
    "get_project_snapshot": "读取项目状态",
    "get_story_state": "读取章节状态",
    "read_source": "读取正文",
    "search_story": "检索作品",
    "search_paths": "查找章节",
    "list_ledger": "查看台账",
    "generate_content_draft": "生成草稿",
    "check_content_draft": "检查草稿",
    "review_content_draft": "审阅草稿",
    "revise_content_draft": "修订草稿",
    "create_content_proposal": "建立提案",
}

_STATUS_NEXT: dict[str, list[str]] = {
    "completed": [
        "确认或拒绝待定提案后开始下一轮",
        "接着写就在新任务里写明目标章节与这一轮的方向",
    ],
    "partial": ["先看未决项，再决定继续运行还是重开任务"],
    "failed": ["按失败原因修正后重试本轮"],
    "cancelled": ["本轮被取消；重开任务时说明上次停在哪"],
    "waiting_for_user": ["回答待确认的问题后继续本轮"],
    "queued": ["本轮还在排队，结束时再生成交接"],
    "running": ["本轮还在执行，结束时再生成交接"],
}


def remaining_tokens(run: AgentRun) -> int:
    """本轮还剩多少 token 额度；交接不能把预算吃穿。"""
    used = int(run.prompt_tokens or 0) + int(run.completion_tokens or 0)
    return int(run.max_tokens or 0) - used


def _truncate(text: str, limit: int = MAX_ITEM_CHARS) -> str:
    value = " ".join(str(text or "").split())
    return value[:limit] + "…" if len(value) > limit else value


def clean_items(values: Any) -> list[str]:
    """整理一组文本：去空、限长、限条数，保持顺序。"""
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return []
    items: list[str] = []
    for value in values:
        text = _truncate(value)
        if text:
            items.append(text)
    return items[:MAX_ITEMS]


def load_steps(session: Session, run_id: str) -> list[AgentRunStep]:
    return list(
        session.scalars(
            select(AgentRunStep)
            .where(AgentRunStep.run_id == run_id)
            .order_by(AgentRunStep.sequence, AgentRunStep.id)
        )
    )


def load_proposals(session: Session, run_id: str) -> list[AgentProposal]:
    return list(
        session.scalars(
            select(AgentProposal)
            .where(AgentProposal.run_id == run_id)
            .order_by(AgentProposal.created_at, AgentProposal.id)
        )
    )


def collect_sources(
    session: Session,
    run: AgentRun,
    steps: list[AgentRunStep] | None = None,
) -> list[dict[str, Any]]:
    """本轮读过哪些章节，以及当时它们的正文 hash。

    来源来自工具返回的 source_refs（_ref_node 写的是 node_id 与 revision），
    外加本轮的目标章节。只保留仍在本项目的节点：跨项目或已删的 id 既不进
    sources，也不会在失效判定里被当成「有效」。
    """
    rows = steps if steps is not None else load_steps(session, run.id)
    node_ids: list[str] = []
    titles: dict[str, str] = {}
    if run.target_node_id:
        node_ids.append(run.target_node_id)
    for step in rows:
        try:
            refs = json.loads(step.source_refs_json or "[]")
        except ValueError:
            continue
        if not isinstance(refs, list):
            continue
        for ref in refs:
            if not isinstance(ref, dict):
                continue
            node_id = ref.get("node_id")
            if isinstance(node_id, str) and node_id:
                node_ids.append(node_id)
                title = ref.get("title")
                if isinstance(title, str) and title:
                    titles.setdefault(node_id, title)

    sources: list[dict[str, Any]] = []
    seen: set[str] = set()
    for node_id in node_ids:
        if node_id in seen:
            continue
        seen.add(node_id)
        node = session.get(Node, node_id)
        if node is None or node.project_id != run.project_id:
            continue
        revisions = list_revisions(session, node.id, limit=1)
        sources.append(
            {
                "node_id": node.id,
                "node_title": titles.get(node.id) or node.title,
                "revision_id": revisions[0].id if revisions else None,
                "content_hash": content_hash(node.content),
            }
        )
    return sources


def deterministic_draft(
    run: AgentRun,
    steps: list[AgentRunStep],
    proposals: list[AgentProposal],
) -> dict[str, Any]:
    """不调模型的交接：把执行记录直接拼成清单。

    它是**回退方案**，也是「模型说空话」时的底线——宁可给一份干巴巴的
    工具流水，也不给一段编出来的总结。
    """
    confirmed: list[str] = []
    failed: list[str] = []
    for step in steps:
        if step.kind != "tool_call":
            continue
        label = TOOL_LABELS.get(step.tool_name or "", step.tool_name or "工具")
        summary = _truncate(step.result_summary or "")
        if step.status == "success":
            confirmed.append(f"{label}：{summary}" if summary else label)
        else:
            code = step.error_code or step.status
            detail = f"：{summary}" if summary else ""
            failed.append(f"{label}（{code}）{detail}")

    applied = [item for item in proposals if item.status == "applied"]
    proposed = [item for item in proposals if item.status == "proposed"]
    rejected = [item for item in proposals if item.status == "rejected"]
    for item in applied:
        confirmed.append(f"已采纳提案：{_truncate(item.summary)}")

    open_items = [f"待确认提案：{_truncate(item.summary)}" for item in proposed]
    open_items.extend(f"失败步骤：{item}" for item in failed)
    if run.status == "waiting_for_user" and run.waiting_reason:
        open_items.append(f"等待作者回答：{_truncate(run.waiting_reason)}")
    if run.status in {"failed", "partial"} and run.error_message:
        open_items.append(f"本轮中断原因：{_truncate(run.error_message)}")

    next_steps = [f"先在面板里确认或拒绝 {len(proposed)} 份提案"] if proposed else []
    next_steps.extend(_STATUS_NEXT.get(run.status, []))
    if not next_steps:
        next_steps = ["本轮没有留下待办；可直接开始下一轮"]

    return {
        "goal": run.user_goal,
        "confirmed": clean_items(confirmed),
        "open": clean_items(open_items),
        "rejected": clean_items([_truncate(item.summary) for item in rejected]),
        "next_steps": clean_items(next_steps),
    }


def build_prompt(
    run: AgentRun,
    steps: list[AgentRunStep],
    proposals: list[AgentProposal],
    sources: list[dict[str, Any]],
) -> tuple[str, str]:
    """交接提示词：只整理执行记录，不评价、不续写。"""
    system = (
        "你在替一位作者整理「上一轮创作任务的交接单」，给下一轮任务当起点。"
        "只整理这一轮实际发生过的事：读到了什么、生成了什么、什么还没定。"
        "不评价文笔，不续写正文，不写记录里没有的事。只输出合法 JSON 对象。"
    )
    lines: list[str] = [
        f"本轮目标：{run.user_goal}",
        f"本轮状态：{run.status}",
        f"调用工具 {int(run.tool_calls or 0)} 次，Agent 决策 {int(run.agent_decisions or 0)} 轮",
        "",
        "【执行记录】",
    ]
    tool_steps = [step for step in steps if step.kind == "tool_call"]
    for step in tool_steps:
        label = TOOL_LABELS.get(step.tool_name or "", step.tool_name or "工具")
        summary = _truncate(step.result_summary or "", 120)
        lines.append(
            f"- {label}｜{step.status}" + (f"｜{summary}" if summary else "")
        )
    if not tool_steps:
        lines.append("- （这一轮没有工具记录）")
    if proposals:
        lines += ["", "【提案】"]
        for item in proposals:
            lines.append(f"- [{item.status}] {_truncate(item.summary, 120)}")
    if sources:
        lines += ["", "【读过的章节】"]
        for source in sources:
            lines.append(f"- {source['node_title']}（node_id={source['node_id']}）")
    lines += [
        "",
        "请输出 JSON：",
        '{"goal": "…", "confirmed": ["…"], "open": ["…"], '
        '"rejected": ["…"], "next_steps": ["…"]}',
        "",
        "要求：",
        "- goal 复述本轮要完成的事，一句话；",
        "- confirmed 写这一轮已经做成的事（读到了什么、生成了什么、采纳了什么）；",
        "- open 写还没定下来的事（待确认提案、失败步骤、作者还没回答的问题）；",
        "- rejected 写作者明确不要的方向；没有就给空数组；",
        "- next_steps 写给下一轮的具体建议，2–3 条；",
        f"- 每个数组最多 {MAX_ITEMS} 条，每条不超过 80 字；",
        "- 不写文学评价，不抄正文片段，不编造记录里没有的事。",
    ]
    return system, "\n".join(lines)


def normalize(
    parsed: Any, *, fallback: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """把模型输出整理成固定结构；缺项用确定性草稿补，并留 warning。"""
    warnings: list[str] = []
    if not isinstance(parsed, dict):
        return dict(fallback), ["模型返回的不是 JSON 对象，已改用执行记录整理"]

    def items(key: str) -> list[str]:
        return clean_items(parsed.get(key))

    goal = _truncate(parsed.get("goal") or "", 500)
    draft = {
        "goal": goal or str(fallback.get("goal") or ""),
        "confirmed": items("confirmed") or list(fallback.get("confirmed") or []),
        "open": items("open") or list(fallback.get("open") or []),
        "rejected": items("rejected") or list(fallback.get("rejected") or []),
        "next_steps": items("next_steps") or list(fallback.get("next_steps") or []),
    }
    if not goal:
        warnings.append("模型没有给出目标，已用本轮任务原文")
    if not items("next_steps"):
        warnings.append("模型没有给出下一步，已用执行记录补上")
    return draft, warnings


def encode(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def decode(run: AgentRun) -> dict[str, Any] | None:
    """读已保存的交接；损坏时返回 None，不抛错。"""
    try:
        value = json.loads(run.handoff_json or "null")
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def stale_report(
    session: Session, payload: dict[str, Any]
) -> tuple[bool | None, list[dict[str, Any]]]:
    """逐条核对来源是否还成立，返回 (stale, 带状态的来源列表)。

    - 节点已删 → deleted；
    - 正文 hash 变了 → changed；
    - 记录里没有 hash，无从比较 → unknown；
    - 都没有来源 → stale=None（无法判定，不谎报有效）。
    """
    raw = payload.get("sources")
    sources = raw if isinstance(raw, list) else []
    report: list[dict[str, Any]] = []
    changed = 0
    deleted = 0
    unknown = 0
    for item in sources:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        node_id = item.get("node_id")
        node = session.get(Node, node_id) if isinstance(node_id, str) else None
        recorded = item.get("content_hash")
        if node is None:
            entry["status"] = "deleted"
            deleted += 1
        elif not isinstance(recorded, str) or not recorded:
            entry["status"] = "unknown"
            unknown += 1
        elif content_hash(node.content) != recorded:
            entry["status"] = "changed"
            changed += 1
        else:
            entry["status"] = "current"
        report.append(entry)

    if deleted or changed:
        return True, report
    if report and not unknown:
        return False, report
    return None, report


def as_read(
    payload: dict[str, Any],
    *,
    sources: list[dict[str, Any]] | None = None,
    stale: bool | None = None,
    saved: bool = False,
) -> dict[str, Any]:
    """接口结构；saved=false 表示这是刚生成、还没保存的草稿。"""
    return {
        "version": str(payload.get("version") or HANDOFF_VERSION),
        "run_id": payload.get("run_id"),
        "goal": str(payload.get("goal") or ""),
        "confirmed": list(payload.get("confirmed") or []),
        "open": list(payload.get("open") or []),
        "rejected": list(payload.get("rejected") or []),
        "next_steps": list(payload.get("next_steps") or []),
        "generator": str(payload.get("generator") or "deterministic"),
        "fallback_reason": payload.get("fallback_reason"),
        "notes": list(payload.get("notes") or []),
        "sources": sources
        if sources is not None
        else list(payload.get("sources") or []),
        "saved": saved,
        "created_at": payload.get("created_at"),
        "saved_at": payload.get("saved_at"),
        "stale": stale,
    }


def to_markdown(payload: dict[str, Any], *, project_title: str = "") -> str:
    """复制给下一个 Run 的文本形态；按「读的人要接着干活」排序。"""
    title = f"交接单 · {project_title}" if project_title else "交接单"
    lines: list[str] = [f"# {title}", "", "## 目标", "", str(payload.get("goal") or ""), ""]
    sections = (
        ("confirmed", "已确认"),
        ("open", "未决"),
        ("rejected", "已拒绝"),
        ("next_steps", "下一步"),
    )
    for key, label in sections:
        items = [str(item) for item in payload.get(key) or []]
        lines += [f"## {label}", ""]
        lines += [f"- {item}" for item in items] or ["- （无）"]
        lines.append("")
    sources = payload.get("sources") or []
    if sources:
        lines += ["## 来源", ""]
        for item in sources:
            if not isinstance(item, dict):
                continue
            lines.append(
                f"- {item.get('node_title') or item.get('node_id')}"
                f"（revision={item.get('revision_id') or '无'}）"
            )
        lines.append("")
    return "\n".join(lines)
