"""L1 규칙 — 결함을 잡는 경우와 정상 텍스트를 통과시키는 경우를 함께 둔다."""

import unicodedata
import unittest

try:
    from ._support import run_l1
except ImportError:  # discover -s tests 로 실행할 때
    from _support import run_l1

from lint.rules_l1 import L1Config


class TestProductionMarkers(unittest.TestCase):
    def test_catches_markers(self):
        text = "1번 항목은 round2 에서 추가\n확인 필요: 3번 보기\nTODO: 해설 채우기\n"
        findings = run_l1("LINT-L1-01", text)
        measured = " ".join(str(f.measured) for f in findings)
        self.assertIn("round2", measured)
        self.assertIn("TODO", measured)
        self.assertIn("확인", measured)

    def test_location_is_precise(self):
        findings = run_l1("LINT-L1-01", "첫 줄\n둘째 줄 TODO 남음\n")
        self.assertEqual(findings[0].location.line, 2)
        self.assertGreater(findings[0].location.column or 0, 0)

    def test_passes_clean_text(self):
        text = "임시정부의 수립 과정을 서술하시오.\n정답 근거: 발췌 3문단\n"
        self.assertEqual(run_l1("LINT-L1-01", text), [])


class TestLabels(unittest.TestCase):
    def test_catches_missing_separator(self):
        findings = run_l1("LINT-L1-02", "정답 근거‘본문 첫 문장이다.\n")
        self.assertTrue(findings)
        self.assertTrue(any("구분자 없음" in f.message for f in findings))
        self.assertIn("‘", findings[0].measured)

    def test_catches_label_split_by_newline(self):
        findings = run_l1("LINT-L1-02", "정답\n근거: 본문\n")
        self.assertTrue(any("줄바꿈" in f.message for f in findings))

    def test_passes_with_space_or_colon(self):
        text = "정답 근거: 발췌 2문단\n정답표 3쪽\n해설 본문\n"
        self.assertEqual(run_l1("LINT-L1-02", text), [])


class TestBracketSpacing(unittest.TestCase):
    def test_catches_space_inside_brackets(self):
        findings = run_l1("LINT-L1-03", "한자 병기 ( 漢字) 와 닫는 쪽 (漢字 ).\n")
        self.assertEqual(len(findings), 2)

    def test_passes_tight_brackets(self):
        self.assertEqual(run_l1("LINT-L1-03", "한자 병기(漢字)와 숫자(3)는 정상.\n"), [])


class TestAsciiTables(unittest.TestCase):
    def test_catches_box_drawing(self):
        text = "─────\n│ 가 │ 나 │\n┼───┼───┼\n"
        findings = run_l1("LINT-L1-04", text)
        self.assertGreaterEqual(len(findings), 3)

    def test_passes_prose(self):
        self.assertEqual(run_l1("LINT-L1-04", "표는 표 객체로 그립니다. — 대시 하나는 괜찮다.\n"), [])


class TestTokenLiterals(unittest.TestCase):
    def test_catches_literal_outside_tokens(self):
        text = (
            ":root {\n  --ink: #111111;\n  --gap: 8px;\n}\n"
            ".card { color: var(--ink); padding: 8px; }\n"
            ".bad { color: #ff0000; }\n"
        )
        findings = run_l1("LINT-L1-05", text)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].measured, "#ff0000")

    def test_passes_token_references(self):
        text = (
            ":root {\n  --ink: #111111;\n  --gap: 8px;\n  --fs: 1rem;\n}\n"
            ".card { color: var(--ink); padding: 8px; font-size: var(--fs); }\n"
        )
        findings = run_l1("LINT-L1-05", text)
        self.assertEqual(findings, [], [f.measured for f in findings])


class TestVocab(unittest.TestCase):
    def test_warns_unknown_component(self):
        text = '<div data-component="Card"></div><div data-component="Cardx"></div>'
        findings = run_l1("LINT-L1-06", text, L1Config(vocab=("Card", "Button")))
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].measured, "Cardx")

    def test_passes_known_components(self):
        text = '<div data-component="Card"></div><div data-component="Button"></div>'
        self.assertEqual(run_l1("LINT-L1-06", text, L1Config(vocab=("Card", "Button"))), [])

    def test_no_vocab_means_no_judgement(self):
        text = '<div data-component="Anything"></div>'
        self.assertEqual(run_l1("LINT-L1-06", text), [])


class TestPlaceholders(unittest.TestCase):
    def test_catches_unreplaced_placeholders(self):
        text = "이름: {{name}}\n번호: ◇◇\n저자:\n"
        findings = run_l1("LINT-L1-07", text)
        measured = [str(f.measured) for f in findings]
        self.assertIn("{{name}}", measured)
        self.assertIn("◇◇", measured)
        self.assertTrue(any("저자" in m for m in measured))

    def test_passes_filled_fields(self):
        self.assertEqual(run_l1("LINT-L1-07", "이름: 홍길동\n저자: 김철수\n"), [])


class TestHangulJamo(unittest.TestCase):
    def test_catches_compatibility_jamo_run(self):
        findings = run_l1("LINT-L1-08", "받침은 ㄹㅎ 로 적혀 있다.\n")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].measured, "ㄹㅎ")

    def test_catches_decomposed_syllables(self):
        text = unicodedata.normalize("NFD", "맑게 읽다")
        findings = run_l1("LINT-L1-08", text)
        self.assertTrue(findings)
        self.assertTrue(any("NFD" in f.message for f in findings))

    def test_catches_wrong_jongseong_against_headword(self):
        cfg = L1Config(expected_terms=("맑게",))
        findings = run_l1("LINT-L1-08", "본문에는 말게 라고 적혀 있다.\n", cfg)
        self.assertEqual(len(findings), 1)
        detail = " ".join(f"{k}={v}" for k, v in findings[0].evidence.items())
        self.assertIn("U+11B0", detail)  # ㄺ
        self.assertIn("U+11AF", detail)  # ㄹ

    def test_passes_correct_text(self):
        cfg = L1Config(expected_terms=("맑게",))
        self.assertEqual(run_l1("LINT-L1-08", "본문에는 맑게 라고 적혀 있다.\n", cfg), [])


if __name__ == "__main__":
    unittest.main()
