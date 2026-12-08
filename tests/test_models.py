"""자료구조·리포터 — 판정과 근거가 함께 남는지, 등급이 표와 어긋나면 막는지."""

import json
import unittest

from lint.models import Finding, LintReport, Location, Severity, format_value, render_json, render_markdown, render_text


class TestSeverity(unittest.TestCase):
    def test_parse_accepts_korean_and_english(self):
        self.assertIs(Severity.parse("block"), Severity.BLOCK)
        self.assertIs(Severity.parse("오류"), Severity.BLOCK)
        self.assertIs(Severity.parse("WARN"), Severity.WARN)
        self.assertIs(Severity.parse("경고"), Severity.WARN)

    def test_parse_rejects_unknown(self):
        with self.assertRaises(ValueError):
            Severity.parse("critical")


class TestFormatValue(unittest.TestCase):
    def test_numbers_and_lists(self):
        self.assertEqual(format_value(1200), "1,200")
        self.assertEqual(format_value(3.5), "3.5")
        self.assertEqual(format_value(["a", "b"]), "a, b")
        self.assertEqual(format_value(None), "—")

    def test_long_values_are_trimmed(self):
        self.assertTrue(format_value("x" * 400, max_len=20).endswith("…"))


class TestLocation(unittest.TestCase):
    def test_describe_contains_layer_specific_parts(self):
        location = Location(layer="L2", path="a.pdf", page=3, region="좌단", bbox=(1.0, 2.0, 3.0, 4.0))
        text = location.describe()
        self.assertIn("a.pdf", text)
        self.assertIn("p.3", text)
        self.assertIn("bbox", text)

    def test_describe_handles_empty(self):
        self.assertEqual(Location().describe(), "(위치 미상)")


class TestReport(unittest.TestCase):
    def make_report(self):
        report = LintReport(rules_run=["LINT-L0-01", "LINT-L1-03"])
        report.add_target("data.json", "L0", "a" * 64, size=10)
        report.add(
            Finding(
                "LINT-L0-01",
                Severity.BLOCK,
                "합계 불일치",
                Location(layer="L0", path="data.json", record="7"),
                measured=1200,
                expected=1000,
            )
        )
        return report

    def test_add_rejects_unknown_rule(self):
        report = self.make_report()
        with self.assertRaises(ValueError):
            report.add(Finding("LINT-X-99", Severity.BLOCK, "?"))
        with self.assertRaises(ValueError):
            report.add(Finding("LINT-L0-99", Severity.BLOCK, "?"))

    def test_add_rejects_severity_mismatch(self):
        report = self.make_report()
        with self.assertRaises(ValueError):
            report.add(Finding("LINT-L1-06", Severity.BLOCK, "경고 규칙을 오류로"))

    def test_counts_and_passed(self):
        report = self.make_report()
        self.assertEqual(report.counts()["block"], 1)
        self.assertFalse(report.passed("block"))
        self.assertFalse(report.passed("warn"))
        empty = LintReport(rules_run=["LINT-L0-01"])
        self.assertTrue(empty.passed("warn"))

    def test_warn_only_passes_block_gate(self):
        report = LintReport(rules_run=["LINT-L1-06"])
        report.add(Finding("LINT-L1-06", Severity.WARN, "사전에 없는 이름"))
        self.assertTrue(report.passed("block"))
        self.assertFalse(report.passed("warn"))

    def test_run_id_is_stable_and_content_bound(self):
        first = self.make_report().run_id()
        second = self.make_report().run_id()
        self.assertEqual(first, second)
        other = self.make_report()
        other.add_target("other.json", "L1", "b" * 64)
        self.assertNotEqual(first, other.run_id())

    def test_text_report_has_judgement_and_evidence(self):
        text = render_text(self.make_report())
        self.assertIn("LINT-L0-01", text)
        self.assertIn("측정 1,200", text)
        self.assertIn("기대 1,000", text)
        self.assertIn("판정: 실패", text)
        self.assertIn("L3", text)  # 한계 문구

    def test_text_report_pass_wording_is_limited(self):
        report = LintReport(rules_run=["LINT-L0-01"])
        text = render_text(report)
        self.assertIn("규칙이 잡을 수 있는 결함 없음", text)
        self.assertIn("사람 검수 면제가 아니다", text)

    def test_json_report_roundtrip(self):
        payload = render_json(self.make_report())
        data = json.loads(payload)
        self.assertEqual(data["schema"], "process-mining-lint/1")
        self.assertEqual(data["findings"][0]["rule_id"], "LINT-L0-01")
        self.assertEqual(data["findings"][0]["location"]["record"], "7")
        self.assertEqual(len(data["run_id"]), 16)

    def test_markdown_report_has_table(self):
        markdown = render_markdown(self.make_report())
        self.assertIn("| 등급 | 규칙 |", markdown)
        self.assertIn("LINT-L0-01", markdown)

    def test_notes_are_reported(self):
        report = self.make_report()
        report.note("표가 검출되지 않아 L2-03 은 대상이 없습니다")
        self.assertIn("표가 검출되지 않아", render_text(report))


if __name__ == "__main__":
    unittest.main()
