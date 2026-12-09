"""完整项目备份与恢复 API（方案 §3.11）。

四个端点，按「先预览、再恢复」的顺序设计：

- `GET  /projects/{project_id}/backup`        下载完整备份 zip
- `POST /archive:inspect`                     上传包预览（只读，不碰活库）
- `POST /projects/{project_id}/backup:restore` 恢复（默认另存为新项目）
- `GET  /projects/{project_id}/backup/hint`    前端文案用：说明两种包的差别

`inspect` 不挂在项目路径下，因为它的用途正是**在项目已经坏掉时**判断一个
包能不能救回来——那时用户可能还没有可用的项目 id。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.errors import AppError
from app.models import Project
from app.schemas import ArchiveInspectRead, ArchiveRestoreRead
from app.services import accounts, project_archive

router = APIRouter(tags=["backup"])

# 上传体积上限与 service 保持一致；在路由层先拦一道，避免把整包读进内存。
MAX_UPLOAD_BYTES = project_archive.MAX_BACKUP_BYTES


def _project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


async def _read_upload(file: UploadFile) -> bytes:
    """读书上传文件，超过上限直接拒绝而不是 OOM。"""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_UPLOAD_BYTES:
            raise AppError(
                413,
                "BACKUP_TOO_LARGE",
                f"备份包超过 {MAX_UPLOAD_BYTES // (1024 * 1024)}MB",
            )
        chunks.append(chunk)
    if not chunks:
        raise AppError(422, "BACKUP_EMPTY", "上传的文件是空的")
    return b"".join(chunks)


@router.get("/projects/{project_id}/backup")
def download_backup(
    project_id: str, session: Session = Depends(get_db)
) -> Response:
    """下载完整备份。

    与 `GET /projects/{id}/export?format=zip` 的区别：那个是交接包（给人读），
    这个是能原样恢复的数据包。两件事共用 `zip` 后缀会让人混用，所以路径也
    分开（`/export` vs `/backup`）。
    """
    project = _project_or_404(session, project_id)
    payload = project_archive.export_project(session, project)
    filename = f"storyweaver-backup-{project.id[:8]}.zip"
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/archive:inspect", response_model=ArchiveInspectRead)
async def inspect_archive(
    file: UploadFile = File(...), session: Session = Depends(get_db)
) -> ArchiveInspectRead:
    """预览备份包：验 checksum、版本与附件映射，**不改任何数据**。

    用完即弃的 `session` 只是为了让依赖形态与其它端点一致；本函数不写库。
    """
    del session
    payload = await _read_upload(file)
    return ArchiveInspectRead(**project_archive.inspect_archive(payload))


@router.post(
    "/projects/{project_id}/backup:restore", response_model=ArchiveRestoreRead
)
async def restore_backup(
    project_id: str,
    file: UploadFile = File(...),
    mode: str = Form(default="copy"),
    title: str | None = Form(default=None),
    session: Session = Depends(get_db),
    current: accounts.CurrentUser = Depends(get_current_user),
) -> ArchiveRestoreRead:
    """恢复备份。

    `mode="copy"`（默认）另存为新项目，`project_id` 只是权限锚点——
    它保证「我从 A 项目页点恢复」，但不覆盖 A。
    `mode="replace"` 才覆盖 A，且必须由前端二次确认。

    既然默认是 copy，`project_id` 只是为了校验调用者确实停在一个真实项目上；
    真正决定写哪个项目的是 `mode` + `project_id` 的组合。
    """
    _project_or_404(session, project_id)
    if mode not in {"copy", "replace"}:
        raise AppError(422, "VALIDATION_ERROR", "mode 只能是 copy 或 replace")
    payload = await _read_upload(file)
    result = project_archive.restore_archive(
        session,
        payload,
        mode=mode,
        title=title,
        target_project_id=project_id if mode == "replace" else None,
        owner_id=accounts.owner_id(current),
    )
    return ArchiveRestoreRead(**result)


@router.get("/projects/{project_id}/backup/hint")
def backup_hint(project_id: str, session: Session = Depends(get_db)) -> dict:
    """两种包的区别，给前端文案用（避免文案散落在组件里）。

    返回结构固定为 `{"export": ..., "backup": ...}`：前者能人读、不能恢复，
    后者能恢复、不适合直接交给外部合作者。
    """
    _project_or_404(session, project_id)
    return {
        "export": {
            "label": "交接包",
            "path": f"/api/v1/projects/{project_id}/export?format=zip",
            "purpose": "把分镜和参考图交给外部出图/剪辑的人",
            "recoverable": False,
            "contents": "当前路径正文、视觉设定、逐镜交付页、参考图原件",
        },
        "backup": {
            "label": "完整备份",
            "path": f"/api/v1/projects/{project_id}/backup",
            "purpose": "把整个项目原样保存，之后能在本应用里恢复",
            "recoverable": True,
            "contents": "全部分支与历史版本、台账、Agent 会话与提案、参考图原件",
            "omitted_tables": dict(project_archive.GLOBAL_TABLES),
        },
    }