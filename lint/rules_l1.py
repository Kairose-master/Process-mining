"""L1 — 소스·텍스트 규칙. 입력은 원고 텍스트(마크다운·HTML·평문)다.

L1은 "입력이 이미 문자"인 계층이라 0초에 전수로 셀 수 있다. 규칙마다 위치(줄·열·
문자 오프셋)와 측정값을 낸다. 오진이 수정 지시가 되지 않도록 판정과 근거를 분리한다.
"""

from __future__ import annotations

import bisect
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Callable, Iterator, Sequence

from .models import Finding, Location, Severity

LAYER = "L1"

#: 기본 라벨 사전 — 대상에 맞게 `--spec` 의 `l1.labels` 로 바꾼다.
DEFAULT_LABELS: tuple[str, ...] = (
    "정답 근거",
    "정답표",
    "정답",
    "해설",
    "문항",
    "보기",
    "자료",
    "출처",
    "예시",
    "풀이",
    "지문",
)


@dataclass
class L1Config:
    labels: tuple[str, ...] = DEFAULT_LABELS
    tokens: tuple[str, ...] = ()
    vocab: tuple[str, ...] = ()
    placeholders: tuple[str, ...] = ()
    expected_terms: tuple[str, ...] = ()
    term_ratio: float = 0.75

    _KNOWN = ("labels", "tokens", "vocab", "placeholders", "expected_terms", "term_ratio")

    @classmethod
    def from_dict(cls, data: dict | None) -> "L1Config":
        if not data:
            return cls()
        unknown = set(data) - set(cls._KNOWN)
        if unknown:
            raise ValueError(
                "l1 스펙에 없는 키: " + ", ".join(sorted(unknown)) + f" (허용: {', '.join(cls._KNOWN)})"
            )
        cfg = cls()
        for name in ("labels", "tokens"):
            if name in data:
                setattr(cfg, name, tuple(str(x) for x in data[name]))
        for name in ("vocab", "placeholders", "expected_terms"):
            if name in data:
                setattr(cfg, name, tuple(str(x) for x in data[name]))
        if "term_ratio" in data:
            cfg.term_ratio = float(data["term_ratio"])
        return cfg


@dataclass
class SourceFile:
    text: str
    path: str = ""

    def __post_init__(self) -> None:
        self._starts = [0]
        for match in re.finditer(r"\n", self.text):
            self._starts.append(match.end())

    @property
    def lines(self) -> list[str]:
        return self.text.split("\n")

    def position(self, offset: int) -> tuple[int, int]:
        """(1-based 줄, 1-based 열)"""
        index = bisect.bisect_right(self._starts, offset) - 1
        return index + 1, offset - self._starts[index] + 1

    def line_offset(self, index: int) -> int:
        """0-based 줄 번호 → 문자 오프셋"""
        return self._starts[index] if index < len(self._starts) else len(self.text)

    def location(self, offset: int | None = None, length: int = 0, field_name: str = "") -> Location:
        if offset is None:
            return Location(layer=LAYER, path=self.path, region=field_name)
        line, column = self.position(offset)
        line_text = self.lines[line - 1] if line - 1 < len(self.lines) else ""
        return Location(
            layer=LAYER,
            path=self.path,
            line=line,
            column=column,
            offset=offset,
            end_offset=offset + length if length else None,
            region=field_name,
            excerpt=line_text.strip()[:160],
        )


def _findings(
    source: SourceFile,
    rule_id: str,
    severity: Severity,
    pattern: re.Pattern,
    message: str,
    *,
    expect: str | None = None,
    measured_key: str = "match",
) -> Iterator[Finding]:
    for match in pattern.finditer(source.text):
        measured = match.group(0)
        snippet = match.groupdict().get(measured_key) if match.groupdict() else None
        yield Finding(
            rule_id,
            severity,
            message,
            source.location(match.start(), len(match.group(0))),
            measured=snippet if snippet is not None else measured,
            expected=expect,
        )


# ---------------------------------------------------------------------------
# LINT-L1-01 제작 흔적 문자열
# ---------------------------------------------------------------------------

