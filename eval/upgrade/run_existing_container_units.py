"""Run hermetic component tests in the installed runtime, isolated from business stores."""
import os
import argparse
from pathlib import Path
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[2]
parser=argparse.ArgumentParser()
parser.add_argument('--output',type=Path,default=ROOT/'datasets/finance_en_v1/repairs/native_preservation_v2/component-junit.xml')
parser.add_argument('--additional-boundaries',action='store_true',help='Run LLM transport, authorization and memory identity regression instead')
parser.add_argument('--research',action='store_true',help='Run research report and approval regression instead')
parser.add_argument('--query-boundaries',action='store_true',help='Run query preparation and routing regression instead')
args=parser.parse_args()
for name in ('agent','toolset','data-pipeline','data-persistence','eval'):sys.path.insert(0,str(ROOT/name))
work=Path(tempfile.mkdtemp(prefix='m0-unit-'))
os.environ.update(PYTHON_DOTENV_DISABLED='1',KNOWLEDGE_V2_ENABLED='false',KNOWLEDGE_CATALOG_REQUIRED='false',DATABASE_URL='',REDIS_URL='',RESEARCH_DATABASE_URL='',AUTHZ_STORE_BACKEND='sqlite',AUTHZ_DB_PATH=str(work/'authz.db'),CHAT_STORE_BACKEND='sqlite',MEMORY_STORE_BACKEND='sqlite',RESEARCH_STORE_BACKEND='sqlite',RESEARCH_DB_PATH=str(work/'research.db'),RESEARCH_LLM_PLANNING_ENABLED='false',RESEARCH_LLM_REPORT_ENABLED='false',DOCUMENT_INGESTION_MODE='sync',LLM_API_KEY='',OPENAI_API_KEY='',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
os.chdir(work)
import pytest
extra_files=['agent/tests/unit/test_knowledge_evidence.py','toolset/tests/test_business_tools.py','toolset/tests/test_financial_metric_rows.py','agent/tests/unit/test_query_filter_ownership.py','toolset/tests/test_retrieval_warmup.py']
files=['agent/tests/unit/test_job_visibility.py','agent/tests/unit/test_original_locations.py','agent/tests/unit/test_agent.py','agent/tests/unit/test_agent_runner.py','agent/tests/unit/test_answer_formatter.py','agent/tests/unit/test_tool_executor.py','agent/tests/unit/test_evidence_gate.py','agent/tests/unit/test_friendly_evidence_fallback.py','agent/tests/unit/test_status_mapping.py','agent/tests/integration/test_research_approval_api.py','agent/tests/integration/test_cp2_memory_flow.py','toolset/tests/test_search_tool.py','toolset/tests/test_source_name_scope.py','toolset/tests/test_parent_retrieval.py','data-pipeline/tests/test_pdf_native_preservation.py','data-pipeline/tests/test_hierarchical_chunker.py','data-pipeline/tests/test_xlsx_streaming.py']
selected=files+extra_files
if args.additional_boundaries:
    selected=['agent/tests/unit/test_llm_retry.py','agent/tests/unit/test_llm_observability.py','agent/tests/unit/test_authz_and_task_router.py','agent/tests/integration/test_memory_identity_api.py']
if args.research:
    selected=['agent/tests/unit/test_research_pipeline.py','agent/tests/unit/test_research_agentic.py','agent/tests/unit/test_research_exporter.py','agent/tests/unit/test_research_enterprise_approval.py','agent/tests/unit/test_research_governance.py']
if args.query_boundaries:
    selected=['agent/tests/unit/test_query_preparation_gate.py','agent/tests/unit/test_query_preparation.py','agent/tests/unit/test_query_understanding.py']
raise SystemExit(pytest.main([*[str(ROOT/f) for f in selected],'-q','-p','no:cacheprovider','--basetemp='+str(work/'pytest'),'--junitxml='+str(args.output)]))
