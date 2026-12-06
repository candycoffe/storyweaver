"""语义体检（设计说明 12.7 / 12.8 / 12.10 V1.1）。

6 类模型检查：空洞断言、过度解释、虚假深度、情感直呼、声音趋同、事实丢失。
只输出可定位的 findings；模型失败降级为 `error`，不阻塞交付。
"""

from __future__ import annotations

from typing import Any

from app.errors import AppError
from app.llm.service import LLMService
from app.models import (
    CharacterRelation,
    NarrativeEvent,
    NarrativeFact,
    Node,
    Project,
)
from app.schemas import load_json, load_json_value

SEMANTIC_RULES = {
    "semantic.hollow_assertion": "空洞断言",
    "semantic.over_explanation": "过度解释",
    "semantic.false_depth": "虚假深度",
    "semantic.emotion_label": "情感直呼",
    "semantic.voice_homogenization": "声音趋同",
    "semantic.fact_loss": "事实丢失",
    # v1.21：首轮盲评评语里的「读不懂」类问题此前无规则覆盖。
    "semantic.unclear_reference": "指代不清",
    "semantic.self_contradiction": "前后自相矛盾",
}
MAX_FINDINGS = 12
# 常见长章也能覆盖；超过时明确标注 truncated，不再给出“通过”的虚假保证。
MAX_TEXT_CHARS = 20000


def _fact_line(fact: NarrativeFact) -> str:
    confidence = "（推断）" if fact.confidence == "inferred" else ""
    return f"- {fact.subject_name}｜{fact.predicate}：{fact.value}{confidence}"


def _relation_line(relation: CharacterRelation) -> str:
    known = load_json(relation.known_by_json) or {}
    known_text = "、".join(
        f"{name}{'知' if bool(value) else '不知'}"
        for name, value in known.items()
    )
    parts = [f"- {relation.a_name} → {relation.b_name}"]
    if relation.surface:
        parts.append(f"表面：{relation.surface}")
    if relation.true_relation:
        parts.append(f"真实：{relation.true_relation}")
    line = "｜".join(parts)
    if known_text:
        line += f"｜知情：{known_text}"
    if relation.facade:
        line += "｜演戏中"
    return line


def _event_line(event: NarrativeEvent) -> str:
    keywords = load_json_value(event.keywords_json)
    keyword_text = (
        "、".join(str(item) for item in keywords)
        if isinstance(keywords, list) and keywords
        else "（无关键词）"
    )
    return (
        f"- [{event.kind}/{event.state}] {event.description}"
        f"｜关键词：{keyword_text}"
    )


def _earlier_text_lines(active_path: list[Node], node: Node) -> list[str]:
    """前 3 章正文摘要：语义体检的「与前文冲突」对照材料。

    之前语义体检只对照台账（事实/关系/伏笔），**不对照前文原文**——所以
    「把积木帆船写成真帆船」「凭空多出一个孩子」这类与前文冲突的改写
    根本不在检查范围里。台账是压缩摘要，压缩过的东西最容易失真。
    """
    index = next(
        (i for i, item in enumerate(active_path) if item.id == node.id),
        len(active_path),
    )
    prior = [
        item for item in active_path[:index] if (item.content or "").strip()
    ][-3:]
    lines: list[str] = []
    for item in prior:
        body = " ".join((item.content or "").split())
        lines.append(f"- {item.title}：{body[:400]}")
    return lines


