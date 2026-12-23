from __future__ import annotations

import ast
import json
import re
import warnings
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse, urldefrag, urlencode, parse_qsl

from bs4 import BeautifulSoup, NavigableString
from lxml import etree

from .date_utils import TZ, parse_cn_date

ATTACHMENT_EXTS = {
    ".ofd",
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".zip",
    ".rar",
    ".7z",
    ".wps",
    ".et",
}


def is_attachment_url(url: str) -> bool:
    parsed = urlparse(url)
    if Path(parsed.path).suffix.lower() in ATTACHMENT_EXTS:
        return True
    if parsed.path.lower().endswith('/attachmentcontroller/download.do'):
        return True
    if parsed.path.lower().rstrip('/') == '/zxfile/reader':
        file_vals = [value for key, value in parse_qsl(parsed.query, keep_blank_values=True) if key.lower() == 'file']
        if not file_vals or any(not v or Path(urlparse(v).path).suffix.lower() in ATTACHMENT_EXTS for v in file_vals):
            return True
    return False


CHANNEL_KEYWORDS = [
    "通知公告",
    "公告公示",
    "公告",
    "通告",
    "通知",
    "政策",
    "政策文件",
    "法规",
    "文件",
    "文件库",
    "人事",
    "任免",
    "公示",
    "行政许可",
    "政务公开",
    "政府信息公开",
    "信息公开",
    "政策解读",
    "解读",
    "公开",
    "目录",
    "规章",
    "规章库",
    "标准",
    "规划",
    "计划",
    "权责",
    "行政执法",
    "意见征集",
    "命令",
    "决定",
    "意见",
    "通报",
    "批复",
    "建议提案",
    "复文",
]

BAD_LINK_PREFIXES = ("javascript:", "mailto:", "tel:", "#")

GENERIC_TITLE_PARTS = [
    "网站首页",
    "首页",
    "湖北省经济和信息化厅",
    "中华人民共和国生态环境部",
    "您访问的链接即将离开",
]

SHORT_DOC_TITLES = {"公告", "通告", "决定", "批复", "通报", "命令", "通知", "公示", "意见"}

COMPANION_LINK_LABELS = {
    "相关文件", "相关政策", "相关解读", "政策解读", "文字解读", "图文解读",
    "图片解读", "视频解读", "一图读懂", "专家解读", "媒体解读", "部门解读",
    "解读", "文件原文", "查看原文",
}

CHANNEL_ONLY_TITLES = {
    "查看更多", "更多", "更多>>", ">>", "更多+", "下一页", "上一页", "首页", "网站首页",
    "返回首页", "移动版", "电脑版", "政务公开", "政府信息公开", "法定主动公开内容",
    "命令（令）", "命令", "通告", "报告", "决定", "意见", "通报", "批复", "建议提案复文",
    "行政规范性文件", "规范性文件", "部门规章", "政策文件", "通知公告", "公告公示",
}

DATED_ARTICLE = re.compile(r"/t(?:19|20)\d{6}_\d+\.(?:shtml|html|htm)$", re.I)
ARTICLE_URL_PATTERNS = [
    DATED_ARTICLE,
    re.compile(r"/art/(?:19|20)\d{2}/\d{1,2}/\d{1,2}/art_\d+_\d+\.(?:shtml|html|htm)$", re.I),
    re.compile(r"/art/(?:19|20)\d{2}/art_[0-9a-f]{16,}\.(?:shtml|html|htm)$", re.I),
    re.compile(r"/content/[0-9a-f]{8}-[0-9a-f-]{20,}\.(?:html|shtml|htm)$", re.I),
    re.compile(r"/(?:19|20)\d{4}/.+\.(?:shtml|html|htm)$", re.I),
]

DAY = r"(?:19|20)\d{2}[-/.年]\d{1,2}[-/.月]\d{1,2}(?!\d)日?"
FULL_DAY = re.compile(rf"(?<!\d)(?:{DAY}|(?:19|20)\d{{2}}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d))")
SPLIT_CALENDAR_RE = re.compile(r"(?<!\d)(?P<d>[0-3]?\d)\s+(?P<y>(?:19|20)\d{2})[-/.年](?P<m>0?[1-9]|1[0-2])(?![-/.0-9])")


@dataclass
class LinkItem:
    title: str
    url: str
    date_text: str = ""
    publish_date: object | None = None
    context: str = ""
    date_reliable: bool = False
    pinned: bool = False
    in_navigation: bool = False
    list_date_conflict: bool = False
    list_dates: tuple[str, ...] = ()


@dataclass
class Article:
    title: str
    url: str
    publish_date: object | None
    text: str
    attachments: list[dict[str, str]]
    date_source: str = ""
    date_evidence: list[dict[str, str]] = field(default_factory=list)


