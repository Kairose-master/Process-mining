"""패턴 02의 규칙 카탈로그를 실행 코드로 옮긴 것.

라이브러리로 쓸 때:

    from lint import lint_text, lint_targets, RunConfig

    report = lint_text(open("body.md").read(), "body.md")
    if not report.passed():
        for finding in report.blocks:
            print(finding.rule_id, finding.location.describe(), finding.message, finding.measured)

CLI로 쓸 때: `python3 -m lint <파일>`
"""

from __future__ import annotations

from .data import Dataset, LintSpec, load_dataset
from .engine import LintUsageError, RunConfig, detect_layer, lint_dataset, lint_targets, lint_text
from .models import Finding, LintReport, Location, Severity, render_json, render_markdown, render_text
from .registry import IMPLEMENTED_RULE_COUNT, RULES, Rule, rules_by_layer, select
from .rules_l1 import L1Config
from .rules_l2 import L2Config

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "Dataset",
    "Finding",
    "IMPLEMENTED_RULE_COUNT",
    "L1Config",
    "L2Config",
    "LintReport",
    "LintSpec",
    "LintUsageError",
    "Location",
    "RULES",
    "Rule",
    "RunConfig",
    "Severity",
    "detect_layer",
    "lint_dataset",
    "lint_targets",
    "lint_text",
    "load_dataset",
    "render_json",
    "render_markdown",
    "render_text",
    "rules_by_layer",
    "select",
]
