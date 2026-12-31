import json
import sqlite3

import pytest
from pydantic import ValidationError

from src import agent, db
from src.schemas import Explanation, Violation

VIOLATION = Violation(record_id="ROW-001", rule_id="R2", severity="high", field="vendor",
                      evidence="vendor='N/A'", expected="a vendor name", actual="missing")
GOOD = {"record_id": "ROW-001", "rule_id": "R2", "explanation": "No vendor.",
        "suggested_fix": "Add it.", "confidence": 0.9}


class FakeClient:
    """Stands in for a provider client. Gives back the replies in order."""
    provider, model, last_latency_ms = "fake", "fake-model", 5.0

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def complete(self, system, user):
        self.calls.append(user)
        reply = self.replies[min(len(self.calls), len(self.replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply


def run(client, violations=(VIOLATION,)):
    return agent.explain_violations(list(violations), client=client)


def test_valid_explanation_passes():
    (result,), meta = run(FakeClient(json.dumps(GOOD)))
    assert result == Explanation(**GOOD)
    assert meta["sources"] == ["llm"] and meta["mode"] == "live" and meta["fallbacks"] == 0
    assert (meta["provider"], meta["model"]) == ("fake", "fake-model")


def test_invalid_json_retries_once_then_uses_template():
    client = FakeClient("not json")
    (result,), meta = run(client)
    assert len(client.calls) == 2
    assert meta["sources"] == ["template"] and meta["fallbacks"] == 1
    assert result == agent.template_explanation(VIOLATION)


def test_retry_can_succeed():
    client = FakeClient("```json", json.dumps(GOOD))
    _, meta = run(client)
    assert len(client.calls) == 2 and meta["sources"] == ["llm"]


def test_extra_fields_are_rejected():
    with pytest.raises(ValidationError):
        Explanation(**GOOD, verdict="pass")
    _, meta = run(FakeClient(json.dumps({**GOOD, "verdict": "pass"})))
    assert meta["sources"] == ["template"]


@pytest.mark.parametrize("change", [{"confidence": 1.5}, {"confidence": "0.9"},
                                    {"record_id": "ROW-999"}, {"rule_id": "R1"},
                                    {"explanation": ""}])
def test_bad_values_fall_back(change):
    _, meta = run(FakeClient(json.dumps({**GOOD, **change})))
    assert meta["sources"] == ["template"]


@pytest.mark.parametrize("code", [401, 429])
def test_fatal_error_stops_further_calls(code):
    client = FakeClient(agent.http_error(code, "nope"))
    results, meta = run(client, [VIOLATION] * 3)
    assert len(client.calls) == 1 and len(results) == 3 and meta["fallbacks"] == 3
    assert str(code) in meta["errors"][0]


@pytest.mark.parametrize("env,expected", [
    ({}, "mock"),
    ({"OPENROUTER_API_KEY": "k", "ANTHROPIC_API_KEY": "k"}, "mock"),
    ({"LLM_PROVIDER": "openrouter"}, "mock"),
    ({"LLM_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "k"}, "openrouter"),
    ({"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "k"}, "anthropic"),
    ({"LLM_PROVIDER": "mock", "OPENROUTER_API_KEY": "k"}, "mock")])
def test_provider_selection(monkeypatch, env, expected):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert agent.get_settings()[0] == expected


@pytest.mark.parametrize("provider,variable,default", [
    ("openrouter", "OPENROUTER_MODEL", "z-ai/glm-5.3:free"),
    ("anthropic", "CLAUDE_MODEL", "claude-sonnet-5-6")])
def test_model_setting(monkeypatch, provider, variable, default):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv(f"{provider.upper()}_API_KEY", "k")
    assert agent.get_settings()[1] == default
    monkeypatch.setenv(variable, "other-model")
    assert agent.get_settings()[1] == "other-model"


def test_unknown_provider_is_rejected(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        agent.get_settings()


def test_mock_mode_is_default_without_a_key():
    (result,), meta = agent.explain_violations([VIOLATION])
    assert meta["mode"] == "mock" and meta["model"] == agent.MOCK_MODEL
    assert "vendor='N/A'" in result.explanation and result.confidence == 0.0


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_prompts_forbid_changing_the_decision(version):
    assert "Never change" in agent.load_prompt(version)


def test_run_is_logged(tmp_path):
    record = {field: "x" for field in db.FIELDS if field != "timestamp"}
    path = tmp_path / "runs.db"
    db.log_run(record, path)
    db.log_run(record, path)
    connection = sqlite3.connect(path)
    assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 2
    connection.close()


def test_max_live_caps_calls_and_templates_the_rest():
    client = FakeClient(json.dumps(GOOD))
    results, meta = agent.explain_violations([VIOLATION] * 5, client=client, max_live=2)
    assert len(client.calls) == 2 and len(results) == 5
    assert meta["sources"] == ["llm"] * 2 + ["template"] * 3
    assert meta["capped"] == 3 and meta["fallbacks"] == 0


def test_cap_counts_stay_separate_after_an_api_error():
    client = FakeClient(agent.http_error(429, "slow down"))
    _, meta = agent.explain_violations([VIOLATION] * 5, client=client, max_live=2)
    assert len(client.calls) == 1
    assert meta["fallbacks"] == 2 and meta["capped"] == 3


def test_mock_mode_is_never_capped():
    _, meta = agent.explain_violations([VIOLATION] * 3, max_live=1)
    assert meta["capped"] == 0 and meta["fallbacks"] == 0
