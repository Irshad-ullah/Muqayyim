import React from 'react';
import { afterEach, beforeAll, beforeEach, describe, expect, test, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

// Module 8 Phase 3: mock interview pages (text mode) with a mocked interviewService.

vi.mock('recharts', async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, ResponsiveContainer: ({ children }) => React.cloneElement(children, { width: 640, height: 320 }) };
});
vi.mock('../../components/Navbar.jsx', () => ({ default: () => <nav data-testid="navbar" /> }));
vi.mock('../../components/ai/AiConsentCard.jsx', () => ({ default: () => <div data-testid="consent-card" /> }));
vi.mock('../../services/aiService.js', () => ({ aiService: { getConsent: vi.fn() } }));
vi.mock('../../services/interviewService.js', () => ({
  interviewService: {
    domains: vi.fn(), list: vi.fn(), create: vi.fn(), get: vi.fn(), remove: vi.fn(),
    startQuestion: vi.fn(), answer: vi.fn(), complete: vi.fn(), abandon: vi.fn(),
  },
}));

const { aiService } = await import('../../services/aiService.js');
const { interviewService } = await import('../../services/interviewService.js');
const { default: InterviewPage } = await import('./InterviewPage.jsx');
const { default: InterviewRoomPage } = await import('./InterviewRoomPage.jsx');
const { default: InterviewReportPage } = await import('./InterviewReportPage.jsx');

beforeAll(() => {
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} };
});

const NOW = Date.parse('2026-12-04T10:00:00Z');
const err = (status, code) => Object.assign(new Error(code), { status, code });
const OPTIONS = {
  domains: ['Web Development', 'Data Science'], difficulties: ['easy', 'medium', 'hard'], modes: ['text', 'video'],
  questionCount: 5, timeLimitSec: 120, maxAnswerChars: 3000,
};
const CATS = ['technical', 'technical', 'problem_solving', 'problem_solving', 'behavioural'];
const session = (over = {}) => ({
  id: 's1', domain: 'Web Development', difficulty: 'medium', mode: 'text', status: 'in_progress',
  createdAt: '2026-12-04T09:59:00Z', completedAt: null, answers: [], overall: null, report: null,
  questions: CATS.map((category, idx) => ({ idx, category, text: `Question text ${idx + 1}`, timeLimitSec: 120, startedAt: null })),
  serverTime: new Date(NOW).toISOString(), ...over,
});
const started = (idx) => ({
  question: { idx, category: CATS[idx], text: `Question text ${idx + 1}`, timeLimitSec: 120, startedAt: new Date(Date.now()).toISOString() },
  serverTime: new Date(Date.now()).toISOString(),
});

const renderAt = (path) => render(
  <MemoryRouter initialEntries={[path]}>
    <Routes>
      <Route path="/interview" element={<InterviewPage />} />
      <Route path="/interview/session/:id" element={<InterviewRoomPage />} />
      <Route path="/interview/report/:id" element={<InterviewReportPage />} />
    </Routes>
  </MemoryRouter>,
);

