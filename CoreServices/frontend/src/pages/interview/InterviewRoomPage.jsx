import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Clock, Loader2, RotateCcw } from 'lucide-react';
import Badge from '../../components/Badge.jsx';
import { interviewService } from '../../services/interviewService.js';
import InterviewShell, { ConfirmDialog, isConsentError, useAiConsent, useLeaveWarning } from './InterviewShell.jsx';
import { ANSWER_MAX, CATEGORY_LABELS, clockSkew, currentIndex, errorMessage, formatClock, remainingSec } from './interviewRules.js';

// Module 8 Phase 3: /interview/session/:id — the interview room (text mode). One question at a time: the question is
// started (server timestamp) when it is shown, the countdown runs on the server's clock, and at 0 the current text is
// submitted automatically. No scores or feedback between questions; after the last one the interview is completed and
// the report opens. After a reload the room resumes at the first question without an evaluated answer.

export default function InterviewRoomPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { consent, consentChanged, needConsent } = useAiConsent();
  const [state, setState] = useState({ kind: 'loading' });

  useEffect(() => {
    if (consent.kind !== 'granted') return;
    setState({ kind: 'loading' });
    interviewService.get(id).then((session) => {
      if (session.status === 'completed') navigate(`/interview/report/${session.id}`, { replace: true });
      else setState({ kind: 'ready', session });
    }).catch((err) => (isConsentError(err) ? needConsent() : setState({ kind: 'error', message: errorMessage(err) })));
  }, [id, consent.kind, navigate, needConsent]);

  const s = state.session;
  return (
    <InterviewShell title={s ? `${s.domain} interview` : 'Mock Interview'} back consent={consent} consentChanged={consentChanged}>
      {state.kind === 'loading' && <p className="text-sm text-slate-500" role="status">Loading the interview…</p>}
      {state.kind === 'error' && <div className="card p-6" role="alert">{state.message}</div>}
      {s && s.status !== 'in_progress' && (
        <div className="card p-6 space-y-2" role="alert" data-testid="closed">
          <p className="font-medium text-slate-900">
            {s.status === 'expired' ? 'This interview expired (it was open for more than 2 hours).' : 'This interview was ended.'}
          </p>
          <Link to="/interview" className="btn-primary text-sm inline-block">Back to interviews</Link>
        </div>
      )}
      {s?.status === 'in_progress' && <Room session={s} onConsentRequired={needConsent} />}
    </InterviewShell>
  );
}

const failedAnswer = (session, idx) => (session.answers || []).find((a) => a.qIdx === idx && a.evalStatus === 'failed');
const retryable = (err) => err.status === 503 || err.status === 504 || err.status === 429 || err.code === 'INTERVIEW_EVALUATION_FAILED';

