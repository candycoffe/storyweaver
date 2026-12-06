"""附件（参考图）治理：引用集、孤儿扫描与清理（方案 §9.3）。

三件事在这里统一，别处不要各写一份：

1. **什么算「被引用」**——只有两个来源：设定卡的 `reference_images_json`
   与镜头的 `reference_bindings_json`。备份（`project_archive`）按整棵目录
   打包，清理按引用集判断孤儿；两边判定不一致就会出现「备份里还在、清理
   时被删掉」。归一化规则与 `project_archive._referenced_attachment_paths`
   完全一致，测试里有交叉断言，改一边必须改另一边。
2. **孤儿预览**（只读）——列出「磁盘上有、数据库没引用」的文件，以及
   「被引用但文件没了」的缺口。不删任何东西。
3. **确认后清理**——只删请求里列出的路径，并且**执行时重新算一次引用集**：
   预览到执行之间可能有人刚把某张图重新绑上去，按预览结果盲删会删掉活文件。

为什么删除一律「先提交数据库、再删磁盘」：反过来一旦事务回滚，数据库里
就留下指向已删文件的引用，交接包与导出都会静默少一张图；先提交则最坏情况
是留下一个孤儿文件，而孤儿文件有预览+确认的清理流程兜底。
"""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import SettingItem, Shot
from app.schemas import load_json_value

UPLOAD_PREFIX = "/uploads/"

logger = logging.getLogger(__name__)


def upload_root() -> Path:
    """上传根目录（`backend/data/uploads`，可用 `STORYWEAVER_UPLOAD_DIR` 覆盖）。"""
    return Path(get_settings().upload_dir)


def project_dir(project_id: str) -> Path:
    return upload_root() / project_id


def _json_objects(raw: str | None) -> list[dict[str, Any]]:
    """JSON 列 → 对象列表；脏数据一律当空，不让接口 500。"""
    value = load_json_value(raw)
    if not isinstance(value, list):
        return []
    return [entry for entry in value if isinstance(entry, dict)]


def normalize_reference(path: str) -> str | None:
    """引用路径 → `<item_id>/<name>`；认不出来返回 None。

    与 `project_archive._referenced_attachment_paths` 的 `add()` 同规则：
    只认 `/uploads/` 或 `uploads/` 开头、且至少三段的路径，取后两段。
    外部 URL、手填的相对路径都返回 None——它们不占本站磁盘，清理时也不会
    被当成孤儿。
    """
    if not path:
        return None
    if path.startswith(UPLOAD_PREFIX):
        rest = path[len(UPLOAD_PREFIX) :]
    elif path.startswith("uploads/"):
        rest = path[len("uploads/") :]
    else:
        return None
    parts = PurePosixPath(rest).parts
    if len(parts) < 3:
        return None
    return PurePosixPath(*parts[-2:]).as_posix()


def referenced_paths(session: Session, project_id: str) -> set[str]:
    """项目在数据库里实际引用到的附件（相对路径 `<item_id>/<name>`）。"""
    referenced: set[str] = set()
    items = session.scalars(
        select(SettingItem).where(SettingItem.project_id == project_id)
    ).all()
    for item in items:
        for image in _json_objects(item.reference_images_json):
            value = normalize_reference(str(image.get("path") or ""))
            if value:
                referenced.add(value)
    shots = session.scalars(select(Shot).where(Shot.project_id == project_id)).all()
    for shot in shots:
        for binding in _json_objects(shot.reference_bindings_json):
            value = normalize_reference(str(binding.get("image") or ""))
            if value:
                referenced.add(value)
    return referenced


