"""Map M2 output to legacy retrieval chunks without inventing source offsets."""
from pipeline.chunker import chunk_from_blocks


def chunk_parsed_document(document, result, **options):
    chunks = chunk_from_blocks(document.content_blocks, result.document_version_id, **options)
    for chunk in chunks:
        candidates = [b for b in result.blocks if (chunk.table_id and b.table_id == chunk.table_id) or
                      (not chunk.table_id and b.display_text and b.display_text in chunk.text)]
        regions, spans = [], []
        for block in candidates:
            regions.extend(r.model_dump(mode='json') for r in block.regions)
            if block.display_text and block.display_text in chunk.text:
                spans.append(dict(block_id=block.block_id, start=0, end=len(block.display_text), unit='unicode_code_point'))
        chunk.metadata.update(document_version_id=result.document_version_id, parse_run_id=result.parse_run_id,
            source_regions=regions, source_spans=spans, source_block_ids=[b.block_id for b in candidates],
            location_status='available' if regions else ('native_anchor' if any(b.native_anchor for b in candidates) else 'unavailable'),
            region_granularity='table' if chunk.table_id else 'block')
    document.chunks = chunks
    return chunks