def clean_text(text: str) -> str:
    text = str(text or "")
    text = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\u200b\ufeff]", "", text)
    text = re.sub(r"[\u00a0\u3000]+", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def same_site(url: str, base_url: str) -> bool:
    u = urlparse(url)
    b = urlparse(base_url)
    if not u.netloc or not b.netloc:
        return True
    un = u.netloc.lower().removeprefix("www.")
    bn = b.netloc.lower().removeprefix("www.")
    return un == bn or un.endswith("." + bn)


def linked_agency_article(url: str, base_url: str) -> bool:
    """Only article links can cross the explicit directory -> publisher boundary."""
    source, target = urlparse(base_url), urlparse(url)
    return (source.netloc.lower() == "nnsa.mee.gov.cn"
            and source.path.startswith("/zcwj/")
            and target.netloc.lower() in {"www.mee.gov.cn", "mee.gov.cn"}
            and target.scheme in {"http", "https"}
            and bool(DATED_ARTICLE.search(target.path)))


def normalize_url(href: str, base_url: str) -> str | None:
    if not href:
        return None
    href = href.strip()
    if any(href.lower().startswith(p) for p in BAD_LINK_PREFIXES):
        return None
    url = urljoin(base_url, href)
    url, _frag = urldefrag(url)
    if not url.startswith(("http://", "https://")):
        return None
    return url


def is_channel_or_index_url(url: str, title: str = "") -> bool:
    parsed = urlparse(url or "")
    path = parsed.path or "/"
    t = re.sub(r"\s+", "", clean_text(title or ""))
    if t == "新闻动态" and re.search(r"/xwdt\.s?html?$", path, re.I):
        return True
    if t in CHANNEL_ONLY_TITLES or re.match(r"^(?:移动版|电脑版|无障碍|长者专版|政府信息公开|政务公开)[_\-｜|]", t):
        if not is_probably_article_url(url):
            return True
    if t in {"查看更多", "更多", "更多>>", "下一页", "上一页"}:
        return True
    if path == "/" or path.endswith("/"):
        return True
    if re.search(
        r"/(?:index(?:_\d+)?|h5(?:_\d+)?|list(?:_\d+)?|default|public_[^/]*|zfxxgk|bmgzk|gzk|search|redirect_firstChannel)\.(?:s?html?|jsp)$",
        path,
        re.I,
    ):
        return True
    return False


def is_probably_article_url(url: str) -> bool:
    path = urlparse(url).path
    if not path or path == "/" or path.endswith("/"):
        return False
    if re.search(
        r"/(?:index(?:_\d+)?|h5(?:_\d+)?|list(?:_\d+)?|default|public_[^/]*|zfxxgk|bmgzk|gzk|search|redirect_firstChannel)\.(?:s?html?|jsp)$",
        path,
        re.I,
    ):
        return False
    if any(p.search(path) for p in ARTICLE_URL_PATTERNS):
        return True
    if "/content/" in path.lower() and path.lower().endswith((".html", ".htm", ".shtml")):
        return True
    if path.lower().endswith((".html", ".htm", ".shtml")) and re.search(r"(?:19|20)\d{2}", path):
        return True
    return False


def script_written_html(script: str) -> str:
    fragments = []
    pattern = r"document\.write(?:ln)?\s*\(\s*('(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\")\s*\)"
    for match in re.finditer(pattern, script, re.S):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                value = ast.literal_eval(match.group(1).replace(r"\/", "/"))
        except (SyntaxError, ValueError):
            continue
        if isinstance(value, str):
            fragments.append(value)
    return "\n".join(fragments)


def navigation_soup(html: str) -> BeautifulSoup:
    """Expose links stored in JCMS XML and literal document.write fragments."""
    soup = BeautifulSoup(html, "lxml")
    fragments = []
    xml_documents = []
    if html.lstrip().startswith(("<datastore", "<?xml")):
        xml_documents.append(html)
    for script in soup.find_all("script"):
        content = script.string or ""
        if script.get("type", "").lower() == "text/xml" and "<datastore" in content:
            xml_documents.append(content)
        else:
            fragments.append(script_written_html(content))
    for content in xml_documents:
        document = etree.fromstring(content.encode("utf-8"), etree.XMLParser(
            resolve_entities=False, no_network=True, recover=True,
        ))
        if document is None:
            continue
        for record in document.iter("record"):
            fragments.append("".join(record.itertext()))
        for group in document.iter("nextgroup"):
            fragment = BeautifulSoup("".join(group.itertext()), "lxml")
            for anchor in fragment.find_all("a", href=True):
                anchor["data-pagination"] = "next"
                fragments.append(str(anchor))
    for fragment in fragments:
        if fragment:
            container = soup.new_tag("div", attrs={"data-extracted-markup": "true"})
            parsed = BeautifulSoup(fragment, "lxml")
            for node in list((parsed.body or parsed).contents):
                container.append(node.extract())
            (soup.body or soup).append(container)
    return soup


def extract_static_script_urls(html: str, base_url: str) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    urls = []
    for script in soup.find_all("script", src=True):
        url = normalize_url(script["src"], base_url)
        if url and same_site(url, base_url) and re.search(
            r"/script/\d+/[^/]+\.js|/(?:header|head|nav|footer|top|bottom|menu)[^/]*\.js$|/cms_files/filemanager/(?:[^/]+/)?script/", urlparse(url).path, re.I,
        ):
            urls.append(url)
    return list(dict.fromkeys(urls))


def extract_redirect_url(html: str, base_url: str) -> str | None:
    soup = BeautifulSoup(html, "lxml")
    for meta in soup.find_all("meta"):
        if meta.get("http-equiv", "").lower() == "refresh":
            match = re.search(r"url\s*=\s*['\"]?([^'\"]+)", meta.get("content", ""), re.I)
            if match:
                target = normalize_url(match.group(1).strip(), base_url)
                if target and same_site(target, base_url):
                    return target
    if soup.find("a", href=True):
        return None
    for script in soup.find_all("script"):
        for match in re.finditer(r"(?:window\.)?location(?:\.href|\.replace\s*\()?\s*(?:=\s*)?['\"]([^'\"]+)['\"]", script.string or ""):
            target = normalize_url(match.group(1), base_url)
            if target and urlparse(target).hostname == urlparse(base_url).hostname and target != base_url:
                return target
    return None


def _parse_split_calendar(text: str):
    m = SPLIT_CALENDAR_RE.search(text or "")
    if not m:
        return None
    return parse_cn_date(f"{m.group('y')}-{int(m.group('m')):02d}-{int(m.group('d')):02d}")


def _strip_companion_brackets(label: str) -> str:
    return re.sub(r"[\[\]【】()（）\s|｜:：]", "", label or "")


def extract_links(html: str, base_url: str, only_same_site: bool = True, *, _soup: BeautifulSoup | None = None) -> list[LinkItem]:
    soup = _soup if _soup is not None else navigation_soup(html)
    results: list[LinkItem] = []
    seen: set[str] = set()
    for a in soup.select("a, area[href], [onclick], select option[value]"):
        href = a.get("href")
        if a.name == "option":
            value = a.get("value", "")
            if not value.startswith(("http://", "https://", "/", "./", "../")):
                continue
            href = value
        if (not href or str(href).lower().startswith("javascript:")) and urlparse(base_url).hostname and urlparse(base_url).hostname.endswith("hlj.gov.cn"):
            channel_id = a.get("data-channelid", "")
            if re.fullmatch(r"[a-fA-F0-9]{32}", channel_id):
                href = f"/common/search/{channel_id}?" + urlencode({
                    "_isAgg": "true", "_isJson": "true", "_pageSize": 15,
                    "_template": "index", "page": 1,
                })
        if not href or str(href).lower().startswith(("javascript:", "#")):
            match = re.search(r"(?:window\.open\s*\(|(?:window\.)?location\.href\s*=\s*)['\"]([^'\"]+)['\"]", a.get("onclick", ""))
            if match:
                href = match.group(1)
        url = normalize_url(href, base_url)
        if not url:
            continue
        if only_same_site and not same_site(url, base_url) and not linked_agency_article(url, base_url):
            continue
        if url in seen:
            continue
        title = clean_text(a.get("title") or a.get_text(" ", strip=True) or a.get("aria-label") or "")
        if not title or len(title) < 2:
            continue

        # Restrict row context to genuine list-item containers so large wrapper divs don't bleed dates onto tab/more links
        list_row = a.find_parent(["li", "tr", "dd", "record"])
        if list_row is not None:
            row = list_row
        elif a.parent and a.parent.name in {"p", "div", "dt", "h3", "h4", "span"}:
            p_links = a.parent.find_all("a", href=True)
            p_text = clean_text(a.parent.get_text(" ", strip=True))
            row = a.parent if (len(p_links) <= 3 and len(p_text) <= 260) else a
        else:
            row = a

        parent_text = clean_text(row.get_text(" ", strip=True))
        is_pager_or_more = bool(re.fullmatch(r"下一页|下页|上一页|上页|查看更多|更多|更多>>|next|[>»]+", title, re.I))

        date_nodes = []
        if not is_pager_or_more and row is not a:
            for node in row.select("time, span, em, font, .date, .time"):
                raw = clean_text(node.get("datetime") or node.get_text(" ", strip=True))
                if re.fullmatch(
                    rf"(?:发布时间|发布日期|日期)?[:：\s]*[\[\(（]?{DAY}[\]\)）]?"
                    r"(?:[T\s]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?",
                    raw,
                ):
                    parsed = parse_cn_date(raw)
                    if parsed:
                        date_nodes.append((node, parsed, raw))
            # Support Hubei split calendar badges such as <div class="calendar"><em>23</em> 2026-11</div>
            if not date_nodes:
                for cal in row.select(".calendar, .date-box, .time-box"):
                    cal_text = clean_text(cal.get_text(" ", strip=True))
                    split_dt = _parse_split_calendar(cal_text)
                    if split_dt:
                        date_nodes.append((cal, split_dt, cal_text))
            if not date_nodes:
                split_dt = _parse_split_calendar(parent_text)
                if split_dt:
                    date_nodes.append((row, split_dt, ""))
        elif not is_pager_or_more and row is a:
            for node in a.select("time, span, em, font"):
                raw = clean_text(node.get("datetime") or node.get_text(" ", strip=True))
                if re.fullmatch(rf"[\[\(（]?{DAY}[\]\)）]?", raw):
                    parsed = parse_cn_date(raw)
                    if parsed:
                        date_nodes.append((node, parsed, raw))

        # Check trailing bracketed date inside anchor text like "境外投资百问百答 [2020-07-02]"
        bracket_in_title = re.search(rf"\s*[\[\(（]({DAY})[\]\)）]\s*$", title)
        if not date_nodes and not is_pager_or_more and bracket_in_title:
            b_dt = parse_cn_date(bracket_in_title.group(1))
            if b_dt:
                date_nodes.append((a, b_dt, bracket_in_title.group(0).strip()))
                title = title[:bracket_in_title.start()].strip()

        if is_pager_or_more or is_channel_or_index_url(url, title):
            date = None
        else:
            date = date_nodes[0][1] if date_nodes else explicit_day(parent_text + " " + title + " " + url)

        for node, _, raw in date_nodes:
            if raw and node.find_parent("a") is a:
                title = re.sub(r"\s*" + re.escape(raw) + r"$", "", title).strip()

        # Handle rows with companion links like [相关文件] / [相关解读] alongside the primary policy link
        row_anchors = row.select("a[href]") if row is not a else [a]
        primary_anchors = [
            node for node in row_anchors
            if _strip_companion_brackets(node.get_text(" ", strip=True)) not in COMPANION_LINK_LABELS
            and not re.fullmatch(r"下一页|上一页|查看更多|更多", clean_text(node.get_text(" ", strip=True)))
        ]
        companion_label = _strip_companion_brackets(title)
        if companion_label in COMPANION_LINK_LABELS and primary_anchors:
            main_title = clean_text(primary_anchors[0].get("title") or primary_anchors[0].get_text(" ", strip=True))
            if main_title and main_title != title:
                title = f"{main_title}（{companion_label}）"

        date_text_only = parent_text.replace(title, "", 1)
        visible_date = parse_cn_date(date_text_only) or _parse_split_calendar(date_text_only)
        single_link = len({node.get("href") for node in (primary_anchors or row_anchors)}) <= 1
        reliable = bool(
            not is_pager_or_more
            and not is_channel_or_index_url(url, title)
            and single_link
            and (
                (date_nodes and len({node[1].date() for node in date_nodes}) == 1)
                or (
                    visible_date
                    and date
                    and visible_date.date() == date.date()
                    and re.search(rf"{DAY}", date_text_only)
                )
            )
        )
        classes = " ".join(row.get("class", []))
        pinned = bool(re.search(r"(?:^|[\s_-])(?:top|pinned|zhiding)(?:$|[\s_-])", classes, re.I)
                      or row.get("data-top") in {"true", "1"} or "置顶" in parent_text)
        navigation = (a.find_parent(["nav", "header", "footer"]) is not None or
                      a.find_parent(attrs={"role": "navigation"}) is not None or
                      a.find_parent(class_=re.compile(r"^(?:nav|navbar|breadcrumb|footer|site-menu)$", re.I)) is not None)
        date_text = date.strftime("%Y-%m-%d") if date else ""
        results.append(LinkItem(title=title, url=url, publish_date=date, date_text=date_text,
                                context=parent_text[:300], date_reliable=reliable, pinned=pinned,
                                in_navigation=navigation))
        seen.add(url)
        if a.get("data-channelid") and a.get("data-code") and a.parent and a.parent.select_one("i.plus, i.icon, ol"):
            website = soup.find(id="websiteCode") or soup.find("meta", attrs={"name": "websiteCode"})
            website_code = (website.get("content") or website.get_text(strip=True)) if website else ""
            if website_code and urlparse(base_url).hostname and urlparse(base_url).hostname.endswith("hlj.gov.cn"):
                tree_url = urljoin(base_url, "/common/getChannelList") + "?" + urlencode({
                    "channelCode": a["data-code"], "websiteCodeName": website_code,
                })
                if tree_url not in seen:
                    results.append(LinkItem(title=title + "子栏目", url=tree_url, context=parent_text[:300]))
                    seen.add(tree_url)
    return results


def discover_channel_urls(html: str, base_url: str, max_channels: int = 12, *, _links=None) -> list[str]:
    """从首页/栏目页发现可能有用的子栏目页。这里只发现栏目，详情页另行过滤。"""
    urls: list[str] = []
    for item in (_links if _links is not None else extract_links(html, base_url, only_same_site=True)):
        if is_probably_article_url(item.url) or is_attachment_url(item.url) or has_document_headline(item):
            continue
        if re.fullmatch(r"下一页|下页|上一页|上页|next|[>»]+", item.title, re.I):
            continue
        combined = f"{item.title} {item.url}"
        if any(k in combined for k in CHANNEL_KEYWORDS):
            urls.append(item.url)
    deduped = []
    seen = set()
    for url in urls:
        if url not in seen:
            deduped.append(url)
            seen.add(url)
        if max_channels > 0 and len(deduped) >= max_channels:
            break
    return deduped


def has_document_headline(item: LinkItem) -> bool:
    return not item.in_navigation and bool(re.search(
        r"关于.{3,}(?:通知|意见|决定|公告|通告|批复|公示)|(?:任前公示|职务任免).{2,}|〔(?:19|20)\d{2}〕\s*\d+号", item.title))


def extract_pagination_urls(html: str, base_url: str, *, _soup: BeautifulSoup | None = None) -> list[str]:
    soup = _soup if _soup is not None else navigation_soup(html)
    urls = []
    for pager in soup.select(".pagination[uniturl][querydata][pageno][rows][count]"):
        target = normalize_url(pager["uniturl"], base_url)
        if not target or not same_site(target, base_url) or urlparse(target).path != "/api-gateway/jpaas-publish-server/front/page/build/unit":
            continue
        try:
            params = ast.literal_eval(pager["querydata"])
            current, size, total = int(pager["pageno"]), int(pager["rows"]), int(pager["count"])
            if not isinstance(params, dict) or not all(isinstance(k, str) and isinstance(v, (str, int)) for k, v in params.items()):
                continue
        except (ValueError, SyntaxError, TypeError):
            continue
        if current >= 1 and size > 0 and current * size < total:
            params["paramJson"] = json.dumps({"pageNo": current + 1, "pageSize": str(size)}, separators=(",", ":"))
            urls.append(target + "?" + urlencode(params))
    for anchor in soup.find_all("a", href=True):
        label = clean_text(anchor.get_text(" ", strip=True))
        next_page = anchor.get("data-pagination") == "next" or "next" in anchor.get("rel", [])
        next_page = next_page or bool(re.fullmatch(r"下一页|下页|next|[>»]+", label, re.I))
        if not next_page or anchor.get("aria-disabled") == "true":
            continue
        target = normalize_url(anchor["href"], base_url)
        if target and same_site(target, base_url) and target != base_url:
            urls.append(target)
    for match in re.finditer(r"createPageHTML\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*['\"]([^'\"]+)['\"]\s*,\s*['\"](s?html?|htm)['\"]", html, re.I):
        total, current = int(match[1]), int(match[2])
        if current + 1 < total:
            target = normalize_url(f"{match[3]}_{current + 1}.{match[4]}", base_url)
            if target and same_site(target, base_url):
                urls.append(target)
    for script in soup.find_all("script"):
        code = script.string or ""
        current = re.search(r"\bvar\s+currentPage\s*=\s*(\d+)", code)
        total = re.search(r"\bvar\s+countPage\s*=\s*(\d+)", code)
        extension = re.search(r"index\.(s?html?)\b", code, re.I)
        if current and total and extension and "nextPage" in code and int(current[1]) + 1 < int(total[1]):
            target = normalize_url(f"index_{int(current[1]) + 1}.{extension[1]}", base_url)
            if target and same_site(target, base_url):
                urls.append(target)
    for match in re.finditer(r"\.jpage\s*\(\s*\{(.*?)\}\s*\)", html, re.S):
        config = match[1]
        proxy = re.search(r"proxyUrl\s*:\s*['\"]([^'\"]+)['\"]", config)
        column = re.search(r"columnId\s*:\s*['\"]([a-fA-F0-9-]{36})['\"]", config)
        total = re.search(r"totalRecord\s*:\s*(\d+)", config)
        size = re.search(r"perPage\s*:\s*(\d+)", config)
        if not all((proxy, column, total, size)):
            continue
        target = normalize_url(proxy[1], base_url)
        if not target or not same_site(target, base_url) or urlparse(target).path != "/truecms/messageController/getMessage.do":
            continue
        page_size = max(1, int(size[1]))
        loaded = len(soup.select("#initData > ul, #initData > li, #initData > tr")) or page_size
        if loaded < int(total[1]):
            params = {"columnId": column[1], "startrecord": loaded + 1,
                      "endrecord": min(loaded + page_size, int(total[1])), "perpage": page_size,
                      "contentTemplate": "", "callback": "govreport"}
            urls.append(target + "?" + urlencode(params))
    if urlparse(base_url).hostname and urlparse(base_url).hostname.endswith("hlj.gov.cn") and soup.find(id="page_div"):
        channel = soup.find("meta", attrs={"name": "channelId"}) or soup.find("meta", id="channelId")
        page_size = soup.find("input", id="pageSize")
        channel_id = channel.get("content", "") if channel else ""
        if re.fullmatch(r"[a-fA-F0-9]{32}", channel_id):
            params = {"_isAgg": "true", "_isJson": "true", "_pageSize": int(page_size.get("value", 15)) if page_size else 15,
                      "_template": "index", "page": 2}
            urls.append(urljoin(base_url, f"/common/search/{channel_id}?{urlencode(params)}"))
    return list(dict.fromkeys(urls))


ACCESSIBILITY_NOISE_RE = re.compile(
    r"(?:辅助浏览|轻松阅读|无障碍(?:阅读|浏览|访问)?|读屏(?:开关)?|大字幕|指读|连读|页面原始配色|白底黑字蓝链接)"
    r"[\s\S]{0,160}?(?:星期[一二三四五六日天]|繁[体體]|换肤|退出(?:\s*X)?)",
    re.I,
)


def _is_safe_toolbar_node(node) -> bool:
    ident = " ".join(
        [str(node.get("id") or ""), *([str(c) for c in (node.get("class") or [])])]
    ).lower()
    if re.search(r"container|wrapper|wrap|content|main|body|page|article|detail|zoom", ident):
        return False
    if node.select_one("h1, article, #zoom, .TRS_Editor, .trs_editor, .article-content, .article_content, .bt-content"):
        return False
    if len(node.get_text(" ", strip=True)) > 350:
        return False
    return True


def _strip_accessibility_and_chrome(soup: BeautifulSoup) -> None:
    for tag in soup(["script", "style", "noscript", "iframe"]):
        tag.decompose()
    for node in list(soup.find_all(attrs={"id": re.compile(r"barrierfree|aria|uzai|elder", re.I)})):
        if _is_safe_toolbar_node(node):
            node.decompose()
    for node in list(soup.find_all(class_=re.compile(r"barrierfree|ariabox|uzai|elder-bar|top-bar-access", re.I))):
        if _is_safe_toolbar_node(node):
            node.decompose()


def _clean_body_chrome_lines(text: str) -> str:
    text = ACCESSIBILITY_NOISE_RE.sub(" ", text or "")
    lines = [ln.strip() for ln in text.splitlines()]
    # Drop leading single-word accessibility toolbar tokens (× / 简 / 繁 / 拼音 / 放大 / 缩小 ...)
    toolbar_tokens = {
        "×", "X", "简", "繁", "繁體", "繁体", "拼音", "辅助浏览", "轻松阅读", "适老", "读屏", "视图",
        "放大", "缩小", "配色", "白底黑字蓝链接", "蓝底黄字白链接", "黄底黑字蓝链接", "黑底黄字白链接",
        "页面原始配色", "大鼠标", "辅助线", "显示屏", "声音", "指读", "连读", "减速", "加速", "音量",
        "增加音量", "减小音量", "后退", "前进", "全屏", "刷新", "退出", "帮助", "换肤",
    }
    idx = 0
    while idx < len(lines) and (not lines[idx] or lines[idx] in toolbar_tokens):
        idx += 1
    if idx < len(lines) and re.fullmatch(rf"{DAY}\s*星期[一二三四五六日天].*", lines[idx]):
        idx += 1
    cleaned = "\n".join(lines[idx:])
    # Rejoin single-character vertical line splits inside broken CJK words/document numbers
    cleaned = re.sub(r"(?<=[\u4e00-\u9fa5〔\d])\n(?=[\u4e00-\u9fa5〕\d]{1,2}(?:\n|$))", "", cleaned)
    return clean_text(cleaned)


def _enrich_short_title(title: str, text: str) -> str:
    if title not in SHORT_DOC_TITLES or not text:
        return title
    body = _clean_body_chrome_lines(text)
    doc_no = re.search(r"([\u4e00-\u9fa5]{2,12}(?:公告|通告|发|办发|字)〔(?:19|20)\d{2}〕\d+号)", body[:260])
    subject = ""
    for pat in (
        r"(认定[^，。；\n]{6,48}(?:企业|煤矿|单位|名单))",
        r"(批准发放[^，。；\n]{6,44})",
        r"(公布[^，。；\n]{6,48})",
        r"(确定[^，。；\n]{6,48})",
    ):
        m = re.search(pat, body[:420])
        if m:
            subject = clean_text(m.group(1))
            break
    if doc_no and subject:
        return f"{title}（{doc_no.group(1)}：{subject}）"
    if doc_no:
        return f"{title}（{doc_no.group(1)}）"
    if subject:
        return f"{title}（{subject}）"
    return title


def extract_article(html: str, url: str, fallback_title: str | None = None, source_name: str | None = None) -> Article:
    soup = BeautifulSoup(html, "lxml")
    ld_blocks = _article_ld_blocks(soup)
    _strip_accessibility_and_chrome(soup)

    all_text = _clean_body_chrome_lines(soup.get_text("\n", strip=True))
    raw_title = extract_title(soup, fallback_title=fallback_title, source_name=source_name)
    evidence = collect_date_evidence(soup, raw_title, fallback_title, url=url, ld_blocks=ld_blocks)
    text = extract_main_text(soup)
    publish_date, date_source = publication_evidence(soup, all_text, url, evidence, main_text=text)
    title = _enrich_short_title(raw_title, text)
    attachments = extract_attachments(soup, url)
    return Article(title, url, publish_date, text, attachments, date_source, evidence)


def extract_title(soup: BeautifulSoup, fallback_title: str | None = None, source_name: str | None = None) -> str:
    candidates: list[str] = []

    meta_names = [
        "ArticleTitle",
        "article:title",
        "PubTitle",
        "ContentTitle",
        "Title",
        "title",
        "og:title",
        "twitter:title",
        "DCSext.Title",
    ]
    for name in meta_names:
        node = soup.find("meta", attrs={"name": name}) or soup.find("meta", attrs={"property": name})
        if node and node.get("content"):
            candidates.append(clean_title(node.get("content", "")))

    for selector in [
        "h1",
        ".xqy_title",
        ".article-title",
        ".article_title",
        ".title",
        "#title",
        ".content-title",
        ".xxgk-title",
        ".detail-title",
        ".main-title",
    ]:
        node = soup.select_one(selector)
        if node:
            candidates.append(clean_title(node.get_text(" ", strip=True)))

    if soup.title:
        candidates.append(clean_title(soup.title.get_text(" ", strip=True)))

    if fallback_title:
        candidates.append(clean_title(fallback_title))

    for t in candidates:
        if is_valid_title(t, source_name=source_name):
            return t

    if fallback_title and clean_title(fallback_title):
        return clean_title(fallback_title)
    return "未提取到标题"


def clean_title(title: str) -> str:
    t = clean_text(title)
    t = re.split(r"<meta\b", t, maxsplit=1, flags=re.I)[0]
    t = re.sub(r"<br\s*/?>", " ", t, flags=re.I)
    # Strip trailing "_栏目名_省XX厅" or "-中华人民共和国XX部" suffixes without harming "——" subtitles
    for _ in range(3):
        updated = re.sub(
            r"(?<!—)[\-_｜|]\s*(?:中华人民共和国|国家|(?:[\u4e00-\u9fa5]{2,8})?(?:省|市|自治区))?"
            r"[\u4e00-\u9fa5]{0,18}(?:厅|局|部|委员会|政府|办公室|门户网站|网站|政务公开|政府信息公开|通知公告|公告公示|政策解读|政策文件)\s*$",
            "",
            t,
        ).strip()
        if updated == t or not updated:
            break
        t = updated
    t = re.sub(r"\s+", " ", t)
    return t


def is_valid_title(title: str, source_name: str | None = None) -> bool:
    t = clean_text(title)
    if t in SHORT_DOC_TITLES:
        return True
    if len(t) < 4:
        return False
    if source_name and t == source_name:
        return False
    if any(part == t or part in t for part in GENERIC_TITLE_PARTS):
        return False
    if "是否继续" in t or "链接即将离开" in t:
        return False
    return True


def extract_publish_date(soup: BeautifulSoup, all_text: str, url: str):
    return publication_evidence(soup, all_text, url)[0]


DATE_NAMES = {"pubdate", "publishdate", "articletime", "articlepubdate", "articlepublishtime",
              "article:published_time", "dcext.pubdate", "dcsext.pubdate", "pubtime", "datepublished",
              "publish_time", "publishdate_time", "publishtime"}


def explicit_day(raw):
    return next((d for m in FULL_DAY.finditer(raw or "") if (d := parse_cn_date(m[0]))), None)


def _published_day(value):
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d", raw):
        try:
            stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parse_cn_date((stamp.astimezone(TZ) if stamp.tzinfo else stamp).date().isoformat())
    match = re.fullmatch(rf"({DAY}|(?:19|20)\d{{6}})(?:\s+\d{{1,2}}:\d{{2}}(?::\d{{2}})?)?", raw)
    if not match:
        return None
    return explicit_day(match[1])


def _article_ld_blocks(soup):
    return [s.string for s in soup.find_all("script", type="application/ld+json")
            if s.string and len(s.string) <= 512_000]


def _bound_publication_values(blocks, title, url):
    for block in blocks:
        try:
            data = json.loads(block)
        except (ValueError, RecursionError):
            continue
        nodes = list(data) if isinstance(data, list) else [data]
        while nodes:
            node = nodes.pop()
            if not isinstance(node, dict):
                continue
            if isinstance(node.get("@graph"), list):
                nodes.extend(node["@graph"])
            kinds = node.get("@type", [])
            if not isinstance(kinds, list):
                kinds = [kinds]
            if not any(k in ("Article", "NewsArticle", "Report", "ReportageNewsArticle") for k in kinds):
                continue
            links = []
            for link in (node.get("url"), node.get("mainEntityOfPage")):
                if isinstance(link, dict):
                    link = link.get("@id")
                if isinstance(link, str) and link.strip():
                    try:
                        links.append(urldefrag(urljoin(url, link))[0])
                    except ValueError:
                        links.append(None)
            headline = node.get("headline")
            same_title = isinstance(headline, str) and clean_title(headline) == title
            if links and any(link != urldefrag(url)[0] for link in links):
                continue
            if not links and (not same_title or title in SHORT_DOC_TITLES or len(title) < 4):
                continue
            if headline and not same_title:
                continue
            value = node.get("datePublished")
            if _published_day(value):
                yield value


def collect_date_evidence(soup, title, fallback_title=None, *, url="", ld_blocks=None):
    """Keep visible citations separate from CMS metadata, document dates and deadlines."""
    result = []

    def add(kind, raw, quote):
        dt = parse_cn_date(raw)
        if dt:
            row = dict(kind=kind, date=dt.date().isoformat(), quote=" ".join(quote.split())[:180])
            if row not in result:
                result.append(row)

    body_text = _clean_body_chrome_lines((soup.body or soup).get_text("\n", strip=True))
    lines = body_text.splitlines()
    heading = soup.select_one("h1, .xqy_title, .article-title, .article_title, .detail-title")
    titles = {
        clean_title(v)
        for v in (title, fallback_title, heading.get_text(" ", strip=True) if heading else "")
        if v and is_valid_title(clean_title(v)) and len(v) <= 250
    }
    for i, line in enumerate(lines):
        if len(line) > 300 or clean_title(line) not in titles:
            continue
        after = " ".join(lines[i + 1:i + 12])[:320]
        header = (
            re.match(
                rf"(?:(?:发布日期|发布时间|日期|时间)\s*[:：]\s*)?({DAY})(?:\s+\d{{1,2}}:\d{{2}}(?::\d{{2}})?)?\s*[|｜]?\s*(?:信息来源|文章来源|稿件来源|来源|浏览次数|字号|字体|【字体)\s*[:：]?",
                after,
            )
            or re.match(rf"(?:发布日期|发布时间|公开日期)\s*[:：]\s*({DAY})", after)
            or re.match(rf"(?:成文|发文)日期\s*[:：]\s*{DAY}\s*[;；|｜，,]?\s*"
                        rf"(?:发布日期|发布时间|公开日期)\s*[:：]\s*({DAY})", after)
        )
        if header:
            add("标题栏发布日期", header[1], after[:header.end() + 24])
            break

    # Also recognize structured government open-information index tables (索引号 / 发布机构 / 发布日期 / 生成日期)
    head_block = " ".join(lines[:35])[:900]
    if re.search(r"索\s*引\s*号|发布机构|发布机关|发文字号|公文种类", head_block):
        pub_m = re.search(rf"(?:发布日期|发布时间|公开日期)\s*[:：]?\s*({DAY})", head_block)
        if pub_m:
            span_start = max(0, pub_m.start() - 28)
            add("标题栏发布日期", pub_m.group(1), head_block[span_start:pub_m.end() + 24])

    # Some disclosure templates put the field name and value in adjacent table cells.
    for table in soup.find_all("table"):
        for cell in table.select("tr > th, tr > td"):
            label = re.sub(r"[\s:：]", "", cell.get_text(strip=True))
            if label not in {"信息公开日期", "公开时间", "发布日期", "发布时间", "公开日期"}:
                continue
            if cell.find_parent("table") is not table or not re.search(
                r"索\s*引\s*号|发布机构|发布机关|发文字号", table.get_text(strip=True)[:800]
            ):
                continue
            adjacent = cell.find_next_sibling()
            if adjacent and adjacent.name == "td":
                raw = adjacent.get_text(" ", strip=True)
                if dt := _published_day(raw):
                    add("标题栏发布日期", dt.date().isoformat(), label + "：" + raw)

    for meta in soup.find_all("meta"):
        key = meta.get("name") or meta.get("property") or ""
        value = meta.get("content", "")
        if key.lower() in DATE_NAMES and (dt := _published_day(value)):
            add("发布元数据", dt.date().isoformat(), key + ": " + value)
        elif key.lower() == "dc.date" and (dt := _published_day(value)):
            add("页面日期线索", dt.date().isoformat(), key + ": " + value)

    for value in _bound_publication_values(ld_blocks if ld_blocks is not None else _article_ld_blocks(soup), title, url):
        add("发布元数据", _published_day(value).date().isoformat(), "datePublished: " + value)
    for node in soup.select('meta[itemprop="datePublished"], time[itemprop="datePublished"]'):
        article = node.find_parent("article")
        if not node.find_parent("head") and not (
            article and (heading := article.find("h1")) and clean_title(heading.get_text(" ", strip=True)) == title
            and not node.find_parent(["aside", "footer", "nav"])
        ):
            continue
        value = node.get("datetime") or node.get("content") or node.get_text(strip=True)
        if dt := _published_day(value):
            add("发布元数据", dt.date().isoformat(), "datePublished: " + value)

    main = soup.select_one("article, .TRS_Editor, .trs_editor, .article-content, .article_content, #zoom, main") or soup.body or soup
    text = _clean_body_chrome_lines(" ".join(main.stripped_strings))[:3500]
    for m in re.finditer(DAY, text):
        if len(result) >= 13:
            break
        prefix = re.split(r"[。；！？]", text[max(0, m.start() - 42):m.start()])[-1]
        suffix = re.split(r"[。；！？]", text[m.end():m.end() + 26])[0]
        kind = (
            "期限线索"
            if re.search(r"截止|截至|反馈期限|生效日期|实施日期|施行日期|公示(?:期|时间)", prefix[-16:])
            or re.match(r"\s*(?:日?前|之前|起施行|起实施|起生效)", suffix)
            else "发文日期"
            if re.search(r"(?:成文|发文)日期\s*[:：]?\s*$", prefix)
            else "更新日期"
            if re.search(r"更新(?:时间|日期)\s*[:：]?\s*$", prefix)
            else "正文日期线索"
        )
        add(kind, m[0], prefix + m[0] + suffix)
    return result


def publication_evidence(soup: BeautifulSoup, all_text: str, url: str, evidence=None, *, main_text: str = ""):
    if evidence is None:
        evidence = collect_date_evidence(soup, extract_title(soup), url=url)
    for row in evidence:
        if row["kind"] == "标题栏发布日期":
            return parse_cn_date(row["date"]), row["kind"]
    for row in evidence:
        if row["kind"] == "发布元数据":
            return parse_cn_date(row["date"]), row["kind"]

    # Match explicit labeled dates in cleaned head/main text (never grab unlabeled random sidebar dates!)
    labeled_patterns = [
        ("发布日期", r"(?:发布时间|发布日期|发布时间戳|发布于|公开日期)"),
        ("发文日期", r"(?:发文日期|成文日期)"),
        ("更新日期", r"(?:更新时间|更新日期)"),
        ("页面日期线索", r"生成日期"),
    ]
    cleaned_head = _clean_body_chrome_lines(all_text)[:2500]
    for label, pat in labeled_patterns:
        m = re.search(pat + rf"\s*[:：]?\s*({DAY})", cleaned_head)
        if m:
            dt = parse_cn_date(m.group(1))
            if dt:
                return dt, label

    for row in evidence:
        if row["kind"] == "页面日期线索":
            return parse_cn_date(row["date"]), row["kind"]
    url_dt = explicit_day(url)
    if url_dt:
        return url_dt, "网址日期线索"

    # Only fall back to unlabeled dates inside the article body itself (not site header/sidebar menus)
    body_scope = _clean_body_chrome_lines(main_text or "")[:2000]
    if body_scope:
        m = re.search(DAY, body_scope)
        if m and (dt := parse_cn_date(m.group(0))):
            return dt, "页面日期线索"
    return None, "网址日期线索"


def _published_text(node) -> str:
    """Keep inline spans together; retain block boundaries and distinguish table cells."""
    blocks = []
    current = None
    last_row = None
    for piece in node.descendants:
        if getattr(piece, "name", None) == "br":
            current = None
        if type(piece) is not NavigableString or not piece.strip():
            continue
        if piece.find_parent(["nav", "header", "footer", "script", "style", "aside"]):
            continue
        row = piece.find_parent("tr")
        if row and any(node is parent for parent in row.parents):
            if last_row is not row:
                cells = [clean_text(c.get_text("", strip=True)) for c in row.find_all(["td", "th"], recursive=False)]
                blocks.append("  |  ".join(cells))
                last_row = current = row
            continue
        block = piece.find_parent(["div", "p", "li", "h1", "h2", "h3", "h4", "section", "article",
                                   "blockquote", "pre", "dt", "dd", "main"])
        if current is not block or not blocks:
            blocks.append("")
            current = block
        blocks[-1] += str(piece) if getattr(block,"name","")=="pre" else re.sub(r"[\r\n\t]+", " ", str(piece))
    return _clean_body_chrome_lines("\n".join(blocks))


def extract_main_text(soup: BeautifulSoup) -> str:
    # Prefer self-contained publishing blocks over a page-wide wrapper with sidebars.
    for node in soup.select("#zoom, #UCAP-CONTENT, .xqy_con .Epro_Editor, .TRS_Editor, .trs_editor, .bt-content"):
        if node.find_parent(["aside", "nav", "footer", "header"]):
            continue
        text = _published_text(node)
        if len(text) >= 40 and "您访问的链接即将离开" not in text[:200]:
            return text
    selectors = [
        "article",
        ".TRS_Editor",
        ".trs_editor",
        ".article-content",
        ".article_content",
        ".article",
        ".content",
        ".main-content",
        ".main",
        ".detail",
        "#zoom",
        "#article",
        "#content",
        "#main",
        "body",
    ]
    best = ""
    for selector in selectors:
        node = soup.select_one(selector)
        if not node:
            continue
        for bad in node.select("script, style, nav, header, footer, .nav, .footer, .header, .crumb, .breadcrumb"):
            bad.decompose()
        # Keep inline spans together in article containers. A page-wide fallback
        # still needs text-node boundaries to avoid joining unrelated menu links.
        if selector in {"article", ".article-content", ".article_content", "#article", ".article", ".detail"}:
            text = _published_text(node)
        else:
            text = _clean_body_chrome_lines(node.get_text("\n", strip=True))
        if "您访问的链接即将离开" in text[:200]:
            continue
        if len(text) > len(best):
            best = text
        if best and (selector in {"article", ".TRS_Editor", ".trs_editor", ".article-content", ".article_content", "#article"} or len(best) > 300):
            break
    return best


def extract_attachments(soup: BeautifulSoup, page_url: str) -> list[dict[str, str]]:
    attachments: list[dict[str, str]] = []
    seen = set()
    for a in soup.find_all("a"):
        href = a.get("href")
        url = normalize_url(href, page_url)
        if not url or url in seen:
            continue
        path = urlparse(url).path.lower()
        text = clean_text(a.get_text(" ", strip=True) or Path(path).name)
        if is_attachment_url(url) or ("附件" in text and is_probably_article_url(url) is False):
            attachments.append({"name": text or Path(path).name or "附件", "url": url})
            seen.add(url)
    return attachments


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？；;!?])\s*|\n+", text)
    return [clean_text(p) for p in parts if clean_text(p)]
