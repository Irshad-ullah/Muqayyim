import React from 'react';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

// Module 8 Phase 4: video mode with a spoken interviewer — getUserMedia, SpeechRecognition and speechSynthesis are
// mocked (browser APIs only; nothing is recorded).

vi.mock('../../components/Navbar.jsx', () => ({ default: () => <nav data-testid="navbar" /> }));
vi.mock('../../components/ai/AiConsentCard.jsx', () => ({ default: () => <div data-testid="consent-card" /> }));
vi.mock('../../services/aiService.js', () => ({ aiService: { getConsent: vi.fn() } }));
vi.mock('../../services/interviewService.js', () => ({
  interviewService: {
    roles: vi.fn(), list: vi.fn(), create: vi.fn(), get: vi.fn(), remove: vi.fn(), prepareTurn: vi.fn(),
    startTurn: vi.fn(), answerTurn: vi.fn(), complete: vi.fn(), abandon: vi.fn(),
  },
}));

const { aiService } = await import('../../services/aiService.js');
const { interviewService } = await import('../../services/interviewService.js');
const { default: InterviewPage } = await import('./InterviewPage.jsx');
const { default: InterviewRoomPage } = await import('./InterviewRoomPage.jsx');

// ── browser API mocks ────────────────────────────────────────────────────────
let recognizers = [];
class FakeRecognition {
  constructor() { this.starts = 0; this.running = false; recognizers.push(this); }
  start() { this.starts += 1; this.running = true; }
  stop() { this.running = false; }
  abort() { this.running = false; }
}
const say = (rec, final, interim = '') => act(() => rec.onresult({
  resultIndex: 0,
  results: [...(final ? [Object.assign([{ transcript: final }], { isFinal: true })] : []),
    ...(interim ? [Object.assign([{ transcript: interim }], { isFinal: false })] : [])],
}));
const liveRecognizer = () => recognizers.filter((r) => r.running).at(-1);

let spoken = [];
let pendingUtterances = [];
let autoEnd = true;
const synth = {
  speak: vi.fn((u) => { spoken.push(u.text); if (autoEnd) setTimeout(() => u.onend?.(), 0); else pendingUtterances.push(u); }),
  cancel: vi.fn(() => { const p = pendingUtterances; pendingUtterances = []; p.forEach((u) => u.onend?.()); }),
  getVoices: () => [{ lang: 'en-US', default: true, name: 'English' }],
};
const finishSpeaking = () => act(async () => { const u = pendingUtterances.shift(); u?.onend?.(); });

let track;
let getUserMedia;
const installBrowser = ({ recognition = true, synthesis = true, camera = 'ok' } = {}) => {
  track = { stop: vi.fn() };
  getUserMedia = vi.fn(async () => {
    if (camera === 'denied') throw Object.assign(new Error('denied'), { name: 'NotAllowedError' });
    return { getTracks: () => [track] };
  });
  Object.defineProperty(window.navigator, 'mediaDevices', { value: { getUserMedia }, configurable: true });
  window.SpeechRecognition = recognition ? FakeRecognition : undefined;
  window.webkitSpeechRecognition = undefined;
  window.speechSynthesis = synthesis ? synth : undefined;
  window.SpeechSynthesisUtterance = synthesis ? class { constructor(text) { this.text = text; } } : undefined;
};

// ── fixtures ─────────────────────────────────────────────────────────────────
const CATS = ['behavioural', 'technical', 'technical', 'technical', 'problem_solving', 'problem_solving', 'behavioural'];
const mainTurn = (idx, extra = {}) => ({ t: 0, kind: 'main', prompt: `Question text ${idx + 1}`, timeLimitSec: 120,
  startedAt: null, remainingSec: null, answer: null, ...extra });
const question = (idx, over = {}) => ({ idx, category: CATS[idx], text: `Question text ${idx + 1}`, timeLimitSec: 120,
  status: 'open', evalStatus: null, transition: null, turns: [mainTurn(idx)], ...over });
const session = (over = {}) => ({
  id: 's1', roleId: 'curated:fe', roleTitle: 'Frontend Developer', difficulty: 'medium', mode: 'video', status: 'in_progress',
  createdAt: '2026-12-04T09:59:00Z', overall: null, report: null, current: { qIdx: 0, turn: 0 },
  questions: CATS.map((_, idx) => question(idx)), config: { blockPaste: false }, ...over,
});
const OPTIONS = { roles: [{ roleId: 'curated:fe', title: 'Frontend Developer', requirements: ['React'] }],
  difficulties: ['easy', 'medium', 'hard'], modes: ['text', 'video'], questionCount: 7, timeLimitSec: 120 };

const renderAt = (path) => render(
  <MemoryRouter initialEntries={[path]}>
    <Routes>
      <Route path="/interview" element={<InterviewPage />} />
      <Route path="/interview/session/:id" element={<InterviewRoomPage />} />
      <Route path="/elsewhere" element={<p data-testid="elsewhere">elsewhere</p>} />
    </Routes>
  </MemoryRouter>,
);

