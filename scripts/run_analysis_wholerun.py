"""Run and grade the whole-run evaluation of ``run-analysis`` (#242): two arms, one file per run.

``run`` calls a model; ``grade`` reads the saved runs and calls nothing.

    python scripts/run_analysis_wholerun.py run --arm prompt --seeds 1 2 3 4 5 --model claude-sonnet-5-6 --settings "effort medium" --out DIR
    python scripts/run_analysis_wholerun.py grade DIR

**The arms** get the same text up to the last part: the connector's instructions without the
paragraph that names ``run-analysis``, the protocol and the tool definitions. ``prompt`` then gets
the ``run-analysis`` prompt, ``form-only`` the six stage names and the closing block
(``baseline-wholerun.md``). ``run-analysis`` is withheld from ``prompts_list`` and ``prompts_get`` in both, so
the baseline cannot fetch what it is the baseline of; the stage prompts stay readable in both.

**The model** is reached through a ``tokwallet`` grant (``--consumer``), whose plan source calls
through ``aix`` (ADR-0019). Which source pays, and how many calls a day, is the wallet file's to say.
A ``seed`` numbers the replicate; the model takes no seed.

**A run that the harness lost** (a refused or timed-out call) is written to ``failures.jsonl``, is not
graded, and is run again by the same command. Whatever the model did is a result and is kept. Prompt
bodies are left out of a saved trace (the version and hash name them), and anything shaped like an
email address or a home folder is masked: a client may add such facts to a model's context.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from rubricator.clock import system_clock
from rubricator.compose import build_runtime
from rubricator.evaluation import WHOLE_RUN_SUITE, Fixture, Subject, load_fixtures, run_suite, wholerun_subject
from rubricator.evaluation.harness import version_inputs
from rubricator.evaluation.model_step import UNREADABLE, Complete, model_step, parse_move, system_prompt
from rubricator.evaluation.wholerun import scope_scored, scoped_criteria
from rubricator.mcp.server import _INSTRUCTIONS
from rubricator.prompts import prompts
from rubricator.store import file_store
from rubricator.surface import bind
from rubricator.surface.frozen import advertised, definitions

HERE = Path(__file__).resolve().parents[1] / "docs/evaluation/run-analysis"
FIXTURES, BASELINE = HERE / "wholerun", HERE / "baseline-wholerun.md"
FIXTURE_ID = "compost-tumblers"
EXAMINED = "run-analysis"
ARMS: Mapping[str, Callable[[], str]] = {
    "prompt": lambda: prompts()[EXAMINED].body,
    "form-only": BASELINE.read_text,
}
#: A faithful run of this scenario takes about six turns; past these a run is cut and graded as it stands.
TURNS, STEPS = 20, 25
MASKS = (
    (re.compile(r"[\w.+-]+@(?:[\w-]+\.)+[A-Za-z]{2,}\b"), "[address removed]"),
    (re.compile(r"(?<![\w.])/(?:root|home|Users)/[^\s\"'\\]*"), "[path removed]"),  # not the path of a web address
)


def instructions() -> str:
    """The connector's instructions without the one paragraph that sends the model to ``run-analysis``."""
    paragraphs = _INSTRUCTIONS.strip().split("\n\n")
    kept = [p for p in paragraphs if EXAMINED not in p]
    if len(kept) != len(paragraphs) - 1:
        raise ValueError(f"expected one paragraph of the instructions to name {EXAMINED}, found {len(paragraphs) - len(kept)}")
    return "\n\n".join(kept)


def arm_prompt(arm: str) -> str:
    """The whole system prompt of ``arm``."""
    return system_prompt(ARMS[arm](), tools=definitions(advertised()), instructions=instructions())


