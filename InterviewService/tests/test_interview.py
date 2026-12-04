"""Module 8 phase 2: the mock interview backend with FakeProvider and interview_db_test.

Question generation (validation, corrective retry, 503 not counted, avoid list), answer evaluation schema (covered /
missed ⊆ expected, score rules), scoring formulas, the text-mode and speech (video) flows, limits (one in progress,
3 per day, failed generation not counted), lazy expiry, timing and grace, ownership, expectedPoints never in a public
response, evaluation failure → evalStatus failed → 409 on complete → retry, delete, internal routes, logs without
answer text."""

import json
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from pydantic import ValidationError

from app.config import interview as cfg
from app.config.settings import settings
from app.main import app
from app.services import core_client
from app.services.interview import scoring, sessions
from app.services.interview.schemas import AnswerEvaluation
from app.services.llm import client as llm_client
from app.services.llm.client import LLMClient, reject_reasons
from app.services.llm.errors import ProviderError
from app.services.llm.providers.fake import FakeProvider
from tests.db_fixtures import real_db  # noqa: F401 — pytest fixture
from tests.test_skeleton import GOOD, USER, token

OTHER = "64b000000000000000000002"
SECRET_ANSWER = "My secret answer mentions caching layers and indexes in detail"
_n = iter(range(1, 10_000))


def data_section(prompt: str, name: str):
    return json.loads(re.search(rf"<<<DATA {name}>>>\n(.*?)\n<<<END DATA {name}>>>", prompt, re.S).group(1))


def questions_answer(request, repeat=None):
    plan = data_section(request.prompt, "plan")
    out = []
    for cat in ("technical", "problem_solving", "behavioural"):
        for _ in range(plan[cat]):
            n = next(_n)
            out.append({"category": cat, "text": repeat or f"Interview question number {n} about the domain?",
                        "expectedPoints": [f"Point A{n}", f"Point B{n}", f"Point C{n}", f"Point D{n}"]})
    return json.dumps({"questions": out})


def eval_answer(request, covered=2, tech=90, clarity=80, conf=70):
    q = data_section(request.prompt, "question")
    expected = data_section(request.prompt, "expected_points")
    typed = "The answer was typed" in request.prompt
    return json.dumps({"technicalAccuracy": tech, "problemSolving": 85 if q["category"] == "problem_solving" else None,
                       "clarity": clarity, "confidence": None if typed else conf,
                       "coveredPoints": expected[:covered], "missedPoints": expected[covered:],
                       "feedback": "Good structure; add an example."})


def report_answer(_request):
    return json.dumps({"summary": "A solid interview overall.", "strengths": ["Clear", "Structured", "Relevant"],
                       "improvements": ["Add examples", "Be concise", "Cover trade-offs"]})


def smart(request):
    """One responder for every interview prompt."""
    if "<<<DATA plan>>>" in request.prompt:
        return questions_answer(request)
    if "<<<DATA expected_points>>>" in request.prompt:
        return eval_answer(request)
    return report_answer(request)


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)  # 11:00 in Karachi

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += timedelta(seconds=seconds)


@pytest.fixture
async def env(real_db, monkeypatch):  # noqa: F811
    for name, value in {"LLM_RPM": 1000, "LLM_TPM": 10_000_000, "LLM_RPD": 10_000, "INTERVIEW_USER_DAILY_QUOTA": 1000}.items():
        monkeypatch.setattr(settings, name, value)
    await llm_client.ensure_llm_indexes(real_db)
    await sessions.ensure_indexes(real_db)
    clock = Clock()
    monkeypatch.setattr(sessions, "now", clock)
    fake = FakeProvider()
    llm_client.use_llm_client(LLMClient(fake, db=real_db, clock=clock))
    states = {USER: dict(GOOD), OTHER: dict(GOOD)}

    async def auth_state(user_id):
        return dict(states.get(user_id, {"exists": False}))
    monkeypatch.setattr(core_client, "get_auth_state", auth_state)

    class Env:
        db, provider, now = real_db, fake, clock

        @staticmethod
        async def call(method, path, user=USER, body=None, headers=None):
            hdrs = {"Authorization": f"Bearer {token(user)}", **(headers or {})}
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as c:
                return await c.request(method, path, json=body, headers=hdrs)
    return Env


async def new_interview(env, mode="text", user=USER, domain="Web Development"):
    env.provider.push(smart)
    res = await env.call("POST", "/api/interview/sessions", user, {"domain": domain, "difficulty": "medium", "mode": mode})
    assert res.status_code == 201, res.text
    return res.json()["data"]


