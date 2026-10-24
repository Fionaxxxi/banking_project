"""Use a separate test database/bucket/Redis DB in existing local services."""
import os
from pathlib import Path
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[2]
for name in ('agent','toolset','data-pipeline','data-persistence'):sys.path.insert(0,str(ROOT/name))

def main():
 import psycopg
 from psycopg.conninfo import make_conninfo
 original=os.environ['DATABASE_URL']
 with psycopg.connect(original,autocommit=True) as c:
  if not c.execute("SELECT 1 FROM pg_database WHERE datname='m0_acceptance'").fetchone():c.execute('CREATE DATABASE m0_acceptance')
 dsn=make_conninfo(original,dbname='m0_acceptance')
 from urllib.parse import urlsplit,urlunsplit
 redis=urlsplit(os.environ['REDIS_URL']);test_redis=urlunsplit(redis._replace(path='/15'))
 work=Path(tempfile.mkdtemp(prefix='m0-services-'))
 os.environ.update(TEST_POSTGRES_DSN=dsn,TEST_REDIS_URL=test_redis,M0_REAL_SERVICES='1',
  M0_OBJECT_ENDPOINT=os.environ['OBJECT_STORAGE_ENDPOINT'],M0_OBJECT_ACCESS_KEY=os.environ['OBJECT_STORAGE_ACCESS_KEY'],M0_OBJECT_SECRET_KEY=os.environ['OBJECT_STORAGE_SECRET_KEY'],
  DATABASE_URL='',AUTHZ_STORE_BACKEND='sqlite',AUTHZ_DB_PATH=str(work/'authz.db'),CHAT_STORE_BACKEND='sqlite',MEMORY_STORE_BACKEND='sqlite',RESEARCH_STORE_BACKEND='sqlite',RESEARCH_DB_PATH=str(work/'research.db'),DOCUMENT_INGESTION_MODE='sync',PYTHON_DOTENV_DISABLED='1')
 import pytest
 output=ROOT/'datasets/finance_en_v1/repairs/native_preservation_v2/services-junit.xml'
 raise SystemExit(pytest.main([str(ROOT/'eval/upgrade/test_real_services.py'),str(ROOT/'agent/tests/integration/test_platform_postgres.py'),str(ROOT/'agent/tests/integration/test_postgres_research_store.py'),str(ROOT/'agent/tests/integration/test_research_distributed_runtime.py'),'-q','-p','no:cacheprovider','--basetemp='+str(work/'pytest'),'--junitxml='+str(output)]))

if __name__=='__main__':main()
