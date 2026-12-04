import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Check, RotateCcw, X } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import Badge from '../../components/Badge.jsx';
import { interviewService } from '../../services/interviewService.js';
import InterviewShell, { isConsentError, useAiConsent } from './InterviewShell.jsx';
import { CATEGORY_LABELS, SCORE_CARDS, errorMessage, formatDate, scoreText } from './interviewRules.js';

// Module 8 Phase 3: /interview/report/:id — the scores (overall + four categories; confidence is not measured in text
// mode), the AI summary, strengths and improvements, and every question with the whole conversation (main answer,
// each follow-up and its answer, "needed prompting (n)") and its evaluation. A failed
// report can be retried (calling complete again only rewrites the report).

const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);

export default function InterviewReportPage() {
  const { id } = useParams();
  const { consent, consentChanged, needConsent } = useAiConsent();
  const [state, setState] = useState({ kind: 'loading' });

  useEffect(() => {
    if (consent.kind !== 'granted') return;
    setState({ kind: 'loading' });
    interviewService.get(id).then((session) => setState({ kind: 'ready', session }))
      .catch((err) => (isConsentError(err) ? needConsent() : setState({ kind: 'error', message: errorMessage(err) })));
  }, [id, consent.kind, needConsent]);

  const s = state.session;
  return (
    <InterviewShell title="Interview report" back consent={consent} consentChanged={consentChanged}>
      {state.kind === 'loading' && <p className="text-sm text-slate-500" role="status">Loading the report…</p>}
      {state.kind === 'error' && <div className="card p-6" role="alert">{state.message}</div>}
      {s && s.status !== 'completed' && (
        <div className="card p-6 space-y-2" data-testid="no-report">
          <p className="text-sm text-slate-700">
            {s.status === 'in_progress' ? 'This interview is still in progress.' : 'This interview was not completed, so it has no report.'}
          </p>
          {s.status === 'in_progress' && <Link to={`/interview/session/${s.id}`} className="btn-primary text-sm inline-block">Resume interview</Link>}
        </div>
      )}
      {s?.status === 'completed' && (
        <Report session={s} onUpdated={(next) => setState({ kind: 'ready', session: next })} onConsentRequired={needConsent} />
      )}
    </InterviewShell>
  );
}

