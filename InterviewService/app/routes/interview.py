"""
/api/interview — Module 8 (Mock Interview). Phase 1: the skeleton only.

  GET /api/interview/status   signed in + AI consent → whether mock interviews can use the AI (LLM on and the
                              interview key set). No interview features yet.
"""

from fastapi import APIRouter, Depends

from app.config.settings import settings
from app.middleware.auth import require_ai_consent
from app.services.llm import key_profiles

router = APIRouter(prefix="/api/interview", tags=["Interview"])


@router.get("/status")
async def status(user: dict = Depends(require_ai_consent)):
    ready = settings.LLM_ENABLED and (settings.LLM_PROVIDER == "fake" or bool(key_profiles.api_key(key_profiles.DEFAULT)))
    return {"success": True, "data": {"available": ready}}
