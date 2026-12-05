#!/usr/bin/env python
"""按产品真实链路，把《向阳之诗》前 14 章逐章抽取成一份「历史台账」。

## 为什么需要这个

留出法第一轮（A1/A2/A3）三版都把「塑料制的积木」写成纸/木头/金属，只有手工
塞了台账的 B1 写对。当时我据此判断「这是上下文覆盖度缺陷」。这个判断需要用
产品真实行为验证，而不是用手写的台账自证。

验证方法是把每章正文按真实链路过一遍抽取（`run_ledger_extraction` 与保存正文
时同一个函数），再用 `ledger.apply_extraction` 落库——与真实作者逐章保存后
得到的状态一致。跑出来的结果是：

- 第八章把材质归档成 `fact｜二楼空房间｜layout｜只有地板上的塑料积木`，
  **不是** `prop｜积木帆船｜材质`；
- 也就是说产品确实抽到了，「材质」只是换了主体和谓词。

因此 `--with-ledger` 里那三条手写事实**不代表产品会给什么**，它代表「如果
台账写得更规范会怎样」。两者是不同的实验，不能混为一谈。

## 产物

`tests/eval/ledger_history.json`：按章节累积的真实抽取结果，含 facts /
relations / events 三类，字段与 `apply_extraction` 接受的形状一致。留出脚本
用它灌库，就能在「真实历史」上重跑 A 稿，而不是在空台账上跑。

用法：
    cd backend && uv run python scripts/build_ledger_history.py
    cd backend && uv run python scripts/build_ledger_history.py --chapters 14
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

EVAL_DIR = BACKEND_ROOT / "tests" / "eval"
FIXTURE = EVAL_DIR / "story_fixture_xiangyang.json"
OUT_PATH = EVAL_DIR / "ledger_history.json"


def _chapters() -> list[dict]:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return [
        item for item in data["nodes"] if (item.get("content") or "").strip()
    ]


def _existing_summary(state: dict[str, list[dict]]) -> str:
    """按真实产品口径拼「已有台账」，让抽取可以避免重复与推进状态。"""
    lines: list[str] = []
    for item in state["facts"]:
        lines.append(
            f"- 事实｜{item.get('subject_type')}｜{item.get('subject_name')}"
            f"｜{item.get('predicate')}｜{item.get('value')}"
        )
    for item in state["relations"]:
        lines.append(f"- 关系｜{item.get('a_name')}—{item.get('b_name')}")
    for item in state["events"]:
        lines.append(f"- {item.get('kind')}｜{item.get('description')}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--chapters",
        type=int,
        default=14,
        help="抽到第几章为止（默认 14，即留出章之前）",
    )
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument(
        "--db",
        default="",
        help="临时库路径；默认由脚本在系统临时目录自建，跑完即删",
    )
    args = parser.parse_args()

    from sqlalchemy.orm import sessionmaker

    from app.db import create_engine_for, init_db
    from app.llm.ledger_extraction import run_ledger_extraction
    from app.models import Node, Project
    from app.services import ledger

    # 不复用外部路径：上一次中断会留下 `projects.id` 冲突，让整个脚本变成
    # 「跑第二次就失败」。脚本自己保证干净起步，跑完（含异常）删掉。
    temp_dir = tempfile.TemporaryDirectory(prefix="storyweaver-ledger-history-")
    db_path = Path(args.db) if args.db else Path(temp_dir.name) / "history.db"
    engine = create_engine_for(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    # 抽取要落库，就必须有真实的 project / node 行（外键）。这里按 fixture 建
    # 一个最小项目，只为了让 `apply_extraction` 能写 `valid_from_node`。
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    with factory() as session:
        session.add(Project(id="probe", title="向阳之诗"))
        session.flush()
        for index, item in enumerate(data["nodes"]):
            session.add(
                Node(
                    id=item["id"],
                    project_id="probe",
                    parent_id=item.get("parent_id"),
                    title=item["title"],
                    summary=item.get("summary") or "",
                    content=item.get("content") or "",
                    writing_mode="human",
                    status="selected",
                    source="human",
                    order_index=index,
                )
            )
        session.commit()

    state: dict[str, list[dict]] = {"facts": [], "relations": [], "events": []}
    per_chapter: list[dict] = []

    for node in _chapters()[: args.chapters]:
        try:
            outcome = run_ledger_extraction(
                project_id="probe",
                project_title="向阳之诗",
                node_title=node["title"],
                node_summary=node.get("summary") or "",
                text=node["content"],
                existing_summary=_existing_summary(state),
                strict=False,
                allow_empty=True,
                session_factory=factory,
            )
        except Exception as error:  # noqa: BLE001
            print(f"[{node['id']}] 抽取失败：{type(error).__name__}: {error}")
            per_chapter.append({"node": node["id"], "error": str(error)})
            continue

        parsed = outcome.parsed
        with factory() as session:
            project = session.get(Project, "probe")
            db_node = session.get(Node, node["id"])
            counts = ledger.apply_extraction(
                session, project, db_node, parsed, source="confirmed_text"
            )
            session.commit()

        for kind in ("facts", "relations", "events"):
            state[kind].extend(parsed.get(kind) or [])
        print(
            f"[{node['id']}] {node['title']}｜{outcome.attempts} 次｜"
            f"事实+{counts['facts']['created']} 关系+{counts['relations']['created']}"
            f" 事件+{counts['events']['created']}"
        )
        per_chapter.append(
            {"node": node["id"], "title": node["title"], "counts": counts}
        )

    # 关键：必须从**数据库**导出，不能用抽取结果的 `parsed`。
    #
    # `parsed` 里没有 `valid_from_node`——那个字段是 `write_fact` / `write_relation`
    # 落库时按当前节点补的。用 `parsed` 导出会让 144 条事实全部丢时效，灌回
    # 留出库时要么全章都有效、要么全无效，等于把「哪一章确立的」这个信息抹掉。
    from app.models import CharacterRelation, NarrativeEvent, NarrativeFact

    with factory() as session:
        facts = [
            {
                "subject_type": item.subject_type,
                "subject_name": item.subject_name,
                "predicate": item.predicate,
                "value": item.value,
                "confidence": item.confidence,
                "evidence": item.evidence,
                "valid_from_node": item.valid_from_node,
                "valid_to_node": item.valid_to_node,
                "status": item.status,
                "source": item.source,
            }
            for item in session.query(NarrativeFact)
            .filter(NarrativeFact.project_id == "probe")
            .all()
        ]
        relations = [
            {
                "a_name": item.a_name,
                "b_name": item.b_name,
                "surface": item.surface,
                "true_relation": item.true_relation,
                "known_by_json": item.known_by_json,
                "facade": item.facade,
                "evidence": item.evidence,
                "valid_from_node": item.valid_from_node,
                "valid_to_node": item.valid_to_node,
                "status": item.status,
            }
            for item in session.query(CharacterRelation)
            .filter(CharacterRelation.project_id == "probe")
            .all()
        ]
        events = [
            {
                "kind": item.kind,
                "description": item.description,
                "keywords_json": item.keywords_json,
                "related_json": item.related_json,
                "state": item.state,
                "planted_node": item.planted_node,
                "planned_reveal_node": item.planned_reveal_node,
                "recovered_node": item.recovered_node,
            }
            for item in session.query(NarrativeEvent)
            .filter(NarrativeEvent.project_id == "probe")
            .all()
        ]

    payload = {
        "note": (
            "按产品真实抽取链路逐章累积的台账；供留出脚本在「真实历史」上重跑。"
            "由 scripts/build_ledger_history.py 从数据库导出（不是抽取原文），"
            "所以 valid_from_node / valid_to_node / status 都带着。不要手改。"
        ),
        "chapters": args.chapters,
        "source_fixture": FIXTURE.name,
        "per_chapter": per_chapter,
        "facts": facts,
        "relations": relations,
        "events": events,
    }
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=" * 66)
    print(
        f"合计：事实 {len(facts)}｜关系 {len(relations)}｜事件 {len(events)}"
    )
    dated = sum(1 for item in facts if item["valid_from_node"])
    print(f"带 valid_from_node 的事实：{dated}/{len(facts)}")
    blob = json.dumps(facts, ensure_ascii=False)
    print("材质自查：", "含「塑料」" if "塑料" in blob else "不含「塑料」")
    for item in facts:
        if "塑料" in json.dumps(item, ensure_ascii=False):
            print(
                f"  → {item['subject_name']}｜{item['predicate']}｜{item['value']}"
                f"（from {item['valid_from_node']}）"
            )
    print(f"\n已写入 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())