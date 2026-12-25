"""Scan a manuscript for editorial / meta traces that should not ship.

Examples: references to "下一章" / "前一章" / "这一章", author-viewpoint
phrases such as "全书" or "伏笔在此", and leftover TODO markers.

The default word list is deliberately small and editable: pass
``--patterns FILE`` (one phrase per line, ``#`` starts a comment) to
replace it, or ``--extra PHRASE`` (repeatable) to extend it.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass

from .common import read_text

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


def load_patterns(path: str) -> list[str]:
    patterns = []
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if line and not line.startswith("#"):
                patterns.append(line)
    return patterns


def scan_traces(text: str, patterns=DEFAULT_PATTERNS, context_chars: int = 20) -> list[Hit]:
    """Return every occurrence of every pattern, in reading order.

    Overlapping patterns (e.g. "伏笔在此" and "伏笔") each report their
    own hit, so a longer, more specific match is never hidden.
    """
    hits: list[Hit] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for pattern in patterns:
            if not pattern:
                continue
            start = 0
            while True:
                idx = line.find(pattern, start)
                if idx < 0:
                    break
                lo = max(0, idx - context_chars)
                hi = min(len(line), idx + len(pattern) + context_chars)
                hits.append(Hit(lineno, idx + 1, pattern, line[lo:hi]))
                start = idx + len(pattern)
    hits.sort(key=lambda h: (h.line, h.column, -len(h.pattern)))
    return hits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="扫描编辑痕迹（下一章/全书/伏笔在此等）")
    parser.add_argument("file", help="UTF-8 文本文件，'-' 表示 stdin")
    parser.add_argument("--patterns", help="词表文件，一行一词，# 开头为注释；提供后替换默认词表")
    parser.add_argument("--extra", action="append", default=[], help="追加一个词（可重复）")
    parser.add_argument("--no-fail", action="store_true", help="即使有命中也以 0 退出")
    args = parser.parse_args(argv)

    patterns = load_patterns(args.patterns) if args.patterns else list(DEFAULT_PATTERNS)
    patterns.extend(args.extra)
    hits = scan_traces(read_text(args.file), patterns)
    for hit in hits:
        print(f"{hit.line}:{hit.column}\t{hit.pattern}\t…{hit.context}…")
    print(f"共 {len(hits)} 处命中", file=sys.stderr)
    return 0 if (args.no_fail or not hits) else 1


if __name__ == "__main__":
    raise SystemExit(main())
