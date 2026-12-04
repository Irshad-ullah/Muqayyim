"""
Mock interview configuration (Module 8). Plain constants, read by the services and routes; change them here.
"""

DOMAINS = [
    "Web Development", "Data Science", "DevOps", "Mobile Development", "Cybersecurity", "AI/ML", "Cloud", "QA/Testing",
]
DIFFICULTIES = ["easy", "medium", "hard"]
MODES = ["text", "video"]  # video: the browser transcribes speech (Web Speech API); answers always arrive as text

CATEGORIES = ["technical", "problem_solving", "behavioural"]
QUESTION_COUNT = 5  # 2 technical, 2 problem_solving, 1 behavioural
MIN_QUESTIONS, MAX_QUESTIONS = 3, 8

TIME_LIMIT_SEC = 120  # per question
MAX_TIME_LIMIT_SEC = 180
GRACE_SEC = 15  # accepted after the limit without being marked late
MAX_INTERVIEWS_PER_DAY = 3  # per user, Asia/Karachi day; a failed generation is not counted
TIMEZONE_OFFSET_HOURS = 5  # Asia/Karachi (UTC+5, no daylight saving)
EXPIRY_HOURS = 2  # an in_progress interview older than this is expired (lazily, on the next read / create)

MAX_ANSWER_CHARS = 3000
AVOID_LAST = 15  # the user's last question texts in the domain, sent as "do not repeat"

# Filler words / phrases counted in spoken answers (whole words, case-insensitive).
FILLER_WORDS = ["um", "uh", "like", "you know", "basically", "actually", "so", "i mean"]


def category_plan(count: int = QUESTION_COUNT) -> dict:
    """Questions per category: 1 behavioural, the rest split technical / problem_solving (technical first)."""
    count = max(MIN_QUESTIONS, min(MAX_QUESTIONS, count))
    rest = count - 1
    return {"technical": (rest + 1) // 2, "problem_solving": rest // 2, "behavioural": 1}
