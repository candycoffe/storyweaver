"""局部 AI 编辑（方案 §3.9）。

与整章起草/润色是两件不同的事：

- 整章生成可以改变叙述顺序、合并段落、重写结尾；局部编辑**只能在选中的
  那一段里改**，选区外的每一个字符都必须原样保留。
- 所以这里不追求「模型听话」，而是生成后**确定性比对**：把建议稿拼回原文，
  检查选区外的文本是否与原文逐字节相同。不同就拒绝采纳（
  `LOCAL_EDIT_OUT_OF_SELECTION`），不给用户一个「看起来差不多」的结果。

选区用字符偏移 `selection_start` / `selection_end` 表示，对应 textarea 的
`selectionStart` / `selectionSetRange`，不是行号——行号在软换行和 CRLF 下
会漂移。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.errors import AppError
from app.llm.context_pack import build_content_context
from app.models import Node, Project
from app.schemas import GenerationMeta
from app.services.content_generation import generate_once

# 直接喂给模型的选区上限。超过这个长度，与其说「局部编辑」，不如让作者
# 用整章润色——那时模型更容易保持全局节奏，也更省一次失败重试。
MAX_SELECTION_CHARS = 2000

# 建议稿长度的容忍比例。模型常见失效是把一段扩写成三倍，或只回一句
# 「好的」；两种都会让作者白读一遍。
_MIN_RATIO = 0.3
_MAX_RATIO = 3.0

EDIT_INTENTS: dict[str, str] = {
    "polish": "润色：只改善语言与节奏，不改变情节、人物、视角与信息量",
    "tighten": "精简：删掉重复、赘词与拖沓的过渡，保留全部关键信息",
    "expand": "展开：把概述写成具体场景，只补充与冲突、人物、氛围直接相关的细节",
    "dialogue": "对白：让人物说话更符合各自身份与当下情绪，保留原有信息交换",
    "rhythm": "节奏：调整句子长短与段落切分，让紧张处更快、停顿处更稳",
}


@dataclass(frozen=True)
class LocalEditResult:
    text: str
    suggestion: str
    meta: GenerationMeta
    selection_start: int
    selection_end: int
    base_content_hash: str
    # 模型把上下文一起返回了，已剥掉。前端提示一句，作者才知道为什么
    # 建议稿比预期短。
    echoed_context: bool = False
    # 逐段采纳用：段数对得上时给出配对，对不上就是空数组。
    segments: list[dict[str, object]] = field(default_factory=list)


def _normalize_range(content: str, start: int, end: int) -> tuple[int, int]:
    """校验并规整选区。

    前端传来的偏移量必须落在正文范围内，且 `start < end`。这里不做「自动
    修正到最近的句子边界」之类的贴心处理：一旦偏移错了，选区外的校验就
    失去意义，宁可报错让前端修。
    """
    length = len(content)
    if start < 0 or end > length or start >= end:
        raise AppError(
            422,
            "LOCAL_EDIT_RANGE_INVALID",
            f"选区超出正文范围（0–{length}）：{start}–{end}",
            False,
        )
    if end - start > MAX_SELECTION_CHARS:
        raise AppError(
            422,
            "LOCAL_EDIT_SELECTION_TOO_LONG",
            f"选中的片段有 {end - start} 字，超过局部编辑上限 "
            f"{MAX_SELECTION_CHARS} 字；这么长的片段请用整章润色",
            False,
        )
    return start, end


def build_local_edit_prompt(
    *,
    selected: str,
    before: str,
    after: str,
    intent: str,
) -> tuple[str, str]:
    """局部改写提示词。

    前后文只作为**语境**给模型看，并在提示词里明确写「不要重写它们」——
    否则模型很自然地会把上下文一起润色，然后选区外校验必然失败，作者只
    看到一句「模型改到了选区外」，不知道为什么。
    """
    action = EDIT_INTENTS.get(intent, EDIT_INTENTS["polish"])
    system = (
        "你是中文小说写作助手，负责修改一段被选中的正文。"
        f"本次任务是{action}。"
        "【输出】只输出改写后的这一段本身，不要标题、解释、引号或 Markdown 代码块。"
    )

    before_block = (
        f"【上文｜仅供理解语境，不要重写】\n…{before}\n\n" if before else ""
    )
    after_block = f"\n\n【下文｜仅供理解语境，不要重写】\n{after}…" if after else ""
    user = (
        f"{before_block}"
        f"【需要改写的片段】\n{selected}"
        f"{after_block}\n\n"
        "【要求】\n"
        f"1. {action}；\n"
        "2. 只输出这一段改后的版本，长度与原文相近，不要续写后文；\n"
        "3. 保持人称、时态、称呼与专有名词不变；\n"
        "4. 不要添加原文没有的情节、人物或关键物件。"
    )
    return system, user




# 分段：按一个或多个空行切。逐段采纳只在「两侧段数相同」时提供——
# 段数不同说明模型重排了结构，这时硬配对会把不相关的两段放在一起给人看。
_SEGMENT_SPLIT = re.compile(r"\n\s*\n")


def split_paragraphs(text: str) -> list[str]:
    """按空行切段，去掉空段与首尾空白。"""
    parts = [part.strip() for part in _SEGMENT_SPLIT.split((text or "").strip())]
    return [part for part in parts if part]


def build_segments(original: str, suggestion: str) -> list[dict[str, object]]:
    """把原文与建议按段配对，供「逐段采纳」。

    只在两种条件下提供：段数相同，且按 `\n\n` 重组的原文与原文本身一致。
    后者保证「拼回去」不会悄悄改动原作者的空行结构——本模块的硬约束是
    「选区外一个字都不能变」，选区内也不该因为分段而变形。
    """
    left = split_paragraphs(original)
    right = split_paragraphs(suggestion)
    # 至少两段才有「逐段」可言；一段时整段替换就是唯一选择，别多一步。
    if len(left) < 2 or len(left) != len(right):
        return []
    if "\n\n".join(left) != (original or "").strip():
        return []
    return [
        {"index": index, "original": a, "suggestion": b}
        for index, (a, b) in enumerate(zip(left, right))
    ]

def splice_suggestion(content: str, start: int, end: int, suggestion: str) -> str:
    """把建议稿拼回原文，得到完整的新正文。"""
    return content[:start] + suggestion + content[end:]


# 回显检测的比对长度。太短会把正常的巧合重复当成回显（比如一个「他」
# 字），太长则模型只回显半句时抓不到。
_ECHO_PROBE = 12


def strip_context_echo(
    suggestion: str, before: str, after: str
) -> tuple[str, bool]:
    """剥掉模型把上下文一起返回的那部分。

    这是局部改写最常见的失效：提示词里给了上文，模型就把上文一起抄进
    输出。如果直接拼回去，选区前后各会多出一段重复文字，读者看到的
    是「他推开门。他推开门。」。

    这里做**精确匹配**的剥离，不是模糊判断：只有当建议稿的开头逐字等于
    上文末尾、或结尾逐字等于下文开头时才剥。剥掉的部分本来就会被拼接
    原样还原，所以不会丢作者的字。

    返回 (处理后的建议稿, 是否剥过)。
    """
    text = suggestion
    stripped = False
    if before:
        probe = before[-_ECHO_PROBE:] if len(before) >= _ECHO_PROBE else before
        if probe and text.startswith(probe):
            text = text[len(probe) :]
            stripped = True
        elif text.startswith(before):
            text = text[len(before) :]
            stripped = True
    if after:
        probe = after[:_ECHO_PROBE] if len(after) >= _ECHO_PROBE else after
        if probe and text.endswith(probe):
            text = text[: -len(probe)]
            stripped = True
        elif text.endswith(after):
            text = text[: -len(after)]
            stripped = True
    return text.strip(), stripped


def check_selection_only(
    content: str,
    start: int,
    end: int,
    suggestion: str,
) -> str | None:
    """确定性校验：这次改写是否可以采纳。

    返回 `None` 表示通过；否则返回一句给人看的失败原因。

    拼接本身由 `splice_suggestion` 保证「选区外逐字节不变」——那是构造上
    成立的，不需要再校验（校验也必然通过，属于自欺）。真正会破坏文档的
    是**建议稿自身**：空的、被截断的、回显了上下文的、或者干脆扩写成
    另一篇文章。所以这里只校验建议稿。
    """
    if not suggestion.strip():
        return "改写结果是空的，没有可采纳的内容"

    original = content[start:end]
    original_len = max(len(original), 1)
    ratio = len(suggestion) / original_len
    if ratio < _MIN_RATIO:
        return (
            f"改写结果只有原文的 {ratio:.0%}，疑似被截断或只回了说明；"
            "请重试或换个改法"
        )
    if ratio > _MAX_RATIO:
        return (
            f"改写结果有原文的 {ratio:.0%}，已经超出局部编辑的范围；"
            "如果要扩写整节，请用整章润色"
        )
    return None


def run_local_edit(
    *,
    session: Session,
    project: Project,
    node: Node,
    selection_start: int,
    selection_end: int,
    intent: str,
    instruction: str | None = None,
    provider_factory=None,
) -> LocalEditResult:
    """生成局部改写建议；**不写库**。

    写不写由路由决定：`preview=true` 时只回建议稿，作者确认后再走共享
    保存通道（带 `base_content_hash` 乐观锁）。
    """
    from app.services import agent_save

    content = node.content or ""
    if not content.strip():
        raise AppError(422, "CONTENT_REQUIRED", "正文为空，先写一段再来改", False)

    start, end = _normalize_range(content, selection_start, selection_end)
    selected = content[start:end]
    if not selected.strip():
        raise AppError(
            422, "LOCAL_EDIT_SELECTION_EMPTY", "选中的是空白，换个范围再试", False
        )

    # 上文只取紧邻的一小段：局部改写需要的是语气与指代关系，不是整章大纲；
    # 全文塞进去反而会让模型把「理解语境」误当成「重写全文」。
    before = content[max(0, start - 300) : start]
    after = content[end : end + 200]
    system, user = build_local_edit_prompt(
        selected=selected, before=before, after=after, intent=intent
    )
    if instruction:
        user = f"{user}\n\n【作者补充】\n{instruction[:500]}"

    generated = generate_once(
        project=project,
        session=session,
        endpoint="nodes:content:local-edit",
        system=system,
        user=user,
        mode="polish",
        **({"provider_factory": provider_factory} if provider_factory else {}),
    )
    suggestion, echoed = strip_context_echo(generated.text.strip(), before, after)

    failure = check_selection_only(content, start, end, suggestion)
    if failure is not None:
        raise AppError(
            422,
            "LOCAL_EDIT_OUT_OF_SELECTION",
            failure,
            True,
        )

    return LocalEditResult(
        text=splice_suggestion(content, start, end, suggestion),
        suggestion=suggestion,
        meta=generated.meta,
        selection_start=start,
        selection_end=end,
        base_content_hash=agent_save.content_hash(content),
        echoed_context=echoed,
        segments=build_segments(content[start:end], suggestion),
    )


def build_edit_context_note(session: Session, project: Project, node: Node) -> str:
    """给前端显示的上下文摘要（可选）。

    局部编辑同样受台账/设定约束，但作者关心的是「这次改动有没有踩设定」，
    不是完整清单；这里只回报块数量，供预览卡角标使用。
    """
    context = build_content_context(
        session=session,
        project=project,
        node=node,
        active_path=[node],
        mode="polish",
    )
    return f"{len(context.blocks)} 个上下文块"

# --- 诊断模式（方案 §3.9「先让作者选诊断/改写」） ---------------------------

# 诊断只给意见、不改稿：不返回 suggestion、不拼正文、不写库。它的价值在
# 「指出哪一句有问题」，所以每条意见必须能指回原文——指不回去的意见，
# 作者无从核对，等于让模型空口断言。
DIAGNOSE_MAX_ISSUES = 6
DIAGNOSE_MIN_ISSUES = 2
DIAGNOSE_QUOTE_MAX = 120
DIAGNOSE_COMMENT_MAX = 200

# 「改法」在诊断模式下变成「看什么」：同一组意图，两种用法。
DIAGNOSE_FOCUS: dict[str, str] = {
    "polish": "语言与节奏：句子是否拖沓、语序是否别扭、有没有该停不停",
    "tighten": "冗余：重复、赘词、说了两遍的信息、可删的过渡",
    "expand": "信息密度：该有细节的地方是不是只剩概述",
    "dialogue": "对白：人物说话是否符合身份与当下情绪、有没有解释性台词",
    "rhythm": "节奏：段落切分与句长分布，紧张处是否被长句拖慢",
}


@dataclass(frozen=True)
class DiagnoseIssue:
    """一条能指回原文的意见。"""

    kind: str
    quote: str
    comment: str
    fix: str
    # quote 是否真在原文里（精确或空白归一后）。指不回去也不丢，
    # 但要标出来——作者一眼就知道这条别当真。
    quote_matched: bool


@dataclass(frozen=True)
class LocalDiagnoseResult:
    summary: str
    issues: list[DiagnoseIssue]
    meta: GenerationMeta
    selection_start: int
    selection_end: int
    base_content_hash: str
    # 完全用不上、被丢掉的意见条数：让「模型给了 5 条」和「你能用 2 条」分开。
    dropped: int = 0


def _squash(text: str) -> str:
    """去掉全部空白，用于「模型抄原文时多带了换行」这种比对。"""
    return re.sub(r"\s+", "", text or "")


def quote_matches(quote: str, selected: str) -> bool:
    """意见是否指得回原文：先精确，再按去空白后的文本比。"""
    if not quote.strip():
        return False
    if quote in selected:
        return True
    squashed = _squash(quote)
    return bool(squashed) and squashed in _squash(selected)


def build_diagnose_prompt(
    *,
    selected: str,
    before: str,
    after: str,
    intent: str,
    instruction: str | None = None,
) -> tuple[str, str]:
    """诊断提示词：只输出意见，不输出改后的正文。"""
    focus = DIAGNOSE_FOCUS.get(intent, DIAGNOSE_FOCUS["polish"])
    system = (
        "你是中文小说编辑，任务是**审读**一段正文并给出具体修改意见。"
        "你不改稿：不要输出改写后的段落，只指出问题在哪、为什么、怎么改。"
        "只输出合法 JSON 对象。"
    )
    before_block = f"【上文｜仅供理解语境】\n…{before}\n\n" if before else ""
    after_block = f"\n\n【下文｜仅供理解语境】\n{after}…" if after else ""
    lines = [
        f"{before_block}【选中片段】\n{selected}{after_block}",
        "",
        f"本次关注：{focus}",
        "",
        "请输出 JSON：",
        '{"summary": "一句话总评", "issues": [{"kind": "问题类型", '
        '"quote": "原文中的一句（逐字复制）", "comment": "问题是什么、为什么是问题", '
        '"fix": "怎么改（一句话）"}]}',
        "",
        "要求：",
        f"- 给 {DIAGNOSE_MIN_ISSUES}–{DIAGNOSE_MAX_ISSUES} 条，按重要程度排序；",
        "- quote 必须从上面「选中片段」里**逐字复制**一句（不改标点、不改字），"
        "让人能一眼在原文里找到；",
        "- kind 用一个短标签（如：节奏 / 对白 / 用词 / 视角 / 重复）；",
        f"- comment 不超过 {DIAGNOSE_COMMENT_MAX // 2} 字，fix 不超过 60 字；",
        "- 只针对这一段的文字问题，不评价情节走向，不编造原文没有的内容；",
        "- 真的没问题就给空数组 issues，不要为了凑数硬挑。",
    ]
    if instruction:
        lines += ["", f"【作者补充】\n{instruction[:500]}"]
    return system, "\n".join(lines)


def normalize_diagnoses(
    parsed: Any, selected: str
) -> tuple[str, list[DiagnoseIssue], int]:
    """整理模型输出。

    三件事，缺一不可：
    1. **不信任条数**：最多 6 条，重复的（同一句 + 同一说法）合并；
    2. **不信任引用**：quote 指不回原文时保留，但标 quote_matched=False，
       让作者一眼看出哪条别当真；
    3. **不许空手而归**：一条都对不上原文时报错，而不是回一个「没什么问题」
       的假结论——那会让作者以为这段没问题。
    """
    if not isinstance(parsed, dict):
        raise AppError(
            502, "LOCAL_DIAGNOSE_EMPTY", "模型没有返回可用的诊断结果，请重试", True
        )
    summary = str(parsed.get("summary") or "").strip()[:DIAGNOSE_COMMENT_MAX]
    raw_issues = parsed.get("issues")
    if not isinstance(raw_issues, list):
        raw_issues = []

    issues: list[DiagnoseIssue] = []
    seen: set[tuple[str, str]] = set()
    dropped = 0
    for item in raw_issues:
        if not isinstance(item, dict):
            dropped += 1
            continue
        quote = " ".join(str(item.get("quote") or "").split())[:DIAGNOSE_QUOTE_MAX]
        comment = " ".join(str(item.get("comment") or "").split())
        if not quote or not comment:
            dropped += 1
            continue
        key = (quote, comment[:80])
        if key in seen:
            continue
        seen.add(key)
        issues.append(
            DiagnoseIssue(
                kind=" ".join(str(item.get("kind") or "其他").split())[:16] or "其他",
                quote=quote,
                comment=comment[:DIAGNOSE_COMMENT_MAX],
                fix=" ".join(str(item.get("fix") or "").split())[:120],
                quote_matched=quote_matches(quote, selected),
            )
        )

    usable = [item for item in issues if item.quote_matched]
    if not usable:
        raise AppError(
            502,
            "LOCAL_DIAGNOSE_EMPTY",
            "模型给的意见都没能对应到原文的句子，这次结果不可用；请重试",
            True,
        )
    return summary, issues[:DIAGNOSE_MAX_ISSUES], dropped


def run_local_diagnose(
    *,
    session: Session,
    project: Project,
    node: Node,
    selection_start: int,
    selection_end: int,
    intent: str,
    instruction: str | None = None,
    provider_factory=None,
) -> LocalDiagnoseResult:
    """生成诊断意见；**不改正文、不写库**。"""
    import time

    from app.config import get_settings
    from app.llm import LLMService, build_provider
    from app.services import agent_save

    content = node.content or ""
    if not content.strip():
        raise AppError(422, "CONTENT_REQUIRED", "正文为空，先写一段再来诊断", False)

    start, end = _normalize_range(content, selection_start, selection_end)
    selected = content[start:end]
    if not selected.strip():
        raise AppError(
            422, "LOCAL_EDIT_SELECTION_EMPTY", "选中的是空白，换个范围再试", False
        )
    before = content[max(0, start - 300) : start]
    after = content[end : end + 200]
    system, user = build_diagnose_prompt(
        selected=selected,
        before=before,
        after=after,
        intent=intent,
        instruction=instruction,
    )

    settings = get_settings()
    factory = provider_factory or build_provider
    provider = factory(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project.id,
            max_output_tokens=min(settings.max_output_tokens, 1200),
            deadline=time.monotonic() + settings.ai_request_deadline_seconds,
        )
        parsed, result = service.generate_json(
            endpoint="nodes:content:diagnose",
            system=system,
            user=user,
            task="local_diagnose",
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    summary, issues, dropped = normalize_diagnoses(parsed, selected)
    return LocalDiagnoseResult(
        summary=summary,
        issues=issues,
        meta=GenerationMeta(
            model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
        ),
        selection_start=start,
        selection_end=end,
        base_content_hash=agent_save.content_hash(content),
        dropped=dropped,
    )
