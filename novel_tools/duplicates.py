"""Detect exact and near-duplicate sentences / paragraphs.

Exact duplicates are grouped after normalisation (whitespace and
punctuation removed). Near duplicates use difflib ratio on the
normalised text; that comparison is O(n^2), so for a whole book prefer
paragraph mode or raise --min-length.
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from difflib import SequenceMatcher

from .common import read_text

_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;])|\n+")
_PUNCT = re.compile(r"[\s，。！？!?；;：:、…—·「」『』“”‘’\"\'（）()《》〈〉\[\].,]+")


def normalize(text: str) -> str:
    return _PUNCT.sub("", text)


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT.split(text) if s and s.strip()]


def split_paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


@dataclass(frozen=True)
class DuplicateGroup:
    text: str
    positions: tuple[int, ...]


@dataclass(frozen=True)
class NearPair:
    first: int
    second: int
    ratio: float
    first_text: str
    second_text: str


def find_exact(units: list[str], min_length: int = 8) -> list[DuplicateGroup]:
    seen: dict[str, list[int]] = {}
    original: dict[str, str] = {}
    for i, unit in enumerate(units, start=1):
        key = normalize(unit)
        if len(key) < min_length:
            continue
        seen.setdefault(key, []).append(i)
        original.setdefault(key, unit)
    groups = [
        DuplicateGroup(original[key], tuple(pos))
        for key, pos in seen.items()
        if len(pos) > 1
    ]
    groups.sort(key=lambda g: g.positions[0])
    return groups


def find_near(units: list[str], threshold: float = 0.85, min_length: int = 8) -> list[NearPair]:
    normalised = [normalize(u) for u in units]
    pairs: list[NearPair] = []
    for i in range(len(units)):
        if len(normalised[i]) < min_length:
            continue
        for j in range(i + 1, len(units)):
            if len(normalised[j]) < min_length:
                continue
            if normalised[i] == normalised[j]:
                continue
            ratio = SequenceMatcher(None, normalised[i], normalised[j]).ratio()
            if ratio >= threshold:
                pairs.append(NearPair(i + 1, j + 1, ratio, units[i], units[j]))
    pairs.sort(key=lambda p: -p.ratio)
    return pairs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检测重复/近重复句段")
    parser.add_argument("file", help="UTF-8 文本文件，- 表示 stdin")
    parser.add_argument("--unit", choices=("sentence", "paragraph", "both"), default="both")
    parser.add_argument("--threshold", type=float, default=0.85, help="近重复相似度下限（默认 0.85）")
    parser.add_argument("--min-length", type=int, default=8, help="归一化后最短长度（默认 8）")
    parser.add_argument("--exact-only", action="store_true", help="只报完全重复，跳过 O(n^2) 近重复")
    args = parser.parse_args(argv)
    text = read_text(args.file)
    modes = ("sentence", "paragraph") if args.unit == "both" else (args.unit,)
    found = 0
    for mode in modes:
        units = split_sentences(text) if mode == "sentence" else split_paragraphs(text)
        label = "句" if mode == "sentence" else "段"
        for group in find_exact(units, args.min_length):
            found += 1
            print(f"[完全重复·{label}] 位置 {list(group.positions)}：{group.text}")
        if not args.exact_only:
            for pair in find_near(units, args.threshold, args.min_length):
                found += 1
                print(f"[近重复·{label}] {pair.first} vs {pair.second} 相似度 {pair.ratio:.2f}")
                print(f"    {pair.first_text}")
                print(f"    {pair.second_text}")
    print(f"共 {found} 组/对", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
