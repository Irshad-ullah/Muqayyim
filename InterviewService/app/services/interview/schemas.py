"""
LLM output schemas of the mock interview (Module 8), validated in code; failed checks are reported by NAME only
(client.NAMED_CHECKS): url_found, too_long, plan_mismatch, points_count, duplicate_question, points_not_from_expected,
score_rules, followup_reveals_points, followup_not_grounded, followup_generic. The client gives one corrective retry,
then LLMInvalidOutput — or, with salvage=LooseTurnEvaluation, the evaluation without its follow-up checks (the caller
then drops the follow-up and moves on).

Also the code-only answer checks: is_non_answer (gibberish / punctuation / too short — no AI call) and content_words
(the grounding check of follow-ups).
"""

import re
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.services.llm import text_checks

QUESTION_MIN, QUESTION_MAX = 20, 400
POINT_MAX, MIN_POINTS, MAX_POINTS = 200, 3, 5
FEEDBACK_MAX = 600
SUMMARY_MAX, ITEM_MAX, MIN_ITEMS, MAX_ITEMS = 800, 200, 3, 5
FOLLOWUP_MAX, TRANSITION_MAX, NOTE_MAX, TOPIC_MAX = 300, 120, 200, 80
ANSWER_TYPES = ("nonsense", "off_topic", "partial", "good")
GENERIC_OVERLAP = 0.7  # a follow-up whose content words are mostly the main question's is "the question reworded"
BANNED_OPENERS = (
    "can you walk me through your approach", "walk me through your approach", "can you elaborate on your answer",
    "can you elaborate further", "tell me more about your answer", "can you explain your answer in more detail",
    "could you expand on your answer", "can you give more details",
)
STOPWORDS = frozenset("""
about above after again against also because been before being below between both could does doing down during each
even ever every from further have having here hers herself himself into itself just like make many more most much
must myself only other ours ourselves over same should some such than that their theirs them themselves then there
these they this those through under until very want were what when where which while whom will with would your yours
yourself yourselves answer answers question questions said thing things think really maybe kind sort well know
""".split())

_WORD = re.compile(r"[A-Za-z]+")
_VOWEL = re.compile(r"[aeiouyAEIOUY]")


def norm(text: str) -> str:
    """Comparison key for duplicates and point matching: lower-case, single spaces, no trailing punctuation."""
    return text_checks.key(text)


# ── code-only answer checks ───────────────────────────────────────────────────
def real_words(text: Optional[str]) -> List[str]:
    """Words of letters, at least 2 long, containing a vowel (so "ggjhg" counts, "mmm" and "dg" do not)."""
    return [w for w in _WORD.findall(text or "") if len(w) >= 2 and _VOWEL.search(w)]


def is_non_answer(text: Optional[str]) -> bool:
    """A non-answer: fewer than 4 real words, or less than 50 % of the characters are letters or spaces."""
    t = (text or "").strip()
    if not t:
        return True
    letters = sum(1 for c in t if c.isalpha() or c.isspace())
    return len(real_words(t)) < 4 or letters / len(t) < 0.5


def content_words(text: Optional[str]) -> set:
    """Lower-case words of at least 4 letters that are not stopwords."""
    return {w for w in (x.lower() for x in _WORD.findall(text or "")) if len(w) >= 4 and w not in STOPWORDS}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ── questions ─────────────────────────────────────────────────────────────────
class NextQuestion(_Strict):
    """One main question: text + 3-5 expectedPoints (the first question, and every adaptive next question)."""
    text: str
    expectedPoints: List[str]

    @field_validator("text")
    @classmethod
    def _text(cls, value: str) -> str:
        value = text_checks.check_text(value, QUESTION_MAX, "a question")
        if len(value) < QUESTION_MIN:
            raise ValueError(f"a question must have at least {QUESTION_MIN} characters")
        return value

    @field_validator("expectedPoints")
    @classmethod
    def _points(cls, value: List[str]) -> List[str]:
        points = [text_checks.check_text(p, POINT_MAX, "an expected point") for p in value]
        points = [p for p in points if p]
        if not MIN_POINTS <= len(points) <= MAX_POINTS or len({norm(p) for p in points}) != len(points):
            raise PydanticCustomError("points_count", "each question needs 3 to 5 different expectedPoints")
        return points

    @model_validator(mode="after")
    def _new(self, info: ValidationInfo):
        if norm(self.text) in set((info.context or {}).get("avoid_keys") or ()):
            raise PydanticCustomError("duplicate_question", "every question must be new")
        return self


class GeneratedQuestion(NextQuestion):
    category: Literal["technical", "problem_solving", "behavioural"]


class PlanSlot(_Strict):
    category: Literal["technical", "problem_solving", "behavioural"]
    topic: str

    @field_validator("topic")
    @classmethod
    def _topic(cls, value: str) -> str:
        value = text_checks.check_text(value, TOPIC_MAX, "a topic")
        if not value:
            raise ValueError("a topic is empty")
        return value


class InterviewPlan(_Strict):
    """interview_questions@v4: the plan of all slots (category + short topic, in ORDER) and question 1 in full."""
    plan: List[PlanSlot]
    question: NextQuestion

    @model_validator(mode="after")
    def _against_the_order(self, info: ValidationInfo):
        order = (info.context or {}).get("order")
        if order is not None and [s.category for s in self.plan] != list(order):
            raise PydanticCustomError("plan_mismatch", "the plan must have exactly the categories in ORDER")
        if len({norm(s.topic) for s in self.plan}) != len(self.plan):
            raise PydanticCustomError("plan_mismatch", "every topic must be different")
        return self


