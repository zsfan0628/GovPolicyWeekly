"""Conservative document cues for triage. Observed text is not a legal conclusion."""
from __future__ import annotations

import re
from datetime import date

from .parser import DAY, clean_text


DIRECT = re.compile(
    r"农药(?:登记|管理|生产|经营|使用|残留|监督|许可|制剂|企业|原药)?|石油化工|精细化工|煤化工|"
    r"危险化学品|危化品|易制毒化学品|化学工业|化学原料(?:和|及)化学制品|"
    r"(?:化工|石化)(?:园区?|企业|行业|装置|生产|材料|项目|产业|安全|产品|基地|新材料)|"
    r"磷石膏|合成氨|氯碱"
)
INDIRECT = re.compile(
    r"安全生产|工业企业|化工(?!作|程|艺|具|业|人|地|会|种)|工贸企业|环境影响评价|环评|污染防治|"
    r"排污许可|危险废物|危废|污染物排放标准|挥发性有机物|节能减排|环境保护|化学物质|"
    r"碳排放|技术改造|设备更新|制造业|中小企业|产业扶持|企业所得税|增值税|产业创新|零碳园区"
)
OFF_TOPIC = re.compile(r"医疗装备|道路机动车辆|职称评审|任职资格评审|水产良种|养殖场|住房贷款|农作物重大品种")
_EXCLUDED = re.compile(r"不(?:涉及|包括|适用|含|涵盖|属于)|排除|除外|不在.{0,8}范围|"
                       r"(?:误|不应|不得|不能)(?:归类|归|认定|划分|列入|纳入)(?:为|到|入)?")
_ADDRESS = re.compile(r"(?:^|[、\s\d.])(?:经营|办公|通讯|通信|联系|邮寄|注册|公司|单位)?(?:地址|住所)\s*[:：]")
_LINK = re.compile(r"^(?:上[一篇条页]+|下[一篇条页]+|相关阅读|相关链接|相关政策|推荐阅读|当前位置|友情链接|首页|来源[:：])")
DOC_NUMBER = re.compile(
    r"[\u4e00-\u9fff]{1,14}\s*[〔【\[]\s*(?:19|20)\d{2}\s*[〕】\]]\s*第?\s*\d{1,6}\s*号|"
    r"(?:公告|令)\s*(?:(?:19|20)\d{2}年)?\s*第\s*\d{1,6}\s*号|(?:19|20)\d{2}年第\d{1,6}号令"
)
_NUMBER_LABEL = re.compile(r"(?:^|[\s|])(?:发?文\s*字?\s*号|文件编号|发布文号|公文文号)\s*[:：]?\s*")
_REFERENCE = re.compile(r"根据|按照|参照|依据|贯彻|引用|原规定|原办法|曾于|已废止|解读|答记者问")
NOISE = re.compile(r"请先登录|个人中心|用户登录|无障碍|长者专版|导航菜单|浏览次数|网站地图|打印本页|字号[:：]|技术支持电话")
PERSONNEL = re.compile(r"任免|任职?前公示|拟任|晋升职级|同志(?:的)?(?:任（免）|任职|免职|职务|晋升|聘用岗位)|人选公示|任命决定")
_PROPOSAL = re.compile(r"拟(?:任|担任|提拔|晋升|聘|免)|任职?前|公示|人选")
_PERSON = r"(?:(?!同志)[\u4e00-\u9fff]){2,6}?(?:·[\u4e00-\u9fff]{1,8})?"
_NAMES = rf"(?P<names>(?:{_PERSON}(?:同志)?、)*{_PERSON}(?:同志)?)"
_PREFIX = r"拟任命|拟任|拟聘任|拟聘用|拟免去|拟提名|任命|聘任|聘用|免去|提名"
_ACTION = r"拟?(?:晋升(?:职级)?为?|不再担任|担任|兼任|任命为|聘任为|任为|免去|任(?!职|期|免|命|务|用))"
_BEFORE = re.compile(rf"(?P<act>{_PREFIX}){_NAMES}(?:为|的|(?<=同志))(?P<office>.+)")
_AFTER = re.compile(rf"{_NAMES}(?:[自从](?P<date>{DAY})起)?(?P<act>{_ACTION})(?P<office>.+)")
_FOLLOW = re.compile(rf"(?P<act>{_ACTION})(?P<pronoun>其|该同志)?(?:担任的)?(?P<office>.+)")
_HEADING = re.compile(rf"(?:^|[\n：:；;])\s*(?P<act>{_PREFIX})\s*[:：]")
_ROW_BREAK = re.compile(
    r"(?<=[；;])|(?<!免去)(?<!任命)(?<!提名)(?<!聘任)(?<!聘用)\n"
    rf"(?=\s*(?:[^\s，,；;]{{2,12}}同志|(?:{_PREFIX}){_PERSON}[为的]|任职时间|任期[自从]|免职时间|晋升时间|特此通知))"
)
_INTRO = re.compile(
    r"^(?:[（(]?[一二三四五六七八九十百\d]+[）)、.．]|"
    r"(?:经|[^，。；:：]{0,15}党组)[^：:；。]{0,55}?(?:研究[，,]?决定|决定|研究|同意)[，,：:]?|决定[：:,，]?)"
)
_ROLE = re.compile(
    r"(?:长|主任|书记|委员|成员|调研员|巡视员|科员|主办|主协办|协办|专员|督察|总监|经理|"
    r"董事|监事|代表|顾问|处级|厅级|干部|职员|职务|职级|职称|工程师|会计师|经济师|"
    r"研究员|秘书|教授|法官|检察官|审判员|员警|警监|总裁|负责人|人选)(?:[（(][^（）()]{1,20}[）)])?$"
)
_BAD_NAME = re.compile(
    r"^(?:关于|根据|免去|任命|拟|决定|建议|提名|经研究|现任|曾任|原任|同意|推荐|有关|负责|"
    r"各位|其他|部分|以上|下列|该|其|公示|现将|组织|干部|工作人员|同时|并|继续|暂不|不予|"
    r"不得|严禁|不能|不宜|由|分管|主任|副.{0,2}长)|同志|(?:等|现|曾|原|不再|担|拟|分别|主|责|不胜|领导)$"
)
_START = re.compile(rf"(?P<kind>任职(?:起始)?时间|任期|晋升时间|免职时间|聘期)[:：]?(?:为)?[自从]?(?P<date>{DAY})")
_EFFECTIVE = re.compile(rf"(?:自|从|于)\s*({DAY})\s*起(?:正式)?(?:施行|实施|生效|执行)")
_SUBMIT = r"(?:受理|反馈|提交|申报|报名|征求意见|报送|申请)"
_DEADLINE = re.compile(
    rf"{_SUBMIT}[^，,。；\n]{{0,14}}?(?:截止(?:时间|日期|日)?|截至)\s*[为至]?\s*[:：]?\s*({DAY})|"
    rf"(?:请|应|须)(?:于|在)\s*({DAY})\s*(?:\d{{1,2}}时)?前[^，,。；\n]{{0,20}}?{_SUBMIT}"
)


