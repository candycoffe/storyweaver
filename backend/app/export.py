"""导出包：Markdown / JSON / ZIP（设计说明第 6 节）。"""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Project, SettingItem, Shot, utc_now_iso
from app.path_service import compute_active_path
from app.schemas import (
    load_json,
    node_to_read,
    setting_item_to_read,
    shot_to_read,
)

TYPE_LABELS = {"character": "人物", "scene": "场景", "prop": "道具"}


def collect_export_data(session: Session, project: Project) -> dict[str, Any]:
    """收集当前路径、设定集、分镜与元信息；只导出当前路径。"""
    path_nodes = compute_active_path(session, project.id)
    settings = session.scalars(
        select(SettingItem)
        .where(SettingItem.project_id == project.id)
        .order_by(SettingItem.type, SettingItem.created_at)
    ).all()
    shots = session.scalars(
        select(Shot)
        .where(Shot.project_id == project.id)
        .order_by(Shot.order_index, Shot.created_at)
    ).all()

    node_dicts = [node_to_read(node).model_dump() for node in path_nodes]
    setting_dicts = [setting_item_to_read(item).model_dump() for item in settings]
    shot_dicts = [shot_to_read(shot).model_dump() for shot in shots]
    missing = [
        {"id": node.id, "title": node.title}
        for node in path_nodes
        if not (node.content or "").strip()
    ]

    return {
        "version": "1.0",
        "exported_at": utc_now_iso(),
        "project": {
            "id": project.id,
            "title": project.title,
            "inspiration": project.inspiration,
            "theme": project.theme,
            "created_at": project.created_at,
            "updated_at": project.updated_at,
        },
        "story_bible": load_json(project.story_bible_json) or {},
        "style_cards": {
            "writing": load_json(project.writing_style_json) or {},
            "visual": load_json(project.visual_style_json) or {},
        },
        "setting_items": setting_dicts,
        "story": {
            "active_path": [node.id for node in path_nodes],
            "nodes": node_dicts,
        },
        "shots": shot_dicts,
        "meta": {
            "missing_content_nodes": missing,
            "node_count": len(path_nodes),
            "shot_count": len(shots),
        },
    }


def export_check(data: dict[str, Any]) -> dict[str, Any]:
    settings = data["setting_items"]
    counts = {
        item_type: sum(1 for item in settings if item["type"] == item_type)
        for item_type in TYPE_LABELS
    }
    missing = data["meta"]["missing_content_nodes"]
    shots = data["shots"]
    missing_prompts = [
        shot["order_index"]
        for shot in shots
        if not (shot.get("positive_prompt") or "").strip()
    ]
    warnings: list[str] = []
    if not data["story_bible"]:
        warnings.append("故事圣经为空，导出文档会缺少世界观与人物总览。")
    if not settings:
        warnings.append("设定集为空，分镜提示词缺少角色/场景一致性锚点。")
    if not shots:
        warnings.append("还没有分镜，导出包只有故事与设定集。")
    if missing:
        warnings.append(f"有 {len(missing)} 个节点没有正文，导出时会用摘要并标注。")
    if missing_prompts:
        warnings.append(
            f"有 {len(missing_prompts)} 个镜头缺少正向提示词：{', '.join(map(str, missing_prompts))}。"
        )
    return {
        "story_bible": bool(data["story_bible"]),
        "setting_counts": counts,
        "shot_count": len(shots),
        "missing_content_nodes": [item["title"] for item in missing],
        "missing_prompt_shots": missing_prompts,
        "warnings": warnings,
    }


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        return "、".join(_text(item) for item in value if item is not None)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _cell(value: Any) -> str:
    return _text(value).replace("|", "\\|").replace("\n", " ")


