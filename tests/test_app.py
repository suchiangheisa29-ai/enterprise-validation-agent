"""Run the Streamlit page without a server, always in mock mode."""
import io
import json
import sqlite3
import urllib.request
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from eval import run_eval
from src import agent, db
from src.schemas import Violation

APP = str(Path(__file__).resolve().parents[1] / "app.py")


@pytest.fixture
def page(monkeypatch, tmp_path):  # conftest.py already forces mock mode
    monkeypatch.setattr(run_eval, "RESULTS_PATH", tmp_path / "results.md")
    return AppTest.from_file(APP, default_timeout=60).run()


def click(page, label):
    next(button for button in page.button if button.label == label).click().run()
    assert not page.exception


def test_sample_data_end_to_end(page):
    click(page, "Use sample data")
    assert [m.value for m in page.metric] == ["150", "61", "5", "10"]
    connection = sqlite3.connect(db.DB_PATH)
    logged = connection.execute("SELECT mode, row_count, violation_count FROM runs").fetchall()
    connection.close()
    assert logged == [("mock", 150, 61)]


def test_severity_filter(page):
    click(page, "Use sample data")
    page.multiselect[0].set_value(["critical"]).run()
    assert len(page.dataframe[0].value) == 10


def test_upload_with_missing_columns_shows_clear_error(page):
    page.file_uploader[0].set_value(("bad.csv", b"po_id,vendor\n1,Acme\n", "text/csv")).run()
    click(page, "Validate upload")
    message = page.error[0].value
    assert "Missing columns" in message and "gstin" in message and "total" in message


def test_banner_shows_mock_mode(page):
    assert any(info.value.startswith("Mode: mock") for info in page.info)


def test_banner_shows_provider_and_model(page, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    page.run()
    assert any("Mode: openrouter / z-ai/glm-5.3:free" in info.value for info in page.info)


def test_evals_tab_without_results_shows_live_rule_table(page):
    assert any("No eval results yet" in info.value for info in page.info)
    assert any("Precision" in block.value for block in page.markdown)


def test_evals_tab_shows_results_file(page):
    run_eval.RESULTS_PATH.write_text("# Saved results", encoding="utf-8")
    page.run()
    assert any("Saved results" in block.value for block in page.markdown)


def test_live_mode_explains_at_most_ten(page, monkeypatch):
    sent = []

    def reply(request, timeout):  # stands in for OpenRouter, no network
        violation = Violation(**json.loads(json.loads(request.data)["messages"][1]["content"]))
        sent.append(violation)
        text = agent.template_explanation(violation).model_dump_json()
        body = {"choices": [{"finish_reason": "stop", "message": {"content": text}}]}
        return io.BytesIO(json.dumps(body).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", reply)
    monkeypatch.setattr(agent.time, "sleep", lambda seconds: None)
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    click(page, "Use sample data")
    assert len(sent) == 10
    assert [w.value for w in page.warning] == [
        "Live explanations are limited to 10 per run. 51 of 61 violations use template text."]
    sources = list(page.dataframe[0].value["source"])
    assert sources == ["llm"] * 10 + ["template"] * 51


def test_mock_mode_shows_no_cap_warning(page):
    click(page, "Use sample data")
    assert not page.warning
