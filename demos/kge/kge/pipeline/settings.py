"""Environment-backed service settings, read afresh for each call, and ROOT, the demo's own folder: the one place code
finds the files beside the package (the meta-model, the page, the standards, clients/, deploy/), whichever folder it
runs from. Importing it turns every third-party library's own telemetry off (kge/pipeline/telemetry.py), so every entry
point starts with it off."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from kge.pipeline import telemetry

telemetry.off()

ROOT = Path(__file__).resolve().parents[2]

ENVIRONMENT_NAMES = (
    "ACCESS_ADMINS", "ADMINS", "ARM", "RULES_PLANNER",
    "GRANT", "REVOKE", "LIST", "AUDIT", "MIGRATE", "EMAILS", "BY",
    "ASK_AI_FALLBACK", "ASK_ORDER", "ASKER", "BASELINE", "CLOUD_RUN_TASK_ATTEMPT", "CONFIRM", "PEOPLE", "PREVIEW", "PREVIOUS", "PRINCIPAL", "ROTATE",
    "QUESTION_STATE_BACKEND", "QUESTION_RUN_TIMEOUT", "QUESTION_POLL_SECONDS", "QUESTION_START_WAIT",
    "API_URL", "APP_STATE_BACKEND", "BIGQUERY_DATASET_PREFIX", "BIGQUERY_JOB_TIMEOUT", "BIGQUERY_LOAD_INLINE_MAX",
    "BIGQUERY_MAX_BYTES_BILLED", "BIGQUERY_PROJECT", "CLIENT", "CLIENT_NAME",
    "CLOUD_RUN_API", "CONTEXT_APP_NAME", "DATA_EXPORT_ROW_CAP", "DEFAULT_RUNTIMES", "DEMO_MODE", "DOCUMENT_READER", "EGRESS_ALLOWED", "EMBEDDING_DIM", "EMBEDDING_MODEL", "EMBEDDING_PROVIDER", "EVAL_CONCURRENCY", "EXAMPLE",
    "FROM", "GRAPH_DATASET", "GRAPH_STORE", "HASH", "KGE_LOGO", "KGE_VERSION", "KGE_QUOTA_JOB_CAP", "K_SERVICE", "LADYBUG_MAX_DB_MB", "LANDING_URL", "MOCK_MODE",
    "MODEL_API_KEY", "MODEL_BASE_URL", "MODEL_HIGH_MAX_TOKENS", "MODEL_LOW_MAX_TOKENS", "MODEL_MAX_TOKENS",
    "MODEL_MEDIUM_MAX_TOKENS", "MODEL_PROVIDER", "MODEL_REQUEST_TIMEOUT", "MODEL_SEED", "MODEL_TIMEOUT", "MODEL_TOTAL_TIMEOUT", "MODEL_RATE_LIMITS", "MODEL_QUOTA_STORE_URL", "NAME", "ONBOARD_MODEL_RETRIES", "ONBOARD_REJECT", "PAST_QUESTIONS_RETENTION_DAYS", "PROFILE", "PROFILES",
    "MODEL_GATEWAY_SERVICE_PRINCIPALS",
    "MODEL_CHAT_AGENT_INPUT_TOKENS", "MODEL_CHAT_AGENT_OUTPUT_TOKENS", "MODEL_CHAT_AGENT_THINKING_TOKENS", "MODEL_CHAT_AGENT_THINKING_LEVEL",
    "MODEL_CHAT_CATALOGUE_INPUT_TOKENS", "MODEL_CHAT_CATALOGUE_OUTPUT_TOKENS", "MODEL_CHAT_CATALOGUE_THINKING_TOKENS", "MODEL_CHAT_CATALOGUE_THINKING_LEVEL",
    "MODEL_USAGE_KEY", "PORTAL_SYNC_TOKEN", "PORTAL_URL", "PRODUCT_NAME", "RETRIEVAL_BACKEND", "RUNTIMES", "RUN_JOB", "RUN_REGION", "SEARCH_PASSAGE_MIN_SIMILARITY", "SERVE_HASH", "SESSION_STATE_BACKEND", "SESSION_SECRET", "SIGNIN", "SIGNIN_PASSWORDS",
    "STORAGE_EMULATOR_HOST", "STORE_URL", "SUGGESTED_MENTION_MIN_SIMILARITY", "SUGGESTED_MENTION_CAP", "SUITE", "TELEMETRY_MONITORING_USAGE", "TAGGER_NAME", "TAGGER_PROVIDER", "TMP_URL", "TRACE_PROPAGATE_TO", "TRACING", "TRACING_ENDPOINT", "TRUSTED_CALLER_AUDIENCE",
    "TRUSTED_CALLER_EMAIL", "VERTEX_EMBEDDING_MODEL", "VERTEX_EMBEDDING_REGION",
    "VERTEX_PROJECT", "VERTEX_REGION", "WAREHOUSE_BACKEND",
    "ASK_PLAN_MAX_TOKENS", "ASK_CLASSIFY_MAX_TOKENS", "ASK_WORDING_MAX_TOKENS",
    "ASK_PLAN_THINKING_TOKENS", "ASK_CLASSIFY_THINKING_TOKENS", "ASK_WORDING_THINKING_TOKENS",
    "ASK_PLAN_THINKING_LEVEL", "ASK_CLASSIFY_THINKING_LEVEL", "ASK_WORDING_THINKING_LEVEL",
    "MODEL_THINKING_TOKENS", "MODEL_HIGH_THINKING_TOKENS", "MODEL_MEDIUM_THINKING_TOKENS", "MODEL_LOW_THINKING_TOKENS",
    "MODEL_THINKING_LEVEL", "MODEL_HIGH_THINKING_LEVEL", "MODEL_MEDIUM_THINKING_LEVEL", "MODEL_LOW_THINKING_LEVEL",
    "ASK_UNKNOWN_WORD", "ASK_MODEL_CORRECTIONS", "ASK_VOCABULARY_WARN_TOKENS", "ASK_VOCABULARY_SELECTOR",
)


@dataclass(frozen=True)
class Settings:
    RULES_PLANNER: str | None = None
    ACCESS_ADMINS: str | None = None
    ADMINS: str | None = None
    ARM: str | None = None
    GRANT: str | None = None
    REVOKE: str | None = None
    LIST: str | None = None
    AUDIT: str | None = None
    MIGRATE: str | None = None
    EMAILS: str | None = None
    BY: str | None = None
    ASK_AI_FALLBACK: str | None = None
    ASK_ORDER: str | None = None
    ASKER: str | None = None
    BASELINE: str | None = None
    CLOUD_RUN_TASK_ATTEMPT: str | None = None
    CONFIRM: str | None = None
    PEOPLE: str | None = None
    PREVIEW: str | None = None
    PREVIOUS: str | None = None
    PRINCIPAL: str | None = None
    ROTATE: str | None = None
    QUESTION_STATE_BACKEND: str | None = None
    QUESTION_RUN_TIMEOUT: str | None = None
    QUESTION_POLL_SECONDS: str | None = None
    QUESTION_START_WAIT: str | None = None
    API_URL: str | None = None
    APP_STATE_BACKEND: str | None = None
    BIGQUERY_DATASET_PREFIX: str | None = None
    BIGQUERY_JOB_TIMEOUT: str | None = None
    BIGQUERY_LOAD_INLINE_MAX: str | None = None
    BIGQUERY_MAX_BYTES_BILLED: str | None = None
    BIGQUERY_PROJECT: str | None = None
    CLIENT: str | None = None
    CLIENT_NAME: str | None = None
    CLOUD_RUN_API: str | None = None
    CONTEXT_APP_NAME: str | None = None
    DATA_EXPORT_ROW_CAP: str | None = None
    DEFAULT_RUNTIMES: str | None = None
    DOCUMENT_READER: str | None = None
    DEMO_MODE: str | None = None
    EGRESS_ALLOWED: str | None = None
    EMBEDDING_DIM: str | None = None
    EMBEDDING_MODEL: str | None = None
    EMBEDDING_PROVIDER: str | None = None
    EVAL_CONCURRENCY: str | None = None
    EXAMPLE: str | None = None
    FROM: str | None = None
    GRAPH_DATASET: str | None = None
    GRAPH_STORE: str | None = None
    HASH: str | None = None
    KGE_LOGO: str | None = None
    KGE_VERSION: str | None = None
    KGE_QUOTA_JOB_CAP: str | None = None
    K_SERVICE: str | None = None
    LADYBUG_MAX_DB_MB: str | None = None
    LANDING_URL: str | None = None
    MOCK_MODE: str | None = None
    MODEL_API_KEY: str | None = None
    MODEL_BASE_URL: str | None = None
    MODEL_HIGH_MAX_TOKENS: str | None = None
    MODEL_LOW_MAX_TOKENS: str | None = None
    MODEL_MAX_TOKENS: str | None = None
    MODEL_MEDIUM_MAX_TOKENS: str | None = None
    MODEL_CHAT_AGENT_INPUT_TOKENS: str | None = None
    MODEL_CHAT_AGENT_OUTPUT_TOKENS: str | None = None
    MODEL_CHAT_AGENT_THINKING_TOKENS: str | None = None
    MODEL_CHAT_AGENT_THINKING_LEVEL: str | None = None
    MODEL_CHAT_CATALOGUE_INPUT_TOKENS: str | None = None
    MODEL_CHAT_CATALOGUE_OUTPUT_TOKENS: str | None = None
    MODEL_CHAT_CATALOGUE_THINKING_TOKENS: str | None = None
    MODEL_CHAT_CATALOGUE_THINKING_LEVEL: str | None = None
    MODEL_PROVIDER: str | None = None
    MODEL_RATE_LIMITS: str | None = None
    MODEL_QUOTA_STORE_URL: str | None = None
    MODEL_GATEWAY_SERVICE_PRINCIPALS: str | None = None
    MODEL_REQUEST_TIMEOUT: str | None = None
    MODEL_SEED: str | None = None
    MODEL_TIMEOUT: str | None = None
    MODEL_USAGE_KEY: str | None = field(default=None, repr=False)
    MODEL_TOTAL_TIMEOUT: str | None = None
    NAME: str | None = None
    ONBOARD_MODEL_RETRIES: str | None = None
    ONBOARD_REJECT: str | None = None
    PAST_QUESTIONS_RETENTION_DAYS: str | None = None
    PORTAL_SYNC_TOKEN: str | None = None
    PORTAL_URL: str | None = None
    PRODUCT_NAME: str | None = None
    PROFILE: str | None = None
    PROFILES: str | None = None
    RETRIEVAL_BACKEND: str | None = None
    RUNTIMES: str | None = None
    RUN_JOB: str | None = None
    RUN_REGION: str | None = None
    SEARCH_PASSAGE_MIN_SIMILARITY: str | None = None
    SERVE_HASH: str | None = None
    SESSION_STATE_BACKEND: str | None = None
    SESSION_SECRET: str | None = None
    SIGNIN: str | None = None
    SIGNIN_PASSWORDS: str | None = None
    STORAGE_EMULATOR_HOST: str | None = None
    STORE_URL: str | None = None
    SUGGESTED_MENTION_MIN_SIMILARITY: str | None = None
    SUGGESTED_MENTION_CAP: str | None = None
    SUITE: str | None = None
    TELEMETRY_MONITORING_USAGE: str | None = None
    TAGGER_NAME: str | None = None
    TAGGER_PROVIDER: str | None = None
    TMP_URL: str | None = None
    TRACE_PROPAGATE_TO: str | None = None
    TRACING: str | None = None
    TRACING_ENDPOINT: str | None = None
    TRUSTED_CALLER_AUDIENCE: str | None = None
    TRUSTED_CALLER_EMAIL: str | None = None
    VERTEX_EMBEDDING_MODEL: str | None = None
    VERTEX_EMBEDDING_REGION: str | None = None
    VERTEX_PROJECT: str | None = None
    VERTEX_REGION: str | None = None
    WAREHOUSE_BACKEND: str | None = None
    ASK_PLAN_MAX_TOKENS: str | None = None
    ASK_CLASSIFY_MAX_TOKENS: str | None = None
    ASK_WORDING_MAX_TOKENS: str | None = None
    ASK_PLAN_THINKING_TOKENS: str | None = None
    ASK_CLASSIFY_THINKING_TOKENS: str | None = None
    ASK_WORDING_THINKING_TOKENS: str | None = None
    ASK_PLAN_THINKING_LEVEL: str | None = None
    ASK_CLASSIFY_THINKING_LEVEL: str | None = None
    ASK_WORDING_THINKING_LEVEL: str | None = None
    MODEL_THINKING_TOKENS: str | None = None
    MODEL_HIGH_THINKING_TOKENS: str | None = None
    MODEL_MEDIUM_THINKING_TOKENS: str | None = None
    MODEL_LOW_THINKING_TOKENS: str | None = None
    MODEL_THINKING_LEVEL: str | None = None
    MODEL_HIGH_THINKING_LEVEL: str | None = None
    MODEL_MEDIUM_THINKING_LEVEL: str | None = None
    MODEL_LOW_THINKING_LEVEL: str | None = None
    ASK_UNKNOWN_WORD: str | None = None
    ASK_MODEL_CORRECTIONS: str | None = None
    ASK_VOCABULARY_WARN_TOKENS: str | None = None
    ASK_VOCABULARY_SELECTOR: str | None = None


def settings() -> Settings:
    """Return the current process environment without caching test mutations."""
    return Settings(**{name: os.environ.get(name) for name in ENVIRONMENT_NAMES})


def telemetry_monitoring_verified() -> bool:
    """An operator may opt in only after verifying the external Monitoring metric producer's contract."""
    value = (settings().TELEMETRY_MONITORING_USAGE or "").strip() or "off"
    if value not in ("off", "verified"):
        raise ValueError("TELEMETRY_MONITORING_USAGE must be off or verified")
    return value == "verified"


