"""统一上下文块与清单（方案 §4.3 / §9.2）。

这里只有一套口径：

- `ContextBlock` 是唯一的上下文块；ContextPack 的 manifest、Agent 草稿的
  `manifest_json`、`AgentContextSnapshot.manifest_json` 都由本模块序列化。
- 字段在旧版 8 个（id/priority/label/chars/source/revision/dropped/temporary）
  的基础上补齐来源、时点、分支、裁剪原因、token 估算与内容 hash；旧字段
  保持原样，避免前端与既有测试被迫同步改动。
- `reason` 只使用稳定 reason code，UI 文案由 `REASON_LABELS` 映射，避免把
  中文说明写进审计数据。
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any

MANIFEST_VERSION = "v2"
# 中文 token 估算器版本；按 provider usage 校准后升级，并把旧版本写进清单。
ESTIMATOR_VERSION = "cjk-v1"
# 方案 §4.6 / §9.2：每个快照的来源摘录累计最多 64 KiB。
EXCERPT_LIMIT_BYTES = 64 * 1024
# 单块摘录默认上限 8 KiB：64 KiB 全部给一块会让其余来源没有副本，
# 而快照的用途恰恰是「核对当时看到了哪些来源」。
EXCERPT_BLOCK_BYTES = 8 * 1024
# 方案 §4.6 / §9.2：快照元数据保留 90 天后降为 hash-only 引用。
SNAPSHOT_RETENTION_DAYS = 90
_CJK_PER_CHAR = 1.5
_ASCII_PER_CHAR = 0.33
_OTHER_PER_CHAR = 1.0
_SAFETY_MARGIN = 1.10

# 稳定 reason code：快照、面板和评测都按代码判定，不解析中文。
REASON_INCLUDED = "included"
REASON_BUDGET = "dropped_by_budget"
REASON_AUTHOR_EXCLUDE = "excluded_by_author"
REASON_OUT_OF_SCOPE = "out_of_policy_scope"
REASON_EMPTY = "empty_source"
REASON_TRUNCATED = "truncated_by_limit"

REASON_LABELS: dict[str, str] = {
    REASON_INCLUDED: "已注入",
    REASON_BUDGET: "可删预算不足",
    REASON_AUTHOR_EXCLUDE: "作者排除",
    REASON_OUT_OF_SCOPE: "超出本次范围",
    REASON_EMPTY: "来源为空",
    REASON_TRUNCATED: "已截断",
}

# 块类型：UI 分组与"是否 Canon"判断都看它，不再靠 id 硬编码。
KIND_CANON = "canon"
KIND_LEDGER = "ledger"
KIND_OUTLINE = "outline"
KIND_TARGET = "target"
KIND_STYLE = "style"
KIND_INTENT = "intent"
KIND_CHAPTER_TEXT = "chapter_text"
KIND_SETTINGS = "settings"
KIND_OVERLAY = "overlay"
# 派生摘要块（方案 C2）：章节状态摘要，用于导航与早期章节的覆盖率，
# 不是正文证据；清单里单独一种 kind，界面与 LLM 都能一眼看出区别。
KIND_SUMMARY = "summary"
# 跨 Run 交接（方案 C3）：上一轮的目标/已确认/未决/下一步，带来源。
# 它是「别人写给我的便条」，不是 Canon；单独 kind 便于界面与审计区分。
KIND_HANDOFF = "handoff"


def _is_cjk(code: int) -> bool:
    return (
        0x3400 <= code <= 0x9FFF  # CJK 统一表意文字（含扩展 A）
        or 0xF900 <= code <= 0xFAFF  # 兼容表意文字
        or 0x3040 <= code <= 0x30FF  # 日文假名
        or 0xAC00 <= code <= 0xD7AF  # 谚文
        or 0x3000 <= code <= 0x303F  # CJK 标点
        or 0xFF00 <= code <= 0xFFEF  # 全角字符
    )


def estimate_tokens(text: str) -> int:
    """按 §9.2 的字符分档估算 token，并加 10% 安全余量。

    DeepSeek 没有可离线分发的 tokenizer，因此只做确定性估算：
    CJK 1.5 token/字、ASCII 0.33 token/字符、其他 1 token/字符。
    估算值只用于预算展示与降级判断，不替代 provider 返回的 usage。
    """
    if not text:
        return 0
    total = 0.0
    for char in text:
        code = ord(char)
        if code < 128:
            total += _ASCII_PER_CHAR
        # 内联 _is_cjk 的范围判断（逐字符调用是热点）；累加顺序与逐字符
        # 分类完全一致，浮点舍入结果不变。
        elif (
            0x3400 <= code <= 0x9FFF
            or 0xF900 <= code <= 0xFAFF
            or 0x3040 <= code <= 0x30FF
            or 0xAC00 <= code <= 0xD7AF
            or 0x3000 <= code <= 0x303F
            or 0xFF00 <= code <= 0xFFEF
        ):
            total += _CJK_PER_CHAR
        else:
            total += _OTHER_PER_CHAR
    return int(math.ceil(total * _SAFETY_MARGIN))


def content_hash(text: str) -> str:
    """块内容 hash：空块也返回稳定值，便于快照前后比对。"""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _fit_bytes(text: str, limit: int) -> str:
    """把文本截到不超过 `limit` 个 UTF-8 字节，且不切断多字节字符。

    汉字占 3 字节，按字符切会超限；按字节切会切出半个汉字变成替换符。
    这里按字符累加字节数，落在边界上就停。
    """
    if limit <= 0 or not text:
        return ""
    used = 0
    for index, char in enumerate(text):
        size = len(char.encode("utf-8"))
        if used + size > limit:
            return text[:index]
        used += size
    return text


def path_id_of(node_ids: list[str] | tuple[str, ...]) -> str:
    """分支/路径标识：节点 id 链的短 hash，用于识别"同一路径"。"""
    joined = ">".join(str(item) for item in node_ids)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


# --- 上下文策略（方案 §4.3 ContextPolicy / §9.2） -------------------------
# 每次 Run 固定一份，写进快照。它是"这次允许读什么"的唯一声明，检索与
# 装配都必须先按它过滤，再谈 pin/exclude —— 顺序反了就等于给了绕过口子。

POLICY_VERSION = "policy-v1"

SCOPE_TARGET_PATH = "target_path"
SCOPE_SELECTED_BRANCHES = "selected_branches"
SCOPE_PROJECT_SEARCH = "project_search"

# 可被装配的来源类型白名单；超出者一律标 out_of_policy_scope 而不是静默忽略。
SOURCE_CANON = "canon"
SOURCE_OUTLINE = "outline"
SOURCE_SETTINGS = "settings"
SOURCE_NODE_CONTENT = "node_content"
SOURCE_REVISION = "revision"
SOURCE_SUMMARY = "summary"
SOURCE_CONVERSATION_HANDOFF = "conversation_handoff"
ALL_SOURCES: tuple[str, ...] = (
    SOURCE_CANON,
    SOURCE_OUTLINE,
    SOURCE_SETTINGS,
    SOURCE_NODE_CONTENT,
    SOURCE_REVISION,
    SOURCE_SUMMARY,
    SOURCE_CONVERSATION_HANDOFF,
)

# 块的 `source_type` 是具体实体（node/project/narrative_fact…），策略声明的
# 是来源类别。这里做一次显式归一化；没列出的实体类型返回 None，由
# `source_allowed()` 一律拒绝——装配层新增块时必须在这里登记，否则默认被挡。
_SOURCE_CLASS: dict[str, str] = {
    "project": SOURCE_CANON,
    "story_bible": SOURCE_CANON,
    "node_path": SOURCE_CANON,
    "node": SOURCE_NODE_CONTENT,
    "node_revision": SOURCE_NODE_CONTENT,
    "narrative_fact": SOURCE_CANON,
    "character_relation": SOURCE_CANON,
    "narrative_event": SOURCE_CANON,
    "ledger_patch": SOURCE_CANON,
    # 人物/场景/道具设定卡：属于故事设定（canon），不是分镜层的视觉参数。
    "setting_item": SOURCE_CANON,
    "outline_item": SOURCE_OUTLINE,
    "beat_card": SOURCE_OUTLINE,
    "outline_items": SOURCE_OUTLINE,
    "generation_settings": SOURCE_SETTINGS,
    "writing_style": SOURCE_SETTINGS,
    "request": SOURCE_CANON,
    "summary": SOURCE_SUMMARY,
    "conversation_handoff": SOURCE_CONVERSATION_HANDOFF,
}


def source_class(source_type: str | None) -> str | None:
    """把具体来源实体映射到策略来源类别；未知类型返回 None。"""
    if not source_type:
        return None
    if source_type in ALL_SOURCES:
        return source_type
    return _SOURCE_CLASS.get(source_type)


@dataclass
class ContextPolicy:
    """一次 Run 的不可变上下文策略。

    默认只允许 `target_path`：不跨分支、不搜全项目。跨分支检索必须单次
    显式开启（`scope`）并记录授权来源，不会隐式延续到下一次 Run。
    """

    project_id: str
    target_node_id: str | None = None
    path_ids: list[str] = field(default_factory=list)
    scope: str = SCOPE_TARGET_PATH
    # 仅 scope=selected_branches 时使用；每条记录是节点 id 链。
    selected_branches: list[list[str]] = field(default_factory=list)
    included_sources: list[str] = field(default_factory=lambda: list(ALL_SOURCES))
    excluded_sources: list[str] = field(default_factory=list)
    retrieval_mode: str = "keyword"
    top_k: int = 5
    budget_profile: str = "default"
    # 作者在本次 Run 主动固定/排除的块来源 id；只对本次生效。
    author_pins: list[str] = field(default_factory=list)
    author_excludes: list[str] = field(default_factory=list)
    # 谁开启了越界范围：用于审计"非活动分支为何被读到"。
    scope_authorized_by: str | None = None
    policy_version: str = POLICY_VERSION

    def allowed_sources(self) -> set[str]:
        return set(self.included_sources) - set(self.excluded_sources)

    def source_allowed(self, source_type: str | None) -> bool:
        cls = source_class(source_type)
        if cls is None:
            # 未知来源类型默认拒绝：宁可少注入，也不要绕过策略。
            return False
        return cls in self.allowed_sources()

    def all_path_ids(self) -> list[str]:
        ids = [str(item) for item in self.path_ids if str(item).strip()]
        for branch in self.selected_branches:
            ids.extend(str(item) for item in branch if str(item).strip())
        # 去重但保持顺序，避免同一节点因分支重叠被检索两次。
        seen: set[str] = set()
        ordered: list[str] = []
        for item in ids:
            if item not in seen:
                seen.add(item)
                ordered.append(item)
        return ordered

    @property
    def path_id(self) -> str:
        return path_id_of(self.path_ids)

    def validate(self) -> None:
        """早失败：非法 scope/来源组合不应等到装配完才发现。"""
        if self.scope not in {
            SCOPE_TARGET_PATH,
            SCOPE_SELECTED_BRANCHES,
            SCOPE_PROJECT_SEARCH,
        }:
            raise ValueError(f"未知的上下文范围：{self.scope}")
        unknown = self.allowed_sources() - set(ALL_SOURCES)
        if unknown:
            raise ValueError(f"未知的上下文来源：{sorted(unknown)}")
        if self.scope != SCOPE_TARGET_PATH and not self.scope_authorized_by:
            raise ValueError("跨分支检索必须记录授权来源")
        if self.top_k <= 0:
            raise ValueError("top_k 必须为正数")

    def as_dict(self) -> dict[str, Any]:
        return {
            "policy_version": self.policy_version,
            "project_id": self.project_id,
            "target_node_id": self.target_node_id,
            "path_ids": list(self.path_ids),
            "path_id": self.path_id,
            "scope": self.scope,
            "selected_branches": [list(branch) for branch in self.selected_branches],
            "included_sources": list(self.included_sources),
            "excluded_sources": list(self.excluded_sources),
            "allowed_sources": sorted(self.allowed_sources()),
            "retrieval_mode": self.retrieval_mode,
            "top_k": self.top_k,
            "budget_profile": self.budget_profile,
            "author_pins": list(self.author_pins),
            "author_excludes": list(self.author_excludes),
            "scope_authorized_by": self.scope_authorized_by,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any] | None) -> ContextPolicy | None:
        if not isinstance(payload, dict) or not payload.get("project_id"):
            return None
        branches = payload.get("selected_branches") or []
        return cls(
            project_id=str(payload["project_id"]),
            target_node_id=payload.get("target_node_id"),
            path_ids=[str(item) for item in payload.get("path_ids") or []],
            scope=str(payload.get("scope") or SCOPE_TARGET_PATH),
            selected_branches=[
                [str(item) for item in branch]
                for branch in branches
                if isinstance(branch, list)
            ],
            included_sources=list(
                payload["included_sources"] if payload.get("included_sources") is not None else ALL_SOURCES
            ),
            excluded_sources=list(payload.get("excluded_sources") or []),
            retrieval_mode=str(payload.get("retrieval_mode") or "keyword"),
            top_k=int(payload.get("top_k") or 5),
            budget_profile=str(payload.get("budget_profile") or "default"),
            author_pins=[str(item) for item in payload.get("author_pins") or []],
            author_excludes=[
                str(item) for item in payload.get("author_excludes") or []
            ],
            scope_authorized_by=payload.get("scope_authorized_by"),
            policy_version=str(payload.get("policy_version") or POLICY_VERSION),
        )


def apply_policy(
    blocks: list[ContextBlock], policy: ContextPolicy
) -> None:
    """按策略就地标注块；调用前必须已有策略。

    顺序很重要，且不可调换：

    1. 先做来源硬过滤 —— pin 只能在通过硬过滤的块里生效；
    2. 再看作者排除 —— 排除优先于固定，避免"既固定又排除"时不确定；
    3. 最后才允许 pin 覆盖预算降级。

    这样"pin 绕过项目/分支/时点过滤"在实现上不可能发生，而不是靠调用方
    自觉。
    """
    policy.validate()
    # 由 policy.source_allowed() 做实体类型到来源类别的归一化。
    pins = set(policy.author_pins)
    excludes = set(policy.author_excludes)
    for block in blocks:
        source_type = block.source_type or block.source
        if not policy.source_allowed(source_type):
            block.mark_dropped(REASON_OUT_OF_SCOPE)
            block.text = ""
            continue
        block_id = str(block.source_id or block.id)
        if block_id in excludes or block.id in excludes:
            block.mark_dropped(REASON_AUTHOR_EXCLUDE)
            block.text = ""
            continue
        # pin 只把"因预算被丢"的块拉回来；硬过滤掉的块前面已 continue。
        if (block_id in pins or block.id in pins) and block.dropped:
            if block.reason in {REASON_BUDGET, REASON_TRUNCATED}:
                block.mark_included()


@dataclass
class ContextBlock:
    """一个可追溯的上下文块（唯一上下文块结构）。"""

    id: str
    priority: int
    label: str
    text: str
    source: str
    kind: str = KIND_CANON
    # 来源类型与来源实体 id：`source` 是旧字段，保留给既有前端读取。
    source_type: str | None = None
    source_id: str | None = None
    revision: str | None = None
    dropped: bool = False
    reason: str = REASON_INCLUDED
    truncated: bool = False
    # 生成期台账补丁块：只对本次生效，预览与排查时与正式台账区分。
    temporary: bool = False
    # 分支/路径标识与有效时点（节点 id）；无法确定时留空，不臆造。
    path_id: str | None = None
    validity_from: str | None = None
    validity_to: str | None = None
    source_refs: list[dict[str, Any]] = field(default_factory=list)

    def mark_dropped(self, reason: str) -> None:
        """标记本块未注入，并写明稳定 reason code。"""
        self.dropped = True
        self.reason = reason

    def mark_included(self) -> None:
        self.dropped = False
        if self.reason in {REASON_BUDGET, REASON_AUTHOR_EXCLUDE}:
            self.reason = REASON_INCLUDED

    @property
    def included(self) -> bool:
        return not self.dropped and bool((self.text or "").strip()) and self.reason != REASON_EMPTY

    @property
    def chars(self) -> int:
        return len(self.text or "")

    def as_dict(self, *, excerpt: str | None = None) -> dict[str, Any]:
        """序列化为清单条目；旧字段名保持兼容。"""
        payload: dict[str, Any] = {
            "id": self.id,
            # --- 旧字段（前端 ContextBlockRead 与既有测试依赖）---
            "priority": self.priority,
            "label": self.label,
            "chars": self.chars,
            "source": self.source,
            "revision": self.revision,
            "dropped": self.dropped,
            "temporary": self.temporary,
            # --- 统一契约新增字段 ---
            "kind": self.kind,
            "source_type": self.source_type or self.source,
            "source_id": self.source_id,
            "included": self.included,
            "truncated": self.truncated,
            "reason": self.reason,
            "estimated_tokens": estimate_tokens(self.text),
            "content_hash": content_hash(self.text),
            "path_id": self.path_id,
            "validity_from": self.validity_from,
            "validity_to": self.validity_to,
            "source_refs": list(self.source_refs),
        }
        if excerpt is not None:
            payload["excerpt"] = excerpt
        return payload


def build_manifest(
    blocks: list[ContextBlock],
    fingerprint: str,
    *,
    policy: dict[str, Any] | None = None,
    excerpt_bytes: int = 0,
    excerpt_limit: int = EXCERPT_LIMIT_BYTES,
) -> dict[str, Any]:
    """把块序列化成清单。

    方案 §4.6 / §9.2：「快照对实际引用的来源保存摘录副本，每个快照累计
    最多 64 KiB……超限设置 excerpt_incomplete」。这里按 UTF-8 **字节**计算，
    不按字符：一个汉字 3 字节，按字符数算会写出 3 倍于方案上限的副本。

    `excerpt_bytes` > 0 时写入每块摘录，累计不超过 `excerpt_limit`。
    超出后置 `excerpt_incomplete=true` 并记录 `excerpt_truncated_blocks`，
    不静默截断成看似完整的副本。
    """
    entries: list[dict[str, Any]] = []
    used = 0
    incomplete = False
    truncated_blocks = 0
    for block in blocks:
        excerpt: str | None = None
        text = block.text or ""
        if excerpt_bytes > 0:
            room = min(excerpt_bytes, excerpt_limit - used)
            if room <= 0:
                incomplete = True
                truncated_blocks += 1 if text else 0
            else:
                excerpt = _fit_bytes(text, room)
                used += len(excerpt.encode("utf-8"))
                if len(excerpt) < len(text):
                    incomplete = True
                    truncated_blocks += 1
        entries.append(block.as_dict(excerpt=excerpt))

    totals = {
        "blocks": len(entries),
        "included": sum(1 for item in entries if item["included"]),
        "dropped": sum(1 for item in entries if not item["included"]),
        "chars": sum(int(item["chars"]) for item in entries),
        "estimated_tokens": sum(int(item["estimated_tokens"]) for item in entries),
        "p0_blocks": sum(1 for item in entries if item["priority"] == 0),
        "p1_blocks": sum(1 for item in entries if item["priority"] == 1),
    }
    manifest: dict[str, Any] = {
        "version": MANIFEST_VERSION,
        "context_fingerprint": fingerprint,
        "estimator": ESTIMATOR_VERSION,
        "policy": policy,
        "blocks": entries,
        "totals": totals,
    }
    if excerpt_bytes > 0:
        manifest["excerpt_bytes"] = used
        manifest["excerpt_limit"] = excerpt_limit
        manifest["excerpt_incomplete"] = incomplete
        manifest["excerpt_truncated_blocks"] = truncated_blocks
    return manifest


def encode_manifest(
    blocks: list[ContextBlock],
    fingerprint: str,
    *,
    policy: dict[str, Any] | None = None,
    excerpt_bytes: int = 0,
    excerpt_limit: int = EXCERPT_LIMIT_BYTES,
) -> str:
    """草稿/快照共用的 JSON 编码入口。

    `excerpt_bytes` 默认 0：草稿清单只存块元数据，避免正文被复制两份。
    快照路径显式传入非零值才写摘录副本（方案 §9.2）。
    """
    return json.dumps(
        build_manifest(
            blocks,
            fingerprint,
            policy=policy,
            excerpt_bytes=excerpt_bytes,
            excerpt_limit=excerpt_limit,
        ),
        ensure_ascii=False,
    )


def build_excerpts(
    blocks: list[ContextBlock],
    *,
    limit: int = EXCERPT_LIMIT_BYTES,
    block_limit: int = EXCERPT_BLOCK_BYTES,
) -> dict[str, Any]:
    """为快照生成来源摘录副本（方案 §4.6 / §9.2）。

    与 `build_manifest(excerpt_bytes=...)` 的区别：摘录**不写进 manifest**，
    而是单独存一列。这样「快照与草稿共用同一份 manifest」的审计不变式
    不受影响，摘录也能按自己的保留期单独清除。

    只摘录真正注入了的块：被排除/被预算丢掉的块本来就没有进 prompt，
    存它的原文只会让「当时到底看到了什么」变模糊。

    返回 `{"items": {块 id: 摘录}, "bytes": 实际字节数, "incomplete": bool,
    "truncated_blocks": n, "limit": n}`。
    """
    items: dict[str, str] = {}
    used = 0
    incomplete = False
    truncated_blocks = 0
    for block in blocks:
        if block.dropped:
            continue
        text = block.text or ""
        if not text:
            continue
        room = min(block_limit, limit - used)
        if room <= 0:
            incomplete = True
            truncated_blocks += 1
            continue
        excerpt = _fit_bytes(text, room)
        if excerpt:
            items[block.id] = excerpt
            used += len(excerpt.encode("utf-8"))
        if len(excerpt) < len(text):
            incomplete = True
            truncated_blocks += 1
    return {
        "items": items,
        "bytes": used,
        "incomplete": incomplete,
        "truncated_blocks": truncated_blocks,
        "limit": limit,
    }


def decode_manifest(manifest_json: str | None) -> dict[str, Any] | None:
    try:
        value = json.loads(manifest_json or "null")
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def fingerprint_from_manifest(manifest_json: str | None) -> str | None:
    """从旧（块数组）或新（清单对象）两种格式里取指纹。"""
    value = decode_manifest(manifest_json)
    if value is None:
        # 旧草稿可能只存了块数组，此时没有指纹可用。
        return None
    fingerprint = value.get("context_fingerprint")
    return fingerprint if isinstance(fingerprint, str) else None


def upgrade_legacy_manifest(manifest_json: str | None) -> dict[str, Any] | None:
    """把旧的块数组包成清单对象，供统一读取路径使用。

    注意这里不能走 `decode_manifest`：那个函数会把数组过滤成 None，而
    「纯块数组」正是最需要兼容的旧形态。
    """
    try:
        value = json.loads(manifest_json or "null")
    except ValueError:
        return None
    if isinstance(value, list):
        return {
            "version": "legacy",
            "context_fingerprint": None,
            "blocks": [item for item in value if isinstance(item, dict)],
        }
    if isinstance(value, dict):
        return value
    return None