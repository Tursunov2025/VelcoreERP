import json
import os
import threading
import time
from contextlib import asynccontextmanager

from config.logging_setup import configure_logging
from config.paths import DATA_ROOT, DB_PATH, LOG_PATH, UPLOAD_PATH, DATABASE_URL, DATABASE_URL_SOURCE
from config.database_guard import (
    DatabaseGuardError,
    get_database_health,
    validate_production_database_at_startup,
)
from config.env_loader import audit_env_loading
from config.production import (
    cors_allow_credentials,
    get_cors_origin_regex,
    log_effective_config,
    mask_database_url,
    parse_cors_origins,
    validate_runtime_config,
)

configure_logging()

import logging

_paths_log = logging.getLogger("azmus.paths")
_paths_log.info(
    "Data paths: DATA_ROOT=%s DB=%s UPLOADS=%s LOGS=%s",
    DATA_ROOT,
    DB_PATH,
    UPLOAD_PATH,
    LOG_PATH,
)

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from database import Base, SessionLocal, backup_sqlite_before_schema_changes, engine, get_db, run_migrations, verify_engine_connection
from models import (
    Expense,
    Income,
    Material,
    Order,
    OrderHistory,
    ShipmentArchive,
    StockMovement,
    User,
    WarehouseItem,
)
from routers import (
    admin_router,
    analytics_router,
    attendance_router,
    auth_router,
    branding_router,
    bom_folder_import_router,
    chat_router,
    crm_router,
    currency_router,
    dashboard_router,
    finance_router,
    hr_router,
    forecast_router,
    gps_router,
    export_shipments_router,
    logistics_router,
    driver_router,
    driver_locations_router,
    super_admin_router,
    llp_router,
    mes_jobs_router,
    mes_lazer_terminal_router,
    mes_probivka_terminal_router,
    mes_sim_kesish_terminal_router,
    mes_kantofka_terminal_router,
    mes_yigish_terminal_router,
    mes_laminat_terminal_router,
    mes_kraska_terminal_router,
    mes_monitor_router,
    mes_qc_terminal_router,
    mes_packaging_terminal_router,
    mes_warehouse_terminal_router,
    mes_dispatch_terminal_router,
    control_center_router,
    mes_brigades_router,
    mes_router,
    mes_svarshik_terminal_router,
    mes_temir_tozalash_terminal_router,
    mes_terminal_project_context_router,
    migration_router,
    mobile_router,
    operators_router,
    platform_admin_router,
    orders_router,
    production_router,
    production_projects_router,
    finished_logistics_router,
    trip_tracking_router,
    shipping_router,
    tasks_router,
    telegram_router,
    traceability_router,
    transport_router,
    printing_router,
    uploads_router,
    users_router,
    warehouse_router,
)
from routers.auth_router import login as jwt_login
from routers.detail_route_router import router as detail_route_router
from routers.materials_router import router as materials_router
from routers.material_inventory_router import router as material_inventory_router
from routers.uploads_router import UPLOAD_DIR as _UPLOAD_DIR
from routers.display_center_router import router as display_center_router
from routers.enterprise_users_router import router as enterprise_users_router
from schemas import LoginRequest
from services.scheduler import start_reminder_scheduler, stop_reminder_scheduler
from services.seed import seed_defaults
from auth.security import is_auth_configured

# Required P4 materials warehouse API paths (must appear in OpenAPI /docs).
_REQUIRED_MATERIALS_PATHS = (
    "/materials/dashboard",
    "/materials/categories",
    "/materials/items",
    "/materials/receipts",
    "/materials/issues",
    "/materials/adjustments",
    "/materials/movements",
)

# Phase 9 traceability API paths (must appear in OpenAPI /docs).
_REQUIRED_TRACEABILITY_PATHS = (
    "/traceability/dashboard",
    "/packages/{label_code}",
    "/track/package/{label_code}",
    "/mes/terminal/dispatch/scan-label",
    "/admin/settings/label-printers",
)

_REQUIRED_PRINTING_PATHS = (
    "/printing/jobs/pending",
    "/printing/detail-jobs/{job_id}/retry",
    "/printing/detail-jobs/{job_id}/failed",
    "/printing/detail-jobs/{job_id}/complete",
    "/printing/detail-jobs/{job_id}/label.png",
    "/printing/detail-jobs/claim",
    "/printing/jobs/{job_id}/label.png",
    "/printing/jobs/{job_id}/start",
    "/printing/jobs/{job_id}/complete",
    "/printing/jobs/{job_id}/failed",
    "/printing/agent/heartbeat",
    "/admin/printing/dashboard",
    "/printing/jobs/{job_id}/retry",
    "/packages/{label_code}/reprint",
)


