"""Chapter length / density report.

Splits a manuscript on chapter headings such as ``第一章 …``,
``第12章 …``, ``卷一 …``, ``上卷`` / ``上册``, ``楔子``, ``序章``, ``终章``,
``尾声``, ``番外 …`` or ``Chapter 3 …`` and reports per-chapter
character counts (non-whitespace characters, headings excluded) plus
mean / median / shortest / longest. Text before the first heading is
reported as a leading section when it contains non-whitespace.

Heading variants that used to be silently swallowed into the previous
chapter (merging two chapters and corrupting every count, with no
warning) are recognised too: volume headings without ``第``
(``卷一`` / ``上卷`` / ``下卷``), book-part headings
(``第一册`` / ``上册`` / ``下册`` -- these merged into the previous
chapter or the leading section, or left a 册-split book as one
unnamed whole), ``终章`` / ``引子`` / ``前言`` /
``大结局``, full-width digits (``第３章``), spaces inside the heading
(``第 12 章``), Markdown prefixes (``## 第一章 …``), bracketed
headings (``【第一章 …】``) and any capitalisation of ``Chapter``
(including roman numerals, ``Chapter IV``).
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from dataclasses import dataclass

from .common import ensure_manuscript_nonempty, read_text, run_cli

_NUM = r"[0-9０-９零一二三四五六七八九十百千两]+"

HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?【?\s*(?:"
    rf"第\s*{_NUM}\s*[章节卷册回部篇幕集].*"
    rf"|卷\s*{_NUM}.*"
    r"|[上中下][卷册].*"
    r"|楔子.*|序章.*|序幕.*|序言.*|引子.*|前言.*"
    r"|终章.*|大结局.*|尾声.*|后记.*|番外.*|外传.*"
    # Chapter3 / CHAPTER ４ / Chapter IV, but not "Chapterhouse":
    # digits may touch the word, roman numerals need a separator.
    rf"|(?i:chapter)(?:\s*{_NUM}|\s+[IVXivx]+(?![A-Za-z])).*"
    r")\s*$",
    re.MULTILINE,
)


def _clean_title(raw: str) -> str:
    """Strip Markdown/bracket wrappers from a matched heading line.

    Only wrappers that were actually opened are closed: a title that
    merely ends in ``】`` (``第一章 【出发】``) keeps it, while
    ``【第一章 出发】`` and ``## 第一章 出发 ##`` lose theirs.
    """
    title = raw.strip()
    markdown = title.startswith("#")
    if markdown:
        title = title.lstrip("#").strip()
    bracketed = title.startswith("【")
    if bracketed:
        title = title[1:].strip()
    if bracketed and title.endswith("】"):
        title = title[:-1].strip()
    if markdown:
        title = title.rstrip("#").strip()
    return title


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
        chapters.append(Chapter(_clean_title(match.group(0)), count_chars(body)))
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

    text = read_text(args.file)
    ensure_manuscript_nonempty(text)
    chapters = split_chapters(text)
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
