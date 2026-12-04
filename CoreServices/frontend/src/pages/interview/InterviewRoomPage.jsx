import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Clock, Keyboard, Loader2, Repeat, RotateCcw, User, Volume2, VolumeX } from 'lucide-react';
import Badge from '../../components/Badge.jsx';
import { interviewService } from '../../services/interviewService.js';
import InterviewShell, { ConfirmDialog, isConsentError, useAiConsent, useLeaveWarning } from './InterviewShell.jsx';
import {
  ANSWER_MAX, CATEGORY_LABELS, CLOSING_LINE, applyStep, deadlineFrom, errorMessage, formatClock, openingLine, secondsLeft,
  transcript,
} from './interviewRules.js';
import {
  cancelSpeech, createRecognizer, isMuted, openCamera, setMutedPref, speak, stopStream, voiceSupported,
} from './voice.js';

// Module 8: /interview/session/:id — the interview room (text mode), a conversation with the interviewer. Each
// question is a set of turns: the main question, then (only when an answer needs more depth) probing follow-ups. The
// transcript shows interviewer bubbles (question, follow-up, transition) and the candidate's answers; never scores.
// Each turn is started when it is shown; its countdown runs from the server's remainingSec on the browser's own clock
// (startedAt is never parsed); when it reaches 0 while the user is on the turn, the current text is submitted
// automatically (never on load). After the last question the interview is completed and the report opens. A reload
// resumes at the current turn (session.current). INTERVIEW_BLOCK_PASTE (session.config.blockPaste) blocks paste and
// drag-drop in the answer box. The interviewer opens with a line built here (role title) and closes after the last
// answer; a non-answer gets one clarification ("Sorry, I didn't quite catch that…") before the interviewer moves on.
// Questions are written one at a time on the server (adaptive), so a question appears only when its turn starts.
// The model may rephrase a question, ask for a real answer, give a scaffold or offer to move on — these appear as plain
// interviewer bubbles; only probing follow-ups carry the "Follow-up" label. On a per-minute AI limit (429
// LLM_RATE_LIMITED) the room shows "The interviewer needs a moment…" and retries by itself after Retry-After (at most
// AUTO_RETRIES times), then offers Retry.
//
// Video mode (Phase 4): the interviewer speaks every line (speechSynthesis; the text is shown as captions in the chat),
// the answer timer starts only after the question has been spoken (prepare → speak → start), the microphone then
// listens (SpeechRecognition, restarted on silence) and "Done" or the timer at 0 submits the final transcript as
// source "speech" with the measured speaking time. "Type instead" switches one answer to typing. The camera is a
// self-view only — never recorded, uploaded or stored — and the camera, microphone and speech are released on leave,
// abandon, completion and unmount.
const REPORT_DELAY_MS = 1500;
const AUTO_RETRIES = 2;
const isRateLimit = (err) => err?.code === 'LLM_RATE_LIMITED';
const waitMs = (err) => Math.max(1, Number(err?.retryAfterSeconds) || 10) * 1000;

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
    <InterviewShell title={s ? `${s.roleTitle} interview` : 'Mock Interview'} back consent={consent} consentChanged={consentChanged}>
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

const retryable = (err) => err.status === 503 || err.status === 504 || err.status === 429 || err.code === 'INTERVIEW_EVALUATION_FAILED';
const turnAt = (questions, cur) => (cur ? questions[cur.qIdx]?.turns[cur.turn] : null);

function Bubble({ who, kind, text, skipped }) {
  const mine = who === 'candidate';
  return (
    <div className={`flex ${mine ? 'justify-end' : 'justify-start'}`} data-testid={`bubble-${mine ? 'candidate' : kind}`}>
      <div className={`max-w-[85%] rounded-2xl px-4 py-2 text-sm whitespace-pre-wrap ${mine
        ? 'bg-indigo-600 text-white rounded-br-sm'
        : ['transition', 'opening', 'closing'].includes(kind) ? 'bg-slate-100 text-slate-700 rounded-bl-sm'
          : 'bg-white border border-slate-200 text-slate-900 rounded-bl-sm'}`}>
        {!mine && kind === 'followup' && <span className="block text-xs font-medium text-indigo-700 mb-0.5">Follow-up</span>}
        {mine && skipped ? <span className="italic opacity-80">(skipped)</span> : text}
      </div>
    </div>
  );
}

