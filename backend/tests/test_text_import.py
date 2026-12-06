"""外部稿件导入（方案 §3.11 后半段）：解析、预览、落库。

两组不变量：

1. **预览不写库**——解析出错时不该留下任何节点；
2. **落库要么全成要么全不成**——半截章节链比导入失败更难清理。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.services.ai_cancel import is_cancelled  # noqa: F401  (保证模块可导入)
from app.services.text_import import CHAPTER_MAX_CHARS, parse_chapters

PROJECTS_URL = "/api/v1/projects"


def _project(client: TestClient, title: str = "导入") -> str:
    response = client.post(PROJECTS_URL, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _root(client: TestClient, project_id: str) -> str:
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes",
        json={"title": "序章", "summary": "开端", "core": "起点", "content": "起点正文"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _upload(
    client: TestClient,
    project_id: str,
    text: str,
    fmt: str = "auto",
    filename: str = "draft.md",
):
    return client.post(
        PROJECTS_URL + "/" + project_id + "/import:text:preview",
        params={"format": fmt},
        files={"file": (filename, text.encode("utf-8"), "text/plain")},
    )


def _tree(client: TestClient, project_id: str) -> dict:
    response = client.get(PROJECTS_URL + "/" + project_id + "/tree")
    assert response.status_code == 200, response.text
    return response.json()


def test_markdown_headings_split_chapters() -> None:
    """Markdown 按 # 标题切章；标题去掉井号。"""
    text = "# 第一章 雨夜\n正文一。\n\n# 第二章 旧照片\n正文二。"
    parsed = parse_chapters(text, fmt="md")
    assert parsed.detected == "markdown_heading"
    assert [item.title for item in parsed.chapters] == ["第一章 雨夜", "第二章 旧照片"]
    assert parsed.chapters[0].content == "正文一。"


def test_txt_chapter_keywords_split_chapters() -> None:
    """TXT 按「第 N 章」切；标题取关键字那一行。"""
    text = "第一章 起点\n正文一。\n第二章 转折\n正文二。"
    parsed = parse_chapters(text, fmt="txt")
    assert parsed.detected == "chapter_keyword"
    assert len(parsed.chapters) == 2
    assert parsed.chapters[1].title == "第二章 转折"


def test_plain_text_falls_back_to_blank_lines() -> None:
    """没有标记时按空行与长度切，并明确告知「请确认章节边界」。"""
    text = ("他推开门。\n\n" * 60).strip()
    parsed = parse_chapters(text, fmt="auto")
    assert parsed.detected == "blank_line"
    assert len(parsed.chapters) >= 1
    assert any("没有识别到章节标题" in item for item in parsed.warnings)


def test_long_chapter_is_truncated_with_warning() -> None:
    """单章超上限截断并留警告——不能静默少字。"""
    text = "第一章\n" + ("字" * (CHAPTER_MAX_CHARS + 50))
    parsed = parse_chapters(text, fmt="txt")
    assert parsed.chapters[0].truncated is True
    assert len(parsed.chapters[0].content) == CHAPTER_MAX_CHARS
    assert any("已截断" in item for item in parsed.warnings)


def test_preview_writes_nothing(client: TestClient) -> None:
    """预览阶段树接口节点数不变。"""
    project_id = _project(client)
    _root(client, project_id)
    before = len(_tree(client, project_id)["nodes"])

    response = _upload(client, project_id, "# 一\n正文\n\n# 二\n正文")
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["chapters"]) == 2
    assert body["total_chars"] > 0
    assert len(_tree(client, project_id)["nodes"]) == before


def test_empty_file_is_rejected(client: TestClient) -> None:
    project_id = _project(client)
    _root(client, project_id)
    response = _upload(client, project_id, "   \n\n  ")
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "IMPORT_EMPTY"


def test_apply_appends_and_selects_new_chain(client: TestClient) -> None:
    """应用后：节点按顺序挂在末端之下，活动路径切到新链末端。"""
    project_id = _project(client)
    root = _root(client, project_id)

    response = client.post(
        PROJECTS_URL + "/" + project_id + "/import:text:apply",
        json={
            "mode": "append",
            "chapters": [
                {"title": "第一章", "content": "正文一"},
                {"title": "第二章", "content": "正文二"},
            ],
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert len(body["node_ids"]) == 2
    assert body["mode"] == "append"
    # 导入不写版本、不排台账同步：接口必须如实回报。
    assert body["revisions_created"] == 0
    assert body["ledger_sync_queued"] == 0
    assert body["active_path"][-1] == body["node_ids"][-1]
    assert body["active_path"][0] == root

    tree = _tree(client, project_id)
    # 顺序的权威是 active_path 与父子关系，不是树接口的列表顺序——
    # 那个列表按 order_index 排，而 order_index 只在同级之间有意义。
    by_title = {item["title"]: item for item in tree["nodes"]}
    assert set(by_title) == {"序章", "第一章", "第二章"}, sorted(by_title)
    assert by_title["第一章"]["parent_id"] == root
    assert by_title["第二章"]["parent_id"] == by_title["第一章"]["id"]
    assert tree["active_path"] == [
        root,
        by_title["第一章"]["id"],
        by_title["第二章"]["id"],
    ], tree["active_path"]


def test_apply_branch_mode_keeps_nodes_off_active_path(client: TestClient) -> None:
    """旁支模式：节点建成 branch，活动路径不变。"""
    project_id = _project(client)
    root = _root(client, project_id)
    before_path = _tree(client, project_id)["active_path"]

    response = client.post(
        PROJECTS_URL + "/" + project_id + "/import:text:apply",
        json={"mode": "branch", "chapters": [{"title": "另一版", "content": "另起"}]},
    )
    assert response.status_code == 201, response.text
    after = _tree(client, project_id)
    assert after["active_path"] == before_path
    created = next(item for item in after["nodes"] if item["title"] == "另一版")
    assert created["status"] == "branch"
    assert created["parent_id"] == root


def test_apply_without_root_is_rejected(client: TestClient) -> None:
    """没有根节点时导入无处可挂，明确报错而不是自建根。"""
    project_id = _project(client)
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/import:text:apply",
        json={"chapters": [{"title": "第一章", "content": "正文"}]},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "IMPORT_NEEDS_ROOT"


def test_apply_is_atomic(client: TestClient) -> None:
    """有一条不合法就整批不落库。"""
    project_id = _project(client)
    _root(client, project_id)
    before = len(_tree(client, project_id)["nodes"])

    response = client.post(
        PROJECTS_URL + "/" + project_id + "/import:text:apply",
        json={
            "chapters": [
                {"title": "好的", "content": "正文"},
                {"title": "   ", "content": "正文"},
            ],
        },
    )
    assert response.status_code == 422, response.text
    assert len(_tree(client, project_id)["nodes"]) == before


def test_unknown_project_is_404(client: TestClient) -> None:
    response = _upload(client, "nope", "# 一\n正文")
    assert response.status_code == 404, response.text
