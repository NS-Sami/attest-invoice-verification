from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import auth, documents, exports, fields, health, vendors

api_router = APIRouter()

# Health sits outside the version prefix — orchestrators probe a stable path.
api_router.include_router(health.router)

v1 = APIRouter(prefix="/api/v1")
v1.include_router(auth.router)
v1.include_router(documents.router)
v1.include_router(fields.router)
v1.include_router(vendors.router)
v1.include_router(exports.router)

api_router.include_router(v1)
