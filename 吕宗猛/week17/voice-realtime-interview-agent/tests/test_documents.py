import io
import zipfile

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from service.documents import DocumentParser


@pytest.mark.parametrize("suffix", ["txt", "md"])
def test_text_document(suffix):
    assert DocumentParser().parse(f"cv.{suffix}", " 项目  经验 ".encode()) == "项目 经验"


def test_docx():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:t>Python</w:t></w:p></w:document>')
    assert DocumentParser().parse("cv.docx", stream.getvalue()) == "Python"


def test_pdf_text():
    pdf = PdfWriter()
    page = pdf.add_blank_page(200, 200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 10 50 Td (Python) Tj ET")
    page[NameObject("/Contents")] = pdf._add_object(content)
    stream = io.BytesIO()
    pdf.write(stream)
    assert DocumentParser().parse("cv.pdf", stream.getvalue()) == "Python"


def test_reject_bad_format_and_size():
    parser = DocumentParser()
    with pytest.raises(ValueError, match="TXT"):
        parser.parse("cv.bin", b"x")
    with pytest.raises(ValueError, match="8 MB"):
        parser.parse("cv.txt", bytes(parser.MAX_DOCUMENT_BYTES + 1))
