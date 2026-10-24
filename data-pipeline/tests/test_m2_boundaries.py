import subprocess
from pathlib import Path
import pytest
import fitz
from parsing.contracts import CellV2,TableArtifact,Region,ParseRequest,ParseBudget
from parsing.tables import continuation_links
from parsing.layout import merge_regions,reading_order
from parsing.isolation import parse_isolated,ParseProcessError
from models.document import ContentBlock,BlockType


def table(tid,page,bbox,caption='Income statement',units=None,headers=('Metric','2025')):
    return TableArtifact(table_id=tid,document_version_id='v',parser_name='native',row_count=2,column_count=2,header_row_count=1,
        caption=caption,units=units or ['USD millions'],regions=[Region(page_number=page,bbox=bbox)],
        cells=[CellV2(cell_id=tid+str(i),row_index=i//2,column_index=i%2,raw_text=t,value_type='text',source_ref=tid+str(i)) for i,t in enumerate([*headers,'Cash','100'])],
        quality_evidence={},acceptance='accepted')


def test_confirmed_continuation_keeps_each_pages_regions_and_original_cells():
    a=table('a',1,(.1,.82,.9,.98));b=table('b',2,(.1,.04,.9,.18))
    link=continuation_links([a,b])[0]
    assert link['status']=='accepted'
    assert [r['page_number'] for r in link['regions']]==[1,2]
    assert link['cells']==['a0','a1','a2','a3','b2','b3']
    assert link['repeated_header_source_cells']==['b0','b1']
    assert len(b.cells)==4


@pytest.mark.parametrize('change,reason',[({'headers':('Metric','2024')},'headers_or_period_changed'),({'units':['GBP millions']},'unit_changed'),({'caption':'Other assets'},'caption_changed'),({'caption':None},'continuation_identity_unconfirmed')])
def test_uncertain_continuation_never_auto_accepted(change,reason):
    link=continuation_links([table('a',1,(.1,.82,.9,.98)),table('b',2,(.1,.04,.9,.18),**change)])[0]
    assert link['status']=='review' and reason in link['reasons']


def test_page_adjacency_alone_is_not_a_continuation():
    assert continuation_links([table('a',1,(.1,.2,.9,.5)),table('b',2,(.1,.04,.9,.18))])==[]


def test_overlapping_regions_are_merged_transitively():
    assert merge_regions([(0,0,.3,.3),(.5,0,.8,.3),(.2,0,.6,.3)])==[(0,0,.8,.3)]


def test_clear_two_column_reading_order():
    def block(text,bbox):return ContentBlock(block_type=BlockType.PARAGRAPH,text=text,metadata={'source_regions':[{'bbox':bbox}]})
    blocks=[block('R1',(.6,.2,.9,.3)),block('L2',(.1,.4,.4,.5)),block('L1',(.1,.2,.4,.3)),block('R2',(.6,.4,.9,.5))]
    assert [b.text for b in reading_order(blocks)]==['L1','L2','R1','R2']


def test_native_page_hard_timeout_is_explicit(tmp_path,monkeypatch):
    from parsing.service import ParseService
    import parsing.isolation
    def timeout(*args,**kwargs):raise subprocess.TimeoutExpired('page-worker',.1)
    monkeypatch.setattr(parsing.isolation,'extract_page',timeout)
    path=tmp_path/'timed.pdf'
    with fitz.open() as pdf:pdf.new_page();pdf.save(path)
    request=ParseRequest(document_id='d',document_version_id='v',parse_run_id='r',source_object_ref='s',trace_id='t')
    _,result=ParseService(isolate_pages=True).parse(str(path),request,preview_directory=tmp_path/'preview')
    assert result.failed_pages==[1] and result.coverage_status=='partial'
    assert result.pages[0].diagnostics[0]['code']=='page_timeout'


def test_whole_parser_timeout_terminates_process(tmp_path,monkeypatch):
    import parsing.isolation
    def timeout(*args,**kwargs):raise subprocess.TimeoutExpired('native-worker',.1)
    monkeypatch.setattr(parsing.isolation.subprocess,'run',timeout)
    monkeypatch.setattr(parsing.isolation.tempfile,'tempdir',str(tmp_path))
    request=ParseRequest(document_id='d',document_version_id='v',parse_run_id='r',source_object_ref='s',trace_id='t')
    with pytest.raises(ParseProcessError,match='parse_timeout'):parse_isolated(tmp_path/'x.pdf',request,tmp_path/'p')


def test_empty_reason_is_not_a_review():
    from agent.api.parse_routes import ParseReview
    from pydantic import ValidationError
    with pytest.raises(ValidationError):ParseReview(run_id='r',expected_projection_hash='a'*64,decision='approve',reason='       ')
