from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session, joinedload, selectinload

from auth.deps import get_current_user
from database import get_db
from models import (
    MesDispatchLine,
    MesBomLine,
    MesYigishLine,
    MesYigishAccessory,
    Material,
    MesProductCategory,
    MesProductDrawing,
    MesProductPart,
    MesProductTemplate,
    MesTemplateImage,
    MesTemplateLink,
    MesProductionRoute,
    MesProductionStage,
    MesRouteStep,
    MesRouteLibrary,
    MesRouteLibraryStep,
    User,
)
from services.audit import log_action
from services.mes_drawings import (
    active_drawings,
    clear_primary_drawings,
    save_drawing_file,
    serialize_drawing,
    serialize_drawings,
)
from services.mes_bom import (
    find_bom_line,
    get_active_part,
    next_sort_order,
    save_bom_drawing,
    serialize_bom,
    serialize_bom_line,
    validate_required_quantity,
)
from services.mes_dispatch import (
    find_dispatch_line,
    next_dispatch_sort_order,
    serialize_dispatch,
    serialize_dispatch_line,
)
from services.mes_yigish import (
    active_yigish_lines,
    find_yigish_line,
    get_active_yigish_material,
    get_active_yigish_part,
    next_yigish_sort_order,
    serialize_yigish,
    serialize_yigish_line,
)
from services.mes_routes import (
    active_route_steps,
    active_routes,
    copy_route_steps,
    get_active_route,
    next_step_order,
    serialize_route,
    serialize_route_step,
    set_default_route,
)
from services.mes_templates import (
    duplicate_template,
    save_template_image,
    serialize_template,
)
from services.permissions import user_has_permission

router = APIRouter(prefix="/mes", tags=["mes"])


class CategoryCreate(BaseModel):
    name: str
    description: str = ""
    parent_id: Optional[int] = None
    sort_order: int = 0


class CategoryUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    parent_id: Optional[int] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None


class PartCreate(BaseModel):
    part_number: Optional[str] = None
    name: str
    unit: str = "dona"
    description: str = ""
    material_id: Optional[int] = None
    template_id: int


class PartUpdate(BaseModel):
    part_number: Optional[str] = None
    name: Optional[str] = None
    unit: Optional[str] = None
    description: Optional[str] = None
    material_id: Optional[int] = None
    template_id: Optional[int] = None
    is_active: Optional[bool] = None


class TemplateCreate(BaseModel):
    code: Optional[str] = None
    name: str
    category_id: Optional[int] = None
    description: str = ""
    length_mm: Optional[float] = None
    width_mm: Optional[float] = None
    height_mm: Optional[float] = None
    weight_kg: Optional[float] = None
    image_url: Optional[str] = None
    qr_prefix: Optional[str] = None
    is_active: bool = True


class TemplateUpdate(BaseModel):
    code: Optional[str] = None
    name: Optional[str] = None
    category_id: Optional[int] = None
    description: Optional[str] = None
    length_mm: Optional[float] = None
    width_mm: Optional[float] = None
    height_mm: Optional[float] = None
    weight_kg: Optional[float] = None
    image_url: Optional[str] = None
    qr_prefix: Optional[str] = None
    is_active: Optional[bool] = None


class TemplateDuplicate(BaseModel):
    code: str


class TemplateImageZoomUpdate(BaseModel):
    zoom: float = Field(..., ge=0.5, le=5.0)


class TemplateLinkCreate(BaseModel):
    child_template_id: int
    required_quantity: float = Field(1.0, gt=0)
    sort_order: Optional[int] = None


class TemplateLinkUpdate(BaseModel):
    required_quantity: Optional[float] = Field(None, gt=0)
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None


class BomLineCreate(BaseModel):
    part_id: int
    required_quantity: float = Field(..., gt=0)
    produced_quantity: float = 0
    accepted_quantity: float = 0
    rejected_quantity: float = 0
    notes: str = ""
    drawing_url: Optional[str] = None
    sort_order: Optional[int] = None


class BomLineUpdate(BaseModel):
    required_quantity: Optional[float] = Field(None, gt=0)
    produced_quantity: Optional[float] = None
    accepted_quantity: Optional[float] = None
    rejected_quantity: Optional[float] = None
    notes: Optional[str] = None
    drawing_url: Optional[str] = None
    sort_order: Optional[int] = None


class BomReorderItem(BaseModel):
    id: int
    sort_order: int


class BomReorder(BaseModel):
    lines: list[BomReorderItem]


class YigishLineCreate(BaseModel):
    part_id: Optional[int] = None
    material_id: Optional[int] = None
    item_type: Optional[str] = None
    usage_type: str = "standard"
    length_mm: Optional[float] = Field(None, gt=0)
    width_mm: Optional[float] = Field(None, gt=0)
    thickness_mm: Optional[float] = Field(None, gt=0)
    custom_code: Optional[str] = None
    custom_name: Optional[str] = None
    unit: Optional[str] = None
    required_quantity: float = Field(..., gt=0)
    notes: str = ""
    sort_order: Optional[int] = None


class YigishLineUpdate(BaseModel):
    required_quantity: Optional[float] = Field(None, gt=0)
    usage_type: Optional[str] = None
    length_mm: Optional[float] = Field(None, gt=0)
    width_mm: Optional[float] = Field(None, gt=0)
    thickness_mm: Optional[float] = Field(None, gt=0)
    custom_code: Optional[str] = None
    custom_name: Optional[str] = None
    unit: Optional[str] = None
    notes: Optional[str] = None
    sort_order: Optional[int] = None


class YigishAccessoryCreate(BaseModel):
    material_id: int
    quantity_per_detail: float = Field(..., gt=0)
    unit: Optional[str] = None
    sort_order: Optional[int] = None


class YigishAccessoryUpdate(BaseModel):
    quantity_per_detail: Optional[float] = Field(None, gt=0)
    unit: Optional[str] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None


class YigishReorderItem(BaseModel):
    id: int
    sort_order: int


class YigishReorder(BaseModel):
    lines: list[YigishReorderItem]


class DispatchLineCreate(BaseModel):
    part_id: Optional[int] = None
    material_id: Optional[int] = None
    required_quantity: float = Field(..., gt=0)
    notes: str = ""
    sort_order: Optional[int] = None


class DispatchLineUpdate(BaseModel):
    required_quantity: Optional[float] = Field(None, gt=0)
    notes: Optional[str] = None
    sort_order: Optional[int] = None


class DispatchReorderItem(BaseModel):
    id: int
    sort_order: int


class DispatchReorder(BaseModel):
    lines: list[DispatchReorderItem]


class StageCreate(BaseModel):
    name: str
    department: str = "Admin"
    color: Optional[str] = None
    sort_order: int = 0


class StageUpdate(BaseModel):
    name: Optional[str] = None
    department: Optional[str] = None
    color: Optional[str] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None


class RouteCreate(BaseModel):
    name: str
    version: int = 1
    is_default: bool = False


class RouteLibraryCreate(BaseModel):
    name: str
    description: str = ""


class RouteUpdate(BaseModel):
    name: Optional[str] = None


class RouteStepCreate(BaseModel):
    stage_id: int
    step_order: Optional[int] = None
    department: Optional[str] = None
    responsible_role: Optional[str] = None
    estimated_minutes: Optional[int] = None
    required_parts_count: int = 0
    completed_parts_count: int = 0
    instructions: str = ""
    is_required: bool = True


class RouteStepUpdate(BaseModel):
    stage_id: Optional[int] = None
    department: Optional[str] = None
    responsible_role: Optional[str] = None
    estimated_minutes: Optional[int] = None
    required_parts_count: Optional[int] = None
    completed_parts_count: Optional[int] = None
    instructions: Optional[str] = None
    is_required: Optional[bool] = None


class RouteStepReorderItem(BaseModel):
    id: int
    step_order: int


class RouteStepReorder(BaseModel):
    steps: list[RouteStepReorderItem]


class DrawingUpdate(BaseModel):
    title: Optional[str] = None
    revision: Optional[str] = None
    is_primary: Optional[bool] = None


def _normalize_template_code(value: str) -> str:
    return (value or "").strip().upper()


def _next_template_code(db: Session) -> str:
    rows = (
        db.query(MesProductTemplate.code)
        .filter(MesProductTemplate.code.isnot(None))
        .all()
    )

    max_code = 0
    for (raw_code,) in rows:
        code = str(raw_code or "").strip()
        if code.isdigit():
            max_code = max(max_code, int(code))

    return f"{max_code + 1:05d}"


def _get_active_template(db: Session, template_id: int) -> MesProductTemplate:
    template = (
        db.query(MesProductTemplate)
        .options(
            joinedload(MesProductTemplate.category),
            joinedload(MesProductTemplate.bom_lines).joinedload(MesBomLine.part),
            joinedload(MesProductTemplate.routes)
            .joinedload(MesProductionRoute.steps)
            .joinedload(MesRouteStep.stage),
            joinedload(MesProductTemplate.default_route)
            .joinedload(MesProductionRoute.steps)
            .joinedload(MesRouteStep.stage),
            joinedload(MesProductTemplate.drawings),
        )
        .filter(MesProductTemplate.id == template_id)
        .first()
    )
    if not template or template.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Template not found")
    return template


def _validate_category(db: Session, category_id: Optional[int]) -> None:
    if category_id is None:
        return
    cat = (
        db.query(MesProductCategory)
        .filter(
            MesProductCategory.id == category_id,
            MesProductCategory.is_active.is_(True),
        )
        .first()
    )
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")


def _require(db: Session, user: User, perm: str) -> None:
    if not user_has_permission(db, user, perm):
        raise HTTPException(status_code=403, detail=f"Permission required: {perm}")


def _require_route_design(db: Session, user: User) -> None:
    if user_has_permission(db, user, "mes_edit") or user_has_permission(
        db, user, "mes_routes_design"
    ):
        return
    raise HTTPException(status_code=403, detail="Permission required: mes_routes_design")


def _require_drawings_upload(db: Session, user: User) -> None:
    if user_has_permission(db, user, "mes_edit") or user_has_permission(
        db, user, "mes_drawings_upload"
    ):
        return
    raise HTTPException(status_code=403, detail="Permission required: mes_drawings_upload")


def _serialize_category(cat: MesProductCategory, template_count: int = 0) -> dict:
    return {
        "id": cat.id,
        "name": cat.name,
        "description": cat.description or "",
        "parent_id": cat.parent_id,
        "sort_order": cat.sort_order,
        "is_active": bool(cat.is_active),
        "created_at": cat.created_at,
        "created_by": cat.created_by,
        "template_count": template_count,
    }


