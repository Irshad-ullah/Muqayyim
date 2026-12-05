"""
Internal routes for the Core admin panel (Module 10; X-Internal-Key; never proxied by the API Gateway):

  GET /internal/stats/interviews   counts of interviews by status (dashboard "Interviews conducted"); no user data
  GET /internal/llm/status         the interview key profile: today's requests vs the daily limit, this minute vs the
                                   per-minute limit, user-quota refusals today, the limits flags (never a key)
  GET /internal/llm/usage?days=7   per-feature calls, errors, tokens, latency (as AIServices /internal/llm/usage)
"""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from app.config.database import get_database
from app.config.settings import settings
from app.middleware.internal_auth import require_internal_key
from app.services.interview.sessions import SESSIONS
from app.services.llm import client as llm_client
from app.services.llm import key_profiles, limits, usage

router = APIRouter(prefix="/internal", tags=["Internal"], dependencies=[Depends(require_internal_key)])


def _unavailable() -> JSONResponse:
    return JSONResponse(status_code=503, content={"success": False, "code": "DATABASE_UNAVAILABLE", "message": "Database not available"})


@router.get("/stats/interviews")
async def interview_stats():
    db = get_database()
    if db is None:
        return _unavailable()
    by_status = {r["_id"]: r["n"] async for r in db[SESSIONS].aggregate([{"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    return {"success": True, "data": {"total": sum(by_status.values()), "completed": by_status.get("completed", 0),
                                      "inProgress": by_status.get("in_progress", 0), "abandoned": by_status.get("abandoned", 0),
                                      "expired": by_status.get("expired", 0)}}


@router.get("/llm/status")
async def llm_status():
    db = get_database()
    data = {
        **llm_client.get_llm_client().status(),  # booleans and variable NAMES only — never a key
        "limits": {
            "provider": {"rpm": settings.LLM_RPM, "tpm": settings.LLM_TPM, "rpd": settings.LLM_RPD},
            "fraction": settings.LLM_LIMIT_FRACTION,
            "effective": {"rpm": limits.effective(settings.LLM_RPM), "tpm": limits.effective(settings.LLM_TPM),
                          "rpd": limits.effective(settings.LLM_RPD)},
            "user_daily_quota": settings.INTERVIEW_USER_DAILY_QUOTA,
            "daily_limits_enabled": settings.INTERVIEW_LIMITS_ENABLED,  # false also when AI_LIMITS_ENABLED=false
        },
    }
    if db is not None:
        data["today_by_profile"] = {p: await limits.today(db, profile=p) for p in key_profiles.profiles()}
        data["minute_by_profile"] = {p: await limits.this_minute(db, profile=p) for p in key_profiles.profiles()}
        data["user_quota_hits_today"] = await usage.quota_hits_today(db)
    return {"success": True, "data": data}


@router.get("/llm/usage")
async def llm_usage(days: int = Query(7, ge=1, le=365)):
    db = get_database()
    if db is None:
        return _unavailable()
    return {"success": True, "data": await usage.summary(db, days)}
