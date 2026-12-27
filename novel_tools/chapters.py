"""Chapter length / density report.

Splits a manuscript on chapter headings such as ``第一章 …``,
``第12章 …``, ``楔子``, ``序章``, ``尾声``, ``番外 …`` or
``Chapter 3 …`` and reports per-chapter character counts
(non-whitespace characters, headings excluded) plus mean / median /
shortest / longest. Text before the first heading is reported as a
leading section when it contains non-whitespace.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from dataclasses import dataclass

from .common import read_text, run_cli

HEADING_RE = re.compile(
    r"^\s*(?:"
    r"第[0-9零一二三四五六七八九十百千两]+[章节卷回].*"
    r"|楔子.*|序章.*|序言.*|尾声.*|后记.*|番外.*"
    r"|Chapter\s+\d+.*"
    r")\s*$",
    re.MULTILINE,
)


def count_chars(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace())


@dataclass(frozen=True)
class Chapter:
    title: str
    chars: int


def split_chapters(text: str, heading_re: re.Pattern = HEADING_RE) -> list[Chapter]:
    matches = list(heading_re.finditer(text))
    if not matches:
        return [Chapter("(全文)", count_chars(text))] if text.strip() else []
    chapters: list[Chapter] = []
    lead = text[: matches[0].start()]
    if lead.strip():
        chapters.append(Chapter("(卷首)", count_chars(lead)))
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[match.end():end]
        chapters.append(Chapter(match.group(0).strip(), count_chars(body)))
    return chapters


def summarise(chapters: list[Chapter]) -> dict:
    counts = [c.chars for c in chapters]
    if not counts:
        return {"chapters": 0, "total": 0, "mean": 0, "median": 0, "min": None, "max": None}
    shortest = min(chapters, key=lambda c: c.chars)
    longest = max(chapters, key=lambda c: c.chars)
    return {
        "chapters": len(chapters),
        "total": sum(counts),
        "mean": round(statistics.fmean(counts), 1),
        "median": statistics.median(counts),
        "min": {"title": shortest.title, "chars": shortest.chars},
        "max": {"title": longest.title, "chars": longest.chars},
    }


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="章长与密度报告")
    parser.add_argument("file", help="文本文件（UTF-8/GBK 自动识别），'-' 表示 stdin")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    chapters = split_chapters(read_text(args.file))
    summary = summarise(chapters)
    if args.json:
        print(json.dumps(
            {"chapters": [c.__dict__ for c in chapters], "summary": summary},
            ensure_ascii=False, indent=2,
        ))
        return 0
    for chapter in chapters:
        print(f"{chapter.chars:>8}  {chapter.title}")
    if summary["chapters"]:
        print(
            f"\n共 {summary['chapters']} 章，总字数 {summary['total']}，"
            f"均值 {summary['mean']}，中位数 {summary['median']}，"
            f"最短 {summary['min']['title']}（{summary['min']['chars']}），"
            f"最长 {summary['max']['title']}（{summary['max']['chars']}）",
            file=sys.stderr,
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    return run_cli(_main, argv)


if __name__ == "__main__":
    raise SystemExit(main())