def sentences(text):
    for raw in re.split(r"(?<=[。！？；;])|\n+", clean_text(text)):
        line = raw.strip()
        if line and not NOISE.search(line):
            yield line


def _day(value):
    # No fuzzy parsing: an invalid calendar day must not be silently repaired.
    try:
        year, month, day = map(int, re.findall(r"\d+", value))
        return date(year, month, day).isoformat() if year >= 1949 else None
    except ValueError:
        return None


def _compact(text):
    return re.sub(r"\s+", "", text)


def _personnel_rows(title, text):
    # A newline can be a paragraph boundary OR a break inside a name or rank.
    # Parse a compact copy but keep contiguous original spans for verification.
    for block in re.split(r"(?<=[。！？])", text or ""):
        headings = list(_HEADING.finditer(block))
        stops = [h.start("act") for h in headings] + [len(block)]
        for raw in _ROW_BREAK.split(block[:stops[0]]):
            quote = raw.strip()
            if not quote or quote == title:
                continue
            # Skip site chrome and addressing lines before a decision.
            cut = max(quote.rfind("：\n"), quote.rfind(":\n"), quote.rfind(title + "\n") if title else -1)
            if cut >= 0:
                quote = quote[quote.index("\n", cut):].strip()
            clause = _compact(quote).rstrip("。；;")
            if "决定：" in clause or "决定:" in clause:
                clause = re.split("决定[:：]", clause)[-1]
                if "\n" in quote and (intro := re.search(r"决定\s*[:：]", quote)):
                    quote = quote[intro.end():].strip()
            yield _INTRO.sub("", clause), quote
        # Keep the heading in the evidence for every entry in a shared list.
        for heading, end in zip(headings, stops[1:]):
            quote = block[heading.start("act"):end].strip()
            for row in _ROW_BREAK.split(block[heading.end():end]):
                if row.strip():
                    yield heading["act"] + _compact(row).rstrip("。；;"), quote


def _parts(clause):
    # 顿号 may join names, offices, or entire decisions; split only the latter.
    for part in re.split("[，,]", clause):
        start = 0
        for sep in re.finditer(rf"、(?=(?:{_PREFIX}|{_PERSON}(?:同志(?:{_ACTION}|为|的)|为|的)))", part):
            if _ROLE.search(part[start:sep.start()]):
                yield part[start:sep.start()]
                start = sep.end()
        yield part[start:]


