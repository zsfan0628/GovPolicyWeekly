from __future__ import annotations

import re
from urllib.parse import urlparse

from .parser import split_sentences, clean_text


GENERIC_TITLES = {
    "首页",
    "网站首页",
    "通知公告",
    "政策文件",
    "工作动态",
    "新闻动态",
    "视频",
    "更多",
    "查看更多",
    "中华人民共和国生态环境部",
    "中华人民共和国农业农村部",
    "中华人民共和国应急管理部",
    "中华人民共和国工业和信息化部",
    "国家发展和改革委员会",
    "湖北省经济和信息化厅",
    "湖北省农业农村厅",
    "江苏省农业农村厅",
    "江苏省生态环境厅",
    "江苏省应急管理厅",
}

BAD_TITLE_SNIPPETS = [
    "您访问的链接即将离开",
    "网站技术支持电话",
    "您的浏览器不支持 video",
]

NEWS_EXCLUDE_TERMS = [
    "召开会议",
    "召开常务会议",
    "专题会议",
    "视频会议",
    "会议召开",
    "召开党委",
    "召开党组",
    "举行",
    "举办",
    "启动仪式",
    "调研",
    "会见",
    "出席",
    "致辞",
    "座谈会",
    "推进会",
    "专题培训班",
    "理论学习",
    "支委扩大会议",
    "党支部",
    "开展专题活动",
    "新闻联播",
    "媒体报道",
    "湖北日报报道",
    "央视",
    "视频",
    "短视频",
    "警示片",
    "主题海报",
    "喜报",
]

POLICY_FORMAL_TITLE_TERMS = [
    "通知",
    "通告",
    "公告",
    "公示",
    "通报",
    "批复",
    "决定",
    "命令",
    "令",
    "条例",
    "办法",
    "规定",
    "规程",
    "细则",
    "方案",
    "指南",
    "目录",
    "清单",
    "名单",
    "函",
    "意见",
    "申报",
    "征集",
    "公开征求",
    "政策解读",
    "解读",
    "答记者问",
    "行政许可",
    "审批决定",
    "受理情况",
    "许可",
    "延续",
    "注册",
    "备案",
]

POLICY_STANDARD_TITLE_PATTERNS = [
    "强制性国家标准",
    "国家标准",
    "行业标准",
    "地方标准",
    "生态环境标准",
    "标准制修订",
    "标准制定",
    "标准修订",
    "标准化工作要点",
    "标准体系",
    "征求意见稿",
]

POLICY_MENTION_ONLY_HINTS = [
    "锚定",
    "依据",
    "根据",
    "按照",
    "学习",
    "贯彻",
    "落实",
    "围绕",
    "解读会",
    "培训",
    "宣贯",
    "活动",
    "完成升级",
    "赋能",
]

POLICY_URL_HINTS = [
    "xxgk",
    "govpublic",
    "zfxxgk",
    "zcwj",
    "zc_gk",
    "zcjd",
    "fdzdgknr",
    "wjgs",
    "gongshi",
    "gggs",
    "nscxmgs",
    "jsxmgs",
    "xzxk",
    "tzgg",
    "tz/",
    "gk/",
]

# 仅匹配明确的政策/信息公开栏目名称，不再将“当前位置”或单字“政策”泛匹配到普通新闻视频页。
POLICY_COLUMN_TEXT_HINTS = [
    "政府信息公开", "政务公开", "法定主动公开内容", "政策文件", "政策法规",
    "政策发布", "最新政策", "其他主动公开文件", "其它文件", "其他文件",
    "规范性文件", "行政规范性文件", "部门文件", "通知公告", "公告公示", "公示公告",
    "政策解读", "法规文件", "法律法规", "行政许可", "文件公开", "文件公示", "公开目录",
]

