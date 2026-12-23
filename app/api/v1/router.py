"""API v1 router aggregation."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import auth, documents, evaluations, ingestion_jobs, query

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(auth.router)
api_v1_router.include_router(documents.router)
api_v1_router.include_router(ingestion_jobs.router)
api_v1_router.include_router(query.router)
api_v1_router.include_router(evaluations.router)