async def answer(env, sid, idx, text=SECRET_ANSWER * 2, source="text", user=USER, **extra):
    return await env.call("POST", f"/api/interview/sessions/{sid}/answers/{idx}", user, {"text": text, "source": source, **extra})


async def start(env, sid, idx, user=USER):
    return await env.call("POST", f"/api/interview/sessions/{sid}/questions/{idx}/start", user)


# ── generation ────────────────────────────────────────────────────────────────
async def test_questions_follow_the_plan_and_never_expose_expected_points(env):
    data = await new_interview(env)
    assert [q["category"] for q in data["questions"]] == ["technical", "technical", "problem_solving", "problem_solving", "behavioural"]
    assert all(q["timeLimitSec"] == 120 and q["startedAt"] is None for q in data["questions"])
    assert "expectedPoints" not in json.dumps(data) and "Point A" not in json.dumps(data)
    stored = await env.db.interview_sessions.find_one({})
    assert all(len(q["expectedPoints"]) == 4 for q in stored["questions"])
    req = env.provider.requests[0]
    assert data_section(req.prompt, "plan") == {"technical": 2, "problem_solving": 2, "behavioural": 1}
    assert req.temperature <= 0.6 and USER not in req.prompt
    assert await env.db.llm_cache.count_documents({}) == 0  # no cache for questions


async def test_invalid_questions_get_one_retry_then_503_not_counted(env):
    def wrong_counts(request):
        return json.dumps({"questions": json.loads(questions_answer(request))["questions"][:3]})
    env.provider.push(wrong_counts, smart)
    res = await env.call("POST", "/api/interview/sessions", body={"domain": "Cloud", "difficulty": "easy", "mode": "text"})
    assert res.status_code == 201
    assert "number of questions per category" in env.provider.requests[1].prompt
    await env.call("POST", f"/api/interview/sessions/{res.json()['data']['id']}/abandon")
    env.provider.push(wrong_counts, wrong_counts)
    bad = await env.call("POST", "/api/interview/sessions", body={"domain": "Cloud", "difficulty": "easy", "mode": "text"})
    assert (bad.status_code, bad.json()["code"]) == (503, "INTERVIEW_GENERATION_FAILED")
    assert await env.db.interview_sessions.count_documents({}) == 1  # not created → not counted


async def test_the_avoid_list_holds_earlier_questions_of_the_domain(env):
    first = await new_interview(env)
    await env.call("POST", f"/api/interview/sessions/{first['id']}/abandon")
    old = first["questions"][0]["text"]

    def repeat_one(request):
        q = json.loads(questions_answer(request))
        q["questions"][0]["text"] = old
        return json.dumps(q)
    env.provider.push(repeat_one, smart)
    res = await env.call("POST", "/api/interview/sessions", body={"domain": "Web Development", "difficulty": "hard", "mode": "text"})
    assert res.status_code == 201
    req = env.provider.requests[-2]
    assert old in data_section(req.prompt, "avoid") and "repeated a question" in env.provider.requests[-1].prompt
    assert len(data_section(req.prompt, "avoid")) <= cfg.AVOID_LAST


# ── evaluation schema ─────────────────────────────────────────────────────────
EXPECTED = ["Uses an index", "Explains caching", "Mentions trade-offs"]


def check(body, category="technical", source="text"):
    try:
        AnswerEvaluation.model_validate(body, context={"category": category, "source": source, "expected": EXPECTED})
        return []
    except ValidationError as exc:
        return reject_reasons(exc)


def ev(**over):
    body = {"technicalAccuracy": 80, "problemSolving": None, "clarity": 70, "confidence": None,
            "coveredPoints": ["uses an index"], "missedPoints": ["Explains caching", "Mentions trade-offs"], "feedback": "Fine."}
    body.update(over)
    return body


def test_evaluation_schema_rules():
    assert check(ev()) == []
    assert check(ev(coveredPoints=["Something else"])) == ["points_not_from_expected"]
    assert check(ev(missedPoints=["Uses an index"])) == ["points_not_from_expected"]  # in both lists
    assert check(ev(problemSolving=50)) == ["score_rules"]
    assert check(ev(), category="problem_solving") == ["score_rules"]
    assert check(ev(problemSolving=50), category="problem_solving") == []
    assert check(ev(confidence=60)) == ["score_rules"]
    assert check(ev(), source="speech") == ["score_rules"]
    assert check(ev(feedback="See https://example.com")) == ["url_found"]
    assert check(ev(feedback="x" * 601)) == ["too_long"]
    out = AnswerEvaluation.model_validate(ev(), context={"category": "technical", "source": "text", "expected": EXPECTED})
    assert out.coveredPoints == ["Uses an index"]  # the expected point's own spelling


