"""L0 — 데이터·정합성 규칙. 입력은 표(행 목록)이고, 기대값은 스펙에 있다.

모든 판정은 "몇 건"을 답으로 낸다(패턴 02 §3 원칙 3). 한 곳만 보고 "한 곳"이라
보고한 것이 사례의 실수였으므로, 규칙은 전수 순회하고 발견마다 위치와 측정값을 남긴다.
"""

from __future__ import annotations

from typing import Any, Callable

from .data import Dataset, as_ref_list, is_date_valid, parse_number, parse_quantity, truthy
from .models import Finding, Location, Severity

LAYER = "L0"


def _loc(ds: Dataset, index: int | None = None, field: str = "") -> Location:
    return Location(
        layer=LAYER,
        path=ds.path or ds.name,
        line=(index + 1) if index is not None else None,
        record=ds.label(index) if index is not None else "",
        region=field,
    )


def _sum_of(ds: Dataset, column: str) -> tuple[float, int, list[str]]:
    total = 0.0
    counted = 0
    bad: list[str] = []
    for i, row in enumerate(ds.rows):
        number = parse_number(row.get(column))
        if number is None:
            if row.get(column) not in (None, ""):
                bad.append(ds.label(i))
            continue
        total += number
        counted += 1
    return total, counted, bad


def check_totals(ds: Dataset) -> list[Finding]:
    """LINT-L0-01 수치 합계·소계 일치."""
    findings: list[Finding] = []
    tol = ds.spec.tolerance

    for column in ds.spec.sum_columns:
        if column not in ds.totals:
            continue
        declared = parse_number(ds.totals.get(column))
        if declared is None:
            findings.append(
                Finding(
                    "LINT-L0-01",
                    Severity.BLOCK,
                    f"총계 '{column}' 이 숫자가 아닙니다",
                    _loc(ds, field=column),
                    measured=ds.totals.get(column),
                    expected="숫자",
                )
            )
            continue
        total, counted, bad = _sum_of(ds, column)
        if bad:
            findings.append(
                Finding(
                    "LINT-L0-01",
                    Severity.BLOCK,
                    f"'{column}' 합계에서 숫자로 읽히지 않는 값이 있어 합계를 검산할 수 없습니다",
                    _loc(ds, field=column),
                    measured=bad,
                    expected="숫자 또는 빈 값",
                    evidence={"영향 행": len(bad)},
                )
            )
        if abs(total - declared) > tol:
            findings.append(
                Finding(
                    "LINT-L0-01",
                    Severity.BLOCK,
                    f"합계 불일치 — '{column}' 행 합계가 선언된 총계와 다릅니다",
                    _loc(ds, field=column),
                    measured=total,
                    expected=declared,
                    evidence={
                        "차이": round(total - declared, 6),
                        "합산 행": counted,
                    },
                )
            )

    for column, groups in ds.spec.group_totals.items():
        group_column = ds.spec.group_column
        if not group_column:
            raise ValueError("group_totals 를 쓰려면 group_column 이 필요합니다")
        for group, declared_raw in groups.items():
            declared = parse_number(declared_raw)
            if declared is None:
                continue
            total = 0.0
            counted = 0
            for row in ds.rows:
                if str(row.get(group_column)) != str(group):
                    continue
                number = parse_number(row.get(column))
                if number is None:
                    continue
                total += number
                counted += 1
            if abs(total - declared) > tol:
                findings.append(
                    Finding(
                        "LINT-L0-01",
                        Severity.BLOCK,
                        f"소계 불일치 — {group_column}={group} 의 '{column}' 소계가 다릅니다",
                        Location(layer=LAYER, path=ds.path or ds.name, region=f"{group_column}={group}"),
                        measured=total,
                        expected=declared,
                        evidence={"차이": round(total - declared, 6), "합산 행": counted},
                    )
                )
    return findings


