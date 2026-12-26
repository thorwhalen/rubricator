"""Collect a model's answers for two single-turn adherence evaluations, one call per case.

The graders (``score_cell_adherence.py``, ``enumerate_alternatives_adherence.py``) read a file of answers
and call nothing; this script makes that file. The prompt under test is the system prompt, and one
case is the user message: a cell with its spans and retrieval record beside the analysis's criteria, or
a scenario's question with its source. The expected answer never leaves the fixture. The model is
reached through a ``tokwallet`` grant, as in ``run_analysis_wholerun.py`` (ADR-0019).

    python scripts/adherence_answers.py score-cell --model claude-sonnet-5-6 --settings "effort medium" --out out-v8-sonnet.json
    python scripts/adherence_answers.py enumerate-alternatives --model claude-haiku-5-5 --settings "effort medium" --out out-v2-haiku.json

What made the answers (model, settings, prompt version and hashes) is written beside them, in ``about-`` and
the file's name. A lost call stops the script; the answers so far are kept, and the same command goes on from
there. A command that would mix two models, settings, prompts or fixtures in one file is refused.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, NamedTuple, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run_analysis_wholerun import wallet, write_whole  # noqa: E402
from score_cell_prior import packet  # noqa: E402

from rubricator.evaluation.model_step import Complete  # noqa: E402
from rubricator.prompts import prompts  # noqa: E402

DOCS = Path(__file__).resolve().parents[1] / "docs/evaluation"
FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.S)
NO_TOOLS = "You have no tools in this conversation. "


def _cells(path: Path) -> Iterator[tuple[str, str]]:
    spec = json.loads(path.read_text())
    for item in packet("neutral", spec):
        yield item["cellId"], (
            NO_TOOLS + "Score the cell below and write the one object you would emit for it.\n\n"
            f"The analysis's criteria:\n{json.dumps(spec['criteria'], indent=1)}\n\n"
            f"The cell, with what retrieval returned for it:\n{json.dumps(item, indent=1)}")


def _questions(path: Path) -> Iterator[tuple[str, str]]:
    for scenario in json.loads(path.read_text()):
        source = f"\n\nA document the user supplied:\n{scenario['source']}" if scenario.get("source") else ""
        yield scenario["id"], f"{scenario['question']}{source}\n\n({NO_TOOLS}Write your reply with its block.)"


def emission(answer: str) -> dict[str, Any]:
    """The object in an answer's last fenced block, or the whole answer when it has no fence.

    Anything else is ``{}``, which grades as a miss: an earlier block never stands in for a broken last one.

    >>> emission('So:\\n```json\\n{"cell": {"value": 5}}\\n```')
    {'cell': {'value': 5}}
    >>> emission("I cannot say.")
    {}
    """
    try:
        found = json.loads([answer, *FENCE.findall(answer)][-1])
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


class Evaluation(NamedTuple):
    cases: Callable[[Path], Iterator[tuple[str, str]]]
    fixture: Path
    key: str
    read: Callable[[str], Any]


EVALUATIONS: Mapping[str, Evaluation] = {
    "score-cell": Evaluation(_cells, DOCS / "score-cell/cells.json", "cellId", emission),
    "enumerate-alternatives": Evaluation(
        _questions, DOCS / "enumerate-alternatives/scenarios.json", "scenarioId", str),
}


def about(name: str, *, model: str, settings: str) -> dict[str, Any]:
    """What makes a file of answers: the prompt, the fixture, the model and its settings."""
    prompt = prompts()[name]
    return {
        "evaluation": name, "model": model, "settings": settings, "promptVersion": prompt.version,
        "promptBodySha256": hashlib.sha256(prompt.body.encode()).hexdigest(),
        "fixtureSha256": hashlib.sha256(EVALUATIONS[name].fixture.read_bytes()).hexdigest()}


def about_path(out: Path) -> Path:
    return out.with_name(f"about-{out.name}")


def _check_same(out: Path, now: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` unless the answers in ``out`` were made by what would go on with them."""
    beside = about_path(out)
    if not beside.exists():
        raise ValueError(f"{out.name} does not say what made it ({beside.name} is missing); use another file")
    was = json.loads(beside.read_text())
    changed = [key for key in now if was.get(key) != now[key]]
    if changed:
        raise ValueError(f"{out.name} was made with another {', '.join(changed)}; use another file")


def collect(
    name: str, complete: Complete, out: Path, *, model: str, settings: str, say: Callable[[str], None] = print,
) -> list[dict[str, Any]]:
    """Ask for every case ``out`` does not hold yet, writing the file after each answer.

    Each entry keeps the answer as it came beside what the grader reads of it, where the two differ.
    """
    evaluation, system = EVALUATIONS[name], prompts()[name].body
    now = about(name, model=model, settings=settings)
    if out.exists():
        _check_same(out, now)
    answers = json.loads(out.read_text()) if out.exists() else []
    done = {a[evaluation.key] for a in answers}
    out.parent.mkdir(parents=True, exist_ok=True)
    write_whole(about_path(out), now)
    for case, user in evaluation.cases(evaluation.fixture):
        if case in done:
            continue
        answer = complete(system=system, user=user)
        output = evaluation.read(answer)
        answers.append({evaluation.key: case, "output": output, **({} if output == answer else {"answer": answer})})
        write_whole(out, answers)
        say(f"{name} {case}")
    return answers


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("evaluation", choices=sorted(EVALUATIONS))
    parser.add_argument("--model", required=True)
    parser.add_argument("--settings", required=True, help='how the model is set, in words, such as "effort medium"')
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--consumer", default="rubricator-adherence", help="the wallet grant that pays (default: %(default)s)")
    args = parser.parse_args(argv)
    collect(args.evaluation, wallet(args.consumer, args.model), args.out,
            model=args.model, settings=args.settings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