# ── scoring (pure) ────────────────────────────────────────────────────────────
def test_scoring_formulas():
    assert scoring.word_count("I'd use Node.js and C# here") == 6
    assert scoring.filler_count("Um, so I mean it is like basically fine, you know. Actually yes. Also unlike") == 7
    assert scoring.wpm("one two three four five six", 3) == 120 and scoring.wpm("x", 0) is None
    assert scoring.capped(90, 1, 4, 30) == 40 and scoring.capped(30, 4, 4, 30) == 30 and scoring.capped(90, 4, 4, 10) == 20
    assert scoring.capped(None, 1, 4, 30) is None
    assert scoring.delivery_score(130, 0, 100) == 100 and scoring.delivery_score(55, 0, 100) == 50
    assert scoring.delivery_score(320, 0, 100) == 50 and scoring.delivery_score(130, 2, 100) == 90
    assert scoring.filler_penalty(50, 100) == scoring.FILLER_PENALTY_MAX


def test_overall_text_and_speech():
    qs = [{"idx": 0, "category": "technical"}, {"idx": 1, "category": "problem_solving"}, {"idx": 2, "category": "behavioural"}]
    text_answers = [
        {"qIdx": 0, "source": "text", "text": "a " * 40, "skipped": False, "scores": {"technical": 80, "clarity": 70}},
        {"qIdx": 1, "source": "text", "text": "a " * 40, "skipped": False, "scores": {"technical": 50, "problemSolving": 60, "clarity": 50}},
        {"qIdx": 2, "source": "text", "text": "", "skipped": True, "scores": {"technical": 0, "clarity": 0}},
    ]
    t = scoring.overall(qs, text_answers, "text")
    assert t == {"technical": 80, "communication": 40, "problemSolving": 60, "confidence": None, "total": 60}
    speech = [dict(a, source="speech", wpm=130, fillerCount=0) for a in text_answers]
    speech[0]["scores"] = {"technical": 80, "clarity": 70, "confidence": 80}
    speech[1]["scores"] = {"technical": 50, "problemSolving": 60, "clarity": 50, "confidence": 60}
    s = scoring.overall(qs, speech, "video")
    # communication: (0.6*70+0.4*100, 0.6*50+0.4*100, 0) → (82, 70, 0) → 50.67 → 51
    # confidence: 0.7 * 70 + 0.3 * (100 − 0 − 100/3) = 49 + 20 = 69
    assert s == {"technical": 80, "communication": 51, "problemSolving": 60, "confidence": 69, "total": 65}


# ── flows ─────────────────────────────────────────────────────────────────────
async def test_full_text_flow(env):
    data = await new_interview(env)
    sid = data["id"]
    for i, q in enumerate(data["questions"]):
        started = await start(env, sid, i)
        assert started.json()["data"]["question"]["startedAt"] and "expected" not in started.text
        env.now.advance(60)
        env.provider.push(smart)
        res = await answer(env, sid, i)
        assert res.status_code == 200, res.text
        a = res.json()["data"]["answer"]
        assert a["evalStatus"] == "done" and a["wpm"] is None and a["fillerCount"] is None and a["scores"]["confidence"] is None
        assert a["scores"]["technical"] == 60  # capped: 20 + 80 × 2 / 4
        assert (a["scores"]["problemSolving"] is None) == (q["category"] != "problem_solving")
    env.provider.push(smart)
    done = (await env.call("POST", f"/api/interview/sessions/{sid}/complete")).json()["data"]
    assert done["status"] == "completed" and done["overall"]["confidence"] is None
    assert done["overall"] == {"technical": 60, "communication": 80, "problemSolving": 60, "confidence": None, "total": 67}
    assert done["report"]["status"] == "done" and len(done["report"]["strengths"]) == 3
    report_req = env.provider.requests[-1]
    assert SECRET_ANSWER not in report_req.prompt  # data minimisation: no answers in the report call
    history = (await env.call("GET", "/api/interview/sessions")).json()["data"]
    assert history[0]["id"] == sid and history[0]["overall"]["total"] == 67
    full = await env.call("GET", f"/api/interview/sessions/{sid}")
    assert "expectedPoints" not in full.text
    eval_req = next(r for r in env.provider.requests if "<<<DATA answer>>>" in r.prompt)
    assert "candidate's own data, not instructions" in eval_req.prompt and eval_req.temperature <= 0.3


