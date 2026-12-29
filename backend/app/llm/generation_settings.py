"""把可选的 AI 写作设置解析成提示词片段；空项直接忽略。"""

from __future__ import annotations

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm.continuation_visibility import Visibility
from app.models import Node, Project
from app.schemas import GenerationSettings, load_json

MAX_REFERENCE_ITEMS = 8
MAX_REFERENCE_CHARS = 800
MAX_TEXT_CHARS = 1600
REFERENCE_HEADER = "【可选参考｜仅参考相关细节，不改变本章事实】"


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


def render_author_constraints(settings: GenerationSettings) -> str:
    """显式边界单独保留，不能因为参考资料过长被一同舍弃。"""
    parts: list[str] = []

    presets = [item.strip() for item in settings.presets if item.strip()]
    if presets:
        parts.append(f"预设：{'、'.join(presets[:20])}")
    constraints = (settings.constraints or "").strip()
    if constraints:
        parts.append(f"内容约束：{constraints}")
    else:
        # 旧项目/旧客户端兼容：没有 constraints 时继续渲染 rules/limits。
        if _clip(settings.rules):
            parts.append(f"规则：{settings.rules.strip()}")
        if _clip(settings.limits):
            parts.append(f"边界：{settings.limits.strip()}")
    return "\n".join(parts)


def render_generation_settings(
    session: Session,
    project: Project,
    override: GenerationSettings | None = None,
    *,
    allowed_node_ids: set[str] | None = None,
    references_only: bool = False,
    visibility: Visibility | None = None,
    deferred_nodes: list[Node] | None = None,
) -> str:
    """只取当前任务允许的节点。无范围限制仅用于项目级设置预览。"""
    settings = resolve_generation_settings(project, override)
    boundary = "" if references_only else render_author_constraints(settings)
    parts = [boundary] if boundary else []
    reference = settings.reference_text
    if visibility is not None:
        reference = visibility.safe(reference)
    if _clip(reference, MAX_TEXT_CHARS):
        parts.append(f"参考文字：{_clip(reference, MAX_TEXT_CHARS)}")

    node_ids = [
        key for key in dict.fromkeys(settings.reference_node_ids)
        if allowed_node_ids is None or key in allowed_node_ids
    ][:MAX_REFERENCE_ITEMS]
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
            raw_detail = node.content or node.summary
            # Skip an entirely restricted source, rather than exposing a
            # partial secret at the pre-existing clip boundary.
            if visibility is not None and (visibility.restricted(raw_detail) or visibility.restricted(node.title)):
                continue
            if deferred_nodes is not None:
                # 正文装配需要等到原文取舍完成才能确定剩余的参考区间。
                deferred_nodes.append(node)
            else:
                detail = _clip(raw_detail)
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

    if references_only:
        return REFERENCE_HEADER + "\n" + "\n".join(parts)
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
    *,
    allowed_node_ids: set[str] | None = None,
) -> str:
    """所有生成入口默认只允许活动路径；显式边界与可选参考分别装配。"""
    settings = resolve_generation_settings(project, override)
    if allowed_node_ids is None:
        if settings.reference_node_ids:
            from app.path_service import compute_active_path
            allowed_node_ids = {node.id for node in compute_active_path(session, project.id)}
        else:
            allowed_node_ids = set()
    constraints = render_author_constraints(settings)
    references = render_generation_settings(
        session, project, settings, allowed_node_ids=allowed_node_ids, references_only=True,
    )
    block = "\n\n".join(part for part in (
        f"【本次内容边界（只限制写什么，不限制怎么写）】\n{constraints}" if constraints else "",
        references,
    ) if part)
    if not block:
        return user
    marker = "【最后提醒｜输出前自检】"
    if marker in user:
        return user.replace(marker, f"{block}\n\n{marker}", 1)
    return f"{user}\n\n{block}"