DEFAULT_PRODUCT_NAME = "ALTA"


def product_name() -> str:
    """Name KGE's pages from the portal's operator values, independently of the profile or pack title."""
    current = settings()
    return ((current.CLIENT_NAME or "").strip() or "Client") + " " + ((current.PRODUCT_NAME or "").strip() or DEFAULT_PRODUCT_NAME)


def context_app_name() -> str:
    """The Context app's own display name, independent of Discovery's PRODUCT_NAME."""
    return (settings().CONTEXT_APP_NAME or "").strip() or "Context"


def run_job() -> str:
    """The explicitly named job, or the existing service-name default."""
    current = settings()
    return (current.RUN_JOB or "").strip() or (current.K_SERVICE or "").strip()


def rules_planner() -> str:
    """make parity's adapter selection alone; the API never reads this setting."""
    return _choice('RULES_PLANNER', ('served', 'coded', 'graph'), 'served')


def check_service_auth_settings() -> None:
    """Refuse invalid service settings before the HTTP service starts."""
    current = settings()
    if (current.K_SERVICE and (current.SIGNIN or "").strip().lower() == "passwords"
            and not (current.SESSION_SECRET or "").strip()):
        raise ValueError("SESSION_SECRET is required on Cloud Run with SIGNIN=passwords")
    token = settings().PORTAL_SYNC_TOKEN
    if token and len(token) < 32:
        raise ValueError("PORTAL_SYNC_TOKEN must be at least 32 characters")
    ask_order()
    ask_ai_fallback_setting()
    ask_unknown_word()
    ask_model_corrections()
    ask_vocabulary_warn_tokens()
    ask_vocabulary_selector()
    onboard_reject()
    from kge.pipeline.questionrun import check_settings
    check_settings()


