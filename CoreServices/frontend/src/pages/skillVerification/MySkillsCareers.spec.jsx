import React from 'react';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';

// Module 7/9: My Skills tab — "Required for" / "Optional for" badges from the selected careers, the career filter
// (required, then optional, then the rest), the "Missing for this career" box with Learn, and the note when career
// matching is unavailable. Mocked skillVerificationService.
vi.mock('../../services/skillVerificationService.js', () => ({
  skillVerificationService: { listSkills: vi.fn(), listRoles: vi.fn(), start: vi.fn(), get: vi.fn(), saveAnswers: vi.fn(), submit: vi.fn() },
}));
const { skillVerificationService: svc } = await import('../../services/skillVerificationService.js');
const { default: MySkillsTab, orderForCareer } = await import('./MySkillsTab.jsx');

const FE = 'curated:frontend-developer';
const BE = 'curated:backend-developer';
const fe = (kind) => ({ professionId: FE, title: 'Frontend Developer', kind });
const be = (kind) => ({ professionId: BE, title: 'Backend Developer', kind });
const row = (skill, neededFor) => ({ skill, skillKey: skill.toLowerCase(), source: 'manual', verified: null, lastFull: null,
  attemptsLeft: { full: 3, practice: 5 }, inProgressAttemptId: null, gradingAttemptId: null, ...(neededFor ? { neededFor } : {}) });
const LIMITS = { full: 3, practice: 5, minutes: 30, timezone: 'Asia/Karachi' };
const ROWS = [row('Excel', []), row('Docker', [fe('optional')]), row('Python', [fe('required'), be('optional')]), row('Angular', [fe('required')])];
const CAREERS = [
  { professionId: FE, title: 'Frontend Developer', missingRequired: ['Vue / Svelte', 'CSS'], learningPathId: 'p1' },
  { professionId: BE, title: 'Backend Developer', missingRequired: ['Go'], learningPathId: null },
];

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.pathname}</div>;
}
const renderTab = () => render(
  <MemoryRouter initialEntries={['/skill-verification']}>
    <Routes>
      <Route path="/skill-verification" element={<MySkillsTab />} />
      <Route path="*" element={<Where />} />
    </Routes>
  </MemoryRouter>,
);
const names = () => screen.getAllByTestId('skill-row').map((r) => r.querySelector('.font-medium').textContent);

beforeEach(() => {
  vi.clearAllMocks();
  svc.listSkills.mockResolvedValue({ data: ROWS, limits: LIMITS, matching: 'ok', careers: CAREERS });
});
afterEach(() => cleanup());

describe('My Skills — careers', () => {
  test('each skill shows "Required for" and the lighter "Optional for" badges', async () => {
    renderTab();
    await screen.findAllByTestId('skill-row');
    const python = screen.getAllByTestId('skill-row')[2];
    expect(within(python).getByTestId('required-for').textContent).toBe('Required for: Frontend Developer');
    expect(within(python).getByTestId('optional-for').textContent).toBe('Optional for: Backend Developer');
    expect(within(python).getByTestId('optional-for').getAttribute('data-variant')).toBe('neutral');
    expect(within(screen.getAllByTestId('skill-row')[0]).queryByTestId('required-for')).toBeNull(); // Excel: none
    expect(screen.queryByTestId('missing-box')).toBeNull(); // All skills
    expect(screen.queryByTestId('matching-unavailable')).toBeNull();
  });

  test('choosing a career: its required skills first, then optional, then the rest; the missing box with Learn', async () => {
    renderTab();
    await screen.findAllByTestId('skill-row');
    expect(names()).toEqual(['Excel', 'Docker', 'Python', 'Angular']);
    const filter = screen.getByTestId('career-filter');
    expect([...filter.options].map((o) => o.textContent)).toEqual(['All skills', 'Frontend Developer', 'Backend Developer']);
    fireEvent.change(filter, { target: { value: FE } });
    expect(names()).toEqual(['Python', 'Angular', 'Docker', 'Excel']);
    const box = screen.getByTestId('missing-box');
    expect(within(box).getAllByTestId('missing-skill').map((li) => li.textContent.replace('Learn', '').trim())).toEqual(['Vue / Svelte', 'CSS']);
    fireEvent.click(within(box).getByRole('button', { name: 'Learn CSS' }));
    expect(screen.getByTestId('where').textContent).toBe('/learning-paths/p1');
  });

  test('a career without a learning path: Learn goes to Career Matches to create one', async () => {
    renderTab();
    await screen.findAllByTestId('skill-row');
    fireEvent.change(screen.getByTestId('career-filter'), { target: { value: BE } });
    expect(names()).toEqual(['Python', 'Excel', 'Docker', 'Angular']); // only Python is (optionally) needed
    fireEvent.click(within(screen.getByTestId('missing-box')).getByRole('button', { name: 'Learn Go' }));
    expect(screen.getByTestId('where').textContent).toBe('/career-matches');
  });

  test('matching unavailable → a note; skills shown without career badges or the missing box', async () => {
    svc.listSkills.mockResolvedValue({ data: ROWS.map(({ neededFor, ...r }) => r), limits: LIMITS, matching: 'unavailable',
      careers: CAREERS.map((c) => ({ ...c, missingRequired: null })) });
    renderTab();
    await screen.findAllByTestId('skill-row');
    expect(screen.getByTestId('matching-unavailable').textContent).toMatch(/Career matching is unavailable right now/);
    expect(screen.queryByTestId('required-for')).toBeNull();
    fireEvent.change(screen.getByTestId('career-filter'), { target: { value: FE } });
    expect(screen.queryByTestId('missing-box')).toBeNull();
    expect(names()).toEqual(['Excel', 'Docker', 'Python', 'Angular']);
  });

  test('no selected careers (older responses too) → no filter, no note', async () => {
    svc.listSkills.mockResolvedValue({ data: [row('React')], limits: LIMITS });
    renderTab();
    await screen.findAllByTestId('skill-row');
    expect(screen.queryByTestId('career-filter')).toBeNull();
    expect(screen.queryByTestId('matching-unavailable')).toBeNull();
  });

  test('orderForCareer keeps the original order within each group', () => {
    expect(orderForCareer(ROWS, FE).map((r) => r.skill)).toEqual(['Python', 'Angular', 'Docker', 'Excel']);
    expect(orderForCareer(ROWS, '')).toBe(ROWS);
  });
});

