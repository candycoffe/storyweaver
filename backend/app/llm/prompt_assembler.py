"""8 块提示词装配：纯代码，不调模型，同一镜头装配 N 次逐字相同。

为什么不用模型写提示词：模型每写一次措辞都不同，同一条提示词改一个词
就换了张脸；而且它会自作主张加「电影感」「杰作」这类不落地的形容词，
把真正的约束（锁定词、光线、负向项）挤到 600 字之后被生图工具忽略。

装配规则（总方案 §9.1）：
1. 画幅   project.aspect_ratio，1 行
2. 风格   画风卡 medium/palette/texture，预算 60
3. 取景   景别+角度+焦段+构图枚举直拼，预算 60
4. 主体   锁定词原样 + subject，预算 160
5. 神态   expression，预算 60，禁心理词
6. 环境   场景锁定词 + 前/中/后景，预算 140
7. 光线   枚举 + 场景卡 traits.lighting，预算 60
8. 排除   负向词并集，不占正向预算

总长 ≤600 字。超长时按 2→6→4 顺序截断——先砍风格修辞，再砍环境铺陈，
最后才动主体。**锁定词永不截断**：改了锁定词，跨镜一致性立刻崩。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from app.llm.shot_options import NEGATIVE_BASELINE, merge_negative

# 与 services/shot_check.py 的 PROMPT_MAX_CHARS 必须一致；
# 门禁按它报 E06，装配按它截断。
PROMPT_MAX_CHARS = 600

# 各块正向预算（排除块不占）。
BLOCK_BUDGETS: dict[str, int] = {
    "style": 60,
    "framing": 60,
    "subject": 160,
    "expression": 60,
    "environment": 140,
    "light": 60,
}

# 截断顺序：先牺牲修辞，最后才动主体。主体里含锁定词，风险最高。
TRUNCATE_ORDER: tuple[str, ...] = ("style", "environment", "subject")

BLOCK_ORDER: tuple[str, ...] = (
    "aspect",
    "style",
    "framing",
    "subject",
    "expression",
    "environment",
    "light",
    "exclusions",
)

BLOCK_LABELS: dict[str, str] = {
    "aspect": "画幅",
    "style": "风格",
    "framing": "取景",
    "subject": "主体",
    "expression": "神态",
    "environment": "环境",
    "light": "光线",
    "exclusions": "排除",
}

# 神态块禁用的心理词：模型爱写「内心忐忑」「若有所思」，
# 生图工具读不懂情绪词，只会给一张平均脸。
PSYCHOLOGY_WORDS: tuple[str, ...] = (
    "内心",
    "心里",
    "心理",
    "若有所思",
    "若有所思地",
    "思绪",
    "情绪复杂",
    "百感交集",
    "感慨",
    "回忆",
    "想起",
    "不禁",
    "仿佛",
    "似乎在想",
)

# 动作过程词：静态生图只写起点定格，写了动作过程会出双影/糊影。
ACTION_WORDS: tuple[str, ...] = (
    "正在",
    "缓缓地",
    "慢慢地",
    "逐渐",
    "渐渐地",
    "一边",
    "然后",
    "接着",
    "随即",
)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _clip(value: str, budget: int) -> str:
    """按预算截断；不切断标点前的完整短句更好读，但简单截断已够。"""
    value = value.strip()
    if len(value) <= budget:
        return value
    return value[:budget].rstrip("，,、；; ")


def _strip_noise(value: str, *, action: bool = False) -> str:
    """清掉心理词与动作过程词。这是「只写定格」的具体执行。"""
    text = value
    for word in PSYCHOLOGY_WORDS:
        text = text.replace(word, "")
    if action:
        for word in ACTION_WORDS:
            text = text.replace(word, "")
    # 清完后可能留下连续标点与首尾空白
    while "，，" in text or "。。" in text:
        text = text.replace("，，", "，").replace("。。", "。")
    return text.strip(" ，,。、；;")


def _join(parts: Iterable[str], sep: str = "，") -> str:
    seen: list[str] = []
    for part in parts:
        value = _text(part)
        if value and value not in seen:
            seen.append(value)
    return sep.join(seen)


def _json_obj(raw: Any) -> dict[str, Any]:
    """把 TEXT 列 / dict / None 统一成 dict。

    装配器既被路由调用（拿到的是 JSON 字符串），也被测试与后台任务调用
    （拿到的是 dict）。只认字符串会在后者上静默变空，导致整块内容消失。
    """
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        import json

        try:
            loaded = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return loaded if isinstance(loaded, dict) else {}
    return {}


def _visual_style(project: Any) -> dict[str, Any]:
    visual = _json_obj(getattr(project, "visual_style_json", None))
    style = visual.get("style")
    return style if isinstance(style, dict) else {}


def _style_block(project: Any) -> str:
    """画风块：预设 + 媒介 + 色调 + 质感。不带「电影感」这类空词。

    画风卡为空时给一个中性默认值而不是留空——E05 要求 8 块都非空，
    空块会把「还没填画风」这件小事升级成导出阻断，误报。
    """
    visual = _json_obj(getattr(project, "visual_style_json", None))
    style = _visual_style(project)
    presets = [
        str(item).strip()
        for item in (visual.get("presets") or [])
        if str(item).strip()
    ]

    parts: list[str] = []
    if presets:
        parts.append("、".join(dict.fromkeys(presets)))
    for key in ("medium", "palette", "texture"):
        value = _text(style.get(key))
        if value:
            parts.append(_clip(value, 24))
    text = _join(parts)
    return _clip(text, BLOCK_BUDGETS["style"]) if text else "写实摄影，自然色"


def _framing_block(shot: Any) -> str:
    """取景块：枚举直拼，不修饰。有值才出现，空槽位不占字。"""
    return _clip(
        _join(
            [
                _text(getattr(shot, "shot_type", None)),
                _text(getattr(shot, "angle", None)),
                _text(getattr(shot, "focal_length", None)),
                _text(getattr(shot, "composition", None)),
                _text(getattr(shot, "camera_motion", None)),
            ]
        ),
        BLOCK_BUDGETS["framing"],
    )


def _lock_words_for(
    lock_ids: Iterable[str], locks_pool: Iterable[Mapping[str, Any]]
) -> tuple[list[str], list[str]]:
    """按 lock_id 找出锁定词原文；返回 (词列表, 找不到的 id 列表)。

    注意这里返回的是**词**不是 id：写进提示词的必须是原样词串，
    写 id 等于没写（E07 抓的就是这个）。
    """
    by_id: dict[str, Mapping[str, Any]] = {}
    for lock in locks_pool:
        lock_id = _text(lock.get("id"))
        if lock_id:
            by_id[lock_id] = lock
    words: list[str] = []
    missing: list[str] = []
    for lock_id in lock_ids:
        key = _text(lock_id)
        if not key:
            continue
        lock = by_id.get(key)
        if lock is None:
            missing.append(key)
            continue
        value = _text(lock.get("words"))
        if value:
            words.append(value)
    return words, missing


def _lock_words_for_item(
    lock_ids: Iterable[str],
    locks_pool: Iterable[Mapping[str, Any]],
    *,
    item_ids: set[str],
) -> list[str]:
    """取属于 `item_ids` 的锁定词原文。

    用 `owner_id` 判断归属（由调用方在展开锁池时打上）。
    """
    by_id: dict[str, Mapping[str, Any]] = {}
    for lock in locks_pool:
        lock_id = _text(lock.get("id"))
        if lock_id:
            by_id[lock_id] = lock
    words: list[str] = []
    for lock_id in lock_ids:
        lock = by_id.get(_text(lock_id))
        if lock is None:
            continue
        owner = _text(lock.get("owner_id"))
        if owner not in item_ids:
            continue
        value = _text(lock.get("words"))
        if value:
            words.append(value)
    return words


def _subject_block(
    shot: Any, characters: Iterable[Any], lock_words: list[str]
) -> str:
    """主体块：锁定词必须原样出现，再加镜头自己的主体描述。

    顺序有讲究：锁定词在前——生图工具对提示词前半段权重更高。
    锁定词**不参与预算裁剪**，只有剩下的部分按预算缩。
    """
    explicit = _strip_noise(
        _text(getattr(shot, "visual_description", None)), action=True
    )
    prefix = _join(lock_words)
    people = []
    for item in characters:
        name = _text(getattr(item, "name", None))
        if not name:
            continue
        details = [
            _clip(value, 24)
            for key in ("appearance", "outfit")
            if (value := _text(getattr(item, key, None)))
            and value not in explicit and value not in prefix
        ]
        if details:
            people.append(f"{name}（{'，'.join(details)}）")
        elif name not in explicit:
            people.append(name)
    for word in lock_words:
        explicit = explicit.replace(word, "").strip("，。、 ")
    # 预算是给「除锁定词以外」的部分。锁定词超长时整块超预算，
    # 此时宁可让门禁报 E06 由人决定，也不动手改锁定词。
    # -1 是给锁定词与尾巴之间的那个分隔符留位，否则拼接后正好超 1 字。
    room = max(BLOCK_BUDGETS["subject"] - len(prefix) - (1 if prefix else 0), 0)
    tail = _clip(_join([*people, explicit]), room) if room else ""
    return _join([prefix, tail])


def _expression_block(shot: Any) -> str:
    """神态块：只取可见表情，清掉心理词。预算 60。"""
    raw = _strip_noise(_text(getattr(shot, "mood", None)))
    return _clip(raw, BLOCK_BUDGETS["expression"])


def _environment_block(
    shot: Any, scenes: Iterable[Any], lock_words: list[str]
) -> str:
    """环境块：场景锁定词 + 场景卡描述 + 镜头自己的环境补充。

    注意不重复放 `visual_description`——它已经进了主体块。
    只有没挂场景卡（空镜常见）时，才用它兜底，否则环境块整块为空。
    """
    scene_list = list(scenes)
    prefix = _join(lock_words)
    parts: list[str] = []
    for scene in scene_list:
        name = _text(getattr(scene, "name", None))
        description = _strip_noise(
            _text(getattr(scene, "description", None)), action=True
        )
        if name:
            parts.append(name)
        if description:
            parts.append(_clip(description, 40))
    if not scene_list:
        parts.append(
            _strip_noise(
                _text(getattr(shot, "visual_description", None)), action=True
            )
        )
    room = max(BLOCK_BUDGETS["environment"] - len(prefix) - (1 if prefix else 0), 0)
    tail = _clip(_join(parts), room) if room else ""
    return _join([prefix, tail])


def _light_block(shot: Any, scenes: Iterable[Any]) -> str:
    """光线块：枚举值优先，场景卡的光线设定补在后。预算 60。"""
    parts: list[str] = []
    lighting = _text(getattr(shot, "lighting", None))
    if lighting:
        parts.append(lighting)
    for scene in scenes:
        traits = _json_obj(getattr(scene, "traits_json", None))
        scene_light = _text(traits.get("lighting"))
        if scene_light:
            parts.append(_clip(scene_light, 30))
    return _clip(_join(parts), BLOCK_BUDGETS["light"])


def _merge_blocks(blocks: dict[str, str]) -> str:
    """按固定顺序拼成一段正向提示词；空块不占位、不留空标点。"""
    return _join([
        blocks.get(key, "") for key in BLOCK_ORDER if key != "exclusions"
        # 无场景卡时环境块的兜底画面已在主体中，成品只拼一次。
        and not (key == "environment" and blocks.get(key, "") in blocks.get("subject", ""))
    ])


def _truncate_to_limit(
    blocks: dict[str, str], *, limit: int = PROMPT_MAX_CHARS
) -> dict[str, str]:
    """总长超限时按 style → environment → subject 顺序继续压缩。

    注意：单块预算在各自构造时已经执行（见 `_subject_block` 等），
    本函数只处理「每块都合规但加起来超 600」的情况。
    锁定词不在此处裁剪——它们已被放在块首且不计入预算。
    """
    result = dict(blocks)
    if len(_merge_blocks(result)) <= limit:
        return result

    for key in TRUNCATE_ORDER:
        current = result.get(key, "")
        if not current:
            continue
        overflow = len(_merge_blocks(result)) - limit
        if overflow <= 0:
            break
        keep = max(len(current) - max(overflow, 1), 0)
        result[key] = _clip(current, keep) if keep > 0 else ""
    return result


def assemble_prompt_blocks(
    *,
    project: Any,
    shot: Any,
    characters: Iterable[Any] = (),
    scenes: Iterable[Any] = (),
    locks_pool: Iterable[Mapping[str, Any]] = (),
    extra_negative: Iterable[str] = (),
) -> dict[str, Any]:
    """装配 8 块，返回可直接落库的 dict。

    返回结构：
    - 8 个块的文本（`exclusions` 是词列表）
    - `positive` / `negative` 拼好的成品，双写兼容旧导出
    - `lock_missing` 引用了但未定义的锁定词 id，供门禁 E07 提示
    - `truncated` 是否发生过截断，前端据此显示提示
    """
    characters = list(characters)
    scenes = list(scenes)
    pool = list(locks_pool)

    referenced = getattr(shot, "lock_ids", None)
    if referenced is None:
        # 旧镜头没有单独的 lock_ids 列。从上一版装配文本恢复已采用的锁，
        # 既不把整个项目的锁强加给本镜，也不因重生成而丢掉锁。
        old = _json_obj(getattr(shot, "prompt_blocks_json", None))
        prior = " ".join(_text(old.get(k)) for k in ("subject", "environment"))
        referenced = list(dict.fromkeys([
            *(old.get("_lock_ids") or []),
            *(lock["id"] for lock in pool if lock.get("id")
              and (word := _text(lock.get("words"))) and word in prior),
        ]))
    if isinstance(referenced, str):
        referenced = [referenced]
    referenced_ids = [_text(value) for value in referenced if _text(value)]

    scene_ids = {_text(getattr(scene, "id", None)) for scene in scenes} - {""}
    character_ids = {
        _text(getattr(character, "id", None)) for character in characters
    } - {""}

    # 锁定词按所属卡片分派：场景卡的锁进环境块，其余进主体块。
    # 分派错了会让「藏青大衣」跑到环境里，人物一致性直接失效。
    # 没有 owner_id 的老数据一律进主体块——那里更靠前，写错也更容易被看到。
    scene_lock_words = _lock_words_for_item(
        referenced_ids, pool, item_ids=scene_ids
    )
    subject_lock_words = _lock_words_for_item(
        referenced_ids, pool, item_ids=character_ids
    )
    accounted = set(scene_lock_words) | set(subject_lock_words)
    # 既不属于人物卡也不属于场景卡的（道具锁、或池里没有 owner 的老数据）
    # 统一并入主体块，宁可重复也不能丢。
    for lock_id in referenced_ids:
        lock = next(
            (entry for entry in pool if _text(entry.get("id")) == _text(lock_id)),
            None,
        )
        if lock is None:
            continue
        words = _text(lock.get("words"))
        if words and words not in accounted:
            subject_lock_words.append(words)
            accounted.add(words)

    _, lock_missing = _lock_words_for(referenced_ids, pool)

    blocks: dict[str, str] = {
        "aspect": _text(getattr(project, "aspect_ratio", None)) or "9:16",
        "style": _style_block(project),
        "framing": _framing_block(shot),
        "subject": _subject_block(shot, characters, subject_lock_words),
        "expression": _expression_block(shot),
        "environment": _environment_block(shot, scenes, scene_lock_words),
        "light": _light_block(shot, scenes),
    }

    before = _merge_blocks(blocks)
    trimmed = _truncate_to_limit(blocks)
    positive = _merge_blocks(trimmed)

    # 负向词并集：基线 ∪ 媒介互斥项 ∪ 画风卡禁止项 ∪ 镜头级补充
    style = _visual_style(project)
    prohibitions_raw = style.get("visual_prohibitions")
    prohibitions: list[str] = []
    if isinstance(prohibitions_raw, str):
        # 画风卡是自由文本，分隔符三种都见过：全角逗号、顿号、半角逗号。
        normalized = (
            prohibitions_raw.replace("，", ",").replace("、", ",").replace("；", ",")
        )
        prohibitions = [item.strip() for item in normalized.split(",") if item.strip()]
    elif isinstance(prohibitions_raw, list):
        prohibitions = [str(item).strip() for item in prohibitions_raw if str(item).strip()]

    medium = _text(style.get("medium"))
    negative_tokens = merge_negative(
        existing=_text(getattr(shot, "negative_prompt", None)),
        prohibitions=[*prohibitions, *[_text(item) for item in extra_negative if _text(item)]],
        medium=medium,
    )

    payload_blocks: dict[str, Any] = dict(trimmed)
    payload_blocks["exclusions"] = negative_tokens

    return {
        "blocks": payload_blocks,
        "positive": positive,
        "negative": "，".join(negative_tokens),
        "lock_missing": lock_missing,
        "truncated": positive != before,
        "length": len(positive),
    }


def assemble_shot(
    *,
    project: Any,
    shot: Any,
    characters: Iterable[Any] = (),
    scenes: Iterable[Any] = (),
    locks_pool: Iterable[Mapping[str, Any]] = (),
    extra_negative: Iterable[str] = (),
    block: str | None = None,
) -> dict[str, Any]:
    """装配并把 8 块写回 ORM 对象（不提交，由调用方决定事务边界）。"""
    result = assemble_prompt_blocks(
        project=project,
        shot=shot,
        characters=characters,
        scenes=scenes,
        locks_pool=locks_pool,
        extra_negative=extra_negative,
    )
    from app.schemas import dump_json_value

    existing = _json_obj(getattr(shot, "prompt_blocks_json", None))
    if block and existing:
        existing[block] = result["blocks"][block]
        result["blocks"] = existing
        if block == "exclusions":
            result["positive"] = shot.positive_prompt
        else:
            result["positive"] = _merge_blocks(existing)
            result["negative"] = shot.negative_prompt
        result["length"] = len(result["positive"] or "")
    shot.prompt_blocks_json = dump_json_value(result["blocks"])
    shot.positive_prompt = result["positive"]
    shot.negative_prompt = result["negative"]
    return result


def baseline_negative() -> list[str]:
    """给前端展示用的基线负向词。"""
    return list(NEGATIVE_BASELINE)
