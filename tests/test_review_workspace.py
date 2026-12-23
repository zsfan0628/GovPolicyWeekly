import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gov_report.crawler import GovCrawler
from gov_report.date_utils import resolve_date_range
from gov_report.parser import extract_article, extract_links, extract_pagination_urls
from gov_report.review import Report, recover_body


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.pdf = self.folder / "测试周报_2026-11-22_至_2026-11-28.pdf"
        self.pdf.write_bytes(b"original")
        self.row = dict(title="政策测试通知", source_name="本地站点", url="https://example.gov.cn/a.html",
                        summary="有关政策测试", publish_date="2026-11-22", category="政策文件",
                        policy_tier="强行业相关")
        self.data = self.folder / "data.json"
        self.data.write_text(json.dumps([self.row]), encoding="utf-8")

    def test_review_is_non_destructive_and_separates_issues(self):
        source = dict(name="本地站点", details=[dict(status="empty", column="文件库")],
                      issues=[dict(status="detail_failed", failure_kind="not_found"), dict(status="historical_hint")])
        (self.folder/"coverage_summary.json").write_text(json.dumps({"sources":[source]}), encoding="utf-8")
        report = Report(self.pdf)
        self.assertEqual([x["group"] for x in report.view()["rows"]], ["强行业相关","missing","history","column"])
        report.change(0,"修改后的通知","2026-11-23","泛政务参考","手工修订","本地站点",self.row["url"])
        result = report.export()
        self.assertNotEqual(result.parent, self.folder)
        self.assertTrue(result.read_bytes().startswith(b"%PDF"))
        self.assertEqual(json.loads(self.data.read_text(encoding="utf-8")), [self.row])
        self.assertEqual(self.pdf.read_bytes(), b"original")
        revision = Report(result)
        self.assertEqual(revision.view()["rows"][0]["group"], "泛政务参考")
        self.assertEqual(revision.original[0]["date_source"], "人工确认")
        self.assertEqual(revision.view()["edits"], 0)
        self.assertTrue((result.parent/"review_log.json").is_file())

    def test_manual_input_validation(self):
        report = Report(self.pdf)
        for day, url in [("2026-11-21","https://example.gov.cn/b.html"), ("2026-11-26","file:///invalid"),
                         ("2026-11-27",self.row["url"])]:
            with self.assertRaises(ValueError):
                report.change(-1, "任免决定", day, "人事任免", "经研究决定", "测试部门", url)
        self.assertEqual(report.view()["total"], 1)
        report.change(-1, "任免决定", "2026-11-27", "人事任免", "经研究决定", "测试部门","https://example.gov.cn/b.html")
        self.assertEqual(report.view()["total"], 2)
        with self.assertRaises(ValueError):
            report.change(-1,"相同链接","2026-11-27","人事任免","测试","测试部门","http://www.example.gov.cn/b.html#top")

    def test_duplicate_cannot_be_restored_over_a_manual_supplement(self):
        from gov_report.review import ReviewSession
        review = ReviewSession(None)
        review.report = Report(self.pdf)
        errors = []
        review.error.connect(errors.append)
        review.remove(0,False)
        review.report.change(-1, "补录文件", "2026-11-23", "泛政务参考", "补录摘要",
                             "测试机构", self.row["url"].replace("https:", "http:"))
        review.remove(0,True)
        self.assertIn("重复", errors[0])
        self.assertIsNone(review.report.records[0])
        review.report.records[0] = self.row
        with self.assertRaisesRegex(ValueError,"重复"):
            review.report.export()

    def test_body_recovery_is_explicit_and_does_not_trust_update_date(self):
        issue = dict(self.row, group="body")
        html = "<h1>政策测试通知</h1><article>更新日期：2026-11-25。以下为一段已找回的通知内容，不虚构正式发布日期。</article>"
        with patch("gov_report.http.HttpClient.fetch_text", return_value=(html, issue["url"])) as fetch:
            data = recover_body(issue)
            self.assertIn("已找回",data["body"])
            self.assertFalse(data["publish_date"])
            with self.assertRaises(ValueError):
                recover_body(dict(issue,url="https://example.gov.cn.invalid/other"))
            fetch.assert_called_once()


