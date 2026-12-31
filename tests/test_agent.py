import json
import sqlite3
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from pydantic import ValidationError

from src import agent, db
from src.schemas import Explanation, Violation

VIOLATION = Violation(record_id="ROW-001", rule_id="R2", severity="high", field="vendor",
                      evidence="vendor='N/A'", expected="a vendor name", actual="missing")
GOOD = {"record_id": "ROW-001", "rule_id": "R2", "explanation": "No vendor.",
        "suggested_fix": "Add it.", "confidence": 0.9}


class FakeClient:
    """Stands in for the Anthropic client. Gives back the replies in order."""

    def __init__(self, *replies, stop_reason="end_turn"):
        self.replies, self.stop_reason, self.calls = list(replies), stop_reason, []
        self.messages = self

    def create(self, **request):
        self.calls.append(request)
        reply = self.replies[min(len(self.calls), len(self.replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(stop_reason=self.stop_reason,
                               content=[SimpleNamespace(type="text", text=reply)])


@pytest.fixture(autouse=True)
def ignore_local_env(monkeypatch):
    """A developer's own .env must not change the test results."""
    monkeypatch.setattr(agent, "load_dotenv", lambda *args: None)
    monkeypatch.delenv("CLAUDE_MODEL", raising=False)


def run(client, violations=(VIOLATION,)):
    return agent.explain_violations(list(violations), client=client)


def test_valid_explanation_passes():
    client = FakeClient(json.dumps(GOOD))
    (result,), meta = run(client)
    assert result == Explanation(**GOOD)
    assert meta["sources"] == ["llm"] and meta["mode"] == "live" and meta["fallbacks"] == 0
    assert client.calls[0]["model"] == meta["model"] == "claude-sonnet-5-6"


@pytest.mark.parametrize("setting,used", [("claude-haiku-5-5", "claude-haiku-5-5"),
                                          ("   ", "claude-sonnet-5-6")])
def test_model_comes_from_claude_model(monkeypatch, setting, used):
    monkeypatch.setenv("CLAUDE_MODEL", setting)
    client = FakeClient(json.dumps(GOOD))
    _, meta = run(client)
    assert client.calls[0]["model"] == meta["model"] == used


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


def test_unfinished_reply_falls_back():
    _, meta = run(FakeClient(json.dumps(GOOD), stop_reason="refusal"))
    assert meta["sources"] == ["template"]


def test_bad_key_stops_further_calls():
    response = httpx2.Response(401, request=httpx2.Request("POST", "http://localhost"))
    client = FakeClient(anthropic.AuthenticationError("bad key", response=response, body=None))
    results, meta = run(client, [VIOLATION] * 3)
    assert len(client.calls) == 1 and len(results) == 3 and meta["fallbacks"] == 3
    assert "AuthenticationError" in meta["errors"][0]


def test_mock_mode_is_default_without_a_key(monkeypatch):
    monkeypatch.setattr(agent, "get_api_key", lambda: None)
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