def _app_paths(app: FastAPI) -> set[str]:
    return {getattr(route, "path", "") for route in app.routes if getattr(route, "path", None)}


def _router_declared_paths(router) -> set[str]:
    prefix = (getattr(router, "prefix", None) or "").rstrip("/")
    paths: set[str] = set()
    for route in getattr(router, "routes", ()):
        sub = getattr(route, "path", None)
        if not sub:
            continue
        if prefix and (sub == prefix or sub.startswith(f"{prefix}/")):
            paths.add(sub)
        elif prefix:
            paths.add(f"{prefix}{sub}" if sub.startswith("/") else f"{prefix}/{sub}")
        else:
            paths.add(sub)
    return paths


def _verify_materials_routes(app: FastAPI) -> None:
    router_paths = _router_declared_paths(materials_router)
    paths = _app_paths(app) | router_paths
    missing = [p for p in _REQUIRED_MATERIALS_PATHS if p not in paths]
    if missing:
        print("sorted(router_paths)", sorted(router_paths))
        print("sorted(paths)", sorted(paths))
        raise RuntimeError(
            "materials_router not registered — missing paths: "
            + ", ".join(missing)
            + f". router.routes={len(materials_router.routes)}"
            + "; ensure app.include_router(materials_router) runs before this check"
        )


def _verify_printing_routes(app: FastAPI) -> None:
    router_paths = _router_declared_paths(printing_router.router) | _router_declared_paths(
        printing_router.admin_router
    )
    paths = _app_paths(app) | router_paths
    missing = [p for p in _REQUIRED_PRINTING_PATHS if p not in paths]
    if missing:
        print("sorted(router_paths)", sorted(router_paths))
        print("sorted(paths)", sorted(paths))
        raise RuntimeError(
            "printing_router not registered — missing paths: "
            + ", ".join(missing)
            + f". router.routes={len(printing_router.router.routes)}"
            + f" admin_router.routes={len(printing_router.admin_router.routes)}"
            + "; ensure app.include_router(printing_router.router) and "
            "app.include_router(printing_router.admin_router) run before this check"
        )


