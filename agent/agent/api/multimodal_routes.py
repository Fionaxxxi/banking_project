"""M3 identifiers-only API; private vision requires separate remote consent."""
from fastapi import APIRouter,Response,Depends
from agent.authz.context import current_access_context
from agent.api.parse_routes import service
from agent.knowledge.multimodal_contracts import InspectRequest,CellQuery,CalculationRequest,PolicyUpdate
from agent.knowledge import cell_service,m3_store,vision_service

def no_store(response:Response):response.headers['Cache-Control']='private, no-store'
router=APIRouter(prefix='/knowledge',tags=['multimodal'],dependencies=[Depends(no_store)])

@router.post('/documents/{did}/inspect',status_code=202)
def inspect(did:str,body:InspectRequest):return vision_service.submit(service(),current_access_context.get(),did,body)

@router.get('/libraries/{kid}/vision-policy')
def get_policy(kid:str):return vision_service.policy(service(),current_access_context.get(),kid)

@router.put('/libraries/{kid}/vision-policy')
def set_policy(kid:str,body:PolicyUpdate):return vision_service.policy(service(),current_access_context.get(),kid,body)

@router.get('/derived/{artifact_id}')
def derived(artifact_id:str):return m3_store.load(service(),current_access_context.get(),artifact_id)[0]

@router.post('/documents/{did}/cells')
def cells(did:str,body:CellQuery):return cell_service.query_cells(service(),current_access_context.get(),did,body)

@router.post('/calculations')
def calculate(body:CalculationRequest):return cell_service.calculate_cells(service(),current_access_context.get(),body)
