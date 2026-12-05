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
        elif _is_cjk(code):
            total += _CJK_PER_CHAR
        else:
            total += _OTHER_PER_CHAR
    return int(math.ceil(total * _SAFETY_MARGIN))


def content_hash(text: str) -> str:
    """块内容 hash：空块也返回稳定值，便于快照前后比对。"""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def path_id_of(node_ids: list[str] | tuple[str, ...]) -> str:
    """分支/路径标识：节点 id 链的短 hash，用于识别"同一路径"。"""
    joined = ">".join(str(item) for item in node_ids)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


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
        return not self.dropped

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
    excerpt_budget: int = 0,
    excerpt_chars: int = 65536,
) -> dict[str, Any]:
    """把块序列化成清单。

    `excerpt_budget` > 0 时同时写入每块的正文摘录（快照用），累计不超过
    `excerpt_chars`（方案 §9.2：每快照最多 64 KiB）；超出后置
    `excerpt_incomplete=true`，不静默截断成看似完整的副本。
    """
    entries: list[dict[str, Any]] = []
    used = 0
    incomplete = False
    for block in blocks:
        excerpt: str | None = None
        if excerpt_budget > 0:
            room = min(excerpt_budget, excerpt_chars - used)
            if room <= 0:
                incomplete = True
            else:
                excerpt = (block.text or "")[:room]
                used += len(excerpt)
                if len(block.text or "") > len(excerpt):
                    incomplete = True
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
    if excerpt_budget > 0:
        manifest["excerpt_chars"] = used
        manifest["excerpt_incomplete"] = incomplete
    return manifest


def encode_manifest(
    blocks: list[ContextBlock],
    fingerprint: str,
    *,
    policy: dict[str, Any] | None = None,
) -> str:
    """草稿/快照共用的 JSON 编码入口。"""
    return json.dumps(
        build_manifest(blocks, fingerprint, policy=policy),
        ensure_ascii=False,
    )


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