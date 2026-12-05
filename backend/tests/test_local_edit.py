"""3.9 局部 AI 编辑：选区锚定与「选区外不许变」。

这里的测试刻意分成两层：

- **纯函数层**（`strip_context_echo` / `check_selection_only` /
  `splice_suggestion`）：不碰数据库，把最容易写错的边界钉死；
- **接口层**：确认预览不写库、采纳写库且走乐观锁、非法选区被拒。

不测「模型改得好不好」——那要靠人工盲评，纯 fake provider 只能验结构。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.errors import AppError
from app.models import Node
from app.services import agent_save, local_edit

PROJECTS_URL = "/api/v1/projects"
# 节点级端点挂在 /api/v1/nodes 下，不带 projects 前缀。
NODES_URL = "/api/v1/nodes"


# --- 纯函数 -----------------------------------------------------------------

CONTENT = "他推开门，雨声灌进来。屋里没有开灯。桌上有半杯冷掉的茶。"


def test_splice_only_replaces_selection() -> None:
    start, end = CONTENT.index("屋里没有开灯"), CONTENT.index("屋里没有开灯") + len(
        "屋里没有开灯"
    )
    spliced = local_edit.splice_suggestion(CONTENT, start, end, "屋内的灯没有亮")
    assert spliced == CONTENT[:start] + "屋内的灯没有亮" + CONTENT[end:]
    # 选区外逐字不变——这是「局部」的定义。
    assert spliced[:start] == CONTENT[:start]
    assert spliced[-len(CONTENT[end:]) :] == CONTENT[end:]


def test_strip_context_echo_removes_trailing_before_context() -> None:
    before = "他推开门，雨声灌进来。"
    after = "桌上有半杯冷掉的茶。"
    suggestion = before + "屋里的灯没有亮。"
    text, stripped = local_edit.strip_context_echo(suggestion, before, after)
    assert stripped is True
    assert text == "屋里的灯没有亮。"


def test_strip_context_echo_removes_trailing_after_context() -> None:
    before = "他推开门，雨声灌进来。"
    after = "桌上有半杯冷掉的茶。"
    suggestion = "屋里的灯没有亮。" + after
    text, stripped = local_edit.strip_context_echo(suggestion, before, after)
    assert stripped is True
    assert text == "屋里的灯没有亮。"


def test_strip_context_echo_leaves_normal_text_alone() -> None:
    text, stripped = local_edit.strip_context_echo(
        "屋里的灯没有亮。", "他推开门，雨声灌进来。", "桌上有半杯冷掉的茶。"
    )
    assert stripped is False
    assert text == "屋里的灯没有亮。"


def test_check_rejects_empty_suggestion() -> None:
    reason = local_edit.check_selection_only(CONTENT, 0, 5, "   ")
    assert reason is not None
    assert "空" in reason


def test_check_rejects_truncated_suggestion() -> None:
    original = CONTENT
    reason = local_edit.check_selection_only(original, 0, len(original), "他推开门。")
    assert reason is not None
    assert "截断" in reason


def test_check_rejects_runaway_expansion() -> None:
    original = "他推开门。"
    reason = local_edit.check_selection_only(
        original, 0, len(original), "他推开门。" * 20
    )
    assert reason is not None
    assert "超出局部编辑" in reason


def test_check_accepts_similar_length() -> None:
    original = "屋里没有开灯。"
    assert local_edit.check_selection_only(original, 0, len(original), "屋内一片漆黑。") is None


def test_normalize_range_rejects_out_of_bounds() -> None:
    with pytest.raises(AppError) as excinfo:
        local_edit._normalize_range("短句", 0, 99)
    assert excinfo.value.code == "LOCAL_EDIT_RANGE_INVALID"


def test_normalize_range_rejects_reversed_range() -> None:
    with pytest.raises(AppError) as excinfo:
        local_edit._normalize_range("短句", 2, 1)
    assert excinfo.value.code == "LOCAL_EDIT_RANGE_INVALID"


def test_normalize_range_rejects_too_long_selection() -> None:
    long_text = "字" * (local_edit.MAX_SELECTION_CHARS + 10)
    with pytest.raises(AppError) as excinfo:
        local_edit._normalize_range(long_text, 0, len(long_text))
    assert excinfo.value.code == "LOCAL_EDIT_SELECTION_TOO_LONG"


def test_prompt_asks_model_not_to_rewrite_context() -> None:
    system, user = local_edit.build_local_edit_prompt(
        selected="屋里没有开灯。", before="他推开门。", after="桌上有茶。", intent="tighten"
    )
    assert "只输出改写后的这一段" in system
    # 上下文必须明确标成「不要重写」，否则模型会顺手把前后文一起润了。
    assert "不要重写" in user
    assert "精简" in user


# --- 接口层 -----------------------------------------------------------------


def _project_with_content(client: TestClient, content: str = CONTENT) -> tuple[str, str]:
    project = client.post(PROJECTS_URL, json={"title": "局部编辑项目"})
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]

    root = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "第一章", "summary": "开场", "parent_id": None},
    )
    assert root.status_code == 201, root.text
    node_id = root.json()["id"]

    saved = client.patch(f"{NODES_URL}/{node_id}", json={"content": content})
    assert saved.status_code == 200, saved.text
    return project_id, node_id


def _content_of(client: TestClient, project_id: str, node_id: str) -> str:
    """节点列表接口不带正文，正文要从树里取。"""
    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree")
    assert tree.status_code == 200, tree.text
    for item in tree.json()["nodes"]:
        if item["id"] == node_id:
            return item.get("content") or ""
    raise AssertionError(f"树里找不到节点 {node_id}")


def test_local_edit_preview_does_not_write(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, node_id = _project_with_content(client)
    start = CONTENT.index("屋里没有开灯")
    end = start + len("屋里没有开灯。")

    def fake_run(**kwargs):
        selected = CONTENT[kwargs["selection_start"] : kwargs["selection_end"]]
        # 切出来的必须正好是选区那一段，一个标点都不多不少。
        assert selected == "屋里没有开灯。"
        return local_edit.LocalEditResult(
            text=CONTENT.replace("屋里没有开灯。", "屋内的灯没有亮。"),
            suggestion="屋内的灯没有亮。",
            meta=_meta(),
            selection_start=kwargs["selection_start"],
            selection_end=kwargs["selection_end"],
            base_content_hash="hash",
        )

    monkeypatch.setattr(local_edit, "run_local_edit", fake_run)
    response = client.post(
        f"{NODES_URL}/{node_id}/content:local-edit",
        json={"selection_start": start, "selection_end": end, "preview": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["suggestion"] == "屋内的灯没有亮。"
    assert body["selection_start"] == start
    assert body["selection_end"] == end

    assert _content_of(client, project_id, node_id) == CONTENT, "预览不能改动正文"


def test_local_edit_apply_writes_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """预览不写、采纳才写，且写入的内容是拼回后的完整正文。"""
    project_id, node_id = _project_with_content(client)
    start = CONTENT.index("屋里没有开灯")
    end = start + len("屋里没有开灯。")
    new_content = CONTENT.replace("屋里没有开灯。", "屋内的灯没有亮。")

    def fake_run(**kwargs):
        return local_edit.LocalEditResult(
            text=new_content,
            suggestion="屋内的灯没有亮。",
            meta=_meta(),
            selection_start=kwargs["selection_start"],
            selection_end=kwargs["selection_end"],
            base_content_hash=agent_save.content_hash(CONTENT),
        )

    monkeypatch.setattr(local_edit, "run_local_edit", fake_run)
    response = client.post(
        f"{NODES_URL}/{node_id}/content:local-edit",
        json={
            "selection_start": start,
            "selection_end": end,
            "preview": False,
        },
    )
    assert response.status_code == 200, response.text
    assert _content_of(client, project_id, node_id) == new_content


def test_local_edit_rejects_bad_range(client: TestClient) -> None:
    project_id, node_id = _project_with_content(client)
    response = client.post(
        f"{NODES_URL}/{node_id}/content:local-edit",
        json={"selection_start": 0, "selection_end": 9999},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "LOCAL_EDIT_RANGE_INVALID"


def test_local_edit_rejects_empty_content(client: TestClient) -> None:
    project = client.post(PROJECTS_URL, json={"title": "空项目"})
    project_id = project.json()["id"]
    node = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": "空章", "summary": "空", "parent_id": None},
    )
    node_id = node.json()["id"]
    response = client.post(
        f"{NODES_URL}/{node_id}/content:local-edit",
        json={"selection_start": 0, "selection_end": 3},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CONTENT_REQUIRED"


def _meta():
    from app.schemas import GenerationMeta

    return GenerationMeta(
        provider="fake",
        model="fake-content",
        prompt_tokens=1,
        completion_tokens=1,
        latency_ms=1,
    )