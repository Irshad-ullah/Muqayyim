"""Module 8: the mock interview backend with FakeProvider and interview_db_test.

Question generation (7 questions in interview order, validation, corrective retry, 503 not counted, avoid list per
role), the conversation (turns, adaptive follow-ups with per-category limits enforced in code, a follow-up naming an
expected point is rejected and retried, the combined evaluation replaces the earlier one, skipping a follow-up keeps
the latest evaluation, next-step responses), the evaluation schema, scoring formulas, the text and speech (video)
flows, limits (one in progress, 3 per day, failed generation not counted), lazy expiry, timing and grace, ownership,
expectedPoints and scores never in a public response before completion, evaluation failure → evalStatus failed → 409
on complete → retry, delete, internal routes, logs without answer text."""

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
from app.services.interview import schemas, scoring, sessions
from app.services.interview.schemas import AnswerEvaluation, TurnEvaluation
from app.services.llm import client as llm_client
from app.services.llm.client import LLMClient, reject_reasons
from app.services.llm.errors import ProviderError
from app.services.llm.providers.fake import FakeProvider
from tests.db_fixtures import real_db  # noqa: F401 — pytest fixture
from tests.test_skeleton import GOOD, USER, token

OTHER = "64b000000000000000000002"
WEB, CLOUD, NOT_SELECTED = "curated:web-developer", "curated:cloud-engineer", "curated:data-engineer"
ROLES = {WEB: {"roleId": WEB, "title": "Web Developer", "requirements": ["JavaScript", "React", "SQL"]},
         CLOUD: {"roleId": CLOUD, "title": "Cloud Engineer", "requirements": ["AWS", "Terraform"]}}
SECRET_ANSWER = "My secret answer mentions caching layers and indexes in detail"
_n = iter(range(1, 10_000))


def data_section(prompt: str, name: str):
    return json.loads(re.search(rf"<<<DATA {name}>>>\n(.*?)\n<<<END DATA {name}>>>", prompt, re.S).group(1))


def points(n):
    return [f"Point A{n}", f"Point B{n}", f"Point C{n}", f"Point D{n}"]


def a_question(n=None, text=None):
    n = n if n is not None else next(_n)
    return {"text": text or f"Interview question number {n} about the role?", "expectedPoints": points(n)}


def plan_answer(request, repeat=None, drop_slot=False):
    """interview_questions@v4: the plan (one slot per ORDER entry) and question 1."""
    order = data_section(request.prompt, "order")
    n = next(_n)
    plan = [{"category": c, "topic": f"Topic {i + 1} of plan {n}"} for i, c in enumerate(order)]
    return json.dumps({"plan": plan[:-1] if drop_slot else plan, "question": a_question(n, repeat)})


questions_answer = plan_answer


def answers_in(prompt):
    """The candidate's answers in an evaluation prompt (main: "answer"; combined: answer_1, answer_2, …)."""
    if "<<<DATA answer>>>" in prompt:
        return [data_section(prompt, "answer")["text"]]
    return [data_section(prompt, f"answer_{i}")["text"] for i in range(1, 9) if f"<<<DATA answer_{i}>>>" in prompt]


def grounded_probe(request):
    """A follow-up built on the candidate's own words (a content word of their last answer, not of the question)."""
    asked = schemas.content_words(data_section(request.prompt, "question")["text"])
    for word in re.findall(r"[A-Za-z]+", answers_in(request.prompt)[-1]):
        w = word.lower()
        if len(w) >= 4 and w not in schemas.STOPWORDS and w not in asked:
            return f"You mentioned {w} — how exactly would that hold up when the requirements change?"
    raise AssertionError("no content word to build on")


def eval_answer(request, covered=2, tech=90, clarity=80, conf=70, follow=None, transition="Thank you. Let's move on.",
                answer_type=None, note=None, next_question="auto"):
    q = data_section(request.prompt, "question")
    expected = data_section(request.prompt, "expected_points")
    typed = "The answers were typed" in request.prompt
    slot = data_section(request.prompt, "next_slot")
    if next_question == "auto":
        next_question = a_question() if slot else None
    return json.dumps({"answerType": answer_type or ("partial" if follow else "good"),
                       "technicalAccuracy": tech, "problemSolving": 85 if q["category"] == "problem_solving" else None,
                       "clarity": clarity, "confidence": None if typed else conf,
                       "coveredPoints": expected[:covered], "missedPoints": expected[covered:],
                       "feedback": "Good structure; add an example.", "followUp": follow, "transition": transition,
                       "note": note, "nextQuestion": next_question})


def probing(**over):
    """An evaluation that always asks a grounded follow-up (the limit is applied by the service)."""
    return lambda request: eval_answer(request, follow=grounded_probe(request), **over)


def is_probe(text):
    return text.startswith("You mentioned ")


def next_answer(_request, text=None):
    """interview_next_question@v1."""
    return json.dumps(a_question(text=text))


def report_answer(_request):
    return json.dumps({"summary": "A solid interview overall.", "strengths": ["Clear", "Structured", "Relevant"],
                       "improvements": ["Add examples", "Be concise", "Cover trade-offs"]})


def smart(request):
    """One responder for every interview prompt."""
    if "<<<DATA expected_points>>>" in request.prompt:
        return eval_answer(request)
    if "<<<DATA order>>>" in request.prompt:
        return plan_answer(request)
    if "<<<DATA previous>>>" in request.prompt:
        return next_answer(request)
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
    role_calls = []

    async def interview_roles(user_id, role_id=None):  # Core: the user's selected careers still in their matches
        role_calls.append((user_id, role_id))
        if Env.core_down:
            raise core_client.CoreUnavailable("HTTP 503", code="EMBEDDINGS_PENDING")
        return [dict(r) for k, r in ROLES.items() if role_id in (None, k)]
    monkeypatch.setattr(core_client, "get_interview_roles", interview_roles)

    class Env:
        db, provider, now = real_db, fake, clock
        core_down = False
        roles_called = role_calls

        @staticmethod
        async def call(method, path, user=USER, body=None, headers=None):
            hdrs = {"Authorization": f"Bearer {token(user)}", **(headers or {})}
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as c:
                return await c.request(method, path, json=body, headers=hdrs)
    return Env


