"""诊断：单个案例在真实 provider 下为什么反复修订而不出提案。

用途是回答一个具体问题：`check_content_draft` 只在零冲突时返回
`status=success`，而评测里 10 个工具全部 success，Agent 却仍要再改一遍。
如果检查确实已经干净，那问题不是预算不足，而是 Agent 不会收束；如果检查
一直报同一条冲突，那问题是「冲突不可修」，加预算只是空转。

因此这里不只看工具序列，还要把每次 check 的 conflicts 原文打出来。

用法：
    uv run python -m scripts.diagnose_agent_loop --case stylishness-01
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from scripts import eval_agent_cases as ev  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="stylishness-01")
    parser.add_argument("--fixture", default="xiangyang", choices=sorted(ev.FIXTURES))
    parser.add_argument(
        "--decisions", type=int, default=14, help="决策轮次上限"
    )
    parser.add_argument(
        "--tools", type=int, default=20, help="工具调用上限（放宽以观察自然收束）"
    )
    args = parser.parse_args()

    ev._configure_runtime("real")
    temp_dir, (engine, factory) = ev._session_factory()
    try:
        cases = ev.read_jsonl(ev.FIXTURES[args.fixture][2])
        case = next(item for item in cases if item["id"] == args.case)
        session = factory()
        project = ev._seed_story(
            session, fixture_path=ev.FIXTURES[args.fixture][0]
        )
        from app.models import AgentDraft, AgentRunStep, Node

        nodes = (
            session.query(Node)
            .filter_by(project_id=project.id)
            .order_by(Node.order_index)
            .all()
        )
        target_id = ev._target_node_id(case, project, nodes)
        run = ev._make_run(
            session,
            project,
            case["goal"],
            target_id,
            max_tool_calls=args.tools,
            max_agent_decisions=args.decisions,
        )
        print(f"goal: {case['goal']}")
        print(f"target: {target_id}")
        print(f"budget: decisions={args.decisions} tools={args.tools}")
        print()

        from app.agent.runtime import run_agent
        from app.agent.tools import build_registry

        result = run_agent(session, run.id, tool_registry=build_registry())
        current = result.run
        print(f"status={current.status} error={current.error_code}")
        print(
            f"tools={current.tool_calls} decisions={current.agent_decisions} "
            f"tokens={current.prompt_tokens + current.completion_tokens}"
        )
        print()

        # 结束语义由决策本身决定，工具序列表看不出来：`final` 是「直接回答
        # 用户」，不产生 tool 步骤。答复正文存在 run.final_answer 上，直接读
        # 它最可靠——assistant 消息里存的是 provider 原始文本，字段结构随
        # 协议变化，不适合当诊断依据。
        print("--- 结束语义 ---")
        print(f"status={current.status}")
        if current.final_answer:
            print(f"[final] {current.final_answer}")
        if current.waiting_reason:
            print(f"[ask_user] {current.waiting_reason}")
        print()

        steps = (
            session.query(AgentRunStep)
            .filter_by(run_id=run.id)
            .order_by(AgentRunStep.sequence)
            .all()
        )
        print(f"{'seq':>3} {'tool':26} {'status':9} summary")
        for step in steps:
            print(
                f"{step.sequence:3} {step.tool_name or '-':26} "
                f"{step.status:9} {(step.result_summary or '')[:90]}"
            )

        print()
        drafts = session.query(AgentDraft).filter_by(run_id=run.id).all()
        for draft in drafts:
            print("=" * 70)
            print(
                f"draft {draft.id} revision={draft.revision} "
                f"len={len(draft.content or '')}"
            )
            payload = json.loads(draft.checks_json or "{}")
            conflicts = payload.get("conflicts") or []
            audit = payload.get("audit") or {}
            print(f"  conflicts: {len(conflicts)}")
            for item in conflicts[:6]:
                print(f"    - [{item.get('severity')}] {item.get('rule_id')}: "
                      f"{str(item.get('detail'))[:100]}")
            print(f"  audit issues: {len(audit.get('issues') or [])}")
            for issue in (audit.get("issues") or [])[:6]:
                print(f"    * {str(issue)[:120]}")
            review = json.loads(draft.review_json or "{}")
            if review:
                print(f"  review.status: {review.get('status')}")
                for item in (review.get("issues") or [])[:6]:
                    print(f"    ~ {str(item)[:120]}")
        return 0
    finally:
        engine.dispose()
        # Windows 上 sqlite 文件句柄可能晚于 dispose 释放，清理失败不该
        # 掩盖上面的诊断结果。
        try:
            temp_dir.cleanup()
        except PermissionError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())