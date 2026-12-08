"""L2 — 렌더 트리·좌표 규칙. 입력은 `render.RenderDoc`(PDF 또는 좌표 딕셔너리).

여기서 보는 것은 개별 객체의 유효성이 아니라 **객체 사이의 교차**다(패턴 02 §4).
"선이 여백을 넘지 않는다"는 통과지만 "선이 표를 관통한다"는 결함이다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Sequence

from .models import Finding, Location, Severity
from .render import (
    BBox,
    Line,
    Page,
    RenderDoc,
    Shape,
    Table,
    bbox_area,
    bbox_contains,
    bbox_intersection,
    body_lines,
    center_of,
    derive_columns,
)

LAYER = "L2"

DEFAULT_SYMBOLS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳ⅠⅡⅢⅣⅤ▶◀▲▼★☆◆◇■□●○※✓✔☞☜→←↑↓"
_SYMBOL_RE = re.compile("[" + re.escape(DEFAULT_SYMBOLS) + "]")

#: 문장부호로 시작하는 줄 (행두 금칙)
PROHIBITED_FIRST = set(",.·:;!?)]}》」』’”%‰℃、。，．：；！？")
#: 조사로 시작하는 줄 — `이/가/도/만` 은 지시대명사로도 흔히 줄을 시작하므로 넣지 않는다(오진 억제).
JOSA_FIRST = (
    "은", "는", "을", "를", "의", "에", "로", "와", "과", "께",
    "에서", "에게", "으로", "라고", "라는", "부터", "까지", "보다",
)
SENTENCE_END = set(".!?。！？…’”\"')]}」』:：;")


@dataclass
class L2Config:
    line_tol: float = 1.0
    col_tol: float = 1.0
    penetration_min: float = 1.0
    whitespace_max: float = 0.25
    min_column_lines: int = 3
    normal_gap_ratio: float = 0.5
    letter_spacing_factor: float = 2.0
    overlap_min_ratio: float = 0.15
    safety_margins: tuple[float, float, float, float] | None = None
    label_min_len: int = 2
    symbols: str = DEFAULT_SYMBOLS

    _KNOWN = (
        "line_tol",
        "col_tol",
        "penetration_min",
        "whitespace_max",
        "min_column_lines",
        "normal_gap_ratio",
        "letter_spacing_factor",
        "overlap_min_ratio",
        "safety_margins",
        "label_min_len",
        "symbols",
    )

    @classmethod
    def from_dict(cls, data: dict | None) -> "L2Config":
        if not data:
            return cls()
        unknown = set(data) - set(cls._KNOWN)
        if unknown:
            raise ValueError(
                "l2 스펙에 없는 키: " + ", ".join(sorted(unknown)) + f" (허용: {', '.join(cls._KNOWN)})"
            )
        cfg = cls()
        for name in (
            "line_tol",
            "col_tol",
            "penetration_min",
            "whitespace_max",
            "normal_gap_ratio",
            "letter_spacing_factor",
            "overlap_min_ratio",
        ):
            if name in data:
                setattr(cfg, name, float(data[name]))
        if "min_column_lines" in data:
            cfg.min_column_lines = int(data["min_column_lines"])
        if "label_min_len" in data:
            cfg.label_min_len = int(data["label_min_len"])
        if "symbols" in data:
            cfg.symbols = str(data["symbols"])
        if "safety_margins" in data and data["safety_margins"] is not None:
            margins = tuple(float(v) for v in data["safety_margins"])
            if len(margins) != 4:
                raise ValueError("safety_margins 는 [left, top, right, bottom] 네 값입니다")
            cfg.safety_margins = margins  # type: ignore[assignment]
        return cfg


def _loc(doc: RenderDoc, page: int | None = None, region: str = "", bbox: BBox | None = None, excerpt: str = "") -> Location:
    return Location(
        layer=LAYER,
        path=doc.path,
        page=page,
        region=region,
        bbox=tuple(round(v, 2) for v in bbox) if bbox else None,
        excerpt=excerpt[:160],
    )


def _symbol_re(cfg: L2Config) -> re.Pattern:
    if cfg.symbols == DEFAULT_SYMBOLS:
        return _SYMBOL_RE
    return re.compile("[" + re.escape(cfg.symbols) + "]")


def _segments(shape: Shape) -> list[tuple]:
    """도형을 (방향, 좌표, 시작, 끝) 선분으로. rect 는 네 변으로 편다."""
    if shape.kind == "line":
        if shape.is_vertical:
            start, end = shape.vertical_range()
            return [("v", shape.vertical_x(), start, end)]
        if shape.is_horizontal:
            start, end = shape.horizontal_range()
            return [("h", shape.horizontal_y(), start, end)]
        return []
    if shape.kind == "rect":
        x0, y0, x1, y1 = shape.bbox
        return [
            ("v", x0, y0, y1),
            ("v", x1, y0, y1),
            ("h", y0, x0, x1),
            ("h", y1, x0, x1),
        ]
    return []


def _table_frame(page: Page, table: Table, tol: float) -> BBox:
    """표를 감싸는 가장 좁은 사각형을 표의 틀로 본다.

    `find_tables` 의 bbox 는 글자에 붙어 잡히는 경우가 있어, 그리기로 그린 틀이
    있으면 그쪽이 실제 표 경계에 가깝다. 틀이 없을 때만 표 bbox 를 쓴다.
    """
    candidates = [
        shape.bbox
        for shape in page.shapes
        if shape.kind == "rect"
        and bbox_contains(shape.bbox, table.bbox, tol)
        and bbox_area(shape.bbox) > bbox_area(table.bbox)
    ]
    if not candidates:
        return table.bbox
    return min(candidates, key=bbox_area)


# ---------------------------------------------------------------------------
# LINT-L2-01 컨테이너 안 라벨 중복
# ---------------------------------------------------------------------------

def check_container_labels(doc: RenderDoc, cfg: L2Config) -> list[Finding]:
    """LINT-L2-01 컨테이너 안 라벨 중복."""
    findings: list[Finding] = []
    for page in doc.pages:
        for container in page.containers:
            seen: dict[str, list[Line]] = {}
            for line in page.lines:
                cx, cy = center_of(line.bbox)
                if not (container[0] <= cx <= container[2] and container[1] <= cy <= container[3]):
                    continue
                label = " ".join(line.text.split())
                if len(label) < cfg.label_min_len:
                    continue
                seen.setdefault(label, []).append(line)
            for label, lines in seen.items():
                if len(lines) < 2:
                    continue
                findings.append(
                    Finding(
                        "LINT-L2-01",
                        Severity.BLOCK,
                        f"컨테이너 안 같은 라벨 {len(lines)}회 — '{label}'",
                        _loc(doc, page.number, f"컨테이너 {container}", container, label),
                        measured=len(lines),
                        expected=1,
                        evidence={"라벨": label, "줄 bbox": [tuple(round(v, 1) for v in l.bbox) for l in lines[:4]]},
                    )
                )
    return findings


# ---------------------------------------------------------------------------
# LINT-L2-02 스코프 내 기호 재사용
# ---------------------------------------------------------------------------


def check_symbol_reuse(doc: RenderDoc, cfg: L2Config) -> list[Finding]:
    """LINT-L2-02 스코프 내 기호 재사용."""
    findings: list[Finding] = []
    pattern = _symbol_re(cfg)
    for scope in doc.scopes:
        sets: list[tuple[str, set[str]]] = []
        for group in scope.groups:
            symbols = set(group.symbols) if group.symbols else set(pattern.findall(group.text))
            if symbols:
                sets.append((group.label or f"묶음 {len(sets) + 1}", symbols))
        for i in range(len(sets)):
            for j in range(i + 1, len(sets)):
                shared = sorted(sets[i][1] & sets[j][1])
                if not shared:
                    continue
                findings.append(
                    Finding(
                        "LINT-L2-02",
                        Severity.BLOCK,
                        f"스코프 '{scope.name}' 안에서 기호 재사용 — '{sets[i][0]}' 와 '{sets[j][0]}'",
                        _loc(doc, None, scope.name),
                        measured=shared,
                        expected="묶음마다 서로 다른 기호",
                        evidence={"묶음 A": sets[i][0], "묶음 B": sets[j][0]},
                    )
                )
    return findings


# ---------------------------------------------------------------------------
# LINT-L2-03 표 관통선 (+ 괘선 글자 관통)
# ---------------------------------------------------------------------------


def check_table_penetration(doc: RenderDoc, cfg: L2Config) -> list[Finding]:
    """LINT-L2-03 표 관통선."""
    findings: list[Finding] = []
    tol = cfg.line_tol
    seen: set[tuple] = set()

    for page in doc.pages:
        for table in page.tables:
            frame = _table_frame(page, table, tol)
            for shape in page.shapes:
                if shape.kind == "rect" and bbox_contains(shape.bbox, frame, tol):
                    # 표를 담고 있는 사각형 자신은 표의 틀이다.
                    continue
                for orientation, coord, start, end in _segments(shape):
                    if orientation != "v":
                        continue
                    if not (frame[0] + tol < coord < frame[2] - tol):
                        continue
                    overlap = min(end, frame[3]) - max(start, frame[1])
                    if overlap < cfg.penetration_min:
                        continue
                    # 틀 안에서 시작해 틀 안에서 끝나는 선분은 표의 셀 구분선이다.
                    if start >= frame[1] - tol and end <= frame[3] + tol:
                        continue
                    key = (page.number, round(coord, 1), round(start, 1), round(end, 1))
                    if key in seen:
                        continue
                    seen.add(key)
                    findings.append(
                        Finding(
                            "LINT-L2-03",
                            Severity.BLOCK,
                            "세로선이 표를 관통합니다",
                            _loc(doc, page.number, f"표 {frame}", frame),
                            measured=round(overlap, 2),
                            expected="표 bbox 와 교차하지 않음",
                            evidence={
                                "선 x": round(coord, 2),
                                "선 y": [round(start, 1), round(end, 1)],
                                "표 bbox": [round(v, 1) for v in frame],
                                "행 수": table.row_count,
                            },
                        )
                    )

        # 같은 규칙의 두 번째 얼굴: 괘선이 글자를 관통하는 경우
        for line in page.lines:
            height = line.height
            if height <= 0:
                continue
            band_low = line.bbox[1] + height * 0.35
            band_high = line.bbox[1] + height * 0.78
            for shape in page.shapes:
                for orientation, coord, start, end in _segments(shape):
                    if orientation != "h":
                        continue
                    if not (band_low <= coord <= band_high):
                        continue
                    horizontal = min(end, line.bbox[2]) - max(start, line.bbox[0])
                    if horizontal < 2.0:
                        continue
                    findings.append(
                        Finding(
                            "LINT-L2-03",
                            Severity.BLOCK,
                            "괘선이 글자를 관통합니다",
                            _loc(doc, page.number, excerpt=line.text, bbox=line.bbox),
                            measured=f"관통 폭 {horizontal:.1f}pt",
                            expected="괘선이 글자 몸체와 교차하지 않음",
                            evidence={"선 y": round(coord, 2), "줄 bbox": [round(v, 1) for v in line.bbox]},
                        )
                    )
    return findings


# ---------------------------------------------------------------------------
# LINT-L2-04 열 정렬 편차
# ---------------------------------------------------------------------------


def check_column_alignment(doc: RenderDoc, cfg: L2Config) -> list[Finding]:
    """LINT-L2-04 열 정렬 편차."""
    findings: list[Finding] = []
    for page in doc.pages:
        for table in page.tables:
            if not table.cells:
                continue
            columns = max(len(row) for row in table.cells)
            for column in range(columns):
                starts = [row[column][0] for row in table.cells if len(row) > column]
                if len(starts) < 2:
                    continue
                deviation = max(starts) - min(starts)
                if deviation <= cfg.col_tol:
                    continue
                findings.append(
                    Finding(
                        "LINT-L2-04",
                        Severity.BLOCK,
                        f"열 정렬 편차 — {column + 1}번째 열 시작 x 가 {deviation:.1f}pt 밀렸습니다",
                        _loc(doc, page.number, f"표 {table.bbox}", table.bbox),
                        measured=round(deviation, 2),
                        expected=f"≤ {cfg.col_tol:g}pt",
                        evidence={
                            "열": column + 1,
                            "시작 x": [round(v, 1) for v in starts],
                            "행 수": len(starts),
                        },
                    )
                )
    return findings


# ---------------------------------------------------------------------------
# LINT-L2-05 말미 공백률
# ---------------------------------------------------------------------------


def check_trailing_whitespace(doc: RenderDoc, cfg: L2Config) -> list[Finding]:
    """LINT-L2-05 말미 공백률."""
    findings: list[Finding] = []
    for page in doc.pages:
        area = page.text_area
        if area is None or area[3] - area[1] <= 0:
            continue
        for column in derive_columns(page, tolerance=max(3.0, page.width * 0.04), lines=body_lines(page)):
            if len(column.lines) < cfg.min_column_lines:
                continue
            last = column.lines[-1]
            ratio = (area[3] - last.bbox[3]) / (area[3] - area[1])
            if ratio <= cfg.whitespace_max:
                continue
            findings.append(
                Finding(
                    "LINT-L2-05",
                    Severity.WARN,
                    f"단 말미 공백 {ratio * 100:.1f}% — 단 높이의 {cfg.whitespace_max * 100:.0f}%를 넘습니다",
                    _loc(doc, page.number, column.region, last.bbox, last.text),
                    measured=f"{ratio * 100:.1f}%",
                    expected=f"≤ {cfg.whitespace_max * 100:.0f}%",
                    evidence={
                        "단 bbox": [round(v, 1) for v in column.bbox],
                        "마지막 줄": last.text[:40],
                        "마지막 줄 아래": round(area[3] - last.bbox[3], 1),
                    },
                )
            )
    return findings


# ---------------------------------------------------------------------------
# LINT-L2-06 자간·고아 줄
# ---------------------------------------------------------------------------


def _word_gaps(line: Line) -> list[float]:
    chars = [char for span in line.spans for char in span.chars]
    gaps: list[float] = []
    last_x1: float | None = None
    pending_space = False
    for char in chars:
        if char.char.strip():
            if pending_space and last_x1 is not None:
                gaps.append(round(char.bbox[0] - last_x1, 3))
            last_x1 = char.bbox[2]
            pending_space = False
        else:
            pending_space = True
    return gaps


def check_spacing(doc: RenderDoc, cfg: L2Config) -> list[Finding]:
    """LINT-L2-06 자간·고아 줄."""
    findings: list[Finding] = []
    for page in doc.pages:
        for line in page.lines:
            size = line.size or 1.0
            threshold = size * cfg.normal_gap_ratio * cfg.letter_spacing_factor
            for gap in _word_gaps(line):
                if gap <= threshold:
                    continue
                findings.append(
                    Finding(
                        "LINT-L2-06",
                        Severity.WARN,
                        "어절 간 자간 이상치 — 정상값의 2배를 넘습니다",
                        _loc(doc, page.number, excerpt=line.text, bbox=line.bbox),
                        measured=f"{gap:.1f}pt",
                        expected=f"≤ {threshold:.1f}pt",
                        evidence={"글자 크기": round(size, 1), "줄": line.text[:40]},
                    )
                )
        for column in derive_columns(page, tolerance=max(3.0, page.width * 0.04), lines=body_lines(page)):
            if len(column.lines) < 2:
                continue
            last = column.lines[-1]
            words = last.text.split()
            if len(words) == 1:
                findings.append(
                    Finding(
                        "LINT-L2-06",
                        Severity.WARN,
                        "고아 줄 — 단의 마지막 줄이 어절 1개입니다",
                        _loc(doc, page.number, column.region, last.bbox, last.text),
                        measured=f"어절 {len(words)}개",
                        expected="2개 이상",
                        evidence={"줄": last.text[:40]},
                    )
                )
    return findings


# ---------------------------------------------------------------------------
# LINT-L2-07 행두 금칙
# ---------------------------------------------------------------------------


def _previous_line(lines: Sequence[Line], index: int) -> Line | None:
    if index == 0:
        return None
    return lines[index - 1]


def check_line_start(doc: RenderDoc, cfg: L2Config) -> list[Finding]:
    """LINT-L2-07 행두 금칙."""
    findings: list[Finding] = []
    for page in doc.pages:
        for column in derive_columns(page, tolerance=max(3.0, page.width * 0.04), lines=body_lines(page)):
            lines = list(column.lines)
            for index, line in enumerate(lines):
                text = line.text.strip()
                if not text:
                    continue
                first = text[0]
                if first in PROHIBITED_FIRST:
                    findings.append(
                        Finding(
                            "LINT-L2-07",
                            Severity.WARN,
                            f"행두 금칙 — 줄이 '{first}' 로 시작합니다",
                            _loc(doc, page.number, column.region, line.bbox, text),
                            measured=first,
                            expected="앞 줄에 붙어야 함",
                        )
                    )
                    continue
                previous = _previous_line(lines, index)
                if previous is None:
                    continue
                if previous.text.strip()[-1:] in SENTENCE_END:
                    continue
                for josa in JOSA_FIRST:
                    if not text.startswith(josa):
                        continue
                    rest = text[len(josa) : len(josa) + 1]
                    if rest and rest not in " \t":
                        continue
                    findings.append(
                        Finding(
                            "LINT-L2-07",
                            Severity.WARN,
                            f"행두 금칙(조사) — 줄이 '{josa}' 로 시작합니다",
                            _loc(doc, page.number, column.region, line.bbox, text),
                            measured=josa,
                            expected="앞 줄에 붙어야 함",
                        )
                    )
                    break
    return findings


# ---------------------------------------------------------------------------
# LINT-L2-08 글꼴 임베드
# ---------------------------------------------------------------------------

_CJK_HINTS = ("dotum", "batang", "gulim", "myeongjo", "nanum", "malgun", "simsun", "heiti", "song", "mincho", "gothic", "cjk", "han")


def check_font_embed(doc: RenderDoc, cfg: L2Config) -> list[Finding]:
    """LINT-L2-08 글꼴 임베드."""
    findings: list[Finding] = []
    for font in doc.fonts:
        if not font.embedded:
            findings.append(
                Finding(
                    "LINT-L2-08",
                    Severity.WARN,
                    f"글꼴 미임베드 — '{font.basefont}'",
                    _loc(doc, font.pages[0] if font.pages else None, "글꼴"),
                    measured=font.describe,
                    expected="임베드된 글꼴",
                    evidence={"쪽": list(font.pages)},
                )
            )
        if font.type_ == "Type3":
            findings.append(
                Finding(
                    "LINT-L2-08",
                    Severity.WARN,
                    f"Type3 글꼴 — '{font.basefont}' (품질·검색성 저하)",
                    _loc(doc, font.pages[0] if font.pages else None, "글꼴"),
                    measured="Type3",
                    expected="TrueType/Type0",
                )
            )
        if font.embedded and not font.subset and any(h in font.basefont.lower() for h in _CJK_HINTS):
            findings.append(
                Finding(
                    "LINT-L2-08",
                    Severity.WARN,
                    f"부분집합이 아닌 CJK 글꼴 — '{font.basefont}' (파일 크기·권리 확인 필요)",
                    _loc(doc, font.pages[0] if font.pages else None, "글꼴"),
                    measured="부분집합 아님",
                    expected="서브셋(ABCDEF+ 이름)",
                )
            )
    return findings


# ---------------------------------------------------------------------------
# LINT-L2-09 물리 여백·경계
# ---------------------------------------------------------------------------


def check_page_bounds(doc: RenderDoc, cfg: L2Config) -> list[Finding]:
    """LINT-L2-09 물리 여백·경계."""
    findings: list[Finding] = []
    tol = cfg.line_tol
    for page in doc.pages:
        page_box = page.bbox
        for line in page.lines:
            if not bbox_contains(page_box, line.bbox, tol):
                findings.append(
                    Finding(
                        "LINT-L2-09",
                        Severity.BLOCK,
                        "쪽 경계를 넘은 텍스트",
                        _loc(doc, page.number, excerpt=line.text, bbox=line.bbox),
                        measured="bbox " + ",".join(f"{v:.1f}" for v in line.bbox),
                        expected="쪽 경계 안",
                        evidence={"쪽 크기": [page.width, page.height]},
                    )
                )
                continue
            if cfg.safety_margins:
                left, top, right, bottom = cfg.safety_margins
                safe = (left, top, page.width - right, page.height - bottom)
                if not bbox_contains(safe, line.bbox, tol):
                    findings.append(
                        Finding(
                            "LINT-L2-09",
                            Severity.BLOCK,
                            "안전 여백 침범 — 텍스트가 인쇄 안전 영역을 벗어났습니다",
                            _loc(doc, page.number, excerpt=line.text, bbox=line.bbox),
                            measured="bbox " + ",".join(f"{v:.1f}" for v in line.bbox),
                            expected="안전 영역 " + ",".join(f"{v:.1f}" for v in safe),
                        )
                    )
        for shape in page.shapes:
            if not bbox_contains(page_box, shape.bbox, tol):
                findings.append(
                    Finding(
                        "LINT-L2-09",
                        Severity.BLOCK,
                        "쪽 경계를 넘은 도형",
                        _loc(doc, page.number, "도형", shape.bbox),
                        measured="bbox " + ",".join(f"{v:.1f}" for v in shape.bbox),
                        expected="쪽 경계 안",
                        evidence={"종류": shape.kind},
                    )
                )
    return findings


# ---------------------------------------------------------------------------
# LINT-L2-10 텍스트 겹침 (확장 규칙)
# ---------------------------------------------------------------------------


def check_text_overlap(doc: RenderDoc, cfg: L2Config) -> list[Finding]:
    """LINT-L2-10 텍스트 겹침."""
    findings: list[Finding] = []
    for page in doc.pages:
        lines = sorted(page.lines, key=lambda l: l.bbox[1])
        for i, first in enumerate(lines):
            area_a = bbox_area(first.bbox)
            if area_a <= 0:
                continue
            for j in range(i + 1, len(lines)):
                second = lines[j]
                if second.bbox[1] >= first.bbox[3]:
                    break
                area_b = bbox_area(second.bbox)
                if area_b <= 0:
                    continue
                overlap = bbox_intersection(first.bbox, second.bbox)
                if overlap <= 0:
                    continue
                ratio = overlap / min(area_a, area_b)
                if ratio < cfg.overlap_min_ratio:
                    continue
                findings.append(
                    Finding(
                        "LINT-L2-10",
                        Severity.BLOCK,
                        "텍스트가 겹쳐 찍혔습니다",
                        _loc(doc, page.number, excerpt=f"{first.text[:30]} / {second.text[:30]}", bbox=first.bbox),
                        measured=f"겹침 {ratio * 100:.1f}%",
                        expected=f"< {cfg.overlap_min_ratio * 100:.0f}%",
                        evidence={
                            "줄 A": first.text[:40],
                            "줄 B": second.text[:40],
                            "겹친 면적": round(overlap, 1),
                        },
                    )
                )
    return findings


RULE_CHECKS: dict[str, Callable[[RenderDoc, L2Config], list[Finding]]] = {
    "LINT-L2-01": check_container_labels,
    "LINT-L2-02": check_symbol_reuse,
    "LINT-L2-03": check_table_penetration,
    "LINT-L2-04": check_column_alignment,
    "LINT-L2-05": check_trailing_whitespace,
    "LINT-L2-06": check_spacing,
    "LINT-L2-07": check_line_start,
    "LINT-L2-08": check_font_embed,
    "LINT-L2-09": check_page_bounds,
    "LINT-L2-10": check_text_overlap,
}
