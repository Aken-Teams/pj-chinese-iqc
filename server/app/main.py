from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import Base, engine, SessionLocal
from app.routers import (
    cp_library,
    erp_bom,
    vba_import,
    pat,
    report,
    spec_lookup,
    pj_specs,
    auth,
    audit as audit_router,
    upload,
    vendors,
    review,
    dashboard,
    history,
    specs,
    analytics,
    ai,
    wafer_map,
    rules,
    admin,
    format_wizard,
    template_import,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create tables if they don't exist
    Base.metadata.create_all(bind=engine)

    # Bootstrap the admin account. Vendors are not seeded here: doing so on
    # every start recreated any seeded vendor or template that had been
    # deleted or renamed, which is how `XRW Standard` kept reappearing with
    # no 廠區 on 徐州's vendor list. Vendors and templates are created in the
    # application.
    db = SessionLocal()
    try:
        from app.seed.seed_users import seed_users
        seed_users(db)
    finally:
        db.close()

    # Ensure upload directory exists
    Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)

    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="IQC Wafer CP Review System",
        version="2.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:12041", "http://127.0.0.1:12041"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth.router)
    app.include_router(upload.router)
    app.include_router(vendors.router)
    app.include_router(review.router)
    app.include_router(dashboard.router)
    app.include_router(history.router)
    app.include_router(specs.router)
    app.include_router(analytics.router)
    app.include_router(ai.router)
    app.include_router(wafer_map.router)
    app.include_router(rules.router)
    app.include_router(admin.router)
    app.include_router(audit_router.router)
    app.include_router(format_wizard.router)
    app.include_router(template_import.router)
    app.include_router(erp_bom.router)
    app.include_router(cp_library.router)
    app.include_router(vba_import.router)
    app.include_router(pat.router)
    app.include_router(report.router)
    app.include_router(spec_lookup.router)
    app.include_router(pj_specs.router)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    return app


app = create_app()
