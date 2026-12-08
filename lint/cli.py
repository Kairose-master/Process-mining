"""CLI — `python3 -m lint`.

종료 코드: BLOCK 위반이 있으면 1, 통과(경고만 포함) 0, 사용 오류 2.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .engine import LintUsageError, RunConfig, lint_targets
from .models import render_json, render_markdown, render_text
from .registry import describe_table

EPILOG = """\
예시:
  python3 -m lint examples/data/answers_bad.json
  python3 -m lint --format json docs/body.md > lint.json
  python3 -m lint --only L1 examples/source/label_bad.md
  python3 -m lint --list-rules
  python3 -m lint --spec lint.spec.json --fail-on warn build/render.json
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m lint",
        description="패턴 02 — 결정론적 린터 (L0 데이터 / L1 소스 / L2 렌더 좌표)",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("targets", nargs="*", help="검사할 파일 (.json/.csv → L0, .md/.txt/.html → L1, .pdf/좌표 JSON → L2)")
    parser.add_argument("--format", choices=("text", "json", "markdown"), default="text", help="출력 형식 (기본 text)")
    parser.add_argument("--layer", action="append", choices=("L0", "L1", "L2", "l0", "l1", "l2"), help="이 계층만 실행 (여러 번 가능)")
    parser.add_argument("--only", help="실행할 규칙 ID 또는 계층 (쉼표 구분, 예: LINT-L1-03,L2)")
    parser.add_argument("--skip", help="건너뛸 규칙 ID 또는 계층 (쉼표 구분)")
    parser.add_argument("--spec", help="스펙 JSON 경로 ({l0:{...}, l1:{...}, l2:{...}})")
    parser.add_argument("--fail-on", choices=("block", "warn", "never"), default="block", help="실패로 볼 등급 (기본 block)")
    parser.add_argument("--json-out", help="결과 JSON 을 파일로도 저장")
    parser.add_argument("--quiet", action="store_true", help="요약만 출력")
    parser.add_argument("--list-rules", action="store_true", help="규칙 카탈로그 출력")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _split(value: str | None) -> list[str] | None:
    if not value:
        return None
    return [part.strip() for part in value.split(",") if part.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_rules:
        print(describe_table())
        return 0
    if not args.targets:
        parser.print_help()
        return 2

    config = RunConfig(
        only=_split(args.only),
        skip=_split(args.skip),
        layers=[layer.upper() for layer in args.layer] if args.layer else None,
    )
    try:
        report = lint_targets(args.targets, config, args.spec)
    except (LintUsageError, ValueError, FileNotFoundError) as exc:
        print(f"린터를 실행할 수 없습니다: {exc}", file=sys.stderr)
        return 2

    if args.quiet:
        counts = report.counts()
        verdict = "실패" if counts["block"] else "통과"
        print(f"{verdict}: 오류 {counts['block']} · 경고 {counts['warn']} · 대상 {counts['targets']}개 · 실행 ID {report.run_id()}")

    if args.format == "json":
        text = render_json(report)
    elif args.format == "markdown":
        text = render_markdown(report)
    else:
        text = render_text(report)
    if not args.quiet:
        print(text)

    if args.json_out:
        Path(args.json_out).write_text(render_json(report), encoding="utf-8")

    if args.fail_on == "never":
        return 0
    return 0 if report.passed(args.fail_on) else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