#: `임시`는 단독으로 쓰면 "임시정부" 같은 정상 낱말을 잡는다(오진). 그래서
#: 메모 성격이 드러나는 꼬리만 잡는다. 왜 이 예외가 필요한지는 여기 한 줄로 남긴다.
PRODUCTION_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"round\s*\d+", "제작 라운드 표기"),
    (r"\bTODO\b", "TODO 메모"),
    (r"\bFIXME\b", "FIXME 메모"),
    (r"\bXXX\b", "XXX 메모"),
    (r"이후\s*추가", "'이후 추가' 메모"),
    (r"(?:^|[\s\[(])임시(?:\s*(?:문구|삽입|값|처리|표시|메모|이미지|자료))", "'임시' 메모"),
    (r"확인\s*필요", "'확인 필요' 메모"),
    (r"수정\s*예정", "'수정 예정' 메모"),
    (r"@@", "'@@' 마커"),
    (r"\[\[", "'[[' 마커"),
    (r"\{\{", "'{{' 마커"),
)


def check_production_markers(source: SourceFile, cfg: L1Config) -> list[Finding]:
    """LINT-L1-01 제작 흔적 문자열."""
    findings: list[Finding] = []
    for raw, label in PRODUCTION_PATTERNS:
        pattern = re.compile(raw)
        for match in pattern.finditer(source.text):
            findings.append(
                Finding(
                    "LINT-L1-01",
                    Severity.BLOCK,
                    f"제작 흔적 문자열 — {label}",
                    source.location(match.start(), len(match.group(0))),
                    measured=match.group(0).strip(),
                    expected="납품물에 없음",
                )
            )
    return findings


# ---------------------------------------------------------------------------
# LINT-L1-02 라벨·구분자
# ---------------------------------------------------------------------------

_LABEL_SEPARATORS = set(" \t\n:：·,、" + "\u00a0")


def check_labels(source: SourceFile, cfg: L1Config) -> list[Finding]:
    """LINT-L1-02 라벨·구분자.

    라벨은 **줄의 첫 자리**에 있을 때만 라벨로 본다. `예시`, `자료`, `해설` 같은
    낱말은 본문에서는 그냥 낱말로 쓰이기 때문에, 줄 어디서나 잡으면 오진이 쏟아진다
    (패턴 02 §6: 오진이 수정 지시가 되면 더 큰 결함을 만든다). 줄 첫 자리 규칙은
    마크다운/표 머리 기호(`- `, `> `, `| `, `**`, `#`)까지 허용한다.
    """
    findings: list[Finding] = []
    text = source.text
    lead_re = re.compile(r"[\s>|*+\-#]*")
    for line_index, line in enumerate(source.lines):
        line_start = source.line_offset(line_index)
        lead = lead_re.match(line).end() if line else 0
        if lead >= len(line):
            continue
        for label in cfg.labels:
            if not label or not line.startswith(label, lead):
                continue
            # "정답" 이 "정답표" 의 앞부분일 때 — 더 긴 라벨이 같은 자리에서 시작하면 그쪽이 정답이다.
            if any(
                len(other) > len(label) and line.startswith(other, lead)
                for other in cfg.labels
            ):
                continue
            after_index = lead + len(label)
            after = line[after_index] if after_index < len(line) else ""
            if after and after not in _LABEL_SEPARATORS:
                findings.append(
                    Finding(
                        "LINT-L1-02",
                        Severity.BLOCK,
                        f"라벨 뒤 구분자 없음 — '{label}' 바로 뒤에 본문이 붙었습니다",
                        source.location(line_start + lead, len(label)),
                        measured=f"'{label}{after}'",
                        expected="라벨 뒤 공백 또는 콜론",
                        evidence={"뒤 글자": f"'{after}' U+{ord(after):04X}"},
                    )
                )

    for label in cfg.labels:
        if not label:
            continue
        # 라벨이 줄바꿈으로 쪼개진 경우 — 라벨은 줄바꿈 없는 단일 토큰이어야 한다.
        pieces = [
            re.escape(char) if char != " " else r"[ \t]*(?:\n[ \t]*)?"
            for char in label
        ]
        pattern = re.compile("".join(pieces))
        for match in pattern.finditer(text):
            if "\n" not in match.group(0):
                continue
            findings.append(
                Finding(
                    "LINT-L1-02",
                    Severity.BLOCK,
                    f"라벨이 줄바꿈으로 분리됨 — '{label}'",
                    source.location(match.start(), len(match.group(0))),
                    measured=match.group(0).replace("\n", "\\n"),
                    expected="라벨은 한 줄의 단일 토큰",
                )
            )
    return findings


# ---------------------------------------------------------------------------
# LINT-L1-03 괄호 안쪽 공백
# ---------------------------------------------------------------------------

_BRACKETS = (("(", ")"), ("（", "）"), ("〔", "〕"), ("[", "]"))