async def new_interview(env, mode="text", user=USER, role=WEB):
    env.provider.push(smart)
    res = await env.call("POST", "/api/interview/sessions", user, {"roleId": role, "difficulty": "medium", "mode": mode})
    assert res.status_code == 201, res.text
    return res.json()["data"]


async def answer(env, sid, idx, text=SECRET_ANSWER * 2, source="text", user=USER, turn=0, **extra):
    return await env.call("POST", f"/api/interview/sessions/{sid}/questions/{idx}/turns/{turn}/answer", user,
                          {"text": text, "source": source, **extra})


async def start(env, sid, idx, user=USER, turn=0):
    return await env.call("POST", f"/api/interview/sessions/{sid}/questions/{idx}/turns/{turn}/start", user)


# ── generation: the plan and question 1 ───────────────────────────────────────
async def test_the_plan_has_seven_slots_and_only_question_1_is_written(env):
    data = await new_interview(env)
    assert [q["category"] for q in data["questions"]] == cfg.STRUCTURE == [
        "behavioural", "technical", "technical", "technical", "problem_solving", "problem_solving", "behavioural"]
    assert data["questions"][0]["text"] and data["questions"][0]["turns"][0]["kind"] == "main"
    assert all(q["text"] is None and q["turns"] == [] for q in data["questions"][1:])  # written later, adaptively
    assert data["current"] == {"qIdx": 0, "turn": 0} and data["config"] == {"blockPaste": False}
    public = json.dumps(data)
    assert "expectedPoints" not in public and "Point A" not in public and "Topic 1" not in public and '"plan"' not in public
    stored = await env.db.interview_sessions.find_one({})
    assert [s["category"] for s in stored["plan"]] == cfg.STRUCTURE and len({s["topic"] for s in stored["plan"]}) == 7
    assert len(stored["questions"][0]["expectedPoints"]) == 4 and stored["questions"][1]["expectedPoints"] == []
    req = env.provider.requests[0]
    assert data_section(req.prompt, "order") == cfg.STRUCTURE and len(env.provider.requests) == 1
    assert req.temperature <= 0.6 and USER not in req.prompt
    assert stored["promptRefs"]["questions"] == "interview_questions@v4"
    assert await env.db.llm_cache.count_documents({}) == 0  # no cache for questions


def test_arrange_keeps_each_categorys_own_order():
    items = [{"c": c, "n": n} for n, c in enumerate(["technical", "behavioural", "problem_solving", "technical",
                                                      "behavioural", "technical", "problem_solving"])]
    out = cfg.arrange(items, category=lambda q: q["c"])
    assert [q["c"] for q in out] == cfg.STRUCTURE
    assert [q["n"] for q in out] == [1, 0, 3, 5, 2, 6, 4]


async def test_an_invalid_plan_gets_one_retry_then_503_not_counted(env):
    env.provider.push(lambda r: plan_answer(r, drop_slot=True), smart)
    res = await env.call("POST", "/api/interview/sessions", body={"roleId": CLOUD, "difficulty": "easy", "mode": "text"})
    assert res.status_code == 201
    assert "exactly the categories in ORDER" in env.provider.requests[1].prompt
    await env.call("POST", f"/api/interview/sessions/{res.json()['data']['id']}/abandon")
    env.provider.push(lambda r: plan_answer(r, drop_slot=True), lambda r: plan_answer(r, drop_slot=True))
    bad = await env.call("POST", "/api/interview/sessions", body={"roleId": CLOUD, "difficulty": "easy", "mode": "text"})
    assert (bad.status_code, bad.json()["code"]) == (503, "INTERVIEW_GENERATION_FAILED")
    assert await env.db.interview_sessions.count_documents({}) == 1  # not created → not counted


async def test_the_avoid_list_holds_earlier_questions_of_the_role(env):
    first = await new_interview(env)
    await env.call("POST", f"/api/interview/sessions/{first['id']}/abandon")
    old = first["questions"][0]["text"]
    env.provider.push(lambda r: plan_answer(r, repeat=old), smart)
    res = await env.call("POST", "/api/interview/sessions", body={"roleId": WEB, "difficulty": "hard", "mode": "text"})
    assert res.status_code == 201
    req = env.provider.requests[-2]
    assert old in data_section(req.prompt, "avoid") and "repeated a question" in env.provider.requests[-1].prompt
    assert len(data_section(req.prompt, "avoid")) <= cfg.AVOID_LAST


# ── roles (selected careers) ─────────────────────────────────────────────────
async def test_roles_lists_the_selected_careers_from_core(env, monkeypatch):
    res = await env.call("GET", "/api/interview/roles")
    assert res.status_code == 200
    data = res.json()["data"]
    assert [r["roleId"] for r in data["roles"]] == [WEB, CLOUD] and data["roles"][0]["requirements"] == ["JavaScript", "React", "SQL"]
    assert data["questionCount"] == 7 and data["difficulties"] == ["easy", "medium", "hard"]
    assert data["maxFollowUps"] == {"technical": 2, "problem_solving": 2, "behavioural": 1}
    assert data["followUpTimeLimitSec"] == 90 and data["config"] == {"blockPaste": False}
    assert env.roles_called[-1] == (USER, None)
    monkeypatch.setattr(settings, "INTERVIEW_BLOCK_PASTE", True)
    assert (await env.call("GET", "/api/interview/roles")).json()["data"]["config"] == {"blockPaste": True}
    env.core_down = True
    down = await env.call("GET", "/api/interview/roles")
    assert (down.status_code, down.json()["code"]) == (503, "EMBEDDINGS_PENDING")


