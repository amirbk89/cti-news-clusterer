"""Test helpers shared by several test modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class FakeArticle:
    """Stands in for the Article model in clustering tests."""

    title: str
    summary: str = ""
    source: str = "Source A"
    cves: tuple[str, ...] = ()
    published: datetime = field(default_factory=lambda: datetime(2099, 1, 1))
    link: str = "https://example.com/article"

    @property
    def cve_list(self) -> list[str]:
        return list(self.cves)

    @property
    def timestamp(self) -> datetime:
        return self.published

    def to_dict(self) -> dict:
        return {"title": self.title, "source": self.source, "cves": self.cve_list}


class ScriptedModel:
    """Stands in for a language model: sends prepared replies and records the requests."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.chat = self.completions = self  # the agent calls llm.chat.completions.create

    async def create(self, **request):
        self.requests.append({**request, "messages": list(request["messages"])})
        return self.replies.pop(0)


def model_reply(text=None, tool=None, arguments="{}"):
    """A reply in the format of the OpenAI API: either text or one tool call."""
    from openai.types.chat import ChatCompletion

    message = {"role": "assistant", "content": text}
    if tool:
        function = {"name": tool, "arguments": arguments}
        message["tool_calls"] = [{"id": "call-1", "type": "function", "function": function}]
    return ChatCompletion.model_validate(
        {
            "id": "reply",
            "object": "chat.completion",
            "created": 0,
            "model": "scripted",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls" if tool else "stop",
                    "message": message,
                }
            ],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
        }
    )
