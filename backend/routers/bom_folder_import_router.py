"""Constructor-folder browser and one-batch BOM import."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth.deps import get_current_user
from database import get_db
from models import User
from services.bom_folder_import import (
    BomFolderImportError,
    create_project,
    describe_root,
    folder_details,
    get_history,
    import_project,
    list_history,
    list_projects,
    list_tree,
    allowed_roots,
    preview_project,
    save_project,
    search_folders,
    search_templates,
)
from services.permissions import user_has_permission

router = APIRouter(prefix="/mes/bom-folder-import", tags=["bom-folder-import"])


class ProjectCreate(BaseModel):
    root_id: str


class SelectionIn(BaseModel):
    folder_path: str
    detail_key: str
    primary_relative_path: str
    template_id: int
    detail_name: str
    content_sha256: str = ""


class ProjectSave(BaseModel):
    selections: list[SelectionIn] = Field(default_factory=list)


def _guard(db: Session, user: User) -> None:
    if not user_has_permission(db, user, "bom_folder_import"):
        raise HTTPException(status_code=403, detail="Permission required: bom_folder_import")


def _call(action):
    try:
        return action()
    except BomFolderImportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/roots")
def roots(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _guard(db, user)
    return {"roots": [describe_root(item) for item in allowed_roots()]}


@router.get("/tree")
def tree(
    root_id: str = Query(...),
    path: str = Query(""),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _guard(db, user)
    return _call(lambda: list_tree(root_id, path))


@router.get("/search")
def search(
    root_id: str = Query(...),
    q: str = Query(""),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _guard(db, user)
    return _call(lambda: search_folders(root_id, q))


@router.get("/details")
def details(
    root_id: str = Query(...),
    path: str = Query(""),
    offset: int = Query(0),
    limit: int = Query(40),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _guard(db, user)
    return _call(lambda: folder_details(root_id, path, offset, limit))


@router.get("/templates")
def templates(
    q: str = Query(""),
    folder_name: str = Query(""),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _guard(db, user)
    return search_templates(db, q, folder_name)


@router.post("/projects")
def projects_create(
    data: ProjectCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _guard(db, user)
    return _call(lambda: create_project(db, user, data.root_id))


@router.get("/projects")
def projects_list(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _guard(db, user)
    return list_projects(db, user)


@router.put("/projects/{project_id}")
def projects_save(
    project_id: int,
    data: ProjectSave,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _guard(db, user)
    return _call(lambda: save_project(db, user, project_id, [item.model_dump() for item in data.selections]))


@router.post("/projects/{project_id}/preview")
def projects_preview(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _guard(db, user)
    return _call(lambda: preview_project(db, user, project_id))


@router.post("/projects/{project_id}/import")
def projects_import(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _guard(db, user)
    return _call(lambda: import_project(db, user, project_id))


@router.get("/history")
def history(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _guard(db, user)
    return list_history(db)


@router.get("/history/{batch_id}")
def history_one(
    batch_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _guard(db, user)
    return _call(lambda: get_history(db, batch_id))
