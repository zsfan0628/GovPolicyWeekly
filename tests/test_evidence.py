import unittest

from gov_report.evidence import document_facts, personnel_facts, personnel_summary, relevance


class PersonnelEvidenceTests(unittest.TestCase):
    def decisions(self, text, title="人事任免通知"):
        facts = personnel_facts(title, text)
        for fact in facts:
            self.assertIn(fact["quote"], text)
            compact = "".join(fact["quote"].split())
            for field in ("name", "action", "office"):
                self.assertIn(fact[field], compact)
        return [(f["name"], f["action"], f["office"]) for f in facts]

    def test_multiple_actions_keep_sentence_and_deduplicate_summary(self):
        line = "一、任命张三同志为省农业农村厅副厅长，免去李四同志的省农业农村厅副厅长职务。"
        self.assertEqual(self.decisions(line), [
            ("张三", "任命", "省农业农村厅副厅长"), ("李四", "免去", "省农业农村厅副厅长职务"),
        ])
        self.assertEqual(personnel_summary(personnel_facts("任免", line * 2)), line)

    def test_shared_office_and_rank_not_a_second_name(self):
        text = "经研究决定：张三、李四同志任市局副局长；王五同志任市局党组书记、一级调研员。"
        self.assertEqual(self.decisions(text), [
            ("张三", "任", "市局副局长"), ("李四", "任", "市局副局长"),
            ("王五", "任", "市局党组书记、一级调研员"),
        ])
        self.assertEqual(self.decisions("张三、李四同志分别任局长、副局长。"), [])

    def test_shared_verb_and_explicit_subject_changes(self):
        text = ("经研究，决定任命张三为局长、李四为副局长，同时免去其担任的办公室主任职务。"
                "王五同志拟晋升为二级调研员，赵六同志任市局副局长。")
        self.assertEqual(self.decisions(text), [
            ("张三", "任命", "局长"), ("李四", "任命", "副局长"), ("李四", "免去", "办公室主任职务"),
            ("王五", "拟晋升为", "二级调研员"), ("赵六", "任", "市局副局长"),
        ])

    def test_archived_promotion_and_probation_wording(self):
        text = ("经研究，决定：\n张三同志任市财政局财政结算中心主任、一级主任科员，试用期一年，免去其原任职务职级；\n"
                "李四同志晋升市财政局财政结算中心四级调研员，免去其原任职务职级。")
        self.assertEqual(self.decisions(text), [
            ("张三", "任", "市财政局财政结算中心主任、一级主任科员"), ("张三", "免去", "原任职务职级"),
            ("李四", "晋升", "市财政局财政结算中心四级调研员"), ("李四", "免去", "原任职务职级"),
        ])

    def test_archived_line_breaks_inside_names_and_positions(self):
        text = ("厅党组会议研究决定：\n张三\n同志晋升\n省生态环境厅\n大气环境处一\n级主任科员\n；\n"
                "李四同\n志任省生态环境厅\n监测中心副主任。\n免去\n王\n五同志市生态环境局\n副局长职务\n。")
        self.assertEqual(self.decisions(text), [
            ("张三", "晋升", "省生态环境厅大气环境处一级主任科员"),
            ("李四", "任", "省生态环境厅监测中心副主任"), ("王五", "免去", "市生态环境局副局长职务"),
        ])

    def test_shared_heading_is_part_of_quote(self):
        line = "免去：\n张三同志市局副局长职务；\n李四同志\n办公室主任职务。"
        self.assertEqual(self.decisions(line), [
            ("张三", "免去", "市局副局长职务"), ("李四", "免去", "办公室主任职务"),
        ])
        self.assertEqual(personnel_summary(personnel_facts("任免", line)), line)

    def test_hiring_nomination_and_explicit_removal(self):
        text = "聘用张三同志为市财政局会计师（副高六级）；提名李四同志为市生态环境局副局长人选。王五同志不再担任市局局长职务。"
        self.assertEqual(self.decisions(text), [
            ("张三", "聘用", "市财政局会计师（副高六级）"), ("李四", "提名", "市生态环境局副局长人选"),
            ("王五", "不再担任", "市局局长职务"),
        ])

    def test_proposals_do_not_promote_history_or_assign_dates(self):
        title = "干部任职前公示"
        text = ("张三，男，现任市局副局长，拟任市局局长。李四同志现任市局处长，拟晋升为二级调研员。"
                "拟任命王五为市局副局长。赵六同志任办公室主任。任职时间从2026年6月1日起。")
        self.assertEqual(self.decisions(text, title), [
            ("张三", "拟任", "市局局长"), ("李四", "拟晋升为", "二级调研员"),
            ("王五", "拟任命", "市局副局长"),
        ])
        self.assertFalse(any("effective" in f for f in personnel_facts(title, text)))

    def test_no_invented_decision_in_title_or_qualifications(self):
        title = "关于张三同志任职的通知"
        for line in ("经研究决定，现予通知。", "张三同志曾任市局副局长。", "张三同志任职资格评审委员会委员。",
                     "有关同志任组长。", "张三同志任职时间从2026年2月1日起。", "任命张三。", "免去其原职务。"):
            with self.subTest(line=line):
                self.assertEqual(self.decisions(title + "\n" + line, title), [])
        self.assertEqual(personnel_summary([]), "")

    def test_policy_language_is_not_an_appointment(self):
        for text in ("不得兼任社会团体领导职务。", "配备与巡视任务相适应的专职干部。", "受到责任追究的党政领导干部。",
                     "注重选拔任用符合要求的干部。", "分管负责任副组长。", "对不胜任工作的另派人选。"):
            with self.subTest(text=text):
                self.assertEqual(self.decisions(text), [])

    def test_explicit_start_not_meeting_or_publication(self):
        date_line = "任职时间从2026年11月11日起计算。"
        text = "发布时间：2026-11-23\n厅党组研究决定：\n张三同志任省厅监测中心主任（试用期一年）。\n" + date_line
        facts = personnel_facts("关于张三同志任职的通知", text)
        self.assertEqual(facts[0]["effective"], "2026-11-11")
        self.assertEqual(facts[0]["effective_quote"], date_line)
        self.assertEqual(personnel_summary(facts), facts[0]["quote"] + "\n" + date_line)

    def test_date_binding_per_person_and_action(self):
        text = ("张三同志任市局局长，免去其原职务。李四同志任市局副局长，任职时间自2026年6月1日起。"
                "张三同志的任职时间从2026年5月3日起计算。")
        facts = personnel_facts("任免", text)
        self.assertEqual([f.get("effective") for f in facts], ["2026-05-03", None, "2026-06-01"])
        self.assertIn("张三同志的任职时间", facts[0]["effective_quote"])
        self.assertEqual(facts[-1]["quote"], facts[-1]["effective_quote"])

    def test_parenthesized_or_preposed_date_stays_local(self):
        text = "任命张三为局长（任职时间从2026年2月3日起）。李四同志自2026年3月1日起任副局长。"
        facts = personnel_facts("任免", text)
        self.assertEqual([f["effective"] for f in facts], ["2026-02-03", "2026-03-01"])
        self.assertTrue(all(f["quote"] == f["effective_quote"] for f in facts))

    def test_ambiguous_invalid_or_missing_dates(self):
        for text in ("张三同志任局长；李四同志任副局长。任职时间从2026年5月1日起。",
                     "张三同志任局长。李四同志另有任用。任职时间从2026年5月1日起。",
                     "张三同志任局长。李四同志任职时间从2026年5月1日起。",
                     "张三同志任局长。任职时间从2026年5月1日起。任职时间从2026年6月1日起。",
                     "张三同志任局长，试用期一年，任职时间自发文之日起算。2026年5月1日",
                     "张三同志任局长。任职时间从2026年2月29日起。",
                     "张三同志拟任局长。任职时间从2026年6月1日起。"):
            with self.subTest(text=text):
                facts = personnel_facts("任免", text)
                self.assertTrue(facts)
                self.assertFalse(any("effective" in f or "effective_quote" in f for f in facts))


