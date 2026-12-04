"""
LLM output schemas of the mock interview (Module 8), validated in code; failed checks are reported by NAME only
(client.NAMED_CHECKS): url_found, too_long, category_counts, points_count, duplicate_question,
points_not_from_expected, score_rules. The client gives one corrective retry, then LLMInvalidOutput.
"""

from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.services.llm import text_checks

QUESTION_MIN, QUESTION_MAX = 20, 400
POINT_MAX, MIN_POINTS, MAX_POINTS = 200, 3, 5
FEEDBACK_MAX = 600
SUMMARY_MAX, ITEM_MAX, MIN_ITEMS, MAX_ITEMS = 800, 200, 3, 5


def norm(text: str) -> str:
    """Comparison key for duplicates and point matching: lower-case, single spaces, no trailing punctuation."""
    return text_checks.key(text)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ── questions ─────────────────────────────────────────────────────────────────
class GeneratedQuestion(_Strict):
    category: Literal["technical", "problem_solving", "behavioural"]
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


class QuestionSet(_Strict):
    questions: List[GeneratedQuestion] = Field(..., min_length=1, max_length=8)

    @model_validator(mode="before")
    @classmethod
    def _bare_list(cls, data):
        return {"questions": data} if isinstance(data, list) else data

    @model_validator(mode="after")
    def _against_the_plan(self, info: ValidationInfo):
        ctx = info.context or {}
        plan = ctx.get("plan")
        if plan is not None:
            got = {c: sum(1 for q in self.questions if q.category == c) for c in plan}
            if got != plan or len(self.questions) != sum(plan.values()):
                raise PydanticCustomError("category_counts", "use exactly the number of questions per category in PLAN")
        seen = set(ctx.get("avoid_keys") or ())
        for q in self.questions:
            k = norm(q.text)
            if k in seen:
                raise PydanticCustomError("duplicate_question", "every question must be new")
            seen.add(k)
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
