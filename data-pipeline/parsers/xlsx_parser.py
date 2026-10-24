"""
XLSX 解析器：使用 openpyxl 提取 Excel 工作簿中的所有单元格文字。

用途:
  - 独立解析 .xlsx 文件（Batch 模式，process.py 扫描）
  - 作为 Confluence 附件的内联解析器（HtmlParser 附件处理流程调用）

特性:
  - 遍历所有工作表 (sheet)
  - 按行提取单元格文本，保持表格结构
  - 空工作表自动跳过
  - 输出统一 Document / ContentBlock 模型
"""

from models.document import Document, ContentBlock, BlockType, CellIR
from parsers.base import BaseParser


class XlsxParser(BaseParser):
    """使用 openpyxl 解析 XLSX 文件，提取所有单元格文字"""

    def parse(self, file_path: str) -> Document:
        import openpyxl

        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        formula_wb = openpyxl.load_workbook(file_path, read_only=True, data_only=False)
        all_blocks: list[ContentBlock] = []

        for sheet in wb.worksheets:
            sheet_name = sheet.title or "Sheet"
            sheet_blocks = self._parse_sheet(sheet, sheet_name, formula_wb[sheet_name])
            if sheet_blocks:
                all_blocks.extend(sheet_blocks)

        sheet_count = len(wb.worksheets)
        wb.close()
        formula_wb.close()

        # 渲染为 Markdown 全文
        content = "\n\n".join(
            cb.to_markdown() for cb in all_blocks if not cb.is_empty
        )
        content = self._clean_text(content)

        document = Document.from_file_path(file_path, content, content_blocks=all_blocks)
        document.metadata.update({"source_type": "xlsx", "sheet_count": sheet_count})
        return document

    @staticmethod
    def _parse_sheet(sheet, sheet_name: str, formula_sheet=None) -> list[ContentBlock]:
        """解析单个工作表，返回 ContentBlock 列表

        每个 non-empty 行作为一个 TABLE row，
        第一个 non-empty 行的 headers 被提取为表头。
        """
        blocks: list[ContentBlock] = []

        # 工作表标题作为 H2
        if sheet_name and sheet_name != "Sheet":
            blocks.append(ContentBlock(
                block_type=BlockType.HEADING,
                text=f"工作表: {sheet_name}",
                level=2,
            ))

        from itertools import zip_longest
        from openpyxl.utils import get_column_letter

        rows_data: list[list[str]] = []
        source_rows = []
        formula_rows = formula_sheet.iter_rows(values_only=True) if formula_sheet is not None else ()
        for source_row, (row, formulas) in enumerate(zip_longest(sheet.iter_rows(values_only=True), formula_rows), 1):
            if row is None:
                continue
            # 将单元格值转为字符串，空值留空
            cells = [
                str(cell).strip() if cell is not None else ""
                for cell in row
            ]
            # 跳过全空行
            if any(c for c in cells):
                rows_data.append(cells)
                source_rows.append((source_row, formulas or ()))

        if not rows_data:
            return []

        # 首行作表头，其余作数据行
        headers = rows_data[0]
        body = rows_data[1:] if len(rows_data) > 1 else []

        cells = []
        for r, row in enumerate(rows_data[1:], 1):
            source_row, formulas = source_rows[r]
            for c, value in enumerate(row):
                address = f"'{sheet_name.replace(chr(39), chr(39) * 2)}'!{get_column_letter(c+1)}{source_row}"
                formula_value = formulas[c] if c < len(formulas) else None
                formula = str(formula_value) if isinstance(formula_value, str) and formula_value.startswith("=") else ""
                cells.append(CellIR(cell_id=f"{sheet_name}:{r}:{c}", row_index=r, column_index=c, row_key=row[0] if row else "", column_key=headers[c] if c < len(headers) else "", raw_value=value, normalized_value=value, cell_range=address, formula=formula, sheet_name=sheet_name, confidence=1.0, source_ref=address))
        blocks.append(ContentBlock(
            block_type=BlockType.TABLE,
            table_id=f"sheet:{sheet_name}",
            headers=headers,
            rows=body,
            metadata={"sheet_name": sheet_name, "row_count": len(body), "column_count": len(headers),
                "header_cell_range": f"'{sheet_name.replace(chr(39), chr(39) * 2)}'!A{source_rows[0][0]}:{get_column_letter(len(headers))}{source_rows[0][0]}",
                "source_cell_range": f"'{sheet_name.replace(chr(39), chr(39) * 2)}'!A{source_rows[0][0]}:{get_column_letter(len(headers))}{source_rows[-1][0]}"},
            cells=cells,
        ))

        return blocks

    @staticmethod
    def supported_extensions() -> list[str]:
        return [".xlsx"]

    @staticmethod
    def _clean_text(text: str) -> str:
        import re
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        return text.strip()
