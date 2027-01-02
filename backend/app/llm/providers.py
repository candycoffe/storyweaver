"""W2 provider：本地 fake 与 DeepSeek（OpenAI 兼容）。"""

from __future__ import annotations

import codecs
import json
import re
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.errors import AppError
from app.llm.base import LLMResult


def _estimate_tokens(text: str) -> int:
    """粗略估算 token，仅用于 fake provider 的日志。"""
    return max(1, len(text) // 4)


# 局部改写提示词里的片段标记（见 services/local_edit.py）。
_LOCAL_EDIT_MARKER = "【需要改写的片段】"


def _extract_selected_segment(user: str) -> str | None:
    """从局部改写提示词里取出待改片段；不是该任务时返回 None。

    按标记切而不是按行号猜：提示词里同时有上文、下文和四条要求，
    只有这一段是模型该输出的东西。
    """
    index = user.find(_LOCAL_EDIT_MARKER)
    if index < 0:
        return None
    rest = user[index + len(_LOCAL_EDIT_MARKER) :]
    # 片段后面紧跟「【下文｜...】」或「【要求】」，两者都可能是空的。
    for stop in ("【下文", "【要求】"):
        cut = rest.find(stop)
        if cut >= 0:
            rest = rest[:cut]
    return rest.strip()


def _fake_polish(text: str) -> str:
    """确定性的「等长改写」，仅供 fake provider。

    为什么不是原样返回：原样返回会让前端判定「没有改动」而禁用采纳按钮，
    E2E 就走不到保存那一步；而返回随机文本又会让「选区外逐字不变」这条
    断言的期望值无法预测。折中办法是做一次可预期的替换——
    长度接近、内容明显不同、且包含一个能被断言的特征词。
    """
    polished = text
    # 做几处常见的中文紧缩，让结果读起来像改写而非乱码。
    for old, new in (
        ("没有", "没"),
        ("放着", "搁着"),
        ("冷掉", "凉透"),
        ("站着", "立着"),
    ):
        polished = polished.replace(old, new)
    if polished == text:
        # 没命中任何替换时加一个前缀，保证「有改动」成立且长度仍在窗口内。
        polished = "忽然，" + text
    return polished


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
        # 局部改写（§3.9）单独处理：它是「给定片段、只回这一段」的任务，若也
        # 走下面的 `【假模型】+ 前 240 字`，回显的是整段 prompt（含上文与
        # 要求），长度可达原文十几倍，会被 `LOCAL_EDIT_OUT_OF_SELECTION`
        # 的「超过 3 倍即疑似整章扩写」规则正确拒绝——于是 E2E 永远拿不到
        # 可采纳的建议，看起来像功能坏了。这里按标记切出片段，做一次确定
        # 性的等长改写，让测试能覆盖完整链路。
        selected = _extract_selected_segment(user)
        if selected is not None:
            text = _fake_polish(selected)
            return LLMResult(
                text=text,
                model=self.model,
                prompt_tokens=_estimate_tokens(system + user),
                completion_tokens=_estimate_tokens(text),
            )

        text = f"【假模型】{user.strip()[:240]}"
        return LLMResult(
            text=text,
            model=self.model,
            prompt_tokens=_estimate_tokens(system + user),
            completion_tokens=_estimate_tokens(text),
        )

    def generate_text_stream(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        on_delta: Callable[[str], None],
        temperature: float | None = None,
        thinking: bool | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> LLMResult:
        """确定性分块流：测试与 E2E 不花钱，也能覆盖逐段到达。

        每块之间 sleep 4ms：不 sleep 的话所有块会在同一毫秒内进队列，
        「流式有没有真的边生成边发」就测不出来。
        """
        selected = _extract_selected_segment(user)
        text = (
            _fake_polish(selected)
            if selected is not None
            else f"【假模型】{user.strip()[:240]}"
        )
        # 间隔可配：测试保持 4ms；压测拉到 25ms 模拟真实模型的吐字节奏。
        from app.config import get_settings

        delay_seconds = max(0, int(get_settings().fake_stream_chunk_delay_ms)) / 1000
        for start in range(0, len(text), 12):
            if should_stop is not None and should_stop():
                raise AppError(499, "AI_CANCELLED", "生成已取消", False)
            on_delta(text[start : start + 12])
            if delay_seconds:
                time.sleep(delay_seconds)
        return LLMResult(
            text=text,
            model=self.model,
            prompt_tokens=_estimate_tokens(system + user),
            completion_tokens=_estimate_tokens(text),
        )

    @staticmethod
    def _shot_plan_shots(user: str) -> list[dict[str, Any]]:
        """按提示词里声明的批次范围生成假镜头。

        必须**真的**读批次范围（`序号从 N 开始`），不能恒返回 `node_index: 1`：
        那样第 2 批之后所有镜头都会落在批次外，测试夹具反而掩盖了
        「越界序号产出游离镜头」这个真实缺陷。
        """
        range_match = re.search(r"序号从 (\d+) 开始", user)
        start = int(range_match.group(1)) if range_match else 1
        indices = [
            int(value)
            for value in re.findall(r"^(\d+)\. ", user, re.M)
            if int(value) >= start
        ]
        span = sorted(set(indices)) or [start]

        templates = [
            (
                "establish",
                "全景",
                "平视",
                "三分",
                "固定",
                "35mm",
                "顺光",
                "潮湿",
                "书店居中，两侧留暗",
                "雨夜街角的旧书店",
                "前景雨帘，中景玻璃门，后景书架",
                "街上无人，店门虚掩",
                "门被推开一条缝",
                "假旁白：雨夜，旧书店的灯还亮着。",
            ),
            (
                "turn",
                "特写",
                "斜角",
                "中心对称",
                "推",
                "85mm",
                "侧光",
                "紧张",
                "铜铃占满画面",
                "门上的铜铃",
                "背景是虚化的店内暖光",
                "门缝开到一半",
                "铜铃停住，门半开",
                "假旁白：门铃响了。",
            ),
        ]
        shots: list[dict[str, Any]] = []
        for node_index in span:
            for (
                beat,
                shot_type,
                angle,
                composition,
                camera_motion,
                focal_length,
                lighting,
                mood,
                framing,
                subject,
                environment,
                start_state,
                end_state,
                narration,
            ) in templates:
                shots.append(
                    {
                        "node_index": node_index,
                        "beat": beat,
                        "shot_type": shot_type,
                        "angle": angle,
                        "composition": composition,
                        "camera_motion": camera_motion,
                        "focal_length": focal_length,
                        "lighting": lighting,
                        "mood": mood,
                        "framing": framing,
                        "subject": subject,
                        "expression": "",
                        "environment": environment,
                        "start_state": start_state,
                        "end_state": end_state,
                        "character_ids": [],
                        "scene_id": None,
                        "lock_ids": [],
                        "narration": f"{narration}（第{node_index}场）",
                    }
                )
        return shots

    @staticmethod
    def _ledger_patch_payload(user: str) -> dict[str, Any]:
        """按提示词里的固定标记生成一条可校验的假补丁。"""
        direction_match = re.search(
            r"【方向原文】\n(.+?)\n\n【用户理由】", user, re.S
        )
        direction = direction_match.group(1).strip() if direction_match else ""
        conflict_match = re.search(
            r"rule_id=([^｜\n]+)｜entity=([^｜\n]+)｜label=([^｜\n]+)｜"
            r"excerpt=([^｜\n]+)｜ledger=([^｜\n]+)",
            user,
        )
        if not conflict_match:
            return {
                "status": "needs_fix",
                "reason": "假模型没有找到可解释的台账冲突，请补充更具体的理由",
            }
        rule_id, entity, _label, _excerpt, ledger_entry = (
            item.strip() for item in conflict_match.groups()
        )
        quote = (direction.splitlines()[0] if direction else "").strip()[:100]
        if not quote:
            quote = direction[:100]
        evidence = {"direction_quote": quote, "ledger_entry": ledger_entry}
        return {
            "status": "ok",
            "patch": {
                "operations": [
                    {
                        "type": "add_event",
                        "kind": "foreshadow",
                        "description": f"假模型补丁：{entity}的伏笔性出场",
                        "related": [entity],
                        "keywords": [entity, "假模型伏笔"],
                        "state": "planned",
                        "evidence": evidence,
                    }
                ],
                "allow_conflicts": [
                    {"rule_id": rule_id, "entity": entity}
                ],
                "prompt_note": f"只写{entity}出现，不解释原因。",
                "summary": f"把{entity}的出场当作伏笔处理，本次不按死亡/知情冲突拦截。",
            },
        }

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
            # 有大纲时最后一个候选报 advance、其余报 stay，便于测试归属逻辑。
            has_outline = "【大纲｜整部故事的走向" in user
            payload = {
                "candidates": [
                    {
                        "title": f"假候选{batch}-{index + 1}",
                        "summary": (
                            f"第 {batch} 批第 {index + 1} 个测试候选：主角在旧书店里"
                            "发现一封未寄出的信，信上写着三年前失踪者的名字。"
                            "门外脚步声逼近，他必须在被房东发现前决定是否带走信，"
                            "代价是失去唯一的落脚处。"
                        ),
                        "core": (
                            "主角拿到信并决定追查，但房东开始怀疑他；"
                            "他失去了安全落脚点，获得一条新线索。"
                        ),
                        "purpose": "测试",
                        **(
                            {
                                "outline_step": (
                                    "advance" if index == count - 1 else "stay"
                                )
                            }
                            if has_outline
                            else {}
                        ),
                    }
                    for index in range(count)
                ]
            }
        elif task == "outline":
            count_match = re.search(r"大纲条数[：:]\s*(\d+)", user)
            count = int(count_match.group(1)) if count_match else 8
            node_numbers = [int(value) for value in re.findall(r"节点(\d+)｜id=", user)]
            payload = {
                "items": [
                    {
                        "text": (
                            f"假大纲 {index + 1}：主角沿着线索推进第 {index + 1} 步，"
                            "遇到新的阻碍并做出选择。"
                        ),
                        "node_orders": [
                            number
                            for number in node_numbers
                            if (number - 1) % count == index
                        ],
                    }
                    for index in range(count)
                ]
            }
        elif task == "node_summary":
            payload = {
                "summary": (
                    "假摘要：这一章里主角在现场确认了线索，局面从「不确定」变成「知道有人在隐瞒」，"
                    "并留下一个尚未解释的细节。"
                )
            }
        elif task == "local_diagnose":
            # 诊断意见必须指回原文；fake 从提示词里抠出选中片段的首句当 quote，
            # 这样校验路径（引用对不上会被标出来）在本地也是真跑的。
            match = re.search(r"【选中片段】\n(.+?)(?:\n\n【下文|$)", user, re.S)
            picked = match.group(1).strip() if match else ""
            quote = re.split(r"[。！？!?\n]", picked)[0][:40].strip() or picked[:40]
            payload = {
                "summary": "假诊断：这一段信息清楚，节奏偏慢，有两处可以压短。",
                "issues": [
                    {
                        "kind": "节奏",
                        "quote": quote,
                        "comment": "假意见：这一句偏长，读起来会拖。",
                        "fix": "拆成两句。",
                    },
                    {
                        "kind": "用词",
                        "quote": quote,
                        "comment": "假意见：同一个动词连用了两次。",
                        "fix": "换掉后一个。",
                    },
                ],
            }
        elif task == "agent_handoff":
            # 交接单：结构固定，内容只复述「做过什么、还没定什么」。
            # fake 也要覆盖这条，否则 E2E 里交接对话框只能测到回退态。
            payload = {
                "goal": "假交接：接着上一轮把这一章写下去",
                "confirmed": [
                    "读取了目标章节与当前路径",
                    "生成并检查过一份草稿",
                ],
                "open": ["草稿还在提案里，作者没有确认"],
                "rejected": [],
                "next_steps": ["先确认或拒绝提案，再决定这一章要不要重写"],
            }
        elif task == "premise_draft":
            payload = {
                "logline": "假草稿：主角想守住那间旧书店，但有人拿旧事要挟他。",
                "characters": "主角：守店的人；对手：知情者。",
                "world": "雨夜的老城，钟楼停在午夜。",
                "tone": "克制、潮湿。",
                "rules": "钟楼不响时，镇上的人不会提起那一年。",
                "ending_direction": "朝「承认旧事」收束。",
            }
        elif task == "premises":
            numbers = [int(value) for value in re.findall(r"^(\d+)\. \[", user, re.M)]
            # 局部重生成：prompt 会明确「只给 1 条」，这里照做并把内容标成「替换」。
            replacing = "只给 1 条" in user
            count = 1 if replacing else 3
            payload = {
                "premises": [
                    {
                        "premise": (
                            "假替换前提：主角这次不守店，改成把那间店卖掉换回一段真相。"
                            if replacing
                            else f"假前提 {index + 1}：主角想守住一处旧地方，却被人拿旧事要挟。"
                        ),
                        "goal": "守住那间店",
                        "obstacle": "有人拿旧事要挟",
                        "cost": "承认当年那件事",
                        "uses": numbers[:1],
                    }
                    for index in range(count)
                ]
            }
        elif task == "beats":
            count_match = re.search(r"节拍条数[：:]\s*(\d+)", user)
            count = int(count_match.group(1)) if count_match else 4
            kinds = ["scene", "beat", "turn", "hook"]
            payload = {
                "items": [
                    {
                        "kind": kinds[index % len(kinds)],
                        "title": f"假节拍 {index + 1}",
                        "detail": f"假模型补充 {index + 1}",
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
        elif task == "story_bible_sync":
            payload = {
                "additions": {
                    "characters": "假模型同步：新增一名守夜人，负责在雨夜关灯。",
                    "world": "假模型同步：旧书店的钟停在午夜。",
                },
                "evidence": {
                    "characters": "守夜人在雨夜出现，顺手关掉了店灯。",
                    "world": "墙上的钟一直停在午夜。",
                },
                "no_changes": False,
            }
        elif task == "story_bible_audit":
            fields = re.findall(r"- 字段：([a-z_]+)", user)
            node_match = re.search(r"节点\d+｜id=([0-9a-fA-F-]+)", user)
            node_id = node_match.group(1) if node_match else None
            results = []
            for field in fields:
                field_block = re.search(
                    rf"- 字段：{field}（[^\n]+）\n  旧值：.*?\n  新值：(.*?)(?=\n- 字段：|\Z)",
                    user,
                    re.S,
                )
                new_value = field_block.group(1).strip() if field_block else ""
                if "假模型冲突" in new_value:
                    results.append(
                        {
                            "field": field,
                            "verdict": "text_wins",
                            "reason": "假模型审计：正文写了不同的事实。",
                            "evidence": "假模型审计证据：正文与旧值不一致。",
                            "evidence_node_id": node_id,
                            "suggested_value": new_value.replace(
                                "假模型冲突", "按正文修正"
                            ),
                        }
                    )
                else:
                    results.append(
                        {
                            "field": field,
                            "verdict": "no_conflict",
                            "reason": "假模型审计：没有发现冲突。",
                            "evidence": "",
                            "evidence_node_id": None,
                            "suggested_value": None,
                        }
                    )
            payload = {"fields": results}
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
        elif task == "shot_plan":
            # 12.15：拆镜改为只输出结构化字段，提示词由 prompt_assembler 装配。
            # 这里刻意不给 positive_prompt，与真实契约保持一致——
            # 若测试里出现提示词，说明有代码路径还在等模型写提示词。
            payload = {"shots": self._shot_plan_shots(user)}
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
        elif task == "semantic_audit":
            payload = {"findings": []}
        elif task == "ledger_extraction":
            # Fake 只能选择已确认正文中的完整、明确句子，不能靠切掉否定、
            # 假设、预告或人物转述，让同一句变成肯定断言。
            from app.llm.ledger_extraction import validate_confirmed_evidence

            body = user.partition("【已确认正文】\n")[2].partition("\n\n输出 JSON：")[0].strip()
            uncertain = re.compile(r"不|没|未|无|如果|假如|倘若|听说|据说|传闻|明天|将来|也许|或许|似乎|可能|好像|自认|自称|我觉得|我认为|我很|我是|[？?]")
            candidates = [match.group().strip() for match in re.finditer(r"[^。！？\n]+[。！？\n]?", body)]
            # 同句多次出现时不能冒充唯一位置。若完整文本本身短且明确，
            # 它仍是可以直接定位的独立候选，而非按模型伪造 offset。
            candidates.append(body)
            evidence = None
            for candidate in candidates:
                if not candidate or len(candidate) > 800 or not re.search(r"\w", candidate) or uncertain.search(candidate):
                    continue
                try:
                    validate_confirmed_evidence({"evidence": candidate}, body)
                except AppError:
                    continue
                evidence = candidate
                break
            if evidence is None:
                payload = {"facts": [], "relations": [], "events": [], "no_changes": True,
                           "reason": "假模型未找到明确且可定位的正文陈述"}
            else:
                payload = {
                    "facts": [
                        {
                            "subject_type": "character",
                            "subject_name": "主角",
                            "predicate": "latest_event",
                            "value": f"假模型提取：{evidence}",
                            "confidence": "inferred",
                            "evidence": evidence,
                        }
                    ],
                    "relations": [],
                    "events": [],
                }
        elif task == "ledger_patch":
            payload = self._ledger_patch_payload(user)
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

    def generate_agent_decision(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        max_tokens: int,
        temperature: float | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        """本地演示的安全决策：先读取、生成、检查，再建立提案。"""
        called_tools: set[str] = set()
        for item in messages:
            if item.get("role") != "assistant":
                continue
            try:
                payload = json.loads(str(item.get("content") or "{}"))
            except ValueError:
                continue
            if isinstance(payload, dict) and payload.get("kind") == "tool":
                called_tools.add(str(payload.get("tool_name") or ""))
        has_snapshot = "get_project_snapshot" in called_tools
        has_draft = "generate_content_draft" in called_tools
        has_check = "check_content_draft" in called_tools
        has_proposal = "create_content_proposal" in called_tools
        if not has_snapshot:
            decision = {
                "kind": "tool",
                "tool_name": "get_project_snapshot",
                "arguments": {},
                "plan": ["读取目标章节和当前路径", "生成并检查草稿", "建立待确认提案"],
            }
        elif not has_draft:
            decision = {
                "kind": "tool",
                "tool_name": "generate_content_draft",
                "arguments": {},
                "plan": ["读取目标章节和当前路径", "生成并检查草稿", "建立待确认提案"],
            }
        elif not has_check:
            decision = {
                "kind": "tool",
                "tool_name": "check_content_draft",
                "arguments": {},
                "plan": ["读取目标章节和当前路径", "生成并检查草稿", "建立待确认提案"],
            }
        elif not has_proposal:
            decision = {
                "kind": "tool",
                "tool_name": "create_content_proposal",
                "arguments": {"summary": "根据当前作品状态生成的正文续写草稿"},
                "plan": ["读取目标章节和当前路径", "生成并检查草稿", "建立待确认提案"],
            }
        else:
            decision = {
                "kind": "final",
                "message": "草稿、检查结果和提案已准备完成，请在面板中审阅。",
                "plan": ["读取目标章节和当前路径", "生成并检查草稿", "建立待确认提案"],
            }
        text = json.dumps(decision, ensure_ascii=False)
        return LLMResult(
            text=text,
            model=self.model,
            prompt_tokens=_estimate_tokens(system + str(messages)),
            completion_tokens=_estimate_tokens(text),
        )


def _normalize_tool_messages(
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """把内部 transcript 转成 OpenAI 兼容的消息序列。

    内部协议用「纯文本 JSON action」表达工具调用（assistant 的 content 是
    `{"action": "tool", ...}`），并没有使用原生 function-calling 的
    `tool_calls` 字段。但工具结果消息曾被写成 `role: "tool"` —— 那是原生
    function-calling 专用的角色，DeepSeek 会以 400 拒绝：

        messages[2]: missing field `tool_call_id`

    真实 provider 才会暴露这个问题（fake provider 不校验消息结构），
    所以这里在**发送前**统一转换，而不是改存储格式：历史 transcript 仍按
    原样保留以便审计，旧 Run 恢复后也能直接跑通。

    转换规则：`role: "tool"` → `role: "user"`，内容前加一行来源说明，
    让模型知道这段是工具返回而不是作者发言。
    """
    normalized: list[dict[str, Any]] = []
    for message in messages:
        if message.get("role") != "tool":
            normalized.append(message)
            continue
        content = message.get("content")
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        tool_name = message.get("tool_call_id") or message.get("name") or "工具"
        normalized.append(
            {
                "role": "user",
                "content": f"[工具 {tool_name} 的返回]\n{content}",
            }
        )
    return normalized


def _strict_sse_lines(response):
    """SSE is UTF-8; ignore an incorrect HTTP charset, and detect invalid bytes.

    Incremental decoding keeps split Chinese characters/emoji intact across
    arbitrary HTTP chunks. CR, LF, and CRLF are SSE line delimiters.
    """
    decoder=codecs.getincrementaldecoder("utf-8")(errors="strict")
    pending=""
    def lines(final=False):
        nonlocal pending
        while True:
            marker=re.search(r"[\r\n]",pending)
            if marker is None:break
            i=marker.start()
            if pending[i]=="\r" and i+1==len(pending) and not final:break
            offset=2 if pending[i:i+2]=="\r\n" else 1
            line,pending=pending[:i],pending[i+offset:]
            yield line
        if final and pending:
            line,pending=pending,""
            yield line
    try:
        for chunk in response.iter_bytes():
            pending+=decoder.decode(chunk)
            yield from lines()
        pending+=decoder.decode(b"",final=True)
        yield from lines(final=True)
    except UnicodeDecodeError as exc:
        raise AppError(502,"LLM_STREAM_INVALID","模型流式响应不是完整有效的UTF-8，请重新生成。",True) from exc


class DeepSeekProvider:
    """DeepSeek / OpenAI 兼容的 `/chat/completions` 客户端。"""

    name = "deepseek"
    supports_json_object = True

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
        # A bounded low-temperature recovery must not silently drop that
        # temperature or send another HTTP request after an upstream 400.
        self.allow_parameter_fallback = True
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
        if json_mode and self.supports_json_object:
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
            if self.allow_parameter_fallback and response.status_code == 400 and (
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
            finish_reason=(
                choice.get("finish_reason") if isinstance(choice, dict) else None
            ),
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

    def generate_text_stream(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        on_delta: Callable[[str], None],
        temperature: float | None = None,
        thinking: bool | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> LLMResult:
        """流式文本生成（OpenAI 兼容的 SSE）。

        与同步 chat 保持同样的错误映射与 400 降级：某些模型/代理不认
        thinking / temperature，去掉后重开一次流。只在第一个 chunk 之前
        降级——已经吐字之后再换请求，会把两份稿子拼在一起。
        """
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
            "stream": True,
            # 最后一条 chunk 带 usage；不支持时服务端会忽略。
            "stream_options": {"include_usage": True},
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if thinking is not None:
            payload["thinking"] = {"type": "enabled" if thinking else "disabled"}

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        def open_stream(body: dict[str, Any]) -> tuple[Any, httpx.Response]:
            # client.stream() 返回的是上下文管理器；这里手动进入，才能在 400
            # 降级时先关掉当前流再重开一条。
            manager = self._client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=body,
            )
            return manager, manager.__enter__()

        manager: Any = None
        try:
            manager, response = open_stream(payload)
            if self.allow_parameter_fallback and response.status_code == 400 and (
                "thinking" in payload
                or "temperature" in payload
                or "stream_options" in payload
            ):
                response.read()
                manager.__exit__(None, None, None)
                manager = None
                fallback = {
                    key: value
                    for key, value in payload.items()
                    if key not in ("thinking", "temperature", "stream_options")
                }
                manager, response = open_stream(fallback)

            if response.status_code in (401, 403):
                raise AppError(
                    502, "LLM_AUTH_ERROR", "模型鉴权失败，请检查 API Key", False
                )
            if response.status_code == 429:
                raise AppError(429, "LLM_RATE_LIMITED", "模型请求过于频繁", True)
            if response.status_code >= 500:
                raise AppError(
                    502, "LLM_UPSTREAM_ERROR", "模型服务暂时不可用", True
                )
            if response.status_code >= 400:
                detail = (
                    response.read().decode("utf-8", "replace")[:200].strip()
                    or "模型请求失败"
                )
                raise AppError(502, "LLM_REQUEST_ERROR", detail, False)

            parts: list[str] = []
            usage: dict[str, Any] = {}
            finish_reason: str | None = None
            done = False
            model = self.model

            first_line = True
            for line in _strict_sse_lines(response):
                if first_line:
                    line=line.removeprefix("\ufeff")
                    first_line=False
                if should_stop is not None and should_stop():
                    raise AppError(499, "AI_CANCELLED", "生成已取消", False)
                if not line:
                    continue
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    done = True
                    break
                try:
                    chunk = json.loads(data)
                except ValueError as exc:
                    raise AppError(502,"LLM_STREAM_INVALID","模型流式响应格式无效，请重新生成。",True) from exc
                if not isinstance(chunk, dict) or chunk.get("error"):
                    raise AppError(502,"LLM_STREAM_INVALID","模型流式响应异常，请重新生成。",True)

                model = str(chunk.get("model") or model)
                if isinstance(chunk.get("usage"), dict):
                    usage = chunk["usage"]
                choices = chunk.get("choices") or []
                if not choices or not isinstance(choices[0], dict):
                    continue
                choice = choices[0]
                delta = choice.get("delta") or {}
                piece = delta.get("content") if isinstance(delta, dict) else None
                if isinstance(piece, str) and piece:
                    parts.append(piece)
                    on_delta(piece)
                if choice.get("finish_reason"):
                    finish_reason = str(choice["finish_reason"])
        except httpx.TimeoutException as exc:
            raise AppError(504, "LLM_TIMEOUT", "模型调用超时", True) from exc
        except httpx.HTTPError as exc:
            raise AppError(502, "LLM_UPSTREAM_ERROR", "模型服务连接失败", True) from exc
        finally:
            if manager is not None:
                manager.__exit__(None, None, None)

        text = "".join(parts)
        if not done and not finish_reason:
            raise AppError(502,"LLM_STREAM_INCOMPLETE","模型流提前结束，未收到结束标识，请重新生成。",True)
        if finish_reason not in {None,"stop","length"}:
            raise AppError(502,"LLM_STREAM_INCOMPLETE","模型未正常结束生成，请重新生成。",True)
        if finish_reason == "length":
            raise AppError(
                502,
                "LLM_TRUNCATED",
                "模型输出被 max_tokens 截断，请重试或提高上限",
                True,
            )
        if not text.strip():
            raise AppError(502, "LLM_EMPTY_RESPONSE", "模型返回空内容", True)
        return LLMResult(
            text=text,
            model=model,
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            finish_reason=finish_reason,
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

    def generate_agent_decision(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        max_tokens: int,
        temperature: float | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        """多轮 transcript 决策；严格 JSON 输出，但允许无工具纯答复。"""
        if not self.api_key:
            raise AppError(
                503, "LLM_NOT_CONFIGURED", "未配置模型 API Key", False
            )
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                *_normalize_tool_messages(messages),
            ],
            "max_tokens": max_tokens,
            "stream": False,
        }
        if self.supports_json_object:
            payload["response_format"] = {"type": "json_object"}
        else:
            payload["messages"][0]["content"] += "\n\n只输出合法 JSON 对象，不要 Markdown 代码块或额外解释。"
        if temperature is not None:
            payload["temperature"] = temperature
        if thinking is not None:
            payload["thinking"] = {
                "type": "enabled" if thinking else "disabled"
            }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        try:
            response = self._client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
            )
            # 与 `_chat` 保持一致的降级：部分模型/代理不认 thinking 或
            # temperature，去掉后重试一次。缺了这一步，真实 provider 的
            # 400 会直接冒成 LLM_REQUEST_ERROR，而 fake 永远测不出来。
            if response.status_code == 400 and (
                "thinking" in payload or "temperature" in payload
            ):
                fallback = {
                    key: value
                    for key, value in payload.items()
                    if key not in ("thinking", "temperature")
                }
                response = self._client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=fallback,
                )
        except httpx.TimeoutException as exc:
            raise AppError(504, "LLM_TIMEOUT", "模型调用超时", True) from exc
        except httpx.HTTPError as exc:
            raise AppError(502, "LLM_UPSTREAM_ERROR", "模型服务连接失败", True) from exc
        if response.status_code in (401, 403):
            raise AppError(502, "LLM_AUTH_ERROR", "模型鉴权失败", False)
        if response.status_code == 429:
            raise AppError(429, "LLM_RATE_LIMITED", "模型请求过于频繁", True)
        if response.status_code >= 500:
            raise AppError(502, "LLM_UPSTREAM_ERROR", "模型服务暂时不可用", True)
        if response.status_code >= 400:
            raise AppError(
                502, "LLM_REQUEST_ERROR", response.text[:200], False
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise AppError(502, "LLM_BAD_RESPONSE", "模型返回不是 JSON", True) from exc
        try:
            choice = data["choices"][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise AppError(502, "LLM_BAD_RESPONSE", "模型返回缺少 choices", True) from exc
        if isinstance(choice, dict) and choice.get("finish_reason") == "length":
            raise AppError(502, "LLM_TRUNCATED", "模型决策被截断", True)
        try:
            content = choice["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise AppError(502, "LLM_BAD_RESPONSE", "模型返回缺少内容", True) from exc
        if not isinstance(content, str) or not content.strip():
            raise AppError(502, "LLM_EMPTY_RESPONSE", "模型返回空内容", True)
        usage = data.get("usage") or {}
        return LLMResult(
            text=content,
            model=str(data.get("model") or self.model),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            finish_reason=(
                choice.get("finish_reason") if isinstance(choice, dict) else None
            ),
        )


class MiniMaxProvider(DeepSeekProvider):
    """MiniMax 的 OpenAI 兼容接口。DeepSeek-Flash 的 JSON 由提示词和应用校验保证。"""

    name = "minimax"
    supports_json_object = False