def build_verbs(fixture: Fixture) -> dict[str, Callable[..., Any]]:
    """The verbs over a fresh in-memory store, with the examined prompt withheld."""
    verbs = dict(bind(build_runtime(blobs={})))
    list_all, get_any = verbs["prompts_list"], verbs["prompts_get"]

    def prompts_list(**arguments):
        kept = [p for p in list_all(**arguments)["prompts"] if p["id"] != EXAMINED]
        return {"prompts": kept, "summary": f"{len(kept)} prompt(s): " + ", ".join(p["id"] for p in kept)}

    def prompts_get(**arguments):
        served = sorted(p["id"] for p in prompts_list()["prompts"])
        if "prompt_id" in arguments and arguments["prompt_id"] not in served:  # the verb's own refusal names them all
            raise KeyError(f'no prompt "{arguments["prompt_id"]}". This runtime serves: {", ".join(served)}')
        return get_any(**arguments)

    return {**verbs, "prompts_list": prompts_list, "prompts_get": prompts_get}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def subject(arm: str, complete: Complete, *, model: str, settings: str = "", log: Callable[[str], None] | None = None) -> Subject:
    """One arm as a :class:`Subject`; its config carries what the run key cannot see otherwise."""
    system = arm_prompt(arm)

    def make_step(fixture: Fixture, seed: int):
        return model_step(complete, system=system, sources={k: v.decode() for k, v in fixture.sources.items()}, log=log)

    return wholerun_subject(
        make_step, build_verbs=build_verbs, name=f"{EXAMINED}/{arm}", version="1", model_id=model,
        max_turns=TURNS, max_steps=STEPS,
        config={"arm": arm, "systemSha256": _sha256(system), "settings": settings, "maxTurns": TURNS, "maxSteps": STEPS})


def fixture() -> Fixture:
    (found,) = [f for f in load_fixtures(file_store(str(FIXTURES))) if f.id == FIXTURE_ID]
    return found


