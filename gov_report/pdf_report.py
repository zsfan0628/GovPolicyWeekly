"""Portable, embedded-font report layout shared by desktop and CLI exports."""

from __future__ import annotations

import io
import os
import re
import tempfile
import threading
from collections import Counter
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    HRFlowable,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from .crawl_issues import report_issues
from .evidence import personnel_summary


MARGIN_X = 17 * mm
WIDTH = A4[0] - 2 * MARGIN_X
FONT_DIR = Path(__file__).resolve().parent.parent / 'assets' / 'fonts'
_FONT_LOCK = threading.Lock()

# Backward-compatible module constants
INK, MUTED, BLUE, SLATE, GREEN = '#1B2733', '#5B6B79', '#1E5680', '#5A6B7C', '#286E60'

THEMES: dict[str, dict[str, str]] = {
    'navy': {
        'name': 'navy',
        'page_bg': '#FFFFFF',
        'card_bg': '#FFFFFF',
        'ink': '#1B2733',
        'body_ink': '#263544',
        'muted': '#5B6B79',
        'line': '#D6E0E8',
        'soft_line': '#E6EDF2',
        'masthead_bg': '#163A59',
        'masthead_accent': '#4FA3D1',
        'masthead_kicker': '#A9CCE3',
        'masthead_title': '#FFFFFF',
        'masthead_sub': '#D6E6F2',
        'stat_bg': '#F6F9FC',
        'stat_border': '#DCE6EE',
        'strip_bg': '#F8FAFC',
        'notice_bg': '#F4F7FA',
        'notice_border': '#CBD8E3',
        'warn_bg': '#FEF6EC',
        'warn_head_bg': '#FCEBD6',
        'warn_accent': '#B86B19',
        'warn_ink': '#6E3E0B',
        'table_head_bg': '#EAF1F6',
        'zebra_bg': '#F8FAFC',
        'summary_bg': '#F7F9FB',
        'change_bg': '#F2F7FB',
        'core': '#1E5680',
        'core_bg': '#EDF4FA',
        'core_soft': '#F5F9FC',
        'personnel': '#286E60',
        'personnel_bg': '#EAF4F1',
        'personnel_soft': '#F3F9F7',
        'general': '#5A6B7C',
        'general_bg': '#F1F4F7',
        'general_soft': '#F8FAFC',
    },
    'pearl': {
        'name': 'pearl',
        'page_bg': '#F8F7F5',
        'card_bg': '#FDFCFC',
        'ink': '#322E30',
        'body_ink': '#3D383A',
        'muted': '#6E6669',
        'line': '#DFD9DB',
        'soft_line': '#EAE5E6',
        'masthead_bg': '#EFE7E9',
        'masthead_accent': '#845E69',
        'masthead_kicker': '#845E69',
        'masthead_title': '#2C2729',
        'masthead_sub': '#665E61',
        'stat_bg': '#FDFCFC',
        'stat_border': '#E2DCDE',
        'strip_bg': '#F4F0EE',
        'notice_bg': '#F2EEE9',
        'notice_border': '#D9D0C7',
        'warn_bg': '#FAF1EA',
        'warn_head_bg': '#F4E5D8',
        'warn_accent': '#A35D38',
        'warn_ink': '#68381E',
        'table_head_bg': '#EFE7E9',
        'zebra_bg': '#F5F2F0',
        'summary_bg': '#F7F4F2',
        'change_bg': '#F4ECEE',
        'core': '#845E69',
        'core_bg': '#F3EAED',
        'core_soft': '#FAF6F7',
        'personnel': '#7A6248',
        'personnel_bg': '#F2ECE4',
        'personnel_soft': '#FAF7F3',
        'general': '#756C68',
        'general_bg': '#F1EEEC',
        'general_soft': '#FAF8F7',
    },
}

_EXACT_SHORT_SOURCES = {
    '中华人民共和国工业和信息化部': '工业和信息化部',
    '中华人民共和国农业农村部': '农业农村部',
    '中华人民共和国生态环境部': '生态环境部',
    '中华人民共和国应急管理部': '应急管理部',
    '中华人民共和国财政部': '财政部',
    '国家发展和改革委员会': '国家发展改革委',
    '国家市场监督管理总局': '市场监管总局',
    '国家卫生健康委员会': '国家卫健委',
}

_SUFFIX_SHORTENINGS = (
    ('发展和改革委员会', '发展改革委'),
    ('工业和信息化厅', '工信厅'),
    ('工业和信息化局', '工信局'),
    ('经济和信息化厅', '经信厅'),
    ('经济和信息化局', '经信局'),
    ('市场监督管理局', '市场监管局'),
    ('卫生健康委员会', '卫健委'),
    ('人力资源和社会保障厅', '人社厅'),
    ('人力资源和社会保障局', '人社局'),
    ('住房和城乡建设厅', '住建厅'),
    ('住房和城乡建设局', '住建局'),
    ('自然资源和规划局', '自然资源规划局'),
)

_DIRECTION_SHORT = {
    '产业扶持/项目申报': '产业扶持',
    '生态环境/排污': '生态/排污',
    '化工/危化品': '化工/危化',
    '农药/农资': '农药/农资',
    '安全生产': '安全生产',
    '工信/技改': '工信/技改',
}


def resolve_theme(theme: str | None = None, context: dict | None = None) -> dict[str, str]:
    key = str(theme or (context or {}).get('pdf_theme') or os.environ.get('GOV_PDF_THEME') or 'navy').strip().lower()
    return THEMES.get(key, THEMES['navy'])


def short_source_name(name: str) -> str:
    """Standardized concise agency display name for narrow index columns; full name stays in detail cards."""
    raw = str(name or '').strip()
    if not raw:
        return ''
    if raw in _EXACT_SHORT_SOURCES:
        return _EXACT_SHORT_SOURCES[raw]
    if raw.startswith('中华人民共和国') and len(raw) > 8:
        raw = raw[len('中华人民共和国'):]
    for old, new in _SUFFIX_SHORTENINGS:
        if raw.endswith(old):
            return raw[:-len(old)] + new
    return raw


