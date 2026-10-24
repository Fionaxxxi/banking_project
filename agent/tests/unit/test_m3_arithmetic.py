import pytest
from agent.knowledge.arithmetic import calculate,CalculationError,unit_from_context
from agent.knowledge.multimodal_contracts import CalculationRequest,InspectRequest

def cell(value,unit='USD million',kind='number'):
    return dict(evidence_kind='table_cell',quality_status='accepted',normalized_value=value,unit=unit_from_context(unit,kind))

def request(op='difference',**kw):return CalculationRequest(operation=op,evidence_ids=['a','b'],**kw)

def test_conversion_and_exact_rounding():
    result=calculate(request(output_unit='USD'),[cell('1.00000001'),cell('1','USD')])
    assert result['result']=='999999.01'
    assert result['citation_authority'] is False
    assert result['conversions'][0]['base_value']=='1000000.01000000'

def test_percentage_points_are_not_percent_change():
    operands=[cell('20',kind='percent'),cell('25',kind='percent')]
    assert calculate(request('percentage_points'),operands)['result']=='5.00'
    assert calculate(request('percent_change'),operands)['result']=='25.00'

@pytest.mark.parametrize('operation,operands,error',[
    ('ratio',[cell('1'),cell('0')],'division_by_zero'),
    ('sum',[cell('1'),cell('1','EUR')],'incompatible_units'),
    ('sum',[cell('1'),cell('1','unknown')],'source_unit_unknown'),
    ('percent_change',[cell('-1'),cell('2')],'positive_base_required'),
    ('percentage_points',[cell('1'),cell('2')],'percentage_operands_required'),
])
def test_unsafe_calculations_refused(operation,operands,error):
    with pytest.raises(CalculationError,match=error):calculate(request(operation),operands)

def test_unreviewed_vision_cannot_be_operand():
    operand=cell('1');operand['evidence_kind']='vision_analysis'
    with pytest.raises(CalculationError,match='accepted_cell'):calculate(request(),[operand,cell('2')])

def test_client_cannot_supply_authority_or_raw_operands():
    with pytest.raises(ValueError):CalculationRequest(operation='sum',evidence_ids=['a','b'],operands=[1,2])
    with pytest.raises(ValueError):InspectRequest(question='Read chart',idempotency_key='x',bbox=(0,0,2,1))
    with pytest.raises(ValueError):InspectRequest(question='Read chart',idempotency_key='x',model='anything')
