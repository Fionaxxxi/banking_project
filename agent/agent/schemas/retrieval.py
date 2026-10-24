from typing import Optional

from pydantic import BaseModel, Field
from agent.schemas.location import SourceRegion


class RetrievalResult(BaseModel):
    """Standard retrieval result used by the Agent Layer."""

    doc_id: str
    chunk_id: str
    chunk_index: int = 0
    chunk_text: str
    page_start: int | None = None
    page_end: int | None = None
    cell_range: str = ""
    table_id: str = ""
    source_regions:list[SourceRegion]=Field(default_factory=list)
    location_status:str='unavailable'
    title: str
    source_url: Optional[str] = ""
    score: float = Field(ge=0.0, le=1.0)
