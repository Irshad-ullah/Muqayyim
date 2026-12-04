"""
Mock interview scoring (Module 8) — pure functions only, no I/O. All scores are 0-100 integers (None = not measured).

Per answer
- Speech answers only: wpm = words ÷ (durationSec / 60); fillerCount = filler words / phrases from the config list.
- Sanity cap: the technical and problem-solving scores used are min(LLM value, 20 + 80 × covered / expected), and an
  answer under 15 words is capped at 20. Skipped or empty answers score 0 everywhere (no LLM call).

Categories
- Technical = average technical score of the technical questions.
- Problem-Solving = average problem-solving score of the problem_solving questions.
- Communication: per answer, speech = 60 % clarity + 40 % delivery, text = clarity; averaged over all questions.
  Delivery: 110-160 wpm = 100; below, 100 × wpm / 110; above, 100 × 160 / wpm; minus a filler penalty
  (5 points per filler per 100 words, at most 40).
- Confidence (speech / video mode only; None in text mode): 70 % the LLM's confidence (average over the spoken
  answers) + 30 % fluency, fluency = 100 − filler penalty (over all spoken words) − 100 × skipped share.
- Overall total = average of the available categories. Everything rounded to integers.

Prompting penalty (per question, at completion): technical and problem-solving lose
PROMPTING_PENALTY_PER_PROBE per probing follow-up that was needed, at most PROMPTING_PENALTY_MAX (never below 0).
"""

import re
from typing import Iterable, List, Optional

from app.config.interview import FILLER_WORDS

SHORT_ANSWER_WORDS = 15
SHORT_ANSWER_CAP = 20
WPM_LOW, WPM_HIGH = 110, 160
FILLER_PENALTY_PER_100_WORDS = 5
FILLER_PENALTY_MAX = 40

_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'+#.-]*")
_FILLERS = [re.compile(r"(?<![A-Za-z0-9'])" + r"\s+".join(map(re.escape, f.split())) + r"(?![A-Za-z0-9'])", re.I)
            for f in FILLER_WORDS]


def word_count(text: Optional[str]) -> int:
    return len(_WORD.findall(text or ""))


def filler_count(text: Optional[str]) -> int:
    return sum(len(p.findall(text or "")) for p in _FILLERS)


def wpm(text: Optional[str], duration_sec: Optional[float]) -> Optional[int]:
    if not duration_sec or duration_sec <= 0:
        return None
    return round(word_count(text) / (duration_sec / 60))


def capped(value: Optional[int], covered: int, expected: int, words: int) -> Optional[int]:
    """The sanity cap for the technical / problem-solving scores."""
    if value is None:
        return None
    limit = 20 + 80 * covered / expected if expected > 0 else 100
    result = min(value, limit)
    if words < SHORT_ANSWER_WORDS:
        result = min(result, SHORT_ANSWER_CAP)
    return round(result)


def filler_penalty(fillers: int, words: int) -> float:
    if words <= 0:
        return 0.0
    return min(FILLER_PENALTY_MAX, FILLER_PENALTY_PER_100_WORDS * fillers * 100 / words)


def delivery_score(words_per_minute: Optional[int], fillers: int, words: int) -> Optional[float]:
    if words_per_minute is None:
        return None
    if WPM_LOW <= words_per_minute <= WPM_HIGH:
        pace = 100.0
    elif words_per_minute < WPM_LOW:
        pace = 100.0 * words_per_minute / WPM_LOW
    else:
        pace = 100.0 * WPM_HIGH / words_per_minute
    return max(0.0, pace - filler_penalty(fillers, words))


def _avg(values: Iterable[Optional[float]]) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def _round(value: Optional[float]) -> Optional[int]:
    return None if value is None else int(round(value))


def pace(answers: List[dict]) -> Optional[dict]:
    """The overall speaking pace over spoken answers [{text, durationSec}]: {wpm, fillerCount, words, seconds}."""
    words = sum(word_count(a.get("text")) for a in answers)
    seconds = sum(a.get("durationSec") or 0 for a in answers)
    if not answers or not words:
        return None
    return {"wpm": wpm(" ".join(a.get("text") or "" for a in answers), seconds), "words": words,
            "seconds": round(seconds, 1), "fillerCount": sum(filler_count(a.get("text")) for a in answers)}


def prompting_penalty(probes: int, per: int = 5, cap: int = 15) -> int:
    """Points taken off a question's technical / problem-solving score for the probing follow-ups it needed."""
    return min(cap, per * max(0, int(probes or 0)))


def penalised(scores: dict, penalty: int) -> dict:
    """The scores with the penalty applied to technical and problemSolving (None stays None, never below 0)."""
    out = dict(scores or {})
    for key in ("technical", "problemSolving"):
        if out.get(key) is not None:
            out[key] = max(0, out[key] - penalty)
    return out


def answer_communication(answer: dict) -> float:
    """Per-answer communication: speech = 60 % clarity + 40 % delivery; text (or no measurable pace) = clarity."""
    scores = answer.get("scores") or {}
    clarity = scores.get("clarity") or 0
    if answer.get("source") == "speech" and not answer.get("skipped"):
        delivery = delivery_score(answer.get("wpm"), answer.get("fillerCount") or 0, word_count(answer.get("text")))
        if delivery is not None:
            return 0.6 * clarity + 0.4 * delivery
    return float(clarity)


def overall(questions: List[dict], answers: List[dict], mode: str) -> dict:
    """{technical, communication, problemSolving, confidence, total} for a finished interview."""
    by_idx = {a["qIdx"]: a for a in answers}
    tech, solving, comm = [], [], []
    for q in questions:
        a = by_idx.get(q["idx"]) or {"skipped": True, "scores": {}}
        scores = a.get("scores") or {}
        if q["category"] == "technical":
            tech.append(scores.get("technical") or 0)
        if q["category"] == "problem_solving":
            solving.append(scores.get("problemSolving") or 0)
        comm.append(answer_communication(a))

    confidence = None
    if mode != "text":
        spoken = [by_idx[q["idx"]] for q in questions
                  if q["idx"] in by_idx and by_idx[q["idx"]].get("source") == "speech" and not by_idx[q["idx"]].get("skipped")]
        llm_conf = _avg((a.get("scores") or {}).get("confidence") for a in spoken)
        words = sum(word_count(a.get("text")) for a in spoken)
        fillers = sum(a.get("fillerCount") or 0 for a in spoken)
        skipped = sum(1 for q in questions if (by_idx.get(q["idx"]) or {"skipped": True}).get("skipped"))
        fluency = max(0.0, 100 - filler_penalty(fillers, words) - 100 * skipped / max(1, len(questions)))
        # no spoken answer at all (every answer typed in a video interview) → confidence is not measured
        confidence = 0.7 * (llm_conf or 0) + 0.3 * fluency if spoken else None

    result = {
        "technical": _round(_avg(tech)),
        "communication": _round(_avg(comm)),
        "problemSolving": _round(_avg(solving)),
        "confidence": _round(confidence),
    }
    result["total"] = _round(_avg(result.values()))
    return result
