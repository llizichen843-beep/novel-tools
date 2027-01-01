"""Tests use synthetic fixtures only — no manuscript text."""
import contextlib
import io
import os
import random
import tempfile
import time
import unittest
import unittest.mock
from difflib import SequenceMatcher

from novel_tools import chapters, duplicates, traces, wordfreq
from novel_tools.cli import main as cli_main
from novel_tools.common import TextEncodingError, read_text

SAMPLE = """卷首语只有一句。

第一章 出发
他推开门，雨正下着。这一章的伏笔在此埋下，下一章再揭晓。
他推开门，雨正下着。

第二章 归途
她把伞收好，慢慢走回巷子深处。她把伞收好，慢慢走回巷子深头。
全书只此一处。
"""


class TracesTest(unittest.TestCase):
    def test_default_patterns_found_with_positions(self):
        hits = traces.scan_traces(SAMPLE)
        found = {h.pattern for h in hits}
        self.assertTrue({"这一章", "伏笔在此", "伏笔", "下一章", "全书"} <= found)
        hit = next(h for h in hits if h.pattern == "下一章")
        self.assertEqual(hit.line, 4)
        self.assertGreater(hit.column, 1)

    def test_custom_patterns_replace_defaults(self):
        hits = traces.scan_traces("甲乙丙甲乙", patterns=["甲乙"])
        self.assertEqual(len(hits), 2)
        self.assertEqual(traces.scan_traces("干净的正文。", patterns=["甲乙"]), [])

    def test_clean_text_no_hits(self):
        self.assertEqual(traces.scan_traces("他推开门，雨正下着。"), [])

    def test_duplicate_patterns_report_each_occurrence_once(self):
        # A duplicated --patterns line (or --extra repeating a default
        # word) used to emit identical hits and double the count;
        # distinct overlapping patterns still each report.
        hits, suppressed = traces.scan_traces_detailed(
            "伏笔在此埋下，伏笔又现。",
            patterns=["伏笔", "伏笔在此", "伏笔", "伏笔在此"],
            allow=["伏笔又现"],
        )
        self.assertEqual(
            [(h.column, h.pattern) for h in hits],
            [(1, "伏笔在此"), (1, "伏笔")],
        )
        self.assertEqual(suppressed, 1)  # not 2 for the duplicated 伏笔

    def test_overlapping_occurrences_of_same_pattern_all_report(self):
        # "呵呵" occurs at columns 1 and 2 of "呵呵呵".  Advancing past
        # the whole match used to skip the overlapping second
        # occurrence (and undercount allowlist suppressions), despite
        # scan_traces promising every occurrence.
        hits = traces.scan_traces("呵呵呵", patterns=["呵呵"])
        self.assertEqual([h.column for h in hits], [1, 2])
        hits, suppressed = traces.scan_traces_detailed(
            "呵呵呵", patterns=["呵呵"], allow=["呵呵呵"]
        )
        self.assertEqual(hits, [])
        self.assertEqual(suppressed, 2)

    def test_ascii_markers_match_any_case(self):
        # The defaults list TODO/FIXME, but a marker typed todo:/Todo/
        # fixme is the same leftover; exact-case matching used to scan
        # past it and report 0 hits (exit 0), like a clean manuscript.
        hits = traces.scan_traces("todo: 补打斗\nTodo 补对话\nfixme 改名\n")
        self.assertEqual(
            [(h.line, h.column, h.pattern) for h in hits],
            [(1, 1, "TODO"), (2, 1, "TODO"), (3, 1, "FIXME")],
        )
        # Custom patterns fold ASCII case too, overlapping included,
        # while non-ASCII characters still match exactly.
        hits = traces.scan_traces("aAaA", patterns=["Aa"])
        self.assertEqual([h.column for h in hits], [1, 2, 3])
        self.assertEqual(traces.scan_traces("café", patterns=["CAFÉ"]), [])

    def test_case_variant_patterns_and_allowlist_do_not_double_count(self):
        # --extra todo repeating the default TODO is one pattern, not
        # two spellings reporting the same occurrence twice; the
        # allowlist folds ASCII case the same way.
        hits, suppressed = traces.scan_traces_detailed(
            "todo: later 再补，todo 现在补。",
            patterns=["TODO", "todo", "Todo"],
            allow=["TODO: LATER"],
        )
        self.assertEqual(suppressed, 1)
        self.assertEqual([(h.column, h.pattern) for h in hits], [(16, "TODO")])

    def test_cli_extra_repeating_default_word_does_not_double_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            manuscript = os.path.join(tmp, "draft.txt")
            with open(manuscript, "w", encoding="utf-8") as fh:
                fh.write("这一章有伏笔。\n")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = traces.main([manuscript, "--extra", "伏笔"])
        self.assertEqual(code, 1)
        self.assertEqual(len(out.getvalue().splitlines()), 2)
        self.assertIn("共 2 处命中", err.getvalue())  # 这一章 + 伏笔, once each

    def test_allowlist_suppresses_only_contained_hit(self):
        text = "他说这全书上下都找遍了。全书只此一处。"
        hits, suppressed = traces.scan_traces_detailed(text, allow=["全书上下"])
        self.assertEqual(suppressed, 1)
        self.assertEqual([h.pattern for h in hits], ["全书"])
        # The surviving hit is the second, non-allowlisted occurrence.
        self.assertGreater(hits[0].column, text.index("。") + 1)

    def test_allowlist_partial_overlap_does_not_suppress(self):
        hits, suppressed = traces.scan_traces_detailed(
            "全书只此一处。", allow=["书只"]
        )
        self.assertEqual(suppressed, 0)
        self.assertEqual([h.pattern for h in hits], ["全书"])

    def test_allowlist_suppresses_overlapping_patterns_and_ignores_empty(self):
        hits, suppressed = traces.scan_traces_detailed(
            "伏笔在此埋下。", allow=["", "伏笔在此埋下"]
        )
        self.assertEqual(hits, [])
        self.assertEqual(suppressed, 2)  # both 伏笔在此 and 伏笔

    def test_cli_allow_and_allow_file_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            manuscript = os.path.join(tmp, "draft.txt")
            allow_file = os.path.join(tmp, "allow.txt")
            with open(manuscript, "w", encoding="utf-8") as fh:
                fh.write("他说这全书上下都找遍了。\n下一章再说。\n")
            with open(allow_file, "w", encoding="utf-8") as fh:
                fh.write("# 故事内正常用法\n全书上下\n\n")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = traces.main([manuscript, "--allow-file", allow_file])
            self.assertEqual(code, 1)  # 下一章 still reports
            self.assertIn("下一章", out.getvalue())
            self.assertNotIn("全书", out.getvalue())
            self.assertIn("白名单抑制 1 处", err.getvalue())
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = traces.main(
                    [manuscript, "--allow", "全书上下", "--allow", "下一章再说"]
                )
            self.assertEqual(code, 0)  # everything allowlisted
            self.assertEqual(out.getvalue(), "")