def index_tag_label(record: dict, prefix: str) -> str:
    """Compact semantic tag shown in the index table's 方向/文种 column (never slices mid-phrase)."""
    raw_doc = str(record.get('official_document_type') or '').strip()
    raw_sub = str(record.get('policy_subtype') or '').strip()
    doc_type = raw_doc if raw_doc and raw_doc.lower() != 'none' else (
        '' if raw_sub.lower() in {'', 'none', '其他政策文件'} else raw_sub
    )
    if prefix == 'B':
        stage = str(record.get('personnel_stage') or '').strip()
        title = str(record.get('title') or '')
        if '拟任' in stage or '公示' in stage or '公示' in doc_type or '公示' in title:
            return '任前公示'
        if doc_type in {'通知', '决定', '公告', '通告', '通报', '批复'}:
            return f'任免{doc_type}'
        if '任免文件' in stage:
            return '任免文件'
        return '人事任免'
    dirs = [d.strip() for d in str(record.get('related_directions') or '').split('、') if d.strip()]
    if dirs:
        first = _DIRECTION_SHORT.get(dirs[0], dirs[0])
        return f'{first}+{len(dirs) - 1}' if len(dirs) > 1 else first
    if doc_type:
        head = re.split(r'[，,；;（(]', doc_type)[0].strip()
        return head if len(head) <= 6 else '政策文件'
    return '综合政务' if prefix == 'C' else '政策文件'


def register_fonts():
    with _FONT_LOCK:
        for weight in ('Regular', 'Medium', 'Bold'):
            name = 'GovSans' + weight
            if name not in pdfmetrics.getRegisteredFontNames():
                path = FONT_DIR / f'SourceHanSansCN-{weight}.ttf'
                if not path.is_file():
                    raise FileNotFoundError('报告字体缺失，请使用包含 assets/fonts 的完整软件包')
                pdfmetrics.registerFont(TTFont(name, str(path)))
        pdfmetrics.registerFontFamily('GovSansRegular', normal='GovSansRegular', bold='GovSansBold')


def safe_text(value):
    return escape(str(value or '')).replace('\n', '<br/>')


def source_link(label, url, color=BLUE):
    label = safe_text(label)
    try:
        parts = urlsplit(str(url or '').strip())
        valid = parts.scheme.lower() in {'http', 'https'} and parts.netloc and not parts.username and not parts.password
    except ValueError:
        valid = False
    if not valid:
        return label
    return f'<a href="{escape(str(url).strip(), quote=True)}" color="{color}">{label}</a>'


def clean_excerpt(value, title='', existing=''):
    """Only remove exact repetitions/title copies, never infer missing facts."""
    parts = re.split(r'[\n；]+', str(value or ''))
    existing_parts = {p.strip() for p in re.split(r'[\n；]+', str(existing or '')) if p.strip()}
    result = []
    for part in parts:
        part = part.strip()
        if part and part != str(title).strip() and part not in existing_parts and part not in result:
            result.append(part)
    return '\n'.join(result)


def _date_clues(record):
    clues = {}
    for field, label in (('effective', '施行线索'), ('deadline', '截止线索')):
        quote = str(record.get(field + '_quote') or '').strip()
        if record.get(field) and quote:
            clues.setdefault(quote, []).append(label)
    return clues


def _briefing_text(record, personnel=''):
    title = record.get('title')
    raw = str(record.get('summary') or '').strip()
    # The crawler caps the personnel summary mid-quote. Keep the complete
    # evidence instead, without discarding a separately written summary.
    if personnel and personnel.startswith(raw.rstrip('…')):
        raw = ''
    summary = clean_excerpt(raw, title, existing=personnel)
    if not summary and not personnel:
        summary = '未提取到可独立阅读的摘要，请查看原文。'
    existing = '\n'.join((summary, personnel, *_date_clues(record)))

    # Match whole sentences, never a substring that might omit a negation.
    def supplement(value, shown):
        if not value:
            return ''
        sentences = {s.strip().removesuffix('。') for s in re.split(r'[\n；]+|(?<=[。！？])', shown)}
        result = []
        for line in clean_excerpt(value, title, shown).splitlines():
            snippet = line.rstrip('…').removesuffix('。')
            if snippet in sentences:
                continue
            if line.endswith('…') and any(s.startswith(snippet) for s in sentences):
                continue
            result.append(line)
        return '\n'.join(result)

    points = supplement(record.get('change_points'), existing)
    excerpt = supplement(record.get('source_excerpt'), existing + '\n' + points)
    return summary, excerpt, points


def is_general_policy(record: dict) -> bool:
    """Keep explicit report tiers; indirect relevance belongs in the reference section."""
    if '人事任免' in str(record.get('category', '')):
        return False
    tier = str(record.get('policy_tier') or '')
    if tier == '泛政务参考':
        return True
    if tier == '强行业相关':
        return False
    relevance = str(record.get('focus') or record.get('industry_relevance') or '')
    if relevance in {'间接相关', '泛政务参考'}:
        return True
    has_dirs = bool(str(record.get('related_directions') or '').strip())
    has_hits = bool(str(record.get('policy_hits') or '').strip())
    if relevance in {'未单独确认', 'low', 'none'} and not has_dirs and not has_hits:
        return True
    return False


def grouped_records(records):
    core_policy, general_policy, personnel = [], [], []
    for record in sorted(records, key=lambda r: str(r.get('publish_date', '')), reverse=True):
        if '人事任免' in str(record.get('category', '')):
            personnel.append(record)
        elif is_general_policy(record):
            general_policy.append(record)
        else:
            core_policy.append(record)
    if general_policy:
        return [
            ('A', '政策文件（强行业相关）', core_policy),
            ('C', '政策文件（泛政务参考）', general_policy),
            ('B', '人事任免', personnel),
        ]
    return [('A', '政策文件', core_policy), ('B', '人事任免', personnel)]


class SmartTable(Table):
    """Splits strictly between rows unless a single pathological row exceeds page height."""

    def split(self, availWidth, availHeight):
        self.splitInRow = 1 if any((h or 0) > 620 for h in getattr(self, '_rowHeights', ())) else 0
        return super().split(availWidth, availHeight)


