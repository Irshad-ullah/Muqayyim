import React, { useEffect, useRef, useState } from 'react';
import { skillKeyOf } from '../../components/VerifiedBadge.jsx';
import { useNavigate } from 'react-router-dom';
import { AlertTriangle, BookOpen, CheckCircle2, Loader2, Search } from 'lucide-react';
import Badge, { levelVariant } from '../../components/Badge.jsx';
import { skillVerificationService } from '../../services/skillVerificationService.js';
import { SEARCH_FROM, SOURCE_LABELS, errorMessage, filterSkills, roleResultText, skillAction } from './quizRules.js';

// Module 7 Part 5a: every profile skill (all sources) with its verified level, today's attempts left and the action.
// Starting a quiz can take 10-20 s (AI writes the questions): one start at a time, double clicks are ignored.

// Module 7/9: each skill shows which SELECTED careers need it ("Required for" / "Optional for"); a career filter puts
// that career's required skills first, then its optional ones, then the rest, and lists the required skills still
// missing with a "Learn" button. When career matching is unavailable the page says so and shows the skills only.
const forCareer = (row, careerId) => (row.neededFor || []).find((n) => n.professionId === careerId)?.kind;
const CAREER_ORDER = { required: 0, optional: 1 };
export const orderForCareer = (rows, careerId) => (!careerId ? rows : rows
  .map((row, i) => ({ row, i, rank: CAREER_ORDER[forCareer(row, careerId)] ?? 2 }))
  .sort((a, b) => a.rank - b.rank || a.i - b.i).map((x) => x.row));

