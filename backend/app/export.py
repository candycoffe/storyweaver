"""导出包：Markdown / JSON / ZIP（设计说明第 6 节）。

ZIP 已改由 `app.services.handoff` 产出交接包 v2（逐镜一页 + manifest + README）。
本模块只保留数据收集、门禁检查与 md/json 渲染。
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BeatCard, Project, SettingItem, Shot, utc_now_iso
from app.path_service import compute_active_path
from app.schemas import (
    load_json,
    node_to_read,
    setting_item_to_read,
    shot_to_read,
)
from app.services.beats import KIND_LABELS, STATUS_LABELS
from app.services.beats import to_read as beat_to_read

TYPE_LABELS = {"character": "人物", "scene": "场景", "prop": "道具"}


def collect_export_data(session: Session, project: Project) -> dict[str, Any]:
    """收集当前路径、视觉设定、分镜与元信息；只导出当前路径。"""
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

    all_shot_count = len(shots)
    path_ids = {node.id for node in path_nodes}
    shots = [shot for shot in shots if shot.node_id is None or shot.node_id in path_ids]
    node_dicts = [node_to_read(node).model_dump() for node in path_nodes]
    # 3.3 节拍卡：只导当前路径上挂着的卡，与「只导当前路径」的口径一致。
    # 一次批量查询再按路径顺序摊平；旧实现是每个路径节点一次查询
    # （2000 章 = 2000 次往返）。
    beat_dicts: list[dict[str, Any]] = []
    if path_nodes:
        beats_by_node: dict[str, list[BeatCard]] = {}
        path_node_ids = [node.id for node in path_nodes]
        for start in range(0, len(path_node_ids), 500):
            chunk = path_node_ids[start : start + 500]
            for card in session.scalars(
                select(BeatCard)
                .where(BeatCard.node_id.in_(chunk))
                .order_by(
                    BeatCard.order_index, BeatCard.created_at, BeatCard.id
                )
            ):
                beats_by_node.setdefault(card.node_id, []).append(card)
        for node in path_nodes:
            beat_dicts.extend(
                beat_to_read(item).model_dump()
                for item in beats_by_node.get(node.id, ())
            )
    setting_dicts = [setting_item_to_read(item).model_dump() for item in settings]
    shot_dicts = [shot_to_read(shot).model_dump() for shot in shots]
    for item in shot_dicts:
        if item.get("prompt_stale"):
            item["positive_prompt"] = item["negative_prompt"] = None
            item["prompt_blocks"] = {"_stale": True}
    missing = [
        {"id": node.id, "title": node.title}
        for node in path_nodes
        if not (node.content or "").strip()
    ]
    path_ids = {node.id for node in path_nodes}
    covered = len({shot.node_id for shot in shots if shot.node_id in path_ids})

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
            "beats": beat_dicts,
        },
        "shots": shot_dicts,
        "meta": {
            "missing_content_nodes": missing,
            "node_count": len(path_nodes),
            "shot_count": len(shots),
            "all_shot_count": all_shot_count,
            # 12.15：导出阻断与交接包都要知道路径节点与覆盖情况。
            "path_nodes": [{"id": node.id, "title": node.title} for node in path_nodes],
            "path_covered": covered,
            "path_total": len(path_nodes),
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
        warnings.append("视觉设定为空，分镜提示词缺少角色/场景一致性锚点。")
    if not shots:
        warnings.append("还没有分镜，导出包只有故事与视觉设定。")
    if missing:
        warnings.append(f"有 {len(missing)} 个节点没有正文，导出时会用摘要并标注。")
    if missing_prompts:
        warnings.append(
            f"有 {len(missing_prompts)} 个镜头缺少正向提示词：{', '.join(map(str, missing_prompts))}。"
        )

    # 12.15：三项确定性阻断。改造前只检查「有没有正向提示词」，
    # 10 个节点只生成 7 镜也能导出——交付包直接缺三场戏。
    # 门禁只跑一次：阻断判断与逐镜结果共用同一份报告。
    report = _run_check(data)
    blocking_errors, blocking_codes = _blocking_issues(data, report)
    return {
        "story_bible": bool(data["story_bible"]),
        "setting_counts": counts,
        "shot_count": len(shots),
        "missing_content_nodes": [item["title"] for item in missing],
        "missing_prompt_shots": missing_prompts,
        "warnings": warnings,
        "blocking_errors": blocking_errors,
        "blocking_codes": blocking_codes,
        "path_covered": data["meta"].get("path_covered", 0),
        "path_total": data["meta"].get("path_total", 0),
        # 逐镜结果：交接包要给每一镜写「本镜检查结果」，
        # 和导出阻断用同一份报告，避免两处判定不一致。
        # 键名不能叫 `shots`——那个键已经是镜头列表，
        # 同名会互相覆盖，交接包会拿到一堆检查结果当镜头用。
        "shot_checks": _per_shot_checks(report),
    }


def _per_shot_checks(report: Any) -> dict[str, Any]:
    """按 shot_id 分组的门禁结果。

    覆盖类问题（E01）没有 shot_id——它说的是「某个节点没镜头」，
    所以归到 `""` 键下，由调用方决定放哪儿。
    """
    if report is None:
        return {}
    grouped: dict[str, Any] = {}
    for issue in report.issues:
        key = issue.shot_id or ""
        entry = grouped.setdefault(
            key,
            {"needs_review": False, "errors": 0, "warnings": 0, "issues": []},
        )
        entry["issues"].append(issue.as_dict())
        if issue.level == "error":
            entry["errors"] += 1
            entry["needs_review"] = True
        else:
            entry["warnings"] += 1
    return grouped


def _run_check(data: dict[str, Any]):
    """跑一次门禁，返回 Report；没有镜头时返回 None。

    单独抽出来是因为导出阻断和交接包都要这份报告——
    两处各跑一次容易因为参数不一致而给出不同结论。
    """
    from app.services.shot_check import check_shots

    shots = data["shots"]
    if not shots:
        return None

    path_nodes = data["meta"].get("path_nodes") or []
    path_ids = [item["id"] for item in path_nodes]

    characters = {
        item["id"]: item for item in data["setting_items"] if item["type"] == "character"
    }
    scenes = {
        item["id"]: item for item in data["setting_items"] if item["type"] == "scene"
    }
    locks: dict[str, list[dict[str, Any]]] = {}
    for item in data["setting_items"]:
        raw = item.get("lock_words")
        if isinstance(raw, list) and raw:
            locks[item["id"]] = [entry for entry in raw if isinstance(entry, dict)]

    enriched = []
    for shot in shots:
        payload = dict(shot)
        payload["node_id"] = shot.get("node_id")
        enriched.append(payload)

    legacy = any(not shot.get("prompt_blocks") for shot in enriched)
    return check_shots(
        shots=enriched,
        path_node_ids=path_ids,
        characters=characters,
        scenes=scenes,
        locks_by_item=locks,
        legacy=legacy,
    )


def _blocking_issues(
    data: dict[str, Any], report: Any = None
) -> tuple[list[str], list[str]]:
    """导出前只放行三项机械可判的问题，其余都交给前端提示。"""
    if report is None:
        report = _run_check(data)
    if report is None:
        if data["meta"].get("all_shot_count") and data["meta"].get("path_total"):
            return ["当前路径没有可导出的分镜；其他分支镜头不会被混入。"], ["E01_COVERAGE"]
        return [], []

    allowed = ("E01_COVERAGE", "E02_UNKNOWN_REF", "E05_BLOCKS","E07_STALE_PROMPT","W06_BEAT")
    messages: list[str] = []
    codes: list[str] = []
    for issue in report.errors:
        if issue.code not in allowed:
            continue
        messages.append(issue.message)
        if issue.code not in codes:
            codes.append(issue.code)
    return messages, codes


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
    beats = data["story"].get("beats") or []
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

    lines += ["## 3. 视觉设定", ""]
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
        # 3.3 节拍卡：作者的规划清单，跟着章节一起交出去。
        node_beats = [item for item in beats if item["node_id"] == node["id"]]
        if node_beats:
            lines += ["**节拍卡**", ""]
            for beat in node_beats:
                kind = KIND_LABELS.get(beat["kind"], beat["kind"])
                status = STATUS_LABELS.get(beat["status"], beat["status"])
                line = f"- [{kind}] {beat['title']}（{status}）"
                if beat.get("detail"):
                    line += f"：{beat['detail']}"
                lines.append(line)
            lines.append("")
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
        "1. 先按视觉设定生成人物三视图和场景图，保存为参考图。",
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