def _decision(part, subject, shared):
    part = re.sub(r"^(?:同时|并)(?=免去|任命|不再|兼任)", "", part)
    if shared and not re.match(_PREFIX, part) and re.fullmatch(rf"{_PERSON}(?:同志)?[为的].+", part):
        part = shared + part
    day = None
    if subject and (follow := _FOLLOW.fullmatch(part)):
        names, action, office = [subject], follow["act"], follow["office"]
        if (action.endswith("免去") and not follow["pronoun"]
                and not re.match(r"(?:原|[省市县区厅局部委院校]|本|全国|国家|中共|中国)", office)):
            follow = None
    else:
        follow = None
    if not follow:
        match = _BEFORE.fullmatch(part) or _AFTER.fullmatch(part)
        if not match:
            return None
        names = [name.removesuffix("同志") for name in match["names"].split("、")]
        action, office = match["act"], match["office"]
        day = match.groupdict().get("date")
        if "同志" not in match["names"] and any(len(n) > 4 and "·" not in n for n in names):
            return None
    if any(len(n) < 2 or _BAD_NAME.search(n) or _ROLE.search(n) for n in names):
        return None
    if (not 2 <= len(office) <= 100 or not _ROLE.search(office)
            or re.search(r"资格|条件|要求|公示|通知|同志|时间|分别|任命|免去|不再担任|拟任|晋升|[：:]", office)):
        return None
    return names, action, office, day


def personnel_facts(title, text):
    """Only attribute appointments explicitly stated in a decision sentence."""
    facts = []
    starts = []
    preliminary = bool(_PROPOSAL.search(title))
    seen = set()
    for clause, quote in _personnel_rows(title, text):
        if not clause or len(clause) > 1000 or NOISE.search(quote):
            continue
        parts = list(_parts(clause))
        subject = shared = None
        # A publicity bio can list sex, current office and other history before 拟任.
        if len(parts) > 1 and (bio := re.fullmatch(rf"({_PERSON})(?:同志)?(?:现任.+)?", parts[0])):
            candidate = bio[1]
            if not _BAD_NAME.search(candidate):
                if any(p.startswith("拟") for p in parts[1:]) and not _ROLE.search(candidate):
                    subject = candidate
                    parts = [p for p in parts[1:] if p.startswith("拟")]
                elif parts[1].startswith(("任", "晋升", "担任", "不再")) and not _ROLE.search(parts[0]):
                    parts[:2] = [parts[0] + parts[1]]
        proposed = None
        for part in parts:
            parenthesis = re.search(r"[（(](?:任职|晋升|免职|任期|聘期)[^）)]+[）)]$", part)
            if parenthesis:
                part = part[:parenthesis.start()]
            if when := _START.search(part):
                prefix = part[:when.start()].removesuffix("的").removesuffix("同志")
                if not prefix or re.fullmatch(_PERSON, prefix):
                    starts.append((prefix or subject, when["kind"], _day(when["date"]), quote))
                continue
            decision = _decision(part, subject, shared)
            if not decision:
                if not part.startswith(("试用期", "任职时间", "任期")):
                    subject = shared = None
                continue
            names, action, office, day = decision
            subject = names[0] if len(names) == 1 else None
            shared = action if re.fullmatch(_PREFIX, action) else None
            if action.startswith(("拟", "提名")):
                proposed = subject
            elif preliminary or "公示" in clause or (subject and proposed == subject):
                continue
            if parenthesis and (when := _START.search(parenthesis[0])):
                starts.append((subject, when["kind"], _day(when["date"]), quote))
            for name in names:
                key = (name, action, office, quote)
                if key in seen:
                    continue
                seen.add(key)
                facts.append(dict(name=name, action=action, office=office, quote=quote))
                if day:
                    starts.append((name, "任职时间", _day(day), quote))

    # Bare dates are safe only for a single unambiguous subject. Even a named
    # date must distinguish a new appointment from removal of an earlier post.
    unique_names = {f["name"] for f in facts}
    allow_bare = len(unique_names) == 1 and not re.search("等同志|、", title)
    if starts and allow_bare:
        # An unsupported second decision can leave just one parsed person.
        remaining = _compact(text).replace(facts[0]["name"] + "同志", "")
        allow_bare = "同志" not in remaining
    dates = {}
    for name, kind, day, quote in starts:
        if not name and not allow_bare:
            continue
        targets = [i for i, f in enumerate(facts)
                   if (not name or f["name"] == name) and not f["action"].startswith(("拟", "提名"))
                   and (kind == "免职时间") == (f["action"] in ("免去", "不再担任"))
                   and (kind != "晋升时间" or "晋升" in f["action"])]
        if len(targets) == 1:
            dates.setdefault(targets[0], {})[day] = quote
    for i, values in dates.items():
        if len(values) == 1 and None not in values:
            day, quote = next(iter(values.items()))
            facts[i].update(effective=day, effective_quote=quote)
    return facts


