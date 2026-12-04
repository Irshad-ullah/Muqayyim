"""Module 8: opt-in end-to-end check with the REAL Gemini interview key (never part of the normal run).

    pytest -m llm_live -k interview      (needs GEMINI_API_KEY_INTERVIEW in InterviewService/.env)

One adaptive, conversational text-mode interview for a selected career (Web Developer with its requirement skills;
Core's role lookup is replaced by that fixed role), easy: the plan + question 1, then each question written from the
previous evaluation; main answers (the warm-up names a specific project, two are deliberately vague so the
interviewer probes, one is gibberish → clarification, one is skipped), follow-up answers when asked (one follow-up
skipped), completion with the report. Runs on interview_db_test with the real limit values (on LLM_RATE_LIMITED it waits Retry-After and posts
again). Prints counts, check names, the time and the four category scores only — never the key, questions or answers.
"""

import asyncio
import time
from pathlib import Path

import pytest
from dotenv import dotenv_values

from app.config import interview as cfg
from app.config.settings import settings
from app.services import core_client
from app.services.interview import sessions
from app.services.llm import client as llm_client
from app.services.llm.client import LLMClient
from app.services.llm.providers.gemini import GeminiProvider
from tests.db_fixtures import real_db  # noqa: F401 — pytest fixture

pytestmark = pytest.mark.llm_live

USER = "llm-live-interview"
ROLE = {"roleId": "curated:web-developer", "title": "Web Developer",
        "requirements": ["JavaScript", "React", "Node.js", "SQL", "HTTP", "Git", "CSS"]}
VAGUE = "I would just use the usual approach for that, it depends on the project really."
ANSWERS = [
    ("I enjoyed building a small booking website with React and Node.js; I designed the API, wrote the database "
     "schema and learned a lot about handling errors and deployments with a teammate."),
    VAGUE,  # technical — vague, so a follow-up is likely
    ("The browser resolves DNS, opens a TCP and TLS connection, sends an HTTP request, the server routes it, runs the "
     "handler, queries the database and returns HTML or JSON with status codes and headers; caching and a CDN help."),
    "ggjhgjhgukgjhg",  # gibberish → "Sorry, I didn't quite catch that…" (no AI call)
    None,  # skipped
    ("First I would reproduce the problem, read the console and network tab, check the server logs, narrow it down "
     "with small changes, write a failing test, fix the cause and verify the fix in staging before deploying it."),
    ("Two teammates disagreed about an API design; I set up a short call, we listed the trade-offs, agreed on "
     "criteria, tried a small prototype, picked the simpler option and documented the decision."),
]
CLARIFIED = ("I would start by measuring where the time goes, then fix the slowest part first, for example a missing "
             "database index or a large image, and check the result again with the same measurement.")
FOLLOW_UP = ("I would split it into steps: first measure the problem, then choose a concrete technique such as an "
             "index, a cache or a smaller component, and finally test it with real data and monitor the result.")


async def paced(call, waits):
    """The real per-minute limit (LLM_RPM) is kept: on LLM_RATE_LIMITED wait Retry-After and post again (a failed
    evaluation may be re-posted). waits collects the seconds waited."""
    for _ in range(6):
        try:
            return await call()
        except sessions.InterviewError as exc:
            if exc.code != "LLM_RATE_LIMITED":
                raise
            waits.append(int(exc.retry_after or 30))
            await asyncio.sleep(waits[-1] + 1)
    return await call()