ASK_ORDERS = ("rules_first", "model_first")
ASK_AI_FALLBACKS = ("on", "off")


def _choice(name: str, choices: tuple[str, ...], default: str) -> str:
    """A setting that takes one of a fixed list of words: unset or blank is the default, any other word is refused,
    naming the setting."""
    raw = getattr(settings(), name)
    value = (raw or "").strip().lower() or default
    if value not in choices:
        raise ValueError(f"{name} must be one of {', '.join(choices)}, not {raw!r}")
    return value


def onboard_reject() -> bool:
    """Whether the service offers a reviewer's reject of an improvement proposal and approval of a shape proposal's
    drafts (POST /onboard/reject and /onboard/approve, Curate's Reject proposal and Approve drafts), from ONBOARD_REJECT:
    off (default) or on. The reject and approve commands are always offered."""
    return _choice("ONBOARD_REJECT", ("on", "off"), "off") == "on"


def ask_order() -> str:
    """Which planner Ask tries first when a model is configured, from ASK_ORDER: rules_first (default) or model_first."""
    return _choice("ASK_ORDER", ASK_ORDERS, "rules_first")


def ask_ai_fallback_setting() -> str:
    """ASK_AI_FALLBACK as the deployment sets it: on (default) or off."""
    return _choice("ASK_AI_FALLBACK", ASK_AI_FALLBACKS, "on")


