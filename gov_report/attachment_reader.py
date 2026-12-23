"""On-demand, in-memory text previews. No crawler session, cache or external viewer."""

from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import time
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP, localcontext
from io import BytesIO
from urllib.parse import quote, unquote, urljoin, urlsplit
from xml.parsers import expat
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile


_MAX_BYTES = 16 * 1024 * 1024
_MAX_REDIRECTS = 3
_DOWNLOAD_SECONDS = 25
_PARSE_SECONDS = 15
_MAX_PAGES = 50
_MAX_CHARS = 120_000
_MAX_SHEETS = 10
_MAX_ROWS = 500
_MAX_COLUMNS = 40
_MAX_PARTS = 512
_MAX_EXPANDED = 40 * 1024 * 1024
_MAX_PART = 12 * 1024 * 1024
_UNSUPPORTED = "仅支持 PDF、DOCX 和 XLSX 附件预览，请打开原文查看。"
_BAD_URL = "仅允许预览公网政府网站（gov.cn）的 HTTP 或 HTTPS 附件。"
_TOO_LARGE = "附件超过 16 MB 预览上限，请打开原文查看。"
_UNSAFE_ARCHIVE = "文档压缩包异常或超过安全解压上限，请打开原文查看。"
_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*gov\.cn")
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]")


class _PreviewError(ValueError):
    """Messages safe to pass to the desktop UI."""


def _target(url: str) -> tuple[str, str, int, str]:
    if not isinstance(url, str) or not url or len(url) > 8192 or re.search(r"[\\\x00-\x1f\x7f]", url):
        raise _PreviewError(_BAD_URL)
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        port = {"http": 80, "https": 443}.get(parts.scheme)
        if (not port or len(host) > 253 or not _HOST.fullmatch(host)
                or parts.netloc.lower() not in (host, f"{host}:{port}")):
            raise _PreviewError(_BAD_URL)
        path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
        if parts.query:
            path += "?" + quote(parts.query, safe="/?%:@!$&'()*+,;=-._~")
        return parts.scheme, host, port, path
    except ValueError:
        raise _PreviewError(_BAD_URL) from None