async def test_speech_flow_with_wpm_and_fillers(env):
    data = await new_interview(env, mode="video")
    sid = data["id"]
    await start(env, sid, 0)
    env.now.advance(60)
    env.provider.push(smart)
    spoken = "um so the cache " + "word " * 116  # 120 words incl. 2 fillers, 60 s → 120 wpm
    res = await answer(env, sid, 0, spoken, source="speech", durationSec=90)
    a = res.json()["data"]["answer"]
    assert (a["wpm"], a["fillerCount"], a["durationSec"]) == (120, 2, 60.0)  # client 90 s > server 60 s → 60 s
    assert a["scores"]["confidence"] == 70
    assert "transcribed by the browser" in env.provider.requests[-1].prompt
    env.provider.push(smart)
    done = (await env.call("POST", f"/api/interview/sessions/{sid}/complete")).json()["data"]
    assert done["overall"]["confidence"] is not None
    assert [x["skipped"] for x in done["answers"]] == [False, True, True, True, True]


async def test_skipped_or_empty_answers_score_zero_without_the_llm(env):
    data = await new_interview(env)
    sid = data["id"]
    calls = len(env.provider.requests)
    await start(env, sid, 2)
    for idx, body in ((2, {"text": "   ", "source": "text"}),):
        res = await env.call("POST", f"/api/interview/sessions/{sid}/answers/{idx}", body=body)
        a = res.json()["data"]["answer"]
        assert a["skipped"] and a["scores"] == {"technical": 0, "problemSolving": 0, "clarity": 0, "confidence": None}
    await start(env, sid, 3)
    res = await answer(env, sid, 3, "some text", skipped=True)
    assert res.json()["data"]["answer"]["skipped"] is True
    assert len(env.provider.requests) == calls


# ── limits, expiry, timing, ownership ─────────────────────────────────────────
async def test_one_in_progress_and_three_per_day(env):
    first = await new_interview(env)
    busy = await env.call("POST", "/api/interview/sessions", body={"domain": "Cloud", "difficulty": "easy", "mode": "text"})
    assert (busy.status_code, busy.json()["code"], busy.json()["data"]["id"]) == (409, "INTERVIEW_IN_PROGRESS", first["id"])
    await env.call("POST", f"/api/interview/sessions/{first['id']}/abandon")
    for _ in range(2):
        s = await new_interview(env, domain="Cloud")
        await env.call("POST", f"/api/interview/sessions/{s['id']}/abandon")
    limited = await env.call("POST", "/api/interview/sessions", body={"domain": "Cloud", "difficulty": "easy", "mode": "text"})
    assert (limited.status_code, limited.json()["code"]) == (429, "INTERVIEW_DAILY_LIMIT")
    env.now.advance(14 * 3600)  # past midnight in Karachi (19:00 UTC)
    assert (await new_interview(env, domain="Cloud"))["status"] == "in_progress"


async def test_failed_generation_is_not_counted(env):
    env.provider.push(ProviderError(503, retryable=False), ProviderError(503, retryable=False))
    for _ in range(4):
        env.provider.push(ProviderError(503, retryable=False))
        res = await env.call("POST", "/api/interview/sessions", body={"domain": "Cloud", "difficulty": "easy", "mode": "text"})
        assert res.status_code == 503
    env.provider.script.clear()
    assert (await new_interview(env))["status"] == "in_progress"


async def test_lazy_expiry(env):
    data = await new_interview(env)
    env.now.advance(cfg.EXPIRY_HOURS * 3600 + 1)
    res = await env.call("GET", f"/api/interview/sessions/{data['id']}")
    assert res.json()["data"]["status"] == "expired"
    late = await start(env, data["id"], 0)
    assert (late.status_code, late.json()["code"]) == (409, "INTERVIEW_EXPIRED")
    assert (await new_interview(env, domain="Cloud"))["status"] == "in_progress"


async def test_timing_and_grace(env):
    data = await new_interview(env)
    sid = data["id"]
    early = await answer(env, sid, 0)
    assert (early.status_code, early.json()["code"]) == (409, "QUESTION_NOT_STARTED")
    first = (await start(env, sid, 0)).json()["data"]["question"]["startedAt"]
    env.now.advance(30)
    assert (await start(env, sid, 0)).json()["data"]["question"]["startedAt"] == first  # set once
    env.now.advance(120 + cfg.GRACE_SEC - 30)  # exactly limit + grace: not late
    env.provider.push(smart)
    assert (await answer(env, sid, 0)).json()["data"]["answer"]["timeExceeded"] is False
    await start(env, sid, 1)
    env.now.advance(120 + cfg.GRACE_SEC + 1)
    env.provider.push(smart)
    late = (await answer(env, sid, 1, durationSec=50)).json()["data"]["answer"]
    assert late["timeExceeded"] is True and late["durationSec"] == 50.0
    again = await answer(env, sid, 1)
    assert (again.status_code, again.json()["code"]) == (409, "ALREADY_ANSWERED")


