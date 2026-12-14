"""Runtime paths resolved independently of the process working directory."""

import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BOOKS_DIR = PROJECT_ROOT / "books"
STORAGE_DIR = Path(os.environ.get("ANNOTATION_STORAGE_DIR", PROJECT_ROOT / "storage")).expanduser().resolve()
DATABASE_PATH = STORAGE_DIR / "annotation.sqlite3"
# The source index is part of the unified library database.
SOURCE_INDEX_PATH = DATABASE_PATH

# The first revision loop is deliberately bounded.  Tests may inject a
# smaller value while production defaults to the three-attempt contract.
BLUEPRINT_MAX_ATTEMPTS = 3
CONTENT_REFLECTION_MAX_ATTEMPTS = 3
FACT_CHECK_MAX_CORRECTIONS = 2
FACT_CHECK_MAX_CLAIMS_PER_UNIT = 20
FACT_CHECK_TEXTBOOK_RESULT_LIMIT = 5
FACT_CHECK_WEB_QUERY_LIMIT = 10
FACT_CHECK_ADDITIONAL_RETRIEVAL_ENABLED = True
WEB_SEARCH_PROVIDER = "tavily"
WEB_SEARCH_ENDPOINT = "https://api.tavily.com/search"
WEB_SEARCH_TIMEOUT_SECONDS = 10.0
WEB_SEARCH_MAX_RESULTS = 5
INTERACTIVE_COMPONENT_MAX_ATTEMPTS = 3
MODEL_MAX_OUTPUT_TOKENS = 8000


# Defaults describe normal operation; limits remain independent safety bounds.
MODEL_MAX_OUTPUT_TOKENS_LIMIT = 32000
BLUEPRINT_MAX_ATTEMPTS_LIMIT = 3
CONTENT_REFLECTION_MAX_ATTEMPTS_LIMIT = 3
INTERACTIVE_COMPONENT_MAX_ATTEMPTS_LIMIT = 3
FACT_CHECK_MAX_CORRECTIONS_LIMIT = 2
FACT_CHECK_MAX_CLAIMS_PER_UNIT_LIMIT = 50
FACT_CHECK_WEB_QUERY_LIMIT_MAXIMUM = 20
WEB_SEARCH_MAX_RESULTS_LIMIT = 100


def bounded_env_int(name: str, value: int | str | None = None, *, default: int,
                    minimum: int, maximum: int, clamp_minimum: bool = False) -> int:
    """Read an integer, reject invalid input and retain legacy upper clamping."""
    raw = value if value is not None else os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        number = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer from {minimum} to {maximum}") from exc
    if number < minimum and not clamp_minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return max(minimum, min(number, maximum))


def model_max_output_tokens(value: int | str | None = None) -> int:
    """Return the bounded shared output budget for structured responses."""
    return bounded_env_int("MODEL_MAX_OUTPUT_TOKENS", value, default=MODEL_MAX_OUTPUT_TOKENS,
                           minimum=1000, maximum=MODEL_MAX_OUTPUT_TOKENS_LIMIT)


def blueprint_max_attempts(value: int | str | None = None) -> int:
    """Return the configured Blueprint loop limit, bounded to one through three."""
    return bounded_env_int("BLUEPRINT_MAX_ATTEMPTS", value, default=BLUEPRINT_MAX_ATTEMPTS,
                           minimum=1, maximum=BLUEPRINT_MAX_ATTEMPTS_LIMIT)


def content_reflection_max_attempts(value: int | str | None = None) -> int:
    """Return the bounded per-unit content reflection loop limit."""
    return bounded_env_int("CONTENT_REFLECTION_MAX_ATTEMPTS", value, default=CONTENT_REFLECTION_MAX_ATTEMPTS,
                           minimum=1, maximum=CONTENT_REFLECTION_MAX_ATTEMPTS_LIMIT)


def interactive_component_max_attempts(value: int | str | None = None) -> int:
    """Return the bounded A-004 generation/revision attempt limit."""
    return bounded_env_int("INTERACTIVE_COMPONENT_MAX_ATTEMPTS", value, default=INTERACTIVE_COMPONENT_MAX_ATTEMPTS,
                           minimum=1, maximum=INTERACTIVE_COMPONENT_MAX_ATTEMPTS_LIMIT)


def fact_check_max_corrections(value: int | str | None = None) -> int:
    """Return the independent A-003 correction limit, capped at two."""
    return bounded_env_int("FACT_CHECK_MAX_CORRECTIONS", value, default=FACT_CHECK_MAX_CORRECTIONS,
                           minimum=0, maximum=FACT_CHECK_MAX_CORRECTIONS_LIMIT)


