from app.config import get_settings
from app.jira_client import JiraClient


def main() -> None:
    """Check Jira authentication and project access without using model quota."""
    try:
        config = get_settings(require_model=False)
        with JiraClient() as jira:
            jira.verify_access(config.jira_project_key)
    except Exception as error:
        print(f"Jira connection failed: {error}")
        raise SystemExit(1) from error
    print(f"Jira authentication and access to project {config.jira_project_key} succeeded.")


if __name__ == "__main__":
    main()
