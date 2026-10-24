"""
文本切片模块。

提供两种切片策略:
- chunk_text():          字符级滑动窗口（向后兼容，用于无结构信息的纯文本）
- chunk_from_blocks():   块感知切片（保证不切割表格和标题边界）
"""

import hashlib
import math
import re
from typing import Callable

from models.document import BlockType, Chunk, ContentBlock

def chunk_text(
    text: str,
    doc_id: str,
    chunk_size: int = 500,
    overlap: int = 100,
) -> list[Chunk]:
    """
    将文本按字符数切分为重叠分块（字符级滑动窗口）。

    Args:
        text: 待切分的全文（纯文本或 Markdown）
        doc_id: 所属文档 ID
        chunk_size: 每个分块的目标字符数
        overlap: 相邻分块之间的重叠字符数

    Returns:
        Chunk 列表，chunk_id 格式为 "{doc_id}_chunk_{index}"
    """
    if not text:
        return []

    chunks: list[Chunk] = []
    step = chunk_size - overlap
    if step <= 0:
        raise ValueError(f"chunk_size ({chunk_size}) 必须大于 overlap ({overlap})")

    start = 0
    text_len = len(text)
    while start < text_len:
        end = min(start + chunk_size, text_len)
        chunk_text_content = text[start:end]
        chunk = Chunk(
            index=len(chunks),
            text=chunk_text_content,
            chunk_id=f"{doc_id}_chunk_{len(chunks)}",
            parent_id=f"{doc_id}::root",
            parent_text=text,
            token_count=_token_count(chunk_text_content),
        )
        chunks.append(chunk)
        if end >= text_len:
            break
        start += step

    _link_neighbors(chunks)
    return chunks

def chunk_from_blocks(
    blocks: list[ContentBlock],
    doc_id: str,
    chunk_size: int = 500,
    overlap: int = 100,
    semantic_threshold: float = 0.48,
    semantic_embedder: Callable[[list[str]], list] | None = None,
) -> list[Chunk]:
    """
    块感知切片：逐块累积 Markdown 文本，保证不切割表格和标题边界。

    策略:
    - 逐块累积渲染后的 Markdown 文本
    - 当添加下一块将超过 chunk_size 时，flush 当前缓冲为一个 chunk
    - 单个大表格如果超过 chunk_size，独立成一个 chunk（不切割）
    - 标题块与后续正文保持在同一 chunk
    - overlap：上一 chunk 的尾部 overlap 字符作为下一 chunk 的前缀

    Args:
        blocks: 结构化内容块列表（来自解析器）
        doc_id: 所属文档 ID
        chunk_size: 每个分块的目标字符数
        overlap: 相邻分块之间的重叠字符数

    Returns:
        Chunk 列表
    """
    if not blocks:
        return []

    sections = _build_sections(blocks, doc_id)
    chunks: list[Chunk] = []
    for section in sections:
        section_blocks = section["blocks"]
        parent_text = "\n\n".join(
            text for block in section_blocks if (text := block.to_markdown())
        )
        if not parent_text:
            continue
        prose = [block for block in section_blocks if block.block_type != BlockType.TABLE]
        tables = [block for block in section_blocks if block.block_type == BlockType.TABLE]
        groups = _semantic_groups(
            prose, chunk_size, semantic_threshold, semantic_embedder
        )
        for group in groups:
            text = "\n\n".join(block.to_markdown() for block in group if block.to_markdown())
            if text:
                _append_chunk(chunks, doc_id, section, text, parent_text, "semantic",
                    page_start=min((b.page_number for b in group if b.page_number), default=None),
                    page_end=max((b.page_number for b in group if b.page_number), default=None))
        for table in tables:
            for text, cell_range in _table_chunks(table, chunk_size):
                _append_chunk(
                    chunks, doc_id, section, text, parent_text, "table",
                    table_id=table.table_id, cell_range=cell_range,
                    metadata={"source_cell_range": table.metadata.get("source_cell_range", "")},
                    page_start=table.page_number, page_end=table.page_number,
                )
    _link_neighbors(chunks)
    return chunks


def _build_sections(blocks: list[ContentBlock], doc_id: str) -> list[dict]:
    sections: list[dict] = []
    heading_stack: list[str] = []
    current: dict | None = None
    for block in blocks:
        if block.block_type == BlockType.HEADING:
            level = max(1, block.level or 1)
            heading_stack = heading_stack[: level - 1]
            heading_stack.append(block.text.strip())
            path = list(block.section_path or heading_stack)
            seed = "/".join(path) or block.text or "root"
            current = {
                "parent_id": f"{doc_id}::section::{hashlib.sha1(seed.encode('utf-8')).hexdigest()[:12]}",
                "heading": block.text.strip(), "section_path": path, "blocks": [block],
            }
            sections.append(current)
            continue
        if current is None:
            current = {
                "parent_id": f"{doc_id}::root", "heading": "",
                "section_path": list(block.section_path), "blocks": [],
            }
            sections.append(current)
        if (block.page_number is not None and current["blocks"]
                and current["blocks"][-1].page_number not in (None, block.page_number)):
            # Parent expansion must not substitute an earlier page's table
            # headers/periods for a matched financial row on this page.
            current = {
                "parent_id": f"{doc_id}::page:{block.page_number}::{len(sections)}",
                "heading": current["heading"],
                "section_path": list(current["section_path"]), "blocks": [],
            }
            sections.append(current)
        current["blocks"].append(block)
    return sections


