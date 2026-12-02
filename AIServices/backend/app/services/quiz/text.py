"""Shared text rules for quizzes (Module 7): cleaning, comparison keys and the named validation checks."""

import re

from pydantic_core import PydanticCustomError

from app.services.llm.privacy import URL  # full URLs, and bare lower-case domains (ASP.NET, Node.js stay allowed)


def clean(text) -> str:
    """Whitespace collapsed, ends trimmed."""
    return " ".join(str(text or "").split())


def key(text) -> str:
    """Comparison key: case-insensitive, whitespace collapsed, trailing punctuation ignored."""
    return clean(text).lower().rstrip(" .;:?!")


def has_url(text: str) -> bool:
    return bool(URL.search(text or ""))


def check_text(value: str, limit: int, what: str) -> str:
    """Raises the named checks url_found / too_long; returns the cleaned text."""
    value = clean(value)
    if has_url(value):
        raise PydanticCustomError("url_found", "URLs, web addresses and domain names are not allowed")
    if len(value) > limit:
        raise PydanticCustomError("too_long", "{what} must be at most {limit} characters", {"what": what, "limit": limit})
    return value


def shorten(text: str, limit: int) -> str:
    """At most `limit` characters, cut at a word boundary when possible."""
    text = clean(text)
    if len(text) <= limit:
        return text
    cut = text[:limit + 1].rsplit(" ", 1)[0] if " " in text[:limit + 1] else text[:limit]
    return re.sub(r"[\s,;:.-]+$", "", cut[:limit])