def _verify_traceability_routes(app: FastAPI) -> None:
    router_paths = _router_declared_paths(traceability_router.router) | _router_declared_paths(
        traceability_router.public_router
    )
    paths = _app_paths(app) | router_paths
    missing = [p for p in _REQUIRED_TRACEABILITY_PATHS if p not in paths]
    if missing:
        print("sorted(router_paths)", sorted(router_paths))
        print("sorted(paths)", sorted(paths))
        raise RuntimeError(
            "traceability_router not registered — missing paths: "
            + ", ".join(missing)
            + f". router.routes={len(traceability_router.router.routes)}"
            + f" public_router.routes={len(traceability_router.public_router.routes)}"
            + "; ensure app.include_router(traceability_router.router) and "
            "app.include_router(traceability_router.public_router) run before this check"
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    import logging

    startup_log = logging.getLogger("azmus.main")
    audit_env_loading(startup_log)
    startup_log.info(
        "Startup DATABASE_URL=%s source=%s",
        mask_database_url(DATABASE_URL),
        DATABASE_URL_SOURCE,
    )
    log_effective_config(DATABASE_URL, DATABASE_URL_SOURCE)

    is_prod = os.getenv("ENVIRONMENT", "").lower() in ("production", "prod") or os.getenv(
        "PRODUCTION", ""
    ).lower() in ("1", "true", "yes")
    config_errors = validate_runtime_config()
    if config_errors:
        for err in config_errors:
            if is_prod:
                startup_log.critical("Startup config error: %s", err)
            else:
                startup_log.warning("Startup config warning: %s", err)
        if is_prod:
            startup_log.exception("Startup aborted due to configuration errors")
            raise RuntimeError("Invalid production configuration: " + "; ".join(config_errors))
    elif is_auth_configured():
        startup_log.info("JWT auth configured")
    else:
        startup_log.warning("JWT_SECRET_KEY not set — login disabled until configured")

    materials_paths = sorted(p for p in _app_paths(app) if p.startswith("/materials"))
    startup_log.info(
        "Materials API registered: %s paths (%s)",
        len(materials_paths),
        ", ".join(materials_paths[:6]) + ("..." if len(materials_paths) > 6 else ""),
    )
    trace_paths = sorted(
        p
        for p in _app_paths(app)
        if p.startswith("/traceability")
        or p.startswith("/packages")
        or p.startswith("/track/package")
    )
    startup_log.info(
        "Traceability API registered: %s paths (%s)",
        len(trace_paths),
        ", ".join(trace_paths) if trace_paths else "none",
    )

    try:
        db_stats = validate_production_database_at_startup()
        startup_log.info("validate_production_database_at_startup() OK: %s", db_stats)
    except DatabaseGuardError:
        startup_log.exception("validate_production_database_at_startup() failed")
        raise
    except Exception:
        startup_log.exception("validate_production_database_at_startup() unexpected error")
        raise

    try:
        verify_engine_connection()
        startup_log.info("engine.connect() SELECT 1 succeeded")
    except Exception:
        startup_log.exception("PostgreSQL pre-flight connection check failed")
        raise

    try:
        backup_path = backup_sqlite_before_schema_changes()
        if backup_path:
            startup_log.info("Pre-schema backup ready: %s", backup_path)
        Base.metadata.create_all(bind=engine)
        startup_log.info("Base.metadata.create_all() completed")
    except Exception:
        startup_log.exception("Base.metadata.create_all() failed")
        raise

    try:
        run_migrations()
        startup_log.info("run_migrations() completed")
    except Exception:
        startup_log.exception("run_migrations() failed")
        raise

    db = SessionLocal()
    try:
        seed_defaults(db)
        from services.settings_cache import refresh_settings_cache

        refresh_settings_cache(db)
        startup_log.info("seed_defaults() completed")
    except Exception:
        startup_log.exception("seed_defaults() failed")
        if is_prod:
            raise
    finally:
        db.close()

    try:
        start_reminder_scheduler()
        startup_log.info("scheduler startup completed")
    except Exception:
        startup_log.exception("scheduler startup failed")
        if is_prod:
            raise

    yield
    stop_reminder_scheduler()
    engine.dispose()


_production = os.getenv("ENVIRONMENT", "").lower() in ("production", "prod") or os.getenv(
    "PRODUCTION", ""
).lower() in ("1", "true", "yes")
_enable_api_docs = os.getenv("ENABLE_API_DOCS", "").lower() in ("1", "true", "yes")
_show_docs = (not _production) or _enable_api_docs

app = FastAPI(
    title="Azmus CRM ERP API",
    version="2.0.0",
    lifespan=lifespan,
    docs_url="/docs" if _show_docs else None,
    redoc_url="/redoc" if _show_docs else None,
    openapi_url="/openapi.json" if _show_docs else None,
)

_cors_origins = parse_cors_origins()
_cors_origin_regex = get_cors_origin_regex()

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=_cors_origin_regex,
    allow_credentials=cors_allow_credentials(_cors_origins),
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

_MODULE_API_PREFIXES = [
    ("/display-center", "display_center"), ("/materials", "materials"),
    ("/mes/terminal/qc", "qc"), ("/mes/templates", "technology"), ("/mes", "mes"),
    ("/gps", "gps"), ("/driver", "driver"), ("/llp", "llp"), ("/logistics", "logistics"),
    ("/warehouse", "warehouse"), ("/production", "production"),
    ("/finance", "finance"), ("/invoices", "finance"), ("/orders", "orders"), ("/crm", "crm"),
    ("/chat", "chat"), ("/tasks", "tasks"), ("/analytics", "analytics"),
]


_MODULE_STATE_CACHE = {"expires": 0.0, "states": {}}
_MODULE_STATE_LOCK = threading.Lock()


def _runtime_module_states():
    if time.monotonic() < _MODULE_STATE_CACHE["expires"]:
        return _MODULE_STATE_CACHE["states"]
    with _MODULE_STATE_LOCK:
        if time.monotonic() < _MODULE_STATE_CACHE["expires"]:
            return _MODULE_STATE_CACHE["states"]
        from models import SystemSetting

        db = SessionLocal()
        try:
            row = db.query(SystemSetting).filter(SystemSetting.key == "platform_module_states_runtime").first()
            states = json.loads(row.value) if row and row.value else {}
        except (ValueError, TypeError):
            states = {}
        finally:
            db.close()
        _MODULE_STATE_CACHE["states"] = states
        _MODULE_STATE_CACHE["expires"] = time.monotonic() + 10
        return states


@app.middleware("http")
async def enforce_module_state(request, call_next):
    path = request.url.path
    if path.startswith(("/admin", "/auth", "/branding", "/health", "/uploads")):
        return await call_next(request)
    module_key = next((key for prefix, key in _MODULE_API_PREFIXES if path == prefix or path.startswith(f"{prefix}/")), None)
    if module_key:
        state = _runtime_module_states().get(module_key, "enabled")
        if state != "enabled":
            return JSONResponse(status_code=503 if state == "maintenance" else 404, content={"detail": f"Module {state}"})
    return await call_next(request)

upload_path = str(UPLOAD_PATH)
UPLOAD_PATH.mkdir(parents=True, exist_ok=True)

app.include_router(attendance_router.router)
app.include_router(hr_router.router)
app.include_router(auth_router.router)
app.include_router(users_router.router)
app.include_router(orders_router.router)
app.include_router(warehouse_router.router)
app.include_router(materials_router)
app.include_router(material_inventory_router)
app.include_router(production_router.router)
app.include_router(production_projects_router.router)
app.include_router(detail_route_router)
app.include_router(finished_logistics_router.router)
app.include_router(trip_tracking_router.router)
app.include_router(operators_router.router)
app.include_router(analytics_router.router)
app.include_router(finance_router.router)
app.include_router(export_shipments_router.router)
app.include_router(currency_router.router)
app.include_router(transport_router.router)
app.include_router(crm_router.router)
app.include_router(dashboard_router.router)
app.include_router(forecast_router.router)
app.include_router(gps_router.router)
app.include_router(driver_router.router)
app.include_router(driver_locations_router.router)
app.include_router(super_admin_router.router)
app.include_router(uploads_router.router)
app.include_router(shipping_router.router)
app.include_router(chat_router.router)
app.include_router(tasks_router.router)
app.include_router(telegram_router.router)
app.include_router(branding_router.router)
app.include_router(logistics_router.router)
app.include_router(llp_router.router)
app.include_router(mes_router.router)
app.include_router(bom_folder_import_router.router)
app.include_router(mes_brigades_router.router)
app.include_router(mes_jobs_router.router)
app.include_router(mes_lazer_terminal_router.router)
app.include_router(mes_probivka_terminal_router.router)
app.include_router(mes_sim_kesish_terminal_router.router)
app.include_router(mes_kantofka_terminal_router.router)
app.include_router(mes_yigish_terminal_router.router)
app.include_router(mes_laminat_terminal_router.router)
app.include_router(mes_svarshik_terminal_router.router)
app.include_router(mes_temir_tozalash_terminal_router.router)
app.include_router(mes_terminal_project_context_router.router)
app.include_router(mes_monitor_router.router)
app.include_router(mes_kraska_terminal_router.router)
app.include_router(mes_qc_terminal_router.router)
app.include_router(mes_qc_terminal_router.admin_router)
app.include_router(mes_packaging_terminal_router.router)
app.include_router(mes_warehouse_terminal_router.router)
app.include_router(mes_warehouse_terminal_router.admin_router)
app.include_router(mes_dispatch_terminal_router.router)
app.include_router(control_center_router.router)
app.include_router(migration_router.router)
app.include_router(mobile_router.router)
app.include_router(traceability_router.router)
app.include_router(traceability_router.public_router)
app.include_router(printing_router.router)
app.include_router(printing_router.admin_router)
app.include_router(admin_router.router)
app.include_router(platform_admin_router.router)
app.include_router(enterprise_users_router)
app.include_router(display_center_router)

_verify_materials_routes(app)
_verify_traceability_routes(app)
_verify_printing_routes(app)

# Static file serving MUST be after upload API routes (POST /uploads/file).
app.mount("/uploads", StaticFiles(directory=upload_path), name="uploads")


@app.get("/")
def health_check():
    paths = _app_paths(app)
    materials_paths = sorted(p for p in paths if p.startswith("/materials"))
    mes_paths = sorted(p for p in paths if p.startswith("/mes"))
    db_health = get_database_health()
    return {
        "status": "ok",
        "service": "azmus-crm-erp",
        "version": "2.0.0",
        "auth_configured": is_auth_configured(),
        "data_root": str(DATA_ROOT),
        "database_url": mask_database_url(DATABASE_URL),
        "database_url_source": DATABASE_URL_SOURCE,
        "database": str(DB_PATH),
        **db_health,
        "uploads": str(UPLOAD_PATH),
        "logs": str(LOG_PATH),
        "modules": {
            "materials": {
                "registered": all(p in paths for p in _REQUIRED_MATERIALS_PATHS),
                "path_count": len(materials_paths),
                "paths": materials_paths,
            },
            "mes": {
                "registered": bool(mes_paths),
                "path_count": len(mes_paths),
            },
            "traceability": {
                "registered": all(p in paths for p in _REQUIRED_TRACEABILITY_PATHS),
                "path_count": len(
                    [
                        p
                        for p in paths
                        if p.startswith("/traceability")
                        or p.startswith("/packages")
                        or p.startswith("/track/package")
                        or p == "/mes/terminal/dispatch/scan-label"
                        or p.startswith("/admin/settings/label-printers")
                    ]
                ),
                "paths": sorted(
                    p
                    for p in paths
                    if p in _REQUIRED_TRACEABILITY_PATHS
                    or p.startswith("/packages/{label_code}")
                    or p.startswith("/track/package")
                ),
            },
        },
    }


# Legacy compatibility for older frontends
@app.post("/login")
def legacy_login(data: LoginRequest, db: Session = Depends(get_db)):
    return jwt_login(data, db)
