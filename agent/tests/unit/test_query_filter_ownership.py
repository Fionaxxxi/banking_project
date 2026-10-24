from agent.query.understanding import QueryUnderstanding


def test_guessed_document_ids_do_not_become_hard_filters():
    generated={'doc_id':'invented-company-report','doc_ids':['another-guess'],'doc_type':'pdf'}
    request={'doc_ids':['real-selected-id']}
    actual=QueryUnderstanding._merge_semantic_filters(generated,request)
    assert actual=={'doc_ids':['real-selected-id'],'doc_type':'pdf'}
    assert generated['doc_id']=='invented-company-report'
    assert request=={'doc_ids':['real-selected-id']}
    assert QueryUnderstanding._merge_semantic_filters({'doc_id':'guessed'}, {})=={}


def test_company_and_topic_labels_do_not_become_space_or_type_filters():
    generated={'space':'American Express','doc_type':'Form 10-K','tenant_id':'guessed-tenant'}
    assert QueryUnderstanding._merge_semantic_filters(generated,{})=={}
    assert generated['space']=='American Express'


def test_explicit_scope_is_preserved_even_when_generated_scope_disagrees():
    requested={'space':'selected-private-space','doc_type':'financial_data_pack','doc_ids':['selected-id']}
    generated={'space':'hsbc','doc_type':'pdf','doc_ids':['guessed-id']}
    assert QueryUnderstanding._merge_semantic_filters(generated,requested)==requested


def test_generated_physical_format_is_canonicalized_without_adding_resource_scope():
    assert QueryUnderstanding._merge_semantic_filters({'doc_type':'.PDF','space':'Armenia'}, {})=={'doc_type':'pdf'}
