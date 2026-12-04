"""Module 8: opt-in end-to-end check with the REAL Gemini interview key (never part of the normal run).

    pytest -m llm_live -k interview      (needs GEMINI_API_KEY_INTERVIEW in InterviewService/.env)

One text-mode interview (Web Development, easy): questions, five answers (canned; one deliberately weak, one
skipped), completion with the report. Runs on interview_db_test with the real limit values. Prints counts, check
names, the time and the four category scores only — never the key, questions or answers.
"""

import time
from pathlib import Path

import pytest
from dotenv import dotenv_values

from app.config.settings import settings
from app.services.interview import sessions
from app.services.llm import client as llm_client
from app.services.llm.client import LLMClient
from app.services.llm.providers.gemini import GeminiProvider
from tests.db_fixtures import real_db  # noqa: F401 — pytest fixture

pytestmark = pytest.mark.llm_live

USER = "llm-live-interview"
ANSWERS = [
    ("I would explain the request flow: the browser resolves DNS, opens a TCP and TLS connection, sends an HTTP request, "
     "the server routes it, runs the handler, queries the database and returns HTML or JSON with status codes and "
     "headers, and caching and a CDN reduce latency for static assets."),
    "I am not sure, maybe use a framework.",  # deliberately weak
    ("First I would reproduce the problem and read the browser console and network tab, then check the server logs, "
     "narrow it down with small changes, write a failing test, fix the cause rather than the symptom, and verify the "
     "fix in staging before deploying it."),
    None,  # skipped
    ("In my last project two teammates disagreed about an API design; I set up a short call, we listed the trade-offs, "
     "agreed on criteria, tried a small prototype and picked the simpler option, then documented the decision."),
]


async def test_live_text_interview_end_to_end(real_db, monkeypatch):  # noqa: F811
    key = dotenv_values(Path(__file__).resolve().parents[1] / ".env").get("GEMINI_API_KEY_INTERVIEW")
    if not key or settings.LLM_PROVIDER != "gemini":
        pytest.skip("GEMINI_API_KEY_INTERVIEW is not set in InterviewService/.env")
    monkeypatch.setattr(settings, "GEMINI_API_KEY_INTERVIEW", key)
    await llm_client.ensure_llm_indexes(real_db)
    await sessions.ensure_indexes(real_db)
    llm_client.use_llm_client(LLMClient(GeminiProvider(key, settings.LLM_MODEL, settings.LLM_BASE_URL), db=real_db))

    started = time.perf_counter()
    created = await sessions.create(real_db, USER, "Web Development", "easy", "text")
    assert [q["category"] for q in created["questions"]] == ["technical", "technical", "problem_solving",
                                                            "problem_solving", "behavioural"]
    sid = created["id"]
    for idx, text in enumerate(ANSWERS):
        await sessions.start_question(real_db, USER, sid, idx)
        if text is None:
            out = await sessions.answer(real_db, USER, sid, idx, "", "text", skipped=True)
        else:
            out = await sessions.answer(real_db, USER, sid, idx, text, "text", duration_sec=60)
        assert out["answer"]["evalStatus"] == "done"
    done = await sessions.complete(real_db, USER, sid)
    seconds = time.perf_counter() - started

    assert done["status"] == "completed"
    assert all(a["evalStatus"] == "done" for a in done["answers"])
    overall = done["overall"]
    for key_name in ("technical", "communication", "problemSolving", "total"):
        assert isinstance(overall[key_name], int) and 0 <= overall[key_name] <= 100
    assert overall["confidence"] is None  # text mode
    report = done["report"]
    assert report["status"] == "done"
    assert 3 <= len(report["strengths"]) <= 5 and 3 <= len(report["improvements"]) <= 5
    weak, strong = done["answers"][1]["scores"]["technical"], done["answers"][0]["scores"]["technical"]
    assert weak <= 20  # the short weak answer is capped

    usage = [u async for u in real_db["llm_usage"].find({}, {"feature": 1, "status": 1, "attempts": 1, "reject_reason": 1})]
    calls = [u for u in usage if u["status"] not in ("cached",)]
    checks = sorted({c for u in usage for c in (u.get("reject_reason") or [])})
    print(f"\nlive interview: gemini calls={len(calls)} (provider attempts {sum(u.get('attempts', 0) for u in calls)}), "
          f"retry checks={checks or 'none'}, total {seconds:.1f} s; scores technical={overall['technical']} "
          f"communication={overall['communication']} problemSolving={overall['problemSolving']} "
          f"confidence={overall['confidence']} (total {overall['total']}; strong answer technical {strong}, weak {weak})")
