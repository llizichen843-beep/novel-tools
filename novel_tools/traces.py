"""Scan a manuscript for editorial / meta traces that should not ship.

Examples: references to "下一章" / "前一章" / "这一章", author-viewpoint
phrases such as "全书" or "伏笔在此", and leftover TODO markers.

The default word list is deliberately small and editable: pass
``--patterns FILE`` (one phrase per line, ``#`` starts a comment) to
replace it, or ``--extra PHRASE`` (repeatable) to extend it.

Story-internal uses that a human has already judged fine (e.g. a
character saying "全书上下都找遍了") can be allowlisted with
``--allow PHRASE`` (repeatable) or ``--allow-file FILE`` (same
one-phrase-per-line format): a hit is suppressed only when it lies
fully inside an occurrence of an allowlisted phrase on the same line,
so the same pattern elsewhere still reports.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass

from .common import (
    InputError,
    ensure_manuscript_nonempty,
    ensure_single_stdin,
    read_text,
    run_cli,
)

DEFAULT_PATTERNS: tuple[str, ...] = (
    "下一章",
    "前一章",
    "上一章",
    "这一章",
    "本章",
    "全书",
    "伏笔在此",
    "伏笔",
    "作者注",
    "作者的话",
    "编辑注",
    "此处省略",
    "待补",
    "待定",
    "TODO",
    "FIXME",
)


@dataclass(frozen=True)
class Hit:
    line: int  # 1-based
    column: int  # 1-based, in characters
    pattern: str
    context: str


def load_phrase_file(path: str) -> list[str]:
    """Read one phrase per line; blank lines and ``#`` comments are skipped."""
    # read_text strips a BOM (it would otherwise stick to the first
    # phrase, which then never matches) and accepts GBK phrase files.
    phrases = []
    for raw in read_text(path).splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            phrases.append(line)
    return phrases


def load_patterns(path: str) -> list[str]:
    return load_phrase_file(path)


def _allow_spans(line: str, allow) -> list[tuple[int, int]]:
    """Half-open [start, end) spans of every allowlisted phrase in *line*.

    Overlapping occurrences are all collected, so containment checks do
    not depend on which occurrence happens to be found first.
    """
    spans: list[tuple[int, int]] = []
    for phrase in allow:
        if not phrase:
            continue
        start = 0
        while True:
            idx = line.find(phrase, start)
            if idx < 0:
                break
            spans.append((idx, idx + len(phrase)))
            start = idx + 1
    return spans


def scan_traces_detailed(
    text: str,
    patterns=DEFAULT_PATTERNS,
    context_chars: int = 20,
    allow=(),
) -> tuple[list[Hit], int]:
    """Return (hits, suppressed_count) in reading order.

    Overlapping patterns (e.g. "伏笔在此" and "伏笔") each report their
    own hit, so a longer, more specific match is never hidden. The
    same pattern listed twice, though -- a duplicated line in a
    ``--patterns`` file, or ``--extra`` repeating a default word --
    reports each occurrence once: it used to emit identical hits and
    double the count (and the suppressed count). Overlapping
    occurrences of the same pattern each report too -- "呵呵" occurs
    at columns 1 and 2 of "呵呵呵"; advancing past the whole match
    used to skip the second one silently, even though
    ``_allow_spans`` already collects overlapping allowlisted
    phrases. A hit is
    suppressed (and counted) only when its whole span lies inside an
    occurrence of an allowlisted phrase on the same line; a partial
    overlap does not suppress it.
    """
    patterns = list(dict.fromkeys(pattern for pattern in patterns if pattern))
    hits: list[Hit] = []
    suppressed = 0
    for lineno, line in enumerate(text.splitlines(), start=1):
        spans = _allow_spans(line, allow)
        for pattern in patterns:
            if not pattern:
                continue
            start = 0
            while True:
                idx = line.find(pattern, start)
                if idx < 0:
                    break
                end = idx + len(pattern)
                if any(lo <= idx and end <= hi for lo, hi in spans):
                    suppressed += 1
                else:
                    lo = max(0, idx - context_chars)
                    hi = min(len(line), end + context_chars)
                    hits.append(Hit(lineno, idx + 1, pattern, line[lo:hi]))
                # Advance one character, not past the match, so an
                # overlapping occurrence (呵呵 in 呵呵呵) is not skipped.
                start = idx + 1
    hits.sort(key=lambda h: (h.line, h.column, -len(h.pattern)))
    return hits, suppressed


def scan_traces(
    text: str,
    patterns=DEFAULT_PATTERNS,
    context_chars: int = 20,
    allow=(),
) -> list[Hit]:
    """Return every non-allowlisted occurrence, in reading order."""
    hits, _suppressed = scan_traces_detailed(text, patterns, context_chars, allow)
    return hits


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="扫描编辑痕迹（下一章/全书/伏笔在此等）")
    parser.add_argument("file", help="文本文件（UTF-8/GBK 自动识别），'-' 表示 stdin")
    parser.add_argument("--patterns", help="词表文件，一行一词，# 开头为注释；提供后替换默认词表")
    parser.add_argument("--extra", action="append", default=[], help="追加一个词（可重复）")
    parser.add_argument(
        "--allow",
        action="append",
        default=[],
        help="白名单短语（可重复）：完全落在该短语内的命中不报，如故事内正常用法",
    )
    parser.add_argument(
        "--allow-file",
        help="白名单文件，一行一短语，# 开头为注释；与 --allow 合并",
    )
    parser.add_argument("--no-fail", action="store_true", help="即使有命中也以 0 退出")
    args = parser.parse_args(argv)
    ensure_single_stdin(args.file, args.patterns, args.allow_file)

    patterns = load_patterns(args.patterns) if args.patterns else list(DEFAULT_PATTERNS)
    patterns.extend(args.extra)
    patterns = [pattern for pattern in patterns if pattern]
    if not patterns:
        # An empty/comment-only --patterns file (with no --extra) used
        # to scan for nothing and report 0 hits with exit 0 -- exactly
        # what a clean manuscript looks like, so a mistyped or
        # not-yet-filled word list silently passed the check.
        raise InputError(
            "扫描词表为空（--patterns 文件只有空行/注释，且没有 --extra）："
            "无词可扫，报 0 命中会冒充干净稿，请检查词表文件"
        )
    allow = list(args.allow)
    if args.allow_file:
        allow.extend(load_phrase_file(args.allow_file))
    text = read_text(args.file)
    ensure_manuscript_nonempty(text)
    hits, suppressed = scan_traces_detailed(text, patterns, allow=allow)
    for hit in hits:
        print(f"{hit.line}:{hit.column}\t{hit.pattern}\t…{hit.context}…")
    note = f"（白名单抑制 {suppressed} 处）" if suppressed else ""
    print(f"共 {len(hits)} 处命中{note}", file=sys.stderr)
    return 0 if (args.no_fail or not hits) else 1


def main(argv: list[str] | None = None) -> int:
    return run_cli(_main, argv)


if __name__ == "__main__":
    raise SystemExit(main())