class SectionRule(Flowable):
    """Editorial section divider bar with left accent block."""

    def __init__(self, accent: str, line_color: str):
        super().__init__()
        self.accent = accent
        self.line_color = line_color
        self.height = 5
        self.keepWithNext = True

    def wrap(self, width, height):
        self.width = width
        return width, self.height

    def draw(self):
        c = self.canv
        c.setFillColor(colors.HexColor(self.accent))
        c.rect(0, 1.5, 28, 2.2, fill=1, stroke=0)
        c.setStrokeColor(colors.HexColor(self.line_color))
        c.setLineWidth(0.6)
        c.line(32, 2.6, self.width, 2.6)


class ReportDocument(BaseDocTemplate):
    def __init__(self, target, period, total=0, theme: dict[str, str] | None = None):
        super().__init__(
            target,
            pagesize=A4,
            leftMargin=MARGIN_X,
            rightMargin=MARGIN_X,
            topMargin=50,
            bottomMargin=46,
            title='政策与人事信息周报',
            author='GovPolicyWeekly',
        )
        self.period = period
        self.total = total
        self.theme = theme or THEMES['navy']
        self.addPageTemplates(
            PageTemplate(
                'report',
                frames=[
                    Frame(
                        self.leftMargin,
                        self.bottomMargin,
                        self.width,
                        self.height,
                        leftPadding=0,
                        rightPadding=0,
                        topPadding=0,
                        bottomPadding=0,
                    )
                ],
                onPage=self.decorate,
            )
        )

    def decorate(self, canvas, doc):
        canvas.saveState()
        t = self.theme
        if t['page_bg'].upper() != '#FFFFFF':
            canvas.setFillColor(colors.HexColor(t['page_bg']))
            canvas.rect(0, 0, A4[0], A4[1], stroke=0, fill=1)

        left, right = self.leftMargin, A4[0] - self.rightMargin
        # Running header
        canvas.setFillColor(colors.HexColor(t['core']))
        canvas.rect(left, A4[1] - 31, 16, 2.5, stroke=0, fill=1)
        canvas.setFont('GovSansMedium', 7.6)
        canvas.drawString(left + 22, A4[1] - 30.5, 'POLICY WEEKLY · 政务与行业政策监测内参')
        canvas.setFillColor(colors.HexColor(t['muted']))
        canvas.setFont('GovSansRegular', 7.6)
        canvas.drawRightString(right, A4[1] - 30.5, self.period)

        # Running footer
        canvas.drawString(left, 24, '政策与人事信息周报 · 农药化工企业信息参考')
        canvas.drawRightString(right, 24, f'第 {doc.page} / {self.total or doc.page} 页')

        canvas.setStrokeColor(colors.HexColor(t['line']))
        canvas.setLineWidth(0.5)
        canvas.line(left, A4[1] - 39, right, A4[1] - 39)
        canvas.line(left, 36, right, 36)
        canvas.restoreState()

    def afterFlowable(self, flowable):
        if getattr(flowable, 'outline', None):
            title, key = flowable.outline
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(title, key, 0)


