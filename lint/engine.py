"""실행 엔진 — 대상 경로를 계층으로 나누고 선택된 규칙만 돌린다.

L0/L1/L2 규칙은 입력 형태가 달라서 호출도 다르지만, 결과는 같은 `LintReport` 로 모인다.
보고는 항상 전수로 한다(패턴 02 §3 원칙 3).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from .data import Dataset, load_dataset
from .models import Finding, LintReport, sha256_of
from .registry import RULE_INDEX, select
from .rules_l0 import RULE_CHECKS as L0_CHECKS
from .rules_l1 import RULE_CHECKS as L1_CHECKS, L1Config, SourceFile
from .rules_l2 import RULE_CHECKS as L2_CHECKS, L2Config
from .render import RenderDoc, load_render


class LintUsageError(RuntimeError):
    """대상이나 설정이 린터가 다룰 수 있는 형태가 아닐 때."""


TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".html", ".htm", ".j2", ".jinja", ".jinja2", ".css", ".svg", ".xml"}
DATA_SUFFIXES = {".csv", ".json"}


def detect_layer(path: str | Path) -> str:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return "L2"
    if suffix == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            raise LintUsageError(f"{path}: JSON 을 읽을 수 없습니다 ({exc})") from exc
        if isinstance(data, dict) and "pages" in data:
            return "L2"
        return "L0"
    if suffix in TEXT_SUFFIXES:
        return "L1"
    if suffix in DATA_SUFFIXES:
        return "L0"
    raise LintUsageError(f"{path}: 확장자로 계층을 알 수 없습니다 (.pdf/.json/.csv/.md/.txt/.html …)")


@dataclass
class RunConfig:
    only: list[str] | None = None
    skip: list[str] | None = None
    layers: list[str] | None = None
    l0_spec: dict | None = None
    l1: L1Config = field(default_factory=L1Config)
    l2: L2Config = field(default_factory=L2Config)


def _sort_key(finding: Finding) -> tuple:
    rule = RULE_INDEX[finding.rule_id]
    loc = finding.location
    return (
        rule.layer,
        rule.number,
        loc.page or 0,
        loc.line or 0,
        loc.offset if loc.offset is not None else 0,
        finding.location.excerpt,
        str(finding.measured),
    )


def run_l0(dataset: Dataset, report: LintReport, rules: Sequence[str]) -> None:
    for rule_id in rules:
        check = L0_CHECKS[rule_id]
        report.extend(check(dataset))


def run_l1(source: SourceFile, cfg: L1Config, report: LintReport, rules: Sequence[str]) -> None:
    for rule_id in rules:
        check = L1_CHECKS[rule_id]
        report.extend(check(source, cfg))


def run_l2(doc: RenderDoc, cfg: L2Config, report: LintReport, rules: Sequence[str], notes: list[str] | None = None) -> None:
    if not doc.pages:
        if notes is not None:
            notes.append(f"{doc.path}: 쪽이 없어 L2 규칙을 실행할 수 없습니다")
        return
    if not any(page.tables for page in doc.pages):
        if notes is not None:
            notes.append(
                f"{doc.path}: 표가 검출되지 않아 L2-03/L2-04 는 검사할 대상이 없습니다(통과가 아니다)"
            )
    for rule_id in rules:
        check = L2_CHECKS[rule_id]
        report.extend(check(doc, cfg))


def _read_spec(path: str | Path | None) -> dict:
    if not path:
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise LintUsageError(f"{path}: 스펙은 JSON 객체여야 합니다")
    return data


def lint_targets(targets: Sequence[str | Path], config: RunConfig | None = None, spec_path: str | Path | None = None) -> LintReport:
    config = config or RunConfig()
    spec = dict(_read_spec(spec_path))
    if config.l0_spec:
        spec.setdefault("l0", {}).update(config.l0_spec)

    planned: list[tuple[str, str]] = []
    for target in targets:
        path = Path(target)
        if not path.exists():
            raise LintUsageError(f"{path}: 파일이 없습니다")
        planned.append((str(path), detect_layer(path)))

    layers = {layer for _, layer in planned}
    if config.layers:
        requested = {layer.upper() for layer in config.layers}
        layers &= requested
        planned = [(p, l) for p, l in planned if l in requested]
        if not planned:
            raise LintUsageError("--layer 조건에 맞는 대상이 없습니다")

    chosen = select(config.only, config.skip, sorted(layers))
    if not chosen:
        raise LintUsageError("선택된 규칙이 없습니다 (--only/--skip/--layer 확인)")

    report = LintReport(rules_run=[rule.rule_id for rule in chosen])

    l1_cfg = config.l1
    l2_cfg = config.l2
    if "l1" in spec:
        l1_cfg = L1Config.from_dict({**_as_dict(config.l1), **spec["l1"]})
    if "l2" in spec:
        l2_cfg = L2Config.from_dict({**_as_dict(config.l2), **spec["l2"]})

    for path, layer in planned:
        raw = Path(path).read_bytes()
        report.add_target(path, layer, sha256_of(raw), size=len(raw))
        rule_ids = [rule.rule_id for rule in chosen if rule.layer == layer]

        if layer == "L0":
            data_spec = spec.get("l0")
            if isinstance(data_spec, list):
                raise LintUsageError("l0 스펙은 객체여야 합니다")
            dataset = load_dataset(path, data_spec)
            run_l0(dataset, report, rule_ids)
        elif layer == "L1":
            source = SourceFile(text=raw.decode("utf-8-sig", errors="replace"), path=path)
            run_l1(source, l1_cfg, report, rule_ids)
        else:
            try:
                doc = load_render(path)
            except Exception as exc:
                raise LintUsageError(
                    f"{path}: L2 대상을 읽을 수 없습니다 — {exc}. "
                    "PyMuPDF가 없다면 좌표 딕셔너리(JSON) 입력을 쓰세요."
                ) from exc
            run_l2(doc, l2_cfg, report, rule_ids, report.notes)

    report.findings.sort(key=_sort_key)
    return report


def _as_dict(cfg: object) -> dict:
    from dataclasses import asdict

    return {k: v for k, v in asdict(cfg).items() if v is not None}


# ---------------------------------------------------------------------------
# 라이브러리로 쓸 때의 짧은 진입점 (패턴 01의 Phase 4가 이걸 부른다)
# ---------------------------------------------------------------------------


def lint_text(text: str, path: str = "<text>", config: RunConfig | None = None, rules: Sequence[str] | None = None) -> LintReport:
    config = config or RunConfig()
    chosen = select(list(rules) if rules else None, config.skip, ["L1"])
    report = LintReport(rules_run=[rule.rule_id for rule in chosen])
    report.add_target(path, "L1", sha256_of(text.encode("utf-8")), size=len(text.encode("utf-8")))
    run_l1(SourceFile(text=text, path=path), config.l1, report, [r.rule_id for r in chosen])
    report.findings.sort(key=_sort_key)
    return report


def lint_dataset(dataset: Dataset, config: RunConfig | None = None, rules: Sequence[str] | None = None) -> LintReport:
    config = config or RunConfig()
    chosen = select(list(rules) if rules else None, config.skip, ["L0"])
    report = LintReport(rules_run=[rule.rule_id for rule in chosen])
    report.add_target(dataset.path or dataset.name, "L0", sha256_of(b""))
    run_l0(dataset, report, [r.rule_id for r in chosen])
    report.findings.sort(key=_sort_key)
    return report
