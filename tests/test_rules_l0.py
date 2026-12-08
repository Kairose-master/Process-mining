"""L0 규칙 — 각 규칙마다 결함을 잡는 경우(fail)와 정상 데이터(pass)를 함께 둔다."""

import unittest

try:
    from ._support import make_dataset
except ImportError:  # discover -s tests 로 실행할 때
    from _support import make_dataset

from lint.rules_l0 import RULE_CHECKS


def run(rule_id, dataset):
    return RULE_CHECKS[rule_id](dataset)


class TestTotals(unittest.TestCase):
    def test_catches_sum_mismatch(self):
        ds = make_dataset(
            [{"id": 1, "amount": 1000}, {"id": 2, "amount": 1500}],
            totals={"amount": 3000},
            required=["id"],
            sum_columns=["amount"],
        )
        findings = run("LINT-L0-01", ds)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].measured, 2500)
        self.assertEqual(findings[0].expected, 3000)
        self.assertEqual(findings[0].evidence["차이"], -500)

    def test_passes_when_total_matches(self):
        ds = make_dataset(
            [{"id": 1, "amount": "1,000"}, {"id": 2, "amount": 2000}],
            totals={"amount": 3000},
            required=["id"],
            sum_columns=["amount"],
        )
        self.assertEqual(run("LINT-L0-01", ds), [])

    def test_catches_group_subtotal(self):
        ds = make_dataset(
            [
                {"id": 1, "set": "A", "amount": 100},
                {"id": 2, "set": "A", "amount": 200},
                {"id": 3, "set": "B", "amount": 400},
            ],
            totals={},
            required=["id"],
            group_column="set",
            group_totals={"amount": {"A": 350, "B": 400}},
        )
        findings = run("LINT-L0-01", ds)
        self.assertEqual(len(findings), 1)
        self.assertIn("A", findings[0].message)
        self.assertEqual(findings[0].measured, 300)


class TestUnits(unittest.TestCase):
    def test_catches_unit_outside_whitelist(self):
        ds = make_dataset(
            [{"id": 1, "amount": "1,000원"}, {"id": 2, "amount": "3달러"}],
            totals={"amount": 1000},
            required=["id"],
            units={"amount": {"allow": ["원", "만원"], "canonical": "원", "scale": {"원": 1, "만원": 10000}}},
        )
        findings = run("LINT-L0-02", ds)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].measured, "달러")

    def test_catches_conversion_total(self):
        ds = make_dataset(
            [{"id": 1, "amount": "1,000원"}, {"id": 2, "amount": "2만원"}],
            totals={"amount": 12000},
            required=["id"],
            units={"amount": {"allow": ["원", "만원"], "canonical": "원", "scale": {"원": 1, "만원": 10000}}},
        )
        findings = run("LINT-L0-02", ds)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].measured, 21000)
        self.assertEqual(findings[0].expected, 12000)

    def test_passes_after_conversion(self):
        ds = make_dataset(
            [{"id": 1, "amount": "1,000원"}, {"id": 2, "amount": "2만원"}],
            totals={"amount": 21000},
            required=["id"],
            units={"amount": {"allow": ["원", "만원"], "canonical": "원", "scale": {"원": 1, "만원": 10000}}},
        )
        self.assertEqual(run("LINT-L0-02", ds), [])


