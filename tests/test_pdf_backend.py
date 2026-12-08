"""실제 PDF 경로 — 테스트 안에서 소형 PDF를 만들어 좌표를 읽어낸다.

공개 저장소이므로 실제 검수 대상 PDF는 쓰지 않는다. 여기서 만드는 PDF는 이 테스트만을
위한 합성물이다(선 하나, 표 하나, 글자 몇 개).
"""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

try:
    from ._support import PdfBuilder, pdf_available
except ImportError:  # discover -s tests 로 실행할 때
    from _support import PdfBuilder, pdf_available

from lint import cli
from lint.engine import lint_targets
from lint.render import PdfBackendUnavailable, from_pdf
from lint.rules_l2 import L2Config, check_table_penetration


def build(path: Path, *, divider: bool) -> Path:
    builder = PdfBuilder()
    builder.text(72, 60, "Answer table", size=9)
    builder.grid(72, 100, 500, 220, rows=2, cols=3)
    builder.text(80, 118, "A1", size=9)
    builder.text(220, 118, "B1", size=9)
    builder.text(360, 118, "C1", size=9)
    builder.text(80, 178, "A2", size=9)
    builder.text(220, 178, "B2", size=9)
    builder.text(360, 178, "C2", size=9)
    if divider:
        builder.line(300, 70, 300, 320)
    return Path(builder.save(path))


@unittest.skipUnless(pdf_available(), "PyMuPDF 없음")
class TestPdfAdapter(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_reads_text_and_table(self):
        doc = from_pdf(build(self.tmp / "table.pdf", divider=False))
        self.assertEqual(len(doc.pages), 1)
        self.assertTrue(any("A1" in line.text for line in doc.pages[0].lines))
        self.assertEqual(len(doc.pages[0].tables), 1)

    def test_detects_divider_through_table(self):
        doc = from_pdf(build(self.tmp / "bad.pdf", divider=True))
        findings = check_table_penetration(doc, L2Config())
        self.assertEqual(len(findings), 1)
        self.assertIn("표를 관통", findings[0].message)
        self.assertGreater(findings[0].measured, 100)

    def test_clean_table_passes_penetration(self):
        doc = from_pdf(build(self.tmp / "clean.pdf", divider=False))
        self.assertEqual(check_table_penetration(doc, L2Config()), [])

    def test_detects_overlapping_text(self):
        builder = PdfBuilder()
        builder.text(100, 200, "duplicated line", size=10)
        builder.text(100, 200, "duplicated line", size=10)
        path = Path(builder.save(self.tmp / "overlap.pdf"))
        report = lint_targets([path])
        self.assertTrue(any(f.rule_id == "LINT-L2-10" for f in report.blocks))

    def test_detects_page_overflow(self):
        builder = PdfBuilder()
        builder.text(80, 100, "inside the page", size=10)
        # PDF 기록기가 글자는 쪽 경계에서 잘라내므로, 경계를 넘는 도형으로 검사한다.
        builder.line(500, 300, 700, 300)
        path = Path(builder.save(self.tmp / "overflow.pdf"))
        report = lint_targets([path])
        self.assertTrue(any(f.rule_id == "LINT-L2-09" for f in report.blocks))

    def test_reports_unembedded_font(self):
        path = build(self.tmp / "font.pdf", divider=False)
        report = lint_targets([path])
        warns = [f for f in report.warns if f.rule_id == "LINT-L2-08"]
        self.assertTrue(warns)
        self.assertTrue(any("미임베드" in w.message for w in warns))

    def test_korean_text_roundtrip(self):
        builder = PdfBuilder()
        builder.text(80, 100, "정답 근거 본문", size=10, korean=True)
        path = Path(builder.save(self.tmp / "korean.pdf"))
        doc = from_pdf(path)
        texts = " ".join(line.text for line in doc.pages[0].lines)
        self.assertIn("정답", texts)


class TestFallback(unittest.TestCase):
    def test_missing_backend_raises_clear_error(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "x.pdf"
        path.write_bytes(b"%PDF-1.4\n")
        with mock.patch.dict(sys.modules, {"pymupdf": None, "fitz": None}):
            with self.assertRaises(PdfBackendUnavailable) as ctx:
                from_pdf(path)
        self.assertIn("PyMuPDF", str(ctx.exception))


@unittest.skipUnless(pdf_available(), "PyMuPDF 없음")
class TestPdfCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_failing_pdf_exits_one(self):
        path = build(self.tmp / "bad.pdf", divider=True)
        code, out, _ = self.run_cli([str(path)])
        self.assertEqual(code, 1)
        self.assertIn("LINT-L2-03", out)

    def test_warn_only_pdf_exits_zero(self):
        builder = PdfBuilder()
        builder.text(80, 100, "only an unembedded base14 font here", size=10)
        path = Path(builder.save(self.tmp / "warn.pdf"))
        code, out, _ = self.run_cli([str(path)])
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
