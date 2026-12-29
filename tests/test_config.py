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
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("EMBEDDING_MODEL", "test-embedding-model")
    monkeypatch.setenv("RANDOM_EXTRA", "x")

    settings = AppSettings(_env_file=None)

    assert (
        settings.database_url
        == "postgresql://support_copilot:local_dev_password@localhost:5432/support_copilot"
    )
    assert settings.llm_api_key.get_secret_value() == "test-api-key"
    assert settings.llm_base_url == "https://llm.example.com/v1"
    assert settings.llm_model == "test-model"
    assert settings.llm_timeout_seconds == 15.0
    assert settings.llm_max_attempts == 3
    assert settings.embedding_model == "test-embedding-model"
    assert settings.embedding_dimensions == 1536


def test_missing_llm_api_key_raises_validation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://support_copilot:local_dev_password@localhost:5432/support_copilot",
    )
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("EMBEDDING_MODEL", "test-embedding-model")
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    with pytest.raises(ValidationError):
        AppSettings(_env_file=None)


def test_missing_database_url_raises_validation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("LLM_API_KEY", "test-api-key")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("EMBEDDING_MODEL", "test-embedding-model")

    with pytest.raises(ValidationError):
        AppSettings(_env_file=None)


@pytest.mark.parametrize("variable", ["LLM_BASE_URL", "LLM_MODEL"])
def test_missing_llm_configuration_raises_validation_error(
    monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://support_copilot:local_dev_password@localhost:5432/support_copilot",
    )
    monkeypatch.setenv("LLM_API_KEY", "test-api-key")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("EMBEDDING_MODEL", "test-embedding-model")
    monkeypatch.delenv(variable, raising=False)

    with pytest.raises(ValidationError):
        AppSettings(_env_file=None)


def test_llm_timeout_and_attempts_can_be_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://support_copilot:local_dev_password@localhost:5432/support_copilot",
    )
    monkeypatch.setenv("LLM_API_KEY", "test-api-key")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("EMBEDDING_MODEL", "test-embedding-model")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "2.5")
    monkeypatch.setenv("LLM_MAX_ATTEMPTS", "5")

    settings = AppSettings(_env_file=None)

    assert settings.llm_timeout_seconds == 2.5
    assert settings.llm_max_attempts == 5
