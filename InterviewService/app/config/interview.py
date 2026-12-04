"""
Mock interview configuration (Module 8). Plain constants, read by the services and routes; change them here.
"""

# Interviews are for the user's SELECTED careers (Profile.targetRoles still in their matches), read from CoreServices
# (GET /internal/users/:id/interview-roles): { roleId, title, requirements: up to 10 skill names }.
ROLE_ID_PATTERN = r"^(onet|esco|curated|manual):[A-Za-z0-9._-]{1,100}$"  # the same profession ids as Core
DIFFICULTIES = ["easy", "medium", "hard"]
MODES = ["text", "video"]  # video: the browser transcribes speech (Web Speech API); answers always arrive as text

CATEGORIES = ["technical", "problem_solving", "behavioural"]
# The main questions, in interview order: a behavioural warm-up, technical questions of increasing depth, problem
# solving, a behavioural close.
STRUCTURE = ["behavioural", "technical", "technical", "technical", "problem_solving", "problem_solving", "behavioural"]
QUESTION_COUNT = len(STRUCTURE)
# Follow-ups: the MODEL decides when to stop probing (answer sufficient, the candidate can't go further, the next probe
# would repeat one, the topic time is used). Code only enforces the topic time budget (the candidate's answer time on
# the question, rephrase requests not counted) and a hidden safety cap — neither is shown to the candidate.
TOPIC_TIME_BUDGET_SEC = {"behavioural": 240, "technical": 360, "problem_solving": 360}
FOLLOWUP_SAFETY_CAP = 5  # follow-ups per question, never shown
# Prompting penalty: the technical / problem-solving score of a question loses this much per probing follow-up that
# was needed (partial / off-topic answers; not rephrases, clarifications, scaffolds or curiosity follow-ups).
PROMPTING_PENALTY_PER_PROBE = 5
PROMPTING_PENALTY_MAX = 15
MAX_REPHRASES = 2  # "could you rephrase?" → the same question in simpler words, twice; then the interviewer offers to move on

TIME_LIMIT_SEC = 120  # per main question
FOLLOWUP_TIME_LIMIT_SEC = 90  # per follow-up
MAX_TIME_LIMIT_SEC = 180
GRACE_SEC = 15  # accepted after the limit without being marked late
MAX_INTERVIEWS_PER_DAY = 3  # per user, Asia/Karachi day; a failed generation is not counted (only with INTERVIEW_LIMITS_ENABLED)
TIMEZONE_OFFSET_HOURS = 5  # Asia/Karachi (UTC+5, no daylight saving)
EXPIRY_HOURS = 2  # an in_progress interview older than this is expired (lazily, on the next read / create)

MAX_ANSWER_CHARS = 3000
AVOID_LAST = 15  # the user's last question texts for the same role, sent as "do not repeat"

# Filler words / phrases counted in spoken answers (whole words, case-insensitive).
FILLER_WORDS = ["um", "uh", "like", "you know", "basically", "actually", "so", "i mean"]


def category_plan() -> dict:
    """Main questions per category, from STRUCTURE: {technical: 3, problem_solving: 2, behavioural: 2}."""
    return {c: STRUCTURE.count(c) for c in CATEGORIES}


def arrange(items: list, category=lambda q: q.category) -> list:
    """Put generated questions in STRUCTURE order, keeping each category's own order (first behavioural = warm-up,
    technical in the order written = increasing depth)."""
    pools = {c: [q for q in items if category(q) == c] for c in CATEGORIES}
    return [pools[c].pop(0) for c in STRUCTURE]
