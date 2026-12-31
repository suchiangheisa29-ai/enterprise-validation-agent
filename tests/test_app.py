"""Run the Streamlit page without a server, always in mock mode."""
import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src import agent, db

APP = str(Path(__file__).resolve().parents[1] / "app.py")


@pytest.fixture
def page(monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "get_api_key", lambda: None)  # never spend money in tests
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "runs.db")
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


def test_evals_tab_without_results_shows_live_rule_table(page):
    assert "Block C" in " ".join(info.value for info in page.info)
    assert any("Precision" in block.value for block in page.markdown)
