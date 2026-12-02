"""把可选的 AI 写作设置解析成提示词片段；空项直接忽略。"""

from __future__ import annotations

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Node, Project
from app.schemas import GenerationSettings, load_json

MAX_REFERENCE_ITEMS = 8
MAX_REFERENCE_CHARS = 800
MAX_TEXT_CHARS = 1600


def resolve_generation_settings(
    project: Project, override: GenerationSettings | None = None
) -> GenerationSettings:
    """请求里带设置就用请求的，否则回退到项目保存的默认设置。"""
    if override is not None:
        return override
    saved = load_json(project.generation_settings_json)
    if not saved:
        return GenerationSettings()
    try:
        return GenerationSettings.model_validate(saved)
    except ValidationError:
        return GenerationSettings()


def _clip(value: str | None, limit: int = MAX_REFERENCE_CHARS) -> str:
    return (value or "").strip()[:limit]


def render_generation_settings(
    session: Session,
    project: Project,
    override: GenerationSettings | None = None,
) -> str:
    """返回追加到 user prompt 末尾的设置块；没有任何有效设置时返回空串。"""
    settings = resolve_generation_settings(project, override)
    parts: list[str] = []

    presets = [item.strip() for item in settings.presets if item.strip()]
    if presets:
        parts.append(f"预设：{'、'.join(presets[:20])}")
    constraints = _clip(settings.constraints)
    if constraints:
        parts.append(f"内容约束：{constraints}")
    else:
        # 旧项目/旧客户端兼容：没有 constraints 时继续渲染 rules/limits。
        if _clip(settings.rules):
            parts.append(f"规则：{_clip(settings.rules)}")
        if _clip(settings.limits):
            parts.append(f"边界：{_clip(settings.limits)}")
    if _clip(settings.reference_text, MAX_TEXT_CHARS):
        parts.append(f"参考文字：{_clip(settings.reference_text, MAX_TEXT_CHARS)}")

    node_ids = list(dict.fromkeys(settings.reference_node_ids))[:MAX_REFERENCE_ITEMS]
    if node_ids:
        nodes = session.scalars(
            select(Node).where(Node.project_id == project.id, Node.id.in_(node_ids))
        ).all()
        by_id = {node.id: node for node in nodes}
        lines = []
        for node_id in node_ids:
            node = by_id.get(node_id)
            if node is None:
                continue
            detail = _clip(node.content or node.summary)
            lines.append(f"- {node.title}｜{detail or '（无摘要）'}")
        if lines:
            parts.append("参考故事节点：\n" + "\n".join(lines))

    # 12.15：这里原本会把「参考设定卡」拼进正文 prompt。已删除，原因：
    # 1) 正文已有故事事实 characters + 叙事台账（谁在哪/持有什么）两次 P0 注入，
    #    设定卡片段是第三份没有同步机制的人物描述，会造成人物设定互相打架；
    # 2) 它兜底取 `three_view_prompt`（正面/侧面/背面的生图语言），会污染小说 prompt；
    # 3) 它挂在「本次内容边界」下，语义错位——恒定外貌不是「本次写什么」的边界。
    # 设定卡只服务分镜与提示词层，不再进入正文生成。

    if not parts:
        return ""

    return (
        "【本次内容边界（只限制写什么，不限制怎么写）】\n"
        + "\n".join(parts)
        + "\n以上只作为内容边界；文笔以文风合同为准。未填写的项忽略。"
    )


def apply_generation_settings(
    user: str,
    session: Session,
    project: Project,
    override: GenerationSettings | None = None,
) -> str:
    """把设置块插入 user prompt；有末尾自检时放在自检之前。"""
    block = render_generation_settings(session, project, override)
    if not block:
        return user
    marker = "【最后提醒｜输出前自检】"
    if marker in user:
        return user.replace(marker, f"{block}\n\n{marker}", 1)
    return f"{user}\n\n{block}"