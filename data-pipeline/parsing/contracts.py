"""M2 IR. Coordinates are in the rotated, cropped preview frame."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Region(Contract):
    page_number: int = Field(ge=1)
    bbox: tuple[float, float, float, float]
    native_bbox: tuple[float, float, float, float] | None = None
    native_unit: Literal['pt'] = 'pt'

    @model_validator(mode='after')
    def validate_box(self):
        x0, y0, x1, y1 = self.bbox
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError('invalid_normalized_bbox')
        if self.native_bbox:
            a, b, c, d = self.native_bbox
            if not (a < c and b < d):
                raise ValueError('invalid_native_bbox')
        return self


class ParseBudget(Contract):
    max_pages: int = Field(default=200, ge=1, le=10000)
    timeout_seconds: float = Field(default=180, gt=0, le=3600)
    page_timeout_seconds: float = Field(default=20, gt=0, le=300)
    dpi: int = Field(default=150, ge=72, le=300)
    max_page_pixels: int = Field(default=12_000_000, ge=10000)
    max_total_pixels: int = Field(default=100_000_000, ge=10000)
    max_cells:int=Field(default=500_000,ge=1,le=2_000_000)


class ParseRequest(Contract):
    schema_version: Literal['knowledge.parse.request.v1'] = 'knowledge.parse.request.v1'
    document_id: str = Field(min_length=1)
    document_version_id: str = Field(min_length=1)
    parse_run_id: str = Field(min_length=1)
    source_object_ref: str = Field(min_length=1)
    parser_profile: Literal['financial_v2'] = 'financial_v2'
    budget: ParseBudget = Field(default_factory=ParseBudget)
    trace_id: str = Field(min_length=1)


class PageIR(Contract):
    page_number: int = Field(ge=1)
    width_pt: float = Field(gt=0)
    height_pt: float = Field(gt=0)
    rotation: int
    cropbox: tuple[float, float, float, float]
    native_to_preview: tuple[float, float, float, float, float, float]
    preview_ref: str | None = None
    preview_status: Literal['not_generated', 'available'] = 'not_generated'
    status: Literal['processed', 'needs_review', 'failed', 'budget_exceeded']
    text_quality: dict = Field(default_factory=dict)
    diagnostics: list[dict] = Field(default_factory=list)
    image_regions:list[Region]=Field(default_factory=list)
    image_transform:dict|None=None


class ParsedBlock(Contract):
    block_id: str
    block_type: Literal['heading', 'paragraph', 'list', 'table', 'key_value', 'figure']
    display_text: str
    index_text: str
    reading_order: int = Field(ge=0)
    section_path: list[str] = Field(default_factory=list)
    regions: list[Region] = Field(default_factory=list)
    location_status: Literal['available', 'native_anchor', 'unavailable']
    native_anchor: str | None = None
    extraction_method: Literal['native', 'ocr']
    table_id: str | None = None


class CellV2(Contract):
    cell_id: str
    row_index: int = Field(ge=0)
    column_index: int = Field(ge=0)
    row_span: int = Field(default=1, ge=1)
    column_span: int = Field(default=1, ge=1)
    raw_text: str
    normalized_value: str | None = None
    value_type: Literal['number', 'percent', 'text', 'empty', 'formula']
    normalization_error: str | None = None
    row_header_path: list[str] = Field(default_factory=list)
    column_header_path: list[str] = Field(default_factory=list)
    region: Region | None = None
    source_ref: str
    original_extracted_text: str | None = None
    review_id: str | None = None


class TableArtifact(Contract):
    table_id: str
    document_version_id: str
    parser_name: str
    cells: list[CellV2]
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)
    header_row_count: int = Field(ge=0)
    caption: str | None = None
    footnotes: list[str] = Field(default_factory=list)
    units: list[str] = Field(default_factory=list)
    regions: list[Region] = Field(default_factory=list)
    financial_metadata: dict = Field(default_factory=lambda:dict(entity=None,metric=None,period=None,currency=None,unit_scale=None,consolidation_scope=None,accounting_basis=None))
    quality_evidence: dict
    acceptance: Literal['accepted', 'review', 'rejected']


class ParseResult(Contract):
    schema_version: Literal['knowledge.document.v2'] = 'knowledge.document.v2'
    document_id: str
    document_version_id: str
    parse_run_id: str
    content_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    parser_fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')
    config_fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')
    pages: list[PageIR] = Field(default_factory=list)
    blocks: list[ParsedBlock] = Field(default_factory=list)
    tables: list[TableArtifact] = Field(default_factory=list)
    table_continuations: list[dict] = Field(default_factory=list)
    figures:list[dict]=Field(default_factory=list)
    total_pages: int | None = Field(default=None, ge=0)
    processed_pages: list[int] = Field(default_factory=list)
    failed_pages: list[int] = Field(default_factory=list)
    coverage_status: Literal['complete', 'partial', 'not_paginated']
    acceptance: Literal['accepted', 'needs_review', 'failed']
    diagnostics: list[dict] = Field(default_factory=list)
    elapsed_ms: float = Field(ge=0)

    @model_validator(mode='after')
    def validate_coverage(self):
        numbers = [p.page_number for p in self.pages]
        if len(numbers) != len(set(numbers)):
            raise ValueError('duplicate_page')
        if self.total_pages is not None:
            expected = set(range(1, self.total_pages + 1))
            if set(numbers) != expected:
                raise ValueError('unaccounted_pages')
            if set(self.processed_pages) & set(self.failed_pages):
                raise ValueError('overlapping_page_outcomes')
            if set(self.processed_pages) | set(self.failed_pages) != expected:
                raise ValueError('missing_page_outcome')
            if self.coverage_status == 'complete' and self.failed_pages:
                raise ValueError('false_complete_coverage')
        if self.acceptance == 'accepted' and (self.failed_pages or any(p.status != 'processed' for p in self.pages)):
            raise ValueError('unsafe_parse_acceptance')
        return self
