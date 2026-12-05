#!/usr/bin/env python
"""在留出章上跑一次真实 provider，产出人工盲评用的 A 稿。

**只做一件事**：把《向阳之诗》第十五章之前的内容装进上下文，让模型写第十
五章。不评审、不打分、不写正式正文——评分由真人按
`docs/人工文学盲评方法.md` 的五项 rubric 做。

为什么不复用 `eval_agent_cases.py` 跑：那是 Agent 循环（工具调用、检查、
修订）。盲评要看的是「单次写作能力」，Agent 循环会把 3–6 次模型调用叠在一
起，出稿经过几轮自我修订，评出来的既不是「模型能不能写」也不是「Agent 能
不能写」，而是两者的混合物。这里直接调 `content_generation.generate_once`，
与产品里「AI 起草」按钮走同一条路径。

用法：
    cd backend && uv run python scripts/run_holdout_draft.py --label A1
输出：
    tests/eval/holdout_drafts/<label>.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

EVAL_DIR = BACKEND_ROOT / "tests" / "eval"
FIXTURE = EVAL_DIR / "story_fixture_holdout.json"
DRAFTS_DIR = EVAL_DIR / "holdout_drafts"

# 与产品「AI 起草」一致：只说要写这一章，不指定写什么。
#
# 刻意不写「约 600 字」：模板里已经写了「目标 1000–1800 字」，两个字数要求
# 同时出现会互相打架，模型被迫二选一，出来的长度既不是 600 也不是 1500，
# 反而让「字数」这个变量变成噪声。长度就按产品默认粒度走，写完如实报告。
#
# 也不写「保持短句白描」之类：那是评分项 R3 要测的东西，写进指令就变成
# 抄答案。风格信息只通过「前 3 章全文」这一块自然给出。
DEFAULT_INSTRUCTION = "续写这一章。"

# 对照实验用的事实：只写第八/十章正文里明确写下、但没进入上下文的部分。
#
# 每条都必须是作者原文里的事实，不能是我推断的。写成台账的意义是：产品本来
# 就支持用台账承载「跨很多章仍然有效」的设定，盲评不该把一个产品能力排除
# 在外，再拿它的缺失去扣文笔的分。
LEDGER_FACTS: list[dict] = [
    {
        "subject_type": "prop",
        "subject_name": "积木帆船",
        "predicate": "材质",
        "value": "塑料制的积木，给小孩子玩的那种",
        "valid_from_node": "xy-08",
        "evidence": "塑料制的积木。是给小孩子玩的积木。",
    },
    {
        "subject_type": "prop",
        "subject_name": "积木帆船",
        "predicate": "来历",
        "value": "原本是他拼好的；第八章被她不小心弄散过一次，他当着她的面重新拼好",
        "valid_from_node": "xy-08",
        "evidence": "崩溃了，掉了满地。“那是被我弄坏的。”",
    },
    {
        "subject_type": "prop",
        "subject_name": "积木帆船",
        "predicate": "所在位置",
        "value": "二楼那间除了积木什么都没有的空房间，地板上",
        "valid_from_node": "xy-08",
        "evidence": "二楼有间空房间。是个连书架，桌子，花瓶都没有的杀风景的房间。",
    },
]


def _seed(session, fixture_path: Path):
    """把 fixture 灌进临时库。

    与 `eval_agent_cases._seed_story` 的差别只有一处：`core` 不再用 summary
    顶替。那里之所以顶替，是旧 fixture 没有 core 字段；这里的 fixture 明确
    把 core 置成 None，因为「结束时状态变化」正是留出章要评的东西，填进
    提示词就等于给答案。
    """
    from app.models import Node, NodeRevision, Project

    raw = json.loads(fixture_path.read_text(encoding="utf-8"))
    project = Project(**raw["project"])
    session.add(project)
    session.flush()

    added: dict[str, Node] = {}
    for index, item in enumerate(raw["nodes"]):
        node = Node(
            id=item["id"],
            project_id=project.id,
            parent_id=item["parent_id"],
            title=item["title"],
            summary=item["summary"],
            core=item.get("core"),
            content=item.get("content") or "",
            writing_mode="human",
            status="selected",
            source="human",
            order_index=index,
        )
        session.add(node)
        session.flush()
        added[node.id] = node

    for item in raw["nodes"]:
        if item["parent_id"] is None:
            continue
        added[item["parent_id"]].selected_child_id = item["id"]

    for item in raw.get("revisions", []):
        session.add(
            NodeRevision(
                id=item["id"],
                node_id=item["node_id"],
                title=item["title"],
                summary=item["summary"],
                content=item["content"],
            )
        )
    session.commit()
    return project


def _seed_ledger(session, project_id: str, facts: list[dict]) -> int:
    """把指定的叙事事实补进台账。

    这是盲评里的**对照实验**，不是取巧：三版 A 稿都把「塑料制成的积木」
    写成了纸做/纸板/图纸，而上下文只有前 3 章全文，第八章正文里的材质根本
    没有注入。不区分「模型写不好」和「系统没给」，结论就会把后者也算成
    文笔问题。

    加了台账之后重跑一次，如果材质错误消失、其余毛病还在，说明问题在上下文
    覆盖度（P2 只注入最近 3 章 + 台账为空）；如果材质错误照样出现，说明问题
    在模型不肯用给定事实。两种结论对应完全不同的修法。
    """
    from app.models import NarrativeFact

    count = 0
    for item in facts:
        session.add(
            NarrativeFact(
                project_id=project_id,
                subject_type=item.get("subject_type", "prop"),
                subject_name=item["subject_name"],
                predicate=item["predicate"],
                value=item["value"],
                valid_from_node=item.get("valid_from_node"),
                confidence=item.get("confidence", "fact"),
                evidence=item.get("evidence"),
                source=item.get("source", "author"),
            )
        )
        count += 1
    session.commit()
    return count


def _block_summary(manifest: list[dict]) -> list[dict]:
    """只保留「装了什么」的摘要，用于报告上下文是否泄漏。"""
    rows = []
    for item in manifest:
        rows.append(
            {
                "id": item.get("id"),
                "label": item.get("label"),
                "priority": item.get("priority"),
                "included": item.get("included", True),
                "chars": item.get("chars"),
                "source": item.get("source"),
            }
        )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", default="A1", help="稿件代号，写进输出文件名")
    parser.add_argument("--instruction", default=DEFAULT_INSTRUCTION)
    parser.add_argument("--temperature", type=float, default=None)
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument(
        "--with-ledger",
        action="store_true",
        help=(
            "对照实验：补一条「积木是塑料制的」事实进台账再写。"
            "用于区分「模型写不好」与「上下文没给」。"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只装配上下文并打印，不调用模型",
    )
    args = parser.parse_args()

    os.environ["STORYWEAVER_AGENT_INLINE"] = "true"

    from app.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    if not args.dry_run and not settings.deepseek_api_key:
        raise SystemExit("未配置 STORYWEAVER_DEEPSEEK_API_KEY")

    import tempfile

    from sqlalchemy.orm import sessionmaker

    from app.db import create_engine_for, init_db
    from app.llm.context_pack import build_content_context
    from app.models import Node
    from app.path_service import compute_path_to_node

    raw = json.loads(args.fixture.read_text(encoding="utf-8"))
    target_id = raw["holdout"]["holdout_node_id"]

    temp_dir = tempfile.TemporaryDirectory(prefix="storyweaver-holdout-")
    path = Path(temp_dir.name) / "holdout.db"
    engine = create_engine_for(f"sqlite:///{path.as_posix()}")
    init_db(engine)
    factory = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )
    try:
        with factory() as session:
            project = _seed(session, args.fixture)
            if args.with_ledger:
                seeded = _seed_ledger(session, project.id, LEDGER_FACTS)
                print(f"台账对照实验：补入 {seeded} 条事实")
            node = session.get(Node, target_id)
            assert node is not None, "留出章节点不存在"
            active_path = compute_path_to_node(session, project, node)

            print(f"项目：{project.title}")
            print(f"目标：{node.title}（{len(node.content or '')} 字，应为 0）")
            print(f"路径长度：{len(active_path)}")
            print(f"指令：{args.instruction}")
            print()

            context = build_content_context(
                session=session,
                project=project,
                node=node,
                active_path=active_path,
                mode="generate",
                instruction=args.instruction,
            )
            blocks = _block_summary(context.manifest())
            print("=== 上下文清单 ===")
            for item in blocks:
                print(
                    f"  [P{item['priority']}] {item['label']}"
                    f"｜{item['chars']} 字｜included={item['included']}"
                )
            print()

            # 泄漏硬校验：留出章正文一个字都不能进上下文。
            answer = json.loads(
                (EVAL_DIR / "holdout_answer.json").read_text(encoding="utf-8")
            )["content"]
            joined = context.system + "\n" + context.user
            for probe in ["吧嗒吧嗒", "难道说", "一边擦着眼泪", "分解开来"]:
                if probe in joined:
                    raise SystemExit(
                        f"上下文泄漏：留出章原文片段「{probe}」出现在提示词里"
                    )
            print("泄漏校验：留出章独有短语 0 命中 ✓")
            print()

            if args.dry_run:
                print("=== system ===")
                print(context.system)
                print()
                print("=== user ===")
                print(context.user[:4000])
                return 0

            from app.services import content_generation

            started = datetime.now(timezone.utc)
            if args.temperature is not None:
                settings.content_temperature = args.temperature
            generated = content_generation.generate_once(
                project=project,
                session=session,
                endpoint="holdout:generate",
                system=context.system,
                user=context.user,
                mode="generate",
                retry_truncated=True,
            )
            elapsed = (datetime.now(timezone.utc) - started).total_seconds()

            DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
            out = DRAFTS_DIR / f"{args.label}.json"
            payload = {
                "label": args.label,
                "generated_at": started.isoformat(),
                "elapsed_seconds": round(elapsed, 1),
                "fixture": args.fixture.name,
                "holdout_node_id": target_id,
                "holdout_title": node.title,
                "instruction": args.instruction,
                "with_ledger": bool(args.with_ledger),
                "model": generated.meta.model,
                "temperature": generated.meta.temperature,
                "prompt_tokens": generated.meta.prompt_tokens,
                "completion_tokens": generated.meta.completion_tokens,
                "chars": len(generated.text),
                "content": generated.text,
                "context_blocks": blocks,
            }
            out.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            print(f"已写入 {out}")
            print(
                f"字数 {len(generated.text)}｜prompt {generated.meta.prompt_tokens}"
                f"｜completion {generated.meta.completion_tokens}"
                f"｜耗时 {elapsed:.1f}s"
            )
            print()
            print("=== A 稿全文 ===")
            print(generated.text)
        return 0
    finally:
        engine.dispose()
        try:
            temp_dir.cleanup()
        except PermissionError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())