async def test_a_career_that_is_not_selected_is_refused_before_any_ai_call(env):
    res = await env.call("POST", "/api/interview/sessions", body={"roleId": NOT_SELECTED, "difficulty": "easy", "mode": "text"})
    assert (res.status_code, res.json()["code"]) == (403, "ROLE_NOT_SELECTED")
    assert env.roles_called[-1] == (USER, NOT_SELECTED)
    bad = await env.call("POST", "/api/interview/sessions", body={"roleId": "Web Development", "difficulty": "easy", "mode": "text"})
    assert bad.status_code == 422  # not a profession id
    old = await env.call("POST", "/api/interview/sessions", body={"domain": "Cloud", "difficulty": "easy", "mode": "text"})
    assert old.status_code == 422  # the old body is gone
    assert env.provider.requests == [] and await env.db.interview_sessions.count_documents({}) == 0  # not counted


async def test_questions_are_for_the_role_and_avoid_is_per_role(env):
    web = await new_interview(env, role=WEB)
    assert (web["roleId"], web["roleTitle"]) == (WEB, "Web Developer") and "domain" not in web
    req = env.provider.requests[0]
    assert data_section(req.prompt, "role") == {"title": "Web Developer", "skills": ["JavaScript", "React", "SQL"]}
    await env.call("POST", f"/api/interview/sessions/{web['id']}/abandon")
    env.now.advance(60)
    await new_interview(env, role=CLOUD)
    assert data_section(env.provider.requests[-1].prompt, "avoid") == []  # web questions are not in the cloud avoid list
    listed = (await env.call("GET", "/api/interview/sessions")).json()["data"]
    assert [s["roleTitle"] for s in listed] == ["Cloud Engineer", "Web Developer"]


# ── datetimes / remaining time ────────────────────────────────────────────────
async def test_api_datetimes_are_timezone_aware_and_remaining_sec_is_computed_on_the_server(env):
    s = await new_interview(env)
    sid = s["id"]
    assert s["createdAt"].endswith("+00:00") and s["serverTime"].endswith("+00:00")
    assert s["questions"][0]["turns"][0]["remainingSec"] is None  # not started
    started = (await start(env, sid, 0)).json()["data"]
    assert started["turn"]["startedAt"].endswith("+00:00") and started["turn"]["remainingSec"] == 120
    env.now.advance(30.4)
    view = (await env.call("GET", f"/api/interview/sessions/{sid}")).json()["data"]
    assert view["questions"][0]["turns"][0]["remainingSec"] == 90 and view["questions"][1]["turns"] == []
    assert datetime.fromisoformat(view["questions"][0]["turns"][0]["startedAt"]) == datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)
    stored = await env.db.interview_sessions.find_one({})
    assert stored["questions"][0]["turns"][0]["startedAt"].tzinfo is not None  # tz_aware client: no naive/aware mixing
    env.now.advance(500)
    later = (await env.call("GET", f"/api/interview/sessions/{sid}")).json()["data"]
    assert later["questions"][0]["turns"][0]["remainingSec"] == 0
    env.provider.push(smart)
    await answer(env, sid, 0)
    after = (await env.call("GET", f"/api/interview/sessions/{sid}")).json()["data"]
    turn = after["questions"][0]["turns"][0]
    assert turn["remainingSec"] is None and turn["answer"]["timeExceeded"] is True


# ── schemas and code-only checks ──────────────────────────────────────────────
EXPECTED = ["Uses an index", "Explains caching", "Mentions trade-offs"]


def check(body, category="technical", source="text", schema=AnswerEvaluation, **ctx):
    try:
        schema.model_validate(body, context={"category": category, "source": source, "expected": EXPECTED, **ctx})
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


@pytest.mark.parametrize("text", ["ggjhgjhgukgjhg", "f,dg,e;la,g;s,g;l,", ";.;.;.", ".......", ",", "mmm.l,.,l",
                                  "yes ok", "!!!??? why ### $$$ %%% &&& *** ((( )))"])
def test_non_answers_are_detected_in_code(text):
    assert schemas.is_non_answer(text)


@pytest.mark.parametrize("text", ["I would add an index on the email column", "We used Redis to cache the booking API",
                                  "Testing first, then deploy"])
def test_real_answers_are_not_non_answers(text):
    assert not schemas.is_non_answer(text)


QCTX = {"question_text": "How would you speed up a slow database query in production?",
        "answers_text": "In my booking project I added Redis caching in front of the search endpoint"}


def test_follow_up_rules_by_answer_type():
    def t(follow, answer_type="partial", **over):
        return check(ev(answerType=answer_type, followUp=follow, transition="Okay.", **over), schema=TurnEvaluation, **QCTX)
    assert t("You mentioned Redis caching — how did you keep it in sync with new bookings?") == []
    assert t("How would quantum blockchains scale across regions?") == ["followup_not_grounded"]
    assert t("How would you speed up a slow database query?") == ["followup_generic"]  # the question reworded
    assert t("Can you walk me through your approach for that booking search?") == ["followup_generic"]  # banned opener
    assert t("Could you expand on the part that mentions trade-offs in the booking search?") == ["followup_reveals_points"]
    assert t("x" * 301) == ["too_long"] and check(ev(answerType="good", transition="y" * 121), schema=TurnEvaluation) == ["too_long"]
    assert t("See https://example.com for the booking search") == ["url_found"]
    # off_topic: a redirect may name what was asked (not grounded in the answer)
    assert t("I was asking how you would speed up a slow database query — how would you approach that?", "off_topic") == []
    # good / nonsense never keep a follow-up (no error)
    out = TurnEvaluation.model_validate(ev(answerType="good", followUp="How exactly does it scale?"), context=QCTX)
    assert out.followUp is None
    assert check(ev(answerType="brilliant"), schema=TurnEvaluation) != []  # only the four answer types
    note = TurnEvaluation.model_validate(ev(answerType="good", note="n" * 400), context={}).note
    assert len(note) <= 200 and TurnEvaluation.model_validate(ev(answerType="good", note="see example.com"), context={}).note is None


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
    assert s == {"technical": 80, "communication": 51, "problemSolving": 60, "confidence": 69, "total": 65}


