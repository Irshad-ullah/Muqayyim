import React, { useEffect, useRef, useState } from 'react';
import { skillKeyOf } from '../../components/VerifiedBadge.jsx';
import { useNavigate } from 'react-router-dom';
import { Loader2, Search } from 'lucide-react';
import Badge, { levelVariant } from '../../components/Badge.jsx';
import { skillVerificationService } from '../../services/skillVerificationService.js';
import { SEARCH_FROM, SOURCE_LABELS, errorMessage, filterSkills, skillAction } from './quizRules.js';

// Module 7 Part 5a: every profile skill (all sources) with its verified level, today's attempts left and the action.
// Starting a quiz can take 10-20 s (AI writes the questions): one start at a time, double clicks are ignored.

// `highlight` (?skill=<name>): that skill is marked, scrolled to and focused (and kept visible while searching).
export default function MySkillsTab({ onConsentRequired, highlight }) {
  const navigate = useNavigate();
  const [state, setState] = useState({ kind: 'loading' });
  const [query, setQuery] = useState('');
  const [starting, setStarting] = useState(null); // skill being started
  const [error, setError] = useState('');
  const busy = useRef(false);
  const highlighted = useRef(null);
  const highlightKey = highlight ? skillKeyOf(highlight) : null;

  const load = () => skillVerificationService.listSkills()
    .then((res) => setState({ kind: 'ready', rows: res.data, limits: res.limits }))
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
  let rows = filterSkills(state.rows, query);
  if (pinned && !rows.includes(pinned)) rows = [pinned, ...rows];
  return (
    <div className="space-y-4 pt-4">
      <p className="text-xs text-slate-500">
        Per skill and day: {state.limits?.full ?? 3} full quizzes and {state.limits?.practice ?? 5} practice quizzes
        ({state.limits?.minutes ?? 30} minutes each).
      </p>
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