class RetrievalTests(unittest.TestCase):
    def test_publisher_paragraphs_and_tables_are_not_split_at_inline_spans(self):
        html = ('<div class="bt-content"><p>本次公告的执行时间为<span>2026</span>年11月26日，'
                '以下为最高零售价格。</p><p>单位：元<span>/</span>吨</p>'
                '<table><tr><td>项目</td><td>价格</td></tr></table></div>')
        body = extract_article(html,"https://example.gov.cn/document").text
        self.assertIn("2026年11月26日", body)
        self.assertIn("单位：元/吨", body)
        self.assertIn("项目 | 价格", body)

    def test_only_known_direction_and_article_paths_are_allowed(self):
        base = "https://nnsa.mee.gov.cn/zcwj/haqjwj/wj/"
        url = "http://www.mee.gov.cn/xxgk2018/202611/t20261120_1187141.html"
        html = "".join(f'<li><a href="{target}">政策通知</a><span>2026-11-17</span></li>' for target in [
            url, url.replace("www.mee.gov.cn","unknown.mee.gov.cn"),url.replace(".cn/",".cn.invalid/"),
            url.replace("www.", "user@www."), "http://www.mee.gov.cn/index.html"
        ])
        self.assertEqual([x.url for x in extract_links(html,base)],[url])
        self.assertFalse(extract_links(html, "https://other.gov.cn/zcwj/"))
        self.assertFalse(extract_pagination_urls(f'<a href="{url}">下一页</a>', base))

    def test_repeated_list_downloads_reuse_parsing_but_detect_new_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker=GovCrawler([],{},tmp,cache_dir=Path(tmp)/"cache",use_llm=False)
            url="https://example.gov.cn/list/"
            original='<li><a href="/test.html">关于印发管理办法的通知</a><span>2026-11-15</span></li>'
            with patch("gov_report.crawler.extract_links", wraps=extract_links) as parse:
                first=worker._parse_list(original,url,"测试","文件")[0]
                first[0].context="污染"
                second=worker._parse_list(original,url,"测试","其他栏目")[0]
                self.assertNotEqual(second[0].context,"污染")
                self.assertTrue(second[0].date_reliable)
                self.assertEqual(second[0].publish_date, first[0].publish_date)
                changed=worker._parse_list(original.replace("11-15","11-22"),url,"测试","文件")[0]
                self.assertEqual(changed[0].publish_date.day,22)
                self.assertEqual(parse.call_count,2)

    def test_directory_reaches_date_stop_and_does_not_follow_historical_details(self):
        base = "https://nnsa.mee.gov.cn/zcwj/haqjwj/wj/"
        source = {"name":"示例站点","base_url":base,"crawl_scope":{"urls":[base],"date_stop":True,"column_names":["文件"]}}
        def page(url):
            n = int(url.rstrip("/").split("/")[-1]) if url!=base else 0
            if n>=4:
                raise AssertionError("unexpected extra pages")
            day = 17 - n
            html = "".join(f'<li><a href="https://www.mee.gov.cn/file/t202611{day}_{i}.html">关于印发管理办法的通知</a>'
                           f'<span>2026-11-{day}</span></li>' for i in range(15))
            return html+f'<a rel="next" href="{base}{n+1}">下一页</a>', url
        with tempfile.TemporaryDirectory() as tmp:
            worker=GovCrawler([source],{},tmp,use_cache=False,use_llm=False)
            worker.log=Mock()
            worker.client.fetch_text=Mock(side_effect=page)
            worker.crawl_source(source,*resolve_date_range(start_date="2026-11-22",end_date="2026-11-28"))
            self.assertEqual(worker.client.fetch_text.call_count,3)
            self.assertEqual(len(worker._memory_checkpoints),45)
