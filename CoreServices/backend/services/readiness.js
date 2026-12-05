import {
  LEARNING_NO_GAP_MATCH, LEVELS, MAX_PER_SKILL_RULE, MAX_RECOMMENDATIONS, WEAK_INTERVIEW_CATEGORY, WEIGHTS,
} from '../config/readiness.js';

// Module 9 — Career Readiness Dashboard: pure scoring and advice (no I/O; unit-tested in tests/readiness.test.js).
// Each component is { score: 0–100 | null, status, details }:
//   measured     a real number from the user's own results
//   not_started  nothing yet → 0
//   not_needed   learning only: no path, but the match is already ≥ LEARNING_NO_GAP_MATCH → 100
//   unavailable  the source could not be reached; match / proof unavailable → readiness null (never a misleading
//                number); interview unavailable → counted as 0 with a note

export const MEASURED = 'measured';
export const NOT_STARTED = 'not_started';
export const NOT_NEEDED = 'not_needed';
export const UNAVAILABLE = 'unavailable';

export const keyOf = (name) => String(name || '').trim().replace(/\s+/g, ' ').toLowerCase(); // = skillKeyOf (Module 7)
const round = (n) => Math.round(n);

export const levelOf = (readiness) =>
  (readiness === null || readiness === undefined ? null : LEVELS.find((l) => readiness >= l.min)?.label ?? null);

/** Weighted sum of the four components, rounded; null when match or proof could not be determined. */
export const readinessOf = (components) => {
  if ([components.match, components.proof].some((c) => !c || c.status === UNAVAILABLE)) return null;
  let total = 0;
  for (const [name, weight] of Object.entries(WEIGHTS)) total += weight * (components[name]?.score ?? 0);
  return round(total);
};

/** The member (source) of a merged career-match result that is this profession, else the first one. */
export const roleMember = (detail, professionId) =>
  (detail?.members || []).find((m) => m.profession_id === professionId) || (detail?.members || [])[0] || null;

// Every skill name that satisfies a requirement row: the row, the user's skill that matched it, a group's options.
export const rowNames = (row) => [row.name, row.via?.name, ...(row.group?.alternatives || [])].filter(Boolean);
const heldName = (row) => row.via?.name || row.name;

export const matchComponent = ({ listEntry, detail, available, gone = false }) => {
  const score = listEntry?.score ?? detail?.score;
  if (gone || !available || typeof score !== 'number') {
    return { score: null, status: UNAVAILABLE,
      details: { note: gone || available ? 'This career is no longer in your matches.' : 'Career matching is temporarily unavailable.' } };
  }
  return { score: round(score), status: MEASURED, details: { rank: detail?.rank ?? listEntry?.rank ?? null } };
};

/**
 * Proof: the latest graded role assessment (source role_assessment); otherwise the share of the role's required
 * skills verified by a skill quiz (source verified_skills); none → 0 not_started. Without a role assessment the
 * required skills come from the career-match detail; when that is unavailable, proof is unavailable.
 */
export const proofComponent = ({ assessment, member, verifiedKeys, skillsChangedAt = null }) => {
  if (assessment) {
    // Shown only (the score is unchanged): the assessment predates the user's latest skill change.
    const stale = skillsChangedAt && assessment.gradedAt && new Date(skillsChangedAt) > new Date(assessment.gradedAt);
    return { score: round(assessment.result?.percent ?? 0), status: MEASURED,
      details: { source: 'role_assessment', assessedAt: assessment.gradedAt, attemptId: String(assessment._id),
        ...(stale ? { note: `assessment taken ${dayMonth(assessment.gradedAt)}, before your latest profile change` } : {}) } };
  }
  if (!member) return { score: null, status: UNAVAILABLE, details: { note: 'Career matching is temporarily unavailable.' } };
  const required = member.required || [];
  const verified = required.filter((row) => rowNames(row).some((n) => verifiedKeys.has(keyOf(n)))).length;
  if (!required.length || !verified) {
    return { score: 0, status: NOT_STARTED, details: { source: null, verified: 0, required: required.length } };
  }
  return { score: round((100 * verified) / required.length), status: MEASURED,
    details: { source: 'verified_skills', verified, required: required.length } };
};

/** Learning: the path's progress; no path → not_needed (100) when the match is already high, else 0 not_started. */
export const learningComponent = ({ path, progress, matchScore }) => {
  if (path) {
    return { score: progress.percent, status: MEASURED,
      details: { pathId: String(path._id), completed: progress.completed, total: progress.total } };
  }
  if (typeof matchScore === 'number' && matchScore >= LEARNING_NO_GAP_MATCH) {
    return { score: 100, status: NOT_NEEDED, details: { pathId: null, note: `Your match is ${LEARNING_NO_GAP_MATCH}% or more.` } };
  }
  return { score: 0, status: NOT_STARTED, details: { pathId: null } };
};