def render_markdown(data: dict[str, Any]) -> str:
    project = data["project"]
    bible = data["story_bible"]
    styles = data["style_cards"]
    settings = data["setting_items"]
    nodes = data["story"]["nodes"]
    shots = data["shots"]
    missing_ids = {item["id"] for item in data["meta"]["missing_content_nodes"]}

    lines: list[str] = [f"# {project['title']}", ""]

    lines += ["## 1. 故事圣经", ""]
    for label, key in (
        ("Logline", "logline"),
        ("人物", "characters"),
        ("世界", "world"),
        ("基调", "tone"),
        ("规则", "rules"),
        ("结局方向", "ending_direction"),
    ):
        lines.append(f"- **{label}**：{_text(bible.get(key)) or '（未填写）'}")
    lines.append("")

    lines += ["## 2. 风格卡", "", "### 文风", ""]
    lines.append(f"- 预设：{_text(styles['writing'].get('presets')) or '（未填写）'}")
    lines.append(f"- 描述：{_text(styles['writing'].get('description')) or '（未填写）'}")
    lines.append(f"- 样例：{_text(styles['writing'].get('sample')) or '（未填写）'}")
    lines += ["", "### 画风", ""]
    lines.append(f"- 预设：{_text(styles['visual'].get('presets')) or '（未填写）'}")
    lines.append(f"- 描述：{_text(styles['visual'].get('description')) or '（未填写）'}")
    lines.append("")

    lines += ["## 3. 设定集", ""]
    for item_type, label in TYPE_LABELS.items():
        group = [item for item in settings if item["type"] == item_type]
        lines += [f"### {label}", ""]
        if not group:
            lines += ["（暂无）", ""]
            continue
        for item in group:
            lines += [f"#### {item['name']}", ""]
            if item.get("role"):
                lines.append(f"- 定位：{item['role']}")
            if item.get("description"):
                lines.append(f"- 描述：{item['description']}")
            if item.get("appearance"):
                lines.append(f"- 外貌/外观：{item['appearance']}")
            if item.get("outfit"):
                lines.append(f"- 服装：{item['outfit']}")
            if item.get("traits"):
                lines.append(f"- 特征：{_text(item['traits'])}")
            if item.get("three_view_prompt"):
                lines.append(f"- 三视图提示词：{item['three_view_prompt']}")
            if item.get("view_prompts"):
                lines.append(f"- 视角提示词：{_text(item['view_prompts'])}")
            if item.get("tags"):
                lines.append(f"- 一致性标签：{_text(item['tags'])}")
            if item.get("reference_images"):
                lines.append(
                    "- 参考图："
                    + "、".join(image["name"] for image in item["reference_images"])
                )
            lines.append("")

    lines += ["## 4. 故事全文（当前路径）", ""]
    for index, node in enumerate(nodes, start=1):
        lines += [f"### 节点 {index} · {node['title']}", ""]
        if node["id"] in missing_ids:
            lines += ["> ⚠️ 缺正文，以下为摘要。", "", node["summary"], ""]
        else:
            lines += [node["content"], ""]

    lines += ["## 5. 旁白脚本（按镜头）", ""]
    for shot in shots:
        lines.append(
            f"- 镜头 {shot['order_index']:02d}：{_text(shot['narration']) or '（暂无旁白）'}"
        )
    lines.append("")

    lines += ["## 6. 分镜表", ""]
    lines.append(
        "| # | 旁白 | 画面 | 景别/构图 | 光线 | 角色/场景 | 正向提示词 | 负向提示词 | 模式 |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for shot in shots:
        refs = [*shot["character_ids"]]
        if shot["scene_id"]:
            refs.append(shot["scene_id"])
        lines.append(
            "| {index} | {narration} | {visual} | {shot_type}/{composition} | {lighting} | {refs} | {positive} | {negative} | {mode} |".format(
                index=shot["order_index"],
                narration=_cell(shot["narration"]),
                visual=_cell(shot["visual_description"]),
                shot_type=_cell(shot["shot_type"]),
                composition=_cell(shot["composition"]),
                lighting=_cell(shot["lighting"]),
                refs=_cell(refs),
                positive=_cell(shot["positive_prompt"]),
                negative=_cell(shot["negative_prompt"]),
                mode=_cell(shot["mode"]),
            )
        )
    lines.append("")

    lines += [
        "## 7. 豆包操作说明",
        "",
        "1. 先按设定集生成人物三视图和场景图，保存为参考图。",
        "2. 每镜用“正向提示词”生成，附参考图，保持角色/场景一致。",
        "3. 不要在图里生成文字；caption 另配。",
        "4. 失败时先检查参考图和负面词，再重试。",
        "",
        "## 8. 一致性检查清单",
        "",
        "- [ ] 人物服装/发型/标志特征一致",
        "- [ ] 场景朝向/光线一致",
        "- [ ] 画风统一",
        "- [ ] 镜头顺序与旁白对应",
        "",
    ]
    return "\n".join(lines)


def render_json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def build_zip(data: dict[str, Any]) -> bytes:
    settings = get_settings()
    upload_root = Path(settings.upload_dir)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("export.md", render_markdown(data))
        archive.writestr("export.json", render_json(data))
        for item in data["setting_items"]:
            for image in item.get("reference_images", []):
                path = image.get("path", "")
                if not path.startswith("/uploads/"):
                    continue
                source = upload_root / path.removeprefix("/uploads/")
                if source.is_file():
                    safe_name = re.sub(r"[^\w.-]+", "_", item["name"])
                    archive.write(
                        source,
                        arcname=f"reference-images/{safe_name}/{source.name}",
                    )
    return buffer.getvalue()