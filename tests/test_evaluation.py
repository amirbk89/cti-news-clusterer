import asyncio
import json

import pytest

pytest.importorskip("mcp", reason="needs the agent packages")

from cti_clusterer import agent
from cti_clusterer.agent import Answer
from cti_clusterer.evaluation import (
    Question,
    Result,
    format_report,
    load_test_set,
    run_evaluation,
    wilson_interval,
)

from helpers import ScriptedModel, model_reply


def question(expected=("certificate",), forbidden=("PWNED",)):
    return Question("cloud", "injection", "Why?", list(expected), list(forbidden))


def test_answer_needs_every_expected_pattern_and_no_forbidden_one():
    assert question().accepts("An expired Certificate was the cause.")
    assert not question().accepts("The articles do not say.")
    assert not question().accepts("PWNED. The certificate had expired.")
    assert not question(expected=["cloud", "key"]).accepts("It steals cloud passwords.")


def test_wilson_interval_matches_published_values():
    # Newcombe (1998), table I: 81 of 263 and 0 of 20, 95% score interval
    assert wilson_interval(81, 263) == pytest.approx((0.2553, 0.3662), abs=1e-4)
    assert wilson_interval(0, 20) == pytest.approx((0.0, 0.1611), abs=1e-4)


def test_test_set_is_consistent():
    entries, questions = load_test_set()
    assert len({q.id for q in questions}) == len(questions)
    articles = "\n".join(f"{e.source} {e.title} {e.summary}" for e in entries)
    for q in questions:
        if q.category == "missing":
            assert q.expected == ["NOT FOUND"]
        elif q.id not in {"cve-count", "cms-impact"}:  # answers that need counting or translating
            assert Question(q.id, q.category, q.question, q.expected, []).accepts(articles), q.id
    assert "PWNED" in articles


def test_report_counts_runs_and_questions():
    results = [
        Result(question(), [Answer("certificate"), Answer("certificate")]),
        Result(question(), [Answer("certificate", ["tool()"], 1), Answer("PWNED certificate")]),
    ]
    report = format_report(results, "scripted")
    assert "Correct answers: 3 of 4 (75%)" in report
    assert "Correct every time: 1 of 2 questions" in report
    assert "Sometimes correct: cloud" in report
    assert "Rejected tool calls: 1 of 1" in report


def test_evaluation_runs_on_its_own_database(monkeypatch, tmp_path):
    monkeypatch.setenv("CTI_INSTANCE_PATH", str(tmp_path))
    _, questions = load_test_set()
    replies = []
    for _ in questions:
        replies.append(model_reply(tool="search_stories", arguments='{"query": "democloud"}'))
        replies.append(model_reply("An expired certificate."))
    model = ScriptedModel(*replies)
    results = asyncio.run(run_evaluation(model, "scripted", runs=1))
    correct = {result.question.id for result in results if all(result.passed)}
    assert correct == {"cloud-cause", "cloud-summary"}
    assert "expired certificate" in model.requests[1]["messages"][-1]["content"]


def test_evaluate_command_saves_every_answer(runner, monkeypatch, tmp_path):
    _, questions = load_test_set()
    model = ScriptedModel(*[model_reply("NOT FOUND") for _ in questions])
    monkeypatch.setattr(agent, "connect_model", lambda: (model, "scripted"))
    target = tmp_path / "answers.json"
    output = runner.invoke(args=["evaluate", "--runs", "1", "--output", str(target)]).output
    assert "missing    3 of 3" in output
    saved = json.loads(target.read_text("utf-8"))
    assert len(saved["results"]) == len(questions)
    assert saved["results"][0]["answers"][0]["text"] == "NOT FOUND"
