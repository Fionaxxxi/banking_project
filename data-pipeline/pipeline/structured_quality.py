"""Deterministic quality checks for structured table extraction."""
from __future__ import annotations

from models.document import ContentBlock, BlockType


def assess_table(block: ContentBlock) -> dict:
    if block.block_type != BlockType.TABLE:
        raise ValueError("block is not a table")
    warnings: list[str] = []
    expected = max([len(block.headers), *(len(row) for row in block.rows)], default=0)
    if expected == 0:
        warnings.append("empty_table")
    ragged = sum(1 for row in block.rows if len(row) != expected)
    if ragged:
        warnings.append(f"ragged_rows:{ragged}")
    empty_headers = sum(1 for header in block.headers if not str(header).strip())
    if block.headers and empty_headers:
        warnings.append(f"empty_headers:{empty_headers}")
    source_missing = sum(1 for cell in block.cells if not cell.source_ref and not cell.cell_range)
    if source_missing:
        warnings.append(f"missing_cell_provenance:{source_missing}")
    penalties = min(0.8, ragged * 0.05 + empty_headers * 0.05 + source_missing * 0.01 + (0.8 if expected == 0 else 0))
    return {"quality_score": round(1.0 - penalties, 4), "warnings": warnings, "rows": len(block.rows), "columns": expected, "cells": len(block.cells)}


def assess_document(document) -> dict:
    tables = [assess_table(block) for block in document.content_blocks if block.block_type == BlockType.TABLE]
    score = round(sum(item["quality_score"] for item in tables) / len(tables), 4) if tables else 1.0
    return {"table_count": len(tables), "quality_score": score, "tables": tables}
