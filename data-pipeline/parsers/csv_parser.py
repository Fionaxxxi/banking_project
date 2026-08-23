"""CSV parser with stable row/column structure and source metadata."""
import csv
import os
from models.document import Document, ContentBlock, BlockType, CellIR
from parsers.base import BaseParser


class CsvParser(BaseParser):
    def parse(self, file_path: str) -> Document:
        rows: list[list[str]] = []
        with open(file_path, "r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.reader(handle):
                values = [cell.strip() for cell in row]
                if any(values):
                    rows.append(values)
        blocks: list[ContentBlock] = []
        if rows:
            width = max(len(row) for row in rows)
            normalized = [row + [""] * (width - len(row)) for row in rows]
            cells = [CellIR(cell_id=f"csv:1:{r}:{c}", row_index=r, column_index=c, row_key=normalized[r][0] if normalized[r] else "", column_key=normalized[0][c], raw_value=value, normalized_value=value, cell_range=f"{r},{c}") for r, row in enumerate(normalized[1:], 1) for c, value in enumerate(row)]
            blocks.append(ContentBlock(
                block_type=BlockType.TABLE,
                table_id="csv:1",
                headers=normalized[0],
                rows=normalized[1:],
                metadata={"source_type": "csv", "row_count": len(normalized) - 1, "column_count": width},
                cells=cells,
            ))
        content = "\n\n".join(block.to_markdown() for block in blocks)
        document = Document.from_file_path(file_path, content, content_blocks=blocks)
        document.metadata.update({
            "source_type": "csv",
            "row_count": max(0, len(rows) - 1),
            "column_count": len(rows[0]) if rows else 0,
        })
        return document

    @staticmethod
    def supported_extensions() -> list[str]:
        return [".csv"]
