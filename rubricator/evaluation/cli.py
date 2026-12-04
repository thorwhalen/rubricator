"""``rubricator eval``: the evaluation suites from the command line (#148).

Registered under the ``rubricator.commands`` entry-point group rather than
imported by :mod:`rubricator.cli`: the evaluation harness is one of the two
runtimes allowed to reach a model (ADR-0019), so the CLI, which the determinism
boundary scans like the connector, must not import it. This verb itself calls no
model: it replays each fixture's expected analysis (:func:`expected_subject`),
the CI tier and the harness's self-test. A model-driven subject is the agent
runtime's.
"""

from __future__ import annotations

import sys
from pathlib import Path

from rubricator.evaluation.harness import expected_subject, load_fixtures, report_store, run_suite, save_report
from rubricator.evaluation.suites import SUITES, gate

__all__ = ["register", "run_eval"]


def register(subparsers) -> None:
    """Add the ``eval`` subcommand to the CLI's subparsers."""
    p = subparsers.add_parser(
        "eval", help="run a registered evaluation suite over a fixture directory (exit 1 if its gate fails)")
    p.add_argument("--fixtures", default=None, help="directory with one folder per fixture (ADR-0008)")
    p.add_argument("--suite", default=None, help="a registered suite name (see --list)")
    p.add_argument("--seed", type=int, default=0, help="seed for the bootstrap (default: 0)")
    p.add_argument("--out", default=None, help="where reports are kept (default: the user-data evaluations folder)")
    p.add_argument("--list", dest="list_suites", action="store_true", help="list the registered suites and exit")
    p.set_defaults(run=lambda args: run_eval(
        args.fixtures, args.suite, seed=args.seed, out=args.out, list_suites=args.list_suites))


def run_eval(
    fixtures: str | None, suite: str | None, *, seed: int = 0, out: str | None = None,
    list_suites: bool = False,
) -> int:
    """Run a registered suite over a fixture directory; the exit status (1 if the suite gates)."""
    from rubricator.store import file_store

    if list_suites:
        for spec in SUITES.values():
            print(f"{spec.name}: {spec.description}")
        return 0
    if not fixtures or not suite:
        raise ValueError(f"eval needs --fixtures DIR and --suite NAME (one of: {', '.join(SUITES)}).")
    if suite not in SUITES:
        raise ValueError(f'no suite "{suite}". The registered suites are: {", ".join(SUITES)}.')
    if not Path(fixtures).is_dir():
        raise ValueError(f"--fixtures {fixtures} is not a directory.")
    report = run_suite(
        load_fixtures(file_store(fixtures)), SUITES[suite].metrics, subject=expected_subject(), seed=seed)
    key = save_report(report, report_store(out))
    print(f"suite {suite}  seed {seed}  fixtures {len(report['perAnalysis'])}")
    for name, m in report["metrics"].items():
        mean = "n/a" if m["mean"] is None else f"{m['mean']:.3f}"
        interval = "" if m["interval"] is None else f"  [{m['interval'][0]:.3f}, {m['interval'][1]:.3f}]"
        print(f"  {name}: mean {mean}{interval}  n={m['n']} not-applicable={m['notApplicable']} errors={m['errors']}")
    print(f"report: {key}")
    failures = gate(suite, report)
    for failure in failures:
        print(f"GATE FAILED: {failure}", file=sys.stderr)
    return 1 if failures else 0
