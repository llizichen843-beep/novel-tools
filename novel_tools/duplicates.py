"""Detect exact and near-duplicate sentences / paragraphs.

Exact duplicates are grouped after normalisation (whitespace and
punctuation removed). Near duplicates use difflib ratio on the
normalised text.

``find_near`` keeps exactly the semantics of the naive O(n^2) pairwise
comparison (same pairs, same ratios, same ordering) but pre-screens
candidate pairs so a whole book is feasible:

* length bucketing -- ``ratio <= 2*min(la, lb)/(la+lb)``, so pairs whose
  lengths are too different can never reach the threshold;
* for thresholds above 2/3, a character-bigram overlap bound plus a
  rare-bigram prefix index (see ``_find_near_indexed``), so only pairs
  that can possibly qualify are ever handed to ``SequenceMatcher``;
* lower thresholds fall back to length-bucketed enumeration with a
  character-count upper bound (``quick_ratio`` equivalent) before the
  exact ratio.

Every filter is a proven upper bound / necessary condition, never a
heuristic: no qualifying pair is dropped, and every reported pair is
confirmed with the real ``SequenceMatcher.ratio()``.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

from .common import (
    ensure_manuscript_nonempty,
    int_at_least,
    ratio,
    read_text,
    run_cli,
)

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


def _ratio_if_qualifies(
    units: list[str],
    normalised: list[str],
    i: int,
    j: int,
    threshold: float,
) -> NearPair | None:
    """Exact check for one candidate pair (i < j, both eligible)."""
    a, b = normalised[i], normalised[j]
    if a == b:
        return None
    la, lb = len(a), len(b)
    # Length bound: ratio = 2*M/(la+lb) with M <= min(la, lb).
    if la + lb and 2 * min(la, lb) / (la + lb) < threshold:
        return None
    ratio = SequenceMatcher(None, a, b).ratio()
    if ratio >= threshold:
        return NearPair(i + 1, j + 1, ratio, units[i], units[j])
    return None


def _bigrams(text: str) -> Counter:
    return Counter(text[k : k + 2] for k in range(len(text) - 1))


def _min_shared_bigrams(la: int, lb: int, threshold: float) -> int:
    """Lower bound on shared character bigrams of a qualifying pair.

    Let M be the number of matched characters in difflib's matching
    blocks (k blocks).  Adjacent matched pairs inside blocks give at
    least M-k shared bigram occurrences.  Between blocks there is at
    least one unmatched character on some side, so
    k-1 <= (la-M) + (lb-M), i.e. shared >= 3M - (la+lb) - 1.
    Qualifying means 2M/(la+lb) >= threshold, hence the bound below.
    The epsilon keeps float rounding on the safe (smaller) side.
    """
    total = la + lb
    return math.ceil((1.5 * threshold - 1.0) * total - 1.0 - 1e-9)


def _find_near_indexed(
    units: list[str],
    normalised: list[str],
    eligible: list[int],
    threshold: float,
) -> list[NearPair]:
    """Candidate generation for threshold > 2/3 via a bigram prefix index.

    For a unit of length la, any qualifying partner has length at
    least la*threshold/(2-threshold) (length bound), so the pair
    shares at least ``alpha`` bigrams where alpha is
    ``_min_shared_bigrams`` at that minimum total length (the bound
    grows with total length exactly when threshold > 2/3).  By the
    prefix-filter principle, if two bigram multisets share >= alpha
    occurrences, their prefixes of length ``(la-1)-alpha+1`` -- bigrams
    ordered rarest-first by document frequency, repeated bigrams
    expanded as occurrence tokens -- must intersect.  Indexing only
    those prefixes therefore cannot miss a qualifying pair, while
    common bigrams (shared sentence furniture) rarely appear in a
    prefix and so do not blow up the candidate set.
    """
    bigram_counts = {i: _bigrams(normalised[i]) for i in eligible}
    doc_freq: Counter = Counter()
    for counts in bigram_counts.values():
        doc_freq.update(counts.keys())

    prefixes: dict[int, list[tuple[str, int]]] = {}
    rarest_first: dict[int, list[tuple[str, int]]] = {}
    fallback: set[int] = set()
    for i in eligible:
        la = len(normalised[i])
        if la < 2:
            fallback.add(i)
            continue
        min_partner = math.ceil(la * threshold / (2.0 - threshold) - 1e-9)
        alpha = _min_shared_bigrams(la, min_partner, threshold)
        if alpha <= 0:
            fallback.add(i)
            continue
        # alpha > la-1 means no length-compatible partner can qualify;
        # a 1-token prefix then only yields extra (rejected) candidates.
        prefix_len = max(1, min(la - 1, (la - 1) - alpha + 1))
        tokens = [
            (bigram, occurrence)
            for bigram, count in bigram_counts[i].items()
            for occurrence in range(1, count + 1)
        ]
        tokens.sort(key=lambda t: (doc_freq[t[0]], t[0], t[1]))
        prefixes[i] = tokens[:prefix_len]
        rarest_first[i] = sorted(
            bigram_counts[i].items(), key=lambda kv: (doc_freq[kv[0]], kv[0])
        )

    pairs: list[NearPair] = []
    index: dict[tuple[str, int], list[int]] = {}
    previous: list[int] = []
    fallback_previous: list[int] = []
    for j in eligible:
        if j in fallback:
            candidates = set(previous)
        else:
            candidates = set(fallback_previous)
            for token in prefixes[j]:
                candidates.update(index.get(token, ()))
        for i in candidates:
            # Cheap necessary conditions before the exact ratio.
            if normalised[i] == normalised[j]:
                continue
            la, lb = len(normalised[i]), len(normalised[j])
            if 2 * min(la, lb) / (la + lb) < threshold:
                continue
            if i not in fallback and j not in fallback:
                # Shared-bigram count with early exit: rarest bigrams
                # first, abandon once even matching all the rest of
                # unit i could not reach the required overlap.
                needed = _min_shared_bigrams(la, lb, threshold)
                shared = 0
                remaining = la - 1
                for bigram, count in rarest_first[i]:
                    remaining -= count
                    other = bigram_counts[j].get(bigram, 0)
                    shared += count if count < other else other
                    if shared + remaining < needed:
                        break
                if shared < needed:
                    continue
            pair = _ratio_if_qualifies(units, normalised, i, j, threshold)
            if pair is not None:
                pairs.append(pair)
        previous.append(j)
        if j in fallback:
            fallback_previous.append(j)
        else:
            for token in prefixes[j]:
                index.setdefault(token, []).append(j)
    return pairs


def _find_near_bucketed(
    units: list[str],
    normalised: list[str],
    eligible: list[int],
    threshold: float,
) -> list[NearPair]:
    """Length-bucketed enumeration for 0 < threshold <= 2/3.

    Units are sorted by length; each unit is only compared with the
    sliding window whose lengths can still reach the threshold, and a
    character-count upper bound (difflib's ``quick_ratio``) rejects
    most of those before the exact ratio.  At such low thresholds the
    qualifying set itself can be quadratic, so no index can promise
    sub-quadratic output -- but the constant is far below running
    ``SequenceMatcher.ratio()`` on every pair.
    """
    char_counts = {i: Counter(normalised[i]) for i in eligible}
    by_length = sorted(eligible, key=lambda i: len(normalised[i]))
    pairs: list[NearPair] = []
    for pos, i in enumerate(by_length):
        la = len(normalised[i])
        if la == 0:
            continue  # ratio 0 against anything non-empty; empty==empty is exact
        for j in by_length[pos + 1 :]:
            lb = len(normalised[j])
            if 2 * la / (la + lb) < threshold:
                break  # sorted by length: later partners only get longer
            if normalised[i] == normalised[j]:
                continue
            shared_chars = sum((char_counts[i] & char_counts[j]).values())
            if 2 * shared_chars / (la + lb) < threshold:
                continue
            first, second = (i, j) if i < j else (j, i)
            pair = _ratio_if_qualifies(units, normalised, first, second, threshold)
            if pair is not None:
                pairs.append(pair)
    return pairs


def find_near(units: list[str], threshold: float = 0.85, min_length: int = 8) -> list[NearPair]:
    normalised = [normalize(u) for u in units]
    eligible = [i for i, text in enumerate(normalised) if len(text) >= min_length]
    if not threshold == threshold or threshold > 1:  # NaN / unreachable
        return []
    if threshold > 2.0 / 3.0:
        pairs = _find_near_indexed(units, normalised, eligible, threshold)
    elif threshold > 0:
        pairs = _find_near_bucketed(units, normalised, eligible, threshold)
    else:
        # Every non-exact pair qualifies; output is inherently O(n^2).
        pairs = []
        for pos, i in enumerate(eligible):
            for j in eligible[pos + 1 :]:
                pair = _ratio_if_qualifies(units, normalised, i, j, threshold)
                if pair is not None:
                    pairs.append(pair)
    # Same ordering as the naive scan: ratio descending, then position.
    pairs.sort(key=lambda p: (-p.ratio, p.first, p.second))
    return pairs


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检测重复/近重复句段")
    parser.add_argument("file", help="文本文件（UTF-8/GBK 自动识别），- 表示 stdin")
    parser.add_argument("--unit", choices=("sentence", "paragraph", "both"), default="both")
    parser.add_argument("--threshold", type=ratio, default=0.85, help="近重复相似度下限，0 到 1（默认 0.85）")
    parser.add_argument("--min-length", type=int_at_least(1), default=8, help="归一化后最短长度（默认 8）")
    parser.add_argument("--exact-only", action="store_true", help="只报完全重复，跳过近重复")
    args = parser.parse_args(argv)
    text = read_text(args.file)
    ensure_manuscript_nonempty(text)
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


def main(argv: list[str] | None = None) -> int:
    return run_cli(_main, argv)


if __name__ == "__main__":
    raise SystemExit(main())
