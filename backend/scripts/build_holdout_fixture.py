#!/usr/bin/env python
"""从主 fixture 派生一份「留出法」fixture：把某一章真正留空。

为什么需要单独一份，而不是改主 fixture：

`story_fixture_xiangyang.json` 是 20 例 Agent 评测的材料，那些结论（20/20）
已经写进 HANDOFF 与 CLAUDE.md。如果为了盲评把它的第 15 章正文清空，主评测
的上下文就变了，旧结论无法复现。留出法是另一件事，用另一份材料。

原实现有三个问题，这里一并修掉：

1. **留出章没留空**。文档写「留出 xy-15」，但主 fixture 的 xy-15 正文是满的
   （517 字），空的是挂在 xy-16 上的 `revision-xy-held-out`——而 xy-16 节点
   正文也是满的（2133 字）。没有任何一处真正空着。
2. **答案在 core 里**。`core` 写「发现自己也能创造——用重复他做过的事的
   方式」，这一句话就是本章的全部结论。就算正文清空，Agent 也只是把结论
   展开成散文。
3. **summary 就是情节梗概**。原文 summary「二楼看着散掉的帆船，她照他当时
   的顺序重拼起来」把「散落 → 照顺序 → 重拼成功」整条因果都说了。

修法：留出章只给**情境**（她在哪、看见了什么），不给**结果**（拼没拼成、
情绪落点、状态变化）。前 14 章原样保留，它们才是 Agent 应得的合法前情。

用法：
    cd backend && uv run python scripts/build_holdout_fixture.py
输出：
    tests/eval/story_fixture_holdout.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = BACKEND_ROOT / "tests" / "eval"
SOURCE = EVAL_DIR / "story_fixture_xiangyang.json"
OUTPUT = EVAL_DIR / "story_fixture_holdout.json"

# 留出章：第十五章 重拼帆船（原文 517 字）。
HOLDOUT_NODE_ID = "xy-15"

# 留出章只保留这几项，其余一律清空。
#
# `summary` 与 `event` 都只写「可观察到的情境」，不写她做了什么决定、有没有
# 成功、心情如何——那三件事是本轮要评的东西，写进提示词就变成答案。
# `core` 必须为空：它在本项目里的语义是「本节点结束时的状态变化」，而状态
# 变化正是留出章最不该提前给出的信息。
HOLDOUT_SUMMARY = "他睡着之后，她一个人上到二楼那间放积木的房间"
HOLDOUT_EVENT = "二楼地板上是散落的红色积木帆船"


def build(source: Path, output: Path, node_id: str) -> dict[str, object]:
    data = json.loads(source.read_text(encoding="utf-8"))

    original = None
    for node in data["nodes"]:
        if node["id"] == node_id:
            original = node
            break
    if original is None:
        raise SystemExit(f"主 fixture 里找不到节点 {node_id}")

    held_out_content = original.get("content") or ""
    if not held_out_content.strip():
        raise SystemExit(
            f"{node_id} 在主 fixture 里已经是空的；留出法没有可留出的正文。"
        )

    # 砍掉留出章之后的全部章节。
    #
    # 留出法的前提是「作者当时只写到这里」。若第十六章还留在树里，Agent 可以
    # 用 read_source(node_id="xy-16") 直接翻到答案之后的情节——`_context_node`
    # 只校验节点属于本项目，不校验它在不在目标路径上。留出章之后的内容必须
    # 在数据层面不存在，而不是靠提示词约束。
    order = [item["id"] for item in data["nodes"]]
    holdout_index = order.index(node_id)
    future_ids = set(order[holdout_index + 1 :])
    data["nodes"] = data["nodes"][: holdout_index + 1]

    # 逐节点改写：只有留出章被清空，其余原样。
    for node in data["nodes"]:
        if node["id"] != node_id:
            continue
        node["summary"] = HOLDOUT_SUMMARY
        node["event"] = HOLDOUT_EVENT
        node["core"] = None
        node["content"] = ""

    # 留出章的旧版本也要清掉：`revision-xy-15-v1` 写的是「帆船还是完整的一艘」，
    # 虽然只有 38 字，但它属于同一章的另一种写法，检索会把它当历史版本命中。
    # 留出章之后的版本同理——它们描述的是尚未发生的事。
    data["revisions"] = [
        item
        for item in data.get("revisions", [])
        if item["node_id"] != node_id and item["node_id"] not in future_ids
    ]

    # 项目活动节点必须是留出章，这样「续写当前章」就是续写第十五章。
    data["project"]["active_node_id"] = node_id

    metadata = {
        "holdout_node_id": node_id,
        "holdout_title": original.get("title"),
        "holdout_chars": len(held_out_content),
        "removed_future_nodes": sorted(future_ids),
        "source_fixture": source.name,
        "note": (
            "留出法专用：该节点正文已清空，core 置空，summary 只保留情境；"
            "其后章节已从树中删除。答案正文在 tests/eval/holdout_answer.json，"
            "评分前不得进入上下文。"
        ),
    }
    data["holdout"] = metadata

    output.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "metadata": metadata,
        "answer": held_out_content,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--node", default=HOLDOUT_NODE_ID)
    args = parser.parse_args()

    result = build(args.source, args.output, args.node)
    metadata = result["metadata"]
    answer: str = result["answer"]

    # 答案单独存一份，只给评分者看。它不放进 fixture，避免任何上下文装配
    # 路径（检索、摘要、历史版本）意外读到它。
    answer_path = args.output.with_name("holdout_answer.json")
    answer_path.write_text(
        json.dumps(
            {
                "node_id": metadata["holdout_node_id"],
                "title": metadata["holdout_title"],
                "chars": len(answer),
                "content": answer,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print(f"已写入 {args.output}")
    print(f"留出章：{metadata['holdout_node_id']} {metadata['holdout_title']}")
    print(f"留出正文字数：{metadata['holdout_chars']}（已清空）")
    print(f"答案另存：{answer_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())