def build_semantic_prompt(
    *,
    project: Project,
    node: Node,
    text: str,
    facts: list[NarrativeFact],
    relations: list[CharacterRelation],
    events: list[NarrativeEvent],
    mode: str = "generate",
    active_path: list[Node] | None = None,
) -> tuple[str, str]:
    system = (
        "你是中文小说编辑，只做语义体检，不重写正文。"
        "只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    action = "润色" if mode == "polish" else "起草"
    facts_text = "\n".join(_fact_line(item) for item in facts) or "（无）"
    relations_text = (
        "\n".join(_relation_line(item) for item in relations) or "（无）"
    )
    events_text = "\n".join(_event_line(item) for item in events) or "（无）"
    earlier_text = (
        "\n".join(_earlier_text_lines(active_path, node))
        if active_path
        else ""
    )
    clipped = text.strip()
    if len(clipped) > MAX_TEXT_CHARS:
        clipped = clipped[:MAX_TEXT_CHARS] + "\n（正文已截断）"

    user = f"""项目：{project.title}
当前节点：{node.title}｜{node.summary}
任务：{action}

【正文】
{clipped}

【前文原文摘录｜只对照，不要重写】
{earlier_text or "（本次没有可对照的前文）"}

【注入事实｜只对照，不要求全部写进正文】
{facts_text}

【注入关系｜只对照】
{relations_text}

【未回收伏笔与转折｜只对照】
{events_text}

输出 JSON：
{{"findings": [{{"rule_id": "semantic.hollow_assertion", "severity": "FAIL|WARN", "excerpt": "正文原句", "reason": "具体原因", "suggestion": "可执行改法"}}]}}

可用 rule_id：
- semantic.hollow_assertion：只有抽象判断，没有具体动作/物件/事实支撑；
- semantic.over_explanation：动作已经表达清楚，又用一句话解释其含义；
- semantic.false_depth：用大词制造不存在的意义或命运感；
- semantic.emotion_label：直接命名情绪（如“他很悲伤”），没有落在动作/物件上；
- semantic.voice_homogenization：不同人物对白语气、句法像同一个人；
- semantic.fact_loss：正文遗漏或写反了注入事实/关系中的关键事实；
- semantic.unclear_reference：正文里某个代词/指代在文中找不到唯一所指
  （例如前文出现过「一只手」，后文用「那只手」指另一件东西）；
- semantic.self_contradiction：正文同一段或前后两句对同一事物给出矛盾描述
  （例如先说帆船是积木拼的，后说那是一艘真正的帆船）。

要求：
- 只报有原文证据的问题，excerpt 必须是正文原句；没有就返回空数组。
- FAIL 只用于确定问题；可疑但不确定用 WARN。
- fact_loss 只对照注入事实/关系，不要凭空补充背景常识。
- 不评价故事好坏，不打分，不重写正文。"""
    return system, user


def normalize_semantic(parsed: Any) -> dict[str, Any]:
    """把模型 JSON 收口成固定结构；结构不对按 error 处理。"""
    if not isinstance(parsed, dict):
        return {"status": "error", "findings": [], "message": "模型未返回 JSON 对象"}
    raw = parsed.get("findings")
    if not isinstance(raw, list):
        return {"status": "error", "findings": [], "message": "模型缺少 findings 数组"}

    findings: list[dict[str, str]] = []
    for item in raw[:MAX_FINDINGS]:
        if not isinstance(item, dict):
            continue
        rule_id = str(item.get("rule_id") or "").strip()
        if rule_id not in SEMANTIC_RULES:
            continue
        severity = str(item.get("severity") or "").strip().upper()
        if severity not in {"FAIL", "WARN"}:
            continue
        excerpt = str(item.get("excerpt") or "").strip()[:160]
        reason = str(item.get("reason") or "").strip()[:300]
        suggestion = str(item.get("suggestion") or "").strip()[:300]
        if not excerpt or not reason:
            continue
        findings.append(
            {
                "rule_id": rule_id,
                "label": SEMANTIC_RULES[rule_id],
                "severity": severity,
                "excerpt": excerpt,
                "reason": reason,
                "suggestion": suggestion or "按原因改写对应句子。",
            }
        )
    status = (
        "fail"
        if any(item["severity"] == "FAIL" for item in findings)
        else "pass"
    )
    return {"status": status, "findings": findings}


def run_semantic_audit(
    *,
    service: LLMService,
    project: Project,
    node: Node,
    text: str,
    facts: list[NarrativeFact],
    relations: list[CharacterRelation],
    events: list[NarrativeEvent],
    mode: str = "generate",
    active_path: list[Node] | None = None,
) -> dict[str, Any]:
    """调模型做语义体检；任何模型错误都降级为 error，不阻塞。"""
    system, user = build_semantic_prompt(
        project=project,
        node=node,
        text=text,
        facts=facts,
        relations=relations,
        events=events,
        mode=mode,
        active_path=active_path,
    )

    def with_coverage(result: dict[str, Any]) -> dict[str, Any]:
        raw_len = len((text or "").strip())
        result["text_chars"] = raw_len
        result["coverage_chars"] = min(raw_len, MAX_TEXT_CHARS)
        result["truncated"] = raw_len > MAX_TEXT_CHARS
        return result

    try:
        parsed, _ = service.generate_json(
            endpoint="content:semantic",
            system=system,
            user=user,
            task="semantic_audit",
            thinking=False,
        )
    except AppError as exc:
        return with_coverage(
            {"status": "error", "findings": [], "message": exc.message}
        )
    except Exception as exc:  # noqa: BLE001 - 语义体检不应打断生成
        return with_coverage(
            {"status": "error", "findings": [], "message": str(exc)}
        )
    return with_coverage(normalize_semantic(parsed))