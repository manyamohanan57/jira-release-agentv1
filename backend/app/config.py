import os
from pathlib import Path
from dotenv import dotenv_values
from pydantic import BaseModel

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
DEFAULT_DATASET_PATH = REPO_ROOT / "TYN_Assessment" / "inputs" / "dataset.json"

def _load_local_env() -> None:
    # Explicit nonempty local values override stale process variables. An empty
    # example-file placeholder must not erase a credential set in the environment.
    for env_file in (REPO_ROOT / ".env", BACKEND_DIR / ".env"):
        for name, value in dotenv_values(env_file).items():
            if value:
                os.environ[name] = value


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
    _load_local_env()
    jira_url = (os.getenv("JIRA_BASE_URL") or os.getenv("JIRA_URL", "")).strip().rstrip("/")
    jira_email = os.getenv("JIRA_EMAIL", "").strip()
    jira_api_token = os.getenv("JIRA_API_TOKEN", "").strip()
    jira_project_key = os.getenv("JIRA_PROJECT_KEY", "").strip()

    gemini_api_key = (os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY", "")).strip()
    mistral_api_key = os.getenv("MISTRAL_API_KEY", "").strip()
    groq_api_key = os.getenv("GROQ_API_KEY", "").strip()

    raw_provider = (os.getenv("MODEL_PROVIDER") or os.getenv("LLM_PROVIDER", "")).strip().lower()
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

    generic_model = os.getenv("MODEL_NAME", "").strip()
    return Settings(
        jira_url=jira_url,
        jira_email=jira_email,
        jira_api_token=jira_api_token,
        jira_project_key=jira_project_key,
        llm_provider=llm_provider,
        gemini_api_key=gemini_api_key,
        gemini_model=(generic_model if llm_provider == "gemini" and generic_model else os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")).strip(),
        mistral_api_key=mistral_api_key,
        mistral_model=(generic_model if llm_provider == "mistral" and generic_model else os.getenv("MISTRAL_MODEL", "mistral-large-latest")).strip(),
        groq_api_key=groq_api_key,
        groq_model=(generic_model if llm_provider == "groq" and generic_model else os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")).strip(),
        dataset_label=os.getenv("DATASET_LABEL", "tyn-release-assessment-v2").strip(),
        target_release=os.getenv("TARGET_RELEASE", "R2.4").strip(),
    )


# The newer REST workflow reads a shared settings object, while CLI runs load
# credentials afresh. Importing the server must remain possible without credentials.
settings = get_settings(require_model=False, validate=False)