function Room({ session, onConsentRequired }) {
  const navigate = useNavigate();
  const total = session.questions.length;
  const [index, setIndex] = useState(() => currentIndex(session));
  // phase: starting → answering → evaluating → (next question | failed) … → finishing (complete) → report
  const [phase, setPhase] = useState(() => (failedAnswer(session, currentIndex(session)) ? 'failed' : 'starting'));
  const [text, setText] = useState(() => failedAnswer(session, currentIndex(session))?.text || '');
  const [question, setQuestion] = useState(null);
  const [skew, setSkew] = useState(0);
  const [remaining, setRemaining] = useState(null);
  const [timeUp, setTimeUp] = useState(false);
  const [error, setError] = useState('');
  const [ending, setEnding] = useState({ open: false, busy: false });
  const textRef = useRef(text);
  const sending = useRef(false);
  const autoFired = useRef(false);
  const heading = useRef(null);

  textRef.current = text;
  useLeaveWarning(!['finishing', 'left'].includes(phase));

  const fail = useCallback((err, nextPhase) => {
    if (isConsentError(err)) return onConsentRequired();
    setError(errorMessage(err));
    setPhase(nextPhase);
    return undefined;
  }, [onConsentRequired]);

  const finish = useCallback(async () => {
    setPhase('finishing');
    setError('');
    try {
      await interviewService.complete(session.id);
      navigate(`/interview/report/${session.id}`, { replace: true });
    } catch (err) {
      fail(err, 'finish-error');
    }
  }, [session.id, navigate, fail]);

  // Show (start) the current question; the server keeps the first start time, so a reload resumes the countdown.
  useEffect(() => {
    if (phase !== 'starting') return undefined;
    if (index >= total) {
      finish();
      return undefined;
    }
    let live = true;
    interviewService.startQuestion(session.id, index).then(({ question: q, serverTime }) => {
      if (!live) return;
      const s = clockSkew(serverTime);
      autoFired.current = false;
      setQuestion(q);
      setSkew(s);
      setRemaining(remainingSec(q.startedAt, q.timeLimitSec, s));
      setTimeUp(false);
      setPhase('answering');
      heading.current?.focus();
    }).catch((err) => live && fail(err, 'start-error'));
    return () => { live = false; };
  }, [phase, index, total, session.id, finish, fail]);

  const send = useCallback(async ({ skip = false } = {}) => {
    if (sending.current) return;
    sending.current = true;
    const answerText = skip ? '' : textRef.current;
    setPhase('evaluating');
    setError('');
    try {
      await interviewService.answer(session.id, index, { text: answerText, source: 'text', skipped: skip || !answerText.trim() });
      setText('');
      setQuestion(null);
      setIndex((i) => i + 1);
      setPhase('starting');
    } catch (err) {
      if (err.code === 'ALREADY_ANSWERED') {
        setText('');
        setIndex((i) => i + 1);
        setPhase('starting');
      } else if (!isConsentError(err) && retryable(err)) {
        setError(err.code && err.code !== 'INTERVIEW_EVALUATION_FAILED' ? errorMessage(err) : '');
        setPhase('failed');
      } else {
        fail(err, 'answering');
      }
    } finally {
      sending.current = false;
    }
  }, [session.id, index, fail]);

  // Countdown on the server's clock; at 0 "Time's up" and the current text is submitted (once per question).
  useEffect(() => {
    if (phase !== 'answering' || !question) return undefined;
    const tick = () => {
      const left = remainingSec(question.startedAt, question.timeLimitSec, skew);
      setRemaining(left);
      if (left <= 0 && !autoFired.current) {
        autoFired.current = true;
        setTimeUp(true);
        send();
      }
    };
    tick();
    const handle = setInterval(tick, 1000);
    return () => clearInterval(handle);
  }, [phase, question, skew, send]);

  const endInterview = async () => {
    setEnding({ open: true, busy: true });
    try {
      await interviewService.abandon(session.id);
      setPhase('left');
      navigate('/interview', { replace: true });
    } catch (err) {
      setEnding({ open: false, busy: false });
      fail(err, phase);
    }
  };

  const q = question || session.questions[Math.min(index, total - 1)];
  const low = remaining !== null && remaining <= 30;
  const showQuestion = ['answering', 'evaluating', 'failed', 'start-error'].includes(phase) && index < total;

  return (
    <div className="space-y-4" data-testid="interview-room">
      {showQuestion && (
        <>
          <div className="card p-3 flex flex-wrap items-center gap-3 justify-between">
            <span className="text-sm text-slate-600" data-testid="progress">Question {index + 1} of {total}</span>
            {['answering', 'evaluating'].includes(phase) && remaining !== null && (
              <span className={`inline-flex items-center gap-1 font-mono text-lg ${timeUp || low ? 'text-red-700' : 'text-slate-800'}`}
                role="timer" aria-live={timeUp || low ? 'assertive' : 'off'} data-testid="timer"
                aria-label={timeUp ? "Time's up" : `Time left ${formatClock(remaining)}`}>
                <Clock className="w-4 h-4" aria-hidden="true" /> {timeUp ? "Time's up" : formatClock(remaining)}
              </span>
            )}
          </div>

          <section className="card p-5 space-y-4" aria-labelledby="question-heading">
            <Badge variant="intermediate" data-testid="question-category">{CATEGORY_LABELS[q.category] || q.category}</Badge>
            <h2 id="question-heading" ref={heading} tabIndex={-1} className="text-lg font-medium text-slate-900 outline-none"
              data-testid="question-text">
              {q.text}
            </h2>
            <div className="space-y-1">
              <label htmlFor="answer" className="text-sm font-medium text-slate-700">Your answer</label>
              <textarea id="answer" rows={8} maxLength={ANSWER_MAX} value={text} disabled={phase !== 'answering'}
                onChange={(e) => setText(e.target.value.slice(0, ANSWER_MAX))} aria-describedby="answer-count"
                className="w-full rounded-xl border border-slate-300 p-3 text-sm disabled:bg-slate-50" />
              <p id="answer-count" className="text-xs text-slate-500 text-right" data-testid="char-count">{text.length} / {ANSWER_MAX}</p>
            </div>
          </section>
        </>
      )}

      {phase === 'evaluating' && (
        <p className="text-sm text-slate-600 flex items-center gap-2" role="status" data-testid="evaluating">
          <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> Evaluating your answer…
        </p>
      )}
      {phase === 'failed' && (
        <div className="card p-4 space-y-2 border-amber-200 bg-amber-50" role="alert" data-testid="eval-failed">
          <p className="text-sm text-amber-900">Couldn't evaluate your answer. It is saved; please retry.</p>
          {error && <p className="text-sm text-amber-900">{error}</p>}
          <button type="button" className="btn-primary text-sm inline-flex items-center gap-1" onClick={() => send()}>
            <RotateCcw className="w-4 h-4" aria-hidden="true" /> Retry
          </button>
        </div>
      )}
      {phase === 'finishing' && (
        <p className="text-sm text-slate-600 flex items-center gap-2" role="status" data-testid="finishing">
          <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> Preparing your report…
        </p>
      )}
      {['start-error', 'finish-error'].includes(phase) && (
        <div className="card p-4 space-y-2" role="alert" data-testid="room-error">
          <p className="text-sm text-red-700">{error}</p>
          <button type="button" className="btn-secondary text-sm"
            onClick={() => (phase === 'finish-error' ? finish() : setPhase('starting'))}>Try again</button>
        </div>
      )}
      {phase === 'answering' && error && <p className="text-sm text-red-700" role="alert">{error}</p>}

      {!['finishing', 'left'].includes(phase) && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button type="button" className="btn-danger text-sm" onClick={() => setEnding({ open: true, busy: false })}>
            End interview
          </button>
          {phase === 'answering' && (
            <div className="flex gap-2">
              <button type="button" className="btn-secondary text-sm" onClick={() => send({ skip: true })}>Skip</button>
              <button type="button" className="btn-primary text-sm" onClick={() => send()} disabled={!text.trim()}>Submit answer</button>
            </div>
          )}
        </div>
      )}

      {ending.open && (
        <ConfirmDialog title="End the interview?" confirmLabel={ending.busy ? 'Ending…' : 'End interview'} busy={ending.busy}
          onConfirm={endInterview} onCancel={() => setEnding({ open: false, busy: false })} testId="end-confirm">
          The interview stops here and is not scored. It still counts as one of today's interviews.
        </ConfirmDialog>
      )}
    </div>
  );
}
