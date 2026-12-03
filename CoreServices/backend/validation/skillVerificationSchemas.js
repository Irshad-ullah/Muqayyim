import { z } from 'zod';

// Module 7: request bodies of /api/skill-verification (zod). Unknown keys are rejected.

const objectId = z.string().regex(/^[a-f0-9]{24}$/i, 'Invalid id');

export const createQuizSchema = z.object({
  skill: z.string().trim().min(1, 'Choose a skill').max(120),
  mode: z.enum(['full', 'practice']).default('full'),
  fromAttemptId: objectId.optional(),
}).strict().refine((b) => b.mode !== 'practice' || b.fromAttemptId, {
  message: 'Practice needs the graded full quiz it practises (fromAttemptId)', path: ['fromAttemptId'],
});

const answerItem = z.object({
  questionId: z.string().min(1).max(64),
  choice: z.number().int().min(0).max(3).nullable().optional(),
  text: z.string().max(1000, 'An answer can be at most 1000 characters').optional(),
}).strict();

export const answersSchema = z.object({
  answers: z.array(answerItem).max(20),
}).strict();

export const submitSchema = z.object({
  answers: z.array(answerItem).max(20).optional(),
}).strict();

/** { data } or { errors: [{field, message}] } */
export const parse = (schema, body) => {
  const result = schema.safeParse(body ?? {});
  if (result.success) return { data: result.data };
  return { errors: result.error.issues.map((i) => ({ field: i.path.join('.') || 'body', message: i.message })) };
};
