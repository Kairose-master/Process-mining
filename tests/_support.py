"""테스트 지원 — 합성 픽스처만 쓴다(공개 저장소이므로 실제 검수 대상은 넣지 않는다)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Sequence

from lint.data import Dataset, LintSpec
from lint.render import from_mapping
from lint.rules_l1 import L1Config, SourceFile
from lint.rules_l1 import RULE_CHECKS as L1_CHECKS
from lint.rules_l2 import L2Config
from lint.rules_l2 import RULE_CHECKS as L2_CHECKS


# ---------------------------------------------------------------------------
# L0
# ---------------------------------------------------------------------------


def make_dataset(rows: Sequence[dict], totals: dict | None = None, **spec: Any) -> Dataset:
    columns: list[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    return Dataset(
        name="fixture.json",
        columns=columns,
        rows=[dict(row) for row in rows],
        totals=dict(totals or {}),
        spec=LintSpec.from_dict(spec),
        path="fixture.json",
    )


# ---------------------------------------------------------------------------
# L1
# ---------------------------------------------------------------------------


def run_l1(rule_id: str, text: str, cfg: L1Config | None = None):
    return L1_CHECKS[rule_id](SourceFile(text=text, path="fixture.md"), cfg or L1Config())


# ---------------------------------------------------------------------------
# L2 — 좌표 딕셔너리
# ---------------------------------------------------------------------------


def char_width(char: str, size: float) -> float:
    code = ord(char)
    if char.isspace():
        return size * 0.5
    if 0xAC00 <= code <= 0xD7A3 or 0x3000 <= code <= 0x9FFF or 0xFF00 <= code <= 0xFFEF:
        return size
    return size * 0.5


def make_line(
    text: str,
    x: float,
    y: float,
    size: float = 10.0,
    *,
    space_gap: float | None = None,
    page: int = 1,
    font: str = "Body",
    region: str = "",
) -> dict:
    """글자 bbox까지 담은 줄 하나. space_gap 이 있으면 공백 진행폭을 바꾼다."""
    chars = []
    cursor = float(x)
    for char in text:
        width = char_width(char, size)
        if char == " " and space_gap is not None:
            width = space_gap
        chars.append({"char": char, "bbox": [cursor, y, cursor + width, y + size * 1.2]})
        cursor += width
    bbox = [float(x), float(y), cursor, y + size * 1.2]
    return {
        "text": text,
        "bbox": bbox,
        "region": region,
        "spans": [{"text": text, "bbox": bbox, "font": font, "size": size, "chars": chars}],
    }


def make_page(
    lines: Sequence[dict] | None = None,
    shapes: Sequence[dict] | None = None,
    tables: Sequence[dict] | None = None,
    containers: Sequence[Sequence[float]] | None = None,
    *,
    width: float = 595.0,
    height: float = 842.0,
    text_area: Sequence[float] | None = None,
    number: int = 1,
) -> dict:
    return {
        "page": number,
        "width": width,
        "height": height,
        "text_area": list(text_area) if text_area else None,
        "lines": list(lines or []),
        "shapes": list(shapes or []),
        "tables": list(tables or []),
        "containers": [list(c) for c in (containers or [])],
    }


def make_doc(
    pages: Sequence[dict],
    fonts: Sequence[dict] | None = None,
    symbol_scopes: Sequence[dict] | None = None,
    path: str = "fixture.json",
):
    data = {
        "pages": list(pages),
        "fonts": list(fonts or []),
        "symbol_scopes": list(symbol_scopes or []),
    }
    return from_mapping(data, path=path)


def run_l2(rule_id: str, data: dict | Any, cfg: L2Config | None = None):
    doc = data if hasattr(data, "pages") else make_doc(data["pages"], data.get("fonts"), data.get("symbol_scopes"))
    return L2_CHECKS[rule_id](doc, cfg or L2Config())


def vertical_line(x: float, y0: float, y1: float) -> dict:
    return {"kind": "line", "p1": [x, y0], "p2": [x, y1], "width": 0.7}


def horizontal_line(y: float, x0: float, x1: float) -> dict:
    return {"kind": "line", "p1": [x0, y], "p2": [x1, y], "width": 0.7}


def rect(x0: float, y0: float, x1: float, y1: float) -> dict:
    return {"kind": "rect", "bbox": [x0, y0, x1, y1]}


def table(cells: Sequence[Sequence[Sequence[float]]], texts: Sequence[Sequence[str]] | None = None) -> dict:
    xs = [cell[0] for row in cells for cell in row]
    ys = [cell[1] for row in cells for cell in row]
    xe = [cell[2] for row in cells for cell in row]
    ye = [cell[3] for row in cells for cell in row]
    return {
        "bbox": [min(xs), min(ys), max(xe), max(ye)],
        "cells": [[list(cell) for cell in row] for row in cells],
        "texts": [list(row) for row in (texts or [])],
    }


# ---------------------------------------------------------------------------
# PDF (PyMuPDF 동적 생성)
# ---------------------------------------------------------------------------


def pdf_available() -> bool:
    try:
        import pymupdf  # noqa: F401

        return True
    except Exception:  # pragma: no cover
        return False


class PdfBuilder:
    """테스트용 소형 PDF. 글꼴은 내장 helv / korea 만 쓴다."""

    def __init__(self, width: float = 595.0, height: float = 842.0) -> None:
        import pymupdf

        self._pymupdf = pymupdf
        self.doc = pymupdf.open()
        self.page = None
        self.width = width
        self.height = height
        self.add_page(width, height)

    def add_page(self, width: float | None = None, height: float | None = None):
        self.page = self.doc.new_page(width=width or self.width, height=height or self.height)
        return self.page

    def text(self, x: float, y: float, text: str, size: float = 10.0, korean: bool = False):
        self.page.insert_text((x, y), text, fontsize=size, fontname="korea" if korean else "helv")
        return self

    def line(self, x0: float, y0: float, x1: float, y1: float, width: float = 0.7):
        self.page.draw_line(
            self._pymupdf.Point(x0, y0), self._pymupdf.Point(x1, y1), color=(0, 0, 0), width=width
        )
        return self

    def rect(self, x0: float, y0: float, x1: float, y1: float, width: float = 0.7):
        self.page.draw_rect(
            self._pymupdf.Rect(x0, y0, x1, y1), color=(0, 0, 0), width=width
        )
        return self

    def grid(self, x0: float, y0: float, x1: float, y1: float, rows: int = 2, cols: int = 3):
        self.page.draw_rect(self._pymupdf.Rect(x0, y0, x1, y1), color=(0, 0, 0), width=0.7)
        for index in range(1, rows):
            y = y0 + (y1 - y0) * index / rows
            self.line(x0, y, x1, y)
        for index in range(1, cols):
            x = x0 + (x1 - x0) * index / cols
            self.line(x, y0, x, y1)
        return self

    def save(self, path: str | Path) -> str:
        self.doc.save(str(path))
        self.doc.close()
        return str(path)


def rule_ids(findings: Iterable) -> list[str]:
    return [finding.rule_id for finding in findings]


def wrote(*path_parts: str) -> Path:
    return Path(*path_parts)
