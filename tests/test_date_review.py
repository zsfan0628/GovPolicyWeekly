"""Offline regressions for the November 20-26 audit. No live sites or API keys."""
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from gov_report.crawl_issues import report_issues
from gov_report.crawler import GovCrawler
from gov_report.date_utils import parse_cn_date, resolve_date_range
from gov_report.llm_classifier import DateRequestBudget, LLMClassifier
from gov_report.llm_transport import ModelCallError
from gov_report.parser import Article, LinkItem, extract_article
from gov_report.task_state import TaskState
from gov_report.classifier import classify


class DateReviewTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.w=GovCrawler([],{},self.root,use_llm=False,use_cache=False)
        self.w.log=Mock()
        self.start,self.end=resolve_date_range(start_date="2026-11-20",end_date="2026-11-26")
        self.url="https://fixture.gov.cn/policy/notice.html"
        self.title="关于开展职务任免的通知"

    def process(self,html,list_day=None):
        self.w._memory_checkpoints.clear()  # Independent page snapshots, shared model cache.
        a=extract_article(html,self.url,self.title)
        self.w.load_article=Mock(return_value=(a,False))
        item=LinkItem(self.title,self.url,publish_date=parse_cn_date(list_day),date_reliable=bool(list_day),context="栏目:政策文件")
        self.w.verify_dates=True
        rec,_=self.w.process_candidate({"name":"fixture"},item,self.start,self.end,"政策文件",reconsider=True)
        return rec,self.w._memory_checkpoints['fixture',self.url]

    def test_audited_header_dates_and_true_in_range_control(self):
        rows=[("A34","11-24","05-25"),("A46","11-23","11-13"),("A47","11-23","09-21"),
              ("A48","11-23","11-17"),("A49","11-23","11-13"),("A50","11-23","09-21"),
              ("control","11-23","11-23")]
        for key,meta,header in rows:
            with self.subTest(key=key):
                html=(f'<meta name="PubDate" content="2026-{meta}"><h1>{self.title}</h1>'
                      f'<div>日期：<span>2026-{header} 13:22</span> 来源：官网</div><article>经研究决定，任命张某。</article>')
                rec,p=self.process(html,"2026-"+header)
                self.assertEqual(p["status"],"included" if key=="control" else "out_of_range")
                self.assertEqual(p["article"]["date_source"],"标题栏发布日期")
                if rec:
                    self.assertEqual(rec["publish_date"],"2026-11-23")

    def test_regulation_library_vs_unconfirmed_history(self):
        _,p=self.process(f"<h1>{self.title}</h1><p>2000-01-01 来源：国务院</p><article>历史法规原文。</article>")
        self.assertEqual(p["status"],"out_of_range")
        _,p=self.process("<article>根据2000-01-01的管理规定，相关手续如下。</article>")
        self.assertEqual(p["status"],"historical_hint")
        self.assertEqual(report_issues({"coverage":{"sources":[{"issues":[p]}]}}),[])
        a=extract_article('<meta name="PubDate" content="2018"><article>日期不明。</article>',
                          "https://fixture.gov.cn/xxgk2018/notice.html")
        self.assertIsNone(a.publish_date)

    def test_formal_personnel_not_generic_notice(self):
        for self.title in ("关于钱建华同志晋升职级的通知","关于黄冬生同志晋升职级、张桥同志任职的通知"):
            rec,_=self.process(f'<h1>{self.title}</h1><p>2026-11-20 来源：某厅</p><article>经研究决定，现予通知。</article>')
            self.assertEqual(rec["category"],"人事任免")

    def test_verified_model_date_and_retryable_failure(self):
        html=(f'<h1>{self.title}</h1><article>本通知已于2026-11-21在本网站首次公开。'
              '请在2026-11-26前提交全部反馈意见。</article>')
        self.w.llm=LLMClassifier(self.root/"cache.jsonl")
        def reply(payload,**options):
            rows=json.loads(payload)["日期证据"]
            key,row=next((k,r) for k,r in rows.items() if r["date"]=="2026-11-21")
            return {"id":key,"quote":row["quote"],"role":"网页发布日期"}
        with patch.object(self.w.llm,"is_available",return_value=True),patch.object(self.w.llm,"_call_api",side_effect=reply) as api:
            for _ in range(2):
                rec,_=self.process(html)
                self.assertEqual(rec["date_source"],"模型复核网页发布日期")
                self.assertEqual(rec["publish_date"],"2026-11-21")
                self.assertIn("首次公开",rec["date_review_quote"])
            self.assertEqual(api.call_count,1)
        self.w.llm.cache_enabled=False
        with patch.object(self.w.llm,"is_available",return_value=True),patch.object(self.w.llm,"_call_api",side_effect=ModelCallError("HTTP 401",kind="authentication")):
            _,p=self.process(html)
            self.assertEqual((p["status"],p["failure_kind"]),("llm_failed","date_model_failed"))

    def test_fabricated_quote_deadline_or_missing_choice_cannot_resolve(self):
        llm=LLMClassifier(cache_enabled=False)
        rows=[dict(kind="期限线索",date="2026-11-26",quote="反馈截止：2026-11-26"),
              dict(kind="正文日期线索",date="2026-11-21",quote="本通知于2026-11-21公开")]
        with patch.object(llm,"is_available",return_value=True):
            for key,quote in (("d9","编造的日期"),("d2","编造的原文"),("d1",rows[0]["quote"])):
                with patch.object(llm,"_call_api",return_value=dict(id=key,quote=quote,role="网页发布日期")):
                    self.assertFalse(llm.review_dates("测试",rows)["date"])

    def test_structured_publication_is_bound_to_article_and_local_day(self):
        current = {"@type":"NewsArticle", "mainEntityOfPage":{"@id": self.url}, "headline":self.title,
                   "datePublished":"2026-11-19T17:45:00Z", "dateModified":"2026-11-28"}
        other = dict(current, url="https://fixture.gov.cn/other.html", datePublished="2017-04-05")
        def html(nodes):
            return ('<script type="application/ld+json">'+json.dumps({"@graph":nodes})+'</script>'
                    f'<article><h1>{self.title}</h1>经研究决定，现予公布。</article>')
        rec, state = self.process(html([current, other]))
        self.assertEqual((state["status"], rec["publish_date"]), ("included","2026-11-20"))
        evidence = state["article"]["date_evidence"]
        self.assertEqual([r["date"] for r in evidence if r["kind"]=="发布元数据"], ["2026-11-20"])
        for unrelated in (other, {"@type":"WebSite","datePublished":"2026-11-20"},
                          dict(current, mainEntityOfPage="https://["),
                          dict(current, datePublished="2026-11"), dict(current, datePublished=None)):
            self.assertIsNone(extract_article(html([unrelated]), self.url).publish_date)

    def test_machine_time_and_disclosure_table_do_not_promote_other_dates(self):
        html = (f'<article><h1>{self.title}</h1><time itemprop="datePublished" datetime="2026-11-21"></time>'
                '<aside><time itemprop="datePublished" datetime="2025-01-01"></time></aside></article>')
        a = extract_article(html,self.url)
        self.assertEqual([r["date"] for r in a.date_evidence], ["2026-11-21"])
        table = ('<table><tr><th>索引号</th><td>123</td></tr><tr><th>发 布 时 间</th>'
                 '<td>2026/11/24 10:05</td></tr><tr><th>成文日期</th><td>2026-11-18</td></tr></table>')
        self.assertEqual(extract_article(table,self.url).publish_date.day, 24)
        for weak in ('<meta name="DC.date" content="2026-11-24">', '<p>生成日期：2026-11-24</p>'):
            _, state = self.process(weak+f'<h1>{self.title}</h1><article>经研究决定，现予公布。</article>')
            self.assertEqual((state["status"],state["failure_kind"]), ("detail_failed","date_unverified"))

    def test_environment_archive_uses_visible_title_and_source_bar(self):
        title = "关于使用监察文书的通知"
        html = (f"<title>纪检监察组_{title}</title><div class='xqy_title'>{title}</div>"
                "<div class='xqy_time'><span>1999-12-27</span><span>来源：中央纪委监察部</span></div>"
                "<div class='xqy_con'>根据1998年10月13日的规定，现通知如下。</div>")
        article = extract_article(html, self.url)
        self.assertEqual((article.title, article.publish_date.date().isoformat(), article.date_source),
                         (title, "1999-12-27", "标题栏发布日期"))

    def test_conflicting_structured_dates_remain_unresolved(self):
        html = (f'<meta name="PubDate" content="2026-11-18"><article><h1>{self.title}</h1>'
                '<time itemprop="datePublished" datetime="2026-11-22"></time>经研究决定，现予公布。</article>')
        _, state = self.process(html)
        self.assertEqual((state["status"],state["failure_kind"]), ("detail_failed","date_conflict"))

    def test_hlj_news_directory_is_not_an_undated_article(self):
        row = LinkItem("新闻动态","https://sthj.hlj.gov.cn/sthj/c111945/xwdt.shtml",
                       publish_date=self.start, context="栏目:通知公告")
        self.assertFalse(self.w.should_fetch_candidate(row))
        article = LinkItem("关于发布新闻动态管理办法的通知",self.url, publish_date=self.start)
        self.assertTrue(self.w.should_fetch_candidate(article))

    def test_no_date_api_for_old_url_empty_body_or_explicit_label(self):
        self.url="https://fixture.gov.cn/202101/t20210101_123.html"
        with patch.object(self.w.llm,"is_available",return_value=True),patch.object(self.w.llm,"review_dates") as api:
            _,p=self.process("<article>这是一篇没有页面刊发时间标记的历史文章。</article>")
            self.assertEqual(p["status"],"historical_hint")
            _,p=self.process('<meta name="PubDate" content="2026-11-23">',"2026-11-10")
            self.assertEqual(p["failure_kind"],"date_conflict")
            api.assert_not_called()

    def test_budget_keeps_issue_and_procurement_is_not_hard_accepted(self):
        self.w.llm.date_budget = DateRequestBudget(0)
        with patch.object(self.w.llm,"is_available",return_value=True),patch("gov_report.llm_classifier.post_judgment") as api:
            _,p=self.process(f"<h1>{self.title}</h1><article>本通知已于2026-11-22在本网站首次公开，请相关单位按要求执行。</article>")
            api.assert_not_called()
            self.assertIn("上限",p["reason"])
            self.assertEqual((p["status"], p["failure_kind"]), ("detail_failed", "date_budget_exhausted"))
            stats = self.w.llm_statistics()
            self.assertEqual((stats["date_budget_skipped"], stats["success_count"], stats["failure_count"]), (1, 0, 0))
        article=extract_article("<article><h1>专项实验室能力建设项目成交结果公告</h1>现公示本单位采购结果。</article>",self.url)
        cls=classify(article.title,article.text,{},url=self.url,context="栏目:政策文件")
        self.assertEqual(self.w.rule_bucket(article,cls)[0],"ambiguous")

    def test_parallel_limit_is_durable_and_only_applies_to_date_posts(self):
        path = self.root / "task.db"
        llm = self.w.llm
        llm.date_budget = DateRequestBudget(5, TaskState(path))
        def date_review(index):
            return llm.review_dates(str(index), [])
        with patch.object(llm, "is_available", return_value=True), patch("gov_report.llm_classifier.post_judgment",
                side_effect=lambda *a: dict(id="", role="证据不足", quote="")) as post:
            with ThreadPoolExecutor(max_workers=6) as workers:
                results = list(workers.map(date_review, range(37)))
            self.assertEqual(sum(bool(r.get("budget_exhausted")) for r in results), 32)
            llm.date_budget = DateRequestBudget(5, TaskState(path))
            self.assertTrue(date_review(40)["budget_exhausted"])
            self.assertEqual((post.call_count, llm.date_budget.used), (5, 5))
            llm._post("mock", {}, {})
            self.assertEqual((post.call_count, llm.date_budget.used), (6, 5))
            llm.date_budget = DateRequestBudget()
            self.assertTrue(all(date_review(i)["call_succeeded"] for i in range(35)))

    def test_cached_reviews_work_even_at_zero_and_retries_consume_slots(self):
        path = self.root / "dates.jsonl"
        llm = LLMClassifier(path)
        with patch.object(llm, "is_available", return_value=True), patch("gov_report.llm_classifier.post_judgment",
                return_value=dict(id="", role="证据不足", quote="")):
            self.assertTrue(llm.review_dates("cached", [])["call_succeeded"])
        llm = LLMClassifier(path)
        llm.date_budget = DateRequestBudget(0)
        with patch.object(llm, "is_available", return_value=True), patch("gov_report.llm_classifier.post_judgment") as post:
            self.assertTrue(llm.review_dates("cached", [])["from_cache"])
            self.assertTrue(llm.review_dates("other", [])["budget_exhausted"])
            self.assertEqual(llm.date_budget.used, 0)
            post.assert_not_called()
            llm.date_budget = DateRequestBudget(1)
            post.side_effect = ModelCallError("格式不支持", kind="format")
            self.assertTrue(llm.review_dates("other", [])["budget_exhausted"])
            self.assertEqual((post.call_count, llm.date_budget.used), (1, 1))

    def test_real_date_contract_over_mock_http(self):
        import requests
        llm=LLMClassifier(cache_enabled=False)
        quote="本通知于2026-11-24首次公开"
        resp=requests.Response()
        resp.status_code=200; resp.encoding="utf-8"; resp.headers["Content-Type"]="application/json"
        resp._content=json.dumps({"choices":[{"message":{"content":json.dumps(
            {"id":"d1","quote":quote,"role":"网页发布日期"})},"finish_reason":"stop"}]}).encode()
        resp._content_consumed=True
        with patch.object(llm,"is_available",return_value=True),patch("gov_report.llm_classifier.OPENAI_API_STYLE","chat_completions"),patch("gov_report.llm_transport.requests.post",return_value=resp) as post:
            result=llm.review_dates("政策文件",[dict(kind="正文日期线索",date="2026-11-24",quote=quote)])
        self.assertEqual(result["date"],"2026-11-24")
        request=post.call_args.kwargs["json"]
        self.assertEqual(set(request["response_format"]["json_schema"]["schema"]["required"]),{"id","quote","role"})
        self.assertEqual(set(json.loads(request["messages"][1]["content"])),{"标题","日期证据"})

    def test_history_does_not_hide_404_and_remains_unverified(self):
        task=TaskState(self.root/"state.db",{"sources":[{"name":"fixture"}]})
        task.put("source","fixture","state",{"finished":True})
        task.put("candidate","fixture","old",dict(item={"url":"old"},status="historical_hint",reason="仅见期前线索"))
        task.put("candidate","fixture","missing",dict(item={"url":"missing"},status="detail_failed",
                                                     reason="HTTP 404",failure_kind="not_found",http_status=404))
        summary=task.summary()
        self.assertEqual(summary["partial"],1)
        self.assertEqual(summary["counts"]["out_of_range"],0)
        self.assertEqual(summary["counts"]["historical_hint"],1)
        self.assertEqual([i["url"] for i in report_issues({"coverage":summary})],["missing"])

    def test_nov27_audit_regressions_dates_titles_channels_and_eia(self):
        from gov_report.parser import extract_links, is_channel_or_index_url
        from gov_report.pagination import DateWindow
        from gov_report.classifier import make_summary

        # 1. 1990s regulation dates parse cleanly instead of becoming date_unverified
        old_html = '<h1>省政府关于印发江苏省行政执法证件管理办法的通知</h1><p>发布日期：1995-08-31</p><article>管理办法正文。</article>'
        _, p_old = self.process(old_html)
        self.assertEqual(p_old["status"], "out_of_range")

        # 2. Short title '公告' preserves header date (2026-11-24 vs CMS 2026-11-26) and enriches title
        hlj_html = (
            '<title>公告_通知公告_省应急管理厅</title><meta name="PubDate" content="2026-11-26 14:03:43">'
            '<h1>公告</h1><div>日期：2026-11-24 18:01 来源：省应急管理厅</div>'
            '<article>黑应急公告〔2026〕50号 认定牡丹江恒丰纸业股份有限公司等10家工贸行业领域企业为安全生产标准化二级企业，现予以公告。</article>'
        )
        self.title = "公告"
        rec_hlj, _ = self.process(hlj_html, "2026-11-24")
        self.assertEqual(rec_hlj["publish_date"], "2026-11-24")
        self.assertFalse(rec_hlj["date_conflict"])
        self.assertIn("黑应急公告〔2026〕50号", rec_hlj["title"])

        # 3. Unlabeled sidebar dates never hijack URL/body dates, and accessibility toolbar clock dates are stripped
        sidebar_html = (
            '<div>热点回顾 2017-11-21</div><div>读屏开关 大字幕 退出 2026年11月28日 星期六</div>'
            '<h1>关于印发《常态化帮扶资金绩效评价办法》的通知</h1>'
            '<article>财农〔2026〕84号 现印发给你们，请遵照执行。 财政部 2026年11月16日</article>'
        )
        art_mof = extract_article(sidebar_html, "http://nys.mof.gov.cn/czpjZhengCeFaBu_2_2/202611/t20261124_4005326.htm")
        self.assertEqual(art_mof.publish_date.strftime("%Y-%m-%d"), "2026-11-24")
        self.assertNotIn("2026-11-28", [e["date"] for e in art_mof.date_evidence])

        # 4. Hubei split calendar badges and [相关文件] companion links preserve date_reliable
        hubei_list = (
            '<ul><li class="col-md-6"><h4><a href="/202611/t20261123_1.shtml">关于化工园区管理的通知</a></h4>'
            '<a href="/202611/t20261123_2.shtml">[相关解读]</a>'
            '<div class="calendar"><em>23</em> 2026-11</div></li></ul>'
        )
        links = extract_links(hubei_list, "https://nyt.hubei.gov.cn/bmdt/yw/ywtz/")
        self.assertEqual(len(links), 2)
        self.assertTrue(all(lk.date_reliable and lk.date_text == "2026-11-23" for lk in links))
        self.assertIn("相关解读", links[1].title)

        # 5. Channel index pages and 查看更多 are never treated as article candidates
        self.assertTrue(is_channel_or_index_url("https://www.miit.gov.cn/zwgk/zcwj/wjfb/tg/index.html", "通告"))
        self.assertFalse(self.w.should_fetch_candidate(LinkItem("通告", "https://www.miit.gov.cn/zwgk/zcwj/wjfb/tg/index.html", publish_date=self.start)))
        self.assertFalse(self.w.should_fetch_candidate(LinkItem("查看更多", "https://nynct.hlj.gov.cn/nynct/c115420/zfxxgk.shtml?tab=qtwj", publish_date=self.start)))

        # 6. DateWindow recovers on subsequent clean pagination pages after a mixed wrapper page
        win = DateWindow(True)
        self.assertFalse(win.observe([LinkItem("无日期导览", "https://example.gov.cn/a")], self.start))
        self.assertFalse(win.disabled)

        # 7. EIA general catalogue & hazardous waste license are not killed as single-project EIA; video & bidding are guarded
        eia_cat = classify("建设项目生态环境影响评价分类管理名录（2027年版）", "建设单位应当按本名录编制环境影响评价文件。", {}, url="https://sthjt.hubei.gov.cn/jsxmhp/t20261123_1.shtml", context="栏目:政策文件")
        self.assertFalse(eia_cat["project_eia_like"])
        self.assertTrue(eia_cat["is_relevant"])

        hw_lic = classify("关于江苏众时环境科技有限公司申请《危险废物经营许可证》审核情况公示", "项目名称：危废利用 公示期：5个工作日", {}, url="https://sthjj.nantong.gov.cn/ntshbj/jsxmgs/content/abc.html", context="栏目:公告公示")
        self.assertFalse(hw_lic["project_eia_like"])
        self.assertTrue(hw_lic["is_relevant"])

        vid_cls = classify("农业农村部 首个农耕文明领域大模型“天稷”发布", "[video:农业农村部 首个农耕文明领域大模型“天稷”发布]", {}, url="https://www.moa.gov.cn/xw/shipin/202611/t20261127_6489816.htm", context="栏目:政策法规")
        self.assertEqual(self.w.rule_bucket(Article("天稷发布", "https://www.moa.gov.cn/xw/shipin/202611/t1.htm", self.start, "[video:天稷]", []), vid_cls)[0], "reject")

        bid_cls = classify("安全生产行政执法管理信息系统运行维护服务比选公告", "现对系统运维服务进行公开比选。", {}, url="https://yjgl.nantong.gov.cn/ntaj/gggs/content/1.html", context="栏目:公告公示")
        self.assertEqual(self.w.rule_bucket(Article(bid_cls and "安全生产行政执法管理信息系统运行维护服务比选公告", "https://yjgl.nantong.gov.cn/1.html", self.start, "比选正文", []), bid_cls)[0], "ambiguous")

        # 8. Summary keeps original document sentence order (背景 -> 一是 -> 二是)
        ordered = make_summary("管理办法解读", "为规范评审活动，制定本办法。一是明确专家随机抽取，规定补抽程序。二是构建主副场协同机制，规定场地预约变更取消时限及停止评审处置程序。", {"change": ["变更", "取消", "停止"]})
        self.assertLess(ordered.index("一是"), ordered.index("二是"))

        # 9. Hanweb JCMS outer #barrierfree_container wrapper is preserved while inner toolbar is stripped
        js_html = """
        <html><body>
          <div id="barrierfree_bar">辅助浏览 放大 缩小 配色 退出</div>
          <div id="barrierfree_container">
            <h1>江苏省成品油价格调整公告（2026年第21号）</h1>
            <div>发布日期：2026-11-26 来源：价格处</div>
            <div id="zoom"><p>根据国家发展改革委公布的国内成品油价格调整信息，现将我省汽、柴油最高零售价格公布如下。</p></div>
          </div>
        </body></html>
        """
        js_art = extract_article(js_html, "https://fzggw.jiangsu.gov.cn/art/2026/11/26/art_284_11865992.html")
        self.assertIn("最高零售价格", js_art.text)
        self.assertNotIn("放大 缩小", js_art.text)