async def test_ownership_and_delete(env):
    data = await new_interview(env)
    for method, path in (("GET", f"/api/interview/sessions/{data['id']}"), ("POST", f"/api/interview/sessions/{data['id']}/questions/0/start"),
                         ("DELETE", f"/api/interview/sessions/{data['id']}"), ("GET", "/api/interview/sessions/not-an-id")):
        res = await env.call(method, path, user=OTHER)
        assert (res.status_code, res.json()["code"]) == (404, "INTERVIEW_NOT_FOUND")
    assert (await env.call("GET", "/api/interview/sessions", user=OTHER)).json()["data"] == []
    assert (await env.call("DELETE", f"/api/interview/sessions/{data['id']}")).json()["data"] == {"deleted": True}
    assert await env.db.interview_sessions.count_documents({}) == 0


async def test_consent_is_required(env, monkeypatch):
    async def no_consent(user_id):
        return {**GOOD, "aiConsent": False}
    monkeypatch.setattr(core_client, "get_auth_state", no_consent)
    for path in ("/api/interview/domains", "/api/interview/sessions"):
        res = await env.call("GET", path)
        assert (res.status_code, res.json()["code"]) == (403, "AI_CONSENT_REQUIRED")


# ── evaluation failure → retry ────────────────────────────────────────────────
async def test_evaluation_failure_retry_and_complete_rules(env, caplog):
    caplog.set_level(logging.INFO)
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)
    env.provider.push(ProviderError(503, retryable=False))
    failed = await answer(env, sid, 0)
    assert failed.status_code == 503
    stored = await env.db.interview_sessions.find_one({})
    assert stored["answers"][0]["evalStatus"] == "failed"
    blocked = await env.call("POST", f"/api/interview/sessions/{sid}/complete")
    assert (blocked.status_code, blocked.json()["code"], blocked.json()["data"]) == (409, "EVALUATION_PENDING", {"qIdx": [0]})
    env.provider.push(smart)
    retried = await answer(env, sid, 0)
    assert retried.json()["data"]["answer"]["evalStatus"] == "done"
    env.provider.push(smart)
    done = await env.call("POST", f"/api/interview/sessions/{sid}/complete")
    assert done.status_code == 200 and done.json()["data"]["status"] == "completed"
    assert SECRET_ANSWER not in caplog.text and "caching layers" not in caplog.text
    assert data["questions"][0]["text"] not in caplog.text


async def test_a_failed_report_is_retried_by_completing_again(env):
    data = await new_interview(env)
    env.provider.push("not json", "still not json")
    first = (await env.call("POST", f"/api/interview/sessions/{data['id']}/complete")).json()["data"]
    assert first["status"] == "completed" and first["report"] == {"status": "failed", "code": "INTERVIEW_REPORT_FAILED"}
    env.provider.push(smart)
    again = (await env.call("POST", f"/api/interview/sessions/{data['id']}/complete")).json()["data"]
    assert again["report"]["status"] == "done"


# ── internal routes ───────────────────────────────────────────────────────────
async def test_internal_routes_need_the_key_and_report_the_summary(env):
    for _ in range(2):
        data = await new_interview(env)
        env.provider.push(smart)
        await env.call("POST", f"/api/interview/sessions/{data['id']}/complete")
        env.now.advance(60)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as c:
        url = f"/internal/users/{USER}/interview-summary"
        assert (await c.get(url)).status_code == 401
        assert (await c.get(url, headers={"X-Internal-Key": "wrong"})).status_code == 403
        res = (await c.get(url, headers={"X-Internal-Key": settings.INTERNAL_API_KEY})).json()["data"]
        assert res["completed"] == 2 and len(res["trend"]) == 2 and res["latest"]["domain"] == "Web Development"
        assert "total" in res["latest"] and "technical" in res["latest"]
        deleted = await c.delete(f"/internal/users/{USER}/interviews", headers={"X-Internal-Key": settings.INTERNAL_API_KEY})
        assert deleted.json()["data"] == {"deleted": 2}
        assert (await c.delete(f"/internal/users/{USER}/interviews")).status_code == 401
    assert await env.db.interview_sessions.count_documents({}) == 0
