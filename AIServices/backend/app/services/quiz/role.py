"""
Role assessment assembly (Module 7 Part 4b), behind POST /internal/quiz/assemble_role.

- Input: up to MAX_SKILLS skill names (Core picks them from the career match). Per skill: 3 MCQ slots, one easy, one
  medium, one hard (weights 1 / 2 / 3).
- Unseen bank questions first: any sub-topic of the skill, same type and difficulty, oldest first.
- No sub-topic call: a generated question uses the skill's cached sub-topics (ai_db.skill_topics) when present, in
  turn, else the sub-topic "general".
- All missing slots of all skills are generated in at most MAX_CALLS batched calls (prompt quiz_role, feature
  quiz_generate → the assessment key profile), each validated like quiz_questions (the client's corrective retry, then
  QUIZ_GENERATION_FAILED). Near-duplicates (cosine ≥ 0.90) and exact stem repeats are not stored; a slot lost that
  way is filled by the next batched call while the call budget lasts, otherwise left out (reported as `unfilled`).
- Generated questions go into the shared bank; the returned ids are marked seen per skill. Answers are returned
  (internal response; Core scores).
"""

from typing import Dict, List, Optional

from pydantic import Field

from app.config.database import get_database
from app.services.embeddings.model import ModelNotReady, get_embedder
from app.services.llm.client import get_llm_client
from app.services.llm.errors import LLMInvalidOutput
from app.services.llm.prompts import data_block
from app.services.quiz import bank, blueprint, questions
from app.services.quiz import text as qtext
from app.services.quiz.blueprint import EASY, HARD, MEDIUM, MCQ, WEIGHTS, Slot
from app.services.quiz.questions import GeneratedQuestion, QuestionBatch
from app.services.quiz.topics import skill_identity

PROMPT = "quiz_role"
MAX_SKILLS, PER_SKILL, MAX_CALLS = 10, 3, 2
DIFFICULTIES = (EASY, MEDIUM, HARD)
GENERAL = "general"
BATCH_MAX = (MAX_SKILLS * PER_SKILL + 1) // 2  # 15: two calls cover 10 skills


class RoleQuestionBatch(QuestionBatch):
    """A role batch: up to 15 questions (half of 10 skills × 3) across skills; the same checks as QuestionBatch."""
    questions: List[GeneratedQuestion] = Field(..., min_length=1, max_length=BATCH_MAX)


def _skills(names: List[str]) -> List[dict]:
    out, seen = [], set()
    for raw in names:
        try:
            key, name = skill_identity(raw)
        except ValueError:
            continue
        if key not in seen:
            seen.add(key)
            out.append({"skill_key": key, "skill": name})
    return out[:MAX_SKILLS]


async def _unseen(db, user_id: str, skill_key: str) -> Dict[str, List[dict]]:
    """Unseen MCQ bank questions of a skill by difficulty (any sub-topic), oldest first."""
    seen = await db[bank.SEEN].find_one({"user_id": user_id, "skill_key": skill_key}, {"question_ids": 1}) or {}
    groups: Dict[str, List[dict]] = {}
    async for doc in db[bank.QUESTIONS].find({"skill_key": skill_key, "type": MCQ, "_id": {"$nin": seen.get("question_ids", [])}},
                                             {"embedding": 0}).sort("created_at", 1):
        groups.setdefault(doc["difficulty"], []).append(doc)
    return groups


async def _generate(skill_of: Dict[int, dict], slots: List[Slot], *, user_id: str, avoid: List[str]):
    specs = [{**s.spec(), "skill": skill_of[s.slot]["skill"]} for s in slots]
    values = {"slots": data_block("slots", specs),
              "avoid": data_block("avoid", [qtext.shorten(a, questions.AVOID_CHARS) for a in avoid[:questions.MAX_AVOID]])}
    context = {"subtopics": sorted({s.subtopic for s in slots}), "slots": {s.slot: s.spec() for s in slots}}
    try:
        result = await get_llm_client().generate_json(questions.FEATURE, PROMPT, RoleQuestionBatch, user_id=user_id,
                                                      values=values, max_output_tokens=questions.MAX_OUTPUT_TOKENS,
                                                      temperature=0.5, validation_context=context)
    except LLMInvalidOutput:
        raise questions.QuizGenerationFailed()
    return {q.slot: q for q in result.data.questions}, result.prompt_ref


