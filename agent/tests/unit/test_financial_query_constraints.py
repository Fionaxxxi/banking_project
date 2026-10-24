from agent.query.financial_constraints import preserve_reporting_basis
from agent.runtime.runner import AgentRunner
from agent.schemas.query_plan import QueryPlan
from agent.query.financial_constraints import refuse_substituted_date


def test_financial_answer_cannot_silently_substitute_another_date():
    query='What is cash at June 30, 2030 in the FY2023 report?'
    assert 'cannot confirm' in refuse_substituted_date(query,'Cash at June 30, 2023 was USD 100 million.')


def test_date_guard_preserves_matching_comparisons_refusals_and_nonfinancial_dates():
    query='Compare cash at June 30, 2023 and June 30, 2022.'
    answer='At June 30, 2023 cash was USD 100 million; at June 30, 2022 it was USD 90 million.'
    assert refuse_substituted_date(query,answer)==answer
    refusal='The source does not cover 2030; the available balance is at June 30, 2023.'
    assert refuse_substituted_date('Cash at June 30, 2030?',refusal)==refusal
    assert refuse_substituted_date('When was the workshop on June 30, 2030?','It was held June 30, 2023.')=='It was held June 30, 2023.'


def test_dropped_reported_basis_is_restored_without_losing_resolved_context():
    original='What is reported profit, rather than constant currency?'
    rewritten='HSBC 2024 Group year-to-date profit before tax'
    assert preserve_reporting_basis(original,rewritten)==rewritten+' Use reported figures.'


def test_explicit_basis_comparison_is_not_reduced_to_one_basis():
    query='Compare reported and constant currency profit.'
    assert preserve_reporting_basis(query,query)==query


def test_conflicting_rewrite_falls_back_to_original_constraint():
    query='What is reported profit?'
    assert preserve_reporting_basis(query,'Constant currency profit')==query
    assert preserve_reporting_basis('What is constant currency profit?','Reported profit')=='What is constant currency profit?'


def test_constant_currency_constraint_survives_rewrite():
    assert preserve_reporting_basis('What is constant currency profit, not reported?','HSBC profit')=='HSBC profit Use constant currency figures.'


def test_runner_passes_restored_basis_and_explicit_resource_filter_to_search():
    plan=QueryPlan(original_query='What is reported profit?',standalone_query='HSBC Group profit',filters={'doc_ids':['actual-doc']})
    result=AgentRunner._apply_execution_constraints(tool_name='search_documents',arguments={'query':'ignored','filters':{'space':'guessed'}},query_plan=plan,mode='hybrid',top_k=5)
    assert result['query']=='HSBC Group profit Use reported figures.'
    assert result['filters']=={'doc_ids':['actual-doc']}


def test_table_search_cannot_drop_entity_period_or_reporting_basis():
    query='In HSBC 2024 Group income statement, what is reported year-to-date profit before tax?'
    plan=QueryPlan(original_query=query,standalone_query=query)
    result=AgentRunner._apply_execution_constraints(tool_name='search_tables',arguments={'query':'profit before tax','metrics':['profit before tax'],'years':[2024],'top_k':20},query_plan=plan,mode='hybrid',top_k=5)
    assert result['query']==query and result['top_k']==5
    assert result['metrics']==['profit before tax'] and result['years']==[2024]
    assert 'filters' not in result
