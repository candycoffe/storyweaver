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


def _seed_ledger_from_history(session, project_id: str, history_path: Path) -> dict[str, int]:
    """把「真实历史台账」灌进临时库。

    与 `_seed_ledger`（手写三条事实）的区别很重要：

    - `_seed_ledger` 是**对照实验**，代表「如果台账写得更规范会怎样」；
    - 本函数代表**真实产品状态**——每章保存后都会跑一次抽取，作者写到第十章时
      台账里就有前九章的全部条目。

    第一轮 A 组跑在**空台账**上，那不是真实使用状态。要判断「产品够不够用」，
    必须在这份台账上跑。

    台账来自 `scripts/build_ledger_history.py`，字段从数据库导出（含
    `valid_from_node`），所以 `collect_valid` 能按当前节点正确裁剪。
    """
    from app.models import CharacterRelation, NarrativeEvent, NarrativeFact

    raw = json.loads(history_path.read_text(encoding="utf-8"))
    counts = {"facts": 0, "relations": 0, "events": 0}

    for item in raw.get("facts") or []:
        session.add(
            NarrativeFact(
                project_id=project_id,
                subject_type=item["subject_type"],
                subject_name=item["subject_name"],
                predicate=item["predicate"],
                value=item["value"],
                confidence=item.get("confidence") or "fact",
                evidence=item.get("evidence"),
                valid_from_node=item.get("valid_from_node"),
                valid_to_node=item.get("valid_to_node"),
                status=item.get("status") or "active",
                source=item.get("source") or "confirmed_text",
            )
        )
        counts["facts"] += 1

    for item in raw.get("relations") or []:
        session.add(
            CharacterRelation(
                project_id=project_id,
                a_name=item["a_name"],
                b_name=item["b_name"],
                surface=item.get("surface"),
                true_relation=item.get("true_relation"),
                known_by_json=item.get("known_by_json"),
                facade=int(item.get("facade") or 0),
                evidence=item.get("evidence"),
                valid_from_node=item.get("valid_from_node"),
                valid_to_node=item.get("valid_to_node"),
                status=item.get("status") or "active",
            )
        )
        counts["relations"] += 1

    for item in raw.get("events") or []:
        # 只灌「还没回收」的事件：已回收的不该再进上下文，灌进去反而会让
        # 模型以为伏笔还没兑现。
        if (item.get("state") or "planned") == "recovered":
            continue
        session.add(
            NarrativeEvent(
                project_id=project_id,
                kind=item["kind"],
                description=item["description"],
                keywords_json=item.get("keywords_json"),
                related_json=item.get("related_json"),
                state=item.get("state") or "planned",
                planted_node=item.get("planted_node"),
                planned_reveal_node=item.get("planned_reveal_node"),
            )
        )
        counts["events"] += 1

    session.commit()
    return counts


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
            "对照实验：补三条手写的「积木是塑料制」类事实再写。"
            "注意这不是真实产品状态，真实状态请用 --ledger-history。"
        ),
    )
    parser.add_argument(
        "--ledger-history",
        type=Path,
        default=None,
        help=(
            "真实历史台账（scripts/build_ledger_history.py 生成）。"
            "指定后按「作者逐章保存过」的状态灌库——这才是真实的写作用法。"
        ),
    )
    parser.add_argument(
        "--style-profile",
        type=Path,
        default=None,
        help=(
            "文风卡 JSON（v2 profile 或旧版 writing_style 结构）。"
            "盲评第一轮没给文风卡，合同只有 64 字——这一项用来补上。"
        ),
    )
    parser.add_argument(
        "--seed-summaries",
        action="store_true",
        help=(
            "先给前文各章生成章节摘要（真实模型调用），再装配。"
            "不指定时 chapter_summaries 块是空的——v1.19 的摘要进装配就吃不到。"
        ),
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="生成后跑确定性体检与台账冲突检查，结果写进 JSON（不改稿）",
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
            if args.style_profile is not None:
                # 盲评第一轮漏了文风卡：合同只有 64 字，文风必然漂。
                style_payload = json.loads(
                    args.style_profile.read_text(encoding="utf-8")
                )
                project.writing_style_json = json.dumps(
                    style_payload, ensure_ascii=False
                )
                session.commit()
                print(f"文风卡：已注入 {args.style_profile.name}")
            ledger_info: dict[str, int] | None = None
            if args.with_ledger:
                seeded = _seed_ledger(session, project.id, LEDGER_FACTS)
                ledger_info = {"handwritten": seeded}
                print(f"台账对照实验：补入 {seeded} 条事实")
            if args.ledger_history is not None:
                ledger_info = _seed_ledger_from_history(
                    session, project.id, args.ledger_history
                )
                print(
                    "真实历史台账："
                    f"事实 {ledger_info['facts']}｜关系 {ledger_info['relations']}"
                    f"｜未回收事件 {ledger_info['events']}"
                )
            node = session.get(Node, target_id)
            assert node is not None, "留出章节点不存在"
            active_path = compute_path_to_node(session, project, node)

            summary_info: dict[str, int] | None = None
            if args.seed_summaries:
                # 摘要必须在装配之前落库，否则 chapter_summaries 块是空的。
                from app.services import summaries as summary_service

                seeded = 0
                for item in active_path:
                    if item.id == node.id:
                        continue
                    if len((item.content or "").strip()) < (
                        summary_service.MIN_CONTENT_CHARS
                    ):
                        continue
                    if summary_service.latest_summary(session, item.id) is not None:
                        continue
                    summary_service.generate_for_node(session, project, item)
                    seeded += 1
                summary_info = {"chapters": seeded}
                print(f"章节摘要：生成 {seeded} 条（装配时可用）")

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

            audit_info = None
            if args.audit:
                # 只记录、不改稿：产品里的质量门禁会重写，评测里不能重写，
                # 否则「模型第一版写错多少」就看不见了。
                from app.services import content_review

                check = content_review.check_once(
                    session=session,
                    project=project,
                    node=node,
                    active_path=active_path,
                    text=generated.text,
                    include_warnings=True,
                )
                audit_info = {
                    "audit": check.audit,
                    "conflicts": [
                        {
                            "code": getattr(item, "code", ""),
                            "severity": getattr(item, "severity", ""),
                            "message": getattr(item, "message", ""),
                        }
                        for item in check.conflicts
                    ],
                }
                print(f"体检：{len(check.conflicts)} 条冲突（只记录，不改稿）")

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
                "ledger_history": (
                    args.ledger_history.name if args.ledger_history else None
                ),
                "ledger_counts": ledger_info,
                "model": generated.meta.model,
                "temperature": generated.meta.temperature,
                "prompt_tokens": generated.meta.prompt_tokens,
                "completion_tokens": generated.meta.completion_tokens,
                "chars": len(generated.text),
                "content": generated.text,
                "context_blocks": blocks,
                # 这一轮补的三样：文风卡、章节摘要、目标篇幅；下一轮报告要能
                # 从 JSON 里直接看出「这次到底给了什么输入」。
                "style_profile": (
                    args.style_profile.name if args.style_profile else None
                ),
                "summaries": summary_info,
                "length_target": (
                    list(context.length_target) if context.length_target else None
                ),
                "audit": audit_info,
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