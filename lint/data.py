"""L0 대상 읽기 — 표(CSV)와 JSON 문서, 그리고 검사 스펙.

L0 규칙은 "입력이 이미 문자와 숫자"인 계층이라 표준 형태 하나로 정규화해 두면
규칙이 짧아진다. 스펙(`lint` 키)으로 필드 이름을 바꿀 수 있게 한 이유는 대상마다
열 이름이 다르기 때문이다. 스펙에 없는 키를 쓰면 조용히 무시하지 않고 오류로 낸다.
"""

from __future__ import annotations

import csv
import datetime as _dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

_NUM_RE = re.compile(r"^\s*(-?\d[\d,]*(?:\.\d+)?)\s*([^\d\s,]*)\s*$")


def parse_number(value: Any) -> float | None:
    """'1,200', '1200원', 1200, '3.5' 같은 값을 숫자로. 숫자가 아니면 None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    match = _NUM_RE.match(text)
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def parse_quantity(value: Any) -> tuple[float, str] | None:
    """(값, 단위) — 단위가 없으면 빈 문자열."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, dict):
        number = parse_number(value.get("value"))
        if number is None:
            return None
        return number, str(value.get("unit") or "")
    if isinstance(value, (int, float)):
        return float(value), ""
    text = str(value).strip()
    match = _NUM_RE.match(text)
    if not match:
        return None
    return float(match.group(1).replace(",", "")), match.group(2)


@dataclass
class UnitRule:
    allow: tuple[str, ...]
    canonical: str = ""
    scale: dict[str, float] = field(default_factory=dict)

    def to_canonical(self, value: float, unit: str) -> float:
        if unit == self.canonical or not unit:
            return value
        return value * self.scale.get(unit, 1.0)


