"""
Mock interview sessions (Module 8): interview_db.interview_sessions — creation with limits, lazy expiry, question
start, answers (timing, evaluation, retry), completion (scores + report), abandon, delete, the public view and the
internal summary for Module 9.

expectedPoints are stored with each question and NEVER leave this module through public_view; after an answer is
graded its coveredPoints / missedPoints are shown as feedback. Logs hold ids, lengths, durations and statuses only —
never answer text, transcripts or questions.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ASCENDING, DESCENDING

from app.config import interview as cfg
from app.services.interview import generation, scoring
from app.services.llm.errors import LLMError

logger = logging.getLogger(__name__)
SESSIONS = "interview_sessions"


class InterviewError(Exception):
    """A clean, user-facing error: HTTP status, code, message (+ optional data / Retry-After)."""

    def __init__(self, status: int, code: str, message: str, data: Optional[dict] = None, retry_after: Optional[int] = None):
        super().__init__(message)
        self.status, self.code, self.message, self.data, self.retry_after = status, code, message, data, retry_after


def now() -> datetime:  # tests pin the clock
    return datetime.now(timezone.utc)


async def ensure_indexes(db) -> None:
    await db[SESSIONS].create_index([("userId", ASCENDING), ("createdAt", DESCENDING)])
    await db[SESSIONS].create_index([("userId", ASCENDING), ("status", ASCENDING)])


def karachi_day_start(at: datetime) -> datetime:
    offset = timedelta(hours=cfg.TIMEZONE_OFFSET_HOURS)
    local = at.astimezone(timezone.utc) + offset
    return datetime(local.year, local.month, local.day, tzinfo=timezone.utc) - offset


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


async def expire_stale(db, user_id: str) -> int:
    """Lazy expiry: the user's in_progress interviews older than EXPIRY_HOURS become expired."""
    cutoff = now() - timedelta(hours=cfg.EXPIRY_HOURS)
    result = await db[SESSIONS].update_many({"userId": user_id, "status": "in_progress", "createdAt": {"$lt": cutoff}},
                                            {"$set": {"status": "expired"}})
    return result.modified_count


def _oid(session_id: str) -> ObjectId:
    try:
        return ObjectId(session_id)
    except (InvalidId, TypeError):
        raise InterviewError(404, "INTERVIEW_NOT_FOUND", "Interview not found.")


async def _own(db, user_id: str, session_id: str) -> dict:
    await expire_stale(db, user_id)
    doc = await db[SESSIONS].find_one({"_id": _oid(session_id), "userId": user_id})
    if not doc:
        raise InterviewError(404, "INTERVIEW_NOT_FOUND", "Interview not found.")
    return doc


def _open(doc: dict) -> None:
    if doc["status"] != "in_progress":
        code = {"expired": "INTERVIEW_EXPIRED", "completed": "INTERVIEW_COMPLETED", "abandoned": "INTERVIEW_ABANDONED"}[doc["status"]]
        raise InterviewError(409, code, f"This interview is {doc['status'].replace('_', ' ')}.")


def _llm_error(exc: LLMError) -> InterviewError:
    return InterviewError(getattr(exc, "status", 503), exc.code, exc.safe_message, retry_after=exc.retry_after)


# ── views ───────────────────────────────────────────────────────────────────
def public_question(q: dict) -> dict:
    """A question as the candidate may see it — never its expectedPoints."""
    return {"idx": q["idx"], "text": q["text"], "category": q["category"], "timeLimitSec": q["timeLimitSec"],
            "startedAt": q.get("startedAt")}


def public_answer(a: dict) -> dict:
    keys = ("qIdx", "source", "text", "skipped", "durationSec", "wpm", "fillerCount", "timeExceeded", "scores",
            "coveredPoints", "missedPoints", "feedback", "evalStatus")
    return {k: a.get(k) for k in keys}


