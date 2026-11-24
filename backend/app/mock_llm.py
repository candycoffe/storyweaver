"""W1 假数据：mock 候选生成器（决策 D1）。

真正的 LLM 调用属于 W2；W1 只需要「点生成分支能看到 3–5 个候选」，
所以这里用固定模板按顺序轮换，不联网、不确定、可重复。

W2 接入真实 provider 时，只要输出同样的 `{title, summary, core}` 结构，
路由与前端无需改动。
"""

from __future__ import annotations

from typing import TypedDict


class CandidateDraft(TypedDict):
    """一个候选分支的最小字段（对应 `nodes` 表可写列）。"""

    title: str
    summary: str
    core: str


# 模板保持「剧情作用」导向，不引入具体人名，避免和故事圣经冲突。
CANDIDATE_TEMPLATES: tuple[CandidateDraft, ...] = (
    {
        "title": "意外来客",
        "summary": "一个不速之客在打烊前出现，带来一条不该传到他耳中的消息。",
        "core": "用外部变量打破主角的封闭状态。",
    },
    {
        "title": "旧物回声",
        "summary": "一件被收在柜底的旧物重新出现，牵出主角回避多年的往事。",
        "core": "用过去埋下情感张力。",
    },
    {
        "title": "信任裂痕",
        "summary": "主角最信任的人隐瞒了关键信息，两人之间第一次出现沉默。",
        "core": "把关系线变成冲突来源。",
    },
    {
        "title": "代价初现",
        "summary": "上一节点留下的小麻烦开始发酵，主角发现自己付不起这个代价。",
        "core": "让选择产生具体后果。",
    },
    {
        "title": "深夜邀约",
        "summary": "有人在深夜提出一个诱人却危险的约定，主角必须在明早前答复。",
        "core": "给出一个看似捷径的岔路口。",
    },
    {
        "title": "错误的线索",
        "summary": "主角循着线索追下去，却在一处熟悉的场景前意识到方向错了。",
        "core": "制造一次可控的挫折。",
    },
)


def generate_candidates(
    *,
    existing_titles: set[str],
    count: int,
) -> list[CandidateDraft]:
    """按 `count` 返回互不重复、也不与同级已有标题重复的候选草稿。

    超过模板数量时用「（变体 N）」后缀补足，保证任何输入都能返回
    `count` 个；顺序轮换由 `existing_titles` 的大小决定，模拟「换一批」。
    """
    if count < 1:
        return []

    offset = len(existing_titles) % len(CANDIDATE_TEMPLATES)
    drafts: list[CandidateDraft] = []
    used = set(existing_titles)

    index = 0
    while len(drafts) < count and index < len(CANDIDATE_TEMPLATES):
        template = CANDIDATE_TEMPLATES[(offset + index) % len(CANDIDATE_TEMPLATES)]
        index += 1
        if template["title"] in used:
            continue
        used.add(template["title"])
        drafts.append(template.copy())

    suffix = 2
    while len(drafts) < count:
        template = CANDIDATE_TEMPLATES[(offset + index) % len(CANDIDATE_TEMPLATES)]
        index += 1
        title = f"{template['title']}（变体 {suffix}）"
        if title in used:
            suffix += 1
            continue
        used.add(title)
        drafts.append({**template, "title": title})

    return drafts