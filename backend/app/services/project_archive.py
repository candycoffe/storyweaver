"""完整项目备份与恢复（方案 §3.11）。

**与交接包是两件不同的事**，两者不能混用，也不能互相替代：

| | 交接包 v2（`services/handoff.py`） | 完整备份（本模块） |
|---|---|---|
| 面向谁 | 出图/剪辑的**外部**合作者 | 作者本人、同版本的**本应用** |
| 内容 | Markdown 交付页 + 参考图原件 | 21 张表的**全部行** + 附件 |
| 能否恢复 | 不能，只能人读 | 必须能，且要能双向核对 |
| 版本要求 | 无（纯文本） | `schema_version` 必须兼容 |

交接包故意丢掉的东西（分支、历史版本、台账、Agent 会话、提案）恰好是完整
备份必须保留的——所以这里不复用 `build_handoff_zip`，也不把它包进备份包里
冒充完整备份。`load_archive()` 遇到交接包会报 `BACKUP_FORMAT_MISMATCH` 并
直接说明「交接包不能用于恢复」。

## 归档格式（`archive_version = "1.0"`）

```
manifest.json                 归档清单：版本、冻结表清单、逐表行数与 checksum
data/<table>.jsonl            每表一个 JSONL；键排序后逐行写出，保证可复核
attachments/<相对路径>          uploads/<project_id>/ 下所有文件
```

三类不变式：

1. **导出即可复核**。每张表的 checksum 是对「该表所有行、按键排序、每行
   规范 JSON」整体求的 sha256。恢复前重算一遍，任何一个字节不同就整包拒绝。
   checksum 在 **remap 之前**校验——remap 之后 ID 全变了，hash 必然不同。
2. **未知版本不静默**。归档 `schema_version` 高于当前代码 → 拒绝（降级解析
   会把新字段丢掉，且用户不会知道）。低于当前代码 → 只接受**加列式**演进：
   新增列若可空或有默认值就补默认值并在报告里列出补了哪些；出现未知字段或
   缺了无默认值的必填列 → 拒绝，不猜。
3. **失败不改原库**。恢复先在临时 SQLite 里建表、灌数据、跑
   `PRAGMA foreign_key_check`，全部通过才动活库；动活库是**一个事务**，
   中途异常整体回滚，并清掉已写出的附件。

## 为什么默认另存为新项目

覆盖式恢复是**不可逆**的：一旦写进去，被覆盖的那份就没了，而这个功能恰恰是
用户「搞坏了想退回去」时才会用的。默认存副本，用户核对无误后自己删旧的，
比默认覆盖安全一个量级。`mode="replace"` 必须显式给 `target_project_id`。
"""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import delete, or_, select, text
from sqlalchemy.orm import Session

from app import migrations
from app.config import get_settings
from app.db import create_engine_for
from app.errors import AppError
from app.models import (
    AgentConversation,
    AgentRun,
    Base,
    Node,
    Project,
    new_id,
    utc_now_iso,
)

FORMAT = "storyweaver-project-backup"
ARCHIVE_VERSION = "1.0"
MANIFEST_NAME = "manifest.json"

# 单个备份包上限。本地工具把整包读进内存是可接受的，但必须有上限：
# 没有上限时一个损坏的 4GB 文件会直接把进程打死。
MAX_BACKUP_BYTES = 256 * 1024 * 1024

# --- 冻结表清单 ------------------------------------------------------------
#
# 「冻结」的意思是：这张表在这里被写死，不随 `Base.metadata` 变动而自动扩大。
# 未来加新表时，旧归档里没有它 → 恢复后该表为空，这是**正确的**；
# 反过来如果这里自动跟随 metadata，旧归档恢复时就会莫名其妙缺表却查不出来。
#
# 顺序 = 外键安全的插入顺序，取自 `Base.metadata.sorted_tables`
# （`tests/test_project_archive.py` 断言两者一致）。
PROJECT_TABLES: tuple[str, ...] = (
    "projects",
    "agent_conversations",
    "inspiration_cards",
    "ledger_state_changes",
    "llm_calls",
    "outline_items",
    "setting_items",
    "shot_plan_jobs",
    "nodes",
    "agent_runs",
    "batch_replace_items",
    "beat_cards",
    "character_relations",
    "ledger_sync_jobs",
    "narrative_events",
    "narrative_facts",
    "node_revisions",
    "node_summaries",
    "shots",
    "agent_context_snapshots",
    "agent_drafts",
    "agent_messages",
    "agent_proposals",
    "agent_run_steps",
    "revision_pins",
)

# 不进备份的表及理由。理由必须写清楚，因为它会被写进 manifest，
# 用户看备份包时能立刻知道「为什么这里少一张表」。
GLOBAL_TABLES: dict[str, str] = {
    "app_config": "全局配置（含 schema_version），不属于单个项目，恢复时不覆盖",
    "applied_migrations": "迁移记账表，随代码走，不从备份恢复",
    "users": "全局账号表，不属于单个项目；恢复后项目归属由当前登录用户决定",
    "user_sessions": "登录会话是运行时状态，不随归档迁移",
    "ai_cancel_flags": "取消标记是运行时状态，10 分钟后自然过期，不随归档迁移",
    "ai_slots": "AI 并发槽位是运行时租约，随进程存在，不随归档迁移",
}

# 没有声明外键、但语义上是外键的列。SQLite 加不了外键约束，这些列在
# 模型里就是普通 Text；不显式列出来，remap 时它们会指向旧 ID 而查不出来。
# 值为 None 表示「多态引用」，按别的规则处理（见 `_remap_pin`）。
_IMPLICIT_FKS: dict[str, dict[str, str | None]] = {
    # `projects.active_node_id` 是「当前路径末端」，模型里没声明外键（避免
    # 与 nodes.project_id 形成建表顺序环），但 remap 时不翻译就指向旧项目
    # 的节点——恢复后当前路径会变成空路径，正文页直接打不开。
    "projects": {"active_node_id": "nodes"},
    # 事实卡指向的设定卡 id；同样没有声明外键。
    "narrative_facts": {"subject_id": "setting_items"},
    "llm_calls": {"run_id": "agent_runs", "step_id": "agent_run_steps"},
    "ledger_sync_jobs": {"revision_id": "node_revisions"},
    "batch_replace_items": {
        "revision_id": "node_revisions",
        "revert_revision_id": "node_revisions",
        "ledger_job_id": "ledger_sync_jobs",
    },
    "agent_proposals": {"base_revision_id": "node_revisions"},
    "revision_pins": {"ref_id": None},
}

# `revision_pins.ref_id` 的多态目标：按 reason 决定指向哪张表。
_PIN_TARGETS = {
    "proposal": "agent_proposals",
    "batch_replace": "batch_replace_items",
    "snapshot": "agent_context_snapshots",
}


# --- 规范化 ----------------------------------------------------------------


def canonical_json(value: Any) -> str:
    """规范 JSON：键排序、无多余空格、保留中文原文。

    只用它算 checksum 和写 JSONL，展示一律用 `indent=2`——被转成
    `\\uXXXX` 的包人打不开，出问题时没法手工核对。
    """
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def table_checksum(rows: list[dict[str, Any]]) -> str:
    """整表 checksum：逐行规范 JSON，行间换行，末尾也补一个换行。

    末尾补换行是为了让「0 行」和「1 行空对象」区分开
    （前者是 sha256(b"")，后者不是）。
    """
    payload = "".join(canonical_json(row) + "\n" for row in rows)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _pk_names(table_name: str) -> list[str]:
    table = Base.metadata.tables[table_name]
    return [column.name for column in table.primary_key.columns]


