from app import config


def test_replacement_credentials_are_read_without_restart(tmp_path, monkeypatch):
    backend_dir = tmp_path / "backend"
    backend_dir.mkdir()
    env_file = backend_dir / ".env"
    monkeypatch.setattr(config, "BACKEND_DIR", backend_dir)
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("JIRA_BASE_URL", "https://stale.example.invalid")
    monkeypatch.setenv("JIRA_API_TOKEN", "stale-process-token")
    template = (
        "JIRA_URL=https://current.example.invalid\n"
        "JIRA_EMAIL=test@example.invalid\n"
        "JIRA_PROJECT_KEY=TST\n"
        "JIRA_API_TOKEN={token}\n"
    )
    env_file.write_text(template.format(token="first-local-token"), encoding="utf-8")
    first = config.get_settings(require_model=False)
    assert first.jira_url == "https://current.example.invalid"
    assert first.jira_api_token == "first-local-token"

    env_file.write_text(template.format(token="replacement-token"), encoding="utf-8")
    second = config.get_settings(require_model=False)
    assert second.jira_api_token == "replacement-token"
    assert first.jira_api_token == "first-local-token"
