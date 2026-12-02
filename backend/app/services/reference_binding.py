"""参考图绑定：把「这一镜用到哪几张参考图、各控制什么」写成结构化数据。

为什么需要绑定：生图时贴一堆参考图而不说各管什么，模型只能猜。
「控制外貌与发型」和「控制服装」是两件不同的事，混在一张图上
就必然顾此失彼。绑定把职责拆开，交接包里也照着这个顺序贴图。

绑定的默认来源是**确定性推导**：镜头引用了哪些角色/场景，
就用这些卡片的参考图；控制职责优先取该卡的锁定词 `controls`，
没有锁定词时按卡片类型给一个默认职责（人物→外貌/体态，场景→空间/光线）。

用户增删由 `ShotUpdate` 之外的独立端点负责——绑定不是随手改的字段，
它决定交接包里的贴图顺序，改错会让整批出图跑偏。
"""

from __future__ import annotations

from typing import Any

from app.models import SettingItem

# 没有锁定词时的默认控制职责。写得越具体，贴图的人越知道该看什么。
DEFAULT_CONTROLS: dict[str, list[str]] = {
    "character": ["外貌", "体态"],
    "scene": ["空间", "光线"],
    "prop": ["形制", "材质"],
}

ROLE_LABELS = {
    "character": "人物参考",
    "scene": "场景参考",
    "prop": "道具参考",
}


def _lock_controls(item: SettingItem) -> list[str]:
    """从锁定词里收集控制职责；去重保序，免得重复列同一维度。"""
    import json

    raw = getattr(item, "lock_words_json", None)
    if not isinstance(raw, str) or not raw.strip():
        return []
    try:
        entries = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(entries, list):
        return []
    controls: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        values = entry.get("controls")
        if not isinstance(values, list):
            continue
        for value in values:
            text = str(value or "").strip()
            if text and text not in controls:
                controls.append(text)
    return controls


def derive_bindings(
    *,
    character_ids: list[str],
    scene_id: str | None,
    items_by_id: dict[str, SettingItem],
) -> list[dict[str, Any]]:
    """按镜头引用推导默认绑定。

    顺序有意义：角色在前、场景在后。贴图时人按这个顺序贴，
    主体（人物）先入，环境后入——反了容易让模型把场景当主体。
    """
    ordered: list[SettingItem] = []
    for char_id in character_ids:
        item = items_by_id.get(char_id)
        if item is not None and item.type == "character":
            ordered.append(item)
    if scene_id:
        item = items_by_id.get(scene_id)
        if item is not None and item.type == "scene":
            ordered.append(item)

    bindings: list[dict[str, Any]] = []
    order = 1
    for item in ordered:
        images = _reference_images(item)
        if not images:
            continue
        controls = _lock_controls(item) or list(
            DEFAULT_CONTROLS.get(item.type, ["外观"])
        )
        # 一张卡可能有多张参考图（三视图），每张都绑定同一组控制职责：
        # 三视图的共同职责就是「这个角色长什么样」，不该拆成不同职责。
        for image in images:
            bindings.append(
                {
                    "setting_item_id": item.id,
                    "image": image["path"],
                    "role": item.type,
                    "controls": controls,
                    "order": order,
                    "source": "derived",
                }
            )
            order += 1
    return bindings


def _reference_images(item: SettingItem) -> list[dict[str, str]]:
    import json

    raw = getattr(item, "reference_images_json", None)
    if not isinstance(raw, str) or not raw.strip():
        return []
    try:
        entries = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(entries, list):
        return []
    images: list[dict[str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path") or "").strip()
        if path:
            images.append({"path": path, "name": str(entry.get("name") or "")})
    return images


def describe_bindings(bindings: list[dict[str, Any]], names: dict[str, str]) -> list[str]:
    """把绑定翻成人话，给交接包的每镜文档用。"""
    lines: list[str] = []
    for binding in bindings:
        owner = names.get(binding.get("setting_item_id", ""), "")
        role = ROLE_LABELS.get(str(binding.get("role") or ""), "参考")
        controls = "、".join(binding.get("controls") or []) or "外观"
        image = binding.get("image") or ""
        label = f"{owner}（{role}）" if owner else role
        lines.append(f"- 第 {binding.get('order', 1)} 张：{label} → `{image}`｜控制：{controls}")
    return lines