def _iso(timestamp: float) -> str:
    return (
        datetime.fromtimestamp(timestamp, tz=timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


@dataclass(frozen=True)
class AttachmentFile:
    relative: str
    bytes: int
    modified_at: str


def iter_project_files(project_id: str) -> list[AttachmentFile]:
    """`uploads/<project_id>/` 下所有普通文件（相对路径 + 大小 + 修改时间）。"""
    root = project_dir(project_id)
    if not root.is_dir():
        return []
    files: list[AttachmentFile] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        stat = path.stat()
        files.append(
            AttachmentFile(
                relative=path.relative_to(root).as_posix(),
                bytes=stat.st_size,
                modified_at=_iso(stat.st_mtime),
            )
        )
    return files


@dataclass(frozen=True)
class AttachmentScan:
    files: list[AttachmentFile]
    orphans: list[AttachmentFile]
    missing: list[str]
    referenced: set[str]

    @property
    def referenced_files(self) -> list[AttachmentFile]:
        return [item for item in self.files if item.relative in self.referenced]


def scan(session: Session, project_id: str) -> AttachmentScan:
    """孤儿扫描（只读）：磁盘文件 × 数据库引用。"""
    files = iter_project_files(project_id)
    referenced = referenced_paths(session, project_id)
    on_disk = {item.relative for item in files}
    return AttachmentScan(
        files=files,
        orphans=[item for item in files if item.relative not in referenced],
        missing=sorted(referenced - on_disk),
        referenced=referenced,
    )


@dataclass
class CleanupOutcome:
    deleted: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    freed_bytes: int = 0


def _safe_target(root: Path, relative: str) -> Path | None:
    """把请求里的相对路径解析成「确实在项目目录内」的文件路径。

    拒绝绝对路径、`..`、反斜杠与符号链接：清理端点拿着的是前端传来的字符串，
    少一层校验就可能删到别的项目甚至别的目录去。
    """
    if not relative or relative.strip() != relative:
        return None
    if "\\" in relative or relative.startswith("/"):
        return None
    parts = PurePosixPath(relative).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        return None
    target = root / PurePosixPath(*parts)
    try:
        resolved_root = root.resolve()
        resolved = target.resolve()
    except OSError:
        return None
    if not resolved.is_relative_to(resolved_root):
        return None
    return target


def _prune_empty_dirs(root: Path, directories: Iterable[Path]) -> None:
    """删完文件后把空目录收掉（只收到项目目录为止，不动上传根目录）。"""
    for directory in sorted(set(directories), key=lambda item: len(item.parts), reverse=True):
        current = directory
        while current != root and root in current.parents:
            try:
                if any(current.iterdir()):
                    break
                current.rmdir()
            except OSError:
                break
            current = current.parent


def remove_file(project_id: str, relative: str) -> tuple[bool, int]:
    """删一个项目内的附件文件，返回（是否真删了, 释放字节数）。

    文件不存在不算错误：数据库引用已经没了，磁盘上有没有都无所谓。
    """
    root = project_dir(project_id)
    target = _safe_target(root, relative)
    if target is None or not target.exists():
        return False, 0
    if target.is_symlink() or not target.is_file():
        return False, 0
    size = target.stat().st_size
    target.unlink()
    _prune_empty_dirs(root, [target.parent])
    return True, size


def cleanup_orphans(
    session: Session, project_id: str, relatives: Iterable[str]
) -> CleanupOutcome:
    """删掉列出的孤儿文件；执行时重算引用集，仍是孤儿才删。"""
    referenced = referenced_paths(session, project_id)
    outcome = CleanupOutcome()
    root = project_dir(project_id)
    touched: list[Path] = []
    seen: set[str] = set()
    for raw in relatives:
        relative = (raw or "").strip()
        if not relative or relative in seen:
            continue
        seen.add(relative)
        if relative in referenced:
            outcome.skipped.append((relative, "NOW_REFERENCED"))
            continue
        target = _safe_target(root, relative)
        if target is None:
            outcome.skipped.append((relative, "OUTSIDE_PROJECT"))
            continue
        if not target.exists():
            outcome.skipped.append((relative, "NOT_FOUND"))
            continue
        if target.is_symlink() or not target.is_file():
            outcome.skipped.append((relative, "NOT_A_FILE"))
            continue
        size = target.stat().st_size
        try:
            target.unlink()
        except OSError:
            outcome.skipped.append((relative, "DELETE_FAILED"))
            continue
        outcome.deleted.append(relative)
        outcome.freed_bytes += size
        touched.append(target.parent)
    _prune_empty_dirs(root, touched)
    return outcome


def remove_project_dir(project_id: str) -> bool:
    """删掉整个项目的上传目录（方案 §9.3：项目删除要收掉磁盘附件）。

    护栏有三条，少一条都可能删到别人的东西：

    1. `project_id` 只能是单个目录名——含 `/`、`\\`、`.`、`..` 一律拒绝；
    2. resolve 之后目标必须是上传根目录的**直接子目录**，不能是它本身、
       不能是孙目录，也不能是软链接指向的别处；
    3. 只删 `uploads/<project_id>/`，**不动** `uploads/../backups/<project_id>/`
       ——自动备份是删掉项目后唯一的找回途径。

    返回是否真的删了；磁盘清理失败不抛异常，由调用方决定要不要记日志。
    """
    if not project_id or project_id in (".", ".."):
        return False
    if "/" in project_id or "\\" in project_id or "\x00" in project_id:
        return False
    root = upload_root()
    try:
        resolved_root = root.resolve()
        resolved = (root / project_id).resolve()
    except OSError:
        return False
    # 必须是上传根的直接子目录：挡掉软链接与嵌套路径。
    if resolved.parent != resolved_root:
        return False
    if not resolved.is_dir():
        return False
    try:
        shutil.rmtree(resolved)
    except OSError:
        logger.warning("删除项目附件目录失败：%s", resolved, exc_info=True)
        return False
    return True
