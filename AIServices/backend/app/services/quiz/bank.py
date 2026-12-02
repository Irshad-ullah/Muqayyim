"""
The shared quiz question bank and per-user seen tracking (Module 7).

  ai_db.skill_topics    {skill_key (unique), skill, subtopics, prompt_ref, created_at}
  ai_db.quiz_questions  {skill_key, subtopic, subtopic_key, type, difficulty, stem, options, correct_index, key_points,
                         explanation, embedding, embedding_model, prompt_ref, created_at}
  ai_db.quiz_seen       {user_id, skill_key, question_ids[], updated_at}   unique (user_id, skill_key)

Near-duplicates are rejected before insert: a new question whose stem embedding (bge-small, L2-normalised) has
cosine ≥ DUPLICATE_THRESHOLD with a bank question of the same skill (same embedding model), or with a question
accepted earlier in the same batch, is not stored.
"""

import asyncio
from datetime import datetime, timezone
from typing import Dict, List, Optional

import numpy as np
from pymongo.errors import DuplicateKeyError

from app.services.quiz import text as qtext

TOPICS, QUESTIONS, SEEN = "skill_topics", "quiz_questions", "quiz_seen"
DUPLICATE_THRESHOLD = 0.90
_EPS = 1e-6  # stored vectors are float32: a cosine of exactly 0.90 must still count as a duplicate


async def ensure_quiz_indexes(db) -> None:
    await db[TOPICS].create_index("skill_key", unique=True)
    await db[QUESTIONS].create_index([("skill_key", 1), ("subtopic_key", 1), ("type", 1), ("difficulty", 1)])
    await db[QUESTIONS].create_index([("skill_key", 1), ("created_at", -1)])
    await db[SEEN].create_index([("user_id", 1), ("skill_key", 1)], unique=True)


async def embed(embedder, texts: List[str]) -> np.ndarray:
    return np.asarray(await asyncio.to_thread(embedder.embed_texts, list(texts)), dtype=np.float32)


async def _bank_matrix(db, skill_key: str, model: str) -> np.ndarray:
    rows = [doc["embedding"] async for doc in db[QUESTIONS].find(
        {"skill_key": skill_key, "embedding_model": model}, {"embedding": 1, "_id": 0})]
    return np.asarray(rows, dtype=np.float32) if rows else np.zeros((0, 0), dtype=np.float32)


async def insert_questions(db, embedder, skill_key: str, items: List[dict], prompt_ref: str) -> List[Optional[dict]]:
    """items: question fields (subtopic, type, difficulty, stem, options, correct_index, key_points, explanation).
    Returns a list aligned with `items`: the inserted document (with _id), or None for a rejected near-duplicate."""
    if not items:
        return []
    vectors = await embed(embedder, [f["stem"] for f in items])
    bank = await _bank_matrix(db, skill_key, embedder.model_name)
    out: List[Optional[dict]] = []
    accepted_vectors = []
    now = datetime.now(timezone.utc)
    for fields, vector in zip(items, vectors):
        near_bank = bool(bank.size) and float(np.max(bank @ vector)) >= DUPLICATE_THRESHOLD - _EPS
        near_batch = any(float(v @ vector) >= DUPLICATE_THRESHOLD - _EPS for v in accepted_vectors)
        if near_bank or near_batch:
            out.append(None)
            continue
        accepted_vectors.append(vector)
        out.append({**fields, "skill_key": skill_key, "subtopic_key": qtext.key(fields["subtopic"]),
                    "embedding": [float(x) for x in vector], "embedding_model": embedder.model_name,
                    "prompt_ref": prompt_ref, "created_at": now})
    accepted = [d for d in out if d is not None]
    if accepted:
        await db[QUESTIONS].insert_many(accepted)  # pymongo sets _id on each document in place
    return out


async def unseen_by_spec(db, user_id: str, skill_key: str, subtopic_keys: List[str]) -> Dict[tuple, List[dict]]:
    """Bank questions of the skill the user has not seen, grouped by (subtopic_key, type, difficulty), oldest first."""
    seen = await db[SEEN].find_one({"user_id": user_id, "skill_key": skill_key}, {"question_ids": 1}) or {}
    query = {"skill_key": skill_key, "subtopic_key": {"$in": subtopic_keys},
             "_id": {"$nin": seen.get("question_ids", [])}}
    groups: Dict[tuple, List[dict]] = {}
    async for doc in db[QUESTIONS].find(query, {"embedding": 0}).sort("created_at", 1):
        groups.setdefault((doc["subtopic_key"], doc["type"], doc["difficulty"]), []).append(doc)
    return groups


async def recent_stems(db, skill_key: str, limit: int) -> List[str]:
    return [d["stem"] async for d in db[QUESTIONS].find({"skill_key": skill_key}, {"stem": 1}).sort("created_at", -1).limit(limit)]


async def mark_seen(db, user_id: str, skill_key: str, question_ids: list) -> None:
    if not question_ids:
        return
    update = {"$addToSet": {"question_ids": {"$each": list(question_ids)}}, "$set": {"updated_at": datetime.now(timezone.utc)}}
    try:
        await db[SEEN].update_one({"user_id": user_id, "skill_key": skill_key}, update, upsert=True)
    except DuplicateKeyError:  # two first upserts raced on the unique index: the document exists now
        await db[SEEN].update_one({"user_id": user_id, "skill_key": skill_key}, update)
