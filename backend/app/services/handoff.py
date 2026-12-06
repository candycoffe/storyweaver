"""交接包 v2：把分镜交付给「贴图的人」而不是「读小说的人」。

目录结构（总方案 §10）：

    manifest.json                 机器可读索引（版本、时间、镜数、阻断）
    README.md                     操作顺序：先做什么、后做什么、贴图规则
    story/story.md                当前路径正文
    bible/settings.md             视觉设定（含锁定词与三视图提示词）
    shots/001-<slug>.md           每镜一页：8 块 + 负向 + 参考图 + 检查结果
    shots/checks.json             全量门禁结果
    reference-images/<LOCK-ID>/   参考图原件，目录名用锁定词 ID

为什么按镜拆页而不是给一张大表：出图是逐镜做的。一镜一页可以单独
打印、单独发给美术、单独记录返工，大表做不到这三点。
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.llm.prompt_assembler import BLOCK_LABELS, BLOCK_ORDER
from app.services.beats import KIND_LABELS, STATUS_LABELS
from app.services.reference_binding import describe_bindings

MANIFEST_VERSION = "2.0"

TYPE_LABELS = {"character": "人物", "scene": "场景", "prop": "道具"}

# 文件名里的 slug 保留中文：交付给中文团队时 `001-林默推门.md`
# 比 `001-shot.md` 好找得多，Windows/macOS 都支持 UTF-8 文件名。
# 但**必须剔掉 Windows 不允许的字符**（含全角冒号 `：`，它在中文旁白里
# 极常见），否则解压会直接失败。
_SLUG_STRIP = re.compile(r'[\\/:*?"<>|\s\uFF1A\uFF0F\uFF3C\uFF3E\uFF5C\uFF0A]+')


def slugify(text: str, *, fallback: str, limit: int = 24) -> str:
    clean = _SLUG_STRIP.sub("-", (text or "").strip()).strip("-.")
    clean = re.sub(r"-{2,}", "-", clean)
    if not clean:
        return fallback
    return clean[:limit].strip("-.") or fallback


def shot_filename(shot: dict[str, Any]) -> str:
    """`001-<slug>.md`。slug 取旁白首句，没有旁白就用画面描述。"""
    index = int(shot.get("order_index") or 0)
    source = (shot.get("narration") or "").strip() or (
        shot.get("visual_description") or ""
    ).strip()
    # 只取第一句，整段旁白当文件名会长到不可用。
    # 有冒号时取冒号**之后**那截：旁白常写成「假旁白：门铃响了」，
    # 前面是标签，后面才是内容；取前面会让十镜全叫「假旁白」。
    tail = re.split(r"[：:]", source, maxsplit=1)
    body = tail[1].strip() if len(tail) > 1 and tail[1].strip() else tail[0]
    first = re.split(r"[。！？!?\n]", body, maxsplit=1)[0]
    return f"{index:03d}-{slugify(first, fallback='shot')}.md"


def lock_folder_name(lock_id: str, label: str) -> str:
    """参考图目录用锁定词 ID；没有 ID 时退回 label。

    用 `LOCK-` 前缀的 ID 而不是中文名，是为了让路径在脚本里可引用——
    这批图后续要按目录批量喂给生图工具。
    """
    if lock_id.strip():
        return slugify(lock_id, fallback="LOCK")
    return slugify(label, fallback="LOCK")


def build_manifest(data: dict[str, Any], *, files: list[str]) -> dict[str, Any]:
    meta = data["meta"]
    shots = data["shots"]
    return {
        "version": MANIFEST_VERSION,
        "exported_at": data["exported_at"],
        "project": {
            "id": data["project"]["id"],
            "title": data["project"]["title"],
        },
        "counts": {
            "nodes": meta.get("node_count", 0),
            "shots": meta.get("shot_count", 0),
            "settings": len(data["setting_items"]),
            "locked_shots": sum(1 for shot in shots if shot.get("approved_at")),
            # 3.3 节拍卡：交接方能看到作者原本的章节规划。
            "beats": len(data["story"].get("beats") or []),
        },
        "path_covered": meta.get("path_covered", 0),
        "path_total": meta.get("path_total", 0),
        "files": files,
        # 把阻断信息写进包：交接出去之后没人能回系统里查，
        # 包本身必须自证「这批分镜是否完整」。
        "blocking_codes": data.get("blocking_codes", []),
        "blocking_errors": data.get("blocking_errors", []),
    }


def render_readme(data: dict[str, Any], manifest: dict[str, Any]) -> str:
    counts = manifest["counts"]
    covered = manifest["path_covered"]
    total = manifest["path_total"]
    blocking = manifest["blocking_errors"]

    lines: list[str] = [
        f"# {data['project']['title']} · 分镜交接包",
        "",
        f"- 导出时间：{data['exported_at']}",
        f"- 场次：{total} 个（已覆盖 {covered} 个）",
        f"- 镜头：{counts['shots']} 个（已锁定 {counts['locked_shots']} 个）",
        f"- 视觉设定：{counts['settings']} 张卡",
        f"- 节拍卡：{counts.get('beats', 0)} 张（作者的章节规划）",
        "",
    ]

    if blocking:
        lines += [
            "## 先看这个：本包不完整",
            "",
            "导出时仍有阻断问题，以下场次或引用可能缺失，出图前先补齐：",
            "",
            *[f"- {message}" for message in blocking],
            "",
        ]

    lines += [
        "## 操作顺序",
        "",
        "1. **先建参考图**（只做一次）",
        "   打开 `bible/settings.md`，按每张卡的「三视图提示词」生成角色三视图、",
        "   场景图、道具图。存进 `reference-images/<LOCK-ID>/`，文件名随意，",
        "   但**同一个角色/场景的所有图放同一目录**。",
        "",
        "2. **逐镜出图**（按 `shots/` 里的编号顺序）",
        "   每个 `shots/NNN-*.md` 是一镜。把这个文件里的：",
        "   - 「正向提示词」整段复制进生图工具",
        "   - 「负向提示词」填进负面框",
        "   - 「参考图」按列出的顺序逐张贴上（顺序有意义，见下）",
        "",
        "3. **对照检查**",
        "   每镜页底部的「本镜检查结果」列了自动校验出的问题。",
        "   `error` 级别的先修再出图，`warning` 级别的出图后肉眼确认。",
        "",
        "## 贴图规则",
        "",
        "- **顺序不能乱**：页面上「参考图」列表的 1、2、3 就是贴图顺序。",
        "  主体（人物）先贴，环境（场景）后贴——反了容易让模型把背景当主体。",
        "- **每张图有明确职责**：列表里写了「控制：外貌、体态」这类说明。",
        "  职责不同就别合并到一张图上，一张图只能控制一件事。",
        "- **锁定词不要改写**：`bible/settings.md` 里的「锁定词」必须原样出现在",
        "  提示词里。改一个字，跨镜一致性就断了。",
        "",
        "## 目录说明",
        "",
        "```",
        "manifest.json                 机器可读索引",
        "README.md                     本文件",
        "story/story.md                故事正文（当前路径）",
        "bible/settings.md             视觉设定与锁定词",
        "shots/001-*.md                逐镜交付页",
        "shots/checks.json             全量自动校验结果",
        "reference-images/             参考图目录（按锁定词 ID 分组）",
        "```",
        "",
        "## 常见问题",
        "",
        "- **人物不一致**：先确认三视图是否覆盖了正面/侧面/背面，再确认锁定词有没有被改。",
        "- **画面太满**：负向词里加了 `cluttered`，如果还满就把环境块砍短。",
        "- **风格跑偏**：检查画风是否统一；跨镜换画风是最常见的返工原因。",
        "",
    ]
    return "\n".join(lines)


def render_story(data: dict[str, Any]) -> str:
    nodes = data["story"]["nodes"]
    beats = data["story"].get("beats") or []
    missing_ids = {item["id"] for item in data["meta"]["missing_content_nodes"]}
    lines: list[str] = [f"# {data['project']['title']}", ""]
    for index, node in enumerate(nodes, start=1):
        lines += [f"## {index}. {node['title']}", ""]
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
            lines += ["> 缺正文，以下为摘要。", "", node.get("summary") or "", ""]
        else:
            lines += [node.get("content") or "", ""]
    return "\n".join(lines)


def render_settings(data: dict[str, Any]) -> str:
    settings = data["setting_items"]
    lines: list[str] = ["# 视觉设定", ""]
    for item_type, label in TYPE_LABELS.items():
        group = [item for item in settings if item["type"] == item_type]
        lines += [f"## {label}", ""]
        if not group:
            lines += ["（暂无）", ""]
            continue
        for item in group:
            lines += [f"### {item['name']}", ""]
            for key, caption in (
                ("role", "定位"),
                ("description", "描述"),
                ("appearance", "外貌/外观"),
                ("outfit", "服装"),
            ):
                if item.get(key):
                    lines.append(f"- **{caption}**：{item[key]}")
            if item.get("traits"):
                lines.append(
                    "- **特征**："
                    + "、".join(
                        f"{key}={value}" for key, value in item["traits"].items()
                    )
                )

            locks = item.get("lock_words") or []
            if locks:
                lines += ["", "**锁定词（必须原样出现在提示词里）**", ""]
                for lock in locks:
                    lock_id = lock.get("id") or "-"
                    label_text = lock.get("label") or ""
                    controls = "、".join(lock.get("controls") or [])
                    folder = lock_folder_name(lock_id, label_text)
                    lines.append(f"- `{lock_id}` {label_text}")
                    lines.append(f"  - 词：`{lock.get('words') or ''}`")
                    if controls:
                        lines.append(f"  - 控制：{controls}")
                    lines.append(f"  - 参考图目录：`reference-images/{folder}/`")
                lines.append("")

            if item.get("three_view_prompt"):
                lines += ["**三视图提示词**", "", "```", item["three_view_prompt"], "```", ""]
            views = item.get("view_prompts") or {}
            if views:
                lines += ["**各视角提示词**", ""]
                for view, prompt in views.items():
                    lines.append(f"- {view}：`{prompt}`")
                lines.append("")
            if item.get("tags"):
                lines.append("- **一致性标签**：" + "、".join(item["tags"]))
            images = item.get("reference_images") or []
            if images:
                lines.append("- **已上传参考图**：")
                for image in images:
                    lines.append(f"  - `{image['path']}`")
            lines.append("")
    return "\n".join(lines)


def render_shot_page(
    shot: dict[str, Any],
    *,
    data: dict[str, Any],
    checks: dict[str, Any] | None,
) -> str:
    blocks = shot.get("prompt_blocks") or {}
    names = {
        item["id"]: item["name"] for item in data["setting_items"]
    }
    order = int(shot.get("order_index") or 0)
    locked = bool(shot.get("approved_at"))

    lines: list[str] = [
        f"# 镜头 {order:03d}",
        "",
        f"- 状态：{'已锁定' if locked else '未锁定'}",
    ]
    node_id = shot.get("node_id")
    if node_id:
        node_title = next(
            (
                node["title"]
                for node in data["story"]["nodes"]
                if node["id"] == node_id
            ),
            None,
        )
        if node_title:
            lines.append(f"- 所属场次：{node_title}")
    if shot.get("shot_type") or shot.get("angle"):
        lines.append(
            f"- 景别/角度：{shot.get('shot_type') or '—'} / {shot.get('angle') or '—'}"
        )
    if shot.get("camera_motion") or shot.get("focal_length"):
        lines.append(
            f"- 运镜/焦段：{shot.get('camera_motion') or '—'} / {shot.get('focal_length') or '—'}"
        )
    lines.append("")

    lines += ["## 旁白", "", shot.get("narration") or "（暂无旁白）", ""]

    lines += ["## 正向提示词（整段复制）", "", "```", shot.get("positive_prompt") or "", "```", ""]

    lines += ["## 负向提示词", "", "```", shot.get("negative_prompt") or "", "```", ""]

    lines += ["## 参考图（按顺序贴）", ""]
    bindings = shot.get("reference_bindings") or []
    binding_lines = describe_bindings(bindings, names)
    lines += binding_lines or ["（这一镜没有绑定参考图）"]
    lines.append("")

    if blocks:
        lines += ["## 8 块明细", ""]
        lines.append("| 块 | 内容 | 字数 |")
        lines.append("|---|---|---|")
        for key in BLOCK_ORDER:
            raw = blocks.get(key)
            # 排除块存的是词表数组而不是字符串；直接插进 Markdown 会变成
            # `['文字', '水印', ...]`，读起来像代码而不像清单。
            if isinstance(raw, (list, tuple)):
                value = "、".join(str(item).strip() for item in raw if str(item).strip())
            else:
                value = str(raw or "").strip()
            if not value:
                continue
            label = BLOCK_LABELS.get(key, key)
            lines.append(f"| {label} | {_cell(value)} | {len(value)} |")
        lines.append("")

    if shot.get("start_state") or shot.get("end_state"):
        lines += ["## 起止状态", ""]
        lines.append(f"- 开始：{shot.get('start_state') or '—'}")
        lines.append(f"- 结束：{shot.get('end_state') or '—'}")
        lines.append("")
    else:
        # 起止状态是跨镜接力的唯一凭据。整段不出现的话，出图的人
        # 不知道自己这一镜该从哪儿接、到哪儿停，只能凭猜。
        lines += [
            "## 起止状态",
            "",
            "> 这一镜没有填写起止状态。跨镜衔接缺少依据，出图前请回系统补上。",
            "",
        ]

    if checks:
        issues = checks.get("issues") or []
        errors = [issue for issue in issues if issue.get("level") == "error"]
        warnings = [issue for issue in issues if issue.get("level") == "warning"]
        lines += ["## 本镜检查结果", ""]
        if not issues:
            lines += ["自动校验未发现问题。", ""]
        else:
            if errors:
                lines += ["**必须先修（error）**", ""]
                for issue in errors:
                    lines.append(f"- `{issue.get('code')}` {issue.get('message')}")
                    if issue.get("fix_hint"):
                        lines.append(f"  - 怎么改：{issue['fix_hint']}")
                lines.append("")
            if warnings:
                lines += ["**出图后确认（warning）**", ""]
                for issue in warnings:
                    lines.append(f"- `{issue.get('code')}` {issue.get('message')}")
                lines.append("")

    return "\n".join(lines)


def _cell(value: Any) -> str:
    text = str(value or "").strip().replace("|", "\\|").replace("\n", " ")
    return text or "—"


def build_handoff_zip(data: dict[str, Any], checks: dict[str, Any]) -> bytes:
    """打成交接包 v2。

    `checks` 是 `export_check` 的结果；阻断信息直接写进 manifest，
    因为包一旦交付出去，接收方没有系统可查「这批是否完整」。
    """
    settings = get_settings()
    upload_root = Path(settings.upload_dir)
    # 注意键名是 `shot_checks` 而不是 `shots`：后者是镜头列表本身。
    shot_checks = checks.get("shot_checks") or {}

    files: list[str] = []
    shot_pages: list[tuple[str, str]] = []
    for shot in data["shots"]:
        name = shot_filename(shot)
        # 同日重名（同场次两镜旁白都是「他抬头」）时补序号，避免覆盖
        while any(existing == f"shots/{name}" for existing in files):
            name = f"_{name}"
        path = f"shots/{name}"
        files.append(path)
        shot_pages.append(
            (
                path,
                render_shot_page(
                    shot,
                    data=data,
                    checks=shot_checks.get(shot["id"]),
                ),
            )
        )

    manifest = build_manifest(
        {**data, **checks},
        files=[
            "manifest.json",
            "README.md",
            "story/story.md",
            "bible/settings.md",
            "shots/checks.json",
            *[path for path, _ in shot_pages],
        ],
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2)
        )
        archive.writestr("README.md", render_readme(data, manifest))
        archive.writestr("story/story.md", render_story(data))
        archive.writestr("bible/settings.md", render_settings(data))
        archive.writestr(
            "shots/checks.json", json.dumps(checks, ensure_ascii=False, indent=2)
        )
        for path, content in shot_pages:
            archive.writestr(path, content)

        _add_reference_images(archive, data, upload_root)

    return buffer.getvalue()


def _add_reference_images(
    archive: zipfile.ZipFile, data: dict[str, Any], upload_root: Path
) -> None:
    """参考图按锁定词 ID 分目录。

    目录名用 `LOCK-xxx` 而不是中文名：这批图要按目录批量喂给生图工具，
    路径里有空格和中文时命令行容易出问题。
    """
    for item in data["setting_items"]:
        locks = item.get("lock_words") or []
        folder = (
            lock_folder_name(
                str(locks[0].get("id") or ""), str(locks[0].get("label") or "")
            )
            if locks
            else slugify(item["name"], fallback="misc")
        )
        for image in item.get("reference_images") or []:
            path = image.get("path", "")
            if not path.startswith("/uploads/"):
                continue
            source = upload_root / path.removeprefix("/uploads/")
            if not source.is_file():
                continue
            archive.write(source, arcname=f"reference-images/{folder}/{source.name}")