POLICY_COLUMN_URL_HINTS = [
    "/fbjd/zc/", "/zfxxgk/", "/xxgk/", "/xxgk2018/", "/govpublic/", "/gk/", "/zcwj/",
    "/gfwj/", "/gfxwj/", "/fdzdgknr/", "/qtzdgkwj", "/zcjd/", "/wjgs/", "/jytafwgk/",
    "/tzgg/", "/gggs/", "/xzxk/", "/zc_gk", "/c115425/", "/c115385/", "/c106958/",
    "/c104045/", "/c104069/", "/c104071/", "/c110781/", "/c110792/", "/c110794/", "/c111952/",
    "/zhengcejiedu/", "/zhengcefabu/", "/czpjzhengcefabu",
]

NON_POLICY_MEDIA_URL_HINTS = [
    "/xw/shipin/", "/shipin/", "/video/", "/spbd/", "/tupian/", "/xwfb/bldhd/",
]

# 严格公文文种（去掉纯动词“发布/公布/印发/转发”，补齐“通告/条例/名录”）。
OFFICIAL_DOCUMENT_TYPES = [
    "解读", "通告", "公告", "公示", "通知", "通报", "批复", "决定", "复函", "函",
    "条例", "办法", "规定", "细则", "规程", "方案", "指南", "名录", "目录", "清单",
    "令", "意见", "申报", "征集",
]

# 单次政府采购交易、比选询价、供应商征集及机关编外人员招聘：不走政策栏目规则硬通过
PROCUREMENT_OR_HIRING_TITLE_RE = re.compile(
    r"中标|成交结果|招标公告|采购公告|采购项目|采购意向|合同公示|采购合同|合同协议书|"
    r"竞争性磋商|竞争性谈判|询价公告|比选公告|比选采购|单一来源|"
    r"(?:公开)?征集.{0,22}(?:验收供应商|供应商|招标代理|监理单位)|"
    r"招聘.{0,20}(?:政府购买服务|编外|劳务派遣|公益性岗位|工作人员|岗位人员)"
)

PERSONNEL_TITLE_TERMS = [
    "人事任免",
    "干部任免",
    "任免通知",
    "任职通知",
    "免职通知",
    "职务任免",
    "任前公示",
    "干部公示",
    "人选公示",
    "任职前公示",
    "拟任",
    "拟提拔",
]

PERSONNEL_TEXT_PATTERNS = [
    re.compile(r"(任命|决定任命|聘任|拟任|免去|不再担任).{0,50}(同志|职务|主任|副主任|厅长|副厅长|局长|副局长|处长|副处长|秘书长)"),
    re.compile(r"现对.{0,50}(拟担任|拟任|任职).{0,50}(予以|进行).{0,20}公示"),
]

PERSONNEL_FALSE_POSITIVE_TERMS = [
    "领导干部专题培训",
    "领导干部警示教育",
    "新任县乡党政领导干部专题培训",
    "干部教育培训",
    "理论学习中心组",
    "支委扩大会议",
    "党组织开展",
    "任职资格评审",
    "专业技术职务任职资格",
]

BUSINESS_RELEVANCE_TERMS = [
    # 农药/农资
    "农药",
    "农药登记",
    "农药生产",
    "农药经营",
    "农药管理",
    "禁限用农药",
    "农资",
    "植保",
    "肥料登记",
    # 化工/危化品
    "化工",
    "石化",
    "石油化工",
    "精细化工",
    "化工园区",
    "化学工业",
    "化学有限公司",
    "新材料科技",
    "磷石膏",
    "制酸",
    "合成氨",
    "氯碱",
    "纯碱",
    "焦化",
    "电石",
    "危险化学品",
    "危化品",
    "易制毒化学品",
    "重大危险源",
    "油气储存",
    "涉氨制冷",
    "有限空间",
    # 企业安全/环保/排污
    "企业安全生产",
    "生产经营单位",
    "安全生产标准化",
    "工贸行业",
    "危险废物",
    "危废",
    "固废",
    "挥发性有机物",
    "VOCs",
    "排污许可",
    "排污登记",
    "污染防治",
    "环境影响评价",
    "环评",
    "生态工业园区",
    "零碳园区",
    "产能置换",
    "老旧装置",
    # 工信/产业扶持
    "工业企业",
    "技术改造",
    "智能制造",
    "绿色工厂",
    "制造业单项冠军",
    "创新型中小企业",
    "专精特新",
    "中小企业",
    "专项资金",
    "财政补贴",
    "产业扶持",
    "项目申报",
]

