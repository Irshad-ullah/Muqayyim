"""
Quiz assembly (Module 7), behind POST /internal/quiz/assemble.

1. Sub-topics: full mode → topics.get_or_create_topics (hint / cache / LLM); practice mode → the weak sub-topics
   (mapped onto the skill's known sub-topic spelling when they match; no topic call).
2. Blueprint (blueprint.full / blueprint.practice).
3. Each slot takes an unseen bank question of the same skill, sub-topic, type and difficulty (oldest first).
4. Only the slots still empty are generated: one LLM call per blueprint batch, then near-duplicates (cosine ≥ 0.90)
   are rejected before insert; slots left empty by rejected duplicates get ONE more call (the rejected and accepted
   stems added to the avoid list); still empty → QUIZ_GENERATION_FAILED. Questions inserted before a failure stay in
   the bank (reused next time) but are not marked seen.
5. The returned question ids are marked seen for the user. Answers are included (internal response: Core grades).
"""

from typing import Dict, List, Optional

from app.config.database import get_database
from app.services.embeddings.model import ModelNotReady, get_embedder
from app.services.quiz import bank, blueprint, questions, text as qtext, topics
from app.services.quiz.blueprint import Slot

GENERATION_ROUNDS = 2  # the batch call + one call for slots emptied by near-duplicate rejection


def _public(doc: dict, slot: Slot, source: str) -> dict:
    out = {"id": str(doc["_id"]), "slot": slot.slot, "batch": slot.batch, "type": doc["type"],
           "difficulty": doc["difficulty"], "weight": slot.weight, "subtopic": slot.subtopic, "stem": doc["stem"],
           "explanation": doc.get("explanation", ""), "prompt_ref": doc.get("prompt_ref"), "source": source}
    if doc["type"] == blueprint.MCQ:
        out.update(options=doc["options"], correct_index=doc["correct_index"])
    else:
        out["key_points"] = doc["key_points"]
    return out


def _fields(q: questions.GeneratedQuestion, slot: Slot) -> dict:
    """What is stored for a generated question (the slot's sub-topic spelling, not the model's)."""
    return {"subtopic": slot.subtopic, "type": q.type, "difficulty": q.difficulty, "stem": q.stem,
            "options": q.options, "correct_index": q.correct_index, "key_points": q.key_points,
            "explanation": q.explanation}


def _practice_subtopics(weak: List[str], known: List[str]) -> List[str]:
    by_key = {qtext.key(k): k for k in known}
    out, seen = [], set()
    for item in topics.normalise_hints(weak)[:blueprint.MAX_WEAK_SUBTOPICS]:
        k = qtext.key(item)
        if k not in seen:
            seen.add(k)
            out.append(by_key.get(k, item))
    return out


async def assemble(*, skill: str, user_id: str, mode: str = "full", hint_subtopics: Optional[List[str]] = None,
                   weak_subtopics: Optional[List[str]] = None, db=None) -> dict:
    db = db if db is not None else get_database()
    if mode == "practice":
        skill_key, name = topics.skill_identity(skill)
        known = await db[bank.TOPICS].find_one({"skill_key": skill_key}, {"subtopics": 1}) or {}
        subtopic_list = _practice_subtopics(weak_subtopics or [], known.get("subtopics", []))
        topic_info = {"skill_key": skill_key, "skill": name, "subtopics": subtopic_list, "source": "weak", "prompt_ref": None}
        slots = blueprint.practice(subtopic_list)
    else:
        topic_info = await topics.get_or_create_topics(skill, hint_subtopics, user_id=user_id, db=db)
        skill_key, name, subtopic_list = topic_info["skill_key"], topic_info["skill"], topic_info["subtopics"]
        slots = blueprint.full(subtopic_list)

    # 3. unseen bank questions per slot
    pools = await bank.unseen_by_spec(db, user_id, skill_key, sorted({qtext.key(s.subtopic) for s in slots}))
    chosen: Dict[int, tuple] = {}
    for s in slots:
        pool = pools.get((qtext.key(s.subtopic), s.type, s.difficulty))
        if pool:
            chosen[s.slot] = (pool.pop(0), "bank")
    reused = len(chosen)

    # 4. generate only the missing slots, batch by batch
    question_refs = set()
    missing = [s for s in slots if s.slot not in chosen]
    if missing:
        embedder = get_embedder()
        if not embedder.ready:  # before spending LLM calls: generated questions cannot be de-duplicated yet
            raise ModelNotReady(embedder.model_name)
        avoid = await bank.recent_stems(db, skill_key, questions.MAX_AVOID)
        for _, batch_slots in blueprint.by_batch(missing).items():
            todo = list(batch_slots)
            for _round in range(GENERATION_ROUNDS):
                by_slot, ref = await questions.generate_batch(name, subtopic_list, todo, user_id=user_id, avoid_stems=avoid)
                question_refs.add(ref)
                slot_of = {s.slot: s for s in todo}
                numbers = sorted(by_slot)
                items = [_fields(by_slot[n], slot_of[n]) for n in numbers]
                stored = await bank.insert_questions(db, embedder, skill_key, items, ref)
                for n, doc in zip(numbers, stored):
                    if doc is not None:
                        chosen[n] = (doc, "generated")
                avoid = [f["stem"] for f in items] + avoid  # accepted and rejected: never asked for again
                todo = [s for s in todo if s.slot not in chosen]
                if not todo:
                    break
            if todo:
                raise questions.QuizGenerationFailed()

    # 5. mark seen, answer
    ordered = [_public(chosen[s.slot][0], s, chosen[s.slot][1]) for s in slots]
    await bank.mark_seen(db, user_id, skill_key, [chosen[s.slot][0]["_id"] for s in slots])
    return {
        "skill": name, "skill_key": skill_key, "mode": mode,
        "subtopics": subtopic_list, "subtopics_source": topic_info["source"],
        "blueprint": blueprint.summary(slots),
        "questions": ordered,
        "prompt_refs": {"topics": topic_info.get("prompt_ref"), "questions": sorted(question_refs)},
        "reused": reused, "generated": len(slots) - reused,
    }
