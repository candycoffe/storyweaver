"""W2 生成上下文：故事圣经与风格卡（设计说明第 7 节）。"""

from __future__ import annotations

import json
from typing import Any

from app.models import Node, Project, SettingItem
from app.schemas import load_json, load_json_value

MAX_BLOCK_CHARS = 2400


def _json_block(value: Any) -> str:
    """把已有 JSON 设定压成可读文本，并限制长度。"""
    if value in (None, {}, []):
        return "（暂无）"
    try:
        text = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        text = str(value)
    return text[:MAX_BLOCK_CHARS]


def build_story_bible_prompt(
    project: Project, instruction: str | None = None
) -> tuple[str, str]:
    """返回 (system, user) 提示词；输出结构对应设计说明 2.1。"""
    system = (
        "你是中文故事策划助手。根据用户给出的项目信息，生成一份可编辑的故事圣经。"
        "只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    writing = load_json(project.writing_style_json)
    visual = load_json(project.visual_style_json)
    existing = load_json(project.story_bible_json)
    user = f"""项目标题：{project.title}
灵感：{project.inspiration or '（未填写）'}
主旨：{project.theme or '（未填写）'}
文风卡：{_json_block(writing)}
画风卡：{_json_block(visual)}
已有故事圣经：{_json_block(existing)}
附加指令：{instruction or '（无）'}

请输出 JSON 对象，字段为：
- logline：一句话故事梗概
- characters：主要人物及关系
- world：世界/环境设定
- tone：整体基调
- rules：故事内规则或限制
- ending_direction：结局方向（不要写死具体结局）
要求：中文；人物不要凭空增加与已有设定冲突的关键角色；可引用文风/画风卡。"""
    return system, user


def build_style_cards_prompt(
    project: Project,
    kind: str,
    instruction: str | None = None,
) -> tuple[str, str]:
    """返回 (system, user) 提示词；`kind` 为 writing / visual / both。"""
    system = (
        "你是中文小说的文风与画风策划助手。根据项目信息整理结构化风格卡。"
        "只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    writing = load_json(project.writing_style_json) or {}
    visual = load_json(project.visual_style_json) or {}

    if kind == "writing":
        shape = """{
  "writing": {
    "presets": ["预设1", "预设2"],
    "description": "文风描述",
    "sample": "200–500 字样例文本，可短一些",
    "card": "给后续生成使用的一段结构化风格卡"
  }
}"""
    elif kind == "visual":
        shape = """{
  "visual": {
    "presets": ["预设1", "预设2"],
    "description": "画风描述",
    "reference_images": [],
    "card": "给后续生图提示词使用的一段结构化画风卡"
  }
}"""
    else:
        shape = """{
  "writing": {
    "presets": ["预设1"],
    "description": "文风描述",
    "sample": "样例文本",
    "card": "结构化文风卡"
  },
  "visual": {
    "presets": ["预设1"],
    "description": "画风描述",
    "reference_images": [],
    "card": "结构化画风卡"
  }
}"""

    user = f"""项目标题：{project.title}
灵感：{project.inspiration or '（未填写）'}
主旨：{project.theme or '（未填写）'}
现有文风卡：{_json_block(writing)}
现有画风卡：{_json_block(visual)}
附加指令：{instruction or '（无）'}

只生成 {kind} 范围的内容，输出 JSON 形状：
{shape}
要求：中文；风格描述具体、可执行；不要引入与项目无关的设定。"""
    return system, user


def build_content_prompt(
    *,
    project: Project,
    node: Node,
    active_path: list[Node],
    mode: str,
    instruction: str | None = None,
) -> tuple[str, str]:
    """正文起草/润色提示词（设计说明 3.3 / 第 7 节）。输出纯正文。"""
    action = "润色" if mode == "polish" else "起草"
    system = (
        f"你是中文小说写作助手，负责{action}单个故事节点的正文。"
        "只输出正文本身，不要标题、解释、Markdown 代码块或 JSON。"
    )
    path_lines = []
    for index, path_node in enumerate(active_path, start=1):
        detail = (path_node.content or path_node.summary or "").strip()
        path_lines.append(f"{index}. {path_node.title}｜{detail[:400]}")
    path_text = "\n".join(path_lines) or "（当前还没有路径）"

    if mode == "polish":
        task = f"""请润色下面这段正文，保持情节、人物、信息与视角不变，改善语言、节奏与画面感。
不要扩写新情节，不要改变结尾；只输出润色后的正文。

待润色正文：
{node.content or ''}"""
    else:
        task = """请为当前节点起草一段正文。正文要落实“一句话事件”和“核心/作用”，
承接当前路径的情绪与信息；不要自行收尾整个故事，除非当前节点已标记结尾。
长度由内容需要决定，不设硬性字数；不要输出标题。"""

    user = f"""项目标题：{project.title}
故事圣经：{_json_block(load_json(project.story_bible_json))}
文风卡：{_json_block(load_json(project.writing_style_json))}
画风卡：{_json_block(load_json(project.visual_style_json))}

当前路径：
{path_text}

当前节点：{node.title}
一句话事件：{node.summary}
核心/作用：{node.core or '（未填写）'}

{task}

附加指令：{instruction or '（无）'}"""
    return system, user


def build_setting_prompt(
    *,
    project: Project,
    item: SettingItem,
    instruction: str | None = None,
) -> tuple[str, str]:
    """人物/场景/道具设定提示词（设计说明 2.3 / 第 7 节）。输出 JSON。"""
    type_label = {"character": "人物", "scene": "场景", "prop": "道具"}[item.type]
    if item.type == "character":
        shape = """{
  "description": "人物小传",
  "appearance": "外貌",
  "outfit": "服装",
  "traits": {"age": "", "gender": "", "signature": "标志特征"},
  "three_view_prompt": "正面/侧面/背面三视图的中文提示词，强调一致性",
  "view_prompts": {"front": "", "side": "", "back": ""},
  "tags": ["一致性标签1", "标签2"]
}"""
    elif item.type == "scene":
        shape = """{
  "description": "场景描述",
  "traits": {"interior_exterior": "", "time_weather": "", "layout": "", "key_props": "", "lighting": "", "palette": ""},
  "view_prompts": {"wide": "", "medium": "", "detail": ""},
  "tags": ["一致性标签1", "标签2"]
}"""
    else:
        shape = """{
  "description": "道具描述",
  "appearance": "外观",
  "traits": {"purpose": "", "shots": "出现镜头"},
  "view_prompts": {"front": "", "detail": ""},
  "tags": ["一致性标签1"]
}"""

    existing_traits = load_json_value(item.traits_json)
    existing_views = load_json_value(item.view_prompts_json)
    system = (
        f"你是中文{type_label}设定助手，负责补齐可用于 AI 生图的设定卡。"
        "只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    user = f"""项目标题：{project.title}
故事圣经：{_json_block(load_json(project.story_bible_json))}
文风卡：{_json_block(load_json(project.writing_style_json))}
画风卡：{_json_block(load_json(project.visual_style_json))}

当前{type_label}：{item.name}
定位/角色：{item.role or '（未填写）'}
已有描述：{item.description or '（未填写）'}
已有外观：{item.appearance or '（未填写）'}
已有服装：{item.outfit or '（未填写）'}
已有特征：{_json_block(existing_traits)}
已有视角提示词：{_json_block(existing_views)}
已有标签：{item.tags_json or '（无）'}
附加指令：{instruction or '（无）'}

输出 JSON 形状：
{shape}
要求：中文；写具体、可直接用于生图；强调角色/场景一致性；
不要引入与故事圣经冲突的关键设定。"""
    return system, user


def build_candidates_prompt(
    *,
    project: Project,
    parent: Node,
    active_path: list[Node],
    sibling_titles: list[str],
    count: int,
    batch: int,
    instruction: str | None = None,
) -> tuple[str, str]:
    """构造候选分支生成提示词（设计说明 3.2 / 第 7 节）。"""
    system = (
        "你是中文故事分支策划助手。基于故事圣经、风格卡和当前路径，"
        "给出彼此差异明显的后续分支候选。只输出合法 JSON 对象，"
        "不要 Markdown 代码块或解释。"
    )
    path_lines = []
    for index, node in enumerate(active_path, start=1):
        detail = (node.content or node.summary or "").strip()
        path_lines.append(f"{index}. {node.title}｜{detail[:400]}")
    path_text = "\n".join(path_lines) or "（当前还没有路径）"
    siblings_text = "、".join(sibling_titles) if sibling_titles else "（暂无）"
    parent_detail = parent.content or parent.summary or ""
    user = f"""项目标题：{project.title}
故事圣经：{_json_block(load_json(project.story_bible_json))}
文风卡：{_json_block(load_json(project.writing_style_json))}
画风卡：{_json_block(load_json(project.visual_style_json))}

当前路径：
{path_text}

当前节点（父节点）：{parent.title}
一句话事件：{parent.summary}
核心/作用：{parent.core or '（未填写）'}
正文节选：{parent_detail[:600] or '（无正文）'}

同级已探索节点标题：{siblings_text}
候选数量：{count}
批次：{batch}
附加指令：{instruction or '（无）'}

请输出 JSON：
{{"candidates": [{{"title": "标题", "summary": "一句话事件", "core": "核心/作用", "purpose": "叙事作用（可选）"}}]}}
要求：
- 恰好输出 {count} 个候选，彼此差异明显；
- 不引入故事圣经里没有的关键人物，遵守文风/画风卡；
- 不要与同级已探索标题重复；
- 每个候选是“接下来可能发生的一件事”，不是结局总结。"""
    return system, user