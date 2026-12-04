import test from 'node:test';
import assert from 'node:assert/strict';
import { currentIndex, errorMessage, formatClock, remainingSec, scoreText, trendPoints } from './interviewRules.js';

test('the current question skips evaluated answers and keeps a failed one current', () => {
  const qs = [{ idx: 0 }, { idx: 1 }, { idx: 2 }];
  assert.equal(currentIndex({ questions: qs, answers: [] }), 0);
  assert.equal(currentIndex({ questions: qs, answers: [{ qIdx: 0, evalStatus: 'done' }, { qIdx: 1, evalStatus: 'failed' }] }), 1);
  assert.equal(currentIndex({ questions: qs, answers: [0, 1, 2].map((qIdx) => ({ qIdx, evalStatus: 'done' })) }), 3);
});

test('remaining time follows the server clock and never goes below 0', () => {
  const now = Date.parse('2026-12-04T10:00:30Z');
  assert.equal(remainingSec('2026-12-04T10:00:00Z', 120, 0, now), 90);
  assert.equal(remainingSec('2026-12-04T10:00:00Z', 120, 10000, now), 80); // server 10 s ahead
  assert.equal(remainingSec('2026-12-04T09:00:00Z', 120, 0, now), 0);
  assert.equal(remainingSec(null, 120, 0, now), 120);
  assert.equal(formatClock(95), '01:35');
});

test('messages, score texts and the trend', () => {
  assert.match(errorMessage({ code: 'INTERVIEW_GENERATION_FAILED' }), /not counted/);
  assert.match(errorMessage({ code: 'LLM_RATE_LIMITED', retryAfterSeconds: 30 }), /30 seconds/);
  assert.match(errorMessage({ status: 500, message: 'trace' }), /on our side/);
  assert.equal(scoreText('confidence', null), 'N/A in text mode');
  assert.equal(scoreText('technical', 70), '70');
  const trend = trendPoints([
    { status: 'completed', overall: { total: 70 }, completedAt: '2026-12-03T10:00:00Z' },
    { status: 'abandoned', overall: null, createdAt: '2026-12-02T10:00:00Z' },
    { status: 'completed', overall: { total: 55 }, completedAt: '2026-12-01T10:00:00Z' },
  ]);
  assert.deepEqual(trend.map((p) => p.total), [55, 70]);
});