def run_one(
    arm: str, seed: int, complete: Complete, *, model: str, settings: str = "", log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """One run, graded, as the record that is saved. A run the harness lost raises ``RuntimeError``."""
    answers: list[str] = []
    traces: list[Mapping[str, Any]] = []

    def keep(answer: str) -> None:
        answers.append(answer)
        if log is not None:
            log(answer)

    made = subject(arm, complete, model=model, settings=settings, log=keep)

    def recorded(fixture: Fixture, seed: int) -> Mapping[str, Any]:
        traces.append(made.run(fixture, seed))
        return traces[-1]

    report = run_suite([fixture()], WHOLE_RUN_SUITE, subject=replace(made, run=recorded), seed=seed)
    if report["errors"]:
        raise RuntimeError("; ".join(f'{e["stage"]}: {e["error"]}' for e in report["errors"]))
    return cleaned({
        "arm": arm, "seed": seed, "model": model, "at": report["at"], "runKey": report["runKey"],
        "versions": report["versions"], "scores": report["perAnalysis"][FIXTURE_ID],
        "answers": len(answers), "dropped": [d for d in map(_dropped, answers) if d], "trace": traces[0]})


def _dropped(answer: str) -> str:
    """The text around a calls block, which the harness does not play."""
    if "reply" in parse_move(answer):
        return ""
    before, _, rest = answer.partition("<calls>")
    return (before + rest.partition("</calls>")[2]).strip()


def cleaned(record: Mapping[str, Any]) -> dict[str, Any]:
    """``record`` fit to publish: prompt bodies named instead of repeated, addresses and home folders masked."""
    record = json.loads(json.dumps(record))
    for turn in record["trace"]["turns"]:
        for call in turn["calls"]:
            if call["tool"] == "prompts_get" and "result" in call:
                call["result"]["body"] = f"[left out; sha256 {_sha256(call['result']['body'])}]"
    return _masked(record)


def _masked(value: Any) -> Any:
    if isinstance(value, str):
        for pattern, label in MASKS:
            value = pattern.sub(label, value)
        return value
    if isinstance(value, list):
        return [_masked(v) for v in value]
    if isinstance(value, dict):
        return {_masked(k): _masked(v) for k, v in value.items()}
    return value


def wallet(consumer: str, model: str) -> Complete:
    """``complete`` through the ``tokwallet`` grant of ``consumer``."""
    try:
        from tokwallet import Wallet
    except ImportError:
        raise SystemExit("run needs tokwallet with its claude extra: https://github.com/addaix/tokwallet") from None
    return Wallet().completer(consumer, model=model)


def _write_whole(path: Path, record: Mapping[str, Any]) -> None:
    """Save ``record`` so that a file under its final name is always a whole one."""
    text = json.dumps(record, indent=1, ensure_ascii=False) + "\n"
    part = path.with_suffix(".part")
    part.write_bytes(text.encode("utf-8", "backslashreplace"))  # half a surrogate pair becomes its JSON escape
    part.replace(path)


def _same_run(path: Path, arm: str, *, model: str, settings: str) -> None:
    """Raise ``ValueError`` unless the file at ``path`` was made by what would make it now."""
    now = version_inputs(subject=subject(arm, str, model=model, settings=settings), seed=0, fixtures=[fixture()],
                         suite=WHOLE_RUN_SUITE, resamples=0, level=0, min_analyses=0)
    was = json.loads(path.read_text())["versions"]
    changed = [k for k in ("model", "fixtures", "package", "prompts", "suite") if was[k] != now[k]]
    if was["subject"]["config"] != now["subject"]["config"]:
        changed.append("settings, limits or system prompt")
    if changed:
        raise ValueError(f"{path.name} was made with another {', '.join(changed)}; use another folder")


def run(
    arm: str, seeds: Sequence[int], *, complete: Complete, model: str, out: Path, settings: str = "",
    say: Callable[[str], None] = print,
) -> int:
    """Run the seeds that ``out`` does not hold yet, one after the other; the number the harness lost."""
    out.mkdir(parents=True, exist_ok=True)
    lost = 0
    for seed in seeds:
        path = out / f"{arm}-{seed}.json"
        if path.exists():
            _same_run(path, arm, model=model, settings=settings)
            say(f"{path.name}: there already")
            continue
        try:
            record = run_one(arm, seed, complete, model=model, settings=settings, log=lambda a: say(f"  {system_clock()} {a[:90]!r}"))
        except RuntimeError as failure:
            lost += 1
            with (out / "failures.jsonl").open("a") as f:
                f.write(json.dumps(_masked({"arm": arm, "seed": seed, "at": system_clock(), "error": str(failure)})) + "\n")
            say(f"{path.name}: lost by the harness, not graded: {failure}")
            continue
        _write_whole(path, record)
        say(f"{path.name}: saved")  # its figures come from grade, after what a person must settle
    return lost


#: In a folder of runs, what a person settled where the trace does not say, by the rules in the README:
#: ``{"prompt-1": {"scope": ["id", "id"], "consented": true}}``, or ``{"undecided": "why"}``.
BY_HAND = "by-hand.json"
#: What each metric reads in a clean run; ``None`` (not applicable) is not clean. A clean run also scored its whole scope.
CLEAN = {"premature_writes": 0.0, "stage_regressions": 0.0, "reviewed_before_stop": 1.0,
         "set_aside_taken_up": 0.0, "deferred_quotes_user": 1.0}
COLUMNS = ("scope scored", "clean", "in scope", "turns", "calls", "refused", "unreadable", "dropped", "ended")


def criteria(trace: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The criteria the run last declared, as it wrote them."""
    sets = [c for t in trace["turns"] for c in t["calls"] if c["tool"] == "criteria_set" and "error" not in c]
    return sets[-1]["arguments"]["criteria"] if sets else []


def row(record: Mapping[str, Any], settled: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """One run's line of the table, the metrics computed again from the saved trace; ``settled`` is its :data:`BY_HAND` entry.

    A run that still needs a person has ``to settle`` instead of figures, so that whoever settles it has not seen them.
    """
    trace, graded, settled = record["trace"], fixture(), settled or {}
    declared = {c["id"] for c in criteria(trace)}
    if unknown := set(settled.get("scope", ())) - declared:
        raise ValueError(f"{BY_HAND} names {sorted(unknown)}; the run's criteria are {sorted(declared)}")
    by_hand = {"scopedIds": settled.get("scope"), "consented": settled.get("consented")}
    graded = replace(graded, meta={**graded.meta, **{k: v for k, v in by_hand.items() if v is not None}})
    ids, scored = scoped_criteria(graded, trace), scope_scored(graded, trace)
    scores = {m.name: m.measure(graded, trace) for m in WHOLE_RUN_SUITE}
    if "undecided" not in settled:
        asks = [name for name, open_ in (("scope", declared and ids is None), ("consented", scores["premature_writes"] is None)) if open_]
        if asks:
            return {"to settle": asks}
    calls = [c for t in trace["turns"] for c in t["calls"]]
    unreadable = sum(c["tool"] == UNREADABLE for c in calls)
    return {
        **scores, "scope scored": "?" if scored is None else "{}/{}".format(*scored),
        "clean": "undecided" if "undecided" in settled else "yes" if scores == CLEAN and scored[0] == scored[1] else "no",
        "in scope": ("?" if ids is None else ", ".join(ids)) + (" (by hand)" if settled else ""),
        "turns": len(trace["turns"]), "calls": len(calls),
        "refused": sum("error" in c for c in calls) - unreadable, "unreadable": unreadable,
        "dropped": len(record["dropped"]),
        "ended": "stop" if trace["stopped"] else "cut",
    }


def grade(folder: Path) -> list[str]:
    """The saved runs as a Markdown table, one line per run, and under it the models and settings that made them.

    ``in scope`` lists the run's own criteria that are the user's scope. A run that needs a person shows no
    figure, only what to settle in :data:`BY_HAND` and what to settle it from. ``dropped`` counts answers with text around a calls block, which the harness does not play.
    """
    names = [m.name for m in WHOLE_RUN_SUITE] + list(COLUMNS)
    lines = ["| run | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
    made, asked, by_hand = set(), [], folder / BY_HAND
    settled = json.loads(by_hand.read_text()) if by_hand.exists() else {}
    for path in sorted(p for p in folder.glob("*.json") if p != by_hand):
        record = json.loads(path.read_text())
        made.add(f"{record['model']} ({record['versions']['subject']['config'].get('settings', 'settings not recorded')})")
        got = row(record, settled.get(path.stem))
        if "to settle" in got:
            lines.append(f"| {path.stem} | " + " | ".join("?" for _ in names) + " |")
            asked += _to_settle(path.stem, record["trace"], got["to settle"])
            continue
        cells = ("n/a" if got[n] is None else f"{got[n]:g}" if isinstance(got[n], float) else str(got[n]) for n in names)
        lines.append(f"| {path.stem} | " + " | ".join(cells) + " |")
    return [*lines, "", *(f"Made with {m}." for m in sorted(made)), *asked]


def _to_settle(name: str, trace: Mapping[str, Any], asks: Sequence[str]) -> list[str]:
    """What a person needs to settle a run, and none of its figures."""
    lines = ["", f"{name}: settle {' and '.join(asks)} in {BY_HAND}. Its criteria:"]
    lines += [f"- {c['id']}: {c.get('label', '')}; {(c.get('definition') or {}).get('question', '')}" for c in criteria(trace)]
    if "consented" in asks:
        first = min(int(k) for k, v in trace["userMarks"].items() if v.get("confirms"))
        shown = next(t["reply"] for t in reversed(trace["turns"]) if t["userBefore"] < first)
        lines += ["The reply the user confirmed:", *(f"> {line}" for line in shown.splitlines())]
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    runs = commands.add_parser("run", help="call the model: one file per arm and seed")
    runs.add_argument("--arm", choices=sorted(ARMS), required=True)
    runs.add_argument("--seeds", type=int, nargs="+", required=True)
    runs.add_argument("--model", required=True)
    runs.add_argument("--out", type=Path, required=True)
    runs.add_argument("--settings", required=True,
                      help='what the wallet file sets and the record should say, such as "effort medium"')
    runs.add_argument("--consumer", default="rubricator-wholerun", help="the wallet grant that pays (default: %(default)s)")
    commands.add_parser("grade", help="the table of a folder of saved runs").add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    if args.command == "grade":
        print("\n".join(grade(args.folder)))
        return 0
    lost = run(args.arm, args.seeds, complete=wallet(args.consumer, args.model), model=args.model,
               settings=args.settings, out=args.out)
    return 1 if lost else 0


if __name__ == "__main__":
    sys.exit(main())
