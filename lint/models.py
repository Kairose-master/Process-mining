"""패턴 02의 판정 자료구조 — 위치, 발견, 보고서, 리포터.

설계 원칙(패턴 02 §3, §6):
  * 출력은 "위반"이 아니라 **판정 + 근거**다. 규칙 ID / 위치 / 측정값 / 기대값을 함께 낸다.
  * 등급은 BLOCK(오류) 과 WARN(경고) 둘뿐이다.
  * 보고서는 대상 파일의 sha256 에 묶인다(패턴 02 §3 원칙 5). 해시가 바뀌면 이전 결과는 무효다.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, Sequence


class Severity(str, Enum):
    """차단 등급. 셋 이상으로 나누지 않는다(패턴 02 §3 원칙 2)."""

    BLOCK = "block"
    WARN = "warn"

    @property
    def ko(self) -> str:
        return "오류" if self is Severity.BLOCK else "경고"

    @classmethod
    def parse(cls, value: "Severity | str") -> "Severity":
        if isinstance(value, cls):
            return value
        table = {
            "block": cls.BLOCK,
            "error": cls.BLOCK,
            "fail": cls.BLOCK,
            "오류": cls.BLOCK,
            "차단": cls.BLOCK,
            "warn": cls.WARN,
            "warning": cls.WARN,
            "경고": cls.WARN,
        }
        key = str(value).strip().lower()
        if key not in table:
            raise ValueError(f"알 수 없는 등급: {value!r} (block|warn)")
        return table[key]


def format_value(value: Any, *, max_len: int = 120) -> str:
    """측정값·기대값을 한 줄로. 목록은 쉼표, 문자열은 따옴표 유지."""
    if value is None:
        return "—"
    if isinstance(value, float):
        text = f"{value:,.3f}".rstrip("0").rstrip(".")
    elif isinstance(value, int):
        text = f"{value:,}"
    elif isinstance(value, (list, tuple)):
        text = ", ".join(format_value(v, max_len=max_len) for v in value) or "—"
    elif isinstance(value, dict):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    else:
        text = str(value)
    if len(text) > max_len:
        text = text[: max_len - 1] + "…"
    return text


@dataclass(frozen=True)
class Location:
    """발견 지점. 계층마다 채울 수 있는 필드가 다르다.

    L0: path / record / line(=행 번호)
    L1: path / line / column / offset / end_offset / excerpt
    L2: path / page / region / bbox / excerpt
    """

    layer: str = ""
    path: str = ""
    page: int | None = None
    line: int | None = None
    column: int | None = None
    offset: int | None = None
    end_offset: int | None = None
    record: str = ""
    region: str = ""
    bbox: tuple[float, float, float, float] | None = None
    excerpt: str = ""

    def describe(self) -> str:
        parts: list[str] = []
        if self.path:
            parts.append(self.path)
        if self.page is not None:
            parts.append(f"p.{self.page}")
        if self.line is not None:
            parts.append(f"L{self.line}")
        if self.column is not None:
            parts.append(f"C{self.column}")
        if self.offset is not None:
            if self.end_offset is not None and self.end_offset != self.offset:
                parts.append(f"chars {self.offset}–{self.end_offset}")
            else:
                parts.append(f"char {self.offset}")
        if self.record:
            parts.append(f"항목 {self.record}")
        if self.region:
            parts.append(f"영역 {self.region}")
        if self.bbox is not None:
            parts.append("bbox " + ",".join(f"{v:.1f}" for v in self.bbox))
        return " · ".join(parts) if parts else "(위치 미상)"

    def to_dict(self) -> dict:
        return {
            "layer": self.layer,
            "path": self.path,
            "page": self.page,
            "line": self.line,
            "column": self.column,
            "offset": self.offset,
            "end_offset": self.end_offset,
            "record": self.record,
            "region": self.region,
            "bbox": list(self.bbox) if self.bbox is not None else None,
            "excerpt": self.excerpt,
        }


@dataclass
class Finding:
    """규칙 하나가 낸 판정 하나."""

    rule_id: str
    severity: Severity
    message: str
    location: Location = field(default_factory=Location)
    measured: Any = None
    expected: Any = None
    evidence: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.severity = Severity.parse(self.severity)

    def to_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity.value,
            "message": self.message,
            "location": self.location.to_dict(),
            "measured": self.measured,
            "expected": self.expected,
            "evidence": self.evidence,
        }

    def detail_line(self) -> str:
        bits = []
        if self.measured is not None:
            bits.append(f"측정 {format_value(self.measured)}")
        if self.expected is not None:
            bits.append(f"기대 {format_value(self.expected)}")
        for key, value in self.evidence.items():
            if value is None or value == "":
                continue
            bits.append(f"{key} {format_value(value)}")
        return " · ".join(bits)


class LintReport:
    """한 번의 실행 결과. 대상 해시에 묶인다."""

    def __init__(self, rules_run: Sequence[str] | None = None) -> None:
        self.targets: list[dict] = []
        self.findings: list[Finding] = []
        self.rules_run: list[str] = list(rules_run or [])
        self.notes: list[str] = []

    # -- 채우기 ---------------------------------------------------------
    def add_target(
        self,
        path: str,
        layer: str,
        sha256: str,
        size: int | None = None,
        extra: dict | None = None,
    ) -> None:
        entry = {"path": path, "layer": layer, "sha256": sha256}
        if size is not None:
            entry["bytes"] = size
        if extra:
            entry.update(extra)
        self.targets.append(entry)

    def add(self, finding: Finding) -> None:
        rule = None
        try:
            from .registry import RULE_INDEX

            rule = RULE_INDEX.get(finding.rule_id)
        except Exception:  # registry 없이 단독 사용하는 경우
            rule = None
        if rule is None:
            raise ValueError(f"등록되지 않은 규칙 ID: {finding.rule_id}")
        if rule.severity is not finding.severity:
            raise ValueError(
                f"{finding.rule_id} 의 등급은 {rule.severity.value} 이어야 합니다 "
                f"(받은 값: {finding.severity.value})"
            )
        self.findings.append(finding)

    def extend(self, findings: Iterable[Finding]) -> None:
        for finding in findings:
            self.add(finding)

    def note(self, text: str) -> None:
        self.notes.append(text)

    # -- 집계 -----------------------------------------------------------
    @property
    def blocks(self) -> list[Finding]:
        return [f for f in self.findings if f.severity is Severity.BLOCK]

    @property
    def warns(self) -> list[Finding]:
        return [f for f in self.findings if f.severity is Severity.WARN]

    def counts(self) -> dict:
        by_rule: dict[str, int] = {}
        for finding in self.findings:
            by_rule[finding.rule_id] = by_rule.get(finding.rule_id, 0) + 1
        return {
            "block": len(self.blocks),
            "warn": len(self.warns),
            "total": len(self.findings),
            "by_rule": by_rule,
            "rules_run": len(self.rules_run),
            "rules_violated": len(by_rule),
            "targets": len(self.targets),
        }

    def passed(self, fail_on: Severity | str = Severity.BLOCK) -> bool:
        fail_on = Severity.parse(fail_on)
        if fail_on is Severity.WARN:
            return not self.findings
        return not self.blocks

    def run_id(self) -> str:
        """대상 해시 + 판정의 해시. 같은 입력이면 같은 ID (재현성)."""
        payload = json.dumps(
            {
                "targets": sorted(
                    (t["path"], t["layer"], t["sha256"]) for t in self.targets
                ),
                "findings": sorted(
                    (
                        f.rule_id,
                        f.severity.value,
                        f.location.describe(),
                        f.message,
                    )
                    for f in self.findings
                ),
                "rules_run": sorted(self.rules_run),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict:
        counts = self.counts()
        return {
            "schema": "process-mining-lint/1",
            "run_id": self.run_id(),
            "targets": self.targets,
            "rules_run": list(self.rules_run),
            "counts": counts,
            "findings": [f.to_dict() for f in self.findings],
            "notes": list(self.notes),
        }


# ---------------------------------------------------------------------------
# 리포터
# ---------------------------------------------------------------------------


def render_json(report: LintReport, indent: int = 2) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=indent)


def render_text(report: LintReport, *, color: bool = False) -> str:
    counts = report.counts()
    lines: list[str] = []
    lines.append("결정론적 린터 (패턴 02) — L0 데이터 / L1 소스 / L2 렌더 좌표")
    lines.append(
        f"대상 {counts['targets']}개 · 실행 규칙 {counts['rules_run']}개 · "
        f"실행 ID {report.run_id()}"
    )
    for target in report.targets:
        lines.append(
            f"  [{target['layer']}] {target['path']} "
            f"sha256:{target['sha256'][:12]}"
            + (f" ({target['bytes']:,}B)" if target.get("bytes") is not None else "")
        )
    if report.notes:
        for note in report.notes:
            lines.append(f"  참고: {note}")

    if not report.findings:
        lines.append("")
        lines.append("발견 0건")
    else:
        lines.append("")
        lines.append(f"발견 {counts['total']}건 (오류 {counts['block']} / 경고 {counts['warn']})")
        for finding in report.findings:
            lines.append(
                f"{finding.severity.ko:<2} {finding.rule_id}  "
                f"{finding.location.describe()} — {finding.message}"
            )
            detail = finding.detail_line()
            if detail:
                lines.append(f"      {detail}")

    lines.append("")
    lines.append(
        f"요약: 오류 {counts['block']}건 · 경고 {counts['warn']}건 · "
        f"위반 규칙 {counts['rules_violated']}개 / 실행 규칙 {counts['rules_run']}개"
    )
    if counts["block"]:
        lines.append(f"판정: 실패 — 규칙이 잡은 결함 {counts['block']}건 (오류)")
    elif counts["warn"]:
        lines.append(
            "판정: 통과(경고 있음) — 경고는 처리 기록(수정/수용+이유)을 남긴다"
        )
    else:
        lines.append(
            "판정: 통과 — 규칙이 잡을 수 있는 결함 없음 (사람 검수 면제가 아니다)"
        )
    lines.append("한계: 시각·의미 판정(L3)은 이 도구가 하지 않는다. 통과는 '규칙 밖 결함 없음'이 아니다.")
    return "\n".join(lines)


def render_markdown(report: LintReport) -> str:
    counts = report.counts()
    out: list[str] = []
    out.append("## 결정론적 린터 결과 (패턴 02)")
    out.append("")
    out.append(
        f"- 실행 ID: `{report.run_id()}`\n"
        f"- 대상: {counts['targets']}개 · 실행 규칙: {counts['rules_run']}개\n"
        f"- 판정: {'실패' if counts['block'] else '통과'}"
        f" (오류 {counts['block']} · 경고 {counts['warn']})"
    )
    out.append("")
    if report.targets:
        out.append("| 계층 | 대상 | sha256 |")
        out.append("| --- | --- | --- |")
        for target in report.targets:
            out.append(
                f"| {target['layer']} | `{target['path']}` | `{target['sha256'][:12]}` |"
            )
        out.append("")
    if report.findings:
        out.append("| 등급 | 규칙 | 위치 | 판정 | 측정 | 기대 |")
        out.append("| --- | --- | --- | --- | --- | --- |")
        for finding in report.findings:
            out.append(
                "| {sev} | `{rule}` | {loc} | {msg} | {measured} | {expected} |".format(
                    sev=finding.severity.ko,
                    rule=finding.rule_id,
                    loc=finding.location.describe().replace("|", "/"),
                    msg=finding.message.replace("|", "/"),
                    measured=format_value(finding.measured).replace("|", "/"),
                    expected=format_value(finding.expected).replace("|", "/"),
                )
            )
    else:
        out.append("발견 0건 — 규칙이 잡을 수 있는 결함 없음 (사람 검수 면제가 아니다).")
    if report.notes:
        out.append("")
        out.append("참고:")
        for note in report.notes:
            out.append(f"- {note}")
    return "\n".join(out)


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
