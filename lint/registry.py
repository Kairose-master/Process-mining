"""규칙 카탈로그 — ID, 계층, 차단 등급의 단일 출처.

패턴 02 §4의 카탈로그 22개 행을 그대로 옮겼고, 이 구현이 카탈로그에 아직 없는
두 규칙을 더한다(둘 다 `extension=True` 로 표시):

  * `LINT-L1-08` 한글 자모 정확성 — 패턴 02 §1이 근거로 든 `ㄹㅎ`(U+11B6) vs
    `ㄹㄱ`(U+11B0) 오진 사례를 규칙으로 고정한 것. 카탈로그 표에는 없지만
    "문서 4종 84항목" 검수에서 가장 비싼 오진이었으므로 린터에 넣는다.
  * `LINT-L2-10` 텍스트 겹침 — 같은 이유. 카탈로그의 L2-03은 "선"의 관통만 본다.

등급을 바꾸려면 여기만 고친다. 코드의 다른 곳은 이 표를 신뢰한다.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import Severity


@dataclass(frozen=True)
class Rule:
    rule_id: str
    layer: str  # "L0" | "L1" | "L2"
    title: str
    severity: Severity
    method: str = ""
    doc: str = ""
    extension: bool = False

    @property
    def number(self) -> int:
        return int(self.rule_id.rsplit("-", 1)[1])


_RAW: tuple[Rule, ...] = (
    # --- L0 데이터 ---------------------------------------------------------
    Rule("LINT-L0-01", "L0", "수치 합계·소계 일치", Severity.BLOCK,
         "항목 합 = 총계, 세트 합 = 전체",
         "선언된 총계와 행 합계를 비교한다. 그룹 소계도 같은 방식으로 검산한다."),
    Rule("LINT-L0-02", "L0", "단위·스케일 일관성", Severity.BLOCK,
         "필드별 허용 단위 화이트리스트, 환산 검산",
         "단위 화이트리스트 위반과, 정규 단위로 환산한 합계 불일치를 모두 잡는다."),
    Rule("LINT-L0-03", "L0", "키 중복·누락 (항목 번호 연속성 포함)", Severity.BLOCK,
         "스키마 필수 필드, 유일 키",
         "필수 필드 누락, 복합 키 중복, 항목 번호의 건너뜀·중복을 잡는다."),
    Rule("LINT-L0-04", "L0", "범위·도메인", Severity.BLOCK,
         "숫자 범위, 열거값 화이트리스트, 날짜 형식",
         "범위 밖 숫자, 열거값 밖 문자열, 날짜 형식·실재성 오류를 잡는다."),
    Rule("LINT-L0-05", "L0", "판정–정답 일관성", Severity.BLOCK,
         "긍정 판정을 받은 항목 수 = 정답 수, 판정 붙은 항목 = 전체",
         "행 단위로 판정과 정답 플래그가 뒤집힌 곳을 짚고, 총계도 함께 낸다."),
    Rule("LINT-L0-06", "L0", "상호 참조 무결성", Severity.BLOCK,
         "인용한 본문·표·그림·각주 id가 실존",
         "참조 값이 대상 집합에 없으면 끊긴 참조로 보고한다."),
    # --- L1 소스·텍스트 ----------------------------------------------------
    Rule("LINT-L1-01", "L1", "제작 흔적 문자열", Severity.BLOCK,
         r"round\d, TODO, FIXME, 이후 추가, 임시, 확인 필요, 수정 예정, @@, [[, {{ 정규식",
         "납품물에 남으면 신뢰를 잃는 문자열. 줄·열과 함께 보고한다."),
    Rule("LINT-L1-02", "L1", "라벨·구분자", Severity.BLOCK,
         "라벨 뒤 공백 또는 콜론 필수, 라벨은 줄바꿈 없는 단일 토큰",
         "라벨 바로 뒤에 구분자 없이 본문이 붙은 경우와, 라벨이 줄바꿈으로 쪼개진 경우."),
    Rule("LINT-L1-03", "L1", "괄호 안쪽 공백", Severity.BLOCK,
         r"\(\s+\S, \S\s+\) (한자·숫자 병기 우선)",
         "전각 괄호(（ ）)도 같은 규칙으로 본다."),
    Rule("LINT-L1-04", "L1", "문자로 그린 표", Severity.BLOCK,
         "─{3,}, │, ┼ 연속 검출",
         "박스 드로잉 문자 연속을 표로 쓰면 열 폭이 어긋나고 표는 밀린다."),
    Rule("LINT-L1-05", "L1", "토큰 밖 리터럴", Severity.BLOCK,
         "색·간격·폰트 크기 리터럴이 토큰 사전에 없음",
         "`:root`/`--token` 정의와 var() 참조는 허용하고, 남은 리터럴만 잡는다."),
    Rule("LINT-L1-06", "L1", "어휘 사전 위반", Severity.WARN,
         "사전에 없는 컴포넌트 이름·variant",
         "사전에 없는 이름은 오탈자일 수도, 새 컴포넌트일 수도 있다. 사람이 판단한다."),
    Rule("LINT-L1-07", "L1", "자리 표시자 미치환", Severity.BLOCK,
         "{{...}}, TODO_NAME, ◇◇, 빈 필드",
         "치환되지 않은 템플릿 자리와 자리표시 글리프를 함께 잡는다."),
    Rule("LINT-L1-08", "L1", "한글 자모 정확성", Severity.BLOCK,
         "NFC/NFD 혼합, 합성되지 않은 자모, 표제어 대조 시 자모 코드포인트 비교",
         "눈으로 읽으면 갈리지 않는 겹받침(ㄹㅎ U+11B6 vs ㄹㄱ U+11B0)을 코드포인트로 가른다.",
         extension=True),
    # --- L2 렌더 트리·좌표 -------------------------------------------------
    Rule("LINT-L2-01", "L2", "컨테이너 안 라벨 중복", Severity.BLOCK,
         "한 상자(bbox) 안 같은 라벨 문자열 2회 이상",
         "오려 붙이기 사고의 흔적. 컨테이너와 라벨, 횟수를 함께 낸다."),
    Rule("LINT-L2-02", "L2", "스코프 내 기호 재사용", Severity.BLOCK,
         "한 묶음 범위의 기호 집합 교집합이 비어 있지 않음",
         "같은 스코프에서 두 묶음이 같은 기호를 쓰면 독자가 다른 항목으로 읽는다."),
    Rule("LINT-L2-03", "L2", "표 관통선", Severity.BLOCK,
         "표 bbox ∩ 세로선 x 범위 ≠ ∅ (괘선이 글자를 관통하는 경우 포함)",
         "개별 객체의 유효성이 아니라 객체 사이의 교차를 본다. 관통 길이를 측정한다."),
    Rule("LINT-L2-04", "L2", "열 정렬 편차", Severity.BLOCK,
         "같은 표의 열 시작 x 편차 > 허용치",
         "행마다 열 시작이 밀리면 표가 기울어 보인다. 편차를 pt로 낸다."),
    Rule("LINT-L2-05", "L2", "말미 공백률", Severity.WARN,
         "마지막 span 아래 여백 ÷ 단 높이 > 25%",
         "고치는 방식이 배치 판단이라 경고. 비율과 마지막 줄을 함께 낸다."),
    Rule("LINT-L2-06", "L2", "자간·고아 줄", Severity.WARN,
         "어절 간 자간이 정상값의 2배 초과, 단의 마지막 줄이 어절 1개",
         "정상 어절 간격을 폰트 크기의 0.5em으로 보고 2배를 넘으면 잡는다."),
    Rule("LINT-L2-07", "L2", "행두 금칙", Severity.WARN,
         "줄 첫 글자가 조사·닫는 괄호·문장부호",
         "조사는 앞 줄이 문장부호로 끝나지 않았을 때만 잡는다(오진 억제)."),
    Rule("LINT-L2-08", "L2", "글꼴 임베드", Severity.WARN,
         "부분집합 여부, Type3 여부, 미임베드",
         "미임베드·Type3·비부분집합을 각각 다른 근거로 보고한다."),
    Rule("LINT-L2-09", "L2", "물리 여백·경계", Severity.BLOCK,
         "인쇄 영역·안전 여백 침범, 쪽 경계 넘침",
         "쪽 경계를 넘은 객체와, 지정된 안전 여백을 침범한 텍스트를 잡는다."),
    Rule("LINT-L2-10", "L2", "텍스트 겹침", Severity.BLOCK,
         "서로 다른 줄의 bbox 교차 면적 ÷ 작은 쪽 면적 > 임계치",
         "겹쳐 찍힌 글자는 읽히더라도 조판 사고다. 두 줄의 발췌와 교차 면적을 낸다.",
         extension=True),
)

RULES: dict[str, Rule] = {rule.rule_id: rule for rule in _RAW}
RULE_INDEX: dict[str, Rule] = RULES  # 모듈 밖에서 쓰는 별칭

#: 카탈로그(패턴 02 §4)에 있는 규칙 수 — 문서와 코드를 대조할 때 쓴다.
CATALOG_RULE_COUNT = sum(1 for r in _RAW if not r.extension)
#: 이 구현이 실제로 실행하는 규칙 수.
IMPLEMENTED_RULE_COUNT = len(_RAW)

LAYERS = ("L0", "L1", "L2")


def rules_by_layer(layer: str) -> list[Rule]:
    layer = layer.upper()
    return [r for r in _RAW if r.layer == layer]


def select(
    only: list[str] | None = None,
    skip: list[str] | None = None,
    layers: list[str] | None = None,
) -> list[Rule]:
    """실행할 규칙 선택. `--only` 가 있으면 그 목록만 쓴다."""
    chosen: list[Rule] = []
    only = {r.strip().upper() for r in only} if only else None
    skip = {r.strip().upper() for r in skip} if skip else set()
    layers = {l.strip().upper() for l in layers} if layers else None
    for rule in _RAW:
        if only is not None and rule.rule_id not in only and rule.layer not in only:
            continue
        if rule.rule_id in skip or rule.layer in skip:
            continue
        if layers is not None and rule.layer not in layers:
            continue
        chosen.append(rule)
    return chosen


def describe_table() -> str:
    lines = [
        f"규칙 {IMPLEMENTED_RULE_COUNT}개 "
        f"(카탈로그 {CATALOG_RULE_COUNT} + 확장 {IMPLEMENTED_RULE_COUNT - CATALOG_RULE_COUNT})"
    ]
    for layer in LAYERS:
        lines.append("")
        lines.append(f"[{layer}]")
        for rule in rules_by_layer(layer):
            mark = " *확장" if rule.extension else ""
            lines.append(
                f"  {rule.rule_id}  {rule.severity.ko}  {rule.title}{mark}"
            )
            if rule.method:
                lines.append(f"        검사: {rule.method}")
    return "\n".join(lines)
