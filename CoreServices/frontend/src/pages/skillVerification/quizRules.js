// Module 7: framework-free rules for the skill-verification pages (unit-tested with `node --test`).

export const VERIFIED_PERCENT = 70;
export const ANSWER_MAX = 1000;
export const POLL_MS = 5000;
export const POLL_LIMIT = 36; // 3 minutes of polling every 5 s, then a "check back later" message
export const AUTOSAVE_MS = 1500;
export const SEARCH_FROM = 15; // a search box once the list is longer than this

export const SOURCE_LABELS = { manual: 'Profile', cv: 'CV', github: 'GitHub', learning: 'Learning path' };

const MESSAGES = {
  QUIZ_DAILY_LIMIT: "You have used today's attempts for this skill. Try again tomorrow.",
  QUIZ_UNAVAILABLE: 'Skill quizzes are not available right now. Please try again later.',
  QUIZ_GENERATION_FAILED: 'We could not create your quiz right now. Please try again in a moment; this try was not counted.',
  QUIZ_BUSY: 'Skill quizzes are busy right now. Please try again in a minute.',
  AI_DAILY_LIMIT: "You have used today's AI limit. It resets at midnight (US Pacific time).",
  SKILL_NOT_IN_PROFILE: 'Add this skill to your profile first.',
  NO_WEAK_SUBTOPICS: 'That quiz has no weak areas to practise.',
  QUIZ_NOT_FOUND: 'This quiz was not found.',
  QUIZ_EXPIRED: 'Time is up for this quiz. It was not scored.',
  QUIZ_ALREADY_SUBMITTED: 'This quiz was already submitted.',
  SKILL_NOT_QUIZZABLE: 'A quiz cannot be made for this skill.',
  VALIDATION_ERROR: 'Something in the request was not valid. Please try again.',
};

/** A user-facing message for an API error (server messages for these codes are already safe and specific). */
export const errorMessage = (err) => {
  if (!err) return '';
  if (err.code === 'QUIZ_BUSY' && err.retryAfterSeconds) {
    return `Skill quizzes are busy right now. Please try again in ${err.retryAfterSeconds} seconds.`;
  }
  if (err.code === 'QUIZ_DAILY_LIMIT' && err.message) return err.message;
  if (MESSAGES[err.code]) return MESSAGES[err.code];
  if (err.status >= 500 || !err.status) return 'Something went wrong on our side. Please try again shortly.';
  return err.message || 'Something went wrong. Please try again.';
};

/** Milliseconds the server clock is ahead of this browser's (from a response's serverTime). */
export const clockSkew = (serverTime, now = Date.now()) => {
  const t = Date.parse(serverTime);
  return Number.isFinite(t) ? t - now : 0;
};

/** Milliseconds left before expiresAt, on the server's clock. Never negative. */
export const remainingMs = (expiresAt, skew = 0, now = Date.now()) => Math.max(0, Date.parse(expiresAt) - (now + skew));

export const formatClock = (ms) => {
  const total = Math.ceil(ms / 1000);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
};

/** Is this answer given? (an MCQ choice, or non-blank text) */
export const isAnswered = (question, answer) => (question.type === 'mcq'
  ? Number.isInteger(answer?.choice)
  : Boolean(answer?.text && answer.text.trim()));

/** 1-based numbers of the unanswered questions. */
export const unansweredNumbers = (questions, answers) =>
  questions.map((q, i) => (isAnswered(q, answers[q.id]) ? null : i + 1)).filter(Boolean);

/** The answers map from the API's answers list. */
export const answersFromApi = (list = []) =>
  Object.fromEntries(list.map((a) => [a.questionId, { choice: a.choice ?? null, text: a.text || '' }]));

/** The API's answers list for the given question ids. */
export const answersToApi = (questions, answers, ids = null) => questions
  .filter((q) => (ids ? ids.has(q.id) : answers[q.id]))
  .map((q) => (q.type === 'mcq' ? { questionId: q.id, choice: answers[q.id]?.choice ?? null }
    : { questionId: q.id, text: (answers[q.id]?.text || '').slice(0, ANSWER_MAX) }));

/** The button for a skill row: { action: verify | resume | retry | grading, label, disabled, reason } */
export const skillAction = (row) => {
  if (row.inProgressAttemptId) return { action: 'resume', label: 'Resume', disabled: false };
  if (row.gradingAttemptId) return { action: 'grading', label: 'See grading', disabled: false };
  const used = row.verified || row.lastFull;
  const base = used ? { action: 'retry', label: 'Try again' } : { action: 'verify', label: 'Verify' };
  if (row.attemptsLeft.full <= 0) {
    return { ...base, disabled: true, reason: "No full quizzes left today for this skill. Try again tomorrow." };
  }
  return { ...base, disabled: false };
};

export const verifiedText = (percent) => (percent >= VERIFIED_PERCENT
  ? 'Verified'
  : `Not verified yet: ${VERIFIED_PERCENT} % or more verifies a skill`);

export const filterSkills = (rows, query) => {
  const q = query.trim().toLowerCase();
  return q ? rows.filter((r) => r.skill.toLowerCase().includes(q)) : rows;
};