async def test_live_conversational_interview_end_to_end(real_db, monkeypatch):  # noqa: F811
    key = dotenv_values(Path(__file__).resolve().parents[1] / ".env").get("GEMINI_API_KEY_INTERVIEW")
    if not key or settings.LLM_PROVIDER != "gemini":
        pytest.skip("GEMINI_API_KEY_INTERVIEW is not set in InterviewService/.env")
    monkeypatch.setattr(settings, "GEMINI_API_KEY_INTERVIEW", key)

    async def selected_role(user_id, role_id=None):
        return [dict(ROLE)] if role_id in (None, ROLE["roleId"]) else []
    monkeypatch.setattr(core_client, "get_interview_roles", selected_role)
    await llm_client.ensure_llm_indexes(real_db)
    await sessions.ensure_indexes(real_db)
    llm_client.use_llm_client(LLMClient(GeminiProvider(key, settings.LLM_MODEL, settings.LLM_BASE_URL), db=real_db))

    started, waits, followups, skipped_followup, clarified = time.perf_counter(), [], 0, False, 0
    created = await paced(lambda: sessions.create(real_db, USER, ROLE["roleId"], "easy", "text"), waits)
    assert created["roleTitle"] == "Web Developer"
    assert [q["category"] for q in created["questions"]] == cfg.STRUCTURE and len(created["questions"]) == 7
    sid = created["id"]
    for idx, text in enumerate(ANSWERS):
        turn = 0
        await paced(lambda: sessions.start_turn(real_db, USER, sid, idx, 0), waits)
        if text is None:
            step = await paced(lambda: sessions.answer_turn(real_db, USER, sid, idx, 0, "", "text", skipped=True), waits)
        else:
            step = await paced(lambda: sessions.answer_turn(real_db, USER, sid, idx, 0, text, "text", duration_sec=60), waits)
        while step["next"] in ("followup", "clarify"):
            turn = step["turn"]
            if step["next"] == "clarify":
                clarified += 1
                assert step["prompt"] == sessions.CLARIFY_PROMPT
                await sessions.start_turn(real_db, USER, sid, idx, turn)
                step = await paced(lambda: sessions.answer_turn(real_db, USER, sid, idx, turn, CLARIFIED, "text",
                                                                duration_sec=50), waits)
                continue
            followups += 1
            assert step["qIdx"] == idx and 0 < len(step["prompt"]) <= 300
            await sessions.start_turn(real_db, USER, sid, idx, turn)
            if not skipped_followup and turn == 1 and idx >= 3:  # skip one follow-up: ends the question
                skipped_followup = True
                step = await sessions.answer_turn(real_db, USER, sid, idx, turn, "", "text", skipped=True)
            else:
                step = await paced(lambda: sessions.answer_turn(real_db, USER, sid, idx, turn, FOLLOW_UP, "text",
                                                                duration_sec=45), waits)
        assert step["next"] == ("complete" if idx == 6 else "question")
        assert sum(1 for t in (await real_db["interview_sessions"].find_one({}))["questions"][idx]["turns"]
                   if t["kind"] == "followup") <= cfg.MAX_FOLLOWUPS[cfg.STRUCTURE[idx]]
    done = await paced(lambda: sessions.complete(real_db, USER, sid), waits)
    if (done.get("report") or {}).get("code") == "LLM_RATE_LIMITED":  # the report is stored as failed; complete retries it
        waits.append(61)
        await asyncio.sleep(61)
        done = await sessions.complete(real_db, USER, sid)
    seconds = time.perf_counter() - started

    assert done["status"] == "completed"
    stored = await real_db["interview_sessions"].find_one({})
    expected_text = [p for q in stored["questions"] for p in q["expectedPoints"]]
    probes = [t["prompt"] for q in stored["questions"] for t in q["turns"] if t["kind"] == "followup"]
    assert all(p not in probe for p in expected_text for probe in probes)  # never names an expected point
    assert followups >= 1, "the interviewer asked no follow-up to the vague answers"
    assert clarified == 1, "the gibberish answer did not get a clarification"
    later = [q["text"] or "" for q in stored["questions"][1:]]
    referenced = [i + 2 for i, t in enumerate(later) if "booking" in t.lower()]
    assert all(q["text"] for q in stored["questions"]) and len(stored["plan"]) == 7
    overall = done["overall"]
    for key_name in ("technical", "communication", "problemSolving", "total"):
        assert isinstance(overall[key_name], int) and 0 <= overall[key_name] <= 100
    assert overall["confidence"] is None  # text mode
    report = done["report"]
    assert report["status"] == "done"
    assert 3 <= len(report["strengths"]) <= 5 and 3 <= len(report["improvements"]) <= 5
    per_q = [q["evaluation"]["followUpsAsked"] for q in done["questions"]]

    usage = [u async for u in real_db["llm_usage"].find({}, {"feature": 1, "status": 1, "attempts": 1, "reject_reason": 1})]
    calls = [u for u in usage if u["status"] not in ("cached",)]
    by_feature = {f: sum(1 for u in calls if u["feature"] == f) for f in sorted({u["feature"] for u in calls})}
    checks = sorted({c for u in usage for c in (u.get("reject_reason") or [])})
    print(f"\nlive interview: gemini calls={len(calls)} {by_feature} (provider attempts {sum(u.get('attempts', 0) for u in calls)}), "
          f"follow-ups per question={per_q}, clarifications={clarified}, later questions referring to the booking project="
          f"{referenced or 'none'}, answer types={[q['evaluation'].get('answerType') for q in done['questions']]}, retry checks={checks or 'none'}, rate-limit waits={waits or 'none'}, "
          f"total {seconds:.1f} s; scores technical={overall['technical']} communication={overall['communication']} "
          f"problemSolving={overall['problemSolving']} confidence={overall['confidence']} (total {overall['total']})")