describe('My Skills — role-assessment results', () => {
  const role = (label, earned, total) => ({ label, earned, total, percent: Math.round((100 * earned) / total), roleTitle: 'Frontend Developer',
    professionId: FE, gradedAt: '2026-12-03T10:00:00Z', attemptId: 'a1' });

  test('an outlined role badge with its note on a secondary line, after the Verified badge', async () => {
    svc.listSkills.mockResolvedValue({ limits: LIMITS, matching: 'ok', careers: [], data: [
      { ...row('Python', []), verified: { level: 'Advanced', score: 90, verifiedAt: '2026-12-01', attemptId: 'v1' }, roleAssessment: role('strong', 3, 3) },
      { ...row('Docker', []), roleAssessment: role('gap', 0, 3) },
      row('Excel', []),
    ] });
    renderTab();
    const [python, docker, excel] = await screen.findAllByTestId('skill-row');
    expect(within(python).getByTestId('role-badge').textContent).toBe('Role assessment: Strong (3/3)');
    expect(within(python).getByTestId('role-note').textContent).toBe('from Frontend Developer assessment, 3 Dec');
    // Verified first; the role result is a separate, outlined (not filled) badge.
    const level = within(python).getByTestId('level-badge');
    expect(level.compareDocumentPosition(within(python).getByTestId('role-badge')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(python).getByTestId('role-badge').className).toMatch(/(^| )border( |$)/);
    expect(within(python).getByTestId('role-badge').className).toMatch(/bg-white/);
    expect(within(docker).getByTestId('role-badge').textContent).toBe('Role assessment: Gap (0/3)');
    expect(within(docker).queryByTestId('level-badge')).toBeNull(); // never verified by a role assessment
    expect(within(excel).queryByTestId('role-result')).toBeNull();
  });

  test('strong in a role assessment but not verified → "Verify for a full badge"; partial / gap keep "Verify"', async () => {
    svc.listSkills.mockResolvedValue({ limits: LIMITS, matching: 'ok', careers: [], data: [
      { ...row('Python', []), roleAssessment: role('strong', 3, 3) },
      { ...row('Docker', []), roleAssessment: role('partial', 2, 3) },
      { ...row('SQL', []), verified: { level: 'Intermediate', score: 75, verifiedAt: '2026-12-01', attemptId: 'v2' }, roleAssessment: role('strong', 3, 3) },
    ] });
    renderTab();
    await screen.findAllByTestId('skill-row');
    expect(screen.getByRole('button', { name: 'Verify for a full badge: Python' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Verify: Docker' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Try again: SQL' })).toBeTruthy(); // already verified: unchanged
  });

  test('no missing skills → green success state; missing skills → warning state', async () => {
    svc.listSkills.mockResolvedValue({ data: ROWS, limits: LIMITS, matching: 'ok',
      careers: [{ ...CAREERS[0], missingRequired: [] }, CAREERS[1]] });
    renderTab();
    await screen.findAllByTestId('skill-row');
    fireEvent.change(screen.getByTestId('career-filter'), { target: { value: FE } });
    const box = screen.getByTestId('missing-box');
    expect(box.getAttribute('data-state')).toBe('none');
    expect(box.className).toMatch(/emerald/);
    expect(within(box).getByTestId('no-missing').textContent).toContain('✓ No missing skills for this career');
    expect(within(box).queryByTestId('missing-skill')).toBeNull();
    fireEvent.change(screen.getByTestId('career-filter'), { target: { value: BE } });
    const warn = screen.getByTestId('missing-box');
    expect(warn.getAttribute('data-state')).toBe('missing');
    expect(warn.className).toMatch(/rose/);
    expect(warn.textContent).toContain('Missing for this career');
  });
});