beforeEach(() => {
  vi.clearAllMocks();
  recognizers = [];
  spoken = [];
  pendingUtterances = [];
  autoEnd = true;
  localStorage.clear();
  installBrowser();
  aiService.getConsent.mockResolvedValue({ granted: true });
  interviewService.roles.mockResolvedValue(OPTIONS);
  interviewService.list.mockResolvedValue([]);
  interviewService.get.mockResolvedValue(session());
  interviewService.prepareTurn.mockImplementation(async (_id, idx, t) => ({ question: question(idx), turn: mainTurn(idx, { t }) }));
  interviewService.startTurn.mockImplementation(async (_id, idx, t) => ({
    question: question(idx), turn: mainTurn(idx, { t, startedAt: new Date().toISOString(), remainingSec: 120 }) }));
  interviewService.answerTurn.mockImplementation(async (_id, idx) => ({ next: 'question', transition: `Okay ${idx}.`, qIdx: idx + 1, turn: 0 }));
});
afterEach(() => cleanup());

const listening = async () => {
  await waitFor(() => expect(screen.getByTestId('rec-indicator')).toBeTruthy());
  return liveRecognizer();
};

// ── setup page ───────────────────────────────────────────────────────────────
describe('setup: video mode', () => {
  test('camera + microphone granted: a self-view preview, the privacy notice, and a video interview is created', async () => {
    interviewService.create.mockResolvedValue(session());
    renderAt('/interview');
    fireEvent.click(await screen.findByLabelText('Video (spoken interview)'));
    expect(await screen.findByTestId('video-preview')).toBeTruthy();
    expect(getUserMedia).toHaveBeenCalledWith({ video: true, audio: true });
    expect(screen.getByTestId('video-notice').textContent).toBe("Your camera is shown only to you and is never recorded. Your spoken "
      + "answers are converted to text by your browser's speech service; only the text is sent for evaluation.");
    fireEvent.click(screen.getByRole('button', { name: 'Start interview' }));
    await waitFor(() => expect(interviewService.create).toHaveBeenCalledWith({ roleId: 'curated:fe', difficulty: 'medium', mode: 'video' }));
    expect(track.stop).toHaveBeenCalled(); // the preview is released (the room opens its own camera)
  });

  test('permission denied → the message and a Text mode fallback', async () => {
    installBrowser({ camera: 'denied' });
    renderAt('/interview');
    fireEvent.click(await screen.findByLabelText('Video (spoken interview)'));
    const box = await screen.findByTestId('video-unavailable');
    expect(box.textContent).toMatch('Voice interviews need Chrome or Edge and microphone access');
    expect(screen.getByRole('button', { name: 'Start interview' }).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Use Text mode instead' }));
    expect(screen.getByLabelText('Text').checked).toBe(true);
    expect(screen.getByRole('button', { name: 'Start interview' }).disabled).toBe(false);
  });

  test('a browser without speech recognition gets the message without asking for the camera', async () => {
    installBrowser({ recognition: false });
    renderAt('/interview');
    fireEvent.click(await screen.findByLabelText('Video (spoken interview)'));
    expect((await screen.findByTestId('video-unavailable')).textContent).toMatch('need Chrome or Edge');
    expect(getUserMedia).not.toHaveBeenCalled();
  });
});

// ── the room ─────────────────────────────────────────────────────────────────
describe('room: spoken interviewer and voice answers', () => {
  test('the timer starts only after the interviewer has spoken the opening and the question', async () => {
    autoEnd = false;
    renderAt('/interview/session/s1');
    await waitFor(() => expect(spoken).toHaveLength(1));
    expect(spoken[0]).toMatch("Hi, I'll be interviewing you for the Frontend Developer role today.");
    expect(interviewService.prepareTurn).toHaveBeenCalledWith('s1', 0, 0);
    expect(screen.getByTestId('interviewer-speaking')).toBeTruthy();
    await finishSpeaking();
    await waitFor(() => expect(spoken).toEqual([expect.any(String), 'Question text 1']));
    expect(interviewService.startTurn).not.toHaveBeenCalled(); // still speaking the question
    expect(screen.queryByTestId('timer')).toBeNull();
    await finishSpeaking();
    await waitFor(() => expect(interviewService.startTurn).toHaveBeenCalledWith('s1', 0, 0));
    expect((await screen.findByTestId('timer')).textContent).toMatch('02:00');
    expect(screen.getByTestId('bubble-question').textContent).toBe('Question text 1'); // captions in the chat
    expect(screen.getByTestId('self-view')).toBeTruthy();
    expect(getUserMedia).toHaveBeenCalledWith({ video: true, audio: false });
  });

  test('the final transcript is submitted as speech with the measured speaking time; the transition is spoken next', async () => {
    renderAt('/interview/session/s1');
    const rec = await listening();
    await say(rec, '', 'I would');
    expect(screen.getByTestId('live-transcript').textContent).toMatch('I would');
    await say(rec, 'I would use an index');
    fireEvent.click(screen.getByTestId('done'));
    await waitFor(() => expect(interviewService.answerTurn).toHaveBeenCalledWith('s1', 0, 0,
      { text: 'I would use an index', source: 'speech', skipped: false, durationSec: expect.any(Number) }));
    expect(interviewService.answerTurn.mock.calls[0][3].durationSec).toBeGreaterThan(0);
    await waitFor(() => expect(spoken).toContain('Okay 0.'));
    expect(spoken.indexOf('Okay 0.')).toBeLessThan(spoken.indexOf('Question text 2'));
  });

  test('an empty transcript is sent as an empty (skipped) answer', async () => {
    renderAt('/interview/session/s1');
    await listening();
    fireEvent.click(screen.getByTestId('done'));
    await waitFor(() => expect(interviewService.answerTurn).toHaveBeenCalledWith('s1', 0, 0, { text: '', source: 'speech', skipped: true }));
  });

  test('recognition restarts automatically when the browser stops it on silence', async () => {
    renderAt('/interview/session/s1');
    const rec = await listening();
    expect(rec.starts).toBe(1);
    await act(async () => { rec.running = false; rec.onend(); });
    expect(rec.starts).toBe(2);
    await say(rec, 'still answering');
    expect(screen.getByTestId('live-transcript').textContent).toMatch('still answering');
  });

  test('"Type instead" lets the candidate type this one answer (source text)', async () => {
    renderAt('/interview/session/s1');
    const rec = await listening();
    fireEvent.click(screen.getByTestId('type-instead'));
    expect(rec.running).toBe(false);
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'Typed because the mic failed' } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit answer' }));
    await waitFor(() => expect(interviewService.answerTurn).toHaveBeenCalledWith('s1', 0, 0,
      { text: 'Typed because the mic failed', source: 'text', skipped: false }));
    await waitFor(() => expect(screen.getByTestId('rec-indicator')).toBeTruthy()); // the next answer is spoken again
  });

  test('leaving the room releases the camera, the microphone and the speech', async () => {
    const view = renderAt('/interview/session/s1');
    const rec = await listening();
    view.unmount();
    expect(track.stop).toHaveBeenCalled();
    expect(rec.running).toBe(false);
    expect(synth.cancel).toHaveBeenCalled();
  });

  test('ending the interview releases them too', async () => {
    interviewService.abandon.mockResolvedValue(session({ status: 'abandoned' }));
    renderAt('/interview/session/s1');
    await listening();
    fireEvent.click(screen.getByRole('button', { name: 'End interview' }));
    fireEvent.click(screen.getAllByRole('button', { name: 'End interview' }).at(-1));
    await waitFor(() => expect(interviewService.abandon).toHaveBeenCalled());
    expect(track.stop).toHaveBeenCalled();
  });

  test('the mute toggle silences the interviewer and is remembered', async () => {
    renderAt('/interview/session/s1');
    await listening();
    const before = spoken.length;
    fireEvent.click(screen.getByTestId('mute-toggle'));
    expect(localStorage.getItem('interview.voiceMuted')).toBe('true');
    expect(synth.cancel).toHaveBeenCalled();
    expect(screen.getByTestId('mute-toggle').getAttribute('aria-pressed')).toBe('true');
    await say(liveRecognizer(), 'my answer');
    fireEvent.click(screen.getByTestId('done'));
    await waitFor(() => expect(interviewService.startTurn).toHaveBeenCalledWith('s1', 1, 0)); // not blocked by speech
    expect(spoken).toHaveLength(before); // nothing more was spoken
    cleanup();
    renderAt('/interview/session/s1');
    expect((await screen.findByTestId('mute-toggle')).getAttribute('aria-pressed')).toBe('true');
  });

  test('"Repeat question" pauses listening while the question is spoken again', async () => {
    renderAt('/interview/session/s1');
    const rec = await listening();
    autoEnd = false;
    fireEvent.click(screen.getByTestId('repeat-question'));
    expect(rec.running).toBe(false);
    expect(spoken.at(-1)).toBe('Question text 1');
    await finishSpeaking();
    await waitFor(() => expect(rec.running).toBe(true));
  });

  test('a video interview in a browser without voice falls back to typing', async () => {
    installBrowser({ recognition: false });
    renderAt('/interview/session/s1');
    expect((await screen.findByTestId('voice-missing')).textContent).toMatch('type your answers');
    await waitFor(() => expect(screen.getByLabelText('Your answer')).toBeTruthy());
    expect(interviewService.prepareTurn).not.toHaveBeenCalled();
  });
});
