import os
from pathlib import Path
from dotenv import dotenv_values
from pydantic import BaseModel

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
DEFAULT_DATASET_PATH = REPO_ROOT / "TYN_Assessment" / "inputs" / "dataset.json"

def _configuration_sources() -> tuple[dict[str, str | None], ...]:
    """Read current local files without mutating the long-running process environment."""
    return (
        dict(dotenv_values(BACKEND_DIR / ".env")),
        dict(dotenv_values(REPO_ROOT / ".env")),
        dict(os.environ),
    )


class Settings(BaseModel):
    jira_url: str = ""
    jira_email: str = ""
    jira_api_token: str = ""
    jira_project_key: str = ""
    llm_provider: str = "mistral"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    mistral_api_key: str = ""
    mistral_model: str = "mistral-large-latest"
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    dataset_label: str = "tyn-release-assessment-v2"
    target_release: str = "R2.4"
    reports_dir: Path = BACKEND_DIR / "reports"
    sqlite_path: Path = BACKEND_DIR / "reports" / "assessment_history.db"

    @property
    def jira_base_url(self) -> str:
        return self.jira_url

    @property
    def model_provider(self) -> str:
        return self.llm_provider

    @property
    def model_name(self) -> str:
        return {"groq": self.groq_model, "gemini": self.gemini_model, "mistral": self.mistral_model}.get(self.llm_provider, "")

    @property
    def google_api_key(self) -> str:
        return self.gemini_api_key


def get_settings(require_model: bool = True, *, validate: bool = True) -> Settings:
    sources = _configuration_sources()

    def value(*names: str, default: str = "") -> str:
        # An alias in the local .env takes precedence over a different alias
        # left over in the process environment. Empty values can fall back.
        for source in sources:
            for name in names:
                if item := (source.get(name) or "").strip():
                    return item
        return default

    jira_url = value("JIRA_BASE_URL", "JIRA_URL").rstrip("/")
    jira_email = value("JIRA_EMAIL")
    jira_api_token = value("JIRA_API_TOKEN")
    jira_project_key = value("JIRA_PROJECT_KEY")

    gemini_api_key = value("GOOGLE_API_KEY", "GEMINI_API_KEY")
    mistral_api_key = value("MISTRAL_API_KEY")
    groq_api_key = value("GROQ_API_KEY")

    raw_provider = value("MODEL_PROVIDER", "LLM_PROVIDER").lower()
    if raw_provider:
        llm_provider = raw_provider
    elif groq_api_key:
        llm_provider = "groq"
    elif mistral_api_key:
        llm_provider = "mistral"
    else:
        llm_provider = "gemini"

    required: list[tuple[str, str]] = [
        ("JIRA_URL", jira_url),
        ("JIRA_EMAIL", jira_email),
        ("JIRA_API_TOKEN", jira_api_token),
        ("JIRA_PROJECT_KEY", jira_project_key),
    ]
    if llm_provider == "groq" and require_model:
        required.append(("GROQ_API_KEY", groq_api_key))
    elif llm_provider == "mistral" and require_model:
        required.append(("MISTRAL_API_KEY", mistral_api_key))
    elif llm_provider == "gemini" and require_model:
        required.append(("GEMINI_API_KEY", gemini_api_key))
    elif validate and llm_provider not in {"groq", "mistral", "gemini"}:
        raise ValueError(
            f"Unsupported LLM_PROVIDER: {llm_provider!r} (use 'groq', 'mistral', or 'gemini')"
        )

    missing = [name for name, val in required if not val]
    if validate and missing:
        raise ValueError(f"Missing required environment variables: {', '.join(missing)}")

    generic_model = value("MODEL_NAME")
    return Settings(
        jira_url=jira_url,
        jira_email=jira_email,
        jira_api_token=jira_api_token,
        jira_project_key=jira_project_key,
        llm_provider=llm_provider,
        gemini_api_key=gemini_api_key,
        gemini_model=(generic_model if llm_provider == "gemini" and generic_model else value("GEMINI_MODEL", default="gemini-3.1-flash-lite")),
        mistral_api_key=mistral_api_key,
        mistral_model=(generic_model if llm_provider == "mistral" and generic_model else value("MISTRAL_MODEL", default="mistral-large-latest")),
        groq_api_key=groq_api_key,
        groq_model=(generic_model if llm_provider == "groq" and generic_model else value("GROQ_MODEL", default="llama-3.3-70b-versatile")),
        dataset_label=value("DATASET_LABEL", default="tyn-release-assessment-v2"),
        target_release=value("TARGET_RELEASE", default="R2.4"),
    )
