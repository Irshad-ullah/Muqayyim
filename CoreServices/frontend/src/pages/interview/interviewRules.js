// Module 8: framework-free rules of the mock interview pages (unit-tested with `node --test`).

export const ANSWER_MAX = 3000;
export const CATEGORY_LABELS = { technical: 'Technical', problem_solving: 'Problem-solving', behavioural: 'Behavioural' };
export const STATUS_LABELS = { in_progress: 'In progress', completed: 'Completed', abandoned: 'Abandoned', expired: 'Expired' };
export const SCORE_CARDS = [
  { key: 'technical', label: 'Technical' },
  { key: 'communication', label: 'Communication' },
  { key: 'problemSolving', label: 'Problem-Solving' },
  { key: 'confidence', label: 'Confidence' },
];

const MESSAGES = {
  INTERVIEW_DAILY_LIMIT: "You have used today's mock interviews. Try again tomorrow.",
  INTERVIEW_IN_PROGRESS: 'You already have an interview in progress. Resume it or end it first.',
  INTERVIEW_GENERATION_FAILED: 'We could not prepare your interview questions right now. Please try again; this try was not counted.',
  INTERVIEW_EVALUATION_FAILED: "We couldn't evaluate this answer right now.",
  INTERVIEW_KEY_MISSING: 'Mock interviews are not available right now. Please try again later.',
  LLM_DISABLED: 'Mock interviews are not available right now. Please try again later.',
  LLM_RATE_LIMITED: 'Mock interviews are busy right now. Please try again in a minute.',
  LLM_QUOTA_EXCEEDED: "You have used today's AI limit. It resets at midnight (US Pacific time).",
  LLM_TIMEOUT: 'The AI took too long to respond. Please try again.',
  INTERVIEW_EXPIRED: 'This interview expired (it was open for more than 2 hours).',
  INTERVIEW_NOT_FOUND: 'This interview was not found.',
  EVALUATION_PENDING: 'Some answers still need to be evaluated. Retry them first.',
};

export const errorMessage = (err) => {
  if (!err) return '';
  if (err.code === 'INTERVIEW_DAILY_LIMIT' && err.message) return err.message;
  if (err.code === 'LLM_RATE_LIMITED' && err.retryAfterSeconds) {
    return `Mock interviews are busy right now. Please try again in ${err.retryAfterSeconds} seconds.`;
  }
  if (MESSAGES[err.code]) return MESSAGES[err.code];
  if (err.status >= 500 || !err.status) return 'Something went wrong on our side. Please try again shortly.';
  return err.message || 'Something went wrong. Please try again.';
};

/** The question to show: the first one without an evaluated answer (a failed evaluation stays current). */
export const currentIndex = (session) => {
  const done = new Set((session.answers || []).filter((a) => a.evalStatus === 'done').map((a) => a.qIdx));
  const next = session.questions.findIndex((q) => !done.has(q.idx));
  return next === -1 ? session.questions.length : next;
};

export const clockSkew = (serverTime, now = Date.now()) => {
  const t = Date.parse(serverTime);
  return Number.isFinite(t) ? t - now : 0;
};

/** Seconds left on a started question (never negative), on the server's clock. */
export const remainingSec = (startedAt, timeLimitSec, skew = 0, now = Date.now()) => {
  const start = Date.parse(startedAt);
  if (!Number.isFinite(start)) return timeLimitSec;
  return Math.max(0, Math.ceil((start + timeLimitSec * 1000 - (now + skew)) / 1000));
};

export const formatClock = (sec) => `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`;

export const formatDate = (value) => (value
  ? new Date(value).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : '');

/** Totals of completed interviews, oldest first (for the trend line). */
export const trendPoints = (history) => history
  .filter((s) => s.status === 'completed' && Number.isInteger(s.overall?.total))
  .sort((a, b) => Date.parse(a.completedAt || a.createdAt) - Date.parse(b.completedAt || b.createdAt))
  .map((s, i) => ({ n: i + 1, total: s.overall.total, date: formatDate(s.completedAt || s.createdAt) }));

/** A score card's text: an integer, or "N/A in text mode" for confidence without speech. */
export const scoreText = (key, value) => (value === null || value === undefined
  ? (key === 'confidence' ? 'N/A in text mode' : '—') : String(value));