def _column_order(table_name: str, rows: list[dict[str, Any]]) -> list[str]:
    """插入用列顺序：主键在前，其余按字母序。

    取**所有行键的并集**而不是只看第一行：JSONL 里某行的可空列若存的是
    `null` 又恰好被省略，只看首行会让后面的行丢列。
    """
    keys: set[str] = set()
    for row in rows:
        keys.update(row.keys())
    primary = [name for name in _pk_names(table_name) if name in keys]
    return primary + sorted(keys - set(primary))


def _current_schema_version(session: Session | None = None) -> int:
    """读库里的真实版本；读不到时退回代码里的目标版本。

    导出必须记**库的真实版本**而不是代码版本：一个还没跑迁移的旧库，
    记成目标版本会让归档谎称自己更新。
    """
    if session is not None:
        try:
            connection = session.connection()
            return migrations.current_version(connection)
        except Exception:  # pragma: no cover - 只读降级
            pass
    return migrations.CURRENT_SCHEMA_VERSION


def _app_version() -> str:
    from app.version import get_version

    return get_version()


# --- 归属范围 --------------------------------------------------------------


@dataclass
class _Scope:
    """一个项目的行归属：哪些 id 属于它。"""

    project_id: str
    node_ids: list[str]
    conversation_ids: list[str]
    run_ids: list[str]


def _scope_of(session: Session, project_id: str) -> _Scope:
    node_ids = [
        str(value)
        for value in session.scalars(
            select(Node.id).where(Node.project_id == project_id)
        ).all()
    ]
    conversation_ids = [
        str(value)
        for value in session.scalars(
            select(AgentConversation.id).where(
                AgentConversation.project_id == project_id
            )
        ).all()
    ]
    run_ids: list[str] = []
    if conversation_ids:
        run_ids = [
            str(value)
            for value in session.scalars(
                select(AgentRun.id).where(
                    AgentRun.conversation_id.in_(conversation_ids)
                )
            ).all()
        ]
    return _Scope(project_id, node_ids, conversation_ids, run_ids)


def _where_clause(table_name: str, scope: _Scope) -> list[Any]:
    """某张表「属于这个项目」的条件。

    用 `if/elif` 而不是配置表，是因为差异是**语义**差异而不是参数差异
    （子表挂在哪一列、挂到哪个父表）；配置化只会让它更难读。
    """
    table = Base.metadata.tables[table_name]
    if table_name == "projects":
        return [table.c.id == scope.project_id]
    if table_name in {"node_revisions", "revision_pins"}:
        return [table.c.node_id.in_(scope.node_ids)]
    if table_name == "agent_messages":
        # 同时按 conversation 和 run 收：run 已经删掉的历史消息也要带走。
        conditions = [table.c.conversation_id.in_(scope.conversation_ids)]
        if scope.run_ids:
            conditions.append(table.c.run_id.in_(scope.run_ids))
        return conditions
    if table_name in {"agent_drafts", "agent_run_steps"}:
        return [table.c.run_id.in_(scope.run_ids)]
    if table_name == "llm_calls":
        # llm_calls 只按 project_id 挂，且是 SET NULL：仅靠级联删除时旧调用
        # 记录会留下 project_id=NULL 的残留，覆盖式恢复就会凭空多出这批行。
        return [table.c.project_id == scope.project_id]
    return [table.c.project_id == scope.project_id]


def _or_conditions(conditions: list[Any]) -> Any:
    if len(conditions) == 1:
        return conditions[0]
    return or_(*conditions)