def _timeout(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return min(remaining, 7.0)


def _connect(scheme: str, host: str, port: int, deadline: float) -> http.client.HTTPConnection:
    # Validate the complete answer, then connect to a numeric address without a second DNS lookup.
    _timeout(deadline)
    answers = socket.getaddrinfo(host + ".", port, type=socket.SOCK_STREAM)
    if not answers:
        raise OSError
    for family, _, _, _, address in answers:
        ip = ipaddress.ip_address(address[0])
        if (family not in (socket.AF_INET, socket.AF_INET6) or not ip.is_global
                or ip.is_multicast or ip.is_reserved or getattr(ip, "ipv4_mapped", None)):
            raise _PreviewError(_BAD_URL)

    context = ssl.create_default_context() if scheme == "https" else None
    for family, _, _, _, address in answers[:3]:
        conn = http.client.HTTPConnection(host, port, timeout=_timeout(deadline))
        try:
            conn.sock = socket.socket(family, socket.SOCK_STREAM)
            conn.sock.settimeout(_timeout(deadline))
            conn.sock.connect(address)
            if context:
                conn.sock.settimeout(_timeout(deadline))
                conn.sock = context.wrap_socket(conn.sock, server_hostname=host)
            conn.sock.settimeout(_timeout(deadline))
            return conn
        except OSError as exc:
            conn.close()
            if isinstance(exc, ssl.SSLError):
                raise
            last_error = exc
    raise last_error


def _read_body(response: http.client.HTTPResponse, deadline: float) -> bytes:
    if response.getheader("Content-Encoding", "identity").strip().lower() != "identity":
        raise _PreviewError("附件使用了不支持的传输压缩，请打开原文查看。")
    size = response.getheader("Content-Length")
    if size is not None:
        if not re.fullmatch(r"[0-9]{1,16}", size):
            raise _PreviewError("附件大小信息异常，请打开原文查看。")
        if int(size) > _MAX_BYTES:
            raise _PreviewError(_TOO_LARGE)
    data = bytearray()
    while True:
        _timeout(deadline)
        chunk = response.read1(min(65536, _MAX_BYTES + 1 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > _MAX_BYTES:
            raise _PreviewError(_TOO_LARGE)
    if size is not None and len(data) != int(size):
        raise _PreviewError("附件下载不完整，请稍后重试或打开原文。")
    return bytes(data)


def _download(url: str) -> tuple[bytes, str]:
    deadline = time.monotonic() + _DOWNLOAD_SECONDS
    for hop in range(_MAX_REDIRECTS + 1):
        scheme, host, port, path = _target(url)
        with closing(_connect(scheme, host, port, deadline)) as conn:
            conn.request("GET", path, headers={
                "Host": host, "Connection": "close", "Accept-Encoding": "identity",
                "User-Agent": "Mozilla/5.0 GovPolicyWeekly/1.0",
            })
            with conn.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if not location or hop == _MAX_REDIRECTS:
                        raise _PreviewError("附件跳转异常或次数过多，请打开原文查看。")
                    url = urljoin(url, location)
                    if scheme == "https" and urlsplit(url).scheme != "https":
                        raise _PreviewError("附件跳转到非 HTTPS 地址，已停止预览。")
                    continue
                if response.status != 200:
                    raise _PreviewError(f"网站未提供附件（HTTP {response.status}），请打开原文查看。")
                return _read_body(response, deadline), url
    raise _PreviewError("附件跳转次数过多，请打开原文查看。")


def _clean(text: str) -> str:
    return _CONTROLS.sub("", text).replace("\r\n", "\n").replace("\r", "\n")


def _check_time(deadline: float) -> None:
    if time.monotonic() >= deadline:
        raise _PreviewError("附件解析耗时过长，请打开原文查看。")


def _pdf(data: bytes, deadline: float) -> tuple[list[dict], str]:
    try:
        from pypdf import PdfReader, apply_configuration
        from pypdf.errors import ParseError, PdfReadError
    except ImportError:
        raise _PreviewError("缺少支持安全解析的 PDF 组件，请更新软件或打开原文查看。") from None

    pages = []
    remaining = _MAX_CHARS
    skipped = 0
    failed = []
    notes = []

    def check_operand(*args):
        _check_time(deadline)

    # Context-local limits: do not change pypdf settings for simultaneous report jobs.
    with apply_configuration(
        jbig2dec_binary=None, maximum_declared_stream_length=_MAX_BYTES,
        zlib_maximum_output_length=4_000_000, lzw_maximum_output_length=4_000_000,
        run_length_maximum_output_length=4_000_000, array_based_stream_maximum_output_length=4_000_000,
        stream_decoding_work_maximum_length=12_000_000, stream_parsing_work_maximum_count=250_000,
        page_tree_maximum_entries=5_000, xform_maximum_invocations_per_extraction=500,
    ):
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise _PreviewError("PDF 已加密，无法预览，请打开原文查看。")
        count = len(reader.pages)
        for index in range(min(count, _MAX_PAGES)):
            _check_time(deadline)
            try:
                text = reader.pages[index].extract_text(visitor_operand_before=check_operand)
                text = _clean(text or "").strip()
            except _PreviewError:
                raise
            except (PdfReadError, ParseError, ValueError, KeyError, TypeError, IndexError):
                failed.append(str(index + 1))
                continue
            if not text:
                skipped += 1
                continue
            pages.append({"label": f"第 {index + 1} 页", "text": text[:remaining]})
            remaining -= len(text)
            if remaining <= 0:
                if remaining < 0 or index + 1 < count:
                    notes.append("已达到文字预览上限，请打开原文查看完整内容。")
                break
        else:
            if count > _MAX_PAGES:
                notes.append(f"共 {count} 页，仅预览前 {_MAX_PAGES} 页，请打开原文查看完整内容。")
    if failed:
        notes.append(f"第 {'、'.join(failed)} 页解析失败，请打开原文核对。")
    if not pages:
        if failed:
            raise _PreviewError("PDF 预览范围内的页面无法解析，请打开原文查看。")
        raise _PreviewError("PDF 预览范围内未提取到文字，可能是扫描件或图片，请打开原文查看。")
    if skipped:
        notes.append(f"有 {skipped} 页未提取到文字，可能为空白页或扫描件，请打开原文核对。")
    return pages, " ".join(notes)


def _word_hidden(properties) -> bool | None:
    if properties is not None:
        if properties.webHidden is not None and properties.webHidden.val:
            return True
        if properties.vanish is not None:
            return properties.vanish.val
    return None


def _word_styles(xml: bytes | None, deadline: float) -> tuple[dict, dict]:
    from docx.oxml import parse_xml
    from docx.oxml.ns import qn

    defaults, hidden = {}, {}
    if not xml:
        return defaults, hidden
    styles = parse_xml(xml)
    properties = styles.find("/".join(map(qn, ("w:docDefaults", "w:rPrDefault", "w:rPr"))))
    defaults["hidden"] = _word_hidden(properties)
    bases = {}
    for style in styles.iter(qn("w:style")):
        _check_time(deadline)
        if style.default:
            defaults[style.get(qn("w:type"))] = style.styleId
        bases[style.styleId] = style.basedOn_val
        flag = _word_hidden(style.rPr)
        if flag is not None:
            hidden[style.styleId] = flag
    # Resolve each inheritance chain once without recursively following cyclic styles.
    for key in bases:
        if key in hidden:
            continue
        chain = set()
        while key in bases and key not in hidden:
            _check_time(deadline)
            if key in chain:
                raise _PreviewError(_UNSAFE_ARCHIVE)
            chain.add(key)
            key = bases[key]
        hidden.update(dict.fromkeys(chain, hidden.get(key)))
    return defaults, hidden


def _docx(document: bytes, deadline: float, styles: bytes | None = None) -> tuple[list[dict], str]:
    from docx.oxml import parse_xml
    from docx.oxml.ns import qn

    # Only use checked XML in memory. Do not follow linked parts or expand merged grids.
    body = parse_xml(document).body
    defaults, hidden = _word_styles(styles, deadline)
    omitted = False
    paragraphs = []
    last_cell = None
    remaining = _MAX_CHARS
    note = ""
    for paragraph in body.iter(qn("w:p")):
        _check_time(deadline)
        paragraph_hidden = hidden.get(paragraph.style or defaults.get("paragraph"))
        runs = []
        for run in paragraph.xpath("w:r | w:hyperlink/w:r"):
            _check_time(deadline)
            hide = _word_hidden(run.rPr)
            if hide is None:
                hide = hidden.get(run.style or defaults.get("character"))
            if hide is None:
                hide = paragraph_hidden if paragraph_hidden is not None else defaults.get("hidden")
            if hide:
                omitted = True
            else:
                runs.append(run.text or "")
        text = _clean("".join(runs)).strip()
        parent = paragraph.getparent()
        cell = parent if parent.tag == qn("w:tc") else None
        if not text and cell is None:
            continue
        separator = "\n" if paragraphs else ""
        if cell is not None and last_cell is not None and cell.getparent() is last_cell.getparent():
            separator = " " if cell is last_cell else "\t"
        last_cell = cell
        chunk = separator + text
        paragraphs.append(chunk[:remaining])
        if len(chunk) > remaining:
            note = "已达到文字预览上限，请打开原文查看完整内容。"
            break
        remaining -= len(chunk)
    text = "".join(paragraphs).strip()
    if not text:
        raise _PreviewError("Word 正文未提取到可见文字，可能仅含图片或隐藏文字，请打开原文查看。")
    if omitted:
        note += "已略过隐藏文字。"
    pages = []
    while text:
        end = len(text)
        if end > 5000:
            end = text.rfind("\n", 2500, 5001)
            if end < 0:
                end = 5000
        pages.append({"label": f"正文 {len(pages) + 1}", "text": text[:end]})
        text = text[end:].lstrip("\n")
    return pages, note


def _hidden_axes(xml: bytes, deadline: float) -> tuple[set[int], set[int]]:
    from openpyxl.xml.constants import SHEET_MAIN_NS

    # Read-only worksheets omit dimension metadata. Scan only the already checked part.
    rows, columns = set(), set()
    row_number = 0
    default_hidden = "0"
    sheet_format, row_tag, col_tag = (SHEET_MAIN_NS + "}" + name for name in ("sheetFormatPr", "row", "col"))

    def start(tag, attrs):
        nonlocal row_number, default_hidden
        if tag == sheet_format:
            default_hidden = attrs.get("zeroHeight", "0")
        elif tag == row_tag:
            _check_time(deadline)
            row_number = int(attrs.get("r", row_number + 1))
            hidden = attrs.get("hidden", default_hidden) in ("1", "true") or float(attrs.get("ht", 1)) == 0
            if 1 <= row_number <= _MAX_ROWS and hidden:
                rows.add(row_number)
        elif tag == col_tag:
            _check_time(deadline)
            if attrs.get("hidden") in ("1", "true") or float(attrs.get("width", 1)) == 0:
                first = max(1, int(attrs["min"]))
                last = min(_MAX_COLUMNS, int(attrs["max"]))
                columns.update(range(first, last + 1))

    parser = expat.ParserCreate(namespace_separator="}")
    parser.StartElementHandler = start
    parser.Parse(xml, True)
    return rows, columns


def _xlsx_value(value, number_format: str) -> tuple[str, bool]:
    if type(value) not in (int, float) or number_format == "General":
        return _clean(str(value)), False
    # Only translate bounded, unambiguous formats. Never pass workbook format strings to format().
    match = re.fullmatch(r"(0{1,32}|#,##0)(?:\.(0{1,15}))?(%?)", number_format)
    if not match:
        return str(value), True
    integer, fraction, percent = match.groups()
    decimal_places = len(fraction or "")
    grouping = "," if integer == "#,##0" else ""
    with localcontext() as context:
        context.rounding = ROUND_HALF_UP
        text = format(Decimal(str(value)), f"{grouping}.{decimal_places}{percent or 'f'}")
    if not grouping:
        width = len(integer) + int(text.startswith("-")) + int(bool(percent))
        if decimal_places:
            width += decimal_places + 1
        text = text.zfill(width)
    return text, False


def _xlsx(parts: dict[str, bytes], deadline: float) -> tuple[list[dict], str]:
    from openpyxl import load_workbook

    # openpyxl reopens the archive. Expose only already checked XML, without a second decompression.
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_STORED) as checked:
        for path, content in parts.items():
            checked.writestr(path, content)
    pages = []
    remaining = _MAX_CHARS
    text_limited = hidden = raw = False
    note = "仅显示可见工作表的单元格值，公式仅读取已保存的计算结果。"
    with closing(load_workbook(stream, read_only=True, data_only=True, keep_links=False)) as book:
        sheets = [sheet for sheet in book.worksheets if sheet.sheet_state == "visible"]
        limited = len(sheets) > _MAX_SHEETS
        for sheet in sheets[:_MAX_SHEETS]:
            if text_limited:
                break
            _check_time(deadline)
            limited |= (sheet.max_column or 0) > _MAX_COLUMNS or (sheet.max_row or 0) > _MAX_ROWS
            hidden_rows, hidden_columns = _hidden_axes(parts[sheet._worksheet_path], deadline)
            hidden |= bool(hidden_rows or hidden_columns)
            lines = []
            rows = sheet.iter_rows(max_row=_MAX_ROWS, max_col=_MAX_COLUMNS)
            for number, row in enumerate(rows, 1):
                _check_time(deadline)
                if number in hidden_rows:
                    continue
                values = []
                row_raw = False
                for column, cell in enumerate(row, 1):
                    if column in hidden_columns:
                        continue
                    if cell.value is None:
                        values.append("")
                        continue
                    number_format = cell.number_format
                    if number_format == ";;;":
                        hidden = True
                        values.append("")
                        continue
                    text, unformatted = _xlsx_value(cell.value, number_format)
                    if len(text) > remaining:
                        text_limited = True
                        break
                    values.append(text)
                    row_raw |= unformatted
                if text_limited:
                    break
                line = "\t".join(values).rstrip()
                if not line:
                    continue
                # An incomplete amount or identifier can look like a different, valid value.
                cost = len(line) + int(bool(lines))
                if cost > remaining:
                    text_limited = True
                    break
                lines.append(line)
                remaining -= cost
                raw |= row_raw
            if lines:
                pages.append({"label": _clean(sheet.title)[:80], "text": "\n".join(lines)})
    if not pages:
        if text_limited:
            raise _PreviewError("表格首个非空行超过文字预览上限，无法显示完整行，请打开原文查看。")
        raise _PreviewError("表格预览范围内没有可读取的单元格值，请打开原文查看。")
    if hidden:
        note += "已略过隐藏行、列或单元格。"
    if raw:
        note += "不支持的数字格式仅展示原始值，请打开原文核对。"
    if text_limited:
        note += "已达到文字预览上限，仅显示完整行，请打开原文查看完整内容。"
    if limited:
        note += f"已限制预览范围（最多 {_MAX_SHEETS} 张表、每表 {_MAX_ROWS} 行、{_MAX_COLUMNS} 列），请打开原文核对。"
    return pages, note


def _read_package(archive: ZipFile, deadline: float) -> tuple[str, dict[str, bytes]]:
    entries = archive.infolist()
    if len(entries) > _MAX_PARTS or sum(e.file_size for e in entries) > _MAX_EXPANDED:
        raise _PreviewError(_UNSAFE_ARCHIVE)
    seen = set()
    for entry in entries:
        path = entry.filename.casefold()
        if (path in seen or path.startswith("/") or ".." in path.split("/") or "\\" in path
                or ":" in path or entry.orig_filename != entry.filename or entry.flag_bits & 1
                or entry.compress_type not in (ZIP_DEFLATED, ZIP_STORED)
                or entry.file_size > _MAX_PART or entry.file_size > 200 * entry.compress_size):
            raise _PreviewError(_UNSAFE_ARCHIVE)
        if path.endswith("vbaproject.bin"):
            raise _PreviewError(_UNSUPPORTED)
        seen.add(path)
    if "[content_types].xml" not in seen:
        raise _PreviewError(_UNSUPPORTED)

    # Check XML before the Office libraries build their trees, including UTF-16 documents.
    elements = 0
    main_types = {}
    parts = {}

    def start(tag, attrs):
        nonlocal elements
        elements += 1
        if elements > 350_000:
            raise _PreviewError(_UNSAFE_ARCHIVE)
        if entry.filename == "[Content_Types].xml" and tag.split(":")[-1] == "Override":
            main_types[attrs.get("PartName")] = attrs.get("ContentType")

    def reject_doctype(*args):
        raise _PreviewError(_UNSAFE_ARCHIVE)

    for entry in entries:
        _check_time(deadline)
        if entry.filename.lower().endswith((".xml", ".rels")):
            parser = expat.ParserCreate()
            parser.StartElementHandler = start
            parser.StartDoctypeDeclHandler = reject_doctype
            with archive.open(entry) as stream:
                content = stream.read(entry.file_size + 1)
            if len(content) != entry.file_size:
                raise _PreviewError(_UNSAFE_ARCHIVE)
            parser.Parse(content, True)
            parts[entry.filename] = content
    for kind, path, content in (
        ("DOCX", "word/document.xml", "wordprocessingml.document"),
        ("XLSX", "xl/workbook.xml", "spreadsheetml.sheet"),
    ):
        mime = f"application/vnd.openxmlformats-officedocument.{content}.main+xml"
        if path in parts and main_types.get("/" + path) == mime:
            return kind, parts
    raise _PreviewError(_UNSUPPORTED)


def preview_attachment(url: str, name: str = "") -> dict:
    """Fetch only on explicit invocation. Return plain text; never open links or write a file."""
    try:
        data, final_url = _download(url)
    except _PreviewError:
        raise
    except TimeoutError:
        raise ValueError("附件下载超时，请稍后重试或打开原文。") from None
    except ssl.SSLError:
        raise ValueError("无法验证政府网站的安全连接，已停止预览。") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise ValueError("无法下载附件，请检查网络或打开原文查看。") from None

    deadline = time.monotonic() + _PARSE_SECONDS
    try:
        if data.startswith(b"%PDF-"):
            kind = "PDF"
            pages, note = _pdf(data, deadline)
        elif data.startswith(b"PK\x03\x04"):
            with ZipFile(BytesIO(data)) as archive:
                kind, parts = _read_package(archive, deadline)
            if kind == "DOCX":
                pages, note = _docx(parts["word/document.xml"], deadline, parts.get("word/styles.xml"))
            else:
                pages, note = _xlsx(parts, deadline)
        else:
            raise _PreviewError(_UNSUPPORTED)
        _check_time(deadline)
    except _PreviewError:
        raise
    except ImportError:
        raise ValueError("缺少文档预览组件，请更新软件或打开原文查看。") from None
    except Exception:
        raise ValueError("附件可能已损坏、已加密或结构过于复杂，请打开原文查看。") from None

    title = name.strip() or unquote(urlsplit(final_url).path.rsplit("/", 1)[-1])
    title = " ".join(_clean(title).split())[:200] or f"{kind} 附件"
    return {"name": title, "kind": kind, "pages": pages, "note": note}
