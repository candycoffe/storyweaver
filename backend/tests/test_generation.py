"""W2：故事圣经 / 风格卡生成接口与上下文提示词。"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.llm.base import LLMResult
from app.llm.context import build_story_bible_prompt, build_style_cards_prompt
from app.llm.generation_settings import render_generation_settings
from app.models import LLMCall, Project
from app.schemas import GenerationSettings


def _create_project(client, title: str = "生成测试项目") -> dict:
    response = client.post(
        "/api/v1/projects",
        json={
            "title": title,
            "inspiration": "雨夜旧书店里出现一本不该存在的书。",
            "theme": "记忆与选择。",
        },
    )
    assert response.status_code == 201
    return response.json()


def test_story_bible_generate(client) -> None:
    project = _create_project(client)
    response = client.post(
        f"/api/v1/projects/{project['id']}/story-bible:generate",
        json={"instruction": "更悬疑一点"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["story_bible"]["logline"]
    assert body["meta"]["model"]


def test_style_cards_generate_both(client) -> None:
    project = _create_project(client)
    response = client.post(
        f"/api/v1/projects/{project['id']}/style-cards:generate",
        json={"kind": "both", "instruction": "更冷一点"},
    )
    assert response.status_code == 200
    body = response.json()
    assert set(body["cards"]) == {"writing", "visual"}
    assert body["cards"]["writing"]["style"]["narrative_voice"]


def test_style_cards_generate_writing_only(client) -> None:
    project = _create_project(client)
    response = client.post(
        f"/api/v1/projects/{project['id']}/style-cards:generate",
        json={"kind": "writing"},
    )
    assert response.status_code == 200
    assert set(response.json()["cards"]) == {"writing"}


def test_style_cards_accept_current_form_context(client) -> None:
    project = _create_project(client)
    response = client.post(
        f"/api/v1/projects/{project['id']}/style-cards:generate",
        json={
            "kind": "writing",
            "instruction": "更冷一点",
            "writing": {
                "presets": ["悬疑", "冷硬派"],
                "custom_presets": ["双线叙事"],
                "description": "短句为主，少形容词。",
                "sample": "灯亮着，他没抬头。",
            },
            "visual": {
                "presets": ["胶片"],
                "custom_presets": [],
                "description": "低饱和，雨夜。",
            },
        },
    )
    assert response.status_code == 200, response.text
    assert set(response.json()["cards"]) == {"writing"}


def test_style_card_audit_returns_rules_and_conflicts(client) -> None:
    project = _create_project(client)
    sample = (
        "他在步入社会的那一年，身体开始长出不属于自己的东西："
        "牙齿、硬块，还有一件像旧毛衣一样黏在锁骨下的活物。"
        "它随“我”的呼吸起伏，像一根没剪干净的线头。"
        "怪物化像慢性病一样在城市里扩散。"
    )
    response = client.post(
        f"/api/v1/projects/{project['id']}/style-card:audit",
        json={
            "writing_style": {
                "presets": ["冷幽默讽刺", "白描"],
                "style": {
                    "narrative_voice": "第三人称限知",
                    "prohibitions": "形容词堆叠；连续比喻；成段内心戏",
                    "granularity": "summary",
                },
                "sample": sample,
            },
            "story_bible": {
                "logline": sample,
                "characters": "他：刚步入社会。叙述紧贴他的动作。",
            },
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["granularity"] == "summary"
    assert len(body["rules"]) >= 4
    assert any("相似度" in warning for warning in body["warnings"])
    assert any("第三人称" in warning for warning in body["warnings"])


def test_generation_unknown_project(client) -> None:
    response = client.post(
        "/api/v1/projects/not-a-project/story-bible:generate",
        json={},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"


def test_generation_logs_llm_call(
    client, db_session: sessionmaker
) -> None:
    project = _create_project(client)
    client.post(
        f"/api/v1/projects/{project['id']}/story-bible:generate",
        json={},
    )
    rows = db_session.scalars(
        select(LLMCall).where(LLMCall.project_id == project["id"])
    ).all()
    assert len(rows) == 1
    assert rows[0].endpoint == "story-bible:generate"
    assert rows[0].status == "success"
    assert rows[0].model


def test_generation_rejects_invalid_schema(client, monkeypatch) -> None:
    class BadProvider:
        name = "bad"
        model = "bad"

        def generate_text(
            self, *, system: str, user: str, max_tokens: int, **kwargs: Any
        ) -> LLMResult:
            return LLMResult(text="x", model=self.model)

        def generate_json(
            self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
        ) -> LLMResult:
            return LLMResult(text='{"nope": true}', model=self.model)

    monkeypatch.setattr(
        "app.routers.projects.build_provider", lambda settings: BadProvider()
    )
    project = _create_project(client)
    response = client.post(
        f"/api/v1/projects/{project['id']}/story-bible:generate",
        json={},
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "LLM_INVALID_SCHEMA"


def test_context_prompts_include_project_and_instruction() -> None:
    project = Project(
        title="雨夜书店",
        inspiration="一本不该存在的书",
        theme="记忆与选择",
        writing_style_json=json.dumps({"presets": ["悬疑"]}, ensure_ascii=False),
        visual_style_json=json.dumps({"presets": ["胶片"]}, ensure_ascii=False),
        story_bible_json=json.dumps({"logline": "旧梗概"}, ensure_ascii=False),
    )

    system, user = build_story_bible_prompt(project, "更悬疑")
    assert "故事圣经" in system
    assert "雨夜书店" in user
    assert "悬疑" in user
    assert "更悬疑" in user
    assert "logline" in user

    _, style_user = build_style_cards_prompt(project, "both", "更冷")
    assert "writing" in style_user
    assert "visual" in style_user
    assert "更冷" in style_user


def test_style_prompt_prefers_current_unsaved_form_context() -> None:
    project = Project(
        title="雨夜书店",
        inspiration="一本不该存在的书",
        theme="记忆与选择",
        writing_style_json=json.dumps({"presets": ["旧预设"]}, ensure_ascii=False),
        visual_style_json=json.dumps({"presets": ["旧画风"]}, ensure_ascii=False),
        story_bible_json=json.dumps({"logline": "旧梗概"}, ensure_ascii=False),
    )

    _, user = build_style_cards_prompt(
        project,
        "writing",
        "更克制",
        writing_context={
            "presets": ["悬疑", "冷硬派"],
            "custom_presets": ["双线叙事"],
            "style": {
                "narrative_voice": "第一人称限知",
                "syntax": "短句为主，少形容词。",
            },
            "sample": "灯亮着，他没抬头。",
        },
    )

    assert "悬疑" in user
    assert "冷硬派" in user
    assert "双线叙事" in user
    assert "叙述声音" in user
    assert "第一人称限知" in user
    assert "句法与节奏" in user
    assert "短句为主" in user
    assert "灯亮着" in user
    assert "必须保留用户已选预设" in user
    assert "旧预设" not in user
    assert "旧画风" not in user
    assert "旧梗概" in user
    assert "只用于提炼文笔/视觉特征" in user
    assert "严禁写入人物姓名" in user


def test_style_generation_uses_override_or_project_default(
    client, monkeypatch
) -> None:
    captured: list[str] = []

    class CapturingProvider:
        name = "capture"
        model = "capture"

        def generate_text(
            self, *, system: str, user: str, max_tokens: int, **kwargs: Any
        ) -> LLMResult:
            captured.append(user)
            return LLMResult(text="x", model=self.model)

        def generate_json(
            self, *, system: str, user: str, max_tokens: int, task: str, **kwargs: Any
        ) -> LLMResult:
            captured.append(user)
            return LLMResult(
                text=json.dumps(
                    {
                        "writing": {
                            "presets": [],
                            "style": {"narrative_voice": "x"},
                            "sample": "y",
                        }
                    }
                ),
                model=self.model,
            )

    monkeypatch.setattr(
        "app.routers.projects.build_provider", lambda settings: CapturingProvider()
    )
    project = _create_project(client)

    response = client.post(
        f"/api/v1/projects/{project['id']}/style-cards:generate",
        json={"kind": "writing", "settings": {"rules": "仅本次规则"}},
    )
    assert response.status_code == 200, response.text
    assert "仅本次规则" in captured[-1]

    client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"generation_settings": {"rules": "项目默认规则"}},
    )
    response = client.post(
        f"/api/v1/projects/{project['id']}/style-cards:generate",
        json={"kind": "writing"},
    )
    assert response.status_code == 200, response.text
    assert "项目默认规则" in captured[-1]
    assert "仅本次规则" not in captured[-1]


def test_generation_settings_roundtrip(client) -> None:
    response = client.post(
        "/api/v1/projects",
        json={
            "title": "设置测试",
            "generation_settings": {
                "presets": ["悬疑", "冷硬派"],
                "rules": "不解释主题",
                "limits": "第一人称过去时",
                "reference_text": "参考这段语感",
            },
        },
    )
    assert response.status_code == 201, response.text
    project = response.json()
    assert project["generation_settings"] == {
        "presets": ["悬疑", "冷硬派"],
        "constraints": None,
        "rules": "不解释主题",
        "limits": "第一人称过去时",
        "reference_text": "参考这段语感",
        "reference_node_ids": [],
        "granularity": "scene",
        "length_mode": "auto",
        "target_chars": None,
    }

    patched = client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"generation_settings": {"rules": "只保留动作"}},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["generation_settings"]["rules"] == "只保留动作"
    assert patched.json()["generation_settings"]["presets"] == []

    cleared = client.patch(
        f"/api/v1/projects/{project['id']}", json={"generation_settings": None}
    )
    assert cleared.status_code == 200
    assert cleared.json()["generation_settings"] is None


def test_style_options_and_profile_match(client) -> None:
    options = client.get("/api/v1/style-options")
    assert options.status_code == 200, options.text
    data = options.json()
    assert len(data["boards"]) == 7
    assert {board["id"] for board in data["boards"]} == {
        "genre_tone",
        "pov",
        "voice",
        "syntax",
        "diction",
        "dialogue",
        "paragraph",
    }
    assert data["default_prohibitions"]

    project = _create_project(client, "文风 v2 匹配")
    response = client.post(
        f"/api/v1/projects/{project['id']}/style-profile:match",
        json={
            "reference": "他在门口站了一会儿，雨从屋檐落下来。他没有敲门。",
            "profile": {},
            "prohibitions": [],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["boards"]) == 7
    assert all(board["recommended"] for board in body["boards"])
    assert body["sample"]
    assert "万能过渡词" in body["prohibitions_add"]
    assert body["meta"]["model"]


def test_generation_settings_preview_returns_counts(client) -> None:
    project = _create_project(client)
    response = client.post(
        f"/api/v1/projects/{project['id']}/generation-settings:preview",
        json={
            "constraints": "不新增主要人物\n单章不超过 800 字",
            "reference_text": "参考雨夜",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert "内容约束" in data["block"]
    assert data["counts"]["constraints"] == 2
    assert data["counts"]["reference_text"] == 4
    assert data["counts"]["nodes"] == 0
    # 12.15：设定卡引用已从正文设置移除，计数里不再有 settings。
    assert "settings" not in data["counts"]


def test_generation_settings_resolve_references_and_override(
    client, db_session
) -> None:
    project = _create_project(client)
    node = client.post(
        f"/api/v1/projects/{project['id']}/nodes",
        json={"title": "02 留在店里", "summary": "客人不肯走"},
    ).json()
    client.patch(
        f"/api/v1/nodes/{node['id']}",
        json={"content": "客人说他在等一个人。"},
    )
    # 建一张视觉设定卡：它不应再出现在正文设置块里（12.15 切割验证）。
    client.post(
        f"/api/v1/projects/{project['id']}/setting-items",
        json={"type": "character", "name": "林默", "description": "沉默的年轻人"},
    ).json()

    client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"generation_settings": {"rules": "默认规则", "presets": ["悬疑"]}},
    )

    project_row = db_session.get(Project, project["id"])
    assert project_row is not None

    default_block = render_generation_settings(db_session, project_row)
    assert "默认规则" in default_block
    assert "悬疑" in default_block

    override = GenerationSettings(
        rules="临时规则",
        limits="第一人称",
        reference_text="参考雨夜的语感",
        reference_node_ids=[node["id"]],
    )
    block = render_generation_settings(db_session, project_row, override)
    assert "临时规则" in block
    assert "默认规则" not in block
    assert "第一人称" in block
    assert "参考雨夜的语感" in block
    assert "02 留在店里" in block
    assert "客人说他在等一个人。" in block
    # 12.15：设定卡片段已从正文设置中移除。正文的人物信息只来自
    # 故事事实 characters 与叙事台账，设定卡只服务分镜提示词层。
    assert "人物「林默」" not in block
    assert "沉默的年轻人" not in block