TOO_BROAD_POLICY_TERMS = {
    "安全生产",
    "生态环境",
    "支持",
    "补贴",
    "奖励",
    "智能制造",
    "标准化",
}

# 明确针对“单个具体建设项目环评受理/拟审查/审批决定”的短语；绝不误伤《分类管理名录》《监督管理办法》等通用法规
PROJECT_EIA_EXCLUDE_TERMS = [
    "建设项目环境影响评价文件受理情况",
    "建设项目生态环境影响评价文件受理情况",
    "环境影响评价文件受理情况",
    "建设项目环境影响评价文件拟进行审查",
    "环境影响评价文件拟进行审查",
    "拟作出的建设项目环境影响评价文件审批意见",
    "拟作出的建设项目生态环境影响评价文件审批意见",
    "作出的建设项目环境影响评价文件审批决定",
    "作出的建设项目生态环境影响评价文件审批决定",
    "环境影响报告书审批决定",
    "环境影响报告表审批决定",
    "环境影响报告书》审批决定",
    "环境影响报告表》审批决定",
    "环评审批决定公告",
    "环评文件受理公示",
    "环评文件拟审查公示",
]

PROJECT_EIA_SAFE_POLICY_TERMS = [
    "分类管理名录",
    "管理办法",
    "管理规定",
    "审批程序规定",
    "监督管理",
    "技术导则",
    "技术规范",
    "若干措施",
    "实施方案",
    "行动方案",
    "指导意见",
    "政策解读",
    "一图读懂",
    "答记者问",
    "危险废物经营许可证",
    "排污许可证",
    "排污许可管理",
]

PROJECT_EIA_URL_HINTS = [
    "jsxm",
    "nscxmgs",
    "jsxmgs",
    "gongshi/gsq",
    "ypzxmgg",
]


def contains_any(text: str, keywords: list[str]) -> bool:
    text = text or ""
    return any(k and k in text for k in keywords)


def matched_keywords(text: str, keywords: list[str]) -> list[str]:
    text = text or ""
    return [k for k in keywords if k and k in text]


def matched_personnel_keywords(text: str, keywords: list[str]) -> list[str]:
    if not text:
        return []
    # Strip non-appointment usages like "任职资格评审" / "任职条件" before matching "任职"
    sanitized = re.sub(r"任职(?:资格|条件|年限|要求|评审)", "", text)
    return matched_keywords(sanitized, keywords)


def is_bad_or_generic_title(title: str, source_name: str = "") -> bool:
    t = clean_text(title or "")
    if not t:
        return True
    if t in GENERIC_TITLES:
        return True
    if source_name and t == source_name:
        return True
    if any(x in t for x in BAD_TITLE_SNIPPETS):
        return True
    if len(t) <= 2 and t not in {"公告", "通告", "决定", "批复", "通报", "命令"}:
        return True
    return False


def is_video_or_media_only(title: str, text: str, url: str = "") -> bool:
    path = urlparse(url or "").path.lower()
    body = clean_text(text or "")
    if any(h in path for h in ("/xw/shipin/", "/shipin/", "/video/", "/spbd/")):
        return True
    if body.startswith("[video:") and len(re.sub(r"\[video:[^\]]*\]", "", body).strip()) < 30:
        return True
    return False