def check_units(ds: Dataset) -> list[Finding]:
    """LINT-L0-02 단위·스케일 일관성."""
    findings: list[Finding] = []
    for column, rule in ds.spec.units.items():
        converted_total = 0.0
        converted_rows = 0
        for i, row in enumerate(ds.rows):
            raw = row.get(column)
            if raw in (None, ""):
                continue
            parsed = parse_quantity(raw)
            if parsed is None:
                findings.append(
                    Finding(
                        "LINT-L0-02",
                        Severity.BLOCK,
                        f"'{column}' 값을 값+단위로 읽을 수 없습니다",
                        _loc(ds, i, column),
                        measured=raw,
                        expected="숫자 또는 {value, unit}",
                    )
                )
                continue
            value, unit = parsed
            if rule.allow and unit not in rule.allow:
                findings.append(
                    Finding(
                        "LINT-L0-02",
                        Severity.BLOCK,
                        f"허용되지 않은 단위 — '{column}' 에 '{unit or '(단위 없음)'}'",
                        _loc(ds, i, column),
                        measured=unit or "(단위 없음)",
                        expected=list(rule.allow),
                    )
                )
                continue
            if rule.canonical:
                converted_total += rule.to_canonical(value, unit)
                converted_rows += 1

        if rule.canonical and column in ds.totals:
            declared = parse_number(ds.totals.get(column))
            if declared is not None and abs(converted_total - declared) > ds.spec.tolerance:
                findings.append(
                    Finding(
                        "LINT-L0-02",
                        Severity.BLOCK,
                        f"단위 환산 검산 실패 — '{column}' 을 {rule.canonical} 로 환산한 합이 총계와 다릅니다",
                        _loc(ds, field=column),
                        measured=converted_total,
                        expected=declared,
                        evidence={
                            "정규 단위": rule.canonical,
                            "차이": round(converted_total - declared, 6),
                            "환산 행": converted_rows,
                        },
                    )
                )
    return findings


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def check_keys(ds: Dataset) -> list[Finding]:
    """LINT-L0-03 키 중복·누락 (항목 번호 연속성 포함)."""
    findings: list[Finding] = []
    spec = ds.spec

    for column in spec.required:
        if column not in ds.columns:
            findings.append(
                Finding(
                    "LINT-L0-03",
                    Severity.BLOCK,
                    f"필수 필드 '{column}' 열이 없습니다",
                    _loc(ds, field=column),
                    measured=list(ds.columns),
                    expected=column,
                )
            )
            continue
        for i, row in enumerate(ds.rows):
            if _is_blank(row.get(column)):
                findings.append(
                    Finding(
                        "LINT-L0-03",
                        Severity.BLOCK,
                        f"필수 필드 '{column}' 이 비어 있습니다",
                        _loc(ds, i, column),
                        measured=row.get(column),
                        expected="값",
                    )
                )

    for combo in spec.unique:
        if any(column not in ds.columns for column in combo):
            continue
        seen: dict[tuple, list[int]] = {}
        for i, row in enumerate(ds.rows):
            key = tuple(str(row.get(column)) for column in combo)
            seen.setdefault(key, []).append(i)
        for key, indexes in seen.items():
            if len(indexes) > 1:
                findings.append(
                    Finding(
                        "LINT-L0-03",
                        Severity.BLOCK,
                        f"유일 키 중복 — {', '.join(combo)}={key if len(key) > 1 else key[0]} 가 {len(indexes)}회",
                        _loc(ds, indexes[1], "/".join(combo)),
                        measured=len(indexes),
                        expected=1,
                        evidence={"행": [ds.label(i) for i in indexes]},
                    )
                )

    number_col = spec.number_col
    if number_col and number_col in ds.columns:
        numbers: list[int | None] = []
        for i, row in enumerate(ds.rows):
            raw = row.get(number_col)
            number = parse_number(raw)
            if number is None or number != int(number):
                findings.append(
                    Finding(
                        "LINT-L0-03",
                        Severity.BLOCK,
                        f"항목 번호가 정수가 아닙니다 ('{number_col}')",
                        _loc(ds, i, number_col),
                        measured=raw,
                        expected="정수",
                    )
                )
                numbers.append(None)
                continue
            numbers.append(int(number))
        present = sorted(n for n in numbers if n is not None)
        expected_numbers = list(range(spec.number_start, spec.number_start + len(ds.rows)))
        missing = [n for n in expected_numbers if n not in present]
        if missing:
            findings.append(
                Finding(
                    "LINT-L0-03",
                    Severity.BLOCK,
                    f"항목 번호 누락 — {len(missing)}개 번호가 비어 있습니다",
                    _loc(ds, field=number_col),
                    measured=missing,
                    expected=f"{spec.number_start}~{expected_numbers[-1]} 연속",
                    evidence={"행 수": len(ds.rows)},
                )
            )
        duplicated = sorted({n for n in present if present.count(n) > 1})
        if duplicated:
            findings.append(
                Finding(
                    "LINT-L0-03",
                    Severity.BLOCK,
                    f"항목 번호 중복 — {len(duplicated)}개 번호가 반복됩니다",
                    _loc(ds, field=number_col),
                    measured=duplicated,
                    expected="각 번호 1회",
                )
            )
    return findings


