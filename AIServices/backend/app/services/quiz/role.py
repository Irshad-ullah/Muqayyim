"""
Role assessment assembly (Module 7 Part 4b), behind POST /internal/quiz/assemble_role.

- Input: up to MAX_SKILLS skill names (Core picks them from the career match). Per skill: 3 MCQ slots, one easy, one
  medium, one hard (weights 1 / 2 / 3).
- Unseen bank questions first: any sub-topic of the skill, same type and difficulty, oldest first.
- No sub-topic call: a generated question uses the skill's cached sub-topics (ai_db.skill_topics) when present, in
  turn, else the sub-topic "general".
- All missing slots of all skills are generated in at most MAX_CALLS batched calls (prompt quiz_role, feature
  quiz_generate → the assessment key profile; no LLM cache, so a retry gets a fresh answer), each validated like
  quiz_questions (the client's corrective retry). Near-duplicates (cosine ≥ 0.90) and exact stem repeats are not
  stored. Fallbacks for slots still empty (difficulty fixed): a. up to EXTRA_ROUNDS more calls; c. a question of the
  same skill and difficulty this user saw longest ago, at most MAX_REUSED_SEEN per assessment (reused_seen). What is
  still empty is left out and reported as `unfilled` (Core decides whether enough questions remain).
- Generated questions go into the shared bank; the returned ids are marked seen per skill. Answers are returned
  (internal response; Core scores). Each call and the assessment are logged as counts only.
"""

import logging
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
EXTRA_ROUNDS = 2  # calls after the first pass, for slots still empty
MAX_REUSED_SEEN = 4
logger = logging.getLogger(__name__)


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
                                                      temperature=0.5, validation_context=context, use_cache=False)
    except LLMInvalidOutput:
        raise questions.QuizGenerationFailed()
    return {q.slot: q for q in result.data.questions}, result.prompt_ref, len(result.reject_reason or [])


def _public(doc: dict, slot: Slot, skill: dict, source: str) -> dict:
    return {"id": str(doc["_id"]), "slot": slot.slot, "skill": skill["skill"], "skill_key": skill["skill_key"],
            "type": MCQ, "difficulty": doc["difficulty"], "weight": slot.weight, "subtopic": doc.get("subtopic", ""),
            "stem": doc["stem"], "options": doc["options"], "correct_index": doc["correct_index"],
            "explanation": doc.get("explanation", ""), "prompt_ref": doc.get("prompt_ref"), "source": source,
            **({"reused_seen": True} if source == "reused_seen" else {})}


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
    stats = {"generated": 0, "near_duplicates": 0, "check_rejections": 0, "reused_seen": 0}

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
        # The first pass needs at most MAX_CALLS calls; then up to EXTRA_ROUNDS more for slots still empty.
        calls_left = min(MAX_CALLS, -(-len(missing) // BATCH_MAX)) + EXTRA_ROUNDS
        call_no = 0
        while missing and calls_left:
            # As few calls as possible (at most BATCH_MAX slots each); the rest of the budget refills empty slots.
            needed = min(calls_left, -(-len(missing) // BATCH_MAX))
            take = -(-len(missing) // needed)
            batch, missing = missing[:take], missing[take:]
            calls_left -= 1
            call_no += 1
            counts = {"slots": len(batch), "generated": 0, "near_duplicates": 0, "check_rejections": 0}
            try:
                by_slot, ref, checks = await _generate(skill_of, batch, user_id=user_id, avoid=avoid)
            except questions.QuizGenerationFailed:  # invalid twice: the whole call counts as rejected
                counts["check_rejections"] = len(batch)
                stats["check_rejections"] += len(batch)
                missing.extend(batch)
                _log_call(call_no, counts)
                continue
            refs.add(ref)
            counts["check_rejections"] = checks
            stats["check_rejections"] += checks
            for s in batch:
                q = by_slot[s.slot]
                fields = {"subtopic": s.subtopic, "type": MCQ, "difficulty": s.difficulty, "stem": q.stem,
                          "options": q.options, "correct_index": q.correct_index, "key_points": None,
                          "explanation": q.explanation}
                [doc] = await bank.insert_questions(db, embedder, skill_of[s.slot]["skill_key"], [fields], ref)
                avoid.insert(0, q.stem)
                if doc is not None:
                    chosen[s.slot] = (doc, "generated")
                    counts["generated"] += 1
                else:
                    missing.append(s)  # a near-duplicate: retried by the next call while the budget lasts
                    counts["near_duplicates"] += 1
            stats["generated"] += counts["generated"]
            stats["near_duplicates"] += counts["near_duplicates"]
            _log_call(call_no, counts)

    # c. questions this user saw longest ago (same skill and difficulty), at most MAX_REUSED_SEEN
    moved: Dict[str, list] = {}
    empty = [s for s in slots if s.slot not in chosen]
    if empty:
        taken = {str(doc["_id"]) for doc, _ in chosen.values()}
        seen_by_skill: Dict[str, List[dict]] = {}
        for s in empty:
            if stats["reused_seen"] >= MAX_REUSED_SEEN:
                break
            key = skill_of[s.slot]["skill_key"]
            if key not in seen_by_skill:
                seen_by_skill[key] = [d for d in await bank.seen_oldest_first(db, user_id, key)
                                      if str(d["_id"]) not in taken and d["type"] == MCQ]
            pick = next((d for d in seen_by_skill[key] if d["difficulty"] == s.difficulty), None)
            if pick is None:
                continue
            seen_by_skill[key].remove(pick)
            chosen[s.slot] = (pick, "reused_seen")
            moved.setdefault(key, []).append(pick["_id"])
            stats["reused_seen"] += 1

    unfilled = len([s for s in slots if s.slot not in chosen])
    logger.info("quiz assembled mode=role slots=%d bank=%d generated=%d near_duplicates=%d check_rejections=%d "
                "fallback_seen=%d unfilled=%d", len(slots), reused, stats["generated"], stats["near_duplicates"],
                stats["check_rejections"], stats["reused_seen"], unfilled)
    if not chosen:
        raise questions.QuizGenerationFailed()
    ordered = [s for s in slots if s.slot in chosen]
    out = [_public(chosen[s.slot][0], s, skill_of[s.slot], chosen[s.slot][1]) for s in ordered]
    for skill in chosen_skills:
        ids = [chosen[s.slot][0]["_id"] for s in ordered if skill_of[s.slot] is skill]
        await bank.mark_seen(db, user_id, skill["skill_key"], ids, moved=moved.get(skill["skill_key"]))
    return {
        "skills": [{"skill": k["skill"], "skill_key": k["skill_key"], "subtopics_source": k["subtopics_source"],
                    "questions": sum(1 for s in ordered if skill_of[s.slot] is k)} for k in chosen_skills],
        "questions": out,
        "prompt_refs": {"questions": sorted(refs)},
        "reused": reused, "generated": stats["generated"], "reused_seen": stats["reused_seen"],
        "unfilled": len(slots) - len(ordered),
    }


def _log_call(call_no: int, counts: dict) -> None:
    """One generation call of a role assessment, as counts only (never a question or a skill)."""
    logger.info("quiz batch mode=role call=%d slots=%d generated=%d near_duplicates=%d check_rejections=%d",
                call_no, counts["slots"], counts["generated"], counts["near_duplicates"], counts["check_rejections"])
