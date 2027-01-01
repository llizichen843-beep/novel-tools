"""High-frequency word / n-gram statistics for Chinese prose.

Without a segmenter (zero dependencies), the default mode counts
character n-grams (default bigrams) inside runs of CJK characters —
good enough to spot over-used collocations such as a repeated dish or
gesture. With ``--words FILE`` it instead counts exact occurrences of
each listed word.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter

from .common import (
    InputError,
    ensure_manuscript_nonempty,
    ensure_single_stdin,
    int_at_least,
    read_text,
    run_cli,
)

# All CJK ideograph blocks, not just the main U+4E00-9FFF block:
# Extension A (U+3400-4DBF), compatibility ideographs (U+F900-FAFF)
# and the astral extensions (U+20000-2FA1F, U+30000-323AF) hold the
# rare characters that show up in personal/place names.  Counting only
# the main block made those characters invisible to ngram mode -- a
# name built from them produced an empty table with exit 0, and in
# mixed text each such character broke the run, silently dropping the
# bigrams on both sides of it (word-list mode counted them fine).
_CJK_RUN = re.compile(
    "[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
    "\U00020000-\U0002fa1f\U00030000-\U000323af]+"
)


def ngram_counts(text: str, n: int = 2) -> Counter:
    if n < 1:
        raise ValueError("n must be >= 1")
    counts: Counter = Counter()
    for run in _CJK_RUN.findall(text):
        for i in range(len(run) - n + 1):
            counts[run[i:i + n]] += 1
    return counts


def _count_overlapping(text: str, word: str) -> int:
    count = 0
    start = 0
    while True:
        idx = text.find(word, start)
        if idx < 0:
            return count
        count += 1
        # Advance one character, not past the match, so an overlapping
        # occurrence (呵呵 in 呵呵呵) is not skipped.
        start = idx + 1


def word_counts(text: str, words) -> Counter:
    # Overlapping occurrences each count, as in ngram mode (which
    # counts every starting position) and in traces: "呵呵" occurs
    # twice in "呵呵呵".  str.count advances past the whole match and
    # reported 1, so the same word in the same text gave different
    # counts depending on the mode.
    return Counter({w: _count_overlapping(text, w) for w in words if w})


def top(counts: Counter, limit: int = 30, min_count: int = 2) -> list[tuple[str, int]]:
    if limit < 0:
        # items[:-1] would silently mean "all but the last row".
        raise ValueError("limit must be >= 0")
    if min_count < 0:
        raise ValueError("min_count must be >= 0")
    items = [(w, c) for w, c in counts.items() if c >= min_count]
    items.sort(key=lambda item: (-item[1], item[0]))
    return items[:limit]


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="高频词统计（中文 n-gram 或词表计数）")
    parser.add_argument("file", help="文本文件（UTF-8/GBK 自动识别），'-' 表示 stdin")
    parser.add_argument("--n", type=int_at_least(1), default=2, help="n-gram 的 n（默认 2）")
    parser.add_argument("--top", type=int_at_least(0), default=30, help="输出前 N（默认 30）")
    parser.add_argument("--min-count", type=int_at_least(0), default=2, help="最低出现次数（默认 2）")
    parser.add_argument("--words", help="词表文件，一行一词；提供后按词表精确计数")
    args = parser.parse_args(argv)
    ensure_single_stdin(args.file, args.words)

    words = None
    if args.words:
        # read_text strips a BOM (else it sticks to the first listed
        # word) and accepts GBK word lists.
        words = [line.strip() for line in read_text(args.words).splitlines() if line.strip()]
        if not words:
            # A blank-only --words file used to count nothing and
            # print an empty table with exit 0 -- indistinguishable
            # from "none of the listed words reached --min-count",
            # so a mistyped or not-yet-filled word list silently
            # looked like a result.  Same guard as traces --patterns.
            # Checked before reading the manuscript so a stdin
            # manuscript is not consumed by a doomed run.
            raise InputError(
                "词表为空（--words 文件只有空行）：无词可数，"
                "空榜单会冒充查无此词，请检查词表文件"
            )
    text = read_text(args.file)
    ensure_manuscript_nonempty(text)
    if words is not None:
        counts = word_counts(text, words)
    else:
        counts = ngram_counts(text, args.n)
    for word, count in top(counts, args.top, args.min_count):
        print(f"{count:>6}  {word}")
    return 0


def main(argv: list[str] | None = None) -> int:
    return run_cli(_main, argv)


if __name__ == "__main__":
    raise SystemExit(main())