def check_bracket_spacing(source: SourceFile, cfg: L1Config) -> list[Finding]:
    """LINT-L1-03 괄호 안쪽 공백."""
    findings: list[Finding] = []
    text = source.text
    for opener, closer in _BRACKETS:
        open_pattern = re.compile(re.escape(opener) + r"(?P<gap>[ \t\u00a0]+)(?=\S)")
        for match in open_pattern.finditer(text):
            findings.append(
                Finding(
                    "LINT-L1-03",
                    Severity.BLOCK,
                    f"여는 괄호 뒤 공백 — '{opener}' 바로 뒤에 공백이 있습니다",
                    source.location(match.start(), len(match.group(0))),
                    measured=f"공백 {len(match.group('gap'))}자",
                    expected=f"'{opener}' 바로 뒤 공백 없음",
                    evidence={"발췌": match.group(0)[:24]},
                )
            )
        close_pattern = re.compile(r"(?<=\S)(?P<gap>[ \t\u00a0]+)" + re.escape(closer))
        for match in close_pattern.finditer(text):
            findings.append(
                Finding(
                    "LINT-L1-03",
                    Severity.BLOCK,
                    f"닫는 괄호 앞 공백 — '{closer}' 바로 앞에 공백이 있습니다",
                    source.location(match.start(), len(match.group(0))),
                    measured=f"공백 {len(match.group('gap'))}자",
                    expected=f"'{closer}' 바로 앞 공백 없음",
                    evidence={"발췌": match.group(0)[:24]},
                )
            )
    return findings


# ---------------------------------------------------------------------------
# LINT-L1-04 문자로 그린 표
# ---------------------------------------------------------------------------

_RULE_RUN = re.compile(r"[─━═]{3,}")
_BOX_SINGLE = re.compile(r"[│┃║]")
_BOX_JOINT = re.compile(r"[┌┐└┘├┤┬┴┼╔╗╚╝╠╣╦╩╬╋]")


def check_ascii_tables(source: SourceFile, cfg: L1Config) -> list[Finding]:
    """LINT-L1-04 문자로 그린 표."""
    findings: list[Finding] = []
    for match in _RULE_RUN.finditer(source.text):
        findings.append(
            Finding(
                "LINT-L1-04",
                Severity.BLOCK,
                "문자로 그린 가로 구분선 — 표는 표 객체로 그려야 열 폭이 어긋나지 않습니다",
                source.location(match.start(), len(match.group(0))),
                measured=f"'{match.group(0)[:12]}' {len(match.group(0))}자",
                expected="표 구조(또는 표 셀)",
            )
        )
    for pattern, label in ((_BOX_SINGLE, "세로 구분선"), (_BOX_JOINT, "표 연결 문자")):
        for match in pattern.finditer(source.text):
            findings.append(
                Finding(
                    "LINT-L1-04",
                    Severity.BLOCK,
                    f"문자로 그린 {label} — 표는 표 객체로 그려야 합니다",
                    source.location(match.start(), len(match.group(0))),
                    measured=match.group(0)[:12],
                    expected="표 구조(또는 표 셀)",
                )
            )
    return findings


# ---------------------------------------------------------------------------
# LINT-L1-05 토큰 밖 리터럴
# ---------------------------------------------------------------------------

_LITERAL_RE = re.compile(
    r"#[0-9a-fA-F]{3,8}\b"
    r"|rgba?\([^)]*\)"
    r"|hsla?\([^)]*\)"
    r"|\b\d*\.?\d+(?:px|pt|em|rem|mm|cm|in|ex|ch)\b"
)
_DECL_RE = re.compile(r"(?P<prop>[a-zA-Z][a-zA-Z-]*)\s*:\s*(?P<value>[^;{}\n]+)")
_TOKEN_DEF_RE = re.compile(r"--[a-zA-Z0-9_-]+\s*:\s*(?P<value>[^;{}]+)")