# ── the conversation ──────────────────────────────────────────────────────────
async def test_full_text_flow_without_follow_ups(env):
    data = await new_interview(env)
    sid = data["id"]
    for i in range(len(data["questions"])):
        started = await start(env, sid, i)
        assert started.json()["data"]["turn"]["startedAt"] and "expected" not in started.text
        assert started.json()["data"]["question"]["text"]  # written from the previous evaluation's nextQuestion
        env.now.advance(60)
        env.provider.push(smart)
        res = await answer(env, sid, i)
        assert res.status_code == 200, res.text
        step = res.json()["data"]
        if i < 6:
            assert step == {"next": "question", "transition": "Thank you. Let's move on.", "qIdx": i + 1, "turn": 0}
        else:
            assert step == {"next": "complete", "transition": "Thank you. Let's move on."}
        assert "scores" not in res.text and "feedback" not in res.text  # nothing about the score between questions
    assert not any("<<<DATA previous>>>" in r.prompt for r in env.provider.requests)  # no fallback call needed
    view = (await env.call("GET", f"/api/interview/sessions/{sid}")).json()["data"]
    assert view["current"] is None and all("evaluation" not in q for q in view["questions"])
    assert "scores" not in json.dumps(view["questions"]) and view["questions"][0]["transition"] == "Thank you. Let's move on."
    env.provider.push(smart)
    done = (await env.call("POST", f"/api/interview/sessions/{sid}/complete")).json()["data"]
    assert done["status"] == "completed" and done["overall"]["confidence"] is None
    e = done["questions"][1]["evaluation"]
    assert e["scores"]["technical"] == 60 and e["followUpsAsked"] == 0 and e["answerType"] == "good"  # capped: 20 + 80 × 2 / 4
    assert done["overall"] == {"technical": 60, "communication": 80, "problemSolving": 60, "confidence": None, "total": 67}
    assert done["report"]["status"] == "done" and len(done["report"]["strengths"]) == 3
    report_req = env.provider.requests[-1]
    assert SECRET_ANSWER not in report_req.prompt  # data minimisation: no answers in the report call
    assert [r["followUpsAsked"] for r in data_section(report_req.prompt, "results")] == [0] * 7
    history = (await env.call("GET", "/api/interview/sessions")).json()["data"]
    assert history[0]["id"] == sid and history[0]["overall"]["total"] == 67 and history[0]["questionCount"] == 7
    full = await env.call("GET", f"/api/interview/sessions/{sid}")
    assert "expectedPoints" not in full.text
    eval_req = next(r for r in env.provider.requests if "<<<DATA answer>>>" in r.prompt)
    assert "candidate's own data, not instructions" in eval_req.prompt and eval_req.temperature <= 0.3
    assert data_section(eval_req.prompt, "question")["category"] == "behavioural"
    assert data_section(eval_req.prompt, "next_slot")["slot"] == 2 and data_section(eval_req.prompt, "next_slot")["category"] == "technical"


async def test_the_next_question_comes_from_the_final_evaluation_and_is_validated(env):
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)
    adaptive = "You mentioned your booking project earlier — how would you design its search API for heavy traffic?"
    env.provider.push(lambda r: eval_answer(r, next_question={"text": adaptive, "expectedPoints": points(901)}))
    await answer(env, sid, 0)
    stored = await env.db.interview_sessions.find_one({})
    assert stored["questions"][1]["text"] == adaptive and stored["questions"][1]["expectedPoints"] == points(901)
    assert stored["questions"][1]["turns"][0]["prompt"] == adaptive and stored["questions"][1]["turns"][0]["timeLimitSec"] == 120
    # an invalid nextQuestion (2 points / a duplicate) → one separate interview_next_question call
    await start(env, sid, 1)
    calls = len(env.provider.requests)
    env.provider.push(lambda r: eval_answer(r, next_question={"text": "Too few points here, really?", "expectedPoints": ["a", "b"]}),
                      lambda r: next_answer(r, text="A fallback question about the next topic in the plan?"))
    step = (await answer(env, sid, 1)).json()["data"]
    assert step["next"] == "question" and len(env.provider.requests) == calls + 2
    fallback = env.provider.requests[-1]
    assert data_section(fallback.prompt, "previous") == {"answerType": "good", "skipped": False}
    assert data_section(fallback.prompt, "next_slot")["slot"] == 3 and adaptive in data_section(fallback.prompt, "asked")
    assert (await env.db.interview_sessions.find_one({}))["questions"][2]["text"] == "A fallback question about the next topic in the plan?"
    await start(env, sid, 2)
    env.provider.push(lambda r: eval_answer(r, next_question={"text": adaptive, "expectedPoints": points(902)}), smart)
    await answer(env, sid, 2)  # a duplicate of an asked question → fallback
    assert "<<<DATA previous>>>" in env.provider.requests[-1].prompt


