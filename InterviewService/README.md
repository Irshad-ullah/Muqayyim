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
  `GET /status`, `GET /domains`, `POST /sessions`, `GET /sessions`, `GET|DELETE /sessions/{id}`,
  `POST /sessions/{id}/questions/{idx}/start`, `POST /sessions/{id}/answers/{idx}`, `POST /sessions/{id}/complete`,
  `POST /sessions/{id}/abandon`. Answers arrive as text (typed, or transcribed in the browser); there is no audio.
- Internal (X-Internal-Key; blocked at the gateway): `GET /internal/users/{userId}/interview-summary` (Module 9),
  `DELETE /internal/users/{userId}/interviews` (account deletion; CoreServices calls it).

## Interview rules

`app/config/interview.py`: 8 domains, easy / medium / hard, 5 questions (2 technical, 2 problem_solving,
1 behavioural), 120 s per question + 15 s grace, 3 interviews per Asia/Karachi day, one in progress, expired after
2 hours (lazily). Prompts: `interview_questions@v1`, `interview_answer_eval@v1`, `interview_report@v1`. Scoring in
`app/services/interview/scoring.py` (pure functions; formulas in its docstring). Expected points are never returned
by a public route. Logs hold ids, lengths, durations and check names only.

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
