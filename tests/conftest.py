"""Every test runs without the developer's .env and without network access."""
import urllib.request

import anthropic
import pytest

from src import agent, db

SETTINGS = ["LLM_PROVIDER", "OPENROUTER_API_KEY", "OPENROUTER_MODEL",
            "ANTHROPIC_API_KEY", "CLAUDE_MODEL"]


def refuse(*args, **kwargs):
    raise AssertionError("tests must not make real API calls")


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "load_dotenv", lambda *args: None)
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(anthropic, "Anthropic", refuse)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "runs.db")
