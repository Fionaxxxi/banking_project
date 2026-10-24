import os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
for folder in ('agent','data-pipeline','data-persistence','toolset'):sys.path.insert(0,str(ROOT/folder))
import psycopg
from psycopg.conninfo import make_conninfo
os.environ['M1_TEST_DSN']=make_conninfo(os.environ['DATABASE_URL'],dbname='m0_acceptance')
import pytest
raise SystemExit(pytest.main([str(ROOT/'agent/tests/integration/test_knowledge_catalog.py'),'-q','-p','no:cacheprovider','--junitxml='+str(ROOT/'datasets/m1_acceptance/catalog-junit.xml')]))
