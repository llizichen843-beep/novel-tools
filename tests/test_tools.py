"""Tests use synthetic fixtures only — no manuscript text."""
import contextlib
import io
import os
import tempfile
import unittest

from novel_tools import chapters, duplicates, traces, wordfreq
from novel_tools.cli import main as cli_main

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

    def test_invalid_n(self):
        with self.assertRaises(ValueError):
            wordfreq.ngram_counts("甲乙", n=0)


class CliTest(unittest.TestCase):
    def test_help_and_unknown_tool(self):
        self.assertEqual(cli_main(["--help"]), 0)
        self.assertEqual(cli_main(["nope"]), 2)
        self.assertEqual(cli_main([]), 2)


if __name__ == "__main__":
    unittest.main()
