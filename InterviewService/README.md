# InterviewService (Module 8 — Mock Interview)

FastAPI microservice on port **8100** with its own database (**interview_db**) and its own Gemini key
(`GEMINI_API_KEY_INTERVIEW`, no fallback). Phase 1 is the skeleton only: health, authentication through CoreServices,
the AI-consent check and the LLM client copied from AIServices. No interview features yet.

## Run

```powershell
cd InterviewService
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env      # then fill in INTERNAL_API_KEY, JWT_SECRET (same as CoreServices) and GEMINI_API_KEY_INTERVIEW
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

The API Gateway proxies `/api/interview/*` to `INTERVIEW_SERVICE_URL` (default `http://127.0.0.1:8100`).

## Endpoints

- `GET /health` — service and database state, whether the interview key is set (never its value).
- `/api/interview/*` (JWT from CoreServices **and** the current AI consent) — see `app/routes/interview.py`:
  `GET /status`, `GET /roles`, `POST /sessions`, `GET /sessions`, `GET|DELETE /sessions/{id}`,
  `POST /sessions/{id}/questions/{idx}/turns/{t}/start`, `POST /sessions/{id}/questions/{idx}/turns/{t}/answer`, `POST /sessions/{id}/complete`,
  `POST /sessions/{id}/abandon`. Answers arrive as text (typed, or transcribed in the browser); there is no audio.
- Internal (X-Internal-Key; blocked at the gateway): `GET /internal/users/{userId}/interview-summary` (Module 9),
  `DELETE /internal/users/{userId}/interviews` (account deletion; CoreServices calls it).

## Interview rules

Interviews are for the user's selected careers that are still in their matches (CoreServices
`GET /internal/users/{userId}/interview-roles`: roleId, title, up to 10 requirement skills; otherwise 403
`ROLE_NOT_SELECTED`). `app/config/interview.py`: easy / medium / hard; 7 main questions in interview order
(behavioural warm-up, 3 technical of increasing depth, 2 problem_solving, behavioural close); adaptive follow-ups
(at most technical 2 / problem_solving 2 / behavioural 1, enforced in code; 90 s each); 120 s per main question + 15 s
grace, 3 interviews per Asia/Karachi day, one in progress, expired after 2 hours (lazily).
`INTERVIEW_USER_DAILY_QUOTA` (default 60 LLM calls) and `INTERVIEW_BLOCK_PASTE` (default false) in `.env`. Prompts:
`interview_questions@v4` (a 7-slot plan + question 1 only), `interview_answer_eval@v3` / `interview_followup_eval@v2`
(answerType, scores, a grounded follow-up or null, transition, private note, the next question),
`interview_next_question@v1` (fallback), `interview_report@v3` (answer types, follow-ups, notes). Non-answers are
detected in code (one clarification, then move on with 0). Scoring in
`app/services/interview/scoring.py` (pure functions; formulas in its docstring). Expected points are never returned
by a public route. All API datetimes are timezone-aware UTC (`+00:00`; tz_aware Mongo client); each started,
unanswered question carries `remainingSec`, which the room counts down from. Logs hold ids, lengths, durations and check names only.

## Auth and consent

`app/middleware/auth.py` (adapted from AIServices): the JWT is checked with `JWT_SECRET`, then the user's live state is
read from CoreServices `GET /internal/users/:id/auth-state` (X-Internal-Key; cached `AUTH_CACHE_TTL_SECONDS`;
CoreServices down with no cache → 503 `AUTH_UNAVAILABLE`). `require_ai_consent` uses its `aiConsent` field → 403
`AI_CONSENT_REQUIRED` when false.

## LLM

`app/services/llm/` is copied from `AIServices/backend/app/services/llm/` (each file says so in its first line; keep in
sync manually). One key profile, `interview`; a missing key → 503 `INTERVIEW_KEY_MISSING`. `llm_limits`, `llm_cache`
and `llm_usage` live in `interview_db`. Per-user daily quota: `INTERVIEW_USER_DAILY_QUOTA` (25).

## Tests

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

Tests never reach Gemini (the adapter is blocked; `FakeProvider` is used) and use the throwaway database
`interview_db_test`. `scripts/run_all_tests` runs this suite too.
