"""The command line: the cheapest audit of the core, and the v1 proof.

Written first among the surfaces even though the product's surfaces are an MCP
connector and a web application, because it is the one that costs nothing and
catches the most per minute. It applies a pressure the others do not: every
argument has to be flat, ordered and serialisable; no live object may cross the
boundary; and nothing in the core may print or exit.

``demo`` is the **one-command test** -- the definition of v1 for this package.
It runs the whole deterministic chain end to end on a real store with every seam
on its default, and prints something a person can read. If it stops passing, a
seam swap broke the core rather than the seam.

The verbs are the same functions the MCP connector exposes, referenced from one
registry (:mod:`rubricator.surface`). Authoring two lists separately is how two
surfaces come to disagree while a comment claims they cannot.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from rubricator.clock import fixed_clock
from rubricator.compose import build_runtime
from rubricator.contributors import human, persona
from rubricator.tools.analysis import (
    alternatives_set,
    analysis_open,
    criteria_set,
    frame_set,
    measures_mark_missing,
    measures_write,
    report_completeness,
)

__all__ = ["main", "demo"]

#: A moment, so `demo` is byte-reproducible. A fixture whose timestamps move is
#: a fixture nobody can diff, and this command is also a test.
_DEMO_MOMENT = "2026-08-22T12:00:00Z"


def demo(root: str | None = None) -> int:
    """Run the whole chain on one analysis, and print it.

    Deliberately small and deliberately complete: one contributor signing under a
    persona, one scored cell with a rationale, one honest blank that moves
    ``silenceRate``, and a completeness report. Every seam is on its default,
    except two: with no ``root`` nothing is kept, so a demo never lands in the
    user's working store; and the moment the assertions record is fixed, so the
    output is reproducible. The store still dates its writes by the wall clock
    (``retention_clock``), so a demo written to a directory is not already past
    its retention window when ``show`` reads it.
    """
    runtime = build_runtime(
        root=root, blobs=None if root else {}, now=fixed_clock(_DEMO_MOMENT)
    )
    store = runtime.store
    at = runtime.now()
    analysis_id = "demo"

    # A scripted demo has no user to confirm with, so it takes ADR-0005's explicit
    # skip -- recorded as the agent's, never as a human confirmation.
    analysis_open(
        store, analysis_id=analysis_id, question="Which runtime should we adopt?",
        allow_skip_confirmation=True, at=at,
    )
    frame_set(
        store,
        analysis_id=analysis_id,
        ambiguities=['"adopt" — for the new service only, or everywhere?'],
    )
    alternatives_set(
        store,
        analysis_id=analysis_id,
        alternatives=[{"id": "alpha", "label": "Alpha"}, {"id": "beta", "label": "Beta"}],
    )
    criteria_set(
        store,
        analysis_id=analysis_id,
        criteria=[
            {
                "id": "support",
                "label": "Vendor support",
                "anchors": {
                    "1": "no published support commitment",
                    "3": "a support commitment is stated but not dated",
                    "5": "a dated, published support commitment exists",
                },
            }
        ],
    )

    ana = human("ana", "Ana Ruiz")
    cfo = persona(ana, "the sceptical CFO", acting_as="scored on cost exposure alone")

    measures_write(
        store,
        analysis_id=analysis_id,
        contributor_id="ana",
        author=cfo,
        at=at,
        cells=[
            {
                "alternativeId": "alpha",
                "criterionId": "support",
                "value": 5,
                "justification": "the vendor publishes a dated support window",
                "independence": "independent",
                "evidence": [
                    {
                        "id": "e1",
                        "target": "rendition:alpha-support",
                        "sourceType": "primary",
                        "stance": "supports",
                        "derivedFrom": [],
                        "selectors": [
                            {
                                "type": "TextQuoteSelector",
                                "exact": "supported until 30 June 2029",
                            }
                        ],
                        "check": {
                            "status": "exact",
                            "checkedAt": at,
                            "checkerVersion": "rubricator/0.0.1",
                        },
                    }
                ],
            }
        ],
    )
    measures_mark_missing(
        store,
        analysis_id=analysis_id,
        contributor_id="ana",
        author=cfo,
        at=at,
        code="not-evidenced",
        note="searched the vendor site and two industry reports; none states a support window",
        criterion_ids=["support"],
        alternative_ids=["beta"],
    )

    report = report_completeness(store, analysis_id=analysis_id)

    print(f"analysis: {analysis_id}  ({len(store.contributors(analysis_id))} contributor)")
    print(f"  signed by: {cfo['displayName']}  (principal: {cfo['principalId']}, {cfo['kind']})")
    print(f"  cells: {report['total']}  valued: {report['present']}  blank: {report['settledAbsent']}")
    print(f"  silenceRate: {report['silenceRate']:.2f}"
          f"   (informative blanks: {report['informativeAbsent']})")
    print(f"  outstanding: {report['outstanding']}")
    if report["degradations"]:
        print(f"  could not interpret: {len(report['degradations'])}")
    caveat = runtime.caveat()
    if caveat:
        print(f"  note: {caveat}")
    return 0


def _show(store, analysis_id: str) -> int:
    merged, skipped = store.read_skipping(analysis_id)
    json.dump(merged, sys.stdout, indent=2, sort_keys=True, ensure_ascii=False)
    sys.stdout.write("\n")
    # On stderr, so the document on stdout stays one parseable analysis.
    for s in skipped:
        print(f"left out {s['file']}: {s['because']}", file=sys.stderr)
    return 0


def _import(store, file: str, analysis_id: str | None) -> int:
    from pathlib import Path

    from rubricator.tools.importing import analysis_import

    try:
        document = json.loads(Path(file).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"refused, nothing was written: {file} could not be read as JSON ({error}).") from None
    result = analysis_import(store, document=document, analysis_id=analysis_id)
    print(result["summary"])
    return 0


def _repair(store, analysis_id: str, contributor_id: str, *, apply: bool) -> int:
    result = store.repair_contribution(analysis_id, contributor_id, apply=apply)
    for path in result["dropped"]:
        print(f"  drop {path}")
    for line in result["remaining"]:
        print(f"  cannot repair: {line}", file=sys.stderr)
    print(result["summary"])
    return 1 if result["remaining"] else 0


_ROOT_HELP = "directory the analyses are in (default: the user-data working store)"


#: The entry-point group other packages' subcommands register under: ``name = module:register``,
#: where ``register(subparsers)`` adds a parser and ``set_defaults(run=callable)`` on it. A command
#: that must not be reachable from the connector's modules (ADR-0019: the evaluation harness owns
#: model access) is reached this way rather than by an import here.
COMMAND_GROUP = "rubricator.commands"


def _add_plugin_commands(subparsers) -> None:
    from importlib.metadata import entry_points

    for entry in sorted(entry_points(group=COMMAND_GROUP), key=lambda e: e.name):
        entry.load()(subparsers)


def _guarded(run) -> int:
    """A refusal is a message and status 1, not a traceback."""
    try:
        return run()
    except (KeyError, ValueError) as refusal:
        plain = type(refusal) is KeyError and refusal.args
        sys.stderr.write(f"rubricator: {str(refusal.args[0]) if plain else refusal}\n")
        return 1


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point. Returns a status rather than exiting, so it is testable."""
    parser = argparse.ArgumentParser(prog="rubricator", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser("demo", help="run the whole chain end to end and print it")
    p_demo.add_argument("--root", default=None, help="directory to store in (default: in memory)")

    p_show = sub.add_parser("show", help="print one merged analysis as JSON")
    p_show.add_argument("analysis_id")
    p_show.add_argument("--root", default=None, help=_ROOT_HELP)

    p_report = sub.add_parser("report", help="completeness counts for one analysis")
    p_report.add_argument("analysis_id")
    p_report.add_argument("--root", default=None, help=_ROOT_HELP)

    p_import = sub.add_parser(
        "import", help="store a comparanda analysis made elsewhere, so it can be read and audited")
    p_import.add_argument("file", help="the comparanda JSON document")
    p_import.add_argument("--analysis-id", default=None, help="id to store it under (default: its own id)")
    p_import.add_argument("--root", default=None, help=_ROOT_HELP)

    p_repair = sub.add_parser(
        "repair",
        help="drop the keys the comparanda contract refuses from one contributor's own file "
             "(a dry run unless --apply)")
    p_repair.add_argument("analysis_id")
    p_repair.add_argument("contributor_id", help="whose file: only that file is touched")
    p_repair.add_argument("--apply", action="store_true", help="write the repaired file")
    p_repair.add_argument("--root", default=None, help=_ROOT_HELP)

    _add_plugin_commands(sub)

    args = parser.parse_args(argv)

    if args.command == "demo":
        return demo(args.root)
    run = getattr(args, "run", None)
    if run is not None:
        return _guarded(lambda: run(args))
    try:
        return _read_command(args)
    except (KeyError, ValueError) as refusal:
        # A refusal is a message for the person at the terminal, not a traceback:
        # the same text the connector returns as a tool error (ADR-0026).
        # A bare KeyError's str() is the repr of its message; its argument is the text.
        plain = type(refusal) is KeyError and refusal.args
        message = str(refusal.args[0]) if plain else str(refusal)
        sys.stderr.write(f"rubricator: {message}\n")
        return 1


def _read_command(args: argparse.Namespace) -> int:
    runtime = build_runtime(root=args.root)
    if args.command == "show":
        return _show(runtime.store, args.analysis_id)
    if args.command == "import":
        return _import(runtime.store, args.file, args.analysis_id)
    if args.command == "repair":
        return _repair(runtime.store, args.analysis_id, args.contributor_id, apply=args.apply)
    # Through the surface, not the raw verb: the CLI validates against the
    # frozen row exactly as the connector does (ADR-0026). `demo` above calls
    # the verbs directly on purpose -- it is the Python-level chain.
    from rubricator.surface import bind

    report = bind(runtime)["report_completeness"](analysis_id=args.analysis_id)
    json.dump(report, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0
