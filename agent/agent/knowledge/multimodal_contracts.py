"""M3 public requests carry identifiers, never authority or raw operands."""
from typing import Literal,Annotated
from pydantic import BaseModel,ConfigDict,Field,model_validator
from agent.schemas.location import SourceRegion


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)


class InspectRequest(Strict):
    question:str=Field(min_length=3,max_length=2000)
    page:int=Field(default=1,ge=1,le=10000)
    bbox:tuple[float,float,float,float]=(0,0,1,1)
    idempotency_key:str=Field(min_length=1,max_length=128)

    @model_validator(mode='after')
    def region(self):
        SourceRegion(page_number=self.page,bbox=self.bbox)
        if not self.question.strip():raise ValueError('question_required')
        return self


class CellQuery(Strict):
    table_id:str|None=Field(default=None,max_length=256)
    metric:str=Field(min_length=1,max_length=256)
    period:str|None=Field(default=None,max_length=64)
    entity:str|None=Field(default=None,max_length=256)
    limit:int=Field(default=20,ge=1,le=100)


class CalculationRequest(Strict):
    operation:Literal['sum','difference','mean','ratio','percent_change','percentage_points']
    evidence_ids:list[str]=Field(min_length=2,max_length=20)
    output_unit:str|None=Field(default=None,max_length=64)
    decimal_places:int=Field(default=2,ge=0,le=8)


class PolicyUpdate(Strict):
    remote_allowed:bool
    expected_revision:int=Field(ge=0)


class VisionResult(Strict):
    schema_version:Literal['knowledge.vision.result.v1']='knowledge.vision.result.v1'
    analysis_id:str
    status:Literal['needs_review']='needs_review'
    evidence_kind:Literal['vision_analysis']='vision_analysis'
    document_version_id:str
    input_region:SourceRegion
    observations:list[Annotated[str,Field(max_length=1000)]]=Field(default_factory=list,max_length=20)
    interpretation:str=Field(max_length=6000)
    extracted_values:list=Field(default_factory=list,max_length=0)
    limitations:list[Annotated[str,Field(max_length=1000)]]=Field(default_factory=list,max_length=20)
    model_id:str
    prompt_version:str
    dependencies_complete:Literal[True]=True
    citation_authority:Literal[False]=False
    usage:dict=Field(default_factory=dict)