def looks_like_procurement_or_hiring(title: str, text: str = "") -> bool:
    t = clean_text(title or "")
    if any(keep in t for keep in ("集中采购目录", "采购管理办法", "评审工作管理办法", "采购档案管理办法")):
        return False
    return bool(PROCUREMENT_OR_HIRING_TITLE_RE.search(t))


def looks_like_news_or_meeting(title: str) -> bool:
    t = title or ""
    return any(k in t for k in NEWS_EXCLUDE_TERMS)


def looks_like_project_eia_publicity(title: str, text: str, url: str = "") -> bool:
    """单个建设项目环评受理/拟审查/审批公告，不按政策文件收录；通用环评名录/办法及危废许可证绝不误杀。"""
    t = clean_text(title or "")
    if any(safe in t for safe in PROJECT_EIA_SAFE_POLICY_TERMS):
        return False
    combined = clean_text(f"{t}\n{(text or '')[:1500]}")
    path = urlparse(url or "").path.lower()
    if any(k in combined for k in PROJECT_EIA_EXCLUDE_TERMS):
        return True
    if any(h in path for h in PROJECT_EIA_URL_HINTS):
        has_eia_topic = ("环境影响" in combined or "环评" in combined) and "危险废物经营许可证" not in combined
        project_markers = sum(k in combined for k in ("项目名称", "建设单位", "建设地点", "环境影响评价机构", "受理日期"))
        if has_eia_topic and project_markers >= 2:
            return True
    return False


def looks_like_personnel(title: str, text: str) -> bool:
    combined = f"{title}\n{text[:1200]}"
    if re.search(r"关于.{1,64}同志(?:的)?(?:晋升职级|任职|免职|职务任免).{0,30}(?:通知|决定)$", title) and not re.search(r"培训|资格|条件|管理办法|评审", title):
        return True
    if any(k in combined for k in PERSONNEL_FALSE_POSITIVE_TERMS):
        if not any(k in title for k in PERSONNEL_TITLE_TERMS):
            return False
    if any(k in title for k in PERSONNEL_TITLE_TERMS):
        return True
    if "人事" in title and ("任免" in combined or "公示" in combined):
        return True
    return any(p.search(combined) for p in PERSONNEL_TEXT_PATTERNS)


def detect_official_document_type(title: str, text: str = "") -> str:
    """识别正式公文文种；解读类优先判定，避免《…办法》的解读被误标为办法。"""
    t = clean_text(title or "")
    head = clean_text((text or "")[:500])
    combined = f"{t}\n{head}"
    if (
        "政策解读" in t
        or "答记者问" in t
        or t.startswith(("文字解读", "图文解读", "图片解读", "视频解读", "一图读懂", "【文字解读】", "【图文解读】", "专家解读"))
        or re.search(r"(?:》|】|\s)解读(?:之[一二三四五六七八九十\d]+)?$|(?:的|政策)解读$", t)
    ):
        return "解读"
    if re.search(r"令\s*[（(]?第?\s*[0-9一二三四五六七八九十百]+\s*号", t) or t.endswith("令"):
        return "令"
    if "复函" in t:
        return "复函"
    if re.search(r"关于.{2,90}函$", t) or re.search(r"关于.{2,90}的函", t):
        return "函"
    for term in OFFICIAL_DOCUMENT_TYPES:
        if term in {"函", "令", "解读"}:
            continue
        if term in t:
            return term
    # 标题未带文种后缀但带正式发文字号，或正文首段有明确公文发布语式
    for term in ["通告", "通知", "公告", "公示", "决定", "批复", "意见", "条例", "方案", "办法", "规定", "指南", "名录", "目录", "清单"]:
        if term in combined[:700] and any(x in combined[:700] for x in ["现印发", "现发布", "现公布", "现予公布", "现予以", "特此通告", "特此公告", "请遵照", "请认真贯彻", "公开征求"]):
            return term
    return ""


