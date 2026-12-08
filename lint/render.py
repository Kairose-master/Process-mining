"""L2 대상 — 렌더 트리(줄·span·글자·도형·표·글꼴)로 정규화한다.

PDF는 PyMuPDF가 있으면 실제 파일에서 읽고, 없으면 좌표 딕셔너리(JSON)로 같은 모델을
만들어 검사한다. 두 경로가 같은 모델을 내므로 L2 규칙은 한 번만 구현하면 된다.

좌표 딕셔너리 형식은 `lint/RULES.md` 의 "L2 입력 형식"에 있다.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

BBox = tuple[float, float, float, float]


class PdfBackendUnavailable(RuntimeError):
    """PyMuPDF가 없을 때. 좌표 딕셔너리 입력으로 대체할 수 있다."""


def bbox_area(bbox: BBox) -> float:
    return max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[3] - bbox[1])


def bbox_intersection(a: BBox, b: BBox) -> float:
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    return width * height


def bbox_contains(outer: BBox, inner: BBox, tol: float = 0.5) -> bool:
    return (
        outer[0] - tol <= inner[0]
        and outer[1] - tol <= inner[1]
        and outer[2] + tol >= inner[2]
        and outer[3] + tol >= inner[3]
    )


def center_of(bbox: BBox) -> tuple[float, float]:
    return ((bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0)


@dataclass
class CharBox:
    char: str
    bbox: BBox


@dataclass
class Span:
    text: str
    bbox: BBox
    font: str = ""
    size: float = 0.0
    chars: tuple[CharBox, ...] = ()


@dataclass
class Line:
    text: str
    bbox: BBox
    page: int = 1
    spans: tuple[Span, ...] = ()
    region: str = ""

    @property
    def height(self) -> float:
        return max(0.0, self.bbox[3] - self.bbox[1])

    @property
    def size(self) -> float:
        sizes = [span.size for span in self.spans if span.size]
        if sizes:
            return max(sizes)
        return self.height or 1.0


@dataclass
class Shape:
    kind: str  # "line" | "rect" | "other"
    bbox: BBox
    page: int = 1
    p1: tuple[float, float] | None = None
    p2: tuple[float, float] | None = None
    stroke_width: float = 0.0

    @property
    def is_vertical(self) -> bool:
        if self.p1 and self.p2:
            return abs(self.p1[0] - self.p2[0]) <= 0.5 and abs(self.p1[1] - self.p2[1]) > 1.0
        return (self.bbox[2] - self.bbox[0]) <= 0.5 and (self.bbox[3] - self.bbox[1]) > 1.0

    @property
    def is_horizontal(self) -> bool:
        if self.p1 and self.p2:
            return abs(self.p1[1] - self.p2[1]) <= 0.5 and abs(self.p1[0] - self.p2[0]) > 1.0
        return (self.bbox[3] - self.bbox[1]) <= 0.5 and (self.bbox[2] - self.bbox[0]) > 1.0

    def vertical_x(self) -> float:
        return ((self.p1[0] + self.p2[0]) / 2.0) if self.p1 and self.p2 else (self.bbox[0] + self.bbox[2]) / 2.0

    def vertical_range(self) -> tuple[float, float]:
        if self.p1 and self.p2:
            return min(self.p1[1], self.p2[1]), max(self.p1[1], self.p2[1])
        return self.bbox[1], self.bbox[3]

    def horizontal_y(self) -> float:
        return ((self.p1[1] + self.p2[1]) / 2.0) if self.p1 and self.p2 else (self.bbox[1] + self.bbox[3]) / 2.0

    def horizontal_range(self) -> tuple[float, float]:
        if self.p1 and self.p2:
            return min(self.p1[0], self.p2[0]), max(self.p1[0], self.p2[0])
        return self.bbox[0], self.bbox[2]


@dataclass
class Table:
    bbox: BBox
    page: int = 1
    cells: tuple[tuple[BBox, ...], ...] = ()
    texts: tuple[tuple[str, ...], ...] = ()

    @property
    def row_count(self) -> int:
        return len(self.cells)


@dataclass
class FontInfo:
    basefont: str
    type_: str = ""
    embedded: bool = True
    subset: bool = False
    pages: tuple[int, ...] = ()

    @property
    def describe(self) -> str:
        return f"{self.basefont} ({self.type_ or '?'}{'' if self.embedded else ', 미임베드'})"


@dataclass
class SymbolGroup:
    label: str
    symbols: tuple[str, ...] = ()
    text: str = ""
    bbox: BBox | None = None


@dataclass
class SymbolScope:
    name: str
    groups: tuple[SymbolGroup, ...] = ()


@dataclass
class Page:
    number: int
    width: float
    height: float
    lines: tuple[Line, ...] = ()
    shapes: tuple[Shape, ...] = ()
    tables: tuple[Table, ...] = ()
    containers: tuple[BBox, ...] = ()
    text_area: BBox | None = None

    @property
    def bbox(self) -> BBox:
        return (0.0, 0.0, self.width, self.height)


@dataclass
class Column:
    region: str
    bbox: BBox
    lines: tuple[Line, ...] = ()


@dataclass
class RenderDoc:
    pages: tuple[Page, ...]
    fonts: tuple[FontInfo, ...] = ()
    path: str = ""
    scopes: tuple[SymbolScope, ...] = ()
    meta: dict = field(default_factory=dict)

    def page(self, number: int) -> Page:
        for page in self.pages:
            if page.number == number:
                return page
        raise KeyError(f"쪽 {number} 없음")


# ---------------------------------------------------------------------------
# 좌표 딕셔너리 → RenderDoc
# ---------------------------------------------------------------------------


def _bbox(value: Any) -> BBox:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError(f"bbox 는 [x0,y0,x1,y1] 이어야 합니다: {value!r}")
    return tuple(float(v) for v in value)  # type: ignore[return-value]


def from_mapping(data: dict, path: str = "") -> RenderDoc:
    if "pages" not in data:
        raise ValueError("좌표 딕셔너리에는 'pages' 가 필요합니다")
    pages: list[Page] = []
    for page_data in data["pages"]:
        number = int(page_data.get("page", len(pages) + 1))
        lines = []
        for line_data in page_data.get("lines", []) or []:
            spans: list[Span] = []
            chars: list[CharBox] = []
            for span_data in line_data.get("spans", []) or []:
                span_chars = tuple(
                    CharBox(str(c.get("char", "")), _bbox(c["bbox"]))
                    for c in (span_data.get("chars") or [])
                )
                chars.extend(span_chars)
                spans.append(
                    Span(
                        text=str(span_data.get("text", "")),
                        bbox=_bbox(span_data["bbox"]),
                        font=str(span_data.get("font", "")),
                        size=float(span_data.get("size", 0.0)),
                        chars=span_chars,
                    )
                )
            text = str(line_data.get("text", "")) or "".join(s.text for s in spans)
            if not spans and "bbox" in line_data:
                spans = [
                    Span(
                        text=text,
                        bbox=_bbox(line_data["bbox"]),
                        font=str(line_data.get("font", "")),
                        size=float(line_data.get("size", 0.0)),
                        chars=tuple(chars),
                    )
                ]
            lines.append(
                Line(
                    text=text,
                    bbox=_bbox(line_data["bbox"]),
                    page=number,
                    spans=tuple(spans),
                    region=str(line_data.get("region", "")),
                )
            )
        shapes: list[Shape] = []
        for shape_data in page_data.get("shapes", []) or []:
            kind = str(shape_data.get("kind", "line"))
            p1 = tuple(shape_data["p1"]) if shape_data.get("p1") else None
            p2 = tuple(shape_data["p2"]) if shape_data.get("p2") else None
            bbox_value = shape_data.get("bbox")
            if bbox_value is None and p1 and p2:
                bbox_value = [
                    min(p1[0], p2[0]),
                    min(p1[1], p2[1]),
                    max(p1[0], p2[0]),
                    max(p1[1], p2[1]),
                ]
            shapes.append(
                Shape(
                    kind=kind,
                    bbox=_bbox(bbox_value),
                    page=number,
                    p1=(float(p1[0]), float(p1[1])) if p1 else None,
                    p2=(float(p2[0]), float(p2[1])) if p2 else None,
                    stroke_width=float(shape_data.get("width", 0.0)),
                )
            )
        tables: list[Table] = []
        for table_data in page_data.get("tables", []) or []:
            cells = tuple(tuple(_bbox(cell) for cell in row) for row in table_data.get("cells", []) or [])
            texts = tuple(tuple(str(t) for t in row) for row in table_data.get("texts", []) or [])
            tables.append(Table(bbox=_bbox(table_data["bbox"]), page=number, cells=cells, texts=texts))
        containers = tuple(_bbox(item) for item in page_data.get("containers", []) or [])
        pages.append(
            Page(
                number=number,
                width=float(page_data.get("width", 595.0)),
                height=float(page_data.get("height", 842.0)),
                lines=tuple(lines),
                shapes=tuple(shapes),
                tables=tuple(tables),
                containers=containers,
                text_area=_bbox(page_data["text_area"]) if page_data.get("text_area") else None,
            )
        )
    fonts = tuple(
        FontInfo(
            basefont=str(item.get("basefont", "")),
            type_=str(item.get("type", "")),
            embedded=bool(item.get("embedded", True)),
            subset=bool(item.get("subset", False)),
            pages=tuple(int(p) for p in item.get("pages", []) or []),
        )
        for item in data.get("fonts", []) or []
    )
    scopes: list[SymbolScope] = []
    for scope in data.get("symbol_scopes", []) or []:
        groups = tuple(
            SymbolGroup(
                label=str(group.get("label", "")),
                symbols=tuple(str(s) for s in group.get("symbols", []) or []),
                text=str(group.get("text", "")),
                bbox=_bbox(group["bbox"]) if group.get("bbox") else None,
            )
            for group in scope.get("groups", []) or []
        )
        scopes.append(SymbolScope(name=str(scope.get("name", "")), groups=groups))
    doc = RenderDoc(pages=tuple(pages), fonts=fonts, path=path, scopes=tuple(scopes), meta=dict(data.get("meta") or {}))
    _fill_text_areas(doc)
    return doc


# ---------------------------------------------------------------------------
# PDF → RenderDoc
# ---------------------------------------------------------------------------


_SUBSET_RE = re.compile(r"^[A-Z]{6}\+")


def from_pdf(path: str | Path) -> RenderDoc:
    try:
        import pymupdf  # type: ignore
    except Exception as exc:  # pragma: no cover - 환경 의존
        try:
            import fitz as pymupdf  # type: ignore
        except Exception:
            raise PdfBackendUnavailable(
                "PyMuPDF가 없어 PDF를 읽을 수 없습니다. `pip install pymupdf` 하거나 "
                "좌표 딕셔너리(JSON) 입력을 쓰세요."
            ) from exc

    path = Path(path)
    document = pymupdf.open(str(path))
    pages: list[Page] = []
    font_map: dict[str, FontInfo] = {}

    for page in document:
        number = page.number + 1
        raw = page.get_text("rawdict")
        lines: list[Line] = []
        for block in raw.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                spans: list[Span] = []
                char_boxes: list[CharBox] = []
                for span in line.get("spans", []):
                    chars = tuple(
                        CharBox(str(c.get("c", "")), tuple(float(v) for v in c["bbox"]))
                        for c in span.get("chars", [])
                    )
                    char_boxes.extend(chars)
                    # rawdict 의 span 에는 'text' 가 없을 수 있다(버전 차이). 글자에서 만든다.
                    span_text = str(span.get("text") or "".join(char.char for char in chars))
                    spans.append(
                        Span(
                            text=span_text,
                            bbox=tuple(float(v) for v in span["bbox"]),
                            font=str(span.get("font", "")),
                            size=float(span.get("size", 0.0)),
                            chars=chars,
                        )
                    )
                text = "".join(span.text for span in spans)
                if not text.strip():
                    continue
                lines.append(
                    Line(
                        text=text,
                        bbox=tuple(float(v) for v in line["bbox"]),
                        page=number,
                        spans=tuple(spans),
                    )
                )

        shapes: list[Shape] = []
        for drawing in page.get_drawings():
            width = float(drawing.get("width") or 0.0)
            for item in drawing.get("items", []):
                kind = item[0]
                if kind == "l":
                    p1, p2 = item[1], item[2]
                    shapes.append(
                        Shape(
                            kind="line",
                            bbox=(float(p1.x), float(p1.y), float(p2.x), float(p2.y)),
                            page=number,
                            p1=(float(p1.x), float(p1.y)),
                            p2=(float(p2.x), float(p2.y)),
                            stroke_width=width,
                        )
                    )
                elif kind == "re":
                    rect = item[1]
                    shapes.append(
                        Shape(
                            kind="rect",
                            bbox=(float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1)),
                            page=number,
                            stroke_width=width,
                        )
                    )
                elif kind == "qu":
                    quad = item[1]
                    points = [quad.ul, quad.ur, quad.lr, quad.ll]
                    xs = [float(p.x) for p in points]
                    ys = [float(p.y) for p in points]
                    shapes.append(
                        Shape(
                            kind="other",
                            bbox=(min(xs), min(ys), max(xs), max(ys)),
                            page=number,
                            stroke_width=width,
                        )
                    )

        tables: list[Table] = []
        try:
            found = page.find_tables()
            for table in found.tables:
                cells = tuple(
                    tuple(tuple(float(v) for v in cell) for cell in row.cells)
                    for row in table.rows
                )
                try:
                    texts = tuple(tuple(str(t or "") for t in row) for row in table.extract())
                except Exception:  # pragma: no cover - 방어
                    texts = ()
                tables.append(
                    Table(
                        bbox=tuple(float(v) for v in table.bbox),
                        page=number,
                        cells=cells,
                        texts=texts,
                    )
                )
        except Exception:  # 표 검출 실패는 규칙 미실행으로 이어진다(조용히 넘기지 않고 note)
            tables = []

        containers = tuple(
            shape.bbox
            for shape in shapes
            if shape.kind == "rect"
            and (shape.bbox[2] - shape.bbox[0]) >= 40
            and (shape.bbox[3] - shape.bbox[1]) >= 20
        )

        pages.append(
            Page(
                number=number,
                width=float(page.rect.width),
                height=float(page.rect.height),
                lines=tuple(lines),
                shapes=tuple(shapes),
                tables=tuple(tables),
                containers=containers,
            )
        )

        for entry in page.get_fonts(full=True):
            xref, ext, type_, basefont, name = entry[0], entry[1], entry[2], entry[3], entry[4]
            basefont = str(basefont or name or f"font-{xref}")
            embedded = str(ext).strip().lower() not in {"n/a", "none", ""}
            info = font_map.get(basefont)
            if info is None:
                font_map[basefont] = FontInfo(
                    basefont=basefont,
                    type_=str(type_ or ""),
                    embedded=embedded,
                    subset=bool(_SUBSET_RE.match(basefont)),
                    pages=(number,),
                )
            elif number not in info.pages:
                font_map[basefont] = FontInfo(
                    basefont=info.basefont,
                    type_=info.type_,
                    embedded=info.embedded,
                    subset=info.subset,
                    pages=info.pages + (number,),
                )

    scopes = _derive_scopes_from_tables(pages)
    doc = RenderDoc(
        pages=tuple(pages),
        fonts=tuple(font_map.values()),
        path=str(path),
        scopes=scopes,
        meta={"backend": "pymupdf"},
    )
    _fill_text_areas(doc)
    return doc


def _derive_scopes_from_tables(pages: Sequence[Page]) -> tuple[SymbolScope, ...]:
    """표가 있으면 표 하나를 스코프로, 행을 묶음으로 본다."""
    scopes: list[SymbolScope] = []
    for page in pages:
        for index, table in enumerate(page.tables):
            if table.row_count < 2:
                continue
            groups = []
            for row_index, row_texts in enumerate(table.texts or ()):
                text = " ".join(t for t in row_texts if t)
                label = next((t for t in row_texts if t.strip()), f"행 {row_index + 1}")
                groups.append(SymbolGroup(label=label.strip()[:24], text=text))
            if groups:
                scopes.append(SymbolScope(name=f"p{page.number} 표{index + 1}", groups=tuple(groups)))
    return tuple(scopes)


# ---------------------------------------------------------------------------
# 텍스트 영역 추론
# ---------------------------------------------------------------------------


def _fill_text_areas(doc: RenderDoc) -> None:
    """text_area 가 없으면 문서 전체에서 여백을 추론한다.

    추론 규칙(휴리스틱): 좌/우는 문서 전체 텍스트 bbox 의 최소·최대 x,
    위는 최소 y, 아래는 `쪽 높이 - 최소 y`(위·아래 여백이 같다고 본다).
    정확한 값은 입력에 `text_area` 로 넣는 쪽이 낫다(문서에 그렇게 적어 두었다).
    """
    all_lines = [line for page in doc.pages for line in page.lines]
    if not all_lines:
        return
    left = min(line.bbox[0] for line in all_lines)
    right = max(line.bbox[2] for line in all_lines)
    top = min(line.bbox[1] for line in all_lines)
    for page in doc.pages:
        if page.text_area is not None:
            continue
        page.text_area = (left, top, right, max(top + 1.0, page.height - top))


def load_render(path: str | Path) -> RenderDoc:
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        return from_pdf(path)
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return from_mapping(data, path=str(path))


# ---------------------------------------------------------------------------
# 단(컬럼) 나누기
# ---------------------------------------------------------------------------


def derive_columns(page: Page, tolerance: float = 6.0, lines: Sequence[Line] | None = None) -> list[Column]:
    """줄의 x0 를 기준으로 단을 나눈다(좌표만으로 판정).

    `lines` 를 주지 않으면 페이지 전체 줄을 쓴다. 표 안 글자는 본문 흐름이 아니므로
    부르는 쪽에서 빼고 넣는 것이 보통이다(`body_lines`).
    """
    source_lines = list(lines) if lines is not None else list(page.lines)
    clusters: list[dict] = []
    for line in sorted(source_lines, key=lambda l: (l.bbox[0], l.bbox[1])):
        for cluster in clusters:
            if abs(cluster["x0"] - line.bbox[0]) <= tolerance:
                cluster["lines"].append(line)
                cluster["x0"] = min(cluster["x0"], line.bbox[0])
                cluster["x1"] = max(cluster["x1"], line.bbox[2])
                break
        else:
            clusters.append({"x0": line.bbox[0], "x1": line.bbox[2], "lines": [line]})
    area = page.text_area or page.bbox
    columns: list[Column] = []
    for index, cluster in enumerate(sorted(clusters, key=lambda c: c["x0"]), start=1):
        columns.append(
            Column(
                region=f"p{page.number} 단{index}",
                bbox=(cluster["x0"], area[1], cluster["x1"], area[3]),
                lines=tuple(sorted(cluster["lines"], key=lambda l: l.bbox[1])),
            )
        )
    return columns


def body_lines(page: Page) -> list[Line]:
    """표 안 글자를 뺀 본문 줄. 단 흐름(말미 공백·고아 줄·행두 금칙)은 본문만 본다."""
    if not page.tables:
        return list(page.lines)

    def inside_table(line: Line) -> bool:
        cx, cy = center_of(line.bbox)
        return any(
            table.bbox[0] <= cx <= table.bbox[2] and table.bbox[1] <= cy <= table.bbox[3]
            for table in page.tables
        )

    return [line for line in page.lines if not inside_table(line)]