ASK_UNKNOWN_WORDS = ("closest", "abstain")
ASK_MODEL_CORRECTIONS_DEFAULT = 2


def ask_unknown_word() -> str:
    """How Ask's planner is told to read a word the vocabulary does not list, from ASK_UNKNOWN_WORD: closest (default),
    the closest declared meaning, abstaining only when none fits; or abstain, naming the word."""
    return _choice("ASK_UNKNOWN_WORD", ASK_UNKNOWN_WORDS, "closest")


def ask_model_corrections() -> int:
    """How many corrections Ask sends a model whose reply failed its contract or its checks, from ASK_MODEL_CORRECTIONS:
    0, 1 or 2 (default 2), so a question costs at most three calls."""
    raw = settings().ASK_MODEL_CORRECTIONS
    value = (raw or "").strip()
    if not value:
        return ASK_MODEL_CORRECTIONS_DEFAULT
    if value not in ("0", "1", "2"):
        raise ValueError(f"ASK_MODEL_CORRECTIONS must be 0, 1 or 2, not {raw!r}")
    return int(value)


def ask_vocabulary_warn_tokens() -> int:
    """Estimated vocabulary token count above which Ask reports an informational warning."""
    raw = (settings().ASK_VOCABULARY_WARN_TOKENS or "").strip() or "50000"
    try:
        value = int(raw)
    except ValueError:
        value = -1
    if value < 0:
        raise ValueError("ASK_VOCABULARY_WARN_TOKENS must be a non-negative whole number")
    return value


