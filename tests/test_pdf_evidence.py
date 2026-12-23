import re
import tempfile
import unittest
from datetime import date
from pathlib import Path

from pypdf import PdfReader

from gov_report.report import export_pdf_direct


class PdfEvidenceTests(unittest.TestCase):
    def export(self, records, coverage=None, theme='navy'):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = export_pdf_direct(records, Path(folder.name) / 'test.pdf', date(2026, 12, 1),
                                 date(2026, 12, 7), {}, {'coverage': coverage}, theme=theme)
        self.reader = PdfReader(path)
        self.pages = [page.extract_text().replace('\n', '') for page in self.reader.pages]
        self.links = [[ref.get_object() for ref in page.get('/Annots', [])] for page in self.reader.pages]
        self.urls = [link['/A']['/URI'] for links in self.links for link in links if '/A' in link]
        return ''.join(self.pages)

    def record(self, title, slug, **fields):
        return dict(dict(title=title, source_name='示例市工业和信息化局', publish_date='2026-12-07',
                         category='政策文件', url='https://weekly.example.test/' + slug), **fields)

    def test_unjudged_has_separate_count_and_linked_audit_rows(self):
        url = 'https://weekly.example.test/check?a=1&b=2'
        issues = [
            dict(status='unjudged', title='待判定项目', url=url, reason='正文范围不明确'),
            dict(status='detail_failed', title='访问异常项目', url='https://weekly.example.test/404'),
        ]
        self.export([], dict(counts=dict(unjudged=1, excluded=7, detail_failed=1),
                             sources=[dict(name='示例单位', issues=issues)]))
        first = self.pages[0]
        for label in ('已排除 7 条', '规则未定 1 条', '模型未开启', '不计入排除', '1 个页面访问异常'):
            self.assertIn(label, first)
        audit = next(i for i, page in enumerate(self.pages) if '规则未定候选' in page)
        self.assertIn('待判定项目', self.pages[audit])
        self.assertIn('正文范围不明确', self.pages[audit])
        self.assertIn(url, self.urls)
        self.assertTrue(any(link.get('/Dest', [None])[0] == self.reader.pages[audit].indirect_reference
                            for link in self.links[0]))
        self.assertNotIn('待判定项目', self.pages[-1])
        self.assertIn('访问异常项目', self.pages[-1])

    def test_counts_only_do_not_create_a_broken_anchor_or_imply_exclusion(self):
        text = self.export([], dict(complete=1, counts=dict(unjudged=3, excluded=0)))
        self.assertIn('规则未定 3 条', self.pages[0])
        self.assertIn('已排除 0 条', self.pages[0])
        self.assertNotIn('异常提示', text)
        self.assertFalse(self.links[0])

    def test_policy_evidence_on_full_and_compact_cards(self):
        effect = '本办法自2027年1月1日起施行。'
        deadline = '请于2027年2月10日前提交材料。'
        note = '正文提示详见附件，附件内容未解析'
        attachment = 'https://weekly.example.test/form.pdf'
        records = [
            self.record('农药生产管理办法（示发〔2026〕1号）', 'direct', focus='直接相关',
                        document_number='示发〔2026〕1号', focus_reason='标题明确涉及农药生产',
                        summary='适用于生产企业。' + effect, effective='2027-01-01', effective_quote=effect,
                        source_excerpt=effect[:-1], change_points=effect, deadline='2099-01-01'),
            self.record('制造业设备更新项目申报通知', 'indirect', focus='间接相关', related_directions='工信/技改',
                        focus_reason='涉及制造业，具体适用范围需核对', document_number='示发〔2026〕2号',
                        deadline='2027-02-10', deadline_quote=deadline, summary='第一批项目详见附件。',
                        attachment_note=note, attachments=[dict(name='申报表', url=attachment)]),
        ]
        text = self.export(records)
        for label in ('[A01]', '[C01]', '相关性：直接相关', '相关性：间接相关', '标题明确涉及农药生产',
                      '涉及制造业，具体适用范围需核对', '施行线索', '截止线索', '文号：示发〔2026〕2号',
                      effect, deadline, note):
            self.assertEqual(text.count(label), 1, label)
        self.assertNotIn('文号：示发〔2026〕1号', text)
        self.assertNotIn('2099', text)
        self.assertIn(attachment, self.urls)
        for record in records:
            self.assertGreaterEqual(self.urls.count(record['url']), 3)

    def test_long_shared_quote_and_truncated_summary_render_once_across_pages(self):
        lines = [f'示例第{i:03}号同志为示例部门副主任' for i in range(105)]
        quote = '任命：\n' + '；\n'.join(lines) + '。'
        when = '张甲同志的免职时间自2026年12月1日起计算。'
        facts = [dict(name=line[:6], quote=quote, effective_quote=quote) for line in lines]
        facts.append(dict(quote='免去张甲同志的市局副局长职务。', effective='2026-12-01', effective_quote=when))
        staff = self.record('关于职务任免的通知', 'staff', category='人事任免', summary=quote[:650],
                            personnel_facts=facts, source_excerpt=quote[:240] + '…', change_points=quote[:180] + '…')
        text = self.export([self.record('政策通知', 'policy'), staff], theme='pearl')
        first = next(page for page in self.pages if '人事任免 / 详细条目' in page)
        self.assertIn('[B01]', first)
        self.assertIn('任免原句', first)
        self.assertEqual(text.count('任命：'), 1)
        self.assertEqual(text.count(when), 1)
        self.assertEqual(re.findall('示例第[0-9]+号同志为示例部门副主任', text), lines)
        self.assertNotIn('…', text)
        self.assertGreater(sum('示例第' in page for page in self.pages), 1)

    def test_proposal_keeps_distinct_summary_and_only_verbatim_facts(self):
        quote = '张甲、李乙同志拟任市局副局长。'
        record = self.record('干部任前公示', 'proposal', category='人事任免', summary='公示期间可向组织部门反馈。',
                             personnel_stage='拟任／公示，不等于已任命', source_excerpt=quote + '…',
                             personnel_facts=[dict(quote=quote), dict(quote=quote), dict(name='无引文姓名')])
        text = self.export([record])
        self.assertEqual(text.count(quote), 1)
        self.assertIn('不等于已任命', text)
        self.assertIn(record['summary'], text)
        self.assertNotIn('无引文姓名', text)

    def test_a_substring_with_different_polarity_is_not_a_duplicate(self):
        record = self.record('事项调整通知', 'scope', summary='不再受理纸质材料。',
                             source_excerpt='受理纸质材料。')
        self.assertIn('原文摘录：受理纸质材料。', self.export([record]))
