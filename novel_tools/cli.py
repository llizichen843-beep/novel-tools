"""Unified entry point: python -m novel_tools.cli <tool> [args...]"""
from __future__ import annotations

import sys

from . import chapters, duplicates, traces, wordfreq

TOOLS = {
    "traces": traces.main,
    "duplicates": duplicates.main,
    "chapters": chapters.main,
    "wordfreq": wordfreq.main,
}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print("用法: python -m novel_tools.cli <traces|duplicates|chapters|wordfreq> [参数...]")
        return 0 if argv else 2
    tool = TOOLS.get(argv[0])
    if tool is None:
        print(f"未知工具: {argv[0]}（可选: {', '.join(TOOLS)}）", file=sys.stderr)
        return 2
    return tool(argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
