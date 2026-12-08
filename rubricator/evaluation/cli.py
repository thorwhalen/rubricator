"""``rubricator eval``: the evaluation suites from the command line (#148).

Registered under the ``rubricator.commands`` entry-point group rather than
imported by :mod:`rubricator.cli`: the evaluation harness is one of the two
runtimes allowed to reach a model (ADR-0019), so the CLI, which the determinism
boundary scans like the connector, must not import it. This verb itself calls no
model: by default it replays each fixture's expected analysis
(:func:`expected_subject`), the CI tier and the harness's self-test. A
model-driven subject is the agent runtime's, named with ``--subject module:attr``
(a :class:`Subject`, or a function of no arguments returning one).
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

from rubricator.evaluation.harness import Subject, expected_subject, load_fixtures, report_store, run_suite, save_report
from rubricator.evaluation.suites import SUITES, gate

__all__ = ["load_subject", "register", "run_eval"]

#: What an arm report prints, in order.
_ARM_NUMBERS = (
    "stability", "discrimination", "blank_rate_where_evidence", "evidence_availability", "position_consistency",
)


def load_subject(ref: str) -> Subject:
    """The :class:`Subject` ``ref`` (``module:attr``) names, calling it first if it is a factory."""
    module_name, colon, attr = ref.partition(":")
    if not (module_name and colon and attr):
        raise ValueError(f'--subject "{ref}" is not of the form module:attr.')
    try:
        found = getattr(importlib.import_module(module_name), attr)
    except (ImportError, AttributeError) as exc:
        raise ValueError(f'--subject "{ref}" cannot be loaded: {exc}') from exc
    if not isinstance(found, Subject) and callable(found):
        found = found()
    if not isinstance(found, Subject):
        raise ValueError(f'--subject "{ref}" is not a Subject (it gave a {type(found).__name__}).')
    return found


def register(subparsers) -> None:
    """Add the ``eval`` subcommand to the CLI's subparsers."""
    p = subparsers.add_parser(
        "eval", help="run a registered evaluation suite over a fixture directory (exit 1 if its gate fails)")
    p.add_argument("--fixtures", default=None, help="directory with one folder per fixture (ADR-0008)")
    p.add_argument("--suite", default=None, help="a registered suite name (see --list)")
    p.add_argument("--seed", type=int, default=0, help="seed for the bootstrap (default: 0)")
    p.add_argument("--out", default=None, help="where reports are kept (default: the user-data evaluations folder)")
    p.add_argument("--subject", default=None, help="module:attr of the Subject to evaluate (default: replay the expected analyses)")
    p.add_argument("--list", dest="list_suites", action="store_true", help="list the registered suites and exit")
    p.set_defaults(run=lambda args: run_eval(
        args.fixtures, args.suite, seed=args.seed, out=args.out, list_suites=args.list_suites,
        subject=args.subject))


def run_eval(
    fixtures: str | None, suite: str | None, *, seed: int = 0, out: str | None = None,
    list_suites: bool = False, subject: str | None = None,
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
    spec = SUITES[suite]
    if spec.needs_subject and not subject:
        raise ValueError(f'suite "{suite}" needs --subject module:attr: replaying the expected analyses passes it by construction.')
    chosen = load_subject(subject) if subject else expected_subject()
    loaded = load_fixtures(file_store(fixtures))
    if spec.run:
        report = spec.run(loaded, chosen, seed=seed)
    else:
        report = run_suite(loaded, spec.metrics, subject=chosen, seed=seed)
    key = save_report(report, report_store(out))
    count = len(report.get("perAnalysis", report.get("fixtures", ())))
    print(f"suite {suite}  seed {seed}  fixtures {count}")
    for name, m in report.get("metrics", {}).items():
        mean = "n/a" if m["mean"] is None else f"{m['mean']:.3f}"
        interval = "" if m["interval"] is None else f"  [{m['interval'][0]:.3f}, {m['interval'][1]:.3f}]"
        print(f"  {name}: mean {mean}{interval}  n={m['n']} not-applicable={m['notApplicable']} errors={m['errors']}")
    if spec.run:
        for name in _ARM_NUMBERS:
            value = report.get(name)
            print(f"  {name}: {'n/a' if value is None else f'{value:.3f}'}")
    print(f"report: {key}")
    failures = gate(suite, report)
    for failure in failures:
        print(f"GATE FAILED: {failure}", file=sys.stderr)
    return 1 if failures else 0
