from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class WikiBuildRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    knowledge_base_id: str = Field(min_length=1, max_length=150)
    idempotency_key: str = Field(min_length=1, max_length=150)
    trigger: Literal['manual', 'document_event', 'configuration_event'] = 'manual'
    complete_source_list: Literal[True] = True
    max_pages: int = Field(default=12, ge=3, le=21)
    max_output_tokens: int = Field(default=3500, ge=500, le=4000)
    remote_processing_allowed: Literal[True]


class WikiReviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    expected_input_hash: str = Field(pattern='^[0-9a-f]{64}$')
    decision: Literal['approve', 'reject']
    reason: str = Field(min_length=12, max_length=1000)


class WikiPublishRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    expected_generation: int = Field(ge=0)

