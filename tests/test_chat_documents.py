import io
import unittest
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException

import attachments
from chat_documents import OFFICE


def zipped(entries):
    stream = io.BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return stream.getvalue()


def office(ext, entries):
    main, mime = OFFICE[ext]
    manifest = (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        f'<Override PartName="/{main}" ContentType="{mime}"/></Types>'
    )
    return zipped({main: "<root/>", "[Content_Types].xml": manifest, **entries})


def preview(name, content):
    return attachments.describe({"name": name, "content": content, "media_type": None})


class DocumentsTest(unittest.TestCase):
    def test_text_formats_and_limit(self):
        for name, data in (("x.txt", b"hello"), ("x.md", b"# hello"),
                           ("x.csv", b"hello,world"), ("x.json", b'{"hello":1}'),
                           ("x.html", b"<p>hello</p><script>hidden</script>")):
            with self.subTest(name=name):
                result = preview(name, data)
                self.assertIn("hello", result)
                self.assertNotIn("hidden", result)
        result = preview("x.md", ("é" * 13000).encode())
        self.assertEqual(len(result), 12000)
        self.assertIn("recortada", result)
        self.assertIn("Sin texto", preview("empty.txt", b""))

    def test_mime_checks(self):
        for name, data in (("x.json", b"{"), ("x.pdf", b"pdf"),
                           ("x.pptx", office(".docx", {})), ("x.md", b"\xff"),
                           ("x.txt", b"a\x00"), ("x.png", b"fake")):
            with self.subTest(name=name), self.assertRaises(HTTPException) as error:
                attachments.media_type(name, data)
            self.assertEqual(error.exception.status_code, 415)
        self.assertEqual(attachments.media_type("x.png", b"\x89PNG\r\n\x1a\n"), "image/png")

    def test_office_text(self):
        cases = (
            (".docx", {"word/document.xml": "<doc><p><t>Word</t></p></doc>"}, "Word"),
            (".pptx", {"ppt/slides/slide1.xml": "<slide><p><t>Slide</t></p></slide>"}, "Slide"),
            (".xlsx", {"xl/sharedStrings.xml": "<sst><si><t>Cell</t></si></sst>",
                       "xl/worksheets/sheet1.xml": '<row><c t="s"><v>0</v></c></row>'}, "Cell"),
        )
        for ext, entries, expected in cases:
            with self.subTest(ext=ext):
                self.assertEqual(preview("sample" + ext, office(ext, entries)), expected)

    def test_zip_listing_and_bomb(self):
        result = preview("x.zip", zipped({f"entry{i}": "secret" for i in range(101)}))
        self.assertIn("entry99", result)
        self.assertIn("recortada", result)
        self.assertNotIn("entry100", result)
        self.assertNotIn("secret", result)
        with self.assertRaises(HTTPException):
            attachments.media_type("x.zip", zipped({"bomb": b"x" * (2 << 20)}))

    def test_dtd_is_rejected(self):
        result = preview("x.docx", office(".docx", {
            "word/document.xml": '<!DOCTYPE r [<!ENTITY e "blocked">]><r><t>&e;</t></r>',
        }))
        self.assertIn("Error", result)
        self.assertIn("DTD", result)

    def test_pdf_runs_converter_and_reports_invalid_input(self):
        self.assertIn("Error", preview("x.pdf", b"%PDF-1.4\ninvalid"))
        commands = b"BT /F1 12 Tf 40 100 Td (PDF example) Tj ET"
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(commands), commands),
        ]
        pdf = bytearray(b"%PDF-1.4\n")
        offsets = []
        for index, obj in enumerate(objects, 1):
            offsets.append(len(pdf))
            pdf.extend(b"%d 0 obj\n%s\nendobj\n" % (index, obj))
        start = len(pdf)
        pdf.extend(b"xref\n0 6\n0000000000 65535 f \n")
        for offset in offsets:
            pdf.extend(b"%010d 00000 n \n" % offset)
        pdf.extend(b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % start)
        self.assertEqual(preview("x.pdf", bytes(pdf)), "PDF example")
