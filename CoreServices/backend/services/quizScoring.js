// Module 7: server-side quiz scoring (pure; no I/O).
//
// Weights 1 / 2 / 3 by difficulty (easy / medium / hard; AIServices sends the weight with each question).
// MCQ: the full weight when the chosen option (a display index, mapped back through the shuffle `order`) is the
// correct one, else 0. Short answer: the AI score (covered / total key points, 0-1) × weight.
// percent = earned / total × 100 (1 decimal). The same per sub-topic; a sub-topic under 60 % is weak.
// Levels (full quizzes): ≥ 85 Advanced, 70–84 Intermediate (both verified), 50–69 Developing, < 50 Not yet.

export const WEAK_BELOW = 60;
export const LEVELS = [
  { min: 85, level: 'Advanced', verified: true },
  { min: 70, level: 'Intermediate', verified: true },
  { min: 50, level: 'Developing', verified: false },
  { min: 0, level: 'Not yet', verified: false },
];
export const VERIFIED_LEVELS = LEVELS.filter((l) => l.verified).map((l) => l.level);

const round = (n, digits = 2) => Math.round(n * 10 ** digits) / 10 ** digits;
export const percentOf = (earned, total) => (total > 0 ? round((100 * earned) / total, 1) : 0);
export const levelFor = (percent) => LEVELS.find((l) => percent >= l.min).level;
export const isVerifiedLevel = (level) => VERIFIED_LEVELS.includes(level);

/** The original option index a display index points at (undefined for no / invalid choice). */
export const originalIndex = (question, displayIndex) => {
  if (!Number.isInteger(displayIndex) || displayIndex < 0 || displayIndex >= (question.order || []).length) return undefined;
  return question.order[displayIndex];
};

/** Display index of the correct option (shown after grading). */
export const correctDisplayIndex = (question) => (question.order || []).indexOf(question.correctIndex);

/**
 * questions: stored attempt questions; answers: [{questionId, choice, text}];
 * shortGrades: Map questionId → {score, covered, total, coveredKeyPoints, feedback} from AIServices;
 * mode: 'full' | 'practice' (practice gets no level).
 */
export const scoreAttempt = (questions, answers, shortGrades, mode) => {
  const answerOf = new Map((answers || []).map((a) => [a.questionId, a]));
  const perQuestion = questions.map((q) => {
    const a = answerOf.get(q.id);
    if (q.type === 'mcq') {
      const correct = originalIndex(q, a?.choice) === q.correctIndex;
      return { questionId: q.id, type: q.type, subtopic: q.subtopic, max: q.weight, earned: correct ? q.weight : 0, correct };
    }
    const g = shortGrades.get(q.id) || { score: 0, covered: 0, total: (q.keyPoints || []).length, coveredKeyPoints: [], feedback: '' };
    const score = Math.min(1, Math.max(0, Number(g.score) || 0));
    return { questionId: q.id, type: q.type, subtopic: q.subtopic, max: q.weight, earned: round(score * q.weight),
      score, covered: g.covered, total: g.total, coveredKeyPoints: g.coveredKeyPoints || [], feedback: g.feedback || '' };
  });
  const earned = round(perQuestion.reduce((n, p) => n + p.earned, 0));
  const total = perQuestion.reduce((n, p) => n + p.max, 0);
  const groups = new Map();
  for (const p of perQuestion) {
    const g = groups.get(p.subtopic) || { subtopic: p.subtopic, earned: 0, total: 0 };
    g.earned = round(g.earned + p.earned);
    g.total += p.max;
    groups.set(p.subtopic, g);
  }
  const bySubtopic = [...groups.values()].map((g) => {
    const percent = percentOf(g.earned, g.total);
    return { ...g, percent, weak: percent < WEAK_BELOW };
  });
  const weakSubtopics = bySubtopic.filter((g) => g.weak).sort((a, b) => a.percent - b.percent).map((g) => g.subtopic);
  const percent = percentOf(earned, total);
  return { earned, total, percent, level: mode === 'full' ? levelFor(percent) : undefined, bySubtopic, weakSubtopics, perQuestion };
};