class DuplicatesTest(unittest.TestCase):
    def test_exact_sentence_duplicate(self):
        units = duplicates.split_sentences(SAMPLE)
        groups = duplicates.find_exact(units, min_length=4)
        texts = [g.text for g in groups]
        self.assertTrue(any("他推开门" in t for t in texts))

    def test_exact_ignores_punctuation_and_space(self):
        groups = duplicates.find_exact(["他 推开门，雨正下着。", "他推开门雨正下着"], min_length=4)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].positions, (1, 2))

    def test_near_duplicate_pair(self):
        units = ["她把伞收好，慢慢走回巷子深处。", "她把伞收好，慢慢走回巷子深头。", "完全不同的另一句话在这里。"]
        pairs = duplicates.find_near(units, threshold=0.85, min_length=4)
        self.assertEqual(len(pairs), 1)
        self.assertEqual((pairs[0].first, pairs[0].second), (1, 2))

    def test_short_units_ignored(self):
        self.assertEqual(duplicates.find_exact(["好。", "好。"]), [])

    @staticmethod
    def _brute_force_near(units, threshold, min_length):
        """Naive pairwise reference: find_near must match this exactly."""
        normalised = [duplicates.normalize(u) for u in units]
        pairs = []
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
                    pairs.append(
                        duplicates.NearPair(i + 1, j + 1, ratio, units[i], units[j])
                    )
        pairs.sort(key=lambda p: -p.ratio)
        return pairs

    def test_near_matches_brute_force_across_thresholds(self):
        rng = random.Random(20261226)
        alphabet = [chr(0x4E00 + k) for k in range(30)]
        units = []
        for _ in range(50):
            length = rng.randint(3, 30)
            units.append("".join(rng.choice(alphabet) for _ in range(length)))
        # Planted exact copies and near copies (replace/delete/insert),
        # so qualifying pairs exist at every threshold, not just rejects.
        for base in list(units[:20]):
            units.append(base)
            mutated = list(base)
            for _ in range(rng.randint(1, 3)):
                op = rng.choice(("replace", "delete", "insert"))
                pos = rng.randrange(len(mutated))
                if op == "replace":
                    mutated[pos] = rng.choice(alphabet)
                elif op == "delete" and len(mutated) > 2:
                    del mutated[pos]
                else:
                    mutated.insert(pos, rng.choice(alphabet))
            units.append("".join(mutated) + "。")
        units += ["", "甲", "乙", "甲。", "短句。", "短句"]
        for threshold in (0.5, 0.66, 0.67, 0.75, 0.85, 0.95, 1.0):
            for min_length in (1, 4, 8):
                with self.subTest(threshold=threshold, min_length=min_length):
                    self.assertEqual(
                        duplicates.find_near(units, threshold, min_length),
                        self._brute_force_near(units, threshold, min_length),
                    )

    def test_near_edge_thresholds_and_empty_units(self):
        units = ["", "", "甲", "乙", "甲乙丙丁戊己庚辛", "甲乙丙丁戊己庚壬。"]
        for threshold in (0.0, -0.5, 0.85, 1.01, float("nan")):
            with self.subTest(threshold=threshold):
                self.assertEqual(
                    duplicates.find_near(units, threshold, min_length=0),
                    self._brute_force_near(units, threshold, min_length=0),
                )

    def test_near_whole_book_scale_performance(self):
        # 12k sentences sharing common furniture (他推开门走进院子) with
        # random tails, plus three planted near-duplicates.  The naive
        # pairwise scan needs ~72M SequenceMatcher calls here; the
        # pre-screen must finish in seconds and still find all three.
        rng = random.Random(42)
        pool = [chr(0x4E00 + k) for k in range(3000)]
        units = [
            "他推开门走进院子" + "".join(rng.choice(pool) for _ in range(18))
            for _ in range(12000)
        ]
        planted = []
        for source in (100, 5000, 11999):
            units.append(units[source][:-1] + "某")
            planted.append((source + 1, len(units)))
        start = time.perf_counter()
        pairs = duplicates.find_near(units, threshold=0.85, min_length=8)
        elapsed = time.perf_counter() - start
        self.assertEqual([(p.first, p.second) for p in pairs], planted)
        self.assertLess(elapsed, 5.0, f"find_near took {elapsed:.2f}s for 12k units")