/** Interview: the mean total of the last 3 interviews for this career (InterviewService byRole). */
export const interviewComponent = ({ available, roleEntry }) => {
  if (!available) {
    return { score: 0, status: UNAVAILABLE,
      details: { count: null, note: 'Mock interview results are temporarily unavailable; counted as 0 for now.' } };
  }
  if (!roleEntry || typeof roleEntry.avgLast3Total !== 'number') {
    return { score: 0, status: NOT_STARTED, details: { count: roleEntry?.completed || 0 } };
  }
  return { score: round(roleEntry.avgLast3Total), status: MEASURED,
    details: { count: roleEntry.completed, lastCompletedAt: roleEntry.lastCompletedAt } };
};

const dedupe = (items, nameOf) => {
  const seen = new Set();
  return items.filter((item) => {
    const k = keyOf(nameOf(item));
    if (!k || seen.has(k)) return false;
    seen.add(k);
    return true;
  });
};

const dayMonth = (value) => new Date(value).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'Asia/Karachi' });
const fraction = (s) => `${+Number(s.earned ?? 0).toFixed(1)}/${+Number(s.total ?? 0).toFixed(1)}`;

/**
 * Strengths and gaps of one career, consistent with each other (no skill in both). A skill counts as HELD only when
 * it is in the user's CURRENT merged profile skills (`heldKeys`, skill keys); an old quiz or role-assessment result
 * of a skill the user removed is not a strength.
 *   gaps:      missing required skills; a role-assessment "strong" skill that is NOT held (with a note and an
 *              "Add to my skills" action); role-assessment "gap" / "partial" skills (unless quiz-verified and held)
 *   strengths: quiz-verified skills of the career that are held (with level); held required skills not yet verified;
 *              role-assessment "strong" skills that are held — none of them already a gap
 * `heldKeys` null = every skill counts as held (older callers).
 */
export const strengthsAndGaps = ({ member, verifiedSkills, assessment, heldKeys = null, roleTitle = '' }) => {
  const held = (name) => !heldKeys || heldKeys.has(keyOf(name));
  const rows = [...(member?.required || []), ...(member?.optional || [])];
  const roleKeys = new Set(rows.flatMap(rowNames).map(keyOf));
  const verifiedHeld = verifiedSkills.filter((v) => held(v.skill) && roleKeys.has(v.skillKey || keyOf(v.skill)));
  const verifiedKeys = new Set(verifiedHeld.map((v) => v.skillKey || keyOf(v.skill)));
  const bySkill = assessment?.result?.bySkill || [];
  const strongNotHeld = new Map(bySkill.filter((s) => s.label === 'strong' && !held(s.skill)).map((s) => [keyOf(s.skill), s]));
  const addNote = (s) => ({ note: `not in your profile, but you scored Strong (${fraction(s)}) in the ${roleTitle || 'role'} assessment`,
    action: { label: 'Add to my skills', skill: s.skill } });

  const gaps = dedupe([
    ...(member?.required || []).filter((r) => r.status === 'missing').map((r) => {
      const strong = rowNames(r).map((n) => strongNotHeld.get(keyOf(n))).find(Boolean);
      return { skill: r.name, source: 'missing', ...(strong ? addNote(strong) : {}) };
    }),
    ...[...strongNotHeld.values()].map((s) => ({ skill: s.skill, source: 'role_assessment', label: 'strong', percent: s.percent,
      ...addNote(s) })),
    ...bySkill.filter((s) => (s.label === 'gap' || s.label === 'partial') && !verifiedKeys.has(keyOf(s.skill)))
      .map((s) => ({ skill: s.skill, source: 'role_assessment', label: s.label, percent: s.percent })),
  ], (g) => g.skill);
  // A missing any-of group that a strong-not-held skill belongs to is listed once (the group, with the note).
  const covered = new Set(gaps.filter((g) => g.source === 'missing' && g.action).map((g) => keyOf(g.action.skill)));
  const finalGaps = gaps.filter((g) => !(g.source === 'role_assessment' && g.label === 'strong' && covered.has(keyOf(g.skill))));
  const gapKeys = new Set(finalGaps.flatMap((g) => [keyOf(g.skill), ...(g.action ? [keyOf(g.action.skill)] : [])]));

  const strengths = [];
  for (const v of verifiedHeld) strengths.push({ skill: v.skill, source: 'verified', level: v.level });
  for (const row of member?.required || []) {
    if (row.status === 'matched' && held(heldName(row)) && !rowNames(row).some((n) => verifiedKeys.has(keyOf(n)))) {
      strengths.push({ skill: heldName(row), source: 'held' });
    }
  }
  for (const s of bySkill) if (s.label === 'strong' && held(s.skill)) strengths.push({ skill: s.skill, source: 'role_assessment', percent: s.percent });
  return { strengths: dedupe(strengths, (x) => x.skill).filter((x) => !gapKeys.has(keyOf(x.skill))), gaps: finalGaps };
};

