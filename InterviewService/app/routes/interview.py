"""
/api/interview — Module 8 (Mock Interview). Every route needs the JWT (get_current_user) and the current AI consent
(require_ai_consent). Answers arrive as TEXT (typed, or transcribed in the browser); there is no audio upload.

  GET    /status                                 { available } — the AI can be used (LLM on, interview key set)
  GET    /domains                                domains, difficulties, modes, question count, time limit
  POST   /sessions                               { domain, difficulty, mode: text | video } → the interview (questions
                                                 without expected points); one in progress per user; 3 per day
                                                 (Asia/Karachi); a failed generation is not counted
  GET    /sessions                               history (newest first)
  GET    /sessions/{id}                          one interview (owner only)
  DELETE /sessions/{id}
  POST   /sessions/{id}/questions/{idx}/start    starts the question's clock (once)
  POST   /sessions/{id}/answers/{idx}            { text (≤ 3000), source: text | speech, durationSec?, skipped? }
                                                 → the graded answer; LLM failure → 503 (evalStatus "failed", retry
                                                 by posting again)
  POST   /sessions/{id}/complete                 unanswered → skipped; scores + report (409 EVALUATION_PENDING while
                                                 an evaluation has failed); calling again retries a failed report
  POST   /sessions/{id}/abandon
"""

from typing import Literal, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.config import interview as cfg
from app.config.database import get_database
from app.config.settings import settings
from app.middleware.auth import require_ai_consent
from app.services.interview import sessions
from app.services.interview.sessions import InterviewError
from app.services.llm import key_profiles

router = APIRouter(prefix="/api/interview", tags=["Interview"])


class CreateSession(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: Literal[tuple(cfg.DOMAINS)]  # type: ignore[valid-type]
    difficulty: Literal[tuple(cfg.DIFFICULTIES)]  # type: ignore[valid-type]
    mode: Literal[tuple(cfg.MODES)] = "text"  # type: ignore[valid-type]


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field("", max_length=cfg.MAX_ANSWER_CHARS)
    source: Literal["text", "speech"] = "text"
    durationSec: Optional[float] = Field(None, ge=0, le=3600)
    skipped: bool = False


def _error(exc: InterviewError) -> JSONResponse:
    body = {"success": False, "code": exc.code, "message": exc.message}
    if exc.data:
        body["data"] = exc.data
    headers = None
    if exc.retry_after:
        body["retryAfterSeconds"] = int(exc.retry_after)
        headers = {"Retry-After": str(int(exc.retry_after))}
    return JSONResponse(status_code=exc.status, content=body, headers=headers)


def _db():
    db = get_database()
    if db is None:
        raise InterviewError(503, "DATABASE_UNAVAILABLE", "The interview service is temporarily unavailable.")
    return db


async def _run(coro_factory):
    try:
        return {"success": True, "data": await coro_factory(_db())}
    except InterviewError as exc:
        return _error(exc)


@router.get("/status")
async def status(user: dict = Depends(require_ai_consent)):
    ready = settings.LLM_ENABLED and (settings.LLM_PROVIDER == "fake" or bool(key_profiles.api_key(key_profiles.DEFAULT)))
    return {"success": True, "data": {"available": ready}}


@router.get("/domains")
async def domains(user: dict = Depends(require_ai_consent)):
    return {"success": True, "data": {"domains": cfg.DOMAINS, "difficulties": cfg.DIFFICULTIES, "modes": cfg.MODES,
                                      "questionCount": cfg.QUESTION_COUNT, "plan": cfg.category_plan(),
                                      "timeLimitSec": cfg.TIME_LIMIT_SEC, "graceSec": cfg.GRACE_SEC,
                                      "maxPerDay": cfg.MAX_INTERVIEWS_PER_DAY, "maxAnswerChars": cfg.MAX_ANSWER_CHARS}}


@router.post("/sessions", status_code=201)
async def create_session(body: CreateSession, user: dict = Depends(require_ai_consent)):
    return await _run(lambda db: sessions.create(db, user["user_id"], body.domain, body.difficulty, body.mode))


@router.get("/sessions")
async def list_sessions(user: dict = Depends(require_ai_consent)):
    return await _run(lambda db: sessions.list_for(db, user["user_id"]))


@router.get("/sessions/{session_id}")
async def get_session(session_id: str, user: dict = Depends(require_ai_consent)):
    return await _run(lambda db: sessions.get(db, user["user_id"], session_id))


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, user: dict = Depends(require_ai_consent)):
    async def go(db):
        await sessions.delete(db, user["user_id"], session_id)
        return {"deleted": True}
    return await _run(go)


@router.post("/sessions/{session_id}/questions/{idx}/start")
async def start_question(session_id: str, idx: int, user: dict = Depends(require_ai_consent)):
    return await _run(lambda db: sessions.start_question(db, user["user_id"], session_id, idx))


@router.post("/sessions/{session_id}/answers/{idx}")
async def submit_answer(session_id: str, idx: int, body: AnswerIn, user: dict = Depends(require_ai_consent)):
    return await _run(lambda db: sessions.answer(db, user["user_id"], session_id, idx, body.text, body.source,
                                                 body.durationSec, body.skipped))


@router.post("/sessions/{session_id}/complete")
async def complete_session(session_id: str, user: dict = Depends(require_ai_consent)):
    return await _run(lambda db: sessions.complete(db, user["user_id"], session_id))


@router.post("/sessions/{session_id}/abandon")
async def abandon_session(session_id: str, user: dict = Depends(require_ai_consent)):
    return await _run(lambda db: sessions.abandon(db, user["user_id"], session_id))