def _norm_literal(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def check_token_literals(source: SourceFile, cfg: L1Config) -> list[Finding]:
    """LINT-L1-05 토큰 밖 리터럴."""
    findings: list[Finding] = []
    text = source.text
    allowed = {_norm_literal(token) for token in cfg.tokens}
    for match in _TOKEN_DEF_RE.finditer(text):
        value = match.group("value")
        allowed.add(_norm_literal(value))
        for literal in _LITERAL_RE.finditer(value):
            allowed.add(_norm_literal(literal.group(0)))

    for decl in _DECL_RE.finditer(text):
        prop = decl.group("prop")
        if prop.startswith("--"):
            continue
        value = decl.group("value")
        if "var(" in value:
            continue
        for literal in _LITERAL_RE.finditer(value):
            token = literal.group(0)
            if _norm_literal(token) in allowed:
                continue
            findings.append(
                Finding(
                    "LINT-L1-05",
                    Severity.BLOCK,
                    f"토큰 밖 리터럴 — '{prop}' 에 사전에 없는 값이 있습니다",
                    source.location(decl.start("value") + literal.start(), len(token)),
                    measured=token,
                    expected="토큰(var(--…)) 또는 사전 값",
                    evidence={"속성": prop, "선언": decl.group(0).strip()[:60]},
                )
            )
    return findings


# ---------------------------------------------------------------------------
# LINT-L1-06 어휘 사전 위반
# ---------------------------------------------------------------------------

_COMPONENT_RE = re.compile(r'data-(?:component|variant)\s*=\s*"([^"]+)"')


def check_vocab(source: SourceFile, cfg: L1Config) -> list[Finding]:
    """LINT-L1-06 어휘 사전 위반 (경고)."""
    if not cfg.vocab:
        return []
    allowed = set(cfg.vocab)
    findings: list[Finding] = []
    for match in _COMPONENT_RE.finditer(source.text):
        name = match.group(1).strip()
        if not name or name in allowed:
            continue
        findings.append(
            Finding(
                "LINT-L1-06",
                Severity.WARN,
                f"사전에 없는 이름 — '{name}' (오탈자이거나, 사전을 갱신해야 할 새 이름)",
                source.location(match.start(1), len(name)),
                measured=name,
                expected=list(cfg.vocab),
            )
        )
    return findings


# ---------------------------------------------------------------------------
# LINT-L1-07 자리 표시자 미치환
# ---------------------------------------------------------------------------

DEFAULT_PLACEHOLDERS: tuple[str, ...] = (
    r"\{\{[^{}]*\}\}",
    r"\bTODO_[A-Z0-9_]+\b",
    r"◇{2,}",
    r"□{2,}",
    r"<%=.*?%>",
    r"%%[^%]+%%",
)
_EMPTY_FIELD_RE = re.compile(r"^[ \t]*[^\s:：]{1,24}[ \t]*[:：][ \t]*$", re.MULTILINE)


def check_placeholders(source: SourceFile, cfg: L1Config) -> list[Finding]:
    """LINT-L1-07 자리 표시자 미치환."""
    findings: list[Finding] = []
    for raw in DEFAULT_PLACEHOLDERS + tuple(cfg.placeholders):
        for match in re.finditer(raw, source.text):
            findings.append(
                Finding(
                    "LINT-L1-07",
                    Severity.BLOCK,
                    "치환되지 않은 자리 표시자",
                    source.location(match.start(), len(match.group(0))),
                    measured=match.group(0)[:40],
                    expected="실제 값",
                )
            )
    for match in _EMPTY_FIELD_RE.finditer(source.text):
        findings.append(
            Finding(
                "LINT-L1-07",
                Severity.BLOCK,
                "값이 비어 있는 필드 — 라벨만 있고 내용이 없습니다",
                source.location(match.start(), len(match.group(0))),
                measured=match.group(0).strip(),
                expected="값",
            )
        )
    return findings


# ---------------------------------------------------------------------------
# LINT-L1-08 한글 자모 정확성 (확장 규칙)
# ---------------------------------------------------------------------------

_COMPAT_JAMO_RUN = re.compile(r"[\u3131-\u318E]{2,}")
_DECOMPOSED_JAMO = re.compile(r"[\u1100-\u11FF]")

_JONG: dict[int, str] = {
    0x11A8: "ㄱ", 0x11A9: "ㄲ", 0x11AA: "ㄳ", 0x11AB: "ㄴ", 0x11AC: "ㄵ",
    0x11AD: "ㄶ", 0x11AE: "ㄷ", 0x11AF: "ㄹ", 0x11B0: "ㄺ", 0x11B1: "ㄻ",
    0x11B2: "ㄼ", 0x11B3: "ㄽ", 0x11B4: "ㄾ", 0x11B5: "ㄿ", 0x11B6: "\u3140",
    0x11B7: "ㅁ", 0x11B8: "ㅂ", 0x11B9: "ㅄ", 0x11BA: "ㅅ", 0x11BB: "ㅆ",
    0x11BC: "ㅇ", 0x11BD: "ㅈ", 0x11BE: "ㅊ", 0x11BF: "ㅋ", 0x11C0: "ㅌ",
    0x11C1: "ㅍ", 0x11C2: "ㅎ",
}
_JUNG = {code: chr(0x314F + (code - 0x1161)) for code in range(0x1161, 0x1176)}


def _jamo_text(char: str) -> str:
    """음절 하나를 자모 문자열로 (NFD). 한글이 아니면 그대로."""
    return unicodedata.normalize("NFD", char)


def _jamo_label(code_point: int) -> str:
    if code_point in _JONG:
        return f"{_JONG[code_point]}(U+{code_point:04X})"
    if code_point in _JUNG:
        return f"{_JUNG[code_point]}(U+{code_point:04X})"
    return f"U+{code_point:04X}"


def _is_syllable(char: str) -> bool:
    return 0xAC00 <= ord(char) <= 0xD7A3


def _syllable_diff(expected: str, actual: str) -> dict[str, str]:
    """같은 길이의 두 문자열을 음절 단위로 비교해 자모 차이를 문장으로."""
    details: dict[str, str] = {}
    for index, (want, got) in enumerate(zip(expected, actual), start=1):
        if want == got:
            continue
        want_jamo = [ord(c) for c in _jamo_text(want)]
        got_jamo = [ord(c) for c in _jamo_text(got)]
        want_labels = [_jamo_label(c) for c in want_jamo]
        got_labels = [_jamo_label(c) for c in got_jamo]
        slot = "종성" if len(want_jamo) == 3 else ("중성" if len(want_jamo) == 2 else "초성")
        details[f"{index}번째 음절({slot})"] = (
            f"기대 {want}=" + "+".join(want_labels) + " / 본문 " + got + "=" + "+".join(got_labels)
        )
    return details


def verify_terms(text: str, terms: Sequence[str], ratio_threshold: float = 0.75) -> list[tuple[str, str, int, float, dict]]:
    """표제어(정답)와 본문을 자모 단위로 대조한다.

    같은 음절 수의 창을 훑어 자모 유사도가 임계치 이상이면 "표제어와 다른 글자"로
    본다. 눈으로는 `ㄹㅎ`과 `ㄹㄱ`이 갈리지 않지만 코드포인트는 한 번에 갈린다.
    """
    results: list[tuple[str, str, int, float, dict]] = []
    for term in terms:
        if len(term) < 2 or not all(_is_syllable(c) for c in term):
            continue
        if term in text:
            continue
        best: tuple[float, int, str] | None = None
        for start in range(0, max(0, len(text) - len(term) + 1)):
            window = text[start : start + len(term)]
            if not all(_is_syllable(c) for c in window):
                continue
            score = SequenceMatcher(
                None, _jamo_text(term), _jamo_text(window)
            ).ratio()
            if best is None or score > best[0]:
                best = (score, start, window)
        if best and ratio_threshold <= best[0] < 1.0:
            score, start, window = best
            results.append((term, window, start, score, _syllable_diff(term, window)))
    return results


def check_hangul_jamo(source: SourceFile, cfg: L1Config) -> list[Finding]:
    """LINT-L1-08 한글 자모 정확성."""
    findings: list[Finding] = []
    for match in _COMPAT_JAMO_RUN.finditer(source.text):
        run = match.group(0)
        findings.append(
            Finding(
                "LINT-L1-08",
                Severity.BLOCK,
                "합성되지 않은 자모 — 호환 자모가 낱자로 남아 있습니다",
                source.location(match.start(), len(run)),
                measured=run,
                expected="완성형 음절(NFC)",
                evidence={"자모 수": len(run)},
            )
        )
    for match in _DECOMPOSED_JAMO.finditer(source.text):
        findings.append(
            Finding(
                "LINT-L1-08",
                Severity.BLOCK,
                "분해된 자모(NFD) — 완성형 음절로 합성해야 합니다",
                source.location(match.start(), 1),
                measured=f"U+{ord(match.group(0)):04X}",
                expected="완성형 음절(NFC)",
            )
        )
    for term, window, start, score, details in verify_terms(
        source.text, cfg.expected_terms, cfg.term_ratio
    ):
        findings.append(
            Finding(
                "LINT-L1-08",
                Severity.BLOCK,
                f"표제어와 자모가 다름 — 기대 '{term}' / 본문 '{window}'",
                source.location(start, len(window)),
                measured=window,
                expected=term,
                evidence={**details, "자모 유사도": round(score, 3)},
            )
        )
    return findings


RULE_CHECKS: dict[str, Callable[[SourceFile, L1Config], list[Finding]]] = {
    "LINT-L1-01": check_production_markers,
    "LINT-L1-02": check_labels,
    "LINT-L1-03": check_bracket_spacing,
    "LINT-L1-04": check_ascii_tables,
    "LINT-L1-05": check_token_literals,
    "LINT-L1-06": check_vocab,
    "LINT-L1-07": check_placeholders,
    "LINT-L1-08": check_hangul_jamo,
}
