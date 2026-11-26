"""W2 provider：本地 fake 与 DeepSeek（OpenAI 兼容）。"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.errors import AppError
from app.llm.base import LLMResult


def _estimate_tokens(text: str) -> int:
    """粗略估算 token，仅用于 fake provider 的日志。"""
    return max(1, len(text) // 4)


class FakeProvider:
    """不联网的确定性 provider；测试与本地演示默认使用。"""

    name = "fake"

    def __init__(self, *, model: str = "fake") -> None:
        self.model = model

    def generate_text(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        temperature: float | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        text = f"【假模型】{user.strip()[:240]}"
        return LLMResult(
            text=text,
            model=self.model,
            prompt_tokens=_estimate_tokens(system + user),
            completion_tokens=_estimate_tokens(text),
        )

    def generate_json(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        task: str,
        temperature: float | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        payload: Any
        if task == "candidates":
            count_match = re.search(r"候选数量[：:]\s*(\d+)", user)
            batch_match = re.search(r"批次[：:]\s*(\d+)", user)
            count = int(count_match.group(1)) if count_match else 3
            batch = int(batch_match.group(1)) if batch_match else 1
            payload = {
                "candidates": [
                    {
                        "title": f"假候选{batch}-{index + 1}",
                        "summary": f"第 {batch} 批的第 {index + 1} 个测试候选。",
                        "core": "验证候选生成与批次替换。",
                        "purpose": "测试",
                    }
                    for index in range(count)
                ]
            }
        elif task == "content_directions":
            payload = {
                "directions": [
                    {
                        "text": "把心理压成一句，其余用动作",
                        "reason": "当前正文心理描写偏多",
                    },
                    {
                        "text": "节奏更紧：把过渡压成一句",
                        "reason": "事件推进可以更快",
                    },
                    {
                        "text": "结尾停在动作上",
                        "reason": "避免总结与升华",
                    },
                ]
            }
        elif task == "story_bible":
            payload = {
                "logline": "一个用于测试的故事。",
                "characters": "主角：测试角色。",
                "world": "测试世界。",
                "tone": "克制。",
                "rules": "测试规则。",
                "ending_direction": "测试结局。",
            }
        elif task == "style_profile_match":
            payload = {
                "boards": [
                    {
                        "board_id": "genre_tone",
                        "recommended": "悬疑",
                        "reason": "测试推荐：信息差推进",
                        "custom_nomination": None,
                    },
                    {
                        "board_id": "pov",
                        "recommended": "第三人称限知",
                        "reason": "测试推荐：贴视角",
                        "custom_nomination": None,
                    },
                    {
                        "board_id": "voice",
                        "recommended": "克制",
                        "reason": "测试推荐：少解释",
                        "custom_nomination": None,
                    },
                    {
                        "board_id": "syntax",
                        "recommended": "短句推进",
                        "reason": "测试推荐：短句为主",
                        "custom_nomination": None,
                    },
                    {
                        "board_id": "diction",
                        "recommended": "日常白描",
                        "reason": "测试推荐：日常物件",
                        "custom_nomination": None,
                    },
                    {
                        "board_id": "dialogue",
                        "recommended": "少而潜台词",
                        "reason": "测试推荐：对白少",
                        "custom_nomination": None,
                    },
                    {
                        "board_id": "paragraph",
                        "recommended": "一段一件事",
                        "reason": "测试推荐：事件链",
                        "custom_nomination": None,
                    },
                ],
                "prohibitions_add": ["万能过渡词"],
                "sample": "假样例（不是参考片段的原文，验证回退）",
            }
        elif task == "style_cards":
            payload = {
                "writing": {
                    "presets": ["散文"],
                    "style": {
                        "narrative_voice": "第一人称限知，语气克制。",
                        "syntax": "短句为主，长短交错。",
                        "diction": "具体物件与日常细节。",
                        "dialogue": "对白简短，允许打断。",
                        "paragraph": "段落收在动作或物件上。",
                        "prohibitions": "不总结、不喊口号。",
                    },
                    "sample": "测试文风样例。",
                },
                "visual": {
                    "presets": ["胶片"],
                    "style": {
                        "medium": "35mm 胶片。",
                        "lighting": "低照度，窗缝硬光。",
                        "palette": "低饱和，冷绿与脏黄。",
                        "composition": "中近景，留白偏右。",
                        "texture": "颗粒，轻微过曝。",
                        "visual_prohibitions": "霓虹赛博、夸张广角。",
                    },
                },
            }
        elif task == "setting_item":
            payload = {
                "description": "假设定描述：用于测试设定生成链路。",
                "appearance": "假外观描述。",
                "outfit": "假服装描述。",
                "traits": {"age": "30", "gender": "未设定", "signature": "左眉疤"},
                "three_view_prompt": "正面/侧面/背面三视图，保持人物一致。",
                "view_prompts": {"front": "正面", "side": "侧面", "back": "背面"},
                "tags": ["假标签", "测试"],
            }
        elif task == "shots":
            payload = {
                "shots": [
                    {
                        "node_index": 1,
                        "narration": "假旁白一：雨夜，旧书店的灯还亮着。",
                        "visual_description": "雨夜街角旧书店，暖黄灯光。",
                        "shot_type": "全景",
                        "angle": "平视",
                        "composition": "书店居中",
                        "lighting": "暖黄店灯",
                        "mood": "潮湿、安静",
                        "character_ids": [],
                        "scene_id": None,
                        "positive_prompt": "雨夜旧书店，暖黄灯光，电影感",
                        "negative_prompt": "文字水印，畸形手指，低清晰度",
                        "continuity_note": "建立镜头",
                    },
                    {
                        "node_index": 1,
                        "narration": "假旁白二：门铃响了。",
                        "visual_description": "书店门口，铜铃轻晃。",
                        "shot_type": "近景",
                        "angle": "平视",
                        "composition": "铜铃居中",
                        "lighting": "店内暖光",
                        "mood": "紧张",
                        "character_ids": [],
                        "scene_id": None,
                        "positive_prompt": "旧书店铜铃近景，暖光",
                        "negative_prompt": "文字水印，低清晰度",
                        "continuity_note": "与上一镜同一空间",
                    },
                ]
            }
        elif task == "shot_narration":
            payload = {"narration": "假口语旁白：雨一直下，旧书店还亮着灯。"}
        elif task == "shot_prompt":
            payload = {
                "positive_prompt": "假正向提示词：雨夜旧书店，电影感，角色一致。",
                "negative_prompt": "假负向提示词：文字水印，畸形手指，低清晰度。",
            }
        else:
            payload = {"task": task, "ok": True}

        text = json.dumps(payload, ensure_ascii=False)
        return LLMResult(
            text=text,
            model=self.model,
            prompt_tokens=_estimate_tokens(system + user),
            completion_tokens=_estimate_tokens(text),
        )


class DeepSeekProvider:
    """DeepSeek / OpenAI 兼容的 `/chat/completions` 客户端。"""

    name = "deepseek"

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str,
        model: str,
        timeout_seconds: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._client = client or httpx.Client(timeout=timeout_seconds)

    def close(self) -> None:
        self._client.close()

    def _chat(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        json_mode: bool = False,
        temperature: float | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        if not self.api_key:
            raise AppError(
                503,
                "LLM_NOT_CONFIGURED",
                "未配置模型 API Key，请在 backend/.env 中设置",
                False,
            )

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "stream": False,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if temperature is not None:
            payload["temperature"] = temperature
        if thinking is not None:
            payload["thinking"] = {"type": "enabled" if thinking else "disabled"}

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        def post(body: dict[str, Any]) -> httpx.Response:
            return self._client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=body,
            )

        try:
            response = post(payload)
            # 某些模型/代理会拒绝 thinking/temperature；去掉后重试一次。
            if response.status_code == 400 and (
                "thinking" in payload or "temperature" in payload
            ):
                fallback = {
                    key: value
                    for key, value in payload.items()
                    if key not in ("thinking", "temperature")
                }
                response = post(fallback)
        except httpx.TimeoutException as exc:
            raise AppError(504, "LLM_TIMEOUT", "模型调用超时", True) from exc
        except httpx.HTTPError as exc:
            raise AppError(502, "LLM_UPSTREAM_ERROR", "模型服务连接失败", True) from exc

        if response.status_code in (401, 403):
            raise AppError(
                502, "LLM_AUTH_ERROR", "模型鉴权失败，请检查 API Key", False
            )
        if response.status_code == 429:
            raise AppError(429, "LLM_RATE_LIMITED", "模型请求过于频繁", True)
        if response.status_code >= 500:
            raise AppError(502, "LLM_UPSTREAM_ERROR", "模型服务暂时不可用", True)
        if response.status_code >= 400:
            detail = response.text[:200].strip() or "模型请求失败"
            raise AppError(502, "LLM_REQUEST_ERROR", detail, False)

        try:
            data = response.json()
        except ValueError as exc:
            raise AppError(502, "LLM_BAD_RESPONSE", "模型返回不是 JSON", True) from exc

        try:
            choice = data["choices"][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise AppError(
                502, "LLM_BAD_RESPONSE", "模型返回缺少 choices", True
            ) from exc

        if isinstance(choice, dict) and choice.get("finish_reason") == "length":
            raise AppError(
                502,
                "LLM_TRUNCATED",
                "模型输出被 max_tokens 截断，请重试或提高上限",
                True,
            )

        try:
            content = choice["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise AppError(
                502, "LLM_BAD_RESPONSE", "模型返回缺少文本内容", True
            ) from exc

        if not isinstance(content, str) or not content.strip():
            raise AppError(502, "LLM_EMPTY_RESPONSE", "模型返回空内容", True)

        usage = data.get("usage") or {}
        return LLMResult(
            text=content,
            model=str(data.get("model") or self.model),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )

    def generate_text(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        temperature: float | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        return self._chat(
            system=system,
            user=user,
            max_tokens=max_tokens,
            json_mode=False,
            temperature=temperature,
            thinking=thinking,
        )

    def generate_json(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        task: str,
        temperature: float | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        json_system = f"{system}\n\n只输出合法 JSON，不要 Markdown 代码块或额外解释。"
        return self._chat(
            system=json_system,
            user=user,
            max_tokens=max_tokens,
            json_mode=True,
            temperature=temperature,
            thinking=thinking,
        )