def personnel_summary(facts):
    return "\n".join(dict.fromkeys(s for fact in facts
                                   for s in (fact["quote"], fact.get("effective_quote")) if s))


def _industry_hit(pattern, line):
    for part in re.split(r"[，,；;。]", line):
        if _EXCLUDED.search(part) or _ADDRESS.search(part) or re.search(r"除.{0,30}(?:以外|之外|外$)", part):
            continue
        if hit := pattern.search(part):
            return hit[0]


def relevance(title, text, personnel=False):
    if personnel:
        return "人事任免", "人事事项单独核对，不参与行业排序"
    if hit := _industry_hit(DIRECT, title):
        return "直接相关", "标题明确涉及" + hit
    if OFF_TOPIC.search(title):
        return "泛政务参考", "文件针对其他领域，不能仅凭申报或公示归为行业重点"
    indirect = _industry_hit(INDIRECT, title)
    scanned = 0
    for line in sentences(text):
        if line.rstrip("：: ") in ("相关链接", "相关阅读", "友情链接", "相关政策", "推荐阅读"):
            break
        if _LINK.search(line) or re.match(r"^(?:根据|按照|依据|参照)《", line):
            continue
        if len(line) >= 5 and (hit := _industry_hit(DIRECT, line)):
            return "直接相关", "原文涉及" + hit
        if not indirect and scanned < 2500:
            indirect = _industry_hit(INDIRECT, line)
        scanned += len(line)
    if indirect:
        return "间接相关", "涉及" + indirect + "，具体适用范围需核对"
    return "泛政务参考", "未发现明确的农药化工行业依据"


def _document_number(title, text):
    # Prefer a labelled field. A parenthesized reference in the body is usually
    # the legal basis, not this document's own number.
    header = text[:1200]
    labelled = {_compact(m[0]) for label in _NUMBER_LABEL.finditer(header)
                if (m := DOC_NUMBER.match(header, label.end()))}
    if labelled:
        return next(iter(labelled)) if len(labelled) == 1 else None
    if _REFERENCE.search(title):
        return None
    header = re.sub(r"(公告|令)\s*\n\s*(?=第\d+号)", r"\1", header)
    for line in [title, *header.splitlines()]:
        if _REFERENCE.search(line) or _LINK.search(line):
            continue
        if not (number := DOC_NUMBER.search(line)):
            continue
        before, after = line[:number.start()].strip(), line[number.end():].strip()
        title_number = line == title and (not before or line[number.start()-1] in "（(》】 \t")
        agency_number = number[0].startswith(("公告", "令")) and before.endswith(("部", "局", "厅", "委", "院", "会", "政府"))
        if (not before and not after) or title_number or (agency_number and not after):
            return _compact(number[0])


def _policy_dates(title, text, info):
    draft = re.search(r"征求意见|草案|拟发布|拟实施", title)
    for key, regex in (("effective", _EFFECTIVE), ("deadline", _DEADLINE)):
        if key == "effective" and draft:
            continue
        dates = {}
        for line in sentences(text):
            if len(line) > 500 or _LINK.search(line):
                continue
            if key == "deadline" and re.search(r"已收到|已受理|已完成|累计|共收到", line):
                continue
            for match in regex.finditer(line):
                # A repeal clause after a comma often names the previous rule.
                context = line[:match.end()] + re.split("[，,]", line[match.end():], maxsplit=1)[0]
                if re.search(r"原申报|原截止|已于|原《|曾于|引用|原规定|原办法|已废止", context):
                    continue
                if key == "effective" and (re.search(r"拟[自于从]|计划[自于从]|预计|不再实施|征求意见稿|起(?:执行|施行|实施|生效)的", context)
                                           or DOC_NUMBER.search(context) or _REFERENCE.search(context)):
                    continue
                if day := _day(match[match.lastindex]):
                    dates.setdefault(day, line)
        if len(dates) == 1:
            info[key], info[key + "_quote"] = next(iter(dates.items()))


def document_facts(title, text, personnel=False):
    focus, reason = relevance(title, text, personnel)
    info = {"focus": focus, "focus_reason": reason}
    if number := _document_number(title, text):
        info["document_number"] = number
    if personnel:
        info["personnel_facts"] = personnel_facts(title, text)
    else:
        _policy_dates(title, text, info)
    return info
