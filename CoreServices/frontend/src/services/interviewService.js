// Mock interview (Module 8) — InterviewService /api/interview via the API Gateway. The signed-in user's own interviews
// only (the user id comes from the token on the server). Answers are sent as text; expected points never come back.
// Timeouts: like skillVerificationService there is no browser timeout — the gateway allows 120 s for creating a
// session, submitting an answer and completing (POST /api/interview/sessions*), so slow AI calls are not cut off.
import { apiError, apiFetch } from './apiErrors.js';
import { API_BASE_URL } from '../config/api.js';

const authHeaders = () => ({ Authorization: `Bearer ${localStorage.getItem('token')}`, 'Content-Type': 'application/json' });

const call = async (method, path, body, fallback) => {
  const res = await apiFetch(`${API_BASE_URL}/api/interview${path}`, {
    method, headers: authHeaders(), ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const error = apiError(res, data, fallback);
    error.retryAfterSeconds = data?.retryAfterSeconds || Number(res.headers.get('Retry-After')) || undefined;
    error.data = data?.data;
    throw error;
  }
  return data.data;
};

const id = (value) => encodeURIComponent(value);

export const interviewService = {
  status: () => call('GET', '/status', undefined, 'Could not check mock interviews'),
  // { roles: the selected careers still in the matches [{ roleId, title, requirements }], difficulties, modes,
  //   questionCount, structure, maxFollowUps, timeLimitSec, followUpTimeLimitSec, graceSec, maxPerDay, maxAnswerChars,
  //   config: { blockPaste } }
  roles: () => call('GET', '/roles', undefined, 'Could not load the interview options'),
  // { roleId, difficulty, mode } → the interview (questions without expected points); 403 ROLE_NOT_SELECTED
  create: (request) => call('POST', '/sessions', request, 'Could not start the interview'),
  list: () => call('GET', '/sessions', undefined, 'Could not load your interviews'),
  get: (sessionId) => call('GET', `/sessions/${id(sessionId)}`, undefined, 'Could not load the interview'),
  remove: (sessionId) => call('DELETE', `/sessions/${id(sessionId)}`, undefined, 'Could not delete the interview'),
  // Video mode: the current turn WITHOUT starting its clock (the interviewer speaks it first) → { question, turn }
  prepareTurn: (sessionId, idx, t) => call('POST', `/sessions/${id(sessionId)}/questions/${idx}/turns/${t}/prepare`, {},
    'Could not prepare the question'),
  // Turn 0 = the main question, then the follow-ups. → { question, turn: { …, remainingSec }, serverTime }
  startTurn: (sessionId, idx, t) => call('POST', `/sessions/${id(sessionId)}/questions/${idx}/turns/${t}/start`, {},
    'Could not start the question'),
  // { text, source: 'text' | 'speech', durationSec?, skipped? } → what comes next (never scores):
  // { next: 'followup', prompt, qIdx, turn } | { next: 'question', transition, qIdx, turn: 0 } | { next: 'complete', transition }
  answerTurn: (sessionId, idx, t, body) => call('POST', `/sessions/${id(sessionId)}/questions/${idx}/turns/${t}/answer`, body,
    'Could not submit your answer'),
  complete: (sessionId) => call('POST', `/sessions/${id(sessionId)}/complete`, {}, 'Could not finish the interview'),
  abandon: (sessionId) => call('POST', `/sessions/${id(sessionId)}/abandon`, {}, 'Could not end the interview'),
};

export default interviewService;
