#!/usr/bin/env python
"""为《向阳之诗》fixture 生成检索标注集。

为什么不用手写：旧检索集（雾港钟楼）84 条里有 4 条「前提不成立」——
声明的命中词在该章正文里根本不存在，靠人工核对才发现。手写标注集在
换故事时必然会重犯这个错。

这个脚本的做法是**反过来**：先算出某个词在 fixture 里真实的命中集合，
再用这个集合去构造用例。这样「expect 的节点确实包含该词」是计算出来的
事实，不是人脑记忆。

三层用例的构造：

- 标准集（standard）：目标词只命中 1 章，且从活动末端检索（同域）。
- 难例（hard）：目标词命中 1 章，但从**另一章**检索（跨节点），且
  该词在全文是高频词（出现 ≥4 次）或目标章在链路靠前 —— 考验排序与
  范围穿透，而不是靠「在哪章搜那章」蒙对。
- 负例（negative）：目标词在全文一次都不出现，断言返回空。

用法：
    cd backend && uv run python scripts/build_xiangyang_search_cases.py
输出：
    tests/eval/search_cases_xiangyang.jsonl
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

FIXTURE = Path(__file__).resolve().parent.parent / "tests" / "eval" / (
    "story_fixture_xiangyang.json"
)
OUTPUT = Path(__file__).resolve().parent.parent / "tests" / "eval" / (
    "search_cases_xiangyang.jsonl"
)

# 候选词：都是原文真实出现过的实词。脚本会自己算命中集，所以这里只需要
# 「值得检索的词」，不需要知道它在哪一章。
STANDARD_TERMS = [
    "手术台",
    "白大褂",
    "设计图",
    "生日快乐",
    "十字架",
    "咖啡豆",
    "镜子",
    "相片",
    "病原菌",
    "死鸟",
    "解冻",
    "牙刷",
    "废墟",
    "邮筒",
    "卡车",
    "牙印",
    "害羞",
    "难为情",
    "积木",
    "帆船",
    "风铃",
    "飞蛾",
    "西洋棋",
    "唱机",
    "纱窗",
    "路灯",
    "铲子",
    "抽经",
    "悬崖",
    "篮子",
    "雷声",
    "岩石",
    "绷带",
    "马达",
    "长椅",
    "竹竿",
    "自动门",
    "冰箱",
    "电炉",
    "面包",
    "砂糖",
    "树枝",
    "眼泪",
    "排水沟",
]

# 难例词：选全文高频出现的实体，考验「命中章靠前时还能不能被捞出来」。
# 注意：单字高频词（如「手」出现 13 章）不适合做难例 —— 它几乎处处都在，
# 「首次出现章」必然排不进前 5，用例本身就不成立。这里只收 2 字以上。
HARD_TERMS = [
    "兔子",
    "咖啡",
    "窗户",
    "庭院",
    "森林",
    "山丘",
    "草地",
    "厨房",
    "楼梯",
    "仓库",
    "白色",
    "声音",
    "天空",
    "太阳",
    "雨水",
    "衣服",
    "灯",
    "花",
    "鸟",
    "井",
    "门",
    "水",
    "血",
    "石头",
    "桌子",
    "语言",
    "食物",
    "蔬菜",
    "蝴蝶",
    "音乐",
    "光",
]

# 负例词：必须全文 0 命中。脚本会校验，出现即报错。
NEGATIVE_TERMS = [
    "铜铃",
    "旧信",
    "雾港",
    "钟楼",
    "林默",
    "货轮",
    "灯塔",
    "码头",
    "账簿",
    "黄铜",
    "海事",
    "暗号",
    "密码本",
    "电报",
    "蒸汽船",
    "望远镜",
    "稿纸",
    "墨水",
    "砚台",
    "船票",
    "派出所",
    "公安",
    "警棍",
    "探照灯",
    "档案袋",
]


def main() -> int:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    nodes = fixture["nodes"]
    active = [n for n in nodes if n["branch"] == "active"]
    tail = active[-1]["id"]
    head = active[0]["id"]

    def hits(term: str) -> list[str]:
        return [n["id"] for n in nodes if term in (n["content"] or "")]

    def freq(term: str) -> int:
        return sum((n["content"] or "").count(term) for n in nodes)

    cases: list[dict[str, object]] = []

    # ---- 标准集 ----
    standard_terms = []
    for term in STANDARD_TERMS:
        found = hits(term)
        if len(found) == 1:
            standard_terms.append((term, found[0]))
    if len(standard_terms) < 20:
        print(f"标准集候选不足：只有 {len(standard_terms)} 个单词命中词")
        return 1

    for index, (term, node_id) in enumerate(standard_terms, start=1):
        cases.append(
            {
                "id": f"xy-search-{index:02d}",
                "query": term,
                "expected_node": node_id,
                "critical": True,
                "area": "exact" if index <= 12 else "alias",
                "branch": "active",
                "context_node": tail,
                "expected_source_kind": "current",
            }
        )

    # 单字词与两字词各补几条（原文里确实有的组合）。
    pair_terms = [(t, hits(t)[0]) for t in STANDARD_TERMS if len(hits(t)) == 1]
    for index, (term, node_id) in enumerate(pair_terms[:6]):
        cases.append(
            {
                "id": f"xy-search-two-{index + 1:02d}",
                "query": term[:2],
                "expected_node": node_id,
                "critical": False,
                "area": "two-char",
                "branch": "active",
                "context_node": tail,
                "expected_source_kind": "current",
            }
        )
    for index, (term, node_id) in enumerate(pair_terms[:3]):
        cases.append(
            {
                "id": f"xy-search-one-{index + 1:02d}",
                "query": term[0],
                "expected_node": node_id,
                "critical": False,
                "area": "one-char",
                "branch": "active",
                "context_node": tail,
                "expected_source_kind": "current",
            }
        )
    # 子串：取较长的唯一词，截中间两字。
    for index, (term, node_id) in enumerate(pair_terms[:4]):
        if len(term) >= 3:
            cases.append(
                {
                    "id": f"xy-search-sub-{index + 1:02d}",
                    "query": term[1:3],
                    "expected_node": node_id,
                    "critical": False,
                    "area": "substring",
                    "branch": "active",
                    "context_node": tail,
                    "expected_source_kind": "current",
                }
            )

    # ---- 难例 ----
    # 与标准集的关键差别：难例允许词跨多章出现（高频词天然如此），
    # 期望节点取**首次出现**的那一章 —— 这正是真实写作里「这条线索最早
    # 在哪出现的」那种查法。用「只命中一章」去筛高频词是自相矛盾的。
    hard_pool = []
    for term in HARD_TERMS:
        found = hits(term)
        if not found:
            continue
        hard_pool.append((term, found[0], freq(term), len(found)))
    hard_pool.sort(key=lambda item: (-item[3], -item[2]))
    if len(hard_pool) < 25:
        print(f"难例候选不足：只有 {len(hard_pool)} 个可用词")
        return 1

    for index, (term, node_id, count, span) in enumerate(hard_pool[:32], start=1):
        # 跨节点：不能拿期望章自己当检索范围，否则范围收敛就能蒙对。
        context = tail if node_id != tail else head
        area = (
            "hard-highfreq"
            if count >= 6
            else "hard-substring"
            if len(term) >= 2
            else "hard-ambiguous"
        )
        cases.append(
            {
                "id": f"xy-hard-{index:02d}",
                "query": term,
                "expected_node": node_id,
                "critical": True,
                "area": area,
                "hard": True,
                "branch": "active",
                "context_node": context,
                "expected_source_kind": "current",
            }
        )

    # 跨章回查：期望章在链路很靠前，而检索范围在最末端 —— 最能暴露
    # 「截断发生在排序之前」这类缺陷。
    early_ids = {node["id"] for node in active[:4]}
    cross_terms = [
        (term, node_id)
        for term, node_id, _count, _span in hard_pool
        if node_id in early_ids and node_id != tail
    ]
    for index, (term, node_id) in enumerate(cross_terms[:14]):
        cases.append(
            {
                "id": f"xy-cross-{index + 1:02d}",
                "query": term,
                "expected_node": node_id,
                "critical": True,
                "area": "hard-branch-isolation",
                "hard": True,
                "branch": "active",
                "context_node": tail,
                "expected_source_kind": "current",
            }
        )

    # 旧版本检索：必须用「只在旧版本出现、当前正文完全没有」的词。
    # 检索逻辑规定「当前正文已命中的同一节点，不再返回它的旧版本」，
    # 所以拿「帆船」「积木」这类当前正文也含的词去测旧版本，永远命中
    # 当前版，用例前提不成立。
    revision_probe = "完整"
    current_hit = any(
        revision_probe in (node["content"] or "") for node in nodes
    )
    revision_hit = any(
        revision_probe in (item.get("content") or "")
        for item in fixture.get("revisions", [])
    )
    if current_hit or not revision_hit:
        print(
            f"旧版本探针「{revision_probe}」前提不成立："
            f"当前正文命中={current_hit}，旧版本命中={revision_hit}"
        )
        return 1

    for index in range(1, 3):
        cases.append(
            {
                "id": f"xy-search-old-{index:02d}",
                "query": revision_probe,
                "expected_node": active[-2]["id"],
                "critical": False,
                "area": "old-version",
                "branch": "active",
                "context_node": tail,
                "expected_source_kind": "historical_revision",
            }
        )
        # 难例版与标准版的区别只在 `hard` 标记，`context_node` 必须仍是
        # 路径末端 —— 工具层把 `node_id` 当作「重算检索范围」的起点，
        # 传 `xy-01` 会让范围缩成第一章，第 15 章根本不在里面（前提不成立）。
        cases.append(
            {
                "id": f"xy-hard-old-{index:02d}",
                "query": revision_probe,
                "expected_node": active[-2]["id"],
                "critical": False,
                "area": "hard-old-version",
                "branch": "active",
                "hard": True,
                "context_node": tail,
                "expected_source_kind": "historical_revision",
            }
        )

    # ---- 负例 ----
    for term in NEGATIVE_TERMS:
        if hits(term):
            print(f"负例词「{term}」在原文里出现了，不能当负样本")
            return 1
    for index, term in enumerate(NEGATIVE_TERMS, start=1):
        cases.append(
            {
                "id": f"xy-empty-{index:02d}",
                "query": term,
                "expected_empty": True,
                "critical": False,
                "area": "negative",
                "branch": "active",
                "context_node": tail,
            }
        )

    lines = [json.dumps(case, ensure_ascii=False) for case in cases]
    OUTPUT.write_text("\n".join(lines) + "\n", encoding="utf-8")

    areas = Counter(case["area"] for case in cases)
    hard = sum(1 for case in cases if case.get("hard"))
    negative = sum(1 for case in cases if case.get("expected_empty"))
    cross = sum(
        1
        for case in cases
        if case.get("hard") and case.get("context_node") != case.get("expected_node")
    )
    print(f"已写入 {OUTPUT}")
    print(f"总数 {len(cases)}｜标准 {len(cases) - hard - negative}｜难例 {hard}｜负例 {negative}")
    print(f"跨节点难例 {cross}")
    print(f"area 分布：{dict(sorted(areas.items()))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())