def looks_in_policy_column(title: str, text: str, url: str = "", context: str = "") -> bool:
    path = urlparse(url or "").path.lower()
    if any(bad in path for bad in NON_POLICY_MEDIA_URL_HINTS):
        return False
    if any(h.lower() in path for h in POLICY_COLUMN_URL_HINTS):
        return True
    ctx = clean_text(context or "")
    if any(k in ctx for k in POLICY_COLUMN_TEXT_HINTS):
        return True
    # Check breadcrumb line in article head (without matching generic word "当前位置" on video/news pages)
    head_lines = clean_text((text or "")[:600])
    crumb = re.search(r"(?:当前位置|您现在的位置)\s*[:：]?([^\n]{2,100})", head_lines)
    if crumb and any(k in crumb.group(1) for k in POLICY_COLUMN_TEXT_HINTS):
        return True
    return False


def looks_like_formal_policy_doc(title: str, text: str, url: str = "", context: str = "") -> bool:
    t = clean_text(title or "")
    path = urlparse(url or "").path.lower()
    if is_video_or_media_only(t, text, url=url):
        return False
    head = clean_text((text or "")[:1800])
    official_type = detect_official_document_type(t, text)
    in_policy_column = looks_in_policy_column(t, text, url=url, context=context)

    if in_policy_column and official_type:
        return True

    if t.startswith("关于") and (official_type or any(k in t for k in POLICY_FORMAL_TITLE_TERMS)):
        return True

    strong_title_terms = [
        "行政许可", "公开征求", "征求意见",
        "政策解读", "一图读懂", "答记者问", "申报指南", "项目申报", "专项资金", "名单公示",
        "人选公示", "任前公示", "拟推荐", "许可延续", "分类管理名录",
    ]
    if any(k in t for k in strong_title_terms):
        return True

    if any(k in t for k in POLICY_STANDARD_TITLE_PATTERNS):
        return True

    if any(h.lower() in path for h in POLICY_URL_HINTS):
        formal_head_patterns = [
            "现予以公布", "现予公布", "现予以公告", "现予以公示", "特此通告", "现公开征求", "现将", "予以发布",
            "印发", "发布", "修订", "废止", "施行", "申报", "受理", "审批", "批复", "许可",
        ]
        return any(k in f"{t}\n{head}" for k in POLICY_FORMAL_TITLE_TERMS) and any(p in head for p in formal_head_patterns)

    return False


def is_business_related(title: str, text: str, keywords: dict[str, list[str]]) -> tuple[bool, list[str]]:
    combined = f"{title}\n{text}"
    raw_hits = matched_keywords(combined, keywords.get("policy", []))
    strong_hits = [k for k in matched_keywords(combined, BUSINESS_RELEVANCE_TERMS) if k not in TOO_BROAD_POLICY_TERMS]
    # Guard "新材料科技"/"化学有限公司" so they require industrial/environmental context, which is naturally true on permit/capacity notices
    if strong_hits:
        return True, unique_keep_order(raw_hits + strong_hits)
    return False, raw_hits