_DATE_FORMATS = {
    "iso": ("%Y-%m-%d", re.compile(r"^\d{4}-\d{2}-\d{2}$")),
    "iso_datetime": ("%Y-%m-%dT%H:%M:%S", re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?$")),
    "kr": ("%Y.%m.%d", re.compile(r"^\d{4}\.\d{2}\.\d{2}\.$")),
    "compact": ("%Y%m%d", re.compile(r"^\d{8}$")),
}


@dataclass
class LintSpec:
    """검사 스펙. 대상마다 열 이름이 달라도 같은 규칙을 돌리기 위한 것."""

    key: str = "id"
    required: tuple[str, ...] = ("id",)
    unique: tuple[tuple[str, ...], ...] = (("id",),)
    number_col: str | None = None
    number_start: int = 1
    enums: dict[str, tuple[str, ...]] = field(default_factory=dict)
    ranges: dict[str, tuple[float, float]] = field(default_factory=dict)
    dates: dict[str, str] = field(default_factory=dict)
    units: dict[str, UnitRule] = field(default_factory=dict)
    sum_columns: tuple[str, ...] = ()
    group_column: str | None = None
    group_totals: dict[str, dict[str, float]] = field(default_factory=dict)
    answer_col: str | None = "answer"
    verdict_col: str | None = "verdict"
    positive_verdicts: tuple[str, ...] = ("적합", "정답", "O", "true", "True")
    correct_col: str | None = "is_correct"
    refs: dict[str, str] = field(default_factory=dict)
    targets: dict[str, tuple[str, ...]] = field(default_factory=dict)
    tolerance: float = 1e-6

    _KNOWN = (
        "key",
        "required",
        "unique",
        "number_col",
        "number_start",
        "enums",
        "ranges",
        "dates",
        "units",
        "sum_columns",
        "group_column",
        "group_totals",
        "answer_col",
        "verdict_col",
        "positive_verdicts",
        "correct_col",
        "refs",
        "targets",
        "tolerance",
    )

    @classmethod
    def from_dict(cls, data: dict | None) -> "LintSpec":
        if not data:
            return cls()
        unknown = set(data) - set(cls._KNOWN)
        if unknown:
            raise ValueError(
                "스펙에 없는 키: " + ", ".join(sorted(unknown)) + " (허용: " + ", ".join(cls._KNOWN) + ")"
            )
        spec = cls()
        if "key" in data:
            spec.key = str(data["key"])
        if "required" in data:
            spec.required = tuple(str(x) for x in data["required"])
        if "unique" in data:
            spec.unique = tuple(tuple(str(c) for c in combo) for combo in data["unique"])
        if "number_col" in data:
            spec.number_col = data["number_col"]
        if "number_start" in data:
            spec.number_start = int(data["number_start"])
        for name in ("enums", "ranges", "dates", "refs", "targets"):
            if name in data:
                setattr(spec, name, dict(data[name]))
        spec.enums = {k: tuple(v) for k, v in spec.enums.items()}
        spec.ranges = {k: (float(v[0]), float(v[1])) for k, v in spec.ranges.items()}
        spec.targets = {k: tuple(str(x) for x in v) for k, v in spec.targets.items()}
        if "units" in data:
            spec.units = {
                col: UnitRule(
                    allow=tuple(str(u) for u in cfg.get("allow", ())),
                    canonical=str(cfg.get("canonical", "")),
                    scale={str(k): float(v) for k, v in (cfg.get("scale") or {}).items()},
                )
                for col, cfg in data["units"].items()
            }
        if "sum_columns" in data:
            spec.sum_columns = tuple(str(c) for c in data["sum_columns"])
        if "group_column" in data:
            spec.group_column = data["group_column"]
        if "group_totals" in data:
            spec.group_totals = {
                col: {str(k): float(v) for k, v in groups.items()}
                for col, groups in data["group_totals"].items()
            }
        if "answer_col" in data:
            spec.answer_col = data["answer_col"]
        if "verdict_col" in data:
            spec.verdict_col = data["verdict_col"]
        if "positive_verdicts" in data:
            spec.positive_verdicts = tuple(str(v) for v in data["positive_verdicts"])
        if "correct_col" in data:
            spec.correct_col = data["correct_col"]
        if "tolerance" in data:
            spec.tolerance = float(data["tolerance"])
        return spec


@dataclass
class Dataset:
    name: str
    columns: list[str]
    rows: list[dict]
    totals: dict[str, Any] = field(default_factory=dict)
    spec: LintSpec = field(default_factory=LintSpec)
    path: str = ""

    def label(self, index: int) -> str:
        """행 라벨 — 키 값이 있으면 그 값을 쓴다."""
        row = self.rows[index]
        value = row.get(self.spec.key)
        if value in (None, ""):
            return f"#{index + 1}"
        return str(value)


def _columns_of(rows: Sequence[dict]) -> list[str]:
    columns: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                columns.append(key)
    return columns


def load_dataset(path: str | Path, spec_dict: dict | None = None) -> Dataset:
    """JSON(행 목록 또는 {columns, rows, totals, lint}) 또는 CSV."""
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig")
    embedded: dict | None = None
    if path.suffix.lower() == ".csv":
        reader = csv.DictReader(text.splitlines())
        rows = [dict(row) for row in reader]
        columns = list(reader.fieldnames or [])
        totals: dict[str, Any] = {}
    else:
        doc = json.loads(text)
        if isinstance(doc, list):
            rows = [dict(row) for row in doc]
            columns = _columns_of(rows)
            totals = {}
        elif isinstance(doc, dict):
            rows = [dict(row) for row in doc.get("rows", [])]
            columns = [str(c) for c in doc.get("columns") or _columns_of(rows)]
            totals = dict(doc.get("totals") or {})
            embedded = doc.get("lint") or None
        else:  # pragma: no cover - 방어
            raise ValueError(f"{path}: 행 목록이나 {{rows: [...]}} 형태가 아닙니다")
    if spec_dict and embedded:
        merged = dict(embedded)
        merged.update(spec_dict)
        spec_data = merged
    else:
        spec_data = spec_dict if spec_dict is not None else embedded
    return Dataset(
        name=path.name,
        columns=columns,
        rows=rows,
        totals=totals,
        spec=LintSpec.from_dict(spec_data),
        path=str(path),
    )


def is_date_valid(value: str, fmt: str) -> bool:
    kind = _DATE_FORMATS.get(fmt)
    if kind is None:
        raise ValueError(f"알 수 없는 날짜 형식: {fmt} (가능: {', '.join(_DATE_FORMATS)})")
    pattern, strp = kind[1], kind[0]
    if not pattern.match(value):
        return False
    try:
        _dt.datetime.strptime(value.rstrip("."), strp)
    except ValueError:
        return False
    return True


def truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    return text in {"1", "true", "yes", "y", "o", "정답", "적합", "맞음"}


def as_ref_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value).strip()
    if not text:
        return []
    return [part.strip() for part in re.split(r"[,;\s]+", text) if part.strip()]
