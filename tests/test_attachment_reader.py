import socket
import ssl
import unittest
from io import BytesIO
from unittest.mock import Mock, call, patch
from urllib.parse import urlunsplit
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from openpyxl import Workbook, load_workbook
from pypdf import PageObject, PdfWriter
from pypdf.errors import PdfReadError
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from gov_report import attachment_reader as reader


URL = "https://example.gov.cn/attachmentController/download.do?id=1"


def pdf_bytes(*pages):
    stream = BytesIO()
    pdf = Canvas(stream)
    for text in pages:
        if text:
            pdf.drawString(30, 60, text)
        pdf.showPage()
    pdf.save()
    return stream.getvalue()


def save_bytes(document):
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


def package(parts):
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        for path, content in parts.items():
            # Windows normalizes backslashes in ZipInfo.__init__. Preserve the
            # original member name so every platform reads the same fixture.
            entry = ZipInfo()
            entry.filename = path
            archive.writestr(entry, content, compress_type=ZIP_DEFLATED)
    return stream.getvalue()


def answer(ip="8.8.8.8", port=443):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    return family, socket.SOCK_STREAM, 6, "", (ip, port)


class AttachmentReaderTests(unittest.TestCase):
    def setUp(self):
        # Drive http.client with in-memory responses. Neither DNS nor a socket can reach the network.
        self.dns = self.mock(reader.socket, "getaddrinfo", return_value=[answer()])
        self.connections = []
        self.socket = self.mock(reader.socket, "socket", side_effect=self.connections)
        self.tls = self.mock(reader.ssl, "create_default_context").return_value
        self.tls.wrap_socket.side_effect = lambda sock, server_hostname: sock

    def mock(self, obj, attribute, **kwargs):
        p = patch.object(obj, attribute, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def response(self, body=b"", status=200, headers=""):
        sock = Mock()
        head = f"HTTP/1.1 {status} Test\r\n{headers}\r\n"
        sock.makefile.return_value = BytesIO(head.encode("ascii") + body)
        self.connections.append(sock)
        return sock

    def preview(self, data, name=""):
        self.response(data)
        return reader.preview_attachment(URL, name)

    def test_rejects_non_government_or_ambiguous_urls_before_dns(self):
        for url in (
            "", "file:///tmp/secret.pdf", "/tmp/policy.pdf", r"C:\policy.pdf",
            "//example.gov.cn/file.pdf", "ftp://www.gov.cn/test", "https://localhost/",
            "https://127.0.0.1/", "http://[::1]/", "https://notgov.cn/file.pdf",
            "https://gov.cn.attacker.invalid/", "https://bad.gov.cn@other.invalid/",
            urlunsplit(("https", "user:password@example.gov.cn", "/", "", "")), "https://example.gov.cn:8443/",
            "https://example.gov.cn:80/", "https://x..gov.cn/", "http://[bad/",
            "https://x.gov.cn\r\nHost: other.invalid/", "https://x\\@example.gov.cn/",
        ):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "政府网站"):
                reader.preview_attachment(url)
        self.dns.assert_not_called()
        self.socket.assert_not_called()

    def test_rejects_mixed_private_or_special_dns_before_connecting(self):
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "100.64.0.1", "0.0.0.0",
                   "224.0.0.1", "::1", "fc00::1", "::ffff:127.0.0.1", "ff02::1"):
            self.dns.return_value = [answer(), answer(ip)]
            with self.subTest(ip=ip), self.assertRaisesRegex(ValueError, "公网"):
                reader.preview_attachment(URL)
        self.socket.assert_not_called()

    def test_pins_dns_uses_original_sni_and_quotes_path(self):
        sock = self.response(pdf_bytes("test"))
        preview = reader.preview_attachment("https://www.gov.cn/政策%20通知.pdf?q=一#ignored")
        self.dns.assert_called_once_with("www.gov.cn.", 443, type=socket.SOCK_STREAM)
        sock.connect.assert_called_once_with(("8.8.8.8", 443))
        self.assertGreater(sock.settimeout.call_args.args[0], 0)
        self.tls.wrap_socket.assert_called_once_with(sock, server_hostname="www.gov.cn")
        headers = sock.sendall.call_args.args[0]
        self.assertIn(b"Host: www.gov.cn\r\n", headers)
        self.assertIn(b"GET /%E6%94%BF%E7%AD%96%20%E9%80%9A%E7%9F%A5.pdf?q=%E4%B8%80 HTTP", headers)
        self.assertNotIn(b"ignored", headers)
        self.assertNotIn(b"Cookie:", headers)
        self.assertEqual(preview["name"], "政策 通知.pdf")
        sock.close.assert_called()

    def test_redirects_checked_before_following_and_dns_checked_again(self):
        self.response(status=302, headers="Location: //example.invalid/doc.pdf\r\n")
        with self.assertRaisesRegex(ValueError, "政府网站"):
            reader.preview_attachment(URL)
        self.assertEqual(self.dns.call_count, 1)
        self.response(status=307, headers="Location: /file.pdf\r\n")
        self.dns.side_effect = [[answer()], [answer("192.168.0.1")]]
        with self.assertRaisesRegex(ValueError, "公网"):
            reader.preview_attachment(URL)
        self.assertEqual(self.socket.call_count, 2)

    def test_http_and_relative_and_cross_government_redirects(self):
        self.dns.side_effect = [[answer(port=80)], [answer()], [answer()]]
        self.response(status=301, headers="Location: https://cdn.gov.cn/sub/file\r\n")
        self.response(status=308, headers="Location: ../result.pdf\r\n")
        self.response(pdf_bytes("result"))
        result = reader.preview_attachment("http://gov.cn/notice")
        self.assertEqual(result["name"], "result.pdf")
        self.assertEqual(self.dns.call_args_list, [
            call("gov.cn.", 80, type=socket.SOCK_STREAM),
            call("cdn.gov.cn.", 443, type=socket.SOCK_STREAM),
            call("cdn.gov.cn.", 443, type=socket.SOCK_STREAM),
        ])

    def test_rejects_downgrade_and_redirect_loop(self):
        self.response(status=302, headers="Location: http://other.gov.cn/file.pdf\r\n")
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            reader.preview_attachment(URL)
        for _ in range(reader._MAX_REDIRECTS + 1):
            self.response(status=302, headers="Location: /loop\r\n")
        with self.assertRaisesRegex(ValueError, "跳转"):
            reader.preview_attachment(URL)

    def test_checks_headers_and_enforces_stream_limit(self):
        with patch.object(reader, "_MAX_BYTES", 20):
            for headers, body, error in (
                ("Content-Length: 21\r\n", b"", "上限"),
                ("", b"a" * 21, "上限"),
                ("Content-Length: 10\r\n", b"a", "不完整"),
                ("Content-Length: -1\r\n", b"", "大小信息"),
                ("Content-Encoding: gzip\r\n", b"", "压缩"),
                ("Transfer-Encoding: chunked\r\n", b"15\r\n" + b"x" * 21 + b"\r\n0\r\n\r\n", "上限"),
            ):
                self.response(body, headers=headers)
                with self.subTest(headers=headers), self.assertRaisesRegex(ValueError, error):
                    reader.preview_attachment(URL)

    def test_friendly_network_errors(self):
        self.response(status=403)
        with self.assertRaisesRegex(ValueError, "403"):
            reader.preview_attachment(URL)
        for exc, error in ((TimeoutError(), "超时"), (ssl.SSLError(), "安全连接"), (OSError(), "网络")):
            self.dns.side_effect = exc
            with self.assertRaisesRegex(ValueError, error):
                reader.preview_attachment(URL)

    def test_expired_download_budget_stops_before_dns(self):
        with patch.object(reader, "_DOWNLOAD_SECONDS", 0), self.assertRaisesRegex(ValueError, "超时"):
            reader.preview_attachment(URL)
        self.dns.assert_not_called()

    def test_pdf_text_and_mixed_scans_keep_original_page_numbers(self):
        result = self.preview(pdf_bytes("First page", "", "Last page"), "  政策清单  ")
        self.assertEqual(set(result), {"name", "kind", "pages", "note"})
        self.assertEqual((result["name"], result["kind"]), ("政策清单", "PDF"))
        self.assertEqual(result["pages"], [
            {"label": "第 1 页", "text": "First page"},
            {"label": "第 3 页", "text": "Last page"},
        ])
        self.assertIn("扫描件", result["note"])

    def test_pdf_chinese_policy_title(self):
        buf = BytesIO()
        canvas = Canvas(buf)
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        canvas.setFont("STSong-Light", 12)
        title = "关于公布第一批政策清单的通知（2026年）"
        canvas.drawString(36, 600, title)
        canvas.save()
        self.assertEqual(self.preview(buf.getvalue())["pages"][0]["text"], title)

    def test_pdf_decoder_failure_preserves_readable_pages(self):
        data = pdf_bytes("a", "b", "c")
        with patch.object(PageObject, "extract_text", side_effect=["开头", PdfReadError(), "末尾"]):
            result = self.preview(data)
        self.assertEqual([p["text"] for p in result["pages"]], ["开头", "末尾"])
        self.assertIn("第 2 页解析失败", result["note"])

    def test_pdf_limits_mark_partial_text(self):
        data = pdf_bytes("abc", "def", "ghi")
        with patch.object(reader, "_MAX_PAGES", 2):
            result = self.preview(data)
        self.assertEqual(len(result["pages"]), 2)
        self.assertIn("前 2 页", result["note"])
        with patch.object(reader, "_MAX_CHARS", 4):
            result = self.preview(data)
        self.assertEqual([page["text"] for page in result["pages"]], ["abc", "d"])
        self.assertIn("上限", result["note"])

    def test_blank_and_encrypted_pdf_suggest_opening_original(self):
        with self.assertRaisesRegex(ValueError, "扫描件.*打开原文"):
            self.preview(pdf_bytes(""))
        pdf = PdfWriter()
        pdf.add_blank_page(100, 100)
        pdf.encrypt("test")
        buf = BytesIO()
        pdf.write(buf)
        with self.assertRaisesRegex(ValueError, "加密.*打开原文"):
            self.preview(buf.getvalue())

    def test_missing_pdf_library_and_parse_timeout(self):
        data = pdf_bytes("test")
        with patch.dict("sys.modules", {"pypdf": None}), self.assertRaisesRegex(ValueError, "PDF 组件"):
            self.preview(data)
        with patch.object(reader, "_PARSE_SECONDS", 0), self.assertRaisesRegex(ValueError, "耗时过长"):
            self.preview(data)

    def test_docx_body_tables_and_paragraph_order(self):
        doc = Document()
        doc.add_paragraph("政策说明").add_run("（附件）")
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "申报单位"
        table.cell(0, 1).text = "第一批"
        doc.add_paragraph("正文结束")
        data = save_bytes(doc)
        result = self.preview(data, "正文.pdf")
        self.assertEqual(result["kind"], "DOCX")
        self.assertEqual(result["pages"][0]["text"], "政策说明（附件）\n申报单位\t第一批\n正文结束")
        with patch.object(reader, "_MAX_CHARS", 10):
            result = self.preview(data)
        self.assertLessEqual(sum(len(p["text"]) for p in result["pages"]), 10)
        self.assertIn("上限", result["note"])

    def test_long_docx_is_split_without_losing_text(self):
        doc = Document()
        text = "通知" * 5300 + "尾"
        doc.add_paragraph(text)
        pages = self.preview(save_bytes(doc))["pages"]
        self.assertTrue(all(len(p["text"]) <= 5000 for p in pages))
        self.assertEqual("".join(p["text"] for p in pages), text)

    def test_docx_omits_hidden_runs_and_inherited_styles(self):
        doc = Document()
        hidden = doc.styles.add_style("Hidden note", WD_STYLE_TYPE.CHARACTER)
        hidden.font.hidden = True
        inherited = doc.styles.add_style("Inherited note", WD_STYLE_TYPE.CHARACTER)
        inherited.base_style = hidden
        paragraph = doc.add_paragraph("公开")
        paragraph.add_run("隐藏备注").font.hidden = True
        paragraph.add_run("样式隐藏", style=inherited)
        paragraph.add_run("正文", style=hidden).font.hidden = False
        private = doc.styles.add_style("Hidden paragraph", WD_STYLE_TYPE.PARAGRAPH)
        private.font.hidden = True
        doc.add_paragraph("隐藏段落", style=private)
        cell = doc.add_table(rows=1, cols=1).cell(0, 0)
        cell.text = "表格"
        cell.paragraphs[0].add_run("隐藏注释").font.hidden = True
        expected = "公开正文\n表格"
        with patch.object(reader, "_MAX_CHARS", len(expected)):
            result = self.preview(save_bytes(doc))
        self.assertEqual(result["pages"][0]["text"], expected)
        self.assertIn("隐藏", result["note"])
        self.assertNotIn("上限", result["note"])

    def test_docx_hidden_only_is_not_a_readable_document(self):
        doc = Document()
        doc.add_paragraph().add_run("隐藏备注").font.hidden = True
        with self.assertRaisesRegex(ValueError, "打开原文"):
            self.preview(save_bytes(doc))

    def test_xlsx_visible_sheets_values_only_no_formula_evaluation(self):
        book = Workbook()
        book.active.title = "清单"
        book.active.append(["单位", "金额", None, "审核", "=1+3"])
        book.active.append(["示例", 0, None, False])
        book.create_sheet("隐藏").sheet_state = "hidden"
        book["隐藏"]["A1"] = "不应显示"
        book.create_sheet("日期").append(["截止日"])
        data = save_bytes(book)
        result = self.preview(data)
        self.assertEqual(result["kind"], "XLSX")
        self.assertEqual(result["pages"], [
            {"label": "清单", "text": "单位\t金额\t\t审核\n示例\t0\t\tFalse"},
            {"label": "日期", "text": "截止日"},
        ])
        self.assertIn("公式", result["note"])
        with (patch.object(reader, "_MAX_ROWS", 1), patch.object(reader, "_MAX_COLUMNS", 2),
              patch.object(reader, "_MAX_SHEETS", 1)):
            result = self.preview(data)
        self.assertEqual(result["pages"], [{"label": "清单", "text": "单位\t金额"}])
        self.assertIn("限制", result["note"])

    def test_xlsx_parser_receives_only_checked_uncompressed_xml(self):
        book = Workbook()
        book.active.append(["名单"])
        stream = BytesIO(save_bytes(book))
        with ZipFile(stream, "a") as archive:
            archive.writestr("xl/media/unused.bin", b"extra")
        with patch("openpyxl.load_workbook", wraps=load_workbook) as load:
            self.assertEqual(self.preview(stream.getvalue())["pages"][0]["text"], "名单")
        with ZipFile(load.call_args.args[0]) as checked:
            self.assertNotIn("xl/media/unused.bin", checked.namelist())
            self.assertTrue(all(entry.compress_type == ZIP_STORED for entry in checked.infolist()))

    def test_xlsx_excludes_hidden_rows_and_grouped_columns_per_sheet(self):
        book = Workbook()
        book.active.sheet_state = "hidden"
        sheet = book.create_sheet("名单")
        sheet.append(["单位", "隐藏列一", "隐藏列二", "金额"])
        sheet.append(["示例", 1, 2, 500])
        sheet["A5"] = "隐藏行"
        sheet.row_dimensions[5].hidden = True
        sheet.column_dimensions.group("B", "C", hidden=True)
        book.create_sheet("另一表").append(["甲", "乙", "丙"])
        result = self.preview(save_bytes(book))
        self.assertEqual(result["pages"], [
            {"label": "名单", "text": "单位\t金额\n示例\t500"},
            {"label": "另一表", "text": "甲\t乙\t丙"},
        ])
        self.assertIn("隐藏", result["note"])

    def test_xlsx_displays_common_formats_and_marks_unsupported_raw_values(self):
        book = Workbook()
        sheet = book.active
        sheet.append([0.15, 42, -0.12345, 1234.125, 0, True])
        for cell, fmt in zip(sheet[1], ("0%", "000000", "0.00%", "#,##0.00", "0.00", "0%")):
            cell.number_format = fmt
        result = self.preview(save_bytes(book))
        self.assertEqual(result["pages"][0]["text"], "15%\t000042\t-12.35%\t1,234.13\t0.00\tTrue")
        self.assertNotIn("原始值", result["note"])
        sheet["A2"] = 2026
        sheet["A2"].number_format = '0"万元"'
        result = self.preview(save_bytes(book))
        self.assertEqual(result["pages"][0]["text"].splitlines()[-1], "2026")
        self.assertIn("仅展示原始值", result["note"])

    def test_xlsx_hidden_values_consume_no_text_budget_or_raw_warning(self):
        book = Workbook()
        sheet = book.active
        sheet.append(["隐藏内容", 123456, "内部备注", "单位"])
        sheet.append(["隐藏内容", "内部内容", "内部备注", "示例"])
        sheet.append(["隐藏内容", None, None, "整行隐藏"])
        sheet.row_dimensions[3].hidden = True
        sheet.column_dimensions["A"].hidden = True
        sheet.column_dimensions["C"].hidden = True
        sheet["B1"].number_format = sheet["B2"].number_format = ";;;"
        expected = "\t单位\n\t示例"
        with patch.object(reader, "_MAX_CHARS", len(expected)):
            result = self.preview(save_bytes(book))
        self.assertEqual(result["pages"][0]["text"], expected)
        self.assertIn("隐藏", result["note"])
        self.assertNotIn("原始值", result["note"])
        self.assertNotIn("上限", result["note"])
        sheet.column_dimensions["D"].hidden = True
        with self.assertRaisesRegex(ValueError, "打开原文"):
            self.preview(save_bytes(book))

    def test_xlsx_character_limit_omits_whole_row_and_stops_following_sheets(self):
        book = Workbook()
        sheet = book.active
        sheet.append(["完整行"])
        sheet.append(["补助金额", 1234567])
        book.create_sheet("后续").append(["下一表"])
        data = save_bytes(book)
        with patch.object(reader, "_MAX_CHARS", len("完整行\n补助金额\t123")):
            result = self.preview(data)
        self.assertEqual(result["pages"], [{"label": "Sheet", "text": "完整行"}])
        self.assertIn("文字预览上限", result["note"])
        self.assertNotIn("500 行", result["note"])
        with patch.object(reader, "_MAX_CHARS", 2), self.assertRaisesRegex(ValueError, "文字预览上限.*打开原文"):
            self.preview(data)
        with patch.object(reader, "_MAX_CHARS", len("完整行\n补助金额\t1234567下一表")):
            result = self.preview(data)
        self.assertEqual(len(result["pages"]), 2)
        self.assertNotIn("上限", result["note"])

    def test_unsupported_corrupt_and_empty_files_dont_leak_parser_errors(self):
        for data in (b"", b"<html>not a PDF</html>", b"%PDF-1.4\n", b"PK\x03\x04",
                     package({"notes.txt": "text"}), save_bytes(Document()), save_bytes(Workbook())):
            with self.subTest(prefix=data[:10]), self.assertRaisesRegex(ValueError, "打开原文"):
                self.preview(data, "文件.pdf")

    def test_rejects_unsafe_packages_before_parsing(self):
        with ZipFile(BytesIO(package({"xl\\bad": "unsafe"}))) as archive:
            self.assertEqual(archive.infolist()[0].orig_filename, "xl\\bad")
        for parts in (
            {"../outside": "unsafe"}, {"/unsafe": "text"}, {"xl\\bad": "unsafe"},
            {"xl/file": "text", "XL/FILE": "duplicate"}, {"large": "x" * 500_000},
            {"[Content_Types].xml": "<Types/>", "word/document.xml": "<!DOCTYPE x><x/>".encode("utf-16")},
        ):
            with self.subTest(names=list(parts)), self.assertRaisesRegex(ValueError, "安全解压"):
                self.preview(package(parts))
        with self.assertRaisesRegex(ValueError, "打开原文"):
            self.preview(package({"xl/vbaProject.bin": b"macro"}))

    def test_archive_size_and_entry_budgets(self):
        data = save_bytes(Document())
        for field in ("_MAX_PARTS", "_MAX_EXPANDED", "_MAX_PART"):
            with (self.subTest(field=field), patch.object(reader, field, 2),
                  self.assertRaisesRegex(ValueError, "安全解压")):
                self.preview(data)


if __name__ == "__main__":
    unittest.main()