def classify(title: str, text: str, keywords: dict[str, list[str]], url: str = "", source_name: str = "", strict: bool = True, context: str = "") -> dict[str, object]:
    title = clean_text(title or "")
    text = clean_text(text or "")
    combined = f"{title}\n{text}"

    reject_reasons: list[str] = []
    if is_bad_or_generic_title(title, source_name=source_name):
        reject_reasons.append("标题为网站名/栏目名/跳转提示，疑似非详情页")
    if is_video_or_media_only(title, text, url=url):
        reject_reasons.append("视频或纯多媒体报道，非正式政策文件")

    personnel = looks_like_personnel(title, text)
    business_related, policy_hits = is_business_related(title, text, keywords)
    project_eia_like = looks_like_project_eia_publicity(title, text, url=url)
    procurement_or_hiring = looks_like_procurement_or_hiring(title, text)
    in_policy_column = looks_in_policy_column(title, text, url=url, context=context)
    official_document_type = detect_official_document_type(title, text)
    formal_policy = looks_like_formal_policy_doc(title, text, url=url, context=context) and not project_eia_like
    news_like = looks_like_news_or_meeting(title) or is_video_or_media_only(title, text, url=url)

    if project_eia_like:
        reject_reasons.append("单个建设项目环评受理/拟审查/审批决定类公示，属于项目文件，不按政策文件收录")

    categories: list[str] = []

    if personnel and not is_bad_or_generic_title(title, source_name=source_name):
        categories.append("人事任免")

    if strict:
        if formal_policy and not is_bad_or_generic_title(title, source_name=source_name):
            if in_policy_column and official_document_type and not procurement_or_hiring:
                categories.append("政策文件")
            elif business_related and not procurement_or_hiring:
                if news_like and not any(k in title for k in ["通知", "通告", "函", "公告", "公示", "通报", "批复", "决定", "条例", "办法", "规定", "方案", "指南", "标准", "名录", "目录", "令"]):
                    reject_reasons.append("标题像会议/活动/报道，不按政策文件收录")
                else:
                    categories.append("政策文件")
            elif procurement_or_hiring:
                reject_reasons.append("疑似单次采购交易/供应商征集或机关编外招聘，需核实是否属于企业政策")
            elif not personnel:
                reject_reasons.append("像正式文件，但与农药化工企业发展相关性不足；若属于政策栏目正式文种则应直接通过")
        else:
            if not formal_policy and business_related:
                reject_reasons.append("仅命中行业词，但不像正式政策/公示/通知")
            if formal_policy and not business_related and not personnel:
                reject_reasons.append("像正式文件，但与农药化工企业发展相关性不足")
    else:
        if business_related and not is_bad_or_generic_title(title, source_name=source_name):
            categories.append("政策文件")

    categories = ["人事任免"] if personnel and "人事任免" in categories else unique_keep_order(categories)
    change_hits = matched_keywords(combined, keywords.get("change", []))
    related_directions = infer_related_directions(combined) if (business_related or policy_hits) else []

    return {
        "is_relevant": bool(categories),
        "categories": categories,
        "personnel_hits": matched_personnel_keywords(combined, keywords.get("personnel", [])),
        "policy_hits": policy_hits,
        "change_hits": change_hits,
        "related_directions": related_directions,
        "reject_reasons": reject_reasons,
        "formal_policy": formal_policy,
        "business_related": business_related,
        "procurement_or_hiring": procurement_or_hiring,
        "video_only": is_video_or_media_only(title, text, url=url),
        "news_like": news_like,
        "project_eia_like": project_eia_like,
        "in_policy_column": in_policy_column,
        "official_document_type": official_document_type,
    }


def infer_related_directions(text: str) -> list[str]:
    mapping = {
        "农药/农资": ["农药", "农资", "植保", "禁限用农药", "农药经营", "农药登记", "农药管理", "肥料登记"],
        "化工/危化品": [
            "化工", "石化", "石油化工", "精细化工", "化工园区", "磷石膏", "制酸", "合成氨", "氯碱", "纯碱", "焦化",
            "危险化学品", "危化品", "易制毒化学品", "重大危险源", "油气储存", "涉氨制冷", "有限空间",
        ],
        "生态环境/排污": [
            "环境影响评价", "环评", "排污许可", "排污登记", "污染防治", "VOCs", "挥发性有机物",
            "危险废物", "危废", "固废", "生态工业园区", "零碳园区", "生态环境标准",
        ],
        "安全生产": ["企业安全生产", "生产经营单位", "安全生产标准化", "重大事故隐患", "危险化学品安全", "工贸行业"],
        "产业扶持/项目申报": ["产业扶持", "项目申报", "专项资金", "财政补贴", "申报指南", "中小企业", "创新型中小企业", "制造业单项冠军", "专精特新"],
        "工信/技改": ["工业企业", "技术改造", "智能制造", "绿色工厂", "产能置换", "老旧装置", "设备更新", "工业母机"],
    }
    directions = []
    for name, kws in mapping.items():
        if contains_any(text, kws):
            directions.append(name)
    return directions


