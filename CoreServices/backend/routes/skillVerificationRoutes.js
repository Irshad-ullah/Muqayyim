import express from 'express';
import { createQuiz, getQuiz, listSkills, saveAnswers, submitQuiz } from '../controllers/skillVerificationController.js';
import authMiddleware from '../middleware/auth.js';

// Module 7 — Skill verification quizzes (the signed-in user's own attempts only; AI consent checked per handler)
const router = express.Router();
router.use(authMiddleware);

router.get('/skills', listSkills);
router.post('/quizzes', createQuiz);
router.get('/quizzes/:id', getQuiz);
router.put('/quizzes/:id/answers', saveAnswers);
router.post('/quizzes/:id/submit', submitQuiz);

export default router;
