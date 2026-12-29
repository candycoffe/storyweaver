"""视觉生成只取当前任务的依据，不要求作者反复摘录。"""

from __future__ import annotations

from app.llm.context import build_narration_prompt
from app.models import Node, Project, Shot
from app.schemas import dump_json_value


def test_narration_matches_this_shot_without_spoiling_future_plans():
    project = Project(
        title="车票",
        story_bible_json=dump_json_value({"ending_direction": "多年后成为名角"}),
    )
    node = Node(
        title="夜车", summary="递车票",
        content="开头的闲话。" * 300 + "她把红色车票压在搪瓷缸底下。" + "院子里风很大。" * 300,
    )
    _, user = build_narration_prompt(
        project=project,
        node=node,
        shot=Shot(visual_description="搪瓷缸底下露出车票", narration="她交出了票。"),
    )
    assert "红色车票" in user
    assert "她交出了票。" in user
    assert "多年后成为名角" not in user
    assert len(user) < 2400


def test_setting_from_alias_only_reads_current_path(client, monkeypatch):
    from app.llm import LLMService

    project_id = client.post("/api/v1/projects", json={"title": "夜车"}).json()["id"]
    url = f"/api/v1/projects/{project_id}"
    root = client.post(f"{url}/nodes", json={"title": "序", "summary": "开端"}).json()
    for text in ["小岚戴黑帽。", "小岚穿着红雨衣。"]:
        node = client.post(f"{url}/nodes", json={
            "parent_id": root["id"], "title": "选择", "summary": "岔口", "content": text,
        }).json()
    client.post(f"/api/v1/nodes/{node['id']}/select")
    item = client.post(f"{url}/setting-items", json={
        "name": "林岚", "type": "character", "traits": {"aliases": ["小岚"]},
    }).json()
    original = LLMService.generate_json
    prompts = []

    def capture(self, **kwargs):
        prompts.append(kwargs["user"])
        return original(self, **kwargs)

    monkeypatch.setattr(LLMService, "generate_json", capture)
    result = client.post(f"/api/v1/setting-items/{item['id']}/generate", json={})
    assert result.status_code == 200, result.text
    assert "红雨衣" in prompts[0]
    assert "黑帽" not in prompts[0]