class PolicyEvidenceTests(unittest.TestCase):
    def test_number_from_label_not_earlier_citation(self):
        text = "根据《原办法》（国发〔2022〕9号）修订。\n发文字号：\n工信部节函〔2026〕 343 号\n成文日期：2026-11-12"
        self.assertEqual(document_facts("工作通知", text)["document_number"], "工信部节函〔2026〕343号")
        for number in ("财农〔2026〕84号", "鄂农函[2026]147号", "公告第1086号", "令第50号"):
            self.assertEqual(document_facts("文件", number + "\n各有关单位：")["document_number"], number)

    def test_references_are_not_document_numbers(self):
        for text in ("根据《有关规定》（国发〔2024〕6号）办理。", "按照《条例》（国务院令第123号）办理。",
                     "依据苏工信创新〔2025〕418号文件要求。", "文号：无\n详见《附件》（财税〔2018〕74号）。",
                     "申请人需遵守《办法》（农业农村部公告第123号）的规定。"):
            with self.subTest(text=text):
                self.assertNotIn("document_number", document_facts("项目公示", text))

    def test_calendar_dates_and_verbatim_quotes(self):
        effect = "本办法自2028年2月29日起正式施行，原办法同时废止。"
        deadline = "请于2027年12月20日前将意见反馈至我厅。"
        info = document_facts("通知", "发布日期：2027-12-01\n" + effect + deadline)
        self.assertEqual((info["effective"], info["effective_quote"]), ("2028-02-29", effect))
        self.assertEqual((info["deadline"], info["deadline_quote"]), ("2027-12-20", deadline))

    def test_draft_has_feedback_deadline_not_effective_date(self):
        info = document_facts("公开征求意见的通知", "本办法自2027年1月1日起施行。反馈截止日期为2026-12-01。")
        self.assertNotIn("effective", info)
        self.assertEqual(info["deadline"], "2026-12-01")

    def test_unsupported_dates_are_absent(self):
        for text in ("原办法自2020年1月1日起施行。", "本细则拟自2026年7月1日起施行。",
                     "原《办法》自2022年1月1日起施行。", "申报截至2026年1月1日已收到30份材料。",
                     "《旧通知》（国发〔2022〕3号）自2022年1月1日起执行。",
                     "自2026年2月30日起正式实施。申报截止时间为2026-13-01。",
                     "第一批自2026年6月1日起施行。第二批自2026年7月1日起施行。",
                     "省级申报截止时间：2026年6月1日；市级申报截止时间：2026年5月10日。",
                     "发文日期：2026-06-01。公示期至2026年6月10日。"):
            with self.subTest(text=text):
                self.assertFalse({"effective", "deadline", "effective_quote", "deadline_quote"} & document_facts("通知", text).keys())

    def test_industry_signal_and_scope(self):
        for title, body, expected in (
            ("农药登记管理办法", "", "直接相关"),
            ("关于化工园扩区调区的公示", "", "直接相关"),
            ("生产许可公示", "本批次涉及危险化学品生产企业。", "直接相关"),
            ("制造业设备更新通知", "申报对象包括农药生产企业。", "直接相关"),
            ("危险废物经营许可证审批公示", "", "间接相关"),
            ("排污许可管理办法", "", "间接相关"),
            ("安全生产专项检查", "本次检查不涉及化工企业。", "间接相关"),
            ("环境影响评价分类调整", "避免被误归类为化工行业而增加企业不必要的负担。", "间接相关"),
            ("危险废物经营许可公示", "2、经营地址：示例市化工园区北路。", "间接相关"),
            ("通知", "办公地址：示例化工园区。", "泛政务参考"),
            ("通知", "联系地址：示例化工园区。申报对象包括农药生产企业。", "直接相关"),
            ("数字化工作推进通知", "绿化工程建设。", "泛政务参考"),
            ("医疗装备推广项目公示", "中小企业可申报。", "泛政务参考"),
            ("通知", "下一篇：关于加强农药管理的通知\n相关阅读：\n危险化学品登记管理办法", "泛政务参考"),
            ("通知", "根据《农药管理条例》有关规定办理。", "泛政务参考"),
        ):
            with self.subTest(title=title, body=body):
                self.assertEqual(relevance(title, body)[0], expected)

    def test_personnel_is_separate_from_industry_and_policy_dates(self):
        info = document_facts("化工园区人事任免", "张三同志任主任。本办法自2026年8月1日起施行。", True)
        self.assertEqual(info["focus"], "人事任免")
        self.assertEqual(info["personnel_facts"][0]["name"], "张三")
        self.assertNotIn("effective", info)