def public_view(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]), "domain": doc["domain"], "difficulty": doc["difficulty"], "mode": doc["mode"],
        "status": doc["status"], "createdAt": doc["createdAt"], "completedAt": doc.get("completedAt"),
        "questions": [public_question(q) for q in doc["questions"]],
        "answers": [public_answer(a) for a in doc.get("answers", [])],
        "overall": doc.get("overall"), "report": doc.get("report"),
        "limits": {"timeLimitSec": cfg.TIME_LIMIT_SEC, "graceSec": cfg.GRACE_SEC, "maxAnswerChars": cfg.MAX_ANSWER_CHARS},
        "serverTime": now(),
    }


def summary_view(doc: dict) -> dict:
    return {"id": str(doc["_id"]), "domain": doc["domain"], "difficulty": doc["difficulty"], "mode": doc["mode"],
            "status": doc["status"], "createdAt": doc["createdAt"], "completedAt": doc.get("completedAt"),
            "questionCount": len(doc["questions"]), "overall": doc.get("overall")}


# ── create ──────────────────────────────────────────────────────────────────
async def create(db, user_id: str, domain: str, difficulty: str, mode: str) -> dict:
    await expire_stale(db, user_id)
    running = await db[SESSIONS].find_one({"userId": user_id, "status": "in_progress"}, {"_id": 1})
    if running:
        raise InterviewError(409, "INTERVIEW_IN_PROGRESS", "You already have an interview in progress. Finish or abandon it first.",
                             data={"id": str(running["_id"])})
    today = await db[SESSIONS].count_documents({"userId": user_id, "createdAt": {"$gte": karachi_day_start(now())}})
    if today >= cfg.MAX_INTERVIEWS_PER_DAY:
        raise InterviewError(429, "INTERVIEW_DAILY_LIMIT",
                             f"You have used today's {cfg.MAX_INTERVIEWS_PER_DAY} mock interviews. Try again tomorrow.")
    avoid: List[str] = []
    async for d in db[SESSIONS].find({"userId": user_id, "domain": domain}, {"questions.text": 1}).sort("createdAt", -1):
        avoid += [q["text"] for q in d.get("questions", [])]
        if len(avoid) >= cfg.AVOID_LAST:
            break
    plan = cfg.category_plan(cfg.QUESTION_COUNT)
    try:
        items, prompt_ref = await generation.questions(domain, difficulty, plan, avoid[:cfg.AVOID_LAST], user_id)
    except LLMError as exc:  # not created → not counted
        logger.warning("interview questions failed code=%s", exc.code)
        raise _llm_error(exc)
    time_limit = min(cfg.TIME_LIMIT_SEC, cfg.MAX_TIME_LIMIT_SEC)
    doc = {
        "userId": user_id, "domain": domain, "difficulty": difficulty, "mode": mode, "status": "in_progress",
        "questions": [{"idx": i, "text": q.text, "category": q.category, "timeLimitSec": time_limit,
                       "expectedPoints": q.expectedPoints, "startedAt": None} for i, q in enumerate(items)],
        "answers": [], "overall": None, "report": None, "promptRefs": {"questions": prompt_ref},
        "createdAt": now(), "completedAt": None,
    }
    doc["_id"] = (await db[SESSIONS].insert_one(doc)).inserted_id
    logger.info("interview created session=%s questions=%d mode=%s", doc["_id"], len(items), mode)
    return public_view(doc)


async def list_for(db, user_id: str, limit: int = 50) -> List[dict]:
    await expire_stale(db, user_id)
    return [summary_view(d) async for d in db[SESSIONS].find({"userId": user_id}, {"questions.expectedPoints": 0})
            .sort("createdAt", -1).limit(limit)]


async def get(db, user_id: str, session_id: str) -> dict:
    return public_view(await _own(db, user_id, session_id))


async def delete(db, user_id: str, session_id: str) -> None:
    result = await db[SESSIONS].delete_one({"_id": _oid(session_id), "userId": user_id})
    if not result.deleted_count:
        raise InterviewError(404, "INTERVIEW_NOT_FOUND", "Interview not found.")


