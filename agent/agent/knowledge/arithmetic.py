"""Decimal arithmetic over server-resolved accepted cells; no expression eval."""
import re
from decimal import Decimal,localcontext,ROUND_HALF_UP,InvalidOperation


class CalculationError(ValueError):pass


def unit_from_context(text,kind='number'):
    if kind=='percent':return dict(currency=None,scale='1',dimension='percent',label='percent')
    match=re.search(r'\b(USD|EUR|GBP|JPY)\s*(?:(million|billion|thousand)s?)?\b',text,re.I)
    if not match:return None
    scale={None:'1','thousand':'1000','million':'1000000','billion':'1000000000'}[match[2].lower() if match[2] else None]
    return dict(currency=match[1].upper(),scale=scale,dimension='money',label=match[1].upper()+(' '+match[2].lower() if match[2] else ''))


def calculate(request,operands):
    if len(operands)!=len(request.evidence_ids):raise CalculationError('operand_missing')
    if len(set(request.evidence_ids))!=len(request.evidence_ids):raise CalculationError('duplicate_operands')
    if request.operation in {'difference','ratio','percent_change','percentage_points'} and len(operands)!=2:raise CalculationError('two_operands_required')
    values=[];units=[]
    for operand in operands:
        if operand.get('evidence_kind')!='table_cell' or operand.get('quality_status')!='accepted':raise CalculationError('accepted_cell_evidence_required')
        if not operand.get('unit'):raise CalculationError('source_unit_unknown')
        try:value=Decimal(operand['normalized_value'])
        except (InvalidOperation,TypeError):raise CalculationError('numeric_operand_required')
        if not value.is_finite():raise CalculationError('finite_operand_required')
        unit=operand['unit'];units.append(unit)
        with localcontext() as context:
            context.prec=50
            values.append(value*Decimal(unit['scale']))
    if len({(u['dimension'],u['currency']) for u in units})!=1:raise CalculationError('incompatible_units_or_currencies')
    for field in ('accounting_basis','consolidation_scope'):
        known={o.get(field) for o in operands if o.get(field)}
        if len(known)>1:raise CalculationError('incompatible_'+field)
    operation=request.operation;output=units[0];formula=''
    with localcontext() as context:
        context.prec=50
        if operation=='sum':value=sum(values);formula=' + '.join(request.evidence_ids)
        elif operation=='mean':value=sum(values)/len(values);formula='mean('+', '.join(request.evidence_ids)+')'
        elif operation=='difference':value=values[0]-values[1];formula=' - '.join(request.evidence_ids)
        elif operation=='ratio':
            if not values[1]:raise CalculationError('division_by_zero')
            value=values[0]/values[1];output=dict(dimension='ratio',currency=None,scale='1',label='times');formula=' / '.join(request.evidence_ids)
        elif operation=='percent_change':
            if values[0]<=0:raise CalculationError('positive_base_required')
            value=(values[1]-values[0])/values[0]*100;output=dict(dimension='percent',currency=None,scale='1',label='percent');formula=f'({request.evidence_ids[1]} - {request.evidence_ids[0]}) / {request.evidence_ids[0]} * 100'
        else:
            if units[0]['dimension']!='percent':raise CalculationError('percentage_operands_required')
            value=values[1]-values[0];output=dict(dimension='percentage_points',currency=None,scale='1',label='percentage points');formula=f'{request.evidence_ids[1]} - {request.evidence_ids[0]}'
        if request.output_unit:
            requested=unit_from_context(request.output_unit)
            if not requested or requested['label']!=request.output_unit or requested['dimension']!=output['dimension'] or requested['currency']!=output['currency']:raise CalculationError('unsupported_unit_conversion')
            output=requested
        value=value/Decimal(output['scale'])
        if abs(value)>Decimal('1e30'):raise CalculationError('calculation_magnitude_limit')
        rounded=value.quantize(Decimal(1).scaleb(-request.decimal_places),rounding=ROUND_HALF_UP)
    return dict(evidence_kind='calculation',citation_authority=False,formula=formula,result=str(rounded),unrounded_result=str(value),unit=output,rounding=dict(mode='ROUND_HALF_UP',decimal_places=request.decimal_places),operands=operands,conversions=[dict(evidence_id=i,source_unit=o['unit'],base_value=str(v)) for i,o,v in zip(request.evidence_ids,operands,values)])