class Layout:
    def __init__(self, records, start, end, context, theme: str | None = None):
        self.records = records
        self.groups = grouped_records(records)
        self.context = context or {}
        self.theme = resolve_theme(theme, self.context)
        self.issues = report_issues(self.context)
        self.unjudged = [
            (source.get('name', ''), item)
            for source in (self.context.get('coverage') or {}).get('sources', [])
            for item in source.get('issues', []) if item.get('status') == 'unjudged'
        ]
        self.period = f'{start:%Y-%m-%d} 至 {end:%Y-%m-%d}'
        t = self.theme
        self.styles = {
            'kicker': ParagraphStyle(
                'kicker', fontName='GovSansMedium', fontSize=7.8, leading=11,
                textColor=colors.HexColor(t['masthead_kicker']), wordWrap='CJK',
            ),
            'masthead_title': ParagraphStyle(
                'masthead_title', fontName='GovSansBold', fontSize=19.5, leading=26,
                textColor=colors.HexColor(t['masthead_title']), spaceAfter=2, wordWrap='CJK',
            ),
            'masthead_sub': ParagraphStyle(
                'masthead_sub', fontName='GovSansRegular', fontSize=8.6, leading=12.5,
                textColor=colors.HexColor(t['masthead_sub']), wordWrap='CJK',
            ),
            'stat_num': ParagraphStyle(
                'stat_num', fontName='GovSansBold', fontSize=20, leading=24,
                textColor=colors.HexColor(t['core']), spaceAfter=2,
            ),
            'stat_label': ParagraphStyle(
                'stat_label', fontName='GovSansMedium', fontSize=8.0, leading=11.5,
                textColor=colors.HexColor(t['muted']), wordWrap='CJK',
            ),
            'heading': ParagraphStyle(
                'heading', fontName='GovSansBold', fontSize=13, leading=18,
                textColor=colors.HexColor(t['ink']), spaceBefore=8, spaceAfter=4,
                keepWithNext=True, wordWrap='CJK',
            ),
            'subheading': ParagraphStyle(
                'subheading', fontName='GovSansBold', fontSize=10.5, leading=15,
                textColor=colors.HexColor(t['ink']), spaceBefore=7, spaceAfter=4,
                keepWithNext=True, wordWrap='CJK',
            ),
            'body': ParagraphStyle(
                'body', fontName='GovSansRegular', fontSize=9.4, leading=14.6,
                textColor=colors.HexColor(t['body_ink']), wordWrap='CJK', spaceAfter=2,
            ),
            'compact_body': ParagraphStyle(
                'compact_body', fontName='GovSansRegular', fontSize=8.7, leading=13.2,
                textColor=colors.HexColor(t['body_ink']), wordWrap='CJK',
            ),
            'small': ParagraphStyle(
                'small', fontName='GovSansRegular', fontSize=8.0, leading=12.0,
                textColor=colors.HexColor(t['muted']), wordWrap='CJK',
            ),
            'warn': ParagraphStyle(
                'warn', fontName='GovSansRegular', fontSize=8.1, leading=12.2,
                textColor=colors.HexColor(t['warn_ink']), wordWrap='CJK',
            ),
            'entry_title': ParagraphStyle(
                'entry_title', fontName='GovSansBold', fontSize=10.6, leading=15.4,
                textColor=colors.HexColor(t['ink']), wordWrap='CJK',
            ),
            'compact_title': ParagraphStyle(
                'compact_title', fontName='GovSansMedium', fontSize=9.5, leading=14.0,
                textColor=colors.HexColor(t['ink']), wordWrap='CJK',
            ),
            'entry_right': ParagraphStyle(
                'entry_right', fontName='GovSansMedium', fontSize=8.2, leading=12.5,
                alignment=2, textColor=colors.HexColor(t['muted']), wordWrap='CJK',
            ),
            'meta': ParagraphStyle(
                'meta', fontName='GovSansRegular', fontSize=8.1, leading=12.0,
                textColor=colors.HexColor(t['muted']), wordWrap='CJK',
            ),
            'label_inline': ParagraphStyle(
                'label_inline', fontName='GovSansBold', fontSize=8.3, leading=12.2,
                textColor=colors.HexColor(t['ink']), wordWrap='CJK', spaceAfter=2,
            ),
            'th': ParagraphStyle(
                'th', fontName='GovSansBold', fontSize=8.0, leading=11.5,
                textColor=colors.HexColor(t['ink']), wordWrap='CJK',
            ),
            'cell': ParagraphStyle(
                'cell', fontName='GovSansRegular', fontSize=8.4, leading=12.6,
                textColor=colors.HexColor(t['ink']), wordWrap='CJK',
            ),
            'cell_muted': ParagraphStyle(
                'cell_muted', fontName='GovSansRegular', fontSize=8.0, leading=12.0,
                textColor=colors.HexColor(t['muted']), wordWrap='CJK',
            ),
        }

    def p(self, value, style='body', raw=False):
        return Paragraph(value if raw else safe_text(value), self.styles[style])

    def group_palette(self, prefix: str) -> tuple[str, str, str]:
        t = self.theme
        if prefix == 'B':
            return t['personnel'], t['personnel_bg'], t['personnel_soft']
        if prefix == 'C':
            return t['general'], t['general_bg'], t['general_soft']
        return t['core'], t['core_bg'], t['core_soft']

    def heading_block(self, label: str, key: str | None = None, accent: str | None = None) -> list:
        p = self.p(label, 'heading')
        if key:
            p.outline = (label, key)
        return [p, SectionRule(accent or self.theme['core'], self.theme['line']), Spacer(1, 5)]

    def box(self, content, background=None, accent=None, border=None, pad_v=7, pad_h=11):
        t = self.theme
        table = Table([[content]], colWidths=[WIDTH], splitInRow=1, hAlign='LEFT')
        commands = [
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(background or t['notice_bg'])),
            ('LEFTPADDING', (0, 0), (-1, -1), pad_h),
            ('RIGHTPADDING', (0, 0), (-1, -1), pad_h),
            ('TOPPADDING', (0, 0), (-1, -1), pad_v),
            ('BOTTOMPADDING', (0, 0), (-1, -1), pad_v),
        ]
        if border:
            commands.append(('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor(border)))
        if accent:
            commands.append(('LINEBEFORE', (0, 0), (0, -1), 3, colors.HexColor(accent)))
        table.setStyle(TableStyle(commands))
        return table

    def styled_table(self, data, widths, head_bg=None, zebra_bg=None, border_color=None):
        t = self.theme
        table = SmartTable(data, colWidths=widths, repeatRows=1, splitByRow=1, splitInRow=0, hAlign='LEFT')
        cmds = [
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(head_bg or t['table_head_bg'])),
            ('LINEABOVE', (0, 0), (-1, 0), 0.8, colors.HexColor(border_color or t['core'])),
            ('LINEBELOW', (0, 0), (-1, 0), 0.6, colors.HexColor(t['line'])),
            ('LINEBELOW', (0, 1), (-1, -1), 0.35, colors.HexColor(t['soft_line'])),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 5.5),
            ('RIGHTPADDING', (0, 0), (-1, -1), 5.5),
            ('TOPPADDING', (0, 0), (0, 0), 5.5),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 5.5),
            ('TOPPADDING', (0, 1), (-1, -1), 5.5),
            ('BOTTOMPADDING', (0, 1), (-1, -1), 5.5),
        ]
        z_bg = zebra_bg or t['zebra_bg']
        c_bg = t['card_bg']
        for row_idx in range(1, len(data)):
            bg = z_bg if row_idx % 2 == 0 else c_bg
            cmds.append(('BACKGROUND', (0, row_idx), (-1, row_idx), colors.HexColor(bg)))
        table.setStyle(TableStyle(cmds))
        return table

    def coverage_notice(self, detailed: bool = False) -> str:
        cov = self.context.get('coverage') or {}
        note = self.context.get('coverage_note')
        if not cov and not note:
            return '未提供逐站完成记录，不能据此确认全部站点采集完整。'
        counts = cov.get('counts', {})
        history = ''
        if counts.get('historical_hint'):
            suffix = '（已单列归档备查）' if not detailed else '（单列 historical_date_hints.json）'
            history = f" · 期前日期线索 {counts['historical_hint']} 条{suffix}"
        notice = str(note) if note else (
            f"采集覆盖：{cov.get('complete', 0)} 站点完成 / {cov.get('partial', 0)} 部分异常 / "
            f"{cov.get('failed', 0)} 失败 / {cov.get('pending', 0)} 未完成（完成仅指配置范围内无已知失败）。\n"
            f"待模型复判 {counts.get('llm_failed', 0)} 条 · 详情待核查 {counts.get('detail_failed', 0)} 条{history}"
        )
        decisions = []
        if 'excluded' in counts:
            decisions.append(f"已排除 {counts['excluded']} 条")
        if not note:
            decisions.append(f"非正文附件跳过 {counts.get('skipped_attachment', 0)} 个（未解析附件内容）")
        unjudged = counts.get('unjudged', len(self.unjudged))
        if unjudged:
            decisions.append(f'规则未定 {unjudged} 条（模型未开启，暂未收录，不计入排除）')
        return notice + ('\n' + '；'.join(decisions) + '。' if decisions else '')

    def masthead_block(self) -> Table:
        t = self.theme
        kicker = self.p(f'POLICY &amp; PERSONNEL BRIEFING · 统计周期 {safe_text(self.period)}', 'kicker', True)
        title = self.p('政策与人事信息周报', 'masthead_title')
        sub = self.p(
            '农药化工及工业企业政策监测汇编 · 人事优先归类，政策按“强行业相关”与“泛政务参考”分栏倒序编排',
            'masthead_sub',
        )
        content = [kicker, Spacer(1, 2), title, sub]
        banner = Table([[content]], colWidths=[WIDTH], hAlign='LEFT')
        cmds = [
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(t['masthead_bg'])),
            ('LEFTPADDING', (0, 0), (-1, -1), 14),
            ('RIGHTPADDING', (0, 0), (-1, -1), 14),
            ('TOPPADDING', (0, 0), (-1, -1), 10),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
            ('LINEBEFORE', (0, 0), (0, -1), 4, colors.HexColor(t['masthead_accent'])),
        ]
        if t['name'] == 'pearl':
            cmds.append(('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor(t['line'])))
        banner.setStyle(TableStyle(cmds))
        return banner

    def kpi_cards(self) -> Table:
        t = self.theme
        counts = [('收录总数', len(self.records), None, t['ink'])]
        for prefix, label, items in self.groups:
            accent, _, _ = self.group_palette(prefix)
            counts.append((label, len(items), f'list-{prefix}', accent))

        col_w = WIDTH / len(counts)
        cells = []
        for label, num, key, accent in counts:
            num_html = f'<font color="{accent}">{num}</font>'
            num_p = self.p(num_html, 'stat_num', True)
            if key and num:
                lbl_p = self.p(f'<a href="#{key}" color="{accent}"><u>{safe_text(label)}</u></a>', 'stat_label', True)
            else:
                lbl_p = self.p(label, 'stat_label')
            cells.append([num_p, lbl_p])

        grid = Table([cells], colWidths=[col_w] * len(counts), hAlign='LEFT')
        cmds = [
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(t['stat_bg'])),
            ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor(t['stat_border'])),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor(t['stat_border'])),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 10),
            ('RIGHTPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 7),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
        ]
        grid.setStyle(TableStyle(cmds))
        return grid

    def insight_strip(self) -> Table | None:
        if not self.records:
            return None
        t = self.theme
        dir_counts = Counter()
        reg_counts = Counter()
        for r in self.records:
            for d in str(r.get('related_directions') or '').split('、'):
                d = d.strip()
                if d:
                    dir_counts[_DIRECTION_SHORT.get(d, d)] += 1
            reg = str(r.get('region') or '').strip()
            if not reg:
                src = str(r.get('source_name') or '')
                if src.startswith(('中华人民共和国', '国家')):
                    reg = '国家部委'
                else:
                    m = re.match(r'^([^省市自治区]+(?:省|市|自治区))', src)
                    reg = m.group(1) if m else '其他'
            reg_counts[reg] += 1

        dir_str = ' · '.join(f'{safe_text(k)} <b>{v}</b>' for k, v in dir_counts.most_common(6)) or '未标注专项行业方向标签'
        reg_str = ' · '.join(f'{safe_text(k)} <b>{v}</b>' for k, v in reg_counts.most_common(6))
        html = (
            f'<font color="{t["core"]}"><b>重点方向分布</b></font>　{dir_str}<br/>'
            f'<font color="{t["core"]}"><b>发布层级分布</b></font>　{reg_str}'
        )
        reference = next((items for prefix, _, items in self.groups if prefix == 'C'), [])
        indirect = sum(r.get('focus') == '间接相关' for r in reference)
        if indirect and all(r.get('focus') in ('间接相关','泛政务参考') for r in reference):
            html += (f'<br/><font color="{t["core"]}"><b>参考文件构成</b></font>　'
                     f'间接相关 <b>{indirect}</b> · 其他政务 <b>{len(reference)-indirect}</b>')
        return self.box(self.p(html, 'small', True), background=t['strip_bg'], border=t['soft_line'], pad_v=5.5, pad_h=10)

    def story(self):
        t = self.theme
        story: list = [self.masthead_block(), Spacer(1, 7), self.kpi_cards(), Spacer(1, 6)]
        strip = self.insight_strip()
        if strip is not None:
            story += [strip, Spacer(1, 6)]

        coverage_html = safe_text(self.coverage_notice())
        if self.unjudged:
            coverage_html += f' <a href="#unjudged" color="{t["core"]}"><u>查看未定明细 ↗</u></a>'
        story.append(
            self.box(
                self.p(coverage_html, 'small', True),
                background=t['notice_bg'],
                border=t['notice_border'],
                pad_v=5.5,
                pad_h=10,
            )
        )
        if self.issues:
            failed = sum(
                i.get('status') == 'failed'
                or i.get('failure_kind')
                in {'not_found', 'access_blocked', 'rate_limited', 'browser_blocked', 'timeout', 'tls', 'request_failed'}
                for i in self.issues
            )
            warn_html = (
                f'<b>异常提示：</b>本次有 {len(self.issues)} 个页面访问异常或待核查，可能影响完整性'
                f'（请求失败 {failed} 个，待核查 {len(self.issues) - failed} 个）· '
                f'<a href="#access-issues" color="{t["warn_accent"]}"><b><u>查看文末明细 ↗</u></b></a>'
            )
            story += [
                Spacer(1, 5),
                self.box(
                    self.p(warn_html, 'warn', True),
                    background=t['warn_bg'],
                    accent=t['warn_accent'],
                    border=t['warn_head_bg'],
                    pad_v=5,
                    pad_h=10,
                ),
            ]

        story += [
            Spacer(1, 4),
            *self.heading_block('信息清单', 'list'),
            self.p('点击编号定位文内详情卡片，点击标题直接打开政府网站原文；列表发布单位采用规范简称。', 'small'),
            Spacer(1, 4),
        ]

        for prefix, label, records in self.groups:
            if not records:
                continue
            accent, head_bg, _ = self.group_palette(prefix)
            group_heading = self.p(
                f'<a name="list-{prefix}"/><font color="{accent}">■</font> {safe_text(label)}（{len(records)} 条）',
                'subheading',
                True,
            )
            group_heading.keepWithNext = False
            story.append(CondPageBreak(85))
            story.append(group_heading)
            rows = [[self.p(x, 'th') for x in ('编号', '发布日期', '发布单位', '方向/文种', '标题')]]
            for i, r in enumerate(records, 1):
                key = f'{prefix}{i:02d}'
                tag = index_tag_label(r, prefix)
                rows.append([
                    self.p(f'<a href="#{key}" color="{accent}"><b>{key}</b></a>', 'cell', True),
                    self.p(r.get('publish_date', ''), 'cell_muted'),
                    self.p(short_source_name(r.get('source_name', '')), 'cell'),
                    self.p(f'<font color="{accent}">{safe_text(tag)}</font>', 'cell_muted', True),
                    self.p(source_link(r.get('title', ''), r.get('url', ''), t['ink']), 'cell', True),
                ])
            story.append(self.styled_table(rows, [32, 58, 96, 62, WIDTH - 248], head_bg=head_bg, border_color=accent))
            story.append(Spacer(1, 6))

        if not self.records:
            story += [
                Spacer(1, 6),
                self.p('本周期暂无收录条目。请同时核对采集覆盖和失败记录，不能将未完成采集视为没有相关信息。'),
            ]
        else:
            story.append(PageBreak())
            for grp_idx, (prefix, label, records) in enumerate(self.groups):
                if not records:
                    continue
                if grp_idx > 0:
                    story.append(CondPageBreak(155))
                accent, _, _ = self.group_palette(prefix)
                section_start = self.heading_block(f'{label} / 详细条目', 'details-' + prefix, accent=accent)
                if prefix == 'C':
                    note_p = self.p('本栏收录间接相关或一般政务参考文件，具体适用范围请核对原文。', 'small')
                    note_p.keepWithNext = True
                    section_start += [note_p, Spacer(1, 4)]
                for i, r in enumerate(records, 1):
                    card = self.compact_entry(f'{prefix}{i:02d}', r) if prefix == 'C' else self.entry(f'{prefix}{i:02d}', r)
                    story.append(KeepTogether(section_start + card if i == 1 else card))

        # Appendix 1: Collection & Audit Log
        story += [
            PageBreak(),
            *self.heading_block('附录 / 采集与判定记录', 'audit', accent=t['general']),
            self.box(self.p(self.coverage_notice(detailed=True), 'small'), background=t['notice_bg'], border=t['notice_border']),
            Spacer(1, 7),
        ]
        stages = self.context.get('stages', {})
        if stages:
            descriptions = []
            for kind, label in [('list', '列表'), ('detail', '详情'), ('llm', '模型')]:
                data = stages.get(kind, {})
                descriptions.append(f"{label}阶段：{data.get('count', 0)} 次，错误 {data.get('errors', 0)} 次")
            story += [self.p('；'.join(descriptions) + '。次数不等于站点数。', 'small'), Spacer(1, 6)]

        for source in (self.context.get('coverage') or {}).get('sources', []):
            model_issues = [item for item in source.get('issues', []) if item.get('status') == 'llm_failed']
            if not model_issues:
                continue
            story.append(self.p(source.get('name', '') + ' · ' + source.get('label', '待核查'), 'subheading'))
            for item in model_issues:
                title = item.get('column') or item.get('title') or '待处理页面'
                story.append(self.p(source_link(title, item.get('url', ''), t['core']), 'body', True))
                story.append(self.p(item.get('reason') or '未完成，需重试或核查。', 'small'))

        story.append(self.p('条目判定依据', 'subheading'))
        if self.records:
            audit_rows = [[self.p(x, 'th') for x in ('编号', '文件标题', '判定方式', '判定依据与复核说明')]]
            for prefix, _, records in self.groups:
                accent, _, _ = self.group_palette(prefix)
                for i, r in enumerate(records, 1):
                    key = f'{prefix}{i:02d}'
                    method = str(r.get('decision_source') or '未记录')
                    reason = str(r.get('llm_reason') or r.get('rule_reason') or '未记录具体判断理由。')
                    if r.get('date_review_quote'):
                        reason += '；日期复核引文：' + str(r['date_review_quote'])
                    audit_rows.append([
                        self.p(f'<a href="#{key}" color="{accent}"><b>{key}</b></a>', 'cell', True),
                        self.p(r.get('title', ''), 'cell'),
                        self.p(method, 'cell_muted'),
                        self.p(reason, 'cell_muted'),
                    ])
            story += [self.styled_table(audit_rows, [32, 168, 76, WIDTH - 276]), Spacer(1, 8)]
        else:
            story.append(self.p('本周期无收录条目判定记录。', 'small'))

        if self.unjudged:
            story.append(self.p('<a name="unjudged"/>规则未定候选（待人工核查）', 'subheading', True))
            rows = [[self.p(x, 'th') for x in ('发布单位', '候选标题 / 原文', '未定原因')]]
            for source, item in self.unjudged:
                url = item.get('url', '')
                title = item.get('title') or item.get('column') or url or '未命名页面'
                rows.append([
                    self.p(short_source_name(source), 'cell_muted'),
                    self.p(source_link(title, url, t['core']), 'cell', True),
                    self.p(item.get('reason') or '规则未定，模型未开启。', 'cell_muted'),
                ])
            story += [self.styled_table(rows, [96, WIDTH - 276, 180]), Spacer(1, 6)]

        story += [
            self.p('阅读说明', 'subheading'),
            self.p(
                '摘要及变动提示来自采集结果，不等同于原文全文或人工核验。重复标题和完全重复片段仅在排版时去重，不补写缺失事实。模型是否参与以各条目的判定记录为准。',
                'small',
            ),
        ]

        # Appendix 2: Access Issues & Pending Pages
        if self.issues:
            story += [
                PageBreak(),
                *self.heading_block('附录 / 访问异常与待核查页面', 'access-issues', accent=t['warn_accent']),
                self.p(
                    '以下为本次采集未完成的页面，不代表网站永久不可用。点击标题或地址可在浏览器手动访问；'
                    '未识别日期、正文或列表链接的页面属于提取待核查，不一定无法访问。非正文附件正常跳过另计，不混入本清单。',
                    'small',
                ),
                Spacer(1, 6),
            ]
            issue_rows = [[self.p(x, 'th') for x in ('序号', '站点与阶段', '待核查页面及原始地址', '异常诊断说明')]]
            for i, item in enumerate(self.issues, 1):
                label = item.get('title') or item.get('column') or item.get('url') or '未命名页面'
                url = item.get('url', '')
                stage = '列表/栏目' if item.get('kind') == 'list' else '详情页'
                src_text = f"<b>{safe_text(short_source_name(item.get('source', '')) or '未知站点')}</b><br/>{stage}"
                link_block = (
                    source_link(label, url, t['warn_ink'])
                    + '<br/>'
                    + f'<font size="7.4" color="{t["muted"]}">{source_link(url or "未记录地址", url, t["muted"])}</font>'
                )
                reason_text = item.get('reason') or '未完成，需重试或人工核查。'
                issue_rows.append([
                    self.p(f'{i:02d}', 'cell_muted'),
                    self.p(src_text, 'cell_muted', True),
                    self.p(link_block, 'cell', True),
                    self.p(reason_text, 'cell_muted'),
                ])
            story.append(
                self.styled_table(
                    issue_rows,
                    [32, 86, WIDTH - 258, 140],
                    head_bg=t['warn_head_bg'],
                    zebra_bg=t['warn_bg'],
                    border_color=t['warn_accent'],
                )
            )
        return story

    def _entry_notes_line(self, r: dict, compact=False) -> str:
        meta_bits = []
        if not compact and r.get('source_name'):
            meta_bits.append(f"<b>{safe_text(r['source_name'])}</b>")
        if not compact and r.get('related_directions'):
            meta_bits.append('方向：' + safe_text(r['related_directions']))
        if not compact and r.get('official_document_type'):
            meta_bits.append('文种：' + safe_text(r['official_document_type']))
        if r.get('personnel_stage'):
            meta_bits.append(safe_text(r['personnel_stage']))
        relevance = r.get('focus') or r.get('industry_relevance')
        if relevance and relevance != '人事任免':
            rel_cn = {'high': '高', 'medium': '中', 'low': '低', 'none': '无'}.get(relevance, str(relevance))
            meta_bits.append('相关性：' + safe_text(rel_cn))
            if r.get('focus_reason'):
                meta_bits.append(safe_text(r['focus_reason']))
        if r.get('attachment_note'):
            meta_bits.append(safe_text(r['attachment_note']))
        if str(r.get('date_uncertain')).lower() == 'true' or str(r.get('date_conflict')).lower() == 'true':
            meta_bits.append('日期待核对（采用：' + safe_text(r.get('date_source') or '未注明') + '）')
        extra_meta = []
        if r.get('document_number') and r['document_number'] not in r.get('title', ''):
            extra_meta.append('文号：' + safe_text(r['document_number']))
        for quote, labels in _date_clues(r).items():
            label = ' / '.join(labels)
            extra_meta.append(label + ('见摘要' if quote in str(r.get('summary') or '') else '：' + safe_text(quote)))
        if r.get('same_text_sources'):
            extra_meta.append('其他发布单位（同题同文）：' + safe_text('、'.join(r['same_text_sources'])))
        if str(r.get('model_body_excerpted')).lower() == 'true':
            extra_meta.append('注：模型输入为正文首尾节选')
        return '<br/>'.join(filter(None, (' · '.join(meta_bits), '；'.join(extra_meta))))

    def entry(self, key: str, r: dict) -> list:
        """Full editorial briefing card for core industry policies (A) and personnel items (B)."""
        t = self.theme
        prefix = key[0]
        accent, head_bg, soft_bg = self.group_palette(prefix)
        url = r.get('url', '')

        # Row 0: Header bar (badge + linked title | date + original link)
        title_html = (
            f'<a name="{key}"/><font color="{accent}"><b>[{key}]</b></font> '
            + source_link(r.get('title', ''), url, t['ink'])
        )
        right_html = (
            f'<b>{safe_text(r.get("publish_date", ""))}</b><br/>'
            + source_link('查看原文 ↗', url, accent)
        )
        header_inner = Table(
            [[self.p(title_html, 'entry_title', True), self.p(right_html, 'entry_right', True)]],
            colWidths=[WIDTH - 102, 82],
            splitInRow=1,
            hAlign='LEFT',
        )
        header_inner.setStyle(TableStyle([
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ]))

        card_rows: list[list] = [[header_inner]]
        row_styles = [
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(head_bg)),
            ('LINEBELOW', (0, 0), (-1, 0), 0.5, colors.HexColor(t['line'])),
            ('TOPPADDING', (0, 0), (-1, 0), 7),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
        ]

        # Row 1: Metadata strip
        meta_html = self._entry_notes_line(r)
        if meta_html:
            idx = len(card_rows)
            card_rows.append([self.p(meta_html, 'meta', True)])
            row_styles += [
                ('BACKGROUND', (0, idx), (-1, idx), colors.HexColor(soft_bg)),
                ('LINEBELOW', (0, idx), (-1, idx), 0.4, colors.HexColor(t['soft_line'])),
                ('TOPPADDING', (0, idx), (-1, idx), 4.5),
                ('BOTTOMPADDING', (0, idx), (-1, idx), 4.5),
            ]

        # Row 2: Summary body
        personnel = ''
        if prefix == 'B' and isinstance(r.get('personnel_facts'), list):
            personnel = personnel_summary(
                fact for fact in r['personnel_facts']
                if isinstance(fact, dict) and isinstance(fact.get('quote'), str) and fact['quote'].strip()
                and isinstance(fact.get('effective_quote') or '', str)
            )
        summary, excerpt, points = _briefing_text(r, personnel)
        summary_html = '<br/>'.join(
            f'<font color="{accent}" size="8.2"><b>{label}</b></font><br/>' + safe_text(text)
            for label, text in (('内容摘要', summary), ('任免原句', personnel)) if text
        )
        if excerpt:
            summary_html += f'<br/><font size="8.0" color="{t["muted"]}">原文摘录：{safe_text(excerpt)}</font>'
        idx = len(card_rows)
        card_rows.append([self.p(summary_html, 'body', True)])
        row_styles += [
            ('BACKGROUND', (0, idx), (-1, idx), colors.HexColor(t['card_bg'])),
            ('TOPPADDING', (0, idx), (-1, idx), 7),
            ('BOTTOMPADDING', (0, idx), (-1, idx), 7),
        ]

        # Row 3 (optional): Change points callout
        if points:
            idx = len(card_rows)
            pts_html = (
                f'<font color="{accent}" size="8.2"><b>变动 / 调整提示（据本文，未比对旧版）</b></font><br/>'
                + safe_text(points)
            )
            card_rows.append([self.p(pts_html, 'compact_body', True)])
            row_styles += [
                ('BACKGROUND', (0, idx), (-1, idx), colors.HexColor(t['change_bg'])),
                ('LINEABOVE', (0, idx), (-1, idx), 0.4, colors.HexColor(t['soft_line'])),
                ('TOPPADDING', (0, idx), (-1, idx), 5.5),
                ('BOTTOMPADDING', (0, idx), (-1, idx), 6),
            ]

        # Row 4+ (optional): Attachments (chunked in groups of 4 so 65+ attachments split smoothly across pages)
        attachments = r.get('attachments') or []
        if attachments:
            chunk_size = 4
            for c_start in range(0, len(attachments), chunk_size):
                chunk = attachments[c_start:c_start + chunk_size]
                links = '　·　'.join(
                    source_link('◆ ' + str(item.get('name') or '附件'), item.get('url', ''), accent)
                    for item in chunk
                )
                prefix_lbl = f'<font color="{accent}"><b>附件清单：</b></font>' if c_start == 0 else ''
                idx = len(card_rows)
                card_rows.append([self.p(prefix_lbl + links, 'small', True)])
                row_styles += [
                    ('BACKGROUND', (0, idx), (-1, idx), colors.HexColor(t['summary_bg'])),
                    ('TOPPADDING', (0, idx), (-1, idx), 4 if c_start == 0 else 2),
                    ('BOTTOMPADDING', (0, idx), (-1, idx), 4 if c_start + chunk_size >= len(attachments) else 2),
                ]
                if c_start == 0:
                    row_styles.append(('LINEABOVE', (0, idx), (-1, idx), 0.4, colors.HexColor(t['soft_line'])))

        card = Table(card_rows, colWidths=[WIDTH], splitByRow=1, splitInRow=1, hAlign='LEFT')
        card.setStyle(TableStyle([
            ('BOX', (0, 0), (-1, -1), 0.55, colors.HexColor(t['line'])),
            ('LINEBEFORE', (0, 0), (0, -1), 3.2, colors.HexColor(accent)),
            ('LEFTPADDING', (0, 0), (-1, -1), 10),
            ('RIGHTPADDING', (0, 0), (-1, -1), 10),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            *row_styles,
        ]))
        return [card, Spacer(1, 9)]

    def compact_entry(self, key: str, r: dict) -> list:
        """Condensed briefing card for general government reference items (C)."""
        t = self.theme
        accent, head_bg, soft_bg = self.group_palette('C')
        url = r.get('url', '')

        title_html = (
            f'<a name="{key}"/><font color="{accent}"><b>[{key}]</b></font> '
            + source_link(r.get('title', ''), url, t['ink'])
        )
        meta_parts = [
            safe_text(r.get('source_name', '')),
            safe_text(r.get('publish_date', '')),
            source_link('查看原文 ↗', url, accent),
        ]
        if r.get('official_document_type'):
            meta_parts.insert(1, safe_text(r['official_document_type']))
        sub_meta = ' · '.join(p for p in meta_parts if p)

        summary, _, points = _briefing_text(r)
        body_html = safe_text(summary)
        notes = self._entry_notes_line(r, compact=True)
        if notes:
            body_html = f'<font size="8.0" color="{t["muted"]}">{notes}</font><br/>' + body_html
        if points:
            body_html += f'<br/><font color="{accent}"><b>变动提示：</b></font>{safe_text(points)}'

        rows: list[list] = [
            [self.p(title_html + f'<br/><font size="7.8" color="{t["muted"]}">{sub_meta}</font>', 'compact_title', True)],
            [self.p(body_html, 'compact_body', True)],
        ]
        styles = [
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(soft_bg)),
            ('LINEBELOW', (0, 0), (-1, 0), 0.35, colors.HexColor(t['soft_line'])),
            ('TOPPADDING', (0, 0), (-1, 0), 5.5),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 4.5),
            ('BACKGROUND', (0, 1), (-1, 1), colors.HexColor(t['card_bg'])),
            ('TOPPADDING', (0, 1), (-1, 1), 5),
            ('BOTTOMPADDING', (0, 1), (-1, 1), 5.5),
        ]

        attachments = r.get('attachments') or []
        if attachments:
            for c_start in range(0, len(attachments), 4):
                chunk = attachments[c_start:c_start + 4]
                links = ' · '.join(
                    source_link('◆ ' + str(item.get('name') or '附件'), item.get('url', ''), accent)
                    for item in chunk
                )
                idx = len(rows)
                rows.append([self.p(links, 'small', True)])
                styles += [
                    ('BACKGROUND', (0, idx), (-1, idx), colors.HexColor(t['card_bg'])),
                    ('TOPPADDING', (0, idx), (-1, idx), 2),
                    ('BOTTOMPADDING', (0, idx), (-1, idx), 4),
                ]

        card = Table(rows, colWidths=[WIDTH], splitByRow=1, splitInRow=1, hAlign='LEFT')
        card.setStyle(TableStyle([
            ('BOX', (0, 0), (-1, -1), 0.45, colors.HexColor(t['line'])),
            ('LINEBEFORE', (0, 0), (0, -1), 2.2, colors.HexColor(accent)),
            ('LEFTPADDING', (0, 0), (-1, -1), 9),
            ('RIGHTPADDING', (0, 0), (-1, -1), 9),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            *styles,
        ]))
        return [card, Spacer(1, 6)]


def export_report(records, path, start, end, context=None, theme: str | None = None):
    register_fonts()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    layout = Layout(records, start, end, context, theme=theme)
    probe = ReportDocument(io.BytesIO(), layout.period, theme=layout.theme)
    probe.build(layout.story())
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.report-', suffix='.pdf', delete=False) as handle:
        temporary = Path(handle.name)
    try:
        document = ReportDocument(str(temporary), layout.period, probe.page, theme=layout.theme)
        document.build(layout.story())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path