def collect_project_rows(
    session: Session, project: Project
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """按冻结表清单收集行；返回（逐表行, 附加统计）。"""
    scope = _scope_of(session, project.id)
    collected: dict[str, list[dict[str, Any]]] = {}
    for table_name in PROJECT_TABLES:
        table = Base.metadata.tables[table_name]
        conditions = _where_clause(table_name, scope)
        statement = select(table).where(_or_conditions(conditions))
        order = [table.c[name] for name in _pk_names(table_name)]
        rows = [
            dict(row._mapping)
            for row in session.execute(statement.order_by(*order)).all()
        ]
        collected[table_name] = rows
    stats = {
        "node_count": len(scope.node_ids),
        "conversation_count": len(scope.conversation_ids),
        "run_count": len(scope.run_ids),
    }
    return collected, stats


def delete_project_rows(session: Session, project_id: str) -> None:
    """按反向顺序删掉一个项目的全部行（覆盖式恢复用）。

    不复用 `session.delete(project)`：`llm_calls.project_id` 是 `SET NULL`，
    级联删除会把旧调用记录留成孤儿而不是删掉，覆盖后它们会以「无项目」
    的形式继续存在。逐表显式删除才是精确的。
    """
    scope = _scope_of(session, project_id)
    for table_name in reversed(PROJECT_TABLES):
        table = Base.metadata.tables[table_name]
        conditions = _where_clause(table_name, scope)
        session.execute(delete(table).where(_or_conditions(conditions)))
    session.flush()


# --- 导出 ------------------------------------------------------------------


def _iter_attachment_files(project_id: str) -> list[tuple[Path, str]]:
    """`uploads/<project_id>/` 下所有文件，返回（绝对路径, 相对路径）。

    按目录整棵扫，而不是只挑数据库里引用到的那些：数据库引用与磁盘不一致
    时（上传成功但写 JSON 失败、或反过来）恰恰是最需要备份覆盖的情况；
    只备份引用到的会把孤儿文件静默丢掉。
    """
    root = Path(get_settings().upload_dir) / project_id
    if not root.is_dir():
        return []
    files: list[tuple[Path, str]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        files.append((path, path.relative_to(root).as_posix()))
    return files


def build_manifest(
    *,
    project: Project,
    tables: dict[str, list[dict[str, Any]]],
    attachments: dict[str, dict[str, Any]],
    stats: dict[str, Any],
    schema_version: int,
) -> dict[str, Any]:
    return {
        "format": FORMAT,
        "archive_version": ARCHIVE_VERSION,
        "schema_version": schema_version,
        "app_version": _app_version(),
        "exported_at": utc_now_iso(),
        "project": {
            "id": project.id,
            "title": project.title,
            "created_at": project.created_at,
        },
        "stats": stats,
        "tables": {
            name: {
                "rows": len(rows),
                "checksum": table_checksum(rows),
                "columns": [
                    column.name
                    for column in Base.metadata.tables[name].columns
                ],
            }
            for name, rows in tables.items()
        },
        "omitted_tables": dict(GLOBAL_TABLES),
        "attachments": attachments,
    }


def export_project(session: Session, project: Project) -> bytes:
    """导出完整备份 zip。"""
    tables, stats = collect_project_rows(session, project)
    attachment_meta: dict[str, dict[str, Any]] = {}
    attachment_files = _iter_attachment_files(project.id)
    for path, relative in attachment_files:
        content = path.read_bytes()
        attachment_meta[relative] = {
            "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }

    manifest = build_manifest(
        project=project,
        tables=tables,
        attachments=attachment_meta,
        stats=stats,
        schema_version=_current_schema_version(session),
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2)
        )
        for name, rows in tables.items():
            body = "".join(canonical_json(row) + "\n" for row in rows)
            archive.writestr(f"data/{name}.jsonl", body)
        for path, relative in attachment_files:
            archive.write(path, arcname=f"attachments/{relative}")
    return buffer.getvalue()


# --- 读包与校验 ------------------------------------------------------------


@dataclass
class ArchiveIssue:
    """一条可展示的校验结论。

    `level="error"` 会阻断恢复；`level="warning"` 只提示（例如某审计字段的
    引用没有 remap）。分级而不是全有全无，是因为「审计追溯数据指向旧 id」
    虽然不理想，但不该拦着用户把稿子拿回来。
    """

    level: str
    code: str
    message: str
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "code": self.code,
            "message": self.message,
            "detail": self.detail,
        }


@dataclass
class LoadedArchive:
    manifest: dict[str, Any]
    tables: dict[str, list[dict[str, Any]]]
    issues: list[ArchiveIssue]

    @property
    def has_error(self) -> bool:
        return any(issue.level == "error" for issue in self.issues)

    def errors(self) -> list[dict[str, Any]]:
        return [issue.as_dict() for issue in self.issues if issue.level == "error"]

    def warnings(self) -> list[dict[str, Any]]:
        return [
            issue.as_dict() for issue in self.issues if issue.level == "warning"
        ]


def _safe_relative(relative: str) -> str:
    """附件相对路径安全校验（防 zip slip）。

    `zipfile` 读出的条目名可以含 `../`，原样拼路径就能写到工作目录之外。
    这里只接受「纯相对、无 `..`、无盘符」的 posix 路径。
    """
    pure = PurePosixPath(relative)
    parts = pure.parts
    if pure.is_absolute() or not parts:
        raise AppError(422, "BACKUP_UNSAFE_PATH", f"附件路径非法：{relative}")
    if any(part in {"..", "."} for part in parts):
        raise AppError(422, "BACKUP_UNSAFE_PATH", f"附件路径非法：{relative}")
    if ":" in parts[0] or "\\" in relative:
        raise AppError(422, "BACKUP_UNSAFE_PATH", f"附件路径非法：{relative}")
    return pure.as_posix()


def _read_jsonl(payload: bytes, table_name: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        decoded = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AppError(
            422,
            "BACKUP_INVALID",
            f"{table_name} 的数据文件不是 UTF-8",
            details={"table": table_name},
        ) from exc
    for line_no, line in enumerate(decoded.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise AppError(
                422,
                "BACKUP_INVALID",
                f"{table_name} 第 {line_no} 行不是合法 JSON",
                details={"table": table_name, "line": line_no, "reason": str(exc)},
            ) from exc
        if not isinstance(value, dict):
            raise AppError(
                422,
                "BACKUP_INVALID",
                f"{table_name} 第 {line_no} 行不是对象",
                details={"table": table_name, "line": line_no},
            )
        rows.append(value)
    return rows


def load_archive(zip_bytes: bytes) -> LoadedArchive:
    """解析 + checksum + 版本/列兼容校验；**不碰活库、不建临时库**。

    预览与恢复共用这一步，所以「预览说没问题、恢复却报错」不可能发生。
    """
    if len(zip_bytes) > MAX_BACKUP_BYTES:
        raise AppError(
            413,
            "BACKUP_TOO_LARGE",
            f"备份包超过 {MAX_BACKUP_BYTES // (1024 * 1024)}MB，无法在本地解析",
        )
    try:
        archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise AppError(422, "BACKUP_INVALID", "不是合法的 zip 包") from exc

    with archive:
        names = set(archive.namelist())
        if MANIFEST_NAME not in names:
            raise AppError(422, "BACKUP_INVALID", "备份包缺少 manifest.json")
        try:
            manifest = json.loads(archive.read(MANIFEST_NAME).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise AppError(
                422, "BACKUP_INVALID", "manifest.json 无法解析"
            ) from exc
        if not isinstance(manifest, dict):
            raise AppError(422, "BACKUP_INVALID", "manifest.json 不是对象")
        if manifest.get("format") != FORMAT:
            raise AppError(
                422,
                "BACKUP_FORMAT_MISMATCH",
                "这不是故事编织机的完整备份；"
                "交接包是给人读的交付文档，不能用于恢复",
                details={"format": manifest.get("format")},
            )

        issues: list[ArchiveIssue] = []
        _check_versions(manifest, issues)

        declared = manifest.get("tables")
        if not isinstance(declared, dict):
            raise AppError(422, "BACKUP_INVALID", "manifest.json 缺少表清单")

        tables: dict[str, list[dict[str, Any]]] = {}
        for table_name in PROJECT_TABLES:
            entry = declared.get(table_name)
            if entry is None:
                # 旧归档没有这张表：合法，恢复后为空。
                tables[table_name] = []
                continue
            member = f"data/{table_name}.jsonl"
            if member not in names:
                issues.append(
                    ArchiveIssue(
                        "error",
                        "BACKUP_TABLE_FILE_MISSING",
                        f"缺少 {table_name} 的数据文件",
                        {"table": table_name},
                    )
                )
                tables[table_name] = []
                continue
            rows = _read_jsonl(archive.read(member), table_name)
            tables[table_name] = rows
            expected_rows = int(entry.get("rows", -1))
            if expected_rows != len(rows):
                issues.append(
                    ArchiveIssue(
                        "error",
                        "BACKUP_ROW_COUNT_MISMATCH",
                        f"{table_name} 行数不符：清单 {expected_rows}，实际 {len(rows)}",
                        {
                            "table": table_name,
                            "expected": expected_rows,
                            "actual": len(rows),
                        },
                    )
                )
            expected_checksum = str(entry.get("checksum") or "")
            actual_checksum = table_checksum(rows)
            if expected_checksum != actual_checksum:
                issues.append(
                    ArchiveIssue(
                        "error",
                        "BACKUP_CHECKSUM_MISMATCH",
                        f"{table_name} 内容校验失败（包可能被改动或截断）",
                        {
                            "table": table_name,
                            "expected": expected_checksum,
                            "actual": actual_checksum,
                        },
                    )
                )

    for table_name in declared:
        if table_name not in PROJECT_TABLES:
            issues.append(
                ArchiveIssue(
                    "warning",
                    "BACKUP_TABLE_UNKNOWN",
                    f"包内有本版本不认识的表 {table_name}，已忽略",
                    {"table": table_name},
                )
            )

    _check_columns(manifest, tables, issues)
    return LoadedArchive(manifest=manifest, tables=tables, issues=issues)


def _check_versions(
    manifest: dict[str, Any], issues: list[ArchiveIssue]
) -> None:
    archive_version = str(manifest.get("archive_version") or "")
    if archive_version.split(".")[0] != ARCHIVE_VERSION.split(".")[0]:
        issues.append(
            ArchiveIssue(
                "error",
                "BACKUP_ARCHIVE_VERSION_UNSUPPORTED",
                f"归档格式 {archive_version} 与本版本 {ARCHIVE_VERSION} 不兼容",
                {"archive_version": archive_version},
            )
        )
    try:
        source = int(manifest.get("schema_version"))
    except (TypeError, ValueError):
        issues.append(
            ArchiveIssue(
                "error", "BACKUP_SCHEMA_MISSING", "归档未声明 schema_version"
            )
        )
        return
    current = migrations.CURRENT_SCHEMA_VERSION
    if source > current:
        issues.append(
            ArchiveIssue(
                "error",
                "BACKUP_SCHEMA_TOO_NEW",
                f"备份来自更新的版本（schema {source} > {current}），"
                "请升级应用后再恢复；强行导入会静默丢掉新字段",
                {"source": source, "current": current},
            )
        )


def _check_columns(
    manifest: dict[str, Any],
    tables: dict[str, list[dict[str, Any]]],
    issues: list[ArchiveIssue],
) -> None:
    """列级兼容检查：只接受「加列式」演进。

    加列可以补默认值；改类型、删列、加必填列都不可推断，必须拒绝而不是
    硬塞一个值——「硬塞」会让用户以为恢复成功了，实际数据已经变形。
    """
    try:
        source_version = int(manifest.get("schema_version"))
    except (TypeError, ValueError):
        source_version = migrations.CURRENT_SCHEMA_VERSION
    current_version = migrations.CURRENT_SCHEMA_VERSION
    declared_tables = manifest.get("tables") or {}

    for table_name, rows in tables.items():
        if table_name=="ledger_state_changes" and table_name not in declared_tables and source_version<9:
            continue
        table = Base.metadata.tables[table_name]
        current_columns = {column.name for column in table.columns}
        declared = declared_tables.get(table_name) or {}
        archive_columns = set(declared.get("columns") or [])
        for row in rows:
            archive_columns |= set(row.keys())

        unknown = sorted(archive_columns - current_columns)
        if unknown:
            issues.append(
                ArchiveIssue(
                    "error",
                    "BACKUP_UNKNOWN_FIELD",
                    f"{table_name} 含本版本不认识的字段：{'、'.join(unknown)}"
                    "（备份来自更新的版本，或包被篡改）",
                    {"table": table_name, "fields": unknown},
                )
            )

        missing = sorted(current_columns - archive_columns)
        unfillable = [
            name
            for name in missing
            if not table.columns[name].nullable
            and table.columns[name].server_default is None
        ]
        fillable = [name for name in missing if name not in unfillable]
        if unfillable:
            issues.append(
                ArchiveIssue(
                    "error",
                    "BACKUP_MISSING_FIELD",
                    f"{table_name} 缺少必填字段：{'、'.join(unfillable)}",
                    {"table": table_name, "fields": unfillable},
                )
            )
        elif fillable and source_version < current_version:
            # 只有真的跨版本时才提示「补默认值」。同版本下缺列意味着包被裁剪
            # 过，那属于 BACKUP_UNKNOWN_FIELD 的另一面，不该静默补默认值。
            issues.append(
                ArchiveIssue(
                    "warning",
                    "BACKUP_COLUMNS_FILLED",
                    f"{table_name} 的 {len(fillable)} 个新字段将补默认值"
                    f"（schema {source_version} → {current_version}）",
                    {"table": table_name, "fields": fillable},
                )
            )


def check_attachments(
    archive_bytes: bytes, manifest: dict[str, Any]
) -> tuple[dict[str, dict[str, Any]], list[ArchiveIssue]]:
    """核对附件：清单里有、包里就得有，且大小/hash 一致。"""
    issues: list[ArchiveIssue] = []
    declared = manifest.get("attachments") or {}
    if not isinstance(declared, dict):
        raise AppError(422, "BACKUP_INVALID", "attachments 字段不是对象")
    if not declared:
        return {}, issues

    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        names = set(archive.namelist())
        missing: list[str] = []
        for relative, entry in declared.items():
            safe = _safe_relative(relative)
            member = f"attachments/{safe}"
            if member not in names:
                missing.append(relative)
                continue
            content = archive.read(member)
            expected_bytes = int((entry or {}).get("bytes", -1))
            expected_hash = str((entry or {}).get("sha256") or "")
            if expected_bytes != len(content):
                issues.append(
                    ArchiveIssue(
                        "error",
                        "BACKUP_ATTACHMENT_SIZE_MISMATCH",
                        f"附件 {relative} 大小不符",
                        {"path": relative},
                    )
                )
            elif expected_hash and expected_hash != hashlib.sha256(
                content
            ).hexdigest():
                issues.append(
                    ArchiveIssue(
                        "error",
                        "BACKUP_ATTACHMENT_CHECKSUM_MISMATCH",
                        f"附件 {relative} 校验失败",
                        {"path": relative},
                    )
                )
        if missing:
            issues.append(
                ArchiveIssue(
                    "error",
                    "BACKUP_ATTACHMENT_MISSING",
                    f"包内缺少 {len(missing)} 个附件",
                    {"paths": missing[:20]},
                )
            )
    return declared, issues


def _referenced_attachment_paths(
    tables: dict[str, list[dict[str, Any]]]
) -> set[str]:
    """数据库里实际引用到的附件相对路径（`<item_id>/<name>`）。

    与「包里有哪些文件」交叉比对，才能发现「引用还在、文件没了」——
    只校验包内文件完整性查不出这种情况。
    """
    referenced: set[str] = set()

    def add(path: str) -> None:
        prefix = "/uploads/"
        if path.startswith(prefix):
            rest = path[len(prefix) :]
        elif path.startswith("uploads/"):
            rest = path[len("uploads/") :]
        else:
            return
        parts = PurePosixPath(rest).parts
        # <project_id>/<item_id>/<name> → 取后两段
        if len(parts) >= 3:
            referenced.add(PurePosixPath(*parts[-2:]).as_posix())

    for row in tables.get("setting_items", []):
        for image in _loads_list(row.get("reference_images_json")) or []:
            if isinstance(image, dict):
                add(str(image.get("path") or ""))
    for row in tables.get("shots", []):
        for binding in _loads_list(row.get("reference_bindings_json")) or []:
            if isinstance(binding, dict):
                add(str(binding.get("image") or ""))
    return referenced


# --- 临时 SQLite 校验 ------------------------------------------------------


def _validate_in_temp_sqlite(
    tables: dict[str, list[dict[str, Any]]]
) -> list[ArchiveIssue]:
    """在临时 SQLite 里真灌一遍，用 `PRAGMA foreign_key_check` 验外键。

    为什么不用应用层「查一遍 id 在不在」代替：外键是**数据库**的约束，
    手工校验只能覆盖你想到的那几条；真正漏掉的恰恰是没想到的（新加的外键、
    多态引用、ON DELETE 行为）。让 SQLite 自己说才不会漏。

    两个关键做法：

    1. **插入阶段先关外键**。开着外键插入时，第一行坏数据就抛
       `FOREIGN KEY constraint failed`，报错里既没有表也没有行，只能告诉
       用户「导入失败」。关掉再插，然后一次性跑 `foreign_key_check`，就能
       拿到「哪张表几行、指向哪个父表」的完整清单——这才是用户能据以判断
       「这个包是不是废了」的信息。
    2. **校验在临时库里做**。临时库用完即删，与活库无任何共享状态；即使
       临时库里插入了坏数据，也不影响任何真实文件。

    注意 `_order_parent_first` 仍然要用：`ux_nodes_one_root` 是部分唯一索引，
    父列留空会撞唯一约束——那个约束与外键无关，关外键也绕不过去。
    """
    issues: list[ArchiveIssue] = []
    with tempfile.TemporaryDirectory(prefix="storyweaver-restore-") as workdir:
        db_path = Path(workdir) / "validate.db"
        engine = create_engine_for(f"sqlite:///{db_path.as_posix()}")
        try:
            Base.metadata.create_all(engine)
            with engine.connect() as connection:
                connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
                for table_name in PROJECT_TABLES:
                    rows = tables.get(table_name) or []
                    if not rows:
                        continue
                    ordered = _order_parent_first(table_name, rows)
                    primary = _pk_names(table_name)[0]
                    self_refs = _SELF_REFERENCED.get(table_name, ())
                    staged = [
                        {**row, **{name: None for name in self_refs}}
                        for row in ordered
                    ]
                    columns = _column_order(table_name, staged)
                    sql = (
                        f"INSERT INTO {table_name} "
                        f"({', '.join(columns)}) "
                        f"VALUES ({', '.join(':' + name for name in columns)})"
                    )
                    try:
                        connection.execute(
                            text(sql),
                            [
                                {name: row.get(name) for name in columns}
                                for row in staged
                            ],
                        )
                        # 向下的自引用（selected_child_id）照样回填：外键关着
                        # 不会报错，但 `foreign_key_check` 仍会检查它们，
                        # 留空等于把真实问题藏起来。
                        for name in self_refs:
                            payload = [
                                {"pk": row.get(primary), name: row.get(name)}
                                for row in ordered
                                if row.get(name) is not None
                            ]
                            if not payload:
                                continue
                            connection.execute(
                                text(
                                    f"UPDATE {table_name} SET {name} = :{name} "
                                    f"WHERE {primary} = :pk"
                                ),
                                payload,
                            )
                    except Exception as exc:  # noqa: BLE001 - 统一转成归档错误
                        connection.rollback()
                        issues.append(
                            ArchiveIssue(
                                "error",
                                "BACKUP_INSERT_FAILED",
                                f"{table_name} 写入失败：{exc}",
                                {"table": table_name, "reason": str(exc)},
                            )
                        )
                        return issues
                broken = connection.exec_driver_sql(
                    "PRAGMA foreign_key_check"
                ).fetchall()
                if broken:
                    by_table: dict[str, int] = {}
                    for row in broken:
                        by_table[str(row[0])] = by_table.get(str(row[0]), 0) + 1
                    issues.append(
                        ArchiveIssue(
                            "error",
                            "BACKUP_FK_BROKEN",
                            f"有 {len(broken)} 行外键指向不存在的记录"
                            f"（涉及 {len(by_table)} 张表："
                            + "、".join(
                                f"{name} {count} 行"
                                for name, count in sorted(by_table.items())
                            )
                            + "）",
                            {
                                "violations": [
                                    {
                                        "table": row[0],
                                        "rowid": row[1],
                                        "parent": row[2],
                                    }
                                    for row in broken[:10]
                                ],
                                "total": len(broken),
                                "by_table": by_table,
                            },
                        )
                    )
                connection.rollback()
        finally:
            engine.dispose()
    return issues


# --- remap -----------------------------------------------------------------


def _build_id_map(
    tables: dict[str, list[dict[str, Any]]]
) -> dict[str, dict[str, str]]:
    """给每一行分配新 ID。

    先一次性建全表映射、再统一翻译外键，而不是「边插边换」：自引用
    （`nodes.parent_id → nodes.id`）和环形引用都要求映射在翻译前完整存在。
    """
    mapping: dict[str, dict[str, str]] = {}
    for table_name, rows in tables.items():
        primary = _pk_names(table_name)
        if len(primary) != 1:
            raise AppError(
                500,
                "BACKUP_PK_UNSUPPORTED",
                f"{table_name} 是复合主键，本版本不支持 remap",
            )
        key = primary[0]
        if table_name=="ledger_state_changes":
            mapping[table_name]={}
            continue
        mapping[table_name] = {
            str(row[key]): new_id()
            for row in rows
            if row.get(key) is not None
        }
    return mapping


def _fk_columns(table_name: str) -> dict[str, str]:
    """列 → 目标表。声明外键与隐式外键合并。"""
    table = Base.metadata.tables[table_name]
    result: dict[str, str] = {}
    for column in table.columns:
        for foreign_key in column.foreign_keys:
            target = foreign_key.column.table.name
            if target in PROJECT_TABLES:
                result[column.name] = target
    for column_name, target in _IMPLICIT_FKS.get(table_name, {}).items():
        if target and target in PROJECT_TABLES:
            result.setdefault(column_name, target)
    return result


def _remap_row(
    table_name: str,
    row: dict[str, Any],
    mapping: dict[str, dict[str, str]],
    *,
    project_id: str,
) -> dict[str, Any]:
    """把一行里的主键、外键、以及 JSON 里内嵌的 ID 全换成新值。"""
    primary = _pk_names(table_name)[0]
    result = dict(row)
    if str(result.get(primary)) in mapping.get(table_name, {}):
        result[primary] = mapping[table_name][str(result[primary])]

    for column_name, target in _fk_columns(table_name).items():
        value = result.get(column_name)
        if value is None:
            continue
        mapped = mapping.get(target, {}).get(str(value))
        if mapped:
            result[column_name] = mapped

    _remap_embedded_json(table_name, result, mapping, project_id=project_id)
    return result


def _remap_embedded_json(
    table_name: str,
    row: dict[str, Any],
    mapping: dict[str, dict[str, str]],
    *,
    project_id: str,
) -> None:
    """JSON 列里内嵌的 ID。

    只处理**结构已知**的几处。`agent_context_snapshots.manifest_json`
    里的块引用不翻译，原因：那是审计数据，本来就是用来和原包核对的；
    猜错会把审计改坏，而保留旧 ID 至少还能对上原包。
    """
    if table_name=="ledger_state_changes":
        snapshot=_loads_dict(row.get("snapshot_json"))
        kind_table={"fact":"narrative_facts","relation":"character_relations","event":"narrative_events"}.get(row.get("kind"))
        old_entry=str(row.get("entry_id") or "")
        entry=mapping.get(kind_table or "",{}).get(old_entry)
        if snapshot is None or snapshot.get("id")!=old_entry or str(snapshot.get("project_id")) not in mapping.get("projects",{}) or entry is None:
            row["quarantine_reason"]=row.get("quarantine_reason") or "archive_unverified_entry"
            row["entry_id"]=entry or "archived-missing:"+old_entry
            if snapshot is None: return
        else:
            row["entry_id"]=entry
        snapshot["id"]=row["entry_id"]
        snapshot["project_id"]=project_id
        row["project_id"]=project_id
        def remap_ref(data,key,target):
            if data.get(key):
                original=str(data[key])
                mapped=mapping.get(target,{}).get(original)
                if mapped: data[key]=mapped
                else:
                    # Preserve non-null historical marker; never turn a deleted
                    # scope into a global state.
                    data[key]="archived-missing:"+original
                    if target=="nodes":
                        row["quarantine_reason"]=row.get("quarantine_reason") or "archive_unverified_node"
        remap_ref(row,"scope_node","nodes")
        for key in ("valid_from_node","valid_to_node","planted_node","planned_reveal_node","recovered_node"):
            remap_ref(snapshot,key,"nodes")
        # Stable subject identity may be a user-defined opaque ID; only rewrite
        # if it refers to a real archived setting card.
        subject=snapshot.get("subject_id")
        if subject and str(subject) in mapping.get("setting_items",{}):
            snapshot["subject_id"]=mapping["setting_items"][str(subject)]
        row["snapshot_json"]=canonical_json(snapshot)
    elif table_name == "setting_items":
        images = _loads_list(row.get("reference_images_json"))
        if images is not None:
            changed = False
            for image in images:
                if not isinstance(image, dict):
                    continue
                old_path = str(image.get("path") or "")
                new_path = _remap_upload_path(
                    old_path, mapping, project_id=project_id
                )
                if new_path and new_path != old_path:
                    image["path"] = new_path
                    changed = True
            if changed:
                row["reference_images_json"] = json.dumps(
                    images, ensure_ascii=False
                )

    elif table_name == "shots":
        characters = _loads_list(row.get("character_ids_json"))
        if characters is not None:
            remapped = [
                mapping.get("setting_items", {}).get(str(value), str(value))
                for value in characters
            ]
            if remapped != characters:
                row["character_ids_json"] = json.dumps(
                    remapped, ensure_ascii=False
                )

        bindings = _loads_list(row.get("reference_bindings_json"))
        if bindings is not None:
            changed = False
            for binding in bindings:
                if not isinstance(binding, dict):
                    continue
                item_id = str(binding.get("setting_item_id") or "")
                mapped = mapping.get("setting_items", {}).get(item_id)
                if mapped:
                    binding["setting_item_id"] = mapped
                    changed = True
                new_path = _remap_upload_path(
                    str(binding.get("image") or ""),
                    mapping,
                    project_id=project_id,
                )
                if new_path:
                    binding["image"] = new_path
                    changed = True
            if changed:
                row["reference_bindings_json"] = json.dumps(
                    bindings, ensure_ascii=False
                )

    elif table_name in {"agent_drafts", "agent_run_steps", "agent_proposals"}:
        refs = _loads_list(row.get("source_refs_json"))
        if refs is not None:
            changed = False
            for ref in refs:
                if not isinstance(ref, dict):
                    continue
                node_id = ref.get("node_id")
                if node_id:
                    mapped = mapping.get("nodes", {}).get(str(node_id))
                    if mapped:
                        ref["node_id"] = mapped
                        changed = True
            if changed:
                row["source_refs_json"] = json.dumps(refs, ensure_ascii=False)

        if table_name == "agent_proposals":
            raw = row.get("payload_json")
            payload = _loads_dict(raw)
            if payload is not None:
                draft_id = payload.get("draft_id")
                mapped = mapping.get("agent_drafts", {}).get(str(draft_id or ""))
                if mapped:
                    payload["draft_id"] = mapped
                    row["payload_json"] = json.dumps(
                        payload, ensure_ascii=False
                    )

    elif table_name == "agent_runs":
        # 交接摘要里的来源指向节点与版本；不翻译的话，恢复出来的项目里
        # 每条来源都指向不存在的 node_id，界面上一律显示「章节已删」。
        # content_hash 不用改：正文是逐字复制的，hash 仍然成立。
        payload = _loads_dict(row.get("handoff_json"))
        if payload is not None:
            sources = payload.get("sources")
            changed = False
            if isinstance(sources, list):
                for source in sources:
                    if not isinstance(source, dict):
                        continue
                    node_id = source.get("node_id")
                    mapped_node = mapping.get("nodes", {}).get(str(node_id or ""))
                    if mapped_node:
                        source["node_id"] = mapped_node
                        changed = True
                    revision_id = source.get("revision_id")
                    mapped_revision = mapping.get("node_revisions", {}).get(
                        str(revision_id or "")
                    )
                    if mapped_revision:
                        source["revision_id"] = mapped_revision
                        changed = True
            if changed:
                row["handoff_json"] = json.dumps(payload, ensure_ascii=False)

    elif table_name == "revision_pins":
        reason = str(row.get("reason") or "")
        target = _PIN_TARGETS.get(reason)
        ref_id = row.get("ref_id")
        if target and ref_id:
            mapped = mapping.get(target, {}).get(str(ref_id))
            if mapped:
                row["ref_id"] = mapped


def _loads_list(raw: Any) -> list[Any] | None:
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return value if isinstance(value, list) else None


def _loads_dict(raw: Any) -> dict[str, Any] | None:
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def _remap_upload_path(
    path: str,
    mapping: dict[str, dict[str, str]],
    *,
    project_id: str,
) -> str | None:
    """`/uploads/<pid>/<item_id>/<name>` → 新项目/新条目下的同一文件名。

    返回 None 表示「不是本站上传路径」或「认不出来」，调用方保持原样。
    """
    if not path.startswith("/uploads/"):
        return None
    parts = PurePosixPath(path).parts
    if len(parts) < 5:
        return None
    item_id, name = parts[3], parts[4]
    mapped = mapping.get("setting_items", {}).get(item_id, item_id)
    return f"/uploads/{project_id}/{mapped}/{name}"


# --- 恢复 ------------------------------------------------------------------


def _reset_execution_queue(
    rows_by_table: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """把「执行队列」类记录重置为不执行状态（方案 §9.3）。

    方案原文：「ledger_sync_jobs 等执行队列导入后重建，不恢复旧执行状态。」
    原因：这些行描述的是**当时正在跑什么**，恢复一个 `running` 或 `pending`
    的任务没有意义——它依赖的那个进程早就没了，恢复到活库只会让看门狗
    立刻把它判失败，或者在启动补跑时重复提取一遍台账。

    做法是保留行（批次的溯源信息还在）但把状态收拢成终态：
    - `ledger_sync_jobs`：pending/running → cancelled
    - `shot_plan_jobs`：pending/running → cancelled
    - `agent_runs`：queued/running/waiting_for_user → cancelled

    返回被改动的行，供恢复报告说明「这些任务的执行状态没有恢复」。
    """
    changed: list[dict[str, Any]] = []
    rules = {
        "ledger_sync_jobs": (
            {"pending", "running"},
            "cancelled",
            "LEDGER_SYNC_NOT_RESTORED",
        ),
        "shot_plan_jobs": (
            {"pending", "running"},
            "cancelled",
            "SHOT_PLAN_NOT_RESTORED",
        ),
        "agent_runs": (
            {"queued", "running", "waiting_for_user"},
            "cancelled",
            "AGENT_RUN_NOT_RESTORED",
        ),
    }
    for table_name, (active, terminal, code) in rules.items():
        for row in rows_by_table.get(table_name) or []:
            if str(row.get("status")) not in active:
                continue
            previous = str(row.get("status"))
            row["status"] = terminal
            # 记录「为什么被取消」，而不是留一个没有理由的 cancelled——
            # 用户看到这里才知道这不是自己取消的。
            # 两张表的列名不同（`last_error_code` vs `error_code`），按存在
            # 的列写，不去改表结构。
            for column in ("last_error_code", "error_code"):
                if column in row and not row.get(column):
                    row[column] = code
                    break
            changed.append(
                {
                    "table": table_name,
                    "id": row.get(_pk_names(table_name)[0]),
                    "from_status": previous,
                    "to_status": terminal,
                }
            )
    return changed


def _insert_rows(
    session: Session, table_name: str, rows: list[dict[str, Any]]
) -> None:
    """按当前表结构插入；多出来的列在 `_check_columns` 已拦掉。"""
    if not rows:
        return
    table = Base.metadata.tables[table_name]
    current = {column.name for column in table.columns}
    usable = rows
    if set().union(*(row.keys() for row in rows)) - current:
        usable = [{k: v for k, v in row.items() if k in current} for row in rows]
    columns = _column_order(table_name, usable)
    statement = text(
        f"INSERT INTO {table_name} ({', '.join(columns)}) "
        f"VALUES ({', '.join(':' + name for name in columns)})"
    )
    for row in usable:
        session.execute(statement, {name: row.get(name) for name in columns})


# `nodes` 有两个自引用列，但它们的方向相反，必须分开处理：
#
# - `parent_id` 指向**祖先**（向上）。它不能留空：`ux_nodes_one_root` 是
#   `(project_id) WHERE parent_id IS NULL` 的部分唯一索引，一留空所有节点
#   都变成根，直接撞唯一约束。所以只能靠**插入顺序**保证父先于子。
# - `selected_child_id` 指向**后代**（向下）。它天然是前向引用，任何顺序
#   都可能踩空，因此先写 NULL、再 UPDATE 回填。
#
# 也不能指望 `PRAGMA defer_foreign_keys`：pysqlite 惰性开事务，PRAGMA 可能
# 落在事务外而立刻失效，现象是「有时报错、有时不报」——比稳定报错更难查。
_SELF_REFERENCED: dict[str, tuple[str, ...]] = {
    "nodes": ("selected_child_id",),
}
_PARENT_COLUMN: dict[str, str] = {"nodes": "parent_id"}


def _order_parent_first(
    table_name: str, rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """按「父先于子」重排，保证 `parent_id` 插入时目标已存在。

    用 BFS 而不是反复扫描：从根出发按 children 展开，复杂度 O(n)。
    孤儿行（父节点不在本批）和环（数据已损坏）排在最后——它们本来就该
    在后续外键检查里暴露，而不是在这里被悄悄改写成根节点。
    """
    parent_column = _PARENT_COLUMN.get(table_name)
    if parent_column is None or not rows:
        return rows
    primary = _pk_names(table_name)[0]
    children: dict[str | None, list[dict[str, Any]]] = {}
    known: set[str] = set()
    for row in rows:
        parent = row.get(parent_column)
        key = str(parent) if parent is not None else None
        children.setdefault(key, []).append(row)
        known.add(str(row.get(primary)))

    ordered: list[dict[str, Any]] = []
    seen: set[str] = set()
    queue: list[dict[str, Any]] = list(children.get(None, []))
    while queue:
        row = queue.pop(0)
        ordered.append(row)
        seen.add(str(row.get(primary)))
        queue.extend(children.get(str(row.get(primary)), []))

    leftovers = [
        row for row in rows if str(row.get(primary)) not in seen
    ]
    return ordered + leftovers


def insert_rows_two_pass(
    session: Session, table_name: str, rows: list[dict[str, Any]]
) -> None:
    """写入一张表；有自引用列时「先按父子序插、再回填向下引用」。"""
    if not rows:
        return
    parent_column = _PARENT_COLUMN.get(table_name)
    ordered = _order_parent_first(table_name, rows)
    deferred = _SELF_REFERENCED.get(table_name, ())
    if not deferred:
        _insert_rows(session, table_name, ordered)
        return

    primary = _pk_names(table_name)[0]
    # parent 列照原值写（唯一索引依赖它），向下列先写 None。
    staged = [{**row, **{name: None for name in deferred}} for row in ordered]
    _insert_rows(session, table_name, staged)

    by_column: dict[str, list[dict[str, Any]]] = {}
    for name in deferred:
        payload = [
            {"pk": row.get(primary), "value": row.get(name)}
            for row in ordered
            if row.get(name) is not None
        ]
        if payload:
            by_column[name] = payload
    for name, payload in by_column.items():
        session.execute(
            text(f"UPDATE {table_name} SET {name} = :value WHERE {primary} = :pk"),
            payload,
        )


def restore_archive(
    session: Session,
    archive_bytes: bytes,
    *,
    mode: str = "copy",
    title: str | None = None,
    target_project_id: str | None = None,
    owner_id: str | None = None,
) -> dict[str, Any]:
    """恢复归档。

    `mode="copy"`（默认）：新建一个项目，全部 ID 重新分配。
    `mode="replace"`：覆盖 `target_project_id`，保留原 ID。

    两个模式共用同一套校验；校验不过一律抛 `AppError`，**活库一个字节都不改**。
    """
    if mode not in {"copy", "replace"}:
        raise AppError(422, "VALIDATION_ERROR", "mode 只能是 copy 或 replace")

    loaded = load_archive(archive_bytes)
    attachment_meta, attachment_issues = check_attachments(
        archive_bytes, loaded.manifest
    )
    loaded.issues.extend(attachment_issues)

    # 归档里的 projects.user_id 指向「导出那台机器」的账号，恢复环境不一定
    # 有这张账号行。归属改由调用方（当前登录用户）决定，所以先统一摘掉，
    # 否则临时库外键校验会直接报「引用了不存在的用户」。
    for row in loaded.tables.get("projects", []):
        row.pop("user_id", None)

    referenced = _referenced_attachment_paths(loaded.tables)
    orphan_refs = sorted(referenced - set(attachment_meta))
    if orphan_refs:
        loaded.issues.append(
            ArchiveIssue(
                "error",
                "BACKUP_ATTACHMENT_REFERENCE_MISSING",
                f"有 {len(orphan_refs)} 张被引用的参考图不在包里",
                {"paths": orphan_refs[:20]},
            )
        )

    loaded.issues.extend(_validate_in_temp_sqlite(loaded.tables))

    if loaded.has_error:
        raise AppError(
            422,
            "BACKUP_VALIDATION_FAILED",
            "备份校验未通过，原项目未做任何改动",
            details={"issues": loaded.errors()},
        )

    target: Project | None = None
    auto_backup: dict[str, Any] | None = None
    if mode == "replace":
        if not target_project_id:
            raise AppError(
                422, "BACKUP_TARGET_REQUIRED", "覆盖式恢复必须指定目标项目"
            )
        target = session.get(Project, target_project_id)
        if target is None:
            raise AppError(404, "PROJECT_NOT_FOUND", "目标项目不存在")
        new_project_id = target.id
        identity = True
        restored_title = title or str(
            (loaded.manifest.get("project") or {}).get("title") or target.title
        )
        # 方案 §9.3：「覆盖已有项目必须二次确认**且先自动备份**」。
        # 覆盖前的那份数据一旦被替换就没了，而用户来点覆盖，往往正是因为他
        # 觉得现在的状态有问题——此时最需要的就是「还能退回去」。
        auto_backup = _write_auto_backup(session, target)
    else:
        new_project_id = new_id()
        identity = False
        restored_title = title or (
            str((loaded.manifest.get("project") or {}).get("title") or "恢复的项目")
            + "（恢复副本）"
        )

    mapping = (
        {
            name: {
                str(row[_pk_names(name)[0]]): str(row[_pk_names(name)[0]])
                for row in rows
            }
            for name, rows in loaded.tables.items()
            if rows
        }
        if identity
        else _build_id_map(loaded.tables)
    )
    # copy 模式下 projects 的新 id 必须与 mapping 一致，否则节点挂不上。
    mapping.setdefault("projects", {})[
        str((loaded.manifest.get("project") or {}).get("id") or "")
    ] = new_project_id

    restored_files = _restore_attachments(
        archive_bytes,
        attachment_meta,
        new_project_id,
        mapping,
        identity=identity,
    )

    total_rows = 0
    try:
        # 覆盖式恢复时，先删后插发生在**同一个事务**里：`session.delete()`
        # 的级联并不保证逐表删干净（llm_calls 是 SET NULL），所以这里显式
        # 逐表删。外键在删除阶段必然瞬时不成立，用 defer 让约束在提交时
        # 才检查；插入顺序已由 `insert_rows_two_pass` 保证，不依赖它。
        session.execute(text("PRAGMA defer_foreign_keys = ON"))
        if mode == "replace":
            delete_project_rows(session, new_project_id)

        remapped_tables: dict[str, list[dict[str, Any]]] = {}
        for table_name in PROJECT_TABLES:
            rows = loaded.tables.get(table_name) or []
            if not rows:
                continue
            prepared: list[dict[str, Any]] = []
            if table_name=="ledger_state_changes":
                rows=sorted(rows,key=lambda row:int(row["seq"]))
            for row in rows:
                remapped = (
                    dict(row)
                    if identity
                    else _remap_row(
                        table_name,
                        row,
                        mapping,
                        project_id=new_project_id,
                    )
                )
                if table_name=="ledger_state_changes":
                    remapped.pop("seq",None)
                if table_name=="ledger_sync_jobs":
                    remapped["claim_token"]=None
                if table_name == "projects":
                    remapped["id"] = new_project_id
                    remapped["title"] = restored_title
                    # 恢复后的归属：当前登录用户；local 模式为 NULL。
                    remapped["user_id"] = owner_id
                prepared.append(remapped)
            remapped_tables[table_name] = prepared

        # 执行队列不恢复旧运行态（方案 §9.3）。放在这里的理由：改的是
        # 「即将写入的那份数据」而不是归档本身，所以必须在 remap 之后。
        queue_resets = _reset_execution_queue(remapped_tables)

        for table_name in PROJECT_TABLES:
            prepared = remapped_tables.get(table_name) or []
            if not prepared:
                continue
            insert_rows_two_pass(session, table_name, prepared)
            total_rows += len(prepared)
        if int(loaded.manifest.get("schema_version",0))<9:
            migrations._v9_ledger_state(session.connection(),project_id=new_project_id)
        if int(loaded.manifest.get("schema_version",0))<11:
            migrations._v11_ledger_scope_proof(session.connection(),project_id=new_project_id)
        session.commit()
    except Exception as exc:
        session.rollback()
        _cleanup_restored_files(restored_files)
        if isinstance(exc, AppError):
            raise
        raise AppError(
            500,
            "BACKUP_RESTORE_FAILED",
            "恢复过程出错，原项目未做任何改动",
            details={"reason": str(exc)},
        ) from exc

    return {
        "project_id": new_project_id,
        "mode": mode,
        "title": restored_title,
        "tables": {
            name: len(loaded.tables.get(name) or []) for name in PROJECT_TABLES
        },
        "total_rows": total_rows,
        "attachments": {
            "restored": len(restored_files),
            "declared": len(attachment_meta),
        },
        "exported_at": loaded.manifest.get("exported_at"),
        "source_schema_version": loaded.manifest.get("schema_version"),
        "warnings": loaded.warnings(),
        "queue_resets": queue_resets,
        "auto_backup": auto_backup,
    }


def _write_auto_backup(
    session: Session, project: Project
) -> dict[str, Any]:
    """覆盖前把当前状态另存一份到磁盘，返回它的位置。

    放磁盘而不是数据库：这是「最后一道保险」，要能在应用都打不开时被
    手工找到。目录固定为 `<uploads>/../backups/<project_id>/`，文件名带
    时间戳，同一项目多次覆盖不会互相覆盖。
    """
    upload_root = Path(get_settings().upload_dir)
    target_dir = upload_root.parent / "backups" / project.id
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_now_iso().replace(":", "").replace("-", "")
    path = target_dir / f"auto-{stamp}.zip"
    payload = export_project(session, project)
    path.write_bytes(payload)
    return {
        "path": str(path),
        "bytes": len(payload),
        "note": "覆盖前自动备份；如需退回，用「选择备份包」指向这个文件",
    }


def _restore_attachments(
    archive_bytes: bytes,
    declared: dict[str, dict[str, Any]],
    new_project_id: str,
    mapping: dict[str, dict[str, str]],
    *,
    identity: bool,
) -> list[Path]:
    """把附件写到目标项目目录下，返回已写出的文件（回滚时用于清理）。"""
    if not declared:
        return []
    upload_root = Path(get_settings().upload_dir)
    written: list[Path] = []
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        for relative in declared:
            safe = _safe_relative(relative)
            parts = PurePosixPath(safe).parts
            target_relative = safe
            if not identity and len(parts) >= 2:
                # 原结构是 `<item_id>/<name>`；条目 ID 换了，目录跟着换。
                mapped = mapping.get("setting_items", {}).get(parts[0], parts[0])
                target_relative = PurePosixPath(mapped, *parts[1:]).as_posix()
            destination = upload_root / new_project_id / target_relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(archive.read(f"attachments/{safe}"))
            written.append(destination)
    return written


def _cleanup_restored_files(paths: list[Path]) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            # 清理失败不能覆盖原始异常：用户要看到的是「恢复为什么失败」。
            pass


# --- 预览 ------------------------------------------------------------------


def inspect_archive(archive_bytes: bytes) -> dict[str, Any]:
    """解析 + 全量校验，但**不写任何东西**（临时库也是隔离的）。"""
    loaded = load_archive(archive_bytes)
    attachment_meta, attachment_issues = check_attachments(
        archive_bytes, loaded.manifest
    )
    loaded.issues.extend(attachment_issues)

    # 归档里的 projects.user_id 指向「导出那台机器」的账号，恢复环境不一定
    # 有这张账号行。归属改由调用方（当前登录用户）决定，所以先统一摘掉，
    # 否则临时库外键校验会直接报「引用了不存在的用户」。
    for row in loaded.tables.get("projects", []):
        row.pop("user_id", None)

    referenced = _referenced_attachment_paths(loaded.tables)
    orphan_refs = sorted(referenced - set(attachment_meta))
    if orphan_refs:
        loaded.issues.append(
            ArchiveIssue(
                "error",
                "BACKUP_ATTACHMENT_REFERENCE_MISSING",
                f"有 {len(orphan_refs)} 张被引用的参考图不在包里",
                {"paths": orphan_refs[:20]},
            )
        )
    loaded.issues.extend(_validate_in_temp_sqlite(loaded.tables))

    manifest = loaded.manifest
    project_meta = manifest.get("project") or {}
    attachment_bytes = sum(
        int((entry or {}).get("bytes", 0)) for entry in attachment_meta.values()
    )
    declared_tables = manifest.get("tables") or {}
    return {
        "format": manifest.get("format"),
        "archive_version": manifest.get("archive_version"),
        "schema_version": manifest.get("schema_version"),
        "current_schema_version": migrations.CURRENT_SCHEMA_VERSION,
        "app_version": manifest.get("app_version"),
        "exported_at": manifest.get("exported_at"),
        "project_title": project_meta.get("title"),
        "project_id": project_meta.get("id"),
        "compatible": not loaded.has_error,
        "tables": [
            {
                "name": name,
                "rows": int((declared_tables.get(name) or {}).get("rows", 0)),
            }
            for name in PROJECT_TABLES
        ],
        "omitted_tables": manifest.get("omitted_tables") or {},
        "attachments": {
            "count": len(attachment_meta),
            "bytes": attachment_bytes,
        },
        "issues": loaded.errors() + loaded.warnings(),
    }