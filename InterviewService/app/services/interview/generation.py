"""
The three LLM calls of the mock interview (Module 8), through the copied LLM client (interview key profile):

- questions(domain, difficulty, plan, avoid, user_id)  prompt interview_questions, no cache, temperature 0.6
- evaluate(question, answer_text, source, user_id)       prompt interview_answer_eval, no cache, temperature 0.2
- report(session, user_id)                               prompt interview_report, temperature 0.3; only per-question
                                                         categories, scores and feedback are sent (no answers)

All user text goes through prompts.data_block (minimised, delimited). An answer that stays invalid after the client's
one corrective retry raises GenerationFailed (503, a code per call). Other LLM errors (rate limit, quota, timeout,
key missing, disabled) pass through as LLMError.
"""

from typing import List

from app.services.llm.client import get_llm_client
from app.services.llm.errors import LLMError, LLMInvalidOutput
from app.services.llm.prompts import data_block
from app.services.interview import schemas

SOURCE_RULES = {
    "text": 'The answer was typed. "confidence" must be null.',
    "speech": ('The answer was spoken and transcribed by the browser: ignore missing punctuation and small transcription '
               'errors. "confidence" (0-100): how confident and decisive the wording sounds (hedging, self-corrections and '
               'vague phrases lower it).'),
}


class GenerationFailed(LLMError):
    status = 503

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


async def questions(domain: str, difficulty: str, plan: dict, avoid: List[str], user_id: str):
    values = {
        "interview": data_block("interview", {"domain": domain, "difficulty": difficulty}),
        "plan": data_block("plan", plan),
        "avoid": data_block("avoid", list(avoid)),
    }
    context = {"plan": plan, "avoid_keys": [schemas.norm(t) for t in avoid]}
    try:
        result = await get_llm_client().generate_json(
            "interview_questions", "interview_questions", schemas.QuestionSet, user_id=user_id, values=values,
            max_output_tokens=2048, temperature=0.6, validation_context=context, use_cache=False)
    except LLMInvalidOutput:
        raise GenerationFailed("INTERVIEW_GENERATION_FAILED",
                               "We could not prepare your interview questions right now. Please try again.")
    order = {c: i for i, c in enumerate(("technical", "problem_solving", "behavioural"))}
    items = sorted(result.data.questions, key=lambda q: order[q.category])
    return items, result.prompt_ref


async def evaluate(question: dict, answer_text: str, source: str, user_id: str):
    values = {
        "source_rule": SOURCE_RULES[source],
        "question": data_block("question", {"text": question["text"], "category": question["category"]}),
        "expected": data_block("expected_points", list(question["expectedPoints"])),
        "answer": data_block("answer", {"text": answer_text}),
    }
    context = {"category": question["category"], "source": source, "expected": question["expectedPoints"]}
    try:
        result = await get_llm_client().generate_json(
            "interview_answer_eval", "interview_answer_eval", schemas.AnswerEvaluation, user_id=user_id, values=values,
            max_output_tokens=1024, temperature=0.2, validation_context=context, use_cache=False)
    except LLMInvalidOutput:
        raise GenerationFailed("INTERVIEW_EVALUATION_FAILED", "We could not evaluate this answer right now. Please try again.")
    return result.data, result.prompt_ref


async def report(session: dict, user_id: str):
    by_idx = {a["qIdx"]: a for a in session.get("answers", [])}
    results = []
    for q in session["questions"]:
        a = by_idx.get(q["idx"], {})
        results.append({"question": q["idx"] + 1, "category": q["category"], "skipped": bool(a.get("skipped")),
                        "scores": a.get("scores") or {}, "feedback": a.get("feedback") or ""})
    values = {
        "interview": data_block("interview", {"domain": session["domain"], "difficulty": session["difficulty"],
                                              "mode": session["mode"], "overall": session.get("overall") or {}}),
        "results": data_block("results", results),
    }
    try:
        result = await get_llm_client().generate_json(
            "interview_report", "interview_report", schemas.InterviewReport, user_id=user_id, values=values,
            max_output_tokens=1024, temperature=0.3)
    except LLMInvalidOutput:
        raise GenerationFailed("INTERVIEW_REPORT_FAILED", "We could not write your interview report right now. Please try again.")
    return result.data, result.prompt_ref
