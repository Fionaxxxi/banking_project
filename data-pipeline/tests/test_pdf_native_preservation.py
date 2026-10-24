import fitz
from parsers.pdf_parser import PDFParser


def test_edge_text_and_native_table_numbers_survive(tmp_path):
    path = tmp_path / "report.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((40, 35), "ACME common shares ACME NYSE")
    page.insert_text((40, 400), "Cash and cash equivalents 34,704 13,931")
    page.insert_text((40, 815), "Current liabilities 5,175")
    doc.save(path)
    doc.close()
    parsed = PDFParser().parse(str(path))
    for value in ("ACME common shares", "34,704", "13,931", "5,175"):
        assert value in parsed.content
    assert all(block.page_number == 1 for block in parsed.content_blocks)


def test_lines_remain_separated():
    block = {"lines": [{"spans": [{"text": "Cash", "size": 10}]}, {"spans": [{"text": "123", "size": 10}]}]}
    assert PDFParser._block_to_content_block(block).text == "Cash\n123"
