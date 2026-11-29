from fastapi import APIRouter

from app.api.v1 import (
    admin,
    ai,
    bundles,
    exams,
    health,
    integrations,
    jobs,
    me,
    reports,
    results,
    submissions,
    teachers,
    workspace,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(me.router)
api_router.include_router(teachers.router)
api_router.include_router(exams.router)
api_router.include_router(submissions.router)
api_router.include_router(bundles.router)
api_router.include_router(workspace.router)
api_router.include_router(results.router)
api_router.include_router(jobs.router)
api_router.include_router(ai.router)
api_router.include_router(reports.router)
api_router.include_router(integrations.router)
api_router.include_router(admin.router)