def _question(doc: dict, idx: int) -> dict:
    if not 0 <= idx < len(doc["questions"]):
        raise InterviewError(404, "QUESTION_NOT_FOUND", "Question not found.")
    return doc["questions"][idx]


async def start_question(db, user_id: str, session_id: str, idx: int) -> dict:
    doc = await _own(db, user_id, session_id)
    _open(doc)
    q = _question(doc, idx)
    if not q.get("startedAt"):
        started = now()
        await db[SESSIONS].update_one({"_id": doc["_id"], f"questions.{idx}.startedAt": None},
                                      {"$set": {f"questions.{idx}.startedAt": started}})
        doc = await db[SESSIONS].find_one({"_id": doc["_id"]})
        q = doc["questions"][idx]
    return {"question": public_question(q), "serverTime": now()}


# ── answers ─────────────────────────────────────────────────────────────────
def _zero_answer(q: dict, source: str) -> dict:
    return {"scores": {"technical": 0, "problemSolving": 0 if q["category"] == "problem_solving" else None,
                       "clarity": 0, "confidence": 0 if source == "speech" else None},
            "coveredPoints": [], "missedPoints": list(q["expectedPoints"]),
            "feedback": "This question was skipped.", "evalStatus": "done"}


async def answer(db, user_id: str, session_id: str, idx: int, text: str, source: str,
                 duration_sec: Optional[float] = None, skipped: bool = False) -> dict:
    doc = await _own(db, user_id, session_id)
    _open(doc)
    q = _question(doc, idx)
    if not q.get("startedAt"):
        raise InterviewError(409, "QUESTION_NOT_STARTED", "Start the question before answering it.")
    existing = next((a for a in doc.get("answers", []) if a["qIdx"] == idx), None)
    if existing and existing.get("evalStatus") != "failed":
        raise InterviewError(409, "ALREADY_ANSWERED", "This question was already answered.")

    elapsed = max(0.0, (now() - _aware(q["startedAt"])).total_seconds())
    duration = min(elapsed, duration_sec) if duration_sec is not None and duration_sec >= 0 else elapsed
    text = (text or "").strip()[:cfg.MAX_ANSWER_CHARS]
    skipped = bool(skipped) or not text
    words = scoring.word_count(text)
    entry = {"qIdx": idx, "source": source, "text": "" if skipped else text, "skipped": skipped,
             "durationSec": round(duration, 1), "timeExceeded": elapsed > q["timeLimitSec"] + cfg.GRACE_SEC,
             "wpm": scoring.wpm(text, duration) if source == "speech" and not skipped else None,
             "fillerCount": scoring.filler_count(text) if source == "speech" and not skipped else None}
    error = None
    if skipped:
        entry.update(_zero_answer(q, source))
    else:
        try:
            ev, prompt_ref = await generation.evaluate(q, text, source, user_id)
            expected = len(q["expectedPoints"])
            entry.update({
                "scores": {"technical": scoring.capped(ev.technicalAccuracy, len(ev.coveredPoints), expected, words),
                           "problemSolving": scoring.capped(ev.problemSolving, len(ev.coveredPoints), expected, words),
                           "clarity": ev.clarity, "confidence": ev.confidence},
                "coveredPoints": ev.coveredPoints, "missedPoints": ev.missedPoints, "feedback": ev.feedback,
                "evalStatus": "done", "promptRef": prompt_ref})
        except LLMError as exc:
            entry.update({"scores": None, "coveredPoints": [], "missedPoints": [], "feedback": "", "evalStatus": "failed"})
            error = exc
    answers = [a for a in doc.get("answers", []) if a["qIdx"] != idx] + [entry]
    await db[SESSIONS].update_one({"_id": doc["_id"]}, {"$set": {"answers": sorted(answers, key=lambda a: a["qIdx"])}})
    logger.info("interview answer session=%s q=%d source=%s len=%d duration=%.1f late=%s eval=%s", doc["_id"], idx, source,
                len(text), duration, entry["timeExceeded"], entry["evalStatus"] if not error else f"failed:{error.code}")
    if error:
        raise _llm_error(error)
    return {"answer": public_answer(entry)}