class ChaptersTest(unittest.TestCase):
    def test_split_and_summary(self):
        result = chapters.split_chapters(SAMPLE)
        titles = [c.title for c in result]
        self.assertEqual(titles, ["(卷首)", "第一章 出发", "第二章 归途"])
        summary = chapters.summarise(result)
        self.assertEqual(summary["chapters"], 3)
        self.assertEqual(summary["total"], sum(c.chars for c in result))
        self.assertEqual(summary["max"]["chars"], max(c.chars for c in result))
        self.assertEqual(summary["min"]["chars"], min(c.chars for c in result))

    def test_arabic_and_english_headings(self):
        text = "第12章 数字标题\n正文正文。\nChapter 3 Return\nbody text here."
        titles = [c.title for c in chapters.split_chapters(text)]
        self.assertEqual(titles, ["第12章 数字标题", "Chapter 3 Return"])

    def test_volume_and_closing_headings_not_swallowed(self):
        # 卷一/上卷/下卷/终章 used to merge into the previous chapter
        # (or the leading section), corrupting every count silently.
        text = (
            "卷一 启程\n正文正文。\n"
            "上卷\n第一章 出发\n正文正文正文。\n"
            "下卷\n第二章 归途\n正文正文。\n"
            "终章 大结局\n正文。\n"
        )
        result = chapters.split_chapters(text)
        self.assertEqual(
            [c.title for c in result],
            ["卷一 启程", "上卷", "第一章 出发", "下卷", "第二章 归途", "终章 大结局"],
        )
        # Body chars stay with their own heading, not the previous one.
        self.assertEqual([c.chars for c in result], [5, 0, 7, 0, 5, 3])

    def test_book_part_headings_not_swallowed(self):
        # 第一册/上册/下册 used to merge into the previous chapter (or
        # the leading section): 上册 became "(卷首)", 下册 inflated the
        # chapter before it, and a book split only by 册 reported as
        # one unnamed whole -- every count wrong, no warning.
        text = (
            "上册\n第一章 出发\n正文正文正文。\n"
            "下册\n第二章 归途\n正文正文。\n"
        )
        result = chapters.split_chapters(text)
        self.assertEqual(
            [c.title for c in result],
            ["上册", "第一章 出发", "下册", "第二章 归途"],
        )
        self.assertEqual([c.chars for c in result], [0, 7, 0, 5])

        text = "第一册 启程\n正文正文。\n第二册 归途\n正文。\n"
        result = chapters.split_chapters(text)
        self.assertEqual(
            [c.title for c in result], ["第一册 启程", "第二册 归途"]
        )
        self.assertEqual([c.chars for c in result], [5, 3])

    def test_heading_variants_fullwidth_markdown_brackets(self):
        text = (
            "引子\n正文。\n"
            "# 第一章 出发\n正文正文。\n"
            "【第二章 归途】\n正文。\n"
            "第３章 全角数字\n正文。\n"
            "第 4 章 带空格\n正文。\n"
            "## 第五部 终局 ##\n正文。\n"
            "CHAPTER 6 Return\nbody text.\n"
            "Chapter IV Roman\nbody.\n"
        )
        titles = [c.title for c in chapters.split_chapters(text)]
        self.assertEqual(
            titles,
            [
                "引子", "第一章 出发", "第二章 归途", "第３章 全角数字",
                "第 4 章 带空格", "第五部 终局", "CHAPTER 6 Return",
                "Chapter IV Roman",
            ],
        )

    def test_non_headings_stay_body(self):
        # Wrappers alone do not make a heading, and "Chapterhouse"
        # is a word, not Chapter + roman numeral.
        text = (
            "第一章 出发\n"
            "# 他推开门走进院子。\n"
            "【他把伞收好】\n"
            "Chapterhouse stood on the hill.\n"
            "正文正文。\n"
        )
        result = chapters.split_chapters(text)
        self.assertEqual([c.title for c in result], ["第一章 出发"])
        self.assertGreater(result[0].chars, 20)

    def test_title_wrappers_only_stripped_when_opened(self):
        text = "第一章 【出发】\n正文。\n【第二章 归途】\n正文。\n"
        titles = [c.title for c in chapters.split_chapters(text)]
        self.assertEqual(titles, ["第一章 【出发】", "第二章 归途"])

    def test_no_heading_is_whole_text(self):
        result = chapters.split_chapters("没有标题的一段文字。")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].title, "(全文)")

    def test_empty_text(self):
        self.assertEqual(chapters.split_chapters("  \n"), [])
        self.assertEqual(chapters.summarise([])["chapters"], 0)


