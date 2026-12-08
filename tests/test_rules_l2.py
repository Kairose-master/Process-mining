"""L2 규칙 — 좌표 딕셔너리 픽스처로 결함/정상을 함께 검증한다.

좌표를 직접 넣는 이유: 규칙이 보는 것이 "객체 사이의 관계"이므로, PDF 렌더러의
부수 효과 없이 관계만 재현하는 편이 판정을 정확히 고정한다. 실제 PDF 경로는
`test_pdf_backend.py` 에서 따로 확인한다.
"""

import unittest

try:
    from ._support import (
        horizontal_line,
        make_line,
        make_page,
        rect,
        run_l2,
        table,
        vertical_line,
    )
except ImportError:  # discover -s tests 로 실행할 때
    from _support import (
        horizontal_line,
        make_line,
        make_page,
        rect,
        run_l2,
        table,
        vertical_line,
    )

from lint.rules_l2 import L2Config


def doc(*pages, **extra):
    data = {"pages": list(pages)}
    data.update(extra)
    return data


class TestContainerLabels(unittest.TestCase):
    def test_catches_duplicate_label_in_container(self):
        page = make_page(
            lines=[make_line("정답 근거", 100, 100), make_line("정답 근거", 100, 140)],
            containers=[[90, 80, 400, 200]],
        )
        findings = run_l2("LINT-L2-01", doc(page))
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].measured, 2)

    def test_passes_distinct_labels(self):
        page = make_page(
            lines=[make_line("정답 근거", 100, 100), make_line("해설", 100, 140)],
            containers=[[90, 80, 400, 200]],
        )
        self.assertEqual(run_l2("LINT-L2-01", doc(page)), [])

    def test_same_label_in_different_containers_is_fine(self):
        page = make_page(
            lines=[make_line("정답 근거", 100, 100), make_line("정답 근거", 100, 400)],
            containers=[[90, 80, 400, 200], [90, 380, 400, 500]],
        )
        self.assertEqual(run_l2("LINT-L2-01", doc(page)), [])


class TestSymbolReuse(unittest.TestCase):
    def test_catches_shared_symbol(self):
        data = doc(
            make_page(),
            symbol_scopes=[
                {
                    "name": "p1 표1",
                    "groups": [
                        {"label": "1행", "text": "① 가 ② 나"},
                        {"label": "2행", "text": "① 다 ③ 라"},
                    ],
                }
            ],
        )
        findings = run_l2("LINT-L2-02", data)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].measured, ["①"])

    def test_passes_distinct_symbols(self):
        data = doc(
            make_page(),
            symbol_scopes=[
                {
                    "name": "p1 표1",
                    "groups": [
                        {"label": "1행", "text": "① 가"},
                        {"label": "2행", "text": "② 나"},
                    ],
                }
            ],
        )
        self.assertEqual(run_l2("LINT-L2-02", data), [])


class TestTablePenetration(unittest.TestCase):
    def cells(self):
        return [
            [[100, 100, 250, 140], [250, 100, 400, 140]],
            [[100, 140, 250, 180], [250, 140, 400, 180]],
        ]

    def test_catches_divider_through_table(self):
        page = make_page(tables=[table(self.cells())], shapes=[vertical_line(300, 40, 400)])
        findings = run_l2("LINT-L2-03", doc(page))
        self.assertEqual(len(findings), 1)
        self.assertIn("표를 관통", findings[0].message)
        self.assertEqual(findings[0].measured, 80.0)

    def test_passes_cell_divider(self):
        page = make_page(tables=[table(self.cells())], shapes=[vertical_line(250, 110, 170)])
        self.assertEqual(run_l2("LINT-L2-03", doc(page)), [])

    def test_passes_divider_outside_table(self):
        page = make_page(tables=[table(self.cells())], shapes=[vertical_line(80, 20, 700)])
        self.assertEqual(run_l2("LINT-L2-03", doc(page)), [])

    def test_catches_rule_crossing_glyphs(self):
        page = make_page(
            lines=[make_line("본문 첫 글자", 100, 200, size=10)],
            shapes=[horizontal_line(206, 100, 200)],
        )
        findings = run_l2("LINT-L2-03", doc(page))
        self.assertEqual(len(findings), 1)
        self.assertIn("글자를 관통", findings[0].message)


