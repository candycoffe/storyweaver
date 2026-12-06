"""灵感花园的提示词（方案 §3.2）：把零散点子变成 2–4 个不同方向的故事前提。

只出候选、不写成稿；也不替作者改他的原句——原文留在卡片里，候选另开一份。
"""

from __future__ import annotations

from app.llm.style_contract import render_story_facts
from app.models import InspirationCard, Project

# 只在提示词里用；后端没有集中的标签表，这里就地映射，避免为一句话加常量。
WORK_TYPE_LABELS = {"short": "短篇", "long": "长篇"}

# 一次给 2–4 条方向：再多作者就不看了，只留最后一条。
PREMISE_TARGET_COUNT = 3
PREMISE_MAX_OUTPUT_TOKENS = 4000


def build_premises_prompt(
    *,
    project: Project,
    cards: list[InspirationCard],
    instruction: str | None = None,
    avoid: list[str] | None = None,
) -> tuple[str, str]:
    """返回 (system, user)：基于灵感卡给出几个方向不同的故事前提。

    `avoid` 是**已经给过的方向**（作者想换掉的那条 + 其余还留着的候选）。
    传了它就只要 1 条——这是方案要求的「局部重生成」：换掉一条，其余不动，
    而不是整批重来（整批重来会把作者已经满意的几条也冲掉）。
    """
    replacing = bool(avoid)
    target = 1 if replacing else PREMISE_TARGET_COUNT
    system = (
        "你是中文故事的前提策划助手。把作者零散的灵感整理成**几个方向不同**的故事前提，"
        "每个前提说清主角想要什么、被什么挡住、要付什么代价。"
        "不要写成正文，不要写成大纲，只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    lines: list[str] = [render_story_facts(project), "", "【项目设定】"]
    lines.append(f"标题：{project.title}")
    lines.append(f"一句话故事：{(project.inspiration or "").strip() or "（未填写）"}")
    lines.append(f"主题：{(project.theme or "").strip() or "（未填写）"}")
    work_type = (project.work_type or "").strip()
    if work_type:
        lines.append(f"作品类型：{WORK_TYPE_LABELS.get(work_type, work_type)}")
    lines += ["", "【作者的灵感卡（原文，不要改写它们）】"]
    for index, card in enumerate(cards, start=1):
        label = {"seed": "灵感", "what_if": "如果", "combo": "组合"}.get(card.kind, "灵感")
        lines.append(f"{index}. [{label}] {card.content}")
    if avoid:
        lines += ["", "【已经给过、这次不要重复的方向】"]
        lines += [f"- {item}" for item in avoid]
    lines += [
        "",
        (
            f"只给 1 条**新的**前提，方向不能与上面列出的重复。"
            if replacing
            else f"给 {target} 条方向不同的前提（2–4 条之间即可）。"
        ),
        f"附加指令：{instruction or "（无）"}",
        "",
        '请输出 JSON：{"premises": [{"premise": "一句话前提", "goal": "主角想要什么", "obstacle": "什么挡住他", "cost": "要付什么代价", "uses": [1, 2]}]}',
        "",
        "要求：",
        "- 每条前提一句话（30–80 字），说清「谁想要什么，但被什么挡住」；",
        "- 几条之间要在**方向上**不同（不同的冲突来源/不同的代价），不是同一句话换说法；",
        "- goal / obstacle / cost 各写一句，具体到人、物、事，不写空话；",
        "- uses 填这条前提用到的灵感卡序号（对应上面列表），可以只用一部分；",
        "- 不写正文、不写章节标题、不写主题总结；不要复述作者的灵感原句。",
    ]
    return system, "\n".join(lines)


def build_premise_draft_prompt(
    *,
    project: Project,
    premise: str,
    goal: str,
    obstacle: str,
    cost: str,
    cards: list[InspirationCard],
) -> tuple[str, str]:
    """把作者选中的一条前提展开成故事事实六个字段的草稿。

    只出草稿：前端会把它塞进现有的「左旧右新、逐字段勾选」预览，
    作者点了采用才回填表单，再点保存才落库。
    """
    system = (
        "你是中文故事的故事事实整理助手。把作者已经选定的一条前提，展开成故事事实的"
        "六个字段。只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    lines: list[str] = [render_story_facts(project), "", "【项目设定】"]
    lines.append(f"标题：{project.title}")
    lines.append(f"一句话故事：{(project.inspiration or '').strip() or '（未填写）'}")
    lines.append(f"主题：{(project.theme or '').strip() or '（未填写）'}")
    lines += ["", "【作者选定的前提】", premise]
    if goal:
        lines.append(f"主角想要：{goal}")
    if obstacle:
        lines.append(f"阻碍：{obstacle}")
    if cost:
        lines.append(f"代价：{cost}")
    if cards:
        lines += ["", "【作者的灵感卡（只作参考，不要逐句搬进去）】"]
        for index, card in enumerate(cards, start=1):
            lines.append(f"{index}. {card.content}")
    lines += [
        "",
        "请输出 JSON：",
        '{"logline": "一句话梗概", "characters": "人物与关系", "world": "世界/环境",'
        ' "tone": "情绪基调（30 字以内）", "rules": "世界规则，只写世界本身的规则",'
        ' "ending_direction": "结局方向（朝哪走，不写具体句子）"}',
        "",
        "要求：",
        "- 六个字段都要有内容，不要留空；",
        "- logline 一句话说清「谁想要什么，但被什么挡住」；",
        "- characters 写主要人物与关系（含动机），不写外貌细节；",
        "- world 写环境与时代感，不写情节；",
        "- tone 不超过 30 字，只写情绪基调；",
        "- rules 只写世界规则（物理/社会/超自然限制），不写「请求」或写作要求；",
        "- ending_direction 只写朝哪个方向收束，不写具体结局句子；",
        "- 不要写成正文，不要加章节标题。",
    ]
    return system, "\n".join(lines)
