from retrieval.financial_metrics import direct_financial_passages, financial_line_hits, group_statement_passages, table_label_coverage


def test_both_direct_rows_beat_a_rounded_narrative_mention():
    rows=[{'chunk_id':'narrative','chunk_text':'Revenue was $8.4 billion. Operating expenses were $2.1 billion.'},
          {'chunk_id':'statement','chunk_text':'(USD million)\nTotal revenue\n8,431\nOperating income\n6,305'}]
    assert [r['chunk_id'] for r in direct_financial_passages('What were total revenue and operating income?',rows)]==['statement']
    assert 'score' not in rows[1]


def test_no_protection_for_one_metric_or_missing_row():
    rows=[{'chunk_text':'Total revenue 8400. Operating income was lower.'}]
    assert direct_financial_passages('What were revenue and operating income?',rows)==[]
    assert direct_financial_passages('What was revenue?',rows)==[]


def test_deferred_revenue_and_prose_do_not_cover_income_statement_revenue():
    query='Revenue divided by average net PP&E'
    text='Balance sheets\nDeferred revenues\n1375\nProperty and equipment, net\n253\n282'
    assert financial_line_hits(query,text)=={'ppe'}
    assert financial_line_hits(query,'Total net revenues\n6489\n7500')=={'revenue'}
    assert financial_line_hits(query,'A percentage of total net revenues was 30%.')==set()


def test_sales_and_attributable_income_require_both_reported_rows():
    query='What were net sales and net income attributable to 7A Company?'
    rows=[{'chunk_id':'eps','chunk_text':'Earnings per share\nNet income attributable to 7A Company\n845\nDiluted shares\n210'},
          {'chunk_id':'income','chunk_text':'Net sales\n12,345\nNet income attributable to 7A Company\n845'}]
    assert [r['chunk_id'] for r in direct_financial_passages(query,rows)]==['income']
    assert financial_line_hits(query,rows[0]['chunk_text'])=={'net_income'}


def test_attributable_entity_number_is_not_a_reported_amount():
    assert financial_line_hits('net income','Net income attributable to 7A Company was higher.')==set()


def test_cash_capex_does_not_match_accrued_capex_liability():
    query='What was capital expenditure cash outflow?'
    assert financial_line_hits(query,'Capital expenditures\n(400)')=={'capital_expenditure'}
    assert financial_line_hits(query,'Accrued capital expenditures\n55')==set()
    assert financial_line_hits(query,'Capital expenditures were higher this year.')==set()


def test_group_metric_prioritizes_original_group_statement_heading():
    segment={'heading':'Worksheet: Commercial Banking','chunk_text':'Group profit before tax\n200'}
    group={'heading':'Worksheet: Group income statement','chunk_text':'Profit before tax\n400'}
    query='Reported Group year-to-date profit before tax'
    assert group_statement_passages(query,[segment,group])==[group]
    assert group_statement_passages('Commercial Banking profit before tax',[segment,group])==[]
    assert group_statement_passages(query,[segment])==[]
    assert group_statement_passages(query,[{'heading':group['heading'],'chunk_text':'Revenue 400'}])==[]
    assert group_statement_passages(query,[{'heading':group['heading'],'chunk_text':'Year to date',
        'parent_text':'Profit/(loss) before tax | 400 | 350'}])
    constant={**group,'local_section':'Constant currency'}
    assert group_statement_passages(query,[constant,group])==[group]


def test_table_labels_beat_unrelated_long_prose_without_reading_values():
    query='Asia Pacific cash charitable giving in 2024'
    relevant={'headers':['Charitable Giving and Volunteering'],
              'rows':[['Cash Charitable Giving4','Year'],['Asia Pacific',50.1]]}
    prose={'headers':['World Economic Forum - Stakeholder Capitalism metrics'],
           'rows':[['Our Asia Pacific cash charitable giving is discussed in a separate source; this long narrative is not a reported regional value.']]}
    assert table_label_coverage(query,relevant)==1
    assert table_label_coverage(query,prose)==0
    assert table_label_coverage(query,{'rows':[['Europe',999],['Asia Pacific',None]]})==.5
