"""CLI — 종료 코드, 출력 형식, 규칙 선택, 스펙 적용."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from lint import cli

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = REPO_ROOT / "examples"


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class TestCliBasics(unittest.TestCase):
    def test_list_rules(self):
        code, out, _ = run_cli(["--list-rules"])
        self.assertEqual(code, 0)
        self.assertIn("규칙 24개", out)
        self.assertIn("LINT-L0-01", out)
        self.assertIn("LINT-L2-10", out)

    def test_without_targets_is_usage_error(self):
        code, out, _ = run_cli([])
        self.assertEqual(code, 2)
        self.assertIn("usage", out.lower())

    def test_missing_file_is_usage_error(self):
        code, _, err = run_cli(["does/not/exist.md"])
        self.assertEqual(code, 2)
        self.assertIn("파일이 없습니다", err)

    def test_unknown_extension_is_usage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.bin"
            path.write_text("binary-ish", encoding="utf-8")
            code, _, err = run_cli([str(path)])
        self.assertEqual(code, 2)
        self.assertIn("확장자", err)


class TestExampleFixtures(unittest.TestCase):
    """README 의 예시 명령이 실제로 그렇게 동작하는지 고정한다."""

    def test_bad_data_fails(self):
        code, out, _ = run_cli([str(EXAMPLES / "data" / "answers_bad.json")])
        self.assertEqual(code, 1)
        self.assertIn("LINT-L0-01", out)
        self.assertIn("판정: 실패", out)

    def test_ok_data_passes(self):
        code, out, _ = run_cli([str(EXAMPLES / "data" / "answers_ok.json")])
        self.assertEqual(code, 0, out)
        self.assertIn("규칙이 잡을 수 있는 결함 없음", out)

    def test_bad_source_fails_on_expected_rules(self):
        code, out, _ = run_cli([str(EXAMPLES / "source" / "label_bad.md")])
        self.assertEqual(code, 1)
        for rule_id in ("LINT-L1-01", "LINT-L1-02", "LINT-L1-03", "LINT-L1-04", "LINT-L1-07", "LINT-L1-08"):
            self.assertIn(rule_id, out)

    def test_ok_source_passes(self):
        code, out, _ = run_cli([str(EXAMPLES / "source" / "label_ok.md")])
        self.assertEqual(code, 0, out)

    def test_bad_render_fails(self):
        code, out, _ = run_cli([str(EXAMPLES / "render" / "table_bad.json")])
        self.assertEqual(code, 1)
        for rule_id in ("LINT-L2-01", "LINT-L2-02", "LINT-L2-03", "LINT-L2-04", "LINT-L2-07", "LINT-L2-09", "LINT-L2-10"):
            self.assertIn(rule_id, out)

    def test_ok_render_passes(self):
        code, out, _ = run_cli([str(EXAMPLES / "render" / "table_ok.json")])
        self.assertEqual(code, 0, out)


class TestFormatsAndOptions(unittest.TestCase):
    def test_json_format(self):
        code, out, _ = run_cli(["--format", "json", str(EXAMPLES / "data" / "answers_bad.json")])
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(data["counts"]["block"] > 0, True)
        self.assertEqual(data["targets"][0]["layer"], "L0")

    def test_markdown_format(self):
        code, out, _ = run_cli(["--format", "markdown", str(EXAMPLES / "render" / "table_bad.json")])
        self.assertEqual(code, 1)
        self.assertIn("| 등급 | 규칙 |", out)

    def test_only_limits_rules_run(self):
        code, out, _ = run_cli(
            ["--format", "json", "--only", "LINT-L2-10", str(EXAMPLES / "render" / "table_bad.json")]
        )
        data = json.loads(out)
        self.assertEqual(data["rules_run"], ["LINT-L2-10"])
        self.assertEqual(code, 1)

    def test_skip_all_rules_is_usage_error(self):
        code, _, err = run_cli(["--skip", "L1", str(EXAMPLES / "source" / "label_bad.md")])
        self.assertEqual(code, 2)
        self.assertIn("선택된 규칙이 없습니다", err)

    def test_skip_removes_rule_from_run(self):
        code, out, _ = run_cli(
            ["--format", "json", "--skip", "LINT-L1-08", str(EXAMPLES / "source" / "label_bad.md")]
        )
        data = json.loads(out)
        self.assertNotIn("LINT-L1-08", data["rules_run"])
        self.assertEqual(len(data["rules_run"]), 7)
        self.assertEqual(code, 1)

    def test_fail_on_warn(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "warn.md"
            path.write_text('<div data-component="Unknown"></div>\n', encoding="utf-8")
            spec = Path(tmp) / "spec.json"
            spec.write_text(json.dumps({"l1": {"vocab": ["Card"]}}), encoding="utf-8")
            code, out, _ = run_cli(["--fail-on", "warn", "--spec", str(spec), str(path)])
            self.assertEqual(code, 1)
            self.assertIn("LINT-L1-06", out)
            code, _, _ = run_cli(["--spec", str(spec), str(path)])
            self.assertEqual(code, 0)

    def test_fail_on_never(self):
        code, _, _ = run_cli(["--fail-on", "never", str(EXAMPLES / "data" / "answers_bad.json")])
        self.assertEqual(code, 0)

    def test_json_out_writes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "report.json"
            code, _, _ = run_cli(["--quiet", "--json-out", str(out_path), str(EXAMPLES / "data" / "answers_bad.json")])
            self.assertEqual(code, 1)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertIn("findings", data)

    def test_quiet_prints_one_line(self):
        code, out, _ = run_cli(["--quiet", str(EXAMPLES / "data" / "answers_bad.json")])
        self.assertEqual(code, 1)
        self.assertEqual(len(out.strip().splitlines()), 1)
        self.assertIn("실패", out)

    def test_layer_filter_without_matching_target(self):
        code, _, err = run_cli(
            ["--layer", "L1", str(EXAMPLES / "data" / "answers_bad.json")]
        )
        self.assertEqual(code, 2)
        self.assertIn("--layer", err)

    def test_spec_applies_expected_terms(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "body.md"
            path.write_text("본문에는 말게 라고 적혀 있다.\n", encoding="utf-8")
            spec = Path(tmp) / "spec.json"
            spec.write_text(json.dumps({"l1": {"expected_terms": ["맑게"]}}), encoding="utf-8")
            code, out, _ = run_cli(["--spec", str(spec), str(path)])
            self.assertEqual(code, 1)
            self.assertIn("LINT-L1-08", out)


class TestNotes(unittest.TestCase):
    def test_missing_table_is_reported_as_a_note_not_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "render.json"
            path.write_text(
                json.dumps(
                    {
                        "pages": [
                            {
                                "page": 1,
                                "width": 595,
                                "height": 842,
                                "lines": [{"text": "본문 한 줄입니다", "bbox": [72, 80, 200, 92]}],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            code, out, _ = run_cli([str(path)])
        self.assertEqual(code, 0)
        self.assertIn("표가 검출되지 않아", out)


class TestMixedTargets(unittest.TestCase):
    def test_two_layers_in_one_run(self):
        code, out, _ = run_cli(
            [
                "--format",
                "json",
                str(EXAMPLES / "data" / "answers_ok.json"),
                str(EXAMPLES / "source" / "label_ok.md"),
                str(EXAMPLES / "render" / "table_ok.json"),
            ]
        )
        data = json.loads(out)
        self.assertEqual(code, 0, out)
        self.assertEqual(data["counts"]["targets"], 3)
        layers = {target["layer"] for target in data["targets"]}
        self.assertEqual(layers, {"L0", "L1", "L2"})
        self.assertEqual(len(data["rules_run"]), 24)


if __name__ == "__main__":
    unittest.main()
