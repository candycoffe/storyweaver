#!/usr/bin/env python
"""探针：产品真实的台账抽取，能不能把「跨章还要用」的设定抽出来。

## 为什么需要这个脚本

留出法第一轮跑出三版稿把「塑料制的积木」写成纸/木头/金属。加了台账事实的
B1 立刻写对。到这里有两种解释，修法完全不同：

1. **产品缺陷**：真实保存第八章时，抽取链路就没把材质写进台账。那么每个真实
   作者都会踩这个坑（道具材质、人物旧伤、地名），必须修抽取或修覆盖度。
2. **素材不真实**：真实使用里台账早就有这条事实，是我的 fixture 没带台账，
   所以 A 组失败是评测设置的问题，不是产品的问题。

B1 是我**手写**的台账，它只能证明「给了事实就能写对」，不能证明「产品会给」。
这个脚本补上那一环：按产品真实路径（`run_ledger_extraction`，与保存正文时
同一个函数）对每一章正文跑一次抽取，统计材质类事实是否被抽到、在哪一章抽到。

## 判据

只看能证伪的那一条：`积木帆船 / 材质`。如果它能被抽出，说明产品在第八章
保存时就会带上这条事实，A 组的失败是素材问题；如果抽不到，就是产品缺陷。

用法：
    cd backend && uv run python scripts/probe_ledger_coverage.py
    cd backend && uv run python scripts/probe_ledger_coverage.py --chapters 8 10
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

EVAL_DIR = BACKEND_ROOT / "tests" / "eval"
FIXTURE = EVAL_DIR / "story_fixture_xiangyang.json"
OUT_PATH = EVAL_DIR / "ledger_probe.json"

# 探针只关心「跨很多章仍然有效、且当前上下文没给」的那类事实。
# 只列能从原文明确判定的，不写推断项。
TARGETS: list[tuple[str, str, tuple[str, ...]]] = [
    ("prop", "积木帆船", ("塑料", "积木", "帆船")),
    ("prop", "风铃", ("风铃",)),
    ("character", "她", ("编号", "型号")),
    ("character", "他", ("正午", "死", "寿命")),
]


def _load_chapters() -> list[dict]:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    nodes = [
        item
        for item in data["nodes"]
        if (item.get("content") or "").strip()
    ]
    return nodes


def _summarize_existing(items: list[dict]) -> str:
    """近似产品里的 `existing_summary`：只给已抽到的条目，避免重复。

    真实产品从数据库读台账并渲染；这里直接拼已抽到的 JSON，语义等价——
    抽取提示词只用它来「避免重复、状态变化时复用 description」。
    """
    if not items:
        return ""
    lines = []
    for item in items:
        if item["kind"] == "fact":
            lines.append(
                f"- 事实｜{item['subject_name']}｜{item['predicate']}｜{item['value']}"
            )
        elif item["kind"] == "relation":
            lines.append(f"- 关系｜{item['a_name']}—{item['b_name']}")
        else:
            lines.append(f"- 伏笔｜{item['description']}")
    return "\n".join(lines)


def _flatten(parsed: dict) -> list[dict]:
    out: list[dict] = []
    for item in parsed.get("facts") or []:
        out.append({"kind": "fact", **item})
    for item in parsed.get("relations") or []:
        out.append({"kind": "relation", **item})
    for item in parsed.get("events") or []:
        out.append({"kind": "event", **item})
    return out


def _hits(entries: list[dict], subject_name: str, keywords: tuple[str, ...]) -> list[dict]:
    found = []
    for item in entries:
        if item["kind"] != "fact":
            continue
        if subject_name not in str(item.get("subject_name") or ""):
            continue
        blob = f"{item.get('predicate') or ''}{item.get('value') or ''}"
        if any(word in blob for word in keywords):
            found.append(item)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--chapters",
        type=int,
        nargs="*",
        default=None,
        help="只跑指定章节序号（默认全部）",
    )
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument(
        "--db",
        default="",
        help="临时 SQLite 路径；默认内存库。内存库只在单连接内有效，"
        "抽取的独立 session 会拿不到表，所以实跑请给文件路径",
    )
    args = parser.parse_args()

    from sqlalchemy.orm import sessionmaker

    from app.db import create_engine_for, init_db
    from app.llm.ledger_extraction import run_ledger_extraction

    nodes = _load_chapters()
    if args.chapters:
        wanted = {f"xy-{n:02d}" for n in args.chapters}
        nodes = [item for item in nodes if item["id"] in wanted]

    print(f"探针：{len(nodes)} 章｜目标事实 {[t[1] for t in TARGETS]}")
    print("=" * 66)

    # 必须建表：抽取每次尝试都会独立写 `llm_calls`，表不存在会直接失败。
    engine = create_engine_for(f"sqlite:///{args.db}" if args.db else "sqlite:///:memory:")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    # `llm_calls.project_id` 有外键；探针不能只写一个裸 id，否则记录失败会把
    # 真实的抽取结果一起丢掉（第一次跑就是这么误判成「产品缺陷」的）。
    from app.models import Project

    with factory() as session:
        if session.get(Project, "probe") is None:
            session.add(Project(id="probe", title="向阳之诗"))
            session.commit()

    accumulated: list[dict] = []
    report: list[dict] = []
    for node in nodes:
        existing = _summarize_existing(accumulated)
        try:
            outcome = run_ledger_extraction(
                project_id="probe",
                project_title="向阳之诗",
                node_title=node["title"],
                node_summary=node.get("summary") or "",
                text=node["content"],
                existing_summary=existing,
                strict=False,
                allow_empty=True,
                session_factory=factory,
            )
        except Exception as error:  # noqa: BLE001 - 探针要把失败也记下来
            print(f"[{node['id']}] 提取失败：{type(error).__name__}: {error}")
            report.append({"node": node["id"], "error": f"{type(error).__name__}: {error}"})
            continue

        entries = _flatten(outcome.parsed)
        accumulated.extend(entries)
        hits = {
            name: [h["value"] for h in _hits(entries, name, words)]
            for _kind, name, words in TARGETS
        }
        hit_names = [name for name, values in hits.items() if values]
        print(
            f"[{node['id']}] {node['title']}｜{outcome.attempts} 次｜"
            f"抽到 {len(entries)} 条｜命中 {hit_names or '—'}"
        )
        for name, values in hits.items():
            for value in values:
                print(f"        ✓ {name}: {value[:70]}")
        report.append(
            {
                "node": node["id"],
                "title": node["title"],
                "attempts": outcome.attempts,
                "count": len(entries),
                "hits": hits,
                # 保留原始条目：命中判据只能说明「按我的词没找到」，不能说明
                # 「没抽到」。没有原始条目就无法区分「确实没有」和「换了个说法」。
                "entries": entries,
            }
        )

    print("=" * 66)
    print("=== 结论：积木帆船/材质 在哪一章被抽到 ===")
    material_hits = [
        row
        for row in report
        if row.get("hits", {}).get("积木帆船")
    ]
    if material_hits:
        for row in material_hits:
            print(f"  {row['node']} {row['title']}: {row['hits']['积木帆船'][0][:60]}")
        print("  → 产品真实抽取能带上这条事实；A 组失败属于素材没带台账")
    else:
        print("  → 全文都没抽到材质；这是产品缺陷，不是素材问题")

    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n明细已写入 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())