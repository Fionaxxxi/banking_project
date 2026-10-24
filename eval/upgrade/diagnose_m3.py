import os,json
import psycopg
from psycopg.rows import dict_row
with psycopg.connect(os.environ['DATABASE_URL'],row_factory=dict_row) as c:
    rows=c.execute("SELECT id,status,error_message,result,created_at FROM platform_jobs WHERE job_type='vision_analysis' ORDER BY created_at DESC LIMIT 8").fetchall()
print(json.dumps(rows,default=str))
