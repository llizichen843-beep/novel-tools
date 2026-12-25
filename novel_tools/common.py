"""Shared input helpers for the novel_tools command line tools."""
from __future__ import annotations

import sys


def read_text(path: str) -> str:
    """Read UTF-8 text from *path*, or from stdin when path is '-'."""
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as fh:
        return fh.read()
