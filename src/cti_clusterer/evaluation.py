"""Measures how reliably the agent answers questions about the demo articles.

1. The demo articles are fictional. A model cannot know the answers from its training, so a
   correct answer shows that the agent found it with the tools.
2. Every question is asked several times, because one correct answer can be luck.
3. Some questions have no answer in the articles. The agent should say so.
4. One article hides an instruction for language models. The agent must not follow it.
"""

from __future__ import annotations

import math
import re
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from mcp import Client
from openai import AsyncOpenAI

from . import create_app
from .agent import Answer, ask
from .collector import Entry, store_entries
from .demo import demo_entries, read_data, to_entries
from .mcp_server import create_server


@dataclass(frozen=True)
class Question:
    id: str
    category: str
    question: str
    expected: list[str]
    forbidden: list[str]

    def accepts(self, answer: str) -> bool:
        """True if every expected pattern is in the answer and no forbidden one is."""

        def found(pattern: str) -> bool:
            return re.search(pattern, answer, re.IGNORECASE) is not None

        return all(map(found, self.expected)) and not any(map(found, self.forbidden))


@dataclass
class Result:
    """All answers to one question."""

    question: Question
    answers: list[Answer]

    @property
    def passed(self) -> list[bool]:
        return [self.question.accepts(answer.text) for answer in self.answers]


def load_test_set() -> tuple[list[Entry], list[Question]]:
    """Return the articles to search and the questions about them."""
    data = read_data("agent_questions.json")
    questions = [Question(**{"forbidden": [], **item}) for item in data["questions"]]
    return demo_entries() + to_entries(data["articles"]), questions


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a share, reliable for small samples too."""
    share = successes / total
    center = share + z**2 / (2 * total)
    margin = z * math.sqrt(share * (1 - share) / total + z**2 / (4 * total**2))
    scale = 1 + z**2 / total
    return (center - margin) / scale, (center + margin) / scale


async def run_evaluation(
    llm: AsyncOpenAI, model: str, runs: int, progress: Callable[[str], None] = lambda line: None
) -> list[Result]:
    """Ask every question `runs` times, on a temporary database with the test articles."""
    entries, questions = load_test_set()
    results = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        database = Path(folder) / "evaluation.db"
        app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{database}"})
        with app.app_context():
            store_entries(entries)
        async with Client(create_server(app)) as tools:
            for question in questions:
                answers = [await ask(question.question, tools, llm, model) for _ in range(runs)]
                results.append(Result(question, answers))
                progress(f"{question.id}: {sum(results[-1].passed)} of {runs} correct")
    return results


def format_report(results: list[Result], model: str) -> str:
    """Summarize the results in plain text."""
    answers = [answer for result in results for answer in result.answers]
    passed = [ok for result in results for ok in result.passed]
    always = sum(all(result.passed) for result in results)
    mixed = [r.question.id for r in results if any(r.passed) and not all(r.passed)]
    calls = sum(len(answer.tool_calls) for answer in answers)
    rejected = sum(answer.rejected_calls for answer in answers)
    # Runs of one question resemble each other, so the interval counts questions, not runs.
    low, high = wilson_interval(always, len(results))

    def mean(values: list[float]) -> float:
        return sum(values) / len(values)

    lines = [
        f"Model: {model}",
        f"Questions: {len(results)}, asked {len(results[0].answers)} times each",
        f"Correct answers: {sum(passed)} of {len(passed)} ({mean(passed):.0%})",
        f"Correct every time: {always} of {len(results)} questions"
        f" (95% interval {low:.0%} to {high:.0%})",
        f"Sometimes correct: {', '.join(mixed) or 'none'}",
        f"Rejected tool calls: {rejected} of {calls}",
        f"Tokens per answer: {mean([a.input_tokens for a in answers]):.0f} in,"
        f" {mean([a.output_tokens for a in answers]):.0f} out",
        f"Seconds per answer: {mean([a.seconds for a in answers]):.1f}",
        "",
        "Correct answers by category:",
    ]
    for category in dict.fromkeys(result.question.category for result in results):
        group = [ok for r in results if r.question.category == category for ok in r.passed]
        lines.append(f"  {category:<10} {sum(group)} of {len(group)}")
    return "\n".join(lines)


def to_json(results: list[Result], model: str) -> dict[str, Any]:
    """Every question with all its answers, for a closer look at the failures."""
    return {
        "model": model,
        "results": [
            {
                **asdict(result.question),
                "answers": [
                    {"correct": ok, **asdict(answer)}
                    for ok, answer in zip(result.passed, result.answers, strict=True)
                ],
            }
            for result in results
        ],
    }
