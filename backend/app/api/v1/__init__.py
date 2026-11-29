from fastapi import APIRouter

from app.api.v1 import health, me, teachers

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(me.router)
api_router.include_router(teachers.router)
