from pydantic import BaseModel,ConfigDict,Field,model_validator


class SourceRegion(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    page_number:int=Field(ge=1)
    bbox:tuple[float,float,float,float]
    native_bbox:tuple[float,float,float,float]|None=None
    native_unit:str='pt'

    @model_validator(mode='after')
    def box(self):
        a,b,c,d=self.bbox
        if not (0<=a<c<=1 and 0<=b<d<=1):raise ValueError('invalid_source_region')
        return self