function Room({ session, onConsentRequired }) {
  const navigate = useNavigate();
  const total = session.questions.length;
  const [voice] = useState(() => session.mode === 'video' && voiceSupported());
  const voiceMissing = session.mode === 'video' && !voice;
  const [muted, setMuted] = useState(isMuted);
  const mutedRef = useRef(muted);
  mutedRef.current = muted;
  const [speaking, setSpeaking] = useState(false);
  const [typing, setTyping] = useState(false); // "Type instead" for this answer
  const [heard, setHeard] = useState({ final: '', interim: '' });
  const recognizer = useRef(null);
  const camera = useRef(null);
  const selfView = useRef(null);
  const openingSpoken = useRef(false);
  const pendingLine = useRef(null); // the transition the interviewer says before the next question
  const answerStartedAt = useRef(0);
  const blockPaste = !!session.config?.blockPaste;
  const [questions, setQuestions] = useState(session.questions);
  const [current, setCurrent] = useState(session.current);
  // phase: starting → answering → evaluating → (follow-up | next question | failed) … → finishing (complete) → report
  const failedAtLoad = session.current && session.questions[session.current.qIdx]?.evalStatus === 'failed';
  const [phase, setPhase] = useState(() => (!session.current ? 'finishing' : failedAtLoad ? 'failed' : 'starting'));
  const [text, setText] = useState(() => (failedAtLoad ? turnAt(session.questions, session.current)?.answer?.text || '' : ''));
  const [deadline, setDeadline] = useState(null);
  const [remaining, setRemaining] = useState(null);
  const [timeUp, setTimeUp] = useState(false);
  const [error, setError] = useState('');
  const [pasteNote, setPasteNote] = useState(false);
  const [ending, setEnding] = useState({ open: false, busy: false });
  const [finished, setFinished] = useState(!session.current); // the closing line is shown after the last answer
  const textRef = useRef(text);
  const sending = useRef(false);
  const autoFired = useRef(false);
  const hadTime = useRef(false); // the countdown was above 0 while shown → reaching 0 auto-submits
  const bottom = useRef(null);
  const autoRetries = useRef(0); // per-minute limit: automatic retries of the current call
  const lastSkip = useRef(false);
  const [waiting, setWaiting] = useState(null); // { retry } while the interviewer "needs a moment"
  const input = useRef(null);

  textRef.current = text;
  useLeaveWarning(!['finishing', 'finished', 'left'].includes(phase));

  // Video mode: the self-view camera (video only; the microphone is used by speech recognition) and the release of
  // everything — camera, microphone, speech — on unmount (leaving the page), abandon and completion.
  const releaseVoice = useCallback(() => {
    recognizer.current?.stop();
    recognizer.current = null;
    cancelSpeech();
    stopStream(camera.current);
    camera.current = null;
  }, []);
  useEffect(() => {
    if (!voice) return undefined;
    let live = true;
    openCamera(false).then((stream) => {
      if (!live) { stopStream(stream); return; }
      camera.current = stream;
      if (selfView.current) selfView.current.srcObject = stream;
    }).catch(() => { /* the interview works without the self-view */ });
    return () => { live = false; releaseVoice(); };
  }, [voice, releaseVoice]);

  const say = useCallback(async (lines, live = () => true) => {
    setSpeaking(true);
    for (const line of lines.filter(Boolean)) {
      if (!live()) break;
      await speak(line, { muted: mutedRef.current }); // eslint-disable-line no-await-in-loop
    }
    setSpeaking(false);
  }, []);

  const fail = useCallback((err, nextPhase) => {
    if (isConsentError(err)) return onConsentRequired();
    setError(errorMessage(err));
    setPhase(nextPhase);
    return undefined;
  }, [onConsentRequired]);

  const openReport = useCallback(() => navigate(`/interview/report/${session.id}`, { replace: true }), [session.id, navigate]);

  const finish = useCallback(async () => {
    setPhase('finishing');
    setFinished(true);
    setError('');
    try {
      await interviewService.complete(session.id);
      if (voice) {
        await say([pendingLine.current, CLOSING_LINE]);
        pendingLine.current = null;
        releaseVoice();
      }
      setPhase('finished');
    } catch (err) {
      fail(err, 'finish-error');
    }
  }, [session.id, fail, voice, say, releaseVoice]);

  // After the closing line, the report opens by itself (or with the button).
  useEffect(() => {
    if (phase !== 'finished') return undefined;
    const handle = setTimeout(openReport, REPORT_DELAY_MS);
    return () => clearTimeout(handle);
  }, [phase, openReport]);

  useEffect(() => {
    if (phase === 'finishing' && !current) finish();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps -- once: every question was already answered

  // Start (show) the current turn; the server keeps the first start time, so a reload resumes the countdown. Video
  // mode: prepare the turn (no clock yet), let the interviewer speak, then start the clock.
  useEffect(() => {
    if (phase !== 'starting' || !current) return undefined;
    let live = true;
    const begin = voice
      ? (async () => {
        const prepared = await interviewService.prepareTurn(session.id, current.qIdx, current.turn);
        if (!live) return null;
        setQuestions((qs) => qs.map((q) => (q.idx === prepared.question.idx ? prepared.question : q)));
        const opening = openingSpoken.current ? null : openingLine(session.roleTitle, total);
        await say([opening, pendingLine.current, prepared.turn.prompt], () => live);
        if (!live) return null;
        openingSpoken.current = true;
        pendingLine.current = null;
        return interviewService.startTurn(session.id, current.qIdx, current.turn);
      })()
      : interviewService.startTurn(session.id, current.qIdx, current.turn);
    begin.then((started) => {
      if (!live || !started) return;
      const { question, turn } = started;
      const end = deadlineFrom(turn.remainingSec, turn.timeLimitSec);
      const left = secondsLeft(end);
      autoFired.current = false;
      hadTime.current = left > 0;
      setQuestions((qs) => qs.map((q) => (q.idx === question.idx ? question : q)));
      setDeadline(end);
      setRemaining(left);
      setTimeUp(left <= 0);
      setPhase('answering');
      input.current?.focus();
      autoRetries.current = 0;
      answerStartedAt.current = Date.now();
    }).catch((err) => {
      if (!live) return;
      if (isRateLimit(err) && autoRetries.current < AUTO_RETRIES) {
        autoRetries.current += 1;
        setWaiting({ retry: () => setPhase('starting') });
        setPhase('waiting');
        setTimeout(() => { setWaiting(null); setPhase('starting'); }, waitMs(err));
        return;
      }
      autoRetries.current = 0;
      fail(err, 'start-error');
    });
    return () => {
      live = false;
      if (voice) cancelSpeech();
    };
  }, [phase, current, session.id, fail, voice, say, total, session.roleTitle]);

  // Video mode: listen while the candidate answers (not while typing); the transcript fills the answer.
  useEffect(() => {
    if (!voice || phase !== 'answering' || typing) return undefined;
    const rec = createRecognizer({
      onUpdate: (update) => { setHeard(update); setText(update.final.slice(0, ANSWER_MAX)); },
      onError: () => setTyping(true), // the microphone is blocked: type this answer instead
    });
    recognizer.current = rec;
    rec.start();
    return () => {
      rec.stop();
      if (recognizer.current === rec) recognizer.current = null;
    };
  }, [voice, phase, typing, current]);

  // Keep the newest message in view.
  useEffect(() => { bottom.current?.scrollIntoView?.({ block: 'end' }); }, [questions, phase]);

  const send = useCallback(async ({ skip = false } = {}) => {
    if (sending.current || !current) return;
    sending.current = true;
    lastSkip.current = skip;
    const answerText = skip ? '' : textRef.current;
    const skipped = skip || !answerText.trim();
    const spoken = voice && !typing;
    const body = { text: answerText, source: spoken ? 'speech' : 'text', skipped };
    if (spoken && !skipped) {
      const measured = recognizer.current?.durationSec() || 0;
      body.durationSec = measured || Math.max(1, Math.round((Date.now() - answerStartedAt.current) / 1000));
    }
    recognizer.current?.stop();
    setPhase('evaluating');
    setError('');
    try {
      const step = await interviewService.answerTurn(session.id, current.qIdx, current.turn, body);
      autoRetries.current = 0;
      setQuestions((qs) => applyStep(qs, current.qIdx, current.turn, { text: skipped ? '' : answerText, skipped }, step));
      setText('');
      setTyping(false);
      setHeard({ final: '', interim: '' });
      if (voice && step.transition) pendingLine.current = step.transition;
      if (step.next === 'complete') {
        setCurrent(null);
        finish();
      } else {
        setCurrent({ qIdx: step.qIdx, turn: step.turn });
        setPhase('starting');
      }
    } catch (err) {
      if (isRateLimit(err) && autoRetries.current < AUTO_RETRIES) {
        autoRetries.current += 1; // the answer is saved; post it again after the wait
        setPhase('waiting');
        setWaiting({});
        sending.current = false;
        setTimeout(() => { setWaiting(null); send({ skip: lastSkip.current }); }, waitMs(err));
        return;
      }
      autoRetries.current = 0;
      if (!isConsentError(err) && retryable(err)) {
        setError(err.code && err.code !== 'INTERVIEW_EVALUATION_FAILED' ? errorMessage(err) : '');
        setPhase('failed');
      } else {
        fail(err, 'answering');
      }
    } finally {
      sending.current = false;
    }
  }, [session.id, current, fail, finish, voice, typing]);

  // Countdown from the server's remainingSec; reaching 0 on this turn → "Time's up" and the current text is submitted
  // (once per turn). Already 0 when shown (time ran out while away) → no auto-submit.
  useEffect(() => {
    if (phase !== 'answering' || deadline === null) return undefined;
    const tick = () => {
      const left = secondsLeft(deadline);
      setRemaining(left);
      if (left <= 0) setTimeUp(true);
      if (left <= 0 && hadTime.current && !autoFired.current) {
        autoFired.current = true;
        send();
      }
    };
    tick();
    const handle = setInterval(tick, 1000);
    return () => clearInterval(handle);
  }, [phase, deadline, send]);

  const endInterview = async () => {
    setEnding({ open: true, busy: true });
    try {
      await interviewService.abandon(session.id);
      releaseVoice();
      setPhase('left');
      navigate('/interview', { replace: true });
    } catch (err) {
      setEnding({ open: false, busy: false });
      fail(err, phase);
    }
  };

  const toggleMute = () => setMuted((m) => {
    setMutedPref(!m);
    if (!m) cancelSpeech();
    return !m;
  });

  // "Repeat question": the microphone pauses while the interviewer speaks (it would hear the voice), then resumes.
  const repeatQuestion = async () => {
    const prompt = turnAt(questions, current)?.prompt;
    if (!prompt || speaking) return;
    recognizer.current?.pause();
    setSpeaking(true);
    await speak(prompt, { muted: false });
    setSpeaking(false);
    recognizer.current?.resume();
  };

  const noPaste = (event) => {
    if (!blockPaste) return;
    event.preventDefault();
    setPasteNote(true);
  };

  const q = current ? questions[current.qIdx] : null;
  const turn = turnAt(questions, current);
  const low = remaining !== null && remaining <= 30;
  const bubbles = transcript(questions, current, { opening: openingLine(session.roleTitle, total), finished });
  const inTurn = ['answering', 'evaluating', 'waiting', 'failed', 'start-error'].includes(phase) && q;
  const listening = voice && !typing && phase === 'answering';

  return (
    <div className="space-y-4" data-testid="interview-room">
      {voice && (
        <>
          <video ref={selfView} autoPlay muted playsInline aria-label="Your camera (only you can see this; never recorded)"
            className="fixed bottom-4 right-4 z-40 w-36 rounded-xl border border-slate-200 bg-slate-900 shadow-lg" data-testid="self-view" />
          <div className="flex flex-wrap items-center gap-2" data-testid="voice-controls">
            <button type="button" className="btn-secondary text-sm inline-flex items-center gap-1" onClick={toggleMute}
              aria-pressed={muted} data-testid="mute-toggle">
              {muted ? <VolumeX className="w-4 h-4" aria-hidden="true" /> : <Volume2 className="w-4 h-4" aria-hidden="true" />}
              {muted ? 'Unmute interviewer' : 'Mute interviewer'}
            </button>
            <button type="button" className="btn-secondary text-sm inline-flex items-center gap-1" onClick={repeatQuestion}
              disabled={phase !== 'answering' || speaking} data-testid="repeat-question">
              <Repeat className="w-4 h-4" aria-hidden="true" /> Repeat question
            </button>
            {speaking && (
              <span className="text-sm text-slate-500 flex items-center gap-1" role="status" data-testid="interviewer-speaking">
                <Volume2 className="w-4 h-4" aria-hidden="true" /> The interviewer is speaking…
              </span>
            )}
          </div>
        </>
      )}
      {voiceMissing && (
        <p className="text-sm text-amber-800" role="status" data-testid="voice-missing">
          Voice isn't available in this browser, so type your answers. Voice interviews need Chrome or Edge and microphone access.
        </p>
      )}
      {q && (
        <div className="card p-3 flex flex-wrap items-center gap-3 justify-between">
          <span className="flex items-center gap-2 text-sm text-slate-600">
            <span data-testid="progress">Question {current.qIdx + 1} of {total}</span>
            <Badge variant="intermediate" data-testid="question-category">{CATEGORY_LABELS[q.category] || q.category}</Badge>
            {turn?.kind === 'followup' && <Badge variant="neutral" data-testid="followup-badge">Follow-up</Badge>}
          </span>
          {['answering', 'evaluating'].includes(phase) && remaining !== null && (
            <span className={`inline-flex items-center gap-1 font-mono text-lg ${timeUp || low ? 'text-red-700' : 'text-slate-800'}`}
              role="timer" aria-live={timeUp || low ? 'assertive' : 'off'} data-testid="timer"
              aria-label={timeUp ? "Time's up" : `Time left ${formatClock(remaining)}`}>
              <Clock className="w-4 h-4" aria-hidden="true" /> {timeUp ? "Time's up" : formatClock(remaining)}
            </span>
          )}
        </div>
      )}

      <section className="card p-4 space-y-3 max-h-[28rem] overflow-y-auto" aria-label="Interview conversation" aria-live="polite"
        data-testid="transcript">
        {bubbles.map((b) => <Bubble key={b.key} {...b} />)}
        {phase === 'waiting' && waiting && (
        <p className="flex items-center gap-2 text-sm text-slate-500" role="status" data-testid="interviewer-moment">
          <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> The interviewer needs a moment…
        </p>
      )}
      {phase === 'evaluating' && (
          <p className="flex items-center gap-2 text-sm text-slate-500" role="status" data-testid="evaluating">
            <User className="w-4 h-4" aria-hidden="true" />
            <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> Interviewer is thinking…
          </p>
        )}
        <div ref={bottom} />
      </section>

      {inTurn && listening && (
        <div className="space-y-2" data-testid="voice-answer">
          <div className="flex items-center justify-between text-sm">
            <span className="inline-flex items-center gap-1 font-semibold text-red-600" data-testid="rec-indicator">
              <span aria-hidden="true">●</span> REC
            </span>
            <button type="button" className="text-indigo-700 underline inline-flex items-center gap-1" onClick={() => setTyping(true)}
              data-testid="type-instead">
              <Keyboard className="w-4 h-4" aria-hidden="true" /> Type instead
            </button>
          </div>
          <div className="min-h-[6rem] rounded-xl border border-slate-300 bg-slate-50 p-3 text-sm" aria-live="polite"
            aria-label="Your answer (transcribed)" data-testid="live-transcript">
            <span className="text-slate-900">{heard.final}</span>{' '}
            <span className="text-slate-400">{heard.interim}</span>
            {!heard.final && !heard.interim && <span className="text-slate-400">Listening… start speaking.</span>}
          </div>
        </div>
      )}

      {inTurn && !listening && (
        <div className="space-y-1">
          <label htmlFor="answer" className="text-sm font-medium text-slate-700">Your answer</label>
          <textarea id="answer" ref={input} rows={6} maxLength={ANSWER_MAX} value={text} disabled={phase !== 'answering'}
            onChange={(e) => setText(e.target.value.slice(0, ANSWER_MAX))} aria-describedby="answer-count"
            onPaste={noPaste} onDrop={noPaste}
            className="w-full rounded-xl border border-slate-300 p-3 text-sm disabled:bg-slate-50" />
          <div className="flex justify-between gap-2 text-xs text-slate-500">
            <span data-testid="paste-note" className="text-amber-800">{blockPaste && pasteNote ? 'Pasting is disabled in interviews' : ''}</span>
            <span id="answer-count" data-testid="char-count">{text.length} / {ANSWER_MAX}</span>
          </div>
        </div>
      )}

      {phase === 'answering' && timeUp && !autoFired.current && (
        <p className="text-sm text-amber-800" role="status" data-testid="time-ran-out">
          The time for this question ran out while you were away. Submit what you have or skip it.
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
      {phase === 'finished' && (
        <button type="button" className="btn-primary text-sm" onClick={openReport} data-testid="open-report">View your report</button>
      )}
      {['start-error', 'finish-error'].includes(phase) && (
        <div className="card p-4 space-y-2" role="alert" data-testid="room-error">
          <p className="text-sm text-red-700">{error}</p>
          <button type="button" className="btn-secondary text-sm"
            onClick={() => (phase === 'finish-error' ? finish() : setPhase('starting'))}>Try again</button>
        </div>
      )}
      {phase === 'answering' && error && <p className="text-sm text-red-700" role="alert">{error}</p>}

      {!['finishing', 'finished', 'left'].includes(phase) && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button type="button" className="btn-danger text-sm" onClick={() => setEnding({ open: true, busy: false })}>
            End interview
          </button>
          {phase === 'answering' && (
            <div className="flex gap-2">
              <button type="button" className="btn-secondary text-sm" onClick={() => send({ skip: true })}>Skip</button>
              {listening
                ? <button type="button" className="btn-primary text-sm" onClick={() => send()} data-testid="done">Done</button>
                : <button type="button" className="btn-primary text-sm" onClick={() => send()} disabled={!text.trim()}>Submit answer</button>}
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