beforeEach(() => {
  vi.clearAllMocks();
  aiService.getConsent.mockResolvedValue({ granted: true });
  interviewService.domains.mockResolvedValue(OPTIONS);
  interviewService.list.mockResolvedValue([]);
  interviewService.get.mockResolvedValue(session());
  interviewService.startQuestion.mockImplementation(async (_id, idx) => started(idx));
  interviewService.answer.mockImplementation(async (_id, idx, body) => ({ answer: { qIdx: idx, ...body, evalStatus: 'done' } }));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('setup page', () => {
  test('lists the domains and starts a text interview', async () => {
    interviewService.create.mockResolvedValue(session({ id: 'new1' }));
    interviewService.get.mockResolvedValue(session({ id: 'new1' }));
    renderAt('/interview');
    fireEvent.click(await screen.findByRole('button', { name: 'Data Science' }));
    fireEvent.click(screen.getByLabelText('Hard'));
    expect(screen.getByLabelText('Video (coming soon)').disabled).toBe(true);
    expect(screen.getByTestId('setup-notice').textContent).toMatch('5 questions · about 2 minutes each · answers are evaluated by AI');
    fireEvent.click(screen.getByRole('button', { name: 'Start interview' }));
    expect(screen.getByText(/Preparing your questions… this can take up to a minute/)).toBeTruthy();
    await screen.findByTestId('interview-room');
    expect(interviewService.create).toHaveBeenCalledWith({ domain: 'Data Science', difficulty: 'hard', mode: 'text' });
  });

  test('shows "Resume interview" instead of Start when one is in progress', async () => {
    interviewService.list.mockResolvedValue([{ id: 'run1', domain: 'DevOps', difficulty: 'easy', mode: 'text', status: 'in_progress', createdAt: '2026-12-04T09:00:00Z', overall: null }]);
    renderAt('/interview');
    const resume = await screen.findByRole('link', { name: /Resume interview/ });
    expect(resume.getAttribute('href')).toBe('/interview/session/run1');
    expect(screen.queryByRole('button', { name: 'Start interview' })).toBeNull();
  });

  test('a daily-limit error is explained', async () => {
    interviewService.create.mockRejectedValue(Object.assign(err(429, 'INTERVIEW_DAILY_LIMIT'), { message: "You have used today's 3 mock interviews. Try again tomorrow." }));
    renderAt('/interview');
    fireEvent.click(await screen.findByRole('button', { name: 'Start interview' }));
    expect((await screen.findByTestId('start-error')).textContent).toMatch(/Try again tomorrow/);
  });

  test('deleting a history entry asks for confirmation first', async () => {
    const done = { id: 'd1', domain: 'Cloud', difficulty: 'medium', mode: 'text', status: 'completed', createdAt: '2026-12-01T10:00:00Z', completedAt: '2026-12-01T10:20:00Z', overall: { total: 64 } };
    const older = { ...done, id: 'd0', createdAt: '2026-11-20T10:00:00Z', completedAt: '2026-11-20T10:20:00Z', overall: { total: 50 } };
    interviewService.list.mockResolvedValue([done, older]);
    interviewService.remove.mockResolvedValue({ deleted: true });
    renderAt('/interview');
    const rows = await screen.findAllByTestId('history-row');
    expect(within(rows[0]).getByRole('link', { name: 'Open report' }).getAttribute('href')).toBe('/interview/report/d1');
    expect(screen.getByTestId('trend-chart')).toBeTruthy();
    fireEvent.click(within(rows[0]).getByRole('button', { name: /Delete the Cloud interview/ }));
    const dialog = screen.getByTestId('delete-confirm');
    expect(interviewService.remove).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(interviewService.remove).toHaveBeenCalledWith('d1'));
    expect(interviewService.list).toHaveBeenCalledTimes(2);
  });

  test('a 403 AI_CONSENT_REQUIRED shows the consent gate', async () => {
    interviewService.domains.mockRejectedValue(err(403, 'AI_CONSENT_REQUIRED'));
    renderAt('/interview');
    expect(await screen.findByTestId('consent-gate')).toBeTruthy();
    expect(screen.getByTestId('consent-card')).toBeTruthy();
  });
});

describe('interview room', () => {
  test('submit and skip move to the next question without showing scores', async () => {
    renderAt('/interview/session/s1');
    expect((await screen.findByTestId('progress')).textContent).toMatch('Question 1 of 5');
    await waitFor(() => expect(screen.getByLabelText('Your answer').disabled).toBe(false));
    expect(screen.getByTestId('question-category').textContent).toMatch('Technical');
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'My typed answer' } });
    expect(screen.getByTestId('char-count').textContent).toMatch('15 / 3000');
    fireEvent.click(screen.getByRole('button', { name: 'Submit answer' }));
    await waitFor(() => expect(screen.getByTestId('progress').textContent).toMatch('Question 2 of 5'));
    expect(interviewService.answer).toHaveBeenCalledWith('s1', 0, { text: 'My typed answer', source: 'text', skipped: false });
    expect(screen.queryByText(/score/i)).toBeNull();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Skip' })).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }));
    await waitFor(() => expect(screen.getByTestId('progress').textContent).toMatch('Question 3 of 5'));
    expect(interviewService.answer).toHaveBeenLastCalledWith('s1', 1, { text: '', source: 'text', skipped: true });
    expect(interviewService.startQuestion).toHaveBeenLastCalledWith('s1', 2);
  });

  test('at 0 the timer shows "Time\'s up" and submits the current text', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
    vi.setSystemTime(NOW);
    let resolveAnswer;
    interviewService.answer.mockImplementation(() => new Promise((r) => { resolveAnswer = r; }));
    renderAt('/interview/session/s1');
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByTestId('timer').textContent).toMatch('02:00');
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'Half-finished answer' } });
    await act(() => vi.advanceTimersByTimeAsync(119000));
    expect(screen.getByTestId('timer').textContent).toMatch('00:01');
    expect(interviewService.answer).not.toHaveBeenCalled();
    await act(() => vi.advanceTimersByTimeAsync(1000));
    expect(screen.getByTestId('timer').textContent).toMatch("Time's up");
    expect(screen.getByTestId('evaluating').textContent).toMatch('Evaluating your answer…');
    expect(interviewService.answer).toHaveBeenCalledTimes(1);
    expect(interviewService.answer).toHaveBeenCalledWith('s1', 0, { text: 'Half-finished answer', source: 'text', skipped: false });
    resolveAnswer({ answer: { qIdx: 0, evalStatus: 'done' } });
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByTestId('progress').textContent).toMatch('Question 2 of 5');
  });

  test('a 503 evaluation failure shows Retry, and Retry resubmits', async () => {
    interviewService.answer.mockRejectedValueOnce(err(503, 'INTERVIEW_EVALUATION_FAILED'));
    renderAt('/interview/session/s1');
    await waitFor(() => expect(screen.getByLabelText('Your answer').disabled).toBe(false));
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'An answer' } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit answer' }));
    expect((await screen.findByTestId('eval-failed')).textContent).toMatch("Couldn't evaluate");
    fireEvent.click(screen.getByRole('button', { name: /Retry/ }));
    await waitFor(() => expect(screen.getByTestId('progress').textContent).toMatch('Question 2 of 5'));
    expect(interviewService.answer).toHaveBeenCalledTimes(2);
    expect(interviewService.answer).toHaveBeenLastCalledWith('s1', 0, { text: 'An answer', source: 'text', skipped: false });
  });

  test('after the last question the interview is completed and the report opens', async () => {
    const answers = [0, 1, 2, 3].map((qIdx) => ({ qIdx, evalStatus: 'done', text: 'x' }));
    interviewService.get.mockResolvedValueOnce(session({ answers }));
    interviewService.complete.mockResolvedValue(session({ status: 'completed' }));
    interviewService.get.mockResolvedValue(session({ status: 'completed', answers, overall: { total: 60 }, report: { status: 'done', summary: 'S', strengths: [], improvements: [] } }));
    renderAt('/interview/session/s1');
    expect((await screen.findByTestId('progress')).textContent).toMatch('Question 5 of 5');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Skip' })).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }));
    expect(await screen.findByTestId('report')).toBeTruthy();
    expect(interviewService.complete).toHaveBeenCalledWith('s1');
  });

  test('End interview asks first, then abandons', async () => {
    interviewService.abandon.mockResolvedValue(session({ status: 'abandoned' }));
    renderAt('/interview/session/s1');
    fireEvent.click(await screen.findByRole('button', { name: 'End interview' }));
    expect(interviewService.abandon).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByTestId('end-confirm')).getByRole('button', { name: 'End interview' }));
    await waitFor(() => expect(interviewService.abandon).toHaveBeenCalledWith('s1'));
    expect(await screen.findByTestId('setup')).toBeTruthy();
  });
});