class TestColumnAlignment(unittest.TestCase):
    def test_catches_drift(self):
        cells = [
            [[100, 100, 180, 120], [200, 100, 280, 120]],
            [[110, 120, 190, 140], [200, 120, 280, 140]],
        ]
        findings = run_l2("LINT-L2-04", doc(make_page(tables=[table(cells)])))
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].measured, 10.0)
        self.assertEqual(findings[0].evidence["열"], 1)

    def test_passes_aligned(self):
        cells = [
            [[100, 100, 180, 120], [200, 100, 280, 120]],
            [[100, 120, 180, 140], [200, 120, 280, 140]],
        ]
        self.assertEqual(run_l2("LINT-L2-04", doc(make_page(tables=[table(cells)]))), [])


class TestTrailingWhitespace(unittest.TestCase):
    def test_catches_short_column(self):
        page = make_page(
            lines=[
                make_line("첫 줄입니다", 72, 80),
                make_line("둘째 줄입니다", 72, 120),
                make_line("셋째 줄입니다", 72, 160),
            ],
            text_area=[72, 72, 523, 770],
        )
        findings = run_l2("LINT-L2-05", doc(page))
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].severity.value, "warn")

    def test_passes_full_column(self):
        page = make_page(
            lines=[
                make_line("첫 줄입니다", 72, 80),
                make_line("둘째 줄입니다", 72, 400),
                make_line("셋째 줄입니다", 72, 756),
            ],
            text_area=[72, 72, 523, 770],
        )
        self.assertEqual(run_l2("LINT-L2-05", doc(page)), [])


class TestSpacing(unittest.TestCase):
    def test_catches_wide_word_gap(self):
        page = make_page(lines=[make_line("가나 다라", 72, 100, size=10, space_gap=20)])
        findings = run_l2("LINT-L2-06", doc(page))
        self.assertEqual(len(findings), 1)
        self.assertIn("자간", findings[0].message)

    def test_passes_normal_gap(self):
        page = make_page(lines=[make_line("가나 다라", 72, 100, size=10, space_gap=5)])
        self.assertEqual(run_l2("LINT-L2-06", doc(page)), [])

    def test_catches_orphan_line(self):
        page = make_page(
            lines=[
                make_line("첫 줄은 여러 어절입니다", 72, 80),
                make_line("둘째 줄도 여러 어절입니다", 72, 120),
                make_line("끝.", 72, 160),
            ],
            text_area=[72, 72, 523, 770],
        )
        findings = run_l2("LINT-L2-06", doc(page))
        self.assertTrue(any("고아 줄" in f.message for f in findings))

    def test_table_cell_text_is_not_a_column(self):
        """표 셀 글자를 단 흐름으로 읽으면 “고아 줄”이 쏟아진다 — 본문만 본다."""
        cells = [[[72, 200, 200, 230], [200, 200, 330, 230]]]
        page = make_page(
            lines=[make_line("A1", 80, 210), make_line("B1", 210, 210)],
            tables=[table(cells, [['A1', 'B1']])],
            text_area=[72, 72, 523, 770],
        )
        self.assertEqual(run_l2("LINT-L2-06", doc(page)), [])
        self.assertEqual(run_l2("LINT-L2-05", doc(page)), [])


