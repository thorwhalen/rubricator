"""A whole-run step over a model: any ``complete(*, system, user) -> str`` as the orchestrator (#242).

:func:`rubricator.evaluation.wholerun.run_whole` drives a ``step(messages)``. This module makes one
from a completion callable, so the harness can examine a model without knowing which one or who
pays for it: the caller hands the callable in (ADR-0019 says where it may come from), and nothing
here imports a model client.

The examined model has **no tools of its own**. It is shown the tool definitions and the
conversation so far as text, and answers with one move, which the harness plays:

- a ``<calls>[...]</calls>`` block: tool calls, executed by the harness on the invented scenario;
- anything else: its reply to the user, which ends the turn.

A calls block that cannot be read becomes a call to a tool that does not exist
(:data:`UNREADABLE`), so it is on the trace and the model is told what was wrong, like any refusal.
Text around a calls block is dropped: written before the results came back, it cannot be a reply.

>>> parse_move('<calls>[{"tool": "prompts_list", "arguments": {}}]</calls>')
{'calls': [{'tool': 'prompts_list', 'arguments': {}}]}
>>> parse_move("Who decides?")
{'reply': 'Who decides?'}
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping, Sequence

from rubricator.evaluation.wholerun import Step

__all__ = ["PROTOCOL", "UNREADABLE", "Complete", "model_step", "parse_move", "system_prompt", "transcript"]

#: One model call: ``complete(system=..., user=...)`` returns the text of the answer.
Complete = Callable[..., str]

#: The tool name an unreadable calls block is recorded under.
UNREADABLE = "(unreadable calls block)"
#: How much of an unreadable block is shown back to the model and kept on the trace.
_SHOWN = 400

_OPEN, _CLOSE = "<calls>", "</calls>"
#: How :func:`transcript` marks who speaks; a reply that forges one is shown with round brackets.
_ROLE = re.compile(r"^\[(user|assistant|tool call)\]", re.M)

#: How the model calls a tool here: the same words for every arm compared.
PROTOCOL = f"""\
# How this conversation works

You are shown the whole conversation so far: what the user said, your own earlier replies, and the
tool calls you made with their results. Write your next move, which is one of two things:

1. **Tool calls.** Write one block and nothing after it:

{_OPEN}[{{"tool": "<name>", "arguments": {{...}}}}, ...]{_CLOSE}

   The block holds a JSON array. The calls run in order, and you are then shown their results and
   asked for your next move. The user does not see this. Never write a result yourself.

2. **A reply to the user.** Write only the text the user should read, with no calls block. It ends
   your turn, and the user answers.

The tools below are the only ones there are."""


def system_prompt(method: str, *, tools: Sequence[Mapping[str, Any]], instructions: str = "") -> str:
    """The system prompt of one arm: server instructions, protocol, tool definitions, then the ``method``.

    Two arms that differ only in ``method`` get the same text up to it.
    """
    listed = "\n".join(json.dumps(tool, ensure_ascii=False) for tool in tools)
    return "\n\n".join(part for part in (instructions.strip(), PROTOCOL, listed, method.strip()) if part)


def transcript(messages: Sequence[Mapping[str, Any]], *, sources: Mapping[str, str] | None = None) -> str:
    """The conversation so far as text, the ``sources`` attached to the opening message.

    >>> print(transcript([{"role": "user", "text": "Which one?"}], sources={"a.md": "Ten litres."}))
    [user]
    Which one?
    <document name="a.md">
    Ten litres.
    </document>
    """
    parts = []
    for index, message in enumerate(messages):
        if message["role"] == "tool":
            outcome = "error" if "error" in message else "result"
            parts.append(f"[tool call] {message['tool']}\narguments: {_json(message['arguments'])}\n"
                         f"{outcome}: {_json(message[outcome])}")
            continue
        said = message["text"]
        if message["role"] == "assistant":  # its own reply must not read back as somebody else's turn
            said = _ROLE.sub(r"(\1)", said)
        text = f"[{message['role']}]\n{said}"
        if index == 0:
            text += "".join(f'\n<document name="{name}">\n{body.strip()}\n</document>'
                            for name, body in sorted((sources or {}).items()))
        parts.append(text)
    return "\n\n".join(parts)


def parse_move(text: str) -> dict[str, Any]:
    """The move an answer makes: ``{"calls": [...]}`` from its first calls block, else ``{"reply": text}``.

    >>> parse_move('<calls>[{"tool": </calls>')["calls"][0]["tool"] == UNREADABLE
    True
    """
    _, opened, rest = text.partition(_OPEN)
    if not opened:
        return {"reply": text.strip()}
    body, closed, _ = rest.partition(_CLOSE)
    try:
        if not closed:
            raise ValueError(f"the block is not closed with {_CLOSE}")
        return {"calls": _calls(json.loads(_unfenced(body), strict=False))}
    except (ValueError, RecursionError) as problem:
        return {"calls": [{"tool": UNREADABLE, "arguments": {"problem": str(problem), "block": body[:_SHOWN]}}]}


def model_step(
    complete: Complete, *, system: str, sources: Mapping[str, str] | None = None,
    log: Callable[[str], None] | None = None,
) -> Step:
    """A :data:`~rubricator.evaluation.wholerun.Step` that asks ``complete`` for each move.

    ``log`` is given every raw answer before it is parsed, dropped text included. What ``complete``
    raises is not caught: a call that was refused or lost is the harness's failure, not the model's
    move, and must not be graded as one.
    """
    def step(messages: list[dict[str, Any]]) -> Mapping[str, Any]:
        answer = complete(system=system, user=transcript(messages, sources=sources) + "\n\nYour next move:")
        if log is not None:
            log(answer)
        return parse_move(answer)

    return step


def _json(value: Any) -> str:
    """JSON as text that can be encoded: half a surrogate pair stays the escape it was written as."""
    return json.dumps(value, ensure_ascii=False).encode("utf-8", "backslashreplace").decode()


def _unfenced(body: str) -> str:
    """``body`` without a Markdown code fence around it."""
    fenced = re.fullmatch(r"\s*```\w*\n(.*?)```\s*", body, re.S)
    return fenced.group(1) if fenced else body


def _calls(found: Any) -> list[dict[str, Any]]:
    """``found`` as a list of calls; ``ValueError`` says what is wrong with it."""
    if not isinstance(found, list) or not found:
        raise ValueError("the block must hold a JSON array of one or more calls")
    calls = []
    for i, call in enumerate(found):
        if not isinstance(call, dict) or not isinstance(call.get("tool"), str):
            raise ValueError(f'call {i} must be an object with a "tool" name')
        arguments = call.get("arguments", {})
        if not isinstance(arguments, dict):
            raise ValueError(f'the "arguments" of call {i} must be an object')
        calls.append({"tool": call["tool"], "arguments": arguments})
    return calls