class WordfreqTest(unittest.TestCase):
    def test_bigram_counts(self):
        counts = wordfreq.ngram_counts("绿豆汤，绿豆汤，芹菜。", n=2)
        self.assertEqual(counts["绿豆"], 2)
        self.assertEqual(counts["豆汤"], 2)
        self.assertEqual(counts["芹菜"], 1)

    def test_top_filters_and_sorts(self):
        counts = wordfreq.ngram_counts("甲乙甲乙甲乙丙丁", n=2)
        self.assertEqual(wordfreq.top(counts, limit=1, min_count=2), [("甲乙", 3)])

    def test_word_list_counts(self):
        counts = wordfreq.word_counts("芹菜炒芹菜，配绿豆汤。", ["芹菜", "绿豆汤", "不存在"])
        self.assertEqual(counts["芹菜"], 2)
        self.assertEqual(counts["绿豆汤"], 1)
        self.assertEqual(counts["不存在"], 0)

    def test_word_list_counts_overlapping_occurrences(self):
        # "呵呵" occurs at positions 1 and 2 of "呵呵呵".  ngram mode
        # counts both (every starting position), but word-list mode
        # used str.count, which advances past the whole match and
        # reported 1 -- the same word in the same text gave different
        # counts depending on the mode.
        self.assertEqual(wordfreq.ngram_counts("呵呵呵", n=2)["呵呵"], 2)
        counts = wordfreq.word_counts("呵呵呵，人人人。", ["呵呵", "人人"])
        self.assertEqual(counts["呵呵"], 2)
        self.assertEqual(counts["人人"], 2)

    def test_invalid_n(self):
        with self.assertRaises(ValueError):
            wordfreq.ngram_counts("甲乙", n=0)

    def test_ngram_counts_cjk_extension_ideographs(self):
        # Rare name characters live outside the main U+4E00-9FFF block:
        # Extension A (U+3400), compatibility ideographs (U+F900) and
        # astral Extension B (U+20000).  Ngram mode used to count only
        # the main block, so such characters were invisible -- an
        # empty table with exit 0 -- and in mixed text each one broke
        # the run, dropping the bigrams on both sides of it, while
        # word-list mode counted the same text fine.
        for pair in ("㐀㐁", "豈更", "𠀀𠀁"):
            with self.subTest(pair=pair):
                self.assertEqual(wordfreq.ngram_counts(pair * 2, n=2)[pair], 2)
        counts = wordfreq.ngram_counts("甲㐀乙甲㐀乙", n=2)
        self.assertEqual(counts["甲㐀"], 2)
        self.assertEqual(counts["㐀乙"], 2)
        self.assertEqual(counts["乙甲"], 1)