function Report({ session, onUpdated, onConsentRequired }) {
  const [retry, setRetry] = useState({ busy: false, error: '' });
  const o = session.overall || {};
  const chart = SCORE_CARDS.filter((c) => Number.isInteger(o[c.key])).map((c) => ({ name: c.label, score: o[c.key] }));
  const report = session.report || { status: 'failed' };

  const retryReport = async () => {
    setRetry({ busy: true, error: '' });
    try {
      const next = await interviewService.complete(session.id);
      setRetry({ busy: false, error: next.report?.status === 'done' ? '' : 'The report could not be written yet. Please try again later.' });
      onUpdated(next);
    } catch (err) {
      if (isConsentError(err)) return onConsentRequired();
      setRetry({ busy: false, error: errorMessage(err) });
    }
    return undefined;
  };

  return (
    <div className="space-y-5" data-testid="report">
      <p className="text-sm text-slate-600">
        {session.roleTitle} · {cap(session.difficulty)} · {cap(session.mode)} mode · {formatDate(session.completedAt || session.createdAt)}
      </p>

      <section className="card p-6 space-y-4" aria-labelledby="scores-title">
        <h2 id="scores-title" className="sr-only">Scores</h2>
        <div className="flex items-baseline gap-2">
          <span className="text-4xl font-bold text-slate-900" data-testid="overall-total">{Number.isInteger(o.total) ? o.total : '—'}</span>
          <span className="text-sm text-slate-500">/ 100 overall</span>
        </div>
        {session.speech && (
          <p className="text-sm text-slate-600" data-testid="speaking-pace">
            Speaking pace: {session.speech.wpm} words per minute · {session.speech.fillerCount} filler
            word{session.speech.fillerCount === 1 ? '' : 's'} in your spoken answers
          </p>
        )}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {SCORE_CARDS.map((c) => (
            <div key={c.key} className="rounded-xl border border-slate-200 p-3" data-testid={`score-${c.key}`}>
              <p className="text-xs text-slate-500">{c.label}</p>
              <p className={`font-semibold ${o[c.key] === null || o[c.key] === undefined ? 'text-sm text-slate-400' : 'text-xl text-slate-900'}`}>
                {scoreText(c.key, o[c.key])}
              </p>
            </div>
          ))}
        </div>
        {chart.length > 0 && (
          <div className="h-56" data-testid="score-chart">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chart} margin={{ top: 8, right: 16, bottom: 0, left: -16 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="score" name="Score" fill="#4f46e5" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>

      {report.status === 'done' ? (
        <section className="card p-6 space-y-4" aria-labelledby="summary-title" data-testid="report-text">
          <h2 id="summary-title" className="font-semibold text-slate-900">Summary</h2>
          <p className="text-sm text-slate-700">{report.summary}</p>
          <div className="grid sm:grid-cols-2 gap-4">
            <div>
              <h3 className="text-sm font-semibold text-emerald-800 mb-1">Strengths</h3>
              <ul className="list-disc pl-5 text-sm text-slate-700 space-y-1" data-testid="strengths">
                {(report.strengths || []).map((x, i) => <li key={i}>{x}</li>)}
              </ul>
            </div>
            <div>
              <h3 className="text-sm font-semibold text-amber-800 mb-1">To improve</h3>
              <ul className="list-disc pl-5 text-sm text-slate-700 space-y-1" data-testid="improvements">
                {(report.improvements || []).map((x, i) => <li key={i}>{x}</li>)}
              </ul>
            </div>
          </div>
        </section>
      ) : (
        <section className="card p-6 space-y-2" role="alert" data-testid="report-failed">
          <p className="text-sm text-slate-700">Your scores are saved, but the written report could not be prepared.</p>
          <button type="button" className="btn-primary text-sm inline-flex items-center gap-1" onClick={retryReport} disabled={retry.busy}>
            <RotateCcw className="w-4 h-4" aria-hidden="true" /> {retry.busy ? 'Writing the report…' : 'Retry report'}
          </button>
          {retry.error && <p className="text-sm text-red-700">{retry.error}</p>}
        </section>
      )}

      <section className="space-y-3" aria-labelledby="questions-title">
        <h2 id="questions-title" className="font-semibold text-slate-900">Your answers</h2>
        {session.questions.map((q) => {
          const e = q.evaluation || { skipped: true };
          const turns = q.turns || [];
          const prompted = e.followUpsAsked ?? turns.filter((t) => t.kind === 'followup').length;
          const late = turns.some((t) => t.answer?.timeExceeded);
          return (
            <article key={q.idx} className="card p-5 space-y-3" data-testid="question-review">
              <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                <span>Question {q.idx + 1}</span>
                <Badge variant="intermediate">{CATEGORY_LABELS[q.category] || q.category}</Badge>
                {e.skipped && <Badge variant="not_yet">Skipped</Badge>}
                {e.noClearAnswer && <Badge variant="not_yet" data-testid="no-clear-answer">No clear answer</Badge>}
                {e.offTopic && <Badge variant="developing" data-testid="off-topic">Off topic</Badge>}
                {e.scaffolded && <Badge variant="developing" data-testid="needed-hint">Needed a hint</Badge>}
                {prompted > 0 && <Badge variant="developing" data-testid="needed-prompting">Needed prompting ({prompted})</Badge>}
                {late && <Badge variant="developing">Time exceeded</Badge>}
              </div>
              <ol className="space-y-3" aria-label={`Conversation for question ${q.idx + 1}`}>
                {turns.length === 0 && <li className="text-sm italic text-slate-500">Not reached</li>}
                {turns.map((t) => (
                  <li key={t.t} className="space-y-1" data-testid={`turn-${t.kind}`}>
                    {t.kind === 'main' && <h3 className="font-medium text-slate-900">{t.prompt}</h3>}
                    {t.kind === 'followup' && (
                      <p className="text-sm text-slate-800"><span className="font-medium text-indigo-700">Follow-up: </span>{t.prompt}</p>
                    )}
                    {['clarify', 'scaffold', 'rephrase', 'offer'].includes(t.kind) && <p className="text-sm italic text-slate-600">Interviewer: {t.prompt}</p>}
                    {t.answer && !t.answer.skipped && (
                      <div className="border-l-2 border-indigo-200 pl-3">
                        <p className="text-xs font-medium text-slate-500">
                          Your answer{t.answer.source === 'speech' ? ' (spoken)' : ''}
                          {t.answer.source === 'speech' && Number.isInteger(t.answer.wpm) && (
                            <span className="font-normal" data-testid="answer-delivery">
                              {' '}· {t.answer.wpm} wpm · {t.answer.fillerCount ?? 0} filler word{t.answer.fillerCount === 1 ? '' : 's'}
                            </span>
                          )}
                        </p>
                        <p className="text-sm text-slate-700 whitespace-pre-wrap">{t.answer.text}</p>
                      </div>
                    )}
                    {t.answer?.skipped && <p className="text-xs italic text-slate-500 pl-3">Skipped</p>}
                    {!t.answer && <p className="text-xs italic text-slate-500 pl-3">Not answered</p>}
                  </li>
                ))}
              </ol>
              {(e.coveredPoints?.length > 0 || e.missedPoints?.length > 0) && (
                // Always visible (a collapsed list made the feedback below look like the points).
                <div className="text-sm" data-testid="strong-answer">
                  <p className="font-medium text-slate-700">A strong answer would cover:</p>
                  <ul className="mt-1 space-y-1">
                    {(e.coveredPoints || []).map((p, i) => (
                      <li key={`c${i}`} className="flex gap-2 text-emerald-800" data-testid="point-covered">
                        <Check className="w-4 h-4 mt-0.5 shrink-0" aria-hidden="true" /><span className="sr-only">Covered: </span>{p}
                      </li>
                    ))}
                    {(e.missedPoints || []).map((p, i) => (
                      <li key={`m${i}`} className="flex gap-2 text-slate-600" data-testid="point-missed">
                        <X className="w-4 h-4 mt-0.5 shrink-0 text-rose-600" aria-hidden="true" /><span className="sr-only">Missed: </span>{p}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {e.feedback && (
                <div className="text-sm bg-slate-50 rounded-lg p-3" data-testid="feedback">
                  <p className="font-medium text-slate-700">Feedback</p>
                  <p className="text-slate-700">{e.feedback}</p>
                </div>
              )}
            </article>
          );
        })}
      </section>

      <div className="flex flex-wrap gap-2">
        <Link to="/interview" className="btn-secondary text-sm">Back to interviews</Link>
        <Link to="/interview" className="btn-primary text-sm">Start another</Link>
      </div>
    </div>
  );
}