/** Strengths only (see strengthsAndGaps). */
export const strengthsOf = (args) => strengthsAndGaps(args).strengths;
/** Gaps only (see strengthsAndGaps). */
export const gapsOf = (args) => strengthsAndGaps({ verifiedSkills: [], ...args }).gaps;

const CATEGORY_LABELS = { technical: 'technical accuracy', communication: 'communication',
  problemSolving: 'problem solving', confidence: 'confidence' };

/**
 * Rule-based advice for one career, in this order, at most MAX_RECOMMENDATIONS:
 *  1. a missing required skill → Learn X (open the learning path, or create one from the career matches)
 *  2. a learning path that is not complete → Continue your learning path (c of t done)
 *  3. a held required skill that is not verified (and not "strong" in the latest role assessment) → Verify X
 *  4. no role assessment → Take the role assessment
 *  5. no interview for the career → Practise an interview for {role}; else the lowest latest category < 50 →
 *     Practise an interview — focus on {category}. Skipped while interview results are unavailable.
 * Rules 1 and 3 give at most MAX_PER_SKILL_RULE items each.
 */
export const recommendationsOf = ({ role, member, path, progress, verifiedSkills, assessment, interview }) => {
  const out = [];
  const pathAction = path ? { label: 'Open learning path', path: `/learning-paths/${path._id}` } : null;
  const verified = new Set(verifiedSkills.map((v) => v.skillKey || keyOf(v.skill)));

  for (const row of (member?.required || []).filter((r) => r.status === 'missing').slice(0, MAX_PER_SKILL_RULE)) {
    out.push({ type: 'learn_skill', title: `Learn ${row.name}`, reason: `${role.title} requires ${row.name}, and it is not in your profile yet.`,
      action: pathAction || { label: 'Create a learning path', path: '/career-matches' } });
  }
  if (path && progress && progress.completed < progress.total) {
    out.push({ type: 'continue_learning', title: `Continue your learning path (${progress.completed} of ${progress.total} done)`,
      reason: 'Finishing the modules closes the skill gaps for this career.', action: pathAction });
  }
  // Skills already rated "strong" in this career's latest role assessment get no "Verify X" (partial / gap still do).
  // This changes advice only: a role assessment never counts as a verified skill.
  const strong = new Set((assessment?.result?.bySkill || []).filter((s) => s.label === 'strong').map((s) => keyOf(s.skill)));
  const unverified = (member?.required || [])
    .filter((r) => r.status === 'matched' && !rowNames(r).some((n) => verified.has(keyOf(n)) || strong.has(keyOf(n))));
  for (const row of unverified.slice(0, MAX_PER_SKILL_RULE)) {
    const skill = heldName(row);
    out.push({ type: 'verify_skill', title: `Verify ${skill}`, reason: 'A skill quiz turns a listed skill into proof.',
      action: { label: 'Take the skill quiz', path: `/skill-verification?skill=${encodeURIComponent(skill)}` } });
  }
  if (!assessment) {
    out.push({ type: 'role_assessment', title: 'Take the role assessment', reason: `Tests the key skills of ${role.title} in one quiz.`,
      action: { label: 'Start the role assessment',
        path: `/skill-verification?tab=roles&role=${encodeURIComponent(role.professionId)}` } });
  }
  if (interview.available) {
    const entry = interview.roleEntry;
    if (!entry) {
      out.push({ type: 'interview', title: `Practise an interview for ${role.title}`,
        reason: 'A mock interview shows how you explain your skills.', action: { label: 'Start a mock interview', path: '/interview' } });
    } else {
      const weakest = Object.entries(CATEGORY_LABELS)
        .map(([k, label]) => ({ label, score: entry.latest?.[k] }))
        .filter((c) => typeof c.score === 'number')
        .sort((a, b) => a.score - b.score)[0];
      if (weakest && weakest.score < WEAK_INTERVIEW_CATEGORY) {
        out.push({ type: 'interview_focus', title: `Practise an interview — focus on ${weakest.label}`,
          reason: `Your latest ${weakest.label} score was ${round(weakest.score)}.`,
          action: { label: 'Start a mock interview', path: '/interview' } });
      }
    }
  }
  return out.slice(0, MAX_RECOMMENDATIONS);
};

export const SELECT_CAREER = Object.freeze({
  type: 'select_career', title: 'Choose a career to work towards',
  reason: 'Readiness is measured for the careers you select from your matches.',
  action: { label: 'Open career matches', path: '/career-matches' },
});

/** Run fn over items with at most `limit` running at once; results in input order (allSettled shape). */
export const mapLimit = async (items, limit, fn) => {
  const results = new Array(items.length);
  let next = 0;
  const worker = async () => {
    while (next < items.length) {
      const i = next++;
      try {
        results[i] = { status: 'fulfilled', value: await fn(items[i], i) };
      } catch (reason) {
        results[i] = { status: 'rejected', reason };
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return results;
};