def check_domain(ds: Dataset) -> list[Finding]:
    """LINT-L0-04 범위·도메인."""
    findings: list[Finding] = []
    spec = ds.spec

    for column, (low, high) in spec.ranges.items():
        for i, row in enumerate(ds.rows):
            raw = row.get(column)
            if raw in (None, ""):
                continue
            number = parse_number(raw)
            if number is None:
                findings.append(
                    Finding(
                        "LINT-L0-04",
                        Severity.BLOCK,
                        f"범위 검사 대상 '{column}' 이 숫자가 아닙니다",
                        _loc(ds, i, column),
                        measured=raw,
                        expected=f"{low:g}~{high:g}",
                    )
                )
                continue
            if not (low <= number <= high):
                findings.append(
                    Finding(
                        "LINT-L0-04",
                        Severity.BLOCK,
                        f"범위 밖 값 — '{column}' 이 허용 범위를 벗어났습니다",
                        _loc(ds, i, column),
                        measured=number,
                        expected=f"{low:g}~{high:g}",
                    )
                )

    for column, allowed in spec.enums.items():
        for i, row in enumerate(ds.rows):
            raw = row.get(column)
            if raw in (None, ""):
                continue
            if str(raw) not in allowed:
                findings.append(
                    Finding(
                        "LINT-L0-04",
                        Severity.BLOCK,
                        f"열거값 밖의 값 — '{column}'",
                        _loc(ds, i, column),
                        measured=raw,
                        expected=list(allowed),
                    )
                )

    for column, fmt in spec.dates.items():
        for i, row in enumerate(ds.rows):
            raw = row.get(column)
            if raw in (None, ""):
                continue
            if not is_date_valid(str(raw).strip(), fmt):
                findings.append(
                    Finding(
                        "LINT-L0-04",
                        Severity.BLOCK,
                        f"날짜 형식·실재성 오류 — '{column}' ({fmt})",
                        _loc(ds, i, column),
                        measured=raw,
                        expected=f"fmt={fmt}",
                    )
                )
    return findings


def check_verdicts(ds: Dataset) -> list[Finding]:
    """LINT-L0-05 판정–정답 일관성."""
    findings: list[Finding] = []
    spec = ds.spec
    verdict_col, correct_col = spec.verdict_col, spec.correct_col
    if not verdict_col or verdict_col not in ds.columns:
        return findings

    positive = set(spec.positive_verdicts)
    flipped_a: list[str] = []
    flipped_b: list[str] = []
    missing_verdict: list[str] = []
    positives = 0
    correct_count = 0

    for i, row in enumerate(ds.rows):
        verdict = row.get(verdict_col)
        if _is_blank(verdict):
            missing_verdict.append(ds.label(i))
            continue
        is_positive = str(verdict).strip() in positive
        if is_positive:
            positives += 1
        if correct_col and correct_col in ds.columns:
            is_correct = truthy(row.get(correct_col))
            if is_correct:
                correct_count += 1
            if is_positive != is_correct:
                findings.append(
                    Finding(
                        "LINT-L0-05",
                        Severity.BLOCK,
                        "판정과 정답 표기가 어긋납니다",
                        _loc(ds, i, verdict_col),
                        measured=f"판정 {verdict} / {correct_col}={row.get(correct_col)}",
                        expected="긍정 판정 ↔ 정답 참",
                        evidence={"정답": row.get(spec.answer_col) if spec.answer_col else None},
                    )
                )
                (flipped_a if is_positive else flipped_b).append(ds.label(i))

    if missing_verdict:
        findings.append(
            Finding(
                "LINT-L0-05",
                Severity.BLOCK,
                f"판정이 붙지 않은 항목 {len(missing_verdict)}건 — 판정 붙은 항목 = 전체여야 합니다",
                _loc(ds, field=verdict_col),
                measured=len(missing_verdict),
                expected=len(ds.rows),
                evidence={"항목": missing_verdict[:10]},
            )
        )

    if correct_col and correct_col in ds.columns:
        if positives != correct_count:
            findings.append(
                Finding(
                    "LINT-L0-05",
                    Severity.BLOCK,
                    "긍정 판정 수와 정답 수가 다릅니다",
                    _loc(ds, field=verdict_col),
                    measured={"긍정 판정": positives, "정답": correct_count},
                    expected="두 수가 같음",
                    evidence={
                        "긍정인데 오답": flipped_a[:10],
                        "부정인데 정답": flipped_b[:10],
                    },
                )
            )
    return findings


def check_refs(ds: Dataset) -> list[Finding]:
    """LINT-L0-06 상호 참조 무결성."""
    findings: list[Finding] = []
    for column, target_name in ds.spec.refs.items():
        if column not in ds.columns:
            continue
        known = set(str(x) for x in ds.spec.targets.get(target_name, ()))
        if not known:
            findings.append(
                Finding(
                    "LINT-L0-06",
                    Severity.BLOCK,
                    f"참조 대상 '{target_name}' 의 id 집합이 스펙에 없어 무결성을 검사할 수 없습니다",
                    _loc(ds, field=column),
                    measured=target_name,
                    expected="targets 스펙",
                )
            )
            continue
        for i, row in enumerate(ds.rows):
            for ref in as_ref_list(row.get(column)):
                if ref not in known:
                    findings.append(
                        Finding(
                            "LINT-L0-06",
                            Severity.BLOCK,
                            f"끊긴 참조 — '{target_name}' 에 '{ref}' 가 없습니다",
                            _loc(ds, i, column),
                            measured=ref,
                            expected=f"{target_name} id",
                            evidence={"대상 수": len(known)},
                        )
                    )
    return findings


RULE_CHECKS: dict[str, Callable[[Dataset], list[Finding]]] = {
    "LINT-L0-01": check_totals,
    "LINT-L0-02": check_units,
    "LINT-L0-03": check_keys,
    "LINT-L0-04": check_domain,
    "LINT-L0-05": check_verdicts,
    "LINT-L0-06": check_refs,
}