class TestKeys(unittest.TestCase):
    def test_catches_duplicate_missing_and_gap(self):
        ds = make_dataset(
            [
                {"no": 1, "id": "a"},
                {"no": 2, "id": "a"},
                {"no": 4, "id": ""},
            ],
            required=["id"],
            unique=[["id"]],
            number_col="no",
        )
        findings = run("LINT-L0-03", ds)
        messages = " ".join(f.message for f in findings)
        self.assertIn("유일 키 중복", messages)
        self.assertIn("비어 있습니다", messages)
        self.assertIn("번호 누락", messages)
        gap = [f for f in findings if "번호 누락" in f.message][0]
        self.assertEqual(gap.measured, [3])

    def test_passes_sequential_unique(self):
        ds = make_dataset(
            [{"no": 1, "id": "a"}, {"no": 2, "id": "b"}, {"no": 3, "id": "c"}],
            required=["id"],
            unique=[["id"]],
            number_col="no",
        )
        self.assertEqual(run("LINT-L0-03", ds), [])

    def test_catches_missing_column(self):
        ds = make_dataset([{"a": 1}], required=["id"])
        findings = run("LINT-L0-03", ds)
        self.assertEqual(len(findings), 1)
        self.assertIn("열이 없습니다", findings[0].message)


class TestDomain(unittest.TestCase):
    def test_catches_range_enum_and_date(self):
        ds = make_dataset(
            [
                {"id": 1, "score": 120, "type": "객관식", "day": "2026-02-30"},
                {"id": 2, "score": 80, "type": "주관식", "day": "2026-03-01"},
            ],
            required=["id"],
            ranges={"score": [0, 100]},
            enums={"type": ["객관식", "서술형"]},
            dates={"day": "iso"},
        )
        findings = run("LINT-L0-04", ds)
        messages = " ".join(f.message for f in findings)
        self.assertIn("범위 밖", messages)
        self.assertIn("열거값", messages)
        self.assertIn("날짜", messages)
        self.assertEqual(len(findings), 3)

    def test_passes_valid_domain(self):
        ds = make_dataset(
            [{"id": 1, "score": 100, "type": "객관식", "day": "2026-02-28"}],
            required=["id"],
            ranges={"score": [0, 100]},
            enums={"type": ["객관식", "서술형"]},
            dates={"day": "iso"},
        )
        self.assertEqual(run("LINT-L0-04", ds), [])


class TestVerdicts(unittest.TestCase):
    def test_catches_flipped_verdict(self):
        ds = make_dataset(
            [
                {"id": 1, "verdict": "적합", "is_correct": True, "answer": "①"},
                {"id": 2, "verdict": "적합", "is_correct": False, "answer": "②"},
            ],
            required=["id"],
            positive_verdicts=["적합"],
        )
        findings = run("LINT-L0-05", ds)
        messages = " ".join(f.message for f in findings)
        self.assertIn("어긋납니다", messages)
        self.assertIn("긍정 판정 수와 정답 수", messages)

    def test_catches_missing_verdict(self):
        ds = make_dataset(
            [{"id": 1, "verdict": "", "is_correct": True}, {"id": 2, "verdict": "부적합", "is_correct": False}],
            required=["id"],
            positive_verdicts=["적합"],
        )
        findings = run("LINT-L0-05", ds)
        self.assertEqual(len(findings), 1)
        self.assertIn("판정이 붙지 않은", findings[0].message)

    def test_passes_consistent(self):
        ds = make_dataset(
            [
                {"id": 1, "verdict": "적합", "is_correct": True},
                {"id": 2, "verdict": "부적합", "is_correct": False},
            ],
            required=["id"],
            positive_verdicts=["적합"],
        )
        self.assertEqual(run("LINT-L0-05", ds), [])


class TestReferences(unittest.TestCase):
    def test_catches_dangling_reference(self):
        ds = make_dataset(
            [{"id": 1, "ref": "g1"}, {"id": 2, "ref": "g3"}],
            required=["id"],
            refs={"ref": "glossary"},
            targets={"glossary": ["g1", "g2"]},
        )
        findings = run("LINT-L0-06", ds)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].measured, "g3")

    def test_passes_resolvable(self):
        ds = make_dataset(
            [{"id": 1, "ref": "g1, g2"}, {"id": 2, "ref": "g2"}],
            required=["id"],
            refs={"ref": "glossary"},
            targets={"glossary": ["g1", "g2"]},
        )
        self.assertEqual(run("LINT-L0-06", ds), [])


if __name__ == "__main__":
    unittest.main()