def ask_vocabulary_selector() -> str:
    """The additional Ask vocabulary selector. The default passes the permitted vocabulary through."""
    return _choice("ASK_VOCABULARY_SELECTOR", ("all",), "all")


def ask_ai_fallback(has_model: bool) -> str:
    """The AI-Generated fallback in effect: ASK_AI_FALLBACK where Ask has a model, and off where it has none
    (MODEL_PROVIDER none, or no model for Ask's tier). On, a question the rules cannot answer is given the model's plan,
    labelled AI-Generated; off, it is refused."""
    value = ask_ai_fallback_setting()
    return value if has_model else "off"


def data_export_row_cap() -> int:
    """The maximum number of rows one data export returns, 10,000 when unset."""
    raw = (settings().DATA_EXPORT_ROW_CAP or "10000").strip()
    try:
        cap = int(raw)
    except ValueError:
        cap = 0
    if cap < 1:
        raise ValueError(f"DATA_EXPORT_ROW_CAP must be a positive whole number, not {raw!r}")
    return cap


def eval_concurrency() -> int:
    """Limit concurrent evaluation questions and model tagging calls. EVAL_CONCURRENCY defaults to 8. Use 1 for serial calls."""
    raw = (settings().EVAL_CONCURRENCY or "8").strip()
    try:
        workers = int(raw)
    except ValueError:
        workers = 0
    if workers < 1:
        raise ValueError(f"EVAL_CONCURRENCY must be a positive whole number, not {raw!r}")
    return workers