def fact_check_max_claims_per_unit(value: int | str | None = None) -> int:
    """Return the bounded claim-extraction budget for one knowledge unit."""
    return bounded_env_int("FACT_CHECK_MAX_CLAIMS_PER_UNIT", value, default=FACT_CHECK_MAX_CLAIMS_PER_UNIT,
                           minimum=1, maximum=FACT_CHECK_MAX_CLAIMS_PER_UNIT_LIMIT)


def fact_check_web_enabled(value: bool | str | None = None) -> bool:
    """Deprecated alias of web_search_enabled; WEB_SEARCH_ENABLED takes precedence."""
    return web_search_enabled(value)


def fact_check_web_query_limit(value: int | str | None = None) -> int:
    """Return the bounded external-query budget for one knowledge unit."""
    return bounded_env_int("FACT_CHECK_WEB_QUERY_LIMIT", value, default=FACT_CHECK_WEB_QUERY_LIMIT,
                           minimum=0, maximum=FACT_CHECK_WEB_QUERY_LIMIT_MAXIMUM)


def fact_check_additional_retrieval_enabled(value: bool | str | None = None) -> bool:
    raw_value = value if value is not None else os.getenv("FACT_CHECK_ADDITIONAL_RETRIEVAL_ENABLED")
    if isinstance(raw_value, bool):
        return raw_value
    if raw_value is None or raw_value == "":
        return FACT_CHECK_ADDITIONAL_RETRIEVAL_ENABLED
    normalized = str(raw_value).strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError("FACT_CHECK_ADDITIONAL_RETRIEVAL_ENABLED must be a boolean")


def web_search_enabled(value: bool | str | None = None) -> bool:
    """One switch for all web retrieval; the old fact-check env is a fallback."""
    raw = value
    if raw is None:
        raw = os.getenv("WEB_SEARCH_ENABLED")
        if raw is None or raw == "":
            raw = os.getenv("FACT_CHECK_WEB_ENABLED")
    if isinstance(raw, bool):
        return raw
    if raw is None or raw == "":
        return False
    normalized = str(raw).strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError("WEB_SEARCH_ENABLED must be a boolean")


def web_search_allowed_domains() -> list[str]:
    raw = os.getenv("WEB_SEARCH_ALLOWED_DOMAINS", "")
    return [item.strip() for item in raw.split(",") if item.strip()]


def web_search_timeout_seconds() -> float:
    return float(os.getenv("WEB_SEARCH_TIMEOUT_SECONDS", str(WEB_SEARCH_TIMEOUT_SECONDS)))


def web_search_max_results(value: int | str | None = None) -> int:
    """Return the configured bounded integer."""
    return bounded_env_int("WEB_SEARCH_MAX_RESULTS", value, default=WEB_SEARCH_MAX_RESULTS,
                           minimum=1, maximum=WEB_SEARCH_MAX_RESULTS_LIMIT, clamp_minimum=True)


def rag_enabled() -> bool:
    return str(os.getenv("RAG_ENABLED", "false")).strip().lower() in {"1", "true", "yes", "on"}


def rag_chroma_path() -> str:
    return os.getenv("RAG_CHROMA_PATH", str(STORAGE_DIR / "chroma"))


def embedding_provider_name() -> str:
    return (os.getenv("RAG_EMBEDDING_PROVIDER") or "auto").strip().lower()


def embedding_config() -> dict[str, str]:
    from annotation.retrieval.embeddings import LOCAL_MODEL, API_MODEL, API_BASE_URL

    provider = embedding_provider_name()
    if provider == "openai-compatible":
        provider = "api"
    if provider not in {"auto", "local", "api"}:
        raise ValueError("RAG_EMBEDDING_PROVIDER must be auto, local or api")
    config = {
        "provider": provider,
        "model_path": (os.getenv("RAG_EMBEDDING_MODEL_PATH") or LOCAL_MODEL).strip(),
        "revision": os.getenv("RAG_EMBEDDING_REVISION", "").strip(),
        "api_key": (os.getenv("RAG_EMBEDDING_API_KEY") or "").strip(),
        "model": (os.getenv("RAG_EMBEDDING_API_MODEL") or API_MODEL).strip(),
        "base_url": (os.getenv("RAG_EMBEDDING_API_BASE_URL") or API_BASE_URL).strip(),
        "batch_size": os.getenv("RAG_EMBEDDING_BATCH_SIZE", "16"),
        "timeout": os.getenv("RAG_EMBEDDING_TIMEOUT_SECONDS", "30"),
        "max_retries": os.getenv("RAG_EMBEDDING_MAX_RETRIES", "2"),
    }
    if "RAG_EMBEDDING_QUERY_INSTRUCTION" in os.environ:
        config["query_instruction"] = os.environ["RAG_EMBEDDING_QUERY_INSTRUCTION"]
    if provider == "api" and not config["api_key"]:
        raise ValueError("RAG_EMBEDDING_API_KEY is required for API embeddings")
    return config