describe('report page', () => {
  const report = (over = {}) => session({
    status: 'completed', completedAt: '2026-12-04T10:20:00Z',
    overall: { technical: 72, communication: 65, problemSolving: 58, confidence: null, total: 65 },
    report: { status: 'done', summary: 'A solid start.', strengths: ['Clear structure', 'Good HTTP basics', 'Calm tone'], improvements: ['More examples', 'Talk about testing', 'Be specific'] },
    answers: CATS.map((c, qIdx) => ({
      qIdx, text: qIdx === 3 ? '' : `Answer ${qIdx + 1}`, skipped: qIdx === 3, timeExceeded: qIdx === 2, evalStatus: 'done',
      coveredPoints: qIdx === 0 ? ['Mentions DNS'] : [], missedPoints: qIdx === 0 ? ['No caching'] : [], feedback: `Feedback ${qIdx + 1}`,
    })),
    ...over,
  });

  test('shows N/A confidence in text mode, strengths and the per-question review', async () => {
    interviewService.get.mockResolvedValue(report());
    renderAt('/interview/report/s1');
    expect((await screen.findByTestId('overall-total')).textContent).toMatch('65');
    expect(screen.getByTestId('score-confidence').textContent).toMatch('N/A in text mode');
    expect(screen.getByTestId('score-technical').textContent).toMatch('72');
    expect(within(screen.getByTestId('strengths')).getAllByRole('listitem')).toHaveLength(3);
    expect(screen.getByText('Clear structure')).toBeTruthy();
    const reviews = screen.getAllByTestId('question-review');
    expect(reviews).toHaveLength(5);
    expect(within(reviews[0]).getByText('Mentions DNS')).toBeTruthy();
    expect(within(reviews[0]).getByText('No caching')).toBeTruthy();
    expect(within(reviews[2]).getByText('Time exceeded')).toBeTruthy();
    expect(within(reviews[3]).getByText('Skipped')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Start another' }).getAttribute('href')).toBe('/interview');
  });

  test('a failed report can be retried', async () => {
    interviewService.get.mockResolvedValue(report({ report: { status: 'failed', code: 'LLM_TIMEOUT' } }));
    interviewService.complete.mockResolvedValue(report());
    renderAt('/interview/report/s1');
    fireEvent.click(await screen.findByRole('button', { name: /Retry report/ }));
    expect(await screen.findByTestId('strengths')).toBeTruthy();
    expect(interviewService.complete).toHaveBeenCalledWith('s1');
  });
});