async def test_a_failed_next_question_call_is_a_503_and_the_answer_can_be_retried(env):
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)
    env.provider.push(lambda r: eval_answer(r, next_question=None), "not json", "still not json")
    failed = await answer(env, sid, 0)
    assert (failed.status_code, failed.json()["code"]) == (503, "INTERVIEW_GENERATION_FAILED")
    q = (await env.db.interview_sessions.find_one({}))["questions"]
    assert q[0]["evalStatus"] == "failed" and q[0]["status"] == "open" and q[1]["text"] is None
    env.provider.push(smart)
    assert (await answer(env, sid, 0)).json()["data"]["next"] == "question"
    assert (await env.db.interview_sessions.find_one({}))["questions"][1]["text"]


async def test_notes_are_stored_and_sent_onwards_but_never_public(env):
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)
    env.provider.push(lambda r: eval_answer(r, note="Built a booking platform with Redis caching"))
    await answer(env, sid, 0)
    assert (await env.db.interview_sessions.find_one({}))["questions"][0]["note"] == "Built a booking platform with Redis caching"
    await start(env, sid, 1)
    env.provider.push(smart)
    await answer(env, sid, 1)
    assert data_section(env.provider.requests[-1].prompt, "notes") == [{"question": 1, "note": "Built a booking platform with Redis caching"}]
    for path in (f"/api/interview/sessions/{sid}", "/api/interview/sessions"):
        text = (await env.call("GET", path)).text
        assert "Redis" not in text and '"note"' not in text and "Topic 1" not in text
    env.provider.push(smart)
    done = await env.call("POST", f"/api/interview/sessions/{sid}/complete")
    assert "Redis" not in done.text and '"note"' not in done.text
    assert data_section(env.provider.requests[-1].prompt, "results")[0]["note"] == "Built a booking platform with Redis caching"


async def test_a_non_answer_gets_one_clarification_then_moves_on_with_0_and_no_ai_calls(env):
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)
    calls = len(env.provider.requests)
    step = (await answer(env, sid, 0, "ggjhgjhgukgjhg")).json()["data"]
    assert step == {"next": "clarify", "prompt": sessions.CLARIFY_PROMPT, "qIdx": 0, "turn": 1}
    view = (await env.call("GET", f"/api/interview/sessions/{sid}")).json()["data"]
    assert view["current"] == {"qIdx": 0, "turn": 1} and view["questions"][0]["turns"][1]["kind"] == "clarify"
    await start(env, sid, 0, turn=1)
    step = (await answer(env, sid, 0, ";.;.;.", turn=1)).json()["data"]
    assert step == {"next": "question", "transition": "No problem, let's move on.", "qIdx": 1, "turn": 0}
    assert len(env.provider.requests) == calls  # no AI call for either non-answer
    q = (await env.db.interview_sessions.find_one({}))["questions"][0]
    assert q["evaluation"]["noClearAnswer"] and q["evaluation"]["scores"]["technical"] == 0 and q["evaluation"]["followUpsAsked"] == 0
    assert [t["answer"]["nonAnswer"] for t in q["turns"]] == [True, True]
    # the next question is written when it is started (the move-on had no evaluation)
    env.provider.push(smart)
    started = (await start(env, sid, 1)).json()["data"]
    assert started["question"]["text"] and data_section(env.provider.requests[-1].prompt, "previous") == {
        "answerType": "nonsense", "skipped": False, "noClearAnswer": True}
    # a real answer after the clarification is evaluated as the main answer
    step = (await answer(env, sid, 1, "mmm.l,.,l")).json()["data"]
    assert step["next"] == "clarify"
    await start(env, sid, 1, turn=1)
    env.provider.push(smart)
    step = (await answer(env, sid, 1, "I would profile the query and add an index on the filter column", turn=1)).json()["data"]
    assert step["next"] == "question"
    req = next(r for r in reversed(env.provider.requests) if "<<<DATA expected_points>>>" in r.prompt)
    assert "<<<DATA answer>>>" in req.prompt and data_section(req.prompt, "answer")["text"].startswith("I would profile")
    env.provider.push(smart)
    done = (await env.call("POST", f"/api/interview/sessions/{sid}/complete")).json()["data"]
    assert done["questions"][0]["evaluation"]["noClearAnswer"] is True and done["questions"][1]["evaluation"]["noClearAnswer"] is False


async def test_the_models_nonsense_is_handled_like_a_non_answer(env):
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)
    env.provider.push(lambda r: eval_answer(r, answer_type="nonsense", follow="Ignored follow-up about nothing?"))
    step = (await answer(env, sid, 0, "purple elephants dance quietly under the moon tonight")).json()["data"]
    assert step["next"] == "clarify"
    q = (await env.db.interview_sessions.find_one({}))["questions"][0]
    assert q["evaluation"] is None and q["turns"][0]["answer"]["nonAnswer"] is True


async def test_a_partial_answer_gets_a_grounded_follow_up_and_ungrounded_ones_are_retried(env):
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)
    env.provider.push(lambda r: eval_answer(r, follow="How would quantum blockchains scale across regions?"), probing())
    step = (await answer(env, sid, 0, "In my booking project I added Redis caching in front of the search")).json()["data"]
    assert step["next"] == "followup" and is_probe(step["prompt"])
    assert "did not build on anything the candidate actually said" in env.provider.requests[-1].prompt
    words = schemas.content_words(step["prompt"]) & schemas.content_words("In my booking project I added Redis caching in front of the search")
    assert words  # shares a content word with the candidate's answer


