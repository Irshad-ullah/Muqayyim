import axios from 'axios';
import { logError } from './errorLogger.js';

// Module 8: CoreServices → InterviewService (internal, X-Internal-Key). Account deletion removes the user's mock
// interviews there; best effort: a failure is logged (status only, no details) and never blocks the deletion.

const client = axios.create();
const baseURL = () => process.env.INTERVIEW_SERVICE_URL || 'http://127.0.0.1:8100';
const pending = new Set();

export const deleteUserInterviews = (userId) => {
  const job = client.delete(`${baseURL()}/internal/users/${encodeURIComponent(String(userId))}/interviews`, {
    headers: { 'X-Internal-Key': process.env.INTERNAL_API_KEY || '' }, timeout: 5000, validateStatus: () => true,
  })
    .then((res) => {
      if (res.status !== 200) throw new Error(`HTTP ${res.status}`);
    })
    .catch((err) => logError({ level: 'warning', module: 'internal-client', errorType: 'INTERVIEW_DELETE_FAILED',
      message: `Could not delete the user's mock interviews: ${/^HTTP \d+$/.test(err.message) ? err.message : 'unreachable'}` }))
    .finally(() => pending.delete(job));
  pending.add(job);
  return job;
};

// Tests: wait for the background deletions.
export const flushInterviewDeletes = async () => {
  while (pending.size) await Promise.allSettled([...pending]);
};
