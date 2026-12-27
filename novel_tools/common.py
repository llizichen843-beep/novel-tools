"""Shared input helpers for the novel_tools command line tools."""
from __future__ import annotations

import sys


def read_text(path: str) -> str:
    """Read UTF-8 text from *path*, or from stdin when path is '-'.

    A leading byte-order mark (common in files saved by Windows
    editors) is stripped: left in place it hides a first-line chapter
    heading from ``chapters``, makes the first sentence never compare
    equal in ``duplicates``, and shifts ``traces`` columns by one.
    """
    if path == "-":
        return sys.stdin.read().removeprefix("\ufeff")
    with open(path, encoding="utf-8-sig") as fh:
        return fh.read()