// `highlight` (?skill=<name>): that skill is marked, scrolled to and focused (and kept visible while searching).
export default function MySkillsTab({ onConsentRequired, highlight }) {
  const navigate = useNavigate();
  const [state, setState] = useState({ kind: 'loading' });
  const [query, setQuery] = useState('');
  const [career, setCareer] = useState(''); // '' = all skills
  const [starting, setStarting] = useState(null); // skill being started
  const [error, setError] = useState('');
  const busy = useRef(false);
  const highlighted = useRef(null);
  const highlightKey = highlight ? skillKeyOf(highlight) : null;

  const load = () => skillVerificationService.listSkills()
    .then((res) => setState({ kind: 'ready', rows: res.data, limits: res.limits, careers: res.careers || [],
      matching: res.matching || 'ok' }))
    .catch((err) => {
      if (err.code === 'AI_CONSENT_REQUIRED') return onConsentRequired?.();
      return setState({ kind: 'error', message: errorMessage(err) });
    });

  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (state.kind === 'ready' && highlighted.current) {
      highlighted.current.scrollIntoView?.({ block: 'center' });
      highlighted.current.focus?.();
    }
  }, [state.kind]);

  const act = async (row) => {
    const { action } = skillAction(row);
    if (action === 'resume') return navigate(`/skill-verification/quiz/${row.inProgressAttemptId}`);
    if (action === 'grading') return navigate(`/skill-verification/quiz/${row.gradingAttemptId}`);
    if (busy.current) return undefined; // a start is already running
    busy.current = true;
    setStarting(row.skill);
    setError('');
    try {
      const attempt = await skillVerificationService.start({ skill: row.skill, mode: 'full' });
      return navigate(`/skill-verification/quiz/${attempt.id}`);
    } catch (err) {
      if (err.code === 'AI_CONSENT_REQUIRED') return onConsentRequired?.();
      setError(`${row.skill}: ${errorMessage(err)}`);
      if (err.code === 'QUIZ_DAILY_LIMIT') load();
      return undefined;
    } finally {
      busy.current = false;
      setStarting(null);
    }
  };

  if (state.kind === 'loading') return <p className="text-sm text-slate-500 py-4" role="status">Loading your skills…</p>;
  if (state.kind === 'error') return <div className="card p-6 mt-4" role="alert">{state.message}</div>;
  if (!state.rows.length) {
    return (
      <div className="card p-8 mt-4 text-center" data-testid="no-skills">
        <p className="text-slate-700">Your profile has no skills yet.</p>
        <p className="text-sm text-slate-500">Add skills in the Profile Builder or import your CV, then verify them here.</p>
      </div>
    );
  }

  const pinned = highlightKey && state.rows.find((r) => r.skillKey === highlightKey);
  let rows = orderForCareer(filterSkills(state.rows, query), career);
  if (pinned && !rows.includes(pinned)) rows = [pinned, ...rows];
  const careers = state.careers || [];
  const chosen = careers.find((c) => c.professionId === career);
  const learnPath = chosen?.learningPathId ? `/learning-paths/${chosen.learningPathId}` : '/career-matches';
  return (
    <div className="space-y-4 pt-4">
      <p className="text-xs text-slate-500">
        Per skill and day: {state.limits?.full ?? 3} full quizzes and {state.limits?.practice ?? 5} practice quizzes
        ({state.limits?.minutes ?? 30} minutes each).
      </p>
      {state.matching === 'unavailable' && (
        <p className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 flex items-center gap-2"
          role="status" data-testid="matching-unavailable">
          <AlertTriangle className="w-4 h-4" aria-hidden="true" />
          Career matching is unavailable right now, so we can&apos;t show which of your careers need each skill.
        </p>
      )}
      {careers.length > 0 && (
        <label className="flex items-center gap-2 text-sm text-slate-700">
          Show skills for
          <select value={career} onChange={(e) => setCareer(e.target.value)} className="input-field py-1 text-sm w-auto"
            data-testid="career-filter">
            <option value="">All skills</option>
            {careers.map((c) => <option key={c.professionId} value={c.professionId}>{c.title}</option>)}
          </select>
        </label>
      )}
      {chosen && Array.isArray(chosen.missingRequired) && (
        <div className={`card p-4 space-y-2 ${chosen.missingRequired.length ? 'border-rose-200 bg-rose-50/40' : 'border-emerald-200 bg-emerald-50/60'}`}
          data-testid="missing-box" data-state={chosen.missingRequired.length ? 'missing' : 'none'}>
          {!chosen.missingRequired.length ? (
            <p className="text-sm font-medium text-emerald-800 flex items-center gap-2" data-testid="no-missing">
              <CheckCircle2 className="w-4 h-4" aria-hidden="true" /> ✓ No missing skills for this career
            </p>
          ) : (
            <>
            <h3 className="text-sm font-semibold text-rose-800 flex items-center gap-2">
              <AlertTriangle className="w-4 h-4" aria-hidden="true" /> Missing for this career
            </h3>
            <ul className="space-y-1.5">
              {chosen.missingRequired.map((skill) => (
                <li key={skill} className="flex items-center justify-between gap-2 text-sm text-slate-800" data-testid="missing-skill">
                  {skill}
                  <button type="button" className="btn-secondary text-xs py-1 px-2 inline-flex items-center gap-1"
                    onClick={() => navigate(learnPath)} aria-label={`Learn ${skill}`}>
                    <BookOpen className="w-3 h-3" aria-hidden="true" /> Learn
                  </button>
                </li>
              ))}
            </ul>
            </>
          )}
        </div>
      )}
      {state.rows.length > SEARCH_FROM && (
        <label className="flex items-center gap-2 card px-3 py-2">
          <Search className="w-4 h-4 text-slate-400" aria-hidden="true" />
          <span className="sr-only">Search skills</span>
          <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search skills"
            className="flex-1 outline-none text-sm" data-testid="skill-search" />
        </label>
      )}
      {starting && (
        <div className="card p-4 flex items-center gap-2 text-sm text-indigo-800 bg-indigo-50" role="status" data-testid="preparing">
          <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
          Preparing your quiz for {starting}… This can take 10–20 seconds.
        </div>
      )}
      {error && <p className="text-sm text-red-700" role="alert" data-testid="start-error">{error}</p>}
      <ul className="space-y-2">
        {rows.map((row) => {
          const action = skillAction(row);
          const isHighlight = row.skillKey === highlightKey;
          return (
            <li key={row.skillKey} ref={isHighlight ? highlighted : undefined} tabIndex={isHighlight ? -1 : undefined}
              className={`card p-4 flex flex-wrap items-center gap-3 outline-none ${isHighlight ? 'ring-2 ring-indigo-500' : ''}`}
              data-testid="skill-row" data-highlighted={isHighlight ? 'true' : undefined}>
              <div className="flex-1 min-w-[12rem] space-y-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-medium text-slate-900">{row.skill}</span>
                  <span className="text-xs rounded-full bg-slate-100 text-slate-600 px-2 py-0.5" data-testid="source-chip">
                    {SOURCE_LABELS[row.source] || row.source}
                  </span>
                  {row.verified && (
                    <Badge variant={levelVariant(row.verified.level)} data-testid="level-badge">
                      {row.verified.level} · {Math.round(row.verified.score)} %
                    </Badge>
                  )}
                </div>
                {row.roleAssessment && <RoleResult result={row.roleAssessment} />}
                <NeededFor needed={row.neededFor} />
                <p className="text-xs text-slate-500" data-testid="attempts-left">
                  Today: {row.attemptsLeft.full} full and {row.attemptsLeft.practice} practice quizzes left
                </p>
                {action.disabled && action.reason && (
                  <p className="text-xs text-amber-700" id={`reason-${row.skillKey}`}>{action.reason}</p>
                )}
              </div>
              <button type="button" className={action.action === 'resume' ? 'btn-primary text-sm' : 'btn-secondary text-sm'}
                disabled={action.disabled || Boolean(starting)} onClick={() => act(row)}
                aria-describedby={action.disabled ? `reason-${row.skillKey}` : undefined}
                aria-label={`${action.label}: ${row.skill}`}>
                {starting === row.skill ? 'Preparing…' : action.label}
              </button>
            </li>
          );
        })}
      </ul>
      {rows.length === 0 && <p className="text-sm text-slate-500">No skill matches “{query}”.</p>}
    </div>
  );
}