def _serialize_part(part: MesProductPart) -> dict:
    return {
        "id": part.id,
        "part_number": part.part_number,
        "name": part.name,
        "unit": part.unit,
        "description": part.description or "",
        "material_id": part.material_id,
        "template_id": part.template_id,
        "template_code": part.main_template.code if part.main_template else None,
        "template_name": part.main_template.name if part.main_template else None,
        "is_active": bool(part.is_active),
        "deleted_at": part.deleted_at,
        "created_at": part.created_at,
        "updated_at": part.updated_at,
        "created_by": part.created_by,
    }


def _normalize_part_number(value: str) -> str:
    return (value or "").strip().upper()


def _category_template_counts(db: Session, category_ids: list[int]) -> dict[int, int]:
    if not category_ids:
        return {}
    rows = (
        db.query(MesProductTemplate.category_id, MesProductTemplate.id)
        .filter(
            MesProductTemplate.category_id.in_(category_ids),
            MesProductTemplate.is_active.is_(True),
            MesProductTemplate.deleted_at.is_(None),
        )
        .all()
    )
    counts: dict[int, int] = {}
    for category_id, _ in rows:
        if category_id is not None:
            counts[category_id] = counts.get(category_id, 0) + 1
    return counts


@router.get("/categories")
def list_categories(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    include_inactive: bool = Query(False),
):
    _require(db, user, "mes_view")
    query = db.query(MesProductCategory).order_by(
        MesProductCategory.sort_order, MesProductCategory.name
    )
    if not include_inactive:
        query = query.filter(MesProductCategory.is_active.is_(True))
    categories = query.all()
    counts = _category_template_counts(db, [c.id for c in categories])
    return {
        "categories": [
            _serialize_category(c, counts.get(c.id, 0)) for c in categories
        ]
    }


