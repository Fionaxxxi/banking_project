from pathlib import Path
from parsers.text_parser import TextParser


def test_markdown_parser_preserves_heading_and_list(tmp_path: Path):
    path = tmp_path / "sample.md"
    path.write_text("# 标题\n\n正文\n- 条目", encoding="utf-8")
    document = TextParser().parse(str(path))
    assert document.title == "sample"
    assert [block.block_type.value for block in document.content_blocks] == ["heading", "paragraph", "list"]