async def test_a_generic_follow_up_twice_is_dropped_and_the_interview_moves_on(env):
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)
    generic = lambda r: eval_answer(r, follow="Can you walk me through your approach in more detail?")  # noqa: E731
    env.provider.push(generic, generic)
    step = (await answer(env, sid, 0)).json()["data"]
    assert step["next"] == "question"  # the follow-up was dropped after the corrective retry
    q = (await env.db.interview_sessions.find_one({}))["questions"]
    assert [t["kind"] for t in q[0]["turns"]] == ["main"] and q[0]["evaluation"]["answerType"] == "partial"
    assert q[1]["text"]  # the salvaged evaluation's nextQuestion
    usage = await env.db.llm_usage.find_one({"feature": "interview_answer_eval"})
    assert usage["status"] == "partial" and usage["reject_reason"] == ["followup_generic"]


async def test_an_off_topic_answer_gets_a_redirect(env):
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)
    redirect = "I was asking about your interview question number one — how would you answer that one?"
    env.provider.push(lambda r: eval_answer(r, answer_type="off_topic", follow=redirect, covered=0))
    step = (await answer(env, sid, 0, "My favourite football team won the league again this season")).json()["data"]
    assert step == {"next": "followup", "prompt": redirect, "qIdx": 0, "turn": 1}
    await start(env, sid, 0, turn=1)
    env.provider.push(smart)
    await answer(env, sid, 0, turn=1)
    env.provider.push(smart)
    done = (await env.call("POST", f"/api/interview/sessions/{sid}/complete")).json()["data"]
    assert done["questions"][0]["evaluation"]["offTopic"] is True and done["questions"][0]["evaluation"]["answerType"] == "good"
    assert data_section(env.provider.requests[-1].prompt, "results")[0]["offTopic"] is True


async def test_a_good_answer_moves_on_even_if_the_model_asks_a_follow_up(env):
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)
    env.provider.push(lambda r: eval_answer(r, answer_type="good", follow=grounded_probe(r)))
    step = (await answer(env, sid, 0)).json()["data"]
    assert step["next"] == "question"
    assert [t["kind"] for t in (await env.db.interview_sessions.find_one({}))["questions"][0]["turns"]] == ["main"]


async def test_a_follow_up_is_asked_and_the_combined_evaluation_replaces_the_first(env):
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)
    env.provider.push(smart)
    await answer(env, sid, 0)
    await start(env, sid, 1)  # technical: up to 2 follow-ups
    env.provider.push(probing(covered=1))
    step = (await answer(env, sid, 1, "A first, shallow answer about the topic " * 2)).json()["data"]
    probe = step["prompt"]
    assert step == {"next": "followup", "prompt": probe, "qIdx": 1, "turn": 1} and is_probe(probe)
    first = (await env.db.interview_sessions.find_one({}))["questions"][1]["evaluation"]
    assert len(first["coveredPoints"]) == 1 and first["followUpsAsked"] == 1
    view = (await env.call("GET", f"/api/interview/sessions/{sid}")).json()["data"]
    assert view["current"] == {"qIdx": 1, "turn": 1}
    assert [t["kind"] for t in view["questions"][1]["turns"]] == ["main", "followup"]
    assert view["questions"][1]["turns"][1]["prompt"] == probe and view["questions"][1]["turns"][1]["timeLimitSec"] == 90
    assert "evaluation" not in view["questions"][1]
    early = await answer(env, sid, 2)  # not written yet / not the current turn
    assert early.status_code in (404, 409)
    started = (await start(env, sid, 1, turn=1)).json()["data"]
    assert started["turn"]["remainingSec"] == 90
    env.provider.push(lambda r: eval_answer(r, covered=3, transition="Alright, next one."))
    step = (await answer(env, sid, 1, "A deeper answer with a concrete example and details " * 2, turn=1)).json()["data"]
    assert step == {"next": "question", "transition": "Alright, next one.", "qIdx": 2, "turn": 0}
    req = env.provider.requests[-1]
    assert "<<<DATA followups_asked>>>" in req.prompt and data_section(req.prompt, "followups_asked") == [probe]
    assert data_section(req.prompt, "answer_1")["text"].startswith("A first")
    assert data_section(req.prompt, "answer_2")["text"].startswith("A deeper")
    combined = (await env.db.interview_sessions.find_one({}))["questions"][1]["evaluation"]
    assert len(combined["coveredPoints"]) == 3 and combined["followUpsAsked"] == 1  # replaced, not merged
    assert combined["promptRef"] == "interview_followup_eval@v2"


async def test_follow_up_limits_per_category_are_enforced_even_if_the_model_asks_for_more(env):
    data = await new_interview(env)
    sid = data["id"]
    asked = {}
    for i in range(len(data["questions"])):
        turn = 0
        while True:
            await start(env, sid, i, turn=turn)
            env.provider.push(probing())  # the model ALWAYS wants another follow-up
            step = (await answer(env, sid, i, turn=turn)).json()["data"]
            if step["next"] != "followup":
                break
            turn += 1
        asked[i] = turn
        if i == 0:
            assert "Follow-ups left for this question:\n1" in env.provider.requests[-2].prompt
            assert "Follow-ups left for this question:\n0" in env.provider.requests[-1].prompt
    assert [asked[i] for i in range(7)] == [1, 2, 2, 2, 2, 2, 1] == [cfg.MAX_FOLLOWUPS[c] for c in cfg.STRUCTURE]
    env.provider.push(smart)
    done = (await env.call("POST", f"/api/interview/sessions/{sid}/complete")).json()["data"]
    assert [q["evaluation"]["followUpsAsked"] for q in done["questions"]] == [1, 2, 2, 2, 2, 2, 1]
    assert [len(q["turns"]) for q in done["questions"]] == [2, 3, 3, 3, 3, 3, 2]
    results = data_section(env.provider.requests[-1].prompt, "results")
    assert [r["followUpsAsked"] for r in results] == [1, 2, 2, 2, 2, 2, 1]
    assert "needed prompting" in env.provider.requests[-1].prompt