@router.post("/categories")
def create_category(
    data: CategoryCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Category name required")
    if data.parent_id is not None:
        parent = (
            db.query(MesProductCategory)
            .filter(
                MesProductCategory.id == data.parent_id,
                MesProductCategory.is_active.is_(True),
            )
            .first()
        )
        if not parent:
            raise HTTPException(status_code=404, detail="Parent category not found")
    duplicate = (
        db.query(MesProductCategory)
        .filter(
            MesProductCategory.name == name,
            MesProductCategory.parent_id == data.parent_id,
            MesProductCategory.is_active.is_(True),
        )
        .first()
    )
    if duplicate:
        raise HTTPException(status_code=400, detail="Category name already exists at this level")

    category = MesProductCategory(
        name=name,
        description=data.description or "",
        parent_id=data.parent_id,
        sort_order=data.sort_order,
        created_by=user.username,
    )
    db.add(category)
    log_action(db, user.username, "create", "mes_category", details=name)
    db.commit()
    db.refresh(category)
    return _serialize_category(category)


@router.put("/categories/{category_id}")
def update_category(
    category_id: int,
    data: CategoryUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    category = db.query(MesProductCategory).filter(MesProductCategory.id == category_id).first()
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")

    if data.parent_id is not None:
        if data.parent_id == category_id:
            raise HTTPException(status_code=400, detail="Category cannot be its own parent")
        if data.parent_id:
            parent = (
                db.query(MesProductCategory)
                .filter(MesProductCategory.id == data.parent_id)
                .first()
            )
            if not parent:
                raise HTTPException(status_code=404, detail="Parent category not found")

    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Category name required")
        category.name = name
    if data.description is not None:
        category.description = data.description
    if data.parent_id is not None:
        category.parent_id = data.parent_id or None
    if data.sort_order is not None:
        category.sort_order = data.sort_order
    if data.is_active is not None:
        category.is_active = bool(data.is_active)

    log_action(db, user.username, "update", "mes_category", category_id, category.name)
    db.commit()
    counts = _category_template_counts(db, [category.id])
    return _serialize_category(category, counts.get(category.id, 0))


@router.delete("/categories/{category_id}")
def delete_category(
    category_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_delete")
    category = (
        db.query(MesProductCategory)
        .filter(MesProductCategory.id == category_id, MesProductCategory.is_active.is_(True))
        .first()
    )
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")

    child_count = (
        db.query(MesProductCategory)
        .filter(
            MesProductCategory.parent_id == category_id,
            MesProductCategory.is_active.is_(True),
        )
        .count()
    )
    if child_count:
        raise HTTPException(status_code=400, detail="Category has active subcategories")

    template_count = (
        db.query(MesProductTemplate)
        .filter(
            MesProductTemplate.category_id == category_id,
            MesProductTemplate.is_active.is_(True),
            MesProductTemplate.deleted_at.is_(None),
        )
        .count()
    )
    if template_count:
        raise HTTPException(status_code=400, detail="Category has active product templates")

    category.is_active = False
    log_action(db, user.username, "delete", "mes_category", category_id, category.name)
    db.commit()
    return {"message": "Category deactivated"}


@router.get("/parts")
def list_parts(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    q: str = Query(""),
    include_inactive: bool = Query(False),
):
    _require(db, user, "mes_view")
    query = db.query(MesProductPart).order_by(MesProductPart.part_number)
    if not include_inactive:
        query = query.filter(
            MesProductPart.is_active.is_(True),
            MesProductPart.deleted_at.is_(None),
        )
    if q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(
            MesProductPart.part_number.ilike(term) | MesProductPart.name.ilike(term)
        )
    parts = query.all()
    return {"parts": [_serialize_part(p) for p in parts]}


@router.get("/parts/{part_id}")
def get_part(
    part_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_view")
    part = db.query(MesProductPart).filter(MesProductPart.id == part_id).first()
    if not part or (not part.is_active and part.deleted_at):
        raise HTTPException(status_code=404, detail="Part not found")
    return _serialize_part(part)


def _next_generated_part_number(db: Session) -> str:
    # PostgreSQL sequence is concurrency-safe. Also skip any legacy collision.
    for _ in range(100):
        number = db.execute(
            text("SELECT nextval('mes_product_part_number_seq')")
        ).scalar()
        candidate = f"K{int(number):05d}"
        exists = (
            db.query(MesProductPart.id)
            .filter(MesProductPart.part_number == candidate)
            .first()
        )
        if not exists:
            return candidate
    raise HTTPException(status_code=500, detail="Could not generate a unique part code")


@router.post("/parts")
def create_part(
    data: PartCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Part name required")

    template = (
        db.query(MesProductTemplate)
        .filter(
            MesProductTemplate.id == data.template_id,
            MesProductTemplate.is_active.is_(True),
            MesProductTemplate.deleted_at.is_(None),
        )
        .first()
    )
    if not template:
        raise HTTPException(status_code=400, detail="Active product template not found")

    part_number = _next_generated_part_number(db)
    try:
        part = MesProductPart(
            part_number=part_number,
            name=name,
            unit=(data.unit or "dona").strip() or "dona",
            description=data.description or "",
            material_id=data.material_id,
            template_id=template.id,
            created_by=user.username,
        )
        db.add(part)
        db.flush()

        # Automatically add the newly created part to its template BOM.
        bom_line = MesBomLine(
            template_id=template.id,
            part_id=part.id,
            required_quantity=1.0,
            produced_quantity=0,
            accepted_quantity=0,
            rejected_quantity=0,
            unit=part.unit,
            sort_order=next_sort_order(db, template.id),
        )
        db.add(bom_line)

        log_action(db, user.username, "create", "mes_part", details=part_number)
        log_action(
            db,
            user.username,
            "create",
            "mes_bom_line",
            template.id,
            f"part {part.part_number}; automatic",
        )

        db.commit()
        db.refresh(part)
        return _serialize_part(part)
    except Exception:
        db.rollback()
        raise


@router.put("/parts/{part_id}")
def update_part(
    part_id: int,
    data: PartUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    part = (
        db.query(MesProductPart)
        .filter(MesProductPart.id == part_id, MesProductPart.deleted_at.is_(None))
        .first()
    )
    if not part:
        raise HTTPException(status_code=404, detail="Part not found")

    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Part name required")
        part.name = name
    if data.unit is not None:
        part.unit = data.unit.strip() or part.unit
    if data.description is not None:
        part.description = data.description
    if data.material_id is not None:
        part.material_id = data.material_id
    if data.template_id is not None:
        template = (
            db.query(MesProductTemplate)
            .filter(
                MesProductTemplate.id == data.template_id,
                MesProductTemplate.is_active.is_(True),
                MesProductTemplate.deleted_at.is_(None),
            )
            .first()
        )
        if not template:
            raise HTTPException(status_code=400, detail="Active product template not found")
        part.template_id = template.id
    if data.is_active is not None:
        part.is_active = bool(data.is_active)
        if part.is_active:
            part.deleted_at = None

    part.updated_at = datetime.utcnow()
    log_action(db, user.username, "update", "mes_part", part_id, part.part_number)
    db.commit()
    db.refresh(part)
    return _serialize_part(part)


@router.delete("/parts/{part_id}")
def delete_part(
    part_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_delete")
    part = (
        db.query(MesProductPart)
        .filter(
            MesProductPart.id == part_id,
            MesProductPart.is_active.is_(True),
            MesProductPart.deleted_at.is_(None),
        )
        .first()
    )
    if not part:
        raise HTTPException(status_code=404, detail="Part not found")

    part.is_active = False
    part.deleted_at = datetime.utcnow()
    log_action(db, user.username, "delete", "mes_part", part_id, part.part_number)
    db.commit()
    return {"message": "Part deactivated"}


MAX_TEMPLATE_IMAGE_SIZE = 5 * 1024 * 1024


@router.get("/templates")
def list_templates(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    q: str = Query(""),
    category_id: Optional[int] = Query(None),
    include_inactive: bool = Query(False),
):
    _require(db, user, "mes_view")
    query = (
        db.query(MesProductTemplate)
        .options(
            joinedload(MesProductTemplate.category),
            selectinload(MesProductTemplate.bom_lines),
            selectinload(MesProductTemplate.routes)
            .selectinload(MesProductionRoute.steps),
            selectinload(MesProductTemplate.drawings),
        )
        .filter(MesProductTemplate.deleted_at.is_(None))
        .order_by(MesProductTemplate.code)
    )
    if not include_inactive:
        query = query.filter(MesProductTemplate.is_active.is_(True))
    if category_id is not None:
        query = query.filter(MesProductTemplate.category_id == category_id)
    if q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(
            MesProductTemplate.code.ilike(term) | MesProductTemplate.name.ilike(term)
        )
    templates = query.all()
    template_ids = [t.id for t in templates]

    serialized = [serialize_template(t) for t in templates]

    primary_zoom_rows = (
        db.query(MesTemplateImage.template_id, MesTemplateImage.zoom)
        .filter(
            MesTemplateImage.template_id.in_(template_ids),
            MesTemplateImage.is_primary.is_(True),
        )
        .all()
        if template_ids else []
    )
    image_zoom_by_template = {
        template_id: float(zoom or 1.0)
        for template_id, zoom in primary_zoom_rows
    }
    for item in serialized:
        item["image_zoom"] = image_zoom_by_template.get(item["id"], 1.0)

    # Load all active parent/child links in one query (avoid N+1).
    links_by_template = {template_id: {
        "parent_templates": [],
        "child_templates": [],
    } for template_id in template_ids}

    if template_ids:
        template_links = (
            db.query(MesTemplateLink)
            .options(
                joinedload(MesTemplateLink.parent_template),
                joinedload(MesTemplateLink.child_template),
            )
            .filter(
                MesTemplateLink.is_active.is_(True),
                (
                    MesTemplateLink.parent_template_id.in_(template_ids)
                    | MesTemplateLink.child_template_id.in_(template_ids)
                ),
            )
            .order_by(MesTemplateLink.sort_order, MesTemplateLink.id)
            .all()
        )

        for link in template_links:
            parent = link.parent_template
            child = link.child_template

            if parent and link.parent_template_id in links_by_template:
                links_by_template[link.parent_template_id]["child_templates"].append({
                    "id": child.id if child else link.child_template_id,
                    "code": child.code if child else None,
                    "name": child.name if child else None,
                    "required_quantity": float(link.required_quantity or 0),
                    "is_active": bool(child.is_active) if child else False,
                })

            if child and link.child_template_id in links_by_template:
                links_by_template[link.child_template_id]["parent_templates"].append({
                    "id": parent.id if parent else link.parent_template_id,
                    "code": parent.code if parent else None,
                    "name": parent.name if parent else None,
                    "required_quantity": float(link.required_quantity or 0),
                    "is_active": bool(parent.is_active) if parent else False,
                })

    for item in serialized:
        relation = links_by_template[item["id"]]
        parents = relation["parent_templates"]
        children = relation["child_templates"]

        item["parent_templates"] = parents
        item["child_templates"] = children
        item["parent_template_count"] = len(parents)
        item["child_template_count"] = len(children)
        item["is_linked_template"] = bool(parents)
        item["is_parent_template"] = bool(children)
        item["template_relation"] = (
            "parent_and_linked" if parents and children
            else "linked" if parents
            else "parent" if children
            else "standalone"
        )

    return {"templates": serialized}


@router.get("/templates/{template_id}")
def get_template(
    template_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_view")
    template = _get_active_template(db, template_id)
    return serialize_template(template)




# ---------------------------------------------------------------------------
# NESTED PRODUCT TEMPLATE LINKS
# ---------------------------------------------------------------------------

def _template_link_reaches(
    db: Session,
    start_id: int,
    target_id: int,
    *,
    exclude_link_id: Optional[int] = None,
) -> bool:
    """Return True when following active links from start reaches target."""
    query = db.query(
        MesTemplateLink.parent_template_id,
        MesTemplateLink.child_template_id,
    ).filter(MesTemplateLink.is_active.is_(True))

    if exclude_link_id is not None:
        query = query.filter(MesTemplateLink.id != exclude_link_id)

    graph: dict[int, list[int]] = {}
    for parent_id, child_id in query.all():
        graph.setdefault(parent_id, []).append(child_id)

    pending = [start_id]
    visited = set()

    while pending:
        current = pending.pop()
        if current == target_id:
            return True
        if current in visited:
            continue
        visited.add(current)
        pending.extend(graph.get(current, []))

    return False


def _serialize_template_link(link: MesTemplateLink) -> dict:
    child = link.child_template
    return {
        "id": link.id,
        "parent_template_id": link.parent_template_id,
        "child_template_id": link.child_template_id,
        "child_template_code": child.code if child else None,
        "child_template_name": child.name if child else None,
        "child_template_is_active": bool(child.is_active) if child else False,
        "required_quantity": float(link.required_quantity or 0),
        "sort_order": link.sort_order,
        "is_active": bool(link.is_active),
        "created_at": link.created_at,
        "updated_at": link.updated_at,
    }


@router.get("/templates/{template_id}/links")
def get_template_links(
    template_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    include_inactive: bool = Query(False),
):
    _require(db, user, "mes_view")
    _get_active_template(db, template_id)

    query = (
        db.query(MesTemplateLink)
        .options(joinedload(MesTemplateLink.child_template))
        .filter(MesTemplateLink.parent_template_id == template_id)
        .order_by(MesTemplateLink.sort_order, MesTemplateLink.id)
    )
    if not include_inactive:
        query = query.filter(MesTemplateLink.is_active.is_(True))

    return {"links": [_serialize_template_link(link) for link in query.all()]}


@router.post("/templates/{template_id}/links")
def add_template_link(
    template_id: int,
    data: TemplateLinkCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    parent = _get_active_template(db, template_id)
    child = _get_active_template(db, data.child_template_id)

    if parent.id == child.id:
        raise HTTPException(status_code=400, detail="Template cannot link to itself")

    if _template_link_reaches(db, child.id, parent.id):
        raise HTTPException(
            status_code=400,
            detail="Template link would create a circular dependency",
        )

    link = (
        db.query(MesTemplateLink)
        .filter(
            MesTemplateLink.parent_template_id == parent.id,
            MesTemplateLink.child_template_id == child.id,
        )
        .first()
    )

    if link is None:
        link = MesTemplateLink(
            parent_template_id=parent.id,
            child_template_id=child.id,
            required_quantity=float(data.required_quantity),
            sort_order=(
                data.sort_order
                if data.sort_order is not None
                else (
                    db.query(MesTemplateLink)
                    .filter(MesTemplateLink.parent_template_id == parent.id)
                    .count()
                )
            ),
            is_active=True,
        )
        db.add(link)
    else:
        link.required_quantity = float(data.required_quantity)
        if data.sort_order is not None:
            link.sort_order = data.sort_order
        link.is_active = True
        link.updated_at = datetime.utcnow()

    db.flush()
    log_action(
        db, user.username, "create", "mes_template_link",
        link.id, f"{parent.code} -> {child.code}",
    )
    db.commit()
    db.refresh(link)
    return _serialize_template_link(link)


@router.put("/templates/{template_id}/links/{link_id}")
def update_template_link(
    template_id: int,
    link_id: int,
    data: TemplateLinkUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _get_active_template(db, template_id)

    link = (
        db.query(MesTemplateLink)
        .options(joinedload(MesTemplateLink.child_template))
        .filter(
            MesTemplateLink.id == link_id,
            MesTemplateLink.parent_template_id == template_id,
        )
        .first()
    )
    if not link:
        raise HTTPException(status_code=404, detail="Template link not found")

    if data.is_active is True:
        child = link.child_template
        if (
            child is None
            or child.deleted_at is not None
            or not child.is_active
        ):
            raise HTTPException(status_code=400, detail="Linked template is unavailable")

        if _template_link_reaches(
            db,
            child.id,
            template_id,
            exclude_link_id=link.id,
        ):
            raise HTTPException(
                status_code=400,
                detail="Template link would create a circular dependency",
            )

    if data.required_quantity is not None:
        link.required_quantity = float(data.required_quantity)
    if data.sort_order is not None:
        link.sort_order = data.sort_order
    if data.is_active is not None:
        link.is_active = data.is_active

    link.updated_at = datetime.utcnow()
    log_action(
        db, user.username, "update", "mes_template_link",
        link.id, f"parent template {template_id}",
    )
    db.commit()
    db.refresh(link)
    return _serialize_template_link(link)


@router.delete("/templates/{template_id}/links/{link_id}")
def deactivate_template_link(
    template_id: int,
    link_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _get_active_template(db, template_id)

    link = (
        db.query(MesTemplateLink)
        .filter(
            MesTemplateLink.id == link_id,
            MesTemplateLink.parent_template_id == template_id,
        )
        .first()
    )
    if not link:
        raise HTTPException(status_code=404, detail="Template link not found")

    link_id_for_log = link.id
    child_id_for_log = link.child_template_id

    log_action(
        db, user.username, "delete", "mes_template_link",
        link_id_for_log,
        f"parent template {template_id}; child template {child_id_for_log}",
    )
    db.delete(link)
    db.commit()
    return {"message": "Template link permanently removed"}



@router.post("/templates")
def create_template(
    data: TemplateCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    code = _normalize_template_code(data.code) if data.code else _next_template_code(db)
    name = (data.name or "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="Template code required")
    if not name:
        raise HTTPException(status_code=400, detail="Template name required")
    _validate_category(db, data.category_id)

    existing = (
        db.query(MesProductTemplate)
        .filter(
            MesProductTemplate.code == code,
            MesProductTemplate.deleted_at.is_(None),
        )
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="Template code already exists")

    template = MesProductTemplate(
        code=code,
        name=name,
        category_id=data.category_id,
        description=data.description or "",
        length_mm=data.length_mm,
        width_mm=data.width_mm,
        height_mm=data.height_mm,
        weight_kg=data.weight_kg,
        image_url=data.image_url,
        qr_prefix=(data.qr_prefix or "").strip() or None,
        is_active=bool(data.is_active),
        created_by=user.username,
    )
    db.add(template)
    log_action(db, user.username, "create", "mes_template", details=code)
    db.commit()
    db.refresh(template)
    return serialize_template(_get_active_template(db, template.id))


@router.put("/templates/{template_id}")
def update_template(
    template_id: int,
    data: TemplateUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    template = _get_active_template(db, template_id)

    if data.code is not None:
        code = _normalize_template_code(data.code)
        if not code:
            raise HTTPException(status_code=400, detail="Template code required")
        clash = (
            db.query(MesProductTemplate)
            .filter(
                MesProductTemplate.code == code,
                MesProductTemplate.id != template_id,
                MesProductTemplate.deleted_at.is_(None),
            )
            .first()
        )
        if clash:
            raise HTTPException(status_code=400, detail="Template code already exists")
        template.code = code

    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Template name required")
        template.name = name
    if data.category_id is not None:
        _validate_category(db, data.category_id)
        template.category_id = data.category_id
    if data.description is not None:
        template.description = data.description
    if data.length_mm is not None:
        template.length_mm = data.length_mm
    if data.width_mm is not None:
        template.width_mm = data.width_mm
    if data.height_mm is not None:
        template.height_mm = data.height_mm
    if data.weight_kg is not None:
        template.weight_kg = data.weight_kg
    if data.image_url is not None:
        template.image_url = data.image_url or None
    if data.qr_prefix is not None:
        template.qr_prefix = data.qr_prefix.strip() or None
    if data.is_active is not None:
        template.is_active = bool(data.is_active)

    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "update", "mes_template", template_id, template.code)
    db.commit()
    return serialize_template(_get_active_template(db, template_id))


@router.delete("/templates/{template_id}")
def delete_template(
    template_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_delete")
    template = _get_active_template(db, template_id)
    template.is_active = False
    template.deleted_at = datetime.utcnow()
    log_action(db, user.username, "delete", "mes_template", template_id, template.code)
    db.commit()
    return {"message": "Template deactivated"}


@router.post("/templates/{template_id}/duplicate")
def duplicate_template_endpoint(
    template_id: int,
    data: TemplateDuplicate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    try:
        copy = duplicate_template(db, template_id, data.code, user.username)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_action(
        db,
        user.username,
        "duplicate",
        "mes_template",
        copy.id,
        f"from {template_id} -> {copy.code}",
    )
    db.commit()
    return serialize_template(_get_active_template(db, copy.id))


@router.get("/templates/{template_id}/images")
def get_template_images(
    template_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_view")
    template = _get_active_template(db, template_id)
    rows = (
        db.query(MesTemplateImage)
        .filter(MesTemplateImage.template_id == template.id)
        .order_by(MesTemplateImage.sort_order, MesTemplateImage.id)
        .all()
    )
    return {"images": [
        {
            "id": row.id,
            "image_url": row.image_url,
            "original_name": row.original_name or "",
            "sort_order": row.sort_order,
            "is_primary": bool(row.is_primary),
            "zoom": float(row.zoom or 1.0),
        }
        for row in rows
    ]}


@router.post("/templates/{template_id}/images")
async def upload_template_images(
    template_id: int,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    template = _get_active_template(db, template_id)
    if not files:
        raise HTTPException(status_code=400, detail="Rasm tanlanmagan")

    current_count = db.query(MesTemplateImage).filter(
        MesTemplateImage.template_id == template.id
    ).count()
    created = []

    try:
        for upload in files:
            content = await upload.read()
            if not content:
                continue
            if len(content) > MAX_TEMPLATE_IMAGE_SIZE:
                raise HTTPException(
                    status_code=400,
                    detail=f"{upload.filename}: rasm hajmi 5 MB dan oshmasin",
                )
            saved = save_template_image(content, upload.filename)
            row = MesTemplateImage(
                template_id=template.id,
                image_url=saved["url"],
                original_name=upload.filename or saved["original_filename"],
                sort_order=current_count + len(created),
                is_primary=(not template.image_url and current_count == 0 and not created),
                created_by=user.username,
            )
            db.add(row)
            created.append(row)

        if not created:
            raise HTTPException(status_code=400, detail="Yaroqli rasm topilmadi")

        db.flush()
        if not template.image_url:
            primary = next((r for r in created if r.is_primary), created[0])
            primary.is_primary = True
            template.image_url = primary.image_url

        template.updated_at = datetime.utcnow()
        log_action(
            db, user.username, "upload", "mes_template_images",
            template.id, f"{len(created)} ta rasm",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return get_template_images(template_id, db, user)


@router.put("/templates/{template_id}/images/{image_id}/zoom")
def update_template_image_zoom(
    template_id: int,
    image_id: int,
    payload: TemplateImageZoomUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    template = _get_active_template(db, template_id)
    row = db.query(MesTemplateImage).filter(
        MesTemplateImage.id == image_id,
        MesTemplateImage.template_id == template.id,
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Rasm topilmadi")

    row.zoom = payload.zoom
    template.updated_at = datetime.utcnow()
    log_action(
        db, user.username, "update_zoom", "mes_template_image",
        image_id, f"{payload.zoom:.2f}",
    )
    db.commit()
    return {"id": row.id, "zoom": float(row.zoom)}


@router.put("/templates/{template_id}/images/{image_id}/primary")
def set_template_primary_image(
    template_id: int,
    image_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    template = _get_active_template(db, template_id)
    rows = db.query(MesTemplateImage).filter(
        MesTemplateImage.template_id == template.id
    ).all()
    selected = next((r for r in rows if r.id == image_id), None)
    if selected is None:
        raise HTTPException(status_code=404, detail="Rasm topilmadi")

    for row in rows:
        row.is_primary = row.id == image_id

    template.image_url = selected.image_url
    template.updated_at = datetime.utcnow()
    log_action(
        db, user.username, "set_primary", "mes_template_image",
        image_id, template.code,
    )
    db.commit()
    return get_template_images(template_id, db, user)


@router.delete("/templates/{template_id}/images/{image_id}")
def delete_template_image(
    template_id: int,
    image_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    template = _get_active_template(db, template_id)
    row = db.query(MesTemplateImage).filter(
        MesTemplateImage.id == image_id,
        MesTemplateImage.template_id == template.id,
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Rasm topilmadi")

    was_primary = bool(row.is_primary) or template.image_url == row.image_url
    db.delete(row)
    db.flush()

    remaining = (
        db.query(MesTemplateImage)
        .filter(MesTemplateImage.template_id == template.id)
        .order_by(MesTemplateImage.sort_order, MesTemplateImage.id)
        .all()
    )
    if was_primary:
        for item in remaining:
            item.is_primary = False
        if remaining:
            remaining[0].is_primary = True
            template.image_url = remaining[0].image_url
        else:
            template.image_url = None

    template.updated_at = datetime.utcnow()
    log_action(
        db, user.username, "delete", "mes_template_image",
        image_id, template.code,
    )
    db.commit()
    return get_template_images(template_id, db, user)


@router.post("/templates/{template_id}/image")
async def upload_template_image(
    template_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    file: UploadFile = File(...),
):
    _require(db, user, "mes_edit")
    template = _get_active_template(db, template_id)
    content = await file.read()
    if len(content) > MAX_TEMPLATE_IMAGE_SIZE:
        raise HTTPException(status_code=400, detail="Image too large (max 5MB)")
    try:
        saved = save_template_image(content, file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    template.image_url = saved["url"]
    existing = db.query(MesTemplateImage).filter(
        MesTemplateImage.template_id == template.id
    ).all()
    for item in existing:
        item.is_primary = False
    db.add(MesTemplateImage(
        template_id=template.id,
        image_url=saved["url"],
        original_name=file.filename or saved["original_filename"],
        sort_order=len(existing),
        is_primary=True,
        created_by=user.username,
    ))
    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "upload", "mes_template_image", template_id, template.code)
    db.commit()
    return serialize_template(_get_active_template(db, template_id))


# ---------------------------------------------------------------------------
# YIGISH TEMPLATE DETAILS
# ---------------------------------------------------------------------------

@router.get("/templates/{template_id}/yigish")
def get_template_yigish(
    template_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_view")
    template = _get_active_template(db, template_id)
    return serialize_yigish(template)


@router.post("/templates/{template_id}/yigish")
def add_template_yigish_line(
    template_id: int,
    data: YigishLineCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _get_active_template(db, template_id)

    allowed_types = {"part", "material", "accessory"}
    allowed_usage = {
        "standard",
        "laminate_list",
        "laminate_cut",
        "plywood_list",
        "plywood_cut",
        "metal",
        "other",
    }

    item_type = (
        data.item_type
        or ("part" if data.part_id else "material" if data.material_id else "accessory")
    ).strip().lower()
    usage_type = (data.usage_type or "standard").strip().lower()

    if item_type not in allowed_types:
        raise HTTPException(status_code=400, detail="Invalid item_type")
    if usage_type not in allowed_usage:
        raise HTTPException(status_code=400, detail="Invalid usage_type")

    usage_item_types = {
        "laminate_list": "material",
        "plywood_list": "material",
        "metal": "material",
        "other": "material",
        "laminate_cut": "part",
        "plywood_cut": "part",
    }
    expected_type = usage_item_types.get(usage_type)
    if expected_type and item_type != expected_type:
        raise HTTPException(
            status_code=400,
            detail=f"{usage_type} faqat {expected_type} turidagi pozitsiyaga qo'llanadi",
        )

    if usage_type == "laminate_cut" and not all(
        value is not None and float(value) > 0
        for value in (data.length_mm, data.width_mm, data.thickness_mm)
    ):
        raise HTTPException(
            status_code=400,
            detail="Laminat detali uchun uzunlik, eni va qalinligi kiritilishi shart",
        )

    part = None
    material = None

    try:
        validate_required_quantity(data.required_quantity)

        if item_type == "part":
            if not data.part_id or data.material_id:
                raise ValueError("Detal uchun faqat part_id yuborilishi kerak")
            part = get_active_yigish_part(db, data.part_id)

        elif item_type == "material":
            if not data.material_id or data.part_id:
                raise ValueError("Material uchun faqat material_id yuborilishi kerak")
            material = get_active_yigish_material(db, data.material_id)

        else:
            if data.part_id or data.material_id:
                raise ValueError("Aksessuar part_id yoki material_id bilan bog'lanmaydi")
            if not (data.custom_name or "").strip():
                raise ValueError("Aksessuar nomi kiritilishi shart")

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    existing = None
    if part is not None:
        existing = (
            db.query(MesYigishLine)
            .filter(
                MesYigishLine.template_id == template_id,
                MesYigishLine.part_id == part.id,
            )
            .first()
        )
    elif material is not None:
        existing = (
            db.query(MesYigishLine)
            .filter(
                MesYigishLine.template_id == template_id,
                MesYigishLine.material_id == material.id,
            )
            .first()
        )

    if existing and existing.is_active and existing.deleted_at is None:
        item_name = material.name if material else part.name
        raise HTTPException(
            status_code=400,
            detail=f"{item_name} already in Yig‘ish details",
        )

    if existing:
        line = existing
        line.is_active = True
        line.deleted_at = None
    else:
        line = MesYigishLine(
            template_id=template_id,
            part_id=part.id if part else None,
            material_id=material.id if material else None,
        )
        db.add(line)

    line.item_type = item_type
    line.usage_type = usage_type
    if usage_type == "laminate_cut":
        line.length_mm = float(data.length_mm)
        line.width_mm = float(data.width_mm)
        line.thickness_mm = float(data.thickness_mm)
    else:
        line.length_mm = None
        line.width_mm = None
        line.thickness_mm = None
    line.custom_code = (data.custom_code or "").strip() or None
    line.custom_name = (data.custom_name or "").strip() or None
    line.required_quantity = float(data.required_quantity)
    line.unit = (
        (part.unit if part else None)
        or (material.unit if material else None)
        or (data.unit or "dona").strip()
    )
    line.notes = data.notes or ""
    line.sort_order = (
        int(data.sort_order)
        if data.sort_order is not None
        else next_yigish_sort_order(db, template_id)
    )

    db.flush()
    log_action(
        db,
        user.username,
        "create",
        "mes_yigish_line",
        line.id,
        f"template {template_id}; type {item_type}; usage {usage_type}",
    )

    db.commit()
    db.refresh(line)

    line = find_yigish_line(db, template_id, line.id) or line
    if line.part is None and part is not None:
        line.part = part
    if line.material is None and material is not None:
        line.material = material

    return serialize_yigish_line(line)


@router.post("/templates/{template_id}/yigish/{line_id}/accessories")
def add_yigish_accessory(
    template_id: int,
    line_id: int,
    data: YigishAccessoryCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _get_active_template(db, template_id)

    line = find_yigish_line(db, template_id, line_id)
    if not line:
        raise HTTPException(status_code=404, detail="Yig‘ish line not found")

    try:
        material = get_active_yigish_material(db, data.material_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    accessory = (
        db.query(MesYigishAccessory)
        .filter(
            MesYigishAccessory.yigish_line_id == line.id,
            MesYigishAccessory.material_id == material.id,
        )
        .first()
    )

    if accessory and accessory.is_active:
        raise HTTPException(
            status_code=409,
            detail="Bu material detalga avval biriktirilgan",
        )

    unit = (data.unit or material.unit or "dona").strip()
    if not unit:
        raise HTTPException(status_code=400, detail="O‘lchov birligi bo‘sh bo‘lmasligi kerak")

    if accessory:
        accessory.quantity_per_detail = float(data.quantity_per_detail)
        accessory.unit = unit
        accessory.sort_order = (
            data.sort_order if data.sort_order is not None
            else accessory.sort_order
        )
        accessory.is_active = True
    else:
        accessory = MesYigishAccessory(
            yigish_line_id=line.id,
            material_id=material.id,
            quantity_per_detail=float(data.quantity_per_detail),
            unit=unit,
            sort_order=data.sort_order or 0,
            is_active=True,
        )
        db.add(accessory)

    log_action(
        db, user.username, "add", "mes_yigish_accessory",
        line.id, f"material_id={material.id}",
    )
    db.commit()

    line = find_yigish_line(db, template_id, line_id)
    return serialize_yigish_line(line)


@router.put("/templates/{template_id}/yigish/{line_id}/accessories/{accessory_id}")
def update_yigish_accessory(
    template_id: int,
    line_id: int,
    accessory_id: int,
    data: YigishAccessoryUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _get_active_template(db, template_id)

    line = find_yigish_line(db, template_id, line_id)
    if not line:
        raise HTTPException(status_code=404, detail="Yig‘ish line not found")

    accessory = (
        db.query(MesYigishAccessory)
        .filter(
            MesYigishAccessory.id == accessory_id,
            MesYigishAccessory.yigish_line_id == line.id,
        )
        .first()
    )
    if not accessory:
        raise HTTPException(status_code=404, detail="Accessory not found")

    changes = data.dict(exclude_unset=True)
    if "quantity_per_detail" in changes:
        accessory.quantity_per_detail = float(changes["quantity_per_detail"])

    if "unit" in changes:
        unit = (changes["unit"] or "").strip()
        if not unit:
            raise HTTPException(status_code=400, detail="O‘lchov birligi bo‘sh bo‘lmasligi kerak")
        accessory.unit = unit

    if "sort_order" in changes and changes["sort_order"] is not None:
        accessory.sort_order = changes["sort_order"]

    if "is_active" in changes and changes["is_active"] is not None:
        accessory.is_active = changes["is_active"]

    log_action(
        db, user.username, "update", "mes_yigish_accessory",
        accessory.id, f"line_id={line.id}",
    )
    db.commit()

    line = find_yigish_line(db, template_id, line_id)
    return serialize_yigish_line(line)


@router.delete("/templates/{template_id}/yigish/{line_id}/accessories/{accessory_id}")
def delete_yigish_accessory(
    template_id: int,
    line_id: int,
    accessory_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _get_active_template(db, template_id)

    line = find_yigish_line(db, template_id, line_id)
    if not line:
        raise HTTPException(status_code=404, detail="Yig‘ish line not found")

    accessory = (
        db.query(MesYigishAccessory)
        .filter(
            MesYigishAccessory.id == accessory_id,
            MesYigishAccessory.yigish_line_id == line.id,
        )
        .first()
    )
    if not accessory:
        raise HTTPException(status_code=404, detail="Accessory not found")

    accessory.is_active = False
    log_action(
        db, user.username, "delete", "mes_yigish_accessory",
        accessory.id, f"line_id={line.id}",
    )
    db.commit()

    line = find_yigish_line(db, template_id, line_id)
    return serialize_yigish_line(line)


@router.put("/templates/{template_id}/yigish/reorder")
def reorder_template_yigish(
    template_id: int,
    data: YigishReorder,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _get_active_template(db, template_id)

    if not data.lines:
        raise HTTPException(status_code=400, detail="No lines to reorder")

    line_ids = [item.id for item in data.lines]

    if len(line_ids) != len(set(line_ids)):
        raise HTTPException(status_code=400, detail="Duplicate Yig‘ish line ids")

    rows = (
        db.query(MesYigishLine)
        .filter(
            MesYigishLine.template_id == template_id,
            MesYigishLine.id.in_(line_ids),
            MesYigishLine.is_active.is_(True),
            MesYigishLine.deleted_at.is_(None),
        )
        .all()
    )

    if len(rows) != len(line_ids):
        raise HTTPException(status_code=400, detail="Invalid Yig‘ish line ids")

    order_map = {
        item.id: item.sort_order
        for item in data.lines
    }

    for row in rows:
        row.sort_order = order_map[row.id]

    log_action(
        db,
        user.username,
        "reorder",
        "mes_yigish",
        template_id,
    )

    db.commit()

    template = _get_active_template(db, template_id)
    return serialize_yigish(template)


@router.put("/templates/{template_id}/yigish/{line_id}")
def update_template_yigish_line(
    template_id: int,
    line_id: int,
    data: YigishLineUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _get_active_template(db, template_id)

    line = find_yigish_line(db, template_id, line_id)
    if not line:
        raise HTTPException(status_code=404, detail="Yig‘ish line not found")

    allowed_usage = {
        "standard",
        "laminate_list",
        "laminate_cut",
        "plywood_list",
        "plywood_cut",
        "metal",
        "other",
    }
    usage_item_types = {
        "laminate_list": "material",
        "plywood_list": "material",
        "metal": "material",
        "other": "material",
        "laminate_cut": "part",
        "plywood_cut": "part",
    }

    current_item_type = (
        (line.item_type or "").strip().lower()
        or ("part" if line.part_id is not None else
            "material" if line.material_id is not None else "accessory")
    )
    effective_usage_type = (
        (data.usage_type or line.usage_type or "standard").strip().lower()
    )
    if effective_usage_type not in allowed_usage:
        raise HTTPException(status_code=400, detail="Invalid usage_type")

    expected_type = usage_item_types.get(effective_usage_type)
    if expected_type and current_item_type != expected_type:
        raise HTTPException(
            status_code=400,
            detail=f"{effective_usage_type} faqat {expected_type} turidagi pozitsiyaga qo'llanadi",
        )

    effective_length = data.length_mm if data.length_mm is not None else line.length_mm
    effective_width = data.width_mm if data.width_mm is not None else line.width_mm
    effective_thickness = data.thickness_mm if data.thickness_mm is not None else line.thickness_mm
    if effective_usage_type == "laminate_cut" and not all(
        value is not None and float(value) > 0
        for value in (effective_length, effective_width, effective_thickness)
    ):
        raise HTTPException(
            status_code=400,
            detail="Laminat detali uchun uzunlik, eni va qalinligi kiritilishi shart",
        )

    if data.required_quantity is not None:
        try:
            validate_required_quantity(data.required_quantity)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        line.required_quantity = float(data.required_quantity)

    if data.usage_type is not None:
        usage_type = data.usage_type.strip().lower()
        if usage_type not in allowed_usage:
            raise HTTPException(status_code=400, detail="Invalid usage_type")
        line.usage_type = usage_type
    if effective_usage_type == "laminate_cut":
        line.length_mm = float(effective_length)
        line.width_mm = float(effective_width)
        line.thickness_mm = float(effective_thickness)
    else:
        line.length_mm = None
        line.width_mm = None
        line.thickness_mm = None

    if data.custom_code is not None:
        line.custom_code = data.custom_code.strip() or None

    if data.custom_name is not None:
        custom_name = data.custom_name.strip()
        if (line.item_type or "") == "accessory" and not custom_name:
            raise HTTPException(status_code=400, detail="Aksessuar nomi bo'sh bo'lishi mumkin emas")
        line.custom_name = custom_name or None

    if data.unit is not None:
        unit = data.unit.strip()
        if not unit:
            raise HTTPException(status_code=400, detail="O'lchov birligi bo'sh bo'lishi mumkin emas")
        if (line.item_type or "") == "accessory":
            line.unit = unit

    if data.notes is not None:
        line.notes = data.notes

    if data.sort_order is not None:
        line.sort_order = int(data.sort_order)

    log_action(
        db,
        user.username,
        "update",
        "mes_yigish_line",
        line_id,
        str(template_id),
    )

    db.commit()
    db.refresh(line)
    line = find_yigish_line(db, template_id, line_id) or line
    return serialize_yigish_line(line)


@router.delete("/templates/{template_id}/yigish/{line_id}")
def delete_template_yigish_line(
    template_id: int,
    line_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _get_active_template(db, template_id)

    line = find_yigish_line(db, template_id, line_id)

    if not line:
        raise HTTPException(
            status_code=404,
            detail="Yig‘ish line not found",
        )

    line.is_active = False
    line.deleted_at = datetime.utcnow()

    log_action(
        db,
        user.username,
        "delete",
        "mes_yigish_line",
        line_id,
        str(template_id),
    )

    db.commit()

    return {"message": "Yig‘ish line removed"}




@router.get("/templates/{template_id}/dispatch")
def get_template_dispatch(
    template_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_view")
    template = _get_active_template(db, template_id)
    return serialize_dispatch(template)


@router.post("/templates/{template_id}/dispatch")
def add_template_dispatch_line(
    template_id: int,
    data: DispatchLineCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    template = _get_active_template(db, template_id)

    if (data.part_id is None) == (data.material_id is None):
        raise HTTPException(
            status_code=400,
            detail="Exactly one of part_id or material_id is required",
        )

    try:
        validate_required_quantity(data.required_quantity)
        if data.part_id is not None:
            source = get_active_yigish_part(db, data.part_id)
            filters = (
                MesDispatchLine.template_id == template_id,
                MesDispatchLine.part_id == data.part_id,
            )
        else:
            source = get_active_yigish_material(db, data.material_id)
            filters = (
                MesDispatchLine.template_id == template_id,
                MesDispatchLine.material_id == data.material_id,
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    existing = db.query(MesDispatchLine).filter(*filters).first()
    if existing and existing.is_active and existing.deleted_at is None:
        raise HTTPException(status_code=400, detail="Item already in dispatch contents")

    if existing:
        line = existing
        line.is_active = True
        line.deleted_at = None
    else:
        line = MesDispatchLine(
            template_id=template_id,
            part_id=data.part_id,
            material_id=data.material_id,
        )
        db.add(line)

    line.required_quantity = float(data.required_quantity)
    line.unit = source.unit or "dona"
    line.notes = data.notes or ""
    line.sort_order = (
        data.sort_order
        if data.sort_order is not None
        else next_dispatch_sort_order(db, template_id)
    )

    db.flush()
    log_action(
        db, user.username, "create", "mes_dispatch_line",
        line.id, str(template_id),
    )
    db.commit()
    db.refresh(line)
    return serialize_dispatch_line(line)


@router.put("/templates/{template_id}/dispatch/reorder")
def reorder_template_dispatch(
    template_id: int,
    data: DispatchReorder,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _get_active_template(db, template_id)

    ids = [item.id for item in data.lines]
    if len(ids) != len(set(ids)):
        raise HTTPException(status_code=400, detail="Duplicate dispatch line IDs")

    lines = (
        db.query(MesDispatchLine)
        .filter(
            MesDispatchLine.template_id == template_id,
            MesDispatchLine.id.in_(ids) if ids else False,
            MesDispatchLine.is_active.is_(True),
            MesDispatchLine.deleted_at.is_(None),
        )
        .all()
    )
    if len(lines) != len(ids):
        raise HTTPException(status_code=400, detail="Invalid dispatch line list")

    order_by_id = {item.id: item.sort_order for item in data.lines}
    for line in lines:
        line.sort_order = order_by_id[line.id]

    log_action(
        db, user.username, "reorder", "mes_dispatch_line",
        template_id, str(ids),
    )
    db.commit()
    return serialize_dispatch(_get_active_template(db, template_id))


@router.put("/templates/{template_id}/dispatch/{line_id}")
def update_template_dispatch_line(
    template_id: int,
    line_id: int,
    data: DispatchLineUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _get_active_template(db, template_id)
    line = find_dispatch_line(db, template_id, line_id)

    if not line:
        raise HTTPException(status_code=404, detail="Dispatch line not found")

    if data.required_quantity is not None:
        try:
            validate_required_quantity(data.required_quantity)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        line.required_quantity = float(data.required_quantity)

    if data.notes is not None:
        line.notes = data.notes
    if data.sort_order is not None:
        line.sort_order = data.sort_order

    log_action(
        db, user.username, "update", "mes_dispatch_line",
        line_id, str(template_id),
    )
    db.commit()
    db.refresh(line)
    return serialize_dispatch_line(line)


@router.delete("/templates/{template_id}/dispatch/{line_id}")
def delete_template_dispatch_line(
    template_id: int,
    line_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _get_active_template(db, template_id)
    line = find_dispatch_line(db, template_id, line_id)

    if not line:
        raise HTTPException(status_code=404, detail="Dispatch line not found")

    line.is_active = False
    line.deleted_at = datetime.utcnow()

    log_action(
        db, user.username, "delete", "mes_dispatch_line",
        line_id, str(template_id),
    )
    db.commit()
    return {"message": "Dispatch line removed"}


MAX_BOM_DRAWING_SIZE = 10 * 1024 * 1024


def _load_template_bom(db: Session, template_id: int) -> MesProductTemplate:
    template = _get_active_template(db, template_id)
    return template


@router.get("/templates/{template_id}/bom")
def get_template_bom(
    template_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_view")
    template = _load_template_bom(db, template_id)
    return serialize_bom(template)


@router.post("/templates/{template_id}/bom")
def add_template_bom_line(
    template_id: int,
    data: BomLineCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    template = _load_template_bom(db, template_id)
    try:
        validate_required_quantity(data.required_quantity)
        part = get_active_part(db, data.part_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    existing = (
        db.query(MesBomLine)
        .filter(
            MesBomLine.template_id == template_id,
            MesBomLine.part_id == data.part_id,
        )
        .first()
    )
    if existing:
        if existing.is_active and existing.deleted_at is None:
            raise HTTPException(status_code=400, detail="Part already in BOM")
        existing.is_active = True
        existing.deleted_at = None
        existing.required_quantity = float(data.required_quantity)
        existing.produced_quantity = float(data.produced_quantity or 0)
        existing.accepted_quantity = float(data.accepted_quantity or 0)
        existing.rejected_quantity = float(data.rejected_quantity or 0)
        existing.notes = data.notes or ""
        existing.drawing_url = data.drawing_url or None
        existing.unit = part.unit
        existing.sort_order = (
            data.sort_order if data.sort_order is not None else next_sort_order(db, template_id)
        )
        line = existing
    else:
        line = MesBomLine(
            template_id=template.id,
            part_id=part.id,
            required_quantity=float(data.required_quantity),
            produced_quantity=float(data.produced_quantity or 0),
            accepted_quantity=float(data.accepted_quantity or 0),
            rejected_quantity=float(data.rejected_quantity or 0),
            unit=part.unit,
            notes=data.notes or "",
            drawing_url=data.drawing_url or None,
            sort_order=data.sort_order
            if data.sort_order is not None
            else next_sort_order(db, template_id),
        )
        db.add(line)

    template.updated_at = datetime.utcnow()
    log_action(
        db,
        user.username,
        "create",
        "mes_bom_line",
        template_id,
        f"part {part.part_number}",
    )
    db.commit()
    db.refresh(line)
    line = find_bom_line(db, template_id, line.id) or line
    if line.part is None:
        line.part = part
    return serialize_bom_line(line)


@router.put("/templates/{template_id}/bom/reorder")
def reorder_template_bom(
    template_id: int,
    data: BomReorder,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _load_template_bom(db, template_id)
    if not data.lines:
        raise HTTPException(status_code=400, detail="No lines to reorder")

    line_ids = [item.id for item in data.lines]
    rows = (
        db.query(MesBomLine)
        .filter(
            MesBomLine.template_id == template_id,
            MesBomLine.id.in_(line_ids),
            MesBomLine.is_active.is_(True),
            MesBomLine.deleted_at.is_(None),
        )
        .all()
    )
    if len(rows) != len(line_ids):
        raise HTTPException(status_code=400, detail="Invalid BOM line ids")

    order_map = {item.id: item.sort_order for item in data.lines}
    for row in rows:
        row.sort_order = order_map[row.id]

    log_action(db, user.username, "reorder", "mes_bom", template_id)
    db.commit()
    return serialize_bom(_get_active_template(db, template_id))


@router.put("/templates/{template_id}/bom/{line_id}")
def update_template_bom_line(
    template_id: int,
    line_id: int,
    data: BomLineUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _load_template_bom(db, template_id)
    line = find_bom_line(db, template_id, line_id)
    if not line:
        raise HTTPException(status_code=404, detail="BOM line not found")

    if data.required_quantity is not None:
        try:
            validate_required_quantity(data.required_quantity)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        line.required_quantity = float(data.required_quantity)
    if data.produced_quantity is not None:
        line.produced_quantity = float(data.produced_quantity)
    if data.accepted_quantity is not None:
        line.accepted_quantity = float(data.accepted_quantity)
    if data.rejected_quantity is not None:
        line.rejected_quantity = float(data.rejected_quantity)
    if data.notes is not None:
        line.notes = data.notes
    if data.drawing_url is not None:
        line.drawing_url = data.drawing_url or None
    if data.sort_order is not None:
        line.sort_order = int(data.sort_order)

    log_action(db, user.username, "update", "mes_bom_line", line_id, str(template_id))
    db.commit()
    db.refresh(line)
    return serialize_bom_line(line)


class LineRouteStepIn(BaseModel):
    stage_id: int
    is_required: bool = True
    estimated_minutes: Optional[int] = Field(None, ge=0)


class LineRouteSave(BaseModel):
    name: str = ""
    steps: list[LineRouteStepIn]


class LineRouteAssign(BaseModel):
    library_id: int


@router.post("/templates/{template_id}/bom/{line_id}/route")
def save_bom_line_route(
    template_id: int,
    line_id: int,
    data: LineRouteSave,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    from services.bom_line_route import BomRouteError, save_line_route
    line = find_bom_line(db, template_id, line_id)
    if not line:
        raise HTTPException(status_code=404, detail="BOM line not found")
    try:
        save_line_route(db, line, data.name, [item.dict() for item in data.steps], user.username)
        db.commit()
    except BomRouteError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    db.refresh(line)
    return serialize_bom_line(line)


@router.post("/templates/{template_id}/bom/{line_id}/route/assign")
def assign_bom_line_route(
    template_id: int,
    line_id: int,
    data: LineRouteAssign,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    from services.bom_line_route import BomRouteError, assign_catalog_route
    line = find_bom_line(db, template_id, line_id)
    if not line:
        raise HTTPException(status_code=404, detail="BOM line not found")
    try:
        assign_catalog_route(db, line, data.library_id, user.username)
        db.commit()
    except BomRouteError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    db.refresh(line)
    return serialize_bom_line(line)


@router.post("/templates/{template_id}/yigish/{line_id}/route")
def save_yigish_line_route(
    template_id: int,
    line_id: int,
    data: LineRouteSave,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    from services.bom_line_route import BomRouteError, save_line_route
    line = find_yigish_line(db, template_id, line_id)
    if not line:
        raise HTTPException(status_code=404, detail="Yigish line not found")
    try:
        save_line_route(db, line, data.name, [item.dict() for item in data.steps], user.username)
        db.commit()
    except BomRouteError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    db.refresh(line)
    return serialize_yigish_line(line)


@router.post("/templates/{template_id}/yigish/{line_id}/route/assign")
def assign_yigish_line_route(
    template_id: int,
    line_id: int,
    data: LineRouteAssign,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    from services.bom_line_route import BomRouteError, assign_catalog_route
    line = find_yigish_line(db, template_id, line_id)
    if not line:
        raise HTTPException(status_code=404, detail="Yigish line not found")
    try:
        assign_catalog_route(db, line, data.library_id, user.username)
        db.commit()
    except BomRouteError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    db.refresh(line)
    return serialize_yigish_line(line)


@router.delete("/templates/{template_id}/bom/{line_id}")
def delete_template_bom_line(
    template_id: int,
    line_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_edit")
    _load_template_bom(db, template_id)
    line = find_bom_line(db, template_id, line_id)
    if not line:
        raise HTTPException(status_code=404, detail="BOM line not found")

    line.is_active = False
    line.deleted_at = datetime.utcnow()
    log_action(db, user.username, "delete", "mes_bom_line", line_id, str(template_id))
    db.commit()
    return {"message": "BOM line removed"}


@router.post("/templates/{template_id}/bom/{line_id}/drawing")
async def upload_bom_line_drawing(
    template_id: int,
    line_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    file: UploadFile = File(...),
):
    _require(db, user, "mes_edit")
    _load_template_bom(db, template_id)
    line = find_bom_line(db, template_id, line_id)
    if not line:
        raise HTTPException(status_code=404, detail="BOM line not found")

    content = await file.read()
    if len(content) > MAX_BOM_DRAWING_SIZE:
        raise HTTPException(status_code=400, detail="Drawing too large (max 10MB)")
    try:
        saved = save_bom_drawing(content, file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    line.drawing_url = saved["url"]
    log_action(db, user.username, "upload", "mes_bom_drawing", line_id, str(template_id))
    db.commit()
    db.refresh(line)
    return serialize_bom_line(line)


def _serialize_stage(stage: MesProductionStage) -> dict:
    return {
        "id": stage.id,
        "name": stage.name,
        "department": stage.department or "Admin",
        "sort_order": stage.sort_order,
        "color": stage.color,
        "is_active": bool(stage.is_active),
        "is_system": bool(stage.is_system),
        "created_at": stage.created_at,
    }


def _get_active_stage(db: Session, stage_id: int) -> MesProductionStage:
    stage = (
        db.query(MesProductionStage)
        .filter(
            MesProductionStage.id == stage_id,
            MesProductionStage.is_active.is_(True),
        )
        .first()
    )
    if not stage:
        raise HTTPException(status_code=404, detail="Stage not found")
    return stage


@router.get("/stages")
def list_stages(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    include_inactive: bool = Query(False),
):
    _require(db, user, "mes_view")
    query = db.query(MesProductionStage).order_by(
        MesProductionStage.sort_order, MesProductionStage.name
    )
    if not include_inactive:
        query = query.filter(MesProductionStage.is_active.is_(True))
    stages = query.all()
    return {"stages": [_serialize_stage(s) for s in stages]}


@router.post("/stages")
def create_stage(
    data: StageCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Stage name required")
    existing = (
        db.query(MesProductionStage)
        .filter(MesProductionStage.name == name, MesProductionStage.is_active.is_(True))
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="Stage name already exists")

    stage = MesProductionStage(
        name=name,
        department=(data.department or "Admin").strip() or "Admin",
        color=data.color,
        sort_order=data.sort_order,
        is_system=False,
        is_active=True,
    )
    db.add(stage)
    log_action(db, user.username, "create", "mes_stage", details=name)
    db.commit()
    db.refresh(stage)
    return _serialize_stage(stage)


@router.put("/stages/{stage_id}")
def update_stage(
    stage_id: int,
    data: StageUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    stage = db.query(MesProductionStage).filter(MesProductionStage.id == stage_id).first()
    if not stage:
        raise HTTPException(status_code=404, detail="Stage not found")

    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Stage name required")
        clash = (
            db.query(MesProductionStage)
            .filter(
                MesProductionStage.name == name,
                MesProductionStage.id != stage_id,
                MesProductionStage.is_active.is_(True),
            )
            .first()
        )
        if clash:
            raise HTTPException(status_code=400, detail="Stage name already exists")
        stage.name = name
    if data.department is not None:
        stage.department = data.department.strip() or stage.department
    if data.color is not None:
        stage.color = data.color or None
    if data.sort_order is not None:
        stage.sort_order = data.sort_order
    if data.is_active is not None:
        stage.is_active = bool(data.is_active)

    log_action(db, user.username, "update", "mes_stage", stage_id, stage.name)
    db.commit()
    db.refresh(stage)
    return _serialize_stage(stage)


@router.delete("/stages/{stage_id}")
def delete_stage(
    stage_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    stage = (
        db.query(MesProductionStage)
        .filter(MesProductionStage.id == stage_id, MesProductionStage.is_active.is_(True))
        .first()
    )
    if not stage:
        raise HTTPException(status_code=404, detail="Stage not found")

    in_use = (
        db.query(MesRouteStep)
        .filter(MesRouteStep.stage_id == stage_id)
        .limit(1)
        .count()
    )
    if in_use:
        raise HTTPException(status_code=400, detail="Stage is used in production routes")

    stage.is_active = False
    log_action(db, user.username, "delete", "mes_stage", stage_id, stage.name)
    db.commit()
    return {"message": "Stage deactivated"}


def _serialize_route_library(item: MesRouteLibrary) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "description": item.description or "",
        "created_by": item.created_by,
        "created_at": item.created_at,
        "steps": [
            {
                "id": step.id,
                "stage_id": step.stage_id,
                "stage_name": step.stage.name if step.stage else None,
                "step_order": step.step_order,
                "department": step.department,
                "responsible_role": step.responsible_role,
                "estimated_minutes": step.estimated_minutes,
                "required_parts_count": int(step.required_parts_count or 0),
                "instructions": step.instructions or "",
                "is_required": bool(step.is_required),
            }
            for step in sorted(item.steps, key=lambda x: (x.step_order, x.id))
        ],
    }


@router.get("/route-library")
def list_route_library(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_view")
    items = (
        db.query(MesRouteLibrary)
        .filter(MesRouteLibrary.is_active.is_(True))
        .order_by(MesRouteLibrary.name.asc(), MesRouteLibrary.id.asc())
        .all()
    )
    return {"items": [_serialize_route_library(item) for item in items]}


@router.post("/route-library/from-template/{template_id}/{route_id}")
def save_route_to_library(
    template_id: int,
    route_id: int,
    data: RouteLibraryCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    _get_active_template(db, template_id)
    source = get_active_route(db, template_id, route_id)
    if not source:
        raise HTTPException(status_code=404, detail="Route not found")

    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Library route name required")
    if len(name) > 160:
        raise HTTPException(status_code=400, detail="Library route name is too long")

    item = MesRouteLibrary(
        name=name,
        description=(data.description or "").strip(),
        created_by=user.username,
        is_active=True,
    )
    db.add(item)
    db.flush()

    for step in active_route_steps(source):
        item.steps.append(MesRouteLibraryStep(
            stage_id=step.stage_id,
            step_order=step.step_order,
            department=step.department,
            responsible_role=step.responsible_role,
            estimated_minutes=step.estimated_minutes,
            required_parts_count=int(step.required_parts_count or 0),
            instructions=step.instructions or "",
            is_required=bool(step.is_required),
        ))

    log_action(db, user.username, "create", "mes_route_library",
               item.id, f"Saved from template {template_id}, route {route_id}")
    db.commit()
    db.refresh(item)
    return _serialize_route_library(item)


@router.post("/templates/{template_id}/routes/from-library/{library_id}")
def apply_route_from_library(
    template_id: int,
    library_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    template = _get_active_template(db, template_id)
    item = (
        db.query(MesRouteLibrary)
        .filter(
            MesRouteLibrary.id == library_id,
            MesRouteLibrary.is_active.is_(True),
        )
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Route library item not found")
    if not item.steps:
        raise HTTPException(status_code=400, detail="Library route has no steps")

    steps = sorted(item.steps, key=lambda x: (x.step_order, x.id))
    for step in steps:
        stage = db.query(MesProductionStage).filter(
            MesProductionStage.id == step.stage_id,
            MesProductionStage.is_active.is_(True),
        ).first()
        if not stage:
            raise HTTPException(
                status_code=409,
                detail=f"Library stage {step.stage_id} is no longer active",
            )

    route = MesProductionRoute(
        template_id=template.id,
        name=item.name,
        version=1,
        is_default=not bool(active_routes(template)),
        is_active=True,
        created_by=user.username,
    )
    db.add(route)
    db.flush()

    for step in steps:
        route.steps.append(MesRouteStep(
            stage_id=step.stage_id,
            step_order=step.step_order,
            department=step.department,
            responsible_role=step.responsible_role,
            estimated_minutes=step.estimated_minutes,
            required_parts_count=int(step.required_parts_count or 0),
            completed_parts_count=0,
            instructions=step.instructions or "",
            is_required=bool(step.is_required),
        ))

    if route.is_default:
        set_default_route(db, template, route)

    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "apply", "mes_route_library",
               item.id, f"Applied to template {template_id}; new route {route.id}")
    db.commit()
    route = get_active_route(db, template_id, route.id)
    return serialize_route(route, _get_active_template(db, template_id))


@router.post(
    "/templates/{template_id}/routes/copy-from-template/"
    "{source_template_id}/{source_route_id}"
)
def copy_route_from_another_template(
    template_id: int,
    source_template_id: int,
    source_route_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    target_template = _get_active_template(db, template_id)
    _get_active_template(db, source_template_id)
    source = get_active_route(db, source_template_id, source_route_id)
    if not source:
        raise HTTPException(status_code=404, detail="Source route not found")
    if not active_route_steps(source):
        raise HTTPException(status_code=400, detail="Source route has no steps")

    route = MesProductionRoute(
        template_id=target_template.id,
        name=source.name,
        version=1,
        is_default=not bool(active_routes(target_template)),
        is_active=True,
        created_by=user.username,
    )
    db.add(route)
    db.flush()

    # Copy definition only. Never copy runtime progress or timestamps.
    copy_route_steps(source, route)

    if route.is_default:
        set_default_route(db, target_template, route)

    target_template.updated_at = datetime.utcnow()
    log_action(
        db, user.username, "copy", "mes_route",
        route.id,
        f"Copied from template {source_template_id}, route {source_route_id}",
    )
    db.commit()
    route = get_active_route(db, template_id, route.id)
    return serialize_route(route, _get_active_template(db, template_id))


@router.delete("/route-library/{library_id}")
def deactivate_route_library_item(
    library_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    item = db.query(MesRouteLibrary).filter(
        MesRouteLibrary.id == library_id,
        MesRouteLibrary.is_active.is_(True),
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Route library item not found")

    item.is_active = False
    item.updated_at = datetime.utcnow()
    log_action(db, user.username, "deactivate", "mes_route_library",
               item.id, item.name)
    db.commit()
    return {"message": "Route library item deactivated"}


@router.get("/templates/{template_id}/routes")
def list_template_routes(
    template_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_view")
    template = _get_active_template(db, template_id)
    routes = active_routes(template)
    return {"routes": [serialize_route(route, template) for route in routes]}


@router.get("/templates/{template_id}/routes/{route_id}")
def get_template_route(
    template_id: int,
    route_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_view")
    template = _get_active_template(db, template_id)
    route = get_active_route(db, template_id, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Route not found")
    return serialize_route(route, template)


@router.post("/templates/{template_id}/routes")
def create_template_route(
    template_id: int,
    data: RouteCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    template = _get_active_template(db, template_id)
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Route name required")

    route = MesProductionRoute(
        template_id=template.id,
        name=name,
        version=max(1, int(data.version or 1)),
        is_default=False,
        is_active=True,
        created_by=user.username,
    )
    db.add(route)
    db.flush()

    if data.is_default or not active_routes(template):
        set_default_route(db, template, route)

    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "create", "mes_route", route.id, name)
    db.commit()
    route = get_active_route(db, template_id, route.id)
    return serialize_route(route, _get_active_template(db, template_id))


@router.put("/templates/{template_id}/routes/{route_id}")
def update_template_route(
    template_id: int,
    route_id: int,
    data: RouteUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    template = _get_active_template(db, template_id)
    route = get_active_route(db, template_id, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Route not found")

    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Route name required")
        route.name = name

    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "update", "mes_route", route_id, route.name)
    db.commit()
    return serialize_route(route, template)


@router.delete("/templates/{template_id}/routes/{route_id}")
def delete_template_route(
    template_id: int,
    route_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    template = _get_active_template(db, template_id)
    route = get_active_route(db, template_id, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Route not found")

    route.is_active = False
    route.deleted_at = datetime.utcnow()
    route.is_default = False
    if template.default_route_id == route_id:
        template.default_route_id = None
        remaining = [
            r for r in active_routes(template) if r.id != route_id
        ]
        if remaining:
            set_default_route(db, template, remaining[0])

    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "delete", "mes_route", route_id, route.name)
    db.commit()
    return {"message": "Route deactivated"}


@router.post("/templates/{template_id}/routes/{route_id}/set-default")
def set_template_default_route(
    template_id: int,
    route_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    template = _get_active_template(db, template_id)
    route = get_active_route(db, template_id, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Route not found")

    set_default_route(db, template, route)
    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "set_default", "mes_route", route_id, route.name)
    db.commit()
    return serialize_route(route, template)


@router.post("/templates/{template_id}/routes/{route_id}/new-version")
def create_route_new_version(
    template_id: int,
    route_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    template = _get_active_template(db, template_id)
    source = get_active_route(db, template_id, route_id)
    if not source:
        raise HTTPException(status_code=404, detail="Route not found")

    max_version = (
        db.query(MesProductionRoute.version)
        .filter(
            MesProductionRoute.template_id == template_id,
            MesProductionRoute.name == source.name,
            MesProductionRoute.deleted_at.is_(None),
        )
        .order_by(MesProductionRoute.version.desc())
        .first()
    )
    next_version = (max_version[0] if max_version else source.version) + 1

    route = MesProductionRoute(
        template_id=template.id,
        name=source.name,
        version=next_version,
        is_default=False,
        is_active=True,
        created_by=user.username,
    )
    db.add(route)
    db.flush()
    copy_route_steps(source, route)

    template.updated_at = datetime.utcnow()
    log_action(
        db,
        user.username,
        "version",
        "mes_route",
        route.id,
        f"v{next_version} from {route_id}",
    )
    db.commit()
    route = get_active_route(db, template_id, route.id)
    return serialize_route(route, _get_active_template(db, template_id))


@router.post("/templates/{template_id}/routes/{route_id}/steps")
def add_route_step(
    template_id: int,
    route_id: int,
    data: RouteStepCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    template = _get_active_template(db, template_id)
    route = get_active_route(db, template_id, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Route not found")

    stage = _get_active_stage(db, data.stage_id)
    step = MesRouteStep(
        route_id=route.id,
        stage_id=stage.id,
        step_order=data.step_order
        if data.step_order is not None
        else next_step_order(route),
        department=(data.department or stage.department or "Admin").strip() or None,
        responsible_role=(data.responsible_role or "").strip() or None,
        estimated_minutes=data.estimated_minutes,
        required_parts_count=max(0, int(data.required_parts_count or 0)),
        completed_parts_count=max(0, int(data.completed_parts_count or 0)),
        instructions=data.instructions or "",
        is_required=bool(data.is_required),
    )
    db.add(step)
    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "create", "mes_route_step", route_id, stage.name)
    db.commit()
    db.refresh(step)
    step.stage = stage
    return serialize_route_step(step)


@router.put("/templates/{template_id}/routes/{route_id}/steps/reorder")
def reorder_route_steps(
    template_id: int,
    route_id: int,
    data: RouteStepReorder,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    template = _get_active_template(db, template_id)
    route = get_active_route(db, template_id, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Route not found")
    if not data.steps:
        raise HTTPException(status_code=400, detail="No steps to reorder")

    step_ids = [item.id for item in data.steps]
    rows = (
        db.query(MesRouteStep)
        .filter(MesRouteStep.route_id == route_id, MesRouteStep.id.in_(step_ids))
        .all()
    )
    if len(rows) != len(step_ids):
        raise HTTPException(status_code=400, detail="Invalid step ids")

    order_map = {item.id: item.step_order for item in data.steps}
    for row in rows:
        row.step_order = -row.id
    db.flush()
    for row in rows:
        row.step_order = order_map[row.id]

    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "reorder", "mes_route_steps", route_id)
    db.commit()
    route = get_active_route(db, template_id, route_id)
    return serialize_route(route, template)


@router.put("/templates/{template_id}/routes/{route_id}/steps/{step_id}")
def update_route_step(
    template_id: int,
    route_id: int,
    step_id: int,
    data: RouteStepUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    template = _get_active_template(db, template_id)
    route = get_active_route(db, template_id, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Route not found")

    step = next((s for s in active_route_steps(route) if s.id == step_id), None)
    if not step:
        raise HTTPException(status_code=404, detail="Route step not found")

    if data.stage_id is not None:
        stage = _get_active_stage(db, data.stage_id)
        step.stage_id = stage.id
        step.stage = stage
    if data.department is not None:
        step.department = data.department.strip() or None
    if data.responsible_role is not None:
        step.responsible_role = data.responsible_role.strip() or None
    if data.estimated_minutes is not None:
        step.estimated_minutes = data.estimated_minutes
    if data.required_parts_count is not None:
        step.required_parts_count = max(0, int(data.required_parts_count))
    if data.completed_parts_count is not None:
        step.completed_parts_count = max(0, int(data.completed_parts_count))
    if data.instructions is not None:
        step.instructions = data.instructions
    if data.is_required is not None:
        step.is_required = bool(data.is_required)

    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "update", "mes_route_step", step_id, str(route_id))
    db.commit()
    db.refresh(step)
    return serialize_route_step(step)


@router.delete("/templates/{template_id}/routes/{route_id}/steps/{step_id}")
def delete_route_step(
    template_id: int,
    route_id: int,
    step_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_design(db, user)
    template = _get_active_template(db, template_id)
    route = get_active_route(db, template_id, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Route not found")

    step = db.query(MesRouteStep).filter(
        MesRouteStep.id == step_id, MesRouteStep.route_id == route_id
    ).first()
    if not step:
        raise HTTPException(status_code=404, detail="Route step not found")

    db.delete(step)
    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "delete", "mes_route_step", step_id, str(route_id))
    db.commit()
    return {"message": "Route step removed"}


def _get_active_drawing(
    db: Session, template_id: int, drawing_id: int
) -> MesProductDrawing | None:
    return (
        db.query(MesProductDrawing)
        .filter(
            MesProductDrawing.id == drawing_id,
            MesProductDrawing.template_id == template_id,
            MesProductDrawing.is_active.is_(True),
            MesProductDrawing.deleted_at.is_(None),
        )
        .first()
    )


@router.get("/templates/{template_id}/drawings")
def list_template_drawings(
    template_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_view")
    template = _get_active_template(db, template_id)
    return serialize_drawings(template)


@router.post("/templates/{template_id}/drawings")
async def upload_template_drawing(
    template_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    file: UploadFile = File(...),
    title: str = Query(""),
    revision: str = Query("A"),
    is_primary: bool = Query(False),
):
    _require_drawings_upload(db, user)
    template = _get_active_template(db, template_id)

    content = await file.read()
    try:
        saved = save_drawing_file(content, file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    drawing_title = (title or "").strip() or (file.filename or "Drawing")
    rev = (revision or "A").strip() or "A"

    if is_primary or not active_drawings(template):
        clear_primary_drawings(template)
        is_primary = True

    drawing = MesProductDrawing(
        template_id=template.id,
        title=drawing_title,
        url=saved["url"],
        filename=saved["filename"],
        original_filename=saved["original_filename"],
        content_type=saved["content_type"],
        file_size=saved["file_size"],
        revision=rev,
        is_primary=bool(is_primary),
        uploaded_by=user.username,
    )
    db.add(drawing)
    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "upload", "mes_drawing", template_id, drawing_title)
    db.commit()
    db.refresh(drawing)
    return serialize_drawing(drawing)


@router.put("/templates/{template_id}/drawings/{drawing_id}")
def update_template_drawing(
    template_id: int,
    drawing_id: int,
    data: DrawingUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_drawings_upload(db, user)
    template = _get_active_template(db, template_id)
    drawing = _get_active_drawing(db, template_id, drawing_id)
    if not drawing:
        raise HTTPException(status_code=404, detail="Drawing not found")

    if data.title is not None:
        title = data.title.strip()
        if not title:
            raise HTTPException(status_code=400, detail="Drawing title required")
        drawing.title = title
    if data.revision is not None:
        drawing.revision = data.revision.strip() or drawing.revision
    if data.is_primary is not None:
        if data.is_primary:
            clear_primary_drawings(template)
            drawing.is_primary = True
        else:
            drawing.is_primary = False

    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "update", "mes_drawing", drawing_id, drawing.title)
    db.commit()
    db.refresh(drawing)
    return serialize_drawing(drawing)


@router.post("/templates/{template_id}/drawings/{drawing_id}/set-primary")
def set_primary_drawing(
    template_id: int,
    drawing_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_drawings_upload(db, user)
    template = _get_active_template(db, template_id)
    drawing = _get_active_drawing(db, template_id, drawing_id)
    if not drawing:
        raise HTTPException(status_code=404, detail="Drawing not found")

    clear_primary_drawings(template)
    drawing.is_primary = True
    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "set_primary", "mes_drawing", drawing_id, drawing.title)
    db.commit()
    db.refresh(drawing)
    return serialize_drawing(drawing)


@router.delete("/templates/{template_id}/drawings/{drawing_id}")
def delete_template_drawing(
    template_id: int,
    drawing_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require(db, user, "mes_delete")
    template = _get_active_template(db, template_id)
    drawing = _get_active_drawing(db, template_id, drawing_id)
    if not drawing:
        raise HTTPException(status_code=404, detail="Drawing not found")

    was_primary = drawing.is_primary
    drawing.is_active = False
    drawing.deleted_at = datetime.utcnow()
    drawing.is_primary = False

    if was_primary:
        remaining = [d for d in active_drawings(template) if d.id != drawing_id]
        if remaining:
            remaining[0].is_primary = True

    template.updated_at = datetime.utcnow()
    log_action(db, user.username, "delete", "mes_drawing", drawing_id, drawing.title)
    db.commit()
    return {"message": "Drawing removed"}