# ── answer evaluation ─────────────────────────────────────────────────────────
class AnswerEvaluation(_Strict):
    technicalAccuracy: int = Field(..., ge=0, le=100)
    problemSolving: Optional[int] = Field(None, ge=0, le=100)
    clarity: int = Field(..., ge=0, le=100)
    confidence: Optional[int] = Field(None, ge=0, le=100)
    coveredPoints: List[str] = Field(default_factory=list)
    missedPoints: List[str] = Field(default_factory=list)
    feedback: str

    @field_validator("feedback")
    @classmethod
    def _feedback(cls, value: str) -> str:
        return text_checks.check_text(value, FEEDBACK_MAX, "feedback")

    @field_validator("coveredPoints", "missedPoints")
    @classmethod
    def _points(cls, value: List[str]) -> List[str]:
        return [text_checks.check_text(p, POINT_MAX, "a point") for p in value]

    @model_validator(mode="after")
    def _rules(self, info: ValidationInfo):
        ctx = info.context or {}
        category, source = ctx.get("category"), ctx.get("source")
        if category is not None and (self.problemSolving is None) != (category != "problem_solving"):
            raise PydanticCustomError("score_rules", "problemSolving only for problem_solving questions")
        if source is not None and (self.confidence is None) != (source == "text"):
            raise PydanticCustomError("score_rules", "confidence null for typed answers, a number for spoken ones")
        expected = {norm(p): p for p in ctx.get("expected") or []}
        if expected:
            covered = [norm(p) for p in self.coveredPoints]
            missed = [norm(p) for p in self.missedPoints]
            if any(k not in expected for k in covered + missed) or set(covered) & set(missed) \
                    or len(set(covered)) != len(covered) or len(set(missed)) != len(missed):
                raise PydanticCustomError("points_not_from_expected", "covered / missed points must come from EXPECTED_POINTS")
            # Store the expected points' own spelling.
            self.coveredPoints = [expected[k] for k in covered]
            self.missedPoints = [expected[k] for k in missed]
        return self


def follow_up_problem(follow_up: str, answer_type: str, ctx: dict) -> Optional[str]:
    """The named check a follow-up fails, or None. Never names an expected point; no banned generic opener; after a
    partial answer it builds on the candidate's own words (a shared content word) and is not the main question
    reworded. An off-topic redirect may name what was asked."""
    probe = norm(follow_up)
    if any(norm(p) and norm(p) in probe for p in ctx.get("expected") or []):
        return "followup_reveals_points"
    if any(opener in probe for opener in BANNED_OPENERS):
        return "followup_generic"
    if answer_type == "partial":
        words = content_words(follow_up)
        asked = content_words(ctx.get("question_text"))
        if words and len(words & asked) / len(words) >= GENERIC_OVERLAP:
            return "followup_generic"
        if not words & content_words(ctx.get("answers_text")):
            return "followup_not_grounded"
    return None


class TurnEvaluation(AnswerEvaluation):
    """The evaluation of a whole question so far (all real answers to it), with what the interviewer does next:
    answerType (nonsense / off_topic / partial / good), followUp (a probing question or null), a short neutral
    transition, a private note (facts the candidate stated) and nextQuestion (the next slot's question when the
    question ends; validated separately by the caller). good / nonsense never keep a follow-up."""
    answerType: Literal["nonsense", "off_topic", "partial", "good"]
    followUp: Optional[str] = None
    transition: str = ""
    note: Optional[str] = None
    nextQuestion: Optional[Any] = None

    @field_validator("followUp")
    @classmethod
    def _follow_up(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return text_checks.check_text(value, FOLLOWUP_MAX, "the follow-up question") or None

    @field_validator("transition")
    @classmethod
    def _transition(cls, value: str) -> str:
        return text_checks.check_text(value or "", TRANSITION_MAX, "the transition")

    @field_validator("note", mode="before")
    @classmethod
    def _note(cls, value) -> Optional[str]:
        """Lenient: a private note is cut to its limit and dropped when it holds a web address (never a retry)."""
        if not isinstance(value, str) or not value.strip():
            return None
        value = text_checks.shorten(value, NOTE_MAX)
        return None if text_checks.has_url(value) else value

    @model_validator(mode="after")
    def _follow_up_quality(self, info: ValidationInfo):
        if self.answerType in ("good", "nonsense"):
            self.followUp = None
        if self.followUp:
            problem = follow_up_problem(self.followUp, self.answerType, info.context or {})
            if problem:
                raise PydanticCustomError(problem, "the follow-up question is not acceptable")
        return self


class LooseTurnEvaluation(TurnEvaluation):
    """Salvage: the same evaluation without the follow-up checks — the caller drops the follow-up."""

    @model_validator(mode="after")
    def _follow_up_quality(self, info: ValidationInfo):
        if self.answerType in ("good", "nonsense"):
            self.followUp = None
        return self


# ── report ────────────────────────────────────────────────────────────────────
class InterviewReport(_Strict):
    summary: str
    strengths: List[str]
    improvements: List[str]

    @field_validator("summary")
    @classmethod
    def _summary(cls, value: str) -> str:
        value = text_checks.check_text(value, SUMMARY_MAX, "the summary")
        if not value:
            raise ValueError("the summary is empty")
        return value

    @field_validator("strengths", "improvements")
    @classmethod
    def _items(cls, value: List[str]) -> List[str]:
        items = [x for x in (text_checks.check_text(i, ITEM_MAX, "an item") for i in value) if x]
        if not MIN_ITEMS <= len(items) <= MAX_ITEMS:
            raise ValueError("3 to 5 items")
        return items