def ladybug_max_db_size() -> int:
    """Ladybug's maximum database size in bytes: LADYBUG_MAX_DB_MB, 128 MB when unset, and always positive."""
    raw = (settings().LADYBUG_MAX_DB_MB or "128").strip()
    try:
        megabytes = int(raw)
    except ValueError:
        megabytes = 0
    if megabytes < 1:
        raise ValueError(f"LADYBUG_MAX_DB_MB must be a positive whole number, not {raw!r}")
    return megabytes * 1024 * 1024


BIGQUERY_BACKENDS = ("WAREHOUSE_BACKEND", "RETRIEVAL_BACKEND", "APP_STATE_BACKEND", "GRAPH_STORE")


def gcp_native() -> bool:
    """Whether this process runs the pilot's cloud path: any of WAREHOUSE_BACKEND, RETRIEVAL_BACKEND, APP_STATE_BACKEND
    or GRAPH_STORE is bigquery. On it, a model the settings configure never falls back to rules when its call fails
    (kge/adapters/model/errors.py no_fallback), the warehouses, retrieval and app state never open a DuckDB file, and
    with GRAPH_STORE=bigquery the graph is BigQuery's, never Ladybug's; the local stack, every one of them unset or
    local, keeps its fallbacks."""
    current = settings()
    return any((getattr(current, name) or "").strip().lower() == "bigquery" for name in BIGQUERY_BACKENDS)


def search_passage_min_similarity() -> float:
    """Minimum raw passage similarity for discovery; zero still excludes zero-score hits."""
    raw = settings().SEARCH_PASSAGE_MIN_SIMILARITY
    try:
        value = float(raw) if raw is not None else .2
    except ValueError:
        value = -1
    if not 0 <= value <= 1:
        raise ValueError("SEARCH_PASSAGE_MIN_SIMILARITY must be a number between 0 and 1")
    return value


def bigquery_max_bytes_billed(default: int | None = None) -> int | None:
    """Maximum bytes billed per BigQuery query from BIGQUERY_MAX_BYTES_BILLED, or default when unset."""
    raw = (settings().BIGQUERY_MAX_BYTES_BILLED or "").strip()
    if not raw:
        return default
    if not raw.isdigit() or int(raw) <= 0:
        raise ValueError(f"BIGQUERY_MAX_BYTES_BILLED={raw!r}: a whole number of bytes above 0")
    return int(raw)


def default_runtimes() -> list[str] | None:
    """The deployment's ordered default runtime id list from DEFAULT_RUNTIMES (comma-separated), or None when unset."""
    raw = (settings().DEFAULT_RUNTIMES or "").strip()
    if not raw:
        return None
    items = [part.strip() for part in raw.split(",") if part.strip()]
    return items or None


def suggested_mention_settings(default: float) -> tuple[float, int]:
    """The owner-calibrated similarity floor and maximum suggestions per onboarding."""
    current = settings()
    raw = current.SUGGESTED_MENTION_MIN_SIMILARITY
    try:
        threshold = float(raw) if raw and raw.strip() else default
    except ValueError:
        threshold = -1
    if not 0 <= threshold <= 1:
        raise ValueError("SUGGESTED_MENTION_MIN_SIMILARITY must be a number between 0 and 1")
    raw = current.SUGGESTED_MENTION_CAP
    try:
        cap = int(raw) if raw and raw.strip() else 20
    except ValueError:
        cap = -1
    if cap < 0:
        raise ValueError("SUGGESTED_MENTION_CAP must be a whole number at least 0")
    return threshold, cap


def past_questions_retention_days() -> int:
    """Retention window in days for Context Ask's per-person question and conversation history (default 30)."""
    raw = settings().PAST_QUESTIONS_RETENTION_DAYS
    try:
        days = int(raw) if raw and raw.strip() else 30
    except ValueError:
        days = -1
    if days < 0:
        raise ValueError(f"PAST_QUESTIONS_RETENTION_DAYS must be a whole number at least 0, not {raw!r}")
    return days
