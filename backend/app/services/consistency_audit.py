"""草稿与台账的确定性冲突检测（设计说明 12.6）。

5 项检查全部用词典匹配，不做 NER：

1. 死亡角色出场；
2. 知情状态矛盾；
3. 伏笔状态矛盾；
4. 位置跳跃；
5. 设定卡硬字段。

原则：宁可少报；每条冲突都带「草稿句子 vs 台账条目」证据。
`facade` 关系、推断级事实不做一票否决式误报。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.services.ledger_patch import LedgerOverlay

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Node,
    Project,
    SettingItem,
)
from app.path_service import compute_path_to_node
from app.schemas import load_json, load_json_value
from app.services import ledger
from app.services.review_state import AuditFact, ReviewEvent, ReviewRelation, ReviewState, load_review_state
from app.services.setting_derive import extract_aliases

DEATH_PREDICATES = {"状态", "status", "生死", "存活", "结局", "state"}
DEATH_WORDS = ("死", "去世", "身亡", "殁", "牺牲", "遇害", "丧命", "不在了")
ACTION_VERBS = (
    "推门",
    "走进",
    "走进来",
    "来到",
    "站在",
    "坐在",
    "跑了",
    "冲进",
    "笑着说",
    "问道",
    "点头",
    "摇头",
    "转身",
    "出现",
    "回来了",
    "赶来",
    "接过",
    "拿起",
)
FLASHBACK_MARKERS = (
    "那年",
    "当年",
    "回忆",
    "记得",
    "以前",
    "曾经",
    "梦里",
    "多年前",
    "小时候",
)
TRANSITION_MARKERS = (
    "后来",
    "次日",
    "第二天",
    "之后",
    "傍晚",
    "夜里",
    "早上",
    "片刻后",
    "半小时后",
    "转眼",
    "隔天",
)
EPISTEMIC_VERBS = (
    "知道",
    "明白",
    "发现",
    "看穿",
    "识破",
    "察觉",
    "清楚",
    "晓得",
    "了解",
)
NEGATIONS = ("不", "没", "未", "并不", "并未")
REVEAL_VERBS = (
    "揭示",
    "揭晓",
    "揭开",
    "真相",
    "原来",
    "竟是",
    "坦白",
    "说出",
    "亮出",
    "当面拆穿",
)
PLANT_VERBS = ("埋下", "伏笔", "暗示", "再次提起", "又提到", "又说起")
LOCATION_PREDICATES = {"location", "位置", "所在", "地点", "身处"}
MOVEMENT_VERBS = (
    "走进",
    "走进来",
    "来到",
    "进入",
    "推开",
    "站在",
    "坐在",
    "赶到",
    "回到",
    "离开",
    "出现在",
)
GENDER_MARKERS = {
    "男": ("女性", "女人", "女孩", "姑娘", "女子"),
    "女": ("男性", "男人", "男孩", "男子"),
}


@dataclass(frozen=True)
class Conflict:
    """一条冲突；start/end 是草稿原文坐标，聚合类用 0/0。

    `entity` 是台账侧实体（人物名/事件描述），供方向补丁的
    `allow_conflicts` 做「rule_id + 实体」精确放行。
    """

    rule_id: str
    label: str
    severity: str
    start: int
    end: int
    excerpt: str
    ledger_entry: str
    suggestion: str
    entity: str = ""
    # Internal provenance for selecting safe outward diagnostic evidence;
    # full deterministic logic still considers every effective rule.
    source_id: str | None = None
    source_type: str | None = None


@dataclass(frozen=True)
class Entity:
    """词典匹配用的实体；aliases 来自设定卡 traits。"""

    name: str
    type: str
    aliases: tuple[str, ...] = ()
    traits: dict[str, Any] | None = None
    setting_id: str | None = None


def _clean(text: str, limit: int = 100) -> str:
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _sentences(text: str) -> list[tuple[int, int, str]]:
    items: list[tuple[int, int, str]] = []
    for match in re.finditer(r"[^。！？!?\n]+[。！？!?]?", text):
        sentence = match.group().strip()
        if sentence:
            items.append((match.start(), match.end(), sentence))
    return items


_DIALOGUE_OPENERS = {"“": "”", "「": "」", '"': '"'}
_DIALOGUE_CLOSERS = {"”", "」", '"'}


def _strip_dialogue(sentence: str) -> str:
    """去掉引号内的对白，只留下动作/叙述文本。

    中文引号经常跨句：`「你回来了？」她说，老周推门进来。` 会在问号处
    切句，下一句以 `」` 开头。逐字符扫描可避免把整句误判为对白，
    也能处理未闭合的引号（从开引号到句尾都视为对白）。
    """
    out: list[str] = []
    closing: str | None = None
    for char in sentence:
        if closing is not None:
            if char == closing:
                closing = None
            continue
        if char in _DIALOGUE_OPENERS:
            closing = _DIALOGUE_OPENERS[char]
            continue
        if char in _DIALOGUE_CLOSERS:
            continue
        out.append(char)
    return "".join(out)


def _has_dialogue(sentence: str) -> bool:
    """整句都是对白时返回 True；对白夹动作的句子返回 False。"""
    return not _strip_dialogue(sentence).strip()


def _has_any(sentence: str, words: tuple[str, ...] | list[str]) -> bool:
    return any(word in sentence for word in words)


def _near(sentence: str, pos: int, target: int, distance: int = 15) -> bool:
    return abs(pos - target) <= distance


def _aliases(item: SettingItem) -> tuple[str, ...]:
    """别名列表；实现放在 `setting_derive` 供建卡推导共用。

    两处必须同一口径：否则「审计认为是同一个人、建卡却认为不是」。
    """
    return extract_aliases(item)


def load_entities(
    session: Session,
    project_id: str,
    *,
    scoped_state: ReviewState | None = None,
) -> list[Entity]:
    """从设定卡 + 已解析的有效台账构建实体词典。"""
    entities: dict[str, Entity] = {}
    items = session.scalars(
        select(SettingItem).where(SettingItem.project_id == project_id)
    ).all()
    for item in items:
        entities[item.name] = Entity(
            name=item.name,
            type=item.type,
            aliases=_aliases(item),
            traits=load_json(item.traits_json) or {},
            setting_id=item.id,
        )

    for fact in (scoped_state.facts if scoped_state else tuple(AuditFact.from_fact(f) for f in ledger.list_facts(session, project_id))):
        entities.setdefault(
            fact.subject_name,
            Entity(
                name=fact.subject_name,
                type=fact.subject_type,
                setting_id=fact.subject_id,
            ),
        )
    for relation in (scoped_state.relations if scoped_state is not None else ledger.list_relations(session, project_id)):
        for name in (relation.a_name, relation.b_name):
            entities.setdefault(name, Entity(name=name, type="character"))
    for event in (scoped_state.events if scoped_state is not None else ledger.list_events(session, project_id)):
        for name in _keyword_list(event.related_json):
            entities.setdefault(name, Entity(name=name, type="unknown"))

    return list(entities.values())


def _keyword_list(raw: str | None) -> list[str]:
    value = load_json_value(raw)
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _is_usable_form(name: str, entity: Entity, *, alias: bool = False) -> bool:
    """单字名只在明确是人物实体时启用，避免把常见单字词当人名。"""
    if len(name) >= 2:
        return True
    if len(name) != 1 or entity.type != "character":
        return False
    if alias:
        # 单字别名只接受来自设定卡的别名，降低误报。
        return entity.setting_id is not None
    return True


def _entity_forms(entities: list[Entity]) -> list[tuple[str, Entity]]:
    forms: list[tuple[str, Entity]] = []
    for entity in entities:
        if _is_usable_form(entity.name, entity):
            forms.append((entity.name, entity))
        for alias in entity.aliases:
            if alias != entity.name and _is_usable_form(
                alias, entity, alias=True
            ):
                forms.append((alias, entity))
    forms.sort(key=lambda item: len(item[0]), reverse=True)
    return forms


def _entities_in(
    sentence: str, forms: list[tuple[str, Entity]]
) -> dict[str, dict[str, Any]]:
    """返回 canonical 名 → {entity, positions}；长名优先，避免子串误报。"""
    found: dict[str, dict[str, Any]] = {}
    covered: list[tuple[int, int]] = []
    for form, entity in forms:
        start = 0
        while True:
            index = sentence.find(form, start)
            if index < 0:
                break
            end = index + len(form)
            start = end
            if any(left < end and index < right for left, right in covered):
                continue
            covered.append((index, end))
            bucket = found.setdefault(
                entity.name, {"entity": entity, "positions": []}
            )
            bucket["positions"].append((index, end))
    return found


def _positive_epistemic(sentence: str) -> bool:
    for verb in EPISTEMIC_VERBS:
        for match in re.finditer(re.escape(verb), sentence):
            prefix = sentence[max(0, match.start() - 3) : match.start()]
            if not any(negation in prefix for negation in NEGATIONS):
                return True
    return False


def _relation_keywords(true_relation: str) -> list[str]:
    generic = {"关系", "身份", "其实", "真实", "表面"}
    tokens = re.findall(r"[一-龥]{2,}", true_relation)
    return [token for token in tokens if token not in generic][:6]


def _conflict(
    *,
    rule_id: str,
    label: str,
    severity: str,
    start: int,
    end: int,
    excerpt: str,
    ledger_entry: str,
    suggestion: str,
    entity: str = "",
    source_id: str | None = None,
    source_type: str | None = None,
) -> Conflict:
    return Conflict(
        rule_id=rule_id,
        label=label,
        severity=severity,
        start=max(0, start),
        end=max(0, end),
        excerpt=_clean(excerpt) or "（整体）",
        ledger_entry=_clean(ledger_entry, 160),
        suggestion=suggestion,
        entity=_clean(entity, 200),
        source_id=source_id,
        source_type=source_type,
    )


def _dead_names(facts: tuple[AuditFact, ...]) -> dict[str, AuditFact]:
    names: dict[str, AuditFact] = {}
    for fact in facts:
        if fact.predicate in DEATH_PREDICATES and _has_any(
            fact.value, DEATH_WORDS
        ):
            names[fact.subject_name] = fact
    return names


def _check_dead_characters(
    sentences: list[tuple[int, int, str]],
    entities: list[Entity],
    valid_facts: tuple[AuditFact, ...],
) -> list[Conflict]:
    dead = _dead_names(valid_facts)
    if not dead:
        return []
    forms = _entity_forms(entities)
    conflicts: list[Conflict] = []
    for start, end, sentence in sentences:
        action_text = _strip_dialogue(sentence)
        if not action_text.strip():
            continue
        if _has_any(action_text, FLASHBACK_MARKERS):
            continue
        if _has_any(action_text, DEATH_WORDS):
            continue
        hits = _entities_in(action_text, forms)
        for name, fact in dead.items():
            if name not in hits:
                continue
            position = hits[name]["positions"][0][0]
            prefix = action_text[max(0, position - 6) : position]
            if any(word in prefix for word in ("已故", "死去的", "去世的", "亡故的")):
                continue
            if not _has_any(action_text, ACTION_VERBS):
                continue
            conflicts.append(
                _conflict(
                    rule_id="ledger.dead_character",
                    label="死亡角色出场",
                    severity="error",
                    start=start,
                    end=end,
                    excerpt=sentence,
                    ledger_entry=(
                        f"{fact.subject_name}｜{fact.predicate}：{fact.value}"
                    ),
                    suggestion=(
                        "不要把已死亡角色写成在场行动；"
                        "若确实是回忆/幻觉/伪造消息，明确写出这层依据。"
                    ),
                    entity=fact.subject_name, source_id=fact.id, source_type="narrative_fact",
                )
            )
    return conflicts


# 「卧床不起 / 不能动」这类状态：台账写明了，正文却让人物照常行动，
# 是硬冲突。已有的 dead_character 规则只管「死人出场」，管不到「病人
# 下床」——第一轮盲评里 C3b 就写了他站在窗前说话、脚步在地板上响，
# 而台账明明记着「一直睡在一楼床上没有起来」。
INCAPACITATED_PREDICATES = {"状态", "status", "处境", "境况", "状况"}
INCAPACITATED_MARKERS = (
    "没有起来",
    "没起来",
    "不起床",
    "躺在床上",
    "卧床",
    "不能动",
    "无法动弹",
    "动不了",
    "瘫痪",
    "重伤",
    "昏迷",
    "无法起身",
    "站不起来",
)
# 人物「照常行动」的信号：与上面的卧床状态直接冲突。
ACTIVE_MOVEMENT = (
    "站起来",
    "站起",
    "起身",
    "下了床",
    "走到",
    "走进",
    "走上",
    "下楼",
    "上楼",
    "推开",
    "拉开门",
    "接过",
    "递给",
    "递给我",
    "在厨房",
    "在院子",
    "在外面",
    "回来时",
)


def _check_incapacitated(
    sentences: list[tuple[int, int, str]],
    entities: list[Entity],
    valid_facts: tuple[AuditFact, ...],
) -> list[Conflict]:
    """台账写明某人卧床不起，正文却让他照常行动 → 硬冲突。

    只看 status 类事实；且事实里必须出现「卧床/不能动」这类明确措辞——
    「他很虚弱」不算，「他起不来」才算。误报一次，作者就会不再信任这条规则。
    """
    restricted: dict[str, AuditFact] = {}
    for fact in valid_facts:
        if fact.predicate not in INCAPACITATED_PREDICATES:
            continue
        if not _has_any(fact.value, INCAPACITATED_MARKERS):
            continue
        restricted[fact.subject_name] = fact
    if not restricted:
        return []

    forms = _entity_forms(entities)
    conflicts: list[Conflict] = []
    for start, end, sentence in sentences:
        action_text = _strip_dialogue(sentence)
        if not action_text.strip():
            continue
        if _has_any(action_text, FLASHBACK_MARKERS):
            continue
        hits = _entities_in(action_text, forms)
        for name, fact in restricted.items():
            # 只在**点到名**时判：中文里「他」到底指谁，无法确定性判定
            # （她完全可能指另一个人）。代词情形交给语义体检的
            # self_contradiction 规则——那条带前文原文对照，能真的判断。
            if name not in hits:
                continue
            if not _has_any(action_text, ACTIVE_MOVEMENT):
                continue
            conflicts.append(
                _conflict(
                    rule_id="ledger.incapacitated_moves",
                    label="状态矛盾（卧床不起却在行动）",
                    severity="error",
                    start=start,
                    end=end,
                    excerpt=sentence,
                    ledger_entry=(
                        f"{fact.subject_name}｜{fact.predicate}：{fact.value}"
                    ),
                    suggestion=(
                        "按台账写：这个人物此时无法这样行动。"
                        "若确实发生了变化，先在正文里交代转变的依据。"
                    ),
                    entity=fact.subject_name, source_id=fact.id, source_type="narrative_fact",
                )
            )
    return conflicts

def _check_knowledge(
    sentences: list[tuple[int, int, str]],
    entities: list[Entity],
    valid_relations: tuple[ReviewRelation, ...],
) -> list[Conflict]:
    rules: list[tuple[ReviewRelation, str]] = []
    for relation in valid_relations:
        if not relation.facade or not relation.true_relation:
            continue
        known = load_json(relation.known_by_json) or {}
        for person, knows in known.items():
            if knows is False or knows in ("partial","部分","部分知情"):
                rules.append((relation, str(person)))
    if not rules:
        return []

    forms = _entity_forms(entities)
    conflicts: list[Conflict] = []
    for start, end, sentence in sentences:
        action_text = _strip_dialogue(sentence)
        if not action_text.strip():
            continue
        if _has_any(action_text, FLASHBACK_MARKERS):
            continue
        if not _positive_epistemic(action_text):
            continue
        hits = _entities_in(action_text, forms)
        for relation, person in rules:
            if person not in hits:
                continue
            keywords = _relation_keywords(relation.true_relation or "")
            if not any(keyword in action_text for keyword in keywords):
                continue
            conflicts.append(
                _conflict(
                    rule_id="ledger.knowledge_leak",
                    label="知情状态矛盾",
                    severity="warning",
                    start=start,
                    end=end,
                    excerpt=sentence,
                    ledger_entry=(
                        f"{relation.a_name} → {relation.b_name}｜"
                        f"真实：{relation.true_relation}｜"
                        f"{person}：不知情｜演戏中"
                    ),
                    suggestion=(
                        f"删掉{person}看穿真相的句子，"
                        "或先写揭示场景再更新 known_by。"
                    ),
                    entity=str(person), source_id=relation.id, source_type="character_relation",
                )
            )
    return conflicts


def _check_events(
    sentences: list[tuple[int, int, str]],
    events: tuple[ReviewEvent, ...],
) -> list[Conflict]:
    if not events:
        return []
    conflicts: list[Conflict] = []
    for start, end, sentence in sentences:
        action_text = _strip_dialogue(sentence)
        if not action_text.strip():
            continue
        for event in events:
            keywords = _keyword_list(event.keywords_json)
            if not keywords:
                continue
            matched = sum(1 for keyword in keywords if keyword in action_text)
            if matched == 0:
                continue
            threshold = 1 if len(keywords) == 1 else 2
            if matched < threshold and all(len(key) < 3 for key in keywords):
                continue
            if event.state == "planned" and event.kind in (
                "foreshadow",
                "twist",
            ):
                if _has_any(action_text, REVEAL_VERBS):
                    conflicts.append(
                        _conflict(
                            rule_id="ledger.foreshadow_premature",
                            label="伏笔未埋先揭" if event.kind == "foreshadow" else "转折未埋先揭",
                            severity="warning",
                            start=start,
                            end=end,
                            excerpt=sentence,
                            ledger_entry=(
                                f"[{event.kind}/{event.state}] {event.description}"
                            ),
                            suggestion=(
                                "先写埋设/铺垫场景，把事件状态推进到 planted，"
                                "再写揭示。"
                            ),
                            entity=event.description, source_id=event.id, source_type="narrative_event",
                        )
                    )
            elif event.state == "recovered" and event.kind == "foreshadow":
                if _has_any(action_text, PLANT_VERBS):
                    conflicts.append(
                        _conflict(
                            rule_id="ledger.foreshadow_replant",
                            label="已回收伏笔重复埋设",
                            severity="warning",
                            start=start,
                            end=end,
                            excerpt=sentence,
                            ledger_entry=(
                                f"[foreshadow/recovered] {event.description}"
                            ),
                            suggestion="这条伏笔已回收；若要再提，改写成回忆或新事件。",
                            entity=event.description, source_id=event.id, source_type="narrative_event",
                        )
                    )
    return conflicts


def _check_location(
    sentences: list[tuple[int, int, str]],
    entities: list[Entity],
    valid_facts: tuple[AuditFact, ...],
) -> list[Conflict]:
    location_facts = [
        fact for fact in valid_facts if fact.predicate in LOCATION_PREDICATES
    ]
    if not location_facts:
        return []
    scene_names = {
        entity.name for entity in entities if entity.type == "scene"
    }
    forms = _entity_forms(entities)
    conflicts: list[Conflict] = []
    for start, end, sentence in sentences:
        action_text = _strip_dialogue(sentence)
        if not action_text.strip():
            continue
        if _has_any(action_text, FLASHBACK_MARKERS):
            continue
        if _has_any(action_text, TRANSITION_MARKERS):
            continue
        if not _has_any(action_text, MOVEMENT_VERBS):
            continue
        hits = _entities_in(action_text, forms)
        for fact in location_facts:
            if fact.subject_name not in hits:
                continue
            if fact.value and fact.value in action_text:
                continue
            other_scenes = [
                name
                for name in scene_names
                if name in action_text and name != fact.value
            ]
            if not other_scenes:
                continue
            conflicts.append(
                _conflict(
                    rule_id="ledger.location_jump",
                    label="位置跳跃",
                    severity="warning",
                    start=start,
                    end=end,
                    excerpt=sentence,
                    ledger_entry=(
                        f"{fact.subject_name}｜位置：{fact.value}"
                    ),
                    suggestion=(
                        f"补一句从「{fact.value}」到「{other_scenes[0]}」的移动过程，"
                        "或把场景改回台账位置。"
                    ),
                    entity=fact.subject_name, source_id=fact.id, source_type="narrative_fact",
                )
            )
    return conflicts


def _check_setting_hard_fields(
    sentences: list[tuple[int, int, str]],
    entities: list[Entity],
) -> list[Conflict]:
    characters = [
        entity
        for entity in entities
        if entity.type == "character" and entity.traits
    ]
    if not characters:
        return []
    forms = _entity_forms(entities)
    conflicts: list[Conflict] = []
    for start, end, sentence in sentences:
        hits = _entities_in(sentence, forms)
        for entity in characters:
            if entity.name not in hits:
                continue
            traits = entity.traits or {}
            gender = str(traits.get("gender") or traits.get("性别") or "")
            if "男" in gender:
                markers = GENDER_MARKERS["男"]
                if _has_any(sentence, markers):
                    conflicts.append(
                        _conflict(
                            rule_id="ledger.setting_gender",
                            label="设定卡硬字段矛盾",
                            severity="error",
                            start=start,
                            end=end,
                            excerpt=sentence,
                            ledger_entry=f"设定卡：{entity.name}｜性别：{gender}",
                            suggestion="按设定卡写；要改性别就先改设定卡。",
                            entity=entity.name, source_id=entity.setting_id, source_type="setting_item",
                        )
                    )
            elif "女" in gender:
                markers = GENDER_MARKERS["女"]
                if _has_any(sentence, markers):
                    conflicts.append(
                        _conflict(
                            rule_id="ledger.setting_gender",
                            label="设定卡硬字段矛盾",
                            severity="error",
                            start=start,
                            end=end,
                            excerpt=sentence,
                            ledger_entry=f"设定卡：{entity.name}｜性别：{gender}",
                            suggestion="按设定卡写；要改性别就先改设定卡。",
                            entity=entity.name, source_id=entity.setting_id, source_type="setting_item",
                        )
                    )

            signature = str(traits.get("signature") or traits.get("标志特征") or "")
            if "左" in signature:
                swapped = signature.replace("左", "右")
                if swapped and swapped in sentence:
                    conflicts.append(
                        _conflict(
                            rule_id="ledger.setting_signature",
                            label="设定卡硬字段矛盾",
                            severity="error",
                            start=start,
                            end=end,
                            excerpt=sentence,
                            ledger_entry=f"设定卡：{entity.name}｜标志特征：{signature}",
                            suggestion="按设定卡写左/右；不要镜像。",
                            entity=entity.name, source_id=entity.setting_id, source_type="setting_item",
                        )
                    )
            elif "右" in signature:
                swapped = signature.replace("右", "左")
                if swapped and swapped in sentence:
                    conflicts.append(
                        _conflict(
                            rule_id="ledger.setting_signature",
                            label="设定卡硬字段矛盾",
                            severity="error",
                            start=start,
                            end=end,
                            excerpt=sentence,
                            ledger_entry=f"设定卡：{entity.name}｜标志特征：{signature}",
                            suggestion="按设定卡写左/右；不要镜像。",
                            entity=entity.name, source_id=entity.setting_id, source_type="setting_item",
                        )
                    )

            age_text = str(traits.get("age") or traits.get("年龄") or "")
            age_match = re.fullmatch(r"\s*(\d{1,3})\s*岁?\s*", age_text)
            if age_match:
                expected = int(age_match.group(1))
                for number in re.finditer(r"(\d{1,3})\s*岁", sentence):
                    found = int(number.group(1))
                    if abs(found - expected) < 10:
                        continue
                    name_positions = hits[entity.name]["positions"]
                    if not any(
                        _near(sentence, pos, number.start(), 12)
                        for pos, _ in name_positions
                    ):
                        continue
                    conflicts.append(
                        _conflict(
                            rule_id="ledger.setting_age",
                            label="设定卡硬字段矛盾",
                            severity="warning",
                            start=start,
                            end=end,
                            excerpt=sentence,
                            ledger_entry=f"设定卡：{entity.name}｜年龄：{age_text}",
                            suggestion="核对年龄；若是时间跳跃，写出时间跨度。",
                            entity=entity.name, source_id=entity.setting_id, source_type="setting_item",
                        )
                    )
    return conflicts


# These are deliberately bounded literal checks, not a general NER or clock
# inference engine. Current-state changes, unconfirmed plans, and characters'
# reported claims are not established history.
_ABSOLUTE_DENIAL = re.compile(r"(?:一生|毕生)?(?:也从未|也未曾|也从不|更未曾|更未|从来没有|从来不|从未|未曾|从不)")
_DENIED_ACTION = re.compile(
    r"(?P<verb>去过|到过|来过|见过|持有|拥有|拿过|提过|保管过)(?:过|了)?"
    r"(?P<object>[\u3400-\u9fffA-Za-z0-9·、]{2,60})$"
)
_VISIT_VERBS = ("去过", "到过", "来过", "见过")
_HISTORY_ACTIONS = {
    "去过": ("来到", "抵达", "走进", "踏入", "站在", "到", "去"),
    "到过": ("来到", "抵达", "走进", "踏入", "站在", "到", "去"),
    "来过": ("来到", "抵达", "走进", "踏入", "站在"),
    "见过": ("看见", "见到", "望见", "遇见", "来到", "站在", "走进"),
    "持有": ("持有", "拥有", "提着", "提起", "拿着", "拿起", "手持", "握着", "携带", "带着", "保管", "提", "持"),
    "拥有": ("持有", "拥有", "手持", "握着", "携带", "保管", "拿着"),
    "拿过": ("拿着", "拿起", "手持", "握着"),
    "提过": ("提着", "提起", "手持", "携带", "提"),
    "保管过": ("保管", "持有", "拥有"),
}
_HISTORY_NONFACTUAL = re.compile(
    r"如果|假如|假设|倘若|要是|可能|也许|或许|听说|据说|传闻|"
    r"梦见|梦里|似乎|仿佛|设想|想象|计划|打算|假装|谎称|声称|"
    r"自称|宣称|转述|怀疑|误以为|以为|说过|说道|写道|记载称"
)
_HISTORY_UNCERTAIN = re.compile(
    _HISTORY_NONFACTUAL.pattern + r"|不曾|从未|未曾|没有|并未|不在|不持有|不拥有|不见|没去|没到|没见"
)
_OBJECT_JOIN = re.compile(r"以及|和|与|及|、")
_CLASSIFIER = re.compile(r"^(?:一盏|一把|一本|一个|一件|那盏|那本|那把|那个|那件)")
_PROP_HOLDER_PREDICATES = {
    "holder", "owner", "held_by", "owned_by", "carried_by", "possessor",
    "持有人", "持有者", "所有者", "所有人", "持有", "归属", "保管人", "保管者",
}
_CHARACTER_HOLD_PREDICATES = {"ownership", "possessions", "owns", "owner", "持有", "物品", "拥有", "保管"}


def _history_unquoted(rows: list[tuple[int, int, str]]):
    """Keep quote state across sentence boundaries, without merging words."""
    closers = []
    openers = {**_DIALOGUE_OPENERS, "『": "』", "‘": "’"}
    for start, end, sentence in rows:
        out = []
        for char in sentence:
            if closers:
                if char == closers[-1]:
                    closers.pop()
                elif char in openers:
                    closers.append(openers[char])
                out.append(" ")
            elif char in openers:
                closers.append(openers[char])
                out.append(" ")
            else:
                out.append(char)
        yield start, end, sentence, "".join(out)


def _history_name(value: str, entities: list[Entity]) -> str:
    value = value.strip()
    # Ambiguous aliases are not evidence of a particular person's identity.
    exact = next((entry.name for entry in entities if entry.name == value), None)
    if exact:
        return exact
    aliases = {entry.name for entry in entities if value in entry.aliases}
    if len(aliases) == 1:
        return next(iter(aliases))
    return value if not aliases else ""


def _history_forms(name: str, entities: list[Entity]) -> set[str]:
    return {name, *(alias for entry in entities if entry.name == name
                    for alias in entry.aliases if _history_name(alias, entities) == name)}


def _history_objects(value: str) -> set[str]:
    # Preserve an exact compound name too; split only conventional coordination.
    value = _CLASSIFIER.sub("", value.strip()).removesuffix("了")
    return {value, *(_CLASSIFIER.sub("", item.strip()) for item in _OBJECT_JOIN.split(value))}


def _history_source(facts, prior, entities, subject, verb, obj):
    visit = verb in _VISIT_VERBS
    subject_forms = _history_forms(subject, entities)
    object_forms = _history_forms(obj, entities)
    for fact in facts:
        if fact.confidence != "fact" or _HISTORY_UNCERTAIN.search(fact.value):
            continue
        predicate = fact.predicate.strip().casefold()
        fact_subject = _history_name(fact.subject_name, entities)
        if visit:
            matches = (
                fact_subject == subject and predicate in LOCATION_PREDICATES
                and any(item in fact.value for item in object_forms)
            )
        else:
            # The extraction schema commonly records prop|holder rather than
            # character|owns. Match the exact role and identity, not substrings.
            holder = fact.value.strip()
            holder_forms = {form for name in subject_forms for form in (
                name, f"由{name}持有", f"{name}持有", f"由{name}保管", f"{name}保管",
            )}
            matches = (
                fact.subject_type == "prop" and fact_subject == obj
                and predicate in _PROP_HOLDER_PREDICATES
                and holder in holder_forms
            ) or (
                fact.subject_type == "character" and fact_subject == subject
                and predicate in _CHARACTER_HOLD_PREDICATES
                and bool(object_forms & _history_objects(fact.value))
            )
        if matches:
            return (fact.id, "narrative_fact", f"{fact.subject_name}｜{fact.predicate}：{fact.value}")
    # If extraction missed the fact or a later valid holder has replaced it,
    # an earlier directly asserted completed action is still historical proof.
    actors = "|".join(map(re.escape, sorted(subject_forms, key=len, reverse=True)))
    verbs = "|".join(map(re.escape, sorted(_HISTORY_ACTIONS[verb], key=len, reverse=True)))
    action = re.compile(
        r"^(?:" + actors + r")(?:曾经|曾|正|此前|随后|就|已|已经|一直|亲手|亲自|当时|曾在)*"
        r"(?:" + verbs + r")(?:了|在|过)?(?P<objects>[\u3400-\u9fffA-Za-z0-9·、]{2,100})$"
    )
    for source_id, rows in reversed(prior):
        for _, _, _, old in rows:
            if _HISTORY_UNCERTAIN.search(old):
                continue
            # Do not split a coordinated noun list on 、.
            for clause in re.split(r"[，,；;。！？!?]", old):
                matched = action.fullmatch(clause.strip())
                if not matched:
                    continue
                values = _history_objects(matched["objects"])
                if visit:
                    found = any(
                        value == item or re.fullmatch(re.escape(item) + r"(?:门前|门口|内部|外面|里|内|外|中|旁|边|附近)", value)
                        for item in object_forms for value in values
                    )
                else:
                    found = bool(values & object_forms)
                if found:
                    return source_id, "node", clause.strip()
    return None


_CLOCK_PERIOD = r"(?:凌晨|清晨|早晨|上午|中午|正午|午时|下午|傍晚|晚上|午夜|夜间|半夜|黎明)"
_CLOCK_NUMBER = r"[零〇一二两三四五六七八九十百0-9]{1,3}"
_CLOCK_TIME = (
    r"(?:" + _CLOCK_PERIOD + r")?"
    r"(?:[0-9]{1,2}[:：][0-9]{2}|" + _CLOCK_NUMBER + r"[点时]"
    r"(?:" + _CLOCK_NUMBER + r"分?|半|一刻|三刻)?)"
    r"|(?:正午|中午|午时|午夜|半夜)"
)
_CLOCK_MODES = {
    "exclusive": ("只能", "只", "仅仅", "仅"),
    "fixed": ("每天", "每日", "每晚", "每夜", "固定", "必须", "总是", "始终", "永远"),
    "denial": ("从来没有", "从来不", "从不", "从未", "未曾", "永不", "绝不"),
}
_CLOCK_MODE = {word: mode for mode, words in _CLOCK_MODES.items() for word in words}
_CLOCK_MODE.update({fixed + exclusive: "exclusive" for fixed in _CLOCK_MODES["fixed"]
                    for exclusive in _CLOCK_MODES["exclusive"]})
# A frequency followed by 固定 is one clock modifier, not part of a place name.
_CLOCK_MODE.update({frequency + "固定": "fixed" for frequency in ("每天", "每日", "每晚", "每夜")})
_CLOCK_STATEMENT = re.compile(
    r"(?P<subject>[\u3400-\u9fffA-Za-z0-9·]{0,24}?)"
    r"(?P<mode>" + "|".join(map(re.escape, sorted(_CLOCK_MODE, key=len, reverse=True))) + r")"
    r"(?:都会|会)?(?:在|于)?(?P<time>" + _CLOCK_TIME + r")"
    r"(?:都会|会)?(?:准时|按时|固定|正常)?(?P<event>报时|鸣钟|敲钟|开门|关门|开启|关闭)$"
)


def _clock_number(s: str) -> int | None:
    if s.isascii() and s.isdigit():
        return int(s)
    digits = dict(zip("零一二三四五六七八九", range(10)), 〇=0, 两=2)
    if "十" in s:
        lead, tail = s.split("十", 1)
        if (not lead or lead in digits) and (not tail or tail in digits):
            return (digits.get(lead, 1) * 10) + digits.get(tail, 0)
        return None
    if s and all(char in digits for char in s):
        return int("".join(str(digits[char]) for char in s))
    return None


def _clock_minutes(text: str) -> frozenset[int]:
    """An unlabeled 3点 may mean either 03:00 or 15:00; do not guess."""
    if text in {"正午", "中午", "午时"}:
        return frozenset({12 * 60})
    if text in {"午夜", "半夜"}:
        return frozenset({0})
    period = re.match(_CLOCK_PERIOD, text)
    value = text[period.end():] if period else text
    numeric = re.fullmatch(r"([0-9]{1,2})[:：]([0-9]{2})", value)
    if numeric:
        hour, minute = map(int, numeric.groups())
    else:
        m = re.fullmatch(r"(" + _CLOCK_NUMBER + r")[点时](.*)", value)
        if not m:
            return frozenset()
        hour = _clock_number(m[1])
        tail = m[2].removesuffix("分")
        minute = {"": 0, "半": 30, "一刻": 15, "三刻": 45}.get(tail)
        if minute is None:
            minute = _clock_number(tail)
    if hour is None or minute is None or not (0 <= hour < 24 and 0 <= minute < 60):
        return frozenset()
    if period:
        name = period[0]
        if name in {"下午", "傍晚", "晚上", "夜间", "中午", "正午", "午时"}:
            hour = hour + 12 if 1 <= hour < 12 else hour
        elif hour == 12 and name in {"凌晨", "午夜", "半夜"}:
            hour = 0
        return frozenset({hour * 60 + minute})
    if numeric or hour == 0 or hour > 12:
        return frozenset({hour * 60 + minute})
    return frozenset({(hour % 12) * 60 + minute, (hour % 12 + 12) * 60 + minute})


def _clock_statements(prose: str):
    if _HISTORY_NONFACTUAL.search(prose):
        return
    subject = ""
    for clause in re.split(r"[，,；;。！？!?]", prose):
        match = _CLOCK_STATEMENT.fullmatch(clause.strip())
        if not match:
            subject = ""
            continue
        subject = match["subject"] or subject
        when = _clock_minutes(match["time"])
        if subject and when:
            yield subject, _CLOCK_MODE[match["mode"]], when, match["event"]


def _same_clock_subject(left: str, right: str) -> bool:
    # Exact full-name equality modulo possessive 的; never match a suffix
    # (e.g. 东港白塔 and 青屿港白塔 are different towers).
    return left.replace("的", "") == right.replace("的", "")


def _check_explicit_history_denial(session, project, node, sentences, entities, state):
    conflicts = []
    seen = set()
    rows = list(_history_unquoted(sentences))
    prior = None
    for start, end, sentence, prose in rows:
        if not _ABSOLUTE_DENIAL.search(prose) or _HISTORY_NONFACTUAL.search(prose):
            continue
        subject = ""
        # A subject may carry only between adjacent coordinated denials.
        for part in re.split(r"[，,；;：:。！？!?]", prose):
            mark = _ABSOLUTE_DENIAL.search(part)
            if not mark:
                subject = ""
                continue
            prefix = part[:mark.start()].strip()
            coordinated = mark[0].startswith(("也", "更")) or prefix.endswith(("也", "更", "亦"))
            if prefix:
                prefix = prefix.removesuffix("也").removesuffix("更").removesuffix("亦")
            if prefix:
                subject = _history_name(prefix, entities)
                if not re.fullmatch(r"[\u3400-\u9fffA-Za-z·]{2,24}", subject):
                    subject = ""
            elif not coordinated:
                subject = ""
            action = _DENIED_ACTION.fullmatch(part[mark.end():].strip())
            if not subject or not action:
                subject = ""
                continue
            verb = action["verb"]
            obj_text = action["object"]
            # A coordinated list is a claim about each item, not a third
            # compound item, unless that entire phrase is a known entity.
            if any(obj_text in (entry.name, *entry.aliases) for entry in entities):
                objects = [obj_text]
            else:
                objects = sorted({_CLASSIFIER.sub("", part.strip())
                                  for part in _OBJECT_JOIN.split(obj_text) if part.strip()})
            if prior is None:
                prior = [(old.id, list(_history_unquoted(_sentences(old.content or ""))))
                         for old in state.path if old.id != node.id]
            for item in objects:
                obj = _history_name(item, entities)
                if not obj:
                    continue
                source = _history_source(state.facts, prior, entities, subject, verb, obj)
                if source is None:
                    continue
                sid, stype, proof = source
                # Location aliases in one sentence can point to the same
                # historical fact. Keep separate item-denials even if the
                # earlier factual clause described two items together.
                key = (start, end, subject, sid, stype, proof, None if verb in _VISIT_VERBS else obj)
                if key in seen:
                    continue
                seen.add(key)
                conflicts.append(_conflict(
                    rule_id="history.absolute_denial", label="明确否认已发生事实",
                    severity="warning", start=start, end=end, excerpt=sentence, ledger_entry=proof,
                    suggestion=f"前文已有关于「{obj}」的明确记录；若有意改写历史，先核对并说明改设定。",
                    entity=subject, source_id=sid, source_type=stype,
                ))

    # Only explicitly permanent negatives or mutually exclusive schedules
    # contradict a fixed rule. A single skipped occurrence is not such a claim.
    clock_rows = [(start, end, sentence, list(_clock_statements(prose)))
                  for start, end, sentence, prose in rows]
    if not any(statements for _, _, _, statements in clock_rows):
        return conflicts
    from app.services.story_bible import scoped_story_bible
    bible = scoped_story_bible(session, project, node, resolved_facts=state.facts)
    planned = (load_json(project.story_bible_meta_json) or {}).get("planned_fields", [])
    rules = []
    for field in ("rules", "world"):
        if field in planned:
            continue
        for _, _, rule, prose in _history_unquoted(_sentences(bible.get(field, ""))):
            for subject, mode, when, event in _clock_statements(prose):
                if mode in {"fixed", "exclusive"}:
                    rules.append((subject, when, event, rule))
    for start, end, sentence, statements in clock_rows:
        for subject, mode, when, event in statements:
            for rule_subject, rule_when, rule_event, proof in rules:
                if not _same_clock_subject(subject, rule_subject) or event != rule_event:
                    continue
                incompatible = (
                    mode == "denial" and rule_when.issubset(when)
                    or mode == "exclusive" and rule_when.isdisjoint(when)
                )
                key = (start, end, rule_subject, rule_event, proof)
                if not incompatible or key in seen:
                    continue
                seen.add(key)
                conflicts.append(_conflict(
                    rule_id="world.fixed_rule_denial", label="明确否认固定世界规则",
                    severity="warning", start=start, end=end, excerpt=sentence, ledger_entry=proof,
                    suggestion="核对当前适用的故事事实；如规则已改变，请明确交代。",
                    entity=rule_subject, source_id=project.id, source_type="story_bible",
                ))
    return conflicts


def audit_draft(
    session: Session,
    project: Project,
    node: Node,
    text: str,
    path: list[Node] | None = None,
    *,
    overlay: "LedgerOverlay | None" = None,
    state: ReviewState | None = None,
    entities_snapshot: list[Entity] | None = None,
) -> list[Conflict]:
    """草稿审核：生成后、确认前跑；返回全部冲突。

    `overlay` 是本次生成的一次性台账基线：临时事实/事件参与检查，已覆盖
    事实不再参与；`allow_conflicts` 命中的冲突直接跳过，不进入门禁计数。
    """
    if not (text or "").strip():
        return []
    state = state or load_review_state(session, project, node, overlay)
    valid_facts, valid_relations, all_events = state.facts, state.relations, state.events
    # An enhanced writer can reuse the complete setting/entity snapshot from
    # this request. Other callers retain the original freshly-loaded behavior.
    entities = (entities_snapshot if entities_snapshot is not None else
                load_entities(session, project.id, scoped_state=state))
    sentences = _sentences(text)

    conflicts: list[Conflict] = []
    conflicts.extend(_check_dead_characters(sentences, entities, valid_facts))
    conflicts.extend(_check_incapacitated(sentences, entities, valid_facts))
    conflicts.extend(_check_knowledge(sentences, entities, valid_relations))
    conflicts.extend(_check_events(sentences, all_events))
    conflicts.extend(_check_location(sentences, entities, valid_facts))
    conflicts.extend(_check_setting_hard_fields(sentences, entities))
    conflicts.extend(_check_explicit_history_denial(session,project,node,sentences,entities,state))
    if overlay is not None:
        conflicts = [
            item
            for item in conflicts
            if not overlay.allows(item.rule_id, item.entity)
        ]
    conflicts.sort(key=lambda item: (item.start, item.rule_id))
    return conflicts


def audit_ledger_update(
    session: Session,
    project: Project,
    parsed: dict[str, Any],
    *, node: Node | None = None,
) -> list[Conflict]:
    """确认后提取时的台账比对；只报告版本变化，不阻塞写入。

    确认正文是真相源：新值会覆盖旧值（旧条目标 superseded），这里列出
    「哪条变了」，供提取结果与台账页展示。
    """
    if not isinstance(parsed, dict):
        return []
    conflicts: list[Conflict] = []
    # 自动抽取必须提供确认目标。无目标的作者全局比对只看明确的全局状态。
    if node is not None:
        path = compute_path_to_node(session, project, node)
        facts, relations, _ = ledger.collect_valid(session, project.id, path, node.id, phase="before")
    else:
        facts = [r for r in ledger.list_facts(session, project.id) if r.valid_from_node is None and r.source == "author"]
        relations = [r for r in ledger.list_relations(session, project.id) if r.valid_from_node is None and r.source == "author"]

    for payload in (
        parsed.get("facts") if isinstance(parsed.get("facts"), list) else []
    ):
        if not isinstance(payload, dict):
            continue
        subject_name = str(payload.get("subject_name") or "").strip()
        predicate = str(payload.get("predicate") or "").strip()
        value = str(payload.get("value") or "").strip()
        if not subject_name or not predicate or not value:
            continue
        existing = next((r for r in facts if r.subject_name == subject_name and r.predicate == predicate), None)
        if existing is not None and existing.value != value:
            conflicts.append(
                _conflict(
                    rule_id="ledger.version_change",
                    label="事实版本更新",
                    severity="info",
                    start=0,
                    end=0,
                    excerpt=f"{subject_name}｜{predicate}：{existing.value} → {value}",
                    ledger_entry=f"旧值：{existing.value}",
                    suggestion="按确认正文自动覆盖；旧条目标 superseded。",
                    entity=subject_name,
                )
            )

    for payload in (
        parsed.get("relations")
        if isinstance(parsed.get("relations"), list)
        else []
    ):
        if not isinstance(payload, dict):
            continue
        a_name = str(payload.get("a_name") or "").strip()
        b_name = str(payload.get("b_name") or "").strip()
        if not a_name or not b_name:
            continue
        existing = next((r for r in relations if {r.a_name,r.b_name} == {a_name,b_name}), None)
        if existing is None:
            continue
        new_surface = str(payload.get("surface") or "").strip()
        new_true = str(payload.get("true_relation") or "").strip()
        if (new_surface and new_surface != (existing.surface or "")) or (
            new_true and new_true != (existing.true_relation or "")
        ):
            conflicts.append(
                _conflict(
                    rule_id="ledger.version_change",
                    label="关系版本更新",
                    severity="info",
                    start=0,
                    end=0,
                    excerpt=f"{a_name} → {b_name}",
                    ledger_entry=(
                        f"旧：表面 {existing.surface or '（空）'}；"
                        f"真实 {existing.true_relation or '（空）'}"
                    ),
                    suggestion="按确认正文自动覆盖；旧条目标 superseded。",
                    entity=f"{a_name} → {b_name}",
                )
            )

    return conflicts