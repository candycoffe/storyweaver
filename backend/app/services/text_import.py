"""外部稿件导入（方案 §3.11 后半段）：把 TXT / Markdown 切成章节，再落成节点。

三条边界：

1. **先预览、再落库**——`parse_chapters` 只读不写；只有作者确认后的
   `apply_chapters` 才建节点，且整批一个事务。
2. **不覆盖现有作品**：导入永远追加（接到当前路径后面）或另起旁支，
   不改任何已有节点的字段。
3. **不冒充「保存过」**：导入的章节不写 `node_revisions`，也不排台账同步
   ——版本是「作者保存过的历史」，台账提取需要模型且不可确定复现。
   这一点在接口响应里明确回报，避免作者以为台账已同步。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Node, Project, new_id
from app.path_service import compute_active_path, select_node
from app.services import ledger_sync
from app.services.ledger_sync import content_hash
from app.services.ledger_patch import patch_hash

# 单章上限：与 `LedgerExtractRequest.text` 一致，超出截断并写进 warnings。
CHAPTER_MAX_CHARS = 20000
# 一次最多导入多少章：再多说明文件给错了，先拦住而不是建出几千个节点。
CHAPTER_MAX_COUNT = 100
# 无标记纯文本的切分目标区间（字）。
_PLAIN_MIN = 800
_PLAIN_MAX = 1200
# 章节标题最长多少字（Node.title 没有硬上限，但太长的标题在树上没法看）。
_TITLE_MAX = 60

_MD_HEADING = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
_TXT_CHAPTER = re.compile(r"^第[一二三四五六七八九十百零〇0-9]+[章节回][\s　]*(.*)$")
_EN_CHAPTER = re.compile(r"^Chapter\s+\d+\b[\s:：]*(.*)$", re.IGNORECASE)


@dataclass
class ParsedChapter:
    index: int
    title: str
    content: str
    truncated: bool = False

    @property
    def chars(self) -> int:
        return len(self.content)

    def preview(self, limit: int = 80) -> str:
        text = self.content.strip().replace("\n", " ")
        return text[:limit]


@dataclass
class ParseResult:
    chapters: list[ParsedChapter] = field(default_factory=list)
    detected: str = "blank_line"
    warnings: list[str] = field(default_factory=list)


def _clean_title(raw: str) -> str:
    """标题清洗：去空白与常见前缀符号，过长截断。"""
    title = (raw or "").strip().strip("#＃·-— 　")
    if not title:
        return "未命名章节"
    return title[:_TITLE_MAX]


def _first_line_title(content: str) -> str:
    """没标题时用首句当标题：切到第一个句末标点或 20 字。"""
    text = content.strip().replace("\n", " ")
    cut = re.split(r"[。！？!?]", text, maxsplit=1)[0].strip()
    return _clean_title(cut[:20] or text[:20])


def _split_plain(text: str) -> list[tuple[str, str]]:
    """无标记时的兜底：按空行分段，累计到 800–1200 字切一刀。"""
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    if not paragraphs:
        return []
    blocks: list[tuple[str, str]] = []
    buffer: list[str] = []
    size = 0
    for paragraph in paragraphs:
        buffer.append(paragraph)
        size += len(paragraph)
        if size >= _PLAIN_MIN:
            blocks.append(("", "\n\n".join(buffer)))
            buffer, size = [], 0
    if buffer:
        if blocks and size < _PLAIN_MIN // 2:
            # 尾巴太短就并进上一块，避免切出一个几十字的碎章。
            head, tail = blocks[-1]
            blocks[-1] = (head, tail + "\n\n" + "\n\n".join(buffer))
        else:
            blocks.append(("", "\n\n".join(buffer)))
    # 超过 _PLAIN_MAX 的块再按段落硬切一次。
    result: list[tuple[str, str]] = []
    for title, body in blocks:
        if len(body) <= _PLAIN_MAX * 2:
            result.append((title, body))
            continue
        start = 0
        while start < len(body):
            result.append((title, body[start : start + _PLAIN_MAX]))
            start += _PLAIN_MAX
    return result


def parse_chapters(text: str, fmt: str = "auto") -> ParseResult:
    """把整篇文本切成章节；只读，不碰数据库。"""
    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not raw.strip():
        raise AppError(422, "IMPORT_EMPTY", "文件是空的，没有可导入的内容", False)

    result = ParseResult()
    lines = raw.split("\n")
    blocks: list[tuple[str, list[str]]] = []
    current_title: str | None = None
    current_lines: list[str] = []
    detected = "blank_line"

    def flush() -> None:
        if current_lines and any(line.strip() for line in current_lines):
            blocks.append((current_title or "", current_lines.copy()))

    for line in lines:
        heading = _MD_HEADING.match(line) if fmt in ("md", "auto") else None
        chapter = None
        if heading is None and fmt in ("txt", "auto"):
            chapter = _TXT_CHAPTER.match(line) or _EN_CHAPTER.match(line)
        if heading is not None or chapter is not None:
            flush()
            current_lines = []
            if heading is not None:
                detected = "markdown_heading"
                current_title = _clean_title(heading.group(2))
            else:
                detected = "chapter_keyword"
                # 标题取整行：「第二章 转折」比「转折」更有用——章节号是顺序信息。
                current_title = _clean_title(line.strip())
        else:
            current_lines.append(line)
    flush()

    if not blocks:
        # 完全没有标记：退回按空行/长度切。
        blocks = [("", [body]) for _, body in _split_plain(raw)]
        detected = "blank_line"

    chapters: list[ParsedChapter] = []
    for order, (title, body_lines) in enumerate(blocks, start=1):
        body = "\n".join(body_lines).strip()
        if not body:
            continue
        truncated = False
        if len(body) > CHAPTER_MAX_CHARS:
            body = body[:CHAPTER_MAX_CHARS]
            truncated = True
            result.warnings.append(
                f"第 {order} 章超过 {CHAPTER_MAX_CHARS} 字，已截断；后续内容未导入"
            )
        chapters.append(
            ParsedChapter(
                index=len(chapters) + 1,
                title=title or _first_line_title(body),
                content=body,
                truncated=truncated,
            )
        )

    if not chapters:
        raise AppError(422, "IMPORT_EMPTY", "没有解析出任何章节", False)
    if len(chapters) > CHAPTER_MAX_COUNT:
        result.warnings.append(
            f"文件切出 {len(chapters)} 章，超过单次上限 {CHAPTER_MAX_COUNT} 章；只取前 {CHAPTER_MAX_COUNT} 章"
        )
        chapters = chapters[:CHAPTER_MAX_COUNT]
    if detected == "blank_line":
        result.warnings.append(
            "没有识别到章节标题，已按空行与长度切分；请确认章节边界"
        )
    result.chapters = chapters
    result.detected = detected
    return result


def _next_order(session: Session, parent_id: str) -> int:
    """同级下一个序号：接在现有兄弟之后，不打乱手工排过的顺序。"""
    current = session.scalar(
        select(func.max(Node.order_index)).where(Node.parent_id == parent_id)
    )
    return 0 if current is None else int(current) + 1


def _summary_of(content: str) -> str:
    """一句话事件用首句顶上：`Node.summary` 是必填，导入时没有更好的来源。"""
    text = content.strip().replace("\n", " ")
    return (re.split(r"[。！？!?]", text, maxsplit=1)[0] or text)[:120] or "（导入）"


def apply_chapters(
    session: Session,
    project: Project,
    chapters: list[dict[str, Any]],
    *,
    mode: str = "append",
) -> list[Node]:
    """把章节按顺序建成一条节点链，返回新建的节点（父 → 子）。

    - `mode=append`：接到**当前路径末端**，作者看到的正文顺着读下去；
    - `mode=branch`：同样挂在末端下，但保留为旁支（`status=branch`），
      适合「这份稿子和现在这条线不一样」的情况。

    整批一个事务：任一节点构造失败就整体回滚，不留半截链。
    """
    if not chapters:
        raise AppError(422, "IMPORT_EMPTY", "没有可导入的章节", False)
    if mode not in ("append", "branch"):
        raise AppError(422, "VALIDATION_ERROR", f"未知的导入方式：{mode}", False)

    path = compute_active_path(session, project.id)
    if not path:
        raise AppError(409, "IMPORT_NEEDS_ROOT", "项目还没有根节点，请先建一个节点", False)
    parent = path[-1]
    order = _next_order(session, parent.id)

    created: list[Node] = []
    try:
        for offset, chapter in enumerate(chapters):
            title = str(chapter.get("title") or "").strip() or "未命名章节"
            content = str(chapter.get("content") or "")
            node = Node(
                # 显式给 id：`Node.id` 的 default 要到 flush 才生效，
                # 而下一轮要用 `created[-1].id` 当 parent_id——那时还是 None，
                # 会写出 parent_id 为空的节点，撞上「每项目唯一根」的部分唯一索引。
                id=new_id(),
                project_id=project.id,
                parent_id=parent.id if offset == 0 else created[-1].id,
                title=title[:_TITLE_MAX],
                summary=_summary_of(content),
                core=None,
                content=content,
                content_generation=1 if content else 0,
                # 写作模式字段保留兼容，导入不表达「谁来写」。
                writing_mode="human",
                status="selected" if mode == "append" else "branch",
                source="human",
                order_index=order + offset,
            )
            session.add(node)
            created.append(node)
        session.flush()
        if mode == "append":
            # 让整条链进入活动路径：select_node 会沿祖先链把 selected_child_id 串好。
            select_node(session, project, created[-1])
        session.commit()
    except Exception:
        session.rollback()
        raise
    return created



# --- 导入纳入台账（方案 §3.11 的最后一块） ---------------------------------

# 单次最多把多少章排进提取队列：一本书第一次导入就是几十次模型调用，
# 这只是个上限，真正的成本提示在界面上。
IMPORT_LEDGER_MAX_CHAPTERS = 100


def queue_ledger_sync(
    session: Session,
    project: Project,
    node_ids: list[str],
) -> tuple[list[Any], list[dict[str, str]]]:
    """把导入的章节排进台账提取队列。

    为什么必须显式触发：导入是初始状态，不是「作者保存过的历史」。自动提取
    会在一本书第一次导入时花掉几十次模型调用，作者得先知道这件事。

    三种情况跳过并说明原因，绝不静默：
    - 节点不属于本项目（越权或已删）；
    - 旁支章节不在当前路径上（提取上下文按当前路径构造，拿错路径会写出错的
      时点）；
    - 同一份正文已经提取过（幂等键 = import:节点:正文 hash）。
    """
    path_ids = {node.id for node in compute_active_path(session, project.id)}
    jobs: list[Any] = []
    skipped: list[dict[str, str]] = []
    for node_id in node_ids[:IMPORT_LEDGER_MAX_CHAPTERS]:
        node = session.get(Node, node_id)
        if node is None or node.project_id != project.id:
            skipped.append(
                {
                    "node_id": node_id,
                    "title": "",
                    "reason": "节点不存在或不属于本项目",
                }
            )
            continue
        if not (node.content or "").strip():
            # 先看内容再看路径：空正文是更具体、更可行动的原因。
            skipped.append(
                {
                    "node_id": node.id,
                    "title": node.title,
                    "reason": "正文为空，没有可提取的内容",
                }
            )
            continue
        if node.id not in path_ids:
            skipped.append(
                {
                    "node_id": node.id,
                    "title": node.title,
                    "reason": "旁支章节不在当前路径上：先切到这条路径再同步",
                }
            )
            continue
        # 用确认稿写锁保护检查 + 建任务，不能给已同步或正在同步的同稿再
        # 排一次模型调用，更不能使用不匹配当前已采用补丁的任务标记。
        node = ledger_sync.lock_manuscript(
            session, node.id, project.id, node.content_generation, node.content
        )
        digest = content_hash(node.content)
        key = f"import:{node.id}:{node.content_generation}:{digest}"
        if ledger_sync.find_job_by_idempotency(session, node.id, key) is not None:
            skipped.append(
                {
                    "node_id": node.id,
                    "title": node.title,
                    "reason": "这一版正文已经提取过",
                }
            )
            continue
        latest = ledger_sync.latest_job_for_node(session, node.id)
        if (latest is not None and latest.content_generation == node.content_generation
                and latest.content_hash == digest
                and (latest.status != "succeeded" or latest.attempts > 0)):
            skipped.append({"node_id": node.id, "title": node.title, "reason":
                "这一版正文已经提取过" if latest.status == "succeeded"
                else "这一版正文已有未完成同步任务，请在台账中重试"})
            continue
        try:
            committed = ledger_sync.committed_patch_for_extraction(session, node)
        except AppError as exc:
            if exc.code != "LEDGER_PATCH_SNAPSHOT_STALE":
                raise
            skipped.append({"node_id": node.id, "title": node.title, "reason": exc.message})
            continue
        jobs.append(
            ledger_sync.create_job(
                session,
                project_id=project.id,
                node_id=node.id,
                content_hash_value=digest,
                mode="background",
                idempotency_key=key,
                patch_hash_value=patch_hash(committed) if committed is not None else None,
            )
        )
    if len(node_ids) > IMPORT_LEDGER_MAX_CHAPTERS:
        skipped.append(
            {
                "node_id": "",
                "title": "",
                "reason": f"一次最多同步 {IMPORT_LEDGER_MAX_CHAPTERS} 章，其余请分批",
            }
        )
    return jobs, skipped
