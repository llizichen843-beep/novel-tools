"""Shared input helpers for the novel_tools command line tools."""
from __future__ import annotations

import argparse
import math
import sys


class InputError(ValueError):
    """User input problem the CLI can report as-is (clean exit 2)."""


class TextEncodingError(InputError):
    """Input bytes are neither UTF-8 nor GBK-family text."""


def ensure_single_stdin(*paths) -> None:
    """Reject '-' (stdin) used for more than one input.

    stdin can only be consumed once: ``traces - --patterns -`` used to
    read the manuscript as the pattern list, then scan the now-empty
    stdin and report 0 hits with exit 0 -- exactly what a clean
    manuscript looks like.  The same silent-empty result hit
    ``--allow-file -`` and ``wordfreq - --words -``.
    """
    if list(paths).count("-") > 1:
        raise InputError(
            "stdin（-）只能用作一个输入：正文与词表/白名单文件不能同时用 -，"
            "请把其中一个改成文件路径"
        )


def ensure_manuscript_nonempty(text: str) -> None:
    """Reject an empty / whitespace-only manuscript.

    Every tool used to report an empty input as a clean result with
    exit 0: ``traces`` said 0 hits, ``duplicates`` 0 groups, and
    ``chapters`` / ``wordfreq`` printed nothing at all -- exactly what
    a clean, finished manuscript looks like, so pointing a tool at a
    mistyped, truncated or not-yet-written file silently passed the
    check.  Same guard as the empty ``--patterns`` / ``--words``
    lists.  Only the CLIs call this; the library functions still
    accept empty text and return empty results.
    """
    if not text.strip():
        raise InputError(
            "稿件为空（输入只有空白）：空结果会冒充干净稿/无重复，"
            "请检查输入文件是否写错或尚未写入"
        )


def decode_text(data: bytes, source: str) -> str:
    """Decode manuscript bytes, auto-detecting UTF-8 vs GBK family.

    UTF-8 (with or without BOM) is tried first.  A leading BOM is
    stripped: left in place it hides a first-line chapter heading from
    ``chapters``, makes the first sentence never compare equal in
    ``duplicates``, and shifts ``traces`` columns by one.

    Bytes that are not valid UTF-8 fall back to GB18030, the superset
    of GBK/GB2312 that older Windows editors still save Chinese drafts
    in; without this those drafts died with a UnicodeDecodeError
    traceback in every tool.  Anything that decodes as neither -- or
    contains NUL bytes, as UTF-16 files and binaries do (some of those
    would otherwise "decode" as GB18030 mojibake) -- raises
    :class:`TextEncodingError` with a message the CLI can show as-is.
    """
    if b"\x00" in data:
        raise TextEncodingError(
            f"无法解码 {source}：含 NUL 字节，像是 UTF-16 或二进制文件，"
            "请先转成 UTF-8（或 GBK）纯文本再重试"
        )
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("gb18030")
    except UnicodeDecodeError:
        raise TextEncodingError(
            f"无法解码 {source}：既不是 UTF-8 也不是 GBK/GB18030，"
            "请先转成 UTF-8 纯文本再重试"
        ) from None


def read_text(path: str) -> str:
    """Read text from *path*, or from stdin when path is '-'.

    Encoding is auto-detected by :func:`decode_text`; stdin is read as
    bytes for the same reason -- decoding it with the locale encoding
    silently garbled GBK input instead of failing.
    """
    if path == "-":
        buffer = getattr(sys.stdin, "buffer", None)
        if buffer is None:  # e.g. a StringIO stand-in in tests
            return sys.stdin.read().removeprefix("\ufeff")
        return decode_text(buffer.read(), "stdin")
    with open(path, "rb") as fh:
        return decode_text(fh.read(), path)


def int_at_least(minimum: int):
    """Argparse ``type=`` for an integer argument with a lower bound.

    Out-of-range values used to fail badly instead of cleanly:
    ``wordfreq --n 0`` died with a ValueError traceback, while
    ``--top -1`` silently printed almost the whole table (negative
    slicing drops from the end) and ``duplicates --min-length -1``
    was accepted as-is.  Raising ArgumentTypeError makes argparse
    report the problem and exit 2, like any other bad argument.
    """

    def parse(value: str) -> int:
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError(f"不是整数：{value!r}") from None
        if number < minimum:
            raise argparse.ArgumentTypeError(f"必须 >= {minimum}，收到 {number}")
        return number

    return parse


def ratio(value: str) -> float:
    """Argparse ``type=`` for a similarity threshold in [0, 1].

    ``--threshold 85`` (percent typed by mistake) and ``--threshold
    nan`` used to be accepted and silently report no near-duplicates
    with exit 0, which reads exactly like a clean manuscript.
    """
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"不是数字：{value!r}") from None
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        raise argparse.ArgumentTypeError(
            f"必须是 0 到 1 之间的小数（如 0.85），收到 {value!r}"
        )
    return number


def run_cli(main, argv=None) -> int:
    """Run a tool's ``main`` turning input errors into a clean exit 2.

    Undecodable or unreadable input is a user error, not a bug: report
    it on stderr without a traceback (argparse uses exit code 2 for
    the same class of problem).
    """
    try:
        return main(argv)
    except InputError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"错误：无法读取输入（{exc}）", file=sys.stderr)
        return 2
