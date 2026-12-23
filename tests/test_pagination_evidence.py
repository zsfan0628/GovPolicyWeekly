import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from gov_report.crawler import GovCrawler
from gov_report.date_utils import resolve_date_range
from gov_report.pagination import EmptyDirectoryWindow
from gov_report.parser import extract_article
from gov_report.review import reading_text
from gov_report.task_state import TaskState


class DirectoryTests(unittest.TestCase):
    def run_chain(self, *, deep=False, full=False, varying=False):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = "https://example.gov.cn/zcwj/"
        parent = base+"policy/"
        source = dict(name="测试站", base_url=base, list_urls=[parent],
                      channel_names={parent:"政策文件",base:"文件目录"})
        state = TaskState(Path(folder.name)/"checkpoint",dict(sources=[source]))
        worker = GovCrawler([source],{},folder.name,use_cache=False,use_llm=False,
                            verify_dates=deep,full_scan=full,task_state=state)
        worker.log=Mock()

        def fetch(url):
            if url == parent:
                return "<main><div class='no-data'>暂无记录</div></main>",url
            i = int(url.split("_")[-1].split(".")[0]) if "_" in url else 0
            html = f'<a href="{parent}">政策文件</a>'
            if varying:
                html += f'<span>第 {i} 栏</span>'
            if i<6:
                html += f'<a href="index_{i+1}.html">下一页</a>'
            return html,url

        worker.client.fetch_text = Mock(side_effect=fetch)
        worker.crawl_source(source,*resolve_date_range(start_date="2026-11-22",end_date="2026-11-28"))
        return state.summary()["sources"][0]

    def test_repeated_directory_is_flagged_and_not_counted_as_clean(self):
        row = self.run_chain()
        self.assertEqual(row["pages"],4)  # Three identical directory pages plus their child.
        self.assertEqual(row["failed_pages"],1)
        failure, = [r for r in row["details"] if r["status"]=="empty"]
        self.assertEqual(failure["failure_kind"],"repeated_directory")
        self.assertIn("停止翻页",failure["stop"])

    def test_deep_modes_keep_paginating_and_still_show_review_evidence(self):
        for options in (dict(deep=True),dict(full=True)):
            with self.subTest(**options):
                row = self.run_chain(**options)
                self.assertEqual(row["pages"],8)
                self.assertEqual(row["failed_pages"],1)

    def test_changing_text_does_not_match_just_because_counts_are_equal(self):
        row = self.run_chain(varying=True)
        self.assertEqual(row["pages"],8)
        self.assertEqual(row["failed_pages"],0)

    def test_different_links_and_break_in_pagination_reset_evidence(self):
        guard = EmptyDirectoryWindow()
        for i in range(10):
            html = f'<a href="https://another.example.test/{i}">文件</a>'
            self.assertFalse(guard.observe("list",str(i),html,[str(i+1)],True))
        self.assertFalse(guard.observe("list","10",html,["11"],False))
        self.assertFalse(guard.observe("list","11",html,["12"],True))
        self.assertFalse(guard.observe("list","12",html,["13"],True))
        self.assertFalse(guard.observe("list","15",html,["16"],True))


class TextFlowTests(unittest.TestCase):
    def test_inline_tags_do_not_split_roles_and_table_cells_are_not_repeated(self):
        html = """<article><h1>关于任职的通知</h1>
            <p>经研究决定，<span>王</span><span>晓明</span>同志任<strong>科技处</strong>处长。</p>
            <p>请于<span>2026年11月25日</span>前提交个人材料。</p>
            <table><tr><td>报名<br>截止</td><td>2026年11月24日</td></tr></table></article>"""
        article = extract_article(html,"https://example.gov.cn/t.html")
        self.assertIn("王晓明同志任科技处处长。",article.text)
        self.assertIn("请于2026年11月25日前提交个人材料。",article.text)
        self.assertEqual(article.text.count("报名截止"),1)
        self.assertIn("报名截止 | 2026",article.text)

    def test_archive_display_reflow_only_changes_whitespace(self):
        raw = "按照\n《管理办法》有关规定，现予公示（\n5\n个工作日）。\n一、申报条件\n二、申报材料\n姓名 | 单位\n王某 | 甲单位"
        cleaned = reading_text(raw)
        self.assertIn("按照《管理办法》有关规定，现予公示（5个工作日）。",cleaned)
        self.assertIn("一、申报条件\n二、申报材料\n姓名 | 单位\n王某 | 甲单位",cleaned)
        self.assertEqual(re.sub(r"\s+","",raw),re.sub(r"\s+","",cleaned))
