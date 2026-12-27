import pytest
from pydantic import ValidationError

from support_copilot_service.config import AppSettings


def test_unknown_environment_variable_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://support_copilot:local_dev_password@localhost:5432/support_copilot",
    )
    monkeypatch.setenv("LLM_API_KEY", "test-api-key")
    monkeypatch.setenv("RANDOM_EXTRA", "x")

    settings = AppSettings(_env_file=None)

    assert (
        settings.database_url
        == "postgresql://support_copilot:local_dev_password@localhost:5432/support_copilot"
    )
    assert settings.llm_api_key.get_secret_value() == "test-api-key"


def test_missing_llm_api_key_raises_validation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://support_copilot:local_dev_password@localhost:5432/support_copilot",
    )
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    with pytest.raises(ValidationError):
        AppSettings(_env_file=None)


def test_missing_database_url_raises_validation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("LLM_API_KEY", "test-api-key")

    with pytest.raises(ValidationError):
        AppSettings(_env_file=None)