METADATA_LINE_RE = re.compile(
    r"^(?:索\s*引\s*号|分\s*类|发布机构|发布机关|发文日期|成文日期|发布日期|生成日期|名\s*称|文\s*号|发文字号|主\s*题(?:\s*词)?|内容概述|时\s*效|效力状态)\s*[:：]?$"
    r"|^(?:索\s*引\s*号|发布机构|发文字号|效力状态)\s*[:：].{0,80}$"
)


def make_summary(title: str, text: str, keywords: dict[str, list[str]], max_chars: int = 320) -> str:
    """规则版精简摘要：挑选高信息量句子后按原文先后顺序排列，保持“背景→一是→二是”逻辑连贯。"""
    text = clean_text(text)
    if not text:
        return ""
    from .evidence import NOISE, PERSONNEL, personnel_facts, personnel_summary
    if PERSONNEL.search(title) or looks_like_personnel(title, text):
        facts = personnel_facts(title, text)
        if facts:
            return trim(personnel_summary(facts), max_chars)
        if PERSONNEL.search(title):
            return "尚未定位到明确的人事决定原句，请核对原文或附件。"
    key_pool = (
        POLICY_FORMAL_TITLE_TERMS
        + BUSINESS_RELEVANCE_TERMS
        + keywords.get("change", [])
        + keywords.get("personnel", [])
    )
    sents = split_sentences(text)
    scored = []
    bad_fragments = [
        "来源：", "打印", "关闭", "分享", "扫一扫", "网站技术支持电话",
        "您的浏览器不支持 video", "[video:", "无障碍阅读", "无障碍访问", "长江流域生态环境监督管理局",
    ]
    clean_sents = []
    for idx, sent in enumerate(sents):
        if len(sent) < 10 or sent == title or NOISE.search(sent) or sent.startswith(("发布时间：", "发布时间:")):
            continue
        if METADATA_LINE_RE.match(sent) or any(k in sent for k in bad_fragments):
            continue
        clean_sents.append((idx, sent))
        score = sum(2 for k in key_pool if k in sent)
        if "关于" in sent[:8] or "现将" in sent[:8] or "为规范" in sent[:8] or "为加强" in sent[:8]:
            score += 3
        if re.match(r"^(?:[一二三四五六七八九十]+[、是]|（[一二三四五六七八九十]+）)", sent):
            score += 2
        if score > 0:
            scored.append((score, -idx, idx, sent))
    if scored:
        top = sorted(scored, reverse=True)[:3]
        picked = [s for *_, s in sorted(top, key=lambda item: item[2])]
    else:
        picked = [s for _, s in clean_sents[:2]]
    summary = re.sub(r"([。！？；])；+", r"\1", "；".join(dict.fromkeys(picked)))
    return trim(summary, max_chars)


def extract_change_points(text: str, keywords: dict[str, list[str]], max_points: int = 5, max_chars_each: int = 180) -> list[str]:
    change_keywords = keywords.get("change", [])
    points = []
    bad_fragments = ["网站技术支持电话", "您的浏览器不支持 video", "[video:", "无障碍阅读", "长江流域生态环境监督管理局"]
    for sent in split_sentences(text):
        if len(sent) < 8 or METADATA_LINE_RE.match(sent):
            continue
        if any(k in sent for k in bad_fragments):
            continue
        if contains_any(sent, change_keywords):
            points.append(trim(sent, max_chars_each))
        if len(points) >= max_points:
            break
    return points


def trim(text: str, max_chars: int) -> str:
    text = clean_text(text)
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


def unique_keep_order(items):
    seen = set()
    out = []
    for item in items:
        if item and item not in seen:
            out.append(item)
            seen.add(item)
    return out
