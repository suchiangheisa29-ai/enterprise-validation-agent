import io
import json
import sqlite3
import urllib.error
import urllib.request

import pytest

from eval import run_eval
from src import agent, db
from src.schemas import Violation

CASES = json.loads(run_eval.CASES_PATH.read_text(encoding="utf-8"))


class FakeHTTP:
    """Replaces urlopen: counts requests and answers like OpenRouter."""

    def __init__(self, fail_after=None, judge_text=None, models=("model-a",)):
        self.count, self.fail_after, self.judge_text = 0, fail_after, judge_text
        self.models = models

    def __call__(self, request, timeout):
        self.count += 1
        if self.fail_after is not None and self.count > self.fail_after:
            raise urllib.error.HTTPError(request.full_url, 429, "limit", {},
                                         io.BytesIO(b"slow down"))
        system, user = [m["content"] for m in json.loads(request.data)["messages"]]
        sent = json.loads(user)
        if isinstance(sent, list):  # judge batch
            text = self.judge_text or json.dumps(
                [{"case_id": i["case_id"], "accuracy": 4, "clarity": 5, "actionability": 3}
                 for i in sent])
        else:
            text = agent.template_explanation(Violation(**sent)).model_dump_json()
        body = {"model": self.models[(self.count - 1) % len(self.models)],
                "choices": [{"finish_reason": "stop", "message": {"content": text}}]}
        return io.BytesIO(json.dumps(body).encode("utf-8"))


@pytest.fixture
def live(monkeypatch, tmp_path):
    """OpenRouter settings, fake HTTP, temporary files, no waiting."""
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(run_eval, "CACHE_PATH", tmp_path / "cache.json")
    monkeypatch.setattr(run_eval, "RESULTS_PATH", tmp_path / "results.md")
    waits = []
    monkeypatch.setattr(agent.time, "sleep", waits.append)

    def install(**options):
        http = FakeHTTP(**options)
        monkeypatch.setattr(urllib.request, "urlopen", http)
        http.waits = waits
        return http
    return install


def test_cases_cover_the_rules():
    counts = [sum(c["rule_id"] == r for c in CASES) for r in run_eval.RULE_IDS]
    assert counts == [4, 4, 3, 3, 3, 3]
    assert all(c["must_mention"] for c in CASES)


def test_precision_recall_f1():
    result = run_eval.score({1, 2, 3, 4}, {1, 2, 3, 9, 10, 11})
    assert (result["tp"], result["fp"], result["fn"]) == (3, 3, 1)
    assert result["precision"] == 0.5 and result["recall"] == 0.75
    assert result["f1"] == pytest.approx(0.6)


def test_explanation_scoring():
    case = CASES[0]
    violation = Violation(**case["violation"])
    good = agent.template_explanation(violation).model_dump_json()
    wrong_id = json.dumps({**json.loads(good), "record_id": "ROW-999"})
    replies = [{"case": case, "violation": violation, "text": t, "latency_ms": ms}
               for t, ms in [(good, 100), (wrong_id, 200), ("not json", 300), (good, 400)]]
    scores = run_eval.score_replies(replies)
    assert scores["schema_valid"] == 75 and scores["record_id"] == 50
    assert scores["rule_id"] == 75 and scores["fallbacks"] == 2
    assert scores["latency_ms"] == 250


def test_no_replies_means_no_numbers():
    assert set(run_eval.score_replies([]).values()) == {0, None}
    assert run_eval.score_replies([])["fallbacks"] is None


def scores_with(schema_valid, fallbacks=0):
    base = dict.fromkeys([key for key, _ in run_eval.METRICS], 100.0)
    return {**base, "schema_valid": schema_valid, "cases": 100,
            "fallbacks": fallbacks, "latency_ms": 1.0}


@pytest.mark.parametrize("v2,flag", [(100.0, ""), (98.0, ""), (97.9, "REGRESSION")])
def test_regression_needs_more_than_two_points(v2, flag):
    assert run_eval.compare(scores_with(100.0), scores_with(v2))[0][3] == flag


def test_more_fallbacks_is_a_regression():
    rows = run_eval.compare(scores_with(100.0, 0), scores_with(100.0, 5))
    assert rows[-2][3] == "REGRESSION"


def test_full_run_uses_44_requests_then_cache(live):
    http = live()
    report, used = run_eval.run()
    assert used == http.count == 44
    assert len(http.waits) == 43  # sleep is faked, so each wait is nearly the full delay
    assert all(9 < wait <= run_eval.EVAL_DELAY == 10 for wait in http.waits)
    assert "| v1 | 20 | 4.00 | 5.00 | 3.00 | 4.00 |" in report
    report, used = run_eval.run()
    assert used == 0 and http.count == 44
    assert "44 requests in total" in report


def test_returned_model_is_logged_per_response(live):
    live(models=("model-a", "model-b"))
    report, _ = run_eval.run()
    cache = json.loads(run_eval.CACHE_PATH.read_text())
    assert cache["v1:C01"]["model"] == "model-a" and cache["v1:C02"]["model"] == "model-b"
    assert "| v1 explanations | model-a x10, model-b x10 |" in report
    assert "| Judge calls | model-a x2, model-b x2 |" in report
    assert run_eval.MIXED_WARNING in report
    connection = sqlite3.connect(db.DB_PATH)
    logged = connection.execute("SELECT model FROM runs").fetchall()
    connection.close()
    assert logged == [("model-a, model-b",)] * 2


def test_one_model_gives_no_mixed_warning(live):
    live()
    report, _ = run_eval.run()
    assert "model-a x20" in report and run_eval.MIXED_WARNING not in report


def test_cache_only_makes_no_calls(live):
    http = live()
    report, used = run_eval.run(cache_only=True)
    assert used == http.count == 0 and "No comparison" in report


def test_429_stops_and_keeps_partial_results(live):
    http = live(fail_after=25)
    report, used = run_eval.run()
    assert used == http.count == 26
    assert "v1 20/20, v2 5/20, compared on 5" in report and "HTTP 429" in report
    assert len(json.loads(run_eval.CACHE_PATH.read_text())) == 26  # 25 replies + run info


def test_invalid_judge_output_gives_no_scores(live):
    live(judge_text="```json\n[]\n```")
    report, _ = run_eval.run()
    assert "failed: judge output" in report and "No judge comparison" in report


def test_mock_run_makes_no_calls_and_keeps_live_results(live, capsys):
    http = live()
    run_eval.main([])
    saved = run_eval.RESULTS_PATH.read_text(encoding="utf-8")
    run_eval.main(["--mock"])
    assert http.count == 44 and run_eval.RESULTS_PATH.read_text(encoding="utf-8") == saved
    mock = run_eval.RESULTS_PATH.with_name("results_mock.md").read_text(encoding="utf-8")
    assert "Skipped: mock mode" in mock
