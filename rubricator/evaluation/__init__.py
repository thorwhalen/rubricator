"""The evaluation suite of ADR-0008: the harness here, the checks as they land (#88-#94).

See :mod:`rubricator.evaluation.harness` for the runner and what a report records.
"""

from rubricator.evaluation.adherence import ADHERENCE_SUITE, DEFERRAL_ADHERENCE, INVENTED_CRITERIA
from rubricator.evaluation.discrimination import DISCRIMINATION_SUITE, confidence_report, gate_failures
from rubricator.evaluation.counter_probe import lexical_counter_probe
from rubricator.evaluation.citations import (
    CITATION_CEILINGS, CITATION_TIER1, DEFAULT_K, REGRESSION_TOLERANCE, Checker, CounterProbe, citation_gate, citation_regressions, citation_suite,
    SOURCE_TYPE_ACCURACY, counter_evidence_metric, is_report_only, tier2_metrics,
)
from rubricator.evaluation.counter_metrics import (
    ALWAYS_BLANK, ALWAYS_THREE, DEGENERATE_SUBJECTS, baseline_verdicts, counter_metric_failures, paradox_audit, run_arm,
    swap_fixture,
)
from rubricator.evaluation.wholerun import WHOLE_RUN_SUITE, ScriptedUser, run_whole, wholerun_subject
from rubricator.evaluation.suites import SUITES, SuiteSpec, gate
from rubricator.evaluation.proper_scoring import ALLOWED_CERTAINTY, certainty_report, graded_certainty
from rubricator.evaluation.harness import (
    HARNESS_VERSION,
    MIN_ANALYSES_FOR_INTERVAL,
    Fixture,
    Metric,
    Subject,
    expected_subject,
    load_fixtures,
    report_store,
    run_key,
    run_suite,
    save_report,
    version_inputs,
)

__all__ = [
    "CITATION_CEILINGS", "CITATION_TIER1", "DEFAULT_K", "REGRESSION_TOLERANCE", "is_report_only", "Checker", "CounterProbe", "citation_gate", "citation_regressions",
    "citation_suite", "counter_evidence_metric", "lexical_counter_probe", "tier2_metrics", "SOURCE_TYPE_ACCURACY",
    "ALWAYS_BLANK", "ALWAYS_THREE", "DEGENERATE_SUBJECTS", "baseline_verdicts", "counter_metric_failures",
    "paradox_audit", "run_arm", "swap_fixture",
    "WHOLE_RUN_SUITE", "ScriptedUser", "run_whole", "wholerun_subject",
    "SUITES", "SuiteSpec", "gate",
    "DISCRIMINATION_SUITE", "confidence_report", "gate_failures",
    "ALLOWED_CERTAINTY", "certainty_report", "graded_certainty",
    "ADHERENCE_SUITE", "DEFERRAL_ADHERENCE", "INVENTED_CRITERIA",
    "HARNESS_VERSION", "MIN_ANALYSES_FOR_INTERVAL", "Fixture", "Metric", "Subject", "expected_subject", "load_fixtures",
    "report_store", "run_key", "run_suite", "save_report", "version_inputs",
]
