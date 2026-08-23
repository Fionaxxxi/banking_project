import json
import os

from models.document import BlockType, ContentBlock, Document
from parsers.base import BaseParser


class TextParser(BaseParser):
    def parse(self, file_path: str) -> Document:
        extension = os.path.splitext(file_path)[1].lower()
        with open(file_path, encoding="utf-8", errors="replace") as handle:
            raw = handle.read()
        if extension == ".json":
            try:
                raw = json.dumps(json.loads(raw), ensure_ascii=False, indent=2)
            except json.JSONDecodeError:
                pass
        blocks = []
        for line in raw.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                level = min(6, len(stripped) - len(stripped.lstrip("#")))
                blocks.append(ContentBlock(block_type=BlockType.HEADING, level=max(1, level), text=stripped.lstrip("#").strip()))
            elif stripped.startswith(("- ", "* ")):
                blocks.append(ContentBlock(block_type=BlockType.LIST, text=stripped[2:].strip()))
            else:
                blocks.append(ContentBlock(block_type=BlockType.PARAGRAPH, text=stripped))
        return Document.from_file_path(file_path, raw, blocks)

    def supported_extensions(self) -> list[str]:
        return [".txt", ".md", ".json"]
