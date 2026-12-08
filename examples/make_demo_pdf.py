"""예시 PDF를 만든다 — 표를 관통하는 세로선이 있는 A4 한 쪽.

실행:
    python3 examples/make_demo_pdf.py            # build/demo_bad.pdf 생성
    python3 -m lint build/demo_bad.pdf           # LINT-L2-03 이 잡힌다

실제 검수 대상 PDF가 아니라, L2 규칙이 무엇을 보는지 보여 주는 합성물이다.
"""

from __future__ import annotations

from pathlib import Path

try:
    import pymupdf
except ImportError:  # pragma: no cover
    import fitz as pymupdf  # type: ignore


def build(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)

    page.insert_text((72, 60), "Synthetic answer table (demo)", fontsize=9)

    # 표: 바깥 틀 + 2행 3열
    page.draw_rect(pymupdf.Rect(72, 100, 500, 220), color=(0, 0, 0), width=0.7)
    for y in (160,):
        page.draw_line(pymupdf.Point(72, y), pymupdf.Point(500, y), color=(0, 0, 0), width=0.7)
    for x in (214.7, 357.3):
        page.draw_line(pymupdf.Point(x, 100), pymupdf.Point(x, 220), color=(0, 0, 0), width=0.7)

    cells = [(80, 118, "A1"), (222, 118, "B1"), (365, 118, "C1"), (80, 178, "A2"), (222, 178, "B2"), (365, 178, "C2")]
    for x, y, text in cells:
        page.insert_text((x, y), text, fontsize=9)

    # 결함: 이 세로선이 표를 위아래로 관통한다 (2단 구분선이 표를 지나가는 사고)
    page.draw_line(pymupdf.Point(300, 70), pymupdf.Point(300, 320), color=(0, 0, 0), width=0.7)

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()
    return path


if __name__ == "__main__":
    target = build(Path("build/demo_bad.pdf"))
    print(f"생성: {target}")
    print(f"검사: python3 -m lint {target}")