def _semantic_groups(
    blocks: list[ContentBlock], max_chars: int, threshold: float,
    embedder: Callable[[list[str]], list] | None,
) -> list[list[ContentBlock]]:
    if not blocks:
        return []
    texts = [block.to_markdown() for block in blocks]
    vectors = None
    if len(texts) > 1 and embedder is not False:
        try:
            if embedder is None:
                from pipeline.embedder import embed_texts
                embedder = embed_texts
            vectors = embedder(texts)
        except Exception:
            vectors = None
    groups: list[list[ContentBlock]] = []
    current: list[ContentBlock] = []
    current_len = 0
    for index, block in enumerate(blocks):
        text = texts[index]
        boundary = False
        if current:
            similarity = (
                _cosine(vectors[index - 1], vectors[index]) if vectors is not None
                else _lexical_similarity(texts[index - 1], text)
            )
            boundary = similarity < threshold and current_len >= max_chars // 3
            boundary = boundary or current_len + len(text) + 2 > max_chars
        if boundary:
            groups.append(current)
            current, current_len = [], 0
        current.append(block)
        current_len += len(text) + (2 if current_len else 0)
    if current:
        groups.append(current)
    return groups


def _table_chunks(block: ContentBlock, max_chars: int) -> list[tuple[str, str]]:
    rows = block.rows or []
    if not rows:
        text = block.to_markdown()
        return [(text, block.cell_range)] if text else []
    headers = block.headers or [f"列{i + 1}" for i in range(max(len(row) for row in rows))]
    result: list[tuple[str, str]] = []
    group: list[list[str]] = []
    start = 1
    for row_no, row in enumerate(rows, start=1):
        candidate = group + [row]
        rendered = _render_table(headers, candidate)
        if group and len(rendered) > max_chars:
            result.append((_render_table(headers, group), f"R{start}:R{row_no - 1}"))
            group, start = [row], row_no
        else:
            group = candidate
    if group:
        result.append((_render_table(headers, group), block.cell_range or f"R{start}:R{len(rows)}"))
    if block.metadata.get("sheet_name"):
        context_rows = 6 if sum(bool(h.strip()) for h in headers) < 2 else 0
        opening = _render_table(headers, rows[:context_rows]) if context_rows else ""
        located = []
        for text, span in result:
            match = re.fullmatch(r"R(\d+):R(\d+)", span)
            selected = [c for c in block.cells if match and int(match[1]) <= c.row_index <= int(match[2])]
            if selected:
                span = selected[0].cell_range + ":" + selected[-1].cell_range.rsplit("!", 1)[-1]
            if context_rows:
                context_cells = [c for c in block.cells if c.row_index <= context_rows]
                if context_cells:
                    context_span = context_cells[0].cell_range + ":" + context_cells[-1].cell_range.rsplit("!", 1)[-1]
                    span = context_span + "; " + span
                text = "Worksheet opening rows (source context):\n" + opening + "\n\nMatched rows:\n" + text
            header_span = block.metadata.get("header_cell_range")
            if header_span:
                span = header_span + "; " + span
            located.append((text, span))
        result = located
    return result


def _render_table(headers: list[str], rows: list[list[str]]) -> str:
    width = max(len(headers), max((len(row) for row in rows), default=0))
    head = list(headers) + [""] * (width - len(headers))
    lines = ["| " + " | ".join(head) + " |", "| " + " | ".join(["---"] * width) + " |"]
    lines.extend("| " + " | ".join(list(row) + [""] * (width - len(row))) + " |" for row in rows)
    return "\n".join(lines)


def _append_chunk(chunks, doc_id, section, text, parent_text, chunk_type, **extra):
    index = len(chunks)
    chunks.append(Chunk(
        index=index, text=text, chunk_id=f"{doc_id}_chunk_{index}",
        parent_id=section["parent_id"], parent_text=parent_text,
        section_path=section["section_path"], heading=section["heading"],
        chunk_type=chunk_type, token_count=_token_count(text), **extra,
    ))


def _link_neighbors(chunks: list[Chunk]) -> None:
    for index, chunk in enumerate(chunks):
        chunk.previous_chunk_id = chunks[index - 1].chunk_id if index else ""
        chunk.next_chunk_id = chunks[index + 1].chunk_id if index + 1 < len(chunks) else ""


def _token_count(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+", text))


def _cosine(left, right) -> float:
    dot = sum(float(a) * float(b) for a, b in zip(left, right))
    ln = math.sqrt(sum(float(a) ** 2 for a in left))
    rn = math.sqrt(sum(float(b) ** 2 for b in right))
    return dot / (ln * rn) if ln and rn else 0.0


def _lexical_similarity(left: str, right: str) -> float:
    tokenize = lambda value: set(re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+", value.lower()))
    a, b = tokenize(left), tokenize(right)
    return len(a & b) / len(a | b) if a and b else 0.0