class TestLineStart(unittest.TestCase):
    def test_catches_josa_start(self):
        page = make_page(lines=[make_line("문장이 이어지고", 72, 100), make_line("은 다음 줄", 72, 120)])
        findings = run_l2("LINT-L2-07", doc(page))
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].measured, "은")

    def test_catches_punctuation_start(self):
        page = make_page(lines=[make_line("문장이 끝나고", 72, 100), make_line(", 이어짐", 72, 120)])
        findings = run_l2("LINT-L2-07", doc(page))
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].measured, ",")

    def test_passes_after_sentence_end(self):
        page = make_page(lines=[make_line("문장이 끝난다.", 72, 100), make_line("은 다음 줄", 72, 120)])
        self.assertEqual(run_l2("LINT-L2-07", doc(page)), [])

    def test_passes_independent_line(self):
        page = make_page(lines=[make_line("문장이 이어지고", 72, 100), make_line("다음 줄은 새 문장", 72, 120)])
        self.assertEqual(run_l2("LINT-L2-07", doc(page)), [])


class TestFontEmbed(unittest.TestCase):
    def test_warns_missing_embed(self):
        data = doc(make_page(), fonts=[{"basefont": "Body", "type": "TrueType", "embedded": False}])
        findings = run_l2("LINT-L2-08", data)
        self.assertEqual(len(findings), 1)
        self.assertIn("미임베드", findings[0].message)

    def test_warns_type3_and_unsubset_cjk(self):
        data = doc(
            make_page(),
            fonts=[
                {"basefont": "GFGHIJ+Sketchy", "type": "Type3", "embedded": True},
                {"basefont": "Dotum", "type": "Type0", "embedded": True, "subset": False},
            ],
        )
        findings = run_l2("LINT-L2-08", data)
        self.assertEqual(len(findings), 2)

    def test_passes_subset_embedded(self):
        data = doc(
            make_page(),
            fonts=[{"basefont": "ABCDEF+Body", "type": "TrueType", "embedded": True, "subset": True}],
        )
        self.assertEqual(run_l2("LINT-L2-08", data), [])


class TestPageBounds(unittest.TestCase):
    def test_catches_text_beyond_page(self):
        page = make_page(lines=[make_line("넘치는 줄", 560, 100, size=10)], width=595, height=842)
        findings = run_l2("LINT-L2-09", doc(page))
        self.assertEqual(len(findings), 1)
        self.assertIn("쪽 경계", findings[0].message)

    def test_catches_safety_margin_violation(self):
        page = make_page(lines=[make_line("여백 침범", 20, 100, size=10)], width=595, height=842)
        findings = run_l2("LINT-L2-09", doc(page), L2Config(safety_margins=(30.0, 30.0, 30.0, 30.0)))
        self.assertEqual(len(findings), 1)
        self.assertIn("안전 여백", findings[0].message)

    def test_passes_inside_margins(self):
        page = make_page(lines=[make_line("정상 줄", 72, 100, size=10)], width=595, height=842)
        self.assertEqual(
            run_l2("LINT-L2-09", doc(page), L2Config(safety_margins=(30.0, 30.0, 30.0, 30.0))), []
        )

    def test_catches_shape_beyond_page(self):
        page = make_page(shapes=[vertical_line(600, 100, 200)], width=595, height=842)
        findings = run_l2("LINT-L2-09", doc(page))
        self.assertEqual(len(findings), 1)
        self.assertIn("도형", findings[0].message)


class TestTextOverlap(unittest.TestCase):
    def test_catches_overlapping_lines(self):
        page = make_page(lines=[make_line("겹친 줄", 100, 100), make_line("겹친 줄", 100, 100)])
        findings = run_l2("LINT-L2-10", doc(page))
        self.assertEqual(len(findings), 1)
        self.assertIn("겹쳐", findings[0].message)

    def test_passes_separate_lines(self):
        page = make_page(lines=[make_line("첫 줄", 100, 100), make_line("둘째 줄", 100, 130)])
        self.assertEqual(run_l2("LINT-L2-10", doc(page)), [])


if __name__ == "__main__":
    unittest.main()