def _public(doc: dict, slot: Slot, skill: dict, source: str) -> dict:
    return {"id": str(doc["_id"]), "slot": slot.slot, "skill": skill["skill"], "skill_key": skill["skill_key"],
            "type": MCQ, "difficulty": doc["difficulty"], "weight": slot.weight, "subtopic": doc.get("subtopic", ""),
            "stem": doc["stem"], "options": doc["options"], "correct_index": doc["correct_index"],
            "explanation": doc.get("explanation", ""), "prompt_ref": doc.get("prompt_ref"), "source": source}


async def assemble_role(*, skills: List[str], user_id: str, db=None) -> dict:
    db = db if db is not None else get_database()
    chosen_skills = _skills(skills)
    if not chosen_skills:
        raise blueprint.BlueprintError("a role assessment needs at least one skill")

    # Slots: 3 per skill (easy / medium / hard); the sub-topic from the skill's cached topics, else "general".
    slots: List[Slot] = []
    skill_of: Dict[int, dict] = {}
    for skill in chosen_skills:
        cached = await db[bank.TOPICS].find_one({"skill_key": skill["skill_key"]}, {"subtopics": 1}) or {}
        topics_list = cached.get("subtopics") or []
        skill["subtopics_source"] = "cache" if topics_list else GENERAL
        for i, difficulty in enumerate(DIFFICULTIES):
            slot = Slot(slot=len(slots) + 1, batch=1, type=MCQ, difficulty=difficulty,
                        subtopic=topics_list[i % len(topics_list)] if topics_list else GENERAL, weight=WEIGHTS[difficulty])
            slots.append(slot)
            skill_of[slot.slot] = skill

    # Unseen bank questions first.
    chosen: Dict[int, tuple] = {}
    for skill in chosen_skills:
        pools = await _unseen(db, user_id, skill["skill_key"])
        for s in slots:
            if skill_of[s.slot] is skill and pools.get(s.difficulty):
                chosen[s.slot] = (pools[s.difficulty].pop(0), "bank")
    reused = len(chosen)

    # Generate the missing slots of all skills in at most MAX_CALLS batched calls.
    refs = set()
    missing = [s for s in slots if s.slot not in chosen]
    if missing:
        embedder = get_embedder()
        if not embedder.ready:
            raise ModelNotReady(embedder.model_name)
        avoid = []
        for skill in chosen_skills:
            avoid += await bank.recent_stems(db, skill["skill_key"], 5)
        calls_left = MAX_CALLS
        while missing and calls_left:
            # As few calls as possible (at most BATCH_MAX slots each); spare budget fills slots lost to duplicates.
            needed = min(calls_left, -(-len(missing) // BATCH_MAX))
            take = -(-len(missing) // needed)
            batch, missing = missing[:take], missing[take:]
            calls_left -= 1
            by_slot, ref = await _generate(skill_of, batch, user_id=user_id, avoid=avoid)
            refs.add(ref)
            for s in batch:
                q = by_slot[s.slot]
                fields = {"subtopic": s.subtopic, "type": MCQ, "difficulty": s.difficulty, "stem": q.stem,
                          "options": q.options, "correct_index": q.correct_index, "key_points": None,
                          "explanation": q.explanation}
                [doc] = await bank.insert_questions(db, embedder, skill_of[s.slot]["skill_key"], [fields], ref)
                avoid.insert(0, q.stem)
                if doc is not None:
                    chosen[s.slot] = (doc, "generated")
                else:
                    missing.append(s)  # a near-duplicate: retried by the next call while the budget lasts

    if not chosen:
        raise questions.QuizGenerationFailed()
    ordered = [s for s in slots if s.slot in chosen]
    out = [_public(chosen[s.slot][0], s, skill_of[s.slot], chosen[s.slot][1]) for s in ordered]
    for skill in chosen_skills:
        ids = [chosen[s.slot][0]["_id"] for s in ordered if skill_of[s.slot] is skill]
        await bank.mark_seen(db, user_id, skill["skill_key"], ids)
    return {
        "skills": [{"skill": k["skill"], "skill_key": k["skill_key"], "subtopics_source": k["subtopics_source"],
                    "questions": sum(1 for s in ordered if skill_of[s.slot] is k)} for k in chosen_skills],
        "questions": out,
        "prompt_refs": {"questions": sorted(refs)},
        "reused": reused, "generated": len(ordered) - reused, "unfilled": len(slots) - len(ordered),
    }