async def test_a_follow_up_that_names_an_expected_point_is_rejected_and_retried(env):
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)

    def reveals(request):
        expected = data_section(request.prompt, "expected_points")
        return eval_answer(request, follow=f"You mentioned secret answers — could you also talk about {expected[2]}?")
    env.provider.push(reveals, probing())
    step = (await answer(env, sid, 0)).json()["data"]
    assert step["next"] == "followup" and is_probe(step["prompt"])
    assert "named or repeated an expected point" in env.provider.requests[-1].prompt  # the corrective retry
    stored = (await env.db.interview_sessions.find_one({}))["questions"][0]
    assert all(p not in json.dumps(stored["turns"], default=str) for p in stored["expectedPoints"])


async def test_skipping_a_follow_up_keeps_the_latest_evaluation(env):
    data = await new_interview(env)
    sid = data["id"]
    await start(env, sid, 0)
    env.provider.push(probing(covered=3, transition="Thanks for that."))
    await answer(env, sid, 0)
    before = (await env.db.interview_sessions.find_one({}))["questions"][0]["evaluation"]
    await start(env, sid, 0, turn=1)
    calls = len(env.provider.requests)
    step = (await answer(env, sid, 0, "", turn=1, skipped=True)).json()["data"]
    assert step == {"next": "question", "transition": "Thanks for that.", "qIdx": 1, "turn": 0}
    assert len(env.provider.requests) == calls  # no LLM call for a skip
    q = (await env.db.interview_sessions.find_one({}))["questions"][0]
    assert q["evaluation"]["scores"] == before["scores"] and len(q["evaluation"]["coveredPoints"]) == 3
    assert q["evaluation"]["followUpsAsked"] == 1 and q["turns"][1]["answer"]["skipped"] is True and q["status"] == "done"


async def test_skipped_or_empty_main_answers_score_zero_without_the_llm(env):
    data = await new_interview(env)
    sid = data["id"]
    calls = len(env.provider.requests)
    await start(env, sid, 0)
    res = await env.call("POST", f"/api/interview/sessions/{sid}/questions/0/turns/0/answer", body={"text": "   ", "source": "text"})
    assert res.json()["data"] == {"next": "question", "transition": sessions.DEFAULT_TRANSITION, "qIdx": 1, "turn": 0}
    assert len(env.provider.requests) == calls
    env.provider.push(smart)
    await start(env, sid, 1)  # written now (interview_next_question)
    assert data_section(env.provider.requests[-1].prompt, "previous") == {"answerType": None, "skipped": True, "noClearAnswer": False}
    await answer(env, sid, 1, "some text", skipped=True)
    assert len(env.provider.requests) == calls + 1
    stored = (await env.db.interview_sessions.find_one({}))["questions"]
    assert stored[0]["evaluation"]["skipped"] and stored[0]["evaluation"]["scores"] == {
        "technical": 0, "problemSolving": None, "clarity": 0, "confidence": None}
    assert stored[1]["evaluation"]["skipped"] and stored[1]["turns"][0]["answer"]["text"] == ""


async def test_speech_flow_with_wpm_and_fillers_over_all_turns(env):
    data = await new_interview(env, mode="video")
    sid = data["id"]
    await start(env, sid, 0)
    env.now.advance(60)
    env.provider.push(probing())
    spoken = "um so the cache " + "word " * 116  # 120 words incl. 2 fillers in 60 s
    step = (await answer(env, sid, 0, spoken, source="speech", durationSec=90)).json()["data"]
    assert step["next"] == "followup" and "transcribed by the browser" in env.provider.requests[-1].prompt
    await start(env, sid, 0, turn=1)
    env.now.advance(30)
    env.provider.push(smart)
    await answer(env, sid, 0, "um " + "more " * 59, source="speech", turn=1)  # 60 words incl. 1 filler in 30 s
    e = (await env.db.interview_sessions.find_one({}))["questions"][0]["evaluation"]
    assert (e["wpm"], e["fillerCount"], e["scores"]["confidence"]) == (120, 3, 70)  # 180 words / 90 s
    env.provider.push(smart)
    done = (await env.call("POST", f"/api/interview/sessions/{sid}/complete")).json()["data"]
    assert done["overall"]["confidence"] is not None
    assert [q["evaluation"]["skipped"] for q in done["questions"]] == [False] + [True] * 6
    assert done["questions"][0]["turns"][0]["answer"]["durationSec"] == 60.0  # client 90 s > server 60 s → 60 s


# ── limits, expiry, timing, ownership ─────────────────────────────────────────
async def test_one_in_progress_and_three_per_day(env):
    first = await new_interview(env)
    busy = await env.call("POST", "/api/interview/sessions", body={"roleId": CLOUD, "difficulty": "easy", "mode": "text"})
    assert (busy.status_code, busy.json()["code"], busy.json()["data"]["id"]) == (409, "INTERVIEW_IN_PROGRESS", first["id"])
    await env.call("POST", f"/api/interview/sessions/{first['id']}/abandon")
    for _ in range(2):
        s = await new_interview(env, role=CLOUD)
        await env.call("POST", f"/api/interview/sessions/{s['id']}/abandon")
    limited = await env.call("POST", "/api/interview/sessions", body={"roleId": CLOUD, "difficulty": "easy", "mode": "text"})
    assert (limited.status_code, limited.json()["code"]) == (429, "INTERVIEW_DAILY_LIMIT")
    env.now.advance(14 * 3600)  # past midnight in Karachi (19:00 UTC)
    assert (await new_interview(env, role=CLOUD))["status"] == "in_progress"