function NeededFor({ needed }) {
  const required = (needed || []).filter((n) => n.kind === 'required').map((n) => n.title);
  const optional = (needed || []).filter((n) => n.kind === 'optional').map((n) => n.title);
  if (!required.length && !optional.length) return null;
  return (
    <div className="flex items-center gap-2 flex-wrap">
      {required.length > 0 && <Badge variant="intermediate" data-testid="required-for">Required for: {required.join(', ')}</Badge>}
      {optional.length > 0 && <Badge variant="neutral" data-testid="optional-for">Optional for: {optional.join(', ')}</Badge>}
    </div>
  );
}

const ROLE_OUTLINE = { strong: 'border-emerald-400 text-emerald-700', partial: 'border-amber-400 text-amber-700', gap: 'border-rose-400 text-rose-700' };

// A role-assessment result for one skill: an OUTLINED badge (the Verified badge is filled) on its own secondary line,
// after the Verified badge. It never means the skill is verified.
function RoleResult({ result }) {
  const date = result.gradedAt ? new Date(result.gradedAt).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) : '';
  return (
    <div className="flex items-center gap-2 flex-wrap" data-testid="role-result">
      <span className={`inline-flex items-center rounded-full border bg-white px-2 py-0.5 text-xs font-medium ${ROLE_OUTLINE[result.label] || 'border-slate-300 text-slate-600'}`}
        data-testid="role-badge" data-label={result.label}>
        {roleResultText(result)}
      </span>
      <span className="text-xs text-slate-500" data-testid="role-note">
        from {result.roleTitle} assessment{date ? `, ${date}` : ''}
      </span>
    </div>
  );
}
