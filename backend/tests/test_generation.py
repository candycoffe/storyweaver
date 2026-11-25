"""W2：故事圣经 / 风格卡生成接口与上下文提示词。"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.llm.base import LLMResult
from app.llm.context import build_story_bible_prompt, build_style_cards_prompt
from app.models import LLMCall, Project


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
    assert body["cards"]["writing"]["description"]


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
            self, *, system: str, user: str, max_tokens: int
        ) -> LLMResult:
            return LLMResult(text="x", model=self.model)

        def generate_json(
            self, *, system: str, user: str, max_tokens: int, task: str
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
        story_bible_json=json.dumps({}, ensure_ascii=False),
    )

    _, user = build_style_cards_prompt(
        project,
        "writing",
        "更克制",
        writing_context={
            "presets": ["悬疑", "冷硬派"],
            "custom_presets": ["双线叙事"],
            "description": "短句为主，少形容词。",
            "sample": "灯亮着，他没抬头。",
        },
    )

    assert "悬疑" in user
    assert "冷硬派" in user
    assert "双线叙事" in user
    assert "短句为主" in user
    assert "灯亮着" in user
    assert "必须保留用户已选预设" in user
    assert "旧预设" not in user