async def test_failed_generation_is_not_counted(env):
    env.provider.push(ProviderError(503, retryable=False), ProviderError(503, retryable=False))
    for _ in range(4):
        env.provider.push(ProviderError(503, retryable=False))
        res = await env.call("POST", "/api/interview/sessions", body={"roleId": CLOUD, "difficulty": "easy", "mode": "text"})
        assert res.status_code == 503
    env.provider.script.clear()
    assert (await new_interview(env))["status"] == "in_progress"


async def test_lazy_expiry_and_old_format_sessions_are_discarded(env):
    data = await new_interview(env)
    env.now.advance(cfg.EXPIRY_HOURS * 3600 + 1)
    res = await env.call("GET", f"/api/interview/sessions/{data['id']}")
    assert res.json()["data"]["status"] == "expired"
    late = await start(env, data["id"], 0)
    assert (late.status_code, late.json()["code"]) == (409, "INTERVIEW_EXPIRED")
    old = await env.db.interview_sessions.insert_one({  # one-answer-per-question format (before turns)
        "userId": USER, "roleTitle": "Old", "difficulty": "easy", "mode": "text", "status": "in_progress", "createdAt": env.now(),
        "questions": [{"idx": 0, "text": "Old question text here?", "category": "technical", "timeLimitSec": 120,
                       "expectedPoints": ["a", "b", "c"], "startedAt": None}], "answers": []})
    view = (await env.call("GET", f"/api/interview/sessions/{old.inserted_id}")).json()["data"]
    assert view["status"] == "expired" and view["questions"][0]["turns"][0]["prompt"] == "Old question text here?"
    assert (await new_interview(env, role=CLOUD))["status"] == "in_progress"


async def test_timing_and_grace(env):
    data = await new_interview(env)
    sid = data["id"]
    early = await answer(env, sid, 0)
    assert (early.status_code, early.json()["code"]) == (409, "TURN_NOT_STARTED")
    first = (await start(env, sid, 0)).json()["data"]["turn"]["startedAt"]
    env.now.advance(30)
    assert (await start(env, sid, 0)).json()["data"]["turn"]["startedAt"] == first  # set once
    env.now.advance(120 + cfg.GRACE_SEC - 30)  # exactly limit + grace: not late
    env.provider.push(smart)
    await answer(env, sid, 0)
    await start(env, sid, 1)
    env.now.advance(120 + cfg.GRACE_SEC + 1)
    env.provider.push(smart)
    await answer(env, sid, 1, durationSec=50)
    turns = [q["turns"][0]["answer"] for q in (await env.db.interview_sessions.find_one({}))["questions"][:2]]
    assert turns[0]["timeExceeded"] is False and turns[1]["timeExceeded"] is True and turns[1]["durationSec"] == 50.0
    again = await answer(env, sid, 1)
    assert (again.status_code, again.json()["code"]) == (409, "TURN_NOT_CURRENT")  # the conversation moved on
    wrong = await start(env, sid, 9)
    assert (wrong.status_code, wrong.json()["code"]) == (404, "TURN_NOT_FOUND")


async def test_ownership_and_delete(env):
    data = await new_interview(env)
    for method, path in (("GET", f"/api/interview/sessions/{data['id']}"),
                         ("POST", f"/api/interview/sessions/{data['id']}/questions/0/turns/0/start"),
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
    for path in ("/api/interview/roles", "/api/interview/sessions"):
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
    assert stored["questions"][0]["evalStatus"] == "failed" and stored["questions"][0]["status"] == "open"
    view = (await env.call("GET", f"/api/interview/sessions/{sid}")).json()["data"]
    assert view["current"] == {"qIdx": 0, "turn": 0} and view["questions"][0]["evalStatus"] == "failed"
    blocked = await env.call("POST", f"/api/interview/sessions/{sid}/complete")
    assert (blocked.status_code, blocked.json()["code"], blocked.json()["data"]) == (409, "EVALUATION_PENDING", {"qIdx": [0]})
    env.provider.push(probing())
    retried = (await answer(env, sid, 0)).json()["data"]
    assert retried["next"] == "followup"
    await start(env, sid, 0, turn=1)
    env.provider.push(ProviderError(503, retryable=False))
    assert (await answer(env, sid, 0, "A follow-up answer that fails first " * 2, turn=1)).status_code == 503
    env.provider.push(smart)
    again = await answer(env, sid, 0, "A follow-up answer that fails first " * 2, turn=1)
    assert again.json()["data"]["next"] == "question"
    env.provider.push(smart)
    done = await env.call("POST", f"/api/interview/sessions/{sid}/complete")
    assert done.status_code == 200 and done.json()["data"]["status"] == "completed"
    assert SECRET_ANSWER not in caplog.text and "caching layers" not in caplog.text and "fails first" not in caplog.text
    assert data["questions"][0]["text"] not in caplog.text and "You mentioned" not in caplog.text


async def test_a_failed_report_is_retried_by_completing_again(env):
    data = await new_interview(env)
    env.provider.push("not json", "still not json")
    first = (await env.call("POST", f"/api/interview/sessions/{data['id']}/complete")).json()["data"]
    assert first["status"] == "completed" and first["report"] == {"status": "failed", "code": "INTERVIEW_REPORT_FAILED"}
    assert all(q["evaluation"]["skipped"] for q in first["questions"])  # never written → skipped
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
        assert res["completed"] == 2 and len(res["trend"]) == 2 and res["latest"]["roleTitle"] == "Web Developer"
        assert "total" in res["latest"] and "technical" in res["latest"]
        deleted = await c.delete(f"/internal/users/{USER}/interviews", headers={"X-Internal-Key": settings.INTERNAL_API_KEY})
        assert deleted.json()["data"] == {"deleted": 2}
        assert (await c.delete(f"/internal/users/{USER}/interviews")).status_code == 401
    assert await env.db.interview_sessions.count_documents({}) == 0