# ── complete / abandon ──────────────────────────────────────────────────────
async def _write_report(db, doc: dict, user_id: str) -> dict:
    try:
        rep, prompt_ref = await generation.report(doc, user_id)
        report = {"status": "done", "summary": rep.summary, "strengths": rep.strengths, "improvements": rep.improvements,
                  "promptRef": prompt_ref}
    except LLMError as exc:
        logger.warning("interview report failed session=%s code=%s", doc["_id"], exc.code)
        report = {"status": "failed", "code": exc.code}
    await db[SESSIONS].update_one({"_id": doc["_id"]}, {"$set": {"report": report}})
    doc["report"] = report
    return doc


async def complete(db, user_id: str, session_id: str) -> dict:
    doc = await _own(db, user_id, session_id)
    if doc["status"] == "completed":
        if (doc.get("report") or {}).get("status") == "failed":  # calling complete again retries the report
            doc = await _write_report(db, doc, user_id)
        return public_view(doc)
    _open(doc)
    failed = [a["qIdx"] for a in doc.get("answers", []) if a.get("evalStatus") == "failed"]
    if failed:
        raise InterviewError(409, "EVALUATION_PENDING", "Some answers are not evaluated yet. Retry them first.",
                             data={"qIdx": failed})
    answered = {a["qIdx"] for a in doc.get("answers", [])}
    answers = list(doc.get("answers", []))
    for q in doc["questions"]:
        if q["idx"] not in answered:
            source = "speech" if doc["mode"] == "video" else "text"
            answers.append({"qIdx": q["idx"], "source": source, "text": "", "skipped": True, "durationSec": 0,
                            "wpm": None, "fillerCount": None, "timeExceeded": False, **_zero_answer(q, source)})
    answers.sort(key=lambda a: a["qIdx"])
    totals = scoring.overall(doc["questions"], answers, doc["mode"])
    done = await db[SESSIONS].find_one_and_update(
        {"_id": doc["_id"], "status": "in_progress"},
        {"$set": {"answers": answers, "overall": totals, "status": "completed", "completedAt": now()}}, return_document=True)
    if not done:
        raise InterviewError(409, "INTERVIEW_COMPLETED", "This interview is already completed.")
    logger.info("interview completed session=%s total=%s", doc["_id"], totals["total"])
    done = await _write_report(db, done, user_id)
    return public_view(done)


async def abandon(db, user_id: str, session_id: str) -> dict:
    doc = await _own(db, user_id, session_id)
    _open(doc)
    await db[SESSIONS].update_one({"_id": doc["_id"], "status": "in_progress"}, {"$set": {"status": "abandoned"}})
    doc["status"] = "abandoned"
    return public_view(doc)


# ── internal (Module 9 / account deletion) ──────────────────────────────────
async def summary_for(db, user_id: str) -> dict:
    await expire_stale(db, user_id)
    completed = [d async for d in db[SESSIONS].find({"userId": user_id, "status": "completed"},
                                                    {"overall": 1, "completedAt": 1, "domain": 1}).sort("completedAt", -1)]
    latest = completed[0] if completed else None
    return {
        "completed": len(completed),
        "lastCompletedAt": latest["completedAt"] if latest else None,
        "latest": ({"domain": latest["domain"], **(latest.get("overall") or {})} if latest else None),
        "trend": [d["overall"]["total"] for d in reversed(completed[:5]) if d.get("overall")],
    }


async def delete_user(db, user_id: str) -> int:
    return (await db[SESSIONS].delete_many({"userId": user_id})).deleted_count