class BomTest(unittest.TestCase):
    """A UTF-8 BOM (Windows editors) must not change any tool's result."""

    TEXT = (
        "第一章 起始\n"
        "他推开门走了进去，看见桌上放着一封没有署名的信。下一章再说。\n"
        "他推开门走了进去，看见桌上放着一封没有署名的信。\n"
        "第二章 后续\n"
        "她站在窗前望着远山，心里想着昨天发生的那件事。\n"
    )

    def _write_bom(self, tmp, name, text):
        path = os.path.join(tmp, name)
        with open(path, "wb") as fh:
            fh.write(b"\xef\xbb\xbf" + text.encode("utf-8"))
        return path

    def test_bom_manuscript_reads_identically(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = read_text(self._write_bom(tmp, "draft.txt", self.TEXT))
        self.assertEqual(text, self.TEXT)
        # First heading is a chapter, not a leading section.
        titles = [c.title for c in chapters.split_chapters(text)]
        self.assertEqual(titles, ["第一章 起始", "第二章 后续"])
        # The repeated sentence is an exact duplicate again.
        groups = duplicates.find_exact(duplicates.split_sentences(text))
        self.assertEqual(len(groups), 1)
        # Trace columns count from the real first character.
        hit = next(h for h in traces.scan_traces(text) if h.pattern == "下一章")
        self.assertEqual((hit.line, hit.column), (2, 25))

    def test_bom_on_stdin_is_stripped(self):
        with unittest.mock.patch("sys.stdin", io.StringIO("\ufeff" + self.TEXT)):
            self.assertEqual(read_text("-"), self.TEXT)

    def test_bom_phrase_and_word_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            manuscript = self._write_bom(tmp, "draft.txt", self.TEXT)
            patterns = self._write_bom(tmp, "patterns.txt", "下一章\n")
            words = self._write_bom(tmp, "words.txt", "没有署名\n")
            self.assertEqual(traces.load_phrase_file(patterns), ["下一章"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    wordfreq.main([manuscript, "--words", words, "--min-count", "1"]), 0
                )
            self.assertIn("没有署名", out.getvalue())
            self.assertIn("2", out.getvalue())


class GbkTest(unittest.TestCase):
    """GBK-family drafts (older Windows editors) must read identically.

    Before the fix every tool died with a UnicodeDecodeError traceback
    on a GBK manuscript, and GBK on stdin was silently garbled by the
    locale decoding instead of failing.
    """

    TEXT = BomTest.TEXT

    def _write(self, tmp, name, data):
        path = os.path.join(tmp, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def test_gbk_manuscript_reads_identically(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = read_text(self._write(tmp, "draft.txt", self.TEXT.encode("gbk")))
        self.assertEqual(text, self.TEXT)
        titles = [c.title for c in chapters.split_chapters(text)]
        self.assertEqual(titles, ["第一章 起始", "第二章 后续"])
        groups = duplicates.find_exact(duplicates.split_sentences(text))
        self.assertEqual(len(groups), 1)
        hit = next(h for h in traces.scan_traces(text) if h.pattern == "下一章")
        self.assertEqual((hit.line, hit.column), (2, 25))

    def test_gbk_on_stdin_is_decoded_not_garbled(self):
        stdin = io.TextIOWrapper(io.BytesIO(self.TEXT.encode("gbk")))
        with unittest.mock.patch("sys.stdin", stdin):
            self.assertEqual(read_text("-"), self.TEXT)

    def test_gbk_phrase_and_word_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            manuscript = self._write(tmp, "draft.txt", self.TEXT.encode("gbk"))
            patterns = self._write(tmp, "patterns.txt", "下一章\n".encode("gbk"))
            words = self._write(tmp, "words.txt", "没有署名\n".encode("gbk"))
            self.assertEqual(traces.load_phrase_file(patterns), ["下一章"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    wordfreq.main([manuscript, "--words", words, "--min-count", "1"]), 0
                )
            self.assertIn("没有署名", out.getvalue())
            self.assertIn("2", out.getvalue())

    def test_undecodable_input_is_a_clean_error_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = self._write(tmp, "bad.txt", b"\xff\xff\xff not text")
            with self.assertRaises(TextEncodingError):
                read_text(bad)
            for tool in (traces, duplicates, chapters, wordfreq):
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(err):
                    code = tool.main([bad])
                self.assertEqual(code, 2, tool.__name__)
                self.assertIn("无法解码", err.getvalue())
                self.assertNotIn("Traceback", err.getvalue())

    def test_utf16_input_is_rejected_not_mojibake(self):
        # UTF-16 bytes contain NULs and some would "decode" as GB18030
        # garbage; they must get the explicit convert-first error.
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "draft.txt", self.TEXT.encode("utf-16"))
            with self.assertRaises(TextEncodingError):
                read_text(path)
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(err):
                self.assertEqual(chapters.main([path]), 2)
            self.assertIn("UTF-16", err.getvalue())

    def test_missing_file_is_a_clean_error(self):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            self.assertEqual(chapters.main(["/nonexistent/draft.txt"]), 2)
        self.assertIn("无法读取输入", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())


class CliArgumentValidationTest(unittest.TestCase):
    """Out-of-range numeric arguments must be a clean exit 2.

    Before the fix ``wordfreq --n 0`` died with a ValueError
    traceback, ``--top -1`` silently printed almost the whole table
    (negative slicing), and ``duplicates --threshold 85`` / ``nan``
    silently reported no near-duplicates with exit 0 -- exactly what
    a clean manuscript looks like.
    """

    def _assert_clean_exit_2(self, main, argv):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as caught:
                main(argv)
        self.assertEqual(caught.exception.code, 2)
        self.assertNotIn("Traceback", err.getvalue())

    def test_wordfreq_rejects_out_of_range_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "draft.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("绿豆汤，绿豆汤，芹菜。\n")
            for argv in (
                [path, "--n", "0"],
                [path, "--n", "-2"],
                [path, "--top", "-1"],
                [path, "--min-count", "-1"],
            ):
                with self.subTest(argv=argv[1:]):
                    self._assert_clean_exit_2(wordfreq.main, argv)
            # Boundary values that are meaningful still work.
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    wordfreq.main([path, "--n", "1", "--top", "0"]), 0
                )
            self.assertEqual(out.getvalue(), "")

    def test_duplicates_rejects_out_of_range_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "draft.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("他推开门，雨正下着。他推开门，雨正下着。\n")
            for argv in (
                [path, "--threshold", "85"],   # percent typed by mistake
                [path, "--threshold", "1.5"],
                [path, "--threshold", "-0.1"],
                [path, "--threshold", "nan"],
                [path, "--threshold", "inf"],
                [path, "--min-length", "0"],
                [path, "--min-length", "-1"],
            ):
                with self.subTest(argv=argv[1:]):
                    self._assert_clean_exit_2(duplicates.main, argv)
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(
                    duplicates.main(
                        [path, "--threshold", "1", "--min-length", "1"]
                    ),
                    0,
                )

    def test_top_rejects_negative_limit_and_min_count(self):
        counts = wordfreq.ngram_counts("甲乙甲乙丙丁丙丁")
        with self.assertRaises(ValueError):
            wordfreq.top(counts, limit=-1)
        with self.assertRaises(ValueError):
            wordfreq.top(counts, min_count=-1)
        self.assertEqual(wordfreq.top(counts, limit=0), [])


class StdinReuseTest(unittest.TestCase):
    """'-' (stdin) for two inputs must be a clean exit 2, not silent empty.

    Before the fix ``traces - --patterns -`` consumed the manuscript as
    the pattern list, scanned the now-empty stdin, and reported 0 hits
    with exit 0 -- indistinguishable from a clean manuscript.  The same
    applied to ``--allow-file -`` and ``wordfreq - --words -``.
    """

    def _run(self, main, argv, stdin_text):
        out, err = io.StringIO(), io.StringIO()
        with unittest.mock.patch("sys.stdin", io.StringIO(stdin_text)), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_traces_rejects_stdin_for_manuscript_and_patterns(self):
        code, out, err = self._run(
            traces.main, ["-", "--patterns", "-"], "下一章再说。\n"
        )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("stdin", err)
        self.assertNotIn("共 0 处命中", err)

    def test_traces_rejects_stdin_for_manuscript_and_allow_file(self):
        code, out, err = self._run(
            traces.main, ["-", "--allow-file", "-"], "下一章再说。\n"
        )
        self.assertEqual(code, 2)
        self.assertIn("stdin", err)

    def test_wordfreq_rejects_stdin_for_manuscript_and_words(self):
        code, out, err = self._run(
            wordfreq.main, ["-", "--words", "-"], "绿豆汤，绿豆汤。\n"
        )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("stdin", err)

    def test_single_stdin_input_still_works(self):
        # Manuscript from stdin, default patterns.
        code, out, _err = self._run(traces.main, ["-"], "下一章再说。\n")
        self.assertEqual(code, 1)
        self.assertIn("下一章", out)
        # Pattern list from stdin, manuscript from a file.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "draft.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("他推开门，雨正下着。\n")
            code, out, _err = self._run(
                traces.main, [path, "--patterns", "-"], "推开门\n"
            )
        self.assertEqual(code, 1)
        self.assertIn("推开门", out)


class EmptyPatternsTest(unittest.TestCase):
    """An empty effective word list must be a clean exit 2, not 0 hits.

    Before the fix ``traces draft.txt --patterns empty.txt`` (blank /
    comment-only file, no --extra) scanned for nothing and reported
    0 hits with exit 0 -- indistinguishable from a clean manuscript,
    so a mistyped or not-yet-filled word list silently passed.
    """

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = traces.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_empty_patterns_file_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            manuscript = os.path.join(tmp, "draft.txt")
            patterns = os.path.join(tmp, "patterns.txt")
            with open(manuscript, "w", encoding="utf-8") as fh:
                fh.write("这一章有伏笔。\n")
            with open(patterns, "w", encoding="utf-8") as fh:
                fh.write("# 还没填\n\n")
            code, out, err = self._run([manuscript, "--patterns", patterns])
            # --extra "" does not rescue an empty list either.
            code2, _out2, _err2 = self._run(
                [manuscript, "--patterns", patterns, "--extra", ""]
            )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("词表为空", err)
        self.assertNotIn("共 0 处命中", err)
        self.assertEqual(code2, 2)

    def test_empty_patterns_file_with_extra_still_scans(self):
        with tempfile.TemporaryDirectory() as tmp:
            manuscript = os.path.join(tmp, "draft.txt")
            patterns = os.path.join(tmp, "patterns.txt")
            with open(manuscript, "w", encoding="utf-8") as fh:
                fh.write("这一章有伏笔。\n")
            with open(patterns, "w", encoding="utf-8") as fh:
                fh.write("# 还没填\n")
            code, out, _err = self._run(
                [manuscript, "--patterns", patterns, "--extra", "伏笔"]
            )
        self.assertEqual(code, 1)
        self.assertIn("伏笔", out)


class EmptyWordsTest(unittest.TestCase):
    """An empty --words list must be a clean exit 2, not an empty table.

    Before the fix ``wordfreq draft.txt --words empty.txt`` (blank
    lines only) counted nothing and printed nothing with exit 0 --
    indistinguishable from "none of the listed words reached
    --min-count", so a mistyped or not-yet-filled word list silently
    looked like a result.  Same guard traces --patterns already has.
    """

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wordfreq.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_blank_only_words_file_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            manuscript = os.path.join(tmp, "draft.txt")
            words = os.path.join(tmp, "words.txt")
            with open(manuscript, "w", encoding="utf-8") as fh:
                fh.write("绿豆汤，绿豆汤。\n")
            with open(words, "w", encoding="utf-8") as fh:
                fh.write("\n  \n")
            code, out, err = self._run([manuscript, "--words", words])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("词表为空", err)

    def test_nonempty_words_file_still_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            manuscript = os.path.join(tmp, "draft.txt")
            words = os.path.join(tmp, "words.txt")
            with open(manuscript, "w", encoding="utf-8") as fh:
                fh.write("绿豆汤，绿豆汤。\n")
            with open(words, "w", encoding="utf-8") as fh:
                fh.write("\n绿豆汤\n")
            code, out, _err = self._run(
                [manuscript, "--words", words, "--min-count", "1"]
            )
        self.assertEqual(code, 0)
        self.assertIn("绿豆汤", out)


class EmptyManuscriptTest(unittest.TestCase):
    """An empty manuscript must be a clean exit 2 in every tool.

    Before the fix all four tools reported an empty / whitespace-only
    input as a clean result with exit 0 -- traces 0 hits, duplicates
    0 groups, chapters and wordfreq no output at all -- so pointing
    a tool at a mistyped or not-yet-written file silently passed.
    """

    TOOLS = (traces, duplicates, chapters, wordfreq)

    def _run(self, tool, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_empty_and_blank_manuscript_rejected_by_every_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, content in (("empty.txt", ""), ("blank.txt", "  \n\n")):
                path = os.path.join(tmp, name)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(content)
                for tool in self.TOOLS:
                    with self.subTest(file=name, tool=tool.__name__):
                        code, out, err = self._run(tool, [path])
                        self.assertEqual(code, 2)
                        self.assertEqual(out, "")
                        self.assertIn("稿件为空", err)

    def test_nonempty_manuscript_still_runs_in_every_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "draft.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("第一章 出发\n他推开门，雨正下着。他推开门，雨正下着。\n")
            for tool in self.TOOLS:
                with self.subTest(tool=tool.__name__):
                    code, _out, err = self._run(tool, [path])
                    self.assertEqual(code, 0)
                    self.assertNotIn("稿件为空", err)


class CliTest(unittest.TestCase):
    def test_help_and_unknown_tool(self):
        self.assertEqual(cli_main(["--help"]), 0)
        self.assertEqual(cli_main(["nope"]), 2)
        self.assertEqual(cli_main([]), 2)


if __name__ == "__main__":
    unittest.main()
